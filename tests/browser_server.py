"""Serve the production build and real application over loopback during browser tests."""
from pathlib import Path
import sys

from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
import uvicorn

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.main import app


dist = ROOT / "dist"
app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")


@app.get("/{path:path}", include_in_schema=False)
def frontend(path: str):
    asset = (dist / path).resolve()
    return FileResponse(asset if asset.is_relative_to(dist) and asset.is_file() else dist / "index.html")


if __name__ == "__main__":
    port, cert, key = sys.argv[1:]
    uvicorn.run(app, host="127.0.0.1", port=int(port), ssl_certfile=cert, ssl_keyfile=key, proxy_headers=False)
