"""Zip the GST Sphere Connector extension into the frontend's public downloads."""
import pathlib
import zipfile

root = pathlib.Path(__file__).resolve().parent / "gst-sphere-connector"
out = root.parents[1] / "frontend" / "public" / "downloads" / "gst-sphere-connector.zip"
out.parent.mkdir(parents=True, exist_ok=True)
with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
    for f in sorted(root.rglob("*")):
        if f.is_file():
            z.write(f, f"gst-sphere-connector/{f.relative_to(root)}")
print(out, out.stat().st_size, "bytes")
