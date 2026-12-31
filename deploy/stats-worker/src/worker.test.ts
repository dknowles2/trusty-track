import { describe, expect, it } from 'vitest';
import { aggregateSnapshots } from './aggregate';
import worker, { recomputeAndStoreAggregate, type Env } from './index';
import { type TelemetrySnapshot, validateSnapshot } from './validate';

function makeValidSnapshot(
  overrides: Partial<TelemetrySnapshot> = {},
): TelemetrySnapshot {
  return {
    schema_version: 1,
    install_id: 'a7f3c912-4b8e-4d1a-9f2c-8e1b0d5a3c74',
    app_version: '1.6.0',
    platform: {
      os: 'darwin',
      arch: 'arm64',
      install_method: 'mac_app',
      http_only: false,
      mdns_active: true,
    },
    tracks: [
      {
        lane_count: 4,
        length_feet: 42,
        timer_type: 'AUTO_DETECT_BACKEND',
        timer_profile: 'microwizard',
        remote_start: false,
      },
    ],
    races: {
      count: 1,
      racer_counts: [38],
      group_counts: [5],
      completed_heats: 38,
      months: ['2026-02'],
      days_of_week: ['saturday'],
      scoring_strategies: ['TIMED'],
      tiebreakers: ['SHARED'],
    },
    features: {
      operator_pin: true,
      checkin_pin: false,
      audience_displays: true,
      instant_replay: false,
      judged_awards: true,
      championship_rounds: true,
      elimination_rounds: false,
      balanced_rounds: false,
      free_races: true,
      custom_display_theme: false,
      custom_printables_theme: false,
    },
    fastest_runs: [
      {
        track_length_ft: 42,
        best_time_sec: 2.891,
        scale_speed_mph: 226.4,
        timer_profile: 'microwizard',
      },
    ],
    ...overrides,
  };
}

/** Minimal in-memory D1 mock supporting the queries used by the Worker. */
function makeMockD1() {
  const snapshots = new Map<string, { updated_at: string; payload_json: string }>();
  const aggregates = new Map<string, { updated_at: string; data_json: string }>();

  const db = {
    prepare(sql: string) {
      let args: unknown[] = [];
      const stmt = {
        bind(...values: unknown[]) {
          args = values;
          return stmt;
        },
        async run() {
          if (sql.includes('INSERT INTO snapshots')) {
            const [id, updatedAt, payload] = args as [string, string, string];
            snapshots.set(id, { updated_at: updatedAt, payload_json: payload });
          } else if (sql.includes('DELETE FROM snapshots')) {
            const [cutoff] = args as [string];
            for (const [id, row] of snapshots.entries()) {
              if (row.updated_at < cutoff) snapshots.delete(id);
            }
          } else if (sql.includes('INSERT INTO aggregates')) {
            const [key, updatedAt, data] = args as [string, string, string];
            aggregates.set(key, { updated_at: updatedAt, data_json: data });
          }
          return { success: true };
        },
        async first<T>() {
          if (sql.includes('FROM aggregates')) {
            const [key] = args as [string];
            const row = aggregates.get(key);
            return (row ? { data_json: row.data_json } : null) as T | null;
          }
          return null;
        },
        async all<T>() {
          if (sql.includes('FROM snapshots')) {
            const [cutoff] = args as [string];
            const results = [...snapshots.values()]
              .filter((r) => r.updated_at >= cutoff)
              .map((r) => ({ payload_json: r.payload_json }));
            return { results } as unknown as D1Result<T>;
          }
          return { results: [] } as unknown as D1Result<T>;
        },
      };
      return stmt;
    },
  } as unknown as D1Database;

  return { db, snapshots, aggregates };
}

describe('validateSnapshot', () => {
  it('accepts a valid allowlisted snapshot', () => {
    const res = validateSnapshot(makeValidSnapshot());
    expect(res.ok).toBe(true);
  });

  it('rejects unknown top-level keys (prevents PII leakage)', () => {
    const res = validateSnapshot({
      ...makeValidSnapshot(),
      organization_name: 'Pack 42',
    });
    expect(res.ok).toBe(false);
  });

  it('rejects non-UUIDv4 install_id and exact YYYY-MM-DD dates', () => {
    expect(
      validateSnapshot(makeValidSnapshot({ install_id: 'not-a-uuid' })).ok,
    ).toBe(false);

    const badDate = makeValidSnapshot();
    badDate.races.months = ['2026-02-14'];
    expect(validateSnapshot(badDate).ok).toBe(false);
  });

  it('accepts CUMULATIVE_TIME and FASTEST_TIME and rejects unknown timer_profile / prototype keys', () => {
    const valid = makeValidSnapshot();
    valid.races.scoring_strategies = ['TIMED', 'CUMULATIVE_TIME', 'FASTEST_TIME'];
    expect(validateSnapshot(valid).ok).toBe(true);

    const protoKey = makeValidSnapshot();
    protoKey.tracks[0].timer_profile = 'constructor';
    expect(validateSnapshot(protoKey).ok).toBe(false);

    const spamProfile = makeValidSnapshot();
    spamProfile.tracks[0].timer_profile = 'Pack42CustomName';
    expect(validateSnapshot(spamProfile).ok).toBe(false);

    const unknownFastest = makeValidSnapshot();
    unknownFastest.fastest_runs[0].timer_profile = 'unknown';
    expect(validateSnapshot(unknownFastest).ok).toBe(true);
  });

  it('rejects out-of-bounds fastest run times', () => {
    const badSpeed = makeValidSnapshot();
    badSpeed.fastest_runs[0].best_time_sec = 0.05;
    expect(validateSnapshot(badSpeed).ok).toBe(false);
  });
});

describe('aggregateSnapshots', () => {
  it('computes KPIs, seasonality, day-of-week, and fastest runs without per-install rows', () => {
    const snap1 = makeValidSnapshot();
    const snap2 = makeValidSnapshot({
      install_id: 'b8f3c912-4b8e-4d1a-9f2c-8e1b0d5a3c75',
      platform: {
        os: 'win32',
        arch: 'amd64',
        install_method: 'win_app',
        http_only: true,
        mdns_active: false,
      },
      races: {
        count: 2,
        racer_counts: [20, 60],
        group_counts: [4, 6],
        completed_heats: 80,
        months: ['2026-01', '2026-02'],
        days_of_week: ['friday', 'saturday'],
        scoring_strategies: ['TIMED'],
        tiebreakers: ['BEST_TIME'],
      },
      fastest_runs: [
        {
          track_length_ft: 42,
          best_time_sec: 3.1,
          scale_speed_mph: 211.1,
          timer_profile: 'champ',
        },
      ],
    });

    const agg = aggregateSnapshots([snap1, snap2], {
      generatedAt: '2026-03-01T00:00:00Z',
    });

    expect(agg.active_installs).toBe(2);
    expect(agg.completed_races).toBe(3);
    expect(agg.total_racers).toBe(118);
    expect(agg.median_racers_per_race).toBe(38);
    expect(agg.fastest_overall?.scale_speed_mph).toBe(226.4);
    expect(agg.fastest_by_track_length).toEqual([
      {
        track_length_ft: 42,
        fastest_time_sec: 2.891,
        median_best_time_sec: 2.9955,
        top_scale_speed_mph: 226.4,
        races: 2,
      },
    ]);
    expect(agg.races_by_month['01']).toBe(1);
    expect(agg.races_by_month['02']).toBe(2);
    expect(agg.races_by_day_of_week.saturday).toBe(2);
    expect(agg.races_by_day_of_week.friday).toBe(1);
    expect(agg.https_pct).toBe(50);
    expect(agg.mdns_pct).toBe(50);
    expect(JSON.stringify(agg)).not.toContain(snap1.install_id);
  });
});

describe('Worker HTTP handlers', () => {
  const ctx = {
    waitUntil: () => {},
    passThroughOnException: () => {},
  } as unknown as ExecutionContext;

  it('accepts POST /v1/report, recomputes, and serves GET /data.json', async () => {
    const { db } = makeMockD1();
    const env: Env = { DB: db };

    const postRes = await worker.fetch(
      new Request('https://stats.trusty-track.com/v1/report', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(makeValidSnapshot()),
      }),
      env,
      ctx,
    );
    expect(postRes.status).toBe(204);

    await recomputeAndStoreAggregate(db);

    const getRes = await worker.fetch(
      new Request('https://stats.trusty-track.com/data.json'),
      env,
      ctx,
    );
    expect(getRes.status).toBe(200);
    expect(getRes.headers.get('Access-Control-Allow-Origin')).toBe('*');
    const body = (await getRes.json()) as { active_installs: number };
    expect(body.active_installs).toBe(1);
  });

  it('rejects oversized payloads with 413 and wrong Content-Type with 415', async () => {
    const { db } = makeMockD1();
    const env: Env = { DB: db };

    const bigRes = await worker.fetch(
      new Request('https://stats.trusty-track.com/v1/report', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: 'x'.repeat(20 * 1024),
      }),
      env,
      ctx,
    );
    expect(bigRes.status).toBe(413);

    const wrongCt = await worker.fetch(
      new Request('https://stats.trusty-track.com/v1/report', {
        method: 'POST',
        headers: { 'Content-Type': 'text/plain; x=application/json' },
        body: '{}',
      }),
      env,
      ctx,
    );
    expect(wrongCt.status).toBe(415);
  });

  it('returns structured JSON 500 with CORS when D1 throws', async () => {
    const brokenDb = {
      prepare() {
        return {
          bind() {
            return {
              async first() {
                throw new Error('D1 unavailable');
              },
            };
          },
        };
      },
    } as unknown as D1Database;

    const res = await worker.fetch(
      new Request('https://stats.trusty-track.com/data.json'),
      { DB: brokenDb },
      ctx,
    );
    expect(res.status).toBe(500);
    expect(res.headers.get('Access-Control-Allow-Origin')).toBe('*');
    expect(await res.json()).toEqual({ error: 'Internal server error' });
  });

  it('redirects GET / to the public dashboard', async () => {
    const { db } = makeMockD1();
    const res = await worker.fetch(
      new Request('https://stats.trusty-track.com/'),
      { DB: db },
      ctx,
    );
    expect(res.status).toBe(302);
    expect(res.headers.get('Location')).toBe('https://trusty-track.com/stats/');
  });
});
