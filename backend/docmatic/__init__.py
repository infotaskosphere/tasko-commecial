"""DocMatic: PDF and Office tools (CompliGenie).

Every job runs in its own process (`worker.py`) inside a temporary folder that is removed afterwards, so a damaged
or hostile file can never take the server down, and nothing is stored in the database.
"""
