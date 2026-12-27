"""To PDF: Word, PowerPoint and Excel (LibreOffice), pictures, phone scans and web pages."""
from __future__ import annotations

import ipaddress
import os
import shutil
import socket
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from backend.docmatic.common import IMAGE_TYPES, Problem, choice, ext, pdf_canvas

# ── Office files ─────────────────────────────────────────────────────────────

_ZIP, _OLE = b"PK\x03\x04", b"\xd0\xcf\x11\xe0"
_SIGNS = {".docx": (_ZIP,), ".pptx": (_ZIP,), ".xlsx": (_ZIP,), ".doc": (_OLE, b"{\\rtf"), ".ppt": (_OLE,), ".xls": (_OLE,)}

_LOCKED_DOWN = """<?xml version="1.0" encoding="UTF-8"?>
<oor:items xmlns:oor="http://openoffice.org/2001/registry">
<item oor:path="/org.openoffice.Office.Common/Security/Scripting"><prop oor:name="MacroSecurityLevel" oor:op="fuse"><value>3</value></prop></item>
<item oor:path="/org.openoffice.Office.Common/Security/Scripting"><prop oor:name="DisableMacrosExecution" oor:op="fuse"><value>true</value></prop></item>
<item oor:path="/org.openoffice.Office.Common/Security/Scripting"><prop oor:name="BlockUntrustedRefererLinks" oor:op="fuse"><value>true</value></prop></item>
<item oor:path="/org.openoffice.Office.Writer/Content/Update"><prop oor:name="Link" oor:op="fuse"><value>0</value></prop></item>
<item oor:path="/org.openoffice.Office.Calc/Content/Update"><prop oor:name="Link" oor:op="fuse"><value>1</value></prop></item>
</oor:items>
"""


def check_office(path: str, name: str) -> str:
    kind = ext(name)
    if kind not in _SIGNS:
        raise Problem(f"{name} is not a Word, PowerPoint or Excel file.")
    with open(path, "rb") as f:
        head = f.read(8)
    if not any(head.startswith(sign) for sign in _SIGNS[kind]):
        raise Problem(f"{name} could not be opened. It may be password protected, or not really a {kind[1:].upper()} file.")
    return kind


def soffice(source: str, kind: str, to: str, folder: str, timeout: int = 180) -> str:
    """Convert with a throw-away, locked down LibreOffice profile. Returns the made file."""
    work = Path(tempfile.mkdtemp(dir=folder))
    (work / "profile" / "user").mkdir(parents=True)
    (work / "profile" / "user" / "registrymodifications.xcu").write_text(_LOCKED_DOWN, encoding="utf-8")
    shutil.copyfile(source, work / f"in{kind}")
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(work), "LANG": "C.UTF-8"}
    command = ["soffice", f"-env:UserInstallation=file://{work / 'profile'}", "--headless", "--invisible",
               "--norestore", "--nolockcheck", "--convert-to", to, "--outdir", str(work), str(work / f"in{kind}")]
    try:
        subprocess.run(command, env=env, capture_output=True, timeout=timeout)
    except FileNotFoundError as e:
        raise Problem("The server cannot open Office files just now.") from e
    except subprocess.TimeoutExpired as e:
        raise Problem("This file takes too long to open. Make it smaller and try again.") from e
    made = work / f"in.{to.split(':')[0]}"
    if not made.is_file() or not made.stat().st_size:
        raise Problem("The file could not be converted. It may be damaged or password protected.")
    return str(made)


def office_to_pdf(path: str, name: str, folder: str | None = None, *, sheet_per_page: bool = False) -> str:
    kind = check_office(path, name)
    to = "pdf"
    if sheet_per_page and kind in (".xls", ".xlsx"):
        to = 'pdf:calc_pdf_Export:{"SinglePageSheets":{"type":"boolean","value":"true"}}'
    return soffice(path, kind, to, folder or os.path.dirname(path))


def _office_tool(kinds, what):
    def tool(inputs, options, extras, out):
        for item in inputs:
            if ext(item["name"]) not in kinds:
                raise Problem(f"{item['name']} is not {what} file.")
            made = office_to_pdf(item["path"], item["name"], str(out.folder),
                                 sheet_per_page=bool(options.get("sheet_per_page")))
            shutil.move(made, out.path(item["name"], "pdf"))
    return tool


word = _office_tool((".doc", ".docx"), "a Word")
powerpoint = _office_tool((".ppt", ".pptx"), "a PowerPoint")
excel = _office_tool((".xls", ".xlsx"), "an Excel")


# ── Pictures ─────────────────────────────────────────────────────────────────

SIZES = {"a4": (595.28, 841.89), "letter": (612.0, 792.0)}
MARGINS = {"none": 0.0, "small": 20.0, "big": 40.0}


def picture_frames(path: str, name: str, folder: str):
    """Every picture in the file (a TIFF can hold several), upright: (file to embed, width, height, dpi)."""
    from PIL import Image, ImageOps, ImageSequence

    Image.MAX_IMAGE_PIXELS = 60_000_000
    if ext(name) not in IMAGE_TYPES:
        raise Problem(f"{name} is not a picture. Use JPG, PNG, WEBP, TIFF, BMP or GIF.")
    try:
        with Image.open(path) as source:
            dpi = source.info.get("dpi", (96, 96))[0] or 96
            turned = (source.getexif().get(274) or 1) != 1
            if source.format == "JPEG" and not turned and source.mode in ("RGB", "L"):
                yield path, source.width, source.height, dpi      # embedded byte for byte: nothing is lost
                return
            for i, frame in enumerate(ImageSequence.Iterator(source)):
                if i >= 100 or (i and source.format == "GIF"):
                    break
                picture = ImageOps.exif_transpose(frame.copy())
                if picture.mode in ("RGBA", "LA", "P"):
                    picture = picture.convert("RGBA")
                    kind = "png"
                else:
                    picture = picture.convert("RGB")
                    kind = "jpg" if source.format == "JPEG" else "png"
                handle, target = tempfile.mkstemp(suffix=f".{kind}", dir=folder)
                os.close(handle)
                picture.save(target, quality=95) if kind == "jpg" else picture.save(target)
                yield target, picture.width, picture.height, dpi
    except Problem:
        raise
    except Exception as e:
        raise Problem(f"{name} could not be read as a picture.") from e


def _pictures_pdf(frames, size: str, orientation: str, margin: float, target) -> None:
    pdf = None
    for source, w, h, dpi in frames:
        if size == "fit":
            dpi = dpi if 72 <= dpi <= 600 else 96
            k = min(72 / dpi, 14000 / max(w, h))
            page = (w * k + 2 * margin, h * k + 2 * margin)
        else:
            page = SIZES[size]
            if orientation == "landscape" or (orientation == "auto" and w > h):
                page = page[::-1]
        if pdf is None:
            pdf = pdf_canvas(*page)
        else:
            pdf.add_page(format=page)
        scale = min((page[0] - 2 * margin) / w, (page[1] - 2 * margin) / h)
        pdf.image(source, (page[0] - w * scale) / 2, (page[1] - h * scale) / 2, w * scale, h * scale)
    if pdf is None:
        raise Problem("There is no picture to put on a page.")
    pdf.output(str(target))


def images(inputs, options, extras, out):
    size = choice(options.get("size"), ("a4", "letter", "fit"))
    orientation = choice(options.get("orientation"), ("auto", "portrait", "landscape"))
    margin = MARGINS[choice(options.get("margin"), tuple(MARGINS))]
    for item in inputs:
        _pictures_pdf(picture_frames(item["path"], item["name"], str(out.folder)), size, orientation, margin,
                      out.path(item["name"], "pdf"))


# ── Phone photos of paper ────────────────────────────────────────────────────

def find_sheet(picture):
    """The four corners of the sheet of paper in a photo, or None."""
    import cv2
    import numpy as np

    k = 700 / max(picture.shape[:2])
    small = cv2.resize(picture, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
    grey = cv2.GaussianBlur(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY), (5, 5), 0)
    _, bright = cv2.threshold(grey, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    edges = cv2.dilate(cv2.Canny(grey, 40, 120), np.ones((3, 3), np.uint8), iterations=2)
    for mask in (edges, cv2.morphologyEx(bright, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))):
        found, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        for contour in sorted(found, key=cv2.contourArea, reverse=True)[:5]:
            area = cv2.contourArea(contour)
            shape = cv2.approxPolyDP(contour, 0.02 * cv2.arcLength(contour, True), True)
            if len(shape) == 4 and cv2.isContourConvex(shape) and 0.2 < area / grey.size < 0.985:
                return shape.reshape(4, 2).astype("float32") / k
    return None


def straighten(picture, corners):
    import cv2
    import numpy as np

    total, diff = corners.sum(axis=1), np.diff(corners, axis=1).ravel()
    tl, br, tr, bl = (corners[total.argmin()], corners[total.argmax()], corners[diff.argmin()], corners[diff.argmax()])
    w = int(max(np.linalg.norm(tr - tl), np.linalg.norm(br - bl)))
    h = int(max(np.linalg.norm(bl - tl), np.linalg.norm(br - tr)))
    if w < 100 or h < 100:
        return picture
    target = np.array([[0, 0], [w - 1, 0], [w - 1, h - 1], [0, h - 1]], dtype="float32")
    turn = cv2.getPerspectiveTransform(np.array([tl, tr, br, bl], dtype="float32"), target)
    return cv2.warpPerspective(picture, turn, (w, h))


def clean_paper(picture, mode: str):
    """Even out shadows so the paper is white; `grey` and `bw` for the look of a photocopy."""
    import cv2
    import numpy as np

    if mode == "original":
        return picture
    planes = []
    for plane in cv2.split(picture):
        ground = cv2.medianBlur(cv2.dilate(plane, np.ones((7, 7), np.uint8)), 31)
        planes.append(cv2.divide(plane, ground, scale=255))
    flat = cv2.merge(planes)
    if mode == "color":
        return flat
    grey = cv2.cvtColor(flat, cv2.COLOR_BGR2GRAY)
    if mode == "grey":
        return grey
    return cv2.adaptiveThreshold(grey, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 35, 12)


def scan(inputs, options, extras, out):
    import cv2

    mode = choice(options.get("mode"), ("color", "grey", "bw", "original"))
    crop = options.get("crop", True) is not False
    missed = []
    for item in inputs:
        frames = []
        for source, _, _, _ in picture_frames(item["path"], item["name"], str(out.folder)):
            picture = cv2.imread(source, cv2.IMREAD_COLOR)
            if picture is None:
                raise Problem(f"{item['name']} could not be read as a picture.")
            corners = find_sheet(picture) if crop else None
            if corners is not None:
                picture = straighten(picture, corners)
            elif crop:
                missed.append(item["name"])
            if max(picture.shape[:2]) > 2600:
                k = 2600 / max(picture.shape[:2])
                picture = cv2.resize(picture, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
            picture = clean_paper(picture, mode)
            handle, target = tempfile.mkstemp(suffix=".png" if mode == "bw" else ".jpg", dir=str(out.folder))
            os.close(handle)
            cv2.imwrite(target, picture, [cv2.IMWRITE_JPEG_QUALITY, 88])
            frames.append((target, picture.shape[1], picture.shape[0], 200))
        _pictures_pdf(frames, "a4", "auto", 0.0, out.path(item["name"], "pdf"))
    if missed:
        out.note("The edges of the paper were not found in: " + ", ".join(dict.fromkeys(missed))
                 + ". The whole photo was kept.")


# ── Web pages ────────────────────────────────────────────────────────────────

RESOURCE_LIMIT, TOTAL_LIMIT, MAX_REQUESTS = 15 * 1048576, 60 * 1048576, 300


def public_address(host: str, port: int) -> str:
    """The address to connect to, refusing the server's own network (so a link can never read internal services)."""
    try:
        found = {info[4][0].split("%")[0] for info in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)}
    except (socket.gaierror, UnicodeError) as e:
        raise Problem(f"The address {host} was not found.") from e
    for text in found:
        address = ipaddress.ip_address(text)
        address = getattr(address, "ipv4_mapped", None) or address
        if not address.is_global or address.is_multicast or address.is_reserved:
            raise Problem("Only public web addresses can be turned into a PDF.")
    if not found:
        raise Problem(f"The address {host} was not found.")
    return sorted(found, key=lambda a: ":" in a)[0]


def fetch(url: str, headers: dict, hops: int = 5):
    """GET through addresses checked one by one, following redirects ourselves: (status, headers, body)."""
    import httpx

    for _ in range(hops + 1):
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https") or not parts.hostname or parts.username or parts.password:
            raise Problem("Type a web address starting with https:// or http://.")
        port = parts.port or (443 if parts.scheme == "https" else 80)
        address = public_address(parts.hostname, port)
        where = f"[{address}]" if ":" in address else address
        target = f"{parts.scheme}://{where}:{port}{parts.path or '/'}" + (f"?{parts.query}" if parts.query else "")
        sent = {k: v for k, v in headers.items() if k.lower() in ("user-agent", "accept", "accept-language")}
        sent["Host"] = parts.netloc
        with httpx.Client(trust_env=False, timeout=20, verify=True) as client:
            with client.stream("GET", target, headers=sent, extensions={"sni_hostname": parts.hostname}) as reply:
                if reply.status_code in (301, 302, 303, 307, 308) and reply.headers.get("location"):
                    url = urljoin(url, reply.headers["location"])
                    continue
                body = bytearray()
                for piece in reply.iter_bytes():
                    body.extend(piece)
                    if len(body) > RESOURCE_LIMIT:
                        raise Problem("Something on that page is too large.")
                kept = {k: v for k, v in reply.headers.items()
                        if k.lower() in ("content-type", "content-language", "access-control-allow-origin")}
                return reply.status_code, kept, bytes(body), url
    raise Problem("That address redirects too many times.")


def render_web(target, *, url: str = "", html: str = "", paper: str = "A4", landscape: bool = False,
               margin: float = 10) -> None:
    """Chromium with scripts off and no network of its own: every file it asks for goes through `fetch`."""
    from playwright.sync_api import sync_playwright

    used = {"bytes": 0, "requests": 0}
    first: dict = {}
    if url:                              # follow redirects first: the browser never re-asks us for a redirected page
        status, headers, body, url = fetch(url, {"accept": "text/html,application/xhtml+xml,*/*;q=0.8"})
        if status >= 400:
            raise Problem(f"That page answered with an error ({status}).")
        first[url] = (status, headers, body)

    def answer(route):
        request = route.request
        used["requests"] += 1
        try:
            if not url or request.method != "GET" or used["requests"] > MAX_REQUESTS or used["bytes"] > TOTAL_LIMIT:
                return route.abort()
            if request.url in first:
                status, headers, body = first[request.url]
            else:
                status, headers, body, _ = fetch(request.url, request.headers)
            used["bytes"] += len(body)
            return route.fulfill(status=status, headers=headers, body=body)
        except Exception:
            return route.abort()

    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": tempfile.gettempdir(), "LANG": "C.UTF-8"}
    if os.environ.get("PLAYWRIGHT_BROWSERS_PATH"):
        env["PLAYWRIGHT_BROWSERS_PATH"] = os.environ["PLAYWRIGHT_BROWSERS_PATH"]
    with sync_playwright() as play:
        browser = play.chromium.launch(
            env=env, executable_path=os.environ.get("DOCMATIC_CHROMIUM") or None,
            proxy={"server": "http://127.0.0.1:9", "bypass": "<-loopback>"},        # a dead end for anything unasked
            args=["--force-webrtc-ip-handling-policy=disable_non_proxied_udp", "--disable-background-networking"])
        try:
            context = browser.new_context(java_script_enabled=False, service_workers="block", accept_downloads=False,
                                          viewport={"width": 1100, "height": 1400})
            context.route("**/*", answer)
            page = context.new_page()
            try:
                if url:
                    page.goto(url, wait_until="load", timeout=45000)
                else:
                    page.set_content(html, wait_until="load", timeout=45000)
            except Exception as e:
                raise Problem("That page could not be opened.") from e
            page.emulate_media(media="screen")
            side = f"{margin}mm"
            page.pdf(path=str(target), format=paper, landscape=landscape, print_background=True,
                     margin={"top": side, "right": side, "bottom": side, "left": side})
        finally:
            browser.close()


def web(inputs, options, extras, out):
    paper = {"a4": "A4", "letter": "Letter"}[choice(options.get("size"), ("a4", "letter"))]
    landscape = options.get("orientation") == "landscape"
    margin = MARGINS[choice(options.get("margin"), tuple(MARGINS), "small")] * 25.4 / 72
    url = str(options.get("url") or "").strip()
    if url and "://" not in url:
        url = "https://" + url
    if not url and not inputs:
        raise Problem("Choose a saved web page (.html), or type its address.")
    if url:
        host = urlsplit(url).hostname or "web page"
        render_web(out.path(host, "pdf"), url=url, paper=paper, landscape=landscape, margin=margin)
    for item in inputs:
        if ext(item["name"]) not in (".html", ".htm"):
            raise Problem(f"{item['name']} is not a web page file.")
        with open(item["path"], "rb") as f:
            raw = f.read(5 * 1048576)
        render_web(out.path(item["name"], "pdf"), html=raw.decode("utf-8", errors="replace"), paper=paper,
                   landscape=landscape, margin=margin)
    out.note("Pages are drawn with their scripts switched off, for safety. A page built entirely by scripts may look empty.")
