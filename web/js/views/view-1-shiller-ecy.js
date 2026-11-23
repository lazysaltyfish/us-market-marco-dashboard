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
    rangeKey: "y1990",
    showTips: false,
    bucketWindow: null,
    ecyPairs: []
  };

  function bucketMatches(bucket, ecyVal) {
    if (!USMT.fmt.isFiniteNum(ecyVal) || !bucket) return false;
    var loOk = bucket.from === null || bucket.from === undefined || ecyVal >= bucket.from;
    var hiOk = bucket.to === null || bucket.to === undefined || ecyVal < bucket.to;
    return loOk && hiOk;
  }

  function renderWidget(container, payload) {
    container.textContent = "";
    var sig = payload.signals || {};
    var decomp = sig.decomp_latest || {};
    var stats = payload.stats || {};
    var ecyStat = stats.ecy || {};
    var capeStat = stats.cape || {};
    var cape90 = stats["cape@1990"] || {};

    var card = el("div", "widget-card ecy-equation-card");
    var head = el("div", "widget-card-head");
    head.appendChild(el("span", "widget-card-title", "股债真实引力天平 (Yield Tug-of-War)"));
    var rightNote = [];
    if (sig.ecy_tips_latest && USMT.fmt.isFiniteNum(sig.ecy_tips_latest.value)) {
      rightNote.push("TIPS 口径 ECY: " + USMT.fmt.pct(sig.ecy_tips_latest.value, 2) + " (" + USMT.fmt.month(sig.ecy_tips_latest.date) + ")");
    }
    if (USMT.fmt.isFiniteNum(cape90.pct)) {
      rightNote.push("CAPE 1990+分位 " + USMT.fmt.pctile(cape90.pct));
    }
    head.appendChild(el("span", "widget-card-note num", rightNote.join(" · ") || "Shiller 官方列 16 口径"));
    card.appendChild(head);

    var ey = decomp.earnings_yield;
    var r10 = decomp.real10 !== undefined ? decomp.real10 : sig.real10_latest;
    var ecy = decomp.ecy !== undefined ? decomp.ecy : ecyStat.current;

    var eqRow = el("div", "ecy-equation-row");

    var t1 = el("div", "ecy-term");
    t1.appendChild(el("span", "ecy-term-label", "美股周期调整盈利收益率 (1 / CAPE)"));
    t1.appendChild(el("span", "ecy-term-val num", USMT.fmt.pct(ey, 2)));
    t1.appendChild(
      el("span", "ecy-term-sub num", "CAPE = " + USMT.fmt.num(capeStat.current, 2) + "x (全史 " + USMT.fmt.pctile(capeStat.pct) + ")")
    );
    eqRow.appendChild(t1);

    eqRow.appendChild(el("div", "ecy-op", "−"));

    var t2 = el("div", "ecy-term");
    t2.appendChild(el("span", "ecy-term-label", "10Y 通胀调整实际利率 (GS10 − 10Y CPI)"));
    t2.appendChild(el("span", "ecy-term-val num", USMT.fmt.pct(r10, 2)));
    t2.appendChild(el("span", "ecy-term-sub", "无风险实际收益率地心引力"));
    eqRow.appendChild(t2);

    eqRow.appendChild(el("div", "ecy-op", "="));

    var t3 = el("div", "ecy-term ecy-term-result");
    t3.appendChild(el("span", "ecy-term-label", "席勒超额收益率 (ECY 安全垫)"));
    t3.appendChild(el("span", "ecy-term-val num", USMT.fmt.pct(ecy, 2)));
    var ecy90 = stats["ecy@1990"] || {};
    t3.appendChild(
      el(
        "span",
        "ecy-term-sub num",
        "全史 " + USMT.fmt.pctile(ecyStat.pct) +
          (USMT.fmt.isFiniteNum(ecy90.pct) ? " · 1990+ " + USMT.fmt.pctile(ecy90.pct) : "")
      )
    );
    eqRow.appendChild(t3);

    card.appendChild(eqRow);

    // Proportional tug-of-war cushion meter (-2% to +8% = 10pp total)
    var tugWrap = el("div", "ecy-tug-wrap");
    var track = el("div", "ecy-tug-track");
    var z1 = el("div", "ecy-zone-bubble");
    z1.style.width = "35%"; // -2% .. 1.5%
    var z2 = el("div", "ecy-zone-thin");
    z2.style.width = "15%"; // 1.5% .. 3.0%
    var z3 = el("div", "ecy-zone-normal");
    z3.style.width = "20%"; // 3.0% .. 5.0%
    var z4 = el("div", "ecy-zone-cheap");
    z4.style.width = "30%"; // 5.0% .. 8.0%
    track.appendChild(z1);
    track.appendChild(z2);
    track.appendChild(z3);
    track.appendChild(z4);
    tugWrap.appendChild(track);

    if (USMT.fmt.isFiniteNum(ecy)) {
      var pos = ((clamp(ecy, -2, 8) + 2) / 10) * 100;
      var needle = el("div", "meter-needle");
      needle.style.left = pos.toFixed(1) + "%";
      tugWrap.appendChild(needle);
    }

    var scale = el("div", "meter-scale-labels num");
    scale.appendChild(el("span", "", "-2% 泡沫极值"));
    scale.appendChild(el("span", "", "1.5% 股不如债"));
    scale.appendChild(el("span", "", "3.0% 常态"));
    scale.appendChild(el("span", "", "5.0% 世代买点"));
    scale.appendChild(el("span", "", "+8%"));
    tugWrap.appendChild(scale);
    card.appendChild(tugWrap);

    // Provisional month disclosure bar
    var prov = Array.isArray(sig.provisional_months) ? sig.provisional_months : [];
    var latestDate = ecyStat.current_date || payload.as_of;
    var isProv = latestDate && prov.indexOf(latestDate) !== -1;
    if (isProv || prov.length) {
      var pBar = el("div", "ecy-provisional-bar");
      var notes = Array.isArray(sig.shiller_notes) ? sig.shiller_notes.filter(Boolean) : [];
      var badge = el("strong", "", "◆ 当月未完结初值 (Partial Month)");
      if (notes.length) {
        badge.title = notes.join(" | ");
      }
      pBar.appendChild(badge);
      var noteText = notes.length
        ? "Shiller 原始表脚注：" + notes.slice(0, 2).join("；")
        : "含未完结初值月份：" + prov.map(USMT.fmt.month).join("、") + "（图表中以空心圆点标示）";
      pBar.appendChild(el("span", "", noteText));
      card.appendChild(pBar);
    }

    container.appendChild(card);
  }

  function renderExtraBucketTable(extraEl, payload) {
    if (!extraEl) return;
    var sig = payload.signals || {};
    var rows = Array.isArray(sig.fwd10_by_bucket) ? sig.fwd10_by_bucket : [];
    if (!rows.length) {
      extraEl.hidden = true;
      extraEl.textContent = "";
      return;
    }

    extraEl.hidden = false;
    extraEl.textContent = "";

    // Collect distinct window_start values
    var windows = [];
    for (var i = 0; i < rows.length; i++) {
      var ws = rows[i].window_start || "full";
      if (windows.indexOf(ws) === -1) windows.push(ws);
    }
    if (!state.bucketWindow || windows.indexOf(state.bucketWindow) === -1) {
      state.bucketWindow = windows[windows.length - 1]; // default to 1950+ if present, else first
    }

    var ecyCur = payload.stats && payload.stats.ecy ? payload.stats.ecy.current : null;

    var head = el("div", "ecy-extra-head");
    head.appendChild(el("h3", "ecy-extra-title", "历史实证：不同 ECY 区间对应的后续 10 年标普年化真实回报 (Shiller Col 19)"));

    var tabWrap = el("div", "control-group");
    var btns = [];
    for (var w = 0; w < windows.length; w++) {
      (function (winKey) {
        var label = String(winKey).slice(0, 4) + " 以来";
        var b = el("button", "pill-btn" + (winKey === state.bucketWindow ? " is-active" : ""), label);
        b.type = "button";
        b.addEventListener("click", function () {
          state.bucketWindow = winKey;
          for (var j = 0; j < btns.length; j++) {
            btns[j].classList.toggle("is-active", btns[j] === b);
          }
          drawBody();
        });
        btns.push(b);
        tabWrap.appendChild(b);
      })(windows[w]);
    }
    head.appendChild(tabWrap);
    extraEl.appendChild(head);

    var wrap = el("div", "table-scroll");
    var table = el("table", "data-table");
    var thead = document.createElement("thead");
    var htr = document.createElement("tr");
    htr.appendChild(el("th", "", "ECY 区间"));
    htr.appendChild(el("th", "", "状态定位"));
    htr.appendChild(el("th", "col-right", "历史样本月数"));
    htr.appendChild(el("th", "col-right", "后 10 年年化真实回报均值"));
    htr.appendChild(el("th", "col-right", "后 10 年年化真实回报中位数"));
    thead.appendChild(htr);
    table.appendChild(thead);

    var tbody = document.createElement("tbody");
    table.appendChild(tbody);
    wrap.appendChild(table);
    extraEl.appendChild(wrap);

    function zoneLabel(row) {
      if (row.to !== null && row.to !== undefined && row.to <= 1.5) return "▲ 泡沫极值 · 股不如债";
      if (row.from !== null && row.from >= 5.0) return "● 世代级高赔率买点";
      if (row.from !== null && row.from >= 3.0) return "○ 常态股权风险溢价";
      return "◆ 安全垫偏薄";
    }

    function drawBody() {
      tbody.textContent = "";
      var filtered = rows.filter(function (r) {
        return (r.window_start || "full") === state.bucketWindow;
      });
      for (var k = 0; k < filtered.length; k++) {
        var r = filtered[k];
        var isCur = bucketMatches(r, ecyCur);
        var tr = el("tr", isCur ? "row-current" : "");
        tr.appendChild(el("td", "num", (r.bucket || "—") + (isCur ? "  ← 当前所在区间" : "")));
        tr.appendChild(el("td", "", zoneLabel(r)));
        tr.appendChild(el("td", "col-right num", USMT.fmt.num(r.n, 0) + " 月"));
        var fMean = USMT.fmt.fwd(r.mean_pct);
        var fMed = USMT.fmt.fwd(r.median_pct);
        tr.appendChild(el("td", "col-right num " + fMean.cls, fMean.text));
        tr.appendChild(el("td", "col-right num " + fMed.cls, fMed.text));
        tbody.appendChild(tr);
      }
    }

    drawBody();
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

    var ecyPairs = USMT.charts.pairs(m.dates, vals.ecy);
    var capePairs = USMT.charts.pairs(m.dates, vals.cape);
    var real10Pairs = USMT.charts.pairs(m.dates, vals.real10);
    var tipsPairs = vals.ecy_tips ? USMT.charts.pairs(m.dates, vals.ecy_tips) : [];
    state.ecyPairs = ecyPairs;

    var firstDate = m.dates[0] || null;
    var lastDate = m.dates[m.dates.length - 1] || null;
    var initRange = USMT.charts.resolveRange(state.rangeKey, firstDate, lastDate);

    var ecyExt = USMT.charts.dataExtent(ecyPairs);
    var bandBounds = {
      min: Math.min(Math.floor(ecyExt.min) - 1, -3),
      max: Math.max(Math.ceil(ecyExt.max) + 1, 10)
    };

    var valueFormatters = {
      "席勒超额收益率 ECY": function (v) { return USMT.fmt.pct(v, 2); },
      "TIPS 口径 ECY (2003+)": function (v) { return USMT.fmt.pct(v, 2); },
      "Shiller CAPE": function (v) { return USMT.fmt.num(v, 2) + "x"; },
      "10Y 实际利率": function (v) { return USMT.fmt.pct(v, 2); },
      "S&P 500": function (v) { return USMT.fmt.num(v, 2); }
    };

    var option = USMT.charts.baseOption({
      grids: [
        { left: 56, right: opts.showSpx ? 72 : 34, top: 54, height: "42%" },
        { left: 56, right: 64, top: "62%", height: "24%" }
      ],
      dataZoomXAxes: [0, 1],
      maxPoints: m.dates.length,
      startValue: initRange[0],
      endValue: initRange[1],
      valueFormatters: valueFormatters
    });

    option.xAxis = [
      {
        type: "time",
        gridIndex: 0,
        boundaryGap: false,
        min: firstDate,
        max: lastDate,
        axisLabel: { show: false }
      },
      {
        type: "time",
        gridIndex: 1,
        boundaryGap: false,
        min: firstDate,
        max: lastDate
      }
    ];

    option.yAxis = [
      {
        type: "value",
        gridIndex: 0,
        name: "ECY (%)",
        nameGap: 10,
        axisLabel: { formatter: function (v) { return v + "%"; } }
      },
      {
        type: "value",
        gridIndex: 1,
        name: "CAPE (倍)",
        nameGap: 8,
        min: 0,
        axisLabel: { formatter: function (v) { return v + "x"; } }
      },
      {
        type: "value",
        gridIndex: 1,
        position: "right",
        name: "10Y 实际利率 (%)",
        nameGap: 8,
        splitLine: { show: false },
        axisLabel: {
          color: pal.tertiary,
          formatter: function (v) { return v + "%"; }
        },
        nameTextStyle: { color: pal.tertiary, fontSize: 11, fontWeight: 600 }
      }
    ];

    var spxAxisIndex = -1;
    if (opts.showSpx) {
      spxAxisIndex = option.yAxis.length;
      option.yAxis.push(USMT.charts.spxLogAxis(0, pal));
    }

    var topAreas = USMT.charts.bandAreas(payload.thresholds, "ecy", bandBounds);
    var recAreas = USMT.charts.recessionAreas(manifest.recessions, firstDate, lastDate);
    var pins = opts.showEvents
      ? USMT.charts.eventPins(manifest.events, payload.event_ids, ecyPairs, pal)
      : [];

    // Mark provisional months with hollow circles
    var provMonths = Array.isArray(sig.provisional_months) ? sig.provisional_months : [];
    var provPoints = [];
    for (var p = 0; p < provMonths.length; p++) {
      var pt = USMT.charts.asOfValue(ecyPairs, provMonths[p]);
      if (pt && pt.date === provMonths[p]) {
        provPoints.push([pt.date, pt.value]);
      }
    }

    var ecyMarkLines = [
      { yAxis: 1.5, lineStyle: { color: pal.state.TOP_ESCAPE.fg, type: "dashed", width: 1.1 }, label: { formatter: "1.5% 泡沫线", position: "insideStartTop", color: pal.state.TOP_ESCAPE.fg, fontSize: 10, fontWeight: 600, backgroundColor: pal.surface, padding: [1, 4] } },
      { yAxis: 5.0, lineStyle: { color: pal.state.BOTTOM_BUY.fg, type: "dashed", width: 1.1 }, label: { formatter: "5.0% 世代买点", position: "insideStartTop", color: pal.state.BOTTOM_BUY.fg, fontSize: 10, fontWeight: 600, backgroundColor: pal.surface, padding: [1, 4] } }
    ];

    var series = [
      {
        name: "席勒超额收益率 ECY",
        type: "line",
        xAxisIndex: 0,
        yAxisIndex: 0,
        data: ecyPairs,
        showSymbol: false,
        connectNulls: false,
        lineStyle: { color: pal.primary, width: 2.1 },
        itemStyle: { color: pal.primary },
        z: 6,
        markArea: { silent: true, data: topAreas.concat(recAreas) },
        markLine: { silent: true, symbol: ["none", "none"], data: ecyMarkLines },
        markPoint: pins.length ? { data: pins } : undefined
      },
      {
        name: "Shiller CAPE",
        type: "line",
        xAxisIndex: 1,
        yAxisIndex: 1,
        data: capePairs,
        showSymbol: false,
        connectNulls: false,
        lineStyle: { color: pal.secondary, width: 1.8 },
        itemStyle: { color: pal.secondary },
        areaStyle: { color: pal.primaryFill },
        z: 5
      },
      {
        name: "10Y 实际利率",
        type: "line",
        xAxisIndex: 1,
        yAxisIndex: 2,
        data: real10Pairs,
        showSymbol: false,
        connectNulls: false,
        lineStyle: { color: pal.tertiary, width: 1.6, type: "dashed" },
        itemStyle: { color: pal.tertiary },
        z: 5
      }
    ];

    if (provPoints.length) {
      series.push({
        name: "初值月份 (Partial)",
        type: "scatter",
        xAxisIndex: 0,
        yAxisIndex: 0,
        data: provPoints,
        symbol: "emptyCircle",
        symbolSize: 8,
        itemStyle: { color: pal.state.WATCH_ELEVATED.fg, borderWidth: 2 },
        z: 8
      });
    }

    if (state.showTips && tipsPairs.length) {
      series.push({
        name: "TIPS 口径 ECY (2003+)",
        type: "line",
        xAxisIndex: 0,
        yAxisIndex: 0,
        data: tipsPairs,
        showSymbol: false,
        connectNulls: false,
        lineStyle: { color: pal.quaternary, width: 1.5, type: "dotted" },
        itemStyle: { color: pal.quaternary },
        z: 5
      });
    }

    if (opts.showSpx && spxAxisIndex >= 0) {
      var spx = USMT.charts.spxSeries(benchmark, "m", spxAxisIndex, 0, pal);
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
      { key: "y1990", label: "1990 至今 (默认)" },
      { key: "all", label: "全部 1881→" },
      { key: "y10", label: "近 10Y" },
      { key: "dotcom", label: "2000 科网" },
      { key: "gfc", label: "2008 次贷" },
      { key: "covid22", label: "2020-22" }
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
        var btnTips = el("button", "pill-btn" + (state.showTips ? " is-active" : ""), "叠加 TIPS 口径 (DFII10)");
        btnTips.type = "button";
        btnTips.setAttribute("aria-pressed", String(state.showTips));
        btnTips.addEventListener("click", function () {
          state.showTips = !state.showTips;
          btnTips.classList.toggle("is-active", state.showTips);
          btnTips.setAttribute("aria-pressed", String(state.showTips));
          redraw();
        });
        rightGroup.appendChild(btnTips);
      }
    );
  }

  function redraw() {
    if (!state.chart || state.chart.isDisposed() || !state.ctx) return;
    state.chart.setOption(buildOption(state.ctx), true);
    USMT.charts.bindPinClicks(state.chart);
  }

  USMT.views["1-shiller-ecy"] = {
    mount: function (ctx) {
      state.ctx = ctx;
      state.rangeKey = "y1990";
      ctx.els.chart.classList.add("chart-tall");
      renderWidget(ctx.els.widget, ctx.payload);
      renderControls(ctx);
      state.chart = USMT.charts.init(ctx.els.chart, ctx.opts.theme);
      redraw();
      renderExtraBucketTable(ctx.els.extra, ctx.payload);
    },
    update: function (opts) {
      if (!state.ctx) return;
      state.ctx.opts = opts;
      redraw();
    },
    focusDate: function (iso) {
      USMT.charts.focusDateOnChart(state.chart, iso, state.ecyPairs, 0);
    },
    unmount: function () {
      if (state.chart && !state.chart.isDisposed()) {
        state.chart.dispose();
      }
      state.chart = null;
      state.ctx = null;
      state.ecyPairs = [];
    }
  };
})(window);
