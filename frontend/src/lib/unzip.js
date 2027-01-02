// Opens a ZIP in the browser: lists what is inside, and gives each file only when it is asked for, so that a ZIP of
// hundreds of invoices is never in memory as a whole. Nothing is sent anywhere. No package needed.
const END = 0x06054b50; const ENTRY = 0x02014b50; const LOCAL = 0x04034b50;
const MIME = { pdf: 'application/pdf', png: 'image/png', jpg: 'image/jpeg', jpeg: 'image/jpeg', webp: 'image/webp', tif: 'image/tiff', tiff: 'image/tiff', bmp: 'image/bmp', doc: 'application/msword', docx: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document' };

const view = async (blob, from, to) => new DataView(await blob.slice(from, to).arrayBuffer());

/** [{ name, path, size, read() }] for the files in the ZIP; folders and the system's own hidden files are left out. */
export async function unzip(blob) {
  const tail = await view(blob, Math.max(0, blob.size - 65557), blob.size);
  let at = -1;
  for (let i = tail.byteLength - 22; i >= 0; i -= 1) if (tail.getUint32(i, true) === END) { at = i; break; }
  if (at < 0) throw new Error('This is not a ZIP file, or it is damaged.');
  const count = tail.getUint16(at + 10, true); const size = tail.getUint32(at + 12, true); const start = tail.getUint32(at + 16, true);
  if (count === 0xffff || start === 0xffffffff) throw new Error('This ZIP is too large to open here. Make smaller ZIP files.');
  const dir = await view(blob, start, start + size);
  const out = [];
  let p = 0;
  for (let n = 0; n < count && p + 46 <= dir.byteLength; n += 1) {
    if (dir.getUint32(p, true) !== ENTRY) throw new Error('This ZIP is damaged.');
    const flags = dir.getUint16(p + 8, true); const method = dir.getUint16(p + 10, true);
    const packed = dir.getUint32(p + 20, true); const full = dir.getUint32(p + 24, true);
    const nameLen = dir.getUint16(p + 28, true); const skip = nameLen + dir.getUint16(p + 30, true) + dir.getUint16(p + 32, true);
    const offset = dir.getUint32(p + 42, true);
    const path = new TextDecoder(flags & 0x800 ? 'utf-8' : 'windows-1252').decode(new Uint8Array(dir.buffer, dir.byteOffset + p + 46, nameLen)).replace(/\\/g, '/');
    p += 46 + skip;
    const name = path.split('/').pop();
    if (!name || name.startsWith('.') || path.startsWith('__MACOSX/') || /^(thumbs\.db|desktop\.ini)$/i.test(name)) continue;
    out.push({
      name, path, size: full,
      read: async () => {
        if (flags & 1) throw new Error('This ZIP has a password. Make it again without one.');
        if (method !== 0 && method !== 8) throw new Error('This file is packed in a way that cannot be opened here.');
        const head = await view(blob, offset, offset + 30);
        if (head.getUint32(0, true) !== LOCAL) throw new Error('This ZIP is damaged.');
        const from = offset + 30 + head.getUint16(26, true) + head.getUint16(28, true);
        const part = blob.slice(from, from + packed);
        const data = method === 0 ? part : await new Response(part.stream().pipeThrough(new DecompressionStream('deflate-raw'))).blob();
        if (data.size !== full) throw new Error('This file is damaged inside the ZIP.');
        return new File([data], name, { type: MIME[name.split('.').pop().toLowerCase()] || '' });
      },
    });
  }
  return out;
}
