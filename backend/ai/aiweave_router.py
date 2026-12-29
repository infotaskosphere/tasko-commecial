from __future__ import annotations
import asyncio, base64, hashlib, logging, os, re, time, uuid
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional
import httpx
from cryptography.fernet import Fernet, InvalidToken
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from backend.ai.omni import health as model_health
from backend.dependencies import db, get_current_user

logger = logging.getLogger("aiweave")
router = APIRouter(prefix="/aiweave", tags=["AIWeave"])

PROVIDERS = [
    {"id":"openai","name":"OpenAI / ChatGPT","category":"Frontier Commercial","adapter":"openai"},
    {"id":"gemini","name":"Google Gemini","category":"Frontier Commercial","adapter":"gemini"},
    {"id":"claude","name":"Anthropic Claude","category":"Frontier Commercial","adapter":"claude"},
    {"id":"grok","name":"xAI Grok","category":"Frontier Commercial","adapter":"openai"},
    {"id":"kimi","name":"Moonshot AI / Kimi","category":"Frontier Commercial","adapter":"openai"},
    {"id":"deepseek","name":"DeepSeek","category":"Open Weights & Fast Inference","adapter":"openai"},
    {"id":"qwen","name":"Alibaba Qwen","category":"Open Weights & Fast Inference","adapter":"openai"},
    {"id":"mistral","name":"Mistral AI","category":"Open Weights & Fast Inference","adapter":"openai"},
    {"id":"llama","name":"Meta Llama","category":"Open Weights & Fast Inference","adapter":"openai"},
    {"id":"groq","name":"Groq LPU","category":"Open Weights & Fast Inference","adapter":"openai"},
    {"id":"openrouter","name":"OpenRouter","category":"Model Aggregators & Gateways","adapter":"openai"},
    {"id":"together","name":"Together AI","category":"Model Aggregators & Gateways","adapter":"openai"},
    {"id":"ollama","name":"Ollama (Local)","category":"Local Inference","adapter":"ollama","is_local":True},
    {"id":"replit","name":"Replit Agent","category":"Autonomous Agent Platforms","adapter":None},
    {"id":"lovable","name":"Lovable","category":"Autonomous Agent Platforms","adapter":None},
    {"id":"mulerun","name":"MuleRun","category":"Autonomous Agent Platforms","adapter":None},
]
PROVIDER_MAP={p["id"]:p for p in PROVIDERS}
CAPABILITIES={"chat","reasoning","coding","debugging","vision","document_analysis","image_generation","tool_calling","agent_execution","long_context","structured_output"}

# --- Cost-tier aware routing -------------------------------------------------
# "Free" is a property of a specific credential/plan, not of a provider or a
# model - two different accounts on the same provider can be one free and one
# paid. So cost tier is tracked per ACCOUNT ("cost_tier": FREE/PAID/UNKNOWN,
# admin-editable via PATCH /accounts/{id}), and this hint table only supplies
# a sensible *default* the first time a server-managed (ENV) credential is
# discovered. Admins can always override it, and it is never used to make a
# provider unreachable - it only changes attempt ORDER when costPolicy is
# FREE_FIRST, so every free token available across every connected provider
# is used before a single paid request is ever sent.
COST_TIERS = {"FREE", "PAID", "UNKNOWN"}
TYPICAL_FREE_TIER_HINT = {
    "gemini": "FREE",      # Google AI Studio keys ship with a free daily quota
    "groq": "FREE",        # Groq's hosted API is currently free to use
    "ollama": "FREE",      # local inference has no per-token provider cost
    "openrouter": "UNKNOWN",  # some individual models are free, the account itself may be billed
    "together": "UNKNOWN", "deepseek": "UNKNOWN", "qwen": "UNKNOWN", "mistral": "UNKNOWN", "kimi": "UNKNOWN",
    "openai": "PAID", "claude": "PAID", "grok": "PAID",
}
def cost_rank(a):
    return {"FREE":0,"UNKNOWN":1,"PAID":2}.get(str(a.get("cost_tier") or "UNKNOWN").upper(),1)
def today(): return datetime.now(timezone.utc).strftime("%Y-%m-%d")
def this_month(): return datetime.now(timezone.utc).strftime("%Y-%m")
def next_utc_midnight_iso():
    n=datetime.now(timezone.utc)
    return (n+timedelta(days=1)).replace(hour=0,minute=0,second=0,microsecond=0).isoformat()
def window_usage(a):
    """Daily/monthly counters are only valid for the current window; a stale
    reset marker means the window already rolled over and usage is 0, so an
    exhausted free account automatically becomes eligible again without a
    background cron job."""
    d = int(a.get("daily_usage_tokens",0) or 0) if a.get("daily_reset_at")==today() else 0
    dr = int(a.get("daily_requests",0) or 0) if a.get("daily_reset_at")==today() else 0
    m = int(a.get("monthly_usage_tokens",0) or 0) if a.get("monthly_reset_at")==this_month() else 0
    mr = int(a.get("monthly_requests",0) or 0) if a.get("monthly_reset_at")==this_month() else 0
    return d,dr,m,mr
def quota_available(a):
    cd=a.get("cooldown_until")
    if cd:
        try:
            if datetime.fromisoformat(cd)>datetime.now(timezone.utc):return False
        except Exception:pass
    d,_,m,_=window_usage(a)
    daily_limit=int(a.get("daily_limit") or 0);monthly_limit=int(a.get("monthly_limit") or 0)
    if daily_limit and d>=daily_limit:return False
    if monthly_limit and m>=monthly_limit:return False
    return True
BASES={
 "openai":"https://api.openai.com/v1","grok":"https://api.x.ai/v1","kimi":"https://api.moonshot.ai/v1",
 "deepseek":"https://api.deepseek.com/v1","qwen":"https://dashscope.aliyuncs.com/compatible-mode/v1",
 "mistral":"https://api.mistral.ai/v1","llama":"https://api.groq.com/openai/v1","groq":"https://api.groq.com/openai/v1",
 "openrouter":"https://openrouter.ai/api/v1","together":"https://api.together.xyz/v1"
}
MODELS=[
 {"id":"gpt-5.6-sol","provider":"openai","name":"GPT-5.6 Sol","capabilities":["chat","reasoning","coding","debugging","vision","document_analysis","tool_calling","structured_output"]},
 {"id":"gpt-5.6-terra","provider":"openai","name":"GPT-5.6 Terra","capabilities":["chat","reasoning","coding","debugging","vision","document_analysis","tool_calling","structured_output"]},
 {"id":"gpt-5.6-luna","provider":"openai","name":"GPT-5.6 Luna","capabilities":["chat","coding","vision","document_analysis","structured_output"]},
 {"id":"gemini-3.8-flash","provider":"gemini","name":"Gemini 3.8 Flash","capabilities":["chat","reasoning","coding","vision","document_analysis","tool_calling","long_context","structured_output"]},
 {"id":"gemini-3.1-pro-preview","provider":"gemini","name":"Gemini 3.1 Pro","capabilities":["chat","reasoning","coding","vision","document_analysis","tool_calling","agent_execution","long_context","structured_output"]},
 {"id":"claude-opus-5","provider":"claude","name":"Claude Opus 5","capabilities":["chat","reasoning","coding","debugging","vision","document_analysis","tool_calling","agent_execution","long_context","structured_output"]},
 {"id":"claude-sonnet-5","provider":"claude","name":"Claude Sonnet 5","capabilities":["chat","reasoning","coding","debugging","vision","document_analysis","tool_calling","structured_output"]},
 {"id":"grok-4.7","provider":"grok","name":"Grok 4.7","capabilities":["chat","reasoning","coding","vision","tool_calling","agent_execution","structured_output"]},
 {"id":"deepseek-reasoner","provider":"deepseek","name":"DeepSeek Reasoner","capabilities":["reasoning","coding","debugging","structured_output"]},
 {"id":"deepseek-chat","provider":"deepseek","name":"DeepSeek Chat","capabilities":["chat","coding","tool_calling","structured_output"]},
 {"id":"qwen-plus","provider":"qwen","name":"Qwen Plus","capabilities":["chat","reasoning","coding","document_analysis","structured_output"]},
 {"id":"mistral-large-latest","provider":"mistral","name":"Mistral Large","capabilities":["chat","reasoning","coding","document_analysis","tool_calling","structured_output"]},
 {"id":"llama-3.3-70b","provider":"llama","name":"Llama 3.3 70B","capabilities":["chat","reasoning","coding","document_analysis","structured_output"]},
 {"id":"openai/gpt-oss-120b","provider":"groq","name":"GPT-OSS 120B","capabilities":["chat","reasoning","coding","document_analysis","tool_calling","structured_output"]},
 {"id":"openrouter/auto","provider":"openrouter","name":"OpenRouter Auto","capabilities":["chat","reasoning","coding","vision","document_analysis","tool_calling"]},
 {"id":"qwen2.5-coder:32b","provider":"ollama","name":"Qwen 2.5 Coder 32B (Local)","capabilities":["coding","debugging","tool_calling","structured_output"],"isLocal":True,"isFree":True},
 {"id":"llama3.3:70b","provider":"ollama","name":"Llama 3.3 70B (Local)","capabilities":["chat","reasoning","coding","document_analysis","structured_output"],"isLocal":True,"isFree":True},
]
DEFAULT_ROUTING={"strategy":"PRIORITY","preferredProvider":"auto","preferredModel":"auto","costPolicy":"FREE_FIRST","allowLocalFallback":True,"maxAccountAttempts":3,"maxProviderAttempts":12,"maxTotalAttempts":30,"retryOnRateLimit":True,"retryOnCapacityExhausted":True,"timeoutMs":60000,"companyIsolationEnabled":True,"routingVersion":3}
ENV_PROVIDER_KEYS={"openai":"AIWEAVE_OPENAI_API_KEY","gemini":"AIWEAVE_GEMINI_API_KEY","claude":"AIWEAVE_ANTHROPIC_API_KEY","grok":"AIWEAVE_XAI_API_KEY","kimi":"AIWEAVE_KIMI_API_KEY","deepseek":"AIWEAVE_DEEPSEEK_API_KEY","qwen":"AIWEAVE_QWEN_API_KEY","mistral":"AIWEAVE_MISTRAL_API_KEY","groq":"AIWEAVE_GROQ_API_KEY","openrouter":"AIWEAVE_OPENROUTER_API_KEY","together":"AIWEAVE_TOGETHER_API_KEY"}
ENV_PROVIDER_IDENTITY={"openai":"AIWeave Server / OpenAI","gemini":"AIWeave Server / Gemini","claude":"AIWeave Server / Claude","grok":"AIWeave Server / Grok","kimi":"AIWeave Server / Kimi","deepseek":"AIWeave Server / DeepSeek","qwen":"AIWeave Server / Qwen","mistral":"AIWeave Server / Mistral","groq":"AIWeave Server / Groq","openrouter":"AIWeave Server / OpenRouter","together":"AIWeave Server / Together"}
ENV_MAX_KEYS=10
def env_provider_keys(provider):
    base=ENV_PROVIDER_KEYS.get(provider)
    if not base:return []
    values=[]
    for i in range(1,ENV_MAX_KEYS+1):
        name=base if i==1 else f"{base}_{i}"
        value=os.getenv(name,"").strip()
        if value:values.append((i,value))
    return values
def env_account_id(provider,index,scope_id):
    digest=hashlib.sha256(str(scope_id).encode()).hexdigest()[:12]
    return f"env-{provider}-{index}-{digest}"
MODEL_DISCOVERY_RETRY_SECONDS = 6 * 60 * 60


def _model_discovery_due(existing, fingerprint):
    """Throttle best-effort catalog discovery; never retry a failed list call on every request."""
    if not existing or existing.get("model_discovery_fingerprint") != fingerprint:
        return True
    try:
        checked_at = float(existing.get("model_discovery_checked_at") or 0)
    except (TypeError, ValueError):
        return True
    return (time.time() - checked_at) >= MODEL_DISCOVERY_RETRY_SECONDS


async def ensure_env_accounts(user):
    s=scope(user)
    capabilities=list(CAPABILITIES-{"image_generation","agent_execution"})
    configured=[]
    for provider in ENV_PROVIDER_KEYS:
        configured.extend((provider,index,key) for index,key in env_provider_keys(provider))
    ollama_base=os.getenv("AIWEAVE_OLLAMA_BASE_URL","").strip()
    if ollama_base:configured.append(("ollama",1,""))
    for provider,index,key in configured:
        aid=env_account_id(provider,index,s["scope_id"])
        fingerprint=hashlib.sha256((provider+"|"+key+"|"+(ollama_base if provider=="ollama" else "")).encode()).hexdigest()
        existing=await db.aiweave_provider_accounts.find_one({**s,"id":aid})
        changed=not existing or existing.get("credential_fingerprint")!=fingerprint
        base_url=ollama_base if provider=="ollama" else None
        patch={"provider":provider,"name":ENV_PROVIDER_IDENTITY.get(provider,provider.title())+(f" #{index}" if index>1 else ""),"masked_identity":"Server-managed credential","credential_encrypted":enc(key),"credential_fingerprint":fingerprint,"source":"ENV","managed_by":"server","capabilities":capabilities,"priority":index,"weight":100,"allowed_task_types":["*"],"allowed_users":["*"],"allowed_companies":[s["company_id"]] if s["company_id"] else [],"base_url":base_url,"updated_at":now()}
        # A changed server credential is eligible for a fresh connection check.
        # Otherwise, preserve runtime health/status: do not turn AUTH_REQUIRED
        # back into CONNECTED on every dashboard/provider-list request.
        if changed:
            patch.update({"status":"CONNECTED","health":"HEALTHY","enabled":True,"last_error":None,"cooldown_until":None,"check":None,"retired_models":[]})
        if not existing:
            doc={"id":aid,**s,**patch,"status":"CONNECTED","health":"HEALTHY","enabled":True,
                 "cost_tier":TYPICAL_FREE_TIER_HINT.get(provider,"UNKNOWN"),
                 "current_usage_tokens":0,"total_requests":0,"last_used":None,"last_checked":None,
                 "daily_limit":0,"monthly_limit":0,
                 "daily_usage_tokens":0,"daily_requests":0,"daily_reset_at":today(),
                 "monthly_usage_tokens":0,"monthly_requests":0,"monthly_reset_at":this_month(),
                 "cooldown_until":None,"quota":{},"usage":{},"created_at":now()}
            await db.aiweave_provider_accounts.insert_one(doc)
        else:
            # Keep manually configured cost-tier/limit/health state unless the
            # server credential itself changed.
            await db.aiweave_provider_accounts.update_one({**s,"id":aid},{"$set":patch})

        if changed or _model_discovery_due(existing, fingerprint):
            if provider == "grok":
                # xAI API keys can be scoped per endpoint. A key may be allowed
                # to call chat completions but forbidden from GET /v1/models,
                # so automatic model listing must not block an otherwise usable
                # Grok account. model_candidates() falls back to MODELS below.
                found=[]
                discovery_status="CATALOG_FALLBACK"
                discovery_message="Automatic xAI model listing is skipped; using the maintained Grok catalogue. A 403 from /models does not by itself prove chat-completions access is denied."
            else:
                found=await discover({**patch,"id":aid,"provider":provider,"base_url":base_url},key)
                discovery_status="DISCOVERED" if found else "CATALOG_FALLBACK"
                discovery_message=None if found else "Provider model listing is unavailable; the maintained model catalogue will be used where available."
            if changed or found:
                await db.aiweave_provider_models.delete_many({**s,"provider":provider,"source":"ENV"})
            if found:
                await db.aiweave_provider_models.insert_many([{**m,**s,"source":"ENV"} for m in found[:500]])
            await db.aiweave_provider_accounts.update_one(
                {**s,"id":aid},
                {"$set":{
                    "model_discovery_fingerprint":fingerprint,
                    "model_discovery_checked_at":time.time(),
                    "model_discovery_status":discovery_status,
                    "model_discovery_message":discovery_message,
                }},
            )
    return len(configured)


def now(): return datetime.now(timezone.utc).isoformat()
def scope(user):
    company=str(getattr(user,"company_id","") or "").strip()
    uid=str(getattr(user,"id","") or "").strip()
    if company:return {"scope_type":"company","scope_id":company,"company_id":company}
    if uid:return {"scope_type":"user","scope_id":uid,"company_id":None}
    raise HTTPException(403,"AIWeave tenant scope is unavailable.")
def admin(user):
    role=str(getattr(user,"role","") or "").lower()
    if role in {"admin","super_admin","platform_admin","platform_owner","owner"}:return True
    # can_manage_settings defaults to True for every user, so it says nothing about being an administrator.
    if str(getattr(user,"identity_type","") or "").lower() in {"licensee_admin","platform_owner"}:return True
    p=getattr(user,"permissions",None)
    if hasattr(p,"model_dump"):p=p.model_dump()
    return isinstance(p,dict) and bool(p.get("can_manage_users") or p.get("is_admin"))
def require_admin(user=Depends(get_current_user)):
    if not admin(user):raise HTTPException(403,"Administrator permission is required for this AIWeave operation.")
    return user
def fernet():
    raw=os.getenv("AIWEAVE_CREDENTIAL_ENCRYPTION_KEY","").strip()
    if raw:
        try:return Fernet(raw.encode())
        except Exception as e:raise RuntimeError("AIWEAVE_CREDENTIAL_ENCRYPTION_KEY is invalid.") from e
    secret=os.getenv("JWT_SECRET","").strip()
    if not secret:raise RuntimeError("JWT_SECRET is required for AIWeave credential encryption.")
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(("aiweave:"+secret).encode()).digest()))
def enc(s): return fernet().encrypt(s.encode()).decode() if s else ""
def dec(s):
    if not s:return ""
    try:return fernet().decrypt(s.encode()).decode()
    except InvalidToken as e:raise HTTPException(500,"Stored provider credential cannot be decrypted.") from e
def mask(s):
    s=str(s or "")
    if "@" in s:
        a,b=s.split("@",1);return f"{a[:1]}{'*'*min(5,max(1,len(a)-1))}@{b}"
    return "***" if len(s)<7 else s[:2]+"*"*(len(s)-4)+s[-2:]
def safe(a):
    d,dr,m,mr=window_usage(a)
    return {"id":str(a.get("id") or a.get("_id")),"provider":a.get("provider"),"name":a.get("name"),
            "maskedIdentity":a.get("masked_identity"),"status":a.get("status"),"health":a.get("health"),
            "capabilities":a.get("capabilities") or [],"priority":int(a.get("priority",1)),
            "weight":int(a.get("weight",100)),"enabled":bool(a.get("enabled",True)),
            "allowedTaskTypes":a.get("allowed_task_types") or ["*"],"allowedUsers":a.get("allowed_users") or ["*"],
            "allowedCompanies":a.get("allowed_companies") or [],"dailyLimit":a.get("daily_limit"),
            "monthlyLimit":a.get("monthly_limit"),"currentUsageTokens":int(a.get("current_usage_tokens",0) or 0),
            "totalRequests":int(a.get("total_requests",0) or 0),"lastUsed":a.get("last_used"),
            "lastChecked":a.get("last_checked"),"lastError":redact(a.get("last_error")) or None,"quota":a.get("quota") or {},
            "usage":a.get("usage") or {},
            "costTier":str(a.get("cost_tier") or "UNKNOWN").upper(),
            "cooldownUntil":a.get("cooldown_until"),
            "modelDiscoveryStatus":a.get("model_discovery_status"),
            "modelDiscoveryMessage":a.get("model_discovery_message"),
            "dailyUsageTokens":d,"dailyRequests":dr,"monthlyUsageTokens":m,"monthlyRequests":mr,
            "quotaAvailable":quota_available(a),"ownKey":a.get("source")=="OFFICE",
            "check":a.get("check"),"retiredModels":a.get("retired_models") or []}
# An office may add its own keys. Once it has one switched on, its work goes only through its own keys: the shared
# keys (often free ones, whose provider may use what is sent) are then never given that office's documents.
OFFICE_PROVIDERS=("gemini","groq","openrouter","openai","claude","mistral","deepseek")
MAX_OFFICE_KEYS=12
def in_use(rows):
    own=[a for a in rows if a.get("source")=="OFFICE" and a.get("enabled",True)]
    return own or rows
async def has_own_key(user):
    rows=await db.aiweave_provider_accounts.find(account_query(user),{"_id":0}).to_list(500)
    return any(a.get("source")=="OFFICE" and a.get("enabled",True) for a in rows)
async def picture_key(user):
    """(may a picture be shown to Gemini, with which key). "" is the server's own key."""
    rows=await db.aiweave_provider_accounts.find(account_query(user),{"_id":0}).to_list(500)
    used=in_use(rows)
    if not any(a.get("source")=="OFFICE" for a in used):return True,""
    for a in used:
        if a.get("provider")=="gemini" and a.get("status")!="AUTH_REQUIRED":return True,dec(a.get("credential_encrypted",""))
    return False,""
def account_query(user):
    s=scope(user);uid=str(getattr(user,"id","") or "")
    return {**s,"$or":[{"allowed_users":{"$in":["*",uid]}},{"allowed_companies":{"$in":["*",s["company_id"] or ""]}}]}
async def get_account(aid,user):
    row=await db.aiweave_provider_accounts.find_one({**account_query(user),"id":str(aid)})
    if not row:raise HTTPException(404,"AIWeave provider account not found.")
    return row

class PError(Exception):
    def __init__(self,kind,msg):self.kind,self.msg=kind,msg;super().__init__(msg)
def classify(code, message=""):
    text=str(message or "").lower()
    if any(x in text for x in ("quota","token limit","tokens exhausted","context window","usage limit","insufficient quota")):
        return "TOKEN_EXHAUSTED" if "token" in text else "QUOTA_EXHAUSTED"
    if code in (401,403):return "AUTH_REQUIRED"
    if code==429:return "RATE_LIMITED"
    if code in (408,409,425,502,503,504):return "RETRYABLE_ACCOUNT_FAILURE"
    if code==413:return "CAPACITY_EXHAUSTED"
    if code>=500:return "PROVIDER_UNAVAILABLE"
    if 400<=code<500:return "NON_RETRYABLE_ACCOUNT_FAILURE"
    return "SUCCESS"
async def req(method,url,headers=None,params=None,json=None,timeout=30):
    async with httpx.AsyncClient(timeout=timeout) as c:return await c.request(method,url,headers=headers,params=params,json=json)
def err(resp):
    try:
        x=resp.json();e=x.get("error") if isinstance(x,dict) else None
        if isinstance(e,dict):return str(e.get("message") or e.get("type") or "Provider error")
        return str(x.get("detail") or x.get("message") or "Provider error")
    except Exception:return (resp.text or "Provider error")[:500]

async def openai_call(provider,key,model,prompt,timeout):
    r=await req("POST",BASES[provider]+"/chat/completions",{"Authorization":f"Bearer {key}","Content-Type":"application/json"},
                json={"model":model,"messages":[{"role":"user","content":prompt}],"temperature":0.2},timeout=timeout)
    if r.status_code!=200:
        msg=err(r);raise PError(classify(r.status_code,msg),msg)
    d=r.json();m=((d.get("choices") or [{}])[0]).get("message") or {};u=d.get("usage") or {}
    return {"output":str(m.get("content") or ""),"input_tokens":int(u.get("prompt_tokens",0) or 0),"output_tokens":int(u.get("completion_tokens",0) or 0),"provider_request_id":d.get("id")}

async def gemini_call(key,model,prompt,timeout):
    r=await req("POST",f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                {"Content-Type":"application/json","x-goog-api-key":key},
                {"contents":[{"role":"user","parts":[{"text":prompt}]}],"generationConfig":{"temperature":0.2}},timeout)
    if r.status_code!=200:
        msg=err(r);raise PError(classify(r.status_code,msg),msg)
    d=r.json();parts=(((d.get("candidates") or [{}])[0]).get("content") or {}).get("parts") or [];u=d.get("usageMetadata") or {}
    return {"output":"".join(str(x.get("text") or "") for x in parts if isinstance(x,dict)),"input_tokens":int(u.get("promptTokenCount",0) or 0),"output_tokens":int(u.get("candidatesTokenCount",0) or 0),"provider_request_id":None}

async def claude_call(key,model,prompt,timeout):
    r=await req("POST","https://api.anthropic.com/v1/messages",
                {"x-api-key":key,"anthropic-version":"2023-06-01","content-type":"application/json"},
                json={"model":model,"max_tokens":4096,"messages":[{"role":"user","content":prompt}]},timeout=timeout)
    if r.status_code!=200:
        msg=err(r);raise PError(classify(r.status_code,msg),msg)
    d=r.json();u=d.get("usage") or {};parts=d.get("content") or []
    return {"output":"".join(str(x.get("text") or "") for x in parts if x.get("type")=="text"),"input_tokens":int(u.get("input_tokens",0) or 0),"output_tokens":int(u.get("output_tokens",0) or 0),"provider_request_id":d.get("id")}

async def ollama_call(base,model,prompt,timeout):
    r=await req("POST",(base or "http://127.0.0.1:11434").rstrip("/")+"/api/chat",
                {"Content-Type":"application/json"},json={"model":model,"messages":[{"role":"user","content":prompt}],"stream":False},timeout=timeout)
    if r.status_code!=200:
        msg=err(r);raise PError(classify(r.status_code,msg),msg)
    d=r.json();m=d.get("message") or {}
    return {"output":str(m.get("content") or ""),"input_tokens":int(d.get("prompt_eval_count",0) or 0),"output_tokens":int(d.get("eval_count",0) or 0),"provider_request_id":None}

async def test_provider(row,key):
    p=row["provider"]
    if PROVIDER_MAP[p].get("adapter") is None:raise PError("NON_RETRYABLE_ACCOUNT_FAILURE","This provider requires a dedicated agent integration and is not connected by a generic API-key adapter.")
    if p=="grok":
        # Test the capability AIWeave actually consumes rather than the optional
        # model-list endpoint. The one-token probe is explicit (admin-triggered)
        # and exposes a real chat-completions ACL/key failure when present.
        r=await req("POST",BASES[p]+"/chat/completions",
                    {"Authorization":f"Bearer {key}","Content-Type":"application/json"},
                    json={"model":"grok-4.7","messages":[{"role":"user","content":"Reply OK."}],"max_tokens":1,"temperature":0},timeout=15)
        if r.status_code!=200:raise PError(classify(r.status_code,err(r)),err(r))
        return {"message":"xAI chat-completions access verified; model listing uses the maintained Grok catalogue.","discovered":0}
    if p=="ollama":
        r=await req("GET",(row.get("base_url") or "http://127.0.0.1:11434").rstrip("/")+"/api/tags",timeout=10)
    elif p=="gemini":
        r=await req("GET","https://generativelanguage.googleapis.com/v1beta/models",headers={"x-goog-api-key":key},params={"pageSize":"1"},timeout=15)
    elif p=="claude":
        r=await req("GET","https://api.anthropic.com/v1/models",
                    {"x-api-key":key,"anthropic-version":"2023-06-01"},timeout=15)
    else:
        r=await req("GET",BASES[p]+"/models",{"Authorization":f"Bearer {key}"},timeout=15)
    if r.status_code!=200:raise PError(classify(r.status_code),err(r))
    try:d=r.json()
    except Exception:d={}
    return {"message":"Provider credentials verified.","discovered":len(d.get("data") or d.get("models") or [])}

async def discover(row,key):
    p=row["provider"]
    # Grok uses a maintained model catalogue. Automatically GETting /v1/models
    # is optional and can return 403 for a key that lacks the "models" endpoint
    # ACL even when chat-completions is permitted. Verify inference separately.
    if p=="grok":
        return []
    try:
        if p in BASES:
            r=await req("GET",BASES[p]+"/models",{"Authorization":f"Bearer {key}"},timeout=20)
            if r.status_code!=200:return []
            return [{"id":str(x.get("id")),"provider":p,"name":str(x.get("id")),"capabilities":[],"availability":"discovered","lastVerified":now()} for x in r.json().get("data",[]) if x.get("id")]
        if p=="gemini":
            r=await req("GET","https://generativelanguage.googleapis.com/v1beta/models",headers={"x-goog-api-key":key},params={"pageSize":"1000"},timeout=20)
            if r.status_code!=200:return []
            return [{"id":str(x.get("name","")).replace("models/",""),"provider":p,"name":x.get("displayName") or x.get("name"),"capabilities":[],"supportedGenerationMethods":x.get("supportedGenerationMethods") or [],"inputTokenLimit":x.get("inputTokenLimit"),"outputTokenLimit":x.get("outputTokenLimit"),"availability":"discovered","lastVerified":now()} for x in r.json().get("models",[]) if x.get("name")]
        if p=="claude":
            r=await req("GET","https://api.anthropic.com/v1/models",headers={"x-api-key":key,"anthropic-version":"2023-06-01"},timeout=20)
            if r.status_code!=200:return []
            return [{"id":str(x.get("id")),"provider":p,"name":x.get("display_name") or x.get("id"),"capabilities":[],"availability":"discovered","lastVerified":now()} for x in r.json().get("data",[]) if x.get("id")]
        if p=="ollama":
            r=await req("GET",(row.get("base_url") or "http://127.0.0.1:11434").rstrip("/")+"/api/tags",timeout=20)
            if r.status_code!=200:return []
            return [{"id":str(x.get("name")),"provider":p,"name":str(x.get("name")),"capabilities":[],"availability":"discovered","lastVerified":now(),"isLocal":True} for x in r.json().get("models",[]) if x.get("name")]
    except Exception as e:logger.warning("AIWeave discovery failed for %s: %s",p,e)
    return []

def eligible(a,payload):
    if not a.get("enabled",True) or a.get("status") in {"DISABLED","DISCONNECTED","AUTH_REQUIRED"}:return False
    if not quota_available(a):return False
    allowed=a.get("allowed_task_types") or ["*"]
    if "*" not in allowed and payload.taskType not in allowed:return False
    caps=a.get("capabilities") or []
    return payload.requiredCapability in caps if caps else False
def rank(rows,strategy,cost_policy="FREE_FIRST"):
    if strategy=="LEAST_USED":ordered=sorted(rows,key=lambda a:(int(a.get("current_usage_tokens",0) or 0),int(a.get("total_requests",0) or 0)))
    elif strategy=="HEALTH_FIRST":ordered=sorted(rows,key=lambda a:(0 if a.get("health")=="HEALTHY" else 1,int(a.get("priority",1))))
    elif strategy=="WEIGHTED":ordered=sorted(rows,key=lambda a:(-int(a.get("weight",100)),int(a.get("priority",1))))
    elif strategy=="ROUND_ROBIN":ordered=sorted(rows,key=lambda a:(a.get("last_used") or "",int(a.get("priority",1))))
    else:ordered=sorted(rows,key=lambda a:(int(a.get("priority",1)), -int(a.get("weight",100))))
    if cost_policy=="FREE_FIRST":
        # Stable sort: within each cost tier the strategy's own order above is preserved.
        ordered=sorted(ordered,key=cost_rank)
    return ordered
def provider_order(cfg,requested,accounts=None):
    default_order=["openai","gemini","claude","grok","kimi","deepseek","qwen","mistral","groq","openrouter","together"]
    x=cfg.get("preferredProvider")
    first=requested if requested and requested!="auto" else (x if x and x!="auto" else None)
    rest=[p for p in default_order if p!=first]
    if str(cfg.get("costPolicy","FREE_FIRST"))=="FREE_FIRST":
        by_provider={}
        for a in (accounts or []):by_provider.setdefault(a.get("provider"),[]).append(a)
        def best_tier(pid):
            rows=by_provider.get(pid) or []
            return min((cost_rank(a) for a in rows),default=1)
        # A provider that currently has at least one FREE account jumps ahead
        # of providers that only have PAID/unknown ones, so free capacity
        # across the whole fleet is drained before any paid provider is ever
        # tried. Ties fall back to the original priority ordering.
        rest=sorted(rest,key=lambda pid:(best_tier(pid),default_order.index(pid)))
    out=([first] if first else [])+rest
    if cfg.get("allowLocalFallback") and "ollama" not in out:out.append("ollama")
    return out
def model_candidates(provider,preferred,cap,cfg,discovered):
    # Return an ordered list so quota/capacity exhaustion can move to another
    # model before abandoning the provider entirely.
    candidates=[m for m in discovered if m.get("provider")==provider and (not m.get("capabilities") or cap in m.get("capabilities",[]))]
    if provider=="gemini":
        supported=[m for m in candidates if not m.get("supportedGenerationMethods") or "generateContent" in m.get("supportedGenerationMethods",[])]
        if supported:candidates=supported

    # Discovery is advisory. If /models is temporarily unavailable, do not
    # turn a healthy credential into MODEL_UNAVAILABLE. Use the maintained
    # capability catalog and let the real request validate the model.
    if not candidates:
        candidates=[dict(m) for m in MODELS if m.get("provider")==provider and cap in (m.get("capabilities") or [])]

    if preferred and preferred!="auto":
        exact=[m for m in candidates if m.get("id")==preferred]
        candidates=exact+[m for m in candidates if m.get("id")!=preferred]
    if not candidates:return []

    def score(m):
        mid=str(m.get("id") or "").lower()
        value=0
        if any(x in mid for x in ("preview","experimental","exp-","deprecated","legacy","retired")):value-=100
        if provider=="gemini":
            if mid=="gemini-3.8-flash":value+=40
            if "flash" in mid:value+=10
        elif provider=="claude":
            if mid in {"claude-fable-5","claude-opus-5","claude-sonnet-5","claude-haiku-4-5"}:value+=40
        if provider in {"openai","grok","kimi","deepseek","qwen","mistral","groq","openrouter","together"}:
            if mid in {"auto","latest"}:value+=5
        value+=min(int(m.get("created") or 0),9999999999)//100000000
        return value

    ranked=sorted(candidates,key=score,reverse=True)
    if cfg.get("costPolicy")=="FREE_FIRST":
        free=[m for m in ranked if m.get("isFree")]
        return free+[m for m in ranked if not m.get("isFree")]
    return ranked

def model_for(provider,preferred,cap,cfg,discovered):
    candidates=model_candidates(provider,preferred,cap,cfg,discovered)
    return candidates[0] if candidates else None

async def routing(user):
    s=scope(user);r=await db.aiweave_routing_rules.find_one(s,{"_id":0});merged={**DEFAULT_ROUTING,**(r or {})}
    # One-time migration of the original 3-provider / 5-total-attempt defaults.
    # This keeps existing tenants from remaining artificially capped after the
    # fallback policy is upgraded, while preserving any later explicit settings.
    needs_persist=False
    if r and int(r.get("routingVersion",0) or 0)<2:
        if int(r.get("maxProviderAttempts",3) or 3)==3:merged["maxProviderAttempts"]=10
        if int(r.get("maxTotalAttempts",5) or 5)==5:merged["maxTotalAttempts"]=12
        merged["routingVersion"]=2;needs_persist=True
    # v3: a single mis-configured or exhausted account (auth/config failure)
    # was burning through most of the shared attempt budget by cycling
    # through up to 5 models on that same broken account before the router
    # ever moved on to the next account/provider. That starved genuinely
    # healthy, connected providers of a chance to run at all. Raise the
    # shared budget so every connected provider still gets a real shot,
    # paired with the per-account fix in execute() below.
    if int(merged.get("routingVersion",0) or 0)<3:
        if int(merged.get("maxProviderAttempts",10) or 10)==10:merged["maxProviderAttempts"]=12
        if int(merged.get("maxTotalAttempts",12) or 12)==12:merged["maxTotalAttempts"]=30
        merged["routingVersion"]=3;needs_persist=True
    if needs_persist:
        await db.aiweave_routing_rules.update_one(s,{"$set":{**s,**merged}},upsert=True)
    return merged
def account_state(ok, kind, message=""):
    """(status, health, cooldown until) after a try; None keeps what the account had.

    Only a rejected key takes an account out. A busy or out-of-quota account rests for a while and is tried again by
    itself; a slow or refused request says nothing lasting about the account."""
    if ok:
        return "CONNECTED", "HEALTHY", None
    if kind == "AUTH_REQUIRED":
        return "AUTH_REQUIRED", "UNHEALTHY", None
    later = lambda **k: (datetime.now(timezone.utc) + timedelta(**k)).isoformat()  # noqa: E731
    if kind in {"QUOTA_EXHAUSTED", "TOKEN_EXHAUSTED"}:
        return "CONNECTED", "DEGRADED", later(minutes=15)
    if kind == "RATE_LIMITED":
        return "CONNECTED", "DEGRADED", later(seconds=60)
    return "CONNECTED", "DEGRADED", None
async def touch(a,ok,kind=None,latency=None,inp=0,out=0,error=None,model=None):
    usage=a.get("usage") or {};tok=inp+out
    d,dr,m,mr=window_usage(a)
    status,state,until=account_state(ok,kind,error)
    patch={"current_usage_tokens":int(a.get("current_usage_tokens",0) or 0)+tok,"total_requests":int(a.get("total_requests",0) or 0)+1,
      "daily_usage_tokens":d+tok,"daily_requests":dr+1,"daily_reset_at":today(),
      "monthly_usage_tokens":m+tok,"monthly_requests":mr+1,"monthly_reset_at":this_month(),
      "last_used":now(),"last_checked":now(),"last_error":None if ok else (error or a.get("last_error")),
      "status":status,"health":state,"cooldown_until":until,
      "usage":{**usage,"last_latency_ms":latency,"last_input_tokens":inp,"last_output_tokens":out}}
    if model:  # the provider said this model is retired or closed to this key: do not try it again with this account
        patch["retired_models"]=sorted({*(a.get("retired_models") or []),model})[:60]
        a["retired_models"]=patch["retired_models"]
    await db.aiweave_provider_accounts.update_one({"id":a["id"]},{"$set":patch})
CHECK_REASONS={"AUTH_REQUIRED":"The key was rejected and needs replacing.",
    "QUOTA_EXHAUSTED":"Its quota is used up for now.","TOKEN_EXHAUSTED":"Its token allowance is used up for now.",
    "RATE_LIMITED":"Busy: it is limiting requests. Test again in a minute.","TIMEOUT":"No answer within 20 seconds.",
    "NETWORK_ERROR":"It could not be reached.","PROVIDER_UNAVAILABLE":"The provider is having trouble.",
    "MODEL_GONE":"The models tried are retired or not open to this key."}
def redact(message):
    """A provider's error text can echo part of the key it refused; that part never leaves the server."""
    return re.sub(r"(sk|gsk|AIza|xai|key)[-_A-Za-z0-9*.]{8,}","[key]",str(message or ""))
def plain_reason(kind,message):
    if kind in CHECK_REASONS:return CHECK_REASONS[kind]
    text=redact(message)
    found=re.search(r'"message"\s*:\s*"([^"]{3,160})',text)
    return "The provider refused the request: "+(found.group(1) if found else " ".join(text.split())[:160])
async def check_account(user,row):
    """Send one very small real message with this account and record whether an answer came back."""
    from backend.ai.omni.adapters.registry import ADAPTER_REGISTRY
    from backend.ai.omni.models import OmniRequest as Ask
    from backend.ai.omni.selector import CANDIDATE_SELECTOR
    s=scope(user);pid=row.get("provider");key=dec(row.get("credential_encrypted",""))
    found=await discover(row,key)
    if found:
        await db.aiweave_provider_models.delete_many({**s,"provider":pid})
        await db.aiweave_provider_models.insert_many([{**m,**s} for m in found[:500]])
    else:
        found=await db.aiweave_provider_models.find({**s,"provider":pid},{"_id":0}).to_list(500)
    ask=Ask(prompt="Reply with the single word OK.",provider=pid,routing_mode="fast")
    fresh={**row,"status":"CONNECTED","health":"HEALTHY","enabled":True,"cooldown_until":None,"retired_models":[],"allowed_task_types":["*"]}
    candidates=CANDIDATE_SELECTOR.build_candidate_list(ask,[fresh],found,await routing(user))
    adapter=ADAPTER_REGISTRY.get_adapter(pid)
    kind,message,used,gone="NO_MODEL","No chat model is available for this account.",None,[]
    started=time.perf_counter()
    for _,model in candidates[:5]:
        if not adapter:break
        started=time.perf_counter()
        try:
            await adapter.send_request(row,key,model.id,ask,timeout=20);kind,used=None,model.id;break
        except Exception as e:
            kind,message=getattr(e,"kind","NETWORK_ERROR"),getattr(e,"message",str(e))
            if model_health.model_gone(message):gone.append(model.id);kind="MODEL_GONE";continue
            if kind in {"AUTH_REQUIRED","RATE_LIMITED","NETWORK_ERROR"}:break
    ms=int((time.perf_counter()-started)*1000)
    ok=used is not None
    status,state,until=account_state(ok,kind,message)
    check={"ok":ok,"at":now(),"model":used,"latencyMs":ms if ok else None,"reason":None if ok else plain_reason(kind,message)}
    patch={"status":status,"health":state if ok else "UNHEALTHY","cooldown_until":until,"check":check,"retired_models":gone,
           "last_checked":check["at"],"last_error":None if ok else str(message)[:500],"updated_at":check["at"]}
    await db.aiweave_provider_accounts.update_one({"id":row["id"]},{"$set":patch})
    if ok:model_health.mark_ok(pid,used,ms)
    return {**row,**patch}
async def execute_adapter(a,model,prompt,timeout):
    key=dec(a.get("credential_encrypted",""));p=a["provider"];ad=PROVIDER_MAP[p]["adapter"]
    if ad=="openai":return await openai_call(p,key,model,prompt,timeout)
    if ad=="gemini":return await gemini_call(key,model,prompt,timeout)
    if ad=="claude":return await claude_call(key,model,prompt,timeout)
    if ad=="ollama":return await ollama_call(a.get("base_url"),model,prompt,timeout)
    raise PError("NON_RETRYABLE_ACCOUNT_FAILURE","No provider adapter is configured for this provider.")

class Connect(BaseModel):
    providerId:str=Field(max_length=40);name:str=Field(default="",max_length=120);credentialSecret:str=Field(default="",max_length=600)
class AccountUpdate(BaseModel):
    priority:Optional[int]=Field(default=None,ge=1,le=1000);weight:Optional[int]=Field(default=None,ge=1,le=100)
    enabled:Optional[bool]=None;allowedTaskTypes:Optional[List[str]]=None;allowedUsers:Optional[List[str]]=None
    allowedCompanies:Optional[List[str]]=None;dailyLimit:Optional[int]=Field(default=None,ge=0);monthlyLimit:Optional[int]=Field(default=None,ge=0)
    costTier:Optional[str]=None
class RoutingUpdate(BaseModel):
    strategy:Optional[str]=None;preferredProvider:Optional[str]=None;preferredModel:Optional[str]=None;costPolicy:Optional[str]=None
    allowLocalFallback:Optional[bool]=None;maxAccountAttempts:Optional[int]=Field(default=None,ge=1,le=10)
    maxProviderAttempts:Optional[int]=Field(default=None,ge=1,le=10);maxTotalAttempts:Optional[int]=Field(default=None,ge=1,le=15)
    retryOnRateLimit:Optional[bool]=None;retryOnCapacityExhausted:Optional[bool]=None;timeoutMs:Optional[int]=Field(default=None,ge=5000,le=180000)
class Execute(BaseModel):
    prompt:str=Field(min_length=1,max_length=100000)
    taskType:str="general"
    requiredCapability:str="chat"
    preferredProvider:str="auto"
    preferredModel:str="auto"
    conversationId:Optional[str]=None
    messages:List[Dict[str,Any]]=Field(default_factory=list,max_length=100)
    files:List[Dict[str,Any]]=Field(default_factory=list,max_length=20)
    documentContext:str=Field(default="",max_length=60000)
    mockSimulateExhaustion:bool=False

class ConversationCreate(BaseModel):
    title:Optional[str]=Field(default=None,max_length=160)

class ConversationMessage(BaseModel):
    role:str=Field(default="user",max_length=30)
    content:str=Field(min_length=1,max_length=100000)
    attachments:List[Dict[str,Any]]=Field(default_factory=list)

MAX_STORED_MESSAGES=500
MAX_STORED_HISTORY=200

def conv_query(user,s,conversation_id=None):
    """A conversation belongs to the person who started it. Colleagues in the same
    company cannot read or write it; administrators additionally see conversations
    created before ownership was recorded."""
    uid=str(getattr(user,"id","") or "")
    owners=[{"user_id":uid}]
    if admin(user):owners.append({"user_id":{"$exists":False}})
    q={**s,"$or":owners}
    if conversation_id:q["conversation_id"]=conversation_id
    return q

def exec_query(user,s):
    """Run history holds prompts and answers, so people see their own; administrators see the company's."""
    if admin(user):return dict(s)
    return {**s,"user_id":str(getattr(user,"id","") or "")}

def mock_allowed(user,flag):
    """Simulated provider failure penalises a real account, so only administrators may request it."""
    return bool(flag) and admin(user)

def limit_key(user,s):
    return f"{s['scope_id']}:{getattr(user,'id','')}"

def take_slot(user,s):
    key=limit_key(user,s)
    try:USAGE_LIMITER.acquire(key)
    except UsageLimitError as e:
        raise HTTPException(429,e.message,headers={"Retry-After":str(e.retry_after)})
    return key

async def create_aiweave_indexes():
    try:
        await db.aiweave_conversations.create_index([("scope_type",1),("scope_id",1),("updated_at",-1)])
        await db.aiweave_conversations.create_index("conversation_id",unique=True)
        await db.aiweave_conversations.create_index([("scope_type",1),("scope_id",1),("pinned",1),("updated_at",-1)])
        await db.aiweave_provider_accounts.create_index([("scope_type",1),("scope_id",1),("provider",1),("status",1)])
        await db.aiweave_provider_accounts.create_index("id",unique=True)
        await db.aiweave_provider_models.create_index([("scope_type",1),("scope_id",1),("provider",1),("id",1)])
        await db.aiweave_routing_rules.create_index([("scope_type",1),("scope_id",1)],unique=True)
        await db.aiweave_executions.create_index([("scope_type",1),("scope_id",1),("timestamp",-1)])
        await db.aiweave_executions.create_index("execution_id",unique=True)
    except Exception as e:logger.warning("AIWeave index creation warning: %s",e)

@router.post("/conversations")
async def create_conversation(payload:ConversationCreate,user=Depends(get_current_user)):
    s=scope(user);cid=f"conv-{uuid.uuid4().hex[:16]}";title=(payload.title or "New conversation").strip()[:160] or "New conversation";ts=now()
    doc={**s,"user_id":str(getattr(user,"id","") or ""),"conversation_id":cid,"id":cid,"title":title,"messages":[],"model_history":[],"provider_history":[],"execution_history":[],"attachments":[],"workspace_references":[],"fallback_history":[],"token_usage":{"input_tokens":0,"output_tokens":0,"total_tokens":0},"status":"ACTIVE","pinned":False,"created_at":ts,"updated_at":ts}
    await db.aiweave_conversations.insert_one(doc);doc.pop("_id",None);return doc

@router.get("/conversations")
async def list_conversations(user=Depends(get_current_user)):
    s=scope(user)
    return await db.aiweave_conversations.find(conv_query(user,s),{"_id":0,"messages":0}).sort([("pinned",-1),("updated_at",-1)]).limit(200).to_list(200)

@router.get("/conversations/{conversation_id}")
async def get_conversation(conversation_id:str,user=Depends(get_current_user)):
    s=scope(user);doc=await db.aiweave_conversations.find_one(conv_query(user,s,conversation_id),{"_id":0})
    if not doc: raise HTTPException(404,"AIWeave conversation not found.")
    return doc

@router.delete("/conversations/{conversation_id}")
async def delete_conversation(conversation_id:str,user=Depends(get_current_user)):
    s=scope(user);result=await db.aiweave_conversations.delete_one(conv_query(user,s,conversation_id))
    if result.deleted_count==0: raise HTTPException(404,"AIWeave conversation not found.")
    return {"success":True,"conversationId":conversation_id}

@router.post("/conversations/{conversation_id}/messages")
async def add_conversation_message(conversation_id:str,payload:ConversationMessage,user=Depends(get_current_user)):
    s=scope(user);doc=await db.aiweave_conversations.find_one(conv_query(user,s,conversation_id))
    if not doc: raise HTTPException(404,"AIWeave conversation not found.")
    msg={"id":f"msg-{uuid.uuid4().hex[:12]}","role":payload.role,"content":payload.content,"attachments":payload.attachments or [],"created_at":now()}
    await db.aiweave_conversations.update_one(conv_query(user,s,conversation_id),{"$push":{"messages":{"$each":[msg],"$slice":-MAX_STORED_MESSAGES}},"$set":{"updated_at":msg["created_at"]}})
    return msg

@router.get("/providers")
async def list_providers(user=Depends(get_current_user)):
    await ensure_env_accounts(user)
    s=scope(user);rows=in_use(await db.aiweave_provider_accounts.find(s,{"_id":0}).to_list(500));out=[]
    for p in PROVIDERS:
        a=[x for x in rows if x.get("provider")==p["id"]]
        out.append({**p,"accountCount":len(a),"connectedCount":sum(x.get("status")=="CONNECTED" and x.get("enabled",True) for x in a),
          "healthyCount":sum(x.get("status")=="CONNECTED" and x.get("health")=="HEALTHY" and x.get("enabled",True) for x in a),
          "availableModelsCount":len([m for m in MODELS if m["provider"]==p["id"]]),"freeModelsCount":len([m for m in MODELS if m["provider"]==p["id"] and m.get("isFree")])})
    return out

@router.get("/accounts")
async def list_accounts(user=Depends(get_current_user)):
    await ensure_env_accounts(user)
    rows=await db.aiweave_provider_accounts.find(account_query(user),{"_id":0}).to_list(500);return [safe(x) for x in rows]

@router.post("/accounts/connect")
async def connect(payload:Connect,user=Depends(require_admin)):
    """Save an office's own key: tried with the provider first, stored encrypted, never sent back."""
    p=PROVIDER_MAP.get(payload.providerId)
    if not p or p["id"] not in OFFICE_PROVIDERS:raise HTTPException(400,"A key cannot be added for this provider.")
    key=payload.credentialSecret.strip()
    if len(key)<12 or any(c.isspace() or not c.isprintable() or ord(c)>126 for c in key):
        raise HTTPException(400,"That does not look like a key. Copy the whole key from the provider's page.")
    s=scope(user);mine={**s,"source":"OFFICE"}
    fingerprint=hashlib.sha256((p["id"]+"|"+key).encode()).hexdigest()
    if await db.aiweave_provider_accounts.count_documents(mine)>=MAX_OFFICE_KEYS:
        raise HTTPException(400,f"An office can keep {MAX_OFFICE_KEYS} keys. Remove one first.")
    if await db.aiweave_provider_accounts.find_one({**mine,"credential_fingerprint":fingerprint}):
        raise HTTPException(400,"This key is already added.")
    row={"id":f"own-{p['id']}-{uuid.uuid4().hex[:12]}",**mine,"provider":p["id"],"name":payload.name.strip() or f"Our {p['name']} key",
         "masked_identity":"Key ending "+key[-4:],"credential_encrypted":enc(key),"credential_fingerprint":fingerprint,
         "status":"CONNECTED","health":"HEALTHY","capabilities":list(CAPABILITIES-{"image_generation","agent_execution"}),"priority":1,"weight":100,
         "enabled":True,"allowed_task_types":["*"],"allowed_users":["*"],"allowed_companies":[s["company_id"]] if s["company_id"] else [],
         "cost_tier":TYPICAL_FREE_TIER_HINT.get(p["id"],"UNKNOWN"),"daily_limit":0,"monthly_limit":0,"current_usage_tokens":0,"total_requests":0,"last_used":None,
         "daily_usage_tokens":0,"daily_requests":0,"daily_reset_at":today(),"monthly_usage_tokens":0,"monthly_requests":0,"monthly_reset_at":this_month(),"cooldown_until":None,
         "last_checked":None,"last_error":None,"quota":{},"usage":{},"base_url":None,"created_at":now(),"updated_at":now()}
    try:await test_provider(row,key)
    except PError as e:
        if e.kind in {"AUTH_REQUIRED","NON_RETRYABLE_ACCOUNT_FAILURE"}:raise HTTPException(400,f"{p['name']} did not accept this key.")
    except httpx.HTTPError:raise HTTPException(502,f"{p['name']} could not be reached, so the key was not checked. Try again.")
    await db.aiweave_provider_accounts.insert_one(dict(row))
    try:row=await check_account(user,row)
    except Exception:logger.exception("AIWeave could not test a new office key provider=%s",p["id"])
    return safe(row)

_LAST_CHECK:Dict[str,float]={}
@router.post("/accounts/check")
async def check_all(user=Depends(require_admin)):
    """Test every switched-on account with a real message."""
    await ensure_env_accounts(user)
    s=scope(user);wait=30-(time.time()-_LAST_CHECK.get(s["scope_id"],0))
    if wait>0:raise HTTPException(429,f"The accounts were tested just now. Try again in {int(wait)+1} seconds.",headers={"Retry-After":str(int(wait)+1)})
    _LAST_CHECK[s["scope_id"]]=time.time()
    rows=await db.aiweave_provider_accounts.find(account_query(user),{"_id":0}).to_list(500)
    gate=asyncio.Semaphore(4)
    async def one(row):
        if not row.get("enabled",True):return row
        async with gate:
            try:return await check_account(user,row)
            except Exception:
                logger.exception("AIWeave could not test account provider=%s",row.get("provider"))
                return {**row,"check":{"ok":False,"at":now(),"model":None,"latencyMs":None,"reason":"The test itself failed. Try again."}}
    return [safe(x) for x in await asyncio.gather(*(one(r) for r in rows))]

@router.post("/accounts/{aid}/test")
async def test(aid:str,user=Depends(require_admin)):
    row=await get_account(aid,user);key=dec(row.get("credential_encrypted",""));t=time.perf_counter()
    try:
        r=await test_provider(row,key);found=await discover(row,key);s=scope(user)
        await db.aiweave_provider_accounts.update_one({"id":aid},{"$set":{"status":"CONNECTED","health":"HEALTHY","last_checked":now(),"last_error":None,"updated_at":now()}})
        if found:
            await db.aiweave_provider_models.delete_many({**s,"provider":row["provider"]});await db.aiweave_provider_models.insert_many([{**m,**s} for m in found[:500]])
        return {"success":True,"accountId":aid,"status":"CONNECTED","health":"HEALTHY","latencyMs":int((time.perf_counter()-t)*1000),"message":r.get("message","Connection verified.")}
    except PError as e:
        status,health,until=account_state(False,e.kind)
        await db.aiweave_provider_accounts.update_one({"id":aid},{"$set":{"status":status,"health":health,"cooldown_until":until,"last_checked":now(),"last_error":redact(e.msg)[:500],"updated_at":now()}})
        raise HTTPException(422,redact(e.msg))

@router.post("/accounts/{aid}/toggle")
async def toggle(aid:str,user=Depends(require_admin)):
    row=await get_account(aid,user);enabled=not bool(row.get("enabled",True));st="CONNECTED" if enabled else "DISABLED"
    await db.aiweave_provider_accounts.update_one({"id":aid},{"$set":{"enabled":enabled,"status":st,"health":"HEALTHY" if enabled else row.get("health","UNKNOWN"),"updated_at":now()}})
    row.update(enabled=enabled,status=st);return safe(row)

@router.patch("/accounts/{aid}")
async def update(aid:str,payload:AccountUpdate,user=Depends(require_admin)):
    row=await get_account(aid,user);m={"priority":"priority","weight":"weight","enabled":"enabled","allowedTaskTypes":"allowed_task_types","allowedUsers":"allowed_users","allowedCompanies":"allowed_companies","dailyLimit":"daily_limit","monthlyLimit":"monthly_limit","costTier":"cost_tier"}
    patch={m[k]:v for k,v in payload.model_dump(exclude_none=True).items() if k in m}
    if "cost_tier" in patch:
        patch["cost_tier"]=str(patch["cost_tier"]).upper()
        if patch["cost_tier"] not in COST_TIERS:raise HTTPException(400,"costTier must be one of FREE, PAID, UNKNOWN.")
    if "enabled" in patch:patch["status"]="CONNECTED" if patch["enabled"] else "DISABLED"
    patch["updated_at"]=now();await db.aiweave_provider_accounts.update_one({"id":aid},{"$set":patch});row.update(patch);return safe(row)

@router.delete("/accounts/{aid}")
async def remove(aid:str,user=Depends(require_admin)):
    row=await get_account(aid,user)
    if row.get("source")=="ENV":raise HTTPException(400,"This is a shared key set on the server. It can be switched off but not removed.")
    await db.aiweave_provider_accounts.delete_one({"id":aid})
    remaining=await db.aiweave_provider_accounts.count_documents({**scope(user),"provider":row["provider"]})
    if not remaining:await db.aiweave_provider_models.delete_many({**scope(user),"provider":row["provider"]})
    return {"success":True,"accountId":aid}

@router.get("/models")
async def models(user=Depends(get_current_user)):
    await ensure_env_accounts(user)
    s=scope(user);found=await db.aiweave_provider_models.find(s,{"_id":0}).to_list(1000)
    out=[{**m,"availability":"catalog","lastVerified":None} for m in MODELS]
    for m in found:
        out=[x for x in out if (x.get("provider"),x.get("id"))!=(m.get("provider"),m.get("id"))];out.append(m)
    return out

@router.get("/routing-config")
async def get_routing(user=Depends(get_current_user)):return await routing(user)

@router.put("/routing-config")
async def set_routing(payload:RoutingUpdate,user=Depends(require_admin)):
    s=scope(user);cur=await routing(user);p=payload.model_dump(exclude_none=True)
    if p.get("preferredProvider") not in (None,"auto") and p["preferredProvider"] not in PROVIDER_MAP:raise HTTPException(400,"Unknown preferred provider.")
    if p.get("strategy") not in (None,"PRIORITY","ROUND_ROBIN","LEAST_USED","HEALTH_FIRST","WEIGHTED","CUSTOM"):raise HTTPException(400,"Unknown routing strategy.")
    if p.get("costPolicy") not in (None,"FREE_FIRST","LOWEST_COST","BALANCED","PERFORMANCE_FIRST","ADMIN_CUSTOM"):raise HTTPException(400,"Unknown cost policy.")
    merged={**cur,**p,"updated_at":now()};await db.aiweave_routing_rules.update_one(s,{"$set":{**s,**merged}},upsert=True);return merged

@router.get("/executions")
async def executions(user=Depends(get_current_user)):
    s=scope(user);return await db.aiweave_executions.find(exec_query(user,s),{"_id":0,"output":0}).sort("timestamp",-1).limit(200).to_list(200)

@router.post("/execute")
async def execute(payload:Execute,user=Depends(get_current_user)):
    s=scope(user)
    if not mock_allowed(user,payload.mockSimulateExhaustion):payload.mockSimulateExhaustion=False
    key=take_slot(user,s)
    try:return await _execute_impl(payload,user)
    finally:USAGE_LIMITER.release(key)

async def _execute_impl(payload:Execute,user):
    await ensure_env_accounts(user)
    if payload.requiredCapability not in CAPABILITIES: raise HTTPException(400,"Unsupported capability.")
    s=scope(user);cfg=await routing(user)
    accounts=in_use(await db.aiweave_provider_accounts.find(account_query(user),{"_id":0}).to_list(500))
    discovered=await db.aiweave_provider_models.find(s,{"_id":0}).to_list(1000)
    ordered_providers=provider_order(cfg,payload.preferredProvider,accounts);maxa=max(1,int(cfg.get("maxAccountAttempts",3)));maxp=min(len(ordered_providers),max(1,int(cfg.get("maxProviderAttempts",len(ordered_providers)))));maxt=min(15,max(1,int(cfg.get("maxTotalAttempts",12))));timeout=float(cfg.get("timeoutMs",60000))/1000
    cost_policy=str(cfg.get("costPolicy","FREE_FIRST"))
    trail=[];attempts=0;provider_attempts=0;chosen=None;chosen_model=None;result=None;started=time.perf_counter()
    # Preserve conversation context across every provider fallback.
    context_messages=[m for m in (payload.messages or []) if isinstance(m,dict) and m.get("role") in {"system","user","assistant"} and m.get("content")]
    context_text=""
    if context_messages:
        context_text="\n\n".join(f"{m.get('role','user').upper()}: {str(m.get('content'))[:30000]}" for m in context_messages[-30:])
    execution_prompt=payload.prompt
    if context_text:
        execution_prompt=f"Conversation context:\n{context_text}\n\nCURRENT USER REQUEST:\n{payload.prompt}"
    if payload.documentContext.strip():
        execution_prompt=(
            "Uploaded document evidence follows. Answer the current user request using this evidence. "
            "Do not claim to have read anything that is not present in the supplied evidence. "
            "If the evidence is insufficient, say so clearly.\n\n"
            f"{payload.documentContext.strip()}\n\nCURRENT USER REQUEST:\n{payload.prompt}"
        )
    for pid in ordered_providers:
        if provider_attempts>=maxp or attempts>=maxt: break
        provider_attempts+=1;provider_seen=0
        for a in rank([x for x in accounts if x.get("provider")==pid],str(cfg.get("strategy","PRIORITY")),cost_policy):
            if attempts>=maxt or provider_seen>=maxa: break
            if not eligible(a,payload): continue
            provider_seen+=1
            models=model_candidates(pid,payload.preferredModel,payload.requiredCapability,cfg,discovered)
            if not models:
                trail.append({"attempt":attempts+1,"provider":pid,"accountId":a.get("id"),"accountName":a.get("name"),"costTier":a.get("cost_tier"),"status":"MODEL_UNAVAILABLE","reason":"No compatible discovered model is available."});continue
            for model in models[:2]:
                if attempts>=maxt: break
                attempts+=1;t=time.perf_counter()
                if payload.mockSimulateExhaustion:
                    e=PError("TOKEN_EXHAUSTED","Simulated token/quota exhaustion for fallback testing.")
                    await touch(a,False,e.kind,latency=int((time.perf_counter()-t)*1000),error=e.msg)
                    trail.append({"attempt":attempts,"provider":pid,"accountId":a.get("id"),"accountName":a.get("name"),"costTier":a.get("cost_tier"),"model":model["id"],"status":e.kind,"reason":e.msg})
                    continue
                try:
                    result=await execute_adapter(a,model["id"],execution_prompt,timeout);chosen=a;chosen_model=model
                    await touch(a,True,latency=int((time.perf_counter()-t)*1000),inp=int(result.get("input_tokens",0) or 0),out=int(result.get("output_tokens",0) or 0));break
                except PError as e:
                    await touch(a,False,e.kind,latency=int((time.perf_counter()-t)*1000),error=e.msg)
                    logger.warning("AIWeave provider attempt failed provider=%s model=%s kind=%s detail=%s",pid,model.get("id"),e.kind,str(e.msg)[:300])
                    trail.append({"attempt":attempts,"provider":pid,"accountId":a.get("id"),"accountName":a.get("name"),"costTier":a.get("cost_tier"),"model":model["id"],"status":e.kind,"reason":e.msg})
                    # Only a genuinely per-model failure (that model specifically
                    # is out of capacity/quota) justifies trying another model on
                    # this same account. NON_RETRYABLE_ACCOUNT_FAILURE and
                    # AUTH_REQUIRED mean the *credential/config* is broken, not
                    # the model - retrying with a different model id on the same
                    # broken account just burns the shared attempt budget and
                    # was previously starving other, genuinely healthy providers
                    # (openai/gemini/claude alone could consume the entire
                    # fallback budget before grok/kimi/deepseek/qwen/mistral/
                    # groq/openrouter/together/ollama ever got a turn). Break
                    # out to the next account/provider immediately instead.
                    if e.kind not in {"RATE_LIMITED","CAPACITY_EXHAUSTED","TOKEN_EXHAUSTED"}:
                        break
                except httpx.TimeoutException as e:
                    kind="TIMEOUT";msg="Provider request timed out."
                    await touch(a,False,kind,latency=int((time.perf_counter()-t)*1000),error=msg)
                    trail.append({"attempt":attempts,"provider":pid,"accountId":a.get("id"),"accountName":a.get("name"),"costTier":a.get("cost_tier"),"model":model["id"],"status":kind,"reason":msg})
                    break
                except Exception as e:
                    kind="NETWORK_ERROR" if isinstance(e,(httpx.NetworkError,httpx.ConnectError)) else "UNKNOWN_ERROR";msg=str(e)[:500] or "Provider execution failed."
                    await touch(a,False,kind,latency=int((time.perf_counter()-t)*1000),error=msg)
                    trail.append({"attempt":attempts,"provider":pid,"accountId":a.get("id"),"accountName":a.get("name"),"costTier":a.get("cost_tier"),"model":model["id"],"status":kind,"reason":msg})
                    break
            if result is not None: break
        if result is not None: break
    if not result or not chosen or not chosen_model:
        attempted="; ".join(str(x.get("provider") or "unknown")+":"+str(x.get("model") or "no-model")+":"+str(x.get("status") or "unknown") for x in trail[-10:])
        logger.warning("AIWeave exhausted provider fallback attempts=%s providers=%s",attempts,attempted or "none")
        detail="AIWeave could not complete this request because no configured AI provider is currently available."
        if attempted:
            detail += " Fallback trail: " + attempted
        raise HTTPException(503,detail)
    inp=int(result.get("input_tokens",0) or 0);out=int(result.get("output_tokens",0) or 0);eid=f"exec-{uuid.uuid4().hex[:12]}"
    record={"id":eid,"execution_id":eid,"timestamp":now(),"user":str(getattr(user,"full_name",None) or getattr(user,"email",None) or getattr(user,"id","Current User")),"user_id":str(getattr(user,"id","")),"tenant_id":s["scope_id"],"company_id":s["company_id"],"conversation_id":payload.conversationId,"task_type":payload.taskType,"capability":payload.requiredCapability,"prompt":payload.prompt[:500],"provider":chosen["provider"],"providerName":PROVIDER_MAP[chosen["provider"]]["name"],"accountId":chosen["id"],"accountName":chosen.get("name"),"costTier":str(chosen.get("cost_tier") or "UNKNOWN").upper(),"model":chosen_model["id"],"modelName":chosen_model.get("name"),"status":"SUCCESS","latencyMs":int((time.perf_counter()-started)*1000),"tokens":inp+out,"usage":{"input_tokens":inp,"output_tokens":out,"provider_reported":bool(inp or out)},"cost":None,"strategy":cfg.get("strategy"),"costPolicy":cost_policy,"fallbackTrail":trail,"selectionReason":"Automatic fallback was used." if trail else "Primary eligible authorized account selected.","attempt_number":attempts,"provider_attempts":provider_attempts,"provider_request_id":result.get("provider_request_id"),"output":result.get("output","")}
    await db.aiweave_executions.insert_one({**s,**record})
    if payload.conversationId:
        conv=await db.aiweave_conversations.find_one(conv_query(user,s,payload.conversationId))
        if conv:
            ts=now()
            user_msg={"id":f"msg-{uuid.uuid4().hex[:12]}","role":"user","content":payload.prompt,"created_at":ts,"attachments":payload.files or []}
            assistant_msg={"id":f"msg-{uuid.uuid4().hex[:12]}","role":"assistant","content":result.get("output",""),"created_at":ts,"provider":chosen["provider"],"providerName":PROVIDER_MAP[chosen["provider"]]["name"],"model":chosen_model["id"],"modelName":chosen_model.get("name"),"accountName":chosen.get("name"),"fallbackTrail":trail,"tokens":inp+out,"latencyMs":record["latencyMs"]}
            await db.aiweave_conversations.update_one(conv_query(user,s,payload.conversationId),{"$push":{"messages":{"$each":[user_msg,assistant_msg],"$slice":-MAX_STORED_MESSAGES},"model_history":{"$each":[chosen_model["id"]],"$slice":-MAX_STORED_HISTORY},"provider_history":{"$each":[chosen["provider"]],"$slice":-MAX_STORED_HISTORY},"execution_history":{"$each":[eid],"$slice":-MAX_STORED_HISTORY},"fallback_history":{"$each":trail,"$slice":-MAX_STORED_HISTORY}},"$inc":{"token_usage.input_tokens":inp,"token_usage.output_tokens":out,"token_usage.total_tokens":inp+out},"$set":{"updated_at":ts,"status":"ACTIVE"}})
    return {k:v for k,v in record.items() if k not in {"tenant_id","company_id"}}

@router.get("/stats")
async def stats(user=Depends(get_current_user)):
    await ensure_env_accounts(user)
    s=scope(user);a=await db.aiweave_provider_accounts.find(s,{"_id":0}).to_list(500);e=await db.aiweave_executions.find(s,{"_id":0}).to_list(500)
    free_accounts=[x for x in a if str(x.get("cost_tier") or "UNKNOWN").upper()=="FREE"]
    paid_accounts=[x for x in a if str(x.get("cost_tier") or "UNKNOWN").upper()=="PAID"]
    free_daily_used=sum(window_usage(x)[0] for x in free_accounts)
    free_executions=sum(str((x.get("costTier") or "")).upper()=="FREE" for x in e)
    return {"activeProvidersCount":len({x.get("provider") for x in a if x.get("status")=="CONNECTED" and x.get("enabled",True)}),
      "totalAccounts":len(a),"healthyAccounts":sum(x.get("status")=="CONNECTED" and x.get("health")=="HEALTHY" and x.get("enabled",True) for x in a),
      "exhaustedAccounts":sum(x.get("status") in {"CAPACITY_EXHAUSTED","RATE_LIMITED"} or bool(x.get("cooldown_until")) for x in a),
      "totalTokensTracked":sum(int(x.get("current_usage_tokens",0) or 0) for x in a),"totalExecutionsCount":len(e),
      "fallbackExecutions":sum(bool(x.get("fallbackTrail")) for x in e),"freeModelsCount":sum(bool(x.get("isFree")) for x in MODELS),"totalModelsCount":len(MODELS),
      "freeAccountsCount":len(free_accounts),"paidAccountsCount":len(paid_accounts),"unknownTierAccountsCount":len(a)-len(free_accounts)-len(paid_accounts),
      "freeAccountsResting":sum(bool(x.get("cooldown_until")) for x in free_accounts),
      "freeTierTokensUsedToday":free_daily_used,"freeExecutionsCount":free_executions,
      "freeExecutionShare":round(free_executions/len(e),4) if e else None}


# ==============================================================================
# AIWEAVE UNIVERSAL OMNI ROUTE (POST /api/aiweave/omni)
# Single unified endpoint supporting auto model selection, fallback, and streaming
# ==============================================================================
from fastapi.responses import StreamingResponse
from backend.ai.omni.models import OmniRequest, OmniResponse, OmniStreamChunk
from backend.ai.omni.engine import FallbackEngine
from backend.ai.omni.adapters.base import ProviderError
from backend.ai.omni.limits import USAGE_LIMITER, UsageLimitError

async def _omni_record_execution(
    response: OmniResponse,
    req: OmniRequest,
    account: Dict[str, Any],
    model_cap: Any,
    trail: List[Any],
    user: Any,
    scope_info: Dict[str, Any]
):
    inp = response.usage.input_tokens
    out = response.usage.output_tokens
    eid = f"exec-{uuid.uuid4().hex[:12]}"
    prompt_snippet = req.prompt or ""
    if not prompt_snippet and req.messages:
        last_m = req.messages[-1]
        prompt_snippet = str(last_m.get("content") if isinstance(last_m, dict) else getattr(last_m, "content", ""))

    trail_dicts = [
        t.model_dump() if hasattr(t, "model_dump") else t
        for t in trail
    ]
    record = {
        "id": eid,
        "execution_id": eid,
        "timestamp": now(),
        "user": str(getattr(user, "full_name", None) or getattr(user, "email", None) or getattr(user, "id", "Current User")),
        "user_id": str(getattr(user, "id", "")),
        "tenant_id": scope_info["scope_id"],
        "company_id": scope_info["company_id"],
        "conversation_id": req.conversation_id,
        "task_type": req.task_type,
        "capability": req.required_capability or req.task_type,
        "prompt": prompt_snippet[:500],
        "provider": response.provider,
        "providerName": response.provider_name or PROVIDER_MAP.get(response.provider, {}).get("name", response.provider),
        "accountId": account.get("id"),
        "accountName": account.get("name"),
        "costTier": str(account.get("cost_tier") or "UNKNOWN").upper(),
        "model": response.model,
        "modelName": response.model_name or model_cap.name,
        "status": "SUCCESS",
        "latencyMs": response.latency_ms,
        "tokens": inp + out,
        "usage": {"input_tokens": inp, "output_tokens": out, "provider_reported": response.usage.provider_reported},
        "cost": response.usage.estimated_cost_usd,
        "fallbackTrail": trail_dicts,
        "selectionReason": "Automatic fallback was used." if trail else "Primary eligible authorized account selected.",
        "attempt_number": len(trail) + 1,
        "output": response.content,
    }
    await db.aiweave_executions.insert_one({**scope_info, **record})

    if req.conversation_id:
        conv = await db.aiweave_conversations.find_one(conv_query(user, scope_info, req.conversation_id))
        if conv:
            ts = now()
            user_msg = {
                "id": f"msg-{uuid.uuid4().hex[:12]}",
                "role": "user",
                "content": prompt_snippet,
                "created_at": ts,
                "attachments": req.files or []
            }
            assistant_msg = {
                "id": f"msg-{uuid.uuid4().hex[:12]}",
                "role": "assistant",
                "content": response.content,
                "created_at": ts,
                "provider": response.provider,
                "providerName": response.provider_name,
                "model": response.model,
                "modelName": response.model_name,
                "accountName": account.get("name"),
                "fallbackTrail": trail_dicts,
                "tokens": inp + out,
                "latencyMs": response.latency_ms
            }
            await db.aiweave_conversations.update_one(
                conv_query(user, scope_info, req.conversation_id),
                {
                    "$push": {
                        "messages": {"$each": [user_msg, assistant_msg], "$slice": -MAX_STORED_MESSAGES},
                        "model_history": {"$each": [response.model], "$slice": -MAX_STORED_HISTORY},
                        "provider_history": {"$each": [response.provider], "$slice": -MAX_STORED_HISTORY},
                        "execution_history": {"$each": [eid], "$slice": -MAX_STORED_HISTORY},
                        "fallback_history": {"$each": trail_dicts, "$slice": -MAX_STORED_HISTORY}
                    },
                    "$inc": {"token_usage.input_tokens": inp, "token_usage.output_tokens": out, "token_usage.total_tokens": inp + out},
                    "$set": {"updated_at": ts, "status": "ACTIVE"}
                }
            )
    return eid

_omni_engine = FallbackEngine(
    decrypt_fn=dec,
    touch_account_fn=touch,
    record_execution_fn=_omni_record_execution
)

@router.post("/omni")
async def omni_route(payload: OmniRequest, user=Depends(get_current_user)):
    """
    Universal AIWeave Omni Route.
    One normalized endpoint handling any provider, model="auto", automatic fallback, and streaming.
    """
    s = scope(user)
    if not mock_allowed(user, payload.mock_simulate_exhaustion):
        payload.mock_simulate_exhaustion = False
    key = take_slot(user, s)
    try:
        await ensure_env_accounts(user)
        cfg = await routing(user)
        accounts = in_use(await db.aiweave_provider_accounts.find(account_query(user), {"_id": 0}).to_list(500))
        if accounts and all(a.get("source") == "OFFICE" and a.get("status") == "AUTH_REQUIRED" for a in accounts):
            raise HTTPException(503, "Your office's own AI key was rejected by its provider. Replace it under Accounts.")
        discovered = await db.aiweave_provider_models.find(s, {"_id": 0}).to_list(1000)
    except BaseException:
        USAGE_LIMITER.release(key)
        raise

    if payload.stream:
        async def event_generator():
            try:
                async for chunk in _omni_engine.stream_request(payload, accounts, discovered, cfg, user=user, scope_info=s):
                    yield f"data: {chunk.model_dump_json()}\n\n"
            except Exception as ex:
                logger.exception("AIWeave stream failure: %s", ex)
                err = OmniStreamChunk(id=f"err-{uuid.uuid4().hex[:12]}", event="error",
                                      error={"code": "STREAM_FAILED", "message": "The AI response stream failed."})
                yield f"data: {err.model_dump_json()}\n\n"
            finally:
                USAGE_LIMITER.release(key)
            yield "data: [DONE]\n\n"

        return StreamingResponse(
            event_generator(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no", "Connection": "keep-alive"},
        )

    try:
        return await _omni_engine.execute_request(
            payload, accounts, discovered, cfg, user=user, scope_info=s
        )
    except ProviderError as pe:
        raise HTTPException(status_code=pe.status_code, detail=f"[{pe.kind}] {pe.message}")
    except Exception as ex:
        logger.exception("AIWeave Omni Route execution failure: %s", str(ex))
        raise HTTPException(status_code=500, detail="AIWeave could not complete this request.")
    finally:
        USAGE_LIMITER.release(key)
