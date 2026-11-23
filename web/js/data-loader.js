(function (global) {
  "use strict";

  var USMT = (global.USMT = global.USMT || { views: {}, state: {} });
  var TIMEOUT_MS = 20000;

  var cache = new Map();
  var inflight = new Map();
  var scriptWaiters = new Map();

  function getBuildId() {
    var meta = document.querySelector('meta[name="usmt-build"]');
    if (!meta) return "";
    var val = (meta.getAttribute("content") || "").trim();
    if (!val || val === "__BUILD_ID__") return "";
    return val;
  }

  function basePathForKey(key) {
    if (key === "manifest") return "./data/manifest";
    if (key === "benchmark") return "./data/benchmark";
    return "./data/indicators/" + key;
  }

  function withVersion(url) {
    var v = getBuildId();
    return v ? url + "?v=" + encodeURIComponent(v) : url;
  }

  global.__USMT_LOAD__ = function (key, payload) {
    cache.set(key, payload);
    var waiters = scriptWaiters.get(key);
    if (waiters && waiters.length) {
      scriptWaiters.delete(key);
      for (var i = 0; i < waiters.length; i++) {
        waiters[i].resolve(payload);
      }
    }
  };

  function loadViaScript(key, basePath) {
    var jsPath = basePath + ".js";
    return new Promise(function (resolve, reject) {
      var settled = false;
      var script = document.createElement("script");
      script.async = true;

      var timer = setTimeout(function () {
        if (settled) return;
        settled = true;
        cleanup();
        reject(new Error("数据文件加载超时：" + jsPath));
      }, TIMEOUT_MS);

      function cleanup() {
        clearTimeout(timer);
        if (script.parentNode) {
          script.parentNode.removeChild(script);
        }
        var list = scriptWaiters.get(key);
        if (list) {
          var remaining = list.filter(function (w) {
            return w !== waiter;
          });
          if (remaining.length) {
            scriptWaiters.set(key, remaining);
          } else {
            scriptWaiters.delete(key);
          }
        }
      }

      var waiter = {
        resolve: function (payload) {
          if (settled) return;
          settled = true;
          cleanup();
          resolve(payload);
        }
      };

      var list = scriptWaiters.get(key) || [];
      list.push(waiter);
      scriptWaiters.set(key, list);

      script.onerror = function () {
        if (settled) return;
        settled = true;
        cleanup();
        reject(new Error("数据文件加载失败：" + jsPath));
      };

      script.onload = function () {
        if (settled) return;
        if (cache.has(key)) {
          waiter.resolve(cache.get(key));
        } else {
          settled = true;
          cleanup();
          reject(new Error("数据文件未注册有效载荷：" + jsPath));
        }
      };

      script.src = withVersion(jsPath);
      (document.head || document.documentElement).appendChild(script);
    });
  }

  function loadViaFetch(key, basePath) {
    var jsonPath = basePath + ".json";
    var controller = typeof AbortController === "function" ? new AbortController() : null;
    var timer = setTimeout(function () {
      if (controller) controller.abort();
    }, TIMEOUT_MS);

    var opts = { cache: "no-cache" };
    if (controller) opts.signal = controller.signal;

    return fetch(withVersion(jsonPath), opts)
      .then(function (res) {
        if (!res.ok) {
          throw new Error("HTTP " + res.status + " " + jsonPath);
        }
        return res.json();
      })
      .then(function (payload) {
        clearTimeout(timer);
        cache.set(key, payload);
        return payload;
      })
      .catch(function (err) {
        clearTimeout(timer);
        return loadViaScript(key, basePath).catch(function () {
          throw new Error("数据文件加载失败：" + jsonPath + " (" + (err && err.message ? err.message : "unknown") + ")");
        });
      });
  }

  function load(key) {
    if (cache.has(key)) {
      return Promise.resolve(cache.get(key));
    }
    if (inflight.has(key)) {
      return inflight.get(key);
    }

    var basePath = basePathForKey(key);
    var isFileProtocol = global.location && global.location.protocol === "file:";
    var promise = (isFileProtocol || typeof global.fetch !== "function"
      ? loadViaScript(key, basePath)
      : loadViaFetch(key, basePath)
    ).then(
      function (payload) {
        inflight.delete(key);
        return payload;
      },
      function (err) {
        inflight.delete(key);
        throw err;
      }
    );

    inflight.set(key, promise);
    return promise;
  }

  USMT.data = {
    load: load,
    cache: cache,
    basePathForKey: basePathForKey,
    getBuildId: getBuildId
  };
})(window);
