// Removes the background on the person's own computer: the model (BiRefNet-lite, MIT) runs here, in the browser,
// so the picture is not sent anywhere for this. Runs off the main thread to keep the screen responsive.
import * as ort from 'onnxruntime-web/wasm';
import { closerCrop, keptBox, mergeCrop, refine } from './matte';

const SIDE = 1024;                 // what the model looks at
const MEAN = [0.485, 0.456, 0.406];
const DEVIATION = [0.229, 0.224, 0.225];
export const MOST = 24e6;          // pixels kept in the result; larger pictures are scaled down to this
let model = null;
let session = null;

async function open() {
  // Always on the processor: the graphics-card route could not be shown to work, so it is not used.
  // No memory arena and no optimisations: the model needs about 2 GB while working, and a tab cannot spare more.
  session = await ort.InferenceSession.create(model, {
    executionProviders: ['wasm'], enableCpuMemArena: false, enableMemPattern: false,
    graphOptimizationLevel: 'disabled', extra: { session: { disable_prepacking: '1' } },
  });
}

function input(bitmap, crop) {
  const canvas = new OffscreenCanvas(SIDE, SIDE);
  const ctx = canvas.getContext('2d', { willReadFrequently: true });
  ctx.fillStyle = '#fff';                                   // see-through parts of a PNG read as white
  ctx.fillRect(0, 0, SIDE, SIDE);
  ctx.imageSmoothingQuality = 'high';
  const { left, top, right, bottom } = crop || { left: 0, top: 0, right: 1, bottom: 1 };
  ctx.drawImage(bitmap, left * bitmap.width, top * bitmap.height, (right - left) * bitmap.width,
    (bottom - top) * bitmap.height, 0, 0, SIDE, SIDE);
  const { data } = ctx.getImageData(0, 0, SIDE, SIDE);
  const values = new Float32Array(3 * SIDE * SIDE);
  for (let i = 0; i < SIDE * SIDE; i += 1) {
    for (let c = 0; c < 3; c += 1) values[c * SIDE * SIDE + i] = (data[i * 4 + c] / 255 - MEAN[c]) / DEVIATION[c];
  }
  return new ort.Tensor('float32', values, [1, 3, SIDE, SIDE]);
}

async function look(bitmap, crop) {
  const feed = { [session.inputNames[0]]: input(bitmap, crop) };
  const out = await session.run(feed);
  const raw = await out[session.outputNames[0]].getData();
  const matte = new Float32Array(SIDE * SIDE);
  for (let i = 0; i < matte.length; i += 1) matte[i] = 1 / (1 + Math.exp(-raw[i]));
  return matte;
}

async function cut(bitmap) {
  const matte = await look(bitmap);
  // each look takes a while, so only a really small subject gets the second one
  const crop = closerCrop(keptBox(matte, SIDE, SIDE), 0.15);
  if (crop) mergeCrop(matte, await look(bitmap, crop), SIDE, crop);

  const scale = Math.min(1, Math.sqrt(MOST / (bitmap.width * bitmap.height)));
  const width = Math.max(1, Math.round(bitmap.width * scale));
  const height = Math.max(1, Math.round(bitmap.height * scale));
  const canvas = new OffscreenCanvas(width, height);
  const ctx = canvas.getContext('2d', { willReadFrequently: true });
  ctx.imageSmoothingQuality = 'high';
  ctx.drawImage(bitmap, 0, 0, width, height);
  const picture = ctx.getImageData(0, 0, width, height);
  const before = new Uint8Array(width * height);            // a transparent PNG stays transparent where it was
  for (let i = 0; i < before.length; i += 1) before[i] = picture.data[i * 4 + 3];
  const alpha = refine(matte, SIDE, SIDE, picture.data, width, height);
  let kept = 0;
  for (let i = 0; i < alpha.length; i += 1) {
    const a = before[i] === 255 ? alpha[i] : Math.round((alpha[i] * before[i]) / 255);
    picture.data[i * 4 + 3] = a;
    if (a > 127) kept += 1;
  }
  return { picture, empty: kept < alpha.length * 0.002 };
}

self.onmessage = async ({ data }) => {
  try {
    if (data.type === 'load') {
      model = data.model;
      await open();
      self.postMessage({ type: 'ready' });
    } else if (data.type === 'cut') {
      const { picture, empty } = await cut(data.bitmap);
      data.bitmap.close();
      self.postMessage({ type: 'done', id: data.id, picture, empty }, [picture.data.buffer]);
    }
  } catch (error) {
    console.warn('Remove background:', String(error?.message || error));
    self.postMessage({ type: 'failed', id: data.id, message: String(error?.message || error) });
  }
};
