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

  // Piecewise linear map matching the 4 visual spectrum segments: 22% | 24% | 24% | 30%
  function oasToSpectrumPct(v) {
    if (!USMT.fmt.isFiniteNum(v)) return 0;
    if (v <= 2.0) return 0;
    if (v <= 3.5) return ((v - 2.0) / 1.5) * 22;
    if (v <= 5.5) return 22 + ((v - 3.5) / 2.0) * 24;
    if (v <= 8.0) return 46 + ((v - 5.5) / 2.5) * 24;
    return 70 + clamp((v - 8.0) / 14.0, 0, 1) * 30;
  }

  function bucketLabel(b) {
    if (!b) return "";
    if (b.label) return b.label;
    if (b.from === null || b.from === undefined) return "<" + b.to + "%";
    if (b.to === null || b.to === undefined) return "≥" + b.from + "%";
    return b.from + "–" + b.to + "%";
  }

  var state = {
    chart: null,
    ctx: null,
    rangeKey: "all",
    oasPairs: [],
    isNarrow: false,
    resizeHandler: null
  };

  function renderWidget(container, payload) {
    container.textContent = "";
    var stats = (payload.stats && payload.stats.oas) || {};
    var sig = payload.signals || {};
    var regime = payload.regime || {};

    var grid = el("div", "widget-grid-asymm");

    // Left Card: 4-Segment Non-Linear Credit Stress Spectrum
    var left = el("div", "widget-card");
    var lHead = el("div", "widget-card-head");
    lHead.appendChild(el("span", "widget-card-title", "非线性信用压力光谱尺 (ICE BofA HY OAS)"));
    var statMeta = [];
    if (USMT.fmt.isFiniteNum(stats.mean)) statMeta.push("均值 " + USMT.fmt.pct(stats.mean, 2));
    if (USMT.fmt.isFiniteNum(sig.line_2sd)) statMeta.push("+2σ " + USMT.fmt.pct(sig.line_2sd, 2));
    lHead.appendChild(el("span", "widget-card-note num", statMeta.join(" · ")));
    left.appendChild(lHead);

    var specWrap = el("div", "oas-spectrum-wrap");
    var bar = el("div", "oas-spectrum-bar");
    bar.appendChild(el("div", "oas-seg oas-seg-complacent", "<3.5% 自满"));
    bar.appendChild(el("div", "oas-seg oas-seg-normal", "3.5–5.5% 常态"));
    bar.appendChild(el("div", "oas-seg oas-seg-stress", "5.5–8.0% 承压"));
    bar.appendChild(el("div", "oas-seg oas-seg-crisis", ">8.0% 恐慌黄金坑"));
    specWrap.appendChild(bar);

    if (USMT.fmt.isFiniteNum(stats.current)) {
      var needle = el("div", "oas-needle");
      needle.style.left = clamp(oasToSpectrumPct(stats.current), 1, 99).toFixed(1) + "%";
      needle.title = "当前 OAS: " + USMT.fmt.pct(stats.current, 2);
      specWrap.appendChild(needle);
    }

    var labels = el("div", "meter-scale-labels num");
    labels.appendChild(el("span", "", "2.0%"));
    labels.appendChild(el("span", "", "3.5%"));
    labels.appendChild(el("span", "", "5.5%"));
    labels.appendChild(el("span", "", "8.0%"));
    labels.appendChild(el("span", "", "22% 历史极值"));
    specWrap.appendChild(labels);
    left.appendChild(specWrap);
    grid.appendChild(left);

    // Right Card: 20D / 60D Right-Side Turn Radar
    var right = el("div", "widget-card");
    var rHead = el("div", "widget-card-head");
    rHead.appendChild(el("span", "widget-card-title", "20日 / 60日右侧拐头雷达"));
    var rCode = regime.code || "NORMAL";
    var radarState = "平稳监控";
    if (rCode === "CRISIS_TURN") radarState = "● 危机拐头确认";
    else if (rCode === "CRISIS") radarState = "◎ 走阔中·勿接飞刀";
    else if (rCode === "STRESS") radarState = "◆ 信用紧缩承压";
    else if (rCode === "COMPLACENT") radarState = "◆ 利差极低缺乏保护";
    rHead.appendChild(el("span", "widget-card-note", radarState));
    right.appendChild(rHead);

    var radarGrid = el("div", "oas-radar-grid");

    var m1 = el("div", "metric-chip");
    m1.appendChild(el("span", "metric-chip-label", "近 20 交易日变化"));
    m1.appendChild(el("span", "metric-chip-val num", USMT.fmt.signedBps(sig.chg_20d)));
    m1.appendChild(el("span", "metric-chip-sub num", "近 60 日 " + USMT.fmt.signedBps(sig.chg_60d)));
    radarGrid.appendChild(m1);

    var m2 = el("div", "metric-chip");
    m2.appendChild(el("span", "metric-chip-label", "较近 60 日高点回落"));
    var off60 = sig.off_high_60d;
    var offText = !USMT.fmt.isFiniteNum(off60)
      ? "—"
      : off60 <= 0.005
        ? "0 bps (60日高位)"
        : "-" + USMT.fmt.bps(off60);
    m2.appendChild(el("span", "metric-chip-val num", offText));
    m2.appendChild(el("span", "metric-chip-sub num", "60日高点 " + USMT.fmt.pct(sig.high_60d, 2)));
    radarGrid.appendChild(m2);

    var m3 = el("div", "metric-chip");
    m3.appendChild(el("span", "metric-chip-label", "右侧拐头规则"));
    m3.appendChild(el("span", "metric-chip-val num", "≥8% 后回落 150bp"));
    var epCount = Array.isArray(sig.episodes) ? sig.episodes.length : 0;
    m3.appendChild(el("span", "metric-chip-sub num", "1996 以来共触发 " + epCount + " 轮"));
    radarGrid.appendChild(m3);

    right.appendChild(radarGrid);
    grid.appendChild(right);
    container.appendChild(grid);
  }

  function buildOption(ctx) {
    var payload = ctx.payload;
    var benchmark = ctx.benchmark;
    var manifest = ctx.manifest;
    var opts = ctx.opts;
    var pal = USMT.charts.getPalette();

    var d = (payload.series && payload.series.d) || { dates: [], values: {} };
    var vals = d.values || {};
    var stats = (payload.stats && payload.stats.oas) || {};
    var sig = payload.signals || {};

    var oasPairs = USMT.charts.pairs(d.dates, vals.oas);
    state.oasPairs = oasPairs;

    var firstDate = d.dates[0] || null;
    var lastDate = d.dates[d.dates.length - 1] || null;
    var initRange = USMT.charts.resolveRange(state.rangeKey, firstDate, lastDate);

    var narrow = ctx.els.chart.clientWidth > 0 && ctx.els.chart.clientWidth < 768;
    state.isNarrow = narrow;
    ctx.els.chart.classList.toggle("chart-tall", narrow);

    var grids = narrow
      ? [
          { left: 48, right: opts.showSpx ? 60 : 18, top: 50, height: "37%" },
          { left: 64, right: 24, top: "63%", bottom: 42 }
        ]
      : [
          { left: 54, right: opts.showSpx ? "30%" : "25%", top: 54, bottom: 68 },
          { left: "78%", right: 24, top: 54, bottom: 68 }
        ];

    var dist = sig.distribution || {};
    var buckets = Array.isArray(dist.buckets) ? dist.buckets : [];
    var curBucket = typeof dist.current_bucket === "number" ? dist.current_bucket : -1;

    var bucketCats = [];
    var bucketBars = [];
    var regimeFg = USMT.charts.stateColors(payload.regime && payload.regime.state, pal).fg;

    for (var b = 0; b < buckets.length; b++) {
      var bk = buckets[b];
      bucketCats.push(bucketLabel(bk));
      var isCur = b === curBucket;
      bucketBars.push({
        value: bk.pct,
        _days: bk.days,
        _isCur: isCur,
        itemStyle: {
          color: isCur ? regimeFg : pal.borderStrong,
          borderRadius: [0, 4, 4, 0]
        },
        label: {
          show: true,
          position: "right",
          formatter: isCur ? bk.pct.toFixed(1) + "% ◀当前" : bk.pct.toFixed(1) + "%",
          color: isCur ? regimeFg : pal.textMuted,
          fontFamily: pal.fontMono,
          fontSize: 10,
          fontWeight: isCur ? 700 : 400
        }
      });
    }

    var baseFormatter = USMT.charts.defaultTooltipFormatter({
      "高收益债 OAS": function (v) { return USMT.fmt.pct(v, 2) + " (" + USMT.fmt.bps(v) + ")"; },
      "S&P 500": function (v) { return USMT.fmt.num(v, 2); }
    });

    var option = USMT.charts.baseOption({
      grids: grids,
      dataZoomXAxes: [0],
      maxPoints: d.dates.length,
      startValue: initRange[0],
      endValue: initRange[1],
      tooltipFormatter: function (params) {
        if (Array.isArray(params) && params.length && params[0].seriesName === "历史分布占比") {
          var p0 = params[0];
          var days = p0.data && p0.data._days !== undefined ? p0.data._days : "";
          return (
            '<div style="font-size:12px;">' +
              "<strong>OAS 区间 " + USMT.charts.escapeHtml(p0.name) + "</strong><br>" +
              "历史交易日占比: <strong class=\"num\">" + Number(p0.value).toFixed(1) + "%</strong>" +
              (days !== "" ? " (" + USMT.charts.escapeHtml(days) + " 天)" : "") +
            "</div>"
          );
        }
        return baseFormatter(params);
      }
    });

    if (narrow && option.dataZoom && option.dataZoom[1]) {
      delete option.dataZoom[1].bottom;
      option.dataZoom[1].top = "51%";
      option.dataZoom[1].height = 20;
    }

    option.axisPointer = {
      link: [],
      lineStyle: { color: pal.crosshair, type: "dashed", width: 1 }
    };

    option.xAxis = [
      {
        type: "time",
        gridIndex: 0,
        boundaryGap: false,
        min: firstDate,
        max: lastDate
      },
      {
        type: "value",
        gridIndex: 1,
        name: "分布天数占比 (%)",
        nameLocation: "middle",
        nameGap: 24,
        max: function (v) { return Math.ceil((v.max + 10) / 10) * 10; },
        axisLabel: { formatter: function (v) { return v + "%"; }, fontSize: 10 }
      }
    ];

    option.yAxis = [
      {
        type: "value",
        gridIndex: 0,
        name: "HY OAS (%)",
        nameGap: 10,
        min: 0,
        axisLabel: { formatter: function (v) { return v + "%"; } }
      },
      {
        type: "category",
        gridIndex: 1,
        data: bucketCats,
        axisLine: { lineStyle: { color: pal.borderStrong } },
        axisTick: { show: false },
        splitLine: { show: false },
        axisLabel: { color: pal.textSecondary, fontFamily: pal.fontMono, fontSize: 10 }
      }
    ];

    var spxAxisIndex = -1;
    if (opts.showSpx) {
      spxAxisIndex = option.yAxis.length;
      option.yAxis.push(USMT.charts.spxLogAxis(0, pal));
    }

    var oasExt = USMT.charts.dataExtent(oasPairs);
    var bandBounds = { min: 0, max: Math.max(Math.ceil(oasExt.max) + 2, 23) };
    var areas = USMT.charts.bandAreas(payload.thresholds, "oas", bandBounds)
      .concat(USMT.charts.recessionAreas(manifest.recessions, firstDate, lastDate));

    var markLines = [];
    if (USMT.fmt.isFiniteNum(stats.mean)) {
      markLines.push({
        yAxis: stats.mean,
        lineStyle: { color: pal.textMuted, type: "dashed", width: 1.1 },
        label: { formatter: "均值 " + stats.mean.toFixed(2) + "%", position: "insideEndTop", color: pal.textMuted, fontSize: 10 }
      });
      if (USMT.fmt.isFiniteNum(stats.std)) {
        var line1sd = Number((stats.mean + stats.std).toFixed(2));
        markLines.push({
          yAxis: line1sd,
          lineStyle: { color: pal.state.WATCH_ELEVATED.fg, type: "dotted", width: 1.1 },
          label: { formatter: "+1σ " + line1sd.toFixed(2) + "%", position: "insideEndTop", color: pal.state.WATCH_ELEVATED.fg, fontSize: 10 }
        });
      }
    }
    var line2sd = USMT.fmt.isFiniteNum(sig.line_2sd)
      ? sig.line_2sd
      : (USMT.fmt.isFiniteNum(stats.mean) && USMT.fmt.isFiniteNum(stats.std) ? stats.mean + 2 * stats.std : null);
    if (USMT.fmt.isFiniteNum(line2sd)) {
      markLines.push({
        yAxis: Number(line2sd.toFixed(2)),
        lineStyle: { color: pal.state.BOTTOM_BUY.fg, type: "dashed", width: 1.3 },
        label: { formatter: "均值+2σ " + line2sd.toFixed(2) + "%", position: "insideEndTop", color: pal.state.BOTTOM_BUY.fg, fontSize: 10, fontWeight: 700 }
      });
    }

    // Crisis turn-down markers ↑
    var turnPins = [];
    var eps = Array.isArray(sig.episodes) ? sig.episodes : [];
    for (var e = 0; e < eps.length; e++) {
      var ep = eps[e];
      if (!ep || !ep.turn_date || !USMT.fmt.isFiniteNum(ep.turn_value)) continue;
      turnPins.push({
        name: "危机拐头买点",
        coord: [ep.turn_date, ep.turn_value],
        symbol: "arrow",
        symbolSize: 12,
        itemStyle: { color: pal.state.BOTTOM_BUY.fg, borderColor: pal.surface, borderWidth: 1.5 },
        label: {
          show: true,
          formatter: "↑ 拐头",
          position: "top",
          color: pal.state.BOTTOM_BUY.fg,
          fontSize: 9,
          fontWeight: 700,
          backgroundColor: pal.surface,
          padding: [1, 3]
        }
      });
    }

    var evPins = opts.showEvents
      ? USMT.charts.eventPins(manifest.events, payload.event_ids, oasPairs, pal)
      : [];

    var series = [
      {
        name: "高收益债 OAS",
        type: "line",
        xAxisIndex: 0,
        yAxisIndex: 0,
        data: oasPairs,
        showSymbol: false,
        sampling: "lttb",
        lineStyle: { color: pal.primary, width: 1.8 },
        itemStyle: { color: pal.primary },
        areaStyle: { color: pal.primaryFill },
        z: 6,
        markArea: { silent: true, data: areas },
        markLine: markLines.length ? { silent: true, symbol: ["none", "none"], data: markLines } : undefined,
        markPoint: { data: turnPins.concat(evPins) }
      },
      {
        name: "历史分布占比",
        type: "bar",
        xAxisIndex: 1,
        yAxisIndex: 1,
        data: bucketBars,
        barMaxWidth: 26,
        z: 4
      }
    ];

    if (opts.showSpx && spxAxisIndex >= 0) {
      var spx = USMT.charts.spxSeries(benchmark, "d", spxAxisIndex, 0, pal, firstDate);
      if (spx) series.push(spx);
    }

    option.series = series;
    option.legend = USMT.charts.makeLegend(
      opts.showSpx ? ["高收益债 OAS", "S&P 500"] : ["高收益债 OAS"],
      pal
    );
    return option;
  }

  function renderControls(ctx) {
    var dates = (ctx.payload.series && ctx.payload.series.d && ctx.payload.series.d.dates) || [];
    var firstDate = dates[0] || null;
    var lastDate = dates[dates.length - 1] || null;

    var presets = [
      { key: "all", label: "全部 1996→" },
      { key: "y10", label: "近 10Y" },
      { key: "y5", label: "近 5Y" },
      { key: "dotcom", label: "2000-03" },
      { key: "gfc", label: "2008 次贷" },
      { key: "covid22", label: "2020-22" }
    ];

    USMT.charts.renderRangeControls(ctx.els.controls, presets, state.rangeKey, function (key) {
      state.rangeKey = key;
      USMT.charts.applyRange(state.chart, key, firstDate, lastDate);
    });
  }

  function redraw() {
    if (!state.chart || state.chart.isDisposed() || !state.ctx) return;
    state.chart.setOption(buildOption(state.ctx), true);
    USMT.charts.bindPinClicks(state.chart);
  }

  USMT.views["3-hy-oas"] = {
    mount: function (ctx) {
      state.ctx = ctx;
      state.rangeKey = "all";
      var initNarrow = ctx.els.chart.clientWidth > 0 && ctx.els.chart.clientWidth < 768;
      ctx.els.chart.classList.toggle("chart-tall", initNarrow);
      renderWidget(ctx.els.widget, ctx.payload);
      renderControls(ctx);
      state.chart = USMT.charts.init(ctx.els.chart, ctx.opts.theme);
      redraw();

      state.resizeHandler = function () {
        if (!state.ctx || !state.chart || state.chart.isDisposed()) return;
        var nowNarrow = ctx.els.chart.clientWidth > 0 && ctx.els.chart.clientWidth < 768;
        if (nowNarrow !== state.isNarrow) {
          ctx.els.chart.classList.toggle("chart-tall", nowNarrow);
          state.chart.resize();
          redraw();
        }
      };
      global.addEventListener("resize", state.resizeHandler);
    },
    update: function (opts) {
      if (!state.ctx) return;
      state.ctx.opts = opts;
      redraw();
    },
    focusDate: function (iso) {
      USMT.charts.focusDateOnChart(state.chart, iso, state.oasPairs, 0);
    },
    unmount: function () {
      if (state.resizeHandler) {
        global.removeEventListener("resize", state.resizeHandler);
        state.resizeHandler = null;
      }
      if (state.chart && !state.chart.isDisposed()) {
        state.chart.dispose();
      }
      state.chart = null;
      state.ctx = null;
      state.oasPairs = [];
    }
  };
})(window);
