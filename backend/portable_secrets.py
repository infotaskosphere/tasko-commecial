"""Make encrypted secrets survive a backup restored on another installation.

Vault passwords, client-portal passwords and mailbox app passwords are stored
Fernet-encrypted with a key that is private to each deployment
(PASSWORD_REPO_KEY / EMAIL_ENCRYPT_KEY). A backup restored on a deployment
with a different key would carry ciphertext nobody can read any more.

On backup, `export_doc` decrypts these fields with this deployment's key and
writes ``{PORTABLE_KEY: "<plaintext>"}`` in their place. The whole archive is
itself AES-256-GCM encrypted with the backup password, so the plaintext never
leaves the encrypted file. On restore, `import_doc` re-encrypts the value with
the restoring deployment's key. Ciphertext from older backups is kept as is
when this deployment can decrypt it, and reported otherwise.

This module is identical in tasko-commecial and Final-Taskosphere-3.
"""
from __future__ import annotations

from typing import Any, Callable, Dict, Optional, Tuple

PORTABLE_KEY = "__portable_secret__"
MANIFEST_FLAG = "portable_secrets"

# (collection, field) -> which key encrypts it
SECRET_FIELDS: Dict[Tuple[str, str], str] = {
    ("passwords", "password_encrypted"): "vault",
    ("client_portal_users", "password_encrypted"): "vault",
    ("email_connections", "app_password_enc"): "email",
}


def _vault() -> Tuple[Callable[[str], str], Callable[[str], Optional[str]]]:
    from backend import passwords as pw

    def dec(cipher: str) -> Optional[str]:
        plain = pw._decrypt(cipher)
        return None if plain == getattr(pw, "DECRYPT_FAILED", object()) else plain

    return pw._encrypt, dec


def _email() -> Tuple[Callable[[str], str], Callable[[str], Optional[str]]]:
    from backend import email_integration as em

    def dec(cipher: str) -> Optional[str]:
        fernet = getattr(em, "_fernet", None)
        if fernet is None:  # this deployment stores mailbox passwords unencrypted
            return cipher
        try:
            return fernet.decrypt(cipher.encode()).decode()
        except Exception:
            return None

    return em._encrypt, dec


_CODECS = {"vault": _vault, "email": _email}


def _codec(kind: str):
    return _CODECS[kind]()


def export_doc(collection: str, doc: Any) -> Any:
    """Copy of `doc` with its secret fields replaced by portable plaintext."""
    if not isinstance(doc, dict):
        return doc
    out = None
    for (col, field), kind in SECRET_FIELDS.items():
        if col != collection:
            continue
        value = doc.get(field)
        if not isinstance(value, str) or not value:
            continue
        try:
            plain = _codec(kind)[1](value)
        except Exception:
            plain = None
        if plain is None:
            continue  # unreadable here too: keep the ciphertext unchanged
        out = out if out is not None else dict(doc)
        out[field] = {PORTABLE_KEY: plain}
    return out if out is not None else doc


def import_doc(collection: str, doc: Any, stats: Optional[dict] = None) -> Any:
    """Re-encrypt portable secrets with this deployment's key (in place)."""
    if not isinstance(doc, dict):
        return doc
    for (col, field), kind in SECRET_FIELDS.items():
        if col != collection or field not in doc:
            continue
        value = doc.get(field)
        encrypt, decrypt = _codec(kind)
        if isinstance(value, dict) and PORTABLE_KEY in value:
            plain = str(value.get(PORTABLE_KEY) or "")
            doc[field] = encrypt(plain) if plain else ""
            if stats is not None:
                stats["secrets_reencrypted"] = stats.get("secrets_reencrypted", 0) + 1
        elif isinstance(value, str) and value:
            try:
                readable = decrypt(value) is not None
            except Exception:
                readable = False
            if not readable and stats is not None:
                stats["secrets_unreadable"] = stats.get("secrets_unreadable", 0) + 1
                where = stats.setdefault("secrets_unreadable_where", {})
                where[f"{collection}.{field}"] = where.get(f"{collection}.{field}", 0) + 1
    return doc
