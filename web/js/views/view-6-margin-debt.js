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
    rangeKey: "all",
    marginGdpPairs: [],
    yoyPairs: [],
    isNarrow: false,
    resizeHandler: null
  };

  function renderWidget(container, payload) {
    container.textContent = "";
    var stats = payload.stats || {};
    var mgStat = stats.margin_gdp || {};
    var yoyStat = stats.yoy || {};
    var debitStat = stats.debit_b || {};
    var sig = payload.signals || {};
    var regime = payload.regime || {};

    var grid = el("div", "widget-grid-2");

    // Left Card: Margin Debt / GDP Structural Leverage Gauge
    var left = el("div", "widget-card");
    var lHead = el("div", "widget-card-head");
    lHead.appendChild(el("span", "widget-card-title", "结构杠杆水位：FINRA 融资余额 / 名义 GDP (%)"));
    lHead.appendChild(
      el(
        "span",
        "widget-card-note num",
        "余额 " + USMT.fmt.usdB(debitStat.current, 1) +
          (USMT.fmt.isFiniteNum(mgStat.pct) ? " · 历史 " + USMT.fmt.pctile(mgStat.pct) : "")
      )
    );
    left.appendChild(lHead);

    var mgCur = mgStat.current;
    var priorTops = Array.isArray(sig.prior_tops_margin_gdp) ? sig.prior_tops_margin_gdp : [];
    var scaleMax = Math.max(5.0, USMT.fmt.isFiniteNum(mgCur) ? Math.ceil((mgCur + 0.5) * 2) / 2 : 5.0);
    for (var t = 0; t < priorTops.length; t++) {
      if (USMT.fmt.isFiniteNum(priorTops[t].value) && priorTops[t].value + 0.5 > scaleMax) {
        scaleMax = Math.ceil((priorTops[t].value + 0.5) * 2) / 2;
      }
    }

    var mValRow = el("div", "ruler-head");
    mValRow.appendChild(el("span", "ruler-label", "当前杠杆占 GDP 比重"));
    mValRow.appendChild(el("span", "ruler-val num", USMT.fmt.pct(mgCur, 2)));
    left.appendChild(mValRow);

    var sortedTops = priorTops
      .filter(function (pt) { return pt && USMT.fmt.isFiniteNum(pt.value); })
      .slice()
      .sort(function (a, b) { return a.value - b.value; });

    var wrap = el("div", "margin-track-wrap");
    var lastPctPos = -99;
    var topParts = [];
    for (var p = 0; p < sortedTops.length; p++) {
      var pt = sortedTops[p];
      var pctPos = clamp((pt.value / scaleMax) * 100, 4, 96);
      var tooClose = Math.abs(pctPos - lastPctPos) < 13;
      lastPctPos = pctPos;

      var tick = el("div", "margin-prior-tick" + (tooClose ? " is-staggered" : ""));
      tick.style.left = pctPos.toFixed(1) + "%";
      var yr = String(pt.date || "").slice(0, 4);
      tick.appendChild(el("span", "margin-prior-label", yr));
      tick.appendChild(el("span", "margin-prior-pin"));
      wrap.appendChild(tick);

      topParts.push(USMT.fmt.month(pt.date) + " " + pt.value.toFixed(2) + "%");
    }

    var mgTrack = el("div", "pct-track");
    if (USMT.fmt.isFiniteNum(mgCur)) {
      var mgNeedle = el("div", "meter-needle");
      mgNeedle.style.left = clamp((mgCur / scaleMax) * 100, 1, 99).toFixed(1) + "%";
      mgTrack.appendChild(mgNeedle);
    }
    wrap.appendChild(mgTrack);
    left.appendChild(wrap);

    var mgLabels = el("div", "meter-scale-labels num");
    mgLabels.appendChild(el("span", "", "0.0%"));
    mgLabels.appendChild(el("span", "", (scaleMax / 2).toFixed(1) + "%"));
    mgLabels.appendChild(el("span", "", scaleMax.toFixed(1) + "%"));
    left.appendChild(mgLabels);

    if (topParts.length) {
      var topsNote = el("div", "widget-card-note num");
      topsNote.style.marginTop = "6px";
      topsNote.textContent = "历次大顶对照：" + topParts.join(" · ");
      left.appendChild(topsNote);
    }

    var fc = sig.free_credit_latest;
    if (fc && (USMT.fmt.isFiniteNum(fc.cash_b) || USMT.fmt.isFiniteNum(fc.margin_b))) {
      var fcNote = el("div", "widget-card-note num");
      fcNote.style.marginTop = "8px";
      fcNote.textContent =
        "客户自由信用余额 (" + USMT.fmt.month(fc.date) + "): 现金账户 " +
        USMT.fmt.usdB(fc.cash_b, 1) + " · 融资账户 " + USMT.fmt.usdB(fc.margin_b, 1);
      left.appendChild(fcNote);
    }

    grid.appendChild(left);

    // Right Card: Margin Debt YoY% Momentum & Rollover Gauge
    var right = el("div", "widget-card");
    var rHead = el("div", "widget-card-head");
    rHead.appendChild(el("span", "widget-card-title", "融资同比狂热拐头表盘 (Margin Debt YoY %)"));
    rHead.appendChild(
      el("span", "widget-card-note num", "规则：突破 +40% 后回落 < +30% 逃顶")
    );
    right.appendChild(rHead);

    var yoyCur = yoyStat.current;
    var yRow = el("div", "ruler-head");
    yRow.appendChild(el("span", "ruler-label", "最新融资余额同比增速"));
    yRow.appendChild(el("span", "ruler-val num", USMT.fmt.signedPct(yoyCur, 1)));
    right.appendChild(yRow);

    // Track: -50% .. +80% (span = 130)
    var yTrack = el("div", "margin-yoy-track");
    yTrack.style.marginTop = "8px";
    if (USMT.fmt.isFiniteNum(yoyCur)) {
      var yPos = ((clamp(yoyCur, -50, 80) + 50) / 130) * 100;
      var yNeedle = el("div", "meter-needle");
      yNeedle.style.left = yPos.toFixed(1) + "%";
      yTrack.appendChild(yNeedle);
    }
    right.appendChild(yTrack);

    var yScale = el("div", "meter-scale-labels num");
    yScale.appendChild(el("span", "", "-50%"));
    yScale.appendChild(el("span", "", "-25% 出清买点"));
    yScale.appendChild(el("span", "", "0%"));
    yScale.appendChild(el("span", "", "+40% 狂热红线"));
    yScale.appendChild(el("span", "", "+80%"));
    right.appendChild(yScale);

    // 12M Peak -> Latest Rollover Indicator Box
    var peak12 = sig.peak_12m || {};
    var isRollover = regime.code === "ROLLOVER";
    var rollBox = el("div", "margin-rollover-box" + (isRollover ? " is-alert" : ""));
    var chain = el("span", "margin-arrow-chain num");
    chain.appendChild(
      el(
        "span",
        "",
        "近12月峰值 " + USMT.fmt.signedPct(peak12.value, 1) + (peak12.date ? " (" + USMT.fmt.month(peak12.date) + ")" : "")
      )
    );
    chain.appendChild(el("span", "", "→"));
    chain.appendChild(
      el(
        "span",
        "",
        "最新 " + USMT.fmt.signedPct(yoyCur, 1) + (yoyStat.current_date ? " (" + USMT.fmt.month(yoyStat.current_date) + ")" : "")
      )
    );
    rollBox.appendChild(chain);

    var statusTag = isRollover
      ? "▲ 高位钝化拐头逃顶形态已触发"
      : regime.code === "EUPHORIA"
        ? "◆ 已破 +40% 狂热红线·紧盯拐头"
        : regime.code === "DELEVERAGING"
          ? "● 去杠杆深度出清区"
          : "○ 常态监控";
    rollBox.appendChild(el("strong", "", statusTag));
    right.appendChild(rollBox);

    grid.appendChild(right);
    container.appendChild(grid);
  }

  function renderRolloverTable(extraEl, payload, onLocate) {
    if (!extraEl) return;
    var eps = (payload.signals && Array.isArray(payload.signals.episodes)) ? payload.signals.episodes.slice().reverse() : [];
    if (!eps.length) {
      extraEl.hidden = true;
      extraEl.textContent = "";
      return;
    }

    extraEl.hidden = false;
    extraEl.textContent = "";

    var head = el("div", "ecy-extra-head");
    head.appendChild(el("h3", "ecy-extra-title", "历次「融资同比冲破 +40% → 高位回落 < +30%」杠杆拐头档案"));
    head.appendChild(el("span", "section-sub num", "1997 以来共触发 " + eps.length + " 轮（含 2000、2007、2021 世纪大顶）"));
    extraEl.appendChild(head);

    var wrap = el("div", "table-scroll");
    var table = el("table", "data-table");
    var thead = document.createElement("thead");
    var htr = document.createElement("tr");
    var cols = [
      { l: "突破 +40% 月份", r: false },
      { l: "本轮同比峰值", r: true },
      { l: "拐头确认 (<30%)", r: false },
      { l: "确认月 YoY", r: true },
      { l: "拐头后6M", r: true },
      { l: "拐头后1Y", r: true },
      { l: "拐头后2Y", r: true },
      { l: "定位", r: true }
    ];
    for (var c = 0; c < cols.length; c++) {
      htr.appendChild(el("th", cols[c].r ? "col-right" : "", cols[c].l));
    }
    thead.appendChild(htr);
    table.appendChild(thead);

    var tbody = document.createElement("tbody");
    for (var i = 0; i < eps.length; i++) {
      (function (ep) {
        var tr = document.createElement("tr");
        tr.appendChild(el("td", "num", USMT.fmt.month(ep.arm)));
        tr.appendChild(
          el("td", "col-right num", USMT.fmt.signedPct(ep.peak, 1) + " (" + USMT.fmt.month(ep.peak_date) + ")")
        );
        tr.appendChild(el("td", "num", ep.rollover ? USMT.fmt.month(ep.rollover) : "进行中"));
        tr.appendChild(el("td", "col-right num", USMT.fmt.signedPct(ep.rollover_value, 1)));
        var fwd = ep.spx_fwd_from_rollover || {};
        var f6 = USMT.fmt.fwd(fwd["6m"]);
        var f12 = USMT.fmt.fwd(fwd["12m"]);
        var f24 = USMT.fmt.fwd(fwd["24m"]);
        tr.appendChild(el("td", "col-right num " + f6.cls, f6.text));
        tr.appendChild(el("td", "col-right num " + f12.cls, f12.text));
        tr.appendChild(el("td", "col-right num " + f24.cls, f24.text));
        var act = el("td", "col-right");
        var btn = el("button", "locate-btn", "定位 ↗");
        btn.type = "button";
        btn.addEventListener("click", function () {
          onLocate(ep.rollover || ep.peak_date || ep.arm);
        });
        act.appendChild(btn);
        tr.appendChild(act);
        tbody.appendChild(tr);
      })(eps[i]);
    }
    table.appendChild(tbody);
    wrap.appendChild(table);
    extraEl.appendChild(wrap);
  }

  function buildOption(ctx) {
    var payload = ctx.payload;
    var benchmark = ctx.benchmark;
    var manifest = ctx.manifest;
    var opts = ctx.opts;
    var pal = USMT.charts.getPalette();

    var m = (payload.series && payload.series.m) || { dates: [], values: {} };
    var vals = m.values || {};
    var sig = payload.signals || {};

    var mgPairs = USMT.charts.pairs(m.dates, vals.margin_gdp);
    var yoyPairs = USMT.charts.pairs(m.dates, vals.yoy);
    state.marginGdpPairs = mgPairs;
    state.yoyPairs = yoyPairs;

    var yoyBars = new Array(yoyPairs.length);
    for (var i = 0; i < yoyPairs.length; i++) {
      var v = yoyPairs[i][1];
      var col = pal.borderStrong;
      if (v !== null) {
        if (v >= 40) col = pal.state.TOP_ESCAPE.fg;
        else if (v <= -25) col = pal.state.BOTTOM_BUY.fg;
        else if (v >= 0) col = pal.textSecondary;
        else col = pal.z1;
      }
      yoyBars[i] = {
        value: [yoyPairs[i][0], v],
        itemStyle: { color: col, opacity: v !== null && (v >= 40 || v <= -25) ? 0.92 : 0.62 }
      };
    }

    var firstDate = m.dates[0] || null;
    var lastDate = m.dates[m.dates.length - 1] || null;
    var initRange = USMT.charts.resolveRange(state.rangeKey, firstDate, lastDate);

    var valueFormatters = {
      "FINRA 融资余额 / GDP": function (v) { return USMT.fmt.pct(v, 2); },
      "Margin Debt YoY": function (v) { return USMT.fmt.signedPct(v, 1); },
      "S&P 500": function (v) { return USMT.fmt.num(v, 2); }
    };

    var option = USMT.charts.baseOption({
      grids: [
        { left: 56, right: opts.showSpx ? 72 : 30, top: 54, height: "36%" },
        { left: 56, right: opts.showSpx ? 72 : 30, top: "55%", height: "31%" }
      ],
      dataZoomXAxes: [0, 1],
      maxPoints: m.dates.length,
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
        name: "融资 / GDP (%)",
        nameGap: 10,
        min: 0,
        axisLabel: { formatter: function (v) { return v.toFixed(1) + "%"; } }
      },
      {
        type: "value",
        gridIndex: 1,
        name: "融资同比 YoY (%)",
        nameGap: 10,
        axisLabel: { formatter: function (v) { return (v > 0 ? "+" : "") + v + "%"; } }
      }
    ];

    var spxAxisIndex = -1;
    if (opts.showSpx) {
      spxAxisIndex = option.yAxis.length;
      option.yAxis.push(USMT.charts.spxLogAxis(0, pal));
    }

    var recAreas = USMT.charts.recessionAreas(manifest.recessions, firstDate, lastDate);
    var evPins = opts.showEvents
      ? USMT.charts.eventPins(manifest.events, payload.event_ids, mgPairs, pal)
      : [];

    var isNarrow = ctx.els.chart.clientWidth > 0 && ctx.els.chart.clientWidth < 640;
    state.isNarrow = isNarrow;

    // Rollover ▲ pins on YoY oscillator pane
    var rolloverPins = [];
    var eps = Array.isArray(sig.episodes) ? sig.episodes : [];
    for (var e = 0; e < eps.length; e++) {
      var ep = eps[e];
      if (!ep || !ep.rollover) continue;
      var rv = USMT.fmt.isFiniteNum(ep.rollover_value)
        ? ep.rollover_value
        : (USMT.charts.asOfValue(yoyPairs, ep.rollover) || {}).value;
      if (!USMT.fmt.isFiniteNum(rv)) continue;
      rolloverPins.push({
        name: "杠杆见顶拐头",
        coord: [ep.rollover, rv],
        symbol: "triangle",
        symbolSize: 12,
        itemStyle: { color: pal.state.TOP_ESCAPE.fg, borderColor: pal.surface, borderWidth: 1.4 },
        label: {
          show: !isNarrow,
          formatter: "▲ " + USMT.fmt.month(ep.rollover),
          position: "top",
          color: pal.state.TOP_ESCAPE.fg,
          fontSize: 9,
          fontWeight: 700,
          backgroundColor: pal.surface,
          padding: [1, 3]
        }
      });
    }

    var yoyMarkLines = [
      {
        yAxis: 40,
        lineStyle: { color: pal.state.TOP_ESCAPE.fg, type: "dashed", width: 1.3 },
        label: { formatter: "+40% 投机狂热逃顶红线", position: "insideMiddleTop", color: pal.state.TOP_ESCAPE.fg, fontSize: 10, fontWeight: 700, backgroundColor: pal.surface, padding: [1, 4] }
      },
      {
        yAxis: 0,
        lineStyle: { color: pal.borderStrong, type: "solid", width: 1.2 },
        label: { show: false }
      },
      {
        yAxis: -25,
        lineStyle: { color: pal.state.BOTTOM_BUY.fg, type: "dashed", width: 1.3 },
        label: { formatter: "-25% 去杠杆出清抄底区", position: "insideMiddleBottom", color: pal.state.BOTTOM_BUY.fg, fontSize: 10, fontWeight: 700, backgroundColor: pal.surface, padding: [1, 4] }
      }
    ];

    var series = [
      {
        name: "FINRA 融资余额 / GDP",
        type: "line",
        xAxisIndex: 0,
        yAxisIndex: 0,
        data: mgPairs,
        showSymbol: false,
        lineStyle: { color: pal.primary, width: 2.0 },
        itemStyle: { color: pal.primary },
        areaStyle: { color: pal.primaryFill },
        z: 6,
        markArea: recAreas.length ? { silent: true, data: recAreas } : undefined,
        markPoint: evPins.length ? { data: evPins } : undefined
      },
      {
        name: "Margin Debt YoY",
        type: "bar",
        xAxisIndex: 1,
        yAxisIndex: 1,
        data: yoyBars,
        barMaxWidth: 8,
        z: 5,
        markArea: recAreas.length ? { silent: true, data: recAreas } : undefined,
        markLine: { silent: true, symbol: ["none", "none"], data: yoyMarkLines },
        markPoint: rolloverPins.length ? { data: rolloverPins } : undefined
      }
    ];

    if (opts.showSpx && spxAxisIndex >= 0) {
      var spx = USMT.charts.spxSeries(benchmark, "m", spxAxisIndex, 0, pal, firstDate);
      if (spx) series.push(spx);
    }

    option.series = series;
    return option;
  }

  function renderControls(ctx) {
    var dates = (ctx.payload.series && ctx.payload.series.m && ctx.payload.series.m.dates) || [];
    var firstDate = dates[0] || null;
    var lastDate = dates[dates.length - 1] || null;

    var presets = [
      { key: "all", label: "全部 1997→" },
      { key: "y10", label: "近 10Y" },
      { key: "y5", label: "近 5Y" },
      { key: "dotcom", label: "2000 科网" },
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

  USMT.views["6-margin-debt"] = {
    mount: function (ctx) {
      state.ctx = ctx;
      state.rangeKey = "all";
      ctx.els.chart.classList.add("chart-tall");
      renderWidget(ctx.els.widget, ctx.payload);
      renderControls(ctx);
      state.chart = USMT.charts.init(ctx.els.chart, ctx.opts.theme);
      redraw();
      renderRolloverTable(ctx.els.extra, ctx.payload, function (iso) {
        ctx.els.chart.scrollIntoView({ behavior: "smooth", block: "center" });
        USMT.views["6-margin-debt"].focusDate(iso);
      });
      state.resizeHandler = function () {
        if (!state.ctx || !state.chart || state.chart.isDisposed()) return;
        var nowNarrow = ctx.els.chart.clientWidth > 0 && ctx.els.chart.clientWidth < 640;
        if (nowNarrow !== state.isNarrow) {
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
      USMT.charts.focusDateOnChart(state.chart, iso, state.marginGdpPairs, 0);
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
      state.marginGdpPairs = [];
      state.yoyPairs = [];
    }
  };
})(window);
