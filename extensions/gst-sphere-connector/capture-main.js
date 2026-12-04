/*
 * Runs inside gst.gov.in pages (page world). The portal builds many downloads in the browser
 * (a Blob handed to an <a download> link). Those never reach chrome.downloads as a URL the
 * extension can re-read, so the Blob is handed over at the moment the page saves it.
 * Nothing is sent anywhere from here: the bridge script decides, and only for return files.
 */
(() => {
  if (window.__gstSphereCapture) return;
  window.__gstSphereCapture = true;

  const blobs = new Map();                       // blob: URL → Blob, most recent 30
  const origCreate = URL.createObjectURL.bind(URL);
  URL.createObjectURL = function (obj) {
    const url = origCreate(obj);
    try {
      if (obj instanceof Blob) {
        blobs.set(url, obj);
        if (blobs.size > 30) blobs.delete(blobs.keys().next().value);
      }
    } catch (e) { /* never break the page */ }
    return url;
  };

  const sent = new Set();
  const wanted = (name) => /\.(json|zip|xlsx|xls)$/i.test(name || '') || !name;

  async function hand(href, name) {
    try {
      let blob = null;
      if (href.startsWith('blob:')) blob = blobs.get(href) || null;
      else if (href.startsWith('data:')) blob = await (await fetch(href)).blob();
      if (!blob || blob.size === 0 || blob.size > 20 * 1024 * 1024) return;
      const key = `${href}|${blob.size}`;
      if (sent.has(key)) return;
      sent.add(key);
      const buf = await blob.arrayBuffer();
      window.postMessage({ __gstSphere: 'file', name: name || 'download', type: blob.type || '', bytes: buf }, '*', [buf]);
    } catch (e) { /* ignore */ }
  }

  function inspect(a) {
    if (!a || !a.href) return;
    const href = String(a.href);
    if (!(href.startsWith('blob:') || href.startsWith('data:'))) return;
    const name = a.getAttribute('download') || '';
    if (wanted(name)) hand(href, name);
  }

  const origClick = HTMLAnchorElement.prototype.click;
  HTMLAnchorElement.prototype.click = function () {
    inspect(this);
    return origClick.apply(this, arguments);
  };
  document.addEventListener('click', (e) => {
    const a = e.target && e.target.closest ? e.target.closest('a[href]') : null;
    if (a) inspect(a);
  }, true);

  const origOpen = window.open;
  window.open = function (url) {
    try { if (typeof url === 'string' && url.startsWith('blob:')) hand(url, ''); } catch (e) { /* ignore */ }
    return origOpen.apply(this, arguments);
  };
})();
