/**
 * Pure aggregator that turns active install snapshots into the public
 * `data.json` summary (#1540).
 *
 * Publishes aggregated counts, percentages, medians, and bucketed
 * distributions only—never individual per-install rows.
 */

import type { TelemetrySnapshot } from './validate';

export interface FastestByTrackLength {
  track_length_ft: number;
  fastest_time_sec: number;
  median_best_time_sec: number;
  top_scale_speed_mph: number;
  races: number;
}

export interface AggregatedStats {
  schema_version: 1;
  generated_at: string;
  window_days: number;
  active_installs: number;
  completed_races: number;
  total_racers: number;
  median_racers_per_race: number | null;
  fastest_overall: {
    track_length_ft: number;
    best_time_sec: number;
    scale_speed_mph: number;
  } | null;
  fastest_by_track_length: FastestByTrackLength[];
  race_size_buckets: Record<string, number>;
  races_by_month: Record<string, number>;
  races_by_day_of_week: Record<string, number>;
  feature_adoption_pct: Record<string, number>;
  timer_breakdown_pct: Record<string, number>;
  lane_count_breakdown_pct: Record<string, number>;
  install_methods_pct: Record<string, number>;
  https_pct: number;
  mdns_pct: number;
}

const RACE_SIZE_LABELS = ['1-15', '16-30', '31-50', '51-75', '76-100', '100+'] as const;
const MONTH_LABELS = [
  '01',
  '02',
  '03',
  '04',
  '05',
  '06',
  '07',
  '08',
  '09',
  '10',
  '11',
  '12',
] as const;
const WEEKDAY_ORDER = [
  'monday',
  'tuesday',
  'wednesday',
  'thursday',
  'friday',
  'saturday',
  'sunday',
] as const;

const FEATURE_KEYS = [
  'operator_pin',
  'checkin_pin',
  'audience_displays',
  'instant_replay',
  'judged_awards',
  'championship_rounds',
  'elimination_rounds',
  'balanced_rounds',
  'free_races',
  'custom_display_theme',
  'custom_printables_theme',
] as const;

function median(values: number[]): number | null {
  if (values.length === 0) return null;
  const sorted = [...values].sort((a, b) => a - b);
  const mid = Math.floor(sorted.length / 2);
  if (sorted.length % 2 === 1) return sorted[mid];
  return (sorted[mid - 1] + sorted[mid]) / 2;
}

function pct(count: number, total: number): number {
  if (total === 0) return 0;
  return Math.round((count / total) * 100);
}

function bucketRaceSize(racers: number): (typeof RACE_SIZE_LABELS)[number] {
  if (racers <= 15) return '1-15';
  if (racers <= 30) return '16-30';
  if (racers <= 50) return '31-50';
  if (racers <= 75) return '51-75';
  if (racers <= 100) return '76-100';
  return '100+';
}

function timerBucket(timerType: string, timerProfile: string | null): string {
  if (timerType === 'FAKE') return 'fake';
  if (timerType === 'NONE') return 'manual';
  if (timerProfile) return timerProfile;
  return 'auto_detect_other';
}

export function aggregateSnapshots(
  snapshots: readonly TelemetrySnapshot[],
  options: { generatedAt?: string; windowDays?: number } = {},
): AggregatedStats {
  const generatedAt = options.generatedAt ?? new Date().toISOString();
  const windowDays = options.windowDays ?? 90;
  const activeInstalls = snapshots.length;
  let completedRaces = 0;
  let totalRacers = 0;
  const allRacerCounts: number[] = [];

  const raceSizeBuckets: Record<string, number> = Object.fromEntries(
    RACE_SIZE_LABELS.map((k) => [k, 0]),
  );
  const racesByMonth: Record<string, number> = Object.fromEntries(
    MONTH_LABELS.map((m) => [m, 0]),
  );
  const racesByDayOfWeek: Record<string, number> = Object.fromEntries(
    WEEKDAY_ORDER.map((d) => [d, 0]),
  );

  const featureCounts: Record<string, number> = Object.fromEntries(
    FEATURE_KEYS.map((k) => [k, 0]),
  );
  const installMethodCounts = new Map<string, number>();
  const timerCounts = new Map<string, number>();
  const laneCounts = new Map<string, number>();

  let httpsCount = 0;
  let mdnsCount = 0;
  let totalTracks = 0;

  let fastestOverall: AggregatedStats['fastest_overall'] = null;
  const runsByLength = new Map<
    number,
    { times: number[]; topMph: number; fastestTime: number }
  >();

  for (const snap of snapshots) {
    // Platform & install method
    const method = snap.platform.install_method;
    installMethodCounts.set(method, (installMethodCounts.get(method) ?? 0) + 1);
    if (!snap.platform.http_only) httpsCount += 1;
    if (snap.platform.mdns_active) mdnsCount += 1;

    // Tracks
    for (const track of snap.tracks) {
      totalTracks += 1;
      const tKey = timerBucket(track.timer_type, track.timer_profile);
      timerCounts.set(tKey, (timerCounts.get(tKey) ?? 0) + 1);

      const lKey = String(track.lane_count);
      laneCounts.set(lKey, (laneCounts.get(lKey) ?? 0) + 1);
    }

    // Races
    completedRaces += snap.races.count;
    for (const rc of snap.races.racer_counts) {
      totalRacers += rc;
      if (rc > 0) {
        allRacerCounts.push(rc);
        raceSizeBuckets[bucketRaceSize(rc)] += 1;
      }
    }
    for (const ym of snap.races.months) {
      const mm = ym.slice(5, 7);
      if (mm in racesByMonth) {
        racesByMonth[mm] += 1;
      }
    }
    for (const dow of snap.races.days_of_week) {
      if (dow in racesByDayOfWeek) {
        racesByDayOfWeek[dow] += 1;
      }
    }

    // Features
    for (const key of FEATURE_KEYS) {
      if (snap.features[key]) {
        featureCounts[key] += 1;
      }
    }

    // Fastest runs
    for (const run of snap.fastest_runs) {
      const roundedMph = Number(run.scale_speed_mph.toFixed(1));
      const roundedTime = Number(run.best_time_sec.toFixed(4));
      const roundedLen = Number(run.track_length_ft.toFixed(1));
      if (
        fastestOverall === null ||
        roundedMph > fastestOverall.scale_speed_mph ||
        (roundedMph === fastestOverall.scale_speed_mph &&
          roundedTime < fastestOverall.best_time_sec)
      ) {
        fastestOverall = {
          track_length_ft: roundedLen,
          best_time_sec: roundedTime,
          scale_speed_mph: roundedMph,
        };
      }

      const lenKey = Math.round(run.track_length_ft);
      const existing = runsByLength.get(lenKey);
      if (!existing) {
        runsByLength.set(lenKey, {
          times: [run.best_time_sec],
          topMph: run.scale_speed_mph,
          fastestTime: run.best_time_sec,
        });
      } else {
        existing.times.push(run.best_time_sec);
        if (run.scale_speed_mph > existing.topMph) existing.topMph = run.scale_speed_mph;
        if (run.best_time_sec < existing.fastestTime) {
          existing.fastestTime = run.best_time_sec;
        }
      }
    }
  }

  const fastestByTrackLength: FastestByTrackLength[] = [...runsByLength.entries()]
    .sort((a, b) => a[0] - b[0])
    .map(([lengthFt, group]) => ({
      track_length_ft: lengthFt,
      fastest_time_sec: Number(group.fastestTime.toFixed(4)),
      median_best_time_sec: Number((median(group.times) ?? group.fastestTime).toFixed(4)),
      top_scale_speed_mph: Number(group.topMph.toFixed(1)),
      races: group.times.length,
    }));

  const featureAdoptionPct: Record<string, number> = Object.fromEntries(
    FEATURE_KEYS.map((k) => [k, pct(featureCounts[k], activeInstalls)]),
  );

  const timerBreakdownPct: Record<string, number> = Object.fromEntries(
    [...timerCounts.entries()]
      .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
      .map(([k, count]) => [k, pct(count, totalTracks)]),
  );

  const laneCountBreakdownPct: Record<string, number> = Object.fromEntries(
    [...laneCounts.entries()]
      .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
      .map(([k, count]) => [k, pct(count, totalTracks)]),
  );

  const installMethodsPct: Record<string, number> = Object.fromEntries(
    [...installMethodCounts.entries()]
      .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
      .map(([k, count]) => [k, pct(count, activeInstalls)]),
  );

  const medRacers = median(allRacerCounts);

  return {
    schema_version: 1,
    generated_at: generatedAt,
    window_days: windowDays,
    active_installs: activeInstalls,
    completed_races: completedRaces,
    total_racers: totalRacers,
    median_racers_per_race: medRacers === null ? null : Math.round(medRacers),
    fastest_overall: fastestOverall,
    fastest_by_track_length: fastestByTrackLength,
    race_size_buckets: raceSizeBuckets,
    races_by_month: racesByMonth,
    races_by_day_of_week: racesByDayOfWeek,
    feature_adoption_pct: featureAdoptionPct,
    timer_breakdown_pct: timerBreakdownPct,
    lane_count_breakdown_pct: laneCountBreakdownPct,
    install_methods_pct: installMethodsPct,
    https_pct: pct(httpsCount, activeInstalls),
    mdns_pct: pct(mdnsCount, activeInstalls),
  };
}
