// The menu order and the tab order are saved in the same account record. Both ask for it as the screen opens,
// so one request answers everyone who asks while it is on its way.
import api from "@/lib/api";

const waiting = new Map();

export function fetchUiPreferences(userId) {
  if (!waiting.has(userId)) {
    const request = api.get("/ui-preferences", { _silent: true });
    waiting.set(userId, request);
    request.finally(() => waiting.delete(userId)).catch(() => {});
  }
  return waiting.get(userId);
}
