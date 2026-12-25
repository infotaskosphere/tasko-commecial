// The user's own order for the left-menu items inside each module (Records, Finix, ...).
// Saved in the browser right away and on the user's account (/ui-preferences), so the
// arrangement follows them to other devices. Items the user never placed (for example a
// page added later) keep their standard position after the placed ones.
import { useCallback, useEffect, useRef, useState } from "react";
import api from "@/lib/api";
import { fetchUiPreferences } from "@/lib/uiPreferences";

const keyFor = (userId) => `tasko_sidebar_order_${userId || "anon"}`;

function readLocal(userId) {
  try {
    const raw = JSON.parse(localStorage.getItem(keyFor(userId)) || "null");
    return raw && typeof raw === "object" && !Array.isArray(raw) ? raw : {};
  } catch {
    return {};
  }
}

function writeLocal(userId, order) {
  try { localStorage.setItem(keyFor(userId), JSON.stringify(order)); } catch { /* storage full or blocked */ }
}

export function useSidebarOrder(userId) {
  const [order, setOrder] = useState(() => readLocal(userId));
  const saveTimer = useRef(null);

  useEffect(() => {
    setOrder(readLocal(userId));
    if (!userId) return undefined;
    let alive = true;
    fetchUiPreferences(userId)
      .then((res) => {
        if (!alive) return;
        const server = res?.data?.sidebar_order;
        // The account copy wins when it has something; otherwise keep the local one.
        if (server && Object.keys(server).length) {
          setOrder(server);
          writeLocal(userId, server);
        }
      })
      .catch(() => {});
    return () => { alive = false; };
  }, [userId]);

  const persist = useCallback((next) => {
    setOrder(next);
    writeLocal(userId, next);
    window.clearTimeout(saveTimer.current);
    saveTimer.current = window.setTimeout(() => {
      api.put("/ui-preferences", { sidebar_order: next }, { _silent: true }).catch(() => {});
    }, 600);
  }, [userId]);

  return {
    order,
    setGroupOrder: (groupId, paths) => persist({ ...order, [groupId]: paths }),
    resetGroup: (groupId) => { const next = { ...order }; delete next[groupId]; persist(next); },
  };
}
