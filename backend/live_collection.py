"""A collection handle that looks up the database on every use.

``db.<name>`` picks the central or the licensee's own database at the moment it is accessed.
Storing it in a module-level constant (``CLIENTS = db.clients``) binds it once at server start,
before any user is known, so it keeps reading the shared database. Use this instead for
module-level names."""
from __future__ import annotations

from backend.dependencies import db


class LiveCollection:
    __slots__ = ("_name",)

    def __init__(self, name: str):
        self._name = name

    def __getattr__(self, attr):
        return getattr(getattr(db, self._name), attr)

    def __getitem__(self, key):
        return getattr(db, self._name)[key]
