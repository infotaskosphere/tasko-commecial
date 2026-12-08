# Backend image for Railway (FastAPI + Playwright Chromium + OCR tools).
# Only the backend service builds from this file: the WhatsApp bridge service uses
# wa-bridge/ as its root folder, and the frontend stays on Vercel.
#
# Bookworm (Debian 12) is pinned because Playwright 1.44's --with-deps knows its packages.
FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright \
    ENV_MODE=production

WORKDIR /app

# Archive extraction (RAR5 via 7-Zip), old Word files, and OCR (Tesseract + Poppler) —
# the same tools build.sh tried to add on Render.
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      7zip antiword catdoc tesseract-ocr poppler-utils ca-certificates \
 && rm -rf /var/lib/apt/lists/*

# Python packages first, so code-only changes reuse this layer.
COPY requirements.txt ./
RUN pip install -r requirements.txt

# Chromium for the IP India eFiling sign-in, plus the system libraries it needs.
RUN playwright install --with-deps chromium \
 && rm -rf /var/lib/apt/lists/*

COPY . .

# Railway sets PORT. Same start command as the live Render service.
CMD ["sh", "-c", "uvicorn backend.server:app --host 0.0.0.0 --port ${PORT:-8000}"]
