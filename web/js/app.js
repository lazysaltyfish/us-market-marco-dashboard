(function (global) {
  "use strict";

  var USMT = (global.USMT = global.USMT || { views: {}, state: {} });

  var DEFAULT_SPX_BY_VIEW = {
    "0-buffett": true,
    "1-shiller-ecy": false,
    "2-yield-curve": true,
    "3-hy-oas": false,
    "4-vix-term": false,
    "5-net-liquidity": true,
    "6-margin-debt": true
  };

  var SYNTH_ORDER = [
    { key: "TOP_ESCAPE", label: "逃顶警戒" },
    { key: "TACTICAL_ARMED", label: "右侧盯盘" },
    { key: "WATCH_ELEVATED", label: "偏热/警惕" },
    { key: "BOTTOM_BUY", label: "抄底击球" },
    { key: "NEUTRAL", label: "中性常态" }
  ];

  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined && text !== null) n.textContent = String(text);
    return n;
  }

  function safeStorageGet(key) {
    try {
      return global.localStorage ? global.localStorage.getItem(key) : null;
    } catch (_e) {
      return null;
    }
  }

  function safeStorageSet(key, val) {
    try {
      if (global.localStorage) global.localStorage.setItem(key, val);
    } catch (_e) {
      // Ignore storage errors in private / restricted file contexts
    }
  }

  var appState = {
    manifest: null,
    benchmark: null,
    activeId: null,
    activePayload: null,
    activeView: null,
    theme: "light",
    prefs: {
      showSpxByView: {},
      showEvents: true
    },
    switchSeq: 0,
    cardButtons: new Map()
  };

  var dom = {};

  function cacheDom() {
    dom.header = document.getElementById("app-header");
    dom.synth = document.getElementById("synthesis-banner");
    dom.toggleSpx = document.getElementById("toggle-spx");
    dom.toggleEvents = document.getElementById("toggle-events");
    dom.toggleTheme = document.getElementById("toggle-theme");
    dom.themeLabel = document.getElementById("theme-label");
    dom.cardStrip = document.getElementById("card-strip");
    dom.mobileBar = document.getElementById("mobile-sticky-bar");
    dom.mobileSelect = document.getElementById("mobile-view-select");
    dom.mobileBadge = document.getElementById("mobile-view-badge");
    dom.stage = document.getElementById("stage");
    dom.errorBanner = document.getElementById("error-banner");
    dom.viewHead = document.getElementById("view-head");
    dom.viewWidget = document.getElementById("view-widget");
    dom.viewControls = document.getElementById("view-controls");
    dom.viewChart = document.getElementById("view-chart");
    dom.viewExtra = document.getElementById("view-extra");
    dom.panelGuide = document.getElementById("panel-guide");
    dom.panelExtremes = document.getElementById("panel-extremes");
    dom.panelReviews = document.getElementById("panel-reviews");
    dom.footer = document.getElementById("app-footer");
  }

  function loadPrefs() {
    var savedTheme = safeStorageGet("usmt.theme");
    appState.theme = savedTheme === "dark" ? "dark" : "light";
    applyThemeDom(appState.theme);

    var rawPrefs = safeStorageGet("usmt.prefs");
    if (rawPrefs) {
      try {
        var parsed = JSON.parse(rawPrefs);
        if (parsed && typeof parsed === "object") {
          if (typeof parsed.showEvents === "boolean") {
            appState.prefs.showEvents = parsed.showEvents;
          }
          if (parsed.showSpxByView && typeof parsed.showSpxByView === "object") {
            appState.prefs.showSpxByView = parsed.showSpxByView;
          }
        }
      } catch (_e) {
        // Use defaults
      }
    }
  }

  function savePrefs() {
    safeStorageSet("usmt.prefs", JSON.stringify(appState.prefs));
  }

  function applyThemeDom(theme) {
    document.documentElement.setAttribute("data-theme", theme);
    if (dom.themeLabel) {
      dom.themeLabel.textContent = theme === "dark" ? "浅色研报" : "深色终端";
    }
  }

  function getShowSpx(indicatorId) {
    var map = appState.prefs.showSpxByView || {};
    if (typeof map[indicatorId] === "boolean") return map[indicatorId];
    return Boolean(DEFAULT_SPX_BY_VIEW[indicatorId]);
  }

  function currentOpts() {
    return {
      showSpx: getShowSpx(appState.activeId),
      showEvents: Boolean(appState.prefs.showEvents),
      theme: appState.theme
    };
  }

  function syncToolbarButtons() {
    var opts = currentOpts();
    if (dom.toggleSpx) {
      dom.toggleSpx.setAttribute("aria-pressed", String(opts.showSpx));
    }
    if (dom.toggleEvents) {
      dom.toggleEvents.setAttribute("aria-pressed", String(opts.showEvents));
    }
  }

  function showError(msg) {
    if (!dom.errorBanner) return;
    dom.errorBanner.textContent = msg;
    dom.errorBanner.hidden = false;
  }

  function clearError() {
    if (!dom.errorBanner) return;
    dom.errorBanner.textContent = "";
    dom.errorBanner.hidden = true;
  }

  function findIndicatorEntry(id) {
    if (!appState.manifest || !Array.isArray(appState.manifest.indicators)) return null;
    var list = appState.manifest.indicators;
    for (var i = 0; i < list.length; i++) {
      if (list[i].id === id) return list[i];
    }
    return null;
  }

  function resolveHashToId(rawHash) {
    var list = (appState.manifest && appState.manifest.indicators) || [];
    if (!list.length) return "0-buffett";
    var cleaned = (rawHash || "").replace(/^#/, "").trim().toLowerCase();
    if (!cleaned) return list[0].id;

    for (var i = 0; i < list.length; i++) {
      var item = list[i];
      if (
        item.id.toLowerCase() === cleaned ||
        (item.slug && item.slug.toLowerCase() === cleaned) ||
        String(item.index) === cleaned
      ) {
        return item.id;
      }
    }
    return list[0].id;
  }

  function normalizeHash(id) {
    var target = "#" + id;
    if (global.location.hash !== target) {
      try {
        if (global.history && typeof global.history.replaceState === "function") {
          global.history.replaceState(null, "", target);
        } else {
          global.location.hash = target;
        }
      } catch (_e) {
        // Ignore on restricted origins
      }
    }
  }

  function renderSynthesisBanner(manifest) {
    if (!dom.synth || !manifest) return;
    dom.synth.textContent = "";
    var synth = manifest.synthesis || {};
    var counts = synth.counts || {};

    var left = el("div", "synthesis-left");
    left.appendChild(el("span", "synthesis-label", "全景周期共振"));

    var chips = el("div", "synthesis-chips");
    var anyChip = false;
    for (var i = 0; i < SYNTH_ORDER.length; i++) {
      var item = SYNTH_ORDER[i];
      var cnt = counts[item.key] || 0;
      if (cnt <= 0) continue;
      anyChip = true;
      var st = USMT.fmt.state(item.key);
      chips.appendChild(
        el("span", "synth-chip num " + st.cls, st.icon + " " + cnt + " 项" + item.label)
      );
    }
    if (!anyChip && synth.summary_zh) {
      chips.appendChild(el("span", "synth-chip state-NEUTRAL", synth.summary_zh));
    }
    left.appendChild(chips);
    dom.synth.appendChild(left);

    var resText = synth.resonance_zh || synth.summary_zh || "";
    if (resText) {
      dom.synth.appendChild(el("div", "synthesis-resonance", resText));
    }
  }

  function renderCards(manifest) {
    if (!dom.cardStrip || !manifest) return;
    dom.cardStrip.textContent = "";
    appState.cardButtons.clear();
    if (dom.mobileSelect) dom.mobileSelect.textContent = "";

    var list = Array.isArray(manifest.indicators) ? manifest.indicators : [];
    for (var i = 0; i < list.length; i++) {
      (function (ind) {
        var card = ind.card || {};
        var reg = card.regime || {};
        var st = USMT.fmt.state(reg.state);
        var tagText = ind.tag_zh || ind.tagline_zh || ("#" + ind.index);
        var shortText = ind.short_zh || ind.title_zh || ind.id;

        var btn = document.createElement("button");
        btn.type = "button";
        btn.setAttribute("role", "tab");
        btn.className = "card card-state-" + (reg.state || "NEUTRAL");
        btn.setAttribute("data-id", ind.id);
        btn.setAttribute("aria-selected", "false");

        var topRow = el("div", "card-top");
        topRow.appendChild(el("span", "card-tag", tagText));
        if (ind.freshness && ind.freshness.stale) {
          var sDot = el("span", "card-stale-dot");
          sDot.title = "数据可能滞后，截止 " + USMT.fmt.date(ind.freshness.latest_obs);
          topRow.appendChild(sDot);
        }
        btn.appendChild(topRow);

        btn.appendChild(el("div", "card-name", shortText));

        var readRow = el("div", "card-reading-row");
        readRow.appendChild(el("span", "card-value num", card.display || "—"));
        var sec = card.secondary && card.secondary.display ? card.secondary.display : "";
        if (sec) {
          var secLabel = card.secondary.label_zh ? card.secondary.label_zh + " " : "";
          var secEl = el("span", "card-secondary num", sec);
          secEl.title = secLabel + sec;
          readRow.appendChild(secEl);
        }
        btn.appendChild(readRow);

        var badgeWrap = el("div", "card-badge-wrap");
        var badgeText = reg.badge_zh || (st.icon + " " + st.prefix + (reg.label_zh ? " · " + reg.label_zh : ""));
        var badgeEl = el("span", "signal-badge " + st.cls, badgeText);
        badgeEl.title = badgeText;
        badgeWrap.appendChild(badgeEl);
        btn.appendChild(badgeWrap);

        var svg = USMT.spark.create();
        var spark = card.spark || {};
        USMT.spark.render(svg, {
          values: spark.values || [],
          thresholds: spark.thresholds || [],
          state: reg.state || "NEUTRAL"
        });
        btn.appendChild(svg);

        btn.addEventListener("click", function () {
          selectIndicator(ind.id, true);
        });

        appState.cardButtons.set(ind.id, btn);
        dom.cardStrip.appendChild(btn);

        if (dom.mobileSelect) {
          var opt = document.createElement("option");
          opt.value = ind.id;
          opt.textContent = "#" + ind.index + " " + shortText + " · " + (card.display || "");
          dom.mobileSelect.appendChild(opt);
        }
      })(list[i]);
    }
  }

  function syncActiveCardUI(id) {
    appState.cardButtons.forEach(function (btn, key) {
      var active = key === id;
      btn.setAttribute("aria-selected", String(active));
      if (active && typeof btn.scrollIntoView === "function" && global.innerWidth < 768) {
        btn.scrollIntoView({ behavior: appState.switchSeq <= 1 ? "auto" : "smooth", inline: "center", block: "nearest" });
      }
    });

    var entry = findIndicatorEntry(id);
    if (dom.mobileSelect && entry) {
      dom.mobileSelect.value = id;
    }
    if (dom.mobileBadge && entry && entry.card && entry.card.regime) {
      var reg = entry.card.regime;
      var st = USMT.fmt.state(reg.state);
      dom.mobileBadge.className = "signal-badge " + st.cls;
      dom.mobileBadge.textContent = st.icon + " " + (reg.label_zh || st.prefix);
    }
  }

  function renderViewHead(payload, manifestEntry) {
    if (!dom.viewHead || !payload) return;
    dom.viewHead.textContent = "";

    var primaryMetric = USMT.fmt.primaryMetric(payload.id);
    var stats = payload.stats || {};
    var pStat = stats[primaryMetric] || stats[Object.keys(stats)[0]] || {};
    var reg = payload.regime || {};
    var st = USMT.fmt.state(reg.state);

    var left = el("div", "view-head-main");

    var titleRow = el("div", "view-title-row");
    titleRow.appendChild(el("span", "view-index-pill", "#" + payload.index));
    titleRow.appendChild(el("h2", "view-title", payload.title_zh || ""));
    if (payload.title_en) {
      titleRow.appendChild(el("span", "view-title-en", payload.title_en));
    }
    left.appendChild(titleRow);

    var regRow = el("div", "view-regime-row");
    var badgeTxt = reg.badge_zh || (st.icon + " " + st.prefix + (reg.label_zh ? " · " + reg.label_zh : ""));
    regRow.appendChild(el("span", "signal-badge " + st.cls, badgeTxt));
    if (reg.summary_zh) {
      regRow.appendChild(el("p", "view-regime-summary", reg.summary_zh));
    }
    left.appendChild(regRow);

    // Freshness line from manifest entry
    var fresh = (manifestEntry && manifestEntry.freshness) || null;
    var freshRow = el("div", "view-freshness num");
    var latestObs = (fresh && fresh.latest_obs) || payload.as_of || pStat.current_date;
    freshRow.appendChild(el("span", "fresh-chip", "最新数据截止 " + USMT.fmt.date(latestObs)));
    if (fresh && fresh.stale) {
      freshRow.appendChild(el("span", "fresh-chip fresh-chip-stale", "◆ 数据滞后"));
    }
    var comps = fresh && Array.isArray(fresh.components) ? fresh.components : [];
    for (var c = 0; c < comps.length; c++) {
      var comp = comps[c];
      if (!comp) continue;
      var txt = comp.series_id + ": " + USMT.fmt.date(comp.latest) + (comp.note_zh ? " (" + comp.note_zh + ")" : "");
      freshRow.appendChild(el("span", "fresh-chip", txt));
    }
    left.appendChild(freshRow);
    dom.viewHead.appendChild(left);

    // Right: Primary current figure + percentile + Z-score
    var right = el("div", "view-head-metrics");
    var big = el("div", "view-big-reading");
    var formattedCurrent = USMT.fmt.metricValue(payload.id, primaryMetric, pStat.current);
    big.appendChild(el("span", "view-big-value num", formattedCurrent));
    if (pStat.current_date) {
      big.appendChild(el("span", "view-big-date num", "@ " + USMT.fmt.date(pStat.current_date)));
    }
    right.appendChild(big);

    var pills = el("div", "view-stat-pills");
    if (USMT.fmt.isFiniteNum(pStat.pct)) {
      var p1 = el("span", "stat-pill num");
      p1.appendChild(document.createTextNode("历史分位 "));
      p1.appendChild(el("strong", "", USMT.fmt.pctile(pStat.pct)));
      pills.appendChild(p1);
    }
    if (USMT.fmt.isFiniteNum(pStat.z)) {
      var p2 = el("span", "stat-pill num");
      p2.appendChild(document.createTextNode("Z-Score "));
      p2.appendChild(el("strong", "", USMT.fmt.z(pStat.z)));
      pills.appendChild(p2);
    }
    if (pStat.window_start) {
      var p3 = el("span", "stat-pill num");
      p3.appendChild(document.createTextNode("统计窗口 "));
      p3.appendChild(el("strong", "", String(pStat.window_start).slice(0, 4) + "–至今"));
      pills.appendChild(p3);
    }
    right.appendChild(pills);
    dom.viewHead.appendChild(right);
  }

  function renderFooter(manifest) {
    if (!dom.footer || !manifest) return;
    dom.footer.textContent = "";

    var val = manifest.validation || {};
    var warnings = Array.isArray(val.warnings) ? val.warnings.filter(Boolean) : [];
    if (warnings.length) {
      var warnBox = el("div", "footer-warnings");
      warnBox.appendChild(el("strong", "", "数据校验提示："));
      warnBox.appendChild(document.createTextNode(warnings.join("；")));
      dom.footer.appendChild(warnBox);
    }

    var row1 = el("div", "footer-row");
    row1.appendChild(
      el(
        "span",
        "num",
        "Build " + (manifest.build_id || "dev") +
          " · 生成于 " + USMT.fmt.utcShort(manifest.generated_at) +
          " · 校验门禁 " + (val.ok ? "PASS" : "CHECK")
      )
    );
    row1.appendChild(
      el("span", "", "100% 公开权威数据源（FRED / Shiller / CBOE / FINRA / Yahoo）· 纯静态零外联运行")
    );
    dom.footer.appendChild(row1);
  }

  function unmountActiveView() {
    if (appState.activeView && typeof appState.activeView.unmount === "function") {
      try {
        appState.activeView.unmount();
      } catch (_e) {
        // Continue cleanup
      }
    }
    appState.activeView = null;
    if (dom.viewWidget) dom.viewWidget.textContent = "";
    if (dom.viewControls) dom.viewControls.textContent = "";
    if (dom.viewExtra) {
      dom.viewExtra.textContent = "";
      dom.viewExtra.hidden = true;
    }
  }

  function mountCurrentView() {
    unmountActiveView();
    var id = appState.activeId;
    var payload = appState.activePayload;
    var view = USMT.views[id];
    if (!payload || !view) {
      showError("未找到视图渲染器：" + id);
      return;
    }

    var entry = findIndicatorEntry(id);
    renderViewHead(payload, entry);
    syncToolbarButtons();

    var ctx = {
      payload: payload,
      benchmark: appState.benchmark,
      manifest: appState.manifest,
      els: {
        head: dom.viewHead,
        widget: dom.viewWidget,
        controls: dom.viewControls,
        chart: dom.viewChart,
        extra: dom.viewExtra
      },
      opts: currentOpts()
    };

    appState.activeView = view;
    view.mount(ctx);

    function onLocate(isoDate) {
      if (!isoDate) return;
      if (dom.viewChart) {
        dom.viewChart.scrollIntoView({ behavior: "smooth", block: "center" });
      }
      if (appState.activeView && typeof appState.activeView.focusDate === "function") {
        appState.activeView.focusDate(isoDate);
      }
    }

    USMT.panels.renderGuide(dom.panelGuide, payload, entry, appState.manifest);
    USMT.panels.renderExtremes(dom.panelExtremes, payload, appState.benchmark, onLocate);
    USMT.panels.renderReviews(dom.panelReviews, payload, onLocate);
  }

  function selectIndicator(id, updateHash) {
    if (!appState.manifest) return;
    var entry = findIndicatorEntry(id);
    var resolvedId = entry ? entry.id : appState.manifest.indicators[0].id;
    if (resolvedId === appState.activeId && appState.activePayload) {
      if (updateHash) normalizeHash(resolvedId);
      return;
    }

    var seq = ++appState.switchSeq;
    appState.activeId = resolvedId;
    syncActiveCardUI(resolvedId);
    if (updateHash) {
      normalizeHash(resolvedId);
    }
    clearError();

    var benchmarkPromise = appState.benchmark
      ? Promise.resolve(appState.benchmark)
      : USMT.data.load("benchmark");

    Promise.all([benchmarkPromise, USMT.data.load(resolvedId)])
      .then(function (results) {
        if (seq !== appState.switchSeq) return;
        appState.benchmark = results[0];
        appState.activePayload = results[1];
        mountCurrentView();
      })
      .catch(function (err) {
        if (seq !== appState.switchSeq) return;
        showError(err && err.message ? err.message : "数据文件加载失败：" + resolvedId);
      });
  }

  function bindGlobalEvents() {
    if (dom.toggleSpx) {
      dom.toggleSpx.addEventListener("click", function () {
        if (!appState.activeId) return;
        var next = !getShowSpx(appState.activeId);
        appState.prefs.showSpxByView[appState.activeId] = next;
        savePrefs();
        syncToolbarButtons();
        if (appState.activeView && typeof appState.activeView.update === "function") {
          appState.activeView.update(currentOpts());
        }
      });
    }

    if (dom.toggleEvents) {
      dom.toggleEvents.addEventListener("click", function () {
        appState.prefs.showEvents = !appState.prefs.showEvents;
        savePrefs();
        syncToolbarButtons();
        if (appState.activeView && typeof appState.activeView.update === "function") {
          appState.activeView.update(currentOpts());
        }
      });
    }

    if (dom.toggleTheme) {
      dom.toggleTheme.addEventListener("click", function () {
        appState.theme = appState.theme === "dark" ? "light" : "dark";
        safeStorageSet("usmt.theme", appState.theme);
        applyThemeDom(appState.theme);
        USMT.charts.registerThemes(appState.theme);
        if (appState.activePayload) {
          mountCurrentView();
        }
      });
    }

    if (dom.mobileSelect) {
      dom.mobileSelect.addEventListener("change", function () {
        selectIndicator(dom.mobileSelect.value, true);
      });
    }

    global.addEventListener("hashchange", function () {
      if (!appState.manifest) return;
      var nextId = resolveHashToId(global.location.hash);
      normalizeHash(nextId);
      selectIndicator(nextId, false);
    });

    global.addEventListener("keydown", function (ev) {
      if (ev.ctrlKey || ev.metaKey || ev.altKey) return;
      var tag = ev.target && ev.target.tagName ? ev.target.tagName.toLowerCase() : "";
      if (tag === "input" || tag === "textarea" || tag === "select" || (ev.target && ev.target.isContentEditable)) {
        return;
      }
      var list = (appState.manifest && appState.manifest.indicators) || [];
      if (!list.length) return;

      if (ev.key >= "1" && ev.key <= "7") {
        var idx = parseInt(ev.key, 10) - 1;
        if (list[idx]) {
          ev.preventDefault();
          selectIndicator(list[idx].id, true);
        }
        return;
      }

      if (ev.key === "ArrowLeft" || ev.key === "ArrowRight") {
        var curIdx = 0;
        for (var i = 0; i < list.length; i++) {
          if (list[i].id === appState.activeId) {
            curIdx = i;
            break;
          }
        }
        var nextIdx = ev.key === "ArrowRight"
          ? (curIdx + 1) % list.length
          : (curIdx - 1 + list.length) % list.length;
        ev.preventDefault();
        selectIndicator(list[nextIdx].id, true);
      }
    });

    // Show compact sticky bar on narrow screens when card strip scrolls out of view
    if (typeof IntersectionObserver === "function" && dom.cardStrip && dom.mobileBar) {
      var io = new IntersectionObserver(
        function (entries) {
          if (!entries.length) return;
          var isSmall = global.innerWidth < 768;
          dom.mobileBar.hidden = !(isSmall && !entries[0].isIntersecting);
        },
        { threshold: 0.05 }
      );
      io.observe(dom.cardStrip);
      global.addEventListener("resize", function () {
        if (global.innerWidth >= 768 && dom.mobileBar) {
          dom.mobileBar.hidden = true;
        }
      });
    }
  }

  function bootstrap() {
    cacheDom();
    loadPrefs();
    USMT.charts.registerThemes(appState.theme);
    bindGlobalEvents();

    USMT.data
      .load("manifest")
      .then(function (manifest) {
        appState.manifest = manifest;
        renderSynthesisBanner(manifest);
        renderCards(manifest);
        renderFooter(manifest);

        var startId = resolveHashToId(global.location.hash);
        normalizeHash(startId);
        selectIndicator(startId, false);
      })
      .catch(function (err) {
        showError(err && err.message ? err.message : "数据文件加载失败：./data/manifest");
      });
  }

  USMT.app = {
    onEventPin: function (eventId, isoDate) {
      USMT.panels.highlightReview(eventId, isoDate);
    },
    selectIndicator: selectIndicator,
    getState: function () {
      return appState;
    }
  };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", bootstrap);
  } else {
    bootstrap();
  }
})(window);
