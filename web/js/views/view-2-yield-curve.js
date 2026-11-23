(function (global) {
  "use strict";

  var USMT = (global.USMT = global.USMT || { views: {}, state: {} });

  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined && text !== null) n.textContent = String(text);
    return n;
  }

  function makeHatchPattern(strokeColor, bgColor) {
    var c = document.createElement("canvas");
    c.width = 10;
    c.height = 10;
    var g = c.getContext("2d");
    if (!g) return bgColor;
    g.fillStyle = bgColor;
    g.fillRect(0, 0, 10, 10);
    g.strokeStyle = strokeColor;
    g.lineWidth = 1.1;
    g.globalAlpha = 0.28;
    g.beginPath();
    g.moveTo(-2, 10);
    g.lineTo(10, -2);
    g.moveTo(2, 12);
    g.lineTo(12, 2);
    g.stroke();
    return { image: c, repeat: "repeat" };
  }

  var state = {
    chart: null,
    ctx: null,
    rangeKey: "all",
    bandSpread: "s10y2y", // "s10y2y" | "s10y3m"
    primaryPairs: [],
    spxPairs: [],
    isNarrow: false,
    resizeHandler: null
  };

  function resolveStage(payload) {
    if (payload.regime && typeof payload.regime.stage === "number") {
      return payload.regime.stage;
    }
    var code = payload.regime && payload.regime.code;
    if (code === "INVERTED") return 3;
    if (code === "UNINVERTED_WATCH") return 4;
    if (code === "FLAT") return 2;
    return 1;
  }

  function latestEpisode(list) {
    if (!Array.isArray(list) || !list.length) return null;
    return list[list.length - 1];
  }

  function renderWidget(container, payload) {
    container.textContent = "";
    var stageNum = resolveStage(payload);
    var stats = payload.stats || {};
    var s2 = stats.s10y2y || {};
    var s3 = stats.s10y3m || {};
    var sig = payload.signals || {};
    var eps = sig.episodes || {};
    var st = sig.state || {};

    var card = el("div", "widget-card");
    var head = el("div", "widget-card-head");
    head.appendChild(el("span", "widget-card-title", "收益率曲线周期四阶段状态时钟（警惕「倒挂解除回正」主跌窗口）"));
    head.appendChild(
      el(
        "span",
        "widget-card-note num",
        "10Y-2Y " + USMT.fmt.signedPct(s2.current, 2) + " · 10Y-3M " + USMT.fmt.signedPct(s3.current, 2)
      )
    );
    card.appendChild(head);

    var steps = [
      { n: 1, title: "① 正常陡峭期", desc: "复苏扩张 · 利差 > +0.50%" },
      { n: 2, title: "② 曲线趋平", desc: "加息中后段 · 0% ~ +0.50%" },
      { n: 3, title: "③ 深度倒挂潜伏期", desc: "< 0% · 预警拉响但股市常惯性冲顶" },
      { n: 4, title: "④ 倒挂解除回正窗口", desc: "回正后 540 天 · 降息/衰退高发期" }
    ];

    var stepper = el("div", "yc-stepper");
    for (var i = 0; i < steps.length; i++) {
      var sp = steps[i];
      var cls = "yc-step yc-step-" + sp.n + (sp.n === stageNum ? " is-active" : "");
      var box = el("div", cls);
      box.appendChild(el("div", "yc-step-num", sp.n === stageNum ? "当前所处阶段" : "PHASE 0" + sp.n));
      box.appendChild(el("div", "yc-step-name", sp.title));
      box.appendChild(el("div", "yc-step-desc", sp.desc));
      stepper.appendChild(box);
    }
    card.appendChild(stepper);

    // Episode summary chips (preferring 10Y-2Y major episode and also surfacing 10Y-3M uninvert info)
    var ep2 = latestEpisode(eps.s10y2y);
    var ep3 = latestEpisode(eps.s10y3m);
    var focusEp = state.bandSpread === "s10y3m" ? (ep3 || ep2) : (ep2 || ep3);
    var focusSt = st[state.bandSpread] || st.s10y2y || {};
    var spreadTag = state.bandSpread === "s10y3m" ? "10Y-3M" : "10Y-2Y";

    var chips = el("div", "yc-chips");

    var c1 = el("div", "metric-chip");
    c1.appendChild(el("span", "metric-chip-label", "最新双利差读数"));
    c1.appendChild(el("span", "metric-chip-val num", USMT.fmt.signedPct(s2.current, 2) + " / " + USMT.fmt.signedPct(s3.current, 2)));
    c1.appendChild(el("span", "metric-chip-sub num", "10Y-2Y (" + USMT.fmt.pctile(s2.pct) + ") · 10Y-3M (" + USMT.fmt.pctile(s3.pct) + ")"));
    chips.appendChild(c1);

    var c2 = el("div", "metric-chip");
    c2.appendChild(el("span", "metric-chip-label", spreadTag + " 最近倒挂时长"));
    c2.appendChild(el("span", "metric-chip-val num", focusEp ? focusEp.neg_days + " 交易日" : "—"));
    c2.appendChild(el("span", "metric-chip-sub num", focusEp ? "始于 " + USMT.fmt.date(focusEp.start) : "—"));
    chips.appendChild(c2);

    var c3 = el("div", "metric-chip");
    c3.appendChild(el("span", "metric-chip-label", spreadTag + " 最大倒挂深度"));
    c3.appendChild(el("span", "metric-chip-val num", focusEp && USMT.fmt.isFiniteNum(focusEp.min) ? USMT.fmt.signedBps(focusEp.min) : "—"));
    c3.appendChild(el("span", "metric-chip-sub num", focusEp ? USMT.fmt.date(focusEp.min_date) : "—"));
    chips.appendChild(c3);

    var c4 = el("div", "metric-chip");
    c4.appendChild(el("span", "metric-chip-label", spreadTag + " 确认回正日期"));
    c4.appendChild(
      el(
        "span",
        "metric-chip-val num",
        focusEp ? (focusEp.uninvert ? USMT.fmt.date(focusEp.uninvert) : "倒挂持续中") : "—"
      )
    );
    c4.appendChild(
      el(
        "span",
        "metric-chip-sub num",
        focusEp && focusEp.first_cross ? "首次上穿 " + USMT.fmt.date(focusEp.first_cross) : "连续 20 交易日 >0 确认"
      )
    );
    chips.appendChild(c4);

    var days2 = st.s10y2y && USMT.fmt.isFiniteNum(st.s10y2y.days_since_uninvert) ? st.s10y2y.days_since_uninvert : null;
    var days3 = st.s10y3m && USMT.fmt.isFiniteNum(st.s10y3m.days_since_uninvert) ? st.s10y3m.days_since_uninvert : null;
    var daysActive = USMT.fmt.isFiniteNum(focusSt.days_since_uninvert) ? focusSt.days_since_uninvert : (days3 !== null ? days3 : days2);

    var c5 = el("div", "metric-chip");
    c5.appendChild(el("span", "metric-chip-label", "回正后已过天数"));
    c5.appendChild(el("span", "metric-chip-val num", daysActive !== null ? daysActive + " 天" : "—"));
    var dSub = [];
    if (days2 !== null) dSub.push("2Y: " + days2 + "d");
    if (days3 !== null) dSub.push("3M: " + days3 + "d");
    c5.appendChild(el("span", "metric-chip-sub num", dSub.length ? dSub.join(" · ") : "540 天高危观察窗"));
    chips.appendChild(c5);

    card.appendChild(chips);
    container.appendChild(card);
  }

  function renderEpisodesTable(extraEl, payload, onLocate) {
    if (!extraEl) return;
    var eps = (payload.signals && payload.signals.episodes) || {};
    var rows = [];
    var keys = ["s10y2y", "s10y3m"];
    for (var k = 0; k < keys.length; k++) {
      var list = Array.isArray(eps[keys[k]]) ? eps[keys[k]] : [];
      for (var i = 0; i < list.length; i++) {
        rows.push({ spread: keys[k] === "s10y2y" ? "10Y-2Y" : "10Y-3M", ep: list[i] });
      }
    }
    if (!rows.length) {
      extraEl.hidden = true;
      extraEl.textContent = "";
      return;
    }

    rows.sort(function (a, b) {
      var da = a.ep.start || "";
      var db = b.ep.start || "";
      return db < da ? -1 : db > da ? 1 : 0;
    });

    extraEl.hidden = false;
    extraEl.textContent = "";

    var head = el("div", "ecy-extra-head");
    head.appendChild(el("h3", "ecy-extra-title", "历次深度倒挂 → 解除倒挂（回正）周期档案"));
    head.appendChild(el("span", "section-sub", "连续 ≥60 交易日倒挂后，连续 20 交易日 > 0% 确认为回正扳机点"));
    extraEl.appendChild(head);

    var wrap = el("div", "table-scroll");
    var table = el("table", "data-table");
    var thead = document.createElement("thead");
    var htr = document.createElement("tr");
    var cols = [
      { l: "利差口径", r: false },
      { l: "倒挂起始", r: false },
      { l: "最深倒挂", r: true },
      { l: "倒挂天数", r: true },
      { l: "回正扳机日", r: false },
      { l: "随后衰退起始", r: false },
      { l: "回正后6M", r: true },
      { l: "回正后1Y", r: true },
      { l: "回正后2Y", r: true },
      { l: "定位", r: true }
    ];
    for (var c = 0; c < cols.length; c++) {
      htr.appendChild(el("th", cols[c].r ? "col-right" : "", cols[c].l));
    }
    thead.appendChild(htr);
    table.appendChild(thead);

    var tbody = document.createElement("tbody");
    for (var r = 0; r < rows.length; r++) {
      (function (item) {
        var ep = item.ep;
        var tr = document.createElement("tr");
        tr.appendChild(el("td", "num", item.spread));
        tr.appendChild(el("td", "num", USMT.fmt.date(ep.start)));
        tr.appendChild(el("td", "col-right num", USMT.fmt.signedBps(ep.min) + " (" + USMT.fmt.month(ep.min_date) + ")"));
        tr.appendChild(el("td", "col-right num", ep.neg_days + "d"));
        tr.appendChild(el("td", "num", ep.uninvert ? USMT.fmt.date(ep.uninvert) : "进行中"));
        tr.appendChild(el("td", "num", ep.recession_start ? USMT.fmt.month(ep.recession_start) : "—"));
        var fwd = ep.spx_fwd || {};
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
          onLocate(ep.uninvert || ep.min_date || ep.start);
        });
        act.appendChild(btn);
        tr.appendChild(act);
        tbody.appendChild(tr);
      })(rows[r]);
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

    var d = (payload.series && payload.series.d) || { dates: [], values: {} };
    var vals = d.values || {};
    var epsMap = (payload.signals && payload.signals.episodes) || {};

    var s2Pairs = USMT.charts.pairs(d.dates, vals.s10y2y);
    var s3Pairs = USMT.charts.pairs(d.dates, vals.s10y3m);
    state.primaryPairs = s2Pairs;

    // Negative-only area fill series for 10Y-2Y
    var s2NegPairs = new Array(s2Pairs.length);
    for (var i = 0; i < s2Pairs.length; i++) {
      var v = s2Pairs[i][1];
      s2NegPairs[i] = [s2Pairs[i][0], v !== null && v < 0 ? v : 0];
    }

    var firstDate = d.dates[0] || null;
    var lastDate = d.dates[d.dates.length - 1] || null;
    var initRange = USMT.charts.resolveRange(state.rangeKey, firstDate, lastDate);
    var isNarrow = ctx.els.chart.clientWidth > 0 && ctx.els.chart.clientWidth < 640;
    state.isNarrow = isNarrow;

    // Build inversion & un-inversion 540-day danger bands for selected spread
    var chosenEps = Array.isArray(epsMap[state.bandSpread]) ? epsMap[state.bandSpread] : [];
    var dangerPattern = makeHatchPattern(pal.state.TOP_ESCAPE.fg, pal.state.TOP_ESCAPE.band);
    var cycleAreas = [];
    for (var e = 0; e < chosenEps.length; e++) {
      var ep = chosenEps[e];
      if (!ep || !ep.start) continue;
      if (lastDate && ep.start > lastDate) continue;
      var invStart = firstDate && ep.start < firstDate ? firstDate : ep.start;
      var invEnd = ep.uninvert || lastDate;
      if (invEnd && firstDate && invEnd >= firstDate) {
        cycleAreas.push([
          {
            name: "倒挂潜伏",
            xAxis: invStart,
            itemStyle: { color: pal.state.WATCH_ELEVATED.band },
            label: { show: !isNarrow, position: "insideBottom", color: pal.state.WATCH_ELEVATED.fg, fontSize: 9, distance: 4 }
          },
          { xAxis: invEnd }
        ]);
      }
      if (ep.uninvert) {
        var winEnd = USMT.charts.addDays(ep.uninvert, 540);
        if (lastDate && winEnd > lastDate) winEnd = lastDate;
        if (!firstDate || winEnd >= firstDate) {
          var winStart = firstDate && ep.uninvert < firstDate ? firstDate : ep.uninvert;
          cycleAreas.push([
            {
              name: "回正高危窗",
              xAxis: winStart,
              itemStyle: { color: dangerPattern },
              label: { show: !isNarrow, position: "insideTop", color: pal.state.TOP_ESCAPE.fg, fontSize: 9, fontWeight: 700, distance: 4 }
            },
            { xAxis: winEnd }
          ]);
        }
      }
    }

    // Build ◆ diamond un-inversion markers for both spreads
    var uninvertPins2 = [];
    var eps2 = Array.isArray(epsMap.s10y2y) ? epsMap.s10y2y : [];
    for (var u2 = 0; u2 < eps2.length; u2++) {
      if (!eps2[u2].uninvert || (firstDate && eps2[u2].uninvert < firstDate)) continue;
      uninvertPins2.push({
        name: "10Y-2Y 回正扳机",
        coord: [eps2[u2].uninvert, 0],
        symbol: "diamond",
        symbolSize: 11,
        itemStyle: { color: pal.state.TOP_ESCAPE.fg, borderColor: pal.surface, borderWidth: 1.5 },
        label: {
          show: !isNarrow,
          formatter: "◆ " + USMT.fmt.month(eps2[u2].uninvert),
          position: "top",
          color: pal.state.TOP_ESCAPE.fg,
          fontSize: 9,
          fontWeight: 700
        }
      });
    }

    var uninvertPins3 = [];
    var eps3 = Array.isArray(epsMap.s10y3m) ? epsMap.s10y3m : [];
    for (var u3 = 0; u3 < eps3.length; u3++) {
      if (!eps3[u3].uninvert || (firstDate && eps3[u3].uninvert < firstDate)) continue;
      uninvertPins3.push({
        name: "10Y-3M 回正扳机",
        coord: [eps3[u3].uninvert, 0],
        symbol: "diamond",
        symbolSize: 9,
        itemStyle: { color: pal.secondary, borderColor: pal.surface, borderWidth: 1.2 },
        label: { show: false }
      });
    }

    var valueFormatters = {
      "S&P 500": function (v) { return USMT.fmt.num(v, 2); },
      "10Y - 2Y 利差": function (v) { return USMT.fmt.signedPct(v, 2); },
      "10Y - 3M 利差": function (v) { return USMT.fmt.signedPct(v, 2); }
    };

    var showTwoPanes = Boolean(opts.showSpx && benchmark && benchmark.d);
    var grids = showTwoPanes
      ? [
          { left: 56, right: 32, top: 54, height: "35%" },
          { left: 56, right: 32, top: "53%", height: "34%" }
        ]
      : [{ left: 56, right: 32, top: 54, bottom: 68 }];

    var option = USMT.charts.baseOption({
      grids: grids,
      dataZoomXAxes: showTwoPanes ? [0, 1] : [0],
      maxPoints: d.dates.length,
      startValue: initRange[0],
      endValue: initRange[1],
      valueFormatters: valueFormatters
    });

    if (showTwoPanes) {
      option.xAxis = [
        { type: "time", gridIndex: 0, boundaryGap: false, min: firstDate, max: lastDate, axisLabel: { show: false } },
        { type: "time", gridIndex: 1, boundaryGap: false, min: firstDate, max: lastDate }
      ];
      option.yAxis = [
        {
          type: "log",
          gridIndex: 0,
          name: "S&P 500 (对数)",
          nameGap: 10,
          scale: true,
          minorSplitLine: { show: false },
          axisLabel: {
            color: pal.sp500Solid,
            formatter: function (v) { return v >= 1000 ? Math.round(v).toLocaleString("en-US") : String(v); }
          },
          nameTextStyle: { color: pal.sp500Solid, fontSize: 11, fontWeight: 600 }
        },
        {
          type: "value",
          gridIndex: 1,
          name: "美债利差 (%)",
          nameGap: 10,
          axisLabel: { formatter: function (v) { return v.toFixed(1) + "%"; } }
        }
      ];
    } else {
      option.xAxis = [{ type: "time", gridIndex: 0, boundaryGap: false, min: firstDate, max: lastDate }];
      option.yAxis = [{
        type: "value",
        gridIndex: 0,
        name: "美债利差 (%)",
        nameGap: 10,
        axisLabel: { formatter: function (v) { return v.toFixed(1) + "%"; } }
      }];
    }

    var recAreasLabeled = USMT.charts.recessionAreas(manifest.recessions, firstDate, lastDate, !isNarrow);
    var recAreasQuiet = USMT.charts.recessionAreas(manifest.recessions, firstDate, lastDate, false);
    var series = [];

    if (showTwoPanes) {
      var spxPairs = USMT.charts.pairs(benchmark.d.dates, benchmark.d.close).filter(function (pt) {
        return !firstDate || pt[0] >= firstDate;
      });
      state.spxPairs = spxPairs;
      var topPins = opts.showEvents
        ? USMT.charts.eventPins(manifest.events, payload.event_ids, spxPairs, pal)
        : [];
      series.push({
        name: "S&P 500",
        type: "line",
        xAxisIndex: 0,
        yAxisIndex: 0,
        data: spxPairs,
        showSymbol: false,
        sampling: "lttb",
        lineStyle: { color: pal.sp500Solid, width: 1.8 },
        itemStyle: { color: pal.sp500Solid },
        z: 5,
        markArea: { silent: true, data: cycleAreas.concat(recAreasQuiet) },
        markPoint: topPins.length ? { data: topPins } : undefined
      });
    } else {
      state.spxPairs = [];
    }

    var spIdx = showTwoPanes ? 1 : 0;
    var bottomPins = (!showTwoPanes && opts.showEvents)
      ? USMT.charts.eventPins(manifest.events, payload.event_ids, s2Pairs, pal)
      : [];

    // Negative shading under 10Y-2Y
    series.push({
      name: "_band_neg_fill",
      type: "line",
      xAxisIndex: spIdx,
      yAxisIndex: spIdx,
      data: s2NegPairs,
      showSymbol: false,
      silent: true,
      sampling: "lttb",
      lineStyle: { opacity: 0 },
      areaStyle: { color: pal.state.WATCH_ELEVATED.band, origin: "start" },
      tooltip: { show: false },
      z: 1
    });

    series.push({
      name: "10Y - 2Y 利差",
      type: "line",
      xAxisIndex: spIdx,
      yAxisIndex: spIdx,
      data: s2Pairs,
      showSymbol: false,
      sampling: "lttb",
      lineStyle: { color: pal.primary, width: 1.8 },
      itemStyle: { color: pal.primary },
      z: 6,
      markArea: { silent: true, data: showTwoPanes ? recAreasLabeled : cycleAreas.concat(recAreasQuiet) },
      markLine: {
        silent: true,
        symbol: ["none", "none"],
        data: [
          {
            yAxis: 0,
            lineStyle: { color: pal.textPrimary, width: 1.8, type: "solid" },
            label: { formatter: "0.00% 倒挂生死线", position: "insideStartBottom", color: pal.textPrimary, fontSize: 10, fontWeight: 700, backgroundColor: pal.surface, padding: [1, 4] }
          }
        ]
      },
      markPoint: { data: uninvertPins2.concat(bottomPins) }
    });

    series.push({
      name: "10Y - 3M 利差",
      type: "line",
      xAxisIndex: spIdx,
      yAxisIndex: spIdx,
      data: s3Pairs,
      showSymbol: false,
      sampling: "lttb",
      lineStyle: { color: pal.secondary, width: 1.4, type: "dashed" },
      itemStyle: { color: pal.secondary },
      z: 5,
      markPoint: uninvertPins3.length ? { data: uninvertPins3 } : undefined
    });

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
    var dates = (ctx.payload.series && ctx.payload.series.d && ctx.payload.series.d.dates) || [];
    var firstDate = dates[0] || null;
    var lastDate = dates[dates.length - 1] || null;

    var presets = [
      { key: "all", label: "全部 1990→" },
      { key: "y10", label: "近 10Y" },
      { key: "y5", label: "近 5Y" },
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
        rightGroup.appendChild(el("span", "control-label", "周期警示带口径"));
        var b2 = el("button", "pill-btn" + (state.bandSpread === "s10y2y" ? " is-active" : ""), "10Y-2Y (市场锚)");
        b2.type = "button";
        var b3 = el("button", "pill-btn" + (state.bandSpread === "s10y3m" ? " is-active" : ""), "10Y-3M (美联储模型)");
        b3.type = "button";

        function setSpread(sp) {
          if (state.bandSpread === sp) return;
          state.bandSpread = sp;
          b2.classList.toggle("is-active", sp === "s10y2y");
          b3.classList.toggle("is-active", sp === "s10y3m");
          renderWidget(ctx.els.widget, ctx.payload);
          redraw();
        }

        b2.addEventListener("click", function () { setSpread("s10y2y"); });
        b3.addEventListener("click", function () { setSpread("s10y3m"); });
        rightGroup.appendChild(b2);
        rightGroup.appendChild(b3);
      }
    );
  }

  function redraw() {
    if (!state.chart || state.chart.isDisposed() || !state.ctx) return;
    state.chart.setOption(buildOption(state.ctx), true);
    USMT.charts.bindPinClicks(state.chart);
  }

  USMT.views["2-yield-curve"] = {
    mount: function (ctx) {
      state.ctx = ctx;
      state.rangeKey = "all";
      ctx.els.chart.classList.add("chart-tall");
      renderWidget(ctx.els.widget, ctx.payload);
      renderControls(ctx);
      state.chart = USMT.charts.init(ctx.els.chart, ctx.opts.theme);
      redraw();
      renderEpisodesTable(ctx.els.extra, ctx.payload, function (iso) {
        ctx.els.chart.scrollIntoView({ behavior: "smooth", block: "center" });
        USMT.views["2-yield-curve"].focusDate(iso);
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
      var useSpx = Boolean(state.ctx && state.ctx.opts && state.ctx.opts.showSpx && state.spxPairs.length);
      USMT.charts.focusDateOnChart(
        state.chart,
        iso,
        useSpx ? state.spxPairs : state.primaryPairs,
        useSpx ? 0 : 1
      );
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
      state.primaryPairs = [];
      state.spxPairs = [];
    }
  };
})(window);
