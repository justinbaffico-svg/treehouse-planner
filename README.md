# <picture><source media="(prefers-color-scheme: dark)" srcset="docs/github/banner-dark.svg"><img src="docs/github/banner-light.svg" alt="Treehouse Planner · 3D deck layouts and branch clearance" width="100%"></picture>

**[Try the interactive tree](https://baffico.me/projects/treehouse/demo/)** · [See the project](https://baffico.me/projects/treehouse/) · [Run locally](#run-the-local-app) · [Justin Baffico](https://baffico.me/)

Where could a deck fit when a branch crosses the floor? I built Treehouse Planner to explore that question in 3D. I paired the model with a map at deck height so you can see which limb is in the way and try another spot around the trunk.

> [!WARNING]
> **Planning prototype only.** Dimensions are estimates. Sizing rules, connector choices and attachments are unverified. **Do not build or purchase materials from these results.** Have a qualified engineer and arborist evaluate the actual tree and design.

![Two-level layout on a scanned backyard tree, with an enclosed upper deck, a lower platform and a branch highlighted in orange](docs/screenshots/desktop-design.webp)

## Explore a layout

**[Browser demo](https://baffico.me/projects/treehouse/demo/)** · Rotate an illustrative tree, add a second level, then switch to **Framing only** to see what the walls hide. The demo runs on your device and takes no uploads. Its source lives in [showcase](showcase/).

**[Local app](#run-the-local-app)** · Record a walk around a tree with your phone. On an Apple Silicon Mac, Object Capture reconstructs the tree in 3D. The planner tests platform positions against the branches. Inspect the model, try layouts and see how the provisional parts list changes. No recordings, personal scans or site data ship with the source.

| Space at deck height | One level with open rails |
| --- | --- |
| [![Top view with two blue platform outlines and an orange limb marker inside the main deck](docs/screenshots/desktop-space.webp)](docs/screenshots/desktop-space.webp) | [![Single open deck with a ladder and an orange highlight around a low branch](docs/screenshots/desktop-one-level.webp)](docs/screenshots/desktop-one-level.webp) |
| Tap the map to move the deck around the trunk. Orange marks a limb in the way. | With the lower level gone, the highlighted branch still cuts into the headroom above the main deck. |

## Run the local app

Use macOS on Apple Silicon with Xcode, Python 3.12, Node.js and FFmpeg (including ffprobe). From the repository root, run

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
npm ci --prefix web
python -m uvicorn backend.app:app --host 127.0.0.1 --port 8791
```

Open [Treehouse Planner on your Mac](http://127.0.0.1:8791/). Transfer the phone recording to the Mac and choose the file in the scan form. The first scan compiles the Swift tool.

**Keep the server bound to localhost.** The API has no login and can delete scans. The app stores recordings and models locally in the ignored `data/` directory.

## How it works

Each scan lives in `data/scans/<id>/`. Everything uses the “tree frame” coordinate system. The origin is on the ground at the centre of the trunk, +Y points up and distances are in metres.

| Step | Source | What it does |
| --- | --- | --- |
| Frames | [`backend/pipeline/run.py`](backend/pipeline/run.py) | Extracts up to 150 frames from the video with FFmpeg. |
| Sky removal | [`backend/pipeline/skymask.py`](backend/pipeline/skymask.py) | Masks sky and loose foliage to keep them out of the mesh. |
| 3D model | [`backend/pipeline/recon.swift`](backend/pipeline/recon.swift) | Uses Object Capture to produce a textured mesh, camera path and point cloud. |
| Tree analysis | [`backend/pipeline/analyze.py`](backend/pipeline/analyze.py) | Estimates scale, identifies ground, trunk sections, fork height and limbs, and separates the tree from the yard. |
| Design | [`backend/pipeline/design.py`](backend/pipeline/design.py) | Scores placements, lays out levels, checks conflicts and builds the parts list. |
| Catalog | [`backend/pipeline/catalog.py`](backend/pipeline/catalog.py) | Edit lumber sizes, connector models and sizing rules here. |
| AR model | [`backend/pipeline/export.py`](backend/pipeline/export.py) | Exports the treehouse as a GLB in real-world metres. |
| API | [`backend/app.py`](backend/app.py) | Handles uploads, job status, design options and files. |
| Phone app | [`web/`](web/) | Provides the 3D view, options, space map, parts list and AR without a build step. |

## Known limits

- **Scale** is estimated from the height the phone was carried at (about ±15%).
  A tape measurement helps calibrate scale.
- **Coverage** is only what the walk saw, roughly out to the walking circle.
  Anything beyond is shown as "not scanned".
- **Connector models** in `catalog.py` are from memory and drawn as plain
  blocks. Each entry has a slot for a real 3D asset.
- **AR** opens the phone's built-in viewer. You place the model by hand on the
  real trunk. It has not been tested on a physical phone yet.
- **Sky removal** is a brightness-and-texture rule tuned on one overcast video.
