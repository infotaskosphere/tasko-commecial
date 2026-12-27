"""Compress, repair and OCR."""
from __future__ import annotations

import io
import os
import shutil
import subprocess

from backend.docmatic.common import (MAX_PAGES, MAX_RENDER_PAGES, Problem, choice, stamp, write, writer_from)
from backend.docmatic.render import draw, ocr_languages, ocr_text_layer, opened, upright_copy

LEVELS = {"recommended": (150, 70), "smallest": (96, 45), "best": (220, 85)}      # dots per inch, JPEG quality


def human(size: int) -> str:
    return f"{size / 1048576:.1f} MB" if size >= 1048576 else f"{max(1, round(size / 1024))} KB"


def _smaller_pictures(pdf, dpi: int, quality: int) -> None:
    import pikepdf
    from PIL import Image

    longest_inches = max(max(float(p.mediabox[2]) - float(p.mediabox[0]),
                             float(p.mediabox[3]) - float(p.mediabox[1])) for p in pdf.pages) / 72
    limit = max(600, int(longest_inches * dpi))
    for obj in list(pdf.objects):
        try:
            if not isinstance(obj, pikepdf.Stream) or obj.get("/Subtype") != pikepdf.Name.Image:
                continue
            if obj.get("/ImageMask") or "/Mask" in obj or "/Decode" in obj or obj.get("/BitsPerComponent") != 8:
                continue
            if "/SMask" in obj and "/Matte" in obj.SMask:
                continue
            space = obj.get("/ColorSpace")
            if isinstance(space, pikepdf.Array) and space and space[0] == pikepdf.Name.ICCBased:
                if int(space[1].get("/N", 0)) not in (1, 3):
                    continue
            elif space not in (pikepdf.Name.DeviceRGB, pikepdf.Name.DeviceGray):
                continue
            picture = pikepdf.PdfImage(obj).as_pil_image()
            if picture.mode not in ("RGB", "L"):
                continue
            scale = limit / max(picture.size)
            if scale < 1:
                picture = picture.resize((max(1, round(picture.width * scale)), max(1, round(picture.height * scale))),
                                         Image.LANCZOS)
            packed = io.BytesIO()
            picture.save(packed, "JPEG", quality=quality, optimize=True)
            data = packed.getvalue()
            if len(data) >= len(obj.read_raw_bytes()) * 0.9:
                continue
            obj.write(data, filter=pikepdf.Name.DCTDecode)
            obj.Width, obj.Height = picture.width, picture.height
            obj.ColorSpace = pikepdf.Name.DeviceRGB if picture.mode == "RGB" else pikepdf.Name.DeviceGray
            obj.BitsPerComponent = 8
            if "/DecodeParms" in obj:
                del obj["/DecodeParms"]
        except Exception:                             # an unusual picture is left exactly as it was
            continue


def compress(inputs, options, extras, out):
    import pikepdf

    dpi, quality = LEVELS[choice(options.get("level"), tuple(LEVELS))]
    for item in inputs:
        before = os.path.getsize(item["path"])
        target = out.path(item["name"], "pdf")
        try:
            pdf = pikepdf.open(item["path"])
        except pikepdf.PasswordError as e:
            raise Problem(f"{item['name']} is password protected. Open it with Unlock PDF first.") from e
        except pikepdf.PdfError as e:
            raise Problem(f"{item['name']} could not be read. Try Repair PDF first.") from e
        with pdf:
            _smaller_pictures(pdf, dpi, quality)
            pdf.remove_unreferenced_resources()
            pdf.save(target, compress_streams=True, recompress_flate=True,
                     object_stream_mode=pikepdf.ObjectStreamMode.generate)
        after = os.path.getsize(target)
        if after >= before:
            shutil.copyfile(item["path"], target)
            out.note(f"{item['name']} is already as small as this level can make it ({human(before)}).")
        else:
            out.note(f"{item['name']}: {human(before)} → {human(after)} ({round(100 - after * 100 / before)}% smaller).")


def repair(inputs, options, extras, out):
    import pikepdf

    for item in inputs:
        target = out.path(item["name"], "pdf")
        pages = 0
        try:
            with pikepdf.open(item["path"]) as pdf:   # qpdf rebuilds a broken index by itself
                pages = len(pdf.pages)
                if pages:
                    pdf.save(target)
        except pikepdf.PasswordError as e:
            raise Problem(f"{item['name']} is password protected. Open it with Unlock PDF first.") from e
        except Exception:
            pages = 0
        if not pages:
            subprocess.run(["gs", "-dSAFER", "-dBATCH", "-dNOPAUSE", "-dQUIET", "-sDEVICE=pdfwrite",
                            f"-sOutputFile={target}", item["path"]], capture_output=True, timeout=240)
            try:
                with pikepdf.open(target) as pdf:
                    pages = len(pdf.pages)
            except Exception:
                pages = 0
        if not pages:
            raise Problem(f"Nothing could be recovered from {item['name']}. It is damaged beyond repair.")
        out.note(f"{item['name']}: {pages} page{'s' if pages != 1 else ''} recovered. Please look through them.")


def ocr(inputs, options, extras, out):
    lang = ocr_languages(options.get("language"))
    again = bool(options.get("all_pages"))
    for item in inputs:
        flat = upright_copy(item["path"], item["name"], str(out.folder), MAX_RENDER_PAGES)
        writer = writer_from(flat, item["name"], MAX_PAGES)
        read = 0
        with opened(flat) as doc:
            for i, page in enumerate(writer.pages):
                sheet = doc[i]
                words = sheet.get_textpage().get_text_range().strip()
                sheet.close()
                if len(words) > 20 and not again:
                    continue
                picture = draw(doc, i, 300, longest=5000)
                dpi = round(picture.width * 72 / float(page.cropbox.width))
                stamp(page, ocr_text_layer(picture, lang, dpi, str(out.folder)))
                read += 1
        os.unlink(flat)
        write(writer, out.path(item["name"], "pdf"))
        out.note(f"{item['name']}: {read} scanned page{'s' if read != 1 else ''} made searchable."
                 if read else f"{item['name']} already has selectable text on every page.")
