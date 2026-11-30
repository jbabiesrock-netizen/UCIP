/* Paper P&L page.
 *
 * Reads pnl.json (which the backend derives from the append-only ledger) and
 * renders it. No frameworks, no build step, no external chart library — the
 * equity curve is inline SVG so the page works offline.
 *
 * Rule followed throughout: if a number is missing, say so. Never show a
 * confident zero where the honest answer is "nothing recorded yet".
 */

const root = document.getElementById("root");

const money = (value, places = 2) => {
  const n = Number(value);
  if (!Number.isFinite(n)) return "—";
  return n.toLocaleString(undefined, {
    minimumFractionDigits: places,
    maximumFractionDigits: places,
  });
};

const signed = (value, places = 2) => {
  const n = Number(value);
  if (!Number.isFinite(n)) return "—";
  const text = money(Math.abs(n), places);
  if (n > 0) return `+${text}`;
  if (n < 0) return `−${text}`;
  return text;
};

const pct = (value, places = 1) => {
  const n = Number(value);
  if (!Number.isFinite(n)) return "—";
  return `${(n * 100).toFixed(places)}%`;
};

const esc = (value) =>
  String(value ?? "").replace(/[&<>"']/g, (ch) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[ch]));

const toneClass = (value) => {
  const n = Number(value);
  if (!Number.isFinite(n) || n === 0) return "muted";
  return n > 0 ? "pos" : "neg";
};

function statCard({ label, value, sub, tone, accent }) {
  return `
    <div class="stat" ${tone ? `data-tone="${tone}"` : ""}
         ${accent ? `style="--accent:${accent}"` : ""}>
      <div class="label">${esc(label)}</div>
      <div class="value">${value}</div>
      ${sub ? `<div class="sub">${sub}</div>` : ""}
    </div>`;
}

/* ---------------------------------------------------------------- chart -- */

function equityChart(curve) {
  if (!curve.length) return "";

  const W = 1000;
  const H = 300;
  const pad = { top: 18, right: 16, bottom: 26, left: 62 };
  const innerW = W - pad.left - pad.right;
  const innerH = H - pad.top - pad.bottom;

  const values = curve.map((p) => Number(p.cumulative));
  const min = Math.min(0, ...values);
  const max = Math.max(0, ...values);
  const span = max - min || 1;

  const x = (i) =>
    pad.left + (curve.length === 1 ? innerW / 2 : (i / (curve.length - 1)) * innerW);
  const y = (v) => pad.top + innerH - ((v - min) / span) * innerH;

  const points = curve.map((p, i) => `${x(i).toFixed(1)},${y(Number(p.cumulative)).toFixed(1)}`);
  const line = `M ${points.join(" L ")}`;
  const baseline = y(0);
  const area =
    `M ${x(0).toFixed(1)},${baseline.toFixed(1)} ` +
    `L ${points.join(" L ")} ` +
    `L ${x(curve.length - 1).toFixed(1)},${baseline.toFixed(1)} Z`;

  const gridCount = 4;
  let grid = "";
  for (let i = 0; i <= gridCount; i += 1) {
    const value = min + (span * i) / gridCount;
    const gy = y(value);
    grid += `<line class="grid-line" x1="${pad.left}" y1="${gy.toFixed(1)}"
                   x2="${W - pad.right}" y2="${gy.toFixed(1)}" />`;
    grid += `<text class="axis-label" x="${pad.left - 10}" y="${(gy + 3).toFixed(1)}"
                   text-anchor="end">${money(value, 0)}</text>`;
  }

  const dots = curve
    .map((p, i) => {
      const v = Number(p.net);
      return `<circle class="dot ${v < 0 ? "loss" : ""}" cx="${x(i).toFixed(1)}"
                      cy="${y(Number(p.cumulative)).toFixed(1)}" r="3.2">
                <title>#${p.index} ${esc(p.strategy)} · net ${signed(p.net)} · total ${signed(p.cumulative)}</title>
              </circle>`;
    })
    .join("");

  const last = curve[curve.length - 1];

  return `
    <div class="panel">
      <div class="panel-head">
        <h2>Equity curve</h2>
        <p>Cumulative net after gas, one point per executed trade</p>
      </div>
      <div class="panel-body">
        <svg class="chart" viewBox="0 0 ${W} ${H}" role="img"
             aria-label="Cumulative net profit across ${curve.length} paper trades">
          <defs>
            <linearGradient id="equityFill" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stop-color="rgba(46,230,155,0.28)" />
              <stop offset="100%" stop-color="rgba(46,230,155,0.01)" />
            </linearGradient>
          </defs>
          ${grid}
          <line class="zero-line" x1="${pad.left}" y1="${baseline.toFixed(1)}"
                x2="${W - pad.right}" y2="${baseline.toFixed(1)}" />
          <path class="area" d="${area}" />
          <path class="line ${Number(last.cumulative) < 0 ? "negative" : ""}" d="${line}" />
          ${dots}
        </svg>
        <div class="chart-legend">
          <span style="--swatch:var(--green)">cumulative net</span>
          <span style="--swatch:var(--red)">losing trade</span>
          <span style="--swatch:var(--muted)">zero line</span>
        </div>
      </div>
    </div>`;
}

/* --------------------------------------------------------------- tables -- */

function strategyTable(rows) {
  if (!rows.length) return "";
  const body = rows
    .map(
      (r) => `
      <tr>
        <td>${esc(r.strategy)}</td>
        <td class="num">${r.trades}</td>
        <td class="num">${r.wins} / ${r.losses}</td>
        <td class="num">${pct(r.win_rate, 0)}</td>
        <td class="num">${money(r.realized_profit)}</td>
        <td class="num">${money(r.gas_paid)}</td>
        <td class="num ${toneClass(r.net_profit)}">${signed(r.net_profit)}</td>
      </tr>`
    )
    .join("");

  return `
    <div class="panel">
      <div class="panel-head">
        <h2>By strategy</h2>
        <p>A strategy with no trades is a strategy you have not tested</p>
      </div>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Strategy</th><th class="num">Trades</th><th class="num">W / L</th>
              <th class="num">Win rate</th><th class="num">Realized</th>
              <th class="num">Gas</th><th class="num">Net</th>
            </tr>
          </thead>
          <tbody>${body}</tbody>
        </table>
      </div>
    </div>`;
}

function dailyTable(rows) {
  if (!rows.length) return "";
  const body = rows
    .slice()
    .reverse()
    .map(
      (r) => `
      <tr>
        <td class="mono">${esc(r.day)}</td>
        <td class="num">${r.trades}</td>
        <td class="num">${r.wins}</td>
        <td class="num ${toneClass(r.net_profit)}">${signed(r.net_profit)}</td>
      </tr>`
    )
    .join("");

  return `
    <div class="panel">
      <div class="panel-head">
        <h2>By day</h2>
        <p>UTC calendar days, newest first</p>
      </div>
      <div class="table-wrap">
        <table>
          <thead>
            <tr><th>Day</th><th class="num">Trades</th><th class="num">Wins</th><th class="num">Net</th></tr>
          </thead>
          <tbody>${body}</tbody>
        </table>
      </div>
    </div>`;
}

function tradeTable(rows) {
  if (!rows.length) return "";
  const body = rows
    .map((t) => {
      const note = t.note ? esc(t.note) : '<span class="muted">—</span>';
      return `
      <tr>
        <td class="mono muted">${esc((t.at || "").replace("T", " ").slice(0, 19))}</td>
        <td>${esc(t.strategy)}</td>
        <td class="mono">${esc(t.symbol)}</td>
        <td class="num">${money(t.expected_profit)}</td>
        <td class="num">${money(t.realized_profit)}</td>
        <td class="num">${money(t.gas_cost)}</td>
        <td class="num ${toneClass(t.net_profit)}">${signed(t.net_profit)}</td>
        <td class="muted">${note}</td>
      </tr>`;
    })
    .join("");

  return `
    <div class="panel">
      <div class="panel-head">
        <h2>Recent trades</h2>
        <p>Newest first. Expected is what the scan claimed; realized is what settlement observed</p>
      </div>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Recorded</th><th>Strategy</th><th>Symbol</th>
              <th class="num">Expected</th><th class="num">Realized</th>
              <th class="num">Gas</th><th class="num">Net</th><th>Note</th>
            </tr>
          </thead>
          <tbody>${body}</tbody>
        </table>
      </div>
    </div>`;
}

/* ---------------------------------------------------------------- render -- */

function renderEmpty() {
  root.innerHTML = `
    <div class="empty" style="margin-top:26px">
      <h2>No paper trades yet</h2>
      <p>
        This page shows nothing until the ledger has something in it, and the
        ledger only fills when a prediction is settled by a later observation.
        That is deliberate: a P&amp;L page that invents numbers is worse than a
        blank one.
      </p>
      <code>python main.py scan --paper &amp;&amp; python main.py paper observe</code>
      <p style="margin-top:14px">
        Want to see it working first? Run the labelled synthetic fixture:
      </p>
      <code>python main.py scan --offline --snapshots-dir data/samples/paper_loop/prediction --paper</code>
      <code>python main.py paper observe --offline --snapshots-dir data/samples/paper_loop/observation</code>
    </div>`;
}

function render(payload) {
  const summary = payload.summary;
  if (!summary || !summary.trades) {
    renderEmpty();
    return;
  }

  const netTone = Number(summary.net_profit) > 0 ? "good"
    : Number(summary.net_profit) < 0 ? "bad" : undefined;
  const overclaim = Number(summary.overclaim);

  const cards = [
    statCard({
      label: "Net after gas",
      value: signed(summary.net_profit),
      sub: `${summary.trades} executed trades`,
      tone: netTone,
      accent: "var(--gold)",
    }),
    statCard({
      label: "Win rate",
      value: pct(summary.win_rate),
      sub: `${summary.wins}W / ${summary.losses}L`,
      tone: summary.win_rate >= 0.55 ? "good" : "warn",
    }),
    statCard({
      label: "Realized",
      value: money(summary.realized_profit),
      sub: `gas ${money(summary.gas_paid)}`,
    }),
    statCard({
      label: "Max drawdown",
      value: pct(summary.max_drawdown, 2),
      sub: payload.drawdown && payload.drawdown.peak !== "0"
        ? `peak ${money(payload.drawdown.peak)}`
        : "no peak yet",
      tone: summary.max_drawdown <= 0.15 ? "good" : "bad",
    }),
    statCard({
      label: "Avg per trade",
      value: signed(summary.average_net),
      sub: `best ${signed(summary.best_trade)} · worst ${signed(summary.worst_trade)}`,
    }),
    statCard({
      label: "Days covered",
      value: String(summary.days_covered),
      sub: "gate wants 14",
      tone: summary.days_covered >= 14 ? "good" : "warn",
    }),
  ].join("");

  const callout = overclaim !== 0
    ? `<div class="callout">
         <span class="tag">Reality check</span>
         <div>
           Scans claimed <strong>${money(summary.expected_profit)}</strong> across these
           trades. Settlement credited <strong>${money(summary.realized_profit)}</strong>.
           The difference is <strong>${signed(overclaim)}</strong>
           ${overclaim > 0
             ? "— the scans were optimistic, which is why nothing is booked until it is observed."
             : "— settlement beat the original claim, which is unusual and worth checking."}
         </div>
       </div>`
    : "";

  const predictions = payload.predictions
    ? `<div class="panel">
         <div class="panel-head">
           <h2>Prediction accuracy</h2>
           <p>How often a scan's claim survived contact with a later block</p>
         </div>
         <div class="panel-body">
           <div class="stats" style="margin:0">
             ${statCard({ label: "Predictions", value: String(payload.predictions.predictions) })}
             ${statCard({ label: "Confirmed", value: String(payload.predictions.confirmed), tone: "good" })}
             ${statCard({ label: "Missed", value: String(payload.predictions.missed), tone: "bad" })}
             ${statCard({ label: "Pending", value: String(payload.predictions.pending), tone: "warn" })}
             ${statCard({
               label: "Hit rate",
               value: payload.predictions.resolved ? pct(payload.predictions.hit_rate) : "—",
               sub: payload.predictions.resolved
                 ? `${payload.predictions.confirmed}/${payload.predictions.resolved} resolved`
                 : "nothing resolved yet",
             })}
           </div>
         </div>
       </div>`
    : "";

  root.innerHTML = `
    <div class="stats">${cards}</div>
    ${callout}
    ${equityChart(payload.equity_curve || [])}
    ${predictions}
    ${strategyTable(payload.by_strategy || [])}
    ${dailyTable(payload.by_day || [])}
    ${tradeTable(payload.recent_trades || [])}`;
}

async function load() {
  try {
    const response = await fetch("pnl.json", { cache: "no-store" });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    render(await response.json());
  } catch (error) {
    root.innerHTML = `
      <div class="empty" style="margin-top:26px">
        <h2>Could not load P&amp;L</h2>
        <p>${esc(error.message)}</p>
        <p>The dashboard backend needs to be running: <code>python main.py dashboard</code></p>
      </div>`;
  }
}

load();
