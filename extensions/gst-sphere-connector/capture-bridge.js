/* Isolated world: passes files saved by gst.gov.in pages to the background worker. */
window.addEventListener('message', (event) => {
  if (event.source !== window || !event.data || event.data.__gstSphere !== 'file') return;
  const { name, type, bytes } = event.data;
  // the buffer comes from the page's JavaScript world: instanceof would be false here
  if (Object.prototype.toString.call(bytes) !== '[object ArrayBuffer]') return;
  // chrome.runtime messages are JSON: send the bytes as base64
  const u8 = new Uint8Array(bytes);
  let bin = '';
  for (let i = 0; i < u8.length; i += 0x8000) bin += String.fromCharCode.apply(null, u8.subarray(i, i + 0x8000));
  try {
    chrome.runtime.sendMessage({ type: 'captured', name, mime: type, b64: btoa(bin), page: location.href });
  } catch (e) { /* extension reloaded: the page needs a refresh */ }
});
