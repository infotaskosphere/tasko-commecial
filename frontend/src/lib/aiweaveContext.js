/** The words of attached files that travel with each question of a chat. */
export const CONTEXT_LIMIT = 120000;
const BOUNDARY = "\n\n--- DOCUMENT BOUNDARY ---\n\n";

/**
 * Adds newly read files to what the chat already holds. Each file keeps its beginning (parties, recitals) when
 * room runs short; older files make way for newer ones.
 */
export function addToContext(held, results, limit = CONTEXT_LIMIT) {
  const room = Math.floor(limit / Math.max(results.length, 1)) - 200;
  let cut = false;
  const fresh = results.map((x) => {
    const words = String(x.text || "").trim();
    if (words.length > room) cut = true;
    return `DOCUMENT: ${x.filename || "Attached file"}\nTEXT:\n${words.slice(0, room)}`;
  });
  let parts = [...(held ? held.split(BOUNDARY) : []), ...fresh];
  while (parts.length > fresh.length && parts.join(BOUNDARY).length > limit) {
    parts = parts.slice(1);
    cut = true;
  }
  return { text: parts.join(BOUNDARY), cut };
}
