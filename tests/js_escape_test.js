// Node test: every client-side HTML builder must neutralise hostile data (run by tests/test_step17_security_audit.py).
const assert = require("assert");
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const store = {};
const sandbox = {
  console, setTimeout, clearTimeout, setInterval: () => 0, Promise, JSON, Date, Math, Array, Object, String, Number, RegExp,
  localStorage: { getItem: (k) => store[k] ?? null, setItem: (k, v) => { store[k] = String(v); }, removeItem: (k) => { delete store[k]; } },
  sessionStorage: { getItem: () => null, setItem: () => {}, removeItem: () => {} },
  document: { addEventListener() {}, getElementById: () => null, querySelectorAll: () => [], querySelector: () => null, body: {} },
  navigator: { onLine: true },
  location: { reload() {}, pathname: "/", search: "" },
  fetch: async () => { throw new Error("no network in tests"); },
  alert() {}, confirm: () => false, prompt: () => null,
};
sandbox.window = sandbox;
sandbox.globalThis = sandbox;
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(path.join(__dirname, "..", "static", "js", "app.js"), "utf8"), sandbox);

const EVIL = `"><img src=x onerror=alert(1)>'); alert(2);//`;
const unescape = (s) => s.replace(/&#39;/g, "'").replace(/&quot;/g, '"').replace(/&gt;/g, ">").replace(/&lt;/g, "<").replace(/&amp;/g, "&");

function assertInert(html, label) {
  assert(!/<img/i.test(html), `${label}: raw <img> tag present`);
  assert(!/<script/i.test(html), `${label}: raw <script> present`);
  // inline handlers may only reference `this.dataset...` or numbers, never the hostile text
  for (const m of html.matchAll(/\son[a-z]+="([^"]*)"/g)) {
    assert(!/alert\(/.test(m[1]), `${label}: hostile code reached an inline handler: ${m[1]}`);
  }
}

// escapeHtml basics
assert.strictEqual(sandbox.escapeHtml(null), "");
assert.strictEqual(sandbox.escapeHtml(undefined), "");
assert.strictEqual(sandbox.escapeHtml(0), "0");
assert.strictEqual(sandbox.escapeHtml(`<a href="x" onclick='y'>&`), "&lt;a href=&quot;x&quot; onclick=&#39;y&#39;&gt;&amp;");

// safeColor
assert.strictEqual(sandbox.safeColor("#10b981"), "#10b981");
assert.strictEqual(sandbox.safeColor("red;background:url(javascript:alert(1))"), "#10b981");
assert.strictEqual(sandbox.safeColor(undefined, "#000000"), "#000000");

// manage list (active + archived)
for (const archived of [false, true]) {
  const html = sandbox.manageHabitItemHtml({ id: "7", name: EVIL, category: EVIL, icon: EVIL, daily_target: "<b>", color: EVIL }, archived);
  assertInert(html, `manageHabitItemHtml(archived=${archived})`);
  const m = html.match(/data-name="([^"]*)"/);
  if (m) assert.strictEqual(unescape(m[1]), EVIL, "data-name must round-trip losslessly");
  assert(/data-id="7"/.test(html));
}
// numeric ids are coerced: a hostile id cannot inject markup
assertInert(sandbox.manageHabitItemHtml({ id: `1" onmouseover="alert(3)`, name: "x" }, false), "hostile id");
assert(/data-id="NaN"/.test(sandbox.manageHabitItemHtml({ id: `1" onmouseover="alert(3)`, name: "x" }, false)));

// goals
const goal = sandbox.goalRowHtml({ id: 3, emoji: EVIL, color: EVIL, text: EVIL, checked: true });
assertInert(goal, "goalRowHtml");
assert(goal.includes("#10b981"), "hostile colour replaced by the default");

// notifications
assertInert(sandbox.notificationItemHtml({ icon: EVIL, title: EVIL, message: EVIL, timestamp: EVIL }), "notificationItemHtml");

// day-detail notes
assertInert(sandbox.noteSummaryItemHtml({ title: EVIL, tag: EVIL, content: EVIL }), "noteSummaryItemHtml");

// a normal habit still renders usefully
const ok = sandbox.manageHabitItemHtml({ id: 1, name: "Read & reflect", category: "Growth", icon: "📚", daily_target: 2 }, false);
assert(ok.includes("Read &amp; reflect") && ok.includes("📚") && ok.includes("Target: 2h/wk"));

console.log("JS escaping tests passed");
