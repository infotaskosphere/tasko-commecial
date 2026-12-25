// The user's own order (and hidden set) for the module tabs in the top bar.
// Saved in the browser right away and on the user's account (/ui-preferences), so the
// arrangement follows them to other devices.
import { useCallback, useEffect, useRef, useState } from "react";
import api from "@/lib/api";
import { fetchUiPreferences } from "@/lib/uiPreferences";

const keyFor = (userId) => `tasko_module_tabs_${userId || "anon"}`;

function readLocal(userId) {
  try {
    const raw = JSON.parse(localStorage.getItem(keyFor(userId)) || "null");
    return {
      order: Array.isArray(raw?.order) ? raw.order : [],
      hidden: Array.isArray(raw?.hidden) ? raw.hidden : [],
    };
  } catch {
    return { order: [], hidden: [] };
  }
}

function writeLocal(userId, prefs) {
  try { localStorage.setItem(keyFor(userId), JSON.stringify(prefs)); } catch { /* storage full or blocked */ }
}

/** Order `ids` by the saved order; ids the user never placed keep their default order at the end. */
export function applyTabOrder(ids, order = []) {
  const unique = [...new Set(ids)];
  const placed = order.filter((id) => unique.includes(id));
  return [...placed, ...unique.filter((id) => !placed.includes(id))];
}

/** Move `id` to sit before `beforeId` (or to the end when beforeId is null) within `ids`. */
export function moveTab(ids, id, beforeId) {
  if (id === beforeId) return ids;
  const rest = ids.filter((x) => x !== id);
  const at = beforeId == null ? rest.length : rest.indexOf(beforeId);
  rest.splice(at < 0 ? rest.length : at, 0, id);
  return rest;
}

export function useModuleTabPrefs(userId) {
  const [prefs, setPrefs] = useState(() => readLocal(userId));
  const saveTimer = useRef(null);

  useEffect(() => {
    setPrefs(readLocal(userId));
    if (!userId) return undefined;
    let alive = true;
    fetchUiPreferences(userId)
      .then((res) => {
        if (!alive) return;
        const server = { order: res?.data?.module_tab_order || [], hidden: res?.data?.module_tab_hidden || [] };
        // The account copy wins when it has something; otherwise keep (and upload) the local one.
        if (server.order.length || server.hidden.length) {
          setPrefs(server);
          writeLocal(userId, server);
        }
      })
      .catch(() => {});
    return () => { alive = false; };
  }, [userId]);

  const persist = useCallback((next) => {
    setPrefs(next);
    writeLocal(userId, next);
    window.clearTimeout(saveTimer.current);
    saveTimer.current = window.setTimeout(() => {
      api.put("/ui-preferences", { module_tab_order: next.order, module_tab_hidden: next.hidden }, { _silent: true }).catch(() => {});
    }, 600);
  }, [userId]);

  return {
    order: prefs.order,
    hidden: prefs.hidden,
    setOrder: (order) => persist({ ...prefs, order }),
    setHidden: (hidden) => persist({ ...prefs, hidden }),
    reset: () => persist({ order: [], hidden: [] }),
  };
}
