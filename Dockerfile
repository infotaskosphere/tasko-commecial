# Backend image for Railway (FastAPI + Playwright Chromium + OCR tools).
# Only the backend service builds from this file: the WhatsApp bridge service uses
# wa-bridge/ as its root folder, and the frontend stays on Vercel.
#
# Bookworm (Debian 12) is pinned because Playwright 1.44's --with-deps knows its packages.

# DocMatic "Remove background": the model is fetched and checked here, served to the browser, and runs there.
FROM python:3.12-slim-bookworm AS cutout
RUN pip install --no-cache-dir onnx==1.24.0 numpy==2.3.3
COPY backend/docmatic/fetch_cutout_model.py backend/docmatic/light_birefnet.py /tmp/
RUN python /tmp/fetch_cutout_model.py /tmp/cutout.onnx

FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright \
    ENV_MODE=production \
    MALLOC_ARENA_MAX=2

WORKDIR /app

# Archive extraction (RAR5 via 7-Zip), old Word files, and OCR (Tesseract + Poppler) —
# the same tools build.sh tried to add on Render.
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      7zip antiword catdoc tesseract-ocr poppler-utils ca-certificates \
 && rm -rf /var/lib/apt/lists/*

# DocMatic (PDF and Office tools): LibreOffice for Office files, Ghostscript for PDF/A, Indian-language OCR, and
# fonts, including ones the same width as Calibri, Cambria, Arial and Times so that pages break where they should.
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      libreoffice-writer-nogui libreoffice-calc-nogui libreoffice-impress-nogui ghostscript \
      tesseract-ocr-hin tesseract-ocr-guj tesseract-ocr-mar \
      fonts-noto-core fonts-dejavu-core fonts-liberation2 fonts-crosextra-carlito fonts-crosextra-caladea \
 && rm -rf /var/lib/apt/lists/*

# Python packages first, so code-only changes reuse this layer.
COPY requirements.txt ./
RUN pip install -r requirements.txt

# The backup reader (backend/ocr_backup.py). Without --no-deps it would add opencv-python beside the headless build.
# Starting it once here fails the build, not a client's upload, if it cannot run.
RUN pip install --no-deps rapidocr-onnxruntime==1.4.4 \
 && python -c "from rapidocr_onnxruntime import RapidOCR; RapidOCR()"

# Chromium for the IP India eFiling sign-in, plus the system libraries it needs.
RUN playwright install --with-deps chromium \
 && rm -rf /var/lib/apt/lists/*

COPY --from=cutout /tmp/cutout.onnx /opt/docmatic/cutout.onnx

COPY . .

# Railway sets PORT. Same start command as the live Render service.
CMD ["sh", "-c", "uvicorn backend.server:app --host 0.0.0.0 --port ${PORT:-8000}"]
