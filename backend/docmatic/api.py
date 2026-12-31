"""DocMatic over plain JSON: /api/docmatic/... The work itself runs in a separate process for each job."""
from __future__ import annotations

import asyncio
import io
import json
import logging
import os
import signal
import shutil
import sys
import time
import zipfile
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response

from backend import server_memory
from backend.dependencies import get_current_user
from backend.docmatic import jobs
from backend.docmatic.common import KNOWN_TYPES, ext, stem
from backend.governance_core import get_user_permissions
from backend.models import User

router = APIRouter(prefix="/docmatic", tags=["DocMatic"])
logger = logging.getLogger("docmatic")

MAX_FILE, MAX_TOTAL, MAX_FILES = 40 * 1024 * 1024, 100 * 1024 * 1024, 30
TIME_LIMIT = 600
RUNNING = 2                       # jobs at once: each can take a few hundred MB of memory
QUEUE = 10
WORKER = Path(__file__).with_name("worker.py")
CUTOUT_MODEL = Path(os.environ.get("DOCMATIC_CUTOUT_MODEL") or "/opt/docmatic/cutout.onnx")
PICTURES = {".png": b"\x89PNG", ".jpg": b"\xff\xd8\xff", ".webp": b"RIFF"}      # what Remove background makes
TOOL_NAMES = ("merge", "split", "remove", "extract", "organise", "rotate", "numbers", "watermark", "crop", "scan",
              "compress", "repair", "ocr", "word", "jpg", "ppt", "excel", "html", "pdfword", "pdfjpg", "pdfppt",
              "pdfexcel", "pdfa", "markdown", "edit", "sign", "forms", "unlock", "protect", "redact", "compare",
              "summary", "translate", "workflow")
_waiting = 0
_slots: Optional[asyncio.Semaphore] = None


def _allowed(action: str):
    async def check(current_user: User = Depends(get_current_user)) -> User:
        if str(getattr(current_user, "role", "") or "").lower() == "admin":
            return current_user
        perms = get_user_permissions(current_user)
        flag = perms.get("can_view_docmatic")
        if flag is None:                                    # never set: as ROC Sphere
            flag = perms.get("can_view_roc_sphere")
        actions = (perms.get("governance_matrix") or {}).get("compliance.can_view_docmatic")
        if not flag or (isinstance(actions, list) and action not in actions):
            raise HTTPException(403, "You don't have access to this in DocMatic. Ask your admin to tick it in the "
                                     "Permission Matrix.")
        return current_user
    return check


VIEW, EXPORT = _allowed("view"), _allowed("export")


def _safe_name(name: str, fallback: str) -> str:
    """The uploaded name, kept (in any language) but never a path."""
    name = os.path.basename(str(name or "").replace("\\", "/")) or fallback
    suffix = ext(name) if ext(name) in KNOWN_TYPES else ""
    return stem(name) + suffix


async def _save(upload: UploadFile, target: Path, used: list) -> None:
    size = 0
    with open(target, "wb") as f:
        while True:
            piece = await upload.read(1024 * 1024)
            if not piece:
                break
            size += len(piece)
            used[0] += len(piece)
            if size > MAX_FILE:
                raise HTTPException(413, f"{upload.filename} is larger than {MAX_FILE // 1048576} MB.")
            if used[0] > MAX_TOTAL:
                raise HTTPException(413, f"Together the files are larger than {MAX_TOTAL // 1048576} MB. Add fewer at a time.")
            f.write(piece)
    if not size:
        raise HTTPException(422, f"{upload.filename} is empty.")


def _environment(folder: Path, tool: str) -> dict:
    """What the job process may see: no database address, no passwords, and the AI key only for the AI tools."""
    env = {"PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"), "HOME": str(folder),
           "TMPDIR": str(folder / "tmp"), "LANG": "C.UTF-8"}
    names = ["PLAYWRIGHT_BROWSERS_PATH", "DOCMATIC_CHROMIUM", "TESSDATA_PREFIX"]
    if tool in ("summary", "translate"):
        names += ["GROQ_API_KEY", "GROQ_MODEL", "DOCMATIC_GROQ_MODEL"]
    env.update({n: os.environ[n] for n in names if os.environ.get(n)})
    return env


async def run_job(folder: Path, job: dict) -> dict:
    global _slots, _waiting
    if _slots is None:
        _slots = asyncio.Semaphore(RUNNING)
    if _waiting >= QUEUE:
        raise HTTPException(429, "Many files are being worked on just now. Please try again in a minute.")
    (folder / "tmp").mkdir(exist_ok=True)
    (folder / "job.json").write_text(json.dumps(job, ensure_ascii=False), encoding="utf-8")
    _waiting += 1
    try:
        async with _slots:
            if not await asyncio.to_thread(server_memory.room_for, server_memory.READING_MB, 60):
                raise HTTPException(503, server_memory.SHORT)
            process = await asyncio.create_subprocess_exec(
                sys.executable, "-I", str(WORKER), str(folder / "job.json"), env=_environment(folder, job["tool"]),
                cwd=str(folder), stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE,
                start_new_session=True)
            try:
                with server_memory.watch(process.pid) as guard:
                    _, said = await asyncio.wait_for(process.communicate(), TIME_LIMIT)
                if guard.short:
                    raise HTTPException(503, server_memory.SHORT)
            except asyncio.TimeoutError:
                raise HTTPException(422, "This took too long. Try fewer pages or a smaller file.")
            finally:
                if process.returncode is None:               # stopped or abandoned: end it and whatever it started
                    try:
                        os.killpg(process.pid, signal.SIGKILL)
                    except (ProcessLookupError, AttributeError, PermissionError):
                        process.kill()
                    await process.wait()
    finally:
        _waiting -= 1
    try:
        result = json.loads((folder / "result.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        logger.error("DocMatic job %s ended without a result: %s", job["tool"], (said or b"")[-2000:])
        raise HTTPException(422, "This file could not be processed. It may be too large: try splitting it.")
    if said and b"Traceback" in said:
        logger.warning("DocMatic %s: %s", job["tool"], said[-3000:])
    if result.get("error"):
        raise HTTPException(422, result["error"])
    return result


async def _receive(folder: Path, files: List[UploadFile], extras: List[UploadFile]) -> tuple:
    if len(files) + len(extras) > MAX_FILES:
        raise HTTPException(422, f"At most {MAX_FILES} files at a time.")
    used = [0]
    (folder / "in").mkdir()
    inputs, others = [], {}
    for i, upload in enumerate(files):
        name = _safe_name(upload.filename, f"file {i + 1}")
        target = folder / "in" / f"{i:03d}{ext(name) if ext(name) in KNOWN_TYPES else ''}"
        await _save(upload, target, used)
        inputs.append({"path": str(target), "name": name})
    for i, upload in enumerate(extras):
        target = folder / "in" / f"extra{i:03d}{ext(upload.filename or '') if ext(upload.filename or '') in KNOWN_TYPES else ''}"
        await _save(upload, target, used)
        others[stem(upload.filename or str(i))] = str(target)
    return inputs, others


def _options(text: str) -> dict:
    if len(text) > 2_000_000:
        raise HTTPException(413, "That is too much at once.")
    try:
        data = json.loads(text or "{}")
    except ValueError:
        raise HTTPException(422, "The settings could not be read. Please try again.")
    if not isinstance(data, dict):
        raise HTTPException(422, "The settings could not be read. Please try again.")
    return data


@router.post("/run")
async def run_tool(tool: str = Form(...), options: str = Form("{}"), download: str = Form("each"),
                   files: List[UploadFile] = File(default=[]), extras: List[UploadFile] = File(default=[]),
                   user: User = Depends(EXPORT)):
    if tool not in TOOL_NAMES:
        raise HTTPException(422, "Unknown tool.")
    if download not in ("each", "zip", "pdf", "word"):
        download = "each"
    jobs.purge()
    key, folder = jobs.new_folder()
    try:
        inputs, others = await _receive(folder, files, extras)
        result = await run_job(folder, {"tool": tool, "options": _options(options), "extras": others,
                                        "download": download, "inputs": inputs, "folder": str(folder)})
        made = [{"path": f["path"], "name": f["name"], "size": os.path.getsize(f["path"])} for f in result["files"]]
        shutil.rmtree(folder / "in", ignore_errors=True)         # the uploads are not needed any more
        shutil.rmtree(folder / "tmp", ignore_errors=True)
        (folder / "job.json").unlink(missing_ok=True)           # it may hold a password
    except BaseException:
        jobs.drop(key)
        raise
    _register(key, user, tool, made)
    return {"job": key, "files": [{"i": i, "name": f["name"], "size": f["size"]} for i, f in enumerate(made)],
            "notes": result.get("notes") or [], "text": result.get("text") or ""}


def _register(key: str, user: User, tool: str, made: list) -> None:
    """Note the results, for downloading and for the super admin's computer to take its copy."""
    # through desktop_agent, which loads the desktop modules in their right order
    from backend.desktop_agent import _desktop_doc_history as history

    jobs.JOBS[key] = {"user_id": str(user.id), "user_name": str(getattr(user, "full_name", "") or ""),
                      "firm": history._firm(user), "tool": tool, "files": made, "made": time.time(), "kept": False}


@router.get("/cutout-model")
async def cutout_model(user: User = Depends(VIEW)):
    """The model for Remove background. The browser fetches it once and then works on its own."""
    if not CUTOUT_MODEL.is_file():
        raise HTTPException(503, "The background remover is not installed on the server yet.")
    # "identity": the file hardly shrinks, and compressing 90 MB on the fly would hold up everyone else
    return FileResponse(CUTOUT_MODEL, media_type="application/octet-stream",
                        headers={"Content-Encoding": "identity", "Cache-Control": "private, max-age=31536000"})


@router.post("/keep")
async def keep_pictures(files: List[UploadFile] = File(...), user: User = Depends(EXPORT)):
    """Finished cut-outs made in the browser, so that the super admin's computer gets its copy of them too."""
    jobs.purge()
    key, folder = jobs.new_folder()
    try:
        inputs, _ = await _receive(folder, files, [])
        made = []
        for f in inputs:
            with open(f["path"], "rb") as opened:
                start = opened.read(4)
            if ext(f["name"]) not in PICTURES or not start.startswith(PICTURES[ext(f["name"])]):
                raise HTTPException(422, "Only the finished PNG, JPG or WEBP pictures are kept.")
            made.append({"path": f["path"], "name": f["name"], "size": os.path.getsize(f["path"])})
    except BaseException:
        jobs.drop(key)
        raise
    _register(key, user, "cutout", made)
    return {"kept": len(made)}


async def _look(tool: str, upload: UploadFile, options: dict) -> dict:
    jobs.purge()
    key, folder = jobs.new_folder()
    try:
        inputs, _ = await _receive(folder, [upload], [])
        return (await run_job(folder, {"tool": tool, "options": options, "download": "each", "inputs": inputs,
                                       "folder": str(folder)}))["data"]
    finally:
        jobs.drop(key)


@router.post("/pages")
async def page_pictures(file: UploadFile = File(...), start: int = Form(1), count: int = Form(24),
                        width: int = Form(240), password: str = Form(""), user: User = Depends(VIEW)):
    """Small pictures of some pages, to pick, order or mark them on screen."""
    return await _look("_pages", file, {"start": start, "count": min(48, max(1, count)),
                                        "width": min(1200, max(100, width)), "password": password})


@router.post("/fields")
async def form_fields(file: UploadFile = File(...), suggest: bool = Form(False), user: User = Depends(VIEW)):
    return await _look("_fields", file, {"suggest": suggest})


def _mine(key: str, user: User) -> dict:
    job = jobs.JOBS.get(key)
    if not job or job["user_id"] != str(user.id):
        raise HTTPException(404, "These files are no longer on the server. Run the tool again.")
    return job


@router.get("/job/{key}/zip")
async def download_zip(key: str, name: str = "DocMatic", user: User = Depends(EXPORT)):
    job = _mine(key, user)

    def pack() -> bytes:
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as z:
            for f in job["files"]:
                z.write(f["path"], f["name"])
        return buffer.getvalue()

    return Response(await asyncio.to_thread(pack), media_type="application/zip",
                    headers={"Content-Disposition": "attachment; filename=\"DocMatic.zip\""})


@router.get("/job/{key}/{index}")
async def download_one(key: str, index: int, user: User = Depends(EXPORT)):
    job = _mine(key, user)
    if not 0 <= index < len(job["files"]):
        raise HTTPException(404, "That file is not there.")
    f = job["files"][index]
    return FileResponse(f["path"], filename=f["name"], media_type="application/octet-stream")
