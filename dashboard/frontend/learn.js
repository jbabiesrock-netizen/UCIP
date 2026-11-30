/* Candle Learning Center — rendering.
   Fetches the payload (live API first, static snapshot second) and draws
   each example series as an SVG candlestick chart. No pattern logic lives
   here: the server decides what is a pattern, this file only draws. */

(function () {
  "use strict";

  const SVG_NS = "http://www.w3.org/2000/svg";
  const UP = "#2ee69b";
  const DOWN = "#ff5f6d";
  const FLAT = "#ffc861";

  function el(name, attrs) {
    const node = document.createElementNS(SVG_NS, name);
    for (const key in attrs) {
      node.setAttribute(key, attrs[key]);
    }
    return node;
  }

  /* Draw a candle series into a fixed viewBox. The last candle is the
     pattern bar and gets a soft glow plus a baseline marker. */
  function drawSeries(candles, accent) {
    const width = 300;
    const height = 128;
    const padX = 14;
    const padY = 12;

    const svg = el("svg", {
      viewBox: `0 0 ${width} ${height}`,
      preserveAspectRatio: "none",
      role: "img",
    });

    const highs = candles.map((c) => c.high);
    const lows = candles.map((c) => c.low);
    const top = Math.max(...highs);
    const bottom = Math.min(...lows);
    const span = top - bottom || 1;

    const innerH = height - padY * 2;
    const innerW = width - padX * 2;
    const slot = innerW / candles.length;
    const bodyW = Math.max(4, slot * 0.52);

    const y = (price) => padY + ((top - price) / span) * innerH;

    // faint horizontal guides at the extremes
    [top, bottom].forEach((price) => {
      svg.appendChild(
        el("line", {
          x1: padX,
          x2: width - padX,
          y1: y(price),
          y2: y(price),
          stroke: "rgba(255,255,255,0.06)",
          "stroke-width": 1,
        })
      );
    });

    candles.forEach((candle, index) => {
      const cx = padX + slot * index + slot / 2;
      const isLast = index === candles.length - 1;
      const bullish = candle.close > candle.open;
      const bearish = candle.close < candle.open;
      const color = bullish ? UP : bearish ? DOWN : FLAT;

      if (isLast) {
        const glow = el("rect", {
          x: cx - slot / 2,
          y: 2,
          width: slot,
          height: height - 4,
          rx: 4,
          fill: accent,
          opacity: 0.10,
        });
        svg.appendChild(glow);
      }

      svg.appendChild(
        el("line", {
          x1: cx,
          x2: cx,
          y1: y(candle.high),
          y2: y(candle.low),
          stroke: color,
          "stroke-width": isLast ? 2 : 1.4,
          "stroke-linecap": "round",
          opacity: isLast ? 1 : 0.75,
        })
      );

      const bodyTop = y(Math.max(candle.open, candle.close));
      const bodyBottom = y(Math.min(candle.open, candle.close));
      const bodyHeight = Math.max(2, bodyBottom - bodyTop);

      svg.appendChild(
        el("rect", {
          x: cx - bodyW / 2,
          y: bodyTop,
          width: bodyW,
          height: bodyHeight,
          rx: 1.5,
          fill: color,
          opacity: isLast ? 1 : 0.6,
          stroke: isLast ? accent : "none",
          "stroke-width": isLast ? 1 : 0,
        })
      );
    });

    return svg;
  }

  function buildCard(pattern) {
    const card = document.createElement("article");
    card.className = "card";
    card.dataset.bias = pattern.bias;

    const head = document.createElement("div");
    head.className = "card-head";

    const title = document.createElement("h4");
    title.textContent = pattern.name;

    const pill = document.createElement("span");
    pill.className = "pill";
    pill.textContent = pattern.bias;

    head.append(title, pill);

    const chart = document.createElement("div");
    chart.className = "chart";
    const accent =
      pattern.bias === "bullish"
        ? UP
        : pattern.bias === "bearish"
        ? DOWN
        : FLAT;
    chart.appendChild(drawSeries(pattern.candles, accent));

    const explain = document.createElement("p");
    explain.className = "explain";
    explain.textContent = pattern.explanation;

    const rule = document.createElement("code");
    rule.className = "rule";
    rule.textContent = pattern.rule;

    const foot = document.createElement("div");
    foot.className = "card-foot";
    const dot = document.createElement("span");
    dot.className = "dot";
    const label = document.createElement("span");
    label.textContent = pattern.needs_previous
      ? "two-bar pattern · verified by the signal engine"
      : "single-bar pattern · verified by the signal engine";
    foot.append(dot, label);

    card.append(head, chart, explain, rule, foot);
    return card;
  }

  function render(payload) {
    const grid = document.getElementById("grid");
    const count = document.getElementById("count");
    grid.innerHTML = "";

    payload.patterns.forEach((pattern) => {
      grid.appendChild(buildCard(pattern));
    });

    const bullish = payload.patterns.filter((p) => p.bias === "bullish").length;
    const bearish = payload.patterns.filter((p) => p.bias === "bearish").length;
    count.textContent = `${payload.patterns.length} patterns · ${bullish} bullish · ${bearish} bearish`;

    document.getElementById("stamp").textContent =
      "Detector: signals/patterns.py · examples verified at load";
  }

  function fail(message) {
    const grid = document.getElementById("grid");
    grid.innerHTML = "";
    const box = document.createElement("div");
    box.className = "error";
    box.textContent = message;
    grid.appendChild(box);
    document.getElementById("count").textContent = "unavailable";
  }

  async function load() {
    // One path for both modes: the live server generates this route, and the
    // static snapshot ships it as a real file. No 404 probing in the console.
    try {
      const response = await fetch("learn.json", { cache: "no-store" });
      if (!response.ok) {
        throw new Error(`learn.json returned ${response.status}`);
      }
      render(await response.json());
    } catch (error) {
      fail(
        "Could not load the pattern library (" +
          error +
          "). Start the server with `python main.py dashboard`."
      );
    }
  }

  load();
})();
