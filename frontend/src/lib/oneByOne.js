// Several files that do not depend on each other are sent one after the other: the server never holds them all at
// once, a slow connection has less to lose, and one bad file does not stop the rest.

/** `send(file)` for each file. `onStep(number, total, name)` before each. Throws only when none went through. */
export async function oneByOne(files, send, onStep) {
  const list = Array.from(files || []);
  const results = [];
  const failed = [];
  for (let i = 0; i < list.length; i += 1) {
    onStep?.(i + 1, list.length, list[i].name);
    try {
      results.push(await send(list[i]));
    } catch (error) {
      if (error?.code === 'ERR_CANCELED' || error?.name === 'AbortError' || error?.response?.status === 401) throw error;
      failed.push({ name: list[i].name, error });
    }
  }
  if (!results.length && failed.length) throw failed[0].error;
  return { results, failed };
}

/** "a.pdf: why" for each file that did not go through. */
export const whatFailed = (failed, errText) => failed.map((f) => `${f.name}: ${errText(f.error)}`).join(' · ');
