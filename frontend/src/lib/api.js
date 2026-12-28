import axios from "axios";
import { useState, useEffect } from "react";
import { isPlatformOwner } from "./commercialPermissionMatrix";
import { createReadCache } from "./readCache";

// ─────────────────────────────────────────────────────────────
// API BASE URL
// ─────────────────────────────────────────────────────────────

// Commercial deployments can use VITE_API_URL so the frontend
// can be connected to any self-hosted or cloud backend.
// The backend moved from Render to Railway (December 2026). A build that still
// carries the old Render address is pointed at Railway, so the switch does not
// depend on the hosting dashboard's VITE_API_URL being updated first.
const MOVED_BACKENDS = {
  "tasko-commercial-backend.onrender.com": "tasko-commercial-backend-production.up.railway.app",
};
export function migrateBackendUrl(url) {
  const value = String(url || "").trim();
  if (!value) return value;
  try {
    const parsed = new URL(value);
    const moved = MOVED_BACKENDS[parsed.host.toLowerCase()];
    if (moved) { parsed.host = moved; parsed.protocol = "https:"; return parsed.toString().replace(/\/+$/, ""); }
  } catch (_e) { /* not a full URL — leave it alone */ }
  return value;
}
const CONFIGURED_API_URL = migrateBackendUrl(import.meta.env.VITE_API_URL);

// Local development backend fallback.
const LOCAL_API_URL = "http://localhost:7432";

// Detect browser hostname.
const _hostname =
  typeof window !== "undefined"
    ? window.location.hostname
    : "";

const _isLocalHost =
  _hostname === "localhost" ||
  _hostname === "127.0.0.1";

// Default backend URL when deployed without an explicit VITE_API_URL
const PRODUCTION_FALLBACK =
  typeof window !== "undefined" && window.location?.origin
    ? `${window.location.origin}/api`
    : "http://localhost:7432";

let BASE_URL;

if (CONFIGURED_API_URL) {
  BASE_URL = CONFIGURED_API_URL;
} else if (_isLocalHost) {
  BASE_URL = LOCAL_API_URL;
} else {
  BASE_URL = PRODUCTION_FALLBACK;
}

// ─────────────────────────────────────────────────────────────
// NORMALIZE API URL
// ─────────────────────────────────────────────────────────────

BASE_URL = BASE_URL.replace(/\/+$/, "");

if (!BASE_URL.endsWith("/api")) {
  BASE_URL += "/api";
}

const BACKEND_BASE_URL = BASE_URL.replace(/\/api$/, "");

export { BASE_URL, BACKEND_BASE_URL };

// ─────────────────────────────────────────────────────────────
// TOKEN HELPERS
// ─────────────────────────────────────────────────────────────

const TOKEN_KEY = "token";

/**
 * IMPORTANT:
 * Token may be stored in either localStorage or sessionStorage.
 *
 * localStorage:
 *   Keep me signed in
 *
 * sessionStorage:
 *   Normal browser session
 *
 * Always check both so hard refresh does not accidentally
 * make the application think the user is logged out.
 */
export const getToken = () => {
  // The current tab owns the active credential in sessionStorage. localStorage
  // is only a durable fallback for a browser restart.
  return (
    sessionStorage.getItem(TOKEN_KEY) ||
    localStorage.getItem(TOKEN_KEY) ||
    null
  );
};

/**
 * Store token according to rememberMe preference.
 *
 * rememberMe = true:
 *   localStorage
 *
 * rememberMe = false:
 *   sessionStorage
 */
export const setToken = (tok, rememberMe = true) => {
  if (!tok) return;

  sessionStorage.setItem(TOKEN_KEY, tok);

  // Keep a durable copy only when explicitly requested. An open tab will
  // continue using its own sessionStorage token.
  if (rememberMe) {
    localStorage.setItem(TOKEN_KEY, tok);
  } else if (localStorage.getItem(TOKEN_KEY) === tok) {
    localStorage.removeItem(TOKEN_KEY);
  }
};

/**
 * Remove authentication token from BOTH storages.
 */
export const clearToken = (ownedToken = null) => {
  sessionStorage.removeItem(TOKEN_KEY);

  // localStorage is shared between tabs; never remove another account's
  // durable token.
  if (ownedToken && localStorage.getItem(TOKEN_KEY) === ownedToken) {
    localStorage.removeItem(TOKEN_KEY);
  }
};

export const SESSION_REPLACED_DETAIL = "SESSION_REPLACED";
export const SESSION_REPLACED_MESSAGE =
  "You were logged out because this account was signed in on another device or browser. Only one active login is allowed.";

const emitSessionReplacement = (failedToken = null) => {
  if (typeof window === "undefined") return;
  window.dispatchEvent(
    new CustomEvent("taskosphere:session-replaced", {
      detail: {
        message: SESSION_REPLACED_MESSAGE,
        failedToken: failedToken || null,
      },
    })
  );
};

// ─────────────────────────────────────────────────────────────
// GLOBAL LOADING STATE
// ─────────────────────────────────────────────────────────────

let _activeRequests = 0;
const _subscribers = new Set();

function _setLoading(delta) {
  _activeRequests = Math.max(0, _activeRequests + delta);

  const isLoading = _activeRequests > 0;

  _subscribers.forEach((fn) => {
    try {
      fn(isLoading);
    } catch {
      // Ignore subscriber errors.
    }
  });
}

export function useLoading() {
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    _subscribers.add(setLoading);

    return () => {
      _subscribers.delete(setLoading);
    };
  }, []);

  return loading;
}

// ─────────────────────────────────────────────────────────────
// BACKEND REACHABILITY STATE
// ─────────────────────────────────────────────────────────────

let _consecutiveNetworkFailures = 0;
let _backendUnreachable = false;

const _NETWORK_FAILURE_THRESHOLD = 2;

const _reachabilitySubscribers = new Set();

function _reportNetworkResult(ok) {
  if (ok) {
    _consecutiveNetworkFailures = 0;

    if (_backendUnreachable) {
      _backendUnreachable = false;

      _reachabilitySubscribers.forEach((fn) => {
        try {
          fn(false);
        } catch {
          // Ignore subscriber errors.
        }
      });
    }

    return;
  }

  _consecutiveNetworkFailures += 1;

  if (
    !_backendUnreachable &&
    _consecutiveNetworkFailures >= _NETWORK_FAILURE_THRESHOLD
  ) {
    _backendUnreachable = true;

    _reachabilitySubscribers.forEach((fn) => {
      try {
        fn(true);
      } catch {
        // Ignore subscriber errors.
      }
    });
  }
}

export function useBackendUnreachable() {
  const [unreachable, setUnreachable] =
    useState(_backendUnreachable);

  useEffect(() => {
    _reachabilitySubscribers.add(setUnreachable);

    return () => {
      _reachabilitySubscribers.delete(setUnreachable);
    };
  }, []);

  return unreachable;
}

// ─────────────────────────────────────────────────────────────
// REQUEST DEDUPLICATION
// ─────────────────────────────────────────────────────────────

const _inflight = new Map();

const DEDUP_WINDOW_MS = 300;

// ─────────────────────────────────────────────────────────────
// BACKEND READINESS GATE
// ─────────────────────────────────────────────────────────────

let _readyPromise = null;
let _isReady = false;

const _sleep = (ms) =>
  new Promise((resolve) => setTimeout(resolve, ms));

export function markBackendNotReady() {
  _isReady = false;
  _readyPromise = null;
}

export function ensureBackendReady() {
  // Production API requests do not require a separate /health probe.
  // This avoids any stale localhost health URL in previously bundled clients
  // and prevents a health-check failure from blocking real application calls.
  _isReady = true;
  _readyPromise = null;
  return Promise.resolve(true);
}


// ─────────────────────────────────────────────────────────────
// COLLECTION ROUTES
// ─────────────────────────────────────────────────────────────

/**
 * These collection endpoints may exist with or without a
 * trailing slash depending on the deployed backend version.
 *
 * IMPORTANT:
 * /recruitment is included here because the Recruitment page
 * uses GET /api/recruitment.
 */
const SLASH_COMPATIBLE_COLLECTIONS = new Set([
  "/notifications",
  "/visits",
  "/leads",
  "/quotations",
  "/quotations/list",
  "/companies",
  "/compliance",
  "/passwords",
  "/client-discussion",
  "/recruitment",
]);

// ─────────────────────────────────────────────────────────────
// AXIOS INSTANCE
// ─────────────────────────────────────────────────────────────

const api = axios.create({
  baseURL: BASE_URL,
  timeout: 30000,
  headers: {
    "Content-Type": "application/json",
  },
});

// Shared read cache: reports and AI summaries that were already loaded come back instantly instead of
// being recomputed. Writes empty it; see readCache.js. `{ cache: false }` on a request bypasses it.
export const READ_CACHE_CLEARED_EVENT = "read-cache-cleared";
export const READ_CACHE_REFRESHED_EVENT = "read-cache-refreshed";
const readCache = createReadCache({
  baseAdapter: (config) => axios.getAdapter(axios.defaults.adapter)(config),
  getToken: () => { try { return getToken(); } catch { return ""; } },
  onClear: () => {
    try { window.dispatchEvent(new CustomEvent(READ_CACHE_CLEARED_EVENT)); } catch {}
  },
  // A list shown from memory got newer data in the background: pages listening re-read it.
  onRefresh: (path) => {
    try { window.dispatchEvent(new CustomEvent(READ_CACHE_REFRESHED_EVENT, { detail: { path } })); } catch {}
  },
});
api.defaults.adapter = readCache.adapter;
export const clearReadCache = () => readCache.clear();
try {
  window.addEventListener("company-scoped-caches-purged", () => readCache.clear());
} catch {}

// Restore the bearer header immediately when the bundle starts. This covers
// the first protected request during session restoration as well as requests
// made by components before AuthContext has finished mounting.
try {
  const initialToken = getToken();
  if (initialToken) {
    api.defaults.headers.common.Authorization = `Bearer ${initialToken}`;
  }
} catch {}


// ─────────────────────────────────────────────────────────────
// REQUEST INTERCEPTOR
// ─────────────────────────────────────────────────────────────

api.interceptors.request.use(
  async (config) => {
    // Inside the computer software, a "connect Google / Microsoft" request says so: the browser then hands back to the
    // software when it is done (backend/desktop_oauth_return.py).
    if (window.onenexaDesktop && /\/(start|google-drive\/connect)$/.test(config.url || '')) {
      config.params = { ...config.params, desktop: 1 };
    }
    // If no remote API backend URL is provided:
    if (!CONFIGURED_API_URL) {
      if (import.meta.env.PROD) {
        // Production must never fake success when backend configuration is missing
        config.adapter = async (cfg) => {
          const err = new Error("Backend API URL (VITE_API_URL) is not configured in production.");
          err.response = {
            data: { error: "Backend API URL is not configured.", detail: "VITE_API_URL environment variable is required in production." },
            status: 503,
            statusText: "Service Unavailable",
            headers: {},
            config: cfg,
          };
          return Promise.reject(err);
        };
        return config;
      }

      config.adapter = async (cfg) => {
        const { handleMockRoute } = await import("./mockBackend");
        const method = (cfg.method || "get").toLowerCase();
        const rawUrl = cfg.url || "";
        let bodyData = cfg.data;
        if (typeof bodyData === "string") {
          try {
            bodyData = JSON.parse(bodyData);
          } catch {}
        }
        const mockRes = handleMockRoute(method, rawUrl, bodyData);
        if (mockRes) {
          const validate = cfg.validateStatus || ((s) => s >= 200 && s < 300);
          if (!validate(mockRes.status || 200)) {
            const err = new Error(`Request failed with status code ${mockRes.status}`);
            err.response = {
              data: mockRes.data,
              status: mockRes.status,
              statusText: "Error",
              headers: {},
              config: cfg,
            };
            return Promise.reject(err);
          }
          return {
            data: mockRes.data,
            status: mockRes.status || 200,
            statusText: "OK",
            headers: {},
            config: cfg,
          };
        }
        const err = new Error(`Mock endpoint not implemented: ${method.toUpperCase()} ${rawUrl}`);
        err.response = {
          data: { error: `Endpoint not implemented in mock: ${rawUrl}` },
          status: 404,
          statusText: "Not Found",
          headers: {},
          config: cfg,
        };
        return Promise.reject(err);
      };
      return config;
    }

    // Normalize known collection GET endpoints.
    const [requestPath, requestQuery = ""] =
      (config.url || "").split("?");

    const normalizedRequestPath =
      requestPath.replace(/\/+$/, "");

    if (
      config.method?.toLowerCase() === "get" &&
      SLASH_COMPATIBLE_COLLECTIONS.has(
        normalizedRequestPath
      )
    ) {
      if (!config._collectionRetryStartedAt) {
        config._collectionRetryStartedAt = Date.now();
      }
      if (!config._slashRetry) {
        config.url = `${normalizedRequestPath}/` +
          `${requestQuery ? `?${requestQuery}` : ""}`;
      }
    }

    // ─────────────────────────────────────────────────────────
    // AUTH TOKEN
    // ─────────────────────────────────────────────────────────

    const token = getToken();

    if (token) {
      config.headers = config.headers || {};
      config.headers.Authorization = `Bearer ${token}`;
    }

    // Global loading indicator.
    if (!config._silent) {
      _setLoading(1);
    }

    return config;
  },
  (error) => {
    _setLoading(-1);

    return Promise.reject(error);
  }
);

// ─────────────────────────────────────────────────────────────
// RESPONSE INTERCEPTOR
// ─────────────────────────────────────────────────────────────

api.interceptors.response.use(
  (response) => {
    if (!response.config?._silent) {
      _setLoading(-1);
    }

    _reportNetworkResult(true);

    return response;
  },

  async (error) => {
    if (!error.config?._silent) {
      _setLoading(-1);
    }

    // No HTTP response = network-level problem.
    _reportNetworkResult(Boolean(error.response));

    // The server asked us to slow down (backend/security/request_limit.py). Nothing was done with the request,
    // so wait as long as it says and send it again: a large bulk action just takes a little longer.
    if (error.response?.status === 429 && error.config && (error.config._slowDowns || 0) < 8) {
      let body = error.response.data;
      if (typeof Blob !== "undefined" && body instanceof Blob) {
        try { body = JSON.parse(await body.text()); } catch { body = null; }
      }
      if (body?.code === "slow_down") {
        error.config._slowDowns = (error.config._slowDowns || 0) + 1;
        const wait = Math.min(Number(body.retry_after) || 1, 30) * 1000 + Math.random() * 1000;
        await new Promise((resolve) => setTimeout(resolve, wait));
        return api(error.config);
      }
    }

    // A second login replaces the first session. Let AuthContext show the
    // reason and perform the single coordinated logout instead of allowing
    // the generic 401 branch below to redirect silently.
    if (
      error.response?.status === 401 &&
      error.response?.data?.detail === SESSION_REPLACED_DETAIL
    ) {
      // During an intentional logout, this can only be an already-in-flight
      // request from the session that is being closed. Never convert that stale
      // response into a "signed in elsewhere" event.
      if (
        typeof window !== "undefined" &&
        window.__TASKO_LOGOUT_IN_PROGRESS__
      ) {
        return Promise.reject(error);
      }

      const failedAuthHeader =
        error.config?.headers?.Authorization ||
        error.config?.headers?.authorization ||
        "";
      const failedToken =
        String(failedAuthHeader).replace(/^Bearer\s+/i, "").trim() || null;

      try {
        const stored = typeof window !== "undefined"
          ? (sessionStorage.getItem("user") || localStorage.getItem("user"))
          : null;
        if (stored) {
          const u = JSON.parse(stored);
          if (isPlatformOwner(u)) {
            return Promise.reject(error);
          }
        }
      } catch {}

      emitSessionReplacement(failedToken);
      return Promise.reject(error);
    }

    // Offline / Mock fallback when backend server is not running or unreachable (development only)
    const isOffline =
      !import.meta.env.PROD &&
      (!error.response ||
        error.code === "ERR_NETWORK" ||
        error.message === "Network Error" ||
        (!CONFIGURED_API_URL && [404, 502, 503, 504].includes(error.response?.status)));

    if (isOffline) {
      try {
        const { handleMockRoute } = await import("./mockBackend");
        const method = (error.config?.method || "get").toLowerCase();
        const rawUrl = error.config?.url || "";
        let bodyData = error.config?.data;
        if (typeof bodyData === "string") {
          try {
            bodyData = JSON.parse(bodyData);
          } catch {}
        }
        const mockRes = handleMockRoute(method, rawUrl, bodyData);
        if (mockRes) {
          return Promise.resolve({
            data: mockRes.data,
            status: mockRes.status || 200,
            statusText: "OK",
            headers: {},
            config: error.config,
          });
        }
      } catch (err) {
        console.warn("[MockBackend] Fallback error:", err);
      }
    }

    // ─────────────────────────────────────────────────────────
    // COLLECTION RETRY HANDLING
    // ─────────────────────────────────────────────────────────

    const requestUrl = error.config?.url || "";

    const [requestPath, requestQuery = ""] =
      requestUrl.split("?");

    const normalisedPath =
      requestPath.replace(/\/+$/, "");

    const isCollectionGet =
      error.config?.method?.toLowerCase() === "get" &&
      SLASH_COMPATIBLE_COLLECTIONS.has(
        normalisedPath
      );

    const responseStatus = error.response?.status;
    const retryableStatus = [502, 503, 504].includes(responseStatus);
    const isColdStartStatus = retryableStatus;

    if (isColdStartStatus && !error.config?._coldStartAttempt) {
      markBackendNotReady();
    }

    // One 10-second cumulative retry window includes delays and attempt timeouts.
    const retryWindowMs = 10000;
    const retryStartedAt = Number(error.config?._collectionRetryStartedAt || Date.now());
    const retryElapsedMs = Math.max(0, Date.now() - retryStartedAt);
    if (isCollectionGet && retryableStatus) {
      const attempt = Number(error.config?._coldStartAttempt || 0);
      const backoffs = [500, 1000];
      const delayMs = backoffs[attempt];
      const remainingMs = retryWindowMs - retryElapsedMs;

      if (attempt < backoffs.length && remainingMs > delayMs + 500) {
        const retryTimeoutMs = Math.max(
          250,
          Math.min(Number(error.config?.timeout || 8000), remainingMs - delayMs)
        );
        return new Promise((resolve, reject) => {
          setTimeout(() => {
            api.request({
              ...error.config,
              timeout: retryTimeoutMs,
              _coldStartAttempt: attempt + 1,
              _skipReadyGate: true,
            }).then(resolve).catch(reject);
          }, delayMs);
        });
      }
    }

    // A 404 is not a cold start. Try the alternate slash form once with a short timeout.
    if (isCollectionGet && responseStatus === 404 && !error.config?._slashRetry) {
      const alternatePath = requestPath.endsWith("/") ? normalisedPath : `${normalisedPath}/`;
      return api.request({
        ...error.config,
        timeout: Math.min(Number(error.config?.timeout || 5000), 5000),
        url: `${alternatePath}${requestQuery ? `?${requestQuery}` : ""}`,
        _slashRetry: true,
        _skipReadyGate: true,
      });
    }

    // ─────────────────────────────────────────────────────────
    // 401 — AUTHENTICATION
    // ─────────────────────────────────────────────────────────

    // Ignore stale 401/403 responses from requests that were already in
    // flight when the user intentionally logged out.
    if (
      typeof window !== "undefined" &&
      window.__TASKO_LOGOUT_IN_PROGRESS__ &&
      [401, 403].includes(error.response?.status)
    ) {
      return Promise.reject(error);
    }

    if (error.response?.status === 401) {
      const authHeader =
        error.config?.headers?.Authorization ||
        error.config?.headers?.authorization ||
        "";
      const failedToken = String(authHeader).replace(/^Bearer\\s+/i, "").trim() || null;

      clearToken(failedToken);
      sessionStorage.removeItem("user");

      try {
        if (failedToken && localStorage.getItem(TOKEN_KEY) === failedToken) {
          localStorage.removeItem("user");
          localStorage.removeItem("session_token");
        }
      } catch {}

      if (
        typeof window !== "undefined" &&
        !window.location.pathname.startsWith("/login")
      ) {
        window.location.href = "/login";
      }
    }

    // ─────────────────────────────────────────────────────────
    // 403 — PERMISSION DENIED
    // ─────────────────────────────────────────────────────────

    if (error.response?.status === 403) {
      if (typeof window !== "undefined") {
        window.dispatchEvent(
          new CustomEvent("permission-denied")
        );
      }
    }

    // ─────────────────────────────────────────────────────────
    // 422 — VALIDATION ERROR
    // ─────────────────────────────────────────────────────────

    if (error.response?.status === 422) {
      const detail =
        error.response.data?.detail;

      if (Array.isArray(detail)) {
        const msg = detail
          .map((e) => {
            const field =
              e.loc?.slice(-1)[0] || "field";

            return `${field}: ${e.msg}`;
          })
          .join(" · ");

        error.response.data._normalised = msg;
      }
    }

    return Promise.reject(error);
  }
);

// ─────────────────────────────────────────────────────────────
// SILENT GET
// ─────────────────────────────────────────────────────────────

export const silentGet = (
  url,
  config = {}
) =>
  api.get(url, {
    ...config,
    _silent: true,
  });

// ─────────────────────────────────────────────────────────────
// FILE UPLOAD
// ─────────────────────────────────────────────────────────────

export const upload = (
  url,
  formData,
  config = {}
) =>
  api.post(url, formData, {
    ...config,
    headers: {
      "Content-Type": "multipart/form-data",
      ...config.headers,
    },
  });

// ─────────────────────────────────────────────────────────────
// DEDUPLICATED GET
// ─────────────────────────────────────────────────────────────

export const deduplicatedGet = (
  url,
  config = {}
) => {
  const key =
    url +
    (
      config.params
        ? JSON.stringify(config.params)
        : ""
    );

  if (_inflight.has(key)) {
    return _inflight.get(key);
  }

  const promise = api
    .get(url, config)
    .finally(() => {
      setTimeout(() => {
        _inflight.delete(key);
      }, DEDUP_WINDOW_MS);
    });

  _inflight.set(key, promise);

  return promise;
};

// ─────────────────────────────────────────────────────────────
// PARALLEL GET
// ─────────────────────────────────────────────────────────────

export const parallelGet = async (
  urlMap,
  config = {}
) => {
  const keys = Object.keys(urlMap);

  const results =
    await Promise.allSettled(
      keys.map((key) =>
        deduplicatedGet(
          urlMap[key],
          config
        )
      )
    );

  return Object.fromEntries(
    keys.map((key, index) => [
      key,
      results[index].status === "fulfilled"
        ? results[index].value
        : null,
    ])
  );
};

// ─────────────────────────────────────────────────────────────
// ERROR FORMATTER
// ─────────────────────────────────────────────────────────────

export function getErrorMessage(error) {
  if (!error) {
    return "An unknown error occurred";
  }

  const data = error.response?.data;

  if (!data) {
    return error.message || "Network error";
  }

  if (data._normalised) {
    return data._normalised;
  }

  if (typeof data.detail === "string") {
    return data.detail;
  }

  if (Array.isArray(data.detail)) {
    return data.detail
      .map((e) => e.msg)
      .join(", ");
  }

  if (typeof data.message === "string") {
    return data.message;
  }

  return "Request failed";
}

// ─────────────────────────────────────────────────────────────
// DEFAULT EXPORT
// ─────────────────────────────────────────────────────────────

export default api;
