/**
 * Self-contained HTML dashboard served at `https://demo-stats.trusty-track.com/`.
 *
 * Completely separate from real-install stats (`trusty-track.com/stats/`).
 * Zero external CDN dependencies, safe DOM construction (`textContent`),
 * WCAG AA light/dark contrast, and responsive mobile layout.
 */

export const DASHBOARD_HTML = `<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Public Demo Usage Statistics — Trusty Track</title>
  <meta name="description" content="Anonymous usage statistics from the public Trusty Track demo instance, kept separate from real-install community statistics." />
  <style>
    :root {
      --blue: #003F87;
      --blue-lift: #1a5faa;
      --gold: #FCD116;
      --gold-deep: #9e7400;
      --teal: #176676;
      --ink: #16202e;
      --ink-soft: #4a5768;
      --ink-faint: #596778;
      --paper: #ffffff;
      --cream: #FDF8EE;
      --cream-edge: #EFE4CE;
      --rule: #e3e7ee;
      --shadow-sm: 0 1px 2px rgba(16, 32, 56, .06), 0 2px 8px rgba(16, 32, 56, .05);
      --radius: 12px;
    }
    @media (prefers-color-scheme: dark) {
      :root {
        --ink: #e8edf5;
        --ink-soft: #a8b4c4;
        --ink-faint: #95a4b8;
        --paper: #0e141d;
        --cream: #141b26;
        --cream-edge: #232f40;
        --rule: #253141;
        --blue-lift: #4d8fdb;
        --gold-deep: #FCD116;
        --teal: #4db6c7;
        --shadow-sm: 0 1px 2px rgba(0, 0, 0, .4);
      }
    }
    * { box-sizing: border-box; }
    [hidden] { display: none !important; }
    body {
      margin: 0;
      background: var(--cream);
      color: var(--ink);
      font-family: ui-sans-serif, system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif;
      font-variant-numeric: tabular-nums;
      line-height: 1.5;
    }
    .nav {
      background: var(--blue);
      color: #fff;
    }
    .nav-inner {
      max-width: 1140px;
      margin: 0 auto;
      padding: 10px 20px;
      min-height: 54px;
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 8px 16px;
    }
    .brand {
      color: #fff;
      text-decoration: none;
      font-weight: 800;
      font-size: 1.1rem;
      display: inline-flex;
      align-items: center;
      gap: 8px;
    }
    .demo-tag {
      background: var(--gold);
      color: #003F87;
      font-size: 0.7rem;
      font-weight: 800;
      text-transform: uppercase;
      letter-spacing: 0.05em;
      padding: 2px 7px;
      border-radius: 999px;
    }
    .nav-links {
      display: flex;
      flex-wrap: wrap;
      gap: 14px;
      font-size: 0.88rem;
    }
    .nav-links a {
      color: rgba(255, 255, 255, 0.88);
      text-decoration: none;
    }
    .nav-links a:hover { color: #fff; }
    .ribbon { height: 4px; background: linear-gradient(90deg, var(--gold), #E0B800); }
    .wrap { max-width: 1140px; margin: 0 auto; padding: 24px 20px 40px; }
    .hero {
      display: flex;
      flex-wrap: wrap;
      align-items: flex-end;
      justify-content: space-between;
      gap: 14px;
      margin-bottom: 20px;
    }
    h1 {
      margin: 0 0 6px;
      font-size: clamp(1.6rem, 3vw, 2.1rem);
      color: var(--blue);
    }
    @media (prefers-color-scheme: dark) { h1 { color: var(--gold); } }
    .lead { margin: 0 0 8px; color: var(--ink-soft); font-size: 0.95rem; }
    .meta { display: flex; flex-wrap: wrap; gap: 10px; font-size: 0.8rem; color: var(--ink-faint); align-items: center; }
    .badge {
      background: #e8f5e9;
      color: #2e7d32;
      border: 1px solid #c8e6c9;
      border-radius: 999px;
      padding: 2px 10px;
      font-weight: 600;
    }
    @media (prefers-color-scheme: dark) {
      .badge { background: rgba(46, 125, 50, .22); color: #9be7a0; border-color: rgba(155, 231, 160, .35); }
    }
    .actions { display: flex; flex-wrap: wrap; gap: 10px; }
    .btn {
      display: inline-flex;
      align-items: center;
      padding: 8px 14px;
      border-radius: 8px;
      font-size: 0.86rem;
      font-weight: 600;
      text-decoration: none;
      cursor: pointer;
    }
    .btn-primary { background: var(--blue); color: #fff; border: 1px solid var(--blue); }
    .btn-outline { background: var(--paper); color: var(--blue-lift); border: 1px solid var(--rule); }
    .banner {
      background: var(--paper);
      border: 1px solid var(--cream-edge);
      border-radius: var(--radius);
      padding: 16px 18px;
      margin-bottom: 18px;
      color: var(--ink-soft);
      box-shadow: var(--shadow-sm);
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
    }
    .banner.error { border-color: #ef9a9a; color: #b71c1c; }
    @media (prefers-color-scheme: dark) {
      .banner.error { background: rgba(198, 40, 40, .18); border-color: rgba(242, 139, 130, .45); color: #f8b4ae; }
    }
    .kpi-grid {
      display: grid;
      grid-template-columns: repeat(4, minmax(0, 1fr));
      gap: 14px;
      margin-bottom: 18px;
    }
    .card {
      background: var(--paper);
      border: 1px solid var(--cream-edge);
      border-radius: var(--radius);
      padding: 16px 18px;
      box-shadow: var(--shadow-sm);
    }
    .kpi-label {
      font-size: 0.72rem;
      font-weight: 700;
      text-transform: uppercase;
      letter-spacing: 0.05em;
      color: var(--ink-faint);
      margin-bottom: 4px;
    }
    .kpi-val {
      font-size: 1.9rem;
      font-weight: 800;
      color: var(--blue);
      line-height: 1.1;
    }
    @media (prefers-color-scheme: dark) { .kpi-val { color: var(--gold); } }
    .kpi-sub { font-size: 0.8rem; color: var(--ink-soft); margin-top: 4px; }
    .card-head {
      display: flex;
      flex-wrap: wrap;
      align-items: baseline;
      justify-content: space-between;
      gap: 4px 8px;
      margin-bottom: 12px;
    }
    h2 { margin: 0; font-size: 1.04rem; }
    .tag { font-size: 0.78rem; color: var(--ink-faint); }
    .chart-scroll { overflow-x: auto; -webkit-overflow-scrolling: touch; }
    .vbar-chart {
      display: flex;
      align-items: stretch;
      justify-content: space-between;
      gap: 6px;
      height: 150px;
      padding: 8px 4px 0;
      margin: 0;
      list-style: none;
    }
    .vbar-col { flex: 1; display: flex; flex-direction: column; align-items: center; min-width: 36px; }
    .vbar-pct { font-size: 0.7rem; line-height: 1.2; font-weight: 700; color: var(--ink-soft); margin-bottom: 4px; }
    .vbar-track { flex: 1 1 auto; width: 100%; display: flex; align-items: flex-end; justify-content: center; min-height: 0; }
    .vbar { width: 100%; max-width: 36px; background: var(--blue); border-radius: 5px 5px 2px 2px; min-height: 3px; }
    @media (prefers-color-scheme: dark) { .vbar { background: var(--blue-lift); } }
    .vbar-label { margin-top: 5px; font-size: 0.7rem; line-height: 1.2; color: var(--ink-soft); font-weight: 600; white-space: nowrap; }
    .grid-2 { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px; margin-top: 18px; }
    .hbar-list { display: flex; flex-direction: column; gap: 8px; }
    .hbar-row { display: grid; grid-template-columns: minmax(0, 1fr) 90px minmax(56px, auto); align-items: center; gap: 10px; font-size: 0.84rem; }
    .hbar-name { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    .hbar-track { height: 9px; background: var(--rule); border-radius: 999px; overflow: hidden; }
    .hbar-fill { height: 100%; background: var(--blue); border-radius: 999px; }
    .hbar-fill.gold { background: var(--gold-deep); }
    .hbar-fill.teal { background: var(--teal); }
    @media (prefers-color-scheme: dark) { .hbar-fill { background: var(--blue-lift); } }
    .hbar-val { text-align: right; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 0.78rem; color: var(--ink-soft); font-weight: 600; }
    footer {
      margin-top: 22px;
      padding-top: 14px;
      border-top: 1px solid var(--cream-edge);
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      gap: 10px;
      font-size: 0.8rem;
      color: var(--ink-faint);
    }
    footer a { color: var(--blue-lift); }
    @media (max-width: 820px) {
      .kpi-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
      .grid-2 { grid-template-columns: 1fr; }
    }
    @media (max-width: 480px) { .kpi-grid { grid-template-columns: 1fr; } }
  </style>
</head>
<body>
  <header class="nav">
    <div class="nav-inner">
      <a class="brand" href="/">
        <span>Trusty Track</span>
        <span class="demo-tag">Demo Stats</span>
      </a>
      <nav class="nav-links" aria-label="Primary">
        <a href="https://demo.trusty-track.com">Live Demo</a>
        <a href="https://trusty-track.com/stats/">Real-Install Stats</a>
        <a href="https://trusty-track.com/docs/">Docs</a>
      </nav>
    </div>
  </header>
  <div class="ribbon" aria-hidden="true"></div>

  <main class="wrap">
    <section class="hero">
      <div>
        <h1>Public Demo Usage Statistics</h1>
        <p class="lead">
          Anonymous daily activity from <strong>demo.trusty-track.com</strong> — completely separate from real-install statistics.
        </p>
        <div class="meta">
          <span class="badge">Zero PII · No cookies · No IPs</span>
          <span id="updated-at">Loading…</span>
        </div>
      </div>
      <div class="actions">
        <a class="btn btn-primary" href="/data.json">↓ Raw data (data.json)</a>
        <a class="btn btn-outline" href="https://trusty-track.com/stats/">Real-install stats →</a>
      </div>
    </section>

    <div id="status" class="banner" role="status" aria-live="polite">Loading demo statistics…</div>

    <div id="content" hidden>
      <section class="kpi-grid" aria-label="Summary metrics">
        <article class="card">
          <div class="kpi-label">Active Demo Days</div>
          <div class="kpi-val" id="kpi-days">—</div>
          <div class="kpi-sub" id="kpi-window">Last 90 days</div>
        </article>
        <article class="card">
          <div class="kpi-label">Interactive Actions</div>
          <div class="kpi-val" id="kpi-actions">—</div>
          <div class="kpi-sub">Heats, schedules, check-ins, races</div>
        </article>
        <article class="card">
          <div class="kpi-label">Views Loaded</div>
          <div class="kpi-val" id="kpi-views">—</div>
          <div class="kpi-sub">Pages &amp; panels explored</div>
        </article>
        <article class="card">
          <div class="kpi-label">Themes Tried</div>
          <div class="kpi-val" id="kpi-themes">—</div>
          <div class="kpi-sub" id="kpi-refused-sub">Restricted clicks: 0</div>
        </article>
      </section>

      <section class="card">
        <div class="card-head">
          <h2>Daily Demo Activity</h2>
          <span class="tag">Last 14 active days (all recorded events)</span>
        </div>
        <div class="chart-scroll">
          <ul id="daily-chart" class="vbar-chart" aria-label="Daily demo activity"></ul>
        </div>
      </section>

      <section class="grid-2">
        <article class="card">
          <div class="card-head">
            <h2>Top Actions Tried</h2>
            <span class="tag">Top 10 allowed mutations</span>
          </div>
          <div id="actions-list" class="hbar-list"></div>
        </article>

        <article class="card">
          <div class="card-head">
            <h2>Views Explored</h2>
            <span class="tag">Root queries</span>
          </div>
          <div id="views-list" class="hbar-list"></div>
        </article>

        <article class="card">
          <div class="card-head">
            <h2>Themes Tried</h2>
            <span class="tag">Display &amp; printables</span>
          </div>
          <div id="themes-list" class="hbar-list"></div>
        </article>

        <article class="card">
          <div class="card-head">
            <h2>Demo-Restricted Actions Clicked</h2>
            <span class="tag">Blocked by demo policy</span>
          </div>
          <div id="refused-list" class="hbar-list"></div>
        </article>
      </section>
    </div>

    <footer>
      <span>Source: <a href="/data.json"><code>https://demo-stats.trusty-track.com/data.json</code></a></span>
      <a href="https://trusty-track.com/">trusty-track.com</a>
    </footer>
  </main>

  <script>
    function el(tag, cls, text) {
      const n = document.createElement(tag);
      if (cls) n.className = cls;
      if (text !== undefined) n.textContent = String(text);
      return n;
    }
    function clear(n) { while (n.firstChild) n.removeChild(n.firstChild); }
    function safeNum(v) { const n = Number(v); return Number.isFinite(n) && n >= 0 ? n : 0; }

    function renderBars(container, obj, variant) {
      clear(container);
      const entries = Object.entries(obj && typeof obj === 'object' && !Array.isArray(obj) ? obj : {})
        .map(([k, v]) => [k, safeNum(v)])
        .filter(([, v]) => v > 0)
        .sort((a, b) => b[1] - a[1])
        .slice(0, 10);
      if (entries.length === 0) {
        container.appendChild(el('p', 'tag', 'No events recorded yet.'));
        return;
      }
      const max = Math.max(1, entries[0][1]);
      for (const [name, count] of entries) {
        const row = el('div', 'hbar-row');
        const label = el('span', 'hbar-name', name);
        label.title = name;
        row.appendChild(label);
        const track = el('div', 'hbar-track');
        track.setAttribute('aria-hidden', 'true');
        const fill = el('div', variant ? 'hbar-fill ' + variant : 'hbar-fill');
        fill.style.width = Math.max(4, Math.round((count / max) * 100)) + '%';
        track.appendChild(fill);
        row.appendChild(track);
        row.appendChild(el('span', 'hbar-val', count.toLocaleString()));
        container.appendChild(row);
      }
    }

    function renderDaily(container, rows) {
      clear(container);
      const items = (Array.isArray(rows) ? rows : [])
        .filter((r) => r && typeof r === 'object')
        .slice(-14);
      if (items.length === 0) {
        container.appendChild(el('li', 'tag', 'No daily activity yet.'));
        return;
      }
      const max = Math.max(1, ...items.map((r) => safeNum(r.total)));
      for (const r of items) {
        const total = safeNum(r.total);
        const col = el('li', 'vbar-col');
        col.appendChild(el('span', 'vbar-pct', total.toLocaleString()));
        const track = el('div', 'vbar-track');
        track.setAttribute('aria-hidden', 'true');
        const bar = el('div', 'vbar');
        bar.style.height = Math.max(4, Math.round((total / max) * 100)) + '%';
        bar.title = String(r.day) + ': ' + total.toLocaleString();
        track.appendChild(bar);
        col.appendChild(track);
        col.appendChild(el('span', 'vbar-label', String(r.day || '').slice(5)));
        container.appendChild(col);
      }
    }

    async function load() {
      const status = document.getElementById('status');
      const content = document.getElementById('content');
      content.hidden = true;
      status.hidden = false;
      status.setAttribute('role', 'status');
      status.className = 'banner';
      status.textContent = 'Loading demo statistics…';
      try {
        const res = await fetch('/data.json', { headers: { Accept: 'application/json' } });
        if (!res.ok) throw new Error('HTTP ' + res.status);
        const data = await res.json();
        if (!data || typeof data !== 'object' || Array.isArray(data)) {
          throw new Error('Malformed payload');
        }
        const gen = typeof data.generated_at === 'string' ? new Date(data.generated_at) : null;
        document.getElementById('updated-at').textContent =
          gen && !Number.isNaN(gen.getTime()) ? 'Updated ' + gen.toLocaleString() : 'Live';
        const totalEvents = safeNum(data.total_actions) + safeNum(data.total_views) + safeNum(data.total_themes) + safeNum(data.total_refused);
        if (totalEvents === 0) {
          status.textContent = 'No demo activity has been reported yet. Visit demo.trusty-track.com to generate activity.';
          return;
        }
        document.getElementById('kpi-days').textContent = safeNum(data.active_days).toLocaleString();
        document.getElementById('kpi-window').textContent = 'Last ' + safeNum(data.window_days || 90) + ' days';
        document.getElementById('kpi-actions').textContent = safeNum(data.total_actions).toLocaleString();
        document.getElementById('kpi-views').textContent = safeNum(data.total_views).toLocaleString();
        document.getElementById('kpi-themes').textContent = safeNum(data.total_themes).toLocaleString();
        document.getElementById('kpi-refused-sub').textContent = 'Restricted clicks: ' + safeNum(data.total_refused).toLocaleString();
        renderDaily(document.getElementById('daily-chart'), data.daily_activity);
        renderBars(document.getElementById('actions-list'), data.actions, '');
        renderBars(document.getElementById('views-list'), data.views, 'teal');
        renderBars(document.getElementById('themes-list'), data.themes, 'gold');
        renderBars(document.getElementById('refused-list'), data.refused, '');
        status.hidden = true;
        content.hidden = false;
      } catch (err) {
        content.hidden = true;
        document.getElementById('updated-at').textContent = 'Unavailable';
        clear(status);
        status.hidden = false;
        status.setAttribute('role', 'alert');
        status.className = 'banner error';
        status.appendChild(el('span', '', 'Could not load demo statistics (' + (err instanceof Error ? err.message : 'network error') + ').'));
        const btn = el('button', 'btn btn-outline', 'Retry');
        btn.type = 'button';
        btn.addEventListener('click', load);
        status.appendChild(btn);
      }
    }
    load();
  </script>
</body>
</html>
`;
