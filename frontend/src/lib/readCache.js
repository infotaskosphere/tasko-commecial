/**
 * Read cache for slow, rarely-changing GET requests.
 *
 * Reports and AI summaries are recomputed on the server from the whole ledger, so asking for them
 * again a few seconds later (opening Finix after the Dashboard, switching tabs, going back to a
 * page) only repeats work. This sits underneath axios as an adapter wrapper, so no page has to
 * change:
 *   - only paths on the allow-list are cached, only successful JSON answers, never anything else
 *   - identical requests that are already in flight share one network call
 *   - any write (POST/PUT/PATCH/DELETE) empties the cache, except background noise such as
 *     activity logging, so a report is never older than the last change this browser made
 *   - the key includes the signed-in token, so a different user never sees someone else's answer
 *   - `{ cache: false }` on a request skips the cache (used by "Re-verify" and refresh buttons)
 * Changes made by other people are picked up when the entry expires.
 */

const SECOND = 1000;

/** [path prefix, lifetime in ms, show-while-refreshing window in ms]. The first match wins.
 *  With a third value, an answer older than its lifetime but inside that window is returned AT ONCE
 *  and refreshed in the background; when the fresh answer differs, `onRefresh(path)` fires so the
 *  page can re-read it (lists, totals). Any write by this browser still empties the cache first. */
const MINUTE = 60 * SECOND;
export const DEFAULT_RULES = [
  ["/finix/ai/ask", 0],
  ["/invoices/stats", 10 * SECOND, 15 * MINUTE],
  ["/invoices/next-number", 0],
  ["/invoices/", 0],
  ["/invoices", 10 * SECOND, 15 * MINUTE],
  ["/purchase-invoices/facets", 10 * SECOND, 15 * MINUTE],
  ["/purchase-invoices/", 0],
  ["/purchase-invoices", 10 * SECOND, 15 * MINUTE],
  ["/journal-entries/", 0],
  ["/journal-entries", 10 * SECOND, 15 * MINUTE],
  ["/clients/names", 10 * SECOND, 15 * MINUTE],
  ["/clients/", 0],
  ["/clients", 10 * SECOND, 15 * MINUTE],
  ["/leads/", 0],
  ["/leads", 10 * SECOND, 15 * MINUTE],
  ["/dsc/", 0],
  ["/dsc", 3 * SECOND, 10 * MINUTE],
  ["/documents/count", 30 * SECOND],
  ["/documents/", 0],
  ["/documents", 3 * SECOND, 10 * MINUTE],
  ["/duedates/upcoming", 30 * SECOND],
  ["/duedates/", 0],
  ["/duedates", 3 * SECOND, 10 * MINUTE],
  ["/holidays", 60 * SECOND],
  ["/attendance/month-summary", 5 * SECOND],
  ["/users/", 0],
  ["/users", 30 * SECOND],
  ["/unprepared-incomes", 10 * SECOND, 15 * MINUTE],
  ["/bank-accounts/", 0],
  ["/bank-accounts", 10 * SECOND, 15 * MINUTE],
  ["/reports/", 120 * SECOND],
  ["/finix/ai/", 120 * SECOND],
  ["/gst-portal/", 120 * SECOND],
  ["/chart-of-accounts", 120 * SECOND],
  ["/companies", 60 * SECOND],
  ["/invoices/orphan-notes", 60 * SECOND],
];

/** Writes to these paths do not change any cached answer, so they must not empty the cache. */
export const DEFAULT_WRITE_IGNORE = [
  "/activity", "/auth", "/notifications", "/heartbeat", "/telemetry", "/aiweave", "/ai/",
  "/finix/ai/ask", "/presence", "/analytics",
];

const MAX_ENTRIES = 200;

function clone(value) {
  if (value === undefined || value === null || typeof value !== "object") return value;
  if (typeof structuredClone === "function") {
    try { return structuredClone(value); } catch { /* fall through */ }
  }
  return JSON.parse(JSON.stringify(value));
}

function stable(value) {
  if (Array.isArray(value)) return `[${value.map(stable).join(",")}]`;
  if (value && typeof value === "object") {
    return `{${Object.keys(value).sort().filter((k) => value[k] !== undefined).map((k) => `${k}:${stable(value[k])}`).join(",")}}`;
  }
  return String(value);
}

function pathOf(config) {
  const url = String(config.url || "");
  const noOrigin = url.replace(/^https?:\/\/[^/]+/i, "");
  const base = String(config.baseURL || "").replace(/^https?:\/\/[^/]+/i, "").replace(/\/+$/, "");
  const rel = base && noOrigin.startsWith(base) ? noOrigin.slice(base.length) : noOrigin;
  const path = rel.split("?")[0];
  return path.startsWith("/") ? path : `/${path}`;
}

export function createReadCache({
  baseAdapter,
  getToken = () => "",
  now = Date.now,
  rules = DEFAULT_RULES,
  writeIgnore = DEFAULT_WRITE_IGNORE,
  maxEntries = MAX_ENTRIES,
  onClear = () => {},
  onRefresh = () => {},
}) {
  const entries = new Map(); // key -> { at, ttl, response }
  const inflight = new Map(); // key -> Promise<response>
  let epoch = 0;

  const ruleFor = (path) => {
    for (const [prefix, ttl, swr = 0] of rules) if (path.startsWith(prefix)) return { ttl, swr };
    return { ttl: 0, swr: 0 };
  };

  const tokenTag = () => {
    const t = String(getToken() || "");
    return t ? t.slice(-24) : "anon";
  };

  function copyOf(response, config) {
    return { ...response, config, data: clone(response.data), headers: response.headers };
  }

  function clear() {
    epoch += 1;
    entries.clear();
    inflight.clear();
    try { onClear(); } catch { /* listeners must not break requests */ }
  }

  function store(key, ttl, response) {
    entries.delete(key);
    if (entries.size >= maxEntries) entries.delete(entries.keys().next().value);
    entries.set(key, { at: now(), ttl, response: { ...response, data: clone(response.data) } });
  }

  function cacheable(config, method) {
    if (method !== "get" || config.cache === false) return null;
    if (config.signal || config.cancelToken || config.onDownloadProgress) return null;
    if (config.responseType && config.responseType !== "json") return null;
    const path = pathOf(config);
    const { ttl, swr } = ruleFor(path);
    if (!ttl) return null;
    const url = String(config.url || "");
    const key = `${tokenTag()}|${url}|${stable(config.params || {})}`;
    return { key, ttl, swr, path };
  }

  async function adapter(config) {
    const method = String(config.method || "get").toLowerCase();

    if (method !== "get") {
      const ignored = config.readOnly || writeIgnore.some((p) => pathOf(config).startsWith(p));   // readOnly: a POST that saves nothing
      if (!ignored) epoch += 1; // answers still in flight were asked before this write
      try {
        return await baseAdapter(config);
      } finally {
        if (!ignored) clear();
      }
    }

    const plan = cacheable(config, method);
    if (!plan) return baseAdapter(config);
    const { key, ttl, swr, path } = plan;

    const fetchAndStore = () => {
      const startedIn = epoch;
      const request = Promise.resolve(baseAdapter(config)).then((response) => {
        if (response && response.status === 200 && startedIn === epoch) store(key, ttl, response);
        return response;
      });
      inflight.set(key, request);
      const drop = () => { if (inflight.get(key) === request) inflight.delete(key); };
      request.then(drop, drop);
      return request;
    };

    const hit = entries.get(key);
    if (hit) {
      const age = now() - hit.at;
      if (age < hit.ttl) return copyOf(hit.response, config);
      if (swr && age < hit.ttl + swr) {
        // Show what this browser last saw now; refresh it in the background.
        if (!inflight.has(key)) {
          const before = JSON.stringify(hit.response.data);
          fetchAndStore().then((fresh) => {
            if (fresh && fresh.status === 200 && JSON.stringify(fresh.data) !== before) {
              try { onRefresh(path); } catch { /* listeners must not break requests */ }
            }
          }, () => {});
        }
        return copyOf(hit.response, config);
      }
      entries.delete(key);
    }

    if (inflight.has(key)) return inflight.get(key).then((r) => copyOf(r, config));
    return fetchAndStore().then((r) => copyOf(r, config));
  }

  return { adapter, clear, size: () => entries.size, _entries: entries };
}
