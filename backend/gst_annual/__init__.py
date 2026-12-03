"""GST Sphere annual returns: GSTR-9 (annual return) and GSTR-9C (reconciliation statement).

    parsers.py   zero-prep ingestion: GSTN JSON (GSTR-1/3B/2B), registers, trial balance, PDFs, ZIPs
    engine.py    4-way reconciliation, ITC classification, exception schedules, risk checks
    tables.py    GSTR-9 / GSTR-9C table builders (portal | books | final for every cell)
    exports.py   GSTN-style JSON with validation, Excel working-paper pack
    router.py    API (/api/gst-annual/...)
"""
