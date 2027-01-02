// The ZIP opener against real ZIP files made by Python's zipfile.
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { readFileSync, mkdtempSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { unzip } from '../src/lib/unzip.js';

const file = join(mkdtempSync(join(tmpdir(), 'zip-')), 'a.zip');
execFileSync('python3', ['-c', `
import sys, zipfile
z = zipfile.ZipFile(sys.argv[1], 'w', zipfile.ZIP_DEFLATED)
z.writestr('SAMPLE INV/ONE CO/INV-1.pdf', b'%PDF one ' * 5000)
z.writestr('SAMPLE INV/\\u0a97\\u0ac1\\u0a9c.pdf', b'%PDF two')
z.writestr(zipfile.ZipInfo('plain.txt'), b'stored')
z.writestr('__MACOSX/._INV-1.pdf', b'x'); z.writestr('SAMPLE INV/.DS_Store', b'x'); z.writestr('SAMPLE INV/Thumbs.db', b'x'); z.writestr('SAMPLE INV/EMPTY/', b'')
z.comment = b'made for a test'; z.close()`, file]);
const entries = await unzip(new Blob([readFileSync(file)]));
assert.deepEqual(entries.map((e) => e.name), ['INV-1.pdf', 'ગુજ.pdf', 'plain.txt']);
assert.equal(entries[0].path, 'SAMPLE INV/ONE CO/INV-1.pdf');
const one = await entries[0].read();
assert.equal(one.size, 45000); assert.equal(one.type, 'application/pdf'); assert.ok((await one.text()).endsWith('%PDF one '));
assert.equal(await (await entries[2].read()).text(), 'stored');
await assert.rejects(unzip(new Blob(['not a zip at all, only some text'])), /not a ZIP/);
const bytes = readFileSync(file);
await assert.rejects(unzip(new Blob([bytes.subarray(0, bytes.length - 200)])), /not a ZIP/);
console.log('unzip ok');
