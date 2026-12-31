import os
import logging
import hashlib
import secrets as _secrets
from datetime import datetime, timedelta, timezone
from typing import List, Optional, Dict, Any
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
import jwt
from motor.motor_asyncio import AsyncIOMotorClient
from bson import ObjectId
from backend import auth_cache as _auth_cache
from backend.models import User, AuditLog
from backend.tenant_runtime import set_authenticated_company, set_platform_owner, set_platform_owner_company_ids, platform_owner_company_ids, set_platform_owner_company_aliases, platform_owner_company_aliases, TenantAwareDatabase
from backend.platform_owner import is_platform_owner
logger=logging.getLogger("dependencies")
def personal_birthday_candidates(client):
    candidates=[]
    if (client.get("client_type") or "").strip().lower()=="proprietor" and client.get("birthday"):candidates.append({"name":client.get("company_name") or "Valued Client","phone":client.get("phone"),"email":client.get("email"),"birthday":client["birthday"]})
    for cp in client.get("contact_persons") or []:
        if cp.get("birthday"):candidates.append({"name":cp.get("name") or client.get("company_name") or "Friend","phone":cp.get("phone"),"email":cp.get("email"),"birthday":cp["birthday"]})
    return candidates
MONGO_URL=os.getenv("MONGO_URL") or os.getenv("MONGODB_URI")
DB_NAME=os.getenv("DB_NAME") or os.getenv("MONGODB_DB_NAME","taskosphere_commercial")
import uuid
class MockCursor:
    def __init__(self,data):self._data,self._index=data,0
    def limit(self,n):self._data=self._data[:n];return self
    def sort(self,*a,**k):return self
    def skip(self,n):self._data=self._data[n:];return self
    async def to_list(self,length=None):return self._data[:length] if length is not None else self._data
    def __aiter__(self):self._index=0;return self
    async def __anext__(self):
        if self._index>=len(self._data):raise StopAsyncIteration
        v=self._data[self._index];self._index+=1;return v
class MockCollection:
    def __init__(self,name):self.name=name;self._store={}
    async def find_one(self,q=None,*a,**k):
        for d in self._store.values():
            if self._matches(d,q or {}):return d.copy()
        return None
    def find(self,q=None,*a,**k):return MockCursor([d.copy() for d in self._store.values() if self._matches(d,q or {})])
    async def insert_one(self,d):
        d=d.copy();d.setdefault("_id",str(uuid.uuid4()));self._store[str(d["_id"])]=d
        class R:pass
        r=R();r.inserted_id=d["_id"];return r
    async def insert_many(self,docs):
        ids=[]
        for d in docs:
            d=d.copy();d.setdefault("_id",str(uuid.uuid4()));self._store[str(d["_id"])]=d;ids.append(d["_id"])
        class R:pass
        r=R();r.inserted_ids=ids;return r
    async def update_one(self,q,u,upsert=False,*a,**k):
        d=await self.find_one(q)
        if not d:
            if upsert:
                nd=q.copy();nd.update(u.get("$set",{}));await self.insert_one(nd)
                class R:pass
                r=R();r.matched_count=0;r.modified_count=1;r.upserted_id=nd["_id"];return r
            class R:pass
            r=R();r.matched_count=0;r.modified_count=0;r.upserted_id=None;return r
        for op,vals in u.items():
            if op=="$set":d.update(vals)
            elif op=="$unset":
                for key in vals:d.pop(key,None)
            elif op=="$push":
                for key,val in vals.items():d.setdefault(key,[]).append(val)
        self._store[str(d["_id"])]=d
        class R:pass
        r=R();r.matched_count=1;r.modified_count=1;r.upserted_id=None;return r
    async def delete_one(self,q,*a,**k):
        d=await self.find_one(q)
        if d:self._store.pop(str(d["_id"]),None)
        class R:pass
        r=R();r.deleted_count=1 if d else 0;return r
    async def delete_many(self,q,*a,**k):
        keys=[key for key,d in self._store.items() if self._matches(d,q)]
        for key in keys:self._store.pop(key,None)
        class R:pass
        r=R();r.deleted_count=len(keys);return r
    async def count_documents(self,q,*a,**k):return sum(1 for d in self._store.values() if self._matches(d,q))
    def _matches(self,d,q):
        for key,val in q.items():
            if key=="$or":
                if not any(self._matches(d,x) for x in val):return False
                continue
            if key=="$and":
                if not all(self._matches(d,x) for x in val):return False
                continue
            actual=d.get(key)
            if isinstance(val,dict):
                for op,target in val.items():
                    if op=="$in" and actual not in target:return False
                    if op=="$nin" and actual in target:return False
                    if op=="$ne" and actual==target:return False
                    if op=="$gt" and(actual is None or actual<=target):return False
                    if op=="$gte" and(actual is None or actual<target):return False
                    if op=="$lt" and(actual is None or actual>=target):return False
                    if op=="$lte" and(actual is None or actual>target):return False
            elif str(actual)!=str(val):return False
        return True
class MockDatabase:
    def __init__(self):self._collections={}
    def __getitem__(self,name):self._collections.setdefault(name,MockCollection(name));return self._collections[name]
    def __getattr__(self,name):return self[name]
class MockMongoClient:
    def __init__(self,*a,**k):self._db=MockDatabase()
    def __getitem__(self,name):return self._db
    def __getattr__(self,name):return self._db
def _in_memory_db_allowed() -> bool:
    """The in-memory mock database is for local development and tests only.

    It used to be used whenever ENV_MODE was not exactly "production", so a
    typo such as "Production" or a missing variable silently ran production on
    a throwaway database and lost every write on restart.
    """
    import sys as _sys
    mode = str(os.getenv("ENV_MODE") or "").strip().lower()
    return mode in {"development", "dev", "local", "test", "testing"} or "pytest" in _sys.modules
if not MONGO_URL:
    if not _in_memory_db_allowed():
        raise RuntimeError("MONGO_URL/MONGODB_URI is not set. Set it, or set ENV_MODE=development to use the in-memory development database.")
    if os.getenv("ENV_MODE") == "production":
        raise RuntimeError("MONGO_URL/MONGODB_URI environment variable is not set. Refusing to start in production without a valid database connection.")
    print("[AI Studio] MONGO_URL/MONGODB_URI not provided. Using fallback in-memory MongoDB client.");client=MockMongoClient();db=client[DB_NAME]
else:
    # Compress what travels between this server and the database. The free plan limits that traffic (10 GB a week,
    # then it is slowed down), and records such as the client list shrink several times when compressed.
    MONGO_COMPRESSORS="zlib"
    from backend import client_list_cache, db_timing
    # Give up on an unreachable database after 10 s (driver default 30 s): requests then fail
    # fast with a clear "database unreachable" answer instead of hanging until the browser
    # times out and the login page blames the password.
    try:client=AsyncIOMotorClient(MONGO_URL,serverSelectionTimeoutMS=int(os.getenv("MONGO_SERVER_SELECTION_TIMEOUT_MS","10000")),compressors=MONGO_COMPRESSORS,event_listeners=[client_list_cache.watcher(),*db_timing.listeners()]);db=client[DB_NAME]
    except Exception as e:
        if not _in_memory_db_allowed() or os.getenv("ENV_MODE") == "production":
            raise RuntimeError(f"Failed to connect to MongoDB in production: {e}")
        print(f"[AI Studio] Failed to connect to MongoDB, falling back to mock: {e}");client=MockMongoClient();db=client[DB_NAME]
def _resolve_jwt_secret():
    secret=os.getenv("JWT_SECRET")
    if secret and secret.strip():return secret.strip()
    if os.getenv("ENV_MODE")=="production":raise RuntimeError("JWT_SECRET environment variable is not set. Refusing to start in production without an explicit secret.")
    generated=_secrets.token_hex(32);logger.warning("JWT_SECRET is not set. Generated a development-only secret.");return generated
JWT_SECRET=_resolve_jwt_secret();ALGORITHM="HS256";ACCESS_TOKEN_EXPIRE_MINUTES=60*24;security=HTTPBearer(auto_error=False)
def create_access_token(data):
    # Sign-ins last 24 hours (was 7 days); "iat" records when the token was issued.
    now=datetime.now(timezone.utc);payload=data.copy();payload["iat"]=int(now.timestamp());payload["exp"]=now+timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES);return jwt.encode(payload,JWT_SECRET,algorithm=ALGORITHM)
def safe_dt(value):
    if not value:return None
    if isinstance(value,datetime):return value
    try:return datetime.fromisoformat(str(value).replace("Z","+00:00"))
    except Exception:return None
def _get_perm(user,key,default=False):
    perms=getattr(user,"permissions",None)
    if perms is None:return default
    if hasattr(perms,"model_dump"):return getattr(perms,key,default)
    if isinstance(perms,dict):return perms.get(key,default)
    return default
def _normalize_permissions(d):
    from backend.models import DEFAULT_ROLE_PERMISSIONS
    role=d.get("role","staff")
    template=DEFAULT_ROLE_PERMISSIONS.get(role,{})
    perms=d.get("permissions",{})
    if hasattr(perms,"model_dump"):perms=perms.model_dump()
    elif not isinstance(perms,dict):perms={}

    # Commercial tenant Manager/Staff permissions are explicit Permission Matrix
    # state. Do NOT back-fill commercial module/page flags from the generic role
    # template: doing so turns a licensed module into an implicit user grant and
    # is exactly what caused /chart-of-accounts to be requested for users whose
    # Finix permissions had been cleared by the licensee admin.
    commercial_user = bool(
        d.get("company_id")
        or d.get("license_id")
        or d.get("commercial_customer_id")
        or d.get("licensed_modules")
        or d.get("selected_features")
    )
    normalized={**template,**perms}
    if commercial_user and str(role).lower() in ("manager","staff"):
        try:
            from backend.modules.people_matrix.permissions.catalog import MODULE_HIERARCHY
            governed_flags=set()
            for module in MODULE_HIERARCHY.values():
                module_flag=module.get("flag")
                if module_flag:
                    governed_flags.add(module_flag)
                for page in module.get("pages",[]) or []:
                    if page.get("flag"):
                        governed_flags.add(page["flag"])
            for flag in governed_flags:
                normalized[flag]=bool(perms.get(flag,False))

            # Normalize legacy standalone Finix flags too. They are represented
            # as pages in the current hierarchy, but keeping these explicit
            # prevents old records/templates from recreating them.
            for flag in (
                "can_view_purchase","can_view_sale","can_view_bank",
                "can_view_chart_of_accounts","can_manage_chart_of_accounts",
                "can_view_journal_entries","can_post_journal_entries",
                "can_view_accounting_reports","can_match_bank",
            ):
                normalized[flag]=bool(perms.get(flag,False))
        except Exception:
            # Permission normalization must never prevent login. The stored
            # explicit map remains authoritative if the catalog cannot load.
            pass
    # A part of a page (ROC Sphere's annual compliance parts) nobody has set is the same as the page.
    try:
        from backend.modules.people_matrix.permissions.catalog import INCLUDED_PAGE_PARENTS, INHERITED_PERMISSION_FLAGS
        for part,page_flag in INCLUDED_PAGE_PARENTS.items():
            if perms.get(part) is None:
                normalized[part]=bool(normalized.get(INHERITED_PERMISSION_FLAGS.get(part,page_flag)))
    except Exception:
        pass
    d["permissions"]=normalized
    return d

async def _touch_saas_session_if_due(raw_db, session):
    """Refresh SaaS session activity at most once per minute."""
    try:
        session_id = session.get("_id")
        if session_id is None:
            return
        last_seen = session.get("last_seen_at")
        if isinstance(last_seen, str):
            try:
                last_seen = datetime.fromisoformat(last_seen.replace("Z", "+00:00"))
            except Exception:
                last_seen = None
        now = datetime.now(timezone.utc)
        if (
            isinstance(last_seen, datetime)
            and last_seen.tzinfo is None
        ):
            last_seen = last_seen.replace(tzinfo=timezone.utc)
        if (
            isinstance(last_seen, datetime)
            and (now - last_seen).total_seconds() < 60
        ):
            return
        from backend import auth_cache
        if not auth_cache.stamp_due(("session", str(session_id))):
            return
        await raw_db.sessions.update_one(
            {"_id": session_id},
            {"$set": {"last_seen_at": now}},
        )
        session["last_seen_at"] = now
    except Exception:
        logger.warning("SaaS session heartbeat update skipped.", exc_info=True)


async def _get_saas_session_user(token: str):
    """Resolve an opaque SaaS session token, Platform Owner sessions included."""
    from backend.platform_owner_sessions import owner_aware_saas_session_user
    return await owner_aware_saas_session_user(token)


async def _licensee_saas_session_user(token: str):
    """Resolve the opaque SaaS session token created by saas-auth-runtime.cjs.

    Licensee path; owner sessions are handled first by
    platform_owner_sessions.owner_aware_saas_session_user."""
    if not token or not MONGO_URL:
        return None
    try:
        import hashlib
        token_hash=hashlib.sha256(token.encode("utf-8")).hexdigest()
        raw_db = globals().get("_raw_db", db)
        session=await raw_db.sessions.find_one({
            "token_hash": token_hash,
            "$or": [
                {"status": "active"},
                {"status": {"$exists": False}},
            ],
            "expires_at": {"$gt": datetime.now(timezone.utc)},
        })
        if not session:
            return None
        user_id=session.get("user_id")
        user=None
        if user_id is not None:
            try:
                oid=user_id if isinstance(user_id,ObjectId) else ObjectId(str(user_id))
                user=await raw_db.users.find_one({"_id": oid, "status": "active"})
            except Exception:
                user=await raw_db.users.find_one({"id": str(user_id), "status": "active"})
        if not user:
            return None

        try:
            from backend.identity_hierarchy import enrich_user_identity
            user = await enrich_user_identity(raw_db, user)
        except Exception as identity_err:
            logger.warning("SaaS session identity hydration warning: %s", identity_err)

        # The platform owner is not a commercial tenant: they have no
        # company_id by design and must not be forced through the
        # company/subscription checks below (that path is only for
        # licensed customer users). Mirrors the same exemption already
        # applied in _create_saas_session() at login time.
        if is_platform_owner(user):
            await _touch_saas_session_if_due(raw_db, session)
            user_data={k:v for k,v in user.items() if k != "_id"}
            # Prefer the stable public application ID. Mongo's ObjectId is an
            # internal storage key and does not match created_by/user_id links.
            user_data["id"]=str(user.get("id") or user.get("_id"))
            user_data["company_id"]=None
            user_data["company_name"]=None
            user_data=_normalize_permissions(user_data)
            return User(**user_data)

        user_company_id = str(user.get("company_id") or "").strip()
        session_company_id = str(session.get("company_id") or "").strip()
        # A persisted session must remain bound to the same tenant as the user.
        if user_company_id and session_company_id and user_company_id != session_company_id:
            logger.warning("Rejecting SaaS session with user/company mismatch for user %s.", user_id)
            return None
        company_id = user_company_id or session_company_id
        if not company_id:
            return None
        company=await raw_db.companies.find_one({"id": company_id, "status": "active"})
        if not company:
            company=await raw_db.companies.find_one({"_id": company_id, "status": "active"})
        if not company:
            try:
                company=await raw_db.companies.find_one({"_id": ObjectId(str(company_id)), "status": "active"})
            except Exception:
                pass
        if not company:
            return None

        # Commercial license is authoritative for commercial SaaS sessions.
        # This also lets license edits propagate through /auth/me without
        # relying on stale stored user permissions.
        license_id = str(user.get("license_id") or company.get("license_id") or "").strip()
        customer_id = str(
            user.get("commercial_customer_id")
            or company.get("commercial_customer_id")
            or ""
        ).strip()
        refs = []
        if license_id:
            refs.append({"id": license_id})
        if customer_id:
            refs.append({"customer_id": customer_id})
        refs.append({"company_id": str(company.get("id") or company_id)})

        commercial_license = await raw_db.commercial_licenses.find_one(
            {"$or": refs, "status": {"$in": ["active", "trial"]}},
            {"_id": 0},
            sort=[("issued_at", -1)],
        )

        if commercial_license:
            expires_at = commercial_license.get("expires_at")
            if expires_at:
                if isinstance(expires_at, str):
                    try:
                        expires_at=datetime.fromisoformat(expires_at.replace("Z","+00:00"))
                    except Exception:
                        expires_at=None
                if expires_at:
                    if expires_at.tzinfo is None:
                        expires_at=expires_at.replace(tzinfo=timezone.utc)
                    if expires_at <= datetime.now(timezone.utc):
                        return None
        else:
            # Legacy non-commercial tenants can still use the old subscription
            # collection. Do not require it for a valid commercial license.
            subscription=await raw_db.subscriptions.find_one({"company_id": company_id})
            if not subscription:
                try:
                    subscription=await raw_db.subscriptions.find_one({"company_id": ObjectId(str(company_id))})
                except Exception:
                    pass
            if not subscription or subscription.get("status") not in ("trial", "active"):
                return None
            expires_at=subscription.get("expires_at")
            if expires_at:
                if isinstance(expires_at, str):
                    try:
                        expires_at=datetime.fromisoformat(expires_at.replace("Z","+00:00"))
                    except Exception:
                        expires_at=None
                if expires_at:
                    if expires_at.tzinfo is None:
                        expires_at=expires_at.replace(tzinfo=timezone.utc)
                    if expires_at <= datetime.now(timezone.utc):
                        return None

        await _touch_saas_session_if_due(raw_db, session)
        user_data={k:v for k,v in user.items() if k != "_id"}
        user_data["id"]=str(user.get("_id") or user.get("id"))
        user_data["company_id"]=str(company_id)
        user_data["company_name"]=company.get("name")
        if commercial_license:
            user_data["commercial_customer_id"] = commercial_license.get("customer_id") or customer_id or user_data.get("commercial_customer_id")
            user_data["license_id"] = commercial_license.get("id")
            user_data["license_key"] = commercial_license.get("license_key")
            user_data["licensed_modules"] = list(commercial_license.get("modules") or commercial_license.get("licensed_modules") or [])
            user_data["selected_features"] = commercial_license.get("selected_features") or {}
            try:
                from backend.commercial_licensee_admin import get_all_admin_permissions, get_tenant_user_permissions
                if str(user_data.get("role") or "").strip().lower() == "admin":
                    user_data["permissions"] = get_all_admin_permissions(commercial_license)
                else:
                    user_data["permissions"] = get_tenant_user_permissions(
                        None,
                        commercial_license,
                        str(user_data.get("role") or "staff"),
                        user_data.get("permissions") or {},
                    )
            except Exception:
                user_data=_normalize_permissions(user_data)
        else:
            user_data=_normalize_permissions(user_data)
        return User(**user_data)
    except Exception as error:
        logger.exception("SaaS session resolution failed: %s", error)
        return None

async def _resolve_licensed_company_id(user):
    """Resolve a missing operational company for a legacy licensed account.

    Commercial licensees can own company/user master records through
    commercial_customer_id or license_id even when an older user record has
    no company_id. Only a positively linked, unique company is accepted; this
    never guesses across tenants.
    """
    customer_id=str(getattr(user,"commercial_customer_id","") or "").strip()
    license_id=str(getattr(user,"license_id","") or "").strip()
    if not customer_id and not license_id:
        return None
    raw_db=globals().get("_raw_db",db)
    clauses=[]
    if license_id: clauses.append({"license_id":license_id})
    if customer_id: clauses.append({"commercial_customer_id":customer_id})
    if not clauses:return None
    rows=await raw_db.companies.find({"$or":clauses}).limit(2).to_list(2)
    if len(rows)!=1:return None
    company=rows[0]
    company_id=str(company.get("id") or company.get("_id") or "").strip()
    return company_id or None

def _workspace_name_key(value: Any) -> str:
    """Normalize common UK/Indian legal suffix spellings for explicit config matching."""
    import re
    tokens = re.sub(r"[^a-z0-9]+", " ", str(value or "").strip().lower()).split()
    aliases = {"private": "pvt", "p": "pvt", "limited": "ltd"}
    return " ".join(aliases.get(token, token) for token in tokens)


async def _owner_operational_companies(user) -> List[Dict[str, Any]]:
    """Resolve owner-eligible companies using the same isolation policy as Master Data."""
    from backend import quotations
    return await quotations._platform_owner_operational_companies(user)


async def _canonicalize_platform_owner_company(user):
    """Cached for 30 s per owner identity (cleared on user/company/licence writes); see _canonicalize_uncached."""
    if not is_platform_owner(user):
        set_platform_owner_company_ids([])
        set_platform_owner_company_aliases({})
        return user
    import json as _json
    from backend import auth_cache as _auth_cache
    key = ("owner_canonical", _json.dumps(user.model_dump(), sort_keys=True, default=str))

    async def compute():
        resolved = await _canonicalize_uncached(user)
        return {"user": resolved.model_dump(), "ids": sorted(platform_owner_company_ids()),
                "aliases": dict(platform_owner_company_aliases())}

    out = await _auth_cache.cached(key, 30.0, compute)
    # Re-establish this request's owner allow-list from the (verified) result.
    set_platform_owner_company_ids(out["ids"])
    set_platform_owner_company_aliases(out["aliases"])
    return User.model_validate(out["user"])


async def _canonicalize_uncached(user):
    """Resolve the canonical owner workspace and establish a request-local owner allow-list.

    Selection precedence: explicitly configured workspace ID/name, a unique
    marked workspace, the existing authenticated company when it is owner-owned,
    or the sole owner-owned company. We never select a licensee company or guess
    between multiple owner companies.
    """
    if not is_platform_owner(user):
        set_platform_owner_company_ids([])
        set_platform_owner_company_aliases({})
        return user

    raw_db = globals().get("_raw_db", db)
    current_id = str(getattr(user, "company_id", "") or "").strip()
    configured_id = str(os.getenv("PLATFORM_OWNER_WORKSPACE_ID") or "").strip()
    configured_name = str(os.getenv("PLATFORM_OWNER_WORKSPACE_NAME") or "").strip()
    configured_legacy_ids = {
        value.strip()
        for value in str(os.getenv("PLATFORM_OWNER_LEGACY_COMPANY_IDS") or "").split(",")
        if value.strip()
    }

    try:
        companies = await _owner_operational_companies(user)
    except Exception:
        logger.exception("Could not resolve Platform Owner operational companies")
        companies = []

    company_by_id = {
        str(row.get("id") or "").strip(): row
        for row in companies
        if str(row.get("id") or "").strip()
    }

    # When the general owner-company selector filters out the explicitly
    # configured workspace, re-verify that exact workspace from the raw registry.
    # The original implementation required its creator ID to equal the *current
    # session user's* ID. That fails for legacy owner sessions whose account ID
    # differs from the owner account that created the workspace. Instead verify
    # the creator as an independent Platform Owner identity, then enforce every
    # company/license marker before admitting the single configured target.
    if configured_id and configured_id not in company_by_id:
        try:
            candidate = await raw_db.companies.find_one(
                {
                    "id": configured_id,
                    "is_platform_owner_workspace": True,
                    "status": {"$nin": ["deleted", "inactive", "disabled"]},
                },
                {"_id": 0},
            )
            if candidate:
                configured_name_matches = (
                    not configured_name
                    or _workspace_name_key(candidate.get("name")) == _workspace_name_key(configured_name)
                )
                creator_candidates = [
                    str(candidate.get("created_by") or "").strip(),
                    str(candidate.get("owner_user_id") or "").strip(),
                ]
                creator_is_owner = False
                for creator_id in dict.fromkeys(value for value in creator_candidates if value):
                    creator = await raw_db.users.find_one(
                        {"id": creator_id},
                        {
                            "_id": 1, "id": 1, "email": 1, "role": 1, "company_id": 1,
                            "is_platform_owner": 1, "isPlatformOwner": 1,
                            "identity_type": 1, "licensee_uid": 1,
                            "commercial_customer_id": 1, "license_id": 1,
                            "platform_owner_uid": 1, "identity_org_uid": 1, "user_uid": 1,
                        },
                    )
                    if not creator:
                        try:
                            creator = await raw_db.users.find_one(
                                {"_id": ObjectId(creator_id)},
                                {
                                    "_id": 1, "id": 1, "email": 1, "role": 1, "company_id": 1,
                                    "is_platform_owner": 1, "isPlatformOwner": 1,
                                    "identity_type": 1, "licensee_uid": 1,
                                    "commercial_customer_id": 1, "license_id": 1,
                                    "platform_owner_uid": 1, "identity_org_uid": 1, "user_uid": 1,
                                },
                            )
                        except Exception:
                            creator = None
                    if creator and is_platform_owner(creator):
                        creator_is_owner = True
                        break

                source = str(candidate.get("source") or "").strip().lower()
                customer_id = str(candidate.get("commercial_customer_id") or "").strip()
                license_id = str(candidate.get("license_id") or "").strip()
                license_ref = await raw_db.commercial_licenses.find_one(
                    {
                        "$or": [
                            {"id": configured_id},
                            {"company_id": configured_id},
                            {"customer_id": configured_id},
                            {"id": license_id} if license_id else {"id": "__no_license__"},
                            {"customer_id": customer_id} if customer_id else {"customer_id": "__no_customer__"},
                        ]
                    },
                    {"_id": 0, "id": 1},
                )
                source_is_commercial = source in {
                    "commercial-license", "commercial", "license", "commercial-customer"
                }
                owner_markers_only = (
                    customer_id in {"", "platform-owner"}
                    and license_id in {"", "platform-owner-license"}
                )

                # Some historical rows were incorrectly stamped with a
                # licensee's customer/license IDs even though this exact row is
                # an explicitly marked Platform Owner workspace created by the
                # verified Platform Owner. Never clear the markers based on the
                # name alone: require a separate, non-owner company record that
                # proves the same customer/license exists independently.
                separate_licensee_counterpart = None
                if not owner_markers_only or license_ref:
                    counterpart_clauses = []
                    if customer_id:
                        counterpart_clauses.extend([
                            {"id": customer_id},
                            {"commercial_customer_id": customer_id},
                        ])
                    if license_id:
                        counterpart_clauses.append({"license_id": license_id})
                    if counterpart_clauses:
                        separate_licensee_counterpart = await raw_db.companies.find_one(
                            {
                                "$and": [
                                    {"id": {"$ne": configured_id}},
                                    {"is_platform_owner_workspace": {"$ne": True}},
                                    {"$or": counterpart_clauses},
                                ]
                            },
                            {"_id": 0, "id": 1, "source": 1, "commercial_customer_id": 1, "license_id": 1},
                        )

                verified_duplicated_markers = bool(
                    candidate.get("is_platform_owner_workspace") is True
                    and separate_licensee_counterpart
                )
                if (
                    configured_name_matches
                    and creator_is_owner
                    and not source_is_commercial
                    and (
                        (owner_markers_only and not license_ref)
                        or verified_duplicated_markers
                    )
                ):
                    companies = [*companies, candidate]
                    company_by_id[configured_id] = candidate
                    logger.warning(
                        "Recovered configured Platform Owner workspace after verifying owner creator and independent licensee counterpart; company_id=%s",
                        configured_id,
                    )
                else:
                    logger.error(
                        "Configured Platform Owner workspace failed creator/name/license checks; not adding it to owner scope"
                    )
        except Exception:
            logger.exception("Could not recover configured Platform Owner workspace from raw company registry")

    allowed_ids = set(company_by_id)
    if not allowed_ids:
        # TEMPORARY DIAGNOSTIC - remove once the empty owner allow-list is fixed.
        # Logs (at most once a minute) what the registry looks like so the cause
        # of "owner_company_ids=[]" is visible in the Render log.
        import time as _time
        _now = _time.time()
        if _now - getattr(_canonicalize_platform_owner_company, "_diag_ts", 0.0) > 60:
            _canonicalize_platform_owner_company._diag_ts = _now
            try:
                _diag_companies = await raw_db.companies.find(
                    {},
                    {"_id": 0, "id": 1, "name": 1, "source": 1, "status": 1,
                     "commercial_customer_id": 1, "license_id": 1, "created_by": 1,
                     "is_platform_owner_workspace": 1},
                ).to_list(25)
                _diag_licenses = await raw_db.commercial_licenses.find(
                    {}, {"_id": 0, "id": 1, "customer_id": 1, "company_id": 1, "status": 1},
                ).to_list(25)
                logger.warning(
                    "OWNER-SCOPE-DIAG empty owner allow-list: user_id=%s session_company_id=%s "
                    "configured_id=%s configured_name=%s eligible_from_helper=%s "
                    "registry_companies=%s licenses=%s",
                    str(getattr(user, "id", "") or ""), current_id or "<missing>",
                    configured_id or "<unset>", configured_name or "<unset>",
                    len(companies), _diag_companies, _diag_licenses,
                )
            except Exception:
                logger.exception("OWNER-SCOPE-DIAG failed")
    set_platform_owner_company_ids(allowed_ids)
    selected = None
    configured_id_unresolved = bool(configured_id and configured_id not in company_by_id)

    if configured_id:
        selected = company_by_id.get(configured_id)
        # Defer reporting a stale configured ID until after trying the verified
        # configured name/current company fallback. Render can retain an old
        # platform-owner-* ID after the actual owner workspace has a real
        # company UUID; the owner must not lose Finix access solely because
        # that deployment setting is stale.

    if selected is None and configured_name:
        name_key = _workspace_name_key(configured_name)
        matches = [
            row for row in companies
            if name_key and _workspace_name_key(row.get("name")) == name_key
        ]
        if len(matches) == 1:
            selected = matches[0]
        elif len(matches) > 1:
            logger.error("PLATFORM_OWNER_WORKSPACE_NAME matches multiple owner companies; refusing to guess")
        else:
            logger.error(
                "PLATFORM_OWNER_WORKSPACE_NAME did not match any eligible Platform Owner company"
            )

    if selected is None:
        marked = [
            row for row in companies
            if row.get("is_platform_owner_workspace") is True
            and str(row.get("status") or "").strip().lower() not in {"deleted", "inactive", "disabled"}
        ]
        if len(marked) == 1:
            selected = marked[0]
        elif len(marked) > 1:
            current_marked = [row for row in marked if str(row.get("id") or "").strip() == current_id]
            if len(current_marked) == 1:
                selected = current_marked[0]
            else:
                logger.error("Multiple active Platform Owner workspaces; refusing to guess")

    if selected is None and current_id in company_by_id:
        selected = company_by_id[current_id]
    if selected is None and len(companies) == 1:
        selected = companies[0]

    logger.info(
        "Platform Owner company scope resolved: user_id=%s current_company_id=%s eligible_company_ids=%s canonical_company_id=%s configured_name=%s",
        str(getattr(user, "id", "") or ""),
        current_id or "<missing>",
        sorted(allowed_ids),
        str((selected or {}).get("id") or "<unresolved>"),
        configured_name or "<unset>",
    )

    if not selected:
        return user

    canonical_id = str(selected.get("id") or "").strip()
    canonical_name = str(selected.get("name") or "").strip()
    if not canonical_id:
        return user

    # A legacy owner account may still send its previous company_id from an
    # old login/JWT or another open browser tab. Alias it only if the ID is
    # absent from BOTH the company registry and commercial license registry.
    # If it names a real company/license/customer (especially a licensee), do
    # not translate it and preserve the 403 isolation boundary.
    verified_aliases = {}
    alias_candidates = set(configured_legacy_ids)
    # A stale deployment ID may safely alias to the selected workspace only
    # when its configured legal name exactly matches that independently
    # owner-verified company. The loop below additionally proves the old ID is
    # absent from both the company registry and commercial license registry.
    configured_name_matches_selected = bool(
        configured_id_unresolved
        and configured_name
        and _workspace_name_key(configured_name) == _workspace_name_key(canonical_name)
    )
    if configured_name_matches_selected:
        alias_candidates.add(configured_id)
    if current_id and current_id != canonical_id:
        alias_candidates.add(current_id)
    for legacy_id in sorted(alias_candidates):
        if not legacy_id or legacy_id == canonical_id or legacy_id in allowed_ids:
            continue
        try:
            legacy_company = await raw_db.companies.find_one(
                {"id": legacy_id}, {"_id": 0, "id": 1}
            )
            license_reference = await raw_db.commercial_licenses.find_one(
                {"$or": [{"id": legacy_id}, {"company_id": legacy_id}, {"customer_id": legacy_id}]},
                {"_id": 0, "id": 1, "company_id": 1, "customer_id": 1},
            )
            if not legacy_company and not license_reference:
                verified_aliases[legacy_id] = canonical_id
            else:
                logger.warning(
                    "Legacy Platform Owner ID alias rejected because it is still registered: legacy_id=%s",
                    legacy_id,
                )
        except Exception:
            # If the registry cannot prove the stale ID is unowned, keep the
            # strict 403 behavior. Do not guess under a DB failure.
            logger.exception("Could not validate a legacy owner company ID; leaving it unaliased")
    set_platform_owner_company_aliases(verified_aliases)
    if configured_id_unresolved and configured_id:
        if configured_id in verified_aliases:
            # Rate-limit this warning because it is evaluated on every
            # authenticated request. No cross-tenant ID is accepted: the stale
            # configured ID was verified absent from both company/license
            # registries and the target matches the configured owner name.
            import time as _time
            _now = _time.time()
            if _now - getattr(_canonicalize_platform_owner_company, "_stale_config_log_ts", 0.0) > 300:
                _canonicalize_platform_owner_company._stale_config_log_ts = _now
                logger.warning(
                    "PLATFORM_OWNER_WORKSPACE_ID is stale; verified alias maps it to owner company_id=%s. "
                    "Update the Render setting to this canonical ID.",
                    canonical_id,
                )
        else:
            logger.error(
                "PLATFORM_OWNER_WORKSPACE_ID is not an eligible owner company and could not be safely aliased; "
                "the configured workspace ID is not being trusted"
            )

    # Keep exactly one canonical marker among companies this owner is allowed
    # to operate. Do not touch any licensee company record.
    try:
        # Write only when something is actually different (this runs for every owner login check).
        if not (selected.get("is_platform_owner_workspace") is True and str(selected.get("status") or "active") == "active"):
            await raw_db.companies.update_one(
                {"id": canonical_id},
                {"$set": {"is_platform_owner_workspace": True, "status": "active"}},
            )
        other_owner_ids = [value for value in allowed_ids if value != canonical_id
                           and (company_by_id.get(value) or {}).get("is_platform_owner_workspace") is True]
        if other_owner_ids:
            await raw_db.companies.update_many(
                {
                    "id": {"$in": other_owner_ids},
                    "is_platform_owner_workspace": True,
                },
                {"$unset": {"is_platform_owner_workspace": ""}},
            )
    except Exception:
        logger.exception("Could not persist canonical Platform Owner workspace marker")

    user_data = user.model_dump()
    user_data["company_id"] = canonical_id
    if "company_name" in user_data:
        user_data["company_name"] = canonical_name
    if isinstance(user_data.get("company"), dict):
        company_data = dict(user_data["company"])
        company_data.update({"id": canonical_id, "name": canonical_name})
        user_data["company"] = company_data

    try:
        resolved_user = User.model_validate(user_data)
    except Exception:
        logger.exception("Could not apply canonical Platform Owner company identity")
        return user

    user_id = str(getattr(user, "id", "") or "").strip()
    email = str(getattr(user, "email", "") or "").strip().lower()
    if user_id and email and (current_id != canonical_id
                              or str(getattr(user, "company_name", "") or "") not in ("", canonical_name)):
        try:
            await raw_db.users.update_one(
                {"id": user_id, "email": email},
                {"$set": {"company_id": canonical_id, "company_name": canonical_name}},
            )
        except Exception:
            logger.warning("Could not persist canonical owner company_id for user_id=%s", user_id)

    return resolved_user


def _auth_normalise_user(document: dict, user_id: str) -> User:
    data = dict(document or {})
    data.pop("_id", None)
    if not data.get("id"):
        data["id"] = str(user_id)
    for key, value in list(data.items()):
        if value == "":
            data[key] = None
    return User(**_normalize_permissions(data))


@_auth_cache.sign_in_reads
async def get_current_user(credentials=Depends(security)) -> User:
    """Resolve the authenticated user from the raw (unscoped) database.

    This is the innermost authentication step; the tenant, license and
    session guards wrap it (see commercial_tenant_scope and the guards that
    build on it). It must read the raw database because the users collection
    is company-scoped and no company context exists yet.
    (Formerly commercial_auth_bootstrap_compat._raw_get_current_user, which
    replaced this function at import time.)
    """
    unauthorized = HTTPException(
        status_code=401,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    # HTTPBearer(auto_error=False) returns None when the header is absent;
    # that is an ordinary 401, not a 500.
    token = getattr(credentials, "credentials", None)
    if not isinstance(token, str) or not token.strip():
        raise unauthorized
    token = token.strip()

    # Taskosphere Agent device credential (desktop_agent_pairing.py). Resolved
    # to its user, then validated exactly like a JWT user below. Only the
    # agent's own endpoints accept it (device_token_guard middleware).
    device_owner_id = None
    from backend.internal_actor import acting_user

    if acting_user():                      # the server's own call for this person (internal_actor.py)
        device_owner_id = acting_user()
    elif token.startswith("tsa_"):
        from backend.desktop_agent_pairing import device_user_id

        device_owner_id = await device_user_id(token)
        if not device_owner_id:
            raise unauthorized

    # Opaque SaaS session path. Still canonicalise the Platform Owner company
    # so the owner's request-local company allow-list is built.
    saas_user = None if device_owner_id else await _get_saas_session_user(token)
    if saas_user is not None:
        saas_user = await _canonicalize_platform_owner_company(saas_user)
        owner_context = is_platform_owner(saas_user)
        company_id = str(getattr(saas_user, "company_id", "") or "").strip()
        if not company_id:
            raise HTTPException(
                status_code=403,
                detail=(
                    "Platform Owner has no valid operational company context"
                    if owner_context
                    else "Authenticated user is not associated with a company"
                ),
            )
        set_authenticated_company(company_id)
        set_platform_owner(owner_context)
        return saas_user

    if device_owner_id:
        user_id = device_owner_id
    else:
        try:
            payload = jwt.decode(token, JWT_SECRET, algorithms=[ALGORITHM])
            user_id = payload.get("sub")
            if user_id is None:
                raise unauthorized
        except jwt.InvalidTokenError:
            raise unauthorized

    raw_db = globals().get("_raw_db", db)
    user_query = {"id": user_id}
    if ObjectId.is_valid(str(user_id)):
        user_query = {"$or": [{"id": str(user_id)}, {"_id": ObjectId(str(user_id))}]}

    # Not `db`: its users collection needs an authenticated company id.
    from backend import auth_cache as _auth_cache
    document = await _auth_cache.cached(("user_doc", str(user_id)), 20.0, lambda: raw_db.users.find_one(user_query))
    if document is None:
        raise HTTPException(status_code=401, detail="User not found")
    if device_owner_id and (document.get("is_active") is False
                            or str(document.get("status") or "active").lower() in {"inactive", "deleted", "disabled", "suspended"}):
        raise unauthorized

    user = _auth_normalise_user(document, str(user_id))
    if is_platform_owner(user):
        user = await _canonicalize_platform_owner_company(user)
        company_id = str(getattr(user, "company_id", "") or "").strip()
        if not company_id:
            raise HTTPException(status_code=403, detail="Platform Owner has no valid operational company context")
        set_authenticated_company(company_id)
        set_platform_owner(True)
        return user

    company_id = str(getattr(user, "company_id", "") or "").strip()
    if not company_id:
        company_id = await _resolve_licensed_company_id(user) or ""
    if not company_id:
        raise HTTPException(status_code=403, detail="Authenticated user is not associated with a company")

    data = user.model_dump()
    data["company_id"] = company_id
    user = User.model_validate(data)
    # Clear any inherited Platform Owner company/alias scope for non-owners.
    user = await _canonicalize_platform_owner_company(user)
    set_authenticated_company(str(getattr(user, "company_id", "") or company_id))
    set_platform_owner(False)
    return user


# get_current_user is later replaced on this module by the guards that wrap it
# (tenant scope, license, control plane, session). This name always refers to
# the innermost step itself.
resolve_token_user = get_current_user



def _commercial_permission_allows(user, permission):
    """Return whether the active commercial license grants this permission.

    Platform Owner/internal accounts are unaffected. For commercial tenants,
    the active license's selected_features is the hard ceiling, including for
    tenant administrators. Permissions outside the commercial catalog remain
    governed by the normal role/permission system.
    """
    if not user or is_platform_owner(user):
        return True

    commercial = bool(
        getattr(user, "license_id", None)
        or getattr(user, "commercial_customer_id", None)
        or getattr(user, "licensed_modules", None)
    )
    if not commercial:
        return True

    try:
        from backend.modules.people_matrix.permissions.catalog import MODULE_HIERARCHY
    except Exception:
        return True

    legacy = {
        "can_manage_invoices": "can_view_sale",
        "can_view_clients": "can_view_all_clients",
        "can_create_quotations": "can_create_quotations",
    }
    flag = legacy.get(permission, permission)

    module_id = None
    for candidate_id, module in MODULE_HIERARCHY.items():
        if module.get("flag") == flag:
            module_id = candidate_id
            break
        if any(page.get("flag") == flag for page in module.get("pages", []) or []):
            module_id = candidate_id
            break

    if not module_id or module_id == "admin":
        return True

    aliases = {
        "taskosphere": {"taskosphere", "tasks"},
        "finix": {"finix", "invoicing", "accounting"},
        "compliance": {"compliance"},
        "records": {"records"},
        "proposals": {"proposals", "client_proposals", "client-proposals", "leadsense"},
        "people_matrix": {"people_matrix", "people-matrix", "hrms", "peoplematrix"},
        "aiweave": {"aiweave", "ai-weave"},
    }

    licensed = set()
    for raw in getattr(user, "licensed_modules", []) or []:
        key = str(raw or "").strip().lower().replace("-", "_")
        for canonical, accepted in aliases.items():
            if key == canonical or key in {str(a).replace("-", "_") for a in accepted}:
                licensed.add(canonical)
                break

    if module_id not in licensed:
        return False

    # Pages that come with the module (e.g. Taskosphere → Activity Tracker) are never on the licence's page list.
    if any(page.get("flag") == flag and page.get("included") for page in MODULE_HIERARCHY[module_id].get("pages", []) or []):
        return True

    raw = getattr(user, "selected_features", {}) or {}
    if not isinstance(raw, dict):
        return False

    values = raw.get(module_id)
    if values is None:
        accepted = {str(a).replace("-", "_") for a in aliases.get(module_id, {module_id})}
        for raw_key, candidate in raw.items():
            if str(raw_key or "").strip().lower().replace("-", "_") in accepted:
                values = candidate
                break

    if not isinstance(values, (list, tuple, set)):
        return False

    selected = {str(v or "").strip() for v in values}
    if flag == MODULE_HIERARCHY[module_id].get("flag"):
        return bool(selected)

    return flag in selected


def check_permission(required_permission):
    async def checker(current_user=Depends(get_current_user)):
        if not _commercial_permission_allows(current_user, required_permission):
            raise HTTPException(status_code=403, detail=f"Commercial license does not include: {required_permission}")
        if current_user.role=="admin" or _get_perm(current_user,required_permission,False):return current_user
        raise HTTPException(status_code=403,detail=f"Required permission: {required_permission}")
    return checker
def require_admin():
    async def checker(current_user=Depends(get_current_user)):
        if current_user.role!="admin":raise HTTPException(status_code=403,detail="Admin access required")
        return current_user
    return checker
def require_manager_or_admin():
    async def checker(current_user=Depends(get_current_user)):
        if current_user.role not in ["admin","manager"]:raise HTTPException(status_code=403,detail="Manager or Admin access required")
        return current_user
    return checker
def can_view_task(u,t):return u.role=="admin" or _get_perm(u,"can_view_all_tasks") or t.get("assigned_to") in(_get_perm(u,"view_other_tasks",[]) or []) or t.get("assigned_to")==u.id or t.get("created_by")==u.id or u.id in t.get("sub_assignees",[])
def can_edit_task(u,t):return u.role=="admin" or _get_perm(u,"can_edit_tasks") or t.get("created_by")==u.id or t.get("assigned_to")==u.id or u.id in t.get("sub_assignees",[])
def can_delete_task(u,t):return u.role=="admin" or _get_perm(u,"can_delete_tasks") or t.get("created_by")==u.id
def can_view_todo(u,t):return u.role=="admin" or t.get("user_id") in(_get_perm(u,"view_other_todos",[]) or []) or t.get("user_id")==u.id
def can_edit_todo(u,t):return u.role=="admin" or t.get("user_id")==u.id
def client_in_user_departments(u,c):
    """Clients carry a `departments` list; a user sees clients of their own department(s). No department → admin only."""
    cd=c.get("departments") or []
    ud=getattr(u,"departments",None) or []
    return bool(cd) and any(d in ud for d in cd)
def can_view_client(u,c):return u.role=="admin" or _get_perm(u,"can_view_all_clients") or c.get("id") in(_get_perm(u,"assigned_clients",[]) or []) or c.get("assigned_to")==u.id or c.get("created_by")==u.id or any((a or {}).get("user_id")==u.id for a in (c.get("assignments") or [])) or client_in_user_departments(u,c)
def can_edit_client(u,c):return u.role=="admin" or _get_perm(u,"can_edit_clients") or c.get("id") in(_get_perm(u,"assigned_clients",[]) or []) or c.get("assigned_to")==u.id
def can_delete_client(u):return u.role=="admin" or _get_perm(u,"can_edit_clients")
def can_view_report(u,target):return u.role=="admin" or _get_perm(u,"can_view_reports") or target in(_get_perm(u,"view_other_reports",[]) or []) or target==u.id
def can_download_report(u):return u.role=="admin" or _get_perm(u,"can_download_reports")
def can_view_attendance(u,target):return u.role=="admin" or _get_perm(u,"can_view_attendance") or target in(_get_perm(u,"view_other_attendance",[]) or []) or target==u.id
ALL_PEOPLE="*"  # in view_other_activity: "everyone in the firm"
def activity_visible_ids(u):
    """Whose activity (login sessions, desktop agent) this user may see. None = everyone: admins, and users granted
    Team Activity whose admin chose "Everyone". A user granted Team Activity otherwise sees themselves plus the
    people their admin picked (view_other_activity); anyone else only themselves."""
    if u.role=="admin":return None
    own=str(u.id)
    if _get_perm(u,"can_view_staff_activity",False) is not True:return [own]
    others=[str(x) for x in(_get_perm(u,"view_other_activity",[]) or []) if x]
    if ALL_PEOPLE in others:return None
    return sorted({own,*others})
def can_view_activity(u,target):
    ids=activity_visible_ids(u);return ids is None or str(target) in ids
def can_view_lead(u,l):return u.role=="admin" or _get_perm(u,"can_view_all_leads") or l.get("assigned_to")==u.id or l.get("created_by")==u.id
def can_edit_lead(u,l):return u.role=="admin" or l.get("assigned_to")==u.id or l.get("created_by")==u.id
def can_delete_lead(u):return u.role=="admin" or _get_perm(u,"can_manage_users")
def can_manage_user(u):return u.role=="admin" or _get_perm(u,"can_manage_users")
def build_task_query(u,department_user_ids=None):
    if u.role=="admin" or _get_perm(u,"can_view_all_tasks"):return {}
    ors=[{"assigned_to":u.id},{"created_by":u.id},{"sub_assignees":u.id}];view=_get_perm(u,"view_other_tasks",[]) or []
    if u.role=="manager" and department_user_ids:ors +=[{"assigned_to":{"$in":department_user_ids}},{"created_by":{"$in":department_user_ids}}]
    if view:ors.append({"assigned_to":{"$in":view}})
    return {"$or":ors}
def build_todo_query(u,target_user_id=None,department_user_ids=None):
    if u.role=="admin":return {"user_id":target_user_id} if target_user_id else {}
    if target_user_id:
        if target_user_id!=u.id and target_user_id not in(_get_perm(u,"view_other_todos",[]) or []) and not(u.role=="manager" and target_user_id in(department_user_ids or [])):raise HTTPException(status_code=403,detail="You do not have access to this user's todos")
        return {"user_id":target_user_id}
    ors=[{"user_id":u.id}];view=_get_perm(u,"view_other_todos",[]) or []
    if u.role=="manager" and department_user_ids:ors.append({"user_id":{"$in":department_user_ids}})
    if view:ors.append({"user_id":{"$in":view}})
    return {"$or":ors}
def build_client_query(u):
    if u.role=="admin" or _get_perm(u,"can_view_all_clients"):return {}
    ors=[{"assigned_to":u.id}];assigned=_get_perm(u,"assigned_clients",[]) or []
    if assigned:ors.append({"id":{"$in":assigned}})
    return {"$or":ors}
def build_attendance_query(u,target_user_id=None,department_user_ids=None):
    if u.role=="admin":return {"user_id":target_user_id} if target_user_id else {}
    if target_user_id:
        if not can_view_attendance(u,target_user_id) and not(u.role=="manager" and target_user_id in(department_user_ids or [])):raise HTTPException(status_code=403,detail="You do not have access to this user's attendance")
        return {"user_id":target_user_id}
    if _get_perm(u,"can_view_attendance"):
        if u.role=="manager" and department_user_ids:return {"user_id":{"$in":[u.id]+department_user_ids}}
        return {}
    ids=[u.id]+(_get_perm(u,"view_other_attendance",[]) or []);return {"user_id":{"$in":ids}} if len(ids)>1 else {"user_id":u.id}
def build_report_query(u,target_user_id=None):
    resolved=target_user_id or u.id
    if not can_view_report(u,resolved):raise HTTPException(status_code=403,detail="You do not have permission to view this report")
    return resolved
async def get_same_department_user_ids(user_id,include_managers=False):
    user=await db.users.find_one({"id":user_id})
    if not user or not user.get("departments"):return []
    roles=["staff"] if not include_managers else ["staff","manager"]
    rows=await db.users.find({"departments":{"$in":user["departments"]},"id":{"$ne":user_id},"role":{"$in":roles}},{"_id":0,"id":1}).to_list(500);return [u["id"] for u in rows]
async def get_team_user_ids(manager_id):
    """A manager's team: active users in the manager's department(s) plus anyone granted via cross visibility."""
    me=await db.users.find_one({"id":manager_id},{"_id":0,"departments":1})
    ids=set(await get_cross_visibility_union(manager_id))
    depts=[d for d in ((me or {}).get("departments") or []) if d]
    if depts:
        async for row in db.users.find({"departments":{"$in":depts},"id":{"$ne":manager_id}},{"_id":0,"id":1}):
            if row.get("id"):ids.add(row["id"])
    ids.discard(manager_id);return list(ids)
async def get_cross_visibility_union(user_id):
    user=await db.users.find_one({"id":user_id})
    if not user:return []
    perms=user.get("permissions",{}) or {};ids=set()
    for key in("view_other_tasks","view_other_attendance","view_other_visits","view_other_todos","view_other_reports","view_other_activity"):
        value=perms.get(key) or []
        if isinstance(value,list):ids.update(value)
    ids.discard(user_id);return list(ids)
def check_department_data_access(u,r,dept_user_ids):
    if u.role=="admin":return True
    rd=r.get("department") or r.get("departments")
    if rd:
        ud=u.departments or []
        if isinstance(rd,list):
            if not any(x in ud for x in rd):return False
        elif rd not in ud:return False
    owner=r.get("user_id") or r.get("assigned_to") or r.get("created_by");return owner==u.id or(u.role=="manager" and owner in dept_user_ids)
async def verify_record_access(current_user,record_owner_id):
    if current_user.role=="admin" or record_owner_id==current_user.id:return True
    raise HTTPException(status_code=403,detail="You do not have access to this resource")
async def verify_client_access(current_user,client):
    if can_view_client(current_user,client):return True
    raise HTTPException(status_code=403,detail="You do not have permission to access this client")
async def verify_activity_access(current_user,activity_user_id):
    if can_view_activity(current_user,activity_user_id):return True
    raise HTTPException(status_code=403,detail="You are not allowed to view this activity")
MODULE_ACTION_MAP={"tasks.view":"can_view_tasks","tasks.create":"can_edit_tasks","tasks.edit":"can_edit_tasks","tasks.delete":"can_delete_tasks","clients.view":"can_view_clients","clients.create":"can_edit_clients","clients.edit":"can_edit_clients","clients.delete":"can_delete_data","leads.view":"can_view_all_leads","leads.create":"can_view_all_leads","leads.edit":"can_view_all_leads","leads.delete":"can_manage_users","quotations.view":"can_create_quotations","quotations.create":"can_create_quotations","quotations.edit":"can_create_quotations","quotations.delete":"can_create_quotations","invoicing.view":"can_manage_invoices","invoicing.create":"can_manage_invoices","invoicing.edit":"can_manage_invoices","invoicing.delete":"can_manage_invoices","password_vault.view":"can_view_passwords","password_vault.create":"can_edit_passwords","password_vault.edit":"can_edit_passwords","password_vault.delete":"can_edit_passwords","password_reset.view":"can_reset_client_passwords","password_reset.create":"can_reset_client_passwords","password_reset.edit":"can_reset_client_passwords","password_reset.export":"can_reset_client_passwords","dsc_register.view":"can_view_all_dsc","dsc_register.create":"can_edit_dsc","dsc_register.edit":"can_edit_dsc","dsc_register.delete":"can_edit_dsc","document_register.view":"can_view_documents","document_register.create":"can_edit_documents","document_register.edit":"can_edit_documents","document_register.delete":"can_edit_documents","users.view":"can_view_user_page","users.create":"can_manage_users","users.edit":"can_edit_users","users.delete":"can_manage_users","task_audit_log.view":"can_view_audit_logs","email_accounts.view":"can_connect_email","email_accounts.create":"can_connect_email","email_accounts.edit":"can_connect_email","email_accounts.delete":"can_connect_email","general_settings.view":"can_manage_settings","general_settings.update":"can_manage_settings","attendance.view":"can_view_attendance","attendance.create":"can_view_attendance","reports.view":"can_view_reports","reports.download":"can_download_reports","compliance.view":"can_view_compliance","compliance.create":"can_manage_compliance","compliance.edit":"can_manage_compliance","compliance.delete":"can_manage_compliance","salary_slips.view":"can_view_salary_slips","salary_slips.create":"can_manage_salary_slips","salary_slips.edit":"can_manage_salary_slips","salary_slips.delete":"can_manage_salary_slips","roc_sphere.view":"can_view_roc_sphere","roc_sphere.create":"can_manage_roc_sphere","roc_sphere.edit":"can_manage_roc_sphere","roc_sphere.delete":"can_manage_roc_sphere"}
def _has_commercial_context_page_access(user):
    """Whether a commercial user can use shared client data through a licensed page."""
    if not user or is_platform_owner(user):
        return False
    commercial = bool(
        getattr(user, "license_id", None)
        or getattr(user, "commercial_customer_id", None)
        or getattr(user, "licensed_modules", None)
    )
    if not commercial:
        return False
    try:
        from backend.modules.people_matrix.permissions.catalog import MODULE_HIERARCHY
    except Exception:
        return False
    is_admin = str(getattr(getattr(user, "role", None), "value", getattr(user, "role", ""))).lower() == "admin"
    for module_id, module_def in MODULE_HIERARCHY.items():
        if module_id == "admin":
            continue
        for page in module_def.get("pages", []) or []:
            flag = str(page.get("flag") or "").strip()
            if not flag or not _commercial_permission_allows(user, flag):
                continue
            if is_admin or _get_perm(user, flag, False):
                return True
    return False


def check_module_permission(module,action):
    key=f"{module}.{action}";flag=MODULE_ACTION_MAP.get(key)
    async def checker(current_user=Depends(get_current_user)):
        if flag is None:raise HTTPException(status_code=403,detail=f"No permission mapping found for {module}.{action}")
        # A client's master record can be needed inside a licensed Finix,
        # Compliance or LeadSense workflow. For read-only client lookups, allow
        # access when the tenant/user has at least one selected licensed page;
        # the endpoint still enforces tenant and per-user client visibility.
        if module == "clients" and action == "view" and _has_commercial_context_page_access(current_user):
            return current_user
        if not _commercial_permission_allows(current_user, flag):
            raise HTTPException(status_code=403,detail=f"Commercial license does not include: {module}.{action}")
        # Finix edit/delete must be granted explicitly in Permission Matrix.
        # Keep the commercial license check above as the hard entitlement cap.
        if module == "invoicing" and action in {"edit", "delete"}:
            # Admins (owner admin / licensee admin) and Permission-Matrix grants
            # only. Platform Owner staff are not admins for this purpose.
            from backend.finix_action_permissions import has_finix_action_permission
            if has_finix_action_permission(current_user, "can_view_sale", action):
                return current_user
            raise HTTPException(
                status_code=403,
                detail=f"Finix {action} permission required; ask your admin to grant it in Permission Matrix.",
            )
        if current_user.role=="admin":return current_user
        if _get_perm(current_user,flag,False):return current_user
        raise HTTPException(status_code=403,detail=f"Permission required: {module}.{action} (flag: {flag})")
    return checker
def check_record_visibility(user,record,team_ids=None):
    if user.role=="admin":return True
    if record.get("created_by")==user.id or record.get("assigned_to")==user.id or record.get("user_id")==user.id:return True
    return user.role=="manager" and bool(team_ids) and(record.get("assigned_to") in team_ids or record.get("created_by") in team_ids or record.get("user_id") in team_ids)
def assert_record_visibility(user,record,team_ids=None):
    if not check_record_visibility(user,record,team_ids):raise HTTPException(status_code=403,detail="Access denied: record not visible to your account")
def assert_module_permission(user,module,action):
    if user.role=="admin":return
    if module == "clients" and action == "view" and _has_commercial_context_page_access(user):
        return
    flag=MODULE_ACTION_MAP.get(f"{module}.{action}")
    if flag is None:raise HTTPException(status_code=403,detail=f"No permission mapping found for {module}.{action}")
    if not _get_perm(user,flag,False):raise HTTPException(status_code=403,detail=f"Permission required: {module}.{action} (flag: {flag})")
async def create_audit_log(current_user,action,module,record_id,old_data=None,new_data=None):
    log_entry=AuditLog(user_id=current_user.id,user_name=getattr(current_user,"full_name","Unknown"),action=action,module=module,record_id=record_id,old_data=old_data,new_data=new_data);await db.audit_logs.insert_one(log_entry.model_dump())
def get_user_permissions(current_user):
    perms=getattr(current_user,"permissions",None)
    if perms is None:return {}
    if isinstance(perms,dict):return perms
    if hasattr(perms,"model_dump"):return perms.model_dump()
    return {}
async def get_db():yield db
admin_required=require_admin
from backend.auth_cache import ClearingDatabase as _ClearingDatabase
_raw_db=_ClearingDatabase(db)   # writes to users/companies/licences clear the login cache
db=TenantAwareDatabase(_raw_db, mongo_client=client)
