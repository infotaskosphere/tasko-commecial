"""The .onx backup container: compressed, encrypted, Taskosphere-only.

Layout
    b"ONX\\x01TASKOSPHERE\\n"            magic (not a zip, not any standard format)
    {json header}\\n                       format, version, compression, cipher, kdf, salt, nonce
    AES-256-GCM( zstd( backup zip ) )      the header is authenticated data
    16-byte GCM tag

The plain backup (a zip of JSONL collections, unchanged inside) is compressed
with zstd before it is encrypted: encrypted bytes cannot be compressed, which
is why the older .onenexa files were larger than the data they held. Typical
business data shrinks about 10x. Everything is streamed in 1 MB chunks, so
neither creating nor restoring holds the backup in memory.

This module is identical in tasko-commecial and Final-Taskosphere-3; a .onx
file made by either app restores in the other.
"""
from __future__ import annotations

import base64
import json
import os
import tempfile
from typing import Callable, Optional

import zstandard as zstd
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

ONX_MAGIC = b"ONX\x01TASKOSPHERE\n"
ONX_EXTENSION = ".onx"
ONX_VERSION = 1
CHUNK = 1024 * 1024
DEFAULT_LEVEL = int(os.getenv("BACKUP_ZSTD_LEVEL", "12") or 12)
ITERATIONS = 390_000
MAX_WINDOW = 1 << 27


class OnxError(ValueError):
    """Wrong password, damaged file or not a .onx backup."""


def _key(password: str, salt: bytes, iterations: int) -> bytes:
    if len(password or "") < 8:
        raise OnxError("Backup password must be at least 8 characters.")
    return PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt,
                      iterations=iterations).derive(password.encode("utf-8"))


def is_onx(path: str) -> bool:
    try:
        with open(path, "rb") as fh:
            return fh.read(len(ONX_MAGIC)) == ONX_MAGIC
    except OSError:
        return False


class _EncryptingWriter:
    """File-like sink for the zstd stream: encrypts and writes each chunk."""

    def __init__(self, out, encryptor, on_bytes: Optional[Callable[[int], None]] = None):
        self.out, self.encryptor, self.on_bytes, self.written = out, encryptor, on_bytes, 0

    def write(self, data: bytes) -> int:
        if data:
            self.out.write(self.encryptor.update(data))
            self.written += len(data)
        return len(data)

    def flush(self):
        self.out.flush()


def write_onx(plain_path: str, out_path: str, password: str, *, level: int = DEFAULT_LEVEL,
              progress: Optional[Callable[[int, int], None]] = None) -> dict:
    """Compress + encrypt `plain_path` into `out_path`. Returns size details."""
    total = os.path.getsize(plain_path)
    salt, nonce = os.urandom(16), os.urandom(12)
    header = {
        "format": "onx", "version": ONX_VERSION, "app": "taskosphere",
        "compression": "zstd", "level": level, "cipher": "AES-256-GCM",
        "kdf": "PBKDF2-HMAC-SHA256", "iterations": ITERATIONS,
        "salt": base64.b64encode(salt).decode(), "nonce": base64.b64encode(nonce).decode(),
        "plain_size": total,
    }
    head = ONX_MAGIC + json.dumps(header, separators=(",", ":")).encode() + b"\n"
    encryptor = Cipher(algorithms.AES(_key(password, salt, ITERATIONS)), modes.GCM(nonce)).encryptor()
    encryptor.authenticate_additional_data(head)
    params = zstd.ZstdCompressionParameters.from_level(level, threads=-1)
    with open(plain_path, "rb") as src, open(out_path, "wb") as out:
        out.write(head)
        sink = _EncryptingWriter(out, encryptor)
        with zstd.ZstdCompressor(compression_params=params).stream_writer(
                sink, size=total, closefd=False, write_return_read=True) as comp:
            done = 0
            while True:
                chunk = src.read(CHUNK)
                if not chunk:
                    break
                comp.write(chunk)
                done += len(chunk)
                if progress:
                    progress(done, total)
        out.write(encryptor.finalize())
        out.write(encryptor.tag)
    return {"plain_bytes": total, "file_bytes": os.path.getsize(out_path), "level": level}


def read_onx(path: str, password: str, suffix: str = ".zip") -> str:
    """Decrypt + decompress a .onx file to a temporary file; returns its path."""
    fd, plain_path = tempfile.mkstemp(prefix="onx-restore-", suffix=suffix)
    os.close(fd)
    try:
        with open(path, "rb") as src:
            if src.read(len(ONX_MAGIC)) != ONX_MAGIC:
                raise OnxError("This is not a Taskosphere .onx backup.")
            header_line = src.readline()
            try:
                header = json.loads(header_line.decode())
                if header.get("format") != "onx" or int(header.get("version", 0)) > ONX_VERSION:
                    raise ValueError("unsupported version")
                salt, nonce = base64.b64decode(header["salt"]), base64.b64decode(header["nonce"])
                if header.get("compression") != "zstd" or len(salt) != 16 or len(nonce) != 12:
                    raise ValueError("unsupported parameters")
            except Exception as exc:
                raise OnxError(f"The backup header is damaged ({exc}).") from exc
            head = ONX_MAGIC + header_line
            body_start = src.tell()
            size = os.fstat(src.fileno()).st_size
            if size - body_start <= 16:
                raise OnxError("The backup file is incomplete.")
            src.seek(size - 16)
            tag = src.read(16)
            src.seek(body_start)
            decryptor = Cipher(algorithms.AES(_key(password, salt, int(header.get("iterations") or ITERATIONS))),
                               modes.GCM(nonce, tag)).decryptor()
            decryptor.authenticate_additional_data(head)
            remaining = size - 16 - body_start
            with open(plain_path, "wb") as out:
                dec = zstd.ZstdDecompressor(max_window_size=MAX_WINDOW).decompressobj()
                while remaining > 0:
                    chunk = src.read(min(CHUNK, remaining))
                    if not chunk:
                        raise OnxError("The backup file is incomplete.")
                    remaining -= len(chunk)
                    try:
                        out.write(dec.decompress(decryptor.update(chunk)))
                    except zstd.ZstdError as exc:
                        raise OnxError("Backup password is incorrect or the backup is corrupted.") from exc
                try:
                    decryptor.finalize()  # verifies the tag: wrong password / tampering fails here
                except Exception as exc:
                    raise OnxError("Backup password is incorrect or the backup is corrupted.") from exc
        return plain_path
    except BaseException:
        try:
            os.unlink(plain_path)
        except FileNotFoundError:
            pass
        raise
