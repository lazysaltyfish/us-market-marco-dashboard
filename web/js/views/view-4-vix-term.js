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
    rangeKey: "y5",
    ratioPairs: [],
    vixPairs: []
  };

  function latestFinite(arr) {
    if (!Array.isArray(arr)) return null;
    for (var i = arr.length - 1; i >= 0; i--) {
      if (USMT.fmt.isFiniteNum(arr[i])) return arr[i];
    }
    return null;
  }

  function renderWidget(container, payload) {
    container.textContent = "";
    var stats = payload.stats || {};
    var ratioStat = stats.ratio || {};
    var vixStat = stats.vix || {};
    var dVals = (payload.series && payload.series.d && payload.series.d.values) || {};
    var sig = payload.signals || {};
    var regime = payload.regime || {};

    var curRatio = ratioStat.current;
    var curVix = USMT.fmt.isFiniteNum(vixStat.current) ? vixStat.current : latestFinite(dVals.vix);
    var curVix3m = latestFinite(dVals.vix3m);

    var grid = el("div", "widget-grid-2");

    // Left Card: Contango / Backwardation Gauge
    var left = el("div", "widget-card");
    var lHead = el("div", "widget-card-head");
    lHead.appendChild(el("span", "widget-card-title", "期限结构升贴水天平 (VIX vs VIX3M)"));
    var isBack = USMT.fmt.isFiniteNum(curRatio) && curRatio >= 1.0;
    lHead.appendChild(
      el(
        "span",
        "signal-badge " + (isBack ? "state-TACTICAL_ARMED" : "state-NEUTRAL"),
        isBack ? "恐慌倒挂 Backwardation" : "常态升水 Contango"
      )
    );
    left.appendChild(lHead);

    var cmp = el("div", "vix-compare-row");
    cmp.appendChild(el("span", "num", "近月 VIX: " + USMT.fmt.num(curVix, 2) + (USMT.fmt.isFiniteNum(vixStat.pct) ? " (" + USMT.fmt.pctile(vixStat.pct) + ")" : "")));
    cmp.appendChild(el("span", "num", "远期 VIX3M: " + USMT.fmt.num(curVix3m, 2)));
    cmp.appendChild(el("strong", "num", "比值 " + USMT.fmt.ratio(curRatio, 3)));
    left.appendChild(cmp);

    // Scale 0.70 .. 1.30 (1.00 = 50%, 1.05 = 58.33%)
    var gScale = el("div", "vix-gauge-scale");
    var t100 = el("div", "vix-tick");
    t100.style.left = "50%";
    t100.title = "1.00 升贴水分界线";
    gScale.appendChild(t100);

    var t105 = el("div", "vix-tick");
    t105.style.left = "58.33%";
    t105.title = "1.05 蓄能线";
    gScale.appendChild(t105);

    if (USMT.fmt.isFiniteNum(curRatio)) {
      var pos = ((clamp(curRatio, 0.7, 1.3) - 0.7) / 0.6) * 100;
      var needle = el("div", "meter-needle");
      needle.style.left = pos.toFixed(1) + "%";
      gScale.appendChild(needle);
    }
    left.appendChild(gScale);

    var labels = el("div", "meter-scale-labels num");
    labels.appendChild(el("span", "", "0.70 升水"));
    labels.appendChild(el("span", "", "1.00 破1线"));
    labels.appendChild(el("span", "", "1.05 蓄能"));
    labels.appendChild(el("span", "", "1.30+ 极恐"));
    left.appendChild(labels);

    var note = el("div", "widget-card-note");
    note.style.marginTop = "8px";
    note.textContent = "口径说明：VIX3M 序列自 2007-12-04 起由 FRED VXVCLS 与 CBOE VIX3M 拼接而成。";
    left.appendChild(note);

    grid.appendChild(left);

    // Right Card: 2-Step Sniper Lights + Hit-Rate Chips
    var right = el("div", "widget-card");
    var rHead = el("div", "widget-card-head");
    rHead.appendChild(el("span", "widget-card-title", "两步右侧狙击状态灯 (≥1.05 蓄能 → <1.00 破1触发)"));
    var washouts = Array.isArray(sig.washouts) ? sig.washouts : [];
    rHead.appendChild(el("span", "widget-card-note num", "历史共触发 " + washouts.length + " 次"));
    right.appendChild(rHead);

    var pending = sig.pending || null;
    var lastWashout = washouts.length ? washouts[washouts.length - 1] : null;
    var step1Lit = Boolean(pending);
    var step2Lit = regime.code === "WASHOUT_BUY";

    var stepsWrap = el("div", "vix-sniper-steps");

    var s1 = el("div", "sniper-light" + (step1Lit ? " is-lit-armed" : ""));
    s1.appendChild(el("div", "sniper-title", "Step 1 ◎ 倒挂蓄能 (≥ 1.05)"));
    if (pending) {
      s1.appendChild(
        el(
          "div",
          "sniper-detail num",
          "蓄能激活于 " + USMT.fmt.date(pending.arm_date) + " · 峰值 " + USMT.fmt.ratio(pending.peak, 3) + " (" + USMT.fmt.date(pending.peak_date) + ")"
        )
      );
    } else {
      s1.appendChild(el("div", "sniper-detail", "当前未处于倒挂蓄能态（等待比值 ≥ 1.05）"));
    }
    stepsWrap.appendChild(s1);

    var s2 = el("div", "sniper-light" + (step2Lit ? " is-lit-buy" : ""));
    s2.appendChild(el("div", "sniper-title", "Step 2 ● 破 1 击球 (< 1.00)"));
    if (step2Lit && lastWashout) {
      s2.appendChild(
        el(
          "div",
          "sniper-detail num",
          "近期触发于 " + USMT.fmt.date(lastWashout.signal_date) + " · 回落至 " + USMT.fmt.ratio(lastWashout.signal_ratio, 3)
        )
      );
    } else if (lastWashout) {
      s2.appendChild(
        el(
          "div",
          "sniper-detail num",
          "上次信号：" + USMT.fmt.date(lastWashout.signal_date) + " (峰值 " + USMT.fmt.ratio(lastWashout.peak, 3) + ")"
        )
      );
    } else {
      s2.appendChild(el("div", "sniper-detail", "等待恐慌退潮收盘跌破 1.00 确认"));
    }
    stepsWrap.appendChild(s2);
    right.appendChild(stepsWrap);

    // Hit-rate chips
    var hitStats = sig.hit_stats || {};
    var horizons = [
      { k: "1m", label: "后 1 个月" },
      { k: "3m", label: "后 3 个月" },
      { k: "6m", label: "后 6 个月" },
      { k: "12m", label: "后 1 年" }
    ];
    var hChips = el("div", "vix-hit-chips");
    for (var h = 0; h < horizons.length; h++) {
      var hs = hitStats[horizons[h].k] || {};
      var chip = el("div", "metric-chip");
      chip.appendChild(el("span", "metric-chip-label", horizons[h].label + "胜率"));
      chip.appendChild(el("span", "metric-chip-val num", USMT.fmt.isFiniteNum(hs.win_rate) ? hs.win_rate.toFixed(1) + "%" : "—"));
      var med = USMT.fmt.fwd(hs.median);
      var sub = el("span", "metric-chip-sub num " + med.cls, "中位 " + med.text + (hs.n ? " (n=" + hs.n + ")" : ""));
      chip.appendChild(sub);
      hChips.appendChild(chip);
    }
    right.appendChild(hChips);

    grid.appendChild(right);
    container.appendChild(grid);
  }

  function renderWashoutTable(extraEl, payload, onLocate) {
    if (!extraEl) return;
    var sig = payload.signals || {};
    var washouts = Array.isArray(sig.washouts) ? sig.washouts.slice().reverse() : [];
    var hitStats = sig.hit_stats || {};
    if (!washouts.length) {
      extraEl.hidden = true;
      extraEl.textContent = "";
      return;
    }

    extraEl.hidden = false;
    extraEl.textContent = "";

    var head = el("div", "ecy-extra-head");
    head.appendChild(el("h3", "ecy-extra-title", "历史战绩全表：2008 年以来「倒挂 ≥1.05 → 破 1.00」右侧洗盘买点"));
    head.appendChild(el("span", "section-sub num", "共 " + washouts.length + " 次纯粹规则可复现信号（按触发日期倒序）"));
    extraEl.appendChild(head);

    var wrap = el("div", "table-scroll");
    wrap.style.maxHeight = "340px";
    wrap.style.overflowY = "auto";

    var table = el("table", "data-table");
    var thead = document.createElement("thead");
    var htr = document.createElement("tr");
    var cols = [
      { l: "触发日 (破1)", r: false },
      { l: "蓄能起始", r: false },
      { l: "倒挂峰值", r: true },
      { l: "触发比值", r: true },
      { l: "触发日标普", r: true },
      { l: "后1M", r: true },
      { l: "后3M", r: true },
      { l: "后6M", r: true },
      { l: "后1Y", r: true },
      { l: "定位", r: true }
    ];
    for (var c = 0; c < cols.length; c++) {
      htr.appendChild(el("th", cols[c].r ? "col-right" : "", cols[c].l));
    }
    thead.appendChild(htr);
    table.appendChild(thead);

    var tbody = document.createElement("tbody");
    for (var i = 0; i < washouts.length; i++) {
      (function (w) {
        var tr = document.createElement("tr");
        tr.appendChild(el("td", "num", USMT.fmt.date(w.signal_date)));
        tr.appendChild(el("td", "num", USMT.fmt.date(w.arm_date)));
        tr.appendChild(el("td", "col-right num", USMT.fmt.ratio(w.peak, 3)));
        tr.appendChild(el("td", "col-right num", USMT.fmt.ratio(w.signal_ratio, 3)));
        tr.appendChild(el("td", "col-right num", USMT.fmt.isFiniteNum(w.spx_close) ? USMT.fmt.num(w.spx_close, 2) : "—"));
        var fwd = w.spx_fwd || {};
        var f1 = USMT.fmt.fwd(fwd["1m"]);
        var f3 = USMT.fmt.fwd(fwd["3m"]);
        var f6 = USMT.fmt.fwd(fwd["6m"]);
        var f12 = USMT.fmt.fwd(fwd["12m"]);
        tr.appendChild(el("td", "col-right num " + f1.cls, f1.text));
        tr.appendChild(el("td", "col-right num " + f3.cls, f3.text));
        tr.appendChild(el("td", "col-right num " + f6.cls, f6.text));
        tr.appendChild(el("td", "col-right num " + f12.cls, f12.text));
        var act = el("td", "col-right");
        var btn = el("button", "locate-btn", "定位 ↗");
        btn.type = "button";
        btn.addEventListener("click", function () {
          onLocate(w.signal_date);
        });
        act.appendChild(btn);
        tr.appendChild(act);
        tbody.appendChild(tr);
      })(washouts[i]);
    }

    // Footer summary row inside tbody
    var sumTr = el("tr", "row-current");
    var sumTitle = el("td", "", "历史胜率 / 中位收益汇总");
    sumTitle.colSpan = 5;
    sumTr.appendChild(sumTitle);
    var keys = ["1m", "3m", "6m", "12m"];
    for (var k = 0; k < keys.length; k++) {
      var hs = hitStats[keys[k]] || {};
      var td = el("td", "col-right num");
      var wr = USMT.fmt.isFiniteNum(hs.win_rate) ? hs.win_rate.toFixed(0) + "%" : "—";
      var md = USMT.fmt.fwd(hs.median);
      td.textContent = wr + " / " + md.text;
      sumTr.appendChild(td);
    }
    sumTr.appendChild(el("td", "col-right", "—"));
    tbody.appendChild(sumTr);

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

    var d = (payload.series && payload.series.d) || { dates: [], values: {} };
    var vals = d.values || {};
    var sig = payload.signals || {};

    var ratioPairs = USMT.charts.pairs(d.dates, vals.ratio).filter(function (pt) {
      return pt[1] !== null;
    });
    var vixPairs = USMT.charts.pairs(d.dates, vals.vix).filter(function (pt) {
      return pt[1] !== null;
    });
    var vix3mPairs = USMT.charts.pairs(d.dates, vals.vix3m).filter(function (pt) {
      return pt[1] !== null;
    });
    state.ratioPairs = ratioPairs;
    state.vixPairs = vixPairs;

    var firstDate = d.dates[0] || null;
    var lastDate = d.dates[d.dates.length - 1] || null;
    var initRange = USMT.charts.resolveRange(state.rangeKey, firstDate, lastDate);

    var valueFormatters = {
      "VIX / VIX3M 期限比值": function (v) { return USMT.fmt.ratio(v, 3); },
      "VIX (近月恐慌)": function (v) { return USMT.fmt.num(v, 2); },
      "VIX3M (3个月远期)": function (v) { return USMT.fmt.num(v, 2); },
      "S&P 500": function (v) { return USMT.fmt.num(v, 2); }
    };

    var option = USMT.charts.baseOption({
      grids: [
        { left: 54, right: opts.showSpx ? 70 : 28, top: 54, height: "41%" },
        { left: 54, right: opts.showSpx ? 70 : 28, top: "59%", height: "27%" }
      ],
      dataZoomXAxes: [0, 1],
      maxPoints: d.dates.length,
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
        name: "VIX / VIX3M",
        nameGap: 10,
        scale: true,
        axisLabel: { formatter: function (v) { return v.toFixed(2); } }
      },
      {
        type: "value",
        gridIndex: 1,
        name: "VIX / VIX3M 点位",
        nameGap: 10,
        min: 0
      }
    ];

    var spxAxisIndex = -1;
    if (opts.showSpx) {
      spxAxisIndex = option.yAxis.length;
      option.yAxis.push(USMT.charts.spxLogAxis(1, pal));
    }

    var ratioExt = USMT.charts.dataExtent(ratioPairs);
    var ratioMax = Math.max(Number((ratioExt.max + 0.08).toFixed(2)), 1.48);

    var topAreas = [
      [
        {
          name: "≥1.05 倒挂蓄能区",
          yAxis: 1.05,
          itemStyle: { color: pal.state.TACTICAL_ARMED.band },
          label: { show: true, position: "insideTopLeft", distance: 6, color: pal.state.TACTICAL_ARMED.fg, fontSize: 10, fontWeight: 600 }
        },
        { yAxis: ratioMax }
      ]
    ].concat(USMT.charts.recessionAreas(manifest.recessions, firstDate, lastDate));

    // Emerald dots at each washout signal + crimson dot at pending peak
    var washoutPts = [];
    var washouts = Array.isArray(sig.washouts) ? sig.washouts : [];
    for (var w = 0; w < washouts.length; w++) {
      var wo = washouts[w];
      if (!wo || !wo.signal_date || !USMT.fmt.isFiniteNum(wo.signal_ratio)) continue;
      washoutPts.push({
        name: "破1右侧洗盘买点",
        coord: [wo.signal_date, wo.signal_ratio],
        symbol: "circle",
        symbolSize: 8,
        itemStyle: { color: pal.state.BOTTOM_BUY.fg, borderColor: pal.surface, borderWidth: 1.2 },
        label: { show: false }
      });
    }

    if (sig.pending && sig.pending.peak_date && USMT.fmt.isFiniteNum(sig.pending.peak)) {
      washoutPts.push({
        name: "当前倒挂蓄能峰值",
        coord: [sig.pending.peak_date, sig.pending.peak],
        symbol: "circle",
        symbolSize: 11,
        itemStyle: { color: pal.state.TOP_ESCAPE.fg, borderColor: pal.surface, borderWidth: 1.8 },
        label: {
          show: true,
          formatter: "◎ 蓄能峰值 " + USMT.fmt.ratio(sig.pending.peak, 2),
          position: "left",
          distance: 8,
          color: pal.state.TOP_ESCAPE.fg,
          fontSize: 10,
          fontWeight: 700,
          backgroundColor: pal.surface,
          padding: [2, 5],
          borderRadius: 3
        }
      });
    }

    var evPins = opts.showEvents
      ? USMT.charts.eventPins(manifest.events, payload.event_ids, ratioPairs, pal)
      : [];

    var topMarkLines = [
      {
        yAxis: 1.0,
        lineStyle: { color: pal.textPrimary, width: 1.8, type: "solid" },
        label: { formatter: "1.00 升贴水分界", position: "insideStartBottom", color: pal.textPrimary, fontSize: 10, fontWeight: 700, backgroundColor: pal.surface, padding: [1, 4] }
      },
      {
        yAxis: 1.05,
        lineStyle: { color: pal.state.TACTICAL_ARMED.fg, width: 1.2, type: "dashed" },
        label: { formatter: "1.05 蓄能线", position: "insideStartTop", color: pal.state.TACTICAL_ARMED.fg, fontSize: 10, backgroundColor: pal.surface, padding: [1, 4] }
      },
      {
        xAxis: "2007-12-04",
        lineStyle: { color: pal.textMuted, width: 1, type: "dotted" },
        label: { formatter: "VIX3M 起始 (2007-12)", position: "insideStartTop", color: pal.textMuted, fontSize: 9 }
      }
    ];

    var vixMarkLines = [
      { yAxis: 20, lineStyle: { color: pal.textMuted, type: "dotted", width: 1 }, label: { formatter: "20", position: "insideEndTop", fontSize: 9, color: pal.textMuted } },
      { yAxis: 30, lineStyle: { color: pal.state.WATCH_ELEVATED.fg, type: "dashed", width: 1 }, label: { formatter: "30 高恐慌", position: "insideEndTop", fontSize: 9, color: pal.state.WATCH_ELEVATED.fg } },
      { yAxis: 40, lineStyle: { color: pal.state.TOP_ESCAPE.fg, type: "dashed", width: 1 }, label: { formatter: "40 危机线", position: "insideEndTop", fontSize: 9, color: pal.state.TOP_ESCAPE.fg } }
    ];

    var series = [
      {
        name: "VIX / VIX3M 期限比值",
        type: "line",
        xAxisIndex: 0,
        yAxisIndex: 0,
        data: ratioPairs,
        showSymbol: false,
        connectNulls: false,
        sampling: "lttb",
        lineStyle: { color: pal.primary, width: 1.7 },
        itemStyle: { color: pal.primary },
        z: 6,
        markArea: { silent: true, data: topAreas },
        markLine: { silent: true, symbol: ["none", "none"], data: topMarkLines },
        markPoint: { data: washoutPts.concat(evPins) }
      },
      {
        name: "VIX (近月恐慌)",
        type: "line",
        xAxisIndex: 1,
        yAxisIndex: 1,
        data: vixPairs,
        showSymbol: false,
        connectNulls: false,
        sampling: "lttb",
        lineStyle: { color: pal.tertiary, width: 1.5 },
        itemStyle: { color: pal.tertiary },
        z: 5,
        markLine: { silent: true, symbol: ["none", "none"], data: vixMarkLines }
      },
      {
        name: "VIX3M (3个月远期)",
        type: "line",
        xAxisIndex: 1,
        yAxisIndex: 1,
        data: vix3mPairs,
        showSymbol: false,
        connectNulls: false,
        sampling: "lttb",
        lineStyle: { color: pal.secondary, width: 1.3, type: "dashed" },
        itemStyle: { color: pal.secondary },
        z: 4
      }
    ];

    if (opts.showSpx && spxAxisIndex >= 0) {
      var spx = USMT.charts.spxSeries(benchmark, "d", spxAxisIndex, 1, pal, firstDate);
      if (spx) series.push(spx);
    }

    option.series = series;
    return option;
  }

  function renderControls(ctx) {
    var dates = (ctx.payload.series && ctx.payload.series.d && ctx.payload.series.d.dates) || [];
    var firstDate = dates[0] || null;
    var lastDate = dates[dates.length - 1] || null;

    var presets = [
      { key: "y1", label: "近 1Y 微距" },
      { key: "y5", label: "近 5Y (默认)" },
      { key: "covid20", label: "2020 疫情熔断" },
      { key: "gfc", label: "2008 次贷危机" },
      { key: "y2007", label: "全部比值 2007→" },
      { key: "all", label: "含 VIX 1990→" }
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

  USMT.views["4-vix-term"] = {
    mount: function (ctx) {
      state.ctx = ctx;
      state.rangeKey = "y5";
      ctx.els.chart.classList.add("chart-tall");
      renderWidget(ctx.els.widget, ctx.payload);
      renderControls(ctx);
      state.chart = USMT.charts.init(ctx.els.chart, ctx.opts.theme);
      redraw();
      renderWashoutTable(ctx.els.extra, ctx.payload, function (iso) {
        ctx.els.chart.scrollIntoView({ behavior: "smooth", block: "center" });
        USMT.views["4-vix-term"].focusDate(iso);
      });
    },
    update: function (opts) {
      if (!state.ctx) return;
      state.ctx.opts = opts;
      redraw();
    },
    focusDate: function (iso) {
      var pt = USMT.charts.asOfValue(state.ratioPairs, iso);
      if (pt && pt.value !== null && iso >= "2007-12-04") {
        USMT.charts.focusDateOnChart(state.chart, iso, state.ratioPairs, 0);
      } else {
        USMT.charts.focusDateOnChart(state.chart, iso, state.vixPairs, 1);
      }
    },
    unmount: function () {
      if (state.chart && !state.chart.isDisposed()) {
        state.chart.dispose();
      }
      state.chart = null;
      state.ctx = null;
      state.ratioPairs = [];
      state.vixPairs = [];
    }
  };
})(window);
