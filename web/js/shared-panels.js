(function (global) {
  "use strict";

  var USMT = (global.USMT = global.USMT || { views: {}, state: {} });

  function el(tag, className, text) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function isSafeWebUrl(url) {
    if (typeof url !== "string" || !url) return false;
    try {
      var parsed = new URL(url);
      return parsed.protocol === "https:" || parsed.protocol === "http:";
    } catch (_e) {
      return false;
    }
  }

  function freqLabel(freq) {
    var map = { D: "日频", W: "周频", M: "月频", Q: "季频" };
    return map[freq] || freq || "—";
  }

  function signalTypeMeta(sigType) {
    switch (sigType) {
      case "top_escape":
        return { label: "▲ 逃顶复盘", cls: "state-TOP_ESCAPE", group: "top" };
      case "bottom_fish":
        return { label: "● 抄底复盘", cls: "state-BOTTOM_BUY", group: "bottom" };
      case "watch_warning":
        return { label: "◆ 预警观察", cls: "state-WATCH_ELEVATED", group: "lesson" };
      case "lesson":
        return { label: "◆ 盲区与启示", cls: "state-WATCH_ELEVATED", group: "lesson" };
      default:
        return { label: "○ 周期记录", cls: "state-NEUTRAL", group: "all" };
    }
  }

  function renderGuide(container, payload, manifestEntry, manifest) {
    if (!container || !payload) return;
    container.textContent = "";

    var head = el("div", "section-head");
    head.appendChild(el("h2", "section-title", "指标百科与实战判读指南"));
    head.appendChild(el("span", "section-sub", "核心逻辑 · 买卖纪律 · 盲区提示 · 权威溯源"));
    container.appendChild(head);

    var guide = payload.guide || {};
    var formula = payload.formula || {};
    var sources = Array.isArray(payload.sources) ? payload.sources : [];

    var grid = el("div", "guide-grid");

    // Column 1: What / Why / Formula
    var col1 = el("article", "guide-card");
    col1.appendChild(el("h3", "guide-card-title", "一、衡量本质与计算口径"));
    if (guide.what_zh) {
      col1.appendChild(el("p", "guide-text", guide.what_zh));
    }
    if (guide.why_zh) {
      col1.appendChild(el("p", "guide-text", guide.why_zh));
    }
    if (formula.text_zh || formula.expr) {
      var fbox = el("div", "formula-box");
      if (formula.text_zh) {
        fbox.appendChild(el("div", "formula-label", formula.text_zh));
      }
      if (formula.expr) {
        fbox.appendChild(el("code", "formula-code", formula.expr));
      }
      col1.appendChild(fbox);
    }
    grid.appendChild(col1);

    // Column 2: Playbook & Blind Spots
    var col2 = el("article", "guide-card");
    col2.appendChild(el("h3", "guide-card-title", "二、抄底逃顶纪律与核心盲区"));
    var howList = Array.isArray(guide.how_zh) ? guide.how_zh : [];
    if (howList.length) {
      col2.appendChild(el("div", "guide-subhead", "实战操作纪律"));
      var ul1 = el("ul", "guide-list");
      for (var i = 0; i < howList.length; i++) {
        ul1.appendChild(el("li", "", howList[i]));
      }
      col2.appendChild(ul1);
    }
    var blindList = Array.isArray(guide.blind_spots_zh) ? guide.blind_spots_zh : [];
    if (blindList.length) {
      col2.appendChild(el("div", "guide-subhead guide-blind-head", "单指标盲区与防坑提示"));
      var ul2 = el("ul", "guide-list");
      for (var j = 0; j < blindList.length; j++) {
        ul2.appendChild(el("li", "", blindList[j]));
      }
      col2.appendChild(ul2);
    }
    grid.appendChild(col2);

    // Column 3: Data Provenance
    var col3 = el("article", "guide-card");
    col3.appendChild(el("h3", "guide-card-title", "三、数据真实溯源名牌"));
    var srcList = el("div", "source-list");
    for (var k = 0; k < sources.length; k++) {
      var s = sources[k];
      if (!s) continue;
      var item = el("div", "source-item");
      item.appendChild(el("div", "source-name", s.name || s.series_id || "未知数据源"));

      var meta = el("div", "source-meta num");
      if (s.series_id) meta.appendChild(el("span", "", "序列: " + s.series_id));
      if (s.freq) meta.appendChild(el("span", "", freqLabel(s.freq)));
      if (s.units) meta.appendChild(el("span", "", "单位: " + s.units));
      if (s.first || s.last) {
        meta.appendChild(el("span", "", (s.first || "?") + " → " + (s.last || "?")));
      }
      if (s.fetched_at) {
        meta.appendChild(el("span", "", "抓取: " + USMT.fmt.utcShort(s.fetched_at)));
      }
      item.appendChild(meta);

      if (s.url && isSafeWebUrl(s.url)) {
        var anchor = el("a", "source-url", s.url);
        anchor.href = s.url;
        anchor.target = "_blank";
        anchor.rel = "noopener noreferrer";
        item.appendChild(anchor);
      }
      if (s.note_zh) {
        item.appendChild(el("div", "source-note", s.note_zh));
      }
      srcList.appendChild(item);
    }

    var buildStamp = el("div", "source-meta num");
    var genAt = payload.generated_at || (manifest && manifest.generated_at);
    var asOf = payload.as_of || (manifestEntry && manifestEntry.as_of);
    buildStamp.appendChild(el("span", "", "主序列截止: " + USMT.fmt.date(asOf)));
    if (genAt) {
      buildStamp.appendChild(el("span", "", "构建时间: " + USMT.fmt.utcShort(genAt)));
    }
    col3.appendChild(srcList);
    col3.appendChild(buildStamp);
    grid.appendChild(col3);

    container.appendChild(grid);

    if (payload.current_note_zh && String(payload.current_note_zh).trim()) {
      var callout = el("div", "current-note-callout");
      callout.appendChild(el("div", "current-note-label", "当期跟踪研判笔记"));
      callout.appendChild(el("div", "", payload.current_note_zh));
      container.appendChild(callout);
    }
  }

  function buildExtremesTable(titleText, badgeCls, rows, primaryStat, primaryMetric, indicatorId, latestSpx, onLocate) {
    var col = el("div", "extremes-col");
    var colHead = el("div", "extremes-col-head");
    var h3 = el("h3", "extremes-col-title");
    var dot = el("span", "signal-badge " + badgeCls, titleText);
    h3.appendChild(dot);
    colHead.appendChild(h3);
    col.appendChild(colHead);

    var wrap = el("div", "table-scroll");
    var table = el("table", "data-table");

    var thead = document.createElement("thead");
    var htr = document.createElement("tr");
    var headers = [
      { label: "日期", right: false },
      { label: "周期节点", right: false },
      { label: "指标极值", right: true },
      { label: "S&P 500", right: true },
      { label: "后6M", right: true },
      { label: "后1Y", right: true },
      { label: "后2Y", right: true },
      { label: "定位", right: true }
    ];
    for (var h = 0; h < headers.length; h++) {
      htr.appendChild(el("th", headers[h].right ? "col-right" : "", headers[h].label));
    }
    thead.appendChild(htr);
    table.appendChild(thead);

    var tbody = document.createElement("tbody");

    // Pinned current row
    if (primaryStat && USMT.fmt.isFiniteNum(primaryStat.current)) {
      var curTr = el("tr", "row-current");
      curTr.appendChild(el("td", "num", USMT.fmt.date(primaryStat.current_date)));
      curTr.appendChild(el("td", "", "当前最新状态"));

      var curValTd = el("td", "col-right num");
      curValTd.appendChild(el("span", "ext-val-main", USMT.fmt.metricValue(indicatorId, primaryMetric, primaryStat.current)));
      var curSub = [];
      if (USMT.fmt.isFiniteNum(primaryStat.z)) curSub.push(USMT.fmt.z(primaryStat.z));
      if (USMT.fmt.isFiniteNum(primaryStat.pct)) curSub.push(USMT.fmt.pctile(primaryStat.pct));
      if (curSub.length) {
        curValTd.appendChild(el("span", "ext-val-sub", curSub.join(" · ")));
      }
      curTr.appendChild(curValTd);

      curTr.appendChild(el("td", "col-right num", USMT.fmt.isFiniteNum(latestSpx) ? USMT.fmt.num(latestSpx, 2) : "—"));
      curTr.appendChild(el("td", "col-right num ret-na", "—"));
      curTr.appendChild(el("td", "col-right num ret-na", "—"));
      curTr.appendChild(el("td", "col-right num ret-na", "—"));

      var curActTd = el("td", "col-right");
      var curBtn = el("button", "locate-btn", "定位当前");
      curBtn.type = "button";
      curBtn.addEventListener("click", function () {
        if (typeof onLocate === "function" && primaryStat.current_date) {
          onLocate(primaryStat.current_date);
        }
      });
      curActTd.appendChild(curBtn);
      curTr.appendChild(curActTd);
      tbody.appendChild(curTr);
    }

    for (var i = 0; i < rows.length; i++) {
      (function (row) {
        var tr = document.createElement("tr");
        tr.appendChild(el("td", "num", USMT.fmt.date(row.date)));
        tr.appendChild(el("td", "", row.event_label_zh || "—"));

        var valTd = el("td", "col-right num");
        valTd.appendChild(el("span", "ext-val-main", USMT.fmt.metricValue(indicatorId, row.metric || primaryMetric, row.value)));
        var subParts = [];
        if (USMT.fmt.isFiniteNum(row.z)) subParts.push(USMT.fmt.z(row.z));
        if (USMT.fmt.isFiniteNum(row.pct)) subParts.push(USMT.fmt.pctile(row.pct));
        if (subParts.length) {
          valTd.appendChild(el("span", "ext-val-sub", subParts.join(" · ")));
        }
        tr.appendChild(valTd);

        tr.appendChild(el("td", "col-right num", USMT.fmt.isFiniteNum(row.spx_close) ? USMT.fmt.num(row.spx_close, 2) : "—"));

        var fwd = row.spx_fwd || {};
        var f6 = USMT.fmt.fwd(fwd["6m"]);
        var f12 = USMT.fmt.fwd(fwd["12m"]);
        var f24 = USMT.fmt.fwd(fwd["24m"]);
        tr.appendChild(el("td", "col-right num " + f6.cls, f6.text));
        tr.appendChild(el("td", "col-right num " + f12.cls, f12.text));
        tr.appendChild(el("td", "col-right num " + f24.cls, f24.text));

        var actTd = el("td", "col-right");
        var btn = el("button", "locate-btn", "定位图表 ↗");
        btn.type = "button";
        btn.addEventListener("click", function () {
          if (typeof onLocate === "function" && row.date) {
            onLocate(row.date);
          }
        });
        actTd.appendChild(btn);
        tr.appendChild(actTd);

        tbody.appendChild(tr);
      })(rows[i]);
    }

    if (!rows.length) {
      var emptyTr = document.createElement("tr");
      var emptyTd = el("td", "ret-na", "暂无极值记录");
      emptyTd.colSpan = 8;
      emptyTr.appendChild(emptyTd);
      tbody.appendChild(emptyTr);
    }

    table.appendChild(tbody);
    wrap.appendChild(table);
    col.appendChild(wrap);
    return col;
  }

  function renderExtremes(container, payload, benchmark, onLocate) {
    if (!container || !payload) return;
    container.textContent = "";

    var head = el("div", "section-head");
    head.appendChild(el("h2", "section-title", "对应历史时刻极值对照表"));
    head.appendChild(el("span", "section-sub", "点击「定位图表 ↗」将自动缩放并高亮对应历史坐标"));
    container.appendChild(head);

    var primaryMetric = USMT.fmt.primaryMetric(payload.id);
    var stats = payload.stats || {};
    var primaryStat = stats[primaryMetric] || stats[Object.keys(stats)[0]] || null;

    var latestSpx = null;
    if (benchmark && benchmark.d && Array.isArray(benchmark.d.close) && benchmark.d.close.length) {
      for (var b = benchmark.d.close.length - 1; b >= 0; b--) {
        if (USMT.fmt.isFiniteNum(benchmark.d.close[b])) {
          latestSpx = benchmark.d.close[b];
          break;
        }
      }
    }

    var allExt = Array.isArray(payload.extremes) ? payload.extremes : [];
    var primaryExt = allExt.filter(function (item) {
      return !primaryMetric || !item.metric || item.metric === primaryMetric;
    });
    var sourceExt = primaryExt.length ? primaryExt : allExt;

    var peaks = sourceExt
      .filter(function (x) { return x && x.kind === "peak"; })
      .sort(function (a, b) { return (a.rank || 99) - (b.rank || 99); });
    var troughs = sourceExt
      .filter(function (x) { return x && x.kind === "trough"; })
      .sort(function (a, b) { return (a.rank || 99) - (b.rank || 99); });

    // For indicators where HIGH value = bottom opportunity (ECY, HY OAS, VIX ratio), adjust titles clearly
    var highIsBottom = payload.id === "1-shiller-ecy" || payload.id === "3-hy-oas" || payload.id === "4-vix-term";
    var peakTitle = highIsBottom ? "● 历次周期高位极值（恐慌 / 高赔率区）" : "▲ 历次周期高位极值（泡沫 / 过热大顶）";
    var peakCls = highIsBottom ? "state-BOTTOM_BUY" : "state-TOP_ESCAPE";
    var troughTitle = highIsBottom ? "▲ 历次周期低位极值（过热 / 自满区间）" : "● 历次周期低位极值（出清 / 深度大底）";
    var troughCls = highIsBottom ? "state-TOP_ESCAPE" : "state-BOTTOM_BUY";

    var grid = el("div", "extremes-grid");
    grid.appendChild(
      buildExtremesTable(peakTitle, peakCls, peaks, primaryStat, primaryMetric, payload.id, latestSpx, onLocate)
    );
    grid.appendChild(
      buildExtremesTable(troughTitle, troughCls, troughs, primaryStat, primaryMetric, payload.id, latestSpx, onLocate)
    );
    container.appendChild(grid);
  }

  var _reviewCtrl = null;

  function renderReviews(container, payload, onLocate) {
    if (!container || !payload) return;
    container.textContent = "";

    var reviews = Array.isArray(payload.reviews) ? payload.reviews.slice() : [];
    var activeFilter = "all";
    var sortOrder = "desc"; // latest first by default

    var head = el("div", "section-head");
    head.appendChild(el("h2", "section-title", "结构化历史复盘点评时间轴"));
    head.appendChild(el("span", "section-sub", "与主图表历史事件图钉双向联动 · 全部数据自动从本地数据库注入"));
    container.appendChild(head);

    var counts = { all: reviews.length, top: 0, bottom: 0, lesson: 0 };
    for (var c = 0; c < reviews.length; c++) {
      var g = signalTypeMeta(reviews[c].signal_type).group;
      if (counts[g] !== undefined) counts[g]++;
    }

    var toolbar = el("div", "reviews-toolbar");
    var filterWrap = el("div", "review-filters");
    var filterDefs = [
      { key: "all", label: "全部复盘 (" + counts.all + ")" },
      { key: "top", label: "▲ 逃顶复盘 (" + counts.top + ")" },
      { key: "bottom", label: "● 抄底复盘 (" + counts.bottom + ")" },
      { key: "lesson", label: "◆ 盲区与误判 (" + counts.lesson + ")" }
    ];
    var filterBtns = [];

    function updateFilterButtons() {
      for (var i = 0; i < filterBtns.length; i++) {
        filterBtns[i].classList.toggle("is-active", filterBtns[i].getAttribute("data-filter") === activeFilter);
      }
    }

    for (var f = 0; f < filterDefs.length; f++) {
      (function (def) {
        var btn = el("button", "pill-btn" + (def.key === activeFilter ? " is-active" : ""), def.label);
        btn.type = "button";
        btn.setAttribute("data-filter", def.key);
        btn.addEventListener("click", function () {
          activeFilter = def.key;
          updateFilterButtons();
          drawCards();
        });
        filterBtns.push(btn);
        filterWrap.appendChild(btn);
      })(filterDefs[f]);
    }
    toolbar.appendChild(filterWrap);

    var sortBtn = el("button", "pill-btn", "排序：最新 → 2000");
    sortBtn.type = "button";
    sortBtn.addEventListener("click", function () {
      sortOrder = sortOrder === "desc" ? "asc" : "desc";
      sortBtn.textContent = sortOrder === "desc" ? "排序：最新 → 2000" : "排序：2000 → 最新";
      drawCards();
    });
    toolbar.appendChild(sortBtn);
    container.appendChild(toolbar);

    var timeline = el("div", "review-timeline");
    container.appendChild(timeline);

    var primaryMetric = USMT.fmt.primaryMetric(payload.id);

    function drawCards() {
      timeline.textContent = "";
      var list = reviews.filter(function (r) {
        if (activeFilter === "all") return true;
        return signalTypeMeta(r.signal_type).group === activeFilter;
      });
      list.sort(function (a, b) {
        var da = a.date || "";
        var db = b.date || "";
        return sortOrder === "desc"
          ? (db < da ? -1 : db > da ? 1 : 0)
          : (da < db ? -1 : da > db ? 1 : 0);
      });

      if (!list.length) {
        timeline.appendChild(el("div", "reviews-empty", "当前筛选条件下暂无复盘点评记录。"));
        return;
      }

      for (var i = 0; i < list.length; i++) {
        (function (rev) {
          var meta = signalTypeMeta(rev.signal_type);
          var card = el("article", "review-card review-type-" + (rev.signal_type || "other"));
          if (rev.date) {
            card.id = "review-" + rev.date;
            card.setAttribute("data-date", rev.date);
          }
          if (rev.event_id) {
            card.setAttribute("data-event-id", rev.event_id);
          }

          var metaRow = el("div", "review-meta-row");
          var metaLeft = el("div", "review-meta-left");

          var dateBtn = el("button", "review-date-btn", USMT.fmt.date(rev.date));
          dateBtn.type = "button";
          dateBtn.title = "点击在主图表定位该历史时刻";
          dateBtn.addEventListener("click", function () {
            if (typeof onLocate === "function" && rev.date) onLocate(rev.date);
          });
          metaLeft.appendChild(dateBtn);
          metaLeft.appendChild(el("span", "signal-badge " + meta.cls, meta.label));
          metaRow.appendChild(metaLeft);

          // Auto data capsule from SQLite
          var auto = rev.auto || null;
          if (auto) {
            var cap = el("div", "review-capsule num");
            var valText = USMT.fmt.metricValue(payload.id, auto.metric || primaryMetric, auto.value);
            cap.appendChild(el("span", "", "当时读数 " + valText));
            if (USMT.fmt.isFiniteNum(auto.pct)) {
              cap.appendChild(el("span", "review-capsule-sep", "|"));
              cap.appendChild(el("span", "", USMT.fmt.pctile(auto.pct)));
            }
            if (USMT.fmt.isFiniteNum(auto.spx_close)) {
              cap.appendChild(el("span", "review-capsule-sep", "|"));
              cap.appendChild(el("span", "", "标普 " + USMT.fmt.num(auto.spx_close, 2)));
            }
            var fwd12 = auto.spx_fwd && auto.spx_fwd["12m"];
            if (USMT.fmt.isFiniteNum(fwd12)) {
              var f12 = USMT.fmt.fwd(fwd12);
              cap.appendChild(el("span", "review-capsule-sep", "|"));
              var fSpan = el("span", f12.cls, "1年后 " + f12.text);
              cap.appendChild(fSpan);
            }
            metaRow.appendChild(cap);
          }
          card.appendChild(metaRow);

          var headBtn = el("button", "review-headline-btn", rev.headline_zh || "历史节点复盘");
          headBtn.type = "button";
          headBtn.title = "点击在主图表定位该历史时刻";
          headBtn.addEventListener("click", function () {
            if (typeof onLocate === "function" && rev.date) onLocate(rev.date);
          });
          card.appendChild(headBtn);

          if (rev.body_zh) {
            card.appendChild(el("p", "review-body", rev.body_zh));
          }

          var notes = Array.isArray(rev.user_notes_zh) ? rev.user_notes_zh : [];
          if (notes.length) {
            var notesWrap = el("div", "review-notes");
            for (var n = 0; n < notes.length; n++) {
              if (!notes[n]) continue;
              notesWrap.appendChild(el("blockquote", "review-note-callout", notes[n]));
            }
            if (notesWrap.childNodes.length) {
              card.appendChild(notesWrap);
            }
          }

          var tags = Array.isArray(rev.tags) ? rev.tags : [];
          if (tags.length) {
            var tagWrap = el("div", "review-tags");
            for (var t = 0; t < tags.length; t++) {
              tagWrap.appendChild(el("span", "review-tag", "#" + tags[t]));
            }
            card.appendChild(tagWrap);
          }

          timeline.appendChild(card);
        })(list[i]);
      }
    }

    drawCards();

    // Maintenance hint (frontend-plan §5.3)
    var hint = el("div", "reviews-hint");
    hint.appendChild(document.createTextNode("复盘数据源于 "));
    hint.appendChild(el("code", "", "content/commentary/" + payload.id + ".yaml"));
    hint.appendChild(document.createTextNode("，编辑保存后运行 "));
    hint.appendChild(el("code", "", "python3 -m tracker build --offline"));
    hint.appendChild(document.createTextNode(" 即可离线更新。"));
    container.appendChild(hint);

    _reviewCtrl = {
      highlight: function (eventId, isoDate) {
        if (activeFilter !== "all") {
          activeFilter = "all";
          updateFilterButtons();
          drawCards();
        }
        var target = null;
        var cards = timeline.querySelectorAll(".review-card");
        for (var i = 0; i < cards.length; i++) {
          cards[i].classList.remove("is-highlighted");
        }
        if (eventId) {
          for (var j = 0; j < cards.length; j++) {
            if (cards[j].getAttribute("data-event-id") === eventId) {
              target = cards[j];
              break;
            }
          }
        }
        if (!target && isoDate) {
          var bestDiff = Infinity;
          var targetMs = Date.parse(isoDate);
          for (var k = 0; k < cards.length; k++) {
            var d = cards[k].getAttribute("data-date");
            if (!d) continue;
            var diff = Math.abs(Date.parse(d) - targetMs);
            if (diff < bestDiff && diff <= 120 * 86400000) {
              bestDiff = diff;
              target = cards[k];
            }
          }
        }
        if (target) {
          target.classList.add("is-highlighted");
          target.scrollIntoView({ behavior: "smooth", block: "center" });
          setTimeout(function () {
            target.classList.remove("is-highlighted");
          }, 3200);
          return true;
        }
        return false;
      }
    };
  }

  function highlightReview(eventId, isoDate) {
    return _reviewCtrl ? _reviewCtrl.highlight(eventId, isoDate) : false;
  }

  USMT.panels = {
    renderGuide: renderGuide,
    renderExtremes: renderExtremes,
    renderReviews: renderReviews,
    highlightReview: highlightReview
  };
})(window);
