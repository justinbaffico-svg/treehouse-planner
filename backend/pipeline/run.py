"""Video -> frames -> sky masks -> 3D model -> tree analysis -> first design."""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Callable

from . import analyze, design, export, skymask

ROOT = Path(__file__).resolve().parents[2]
RECON_BIN = ROOT / "backend" / "bin" / "recon"
RECON_SRC = ROOT / "backend" / "pipeline" / "recon.swift"
MAX_FRAMES = 150
IN = 0.0254

Progress = Callable[[str, float, str], None]


def ensure_recon_tool() -> None:
    if RECON_BIN.exists() and RECON_BIN.stat().st_mtime >= RECON_SRC.stat().st_mtime:
        return
    RECON_BIN.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["swiftc", "-O", str(RECON_SRC), "-o", str(RECON_BIN)], check=True)


def video_duration(video: Path) -> float:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(video)],
                         capture_output=True, text=True, check=True).stdout.strip()
    return float(out)


def extract_frames(video: Path, frames: Path) -> int:
    if frames.exists():
        shutil.rmtree(frames)
    frames.mkdir(parents=True)
    fps = min(3.0, MAX_FRAMES / max(video_duration(video), 1.0))
    # cap the long side at 1920 px; ffmpeg applies the phone's rotation flag itself
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(video),
                    "-vf", f"fps={fps:.3f},scale='if(gt(iw,ih),min(1920,iw),-2)':'if(gt(iw,ih),-2,min(1920,ih))'",
                    "-q:v", "2", str(frames / "f_%04d.jpg")], check=True)
    return len(list(frames.glob("*.jpg")))


def reconstruct(frames: Path, masks: Path, model: Path, detail: str, progress: Progress) -> None:
    ensure_recon_tool()
    if model.exists():
        shutil.rmtree(model)
    proc = subprocess.Popen([str(RECON_BIN), str(frames), str(model), "--masks", str(masks), "--detail", detail],
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    error = None
    for line in proc.stdout:
        line = line.strip()
        if line.startswith("progress "):
            pct = float(line.split()[1])
            progress("model", 0.15 + 0.7 * pct / 100, f"Building the 3D model ({pct:.0f}%)")
        elif line.startswith("ERROR"):
            error = line
    if proc.wait() != 0 or not list(model.glob("*.obj")):
        raise RuntimeError(error or "3D reconstruction failed. Try a slower, steadier walk around the tree.")


def process(scan: Path, progress: Progress, circumference_in: float | None = None, detail: str = "medium") -> dict:
    video = next(p for p in scan.iterdir() if p.stem == "video")
    progress("frames", 0.02, "Pulling frames from the video")
    n = extract_frames(video, scan / "frames")
    if n < 20:
        raise RuntimeError("The video is too short. Record about a minute walking all the way around the tree.")
    progress("masks", 0.08, "Removing sky")
    skymask.run(scan / "frames", scan / "masks")
    progress("model", 0.15, "Building the 3D model")
    reconstruct(scan / "frames", scan / "masks", scan / "model", detail, progress)
    return measure(scan, progress, circumference_in)


def measure(scan: Path, progress: Progress, circumference_in: float | None = None) -> dict:
    progress("analysis", 0.88, "Measuring the tree")
    analyze.analyze(scan / "model", scan, circumference_m=circumference_in * IN if circumference_in else None)
    progress("design", 0.95, "Laying out the treehouse")
    d = make_design(scan, None)
    progress("done", 1.0, "Ready")
    return d


def make_design(scan: Path, options: dict | None) -> dict:
    d = design.generate(scan, options)
    (scan / "design.json").write_text(json.dumps(d))
    export.treehouse_glb(d, scan / "treehouse.glb")
    return d


if __name__ == "__main__":
    scan_dir = Path(sys.argv[1])
    process(scan_dir, lambda stage, frac, msg: print(f"[{frac:4.0%}] {msg}", flush=True))
