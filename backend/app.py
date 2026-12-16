"""Treehouse designer API + static web app.

Run:  python3 -m uvicorn backend.app:app --host 0.0.0.0 --port 8791
"""
from __future__ import annotations

import json
import re
import shutil
import threading
import time
import traceback
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .pipeline import run

ROOT = Path(__file__).resolve().parents[1]
SCANS = ROOT / "data" / "scans"
WEB = ROOT / "web"
SCANS.mkdir(parents=True, exist_ok=True)



@asynccontextmanager
async def lifespan(_: FastAPI):
    # A scan that was mid-processing when the server stopped still has its video on
    # disk, so pick it back up instead of leaving it stuck at "working".
    for d in SCANS.iterdir():
        f = d / "status.json"
        if d.is_dir() and f.exists():
            s = json.loads(f.read_text())
            if s.get("state") == "working":
                circ = s.get("circumference_in")
                write_status(d, stage="queued", progress=0.0, message="Restarting after an interruption")
                threading.Thread(target=_work, args=(d, lambda p, d=d, circ=circ: run.process(d, p, circ)),
                                 daemon=True).start()
    yield


app = FastAPI(title="Treehouse designer", lifespan=lifespan)


@app.middleware("http")
async def no_stale_app_files(request, call_next):
    # The phone should always get the current app files; only the vendored libraries may be cached.
    response = await call_next(request)
    if not request.url.path.startswith("/vendor/"):
        response.headers["Cache-Control"] = "no-cache"
    return response


_job_lock = threading.Lock()          # one reconstruction at a time; it uses the whole GPU
ID_RE = re.compile(r"^[a-z0-9-]{1,40}$")
PUBLIC_FILES = {"tree.glb", "yard.glb", "treehouse.glb"}


def scan_dir(scan_id: str) -> Path:
    if not ID_RE.match(scan_id):
        raise HTTPException(404, "Unknown scan")
    d = SCANS / scan_id
    if not d.is_dir():
        raise HTTPException(404, "Unknown scan")
    return d


def read_status(d: Path) -> dict:
    f = d / "status.json"
    if f.exists():
        return json.loads(f.read_text())
    # a folder processed by hand (e.g. the bundled sample) has results but no status file
    ready = (d / "analysis.json").exists()
    return dict(id=d.name, name=d.name.replace("-", " ").title(), state="ready" if ready else "failed",
                progress=1.0 if ready else 0.0, message="Ready" if ready else "Not processed",
                created=d.stat().st_mtime)


def write_status(d: Path, **changes) -> dict:
    s = read_status(d) if (d / "status.json").exists() else dict(id=d.name, name=d.name, created=time.time())
    s.update(changes)
    (d / "status.json").write_text(json.dumps(s))
    return s


def _work(d: Path, fn) -> None:
    def progress(stage: str, frac: float, msg: str) -> None:
        write_status(d, state="ready" if stage == "done" else "working", stage=stage, progress=round(frac, 3), message=msg)

    with _job_lock:
        try:
            fn(progress)
        except Exception as e:      # surfaced to the phone as a readable message
            traceback.print_exc()
            write_status(d, state="failed", message=str(e))


class DesignOptions(BaseModel):
    levels: int = 1
    size: str = "auto"
    height_ft: float | None = None
    azimuth: float | None = None
    roof: bool = False
    walls: str = "none"
    support: str = "auto"


class ScaleInput(BaseModel):
    circumference_in: float | None = None


@app.get("/api/scans")
def list_scans():
    out = [read_status(d) for d in SCANS.iterdir() if d.is_dir()]
    return sorted(out, key=lambda s: -s.get("created", 0))


@app.post("/api/scans")
async def create_scan(video: UploadFile = File(...), name: str = Form("My tree"),
                      circumference_in: float | None = Form(None)):
    scan_id = uuid.uuid4().hex[:10]
    d = SCANS / scan_id
    d.mkdir(parents=True)
    ext = Path(video.filename or "video.mov").suffix.lower()
    if ext not in (".mov", ".mp4", ".m4v", ".webm", ".3gp"):
        ext = ".mov"
    with (d / f"video{ext}").open("wb") as out:
        shutil.copyfileobj(video.file, out)
    status = write_status(d, id=scan_id, name=name.strip()[:60] or "My tree", state="working", stage="queued",
                          progress=0.0, message="Waiting to start", created=time.time(),
                          circumference_in=circumference_in)
    threading.Thread(target=_work, args=(d, lambda p: run.process(d, p, circumference_in)), daemon=True).start()
    return status


@app.get("/api/scans/{scan_id}")
def get_scan(scan_id: str):
    d = scan_dir(scan_id)
    s = read_status(d)
    if s["state"] == "ready" and (d / "analysis.json").exists():
        a = json.loads((d / "analysis.json").read_text())
        s["tree"] = dict(trunk=dict(dbh=a["trunk"]["dbh"], circumference=a["trunk"]["circumference"],
                                    clear_height=a["trunk"]["clear_height"], lean_deg=a["trunk"]["lean_deg"]),
                         fork=a["fork"], scale=a["scale"], coverage=a["coverage"],
                         limbs=[dict(id=l["id"], diameter=l["diameter"], azimuth_deg=l["azimuth_deg"],
                                     start_height=l["start_height"]) for l in a["limbs"]])
    return s


@app.get("/api/scans/{scan_id}/design")
def get_design(scan_id: str):
    d = scan_dir(scan_id)
    f = d / "design.json"
    if not f.exists():
        if not (d / "analysis.json").exists():
            raise HTTPException(409, "This scan is not ready yet")
        return run.make_design(d, None)
    return JSONResponse(json.loads(f.read_text()))


@app.post("/api/scans/{scan_id}/design")
def post_design(scan_id: str, options: DesignOptions):
    d = scan_dir(scan_id)
    if not (d / "analysis.json").exists():
        raise HTTPException(409, "This scan is not ready yet")
    return run.make_design(d, options.model_dump())


@app.post("/api/scans/{scan_id}/scale")
def set_scale(scan_id: str, body: ScaleInput):
    """Re-measure the tree using a tape-measured trunk circumference (or clear it)."""
    d = scan_dir(scan_id)
    if not (d / "model").is_dir():
        raise HTTPException(409, "This scan has no 3D model yet")
    if body.circumference_in is not None and not (6 <= body.circumference_in <= 400):
        raise HTTPException(422, "Circumference should be between 6 and 400 inches")
    write_status(d, state="working", stage="analysis", progress=0.88, message="Measuring the tree",
                 circumference_in=body.circumference_in)
    _work(d, lambda p: run.measure(d, p, body.circumference_in))
    return get_scan(scan_id)


@app.delete("/api/scans/{scan_id}")
def delete_scan(scan_id: str):
    d = scan_dir(scan_id)
    if read_status(d).get("state") == "working":
        raise HTTPException(409, "This scan is still processing")
    shutil.rmtree(d)
    return dict(deleted=scan_id)


@app.get("/files/{scan_id}/{name}")
def get_file(scan_id: str, name: str):
    d = scan_dir(scan_id)
    if name not in PUBLIC_FILES or not (d / name).exists():
        raise HTTPException(404, "No such file")
    return FileResponse(d / name, headers={"Cache-Control": "no-cache"})


if (WEB / "node_modules").is_dir():
    app.mount("/vendor", StaticFiles(directory=WEB / "node_modules"), name="vendor")
app.mount("/", StaticFiles(directory=WEB, html=True), name="web")
