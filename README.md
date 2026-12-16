# Treehouse Planner

[Try the interactive tree](https://baffico.me/projects/treehouse/demo/) · [See the project](https://baffico.me/projects/treehouse/) · [Justin Baffico](https://baffico.me/)

Where could a deck fit when a branch crosses the floor? I built Treehouse Planner to explore that question in 3D.

The **browser demo** uses an illustrative tree. It runs on your device and takes no uploads. Its source lives in [showcase](showcase/).

The **local app** takes a phone video of a walk around a tree. It reconstructs the tree on an Apple Silicon Mac and tests platform positions against the branches. You can inspect the model, try layouts and see how the provisional parts list changes. No recordings, personal scans or site data ship with the source.

**Planning prototype only.** Dimensions are estimates. Sizing rules, connector choices and attachments are unverified. Do not build or purchase materials from these results. Have a qualified engineer and arborist evaluate the actual tree and design.

## Run the local app

Use macOS on Apple Silicon with Xcode, Python 3.12, Node.js and FFmpeg (including ffprobe). From the repository root, run

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
npm ci --prefix web
python -m uvicorn backend.app:app --host 127.0.0.1 --port 8791
```

Open [Treehouse Planner on your Mac](http://127.0.0.1:8791/). Transfer the phone recording to the Mac and choose the file in the scan form. The first scan compiles the Swift tool. The app stores recordings and models locally in the ignored data directory. The API has no login and can delete scans. Keep it bound to localhost.

## How it works

| Step | File | What it does |
| --- | --- | --- |
| Frames | `backend/pipeline/run.py` | Pulls up to 150 frames from the video with ffmpeg |
| Sky removal | `backend/pipeline/skymask.py` | Masks sky and loose foliage so they are not meshed |
| 3D model | `backend/pipeline/recon.swift` | Object Capture: textured mesh, camera path, point cloud |
| Tree analysis | `backend/pipeline/analyze.py` | Scale, ground, trunk sections, fork height, limbs, tree vs. yard |
| Design | `backend/pipeline/design.py` | Scores placements, lays out levels, checks conflicts, builds the parts list |
| Catalog | `backend/pipeline/catalog.py` | Lumber sizes, connector models, sizing rules (edit here) |
| AR model | `backend/pipeline/export.py` | GLB of the treehouse in real-world metres |
| API | `backend/app.py` | Uploads, job status, design options, files |
| Phone app | `web/` | 3D view, options, space map, parts list, AR (no build step) |

Each scan lives in `data/scans/<id>/`. Everything is in the "tree frame":
origin on the ground at the centre of the trunk, +Y up, metres.

## Known limits

- **Scale** is estimated from the height the phone was carried at (about ±15%).
  A tape measurement helps calibrate scale.
- **Coverage** is only what the walk saw, roughly out to the walking circle.
  Anything beyond is shown as "not scanned".
- **Connector models** in `catalog.py` are from memory and drawn as plain
  blocks. Each entry has a slot for a real 3D asset.
- **AR** opens the phone's built-in viewer; the model is placed by hand on the
  real trunk. It has not been tested on a physical phone yet.
- **Sky removal** is a brightness-and-texture rule tuned on one overcast video.
