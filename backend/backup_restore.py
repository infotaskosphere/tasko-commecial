"""Portable Taskosphere customer backup / restore.

The portable .taskosphere file is a single encrypted container. It stores a
manifest, MongoDB documents in Canonical Extended JSON (BSON type preserving),
and index definitions. Full backups cover every tenant-scoped MongoDB
collection plus tenant-linked settings. Custom backups can select modules or
individual collections.

Authentication sessions/tokens are never exported. On cross-license restore,
the target company/license and the administrator's live authentication
credentials are preserved so a restore cannot lock the target account out.
"""

from __future__ import annotations

import base64
import asyncio
import logging
import inspect
import json
import os
import secrets
import tempfile
import time
import uuid
import zipfile
from contextvars import ContextVar
from datetime import datetime, timezone
from typing import Any

from bson import Binary, ObjectId, json_util
from bson.json_util import CANONICAL_JSON_OPTIONS
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from motor.motor_asyncio import AsyncIOMotorGridFSBucket
from starlette.background import BackgroundTask

from backend.dependencies import DB_NAME, MONGO_URL, client, db, get_current_user, get_user_permissions
from backend.models import User
from backend.tenant_runtime import TENANT_COLLECTIONS
from backend import portable_secrets
from backend import onx_format
from backend.permission_governance import GOVERNED_MODULES
from backend.platform_owner import is_platform_owner

logger = logging.getLogger(__name__)

# Backup is a Permission Governance capability. Admins and the platform owner
# retain their bypass; other users must be approved for this flag before they
# can create or inspect backups. Restore remains administrator/platform-owner only.
GOVERNED_MODULES.setdefault(
    "backup_restore",
    {"flag": "can_view_backup_restore", "label": "Backup & Restore"},
)

router = APIRouter(prefix="/app-backup", tags=["Application Backup"])

FORMAT_MAGIC = b"TASKOSPHERE-BACKUP-V1\n"
FORMAT_VERSION = 1
PBKDF2_ITERATIONS = 390_000
CHUNK_SIZE = 1024 * 1024
MAX_BACKUP_UPLOAD_BYTES = 100 * 1024 * 1024
NEW_BACKUP_EXTENSION = onx_format.ONX_EXTENSION  # compressed + encrypted, Taskosphere-only
LEGACY_BACKUP_EXTENSIONS = {".onenexa", ".taskosphere"}
SUPPORTED_BACKUP_EXTENSIONS = {NEW_BACKUP_EXTENSION, *LEGACY_BACKUP_EXTENSIONS}
LEGACY_SOURCE_APPLICATION = "Final-Taskosphere-3"

BACKUP_HISTORY_COLLECTION = "backup_history"
BACKUP_GRIDFS_BUCKET = "taskosphere_backups"
RESTORE_SNAPSHOT_PREFIX = "_restore_snapshot_"

EXCLUDED_COLLECTIONS = {
    "sessions", "refresh_tokens", "access_tokens", "password_resets",
    "password_reset_tokens", "verification_tokens", "email_verification_tokens", "backup_jobs",
    "oauth_states", "oauth_tokens", "rate_limits",
    # Per-organisation Google Drive tokens/states are never exported or restored.
    "company_drive_connections", "company_drive_oauth_states",
    # Internal backup-management data must never be recursively captured by a backup.
    BACKUP_HISTORY_COLLECTION,
    f"{BACKUP_GRIDFS_BUCKET}.files",
    f"{BACKUP_GRIDFS_BUCKET}.chunks",
    # When this computer last saved the nightly backup (backend/desktop_backup.py): a note, not company data.
    "desktop_backup_status",
}

# Files kept in the database (backend/file_store.py, a GridFS bucket). They are not ordinary records, so they are
# packed and restored by their own two steps below.
STORED_FILES = "app_files.files"
STORED_CHUNKS = "app_files.chunks"

AUTH_FIELDS_TO_PRESERVE = {
    "password", "password_hash", "hashed_password", "hash", "auth_provider",
    "google_id", "google_sub", "mfa_secret", "two_factor_secret",
    "reset_token", "reset_token_expires", "verification_token",
    "token_version", "session_version", "security_stamp",
    # The restoring administrator keeps the email(s) they sign in with; a
    # backup from another installation must not change their login.
    "email", "email_normalized", "login_emails", "status",
}

USER_LINKED_FIELDS = {
    "user_id", "created_by", "updated_by", "owner_id", "assigned_to",
    "assigned_to_user_id", "employee_id", "requested_by", "approved_by",
    "decided_by", "actor_user_id", "admin_id", "manager_id", "staff_id",
}
IDENTITY_FIELDS = {"company_id", "license_id", "commercial_customer_id"}

MODULE_COLLECTION_MAP = {
    "taskosphere": {"tasks", "todos", "reminders", "notification_history", "notifications"},
    "records": {"clients", "knowledge_base", "learning_events", "documents", "passwords"},
    "proposals": {"leads", "quotations", "proposals", "client_discussions", "client_activities"},
    "finix": {
        "invoices", "payments", "purchase_invoices", "purchase_payments", "purchases",
        "bank_accounts", "bank_transactions", "chart_of_accounts", "journal_entries", "journal_lines",
    },
    "people_matrix": {"attendance", "leave_requests", "payroll_records", "payroll_people", "payroll_settings", "payroll_runs", "hr_records", "performance_records", "performance_reviews", "recruitment"},
    "compliance": {"compliance", "gst_reconciliation", "roc_records", "salary_slips", "due_dates"},
    "automation": {"workflow_definitions", "workflow_instances", "workflow_history", "approval_requests", "approval_history", "automation_rules", "business_events", "workflow_audit"},
    "analytics": {"analytics_data", "kpi_history", "recommendation_history", "learning_audit"},
    "settings": {"settings", "app_settings", "general_settings", "email_settings", "whatsapp_settings", "automation_settings", "feature_settings", "user_settings", "notification_settings", "integration_settings", "role_definitions"},
}


def _is_admin(user: User) -> bool:
    role = getattr(user, "role", "")
    # User.role is a UserRole enum in the canonical model. Use .value when
    # available so UserRole.admin is treated exactly like the literal "admin".
    role_value = getattr(role, "value", role)
    return str(role_value).lower() == "admin" or is_platform_owner(user)


def _is_super_admin_or_owner(user: User) -> bool:
    """Backup & Restore is limited to the Super Admin (licensee admin) and the Platform Owner."""
    from backend.super_admin import is_super_admin

    return bool(is_super_admin(user) or is_platform_owner(user))


def _require_backup_access(user: User) -> None:
    if _is_super_admin_or_owner(user):
        return
    raise HTTPException(status_code=403, detail="Backup & Restore is available to the Super Admin only.")


def _require_admin(user: User) -> None:
    if _is_super_admin_or_owner(user):
        return
    raise HTTPException(status_code=403, detail="Only the Super Admin can restore or delete an application backup.")


# ---------------------------------------------------------------------------
# Restore safety rules
# ---------------------------------------------------------------------------
# A backup file is encrypted with a password chosen by whoever uploads it, so
# its contents are fully attacker-controlled. Restore therefore only writes
# the uploading company's own business collections, never platform/control
# plane data, and never lets a restored record overwrite another company's
# record or carry Platform Owner identity.

# Tenant collections that are still never restored from a file: credentials,
# device registrations (a restored serial could capture another company's
# attendance device) and per-session/ephemeral data.
RESTORE_DENYLIST = {
    "backup_jobs", "client_portal_reset_tokens", "copilot_sessions",
    "customer_usage", "identix_devices", "company_drive_connections",
    "company_drive_oauth_states", "session_manager", "desktop_devices",
    "desktop_pairings", "app_settings",
}

# Company-registry fields that are server-controlled; restore keeps the live value.
PROTECTED_COMPANY_FIELDS = {
    "license_id", "commercial_customer_id", "tenant_database_name", "database_name",
    "source", "status", "is_platform_owner", "platform_owner_uid", "identity_org_uid",
    "licensee_uid", "license_key", "licensed_modules", "selected_features", "max_users",
}

# User fields that grant identity or licence scope; they are re-derived at
# login/request time and are never taken from a backup file.
USER_FIELDS_NEVER_RESTORED = {
    "is_platform_owner", "isPlatformOwner", "platform_owner_uid", "identity_org_uid",
    "user_uid", "licensee_uid", "identity_type", "licensed_modules", "selected_features",
    "license_key",
}

ALLOWED_RESTORED_ROLES = {"admin", "manager", "staff"}


def _restorable_collection(name: str) -> bool:
    from backend import tenant_runtime as _tenant_runtime

    if not name or name in EXCLUDED_COLLECTIONS or name in RESTORE_DENYLIST:
        return False
    if name.startswith(RESTORE_SNAPSHOT_PREFIX) or name.startswith("system."):
        return False
    return name in {"users", "companies"} or name in _tenant_runtime.TENANT_COLLECTIONS


def _split_restorable(collections: list[tuple[str, str]]) -> tuple[list[tuple[str, str]], list[str]]:
    allowed, skipped = [], []
    for name, entry in collections:
        (allowed if _restorable_collection(name) else skipped).append((name, entry))
    return allowed, sorted({name for name, _ in skipped})


def _sanitize_restored_user(doc: dict, *, restorer_is_owner: bool, target_identities: dict[str, set[str]]) -> dict:
    """Strip identity/licence fields from a restored user and refuse owner identities."""
    from backend.tenant_runtime import _owner_identity_values

    if not restorer_is_owner:
        probe = {key: value for key, value in doc.items() if key != "company_id"}
        blocked = _owner_identity_values(probe)
        if blocked:
            raise HTTPException(
                status_code=400,
                detail="This backup contains a reserved Platform Owner account and cannot be restored.",
            )
    for key in USER_FIELDS_NEVER_RESTORED:
        doc.pop(key, None)
    role_value = str(doc.get("role") or "staff").strip().lower()
    doc["role"] = role_value if role_value in ALLOWED_RESTORED_ROLES else "staff"
    target_license = next(iter(target_identities.get("license_id") or []), "")
    target_customer = next(iter(target_identities.get("commercial_customer_id") or []), "")
    if target_license:
        doc["license_id"] = target_license
    else:
        doc.pop("license_id", None)
    if target_customer:
        doc["commercial_customer_id"] = target_customer
    else:
        doc.pop("commercial_customer_id", None)
    return doc


def _record_key_query(doc: dict) -> dict | None:
    """Unscoped lookup for the record a restored document would replace."""
    if doc.get("_id") is not None:
        return {"_id": doc["_id"]}
    if doc.get("id") not in (None, ""):
        return {"id": doc["id"]}
    return None


async def _belongs_to_other_company(collection, doc: dict, target_company_ids) -> bool:
    allowed = {target_company_ids} if isinstance(target_company_ids, str) else set(target_company_ids)
    query = _record_key_query(doc)
    if not query:
        return False
    existing = await collection.find_one(query, {"company_id": 1})
    return bool(existing) and _s(existing.get("company_id")) not in allowed


# Companies a restore created (so a failed restore can remove them again).
_RESTORE_CREATED_COMPANIES: ContextVar[list | None] = ContextVar("restore_created_companies", default=None)


def _central_db():
    """Control-plane database for identity and company master records."""
    return client[DB_NAME]


def _raw_db():
    """Return the authenticated tenant database for business backup/restore.

    The platform owner remains in the central workspace. Tenant database names
    are populated only from the authenticated, server-validated registry context.
    """
    from backend.tenant_runtime import authenticated_tenant_database_name, in_platform_owner_context

    tenant_name = authenticated_tenant_database_name()
    if tenant_name and not in_platform_owner_context():
        return client[tenant_name]
    raw = getattr(db, "_database", None)
    return raw if raw is not None else client[DB_NAME]


def _own_database() -> bool:
    """True when this request's business records live in a database that belongs to this licensee alone, so a record
    there without a company on it is still theirs (older attendance records, for one)."""
    from backend.tenant_runtime import authenticated_tenant_database_name, in_platform_owner_context

    name = str(authenticated_tenant_database_name() or "")
    return name.startswith(("tnt_", "taskosphere_tenant_")) and name != DB_NAME and not in_platform_owner_context()


def _collection(raw, name: str):
    """Resolve identity collections centrally and tenant business collections locally."""
    if name in {"users", "companies"}:
        return _central_db()[name]
    return raw[name]


def _backup_gridfs(raw):
    return AsyncIOMotorGridFSBucket(raw, bucket_name=BACKUP_GRIDFS_BUCKET, chunk_size_bytes=CHUNK_SIZE)

# Older backups are removed automatically so History never fills the database
# (the hosted cluster has a small storage quota). BACKUP_HISTORY_KEEP=0 keeps all.
BACKUP_HISTORY_KEEP = int(os.getenv("BACKUP_HISTORY_KEEP", "5") or 5)


async def _prune_backup_history(raw, query: dict) -> int:
    if BACKUP_HISTORY_KEEP <= 0:
        return 0
    rows = await raw[BACKUP_HISTORY_COLLECTION].find(
        query, {"_id": 1, "artifact_file_id": 1}
    ).sort("created_at", -1).to_list(1000)
    removed = 0
    for row in rows[BACKUP_HISTORY_KEEP:]:
        artifact_id = row.get("artifact_file_id")
        if artifact_id is not None and not isinstance(artifact_id, ObjectId):
            artifact_id = ObjectId(artifact_id) if ObjectId.is_valid(str(artifact_id)) else None
        if artifact_id is not None:
            try:
                await _backup_gridfs(raw).delete(artifact_id)
            except Exception:
                logger.warning("Old backup artifact %s could not be removed", artifact_id, exc_info=True)
        await raw[BACKUP_HISTORY_COLLECTION].delete_one({"_id": row["_id"]})
        removed += 1
    return removed



async def _ensure_backup_history_indexes(raw):
    await raw[BACKUP_HISTORY_COLLECTION].create_index([("company_id", 1), ("created_at", -1)])
    await raw[BACKUP_HISTORY_COLLECTION].create_index([("artifact_file_id", 1)], sparse=True)


def _history_document(doc: dict) -> dict:
    size = int(doc.get("file_size_bytes") or 0)
    return {
        "id": str(doc.get("_id")),
        "filename": doc.get("filename"),
        "created_at": doc.get("created_at"),
        "created_by": doc.get("created_by_name") or doc.get("created_by") or "Administrator",
        "mode": doc.get("mode") or "full",
        "company_name": doc.get("company_name"),
        "collection_count": int(doc.get("collection_count") or 0),
        "document_count": int(doc.get("document_count") or 0),
        "file_size_bytes": size,
        "file_size": f"{size:,} bytes",
        "collections": doc.get("collections") or [],
        "deletable": bool(doc.get("artifact_file_id")),
    }


async def _persist_backup_artifact(output: str, filename: str, manifest: dict, current_user: User, progress_id: str | None = None):
    raw = _raw_db()
    await _ensure_backup_history_indexes(raw)
    bucket = _backup_gridfs(raw)
    history_id = ObjectId()
    artifact_id = None
    grid_in = None
    started_at = time.monotonic()
    total_bytes = os.path.getsize(output)
    uploaded_bytes = 0
    document_count = sum(int(meta.get("documents") or 0) for meta in (manifest.get("collections") or {}).values())
    total_documents = document_count

    try:
        grid_in = bucket.open_upload_stream(
            filename,
            chunk_size_bytes=CHUNK_SIZE,
            metadata={
                "contentType": "application/octet-stream",
                "backupHistoryId": str(history_id),
                "companyId": _s(manifest.get("source_company_id")),
                "format": "taskosphere-backup",
                "version": FORMAT_VERSION,
            },
        )
        artifact_id = grid_in._id
        _set_backup_progress(
            progress_id,
            phase="storing",
            percent=90.0,
            processed_documents=document_count,
            total_documents=total_documents,
            eta_seconds=None,
            elapsed_seconds=round(time.monotonic() - started_at, 1),
            current_collection=None,
            processed_bytes=0,
            total_bytes=total_bytes,
        )

        with open(output, "rb") as source:
            while True:
                chunk = await asyncio.to_thread(source.read, CHUNK_SIZE)
                if not chunk:
                    break
                await grid_in.write(chunk)
                uploaded_bytes += len(chunk)
                elapsed = max(0.001, time.monotonic() - started_at)
                ratio = uploaded_bytes / total_bytes if total_bytes else 1.0
                percent = 90.0 + (ratio * 10.0)
                speed = uploaded_bytes / elapsed if uploaded_bytes else 0.0
                remaining = max(0, total_bytes - uploaded_bytes)
                eta = remaining / speed if speed > 0 else None
                _set_backup_progress(
                    progress_id,
                    phase="storing",
                    percent=round(min(100.0, percent), 2),
                    processed_documents=document_count,
                    total_documents=total_documents,
                    eta_seconds=round(eta, 1) if eta is not None else None,
                    elapsed_seconds=round(elapsed, 1),
                    current_collection=None,
                    processed_bytes=uploaded_bytes,
                    total_bytes=total_bytes,
                )

        await grid_in.close()
        grid_in = None

        collection_names = sorted((manifest.get("collections") or {}).keys())
        created_at = datetime.now(timezone.utc)
        history = {
            "_id": history_id,
            "company_id": _s(manifest.get("source_company_id")),
            "company_name": manifest.get("company_name"),
            "created_at": created_at,
            "created_by": _s(getattr(current_user, "id", None)),
            "created_by_name": getattr(current_user, "full_name", None) or getattr(current_user, "name", None) or getattr(current_user, "email", None) or "Administrator",
            "filename": filename,
            "mode": "full" if manifest.get("selection") == "full" else "custom",
            "selection": manifest.get("selection") or "full",
            "collections": collection_names,
            "collection_count": len(collection_names),
            "document_count": document_count,
            "file_size_bytes": total_bytes,
            "artifact_file_id": artifact_id,
            "artifact_bucket": BACKUP_GRIDFS_BUCKET,
            "format_version": FORMAT_VERSION,
        }
        await raw[BACKUP_HISTORY_COLLECTION].insert_one(history)
        try:
            await _prune_backup_history(raw, {"company_id": history["company_id"]})
        except Exception:
            logger.warning("Backup history pruning failed", exc_info=True)
        _set_backup_progress(
            progress_id,
            phase="ready",
            percent=100.0,
            processed_documents=document_count,
            total_documents=total_documents,
            eta_seconds=0.0,
            elapsed_seconds=round(time.monotonic() - started_at, 1),
            current_collection=None,
            file_size=total_bytes,
            history_id=str(history_id),
        )
        return history_id
    except Exception:
        if grid_in is not None:
            try:
                await grid_in.abort()
            except Exception:
                pass
        if artifact_id is not None:
            try:
                await bucket.delete(artifact_id)
            except Exception:
                pass
        raise



def _key(password: str, salt: bytes) -> bytes:
    if len(password or "") < 8:
        raise HTTPException(status_code=400, detail="Backup password must be at least 8 characters.")
    return PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=PBKDF2_ITERATIONS).derive(password.encode("utf-8"))


def _header(salt: bytes, nonce: bytes) -> bytes:
    metadata = {"format": "taskosphere-backup", "version": FORMAT_VERSION, "cipher": "AES-256-GCM", "kdf": "PBKDF2-HMAC-SHA256", "iterations": PBKDF2_ITERATIONS, "salt": base64.b64encode(salt).decode(), "nonce": base64.b64encode(nonce).decode()}
    return FORMAT_MAGIC + json.dumps(metadata, separators=(",", ":")).encode() + b"\n"


def _read_header(handle):
    if handle.readline() != FORMAT_MAGIC:
        raise HTTPException(status_code=400, detail="Invalid Taskosphere backup file.")
    try:
        metadata = json.loads(handle.readline().decode())
        if metadata.get("format") != "taskosphere-backup" or metadata.get("version") != FORMAT_VERSION:
            raise ValueError("unsupported backup version")
        salt = base64.b64decode(metadata["salt"])
        nonce = base64.b64decode(metadata["nonce"])
        if len(salt) != 16 or len(nonce) != 12:
            raise ValueError("invalid encryption parameters")
        return salt, nonce
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid backup header: {exc}") from exc


def _decrypt(source_path: str, password: str) -> str:
    if onx_format.is_onx(source_path):
        try:
            return onx_format.read_onx(source_path, password)
        except onx_format.OnxError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _decrypt_legacy(source_path, password)


def _write_onx_with_progress(
    zip_path: str,
    output_path: str,
    password: str,
    progress_id: str | None = None,
    progress_start: float = 90.0,
    progress_end: float = 100.0,
    started_at: float | None = None,
) -> None:
    """Compress (zstd) + encrypt the finished backup into a .onx file."""
    last = [0.0]

    def report(done: int, total: int) -> None:
        now = time.monotonic()
        if now - last[0] < 0.5 and done < total:
            return
        last[0] = now
        _set_backup_progress(
            progress_id,
            phase="encrypting",
            percent=round(progress_start + (progress_end - progress_start) * done / max(1, total) * 0.99, 2),
            processed_bytes=done,
            total_bytes=total,
            current_collection="Compressing and encrypting…",
            elapsed_seconds=round(now - (started_at or now), 1),
        )

    try:
        onx_format.write_onx(zip_path, output_path, password, progress=report)
    except onx_format.OnxError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _decrypt_legacy(source_path: str, password: str) -> str:
    # Stream GCM decryption to disk. Holding the complete encrypted payload and
    # complete plaintext ZIP in RAM at once can restart a small hosted instance
    # during restores of otherwise reasonable backup files.
    fd, path = tempfile.mkstemp(prefix="taskosphere-restore-", suffix=".zip")
    os.close(fd)
    try:
        with open(source_path, "rb") as source:
            salt, nonce = _read_header(source)
            header_end = source.tell()
            source.seek(0, os.SEEK_END)
            file_size = source.tell()
            if file_size - header_end <= 16:
                raise HTTPException(status_code=400, detail="Backup payload is incomplete.")
            tag_position = file_size - 16
            source.seek(tag_position)
            tag = source.read(16)
            source.seek(header_end)

            decryptor = Cipher(
                algorithms.AES(_key(password, salt)),
                modes.GCM(nonce, tag),
            ).decryptor()

            remaining = tag_position - header_end
            with open(path, "wb") as out:
                while remaining > 0:
                    chunk = source.read(min(CHUNK_SIZE, remaining))
                    if not chunk:
                        raise HTTPException(status_code=400, detail="Backup payload is incomplete.")
                    remaining -= len(chunk)
                    out.write(decryptor.update(chunk))
                try:
                    out.write(decryptor.finalize())
                except Exception as exc:
                    raise HTTPException(
                        status_code=400,
                        detail="Backup password is incorrect or the backup is corrupted.",
                    ) from exc
        return path
    except HTTPException:
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass
        raise
    except Exception as exc:
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass
        raise HTTPException(
            status_code=400,
            detail="Backup password is incorrect or the backup is corrupted.",
        ) from exc


def _dump(value: Any) -> str:
    return json_util.dumps(value, json_options=CANONICAL_JSON_OPTIONS)

def _dump_batch(values: list[Any]) -> bytes:
    return (chr(10).join(_dump(value) for value in values) + chr(10)).encode("utf-8")


def _load(value: str) -> Any:
    return json_util.loads(value, json_options=CANONICAL_JSON_OPTIONS)


def _s(value: Any) -> str:
    return str(value).strip() if value is not None else ""


def _company_query(company_id: str) -> dict:
    values: list[Any] = [company_id]
    if ObjectId.is_valid(company_id):
        values.append(ObjectId(company_id))
    return {"$or": [{"company_id": value} for value in values]}


async def _tenant_company_ids(user: User, company_id: str) -> list[str]:
    """The login company first, then every other legal company of this licensee
    exactly as Master Data lists them. A backup that only took the login company
    silently dropped the other companies and all of their invoices/clients."""
    ids = [company_id] if company_id else []
    if is_platform_owner(user):
        return ids
    try:
        from backend.quotations import _tenant_visible_companies

        rows = await _tenant_visible_companies(user, {"_id": 0, "id": 1, "is_platform_owner_workspace": 1})
    except HTTPException:
        raise
    except Exception:
        logger.warning("Could not list the licensee's other companies for backup", exc_info=True)
        rows = []
    for row in rows or []:
        cid = _s(row.get("id"))
        if cid and cid not in ids and row.get("is_platform_owner_workspace") is not True:
            ids.append(cid)
    return ids


async def _tenant_context(user: User):
    is_owner = is_platform_owner(user)
    company_id = _s(getattr(user, "company_id", None))

    # Platform Owner is intentionally outside the commercial customer-tenant
    # model. Give the owner a deterministic control-plane scope even when the
    # authentication record has no company_id, so owner backup/restore can work
    # without ever falling into a licensee tenant.
    if is_owner and not company_id:
        company_id = _s(
            os.getenv("PLATFORM_OWNER_BACKUP_SCOPE_ID")
            or "platform-owner-48fe785fdd75127f"
        )

    if not company_id:
        raise HTTPException(
            status_code=403,
            detail="Your account is not attached to a customer company.",
        )

    raw = _raw_db()
    company = await _central_db().companies.find_one({"id": company_id})
    if not company and ObjectId.is_valid(company_id):
        company = await _central_db().companies.find_one({"_id": ObjectId(company_id)})

    if is_owner:
        # Include the owner identity even when the control-plane company record
        # has not been created, while avoiding all commercial customer users.
        owner_user_id = _s(getattr(user, "id", None))
        owner_user_query = {
            "$or": [
                _company_query(company_id),
                {"id": owner_user_id},
                {"_id": ObjectId(owner_user_id)}
                if ObjectId.is_valid(owner_user_id)
                else {"id": "__never__"},
            ]
        }
        users = await _central_db().users.find(
            owner_user_query,
            {"_id": 1, "id": 1},
        ).to_list(100000)
    else:
        users = await _central_db().users.find(
            _company_query(company_id),
            {"_id": 1, "id": 1},
        ).to_list(100000)

    user_ids = {_s(u.get("id")) for u in users if u.get("id")}
    user_ids.update(_s(u.get("_id")) for u in users if u.get("_id") is not None)
    identities = {field: {_s(getattr(user, field, None))} for field in IDENTITY_FIELDS}
    for field in IDENTITY_FIELDS:
        if company and company.get(field) is not None:
            identities[field].add(_s(company[field]))
        identities[field].discard("")
    return company_id, company, user_ids, identities


def _linked(doc: dict, user_ids: set[str], identities: dict[str, set[str]]) -> bool:
    for field in IDENTITY_FIELDS:
        if _s(doc.get(field)) in identities.get(field, set()):
            return True
    for field in USER_LINKED_FIELDS:
        value = doc.get(field)
        if _s(value) in user_ids:
            return True
        if isinstance(value, list) and any(_s(item) in user_ids for item in value):
            return True
    return False


async def _collection_docs(raw, name: str, company_id: str, user_ids: set[str], identities: dict[str, set[str]], company: dict | None):
    if name in EXCLUDED_COLLECTIONS:
        return []
    if name == "companies":
        docs = await _collection(raw, name).find({"id": company_id}).to_list(10)
        if not docs and company and company.get("_id") is not None:
            docs = await _collection(raw, name).find({"_id": company["_id"]}).to_list(10)
        return docs
    if name == "users" or name in TENANT_COLLECTIONS:
        return await _collection(raw, name).find(_company_query(company_id)).to_list(100000)
    docs = await _collection(raw, name).find({"$or": [{"company_id": {"$exists": True}}, {"user_id": {"$exists": True}}]}).to_list(100000)
    return [doc for doc in docs if _linked(doc, user_ids, identities)]


async def _resolve_collections(user: User, requested: list[str] | None):
    company_id, company, user_ids, identities = await _tenant_context(user)
    raw = _raw_db()
    available = sorted(
        name for name in (set(await raw.list_collection_names()) | {"users", "companies"}) - EXCLUDED_COLLECTIONS
        if not name.startswith(RESTORE_SNAPSHOT_PREFIX)
    )
    if not requested:
        selected = available
    else:
        requested_set = {name for name in requested if name in available}
        if not requested_set:
            raise HTTPException(status_code=400, detail="No valid backup collections were selected.")
        selected = sorted(requested_set)
    return company_id, company, user_ids, identities, selected


# ---------------------------------------------------------------------------
# Resumable, proxy-safe artifact streaming
# ---------------------------------------------------------------------------
# Motor's ``open_download_stream`` is a coroutine and MUST be awaited. It was
# previously used un-awaited, so the response generator raised AttributeError
# *after* the 200 headers had been sent. The proxy then returned 502 (no CORS
# header), which the browser reported as "Network Error". Downloads are also
# served with Range support so an interrupted transfer can resume instead of
# restarting, and are marked ``Content-Encoding: identity`` so GZipMiddleware
# does not try to compress an already-encrypted (incompressible) payload.
def _parse_range_header(header: str | None, size: int):
    if not header or size <= 0 or not header.lower().startswith("bytes="):
        return None
    spec = header[6:].split(",")[0].strip()
    start_text, _, end_text = spec.partition("-")
    try:
        if start_text == "":
            suffix = int(end_text)
            if suffix <= 0:
                return None
            start, end = max(0, size - suffix), size - 1
        else:
            start = int(start_text)
            end = int(end_text) if end_text else size - 1
    except ValueError:
        return None
    if start >= size or start > end:
        raise HTTPException(
            status_code=416,
            detail="Requested range is not satisfiable.",
            headers={"Content-Range": f"bytes */{size}"},
        )
    return start, min(end, size - 1)


async def _stream_backup_artifact(request: Request, raw, doc: dict, backup_id: str):
    artifact_id = doc.get("artifact_file_id")
    if not isinstance(artifact_id, ObjectId):
        artifact_id = ObjectId(artifact_id) if ObjectId.is_valid(str(artifact_id)) else None
    if artifact_id is None:
        raise HTTPException(status_code=410, detail="The backup artifact is no longer available.")

    bucket = _backup_gridfs(raw)
    try:
        grid_out = bucket.open_download_stream(artifact_id)
        if inspect.isawaitable(grid_out):
            grid_out = await grid_out
    except Exception as exc:
        logger.error("Backup artifact missing: %s", exc, exc_info=True)
        raise HTTPException(status_code=410, detail="The backup artifact is no longer available.") from exc

    size = int(getattr(grid_out, "length", None) or doc.get("file_size_bytes") or 0)
    byte_range = _parse_range_header(request.headers.get("range"), size)
    start, end = byte_range if byte_range else (0, max(0, size - 1))
    length = (end - start + 1) if size else None

    async def stream_backup():
        skip = start
        remaining = length
        try:
            while remaining is None or remaining > 0:
                chunk = await grid_out.read(CHUNK_SIZE)
                if not chunk:
                    break
                if skip:
                    if len(chunk) <= skip:
                        skip -= len(chunk)
                        continue
                    chunk = chunk[skip:]
                    skip = 0
                if remaining is not None:
                    chunk = chunk[:remaining]
                    remaining -= len(chunk)
                yield chunk
        except Exception:
            logger.error("Backup artifact stream failed for %s", backup_id, exc_info=True)
            raise
        finally:
            try:
                await grid_out.close()
            except Exception:
                pass

    filename = (doc.get("filename") or f"onenexa-backup-{backup_id}{NEW_BACKUP_EXTENSION}").replace('"', "")
    headers = {
        "Content-Disposition": f'attachment; filename="{filename}"',
        "Accept-Ranges": "bytes",
        "Content-Encoding": "identity",
        "Cache-Control": "no-store",
        "X-Backup-Size": str(size),
    }
    status = 200
    if length is not None:
        headers["Content-Length"] = str(length)
    if byte_range:
        status = 206
        headers["Content-Range"] = f"bytes {start}-{end}/{size}"
    return StreamingResponse(
        stream_backup(),
        status_code=status,
        media_type="application/octet-stream",
        headers=headers,
    )


@router.get("/info")
async def backup_info(current_user: User = Depends(get_current_user)):
    _require_backup_access(current_user)
    company_id, company, user_ids, identities = await _tenant_context(current_user)
    raw = _raw_db()
    available = sorted(
        name for name in (set(await raw.list_collection_names()) | {"users", "companies"}) - EXCLUDED_COLLECTIONS
        if not name.startswith(RESTORE_SNAPSHOT_PREFIX)
    )
    modules = {module: sorted(set(collections) & set(available)) for module, collections in MODULE_COLLECTION_MAP.items()}
    return {"format": "Taskosphere Portable Backup v1", "company_id": company_id, "company_name": (company or {}).get("name"), "user_count": len(user_ids), "collections": available, "modules": modules, "encrypted": True, "requires_password": True, "mongo_database": DB_NAME, "mongo_connection_configured": bool(MONGO_URL), "excluded_security_collections": sorted(EXCLUDED_COLLECTIONS), "notes": ["Full backup includes tenant MongoDB data, tenant-linked settings and index definitions.", "Live sessions, reset tokens and OAuth state are never exported.", "Cross-license restore remaps company/license/customer identifiers to the target tenant."]}


@router.post("/create")
async def create_backup(request: Request, current_user: User = Depends(get_current_user)):
    _require_backup_access(current_user)

    content_type = (request.headers.get("content-type") or "").lower()
    password = ""
    collections = ""
    try:
        if "multipart/form-data" in content_type:
            form = await request.form()
            password = str(form.get("password") or "")
            collections = str(form.get("collections") or "")
        elif "application/json" in content_type:
            payload = await request.json()
            if isinstance(payload, dict):
                password = str(payload.get("password") or "")
                collections = str(payload.get("collections") or "")
        else:
            try:
                payload = await request.json()
                if isinstance(payload, dict):
                    password = str(payload.get("password") or "")
                    collections = str(payload.get("collections") or "")
            except Exception:
                pass
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid backup request: {exc}") from exc

    if len(password) < 8:
        raise HTTPException(status_code=400, detail="Backup password must be at least 8 characters.")

    requested = [item.strip() for item in collections.split(",") if item.strip()] or None
    progress_id = (request.headers.get("x-backup-progress-id") or "").strip()[:120]
    if not progress_id:
        progress_id = secrets.token_urlsafe(24)

    _set_backup_progress(
        progress_id,
        owner_user_id=_s(current_user.id),
        company_id=_s(getattr(current_user, "company_id", None)),
        phase="preparing",
        percent=2.0,
        processed_documents=0,
        total_documents=0,
        eta_seconds=None,
        elapsed_seconds=0.0,
        current_collection="Initializing application backup…",
        download_ready=False,
    )
    task = asyncio.create_task(_run_backup_job(progress_id, current_user, password, requested))
    _BACKUP_TASKS[progress_id] = task
    return {
        "success": True,
        "progress_id": progress_id,
        "status": "running",
        "phase": "preparing",
        "message": "Backup job started.",
    }


async def _run_backup_job(progress_id: str, current_user: User, password: str, requested: list[str] | None):
    try:
        _set_backup_progress(
            progress_id,
            owner_user_id=_s(current_user.id),
            phase="preparing",
            percent=5.0,
            current_collection="Scanning collections…",
        )
        output, manifest = await _build_archive(current_user, password, requested, progress_id)
        filename = f"onenexa-backup-{datetime.now().strftime('%Y%m%d-%H%M%S')}{NEW_BACKUP_EXTENSION}"
        _BACKUP_OUTPUTS[progress_id] = {
            "path": output,
            "filename": filename,
            "owner_user_id": _s(current_user.id),
            "created_at": time.time(),
        }
        _set_backup_progress(
            progress_id,
            owner_user_id=_s(current_user.id),
            phase="ready",
            percent=100.0,
            eta_seconds=0.0,
            current_collection=None,
            file_size=os.path.getsize(output),
            download_ready=True,
            filename=filename,
        )
        try:
            history_id = await _persist_backup_artifact(output, filename, manifest, current_user, progress_id)
            _BACKUP_OUTPUTS[progress_id]["history_id"] = str(history_id)
            _set_backup_progress(progress_id, history_id=str(history_id), history_persisted=True, history_warning=None)
        except Exception as history_exc:
            logger.error("Backup completed but History persistence failed for %s: %s", progress_id, history_exc, exc_info=True)
            _set_backup_progress(
                progress_id,
                history_persisted=False,
                history_warning="Backup completed successfully, but History storage failed. Download the backup now; it remains available from this completed job.",
            )
        asyncio.create_task(_expire_backup_output(progress_id))
    except Exception as exc:
        previous = _BACKUP_PROGRESS.get(progress_id, {})
        _set_backup_progress(
            progress_id,
            owner_user_id=_s(current_user.id),
            phase="error",
            percent=float(previous.get("percent") or 0.0),
            processed_documents=previous.get("processed_documents", 0),
            total_documents=previous.get("total_documents", 0),
            eta_seconds=None,
            current_collection=previous.get("current_collection"),
            error=str(exc) if isinstance(exc, HTTPException) else f"Backup creation failed on the server: {exc}",
            download_ready=False,
        )
        logger.error("Background backup creation failed for %s: %s", progress_id, exc, exc_info=True)
    finally:
        _BACKUP_TASKS.pop(progress_id, None)


@router.get("/create/download/{progress_id}")
async def download_created_backup(progress_id: str, request: Request, current_user: User = Depends(get_current_user)):
    _require_backup_access(current_user)
    if not progress_id or len(progress_id) > 120:
        raise HTTPException(status_code=400, detail="Invalid backup progress id.")
    state = await _resolve_backup_progress(progress_id)
    if _s(state.get("owner_user_id")) != _s(current_user.id):
        raise HTTPException(status_code=404, detail="Backup progress session not found.")
    if state.get("phase") != "ready":
        raise HTTPException(status_code=409, detail="Backup is still being created.")
    history_id = _s(state.get("history_id"))
    if ObjectId.is_valid(history_id):
        raw = _raw_db()
        doc = await raw[BACKUP_HISTORY_COLLECTION].find_one({"_id": ObjectId(history_id)})
        if doc:
            return await _stream_backup_artifact(request, raw, doc, history_id)

    item = _BACKUP_OUTPUTS.get(progress_id)
    if item and item.get("owner_user_id") == _s(current_user.id) and os.path.exists(item.get("path", "")):
        return FileResponse(item["path"], media_type="application/octet-stream", filename=item.get("filename") or "onenexa-backup.onx")
    raise HTTPException(status_code=409, detail="Backup is complete but no downloadable artifact is currently available.")


@router.get("/history")
async def list_backup_history(current_user: User = Depends(get_current_user)):
    _require_backup_access(current_user)
    company_id, _, _, _ = await _tenant_context(current_user)
    raw = _raw_db()
    await _ensure_backup_history_indexes(raw)
    cursor = raw[BACKUP_HISTORY_COLLECTION].find({"company_id": company_id}).sort("created_at", -1)
    records = []
    async for doc in cursor:
        records.append(_history_document(doc))
    return {"history": records, "count": len(records)}


@router.get("/history/{backup_id}/download")
async def download_backup_history(backup_id: str, request: Request, current_user: User = Depends(get_current_user)):
    _require_backup_access(current_user)
    if not ObjectId.is_valid(backup_id):
        raise HTTPException(status_code=400, detail="Invalid backup history id.")
    company_id, _, _, _ = await _tenant_context(current_user)
    raw = _raw_db()
    doc = await raw[BACKUP_HISTORY_COLLECTION].find_one({"_id": ObjectId(backup_id), "company_id": company_id})
    if not doc:
        raise HTTPException(status_code=404, detail="Backup history record not found.")
    return await _stream_backup_artifact(request, raw, doc, backup_id)


@router.delete("/history/{backup_id}")
async def delete_backup_history(backup_id: str, current_user: User = Depends(get_current_user)):
    _require_admin(current_user)
    if not ObjectId.is_valid(backup_id):
        raise HTTPException(status_code=400, detail="Invalid backup history id.")
    company_id, _, _, _ = await _tenant_context(current_user)
    raw = _raw_db()
    history_collection = raw[BACKUP_HISTORY_COLLECTION]
    doc = await history_collection.find_one({"_id": ObjectId(backup_id), "company_id": company_id})
    if not doc:
        raise HTTPException(status_code=404, detail="Backup history record not found.")

    deleted_meta = await history_collection.delete_one({"_id": ObjectId(backup_id), "company_id": company_id})
    if deleted_meta.deleted_count != 1:
        raise HTTPException(status_code=409, detail="Backup history record changed before deletion. Please refresh and retry.")

    artifact_id = doc.get("artifact_file_id")
    if not isinstance(artifact_id, ObjectId):
        artifact_id = ObjectId(artifact_id) if ObjectId.is_valid(str(artifact_id)) else None
    if artifact_id is not None:
        try:
            await _backup_gridfs(raw).delete(artifact_id)
        except Exception as exc:
            try:
                await history_collection.insert_one(doc)
            except Exception:
                logger.critical("Backup history rollback failed after artifact deletion failure: %s", exc, exc_info=True)
            raise HTTPException(status_code=500, detail="Backup data could not be deleted completely. The history record was restored; please retry.") from exc

    return {"success": True, "deleted_backup_id": backup_id, "message": "Backup history record and stored backup data deleted."}


async def _read_archive(zip_path: str):
    try:
        with zipfile.ZipFile(zip_path, "r") as archive:
            names = set(archive.namelist())
            if "manifest.json" not in names:
                raise ValueError("manifest.json is missing")
            manifest = json.loads(archive.read("manifest.json").decode())
            if manifest.get("format") != "taskosphere-backup" or manifest.get("version") != FORMAT_VERSION:
                raise ValueError("unsupported backup format")
            collections = []
            for name, meta in (manifest.get("collections") or {}).items():
                entry = f"collections/{meta['safe_name']}.jsonl"
                if entry not in names:
                    raise ValueError(f"Collection payload missing: {name}")
                collections.append((name, entry))
            return manifest, collections
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Backup archive is invalid: {exc}") from exc




async def _legacy_source_context(zip_path: str, collections: list[tuple[str, str]], source_owner_id: str = ""):
    source_company = {}
    source_company_id = ""
    company_entry = next((entry for name, entry in collections if name == "companies"), None)
    users_entry = next((entry for name, entry in collections if name == "users"), None)
    # Final-Taskosphere-3 keeps several billing companies in one application.
    # The one the source administrator belongs to becomes the licensee's own
    # company; the others are restored as its additional companies.
    owner_company = ""
    if source_owner_id and users_entry:
        with zipfile.ZipFile(zip_path, "r") as archive:
            with archive.open(users_entry, "r") as member:
                for raw_line in member:
                    if raw_line.strip():
                        user_doc = _load(raw_line.decode("utf-8"))
                        if _s(user_doc.get("id")) == source_owner_id:
                            owner_company = _s(user_doc.get("company_id"))
                            break
    if company_entry and owner_company:
        with zipfile.ZipFile(zip_path, "r") as archive:
            with archive.open(company_entry, "r") as member:
                for raw_line in member:
                    if raw_line.strip():
                        doc = _load(raw_line.decode("utf-8"))
                        if _s(doc.get("id")) == owner_company:
                            return owner_company, doc
    if company_entry:
        with zipfile.ZipFile(zip_path, "r") as archive:
            with archive.open(company_entry, "r") as member:
                for raw_line in member:
                    if not raw_line.strip():
                        continue
                    source_company = _load(raw_line.decode("utf-8"))
                    source_company_id = _s(
                        source_company.get("id")
                        or source_company.get("company_id")
                        or source_company.get("_id")
                    )
                    break

    if not source_company_id:
        users_entry = next((entry for name, entry in collections if name == "users"), None)
        if users_entry:
            with zipfile.ZipFile(zip_path, "r") as archive:
                with archive.open(users_entry, "r") as member:
                    for raw_line in member:
                        if not raw_line.strip():
                            continue
                        user_doc = _load(raw_line.decode("utf-8"))
                        source_company_id = _s(user_doc.get("company_id"))
                        if source_company_id:
                            break

    return source_company_id, source_company


async def _legacy_user_replacements(
    zip_path: str,
    collections: list[tuple[str, str]],
    current_user: User,
    raw,
    target_company_id: str,
    source_owner_id: str,
):
    entry = next((entry for name, entry in collections if name == "users"), None)
    replacements = {}
    if not entry:
        if source_owner_id:
            replacements[source_owner_id] = _s(current_user.id)
        return replacements

    with zipfile.ZipFile(zip_path, "r") as archive:
        with archive.open(entry, "r") as member:
            for raw_line in member:
                if not raw_line.strip():
                    continue

                doc = _load(raw_line.decode("utf-8"))
                old_id = _s(doc.get("id"))
                if not old_id:
                    continue

                old_object_id = _s(doc.get("_id"))
                if old_id == source_owner_id:
                    new_id = _s(current_user.id)
                else:
                    email = _s(doc.get("email")).lower()
                    existing = None
                    if email:
                        existing = await _central_db().users.find_one(
                            {
                                "company_id": target_company_id,
                                "email": doc.get("email"),
                            },
                            {"id": 1},
                        )

                    new_id = _s(existing.get("id")) if existing else old_id
                    if not new_id:
                        new_id = secrets.token_urlsafe(18)

                    if not existing:
                        collision = await _central_db().users.find_one({"id": new_id}, {"company_id": 1})
                        if collision and _s(collision.get("company_id")) != target_company_id:
                            new_id = secrets.token_urlsafe(18)

                replacements[old_id] = new_id
                if old_object_id:
                    replacements[old_object_id] = new_id

    if source_owner_id:
        replacements[source_owner_id] = _s(current_user.id)
    return replacements



# Keys that embed record / company ids (e.g. "ob_<company>_<fy>", "dep_<asset>_<period>").
EMBEDDED_ID_KEYS = {"idempotency_key"}


def _replace_embedded_ids(doc: Any, replacements: dict[str, str]) -> Any:
    if isinstance(doc, dict) and replacements:
        for field in EMBEDDED_ID_KEYS:
            value = doc.get(field)
            if isinstance(value, str) and "_" in value:
                doc[field] = "_".join(replacements.get(part, part) for part in value.split("_"))
    return doc


def _replace(value: Any, replacements: dict[str, str]) -> Any:
    if isinstance(value, str):
        return replacements.get(value, value)
    if isinstance(value, list):
        return [_replace(item, replacements) for item in value]
    if isinstance(value, dict):
        return {key: _replace(item, replacements) for key, item in value.items()}
    return value


def _restore_snapshot_collection_name(restore_id: str, collection_name: str) -> str:
    import hashlib
    digest = hashlib.sha256(collection_name.encode("utf-8")).hexdigest()[:16]
    return f"_restore_snapshot_{restore_id}_{digest}"


async def _snapshot_restore_targets(current_user: User, selected_names: list[str], restore_id: str):
    """Persist the exact target records that the existing restore may replace/delete."""
    target_company_id, target_company, target_user_ids, target_identities = await _tenant_context(current_user)
    company_ids = await _tenant_company_ids(current_user, target_company_id)
    raw = _raw_db()
    snapshot_map: dict[str, str] = {}

    for name in selected_names:
        if name in EXCLUDED_COLLECTIONS:
            continue
        snapshot_name = _restore_snapshot_collection_name(restore_id, name)
        snapshot = raw[snapshot_name]

        if name == "companies":
            docs = await _central_db().companies.find({"id": {"$in": company_ids}}).to_list(1000)
            if not docs and target_company:
                docs = [dict(target_company)]
        elif name == "users":
            docs = await _central_db().users.find({"company_id": {"$in": company_ids}}).to_list(100000)
        elif name in TENANT_COLLECTIONS:
            docs = await _collection(raw, name).find({"company_id": {"$in": company_ids}}).to_list(100000)
        else:
            cursor = _collection(raw, name).find(
                {"$or": [{"company_id": {"$exists": True}}, {"user_id": {"$exists": True}}]}
            )
            docs = []
            async for doc in cursor:
                if _linked(doc, {_s(current_user.id)}, target_identities):
                    docs.append(doc)

        if docs:
            staged = [{"original_id": doc.get("_id"), "doc": doc} for doc in docs]
            for index in range(0, len(staged), 500):
                await snapshot.insert_many(staged[index:index + 500], ordered=False)
        snapshot_map[name] = snapshot_name

    return target_company_id, snapshot_map, company_ids


async def _rollback_restore_targets(current_user: User, snapshot: tuple, created_company_ids: list | None = None):
    """Restore the exact pre-restore target records from the snapshot collections."""
    target_company_id, snapshot_map, company_ids = snapshot
    created = [cid for cid in (created_company_ids or []) if cid and cid not in company_ids]
    all_ids = list(company_ids) + created
    raw = _raw_db()
    target_identities = {field: {_s(getattr(current_user, field, None))} for field in IDENTITY_FIELDS}
    for field in IDENTITY_FIELDS:
        target_identities[field].discard("")

    for name, snapshot_name in snapshot_map.items():
        snapshot = raw[snapshot_name]
        staged = await snapshot.find({}).to_list(100000)
        docs = [item.get("doc") for item in staged if isinstance(item.get("doc"), dict)]

        if name == "companies":
            await _central_db().companies.delete_many({"id": {"$in": all_ids}})
            for doc in docs:
                await _central_db().companies.replace_one({"id": doc.get("id")}, doc, upsert=True)
            continue

        if name == "users":
            await _central_db().users.delete_many({"company_id": {"$in": all_ids}, "id": {"$ne": str(current_user.id)}})
            live_snapshot = next((doc for doc in docs if _s(doc.get("id")) == _s(current_user.id)), None)
            if live_snapshot:
                await _central_db().users.replace_one({"id": str(current_user.id)}, live_snapshot, upsert=True)
            other_docs = [doc for doc in docs if _s(doc.get("id")) != _s(current_user.id)]
        elif name in TENANT_COLLECTIONS:
            await _collection(raw, name).delete_many({"company_id": {"$in": all_ids}})
            other_docs = docs
        else:
            cursor = _collection(raw, name).find(
                {"$or": [{"company_id": {"$exists": True}}, {"user_id": {"$exists": True}}]}
            )
            current_linked = []
            async for existing in cursor:
                if _linked(existing, {_s(current_user.id)}, target_identities) and existing.get("_id") is not None:
                    current_linked.append(existing.get("_id"))
            for oid in current_linked:
                await _collection(raw, name).delete_one({"_id": oid})
            other_docs = docs

        for index in range(0, len(other_docs), 500):
            if other_docs[index:index + 500]:
                await _collection(raw, name).insert_many(other_docs[index:index + 500], ordered=False)


async def _cleanup_restore_snapshot(snapshot: tuple | None):
    if not snapshot:
        return
    snapshot_map = snapshot[1]
    raw = _raw_db()
    for snapshot_name in snapshot_map.values():
        try:
            await raw[snapshot_name].drop()
        except Exception:
            logger.warning("Could not remove restore snapshot collection %s", snapshot_name)


RESTORE_BATCH_SIZE = 500


async def _write_restore_batch(collection, docs: list[dict], target_ids: set, target_company_id: str,
                               skipped: dict | None = None) -> tuple[int, int]:
    """Same rules as the single-record path, with one lookup + one bulk write per batch:
    a record whose _id/id another company holds is written as a new record."""
    from pymongo import InsertOne, ReplaceOne

    object_ids = [d["_id"] for d in docs if d.get("_id") is not None]
    plain_ids = [d["id"] for d in docs if d.get("_id") is None and d.get("id") not in (None, "")]
    owner_by_oid, owner_by_id = {}, {}
    if object_ids:
        async for row in collection.find({"_id": {"$in": object_ids}}, {"_id": 1, "company_id": 1}):
            owner_by_oid[row["_id"]] = _s(row.get("company_id"))
    if plain_ids:
        async for row in collection.find({"id": {"$in": plain_ids}}, {"_id": 0, "id": 1, "company_id": 1}):
            owner_by_id.setdefault(_s(row.get("id")), set()).add(_s(row.get("company_id")))
    ops, rekeyed = [], 0
    for doc in docs:
        if doc.get("_id") is not None:
            owner = owner_by_oid.get(doc["_id"])
            conflict = owner is not None and owner not in target_ids
        else:
            owners = owner_by_id.get(_s(doc.get("id")), set())
            conflict = bool(owners) and not (owners & target_ids)
        if conflict:
            doc.pop("_id", None)
            rekeyed += 1
        company = doc.get("company_id", target_company_id)
        if doc.get("_id") is not None:
            ops.append(ReplaceOne({"_id": doc["_id"], "company_id": company}, doc, upsert=True))
        elif doc.get("id") not in (None, ""):
            ops.append(ReplaceOne({"id": doc["id"], "company_id": company}, doc, upsert=True))
        else:
            ops.append(InsertOne(doc))
    from pymongo.errors import BulkWriteError, DuplicateKeyError

    def _skip(count: int, detail: Any) -> None:
        if skipped is not None and count:
            entry = skipped.setdefault(collection.name, {"count": 0, "example": None})
            entry["count"] += count
            entry["example"] = entry["example"] or str(detail)[:200]

    failed = 0
    if ops:
        try:
            await collection.bulk_write(ops, ordered=False)
        except BulkWriteError as exc:
            # A record that breaks a database-wide unique rule (e.g. a vendor GSTIN
            # another licensee already registered) is skipped and reported; any
            # other write error still fails (and rolls back) the restore.
            errors = exc.details.get("writeErrors") or []
            if any(err.get("code") != 11000 for err in errors):
                raise
            failed = len(errors)
            _skip(failed, (errors[0] or {}).get("keyValue") if errors else "")
        except TypeError:
            # Test doubles (mongomock) do not accept current pymongo bulk ops.
            for op in ops:
                try:
                    if isinstance(op, InsertOne):
                        await collection.insert_one(op._doc)
                    else:
                        await collection.replace_one(op._filter, op._doc, upsert=True)
                except DuplicateKeyError as exc:
                    failed += 1
                    _skip(1, getattr(exc, "details", None) or exc)
    return len(ops) - failed, rekeyed


async def _plan_conflicting_record_ids(zip_path: str, collections: list[tuple[str, str]], target_ids: set) -> dict[str, str]:
    """old record id -> new id, for business records whose id is held by another company."""
    plan: dict[str, str] = {}
    raw = _raw_db()
    with zipfile.ZipFile(zip_path, "r") as archive:
        for name, entry in collections:
            if name in EXCLUDED_COLLECTIONS or name in {"users", "companies"}:
                continue
            ids: list[str] = []
            with archive.open(entry, "r") as member:
                for raw_line in member:
                    if raw_line.strip():
                        doc = _load(raw_line.decode("utf-8"))
                        rid = _s(doc.get("id")) if isinstance(doc, dict) else ""
                        if rid:
                            ids.append(rid)
            for start in range(0, len(ids), 500):
                batch = ids[start:start + 500]
                async for existing in _collection(raw, name).find({"id": {"$in": batch}}, {"_id": 0, "id": 1, "company_id": 1}):
                    rid = _s(existing.get("id"))
                    if rid and _s(existing.get("company_id")) not in target_ids and rid not in plan:
                        plan[rid] = str(uuid.uuid4())
    return plan


async def _plan_extra_companies(
    zip_path: str,
    collections: list[tuple[str, str]],
    source_company: str,
    target_company_id: str,
    target_customer: str,
) -> dict[str, str]:
    """old company id -> id it gets here, for every company in the file other
    than the source's own one. Ids are kept unless another licensee owns them."""
    entry = next((entry for name, entry in collections if name == "companies"), None)
    if not entry:
        return {}
    plan: dict[str, str] = {}
    first_seen = False
    with zipfile.ZipFile(zip_path, "r") as archive:
        with archive.open(entry, "r") as member:
            for raw_line in member:
                if not raw_line.strip():
                    continue
                doc = _load(raw_line.decode("utf-8"))
                if not isinstance(doc, dict):
                    continue
                old_id = _s(doc.get("id"))
                if not old_id:
                    continue
                is_main = old_id == source_company if source_company else not first_seen
                first_seen = True
                if is_main or old_id == target_company_id or old_id in plan:
                    continue
                existing = await _central_db().companies.find_one(
                    {"id": old_id}, {"_id": 0, "id": 1, "commercial_customer_id": 1}
                )
                owned_here = existing and target_customer and _s(existing.get("commercial_customer_id")) == target_customer
                plan[old_id] = old_id if (not existing or owned_here) else str(uuid.uuid4())
    return plan


async def _restore_extra_company(doc: dict, new_id: str, target_license: str, target_customer: str) -> None:
    """Upsert one additional legal company of the restoring licensee."""
    for field in PROTECTED_COMPANY_FIELDS:
        doc.pop(field, None)
    doc.pop("is_platform_owner_workspace", None)
    doc["id"] = new_id
    if target_license:
        doc["license_id"] = target_license
    if target_customer:
        doc["commercial_customer_id"] = target_customer
    existing = await _central_db().companies.find_one({"id": new_id}, {"_id": 1})
    doc.pop("_id", None)
    if existing and existing.get("_id") is not None:
        doc["_id"] = existing["_id"]
    else:
        created = _RESTORE_CREATED_COMPANIES.get()
        if created is not None:
            created.append(new_id)
    await _central_db().companies.replace_one({"id": new_id}, doc, upsert=True)


def _restore_rollback_guard(func):
    """Add application-level rollback around the existing destructive restore implementation."""
    async def wrapped(manifest, collections, current_user, zip_path, legacy_migration=False):
        restore_id = secrets.token_urlsafe(18)
        selected_names = [name for name, _ in collections]
        snapshot = None
        created_companies: list = []
        track_token = _RESTORE_CREATED_COMPANIES.set(created_companies)
        try:
            snapshot = await _snapshot_restore_targets(
                current_user, selected_names, restore_id
            )
            result = await func(manifest, collections, current_user, zip_path, legacy_migration=legacy_migration)
            await _cleanup_restore_snapshot(snapshot)
            return result
        except Exception as exc:
            rollback_error = None
            if snapshot:
                try:
                    await _rollback_restore_targets(current_user, snapshot, created_companies)
                except Exception as restore_exc:
                    rollback_error = restore_exc
                    logger.critical(
                        "Restore rollback failed for restore_id=%s: %s",
                        restore_id,
                        restore_exc,
                        exc_info=True,
                    )
                finally:
                    await _cleanup_restore_snapshot(snapshot)
            if rollback_error:
                raise HTTPException(
                    status_code=500,
                    detail="Restore failed and the automatic rollback could not be verified. Contact support before retrying.",
                ) from rollback_error
            raise exc
        finally:
            _RESTORE_CREATED_COMPANIES.reset(track_token)

    return wrapped


@_restore_rollback_guard
async def _restore(manifest: dict, collections: list[tuple[str, str]], current_user: User, zip_path: str, legacy_migration: bool = False):
    target_company_id, target_company, target_user_ids, target_identities = await _tenant_context(current_user)
    source_company = _s(manifest.get("source_company_id"))
    source_owner = _s(manifest.get("owner_user_id"))
    source_company_doc = None

    if legacy_migration:
        if not source_owner:
            raise HTTPException(status_code=400, detail="Legacy backup is missing the source administrator identity.")
        source_company, source_company_doc = await _legacy_source_context(zip_path, collections, source_owner)
        replacements = await _legacy_user_replacements(
            zip_path, collections, current_user, _raw_db(), target_company_id, source_owner
        )
    else:
        if not source_company or not source_owner:
            raise HTTPException(status_code=400, detail="Backup is missing tenant ownership metadata.")
        # Staff of the source are matched by email in this licensee; an id that
        # belongs to another licensee gets a fresh one, so restored records never
        # point at (or collide with) another licensee's people.
        replacements = await _legacy_user_replacements(
            zip_path, collections, current_user, _raw_db(), target_company_id, source_owner
        )
        replacements[source_company] = target_company_id
        replacements[source_owner] = _s(current_user.id)
    source_license = _s(manifest.get("source_license_id"))
    source_customer = _s(manifest.get("source_commercial_customer_id"))
    target_license = next(iter(target_identities["license_id"]), "")
    target_customer = next(iter(target_identities["commercial_customer_id"]), "")
    if source_license and target_license:
        replacements[source_license] = target_license
    if source_customer and target_customer:
        replacements[source_customer] = target_customer
    if source_company:
        replacements[source_company] = target_company_id

    # Every other company in the file stays a separate legal company of this
    # licensee (its invoices keep their own GSTIN, bank and letterhead).
    extra_companies = await _plan_extra_companies(
        zip_path, collections, source_company, target_company_id, target_customer
    )
    for old_id, new_id in extra_companies.items():
        if old_id != new_id:
            replacements[old_id] = new_id
    target_ids = [target_company_id] + [cid for cid in extra_companies.values() if cid != target_company_id]
    target_id_set = set(target_ids)
    secret_stats: dict = {}
    skipped_duplicates: dict = {}
    # Record ids another licensee already uses get new ids up front; every
    # reference to them in the backup is re-pointed by the same replacement.
    rekeyed_ids = await _plan_conflicting_record_ids(zip_path, collections, target_id_set)
    for old_id, new_id in rekeyed_ids.items():
        replacements.setdefault(old_id, new_id)

    selected_names = [name for name, _ in collections]
    raw = _raw_db()

    # Clear target data first, preserving the live administrator account.
    removed = 0
    for name in selected_names:
        if name in EXCLUDED_COLLECTIONS or name == "companies":
            continue
        if name == "users":
            result = await _central_db().users.delete_many({"company_id": target_company_id, "id": {"$ne": current_user.id}})
        elif name in TENANT_COLLECTIONS or legacy_migration:
            result = await _collection(raw, name).delete_many({"company_id": {"$in": target_ids}})
        else:
            result = type("DeleteResult", (), {"deleted_count": 0})()
            cursor = _collection(raw, name).find({})
            doomed = []
            async for existing in cursor:
                if _linked(existing, {_s(current_user.id)}, target_identities) and existing.get("_id") is not None:
                    doomed.append(existing["_id"])
            for start in range(0, len(doomed), 1000):
                result.deleted_count += (
                    await _collection(raw, name).delete_many({"_id": {"$in": doomed[start:start + 1000]}})
                ).deleted_count
        removed += getattr(result, "deleted_count", 0)

    restored = 0
    skipped_users = 0
    conflicts_rekeyed = 0
    restorer_is_owner = is_platform_owner(current_user)
    live_admin = await _central_db().users.find_one({"id": current_user.id})

    # Process one JSONL document at a time instead of materializing every
    # collection into memory. The decrypted ZIP remains on disk.
    with zipfile.ZipFile(zip_path, "r") as archive:
        for name, entry in collections:
            if name in EXCLUDED_COLLECTIONS:
                continue
            try:
                member = archive.open(entry, "r")
            except KeyError as exc:
                raise HTTPException(status_code=400, detail=f"Collection payload missing: {name}") from exc

            with member:
                if name == "companies":
                    first_doc = None
                    main_seen = False
                    for raw_line in member:
                        if not raw_line.strip():
                            continue
                        loaded = _load(raw_line.decode("utf-8"))
                        if not isinstance(loaded, dict):
                            continue
                        old_id = _s(loaded.get("id"))
                        if old_id in extra_companies:
                            await _restore_extra_company(
                                _replace(loaded, replacements), extra_companies[old_id],
                                target_license, target_customer,
                            )
                            restored += 1
                            continue
                        if main_seen:
                            continue
                        if source_company and old_id and old_id != source_company and first_doc is None:
                            # Not the source's own company and not planned: skip safely.
                            continue
                        first_doc = _replace(loaded, replacements)
                        main_seen = True
                    if first_doc is None:
                        continue
                    doc = first_doc
                    # Server-controlled registry fields always keep their live value.
                    for field in PROTECTED_COMPANY_FIELDS:
                        doc.pop(field, None)
                        if target_company and field in target_company:
                            doc[field] = target_company[field]
                    doc["id"] = target_company_id
                    if legacy_migration and source_company_doc:
                        for key, value in source_company_doc.items():
                            if key not in {"_id", "id"} and key not in PROTECTED_COMPANY_FIELDS:
                                doc.setdefault(key, value)
                    if target_license:
                        doc["license_id"] = target_license
                    if target_customer:
                        doc["commercial_customer_id"] = target_customer
                    if target_company and target_company.get("_id") is not None:
                        doc["_id"] = target_company["_id"]
                    query = (
                        {"_id": target_company["_id"]}
                        if target_company and target_company.get("_id") is not None
                        else {"id": target_company_id}
                    )
                    await _central_db().companies.replace_one(query, doc, upsert=True)
                    restored += 1
                    continue

                collection = _collection(raw, name)
                batch: list[dict] = []
                for raw_line in member:
                    if not raw_line.strip():
                        continue
                    doc = _replace(_load(raw_line.decode("utf-8")), replacements)
                    if not isinstance(doc, dict):
                        continue
                    doc = _replace_embedded_ids(doc, replacements)
                    doc = portable_secrets.import_doc(name, doc, secret_stats)

                    is_restorer = False
                    if name == "users":
                        is_restorer = _s(doc.get("id")) == _s(current_user.id)
                        if is_restorer:
                            if live_admin:
                                for field in AUTH_FIELDS_TO_PRESERVE:
                                    if field in live_admin:
                                        doc[field] = live_admin[field]
                                if live_admin.get("_id") is not None:
                                    doc["_id"] = live_admin["_id"]
                                doc["role"] = live_admin.get("role", doc.get("role"))
                            doc["id"] = current_user.id
                        doc["company_id"] = target_company_id
                        if is_restorer and restorer_is_owner:
                            # The owner's own record keeps its live identity fields.
                            for field in USER_FIELDS_NEVER_RESTORED:
                                if live_admin and field in live_admin:
                                    doc[field] = live_admin[field]
                        else:
                            _sanitize_restored_user(
                                doc,
                                restorer_is_owner=restorer_is_owner,
                                target_identities=target_identities,
                            )
                    elif _s(doc.get("company_id")) not in target_id_set:
                        # Every restored business record belongs to this licensee:
                        # its own company unless it names one of the restored companies.
                        doc["company_id"] = target_company_id

                    if name != "users":
                        # Business records are written in batches (one round trip
                        # per 500 records instead of two per record).
                        batch.append(doc)
                        if len(batch) >= RESTORE_BATCH_SIZE:
                            written, rekeyed = await _write_restore_batch(collection, batch, target_id_set, target_company_id, skipped_duplicates)
                            restored += written
                            conflicts_rekeyed += rekeyed
                            batch = []
                        continue

                    # Never overwrite (or re-key onto) another company's record.
                    if not is_restorer and await _belongs_to_other_company(collection, doc, target_id_set):
                        doc.pop("_id", None)
                        if name == "users" and await _belongs_to_other_company(collection, doc, target_id_set):
                            # the login id itself is another licensee's: never take it over
                            skipped_users += 1
                            continue
                        conflicts_rekeyed += 1

                    # Shared login emails are allowed (backend/login_accounts.py):
                    # sign-in checks the password of each account separately,
                    # and reserved Platform Owner emails were refused above.

                    if doc.get("_id") is not None:
                        query = {"_id": doc["_id"], "company_id": doc.get("company_id", target_company_id)}
                    elif doc.get("id") not in (None, ""):
                        query = {"id": doc["id"], "company_id": doc.get("company_id", target_company_id)}
                    else:
                        await collection.insert_one(doc)
                        restored += 1
                        continue
                    await collection.replace_one(query, doc, upsert=True)
                    restored += 1
                if batch:
                    written, rekeyed = await _write_restore_batch(collection, batch, target_id_set, target_company_id, skipped_duplicates)
                    restored += written
                    conflicts_rekeyed += rekeyed

    restored_files = await _restore_stored_files(zip_path, replacements, target_id_set, target_company_id)

    return {
        "restored_files": restored_files,
        "restored_documents": restored,
        "removed_documents": removed,
        "target_company_id": target_company_id,
        "skipped_conflicting_users": skipped_users,
        "rekeyed_conflicting_records": conflicts_rekeyed,
        "restored_company_ids": target_ids,
        "skipped_duplicate_records": skipped_duplicates,
        "secrets_reencrypted": secret_stats.get("secrets_reencrypted", 0),
        "secrets_unreadable": secret_stats.get("secrets_unreadable", 0),
        "secrets_unreadable_where": secret_stats.get("secrets_unreadable_where", {}),
    }

@router.post("/restore")
async def restore_backup(backup: UploadFile = File(...), password: str = Form(...), confirmation: str = Form(...), current_user: User = Depends(get_current_user)):
    _require_admin(current_user)
    if confirmation.strip() != "RESTORE":
        raise HTTPException(status_code=400, detail="Type RESTORE exactly to confirm the operation.")
    backup_extension = os.path.splitext(backup.filename or "")[1].lower()
    if backup_extension not in SUPPORTED_BACKUP_EXTENSIONS:
        raise HTTPException(status_code=400, detail="Upload a .onx backup file. Older .onenexa and .taskosphere backups are also supported.")
    fd, source_path = tempfile.mkstemp(prefix="onenexa-upload-", suffix=backup_extension)
    os.close(fd)
    zip_path = None
    try:
        total = 0
        with open(source_path, "wb") as out:
            while chunk := await backup.read(CHUNK_SIZE):
                total += len(chunk)
                if total > MAX_BACKUP_UPLOAD_BYTES:
                    raise HTTPException(status_code=413, detail="Backup file exceeds the 100 MB upload limit.")
                out.write(chunk)
        zip_path = _decrypt(source_path, password)
        manifest, collections = await _read_archive(zip_path)
        # Older Taskosphere backup files may omit the scope field or use a
        # legacy tenant-scope label. Tenant ownership metadata is still mandatory
        # and _restore performs the authenticated target remapping.
        scope = str(manifest.get("scope") or "").strip().lower()
        legacy_migration = scope == "single_application"
        supported_scopes = {
            "",
            "single_customer_tenant",
            "single_tenant",
            "customer_tenant",
            "single_customer",
            "single_application",
        }
        if scope not in supported_scopes:
            raise HTTPException(status_code=400, detail="Unsupported backup scope.")
        if legacy_migration:
            if not _s(manifest.get("owner_user_id")):
                raise HTTPException(status_code=400, detail="Legacy backup is missing the source administrator identity.")
        elif not _s(manifest.get("source_company_id")) or not _s(manifest.get("owner_user_id")):
            raise HTTPException(status_code=400, detail="Backup is missing tenant ownership metadata.")
        collections, skipped_collections = _split_restorable(collections)
        if skipped_collections:
            logger.warning(
                "Restore by user=%s skipped non-restorable collections: %s",
                getattr(current_user, "id", None), skipped_collections,
            )
        if not collections:
            raise HTTPException(status_code=400, detail="This backup contains no company data that can be restored.")
        result = await _restore(
            manifest,
            collections,
            current_user,
            zip_path,
            legacy_migration=legacy_migration,
        )
        try:
            from backend.commercial_tenant_scope import invalidate_licensee_company_cache
            invalidate_licensee_company_cache()  # restored companies visible immediately
        except Exception:
            logger.warning("Could not refresh the licensee company cache after restore", exc_info=True)
        return {
            "success": True,
            "message": "Application backup restored successfully.",
            "skipped_collections": skipped_collections,
            **result,
        }
    finally:
        try: os.unlink(source_path)
        except FileNotFoundError: pass
        if zip_path:
            try: os.unlink(zip_path)
            except FileNotFoundError: pass


# ---------------------------------------------------------------------------
# Render-safe backup builder
# ---------------------------------------------------------------------------
# Preserve the existing tenant-aware backup implementation above. This
# production builder only changes how documents are written: one document at
# a time directly into the ZIP member rather than building a giant in-memory
# string with join(). Tenant/company/license remapping remains unchanged.
# ---------------------------------------------------------------------------
# Live backup progress
# ---------------------------------------------------------------------------
_BACKUP_PROGRESS = globals().get("_BACKUP_PROGRESS", {})
_BACKUP_OUTPUTS = globals().get("_BACKUP_OUTPUTS", {})
_BACKUP_TASKS = globals().get("_BACKUP_TASKS", {})
_BACKUP_PROGRESS_TTL_SECONDS = 3600
_BACKUP_OUTPUT_TTL_SECONDS = 3600

def _cleanup_backup_output(progress_id: str):
    item = _BACKUP_OUTPUTS.pop(progress_id, None)
    if item:
        try:
            os.unlink(item.get("path", ""))
        except (FileNotFoundError, TypeError):
            pass


async def _expire_backup_output(progress_id: str):
    await asyncio.sleep(_BACKUP_OUTPUT_TTL_SECONDS)
    item = _BACKUP_OUTPUTS.get(progress_id)
    if item and time.time() - float(item.get("created_at", time.time())) >= _BACKUP_OUTPUT_TTL_SECONDS:
        _cleanup_backup_output(progress_id)

async def _persist_backup_progress(progress_id: str, state: dict) -> None:
    """Persist backup progress so status survives process restart."""
    try:
        raw = _raw_db()
        await raw["backup_jobs"].update_one(
            {"_id": progress_id},
            {"$set": dict(state, _id=progress_id)},
            upsert=True,
        )
    except Exception:
        logger.debug("Backup progress persistence failed for %s.", progress_id, exc_info=True)


async def _get_backup_progress_persisted(progress_id: str):
    raw = _raw_db()
    return await raw["backup_jobs"].find_one({"_id": progress_id}, {"_id": 0})


def _set_backup_progress(progress_id: str | None, **values):
    if not progress_id:
        return
    now = time.time()
    state = _BACKUP_PROGRESS.get(progress_id, {})
    state.update(values)
    state["updated_at"] = now
    _BACKUP_PROGRESS[progress_id] = state
    try:
        loop = asyncio.get_running_loop()
        loop.create_task(_persist_backup_progress(progress_id, dict(state)))
    except RuntimeError:
        pass

    cutoff = now - _BACKUP_PROGRESS_TTL_SECONDS
    for key in [
        key for key, item in _BACKUP_PROGRESS.items()
        if item.get("updated_at", now) < cutoff
    ]:
        _BACKUP_PROGRESS.pop(key, None)


def _get_backup_progress(progress_id: str):
    state = _BACKUP_PROGRESS.get(progress_id)
    if not state:
        raise HTTPException(status_code=404, detail="Backup progress session not found.")
    state = dict(state)
    state.pop("updated_at", None)
    return state


async def _resolve_backup_progress(progress_id: str) -> dict:
    state = _BACKUP_PROGRESS.get(progress_id)
    if state:
        st = dict(state)
        st.pop("updated_at", None)
        return st
    persisted = await _get_backup_progress_persisted(progress_id)
    if persisted:
        persisted = dict(persisted)
        persisted.pop("updated_at", None)
        return persisted
    raise HTTPException(status_code=404, detail="Backup progress session not found.")


@router.get("/create/progress/{progress_id}")
async def backup_create_progress(progress_id: str, current_user: User = Depends(get_current_user)):
    _require_backup_access(current_user)
    if not progress_id or len(progress_id) > 120:
        raise HTTPException(status_code=400, detail="Invalid backup progress id.")
    return await _resolve_backup_progress(progress_id)


async def _count_commercial_backup_documents(raw, name, company_id, company, user_ids, identities, company_ids=None):
    if name in EXCLUDED_COLLECTIONS:
        return 0
    ids = list(company_ids or [company_id])
    try:
        collection = _collection(raw, name)
        if name == "companies":
            q = {"$or": [{"id": {"$in": ids}}]}
            if company and company.get("_id") is not None:
                q["$or"].append({"_id": company["_id"]})
            try:
                return int(await asyncio.wait_for(collection.count_documents(q), timeout=1.0))
            except Exception:
                pass
        elif name == "users" or name in TENANT_COLLECTIONS:
            try:
                return int(await asyncio.wait_for(collection.count_documents({"company_id": {"$in": ids}}), timeout=1.0))
            except Exception:
                pass

        count = 0
        cursor = collection.find(
            {"$or": [{"company_id": {"$exists": True}}, {"user_id": {"$exists": True}}]},
            {"company_id": 1, "user_id": 1, "_id": 1}
        )
        async for doc in cursor:
            if _linked(doc, user_ids, identities):
                count += 1
            if count > 20000:
                break
        return count
    except Exception:
        return 0


async def _build_archive(
    user: User,
    password: str,
    requested: list[str] | None,
    progress_id: str | None = None,
):
    company_id, company, user_ids, identities, selected = await _resolve_collections(user, requested)
    company_ids = await _tenant_company_ids(user, company_id)
    company_id_set = set(company_ids)
    raw = _raw_db()
    started_at = time.monotonic()

    _set_backup_progress(
        progress_id,
        phase="preparing",
        percent=0.0,
        processed_documents=0,
        total_documents=0,
        eta_seconds=None,
        elapsed_seconds=0.0,
        current_collection=None,
    )

    total_documents = 0
    for name in selected:
        total_documents += await _count_commercial_backup_documents(
            raw, name, company_id, company, user_ids, identities, company_ids
        )

    _set_backup_progress(
        progress_id,
        phase="creating",
        percent=0.0 if total_documents else 90.0,
        processed_documents=0,
        total_documents=total_documents,
        eta_seconds=None,
        elapsed_seconds=round(time.monotonic() - started_at, 1),
        current_collection=None,
    )

    manifest = {
        "format": "taskosphere-backup",
        "version": FORMAT_VERSION,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "database": DB_NAME,
        "scope": "single_customer_tenant",
        "source_company_id": company_id,
        # Every legal company in this backup (login company first).
        "source_company_ids": company_ids,
        portable_secrets.MANIFEST_FLAG: True,
        "source_license_id": next(iter(identities["license_id"]), None),
        "source_commercial_customer_id": next(iter(identities["commercial_customer_id"]), None),
        "owner_user_id": _s(user.id),
        "company_name": (company or {}).get("name"),
        "bson_encoding": "MongoDB Extended JSON v2 canonical",
        "encryption": "AES-256-GCM + PBKDF2-HMAC-SHA256",
        "selection": "full" if not requested else "custom",
        "collections": {},
        "excluded_collections": sorted(EXCLUDED_COLLECTIONS),
    }

    fd, zip_path = tempfile.mkstemp(prefix="taskosphere-backup-", suffix=".zip")
    os.close(fd)
    output = None
    processed_documents = 0

    try:
        with zipfile.ZipFile(
            zip_path,
            "w",
            compression=zipfile.ZIP_STORED,
            allowZip64=True,
        ) as archive:
            own_database = _own_database()
            for name in selected:
                if name in (STORED_FILES, STORED_CHUNKS):
                    continue
                safe = name.replace("/", "_")
                document_count = 0

                with archive.open(
                    f"collections/{safe}.jsonl",
                    mode="w",
                    force_zip64=True,
                ) as entry:
                    cursor = _collection(raw, name).find({})
                    pending_lines = []
                    async for doc in cursor:
                        if name in EXCLUDED_COLLECTIONS:
                            continue

                        include_doc = False
                        if name == "companies":
                            include_doc = (
                                _s(doc.get("id")) in company_id_set
                                or (
                                    company
                                    and company.get("_id") is not None
                                    and doc.get("_id") == company.get("_id")
                                )
                            )
                        elif name == "users" or name in TENANT_COLLECTIONS:
                            include_doc = _s(doc.get("company_id")) in company_id_set
                        else:
                            include_doc = _linked(doc, user_ids, identities)

                        # users and companies come from the shared central database, never by this rule
                        if not include_doc and own_database and name not in ("users", "companies"):
                            include_doc = not _s(doc.get("company_id"))

                        if not include_doc:
                            continue

                        pending_lines.append(portable_secrets.export_doc(name, doc))
                        document_count += 1
                        processed_documents += 1
                        if len(pending_lines) >= 150:
                            payload = await asyncio.to_thread(_dump_batch, pending_lines)
                            entry.write(payload)
                            pending_lines.clear()
                            del payload
                            await asyncio.sleep(0.005)
                        if processed_documents % 500 == 0 or processed_documents == total_documents:
                            elapsed = max(0.001, time.monotonic() - started_at)
                            ratio = (
                                processed_documents / total_documents
                                if total_documents
                                else 1.0
                            )
                            percent = min(90.0, ratio * 90.0)
                            speed = processed_documents / elapsed if processed_documents else 0.0
                            remaining = max(0, total_documents - processed_documents)
                            eta = (remaining / speed) if speed > 0 else None

                            _set_backup_progress(
                                progress_id,
                                phase="creating",
                                percent=round(percent, 2),
                                processed_documents=processed_documents,
                                total_documents=total_documents,
                                eta_seconds=round(eta, 1) if eta is not None else None,
                                elapsed_seconds=round(elapsed, 1),
                                current_collection=name,
                            )

                        if processed_documents % 50 == 0:
                            await asyncio.sleep(0)

                    if pending_lines:
                        payload = await asyncio.to_thread(_dump_batch, pending_lines)
                        await asyncio.to_thread(entry.write, payload)
                        pending_lines.clear()

                try:
                    list_indexes = getattr(_collection(raw, name), "list_indexes", None)
                    indexes = (
                        await list_indexes().to_list(1000)
                        if callable(list_indexes)
                        else []
                    )
                    indexes = [idx for idx in indexes if idx.get("name") != "_id_"]
                    if indexes:
                        archive.writestr(
                            f"indexes/{safe}.json",
                            _dump(indexes),
                        )
                except Exception:
                    pass

                if document_count:
                    manifest["collections"][name] = {
                        "documents": document_count,
                        "safe_name": safe,
                    }

            if not requested or STORED_FILES in selected:
                manifest["stored_files"] = await _pack_stored_files(archive, raw, company_id_set, own_database)

            archive.writestr(
                "manifest.json",
                json.dumps(manifest, indent=2, sort_keys=True),
            )

        fd, output = tempfile.mkstemp(
            prefix="onenexa-backup-",
            suffix=NEW_BACKUP_EXTENSION,
        )
        os.close(fd)

        _set_backup_progress(
            progress_id,
            phase="encrypting",
            percent=90.0,
            processed_documents=processed_documents,
            total_documents=total_documents,
            eta_seconds=None,
            elapsed_seconds=round(time.monotonic() - started_at, 1),
            current_collection=None,
        )

        await asyncio.to_thread(
            _write_onx_with_progress,
            zip_path,
            output,
            password,
            progress_id,
            90.0,
            100.0,
            started_at,
        )

        elapsed = max(0.001, time.monotonic() - started_at)
        _set_backup_progress(
            progress_id,
            phase="ready",
            percent=100.0,
            processed_documents=processed_documents,
            total_documents=total_documents,
            eta_seconds=0.0,
            elapsed_seconds=round(elapsed, 1),
            current_collection=None,
            file_size=os.path.getsize(output),
        )
        return output, manifest

    except Exception as exc:
        _set_backup_progress(
            progress_id,
            phase="error",
            percent=0.0,
            eta_seconds=None,
            elapsed_seconds=round(time.monotonic() - started_at, 1),
            current_collection=None,
            error="Backup creation failed on the server.",
        )
        logger.error("Progressive commercial backup creation failed: %s", exc, exc_info=True)
        if output:
            try:
                os.unlink(output)
            except FileNotFoundError:
                pass
        raise
    finally:
        try:
            os.unlink(zip_path)
        except FileNotFoundError:
            pass



async def _pack_stored_files(archive: zipfile.ZipFile, raw, company_ids: set, own_database: bool) -> dict:
    """Put each stored file of these companies in the archive: files/data/<n> plus one line in files/index.jsonl."""
    index, count, size = [], 0, 0
    async for info in raw[STORED_FILES].find({}):
        owner = _s((info.get("metadata") or {}).get("company_id"))
        if owner not in company_ids and not (own_database and not owner):
            continue
        parts = []
        async for chunk in raw[STORED_CHUNKS].find({"files_id": info["_id"]}).sort("n", 1):
            parts.append(bytes(chunk.get("data") or b""))
        data = b"".join(parts)
        if len(data) != int(info.get("length") or 0):
            logger.warning("Stored file %s is incomplete in the database and was left out of the backup", info.get("_id"))
            continue
        entry = f"files/data/{count}"
        archive.writestr(entry, data)
        index.append(_dump({**info, "entry": entry}))
        count += 1
        size += len(data)
        await asyncio.sleep(0)
    if index:
        archive.writestr("files/index.jsonl", "\n".join(index))
    return {"files": count, "bytes": size}


async def _restore_stored_files(zip_path: str, replacements: dict[str, str], target_ids: set, target_company_id: str) -> int:
    """Put back the files that are missing. A file that is already there is left exactly as it is."""
    raw = _raw_db()
    added = 0
    with zipfile.ZipFile(zip_path, "r") as archive:
        if "files/index.jsonl" not in archive.namelist():
            return 0
        lines = archive.read("files/index.jsonl").decode("utf-8").split("\n")
        await raw[STORED_CHUNKS].create_index([("files_id", 1), ("n", 1)], unique=True)
        for line in lines:
            if not line.strip():
                continue
            info = _load(line)
            entry = str(info.pop("entry", ""))
            if info.get("_id") is None or not entry.startswith("files/data/"):
                continue
            if await raw[STORED_FILES].find_one({"_id": info["_id"]}, {"_id": 1}):
                continue
            meta = _replace(dict(info.get("metadata") or {}), replacements)
            if _s(meta.get("company_id")) not in target_ids:
                meta["company_id"] = target_company_id
            data = archive.read(entry)
            step = int(info.get("chunkSize") or 255 * 1024)
            await raw[STORED_CHUNKS].delete_many({"files_id": info["_id"]})     # leftovers of an interrupted restore
            for n, start in enumerate(range(0, len(data), step)):
                await raw[STORED_CHUNKS].insert_one({"files_id": info["_id"], "n": n, "data": Binary(data[start:start + step])})
            # listed only after its contents are in, so a file is never shown half-written
            await raw[STORED_FILES].insert_one({**info, "metadata": meta, "length": len(data), "chunkSize": step})
            added += 1
            await asyncio.sleep(0)
    return added


def _encrypt_with_progress(
    zip_path: str,
    output_path: str,
    password: str,
    progress_id: str | None = None,
    progress_start: float = 90.0,
    progress_end: float = 100.0,
    started_at: float | None = None,
) -> None:
    """Encrypt the completed ZIP while reporting byte-based progress."""
    salt, nonce = secrets.token_bytes(16), secrets.token_bytes(12)
    encryptor = Cipher(algorithms.AES(_key(password, salt)), modes.GCM(nonce)).encryptor()
    total_bytes = max(1, os.path.getsize(zip_path))
    encrypted_bytes = 0
    start = started_at or time.monotonic()

    with open(output_path, "wb") as out, open(zip_path, "rb") as source:
        out.write(_header(salt, nonce))
        while chunk := source.read(CHUNK_SIZE):
            encrypted_bytes += len(chunk)
            out.write(encryptor.update(chunk))

            if progress_id:
                elapsed = max(0.001, time.monotonic() - start)
                stage_percent = min(100.0, (encrypted_bytes / total_bytes) * 100.0)
                percent = progress_start + (
                    (progress_end - progress_start) * stage_percent / 100.0
                )
                remaining = max(0, total_bytes - encrypted_bytes)
                speed = encrypted_bytes / elapsed
                eta = remaining / speed if speed > 0 else None

                _set_backup_progress(
                    progress_id,
                    phase="encrypting",
                    percent=round(percent, 2),
                    processed_documents=None,
                    total_documents=None,
                    processed_bytes=encrypted_bytes,
                    total_bytes=total_bytes,
                    eta_seconds=round(eta, 1) if eta is not None else None,
                    elapsed_seconds=round(elapsed, 1),
                    current_collection=None,
                )

        out.write(encryptor.finalize())
        out.write(encryptor.tag)

