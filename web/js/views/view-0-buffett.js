(function (global) {
  "use strict";

  var USMT = (global.USMT = global.USMT || { views: {}, state: {} });

  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined && text !== null) n.textContent = String(text);
    return n;
  }

  function clamp(v, lo, hi) {
    return Math.max(lo, Math.min(hi, v));
  }

  var state = {
    chart: null,
    ctx: null,
    mode: "trend", // "trend" | "abs"
    rangeKey: "all",
    ratioPairs: [],
    rangeCtrl: null
  };

  function renderWidget(container, payload) {
    container.textContent = "";
    var stats = (payload.stats && payload.stats.ratio) || {};
    var sig = payload.signals || {};
    var scissors = sig.scissors || {};
    var z1 = sig.z1_latest || {};
    var trendMeta = sig.trend || {};

    var grid = el("div", "widget-grid-asymm");

    // Left Card: Dual Ruler (Percentile + Trend Deviation Sigma)
    var left = el("div", "widget-card");
    var lHead = el("div", "widget-card-head");
    lHead.appendChild(el("span", "widget-card-title", "原始比值 × 长期趋势偏离双尺仪"));
    var growthPct = USMT.fmt.isFiniteNum(trendMeta.b) ? (trendMeta.b * 100).toFixed(2) + "%/年" : "—";
    lHead.appendChild(el("span", "widget-card-note num", "长期指数斜率 " + growthPct));
    left.appendChild(lHead);

    var rulers = el("div", "buffett-rulers");

    // Ruler 1: Raw Percentile
    var r1 = el("div", "ruler-row");
    var r1Head = el("div", "ruler-head");
    r1Head.appendChild(el("span", "ruler-label", "1989 以来历史分位"));
    r1Head.appendChild(
      el(
        "span",
        "ruler-val num",
        USMT.fmt.pctile(stats.pct) +
          (USMT.fmt.isFiniteNum(stats.z) ? " (" + USMT.fmt.z(stats.z) + ")" : "")
      )
    );
    r1.appendChild(r1Head);
    var pTrack = el("div", "pct-track");
    if (USMT.fmt.isFiniteNum(stats.pct)) {
      var pNeedle = el("div", "meter-needle");
      pNeedle.style.left = clamp(stats.pct, 0, 100).toFixed(1) + "%";
      pTrack.appendChild(pNeedle);
    }
    r1.appendChild(pTrack);
    var pScale = el("div", "meter-scale-labels num");
    pScale.appendChild(el("span", "", "P0 极度低估"));
    pScale.appendChild(el("span", "", "P50 中位"));
    pScale.appendChild(el("span", "", "P100 极度高估"));
    r1.appendChild(pScale);
    rulers.appendChild(r1);

    // Ruler 2: Exponential Trend Deviation (-3σ .. +3σ)
    var r2 = el("div", "ruler-row");
    var r2Head = el("div", "ruler-head");
    r2Head.appendChild(el("span", "ruler-label", "去趋势通道偏离度（相对指数回归线）"));
    var devSigma = sig.trend_dev_sigma;
    r2Head.appendChild(el("span", "ruler-val num", USMT.fmt.z(devSigma)));
    r2.appendChild(r2Head);
    var sTrack = el("div", "sigma-track");
    sTrack.appendChild(el("div", "sigma-zero-tick"));
    if (USMT.fmt.isFiniteNum(devSigma)) {
      var sPos = ((clamp(devSigma, -3, 3) + 3) / 6) * 100;
      var sNeedle = el("div", "meter-needle");
      sNeedle.style.left = sPos.toFixed(1) + "%";
      sTrack.appendChild(sNeedle);
    }
    r2.appendChild(sTrack);
    var sScale = el("div", "meter-scale-labels num");
    sScale.appendChild(el("span", "", "-3σ"));
    sScale.appendChild(el("span", "", "-2σ 世代底"));
    sScale.appendChild(el("span", "", "0σ 趋势"));
    sScale.appendChild(el("span", "", "+2σ 泡沫"));
    sScale.appendChild(el("span", "", "+3σ"));
    r2.appendChild(sScale);
    rulers.appendChild(r2);

    left.appendChild(rulers);
    grid.appendChild(left);

    // Right Card: Cap vs GDP Scissors
    var right = el("div", "widget-card");
    var rHead = el("div", "widget-card-head");
    rHead.appendChild(el("span", "widget-card-title", "市值 vs 名义 GDP 剪刀差"));
    rHead.appendChild(
      el("span", "widget-card-note num", "基准日 " + USMT.fmt.date(scissors.base_date))
    );
    right.appendChild(rHead);

    var mktMult = scissors.mktcap_multiple;
    var gdpMult = scissors.gdp_multiple;
    var maxMult = Math.max(mktMult || 1, gdpMult || 1, 1);

    var scList = el("div", "scissors-list");

    var item1 = el("div", "scissors-item");
    var h1 = el("div", "scissors-head");
    h1.appendChild(el("span", "", "Wilshire 5000 总市值累计倍数"));
    h1.appendChild(el("strong", "num", USMT.fmt.isFiniteNum(mktMult) ? mktMult.toFixed(2) + "×" : "—"));
    item1.appendChild(h1);
    var b1 = el("div", "scissors-bar-bg");
    var f1 = el("div", "scissors-bar-fill scissors-bar-cap");
    f1.style.width = (USMT.fmt.isFiniteNum(mktMult) ? clamp((mktMult / maxMult) * 100, 4, 100) : 0).toFixed(1) + "%";
    b1.appendChild(f1);
    item1.appendChild(b1);
    scList.appendChild(item1);

    var item2 = el("div", "scissors-item");
    var h2 = el("div", "scissors-head");
    h2.appendChild(el("span", "", "美国名义 GDP 累计倍数"));
    h2.appendChild(el("strong", "num", USMT.fmt.isFiniteNum(gdpMult) ? gdpMult.toFixed(2) + "×" : "—"));
    item2.appendChild(h2);
    var b2 = el("div", "scissors-bar-bg");
    var f2 = el("div", "scissors-bar-fill scissors-bar-gdp");
    f2.style.width = (USMT.fmt.isFiniteNum(gdpMult) ? clamp((gdpMult / maxMult) * 100, 4, 100) : 0).toFixed(1) + "%";
    b2.appendChild(f2);
    item2.appendChild(b2);
    scList.appendChild(item2);

    var summary = el("div", "scissors-summary");
    var spreadRatio = USMT.fmt.isFiniteNum(mktMult) && USMT.fmt.isFiniteNum(gdpMult) && gdpMult > 0
      ? (mktMult / gdpMult).toFixed(2) + "×"
      : "—";
    summary.appendChild(el("span", "num", "剪刀差扩张比 " + spreadRatio));
    var z1Txt = USMT.fmt.isFiniteNum(z1.value)
      ? "Fed Z.1 季频口径: " + USMT.fmt.pct(z1.value, 1) + " (" + USMT.fmt.date(z1.date) + ")"
      : "Fed Z.1 季频对照";
    summary.appendChild(el("span", "num", z1Txt));
    scList.appendChild(summary);

    right.appendChild(scList);
    grid.appendChild(right);
    container.appendChild(grid);
  }

  function buildOption(ctx) {
    var payload = ctx.payload;
    var benchmark = ctx.benchmark;
    var manifest = ctx.manifest;
    var opts = ctx.opts;
    var pal = USMT.charts.getPalette();

    var w = (payload.series && payload.series.w) || { dates: [], values: {} };
    var q = (payload.series && payload.series.q) || { dates: [], values: {} };
    var wVals = w.values || {};
    var qVals = q.values || {};
    var sig = payload.signals || {};

    var ratioPairs = USMT.charts.pairs(w.dates, wVals.ratio);
    state.ratioPairs = ratioPairs;

    var firstDate = w.dates.length ? w.dates[0] : null;
    var lastDate = w.dates.length ? w.dates[w.dates.length - 1] : null;
    var initRange = USMT.charts.resolveRange(state.rangeKey, firstDate, lastDate);

    var isTrend = state.mode === "trend";
    var ext = USMT.charts.dataExtent(ratioPairs);
    var yMaxBound = Math.max(Math.ceil((ext.max + 25) / 20) * 20, 240);

    var valueFormatters = {
      "巴菲特指标 (W5000/GDP)": function (v) { return USMT.fmt.pct(v, 1); },
      "Fed Z.1 口径 (季度)": function (v) { return USMT.fmt.pct(v, 1); },
      "长期指数趋势": function (v) { return USMT.fmt.pct(v, 1); },
      "+2σ 泡沫上轨": function (v) { return USMT.fmt.pct(v, 1); },
      "+1σ 通道上沿": function (v) { return USMT.fmt.pct(v, 1); },
      "-1σ 通道下沿": function (v) { return USMT.fmt.pct(v, 1); },
      "-1.5σ 低估轨": function (v) { return USMT.fmt.pct(v, 1); },
      "-2σ 世代大底轨": function (v) { return USMT.fmt.pct(v, 1); },
      "S&P 500": function (v) { return USMT.fmt.num(v, 2); }
    };

    var option = USMT.charts.baseOption({
      grids: [{ left: 58, right: opts.showSpx ? 72 : 28, top: 58, bottom: 68 }],
      dataZoomXAxes: [0],
      maxPoints: w.dates.length,
      startValue: initRange[0],
      endValue: initRange[1],
      valueFormatters: valueFormatters
    });

    option.xAxis = [{
      type: "time",
      boundaryGap: false,
      min: firstDate,
      max: lastDate
    }];

    option.yAxis = [
      {
        type: "value",
        name: "总市值 / GDP (%)",
        nameGap: 12,
        min: 0,
        axisLabel: {
          formatter: function (v) { return v + "%"; }
        }
      }
    ];

    if (opts.showSpx) {
      option.yAxis.push(USMT.charts.spxLogAxis(0, pal));
    }

    var markAreas = USMT.charts.recessionAreas(manifest.recessions, firstDate, lastDate);
    var markLines = [];

    if (!isTrend) {
      var bands = USMT.charts.bandAreas(payload.thresholds, "ratio", { min: 0, max: yMaxBound });
      markAreas = markAreas.concat(bands);
      var absLines = Array.isArray(sig.abs_lines) ? sig.abs_lines : [80, 120, 160, 200];
      var absMeta = {
        80: { label: "80% 显著低估", state: "BOTTOM_BUY" },
        120: { label: "120% 历史中枢", state: "NEUTRAL" },
        160: { label: "160% 估值偏贵", state: "WATCH_ELEVATED" },
        200: { label: "200% 玩火警戒", state: "TOP_ESCAPE" }
      };
      for (var a = 0; a < absLines.length; a++) {
        var lvl = absLines[a];
        var m = absMeta[lvl] || { label: lvl + "%", state: "NEUTRAL" };
        var sc = USMT.charts.stateColors(m.state, pal);
        markLines.push({
          yAxis: lvl,
          lineStyle: { color: sc.fg, type: "dashed", width: 1.2, opacity: 0.78 },
          label: {
            formatter: m.label,
            position: "insideEndTop",
            color: sc.fg,
            fontSize: 10,
            fontWeight: 600,
            backgroundColor: pal.surface,
            padding: [1, 4]
          }
        });
      }
    }

    var pins = opts.showEvents
      ? USMT.charts.eventPins(manifest.events, payload.event_ids, ratioPairs, pal)
      : [];

    var series = [];

    // Primary Buffett series
    series.push({
      name: "巴菲特指标 (W5000/GDP)",
      type: "line",
      yAxisIndex: 0,
      data: ratioPairs,
      showSymbol: false,
      connectNulls: false,
      lineStyle: { color: pal.primary, width: 2.2 },
      itemStyle: { color: pal.primary },
      z: 6,
      markArea: markAreas.length ? { silent: true, data: markAreas } : undefined,
      markLine: markLines.length ? { silent: true, symbol: ["none", "none"], data: markLines } : undefined,
      markPoint: pins.length ? { data: pins } : undefined
    });

    if (isTrend && Array.isArray(wVals.trend)) {
      var trendPairs = USMT.charts.pairs(w.dates, wVals.trend);
      var p2Pairs = USMT.charts.pairs(w.dates, wVals.band_p2);
      var p1Pairs = USMT.charts.pairs(w.dates, wVals.band_p1);
      var m1Pairs = USMT.charts.pairs(w.dates, wVals.band_m1);
      var m2Pairs = USMT.charts.pairs(w.dates, wVals.band_m2);

      // Compute -1.5σ client-side from signals.trend.resid_sd
      var residSd = sig.trend && USMT.fmt.isFiniteNum(sig.trend.resid_sd) ? sig.trend.resid_sd : null;
      var m15Pairs = [];
      var bandDelta1 = [];
      for (var i = 0; i < w.dates.length; i++) {
        var tv = wVals.trend[i];
        var m1v = wVals.band_m1 ? wVals.band_m1[i] : null;
        var p1v = wVals.band_p1 ? wVals.band_p1[i] : null;
        m15Pairs.push([
          w.dates[i],
          residSd !== null && USMT.fmt.isFiniteNum(tv) ? Number((tv * Math.exp(-1.5 * residSd)).toFixed(1)) : null
        ]);
        bandDelta1.push([
          w.dates[i],
          USMT.fmt.isFiniteNum(m1v) && USMT.fmt.isFiniteNum(p1v) ? Number((p1v - m1v).toFixed(2)) : null
        ]);
      }

      // Shaded ±1σ neutral channel via invisible stack
      series.push({
        name: "_band_m1_base",
        type: "line",
        stack: "sigma1",
        data: m1Pairs,
        showSymbol: false,
        silent: true,
        lineStyle: { opacity: 0 },
        areaStyle: { opacity: 0 },
        tooltip: { show: false },
        z: 1
      });
      series.push({
        name: "_band_sigma1_fill",
        type: "line",
        stack: "sigma1",
        data: bandDelta1,
        showSymbol: false,
        silent: true,
        lineStyle: { opacity: 0 },
        areaStyle: { color: pal.state.NEUTRAL.band },
        tooltip: { show: false },
        z: 1
      });

      series.push({
        name: "长期指数趋势",
        type: "line",
        data: trendPairs,
        showSymbol: false,
        lineStyle: { color: pal.textMuted, width: 1.4, type: "dashed" },
        itemStyle: { color: pal.textMuted },
        z: 3
      });
      series.push({
        name: "+2σ 泡沫上轨",
        type: "line",
        data: p2Pairs,
        showSymbol: false,
        lineStyle: { color: pal.state.TOP_ESCAPE.fg, width: 1.3, type: "dashed" },
        itemStyle: { color: pal.state.TOP_ESCAPE.fg },
        z: 3
      });
      series.push({
        name: "+1σ 通道上沿",
        type: "line",
        data: p1Pairs,
        showSymbol: false,
        lineStyle: { color: pal.state.WATCH_ELEVATED.fg, width: 1, type: "dotted" },
        itemStyle: { color: pal.state.WATCH_ELEVATED.fg },
        z: 2
      });
      series.push({
        name: "-1σ 通道下沿",
        type: "line",
        data: m1Pairs,
        showSymbol: false,
        lineStyle: { color: pal.textMuted, width: 1, type: "dotted" },
        itemStyle: { color: pal.textMuted },
        z: 2
      });
      if (residSd !== null) {
        series.push({
          name: "-1.5σ 低估轨",
          type: "line",
          data: m15Pairs,
          showSymbol: false,
          lineStyle: { color: pal.state.BOTTOM_BUY.fg, width: 1.1, type: "dotted" },
          itemStyle: { color: pal.state.BOTTOM_BUY.fg },
          z: 3
        });
      }
      series.push({
        name: "-2σ 世代大底轨",
        type: "line",
        data: m2Pairs,
        showSymbol: false,
        lineStyle: { color: pal.state.BOTTOM_BUY.fg, width: 1.4, type: "dashed" },
        itemStyle: { color: pal.state.BOTTOM_BUY.fg },
        z: 3
      });
    }

    // Secondary dotted series: Fed Z.1 quarterly cross-check
    if (Array.isArray(q.dates) && Array.isArray(qVals.z1_ratio) && q.dates.length) {
      series.push({
        name: "Fed Z.1 口径 (季度)",
        type: "line",
        data: USMT.charts.pairs(q.dates, qVals.z1_ratio),
        showSymbol: false,
        step: false,
        lineStyle: { color: pal.z1, width: 1.5, type: "dotted" },
        itemStyle: { color: pal.z1 },
        z: 4
      });
    }

    if (opts.showSpx) {
      var spx = USMT.charts.spxSeries(benchmark, "w", 1, 0, pal);
      if (spx) series.push(spx);
    }

    option.legend = USMT.charts.makeLegend(
      series
        .map(function (s) { return s.name; })
        .filter(function (nm) { return nm.indexOf("_band_") !== 0; }),
      pal
    );
    option.series = series;
    return option;
  }

  function renderControls(ctx) {
    var wDates = (ctx.payload.series && ctx.payload.series.w && ctx.payload.series.w.dates) || [];
    var firstDate = wDates[0] || null;
    var lastDate = wDates[wDates.length - 1] || null;

    var presets = [
      { key: "all", label: "全部 1989→" },
      { key: "y10", label: "近 10Y" },
      { key: "y5", label: "近 5Y" },
      { key: "dotcom", label: "2000 科网" },
      { key: "gfc", label: "2008 次贷" },
      { key: "covid22", label: "2020-22" }
    ];

    state.rangeCtrl = USMT.charts.renderRangeControls(
      ctx.els.controls,
      presets,
      state.rangeKey,
      function (key) {
        state.rangeKey = key;
        USMT.charts.applyRange(state.chart, key, firstDate, lastDate);
      },
      function (rightGroup) {
        var lbl = el("span", "control-label", "参照体系");
        rightGroup.appendChild(lbl);

        var btnTrend = el("button", "pill-btn" + (state.mode === "trend" ? " is-active" : ""), "趋势通道 (±1σ/±2σ)");
        btnTrend.type = "button";
        var btnAbs = el("button", "pill-btn" + (state.mode === "abs" ? " is-active" : ""), "绝对水位 (80/120/160/200)");
        btnAbs.type = "button";

        function setMode(next) {
          if (state.mode === next) return;
          state.mode = next;
          btnTrend.classList.toggle("is-active", next === "trend");
          btnAbs.classList.toggle("is-active", next === "abs");
          redraw();
        }

        btnTrend.addEventListener("click", function () { setMode("trend"); });
        btnAbs.addEventListener("click", function () { setMode("abs"); });
        rightGroup.appendChild(btnTrend);
        rightGroup.appendChild(btnAbs);
      }
    );
  }

  function redraw() {
    if (!state.chart || state.chart.isDisposed() || !state.ctx) return;
    state.chart.setOption(buildOption(state.ctx), true);
    USMT.charts.bindPinClicks(state.chart);
  }

  USMT.views["0-buffett"] = {
    mount: function (ctx) {
      state.ctx = ctx;
      state.rangeKey = "all";
      ctx.els.chart.classList.remove("chart-tall");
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
      USMT.charts.focusDateOnChart(state.chart, iso, state.ratioPairs, 0);
    },
    unmount: function () {
      if (state.chart && !state.chart.isDisposed()) {
        state.chart.dispose();
      }
      state.chart = null;
      state.ctx = null;
      state.ratioPairs = [];
    }
  };
})(window);
