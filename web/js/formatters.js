(function (global) {
  "use strict";

  var USMT = (global.USMT = global.USMT || { views: {}, state: {} });

  function isFiniteNum(v) {
    return typeof v === "number" && isFinite(v);
  }

  function num(v, d) {
    if (!isFiniteNum(v)) return "—";
    var digits = typeof d === "number" ? d : 1;
    return v.toLocaleString("en-US", {
      minimumFractionDigits: digits,
      maximumFractionDigits: digits
    });
  }

  function pct(v, d) {
    if (!isFiniteNum(v)) return "—";
    var digits = typeof d === "number" ? d : 1;
    return v.toFixed(digits) + "%";
  }

  function signedPct(v, d) {
    if (!isFiniteNum(v)) return "—";
    var digits = typeof d === "number" ? d : 1;
    var sign = v > 0 ? "+" : "";
    return sign + v.toFixed(digits) + "%";
  }

  function pp(v, d) {
    if (!isFiniteNum(v)) return "—";
    var digits = typeof d === "number" ? d : 1;
    var sign = v > 0 ? "+" : "";
    return sign + v.toFixed(digits) + "pp";
  }

  function bps(vPct) {
    if (!isFiniteNum(vPct)) return "—";
    return Math.round(vPct * 100) + " bps";
  }

  function signedBps(vPct) {
    if (!isFiniteNum(vPct)) return "—";
    var rounded = Math.round(vPct * 100);
    var sign = rounded > 0 ? "+" : "";
    return sign + rounded + " bps";
  }

  function usdB(v, d) {
    if (!isFiniteNum(v)) return "—";
    var digits = typeof d === "number" ? d : 1;
    var abs = Math.abs(v);
    var prefix = v < 0 ? "-$" : "$";
    return prefix + num(abs, digits) + "B";
  }

  function signedUsdB(v, d) {
    if (!isFiniteNum(v)) return "—";
    var digits = typeof d === "number" ? d : 1;
    var abs = Math.abs(v);
    var sign = v > 0 ? "+$" : v < 0 ? "-$" : "$";
    return sign + num(abs, digits) + "B";
  }

  function usdT(vB, d) {
    if (!isFiniteNum(vB)) return "—";
    var digits = typeof d === "number" ? d : 2;
    var t = vB / 1000;
    var prefix = t < 0 ? "-$" : "$";
    return prefix + Math.abs(t).toFixed(digits) + "T";
  }

  function ratio(v, d) {
    if (!isFiniteNum(v)) return "—";
    var digits = typeof d === "number" ? d : 3;
    return v.toFixed(digits);
  }

  function date(iso) {
    if (!iso || typeof iso !== "string") return "—";
    return iso.slice(0, 10);
  }

  function month(iso) {
    if (!iso || typeof iso !== "string") return "—";
    return iso.slice(0, 7);
  }

  function pctile(p) {
    if (!isFiniteNum(p)) return "—";
    return "P" + Math.round(p);
  }

  function z(v) {
    if (!isFiniteNum(v)) return "—";
    var sign = v > 0 ? "+" : "";
    return sign + v.toFixed(2) + "σ";
  }

  function fwd(v) {
    if (!isFiniteNum(v)) {
      return { text: "—", cls: "ret-na" };
    }
    var sign = v > 0 ? "+" : "";
    return {
      text: sign + v.toFixed(1) + "%",
      cls: v > 0 ? "ret-up" : v < 0 ? "ret-down" : "ret-na"
    };
  }

  var STATE_MAP = {
    BOTTOM_BUY: { icon: "●", prefix: "抄底击球", cls: "state-BOTTOM_BUY", short_zh: "抄底击球" },
    TACTICAL_ARMED: { icon: "◎", prefix: "右侧盯盘", cls: "state-TACTICAL_ARMED", short_zh: "右侧盯盘" },
    TOP_ESCAPE: { icon: "▲", prefix: "逃顶警戒", cls: "state-TOP_ESCAPE", short_zh: "逃顶警戒" },
    WATCH_ELEVATED: { icon: "◆", prefix: "偏热潜伏", cls: "state-WATCH_ELEVATED", short_zh: "保持警惕" },
    NEUTRAL: { icon: "○", prefix: "中性常态", cls: "state-NEUTRAL", short_zh: "中性常态" }
  };

  function state(stateCode) {
    return STATE_MAP[stateCode] || STATE_MAP.NEUTRAL;
  }

  var PRIMARY_METRIC = {
    "0-buffett": "ratio",
    "1-shiller-ecy": "ecy",
    "2-yield-curve": "s10y2y",
    "3-hy-oas": "oas",
    "4-vix-term": "ratio",
    "5-net-liquidity": "netliq_b",
    "6-margin-debt": "yoy"
  };

  function primaryMetric(indicatorId) {
    return PRIMARY_METRIC[indicatorId] || "";
  }

  function metricValue(indicatorId, metric, value) {
    if (!isFiniteNum(value)) return "—";
    var m = metric || primaryMetric(indicatorId);
    if (m === "ratio") {
      return indicatorId === "4-vix-term" ? ratio(value, 3) : pct(value, 1);
    }
    if (m === "z1_ratio") return pct(value, 1);
    if (m === "ecy" || m === "ecy_tips" || m === "real10") return pct(value, 2);
    if (m === "cape") return num(value, 2) + "x";
    if (m === "s10y2y" || m === "s10y3m") return signedPct(value, 2);
    if (m === "dgs10" || m === "dgs2" || m === "dgs3mo") return pct(value, 2);
    if (m === "oas") return pct(value, 2);
    if (m === "vix" || m === "vix3m") return num(value, 2);
    if (m === "netliq_b" || m === "walcl_b" || m === "tga_b" || m === "rrp_b") return usdT(value, 2);
    if (m === "debit_b") return usdB(value, 1);
    if (m === "margin_gdp") return pct(value, 2);
    if (m === "yoy") return signedPct(value, 1);
    return num(value, 2);
  }

  function utcShort(iso) {
    if (!iso || typeof iso !== "string") return "—";
    return iso.replace("T", " ").replace("Z", " UTC");
  }

  USMT.fmt = {
    isFiniteNum: isFiniteNum,
    num: num,
    pct: pct,
    signedPct: signedPct,
    pp: pp,
    bps: bps,
    signedBps: signedBps,
    usdB: usdB,
    signedUsdB: signedUsdB,
    usdT: usdT,
    ratio: ratio,
    date: date,
    month: month,
    pctile: pctile,
    z: z,
    fwd: fwd,
    state: state,
    primaryMetric: primaryMetric,
    metricValue: metricValue,
    utcShort: utcShort
  };
})(window);
