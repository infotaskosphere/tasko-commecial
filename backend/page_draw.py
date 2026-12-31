"""Pages and photos drawn at a sensible size, one PDF page at a time.

* Scanner apps on phones make PDF pages metres wide (one point for every pixel of the photo). Drawn at 200 dots per
  inch such a page took over 1 GB of memory and stopped the server. dpi_for() brings those down to an A4 sheet.
* PDFium, which draws the pages for pdfplumber, cannot be used by two threads at once: the whole program crashes.
  Importing this module puts a lock around it, and the size limit, for every to_image() in the program.
* photo() opens a photograph without first unpacking all of its (often 12 to 100 million) pixels.
"""
from __future__ import annotations

import io
import logging
import threading
from typing import Any, Optional

logger = logging.getLogger(__name__)

BIG_PAGE = 1300                      # points: longer than A3, so the page size says nothing about the print
A4_LONG = 842                        # points
PHOTO = 3500                         # pixels on the long side; an A4 sheet at 300 dpi
_PDFIUM = threading.RLock()


def _fitting(dpi: float, longest: float) -> float:
    return round(dpi * A4_LONG / longest, 1) if longest > BIG_PAGE else dpi


def dpi_for(raw: bytes, dpi: float, first: int = 1, last: Optional[int] = None, password: Optional[str] = None) -> float:
    """The dpi to draw pages `first` to `last` (from 1) at: `dpi` itself, or less for pages larger than A3."""
    try:
        import pypdfium2
        with _PDFIUM:
            pdf = pypdfium2.PdfDocument(raw, password=password)
            try:
                pages = range(first - 1, min(last or first, len(pdf)))
                return _fitting(dpi, max((max(pdf.get_page_size(i)) for i in pages), default=0))
            finally:
                pdf.close()
    except Exception as exc:                     # the drawing itself will say what is wrong with the file
        logger.info("page size not known: %s", type(exc).__name__)
        return dpi


def photo(raw: bytes, longest: int = PHOTO, mode: str = "RGB") -> Any:
    """A photograph, upright, no longer than `longest` pixels."""
    from PIL import Image, ImageOps
    picture = Image.open(io.BytesIO(raw))
    if picture.format == "JPEG":
        picture.draft(mode if mode in ("L", "RGB") else "RGB", (longest, longest))      # never smaller than asked
    picture.thumbnail((longest, longest))
    return ImageOps.exif_transpose(picture).convert(mode)


def _install() -> None:
    from pdfplumber import display

    original = display.get_page_image
    if getattr(original, "_onenexa", False):
        return

    def get_page_image(stream, path, page_ix, resolution, password, *args, **kwargs):
        import pypdfium2
        with _PDFIUM:
            try:
                if not path:
                    stream.seek(0)
                pdf = pypdfium2.PdfDocument(path or stream, password=password)
                try:
                    resolution = _fitting(resolution, max(pdf.get_page_size(page_ix)))
                finally:
                    pdf.close()
            except Exception:                    # the original gives the proper error
                pass
            return original(stream, path, page_ix, resolution, password, *args, **kwargs)

    get_page_image._onenexa = True
    display.get_page_image = get_page_image


try:
    _install()
except Exception:                                # a reader without pdfplumber still works
    logger.warning("page drawing could not be guarded", exc_info=True)
