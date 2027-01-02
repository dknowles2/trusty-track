import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it, vi } from 'vitest';
import { DASHBOARD_HTML } from './dashboard';
import worker, {
  buildDemoSummary,
  cutoffDay,
  pruneOldRows,
  type DailyRow,
  type Env,
} from './index';
import {
  ALLOWED_ACTIONS,
  ALLOWED_REFUSED,
  ALLOWED_THEMES,
  ALLOWED_VIEWS,
  type DemoBatch,
  utcDayOffset,
  validateBatch,
} from './validate';

function todayUtc(): string {
  return new Date().toISOString().slice(0, 10);
}

function makeValidBatch(overrides: Partial<DemoBatch> = {}): DemoBatch {
  return {
    schema_version: 1,
    day: todayUtc(),
    actions: { fakeTimerStart: 4, setThemes: 1 },
    views: { races: 10, raceStats: 3 },
    themes: { 'old-glory': 1 },
    refused: { uploadImage: 2 },
    ...overrides,
  };
}

function makeMockD1() {
  const rows = new Map<string, DailyRow>();
  let batchCalls = 0;

  const db = {
    prepare(sql: string) {
      let args: unknown[] = [];
      const stmt = {
        bind(...values: unknown[]) {
          args = values;
          return stmt;
        },
        async run() {
          if (sql.includes('INSERT INTO daily_counts')) {
            const [day, category, metric, count] = args as [
              string,
              string,
              string,
              number,
            ];
            const k = `${day}|${category}|${metric}`;
            const prev = rows.get(k);
            rows.set(k, { day, category, metric, count: (prev?.count ?? 0) + count });
          } else if (sql.includes('DELETE FROM daily_counts')) {
            const [cutoff] = args as [string];
            for (const [k, row] of rows.entries()) {
              if (row.day < cutoff) rows.delete(k);
            }
          }
          return { success: true };
        },
        async all<T>() {
          if (sql.includes('FROM daily_counts')) {
            const [minDay, maxDay] = args as [string, string | undefined];
            const results = [...rows.values()].filter(
              (r) => r.day >= minDay && (maxDay === undefined || r.day <= maxDay),
            );
            return { results } as unknown as D1Result<T>;
          }
          return { results: [] } as unknown as D1Result<T>;
        },
      };
      return stmt;
    },
    async batch(stmts: Array<{ run(): Promise<unknown> }>) {
      batchCalls += 1;
      const out = [];
      for (const s of stmts) out.push(await s.run());
      return out;
    },
  } as unknown as D1Database;

  return { db, rows, getBatchCalls: () => batchCalls };
}

describe('validateBatch', () => {
  const fixedNow = new Date('2027-01-15T12:00:00Z');

  it('accepts a valid allowlisted demo batch within the UTC day window', () => {
    expect(validateBatch(makeValidBatch({ day: '2027-01-15' }), fixedNow).ok).toBe(true);
    expect(validateBatch(makeValidBatch({ day: '2027-01-13' }), fixedNow).ok).toBe(true);
    expect(validateBatch(makeValidBatch({ day: '2027-01-16' }), fixedNow).ok).toBe(true);
  });

  it('handles leap-year calendar validation', () => {
    const leapNow = new Date('2028-02-29T10:00:00Z');
    expect(validateBatch(makeValidBatch({ day: '2028-02-29' }), leapNow).ok).toBe(true);
    const nonLeapNow = new Date('2027-02-28T10:00:00Z');
    expect(validateBatch(makeValidBatch({ day: '2027-02-29' }), nonLeapNow).ok).toBe(false);
  });

  it('rejects days outside the allowed UTC window (future/past hijacking)', () => {
    expect(validateBatch(makeValidBatch({ day: '2099-12-31' }), fixedNow).ok).toBe(false);
    expect(validateBatch(makeValidBatch({ day: '2027-01-17' }), fixedNow).ok).toBe(false);
    expect(validateBatch(makeValidBatch({ day: '2027-01-12' }), fixedNow).ok).toBe(false);
    expect(validateBatch(makeValidBatch({ day: '2020-01-01' }), fixedNow).ok).toBe(false);
    expect(validateBatch(makeValidBatch({ day: '2027-02-31' }), fixedNow).ok).toBe(false);
  });

  it('rejects unknown keys, disallowed metrics, and prototype-pollution payloads', () => {
    expect(validateBatch({ ...makeValidBatch({ day: '2027-01-15' }), user_id: 'abc' }, fixedNow).ok).toBe(false);
    expect(validateBatch(makeValidBatch({ day: '2027-01-15', actions: { constructor: 1 } }), fixedNow).ok).toBe(false);
    expect(validateBatch(makeValidBatch({ day: '2027-01-15', actions: { toString: 1 } }), fixedNow).ok).toBe(false);
    expect(validateBatch(makeValidBatch({ day: '2027-01-15', themes: { 'Pack 42': 1 } }), fixedNow).ok).toBe(false);
    expect(validateBatch(makeValidBatch({ day: '2027-01-15', refused: { unknownMutation: 1 } }), fixedNow).ok).toBe(false);

    const protoTop = JSON.parse(
      '{"schema_version":1,"day":"2027-01-15","actions":{},"views":{},"themes":{},"refused":{},"__proto__":{"polluted":1}}',
    );
    expect(validateBatch(protoTop, fixedNow).ok).toBe(false);

    const protoNested = JSON.parse(
      '{"schema_version":1,"day":"2027-01-15","actions":{"__proto__":1},"views":{},"themes":{},"refused":{}}',
    );
    expect(validateBatch(protoNested, fixedNow).ok).toBe(false);
  });

  it('rejects invalid counts, schema versions, and non-object inputs', () => {
    for (const badCount of [0, -1, -0, 1.5, 10001, '1', true, null]) {
      expect(
        validateBatch(
          makeValidBatch({
            day: '2027-01-15',
            actions: { fakeTimerStart: badCount as unknown as number },
          }),
          fixedNow,
        ).ok,
      ).toBe(false);
    }
    expect(validateBatch({ ...makeValidBatch({ day: '2027-01-15' }), schema_version: 2 }, fixedNow).ok).toBe(false);
    expect(validateBatch(null, fixedNow).ok).toBe(false);
    expect(validateBatch([], fixedNow).ok).toBe(false);
  });
});

describe('buildDemoSummary & retention', () => {
  it('ignores unknown categories so they do not inflate totals or active_days', () => {
    const summary = buildDemoSummary([
      { day: '2027-01-15', category: 'action', metric: 'fakeTimerStart', count: 2 },
      { day: '2027-01-15', category: 'theme', metric: 'old-glory', count: 3 },
      { day: '2027-01-14', category: 'bogus', metric: 'evil', count: 99 },
    ]);
    expect(summary.active_days).toBe(1);
    expect(summary.total_actions).toBe(2);
    expect(summary.total_themes).toBe(3);
    expect(summary.daily_activity).toEqual([
      { day: '2027-01-15', actions: 2, views: 0, total: 5 },
    ]);
  });

  it('prunes rows strictly older than the 90-day inclusive window', async () => {
    const { db, rows } = makeMockD1();
    const now = new Date('2027-04-01T03:00:00Z');
    const cutoff = cutoffDay(now);
    const expired = utcDayOffset(now, -90);

    rows.set(`${expired}|action|fakeTimerStart`, {
      day: expired,
      category: 'action',
      metric: 'fakeTimerStart',
      count: 5,
    });
    rows.set(`${cutoff}|action|fakeTimerStart`, {
      day: cutoff,
      category: 'action',
      metric: 'fakeTimerStart',
      count: 7,
    });

    await pruneOldRows(db, now);
    expect(rows.has(`${expired}|action|fakeTimerStart`)).toBe(false);
    expect(rows.has(`${cutoff}|action|fakeTimerStart`)).toBe(true);
  });
});

describe('Worker HTTP handlers', () => {
  const ctx = {
    waitUntil: () => {},
    passThroughOnException: () => {},
  } as unknown as ExecutionContext;

  it('accepts POST /v1/events, increments counts, and serves GET/HEAD /data.json', async () => {
    const { db } = makeMockD1();
    const env: Env = { DB: db };

    for (let i = 0; i < 2; i += 1) {
      const res = await worker.fetch(
        new Request('https://demo-stats.trusty-track.com/v1/events', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json; charset=utf-8' },
          body: JSON.stringify(makeValidBatch()),
        }),
        env,
        ctx,
      );
      expect(res.status).toBe(204);
    }

    const dataRes = await worker.fetch(
      new Request('https://demo-stats.trusty-track.com/data.json'),
      env,
      ctx,
    );
    expect(dataRes.status).toBe(200);
    expect(dataRes.headers.get('X-Content-Type-Options')).toBe('nosniff');
    expect(dataRes.headers.get('Cache-Control')).toContain('max-age=120');
    const body = (await dataRes.json()) as ReturnType<typeof buildDemoSummary>;
    expect(body.active_days).toBe(1);
    expect(body.total_actions).toBe(10);
    expect(body.actions.fakeTimerStart).toBe(8);
    expect(body.views.races).toBe(20);
    expect(body.themes['old-glory']).toBe(2);
    expect(body.refused.uploadImage).toBe(4);

    const headRes = await worker.fetch(
      new Request('https://demo-stats.trusty-track.com/data.json', { method: 'HEAD' }),
      env,
      ctx,
    );
    expect(headRes.status).toBe(200);
    expect(await headRes.text()).toBe('');
  });

  it('returns 204 without calling DB.batch on an empty batch', async () => {
    const { db, getBatchCalls } = makeMockD1();
    const res = await worker.fetch(
      new Request('https://demo-stats.trusty-track.com/v1/events', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(
          makeValidBatch({ actions: {}, views: {}, themes: {}, refused: {} }),
        ),
      }),
      { DB: db },
      ctx,
    );
    expect(res.status).toBe(204);
    expect(getBatchCalls()).toBe(0);
  });

  it('enforces Authorization: Bearer token when DEMO_STATS_INGEST_TOKEN is configured', async () => {
    const { db } = makeMockD1();
    const env: Env = { DB: db, DEMO_STATS_INGEST_TOKEN: 'secret-demo-token' };
    const body = JSON.stringify(makeValidBatch());

    const missing = await worker.fetch(
      new Request('https://demo-stats.trusty-track.com/v1/events', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body,
      }),
      env,
      ctx,
    );
    expect(missing.status).toBe(401);

    const wrong = await worker.fetch(
      new Request('https://demo-stats.trusty-track.com/v1/events', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Authorization: 'Bearer wrong-token',
        },
        body,
      }),
      env,
      ctx,
    );
    expect(wrong.status).toBe(401);

    const valid = await worker.fetch(
      new Request('https://demo-stats.trusty-track.com/v1/events', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Authorization: 'Bearer secret-demo-token',
        },
        body,
      }),
      env,
      ctx,
    );
    expect(valid.status).toBe(204);
  });

  it('serves the self-contained dashboard HTML with CSP and valid inline JS', async () => {
    const { db } = makeMockD1();
    const res = await worker.fetch(
      new Request('https://demo-stats.trusty-track.com/'),
      { DB: db },
      ctx,
    );
    expect(res.status).toBe(200);
    expect(res.headers.get('Content-Type')).toContain('text/html');
    expect(res.headers.get('Content-Security-Policy')).toContain("default-src 'none'");
    expect(res.headers.get('Referrer-Policy')).toBe('no-referrer');
    const html = await res.text();
    expect(html).toContain('Public Demo Usage Statistics');
    expect(html).toContain('[hidden] { display: none !important; }');

    // Verify inline script parses cleanly as JS
    const match = DASHBOARD_HTML.match(/<script>([\s\S]*?)<\/script>/);
    expect(match).not.toBeNull();
    expect(() => new Function(match![1])).not.toThrow();
  });

  it('handles /health, OPTIONS, 405 Method Not Allowed, and 404', async () => {
    const { db } = makeMockD1();
    const env: Env = { DB: db };

    const healthGet = await worker.fetch(
      new Request('https://demo-stats.trusty-track.com/health'),
      env,
      ctx,
    );
    expect(healthGet.status).toBe(200);
    expect(await healthGet.json()).toEqual({ status: 'ok' });

    const healthHead = await worker.fetch(
      new Request('https://demo-stats.trusty-track.com/health', { method: 'HEAD' }),
      env,
      ctx,
    );
    expect(healthHead.status).toBe(200);
    expect(await healthHead.text()).toBe('');

    const opt = await worker.fetch(
      new Request('https://demo-stats.trusty-track.com/data.json', { method: 'OPTIONS' }),
      env,
      ctx,
    );
    expect(opt.status).toBe(204);
    expect(opt.headers.get('Access-Control-Allow-Origin')).toBe('*');

    const optUnknown = await worker.fetch(
      new Request('https://demo-stats.trusty-track.com/nope', { method: 'OPTIONS' }),
      env,
      ctx,
    );
    expect(optUnknown.status).toBe(404);

    const optEvents = await worker.fetch(
      new Request('https://demo-stats.trusty-track.com/v1/events', { method: 'OPTIONS' }),
      env,
      ctx,
    );
    expect(optEvents.status).toBe(405);
    expect(optEvents.headers.get('Access-Control-Allow-Origin')).toBeNull();

    const postRoot = await worker.fetch(
      new Request('https://demo-stats.trusty-track.com/', { method: 'POST' }),
      env,
      ctx,
    );
    expect(postRoot.status).toBe(405);
    expect(postRoot.headers.get('Allow')).toContain('GET');

    const getEvents = await worker.fetch(
      new Request('https://demo-stats.trusty-track.com/v1/events'),
      env,
      ctx,
    );
    expect(getEvents.status).toBe(405);
    expect(getEvents.headers.get('Allow')).toContain('POST');

    const notFound = await worker.fetch(
      new Request('https://demo-stats.trusty-track.com/nope'),
      env,
      ctx,
    );
    expect(notFound.status).toBe(404);
  });

  it('rejects streamed oversized body (413), invalid UTF-8 (400), malformed JSON (400), wrong Content-Type (415), and handles D1 errors (500)', async () => {
    const { db } = makeMockD1();
    const env: Env = { DB: db };

    // Stream > 16 KiB without Content-Length header to exercise reader loop
    const stream = new ReadableStream<Uint8Array>({
      start(controller) {
        const chunk = new Uint8Array(4096).fill(0x78);
        for (let i = 0; i < 6; i += 1) controller.enqueue(chunk);
        controller.close();
      },
    });
    const bigStreamReq = new Request('https://demo-stats.trusty-track.com/v1/events', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: stream,
      // @ts-expect-error duplex is required by Node fetch for ReadableStream bodies
      duplex: 'half',
    });
    const big = await worker.fetch(bigStreamReq, env, ctx);
    expect(big.status).toBe(413);

    const badUtf8 = await worker.fetch(
      new Request('https://demo-stats.trusty-track.com/v1/events', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: new Uint8Array([0xff, 0xfe]),
      }),
      env,
      ctx,
    );
    expect(badUtf8.status).toBe(400);

    const badJson = await worker.fetch(
      new Request('https://demo-stats.trusty-track.com/v1/events', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: '{not json',
      }),
      env,
      ctx,
    );
    expect(badJson.status).toBe(400);

    const wrongCt = await worker.fetch(
      new Request('https://demo-stats.trusty-track.com/v1/events', {
        method: 'POST',
        headers: { 'Content-Type': 'text/plain' },
        body: '{}',
      }),
      env,
      ctx,
    );
    expect(wrongCt.status).toBe(415);

    const brokenDb = {
      prepare() {
        return {
          bind() {
            return {
              async all() {
                throw new Error('D1 unavailable');
              },
            };
          },
        };
      },
      async batch() {
        throw new Error('D1 write error');
      },
    } as unknown as D1Database;
    const errGet = await worker.fetch(
      new Request('https://demo-stats.trusty-track.com/data.json'),
      { DB: brokenDb },
      ctx,
    );
    expect(errGet.status).toBe(500);
    expect(await errGet.json()).toEqual({ error: 'Internal server error' });

    const errPost = await worker.fetch(
      new Request('https://demo-stats.trusty-track.com/v1/events', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(makeValidBatch()),
      }),
      { DB: brokenDb },
      ctx,
    );
    expect(errPost.status).toBe(500);
  });

  it('runs scheduled pruning via ctx.waitUntil', async () => {
    const { db } = makeMockD1();
    const waitUntil = vi.fn();
    await worker.scheduled(
      {} as ScheduledController,
      { DB: db },
      { waitUntil, passThroughOnException: () => {} } as unknown as ExecutionContext,
    );
    expect(waitUntil).toHaveBeenCalledTimes(1);
    await waitUntil.mock.calls[0][0];
  });

  it('uses caches.default with normalized URL to avoid repeated D1 scans on /data.json', async () => {
    const { db } = makeMockD1();
    const prepareSpy = vi.spyOn(db, 'prepare');
    const store = new Map<string, Response>();
    const mockCache = {
      async match(req: Request) {
        return store.get(req.url)?.clone();
      },
      async put(req: Request, res: Response) {
        store.set(req.url, res.clone());
      },
    };
    const prevCaches = (globalThis as Record<string, unknown>).caches;
    (globalThis as Record<string, unknown>).caches = { default: mockCache };
    try {
      const waitPromises: Promise<unknown>[] = [];
      const cacheCtx = {
        waitUntil: (p: Promise<unknown>) => waitPromises.push(p),
        passThroughOnException: () => {},
      } as unknown as ExecutionContext;

      const r1 = await worker.fetch(
        new Request('https://demo-stats.trusty-track.com/data.json?bust=1'),
        { DB: db },
        cacheCtx,
      );
      expect(r1.status).toBe(200);
      await Promise.all(waitPromises);
      expect(prepareSpy).toHaveBeenCalledTimes(1);

      // Different query string still hits normalized cache key without touching D1
      const r2 = await worker.fetch(
        new Request('https://demo-stats.trusty-track.com/data.json?bust=2'),
        { DB: db },
        cacheCtx,
      );
      expect(r2.status).toBe(200);
      expect(prepareSpy).toHaveBeenCalledTimes(1);
    } finally {
      if (prevCaches === undefined) {
        delete (globalThis as Record<string, unknown>).caches;
      } else {
        (globalThis as Record<string, unknown>).caches = prevCaches;
      }
    }
  });
});

describe('Allowlist parity with backend Python definitions', () => {
  function extractPythonFrozenset(filePath: string, name: string): Set<string> {
    const src = readFileSync(filePath, 'utf-8');
    const re = new RegExp(`${name}[^=]*=\\s*frozenset\\(\\s*\\{([\\s\\S]*?)\\}\\s*\\)`);
    const match = src.match(re);
    if (!match) throw new Error(`Could not find ${name} in ${filePath}`);
    const uncommented = match[1].replace(/#[^\n]*/g, '');
    return new Set([...uncommented.matchAll(/"([^"]+)"/g)].map((m) => m[1]));
  }

  it('matches backend/domain/demo_stats.py and backend/api/demo_policy.py exactly', () => {
    const repoRoot = resolve(import.meta.dirname, '../../..');
    const demoStatsPy = resolve(repoRoot, 'backend/domain/demo_stats.py');
    const demoPolicyPy = resolve(repoRoot, 'backend/api/demo_policy.py');

    expect(ALLOWED_ACTIONS).toEqual(extractPythonFrozenset(demoStatsPy, 'ALLOWED_ACTIONS'));
    expect(ALLOWED_VIEWS).toEqual(extractPythonFrozenset(demoStatsPy, 'ALLOWED_VIEWS'));
    expect(ALLOWED_THEMES).toEqual(extractPythonFrozenset(demoStatsPy, 'ALLOWED_THEMES'));
    expect(ALLOWED_REFUSED).toEqual(extractPythonFrozenset(demoPolicyPy, 'REFUSED_MUTATIONS'));
  });
});
