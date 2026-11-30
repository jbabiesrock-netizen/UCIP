/* Liquidation Opportunities — rendering only.
   All scoring happened in Python. This file formats numbers and picks pill
   colours. It never decides whether something is profitable. */

(function () {
  "use strict";

  const $ = (id) => document.getElementById(id);

  function money(value) {
    const n = Number(value);
    if (!isFinite(n)) return "—";
    const sign = n < 0 ? "-" : "";
    const abs = Math.abs(n);
    if (abs >= 1000) {
      return sign + "$" + abs.toLocaleString(undefined, {
        minimumFractionDigits: 2,
        maximumFractionDigits: 2,
      });
    }
    return sign + "$" + abs.toFixed(2);
  }

  function compact(value) {
    const n = Number(value);
    if (!isFinite(n)) return "—";
    if (Math.abs(n) >= 1_000_000) return "$" + (n / 1_000_000).toFixed(2) + "M";
    if (Math.abs(n) >= 1_000) return "$" + (n / 1_000).toFixed(1) + "K";
    return "$" + n.toFixed(0);
  }

  function hfTone(hf) {
    const n = Number(hf);
    if (!isFinite(n)) return "mute";
    if (n < 0.95) return "bad";
    if (n < 1.0) return "warn";
    if (n < 1.1) return "warn";
    return "mute";
  }

  function reasonLabel(reason) {
    switch (reason) {
      case "": return ["profitable", "good"];
      case "healthy": return ["healthy", "mute"];
      case "no_debt": return ["no debt", "mute"];
      case "below_min_net_profit": return ["below min profit", "warn"];
      case "zero_repay": return ["zero repay", "warn"];
      default: return [reason || "—", "mute"];
    }
  }

  function stat(label, value, sub, tone) {
    const box = document.createElement("div");
    box.className = "stat";
    if (tone) box.dataset.tone = tone;

    const l = document.createElement("div");
    l.className = "label";
    l.textContent = label;

    const v = document.createElement("div");
    v.className = "value";
    v.textContent = value;

    box.append(l, v);

    if (sub) {
      const s = document.createElement("div");
      s.className = "sub";
      s.textContent = sub;
      box.appendChild(s);
    }
    return box;
  }

  function renderStats(report) {
    const host = $("stats");
    host.innerHTML = "";
    const counts = report.counts || {};
    const totals = report.totals || {};

    host.appendChild(
      stat("Accounts scored", counts.accounts_scanned ?? 0, "verified positions")
    );
    host.appendChild(
      stat(
        "Liquidatable",
        counts.liquidatable ?? 0,
        "health factor below 1.0",
        (counts.liquidatable ?? 0) > 0 ? "warn" : null
      )
    );
    host.appendChild(
      stat(
        "Profitable after costs",
        counts.profitable ?? 0,
        "bonus − slippage − gas",
        (counts.profitable ?? 0) > 0 ? "good" : null
      )
    );
    host.appendChild(
      stat(
        "Potential net profit",
        money(totals.potential_net_profit_usd ?? 0),
        "if every profitable position were captured",
        (Number(totals.potential_net_profit_usd) || 0) > 0 ? "good" : null
      )
    );
    host.appendChild(
      stat(
        "Capital required",
        money(totals.potential_repay_usd ?? 0),
        "total repay across profitable positions",
        "info"
      )
    );
  }

  // The prediction panel is the honest counterweight to the stats above.
  // The scan reports what it *hoped* to earn; this reports what a later look
  // at the same wallets actually delivered.
  function renderPredictions(predictions) {
    const host = $("predictions");
    if (!host) return;
    host.innerHTML = "";

    if (!predictions || !predictions.predictions) {
      host.hidden = true;
      return;
    }
    host.hidden = false;

    const resolved = predictions.resolved || 0;
    const hitRate = resolved
      ? `${(predictions.hit_rate * 100).toFixed(1)}%`
      : "n/a";
    const gap =
      Number(predictions.expected_net_profit_usd || 0) -
      Number(predictions.realized_gross_usd || 0);

    const header = document.createElement("div");
    header.className = "pred-head";
    header.innerHTML = `
      <h3>Predicted vs actual</h3>
      <p>
        The scan above is a claim. This is the record. A prediction is only
        credited after a later look at the same wallet confirms the
        opportunity still existed &mdash; and it is credited at the profit
        observed then, never the profit hoped for.
      </p>`;

    const row = document.createElement("div");
    row.className = "pred-stats";
    [
      ["Predictions", predictions.predictions, "recorded claims"],
      ["Confirmed", predictions.confirmed, "still real when re-checked", "good"],
      ["Missed", predictions.missed, "gone by the time we looked", "bad"],
      ["Hit rate", hitRate, `of ${resolved} resolved`, resolved ? "info" : null],
      [
        "Expected",
        money(predictions.expected_net_profit_usd || 0),
        "what the scan claimed",
        "mute",
      ],
      [
        "Realized gross",
        money(predictions.realized_gross_usd || 0),
        "what actually held up",
        Number(predictions.realized_gross_usd) > 0 ? "good" : null,
      ],
    ].forEach(([label, value, hint, tone]) => {
      row.appendChild(stat(label, value, hint, tone));
    });

    const note = document.createElement("p");
    note.className = "pred-gap";
    note.textContent =
      gap > 0
        ? `The scan over-claimed by ${money(gap)}. That gap is why predictions are never written straight into profit.`
        : "No over-claim recorded yet.";

    host.appendChild(header);
    host.appendChild(row);
    host.appendChild(note);
  }

  function renderMeta(report, payload) {
    const host = $("meta");
    host.innerHTML = "";
    host.hidden = false;

    const items = [
      ["Block", report.block_number ?? "unknown", true],
      ["Source", report.source ?? "unknown", false],
      ["Generated", (report.generated_at || "").replace("T", " ").slice(0, 19) + " UTC", true],
      ["Reports stored", payload.report_count ?? 0, true],
    ];

    items.forEach(([label, value, mono]) => {
      const span = document.createElement("span");
      span.innerHTML = `${label}: <strong class="${mono ? "mono" : ""}"></strong>`;
      span.querySelector("strong").textContent = String(value);
      host.appendChild(span);
    });
  }

  function renderTable(opportunities) {
    const wrap = document.createElement("div");
    wrap.className = "table-wrap";

    const table = document.createElement("table");
    const thead = document.createElement("thead");
    const headRow = document.createElement("tr");

    const columns = [
      ["Wallet", ""],
      ["Health factor", "num"],
      ["Debt", "num"],
      ["Collateral", "num"],
      ["Close factor", "num"],
      ["Repay", "num"],
      ["Net profit", "num"],
      ["Status", ""],
    ];

    columns.forEach(([label, cls]) => {
      const th = document.createElement("th");
      th.textContent = label;
      if (cls) th.className = cls;
      headRow.appendChild(th);
    });

    thead.appendChild(headRow);
    table.appendChild(thead);

    const tbody = document.createElement("tbody");
    opportunities.forEach((o) => {
      const tr = document.createElement("tr");

      const wallet = document.createElement("td");
      wallet.className = "wallet";
      wallet.textContent = o.wallet
        ? o.wallet.slice(0, 6) + "…" + o.wallet.slice(-4)
        : "—";
      wallet.title = o.wallet || "";
      tr.appendChild(wallet);

      const hf = document.createElement("td");
      hf.className = "num";
      const hfPill = document.createElement("span");
      hfPill.className = "pill " + hfTone(o.health_factor);
      hfPill.textContent = o.health_factor;
      hf.appendChild(hfPill);
      tr.appendChild(hf);

      [["debt_usd"], ["collateral_usd"], ["close_factor"], ["repay_usd"], ["net_profit_usd"]].forEach(
        ([key]) => {
          const td = document.createElement("td");
          td.className = "num";
          if (key === "close_factor") {
            td.textContent = (Number(o[key]) * 100).toFixed(0) + "%";
          } else if (key === "net_profit_usd") {
            const n = Number(o[key]);
            td.textContent = money(n);
            td.style.color = n > 0 ? "var(--green)" : "var(--muted)";
          } else {
            td.textContent = compact(o[key]);
          }
          tr.appendChild(td);
        }
      );

      const status = document.createElement("td");
      const [label, tone] = reasonLabel(o.reason);
      const pill = document.createElement("span");
      pill.className = "pill " + tone;
      pill.textContent = label;
      status.appendChild(pill);
      tr.appendChild(status);

      tbody.appendChild(tr);
    });

    table.appendChild(tbody);
    wrap.appendChild(table);
    return wrap;
  }

  function renderEmpty(payload) {
    const host = $("body");
    host.innerHTML = "";

    const box = document.createElement("div");
    box.className = "empty";

    const h = document.createElement("h2");
    h.textContent = "No scan on disk yet";

    const p = document.createElement("p");
    p.textContent =
      "The opportunities page reads reports written by the scanner. Run a scan and refresh this page — offline mode needs no keys and no network.";

    const code = document.createElement("code");
    code.className = "cmd";
    code.textContent = "python main.py scan --offline";

    box.append(h, p, code);
    host.appendChild(box);

    $("stats").innerHTML = "";
    $("meta").hidden = true;
    $("safety").hidden = true;
    $("source").textContent = payload.directory || "";
  }

  function render(payload) {
    if (payload.error) {
      const host = $("body");
      host.innerHTML = "";
      const box = document.createElement("div");
      box.className = "error";
      box.textContent = payload.error;
      host.appendChild(box);
      return;
    }

    if (!payload.report) {
      renderEmpty(payload);
      return;
    }

    const report = payload.report;
    renderStats(report);
    renderPredictions(payload.predictions);
    renderMeta(report, payload);

    const host = $("body");
    host.innerHTML = "";

    const opportunities = report.opportunities || [];
    if (!opportunities.length) {
      const box = document.createElement("div");
      box.className = "empty";
      box.innerHTML =
        "<h2>Scanned, but nothing to show</h2>" +
        "<p>The last scan covered no accounts. That usually means the snapshot folder was empty.</p>";
      host.appendChild(box);
    } else {
      host.appendChild(renderTable(opportunities));
    }

    const safety = report.safety || {};
    const strip = $("safety");
    strip.hidden = false;
    strip.innerHTML = "";
    const flags = [
      ["read-only", safety.read_only],
      ["no wallet", safety.wallet_used === false],
      ["no private keys", safety.private_keys_used === false],
      ["no transaction sent", safety.transaction_sent === false],
    ];
    flags.forEach(([label, ok]) => {
      if (ok) {
        const span = document.createElement("span");
        span.textContent = label;
        strip.appendChild(span);
      }
    });

    $("source").textContent =
      "Source: " + (payload.directory || "") + " · " + (payload.report_count ?? 0) + " report(s) on disk";
  }

  async function load() {
    try {
      const response = await fetch("opportunities.json", { cache: "no-store" });
      if (!response.ok) throw new Error(`opportunities.json returned ${response.status}`);
      render(await response.json());
    } catch (error) {
      const host = $("body");
      host.innerHTML = "";
      const box = document.createElement("div");
      box.className = "error";
      box.textContent =
        "Could not load the opportunities payload (" +
        error +
        "). Start the server with `python main.py dashboard`.";
      host.appendChild(box);
    }
  }

  load();
})();
