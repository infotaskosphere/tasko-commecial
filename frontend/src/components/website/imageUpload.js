// Turn an image picked from the computer/phone into a compact data URL for the website.
// Large photos are resized (longest side ≤ maxSide) and re-encoded so the saved website
// stays small and loads fast; SVG and small files are kept as they are.

const MAX_INPUT_BYTES = 15 * 1024 * 1024;

function readAsDataUrl(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(new Error("Could not read the file."));
    reader.readAsDataURL(file);
  });
}

function loadImage(url) {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => resolve(img);
    img.onerror = () => reject(new Error("This file is not an image the browser can open."));
    img.src = url;
  });
}

export async function imageFileToDataUrl(file, { maxSide = 1600, keepUnderBytes = 350 * 1024 } = {}) {
  if (!file) throw new Error("No file chosen.");
  const isImage = file.type?.startsWith("image/") || /\.(png|jpe?g|gif|webp|svg|avif|bmp)$/i.test(file.name || "");
  if (!isImage) throw new Error("Please choose an image file (PNG, JPG, SVG, WebP or GIF).");
  if (file.size > MAX_INPUT_BYTES) throw new Error("That image is larger than 15 MB. Please pick a smaller one.");

  const original = await readAsDataUrl(file);
  // SVGs scale without loss; GIFs may be animated; small files are already fine.
  if (file.type === "image/svg+xml" || file.type === "image/gif" || file.size <= keepUnderBytes) return original;

  const img = await loadImage(original);
  const scale = Math.min(1, maxSide / Math.max(img.naturalWidth, img.naturalHeight));
  const w = Math.max(1, Math.round(img.naturalWidth * scale));
  const h = Math.max(1, Math.round(img.naturalHeight * scale));
  const canvas = document.createElement("canvas");
  canvas.width = w;
  canvas.height = h;
  canvas.getContext("2d").drawImage(img, 0, 0, w, h);
  // PNG keeps transparency for logos; photos become WebP (or JPEG where WebP is missing).
  const keepAlpha = file.type === "image/png" || file.type === "image/webp";
  let out = keepAlpha ? canvas.toDataURL("image/png") : canvas.toDataURL("image/webp", 0.85);
  if (keepAlpha && out.length > 900 * 1024) out = canvas.toDataURL("image/webp", 0.9);
  if (!out.startsWith("data:image/webp") && !out.startsWith("data:image/png")) out = canvas.toDataURL("image/jpeg", 0.85);
  return out.length < original.length ? out : original;
}
