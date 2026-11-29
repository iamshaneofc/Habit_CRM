// Node test for the offline check-in queue in static/js/pwa.js (run by tests/test_step11_pwa.py).
// Uses a minimal in-memory IndexedDB shim and a scripted fetch.
const assert = require("assert");
const fs = require("fs");
const path = require("path");
const vm = require("vm");

function makeIndexedDB() {
  const stores = {};
  function request(fn) {
    const req = {};
    setImmediate(() => { try { req.result = fn(); req.onsuccess && req.onsuccess(); } catch (e) { req.error = e; req.onerror && req.onerror(); } });
    return req;
  }
  return {
    open() {
      const req = {};
      setImmediate(() => {
        const db = {
          createObjectStore(name, opts) { stores[name] = { keyPath: opts.keyPath, data: new Map() }; },
          transaction(name) {
            const tx = {};
            const s = stores[name];
            const pending = [];
            tx.objectStore = () => ({
              put(v) { return track(request(() => { s.data.set(v[s.keyPath], JSON.parse(JSON.stringify(v))); return v[s.keyPath]; })); },
              delete(k) { return track(request(() => { s.data.delete(k); })); },
              getAll() { return request(() => Array.from(s.data.values()).map(v => JSON.parse(JSON.stringify(v)))); },
            });
            function track(r) { pending.push(r); return r; }
            // complete after queued requests settle
            setImmediate(() => setImmediate(() => setImmediate(() => tx.oncomplete && tx.oncomplete())));
            return tx;
          },
        };
        if (!stores.checkins) req.result = db, req.onupgradeneeded && req.onupgradeneeded();
        req.result = db;
        req.onsuccess && req.onsuccess();
      });
      return req;
    },
  };
}

function load({ online = true, fetchImpl }) {
  const sandbox = {
    console, setTimeout, setImmediate, Promise, JSON, Date, Error, TypeError, Map, Array,
    indexedDB: makeIndexedDB(),
    navigator: { onLine: online },
    fetch: fetchImpl,
  };
  sandbox.globalThis = sandbox;
  vm.createContext(sandbox);
  vm.runInContext(fs.readFileSync(path.join(__dirname, "..", "static", "js", "pwa.js"), "utf8"), sandbox);
  return sandbox;
}

function jsonResponse(status, body) {
  return { ok: status >= 200 && status < 300, status, json: async () => body };
}

(async () => {
  // 1. online: goes straight to the server, nothing queued
  {
    const calls = [];
    const g = load({ fetchImpl: async (url, opts) => { calls.push([url, JSON.parse(opts.body)]); return jsonResponse(200, { success: true, value: 4 }); } });
    const r = await g.HabitPWA.postCheckin({ habit_id: 1, date: "2026-06-10", value: 4 });
    assert.strictEqual(r.queued, false);
    assert.strictEqual(r.data.value, 4);
    assert.strictEqual(calls.length, 1);
    assert.strictEqual(await g.HabitPWA.pendingCount(), 0);
  }

  // 2. offline flag: queued without hitting the network; repeated taps coalesce to the latest value
  {
    let hits = 0;
    const g = load({ online: false, fetchImpl: async () => { hits++; return jsonResponse(200, {}); } });
    assert.strictEqual((await g.HabitPWA.postCheckin({ habit_id: 1, date: "2026-06-10", value: 2 })).queued, true);
    assert.strictEqual((await g.HabitPWA.postCheckin({ habit_id: 1, date: "2026-06-10", value: 6 })).queued, true);
    assert.strictEqual((await g.HabitPWA.postCheckin({ habit_id: 2, date: "2026-06-10", value: 1 })).queued, true);
    assert.strictEqual(hits, 0);
    assert.strictEqual(await g.HabitPWA.pendingCount(), 2);

    // 3. back online: replays in order, one request per habit/date, with the latest value
    const sent = [];
    g.navigator.onLine = true;
    g.fetch = async (url, opts) => { sent.push(JSON.parse(opts.body)); return jsonResponse(200, { success: true }); };
    const res = await g.HabitPWA.flushQueue();
    assert.deepStrictEqual({ ...res }, { synced: 2, dropped: 0, remaining: 0 });
    assert.deepStrictEqual(sent.map(p => [p.habit_id, p.value]), [[1, 6], [2, 1]]);
    assert.strictEqual(await g.HabitPWA.pendingCount(), 0);
  }

  // 4. network failure while "online" also queues (flaky connection)
  {
    const g = load({ fetchImpl: async () => { throw new TypeError("Failed to fetch"); } });
    const r = await g.HabitPWA.postCheckin({ habit_id: 3, date: "2026-06-11", value: 8 });
    assert.strictEqual(r.queued, true);
    assert.strictEqual(await g.HabitPWA.pendingCount(), 1);
  }

  // 5. server rejects a queued item with 4xx -> dropped; 5xx / 401 -> kept and replay stops
  {
    const g = load({ online: false, fetchImpl: async () => jsonResponse(200, {}) });
    await g.HabitPWA.postCheckin({ habit_id: 1, date: "2026-06-01", value: 1 });
    await new Promise(r => setTimeout(r, 5));
    await g.HabitPWA.postCheckin({ habit_id: 2, date: "2026-06-02", value: 1 });
    await new Promise(r => setTimeout(r, 5));
    await g.HabitPWA.postCheckin({ habit_id: 3, date: "2026-06-03", value: 1 });
    g.navigator.onLine = true;
    const statuses = [400, 503, 200];
    let calls = 0;
    g.fetch = async () => jsonResponse(statuses[calls++], {});
    const res = await g.HabitPWA.flushQueue();
    assert.strictEqual(res.dropped, 1);       // habit 1: 400, can never succeed
    assert.strictEqual(res.synced, 0);
    assert.strictEqual(res.remaining, 2);     // habit 2 (503) kept, habit 3 not attempted
    assert.strictEqual(calls, 2);
    assert.strictEqual(await g.HabitPWA.pendingCount(), 2);

    // signed-out (401) keeps everything
    g.fetch = async () => jsonResponse(401, {});
    const res2 = await g.HabitPWA.flushQueue();
    assert.strictEqual(res2.synced, 0);
    assert.strictEqual(res2.remaining, 2);
    assert.strictEqual(await g.HabitPWA.pendingCount(), 2);
  }

  // 6. non-network errors are not swallowed into the queue
  {
    const g = load({ fetchImpl: async () => { throw new Error("boom"); } });
    await assert.rejects(() => g.HabitPWA.postCheckin({ habit_id: 1, date: "2026-06-10", value: 1 }), /boom/);
    assert.strictEqual(await g.HabitPWA.pendingCount(), 0);
  }

  console.log("PWA queue tests passed");
})().catch((e) => { console.error(e); process.exit(1); });
