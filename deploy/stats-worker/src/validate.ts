/**
 * Strict allowlist validator for Trusty Track anonymous usage snapshots (#1540).
 *
 * Rejects any unknown top-level or nested keys so PII can never be accepted
 * even from a buggy or modified client.
 */

export const MAX_PAYLOAD_BYTES = 16 * 1024;
export const SCHEMA_VERSION = 1;

const UUID_V4_RE =
  /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
const YEAR_MONTH_RE = /^20\d{2}-(0[1-9]|1[0-2])$/;
const VERSION_RE = /^[0-9A-Za-z._+-]{1,40}$/;
const SIMPLE_TOKEN_RE = /^[a-z0-9._-]{1,40}$/i;

export const ALLOWED_INSTALL_METHODS = new Set([
  'mac_app',
  'win_app',
  'pi_image',
  'docker',
  'source',
]);

export const ALLOWED_TIMER_TYPES = new Set([
  'FAKE',
  'AUTO_DETECT_BACKEND',
  'AUTO_DETECT_PROXY',
  'NONE',
]);

export const ALLOWED_WEEKDAYS = new Set([
  'monday',
  'tuesday',
  'wednesday',
  'thursday',
  'friday',
  'saturday',
  'sunday',
]);

export const ALLOWED_SCORING_STRATEGIES = new Set([
  'TIMED',
  'POINTS',
  'CUMULATIVE_TIME',
  'FASTEST_TIME',
]);

export const ALLOWED_TIMER_PROFILES = new Set([
  'microwizard',
  'newbold',
  'jit-racemaster',
  'derbytimer',
  'bert-drake',
  'pdt',
  'the-judge',
  'champ',
  'champ-srm',
  'derby-magic',
  'derby-magic-9600',
  'fasttrack-p-series',
  'bill-v',
]);
export const ALLOWED_TIEBREAKERS = new Set([
  'SHARED',
  'BEST_TIME',
  'TOTAL_TIME',
  'COUNTBACK',
  'HEAD_TO_HEAD',
]);

export interface TrackSnapshot {
  lane_count: number;
  length_feet: number | null;
  timer_type: string;
  timer_profile: string | null;
  remote_start: boolean;
}

export interface RacesSnapshot {
  count: number;
  racer_counts: number[];
  group_counts: number[];
  completed_heats: number;
  months: string[];
  days_of_week: string[];
  scoring_strategies: string[];
  tiebreakers: string[];
}

export interface FeaturesSnapshot {
  operator_pin: boolean;
  checkin_pin: boolean;
  audience_displays: boolean;
  instant_replay: boolean;
  judged_awards: boolean;
  championship_rounds: boolean;
  elimination_rounds: boolean;
  balanced_rounds: boolean;
  free_races: boolean;
  custom_display_theme: boolean;
  custom_printables_theme: boolean;
}

export interface FastestRunSnapshot {
  track_length_ft: number;
  best_time_sec: number;
  scale_speed_mph: number;
  timer_profile: string;
}

export interface TelemetrySnapshot {
  schema_version: 1;
  install_id: string;
  app_version: string;
  platform: {
    os: string;
    arch: string;
    install_method: string;
    http_only: boolean;
    mdns_active: boolean;
  };
  tracks: TrackSnapshot[];
  races: RacesSnapshot;
  features: FeaturesSnapshot;
  fastest_runs: FastestRunSnapshot[];
}

export type ValidationResult =
  | { ok: true; value: TelemetrySnapshot }
  | { ok: false; error: string };

function isPlainObject(v: unknown): v is Record<string, unknown> {
  return typeof v === 'object' && v !== null && !Array.isArray(v);
}

function hasExactKeys(obj: Record<string, unknown>, allowed: readonly string[]): boolean {
  const keys = Object.keys(obj);
  if (keys.length !== allowed.length) return false;
  return allowed.every((k) => Object.prototype.hasOwnProperty.call(obj, k));
}

function isFiniteInt(v: unknown, min: number, max: number): v is number {
  return typeof v === 'number' && Number.isInteger(v) && v >= min && v <= max;
}

function isFiniteNum(v: unknown, min: number, max: number): v is number {
  return typeof v === 'number' && Number.isFinite(v) && v >= min && v <= max;
}

const TOP_KEYS = [
  'schema_version',
  'install_id',
  'app_version',
  'platform',
  'tracks',
  'races',
  'features',
  'fastest_runs',
] as const;

const PLATFORM_KEYS = ['os', 'arch', 'install_method', 'http_only', 'mdns_active'] as const;
const TRACK_KEYS = [
  'lane_count',
  'length_feet',
  'timer_type',
  'timer_profile',
  'remote_start',
] as const;
const RACES_KEYS = [
  'count',
  'racer_counts',
  'group_counts',
  'completed_heats',
  'months',
  'days_of_week',
  'scoring_strategies',
  'tiebreakers',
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
const FASTEST_KEYS = [
  'track_length_ft',
  'best_time_sec',
  'scale_speed_mph',
  'timer_profile',
] as const;

export function validateSnapshot(raw: unknown): ValidationResult {
  if (!isPlainObject(raw) || !hasExactKeys(raw, TOP_KEYS)) {
    return { ok: false, error: 'Invalid top-level keys' };
  }

  if (raw.schema_version !== SCHEMA_VERSION) {
    return { ok: false, error: 'Unsupported schema_version' };
  }

  if (typeof raw.install_id !== 'string' || !UUID_V4_RE.test(raw.install_id)) {
    return { ok: false, error: 'Invalid install_id' };
  }

  if (typeof raw.app_version !== 'string' || !VERSION_RE.test(raw.app_version)) {
    return { ok: false, error: 'Invalid app_version' };
  }

  // platform
  if (!isPlainObject(raw.platform) || !hasExactKeys(raw.platform, PLATFORM_KEYS)) {
    return { ok: false, error: 'Invalid platform object' };
  }
  const plat = raw.platform;
  if (
    typeof plat.os !== 'string' ||
    !SIMPLE_TOKEN_RE.test(plat.os) ||
    typeof plat.arch !== 'string' ||
    !SIMPLE_TOKEN_RE.test(plat.arch) ||
    typeof plat.install_method !== 'string' ||
    !ALLOWED_INSTALL_METHODS.has(plat.install_method) ||
    typeof plat.http_only !== 'boolean' ||
    typeof plat.mdns_active !== 'boolean'
  ) {
    return { ok: false, error: 'Invalid platform field values' };
  }

  // tracks
  if (!Array.isArray(raw.tracks) || raw.tracks.length > 20) {
    return { ok: false, error: 'Invalid tracks array' };
  }
  for (const t of raw.tracks) {
    if (!isPlainObject(t) || !hasExactKeys(t, TRACK_KEYS)) {
      return { ok: false, error: 'Invalid track entry keys' };
    }
    if (
      !isFiniteInt(t.lane_count, 1, 16) ||
      !(t.length_feet === null || isFiniteNum(t.length_feet, 1, 500)) ||
      typeof t.timer_type !== 'string' ||
      !ALLOWED_TIMER_TYPES.has(t.timer_type) ||
      !(
        t.timer_profile === null ||
        (typeof t.timer_profile === 'string' &&
          ALLOWED_TIMER_PROFILES.has(t.timer_profile))
      ) ||
      typeof t.remote_start !== 'boolean'
    ) {
      return { ok: false, error: 'Invalid track entry values' };
    }
  }

  // races
  if (!isPlainObject(raw.races) || !hasExactKeys(raw.races, RACES_KEYS)) {
    return { ok: false, error: 'Invalid races object' };
  }
  const r = raw.races;
  if (
    !isFiniteInt(r.count, 0, 500) ||
    !isFiniteInt(r.completed_heats, 0, 500000) ||
    !Array.isArray(r.racer_counts) ||
    r.racer_counts.length > 500 ||
    !r.racer_counts.every((n) => isFiniteInt(n, 0, 10000)) ||
    !Array.isArray(r.group_counts) ||
    r.group_counts.length > 500 ||
    !r.group_counts.every((n) => isFiniteInt(n, 0, 500)) ||
    !Array.isArray(r.months) ||
    r.months.length > 500 ||
    !r.months.every((m) => typeof m === 'string' && YEAR_MONTH_RE.test(m)) ||
    !Array.isArray(r.days_of_week) ||
    r.days_of_week.length > 500 ||
    !r.days_of_week.every((d) => typeof d === 'string' && ALLOWED_WEEKDAYS.has(d)) ||
    !Array.isArray(r.scoring_strategies) ||
    r.scoring_strategies.length > 10 ||
    !r.scoring_strategies.every(
      (s) => typeof s === 'string' && ALLOWED_SCORING_STRATEGIES.has(s),
    ) ||
    !Array.isArray(r.tiebreakers) ||
    r.tiebreakers.length > 10 ||
    !r.tiebreakers.every((tb) => typeof tb === 'string' && ALLOWED_TIEBREAKERS.has(tb))
  ) {
    return { ok: false, error: 'Invalid races field values' };
  }

  // features
  if (!isPlainObject(raw.features) || !hasExactKeys(raw.features, FEATURE_KEYS)) {
    return { ok: false, error: 'Invalid features object' };
  }
  for (const key of FEATURE_KEYS) {
    if (typeof raw.features[key] !== 'boolean') {
      return { ok: false, error: `Invalid feature flag: ${key}` };
    }
  }

  // fastest_runs
  if (!Array.isArray(raw.fastest_runs) || raw.fastest_runs.length > 500) {
    return { ok: false, error: 'Invalid fastest_runs array' };
  }
  for (const run of raw.fastest_runs) {
    if (!isPlainObject(run) || !hasExactKeys(run, FASTEST_KEYS)) {
      return { ok: false, error: 'Invalid fastest_runs entry keys' };
    }
    if (
      !isFiniteNum(run.track_length_ft, 10, 150) ||
      !isFiniteNum(run.best_time_sec, 0.5, 30) ||
      !isFiniteNum(run.scale_speed_mph, 20, 500) ||
      typeof run.timer_profile !== 'string' ||
      (run.timer_profile !== 'unknown' &&
        !ALLOWED_TIMER_PROFILES.has(run.timer_profile))
    ) {
      return { ok: false, error: 'Invalid fastest_runs entry values' };
    }
  }

  return { ok: true, value: raw as unknown as TelemetrySnapshot };
}
