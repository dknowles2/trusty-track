/**
 * Cloudflare Worker collector and aggregator for Trusty Track anonymous usage
 * statistics (`stats.trusty-track.com`, #1540).
 *
 * Privacy guarantees:
 * - Client IP addresses are never read, logged, or stored.
 * - `POST /v1/report` enforces a strict 16 KiB size cap and allowlist schema.
 * - `GET /data.json` serves aggregated summaries only—never per-install rows.
 */

import { aggregateSnapshots, type AggregatedStats } from './aggregate';
import {
  MAX_PAYLOAD_BYTES,
  type TelemetrySnapshot,
  validateSnapshot,
} from './validate';

export interface Env {
  DB: D1Database;
}

const AGGREGATE_KEY = 'latest';
const RETENTION_DAYS = 90;

const CORS_HEADERS: Record<string, string> = {
  'Access-Control-Allow-Origin': '*',
  'Access-Control-Allow-Methods': 'GET, POST, OPTIONS',
  'Access-Control-Allow-Headers': 'Content-Type',
};

function jsonResponse(
  body: unknown,
  status = 200,
  extraHeaders: Record<string, string> = {},
): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: {
      'Content-Type': 'application/json; charset=utf-8',
      ...CORS_HEADERS,
      ...extraHeaders,
    },
  });
}

/**
 * Read a request body up to `maxBytes` via streaming so an unbounded upload
 * cannot exhaust Worker memory.
 */
async function readBoundedText(
  request: Request,
  maxBytes: number,
): Promise<{ ok: true; text: string } | { ok: false; status: number; error: string }> {
  const declaredLen = request.headers.get('content-length');
  if (declaredLen !== null) {
    const parsedLen = Number(declaredLen);
    if (Number.isFinite(parsedLen) && parsedLen > maxBytes) {
      return { ok: false, status: 413, error: 'Payload too large' };
    }
  }

  if (!request.body) {
    return { ok: false, status: 400, error: 'Empty body' };
  }

  const reader = request.body.getReader();
  const chunks: Uint8Array[] = [];
  let total = 0;

  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      if (value) {
        total += value.byteLength;
        if (total > maxBytes) {
          await reader.cancel();
          return { ok: false, status: 413, error: 'Payload too large' };
        }
        chunks.push(value);
      }
    }
  } finally {
    reader.releaseLock();
  }

  const combined = new Uint8Array(total);
  let offset = 0;
  for (const chunk of chunks) {
    combined.set(chunk, offset);
    offset += chunk.byteLength;
  }
  try {
    return {
      ok: true,
      text: new TextDecoder('utf-8', { fatal: true, ignoreBOM: false }).decode(combined),
    };
  } catch {
    return { ok: false, status: 400, error: 'Invalid UTF-8 body' };
  }
}

export async function recomputeAndStoreAggregate(
  db: D1Database,
  now: Date = new Date(),
): Promise<AggregatedStats> {
  const cutoff = new Date(
    now.getTime() - RETENTION_DAYS * 24 * 60 * 60 * 1000,
  ).toISOString();

  await db
    .prepare('DELETE FROM snapshots WHERE updated_at < ?1')
    .bind(cutoff)
    .run();

  const rows = await db
    .prepare('SELECT payload_json FROM snapshots WHERE updated_at >= ?1')
    .bind(cutoff)
    .all<{ payload_json: string }>();

  const validSnapshots: TelemetrySnapshot[] = [];
  for (const row of rows.results) {
    try {
      const parsed: unknown = JSON.parse(row.payload_json);
      const checked = validateSnapshot(parsed);
      if (checked.ok) {
        validSnapshots.push(checked.value);
      }
    } catch {
      // Skip corrupted rows defensively
    }
  }

  const nowIso = now.toISOString();
  const summary = aggregateSnapshots(validSnapshots, {
    generatedAt: nowIso,
    windowDays: RETENTION_DAYS,
  });

  await db
    .prepare(
      `INSERT INTO aggregates (key, updated_at, data_json)
       VALUES (?1, ?2, ?3)
       ON CONFLICT(key) DO UPDATE SET
         updated_at = excluded.updated_at,
         data_json = excluded.data_json`,
    )
    .bind(AGGREGATE_KEY, nowIso, JSON.stringify(summary))
    .run();

  return summary;
}

export default {
  async fetch(
    request: Request,
    env: Env,
    _ctx: ExecutionContext,
  ): Promise<Response> {
    const url = new URL(request.url);

    try {
      if (request.method === 'OPTIONS') {
        return new Response(null, { status: 204, headers: CORS_HEADERS });
      }

      if (url.pathname === '/' && (request.method === 'GET' || request.method === 'HEAD')) {
        return Response.redirect('https://trusty-track.com/stats/', 302);
      }

      if (url.pathname === '/health' && request.method === 'GET') {
        return jsonResponse({ status: 'ok' });
      }

      if (url.pathname === '/v1/report') {
        if (request.method !== 'POST') {
          return jsonResponse({ error: 'Method not allowed' }, 405, {
            Allow: 'POST, OPTIONS',
          });
        }
        const contentType = (request.headers.get('content-type') ?? '')
          .split(';', 1)[0]
          .trim()
          .toLowerCase();
        if (contentType !== 'application/json') {
          return jsonResponse({ error: 'Content-Type must be application/json' }, 415);
        }

        const bodyResult = await readBoundedText(request, MAX_PAYLOAD_BYTES);
        if (!bodyResult.ok) {
          return jsonResponse({ error: bodyResult.error }, bodyResult.status);
        }

        let parsed: unknown;
        try {
          parsed = JSON.parse(bodyResult.text);
        } catch {
          return jsonResponse({ error: 'Invalid JSON' }, 400);
        }

        const validated = validateSnapshot(parsed);
        if (!validated.ok) {
          return jsonResponse({ error: validated.error }, 400);
        }

        const nowIso = new Date().toISOString();
        const normalizedId = validated.value.install_id.toLowerCase();
        const normalizedPayload: TelemetrySnapshot = {
          ...validated.value,
          install_id: normalizedId,
        };
        await env.DB.prepare(
          `INSERT INTO snapshots (install_id, updated_at, payload_json)
           VALUES (?1, ?2, ?3)
           ON CONFLICT(install_id) DO UPDATE SET
             updated_at = excluded.updated_at,
             payload_json = excluded.payload_json`,
        )
          .bind(normalizedId, nowIso, JSON.stringify(normalizedPayload))
          .run();

        return new Response(null, { status: 204, headers: CORS_HEADERS });
      }

      if (url.pathname === '/data.json') {
        if (request.method !== 'GET') {
          return jsonResponse({ error: 'Method not allowed' }, 405, {
            Allow: 'GET, OPTIONS',
          });
        }

        const cached = await env.DB.prepare(
          'SELECT data_json FROM aggregates WHERE key = ?1',
        )
          .bind(AGGREGATE_KEY)
          .first<{ data_json: string }>();

        const jsonText =
          cached?.data_json ??
          JSON.stringify(await recomputeAndStoreAggregate(env.DB));

        return new Response(jsonText, {
          status: 200,
          headers: {
            'Content-Type': 'application/json; charset=utf-8',
            'Cache-Control': 'public, max-age=300',
            ...CORS_HEADERS,
          },
        });
      }

      return jsonResponse({ error: 'Not found' }, 404);
    } catch (err) {
      // Structured error log without request headers, body, or install_id.
      console.error(
        JSON.stringify({
          event: 'request_error',
          path: url.pathname,
          method: request.method,
          error: err instanceof Error ? err.message : String(err),
        }),
      );
      return jsonResponse({ error: 'Internal server error' }, 500);
    }
  },

  async scheduled(
    _controller: ScheduledController,
    env: Env,
    ctx: ExecutionContext,
  ): Promise<void> {
    ctx.waitUntil(recomputeAndStoreAggregate(env.DB));
  },
} satisfies ExportedHandler<Env>;
