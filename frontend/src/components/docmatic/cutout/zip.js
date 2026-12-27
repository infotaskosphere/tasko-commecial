// A ZIP without compression (pictures are compressed already), so many cut-outs download as one file.
const TABLE = Array.from({ length: 256 }, (_, n) => {
  let c = n;
  for (let k = 0; k < 8; k += 1) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
  return c >>> 0;
});

export function crc32(bytes) {
  let c = 0xffffffff;
  for (let i = 0; i < bytes.length; i += 1) c = TABLE[(c ^ bytes[i]) & 255] ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
}

const record = (size) => { const view = new DataView(new ArrayBuffer(size)); return view; };

// files: [{ name, bytes: Uint8Array }] → array of parts for a Blob
export function zipParts(files) {
  const parts = []; const index = [];
  let offset = 0;
  files.forEach(({ name, bytes }) => {
    const title = new TextEncoder().encode(name);
    const crc = crc32(bytes);
    const head = record(30);
    head.setUint32(0, 0x04034b50, true); head.setUint16(4, 20, true); head.setUint16(6, 0x0800, true);
    head.setUint16(12, 0x21, true);                                    // 1 January 1980
    head.setUint32(14, crc, true); head.setUint32(18, bytes.length, true); head.setUint32(22, bytes.length, true);
    head.setUint16(26, title.length, true);
    const entry = record(46);
    entry.setUint32(0, 0x02014b50, true); entry.setUint16(4, 20, true); entry.setUint16(6, 20, true);
    entry.setUint16(8, 0x0800, true); entry.setUint16(14, 0x21, true); entry.setUint32(16, crc, true);
    entry.setUint32(20, bytes.length, true); entry.setUint32(24, bytes.length, true);
    entry.setUint16(28, title.length, true); entry.setUint32(42, offset, true);
    parts.push(new Uint8Array(head.buffer), title, bytes);
    index.push(new Uint8Array(entry.buffer), title);
    offset += 30 + title.length + bytes.length;
  });
  const indexSize = index.reduce((n, p) => n + p.length, 0);
  const end = record(22);
  end.setUint32(0, 0x06054b50, true); end.setUint16(8, files.length, true); end.setUint16(10, files.length, true);
  end.setUint32(12, indexSize, true); end.setUint32(16, offset, true);
  return [...parts, ...index, new Uint8Array(end.buffer)];
}
