/**
 * Cloudflare Worker collector, aggregator, and dashboard for Trusty Track
 * public demo usage statistics (`demo-stats.trusty-track.com`).
 *
 * Completely separate from real-install statistics (`stats.trusty-track.com`).
 * Never reads, logs, or stores client IP addresses.
 */

import { DASHBOARD_HTML } from './dashboard';
import {
  MAX_FUTURE_DAYS,
  MAX_PAYLOAD_BYTES,
  utcDayOffset,
  validateBatch,
} from './validate';

export interface Env {
  DB: D1Database;
  /** Optional shared bearer token (`wrangler secret put DEMO_STATS_INGEST_TOKEN`). */
  DEMO_STATS_INGEST_TOKEN?: string;
}

async function verifyBearerToken(
  authHeader: string | null,
  expectedToken: string,
): Promise<boolean> {
  if (!authHeader || !authHeader.startsWith('Bearer ')) return false;
  const presented = authHeader.slice('Bearer '.length);
  const enc = new TextEncoder();
  const [a, b] = await Promise.all([
    crypto.subtle.digest('SHA-256', enc.encode(presented)),
    crypto.subtle.digest('SHA-256', enc.encode(expectedToken)),
  ]);
  const ua = new Uint8Array(a);
  const ub = new Uint8Array(b);
  let diff = 0;
  for (let i = 0; i < ua.length; i += 1) {
    diff |= ua[i] ^ ub[i];
  }
  return diff === 0;
}

const RETENTION_DAYS = 90;

const PUBLIC_READ_CORS: Record<string, string> = {
  'Access-Control-Allow-Origin': '*',
  'Access-Control-Allow-Methods': 'GET, HEAD, OPTIONS',
  'Access-Control-Allow-Headers': 'Content-Type',
};

const DASHBOARD_CSP =
  "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; img-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'";

function jsonResponse(
  body: unknown,
  status = 200,
  extraHeaders: Record<string, string> = {},
  headOnly = false,
): Response {
  return new Response(headOnly ? null : JSON.stringify(body), {
    status,
    headers: {
      'Content-Type': 'application/json; charset=utf-8',
      'X-Content-Type-Options': 'nosniff',
      ...extraHeaders,
    },
  });
}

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
          await reader.cancel().catch(() => {});
          return { ok: false, status: 413, error: 'Payload too large' };
        }
        chunks.push(value);
      }
    }
  } catch {
    return { ok: false, status: 400, error: 'Invalid request body stream' };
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
      text: new TextDecoder('utf-8', { fatal: true, ignoreBOM: false }).decode(
        combined,
      ),
    };
  } catch {
    return { ok: false, status: 400, error: 'Invalid UTF-8 body' };
  }
}

export interface DailyRow {
  day: string;
  category: string;
  metric: string;
  count: number;
}

export function buildDemoSummary(
  rows: readonly DailyRow[],
  now: Date = new Date(),
) {
  const actions = new Map<string, number>();
  const views = new Map<string, number>();
  const themes = new Map<string, number>();
  const refused = new Map<string, number>();
  const dailyTotals = new Map<string, { actions: number; views: number; total: number }>();

  let totalActions = 0;
  let totalViews = 0;
  let totalThemes = 0;
  let totalRefused = 0;

  for (const row of rows) {
    const c = Number(row.count);
    if (!Number.isFinite(c) || c <= 0) continue;

    if (row.category === 'action') {
      actions.set(row.metric, (actions.get(row.metric) ?? 0) + c);
      totalActions += c;
    } else if (row.category === 'view') {
      views.set(row.metric, (views.get(row.metric) ?? 0) + c);
      totalViews += c;
    } else if (row.category === 'theme') {
      themes.set(row.metric, (themes.get(row.metric) ?? 0) + c);
      totalThemes += c;
    } else if (row.category === 'refused') {
      refused.set(row.metric, (refused.get(row.metric) ?? 0) + c);
      totalRefused += c;
    } else {
      continue;
    }

    const dayEntry = dailyTotals.get(row.day) ?? { actions: 0, views: 0, total: 0 };
    dayEntry.total += c;
    if (row.category === 'action') dayEntry.actions += c;
    else if (row.category === 'view') dayEntry.views += c;
    dailyTotals.set(row.day, dayEntry);
  }

  const sortDesc = (m: Map<string, number>) =>
    Object.fromEntries(
      [...m.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0])),
    );

  const dailyActivity = [...dailyTotals.entries()]
    .sort((a, b) => a[0].localeCompare(b[0]))
    .map(([day, stats]) => ({ day, ...stats }));

  return {
    schema_version: 1,
    generated_at: now.toISOString(),
    window_days: RETENTION_DAYS,
    active_days: dailyTotals.size,
    total_actions: totalActions,
    total_views: totalViews,
    total_themes: totalThemes,
    total_refused: totalRefused,
    daily_activity: dailyActivity,
    actions: sortDesc(actions),
    views: sortDesc(views),
    themes: sortDesc(themes),
    refused: sortDesc(refused),
  };
}

export function cutoffDay(now: Date = new Date()): string {
  return utcDayOffset(now, -(RETENTION_DAYS - 1));
}

export async function pruneOldRows(
  db: D1Database,
  now: Date = new Date(),
): Promise<void> {
  await db
    .prepare('DELETE FROM daily_counts WHERE day < ?1')
    .bind(cutoffDay(now))
    .run();
}

export default {
  async fetch(
    request: Request,
    env: Env,
    ctx: ExecutionContext,
  ): Promise<Response> {
    let pathname = 'unknown';

    try {
      const url = new URL(request.url);
      pathname = url.pathname;

      if (pathname === '/') {
        if (request.method !== 'GET' && request.method !== 'HEAD') {
          return jsonResponse({ error: 'Method not allowed' }, 405, {
            Allow: 'GET, HEAD',
          });
        }
        return new Response(request.method === 'HEAD' ? null : DASHBOARD_HTML, {
          status: 200,
          headers: {
            'Content-Type': 'text/html; charset=utf-8',
            'Cache-Control': 'public, max-age=300',
            'Content-Security-Policy': DASHBOARD_CSP,
            'Referrer-Policy': 'no-referrer',
            'X-Content-Type-Options': 'nosniff',
            'X-Frame-Options': 'DENY',
          },
        });
      }

      if (pathname === '/health') {
        if (request.method === 'OPTIONS') {
          return new Response(null, { status: 204, headers: PUBLIC_READ_CORS });
        }
        if (request.method !== 'GET' && request.method !== 'HEAD') {
          return jsonResponse({ error: 'Method not allowed' }, 405, {
            ...PUBLIC_READ_CORS,
            Allow: 'GET, HEAD, OPTIONS',
          });
        }
        return jsonResponse(
          { status: 'ok' },
          200,
          PUBLIC_READ_CORS,
          request.method === 'HEAD',
        );
      }

      if (pathname === '/v1/events') {
        if (request.method !== 'POST') {
          return jsonResponse({ error: 'Method not allowed' }, 405, {
            Allow: 'POST',
          });
        }
        const expectedToken = env.DEMO_STATS_INGEST_TOKEN?.trim();
        if (expectedToken) {
          const ok = await verifyBearerToken(
            request.headers.get('authorization'),
            expectedToken,
          );
          if (!ok) {
            return jsonResponse({ error: 'Unauthorized' }, 401);
          }
        }
        const ct = (request.headers.get('content-type') ?? '')
          .split(';', 1)[0]
          .trim()
          .toLowerCase();
        if (ct !== 'application/json') {
          return jsonResponse({ error: 'Content-Type must be application/json' }, 415);
        }

        const bodyRes = await readBoundedText(request, MAX_PAYLOAD_BYTES);
        if (!bodyRes.ok) {
          return jsonResponse({ error: bodyRes.error }, bodyRes.status);
        }

        let parsed: unknown;
        try {
          parsed = JSON.parse(bodyRes.text);
        } catch {
          return jsonResponse({ error: 'Invalid JSON' }, 400);
        }

        const validated = validateBatch(parsed);
        if (!validated.ok) {
          return jsonResponse({ error: validated.error }, 400);
        }

        const batch = validated.value;
        const upsertSql = `INSERT INTO daily_counts (day, category, metric, count)
          VALUES (?1, ?2, ?3, ?4)
          ON CONFLICT(day, category, metric) DO UPDATE SET
            count = count + excluded.count`;

        const statements: D1PreparedStatement[] = [];
        const addEntries = (category: string, map: Record<string, number>) => {
          for (const [metric, count] of Object.entries(map)) {
            statements.push(env.DB.prepare(upsertSql).bind(batch.day, category, metric, count));
          }
        };
        addEntries('action', batch.actions);
        addEntries('view', batch.views);
        addEntries('theme', batch.themes);
        addEntries('refused', batch.refused);

        if (statements.length > 0) {
          await env.DB.batch(statements);
        }

        return new Response(null, { status: 204 });
      }

      if (pathname === '/data.json') {
        if (request.method === 'OPTIONS') {
          return new Response(null, { status: 204, headers: PUBLIC_READ_CORS });
        }
        if (request.method !== 'GET' && request.method !== 'HEAD') {
          return jsonResponse({ error: 'Method not allowed' }, 405, {
            ...PUBLIC_READ_CORS,
            Allow: 'GET, HEAD, OPTIONS',
          });
        }

        const cache =
          typeof caches !== 'undefined'
            ? (caches as unknown as { default?: Cache }).default
            : undefined;
        const cacheKey = new Request(`${url.origin}/data.json`, { method: 'GET' });
        if (cache) {
          const cached = await cache.match(cacheKey);
          if (cached) {
            return request.method === 'HEAD'
              ? new Response(null, { status: cached.status, headers: cached.headers })
              : cached;
          }
        }

        const now = new Date();
        const rows = await env.DB.prepare(
          'SELECT day, category, metric, count FROM daily_counts WHERE day >= ?1 AND day <= ?2',
        )
          .bind(cutoffDay(now), utcDayOffset(now, MAX_FUTURE_DAYS))
          .all<DailyRow>();

        const summary = buildDemoSummary(rows.results, now);
        const resp = jsonResponse(summary, 200, {
          ...PUBLIC_READ_CORS,
          'Cache-Control': 'public, max-age=120',
        });
        if (cache) {
          ctx.waitUntil(cache.put(cacheKey, resp.clone()).catch(() => {}));
        }
        return request.method === 'HEAD'
          ? new Response(null, { status: resp.status, headers: resp.headers })
          : resp;
      }

      return jsonResponse({ error: 'Not found' }, 404);
    } catch (err) {
      console.error(
        JSON.stringify({
          event: 'demo_stats_error',
          path: pathname,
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
    ctx.waitUntil(
      pruneOldRows(env.DB).catch((err) => {
        console.error(
          JSON.stringify({
            event: 'demo_stats_prune_error',
            error: err instanceof Error ? err.message : String(err),
          }),
        );
      }),
    );
  },
} satisfies ExportedHandler<Env>;
