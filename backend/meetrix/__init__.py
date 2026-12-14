"""Meetrix: voice dictation, meeting minutes, tasks/leads from speech, Q&A and self-learning vocabulary."""
from __future__ import annotations


def install(app) -> None:
    from .router import router

    app.include_router(router, prefix="/api")
