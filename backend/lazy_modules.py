"""Stand-ins for heavy libraries that most requests never touch.

pandas (+numpy) takes ~55 MB. Imported at the top of a module it is loaded at startup in every worker, even
though only Excel/CSV imports and a few reports use it. `from backend.lazy_modules import pd, np` gives an object
that imports the real library the first time an attribute is used (pd.read_excel, pd.DataFrame, np.nan …) and
then behaves exactly like it. The PDF library fpdf2 is handled the same way (it imports numpy).
"""
from __future__ import annotations

import importlib
import types


class _LazyModule(types.ModuleType):
    def __init__(self, name: str):
        super().__init__(name)
        self.__dict__["_lazy_target"] = name
        self.__dict__["_lazy_module"] = None

    def _load(self) -> types.ModuleType:
        mod = self.__dict__["_lazy_module"]
        if mod is None:
            mod = importlib.import_module(self.__dict__["_lazy_target"])
            self.__dict__["_lazy_module"] = mod
        return mod

    def __getattr__(self, item):
        return getattr(self._load(), item)

    def __dir__(self):
        return dir(self._load())

    def __repr__(self) -> str:
        state = "loaded" if self.__dict__["_lazy_module"] is not None else "not loaded yet"
        return f"<lazy module {self.__dict__['_lazy_target']!r} ({state})>"


pd = _LazyModule("pandas")
np = _LazyModule("numpy")
fpdf = _LazyModule("fpdf")  # fpdf2 pulls numpy in with it
