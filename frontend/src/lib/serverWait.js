// When the OneNexa server restarts (an update, or a fault) it is away for a minute or two. Work that only reads files
// can safely be sent again, so the screens wait for the server instead of blaming the person's connection.

/** Longest the server is waited for. */
export const WAIT_FOR_SERVER = 4 * 60 * 1000;

/** No answer at all, or the host saying that the server behind it is not up. A slow upload that timed out is not. */
export const serverIsAway = (e) => {
  if (!e || e.code === 'ECONNABORTED' || e.code === 'ERR_CANCELED') return false;
  if (e.response) return [502, 503, 504].includes(e.response.status) && typeof e.response.data?.detail !== 'string';
  return Boolean(e.isAxiosError || e.code === 'ERR_NETWORK' || e.request);
};

export const awayText = () => (typeof navigator !== 'undefined' && navigator.onLine === false
  ? 'This computer is not connected to the internet. Your files are kept here and will be sent when it is back…'
  : 'OneNexa’s server is restarting. Your files are kept here and will be sent again by themselves…');

/** `send()` again until the server answers. `onWait(text)` tells the person; `live()` false stops it. */
export async function sendWhenBack(send, { onWait, live = () => true, waitFor = WAIT_FOR_SERVER, pause = 5000 } = {}) {
  const until = Date.now() + waitFor;
  for (;;) {
    try {
      return await send();
    } catch (e) {
      if (!serverIsAway(e) || !live() || Date.now() + pause > until) throw e;
      onWait?.(awayText());
      await new Promise((r) => { setTimeout(r, pause); });
      if (!live()) throw e;
    }
  }
}
