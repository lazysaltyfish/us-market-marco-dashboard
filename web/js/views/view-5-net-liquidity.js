(function (global) {
  "use strict";

  var USMT = (global.USMT = global.USMT || { views: {}, state: {} });

  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined && text !== null) n.textContent = String(text);
    return n;
  }

  var state = {
    chart: null,
    ctx: null,
    rangeKey: "y2014",
    showPulse: false,
    netliqPairs: []
  };

  // directionSign: +1 for WALCL/NetLiq (up = inject), -1 for TGA/RRP (up = drain!)
  function flowBadge(deltaVal, directionSign) {
    if (!USMT.fmt.isFiniteNum(deltaVal) || Math.abs(deltaVal) < 5) {
      return { text: "平稳", cls: "flow-flat" };
    }
    var netEffect = deltaVal * directionSign;
    if (netEffect > 0) {
      return { text: "注水 ↑", cls: "flow-inject" };
    }
    return { text: "抽水 ↓", cls: "flow-drain" };
  }

  function makeLiqCard(title, subHint, comp, directionSign, isResult, extraLine) {
    var card = el("div", "liq-card" + (isResult ? " liq-card-result" : ""));
    var top = document.createElement("div");
    top.appendChild(el("div", "liq-title", title));
    top.appendChild(el("div", "liq-val num", comp ? USMT.fmt.usdT(comp.latest, 2) : "—"));
    if (subHint) {
      top.appendChild(el("div", "widget-card-note", subHint));
    }
    card.appendChild(top);

    var deltas = el("div", "liq-deltas num");
    var r4 = el("div", "liq-delta-row");
    r4.appendChild(el("span", "", "4W Δ " + (comp ? USMT.fmt.signedUsdB(comp.d4w, 1) : "—")));
    var b4 = flowBadge(comp && comp.d4w, directionSign);
    r4.appendChild(el("span", "flow-tag " + b4.cls, b4.text));
    deltas.appendChild(r4);

    var r13 = el("div", "liq-delta-row");
    r13.appendChild(el("span", "", "13W Δ " + (comp ? USMT.fmt.signedUsdB(comp.d13w, 1) : "—")));
    var b13 = flowBadge(comp && comp.d13w, directionSign);
    r13.appendChild(el("span", "flow-tag " + b13.cls, b13.text));
    deltas.appendChild(r13);

    if (extraLine) {
      deltas.appendChild(el("div", "widget-card-note", extraLine));
    }

    card.appendChild(deltas);
    return card;
  }

  function renderWidget(container, payload) {
    container.textContent = "";
    var sig = payload.signals || {};
    var cd = sig.components_delta || {};
    var rrpPeak = sig.rrp_peak || {};

    var deck = el("div", "liq-deck");

    deck.appendChild(
      makeLiqCard("美联储总资产 WALCL", "扩表注水 / QT 缩表抽水", cd.walcl_b, +1, false, null)
    );
    deck.appendChild(el("div", "liq-op", "−"));

    deck.appendChild(
      makeLiqCard("财政部现金账户 TGA", "TGA ↑ 抽水 · TGA ↓ 注水", cd.tga_b, -1, false, null)
    );
    deck.appendChild(el("div", "liq-op", "−"));

    var rrpNote = USMT.fmt.isFiniteNum(rrpPeak.value)
      ? "历史峰值 " + USMT.fmt.usdT(rrpPeak.value, 2) + " (" + USMT.fmt.month(rrpPeak.date) + ")"
      : null;
    deck.appendChild(
      makeLiqCard("隔夜逆回购 ON RRP", "RRP ↑ 抽水 · RRP ↓ 释放", cd.rrp_b, -1, false, rrpNote)
    );
    deck.appendChild(el("div", "liq-op", "="));

    var yoyLine = USMT.fmt.isFiniteNum(sig.chg_52w)
      ? "52W Δ " + USMT.fmt.signedUsdB(sig.chg_52w, 1) + (USMT.fmt.isFiniteNum(sig.yoy_pct) ? " (" + USMT.fmt.signedPct(sig.yoy_pct, 1) + ")" : "")
      : null;
    deck.appendChild(
      makeLiqCard("美联储净流动性 Net Liquidity", "市场实际基础水源总量", cd.netliq_b, +1, true, yoyLine)
    );

    container.appendChild(deck);
  }

  function toTrillionsPairs(dates, valsB) {
    if (!Array.isArray(dates) || !Array.isArray(valsB)) return [];
    var len = Math.min(dates.length, valsB.length);
    var out = new Array(len);
    for (var i = 0; i < len; i++) {
      var v = valsB[i];
      out[i] = [dates[i], USMT.fmt.isFiniteNum(v) ? Number((v / 1000).toFixed(3)) : null];
    }
    return out;
  }

  function buildOption(ctx) {
    var payload = ctx.payload;
    var benchmark = ctx.benchmark;
    var manifest = ctx.manifest;
    var opts = ctx.opts;
    var pal = USMT.charts.getPalette();

    var w = (payload.series && payload.series.w) || { dates: [], values: {} };
    var vals = w.values || {};

    var netT = toTrillionsPairs(w.dates, vals.netliq_b);
    var walclT = toTrillionsPairs(w.dates, vals.walcl_b);
    var tgaT = toTrillionsPairs(w.dates, vals.tga_b);
    var rrpT = toTrillionsPairs(w.dates, vals.rrp_b);
    state.netliqPairs = netT;

    // Client-side 13W Δ ($B) pulse bars
    var pulse13w = [];
    if (Array.isArray(vals.netliq_b)) {
      for (var i = 0; i < w.dates.length; i++) {
        var cur = vals.netliq_b[i];
        var prev = i >= 13 ? vals.netliq_b[i - 13] : null;
        var diff = USMT.fmt.isFiniteNum(cur) && USMT.fmt.isFiniteNum(prev) ? Number((cur - prev).toFixed(1)) : null;
        pulse13w.push({
          value: [w.dates[i], diff],
          itemStyle: {
            color: diff !== null && diff >= 0 ? pal.state.BOTTOM_BUY.fg : pal.state.TOP_ESCAPE.fg,
            opacity: 0.42
          }
        });
      }
    }

    var firstDate = w.dates[0] || null;
    var lastDate = w.dates[w.dates.length - 1] || null;
    var initRange = USMT.charts.resolveRange(state.rangeKey, firstDate, lastDate);

    var valueFormatters = {
      "美联储净流动性": function (v) { return "$" + Number(v).toFixed(2) + "T"; },
      "13W 流动性脉冲": function (v) { return USMT.fmt.signedUsdB(v, 1); },
      "WALCL 总资产": function (v) { return "$" + Number(v).toFixed(2) + "T"; },
      "TGA 财政部现金": function (v) { return "$" + Number(v).toFixed(2) + "T"; },
      "ON RRP 隔夜逆回购": function (v) { return "$" + Number(v).toFixed(2) + "T"; },
      "S&P 500": function (v) { return USMT.fmt.num(v, 2); }
    };

    var option = USMT.charts.baseOption({
      grids: [
        { left: 58, right: opts.showSpx ? 74 : 44, top: 54, height: "43%" },
        { left: 58, right: opts.showSpx ? 74 : 44, top: "61%", height: "25%" }
      ],
      dataZoomXAxes: [0, 1],
      maxPoints: w.dates.length,
      startValue: initRange[0],
      endValue: initRange[1],
      valueFormatters: valueFormatters
    });

    option.xAxis = [
      { type: "time", gridIndex: 0, boundaryGap: false, min: firstDate, max: lastDate, axisLabel: { show: false } },
      { type: "time", gridIndex: 1, boundaryGap: false, min: firstDate, max: lastDate }
    ];

    option.yAxis = [
      {
        type: "value",
        gridIndex: 0,
        name: "净流动性 ($T)",
        nameGap: 10,
        scale: true,
        axisLabel: { formatter: function (v) { return "$" + v.toFixed(1) + "T"; } }
      },
      {
        type: "value",
        gridIndex: 1,
        name: "三大水池 ($T)",
        nameGap: 10,
        min: 0,
        axisLabel: { formatter: function (v) { return "$" + v.toFixed(1) + "T"; } }
      }
    ];

    var spxAxisIndex = -1;
    if (opts.showSpx) {
      spxAxisIndex = option.yAxis.length;
      option.yAxis.push(USMT.charts.spxLogAxis(0, pal));
    }

    var pulseAxisIndex = -1;
    if (state.showPulse) {
      pulseAxisIndex = option.yAxis.length;
      option.yAxis.push({
        type: "value",
        gridIndex: 0,
        position: "right",
        offset: opts.showSpx ? 52 : 0,
        show: !opts.showSpx,
        splitLine: { show: false },
        name: "13W Δ ($B)",
        axisLabel: { formatter: function (v) { return v + "B"; }, fontSize: 10 }
      });
    }

    var recAreas = USMT.charts.recessionAreas(manifest.recessions, firstDate, lastDate);
    var evPins = opts.showEvents
      ? USMT.charts.eventPins(manifest.events, payload.event_ids, netT, pal)
      : [];

    var series = [
      {
        name: "美联储净流动性",
        type: "line",
        xAxisIndex: 0,
        yAxisIndex: 0,
        data: netT,
        showSymbol: false,
        lineStyle: { color: pal.primary, width: 2.2 },
        itemStyle: { color: pal.primary },
        areaStyle: { color: pal.primaryFill },
        z: 6,
        markArea: recAreas.length ? { silent: true, data: recAreas } : undefined,
        markPoint: evPins.length ? { data: evPins } : undefined
      },
      {
        name: "WALCL 总资产",
        type: "line",
        xAxisIndex: 1,
        yAxisIndex: 1,
        data: walclT,
        showSymbol: false,
        lineStyle: { color: pal.primary, width: 1.7 },
        itemStyle: { color: pal.primary },
        z: 5
      },
      {
        name: "TGA 财政部现金",
        type: "line",
        xAxisIndex: 1,
        yAxisIndex: 1,
        data: tgaT,
        showSymbol: false,
        lineStyle: { color: pal.tertiary, width: 1.5 },
        itemStyle: { color: pal.tertiary },
        areaStyle: { color: pal.state.WATCH_ELEVATED.band },
        z: 4
      },
      {
        name: "ON RRP 隔夜逆回购",
        type: "line",
        xAxisIndex: 1,
        yAxisIndex: 1,
        data: rrpT,
        showSymbol: false,
        lineStyle: { color: pal.secondary, width: 1.6 },
        itemStyle: { color: pal.secondary },
        areaStyle: { color: pal.state.TACTICAL_ARMED.band },
        z: 4
      }
    ];

    if (state.showPulse && pulseAxisIndex >= 0) {
      series.push({
        name: "13W 流动性脉冲",
        type: "bar",
        xAxisIndex: 0,
        yAxisIndex: pulseAxisIndex,
        data: pulse13w,
        barMaxWidth: 5,
        z: 2
      });
    }

    if (opts.showSpx && spxAxisIndex >= 0) {
      var spx = USMT.charts.spxSeries(benchmark, "w", spxAxisIndex, 0, pal, firstDate);
      if (spx) series.push(spx);
    }

    option.series = series;
    return option;
  }

  function renderControls(ctx) {
    var dates = (ctx.payload.series && ctx.payload.series.w && ctx.payload.series.w.dates) || [];
    var firstDate = dates[0] || null;
    var lastDate = dates[dates.length - 1] || null;

    var presets = [
      { key: "y2014", label: "2014→ 现代体制 (默认)" },
      { key: "all", label: "全部 2002-12→" },
      { key: "y5", label: "近 5Y" },
      { key: "y1", label: "近 1Y" },
      { key: "covid22", label: "2020-22 放水/QT" },
      { key: "gfc", label: "2008 QE1" }
    ];

    USMT.charts.renderRangeControls(
      ctx.els.controls,
      presets,
      state.rangeKey,
      function (key) {
        state.rangeKey = key;
        USMT.charts.applyRange(state.chart, key, firstDate, lastDate);
      },
      function (rightGroup) {
        var btnPulse = el("button", "pill-btn" + (state.showPulse ? " is-active" : ""), "叠加 13W Δ 脉冲柱");
        btnPulse.type = "button";
        btnPulse.setAttribute("aria-pressed", String(state.showPulse));
        btnPulse.addEventListener("click", function () {
          state.showPulse = !state.showPulse;
          btnPulse.classList.toggle("is-active", state.showPulse);
          btnPulse.setAttribute("aria-pressed", String(state.showPulse));
          redraw();
        });
        rightGroup.appendChild(btnPulse);
      }
    );
  }

  function redraw() {
    if (!state.chart || state.chart.isDisposed() || !state.ctx) return;
    state.chart.setOption(buildOption(state.ctx), true);
    USMT.charts.bindPinClicks(state.chart);
  }

  USMT.views["5-net-liquidity"] = {
    mount: function (ctx) {
      state.ctx = ctx;
      state.rangeKey = "y2014";
      ctx.els.chart.classList.add("chart-tall");
      renderWidget(ctx.els.widget, ctx.payload);
      renderControls(ctx);
      state.chart = USMT.charts.init(ctx.els.chart, ctx.opts.theme);
      redraw();
    },
    update: function (opts) {
      if (!state.ctx) return;
      state.ctx.opts = opts;
      redraw();
    },
    focusDate: function (iso) {
      USMT.charts.focusDateOnChart(state.chart, iso, state.netliqPairs, 0);
    },
    unmount: function () {
      if (state.chart && !state.chart.isDisposed()) {
        state.chart.dispose();
      }
      state.chart = null;
      state.ctx = null;
      state.netliqPairs = [];
    }
  };
})(window);
