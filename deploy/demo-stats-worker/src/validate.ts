/**
 * Strict allowlist validator for public demo usage batches (`demo-stats.trusty-track.com`).
 *
 * Matches `backend/domain/demo_stats.py` and `backend/api/demo_policy.py`
 * exactly, rejecting unknown keys or arbitrary strings.
 */

export const MAX_PAYLOAD_BYTES = 16 * 1024;
export const SCHEMA_VERSION = 1;
export const MAX_COUNT_PER_METRIC = 10000;
export const MAX_PAST_DAYS = 2;
export const MAX_FUTURE_DAYS = 1;

const DAY_RE = /^20\d{2}-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])$/;

export function utcDayOffset(now: Date, deltaDays: number): string {
  return new Date(
    Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate() + deltaDays),
  )
    .toISOString()
    .slice(0, 10);
}

export const ALLOWED_ACTIONS = new Set([
  'prepareHeat',
  'fakeTimerStart',
  'releaseStartGate',
  'updateHeatResult',
  'abortHeat',
  'startFreeRaceHeat',
  'createRace',
  'updateRace',
  'deleteRace',
  'populateRace',
  'createRacer',
  'updateRacer',
  'checkInRacer',
  'bulkCheckIn',
  'bulkAutoNumber',
  'createRound',
  'createRoundWizard',
  'regenerateRound',
  'advanceRound',
  'deleteRound',
  'createAward',
  'updateAward',
  'deleteAward',
  'castVote',
  'assignDisplay',
  'applyScene',
  'applyScenePreset',
  'createScene',
  'setThemes',
  'setDebugMode',
]);

export const ALLOWED_VIEWS = new Set([
  'races',
  'race',
  'heatSession',
  'raceStats',
  'displays',
  'auditLog',
  'freeRaceHeats',
  'initialConfig',
]);

export const ALLOWED_THEMES = new Set([
  'field-uniform',
  'under-the-lights',
  'old-glory',
  'clear-sight',
  'sawdust-and-pine',
  'trail-colors',
  'newsprint',
  'MATCH_APP',
]);

export const ALLOWED_REFUSED = new Set([
  'createInitialConfig',
  'updateInitialConfig',
  'createTrack',
  'updateTrack',
  'uploadImage',
  'bulkAssignPhotos',
  'createPracticeRace',
  'importRacers',
  'confirmGprmImport',
  'confirmDerbynetImport',
]);

export interface DemoBatch {
  schema_version: 1;
  day: string;
  actions: Record<string, number>;
  views: Record<string, number>;
  themes: Record<string, number>;
  refused: Record<string, number>;
}

export type ValidationResult =
  | { ok: true; value: DemoBatch }
  | { ok: false; error: string };

function isPlainObject(v: unknown): v is Record<string, unknown> {
  return typeof v === 'object' && v !== null && !Array.isArray(v);
}

const TOP_KEYS = [
  'schema_version',
  'day',
  'actions',
  'views',
  'themes',
  'refused',
] as const;

function hasExactKeys(obj: Record<string, unknown>, allowed: readonly string[]): boolean {
  const keys = Object.keys(obj);
  if (keys.length !== allowed.length) return false;
  return allowed.every((k) => Object.prototype.hasOwnProperty.call(obj, k));
}

function validateCountMap(
  raw: unknown,
  allowlist: ReadonlySet<string>,
  label: string,
): { ok: true; map: Record<string, number> } | { ok: false; error: string } {
  if (!isPlainObject(raw)) {
    return { ok: false, error: `Invalid ${label} object` };
  }
  const out: Record<string, number> = Object.create(null);
  const entries = Object.entries(raw);
  if (entries.length > allowlist.size) {
    return { ok: false, error: `Too many ${label} entries` };
  }
  for (const [key, val] of entries) {
    if (!allowlist.has(key)) {
      return { ok: false, error: `Disallowed ${label} key` };
    }
    if (
      typeof val !== 'number' ||
      !Number.isInteger(val) ||
      val < 1 ||
      val > MAX_COUNT_PER_METRIC
    ) {
      return { ok: false, error: `Invalid count in ${label}` };
    }
    out[key] = val;
  }
  return { ok: true, map: out };
}

export function validateBatch(raw: unknown, now: Date = new Date()): ValidationResult {
  if (!isPlainObject(raw) || !hasExactKeys(raw, TOP_KEYS)) {
    return { ok: false, error: 'Invalid top-level keys' };
  }
  if (raw.schema_version !== SCHEMA_VERSION) {
    return { ok: false, error: 'Unsupported schema_version' };
  }
  if (typeof raw.day !== 'string' || !DAY_RE.test(raw.day)) {
    return { ok: false, error: 'Invalid day' };
  }
  // Verify calendar validity (e.g. reject 2027-02-31)
  const parsed = new Date(`${raw.day}T00:00:00Z`);
  if (
    Number.isNaN(parsed.getTime()) ||
    parsed.toISOString().slice(0, 10) !== raw.day
  ) {
    return { ok: false, error: 'Invalid calendar day' };
  }
  const minDay = utcDayOffset(now, -MAX_PAST_DAYS);
  const maxDay = utcDayOffset(now, MAX_FUTURE_DAYS);
  if (raw.day < minDay || raw.day > maxDay) {
    return { ok: false, error: 'Day outside allowed window' };
  }

  const actions = validateCountMap(raw.actions, ALLOWED_ACTIONS, 'actions');
  if (!actions.ok) return actions;

  const views = validateCountMap(raw.views, ALLOWED_VIEWS, 'views');
  if (!views.ok) return views;

  const themes = validateCountMap(raw.themes, ALLOWED_THEMES, 'themes');
  if (!themes.ok) return themes;

  const refused = validateCountMap(raw.refused, ALLOWED_REFUSED, 'refused');
  if (!refused.ok) return refused;

  return {
    ok: true,
    value: {
      schema_version: 1,
      day: raw.day,
      actions: actions.map,
      views: views.map,
      themes: themes.map,
      refused: refused.map,
    },
  };
}
