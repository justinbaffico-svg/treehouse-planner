"""Make a keep-mask per frame: white = solid things (trunk, limbs, ground,
buildings), black = sky and thin foliage seen against sky.

Photogrammetry meshes the sky into a tent over the tree unless it is masked
out, and loose foliage is noise for structural planning, so both are dropped.
"""
from __future__ import annotations

import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
from PIL import Image
from scipy import ndimage as ndi


def _disk(r: int) -> np.ndarray:
    y, x = np.ogrid[-r : r + 1, -r : r + 1]
    return x * x + y * y <= r * r


def keep_mask(rgb: np.ndarray, limb_px: int = 5) -> np.ndarray:
    """rgb: HxWx3 uint8 -> HxW bool (True = keep)."""
    f = rgb.astype(np.float32) / 255.0
    r, g, b = f[..., 0], f[..., 1], f[..., 2]
    v = f.max(axis=2)
    s = (v - f.min(axis=2)) / np.maximum(v, 1e-3)
    # Sky is bright AND smooth. Pale bark and dry leaf litter can be as bright
    # as an overcast sky but are textured, so seed only on smooth, very bright
    # (or clearly blue) pixels, then grow the seed into adjoining bright pixels.
    lum = f.mean(axis=2)
    mean = ndi.uniform_filter(lum, 9)
    sd = np.sqrt(np.maximum(ndi.uniform_filter(lum * lum, 9) - mean * mean, 0))
    blue = (b > r + 0.06) & (b >= g) & (v > 0.55)
    seed = (((v > 0.88) & (s < 0.15)) | blue) & (sd < 0.035)
    lab, n = ndi.label(seed)
    if n:
        area = np.bincount(lab.ravel())
        small = area < 400
        small[0] = False
        seed[small[lab]] = False
    candidate = ((v > 0.74) & (s < 0.20)) | blue
    sky = ndi.binary_propagation(seed, mask=candidate | seed)
    keep = ~sky
    # Opening removes leaves and twigs thinner than ~2*limb_px pixels; the
    # dilation restores the true edge of what survived.
    core = ndi.binary_opening(keep, structure=_disk(limb_px))
    keep = ndi.binary_dilation(core, structure=_disk(limb_px + 1)) & keep
    return keep


def _one(args: tuple[str, str]) -> float:
    src, dst = args
    rgb = np.asarray(Image.open(src).convert("RGB"))
    m = keep_mask(rgb)
    Image.fromarray((m * 255).astype(np.uint8), mode="L").save(dst)
    return float(m.mean())


def run(frames_dir: Path, masks_dir: Path) -> float:
    masks_dir.mkdir(parents=True, exist_ok=True)
    jobs = [(str(p), str(masks_dir / (p.stem + ".png"))) for p in sorted(frames_dir.glob("*.jpg"))]
    with ProcessPoolExecutor() as ex:
        kept = list(ex.map(_one, jobs, chunksize=4))
    return float(np.mean(kept)) if kept else 0.0


if __name__ == "__main__":
    frac = run(Path(sys.argv[1]), Path(sys.argv[2]))
    print(f"masks written; mean kept fraction {frac:.2f}")
