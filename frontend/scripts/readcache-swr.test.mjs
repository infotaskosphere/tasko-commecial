// Lists are shown at once from what this browser last loaded and refreshed in the background.
import test from "node:test";
import assert from "node:assert/strict";
import { createReadCache } from "../src/lib/readCache.js";

function setup() {
  let clock = 1_000;
  let version = 1;
  const calls = [];
  const refreshed = [];
  const baseAdapter = async (config) => {
    calls.push(`${String(config.method || "get").toUpperCase()} ${config.url}`);
    return { status: 200, statusText: "OK", headers: {}, config, data: { v: version } };
  };
  const cache = createReadCache({ baseAdapter, getToken: () => "tok", now: () => clock,
    onRefresh: (path) => refreshed.push(path) });
  return { cache, calls, refreshed, tick: (ms) => { clock += ms; }, bump: () => { version += 1; } };
}
const get = (c, url, params) => c.adapter({ method: "get", baseURL: "/api", url, params });
const flush = () => new Promise((r) => setTimeout(r, 0));

test("an older list is returned at once and refreshed in the background", async () => {
  const s = setup();
  assert.equal((await get(s.cache, "/invoices", { page: 1 })).data.v, 1);
  s.tick(60_000); s.bump();                                  // a minute later, someone changed data
  assert.equal((await get(s.cache, "/invoices", { page: 1 })).data.v, 1);   // shown instantly
  await flush();
  assert.deepEqual(s.refreshed, ["/invoices"]);              // page told to re-read
  assert.equal((await get(s.cache, "/invoices", { page: 1 })).data.v, 2);   // now the fresh copy
  assert.equal(s.calls.length, 2);
});

test("unchanged data does not trigger a reload; very old data is not shown", async () => {
  const s = setup();
  await get(s.cache, "/journal-entries");
  s.tick(60_000);
  await get(s.cache, "/journal-entries"); await flush();
  assert.deepEqual(s.refreshed, []);
  s.tick(20 * 60_000);                                       // past the 15-minute window
  s.bump();
  assert.equal((await get(s.cache, "/journal-entries")).data.v, 2);
});

test("your own change empties the cache, and single records are never served stale", async () => {
  const s = setup();
  await get(s.cache, "/invoices");
  await s.cache.adapter({ method: "post", baseURL: "/api", url: "/invoices" });
  s.bump();
  assert.equal((await get(s.cache, "/invoices")).data.v, 2);
  await get(s.cache, "/invoices/abc"); s.tick(1); await get(s.cache, "/invoices/abc");
  assert.equal(s.calls.filter((c) => c === "GET /invoices/abc").length, 2);
});
