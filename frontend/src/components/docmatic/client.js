// Talking to DocMatic on the server (/api/docmatic) and to the copies on the super admin's computer.
import api from '@/lib/api';

const LONG = { timeout: 660000, _silent: true };
const FORM = { ...LONG, headers: { 'Content-Type': 'multipart/form-data' } };

export const size = (n) => (n > 1048576 ? `${(n / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`);
export const stem = (name) => String(name || '').replace(/\.[^.]+$/, '');
export const extOf = (name) => (/\.[^.]+$/.exec(String(name || ''))?.[0] || '').toLowerCase();

// the server's own words, also when the answer came back as a file
export async function why(error) {
  let data = error?.response?.data;
  if (data instanceof Blob || data instanceof ArrayBuffer) {
    try { data = JSON.parse(await new Response(data).text()); } catch { data = null; }
  }
  if (typeof data?.detail === 'string') return data.detail;
  if (error?.code === 'ECONNABORTED') return 'This took too long. Try fewer pages or a smaller file.';
  if (!error?.response) return 'The server could not be reached. Check the internet connection and try again.';
  return 'That did not work. Please try again.';
}

export async function run({ tool, options = {}, download = 'each', files = [], extras = [], onProgress }) {
  const form = new FormData();
  form.append('tool', tool);
  form.append('options', JSON.stringify(options));
  form.append('download', download);
  files.forEach((f) => form.append('files', f, f.name));
  extras.forEach((f) => form.append('extras', f, f.name));
  const { data } = await api.post('/docmatic/run', form, {
    ...FORM, onUploadProgress: (e) => onProgress?.(e.total ? e.loaded / e.total : 0),
  });
  return data;
}

export async function pages(file, start = 1, count = 24, width = 240) {
  const form = new FormData();
  form.append('file', file, file.name);
  form.append('start', String(start));
  form.append('count', String(count));
  form.append('width', String(width));
  const { data } = await api.post('/docmatic/pages', form, FORM);
  return data;
}

export async function fields(file, suggest = false) {
  const form = new FormData();
  form.append('file', file, file.name);
  form.append('suggest', suggest ? 'true' : 'false');
  const { data } = await api.post('/docmatic/fields', form, FORM);
  return data;
}

// Pictures made in the browser, sent on for the super admin's computer. Returns how many were too large to send.
export async function keepCopies(files) {
  const small = files.filter((f) => f.size <= 40 * 1048576);
  const batches = [];
  let total = 0;
  small.forEach((f) => {
    if (!batches.length || total + f.size > 80 * 1048576 || batches.at(-1).length >= 20) { batches.push([]); total = 0; }
    batches.at(-1).push(f);
    total += f.size;
  });
  for (const batch of batches) {
    const form = new FormData();
    batch.forEach((f) => form.append('files', f, f.name));
    await api.post('/docmatic/keep', form, FORM);
  }
  return files.length - small.length;
}

export function saveBlob(blob, name) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 60000);
}

const blob = (url, extra) => api.get(url, { ...LONG, ...extra, responseType: 'blob', cache: false });

export const downloadOne = async (job, file) => saveBlob((await blob(`/docmatic/job/${job}/${file.i}`)).data, file.name);
export const downloadZip = async (job, name) => saveBlob((await blob(`/docmatic/job/${job}/zip`)).data, `${name}.zip`);

export const savedList = async () => (await api.get('/desktop/docmatic/saved', { _silent: true, cache: false, timeout: 40000 })).data.files;
export const savedFile = async (f) => saveBlob((await blob(`/desktop/docmatic/saved/${encodeURIComponent(f.id)}`)).data, f.name);
