/* PWA glue: service-worker registration, install prompt, and the offline check-in queue.
 *
 * Offline check-ins: when a habit/hour log can't reach the server, it is stored in IndexedDB
 * (one entry per habit+date, so repeated taps coalesce to the latest value) and replayed in order
 * when the browser is online again. Check-ins always carry an explicit value, so replaying is idempotent.
 * Exposed as window.HabitPWA for app.js and for tests.
 */
(function (global) {
  "use strict";

  var DB_NAME = "habitcrm-offline";
  var STORE = "checkins";
  var TOGGLE_URL = "/api/habits/toggle";

  // ---------------------------------------------------------------- IndexedDB (tiny promise wrapper)
  function openDb() {
    return new Promise(function (resolve, reject) {
      var req = global.indexedDB.open(DB_NAME, 1);
      req.onupgradeneeded = function () {
        req.result.createObjectStore(STORE, { keyPath: "key" });
      };
      req.onsuccess = function () { resolve(req.result); };
      req.onerror = function () { reject(req.error); };
    });
  }

  function withStore(mode, fn) {
    return openDb().then(function (db) {
      return new Promise(function (resolve, reject) {
        var tx = db.transaction(STORE, mode);
        var result = fn(tx.objectStore(STORE));
        tx.oncomplete = function () { resolve(result && result.result !== undefined ? result.result : undefined); };
        tx.onerror = function () { reject(tx.error); };
        tx.onabort = function () { reject(tx.error); };
      });
    });
  }

  function queuePut(entry) { return withStore("readwrite", function (s) { return s.put(entry); }); }
  function queueDelete(key) { return withStore("readwrite", function (s) { return s.delete(key); }); }
  function queueAll() {
    return openDb().then(function (db) {
      return new Promise(function (resolve, reject) {
        var req = db.transaction(STORE, "readonly").objectStore(STORE).getAll();
        req.onsuccess = function () { resolve(req.result || []); };
        req.onerror = function () { reject(req.error); };
      });
    });
  }

  // ---------------------------------------------------------------- queueing & replay
  function isNetworkError(err) {
    return err instanceof TypeError || (err && err.name === "TypeError");
  }

  function updateBadge() {
    return queueAll().then(function (items) {
      var pill = global.document && global.document.getElementById("pwa-offline-pill");
      if (!pill) return items.length;
      var offline = global.navigator && global.navigator.onLine === false;
      pill.style.display = offline || items.length ? "block" : "none";
      pill.textContent = offline
        ? "Offline" + (items.length ? " · " + items.length + " check-in" + (items.length > 1 ? "s" : "") + " waiting to sync" : "")
        : items.length + " check-in" + (items.length > 1 ? "s" : "") + " syncing…";
      return items.length;
    }).catch(function () { return 0; });
  }

  /**
   * Sends a check-in. Resolves {queued:false,res,data} when the server answered (any status),
   * or {queued:true} when it was stored for later because the network is unavailable.
   */
  function postCheckin(payload) {
    var entry = {
      key: payload.habit_id + "|" + payload.date,
      payload: payload,
      queuedAt: Date.now()
    };
    function queueIt() {
      return queuePut(entry).then(updateBadge).then(function () { return { queued: true }; });
    }
    if (global.navigator && global.navigator.onLine === false) return queueIt();
    return global.fetch(TOGGLE_URL, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    }).then(function (res) {
      return res.json().then(function (data) { return { queued: false, res: res, data: data }; });
    }).catch(function (err) {
      if (isNetworkError(err)) return queueIt();
      throw err;
    });
  }

  var flushing = null;

  /** Replays queued check-ins oldest first. Returns {synced, dropped, remaining}. */
  function flushQueue() {
    if (flushing) return flushing;
    flushing = queueAll().then(function (items) {
      items.sort(function (a, b) { return a.queuedAt - b.queuedAt; });
      var result = { synced: 0, dropped: 0, remaining: 0 };
      var chain = Promise.resolve(true);
      items.forEach(function (item) {
        chain = chain.then(function (keepGoing) {
          if (!keepGoing) { result.remaining++; return false; }
          return global.fetch(TOGGLE_URL, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(item.payload)
          }).then(function (res) {
            if (res.ok) { result.synced++; return queueDelete(item.key).then(function () { return true; }); }
            if (res.status === 401 || res.status === 403) {   // signed out: keep for after login, stop for now
              result.remaining++;
              return false;
            }
            if (res.status >= 500) { result.remaining++; return false; }
            result.dropped++;                                  // 4xx: the server will never accept it
            return queueDelete(item.key).then(function () { return true; });
          }).catch(function () { result.remaining++; return false; });
        });
      });
      return chain.then(function () { return result; });
    }).then(function (result) {
      return updateBadge().then(function () { return result; });
    }).then(function (result) {
      flushing = null;
      return result;
    }, function (err) {
      flushing = null;
      throw err;
    });
    return flushing;
  }

  function pendingCount() { return queueAll().then(function (i) { return i.length; }).catch(function () { return 0; }); }

  function syncAndNotify() {
    return flushQueue().then(function (r) {
      if (r.synced && typeof global.showToast === "function") {
        global.showToast("Synced " + r.synced + " offline check-in" + (r.synced > 1 ? "s" : "") + " ✓");
        setTimeout(function () { if (global.location) global.location.reload(); }, 1200);
      }
      return r;
    }).catch(function () { return null; });
  }

  // ---------------------------------------------------------------- UI + registration
  function ensurePill() {
    var doc = global.document;
    if (!doc || doc.getElementById("pwa-offline-pill")) return;
    var pill = doc.createElement("div");
    pill.id = "pwa-offline-pill";
    pill.setAttribute("role", "status");
    pill.style.cssText = "display:none;position:fixed;top:10px;left:50%;transform:translateX(-50%);z-index:10000;" +
      "background:#0f172a;color:#fbbf24;border:1px solid rgba(251,191,36,.5);border-radius:999px;" +
      "padding:4px 14px;font:600 12px Inter,Arial,sans-serif;box-shadow:0 4px 18px rgba(0,0,0,.4)";
    doc.body.appendChild(pill);
  }

  var deferredPrompt = null;
  function setupInstallPrompt() {
    global.addEventListener("beforeinstallprompt", function (e) {
      e.preventDefault();
      deferredPrompt = e;
      var ls = global.localStorage;
      if (ls && ls.getItem("pwaInstallDismissed")) return;
      var doc = global.document;
      var btn = doc.createElement("button");
      btn.id = "pwa-install-btn";
      btn.type = "button";
      btn.textContent = "⬇ Install app";
      btn.style.cssText = "position:fixed;right:14px;bottom:14px;z-index:9500;background:#10b981;color:#052e16;" +
        "border:0;border-radius:999px;padding:8px 16px;font:700 13px Inter,Arial,sans-serif;cursor:pointer;" +
        "box-shadow:0 6px 24px rgba(0,0,0,.4)";
      btn.onclick = function () {
        btn.remove();
        deferredPrompt.prompt();
        deferredPrompt.userChoice.finally(function () { deferredPrompt = null; });
      };
      var close = doc.createElement("span");
      close.textContent = " ✕";
      close.style.cssText = "margin-left:8px;opacity:.7";
      close.onclick = function (ev) { ev.stopPropagation(); if (ls) ls.setItem("pwaInstallDismissed", "1"); btn.remove(); };
      btn.appendChild(close);
      doc.body.appendChild(btn);
    });
    global.addEventListener("appinstalled", function () {
      var b = global.document.getElementById("pwa-install-btn");
      if (b) b.remove();
    });
  }

  function register() {
    var nav = global.navigator;
    if (!nav || !("serviceWorker" in nav)) return;
    var secure = global.location.protocol === "https:" || global.location.hostname === "localhost" || global.location.hostname === "127.0.0.1";
    if (!secure) return;
    nav.serviceWorker.register("/sw.js", { scope: "/" }).catch(function (err) {
      if (global.console) global.console.warn("Service worker registration failed:", err);
    });
  }

  global.HabitPWA = { postCheckin: postCheckin, flushQueue: flushQueue, pendingCount: pendingCount, _isNetworkError: isNetworkError };

  if (global.document && global.addEventListener && global.document.body !== undefined) {
    var init = function () {
      ensurePill();
      setupInstallPrompt();
      register();
      updateBadge();
      global.addEventListener("online", function () { updateBadge(); syncAndNotify(); });
      global.addEventListener("offline", updateBadge);
      if (global.navigator.onLine !== false) syncAndNotify();
    };
    if (global.document.readyState === "loading") global.document.addEventListener("DOMContentLoaded", init);
    else init();
  }
})(typeof window !== "undefined" ? window : globalThis);
