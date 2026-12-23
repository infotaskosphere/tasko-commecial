/**
 * Saving and printing documents inside the OneNexa phone app.
 *
 * A phone browser can print a new window to PDF and save downloads; the app's web view can do neither, so an invoice
 * opened on screen but could not be saved. Here, inside the app only, the same calls the pages already make
 * (window.open + print, and download links) are handed to the app's own "OneNexaDocuments" part, which shows
 * Android's Save as PDF / Print screen and puts files in the phone's Downloads folder.
 *
 * Nothing changes in a browser or in the computer software.
 */
import { toast } from "sonner";

const UPDATE = "Update the OneNexa app to save documents. This version cannot save them.";

export function installMobileDocuments(win = window) {
  if (!win.Capacitor?.isNativePlatform?.()) return false;
  const plugin = () => win.Capacitor.Plugins?.OneNexaDocuments;

  // Pages often revoke a download's address straight after clicking it, so keep the content to hand.
  const blobs = new Map();
  const createURL = win.URL.createObjectURL.bind(win.URL);
  const revokeURL = win.URL.revokeObjectURL.bind(win.URL);
  win.URL.createObjectURL = (item) => { const url = createURL(item); blobs.set(url, item); return url; };
  win.URL.revokeObjectURL = (url) => { win.setTimeout(() => blobs.delete(url), 1000); revokeURL(url); };

  const contentOf = (url) => (blobs.has(url) ? Promise.resolve(blobs.get(url)) : win.fetch(url).then((r) => r.blob()));
  const base64 = (blob) => new Promise((resolve, reject) => {
    const reader = new win.FileReader();
    reader.onload = () => resolve(String(reader.result).split(",")[1] || "");
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(blob);
  });

  const printHtml = async (html, title) => {
    if (!plugin()) { toast.error(UPDATE); return; }
    const name = title || /<title[^>]*>([^<]*)<\/title>/i.exec(html)?.[1]?.trim() || "OneNexa document";
    try { await plugin().printDocument({ html, title: name }); }
    catch { toast.error("The document could not be opened for saving."); }
  };

  const save = async (url, name, content) => {
    if (!plugin()) { toast.error(UPDATE); return; }
    try {
      const blob = await (content || contentOf(url));
      const { name: saved } = await plugin().saveFile({
        name: name || "OneNexa file", mime: blob.type || "application/octet-stream", data: await base64(blob),
      });
      toast.success(`Saved to Downloads: ${saved}`);
    } catch { toast.error("The file could not be saved."); }
  };

  // A stand-in for the new window a page writes its document into.
  const documentWindow = () => {
    let html = "";
    let onload = null;
    const later = () => { if (onload) { const run = onload; onload = null; win.setTimeout(run, 0); } };
    const doc = {
      title: "",
      open() { html = ""; },
      write(text) { html += text; },
      close() { later(); },
    };
    return {
      document: doc,
      closed: false,
      focus() {},
      close() { this.closed = true; },
      print() { printHtml(html, doc.title); },
      set onload(fn) { onload = fn; if (html) later(); },
      get onload() { return onload; },
      location: { set href(url) { open(url); }, assign(url) { open(url); }, replace(url) { open(url); } },
    };
  };

  const openWindow = win.open.bind(win);
  function open(url, ...rest) {
    if (!url || url === "about:blank") return documentWindow();
    if (/^(blob|data):/i.test(url)) {
      const view = documentWindow();
      const content = contentOf(url);
      content.then(async (blob) => {
        if (/^text\/html/i.test(blob.type)) { view.document.write(await blob.text()); view.print(); }
        else save(url, "OneNexa document.pdf", Promise.resolve(blob));
      }).catch(() => toast.error("The document could not be opened."));
      // The page's own onload → print() is not used here: the document is printed above, once it has been read.
      return { document: view.document, focus() {}, close() {}, print() {}, set onload(_) {} };
    }
    return openWindow(url, ...rest);
  }
  win.open = open;

  // Print buttons that print the page itself.
  win.print = () => {
    if (!plugin()) { toast.error(UPDATE); return; }
    plugin().printPage({ title: win.document.title }).catch(() => toast.error("The page could not be printed."));
  };

  // Download links, whether tapped or "clicked" by an export.
  const download = (link) => {
    const url = link?.href || "";
    if (!link?.hasAttribute?.("download") || !/^(blob|data):/i.test(url)) return false;
    save(url, link.getAttribute("download"), contentOf(url));
    return true;
  };
  const proto = win.HTMLAnchorElement.prototype;
  const click = proto.click;
  const dispatch = proto.dispatchEvent;
  proto.click = function () { if (!download(this)) click.call(this); };
  proto.dispatchEvent = function (event) {
    if (event?.type === "click" && download(this)) return true;
    return dispatch.call(this, event);
  };
  win.document.addEventListener("click", (event) => {
    if (download(event.target?.closest?.("a[download]"))) event.preventDefault();
  }, true);
  return true;
}
