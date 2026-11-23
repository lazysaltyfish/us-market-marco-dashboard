(function (global) {
  "use strict";

  var USMT = (global.USMT = global.USMT || { views: {}, state: {} });

  var CIRCLED_NUMS = [
    "①", "②", "③", "④", "⑤", "⑥", "⑦", "⑧", "⑨", "⑩",
    "⑪", "⑫", "⑬", "⑭", "⑮", "⑯", "⑰", "⑱", "⑲", "⑳"
  ];

  function cssVar(name, fallback) {
    var val = getComputedStyle(document.documentElement).getPropertyValue(name);
    return val ? val.trim() : fallback;
  }

  function getPalette() {
    return {
      canvas: cssVar("--bg-canvas", "#F6F5F0"),
      surface: cssVar("--bg-surface", "#FFFFFF"),
      subtle: cssVar("--bg-subtle", "#EFECE4"),
      border: cssVar("--border-hairline", "#E2DDD2"),
      borderStrong: cssVar("--border-strong", "#CCC5B6"),
      textPrimary: cssVar("--text-primary", "#111827"),
      textSecondary: cssVar("--text-secondary", "#475569"),
      textMuted: cssVar("--text-muted", "#78716C"),
      sp500: cssVar("--sp500-line-alpha", "rgba(99, 102, 241, 0.65)"),
      sp500Solid: cssVar("--sp500-line", "#6366F1"),
      primary: cssVar("--series-primary", "#1E293B"),
      primaryFill: cssVar("--series-primary-fill", "rgba(30, 41, 59, 0.08)"),
      secondary: cssVar("--series-secondary", "#0F766E"),
      tertiary: cssVar("--series-tertiary", "#C2410C"),
      quaternary: cssVar("--series-quaternary", "#7C3AED"),
      z1: cssVar("--series-z1", "#64748B"),
      grid: cssVar("--chart-grid", "#E6E2D8"),
      axis: cssVar("--chart-axis", "#94A3B8"),
      recession: cssVar("--chart-recession", "rgba(148, 163, 184, 0.16)"),
      crosshair: cssVar("--chart-crosshair", "#64748B"),
      tooltipBg: cssVar("--tooltip-bg", "rgba(255, 255, 255, 0.96)"),
      tooltipBorder: cssVar("--tooltip-border", "#D6D1C4"),
      fontSans: cssVar("--font-sans", "system-ui, sans-serif"),
      fontMono: cssVar("--font-mono", "ui-monospace, monospace"),
      state: {
        BOTTOM_BUY: {
          fg: cssVar("--state-bottom-fg", "#047857"),
          bg: cssVar("--state-bottom-bg", "#D1FAE5"),
          band: cssVar("--state-bottom-band", "rgba(4, 120, 87, 0.10)")
        },
        TACTICAL_ARMED: {
          fg: cssVar("--state-armed-fg", "#0369A1"),
          bg: cssVar("--state-armed-bg", "#E0F2FE"),
          band: cssVar("--state-armed-band", "rgba(3, 105, 161, 0.10)")
        },
        TOP_ESCAPE: {
          fg: cssVar("--state-top-fg", "#B91C1C"),
          bg: cssVar("--state-top-bg", "#FEE2E2"),
          band: cssVar("--state-top-band", "rgba(185, 28, 28, 0.09)")
        },
        WATCH_ELEVATED: {
          fg: cssVar("--state-watch-fg", "#B45309"),
          bg: cssVar("--state-watch-bg", "#FEF3C7"),
          band: cssVar("--state-watch-band", "rgba(180, 83, 9, 0.10)")
        },
        NEUTRAL: {
          fg: cssVar("--state-neutral-fg", "#475569"),
          bg: cssVar("--state-neutral-bg", "#F1F5F9"),
          band: cssVar("--state-neutral-band", "rgba(71, 85, 105, 0.07)")
        }
      }
    };
  }

  function stateColors(stateCode, pal) {
    var p = pal || getPalette();
    return p.state[stateCode] || p.state.NEUTRAL;
  }

  function buildThemeObj(pal) {
    return {
      backgroundColor: "transparent",
      color: [pal.primary, pal.secondary, pal.tertiary, pal.sp500Solid, pal.quaternary, pal.z1],
      textStyle: {
        fontFamily: pal.fontSans,
        color: pal.textSecondary
      },
      title: {
        textStyle: { color: pal.textPrimary, fontWeight: 700 },
        subtextStyle: { color: pal.textMuted }
      },
      legend: {
        textStyle: { color: pal.textSecondary, fontSize: 12 },
        inactiveColor: pal.borderStrong
      },
      tooltip: {
        backgroundColor: pal.tooltipBg,
        borderColor: pal.tooltipBorder,
        borderWidth: 1,
        textStyle: { color: pal.textPrimary, fontSize: 12 }
      },
      timeAxis: {
        axisLine: { lineStyle: { color: pal.borderStrong } },
        axisTick: { lineStyle: { color: pal.borderStrong } },
        axisLabel: { color: pal.textMuted, fontFamily: pal.fontMono, fontSize: 11 },
        splitLine: { lineStyle: { color: pal.grid, type: "dashed" } }
      },
      categoryAxis: {
        axisLine: { lineStyle: { color: pal.borderStrong } },
        axisTick: { lineStyle: { color: pal.borderStrong } },
        axisLabel: { color: pal.textMuted, fontFamily: pal.fontMono, fontSize: 11 },
        splitLine: { lineStyle: { color: pal.grid, type: "dashed" } }
      },
      valueAxis: {
        axisLine: { show: false },
        axisTick: { show: false },
        axisLabel: { color: pal.textMuted, fontFamily: pal.fontMono, fontSize: 11 },
        splitLine: { lineStyle: { color: pal.grid, type: "dashed" } },
        nameTextStyle: { color: pal.textSecondary, fontSize: 11, fontWeight: 600 }
      },
      logAxis: {
        axisLine: { show: false },
        axisTick: { show: false },
        axisLabel: { color: pal.sp500Solid, fontFamily: pal.fontMono, fontSize: 11 },
        splitLine: { show: false },
        nameTextStyle: { color: pal.sp500Solid, fontSize: 11, fontWeight: 600 }
      }
    };
  }

  function registerThemes(activeTheme) {
    if (!global.echarts) return;
    var pal = getPalette();
    var themeObj = buildThemeObj(pal);
    var t = activeTheme || document.documentElement.getAttribute("data-theme") || "light";
    global.echarts.registerTheme("usmt-" + t, themeObj);
    var other = t === "dark" ? "light" : "dark";
    if (!global.echarts._usmtRegisteredOther) {
      global.echarts.registerTheme("usmt-" + other, themeObj);
      global.echarts._usmtRegisteredOther = true;
    }
  }

  function init(el, theme) {
    if (!global.echarts || !el) return null;
    var t = theme || document.documentElement.getAttribute("data-theme") || "light";
    registerThemes(t);
    var existing = global.echarts.getInstanceByDom(el);
    if (existing) {
      existing.dispose();
    }
    var chart = global.echarts.init(el, "usmt-" + t, { renderer: "canvas" });

    var timer = null;
    var observer = null;
    if (typeof ResizeObserver === "function") {
      observer = new ResizeObserver(function () {
        if (timer) clearTimeout(timer);
        timer = setTimeout(function () {
          if (chart && !chart.isDisposed()) {
            chart.resize();
          }
        }, 100);
      });
      observer.observe(el);
    }

    var origDispose = chart.dispose.bind(chart);
    chart.dispose = function () {
      if (timer) clearTimeout(timer);
      if (observer) {
        observer.disconnect();
        observer = null;
      }
      origDispose();
    };

    return chart;
  }

  function pairs(dates, values) {
    if (!Array.isArray(dates) || !Array.isArray(values)) return [];
    var len = Math.min(dates.length, values.length);
    var out = new Array(len);
    for (var i = 0; i < len; i++) {
      var v = values[i];
      out[i] = [dates[i], typeof v === "number" && isFinite(v) ? v : null];
    }
    return out;
  }

  function asOfValue(seriesPairs, targetIso) {
    if (!Array.isArray(seriesPairs) || !seriesPairs.length || !targetIso) return null;
    var lo = 0;
    var hi = seriesPairs.length - 1;
    var ans = -1;
    while (lo <= hi) {
      var mid = (lo + hi) >> 1;
      if (seriesPairs[mid][0] <= targetIso) {
        ans = mid;
        lo = mid + 1;
      } else {
        hi = mid - 1;
      }
    }
    if (ans < 0) {
      for (var f = 0; f < seriesPairs.length; f++) {
        if (seriesPairs[f][1] !== null && isFinite(seriesPairs[f][1])) {
          return { date: seriesPairs[f][0], value: seriesPairs[f][1], index: f };
        }
      }
      return null;
    }
    for (var i = ans; i >= 0; i--) {
      if (seriesPairs[i][1] !== null && isFinite(seriesPairs[i][1])) {
        return { date: seriesPairs[i][0], value: seriesPairs[i][1], index: i };
      }
    }
    return null;
  }

  function dataExtent(seriesPairs) {
    var min = Infinity;
    var max = -Infinity;
    for (var i = 0; i < seriesPairs.length; i++) {
      var v = seriesPairs[i][1];
      if (typeof v === "number" && isFinite(v)) {
        if (v < min) min = v;
        if (v > max) max = v;
      }
    }
    return isFinite(min) ? { min: min, max: max } : { min: 0, max: 1 };
  }

  function bandAreas(thresholds, metric, bounds) {
    if (!Array.isArray(thresholds)) return [];
    var pal = getPalette();
    var out = [];
    for (var i = 0; i < thresholds.length; i++) {
      var th = thresholds[i];
      if (!th || th.type !== "band") continue;
      if (metric && th.metric && th.metric !== metric) continue;
      var sc = stateColors(th.state, pal);
      var fromVal = th.from !== null && th.from !== undefined ? th.from : (bounds ? bounds.min : "min");
      var toVal = th.to !== null && th.to !== undefined ? th.to : (bounds ? bounds.max : "max");
      out.push([
        {
          name: th.label_zh || "",
          yAxis: fromVal,
          itemStyle: { color: sc.band },
          label: {
            show: Boolean(th.label_zh),
            position: "insideRight",
            color: sc.fg,
            fontSize: 10,
            fontWeight: 600,
            distance: 6
          }
        },
        { yAxis: toVal }
      ]);
    }
    return out;
  }

  function thresholdLines(thresholds, metric) {
    if (!Array.isArray(thresholds)) return [];
    var pal = getPalette();
    var out = [];
    for (var i = 0; i < thresholds.length; i++) {
      var th = thresholds[i];
      if (!th || th.type !== "line" || typeof th.value !== "number") continue;
      if (metric && th.metric && th.metric !== metric) continue;
      var sc = stateColors(th.state, pal);
      out.push({
        yAxis: th.value,
        name: th.label_zh || "",
        lineStyle: {
          color: sc.fg,
          type: "dashed",
          width: 1.2,
          opacity: 0.8
        },
        label: {
          show: Boolean(th.label_zh),
          formatter: th.label_zh + " (" + th.value + ")",
          position: "insideEndTop",
          color: sc.fg,
          fontSize: 10,
          fontWeight: 600,
          backgroundColor: pal.surface,
          padding: [1, 4],
          borderRadius: 2
        }
      });
    }
    return out;
  }

  function recessionAreas(recessions, minDate, maxDate, showLabel) {
    if (!Array.isArray(recessions) || !recessions.length) return [];
    var pal = getPalette();
    var withLabel = showLabel !== false;
    var out = [];
    for (var i = 0; i < recessions.length; i++) {
      var r = recessions[i];
      if (!r || !r.start || !r.end) continue;
      if (maxDate && r.start > maxDate) continue;
      if (minDate && r.end < minDate) continue;
      var s = minDate && r.start < minDate ? minDate : r.start;
      var e = maxDate && r.end > maxDate ? maxDate : r.end;
      out.push([
        {
          name: "衰退",
          xAxis: s,
          itemStyle: { color: pal.recession },
          label: {
            show: withLabel,
            position: "insideTop",
            color: pal.textMuted,
            fontSize: 10,
            distance: 4
          }
        },
        { xAxis: e }
      ]);
    }
    return out;
  }

  function eventPins(events, ids, seriesPairs, pal) {
    if (!Array.isArray(events) || !Array.isArray(ids) || !ids.length || !seriesPairs.length) {
      return [];
    }
    var p = pal || getPalette();
    var idSet = new Set(ids);
    var firstDate = seriesPairs[0][0];
    var lastDate = seriesPairs[seriesPairs.length - 1][0];
    var matched = [];

    for (var i = 0; i < events.length; i++) {
      var ev = events[i];
      if (!ev || !idSet.has(ev.id)) continue;
      if (ev.date < firstDate || ev.date > lastDate) continue;
      matched.push(ev);
    }

    matched.sort(function (a, b) {
      return a.date < b.date ? -1 : a.date > b.date ? 1 : 0;
    });

    var out = [];
    for (var k = 0; k < matched.length; k++) {
      var e = matched[k];
      var pt = asOfValue(seriesPairs, e.date);
      if (!pt) continue;
      var glyph = CIRCLED_NUMS[k] || String(k + 1);
      var symbol = "diamond";
      var color = p.state.WATCH_ELEVATED.fg;
      var symRotate = 0;
      if (e.kind === "top") {
        symbol = "triangle";
        color = p.state.TOP_ESCAPE.fg;
      } else if (e.kind === "bottom") {
        symbol = "circle";
        color = p.state.BOTTOM_BUY.fg;
      }
      out.push({
        name: glyph + " " + (e.label_zh || e.id),
        value: glyph,
        coord: [pt.date, pt.value],
        symbol: symbol,
        symbolSize: 15,
        symbolRotate: symRotate,
        itemStyle: {
          color: color,
          borderColor: p.surface,
          borderWidth: 1.5
        },
        label: {
          show: true,
          formatter: glyph,
          position: e.kind === "bottom" ? "bottom" : "top",
          distance: 5,
          color: color,
          fontSize: 11,
          fontWeight: 700,
          backgroundColor: p.surface,
          padding: [1, 3],
          borderRadius: 3
        },
        _usmtEventId: e.id,
        _usmtEventDate: e.date,
        _usmtEventLabel: e.label_zh || ""
      });
    }
    return out;
  }

  function bindPinClicks(chart) {
    if (!chart) return;
    chart.off("click");
    chart.on("click", function (params) {
      if (params && params.componentType === "markPoint" && params.data && params.data._usmtEventId) {
        if (USMT.app && typeof USMT.app.onEventPin === "function") {
          USMT.app.onEventPin(params.data._usmtEventId, params.data._usmtEventDate);
        }
      }
    });
  }

  function spxSeries(benchmark, freq, yAxisIndex, xAxisIndex, pal, minDate) {
    if (!benchmark || !benchmark[freq]) return null;
    var grp = benchmark[freq];
    var p = pal || getPalette();
    var allPairs = pairs(grp.dates, grp.close);
    if (minDate) {
      allPairs = allPairs.filter(function (pt) {
        return pt[0] >= minDate;
      });
    }
    return {
      name: "S&P 500",
      type: "line",
      xAxisIndex: typeof xAxisIndex === "number" ? xAxisIndex : 0,
      yAxisIndex: typeof yAxisIndex === "number" ? yAxisIndex : 1,
      data: allPairs,
      showSymbol: false,
      connectNulls: false,
      sampling: freq === "d" ? "lttb" : undefined,
      lineStyle: {
        color: p.sp500,
        width: 1.4
      },
      itemStyle: {
        color: p.sp500Solid
      },
      emphasis: { focus: "none" },
      z: 2
    };
  }

  function spxLogAxis(gridIndex, pal) {
    var p = pal || getPalette();
    return {
      type: "log",
      gridIndex: typeof gridIndex === "number" ? gridIndex : 0,
      position: "right",
      name: "S&P 500 (对数)",
      nameGap: 10,
      scale: true,
      minorSplitLine: { show: false },
      splitLine: { show: false },
      axisLabel: {
        color: p.sp500Solid,
        fontFamily: p.fontMono,
        fontSize: 10,
        formatter: function (v) {
          return v >= 1000 ? Math.round(v).toLocaleString("en-US") : String(v);
        }
      },
      nameTextStyle: {
        color: p.sp500Solid,
        fontSize: 11,
        fontWeight: 600
      }
    };
  }

  function shiftYears(isoDate, deltaYears) {
    if (!isoDate || isoDate.length < 10) return isoDate;
    var y = parseInt(isoDate.slice(0, 4), 10) + deltaYears;
    return String(y) + isoDate.slice(4, 10);
  }

  function addDays(isoDate, days) {
    if (!isoDate || isoDate.length < 10) return isoDate;
    var parts = isoDate.split("-");
    var dt = new Date(Date.UTC(parseInt(parts[0], 10), parseInt(parts[1], 10) - 1, parseInt(parts[2], 10)));
    dt.setUTCDate(dt.getUTCDate() + days);
    var y = dt.getUTCFullYear();
    var m = String(dt.getUTCMonth() + 1).padStart(2, "0");
    var d = String(dt.getUTCDate()).padStart(2, "0");
    return y + "-" + m + "-" + d;
  }

  var rangePresets = {
    all: null,
    y10: "rel:-10",
    y5: "rel:-5",
    y1: "rel:-1",
    dotcom: ["1999-01-01", "2003-06-30"],
    gfc: ["2007-01-01", "2009-12-31"],
    covid22: ["2020-01-01", "2022-12-31"],
    covid20: ["2019-09-01", "2021-03-31"],
    y1990: ["1990-01-01", null],
    y2014: ["2014-01-01", null],
    y2007: ["2007-12-01", null]
  };

  function resolveRange(key, firstDate, lastDate) {
    if (!key || key === "all") {
      return [firstDate || null, lastDate || null];
    }
    var spec = rangePresets[key];
    if (!spec) return [firstDate || null, lastDate || null];
    if (typeof spec === "string" && spec.indexOf("rel:") === 0) {
      var yrs = parseInt(spec.slice(4), 10);
      var start = shiftYears(lastDate, yrs);
      if (firstDate && start < firstDate) start = firstDate;
      return [start, lastDate];
    }
    if (Array.isArray(spec)) {
      var s = spec[0] || firstDate;
      var e = spec[1] || lastDate;
      if (firstDate && s && s < firstDate) s = firstDate;
      if (lastDate && e && e > lastDate) e = lastDate;
      return [s, e];
    }
    return [firstDate || null, lastDate || null];
  }

  function applyRange(chart, key, firstDate, lastDate) {
    if (!chart || chart.isDisposed()) return;
    var bounds = resolveRange(key, firstDate, lastDate);
    if (!bounds[0] || !bounds[1]) {
      chart.dispatchAction({ type: "dataZoom", start: 0, end: 100 });
      return;
    }
    chart.dispatchAction({
      type: "dataZoom",
      startValue: bounds[0],
      endValue: bounds[1]
    });
  }

  function escapeHtml(str) {
    return String(str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function defaultTooltipFormatter(valueFormatters) {
    var pal = getPalette();
    return function (params) {
      if (!Array.isArray(params) || !params.length) return "";
      var dateStr = "";
      for (var i = 0; i < params.length; i++) {
        if (params[i] && params[i].value && Array.isArray(params[i].value) && params[i].value[0]) {
          dateStr = String(params[i].value[0]).slice(0, 10);
          break;
        }
        if (params[i] && params[i].axisValueLabel) {
          dateStr = String(params[i].axisValueLabel).slice(0, 10);
          break;
        }
      }
      var lines = [
        '<div style="font-family:' + pal.fontMono + ';font-size:11px;font-weight:700;margin-bottom:5px;border-bottom:1px solid ' +
          pal.border + ';padding-bottom:3px;">' + escapeHtml(dateStr) + "</div>"
      ];
      var seen = {};
      for (var k = 0; k < params.length; k++) {
        var item = params[k];
        if (!item || !item.seriesName || seen[item.seriesName]) continue;
        if (item.seriesName.indexOf("_band_") === 0 || item.seriesName === "_focus_pulse") continue;
        var rawVal = Array.isArray(item.value) ? item.value[1] : item.value;
        if (rawVal === null || rawVal === undefined || !isFinite(rawVal)) continue;
        seen[item.seriesName] = true;
        var fn = valueFormatters && valueFormatters[item.seriesName];
        var formatted = fn ? fn(rawVal) : USMT.fmt.num(rawVal, 2);
        lines.push(
          '<div style="display:flex;align-items:center;justify-content:space-between;gap:14px;font-size:12px;line-height:1.5;">' +
            '<span style="display:inline-flex;align-items:center;gap:5px;">' +
              '<span style="display:inline-block;width:8px;height:8px;border-radius:50%;background:' +
                escapeHtml(item.color || pal.primary) + ';"></span>' +
              escapeHtml(item.seriesName) +
            "</span>" +
            '<strong style="font-family:' + pal.fontMono + ';font-variant-numeric:tabular-nums;">' +
              escapeHtml(formatted) +
            "</strong>" +
          "</div>"
        );
      }
      return lines.join("");
    };
  }

  function makeLegend(data, pal) {
    var p = pal || getPalette();
    var cfg = {
      type: "scroll",
      top: 2,
      left: 8,
      right: 8,
      itemWidth: 14,
      itemHeight: 8,
      itemGap: 12,
      pageButtonItemGap: 4,
      pageIconSize: 11,
      pageIconColor: p.textSecondary,
      pageIconInactiveColor: p.borderStrong,
      pageTextStyle: { color: p.textMuted, fontFamily: p.fontMono, fontSize: 10 },
      textStyle: { color: p.textSecondary, fontSize: 11 }
    };
    if (Array.isArray(data)) {
      cfg.data = data;
    }
    return cfg;
  }

  function baseOption(cfg) {
    var pal = getPalette();
    var grids = cfg.grids || [{ left: 56, right: 64, top: 36, bottom: 68 }];
    var xAxes = cfg.dataZoomXAxes || [0];
    var maxPts = cfg.maxPoints || 0;
    var initStart = cfg.startValue;
    var initEnd = cfg.endValue;

    var dzInside = {
      type: "inside",
      xAxisIndex: xAxes,
      filterMode: "filter"
    };
    var dzSlider = {
      type: "slider",
      xAxisIndex: xAxes,
      height: 22,
      bottom: 8,
      borderColor: pal.border,
      backgroundColor: pal.subtle,
      fillerColor: pal.primaryFill,
      handleStyle: { color: pal.surface, borderColor: pal.borderStrong },
      textStyle: { color: pal.textMuted, fontFamily: pal.fontMono, fontSize: 10 },
      filterMode: "filter"
    };

    if (initStart) {
      dzInside.startValue = initStart;
      dzSlider.startValue = initStart;
    }
    if (initEnd) {
      dzInside.endValue = initEnd;
      dzSlider.endValue = initEnd;
    }

    return {
      animation: false,
      grid: grids,
      axisPointer: {
        link: [{ xAxisIndex: "all" }],
        lineStyle: { color: pal.crosshair, type: "dashed", width: 1 }
      },
      tooltip: {
        trigger: "axis",
        confine: true,
        axisPointer: {
          type: "cross",
          crossStyle: { color: pal.crosshair },
          label: {
            backgroundColor: pal.textPrimary,
            color: pal.surface,
            fontFamily: pal.fontMono,
            fontSize: 10
          }
        },
        formatter: cfg.tooltipFormatter || defaultTooltipFormatter(cfg.valueFormatters)
      },
      legend: cfg.legend !== undefined ? cfg.legend : makeLegend(cfg.legendData, pal),
      dataZoom: [dzInside, dzSlider]
    };
  }

  function renderRangeControls(controlsEl, presets, activeKey, onSelect, extraBuilder) {
    if (!controlsEl) return;
    controlsEl.textContent = "";

    var leftGroup = document.createElement("div");
    leftGroup.className = "control-group";

    var lbl = document.createElement("span");
    lbl.className = "control-label";
    lbl.textContent = "区间快选";
    leftGroup.appendChild(lbl);

    var buttons = [];
    for (var i = 0; i < presets.length; i++) {
      (function (preset) {
        var btn = document.createElement("button");
        btn.type = "button";
        btn.className = "pill-btn" + (preset.key === activeKey ? " is-active" : "");
        btn.setAttribute("data-range", preset.key);
        btn.textContent = preset.label;
        btn.addEventListener("click", function () {
          for (var j = 0; j < buttons.length; j++) {
            buttons[j].classList.toggle("is-active", buttons[j] === btn);
          }
          onSelect(preset.key);
        });
        buttons.push(btn);
        leftGroup.appendChild(btn);
      })(presets[i]);
    }
    controlsEl.appendChild(leftGroup);

    if (typeof extraBuilder === "function") {
      var rightGroup = document.createElement("div");
      rightGroup.className = "control-group";
      extraBuilder(rightGroup);
      if (rightGroup.childNodes.length) {
        controlsEl.appendChild(rightGroup);
      }
    }

    return {
      setActive: function (key) {
        for (var j = 0; j < buttons.length; j++) {
          buttons[j].classList.toggle("is-active", buttons[j].getAttribute("data-range") === key);
        }
      }
    };
  }

  function focusDateOnChart(chart, isoDate, seriesPairs, seriesIndex) {
    if (!chart || chart.isDisposed() || !isoDate || !seriesPairs || !seriesPairs.length) return;
    var pt = asOfValue(seriesPairs, isoDate);
    if (!pt) return;

    var firstDate = seriesPairs[0][0];
    var lastDate = seriesPairs[seriesPairs.length - 1][0];
    var opt = chart.getOption();
    var dz = opt && opt.dataZoom && opt.dataZoom[0];

    var curStart = dz && dz.startValue ? String(dz.startValue).slice(0, 10) : null;
    var curEnd = dz && dz.endValue ? String(dz.endValue).slice(0, 10) : null;
    if (typeof (dz && dz.startValue) === "number") {
      curStart = new Date(dz.startValue).toISOString().slice(0, 10);
    }
    if (typeof (dz && dz.endValue) === "number") {
      curEnd = new Date(dz.endValue).toISOString().slice(0, 10);
    }

    var needsZoom = false;
    if (curStart && pt.date < curStart) needsZoom = true;
    if (curEnd && pt.date > curEnd) needsZoom = true;

    if (needsZoom) {
      var winStart = addDays(pt.date, -540);
      var winEnd = addDays(pt.date, 540);
      if (winStart < firstDate) winStart = firstDate;
      if (winEnd > lastDate) winEnd = lastDate;
      chart.dispatchAction({
        type: "dataZoom",
        startValue: winStart,
        endValue: winEnd
      });
    }

    var sIdx = typeof seriesIndex === "number" ? seriesIndex : 0;
    setTimeout(function () {
      if (chart.isDisposed()) return;
      var pixel = null;
      try {
        pixel = chart.convertToPixel({ seriesIndex: sIdx }, [pt.date, pt.value]);
      } catch (_e) {
        pixel = null;
      }
      if (Array.isArray(pixel) && isFinite(pixel[0]) && isFinite(pixel[1])) {
        chart.dispatchAction({
          type: "showTip",
          x: Math.round(pixel[0]),
          y: Math.round(pixel[1])
        });
      } else {
        chart.dispatchAction({
          type: "showTip",
          seriesIndex: sIdx,
          dataIndex: pt.index
        });
      }
      chart.dispatchAction({
        type: "highlight",
        seriesIndex: sIdx,
        dataIndex: pt.index
      });
      setTimeout(function () {
        if (!chart.isDisposed()) {
          chart.dispatchAction({
            type: "downplay",
            seriesIndex: sIdx,
            dataIndex: pt.index
          });
        }
      }, 1800);
    }, needsZoom ? 140 : 30);
  }

  USMT.charts = {
    getPalette: getPalette,
    stateColors: stateColors,
    registerThemes: registerThemes,
    init: init,
    pairs: pairs,
    asOfValue: asOfValue,
    dataExtent: dataExtent,
    bandAreas: bandAreas,
    thresholdLines: thresholdLines,
    recessionAreas: recessionAreas,
    eventPins: eventPins,
    bindPinClicks: bindPinClicks,
    spxSeries: spxSeries,
    spxLogAxis: spxLogAxis,
    shiftYears: shiftYears,
    addDays: addDays,
    rangePresets: rangePresets,
    resolveRange: resolveRange,
    applyRange: applyRange,
    escapeHtml: escapeHtml,
    defaultTooltipFormatter: defaultTooltipFormatter,
    makeLegend: makeLegend,
    baseOption: baseOption,
    renderRangeControls: renderRangeControls,
    focusDateOnChart: focusDateOnChart
  };
})(window);
