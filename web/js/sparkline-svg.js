(function (global) {
  "use strict";

  var USMT = (global.USMT = global.USMT || { views: {}, state: {} });

  var _svgNs = null;
  function getSvgNs(refEl) {
    if (refEl && refEl.namespaceURI && refEl.namespaceURI.indexOf("svg") !== -1) {
      return refEl.namespaceURI;
    }
    if (!_svgNs) {
      var probe = document.createElement("div");
      probe.innerHTML = "<svg></svg>";
      _svgNs = probe.firstChild ? probe.firstChild.namespaceURI : "";
    }
    return _svgNs;
  }

  function svgEl(ns, tag, attrs) {
    var el = document.createElementNS(ns, tag);
    if (attrs) {
      var keys = Object.keys(attrs);
      for (var i = 0; i < keys.length; i++) {
        el.setAttribute(keys[i], String(attrs[keys[i]]));
      }
    }
    return el;
  }

  function stateColorVar(stateCode) {
    switch (stateCode) {
      case "BOTTOM_BUY":
        return "var(--state-bottom-fg)";
      case "TACTICAL_ARMED":
        return "var(--state-armed-fg)";
      case "TOP_ESCAPE":
        return "var(--state-top-fg)";
      case "WATCH_ELEVATED":
        return "var(--state-watch-fg)";
      default:
        return "var(--series-primary)";
    }
  }

  function create() {
    var ns = getSvgNs();
    return svgEl(ns, "svg", {
      viewBox: "0 0 140 36",
      preserveAspectRatio: "none",
      class: "card-spark",
      "aria-hidden": "true"
    });
  }

  function render(svg, opts) {
    if (!svg) return;
    var ns = getSvgNs(svg);
    while (svg.firstChild) {
      svg.removeChild(svg.firstChild);
    }

    var values = (opts && Array.isArray(opts.values)) ? opts.values : [];
    var thresholds = (opts && Array.isArray(opts.thresholds)) ? opts.thresholds : [];
    var stateCode = (opts && opts.state) || "NEUTRAL";

    var W = 140;
    var H = 36;
    var padX = 3;
    var padY = 4;

    var min = Infinity;
    var max = -Infinity;
    var finiteCount = 0;
    var lastIdx = -1;

    for (var i = 0; i < values.length; i++) {
      var v = values[i];
      if (typeof v === "number" && isFinite(v)) {
        if (v < min) min = v;
        if (v > max) max = v;
        finiteCount++;
        lastIdx = i;
      }
    }

    for (var t = 0; t < thresholds.length; t++) {
      var tv = thresholds[t] && thresholds[t].value;
      if (typeof tv === "number" && isFinite(tv)) {
        if (tv < min) min = tv;
        if (tv > max) max = tv;
      }
    }

    if (finiteCount === 0 || !isFinite(min) || !isFinite(max)) {
      return;
    }

    var span = max - min;
    if (span < 1e-9) {
      span = Math.abs(max) * 0.1 || 1;
      min -= span / 2;
      max += span / 2;
    } else {
      var pad = span * 0.06;
      min -= pad;
      max += pad;
    }

    var n = values.length;
    function xOf(idx) {
      if (n <= 1) return W - padX;
      return padX + (idx / (n - 1)) * (W - padX * 2 - 2);
    }

    function yOf(val) {
      var ratio = (val - min) / (max - min);
      return H - padY - ratio * (H - padY * 2);
    }

    for (var k = 0; k < thresholds.length; k++) {
      var th = thresholds[k];
      if (!th || typeof th.value !== "number" || !isFinite(th.value)) continue;
      var ty = yOf(th.value);
      svg.appendChild(
        svgEl(ns, "line", {
          x1: padX,
          y1: ty.toFixed(1),
          x2: W - padX,
          y2: ty.toFixed(1),
          stroke: stateColorVar(th.state),
          "stroke-width": "0.9",
          "stroke-dasharray": "3 2.5",
          "stroke-opacity": "0.55"
        })
      );
    }

    var strokeColor = stateColorVar(stateCode);
    var segments = [];
    var current = [];

    for (var j = 0; j < n; j++) {
      var val = values[j];
      if (typeof val === "number" && isFinite(val)) {
        current.push([xOf(j), yOf(val)]);
      } else if (current.length) {
        segments.push(current);
        current = [];
      }
    }
    if (current.length) {
      segments.push(current);
    }

    for (var s = 0; s < segments.length; s++) {
      var seg = segments[s];
      if (seg.length >= 2) {
        var pts = [];
        for (var p = 0; p < seg.length; p++) {
          pts.push(seg[p][0].toFixed(1) + "," + seg[p][1].toFixed(1));
        }
        var areaPts =
          seg[0][0].toFixed(1) + "," + (H - 1) + " " +
          pts.join(" ") + " " +
          seg[seg.length - 1][0].toFixed(1) + "," + (H - 1);

        svg.appendChild(
          svgEl(ns, "polygon", {
            points: areaPts,
            fill: strokeColor,
            "fill-opacity": "0.08"
          })
        );
        svg.appendChild(
          svgEl(ns, "polyline", {
            points: pts.join(" "),
            fill: "none",
            stroke: strokeColor,
            "stroke-width": "1.6",
            "stroke-linecap": "round",
            "stroke-linejoin": "round"
          })
        );
      }
    }

    if (lastIdx >= 0) {
      var lx = xOf(lastIdx).toFixed(1);
      var ly = yOf(values[lastIdx]).toFixed(1);
      svg.appendChild(
        svgEl(ns, "circle", {
          cx: lx,
          cy: ly,
          r: "2.8",
          fill: strokeColor,
          class: "spark-dot-pulse"
        })
      );
      svg.appendChild(
        svgEl(ns, "circle", {
          cx: lx,
          cy: ly,
          r: "2.6",
          fill: strokeColor,
          stroke: "var(--bg-surface)",
          "stroke-width": "1",
          class: "spark-dot"
        })
      );
    }
  }

  USMT.spark = {
    create: create,
    render: render
  };
})(window);
