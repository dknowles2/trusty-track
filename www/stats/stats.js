/**
 * Renders the public Trusty Track Community Usage Statistics dashboard from
 * https://stats.trusty-track.com/data.json (#1540).
 *
 * Uses safe DOM construction (createElement / textContent) rather than
 * innerHTML so untrusted strings can never inject markup.
 */

const DATA_URL = 'https://stats.trusty-track.com/data.json';

const FEATURE_LABELS = {
  audience_displays: 'Audience Displays',
  championship_rounds: 'Championship Rounds',
  operator_pin: 'Operator PIN Enabled',
  judged_awards: 'Judged Awards',
  free_races: 'Free Races',
  instant_replay: 'Instant Replay',
  custom_display_theme: 'Custom Display Theme',
  custom_printables_theme: 'Custom Printables Theme',
  elimination_rounds: 'Elimination Rounds',
  balanced_rounds: 'Balanced Rounds',
  checkin_pin: 'Check-in PIN Enabled',
};

const TIMER_LABELS = {
  microwizard: 'MicroWizard (FastTrack / K)',
  champ: 'The Champ (SmartLine)',
  'champ-srm': 'The Champ (SRM)',
  'fasttrack-p-series': 'FastTrack P-series',
  'derby-magic': 'Derby Magic',
  'derby-magic-9600': 'Derby Magic (9600)',
  newbold: 'NewBold',
  'the-judge': 'The Judge',
  pdt: 'PDT',
  'jit-racemaster': 'JIT RaceMaster',
  derbytimer: 'DerbyTimer',
  'bert-drake': 'Bert Drake',
  'bill-v': 'Bill V',
  manual: 'Manual / No Timer',
  fake: 'Fake Timer Only',
  auto_detect_other: 'Auto-Detect (Other)',
};

const INSTALL_LABELS = {
  mac_app: 'macOS App',
  win_app: 'Windows App',
  pi_image: 'Raspberry Pi',
  docker: 'Docker',
  source: 'From Source',
};

const MONTH_NAMES = [
  ['01', 'Jan'],
  ['02', 'Feb'],
  ['03', 'Mar'],
  ['04', 'Apr'],
  ['05', 'May'],
  ['06', 'Jun'],
  ['07', 'Jul'],
  ['08', 'Aug'],
  ['09', 'Sep'],
  ['10', 'Oct'],
  ['11', 'Nov'],
  ['12', 'Dec'],
];

const WEEKDAY_NAMES = [
  ['monday', 'Mon'],
  ['tuesday', 'Tue'],
  ['wednesday', 'Wed'],
  ['thursday', 'Thu'],
  ['friday', 'Fri'],
  ['saturday', 'Sat'],
  ['sunday', 'Sun'],
];

function isPlainObject(v) {
  return typeof v === 'object' && v !== null && !Array.isArray(v);
}

function safeNonNegNumber(v, fallback = 0) {
  const n = Number(v);
  return Number.isFinite(n) && n >= 0 ? n : fallback;
}

function safePct(v) {
  return Math.max(0, Math.min(100, Math.round(safeNonNegNumber(v, 0))));
}

function labelFor(map, key) {
  return Object.hasOwn(map, key) ? map[key] : key;
}

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = String(text);
  return node;
}

function clear(node) {
  while (node.firstChild) node.removeChild(node.firstChild);
}

function renderVerticalBars(container, items) {
  clear(container);
  const sanitized = items.map((item) => ({
    label: item.label,
    value: safeNonNegNumber(item.value, 0),
  }));
  const total = sanitized.reduce((sum, item) => sum + item.value, 0);
  const max = Math.max(1, ...sanitized.map((item) => item.value));

  for (const item of sanitized) {
    const pct = total > 0 ? Math.round((item.value / total) * 100) : 0;
    const heightPct = total > 0 ? Math.max(4, Math.round((item.value / max) * 100)) : 4;
    const isPeak = total > 0 && item.value === max;

    const col = el('li', 'vbar-col');
    col.appendChild(el('span', 'vbar-pct', `${pct}%`));

    const track = el('div', 'vbar-track');
    track.setAttribute('aria-hidden', 'true');
    const bar = el('div', isPeak ? 'vbar highlight' : 'vbar');
    bar.style.height = `${heightPct}%`;
    bar.title = `${item.label}: ${item.value.toLocaleString()} (${pct}%)`;
    track.appendChild(bar);
    col.appendChild(track);

    col.appendChild(el('span', 'vbar-label', item.label));
    container.appendChild(col);
  }
}

function renderHorizontalBars(container, entries, variantClass) {
  clear(container);
  if (entries.length === 0) {
    container.appendChild(el('p', 'card-foot', 'No data reported yet.'));
    return;
  }
  for (const [label, pct] of entries) {
    const clamped = safePct(pct);
    const row = el('div', 'hbar-row');
    const nameEl = el('span', 'hbar-name', label);
    nameEl.title = label;
    row.appendChild(nameEl);
    const track = el('div', 'hbar-track');
    track.setAttribute('aria-hidden', 'true');
    const fill = el('div', variantClass ? `hbar-fill ${variantClass}` : 'hbar-fill');
    fill.style.width = `${clamped}%`;
    track.appendChild(fill);
    row.appendChild(track);
    row.appendChild(el('span', 'hbar-val', `${clamped}%`));
    container.appendChild(row);
  }
}

function renderFastestTable(tbody, rows) {
  clear(tbody);
  const validRows = Array.isArray(rows)
    ? rows.filter(
        (r) =>
          isPlainObject(r) &&
          Number.isFinite(Number(r.track_length_ft)) &&
          Number.isFinite(Number(r.fastest_time_sec)) &&
          Number.isFinite(Number(r.median_best_time_sec)) &&
          Number.isFinite(Number(r.top_scale_speed_mph)) &&
          Number.isFinite(Number(r.races)),
      )
    : [];

  if (validRows.length === 0) {
    const tr = el('tr');
    const td = el('td', '', 'No hardware-timed runs reported yet.');
    td.colSpan = 5;
    tr.appendChild(td);
    tbody.appendChild(tr);
    return;
  }
  for (const row of validRows) {
    const tr = el('tr');
    const lenTh = el('th');
    lenTh.scope = 'row';
    lenTh.textContent = `${Number(row.track_length_ft)} ft`;
    tr.appendChild(lenTh);
    tr.appendChild(el('td', 'num', `${Number(row.fastest_time_sec).toFixed(3)} s`));
    tr.appendChild(el('td', 'num', `${Number(row.median_best_time_sec).toFixed(3)} s`));
    const speedTd = el('td', 'num');
    speedTd.appendChild(
      el('span', 'speed-pill', `${Number(row.top_scale_speed_mph).toFixed(1)} mph`),
    );
    tr.appendChild(speedTd);
    tr.appendChild(el('td', 'num', Number(row.races).toLocaleString()));
    tbody.appendChild(tr);
  }
}

function renderDashboard(data) {
  if (
    !isPlainObject(data) ||
    typeof data.active_installs !== 'number' ||
    !Number.isFinite(data.active_installs) ||
    data.active_installs < 0
  ) {
    throw new Error('Malformed statistics payload');
  }

  const statusEl = document.getElementById('stats-status');
  const contentEl = document.getElementById('stats-content');
  const updatedEl = document.getElementById('updated-at');

  const generated =
    typeof data.generated_at === 'string' ? new Date(data.generated_at) : null;
  const schemaVer =
    typeof data.schema_version === 'number' && Number.isFinite(data.schema_version)
      ? data.schema_version
      : 1;
  if (updatedEl) {
    updatedEl.textContent =
      generated && !Number.isNaN(generated.getTime())
        ? `Updated ${generated.toLocaleString()} · Schema v${schemaVer}`
        : `Schema v${schemaVer}`;
  }

  if (data.active_installs === 0) {
    statusEl.hidden = false;
    statusEl.role = 'status';
    statusEl.className = 'stats-banner';
    statusEl.textContent =
      'No installs have reported yet. Statistics will appear here once participating Trusty Track installs send their first anonymous snapshot.';
    contentEl.hidden = true;
    return;
  }

  document.getElementById('kpi-installs').textContent =
    data.active_installs.toLocaleString();
  document.getElementById('kpi-window').textContent =
    `Reporting in the last ${safeNonNegNumber(data.window_days, 90)} days`;
  document.getElementById('kpi-races').textContent = safeNonNegNumber(
    data.completed_races,
    0,
  ).toLocaleString();
  document.getElementById('kpi-racers').textContent = safeNonNegNumber(
    data.total_racers,
    0,
  ).toLocaleString();

  const medianRacers =
    typeof data.median_racers_per_race === 'number' &&
    Number.isFinite(data.median_racers_per_race)
      ? data.median_racers_per_race
      : null;
  document.getElementById('kpi-median-racers').textContent =
    medianRacers !== null
      ? `Median ${medianRacers} racers per race`
      : 'No completed races yet';

  const fastestMph = document.getElementById('kpi-fastest-mph');
  const fastestDetail = document.getElementById('kpi-fastest-detail');
  const fo = isPlainObject(data.fastest_overall) ? data.fastest_overall : null;
  if (
    fo &&
    Number.isFinite(Number(fo.scale_speed_mph)) &&
    Number.isFinite(Number(fo.best_time_sec)) &&
    Number.isFinite(Number(fo.track_length_ft))
  ) {
    fastestMph.textContent = `${Number(fo.scale_speed_mph).toFixed(1)} mph`;
    fastestDetail.textContent = `${Number(fo.best_time_sec).toFixed(3)} s on a ${Number(fo.track_length_ft)} ft track`;
  } else {
    fastestMph.textContent = '—';
    fastestDetail.textContent = 'No hardware-timed runs yet';
  }

  renderFastestTable(
    document.getElementById('fastest-tbody'),
    data.fastest_by_track_length,
  );

  const raceSizeTag = document.getElementById('race-size-tag');
  if (raceSizeTag && medianRacers !== null) {
    raceSizeTag.textContent = `Racers per race · Median ${medianRacers}`;
  }

  const sizeBuckets = isPlainObject(data.race_size_buckets) ? data.race_size_buckets : {};
  renderVerticalBars(
    document.getElementById('race-size-chart'),
    ['1-15', '16-30', '31-50', '51-75', '76-100', '100+'].map((label) => ({
      label,
      value: safeNonNegNumber(sizeBuckets[label], 0),
    })),
  );

  const byMonth = isPlainObject(data.races_by_month) ? data.races_by_month : {};
  renderVerticalBars(
    document.getElementById('month-chart'),
    MONTH_NAMES.map(([key, label]) => ({
      label,
      value: safeNonNegNumber(byMonth[key], 0),
    })),
  );

  const byDow = isPlainObject(data.races_by_day_of_week) ? data.races_by_day_of_week : {};
  renderVerticalBars(
    document.getElementById('dow-chart'),
    WEEKDAY_NAMES.map(([key, label]) => ({
      label,
      value: safeNonNegNumber(byDow[key], 0),
    })),
  );

  const featureMap = isPlainObject(data.feature_adoption_pct) ? data.feature_adoption_pct : {};
  const features = Object.entries(featureMap)
    .map(([k, v]) => [labelFor(FEATURE_LABELS, k), safePct(v)])
    .sort((a, b) => b[1] - a[1]);
  renderHorizontalBars(document.getElementById('features-list'), features.slice(0, 8), '');

  const timerMap = isPlainObject(data.timer_breakdown_pct) ? data.timer_breakdown_pct : {};
  const timers = Object.entries(timerMap)
    .map(([k, v]) => [labelFor(TIMER_LABELS, k), safePct(v)])
    .sort((a, b) => b[1] - a[1]);
  renderHorizontalBars(document.getElementById('timers-list'), timers.slice(0, 6), 'gold');

  // Sort lane counts by popularity descending (JS Object.entries orders integer keys ascending).
  const laneMap = isPlainObject(data.lane_count_breakdown_pct) ? data.lane_count_breakdown_pct : {};
  const sortedLanes = Object.entries(laneMap)
    .map(([lanes, pct]) => [lanes, safePct(pct)])
    .sort((a, b) => b[1] - a[1])
    .slice(0, 4);
  const lanesEl = document.getElementById('lanes-chips');
  clear(lanesEl);
  for (const [lanes, pct] of sortedLanes) {
    const chip = el('span', 'mini-chip');
    chip.appendChild(el('strong', '', `${lanes} lanes: `));
    chip.appendChild(document.createTextNode(`${pct}%`));
    lanesEl.appendChild(chip);
  }

  const installMap = isPlainObject(data.install_methods_pct) ? data.install_methods_pct : {};
  const installs = Object.entries(installMap)
    .map(([k, v]) => [labelFor(INSTALL_LABELS, k), safePct(v)])
    .sort((a, b) => b[1] - a[1]);
  renderHorizontalBars(document.getElementById('installs-list'), installs, 'teal');

  const netEl = document.getElementById('network-chips');
  clear(netEl);
  for (const [label, pct] of [
    ['HTTPS: ', safePct(data.https_pct)],
    ['mDNS: ', safePct(data.mdns_pct)],
  ]) {
    const chip = el('span', 'mini-chip');
    chip.appendChild(el('strong', '', label));
    chip.appendChild(document.createTextNode(`${pct}%`));
    netEl.appendChild(chip);
  }

  // Reveal dashboard only after all sections rendered cleanly.
  statusEl.hidden = true;
  contentEl.hidden = false;
}

async function loadStats() {
  const statusEl = document.getElementById('stats-status');
  const contentEl = document.getElementById('stats-content');
  contentEl.hidden = true;
  statusEl.hidden = false;
  statusEl.role = 'status';
  statusEl.className = 'stats-banner';
  statusEl.textContent = 'Loading community statistics…';

  try {
    const response = await fetch(DATA_URL, { headers: { Accept: 'application/json' } });
    if (!response.ok) {
      throw new Error(`HTTP ${response.status}`);
    }
    const data = await response.json();
    renderDashboard(data);
  } catch (err) {
    contentEl.hidden = true;
    clear(statusEl);
    statusEl.hidden = false;
    statusEl.role = 'alert';
    statusEl.className = 'stats-banner error';
    statusEl.appendChild(
      el(
        'span',
        '',
        `Could not load statistics from ${DATA_URL} (${err instanceof Error ? err.message : 'network error'}).`,
      ),
    );
    const retryBtn = el('button', 'stats-btn stats-btn-outline', 'Retry');
    retryBtn.type = 'button';
    retryBtn.addEventListener('click', loadStats);
    statusEl.appendChild(retryBtn);
  }
}

loadStats();
