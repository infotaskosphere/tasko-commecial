// The cut-out model, fetched once from OneNexa's server and then kept by this browser.
import api from '@/lib/api';

export const MODEL_VERSION = 'birefnet-lite-1';
const CACHE = 'docmatic-models';
const KEY = `/docmatic-model/${MODEL_VERSION}`;

async function stored() {
  try {
    const hit = await (await window.caches.open(CACHE)).match(KEY);
    return hit ? await hit.arrayBuffer() : null;
  } catch { return null; }
}

async function keep(bytes) {
  try {
    const cache = await window.caches.open(CACHE);
    const old = await cache.keys();
    await Promise.all(old.map((k) => cache.delete(k)));
    await cache.put(KEY, new Response(bytes.slice(0), { headers: { 'Content-Type': 'application/octet-stream' } }));
  } catch { /* no room to keep it: fetched again next time */ }
}

export async function loadModel(onProgress) {
  const have = await stored();
  if (have) return have;
  const { data } = await api.get('/docmatic/cutout-model', {
    responseType: 'arraybuffer', timeout: 0, _silent: true, cache: false,
    onDownloadProgress: (e) => onProgress?.(e.total ? e.loaded / e.total : 0, e.loaded),
  });
  await keep(data);
  return data;
}
