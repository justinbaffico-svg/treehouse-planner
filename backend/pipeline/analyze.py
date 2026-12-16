"""Turn a raw reconstruction into measurements a designer can use.

Input : Object Capture output folder (mesh .obj, poses.json, points.ply)
Output: analysis.json  - scale, trunk sections, fork height, limbs, coverage
        space.npz      - voxel maps: tree vs. other obstacles, ground heights
        tree.glb       - the faces that belong to the tree (tree frame, metres, +Y up)
        yard.glb       - everything else in the scan (ground, fences, buildings)

Tree frame: origin on the ground at the centre of the trunk, +Y up, metres.
"""
from __future__ import annotations

import glob
import io
import json
import math
import sys
from pathlib import Path

import numpy as np
import trimesh
from PIL import Image
from scipy import ndimage as ndi

VOXEL = 0.10            # m, occupancy grid cell
GRID_HALF = 5.0         # m, grid covers +-5 m around the trunk
GRID_TOP = 8.0          # m
GROUND_CUT = 0.6        # m, below this everything counts as ground cover
DEFAULT_CAMERA_HEIGHT = 1.45   # m, phone held at chest/eye height while walking
BREAST_HEIGHT = 1.37    # m, where arborists measure trunk diameter


# ---------------------------------------------------------------- loading

def load_reconstruction(model_dir: Path):
    obj = sorted(glob.glob(str(model_dir / "*.obj")))
    if not obj:
        raise FileNotFoundError(f"no .obj in {model_dir}")
    mesh = trimesh.load(obj[0], process=False)
    poses = json.loads((model_dir / "poses.json").read_text())
    cams = np.array([p["t"] for p in poses], dtype=float)
    return mesh, cams


def _rotation_to_y(up: np.ndarray) -> np.ndarray:
    """Rotation matrix that takes unit vector `up` to +Y."""
    up = up / np.linalg.norm(up)
    y = np.array([0.0, 1.0, 0.0])
    v = np.cross(up, y)
    c = float(up @ y)
    if np.linalg.norm(v) < 1e-8:
        return np.eye(3)
    vx = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
    return np.eye(3) + vx + vx @ vx / (1 + c)


# ---------------------------------------------------------------- helpers

def _slice_components(xz: np.ndarray, center: np.ndarray, radius: float, cell: float):
    """Rasterise a thin horizontal slice of surface points, close the outlines
    into solid blobs and return [(cx, cz, equivalent_diameter, area, narrow_width)]."""
    n = int(math.ceil(2 * radius / cell)) + 1
    ij = np.floor((xz - (center - radius)) / cell).astype(int)
    ok = (ij >= 0).all(1) & (ij < n).all(1)
    grid = np.zeros((n, n), bool)
    grid[ij[ok, 0], ij[ok, 1]] = True
    grid = ndi.binary_closing(grid, iterations=2, border_value=0)
    grid = ndi.binary_fill_holes(grid)
    lab, k = ndi.label(grid)
    out = []
    for i in range(1, k + 1):
        m = lab == i
        area = m.sum() * cell * cell
        ci, cj = ndi.center_of_mass(m)
        # Narrow width of the blob: a leaning limb cuts a horizontal slice as a long
        # ellipse, and its short axis is the real thickness.
        ii, jj = np.nonzero(m)
        minor = 2 * math.sqrt(area / math.pi)
        if len(ii) >= 6:
            ev = np.linalg.eigvalsh(np.cov(np.c_[ii, jj].T * cell))
            minor = min(minor, 4 * math.sqrt(max(float(ev[0]), 1e-8)))
        out.append((center[0] - radius + (ci + 0.5) * cell,
                    center[1] - radius + (cj + 0.5) * cell,
                    2 * math.sqrt(area / math.pi), area, minor))
    return out


def _fit_circle(xz: np.ndarray):
    """Algebraic (Kasa) circle fit with two rounds of outlier trimming."""
    pts = xz
    cx = cz = r = 0.0
    for _ in range(3):
        a = np.c_[2 * pts, np.ones(len(pts))]
        b = (pts ** 2).sum(1)
        sol, *_ = np.linalg.lstsq(a, b, rcond=None)
        cx, cz = sol[0], sol[1]
        r = math.sqrt(max(sol[2] + cx * cx + cz * cz, 1e-9))
        resid = np.abs(np.hypot(pts[:, 0] - cx, pts[:, 1] - cz) - r)
        keep = resid < max(2.5 * np.median(resid), 0.01)
        if keep.sum() < 20:
            break
        pts = pts[keep]
    return cx, cz, r


# ---------------------------------------------------------------- analysis

def analyze(model_dir: Path, out_dir: Path, circumference_m: float | None = None,
            camera_height_m: float = DEFAULT_CAMERA_HEIGHT, debug: bool = False) -> dict:
    mesh, cams = load_reconstruction(model_dir)
    rng = np.random.default_rng(0)
    warnings: list[str] = []

    # --- which way is up -------------------------------------------------
    # Object Capture gravity-aligns to +Y. Cross-check against the plane the
    # camera walked in; if they disagree badly, trust the walk.
    c0 = cams.mean(0)
    _, _, vt = np.linalg.svd(cams - c0)
    walk_normal = vt[2] * (1 if vt[2][1] >= 0 else -1)
    tilt = math.degrees(math.acos(min(1.0, abs(float(walk_normal[1])))))
    up = np.array([0.0, 1.0, 0.0])
    if tilt > 15:
        up = walk_normal
        warnings.append(f"Model was tilted {tilt:.0f} degrees; re-levelled using the camera path.")
    rot = _rotation_to_y(up)

    verts = mesh.vertices @ rot.T
    cams_r = cams @ rot.T
    samples, face_idx = trimesh.sample.sample_surface(mesh, 900_000, seed=1)
    samples = np.asarray(samples) @ rot.T

    # --- ground level and provisional scale ------------------------------
    orbit_c = cams_r[:, [0, 2]].mean(0)
    orbit_r = float(np.median(np.hypot(*(cams_r[:, [0, 2]] - orbit_c).T)))
    d = np.hypot(*(samples[:, [0, 2]] - orbit_c).T)
    ring = (d > 0.45 * orbit_r) & (d < 0.95 * orbit_r)
    cell = orbit_r / 25
    key = np.floor(samples[ring][:, [0, 2]] / cell).astype(int)
    order = np.lexsort((samples[ring][:, 1], key[:, 1], key[:, 0]))
    key_s = key[order]
    first = np.r_[True, (np.diff(key_s, axis=0) != 0).any(1)]
    # per-cell lowest points; a low percentile, because cells at the edge of the scan often hold
    # only fence or wall with no ground under them
    y0 = float(np.percentile(samples[ring][order][first][:, 1], 25))

    cam_h_units = float(np.median(cams_r[:, 1]) - y0)
    if cam_h_units <= 0:
        raise RuntimeError("camera path is below the ground estimate; scan is unusable")
    scale = camera_height_m / cam_h_units
    scale_source = "camera-height"

    def to_tree(p: np.ndarray, origin: np.ndarray, s: float) -> np.ndarray:
        return (p - origin) * s

    # --- find the trunk ---------------------------------------------------
    def locate_trunk(s: float):
        band = (samples[:, 1] > y0 + 0.8 / s) & (samples[:, 1] < y0 + 1.3 / s) & (d < 0.6 * orbit_r)
        pts = samples[band][:, [0, 2]]
        if len(pts) < 200:
            raise RuntimeError("could not find a trunk near the centre of the walk")
        # densest blob in the band is the trunk
        h, xe, ze = np.histogram2d(pts[:, 0], pts[:, 1], bins=40)
        h = ndi.gaussian_filter(h, 1.5)
        i, j = np.unravel_index(h.argmax(), h.shape)
        guess = np.array([(xe[i] + xe[i + 1]) / 2, (ze[j] + ze[j + 1]) / 2])
        near = pts[np.hypot(*(pts - guess).T) < 0.6 / s]
        return _fit_circle(near)

    cx, cz, r_units = locate_trunk(scale)

    # --- refine ground and scale -------------------------------------------
    # Lowest surface point per 20 cm cell = candidate ground.
    def ground_cells(s: float) -> np.ndarray:
        sel = samples[:, 1] < y0 + 0.7 / s
        pts = samples[sel]
        gc = 0.2 / s
        k = np.floor(pts[:, [0, 2]] / gc).astype(int)
        o = np.lexsort((pts[:, 1], k[:, 1], k[:, 0]))
        ks = k[o]
        return pts[o][np.r_[True, (np.diff(ks, axis=0) != 0).any(1)]]

    cells = ground_cells(scale)
    # Scale: how high the phone was above the ground it was carried over. Only cameras
    # that passed over scanned ground count.
    heights = []
    for c in cams_r:
        near = cells[np.hypot(cells[:, 0] - c[0], cells[:, 2] - c[2]) < 0.5 / scale]
        if len(near) >= 3:
            heights.append(c[1] - np.median(near[:, 1]))
    if len(heights) >= 15:
        scale = camera_height_m / float(np.median(heights))
        cx, cz, r_units = locate_trunk(scale)
    else:
        warnings.append("The walk was mostly outside the scanned ground, so the size estimate is rough.")
    # Zero height = ground at the foot of the trunk.
    dist = np.hypot(cells[:, 0] - cx, cells[:, 2] - cz)
    foot = cells[(dist > r_units + 0.15 / scale) & (dist < r_units + 0.8 / scale)]
    if len(foot) >= 8:
        y0 = float(np.median(foot[:, 1]))

    camera_scale = scale

    # --- trunk sections, flare and fork ----------------------------------
    def trace_trunk(sc: float):
        """Slice the trunk every 10 cm at scale `sc`; returns (sections, fork, flare)."""
        pts = to_tree(samples, np.array([cx, y0, cz]), sc)
        r_ref = r_units * sc
        sections: list[dict] = []
        center = np.array([0.0, 0.0])
        fork_h = flare_h = d_ref = None
        multi_run = 0
        run_start = (0.0, 0)
        for hgt in np.arange(0.3, min(pts[:, 1].max(), 6.0), 0.1):
            xz = pts[np.abs(pts[:, 1] - hgt) < 0.05][:, [0, 2]]
            search = 2.6 * r_ref
            xz = xz[np.hypot(*(xz - center).T) < search]
            if len(xz) < 40:
                continue
            # slice resolution follows trunk size, so the fork lands at the same place on
            # the tree whatever the scale turns out to be
            comps = _slice_components(xz, center, search, r_ref / 14)
            comps = [c for c in comps if c[2] > 0.2 * r_ref]
            if not comps:
                continue
            comps.sort(key=lambda c: -c[3])
            big = [c for c in comps if c[3] > 0.12 * comps[0][3]]
            main = comps[0]
            if d_ref is None and hgt >= 0.8:
                d_ref = main[2]
            if d_ref and flare_h is None and hgt > 1.0 and main[2] > 1.3 * d_ref:
                flare_h = float(hgt)
            # Two stems must persist for 40 cm: a burl, a gap in the mesh or a hanging
            # light can split a single slice.
            if len(big) >= 2 and hgt > 0.8:
                if multi_run == 0:
                    run_start = (float(hgt), len(sections))
                multi_run += 1
                if multi_run >= 4:
                    fork_h = run_start[0]
                    del sections[run_start[1]:]
                    break
            else:
                multi_run = 0
            sections.append(dict(h=round(float(hgt), 2), x=round(main[0], 3), z=round(main[1], 3),
                                 d=round(main[2], 3)))
            if flare_h is None and multi_run == 0:
                center = np.array([main[0], main[1]])
        return sections, fork_h, flare_h

    def diameter_at(sections: list[dict], hgt: float) -> float:
        hs = [q["h"] for q in sections]
        return float(np.interp(hgt, hs, [q["d"] for q in sections]))

    sections, fork_h, flare_h = trace_trunk(scale)
    if not sections:
        raise RuntimeError("could not trace the trunk")
    if circumference_m:
        # A tape measure beats the camera-height guess. Rescale until the diameter this
        # code reports at chest height equals the tape; repeat because chest height
        # itself moves on the tree as the scale changes.
        target_d = circumference_m / math.pi
        best = (abs(diameter_at(sections, BREAST_HEIGHT) - target_d), scale, sections, fork_h, flare_h)
        trial = scale
        for _ in range(8):
            if best[0] < 0.003:
                break
            d_now = diameter_at(sections, BREAST_HEIGHT)
            trial = trial * (1 + 0.8 * (target_d / d_now - 1))      # damped step
            sections, fork_h, flare_h = trace_trunk(trial)
            if not sections:
                break
            err = abs(diameter_at(sections, BREAST_HEIGHT) - target_d)
            if err < best[0]:
                best = (err, trial, sections, fork_h, flare_h)
        err, scale, sections, fork_h, flare_h = best
        if err > 0.05 * target_d:
            warnings.append("The tape measurement does not match the shape of the scanned trunk "
                            f"(closest fit is {(target_d - err) * math.pi / 0.0254:.0f} to "
                            f"{(target_d + err) * math.pi / 0.0254:.0f} in.). Re-measure about 4.5 ft above the ground.")
        scale_source = "circumference"

    scale_ratio = scale / camera_scale      # 1.0 unless a tape measurement overrode the estimate
    origin = np.array([cx, y0, cz])
    P = to_tree(samples, origin, scale)            # surface samples, tree frame
    C = to_tree(cams_r, origin, scale)
    r_ref = r_units * scale
    if fork_h is None:
        fork_h = float(sections[-1]["h"])
        warnings.append("No clear fork found inside the scanned height; using the top of the traced trunk.")
    clear_trunk_top = min(fork_h, flare_h) if flare_h else fork_h
    dbh = diameter_at(sections, BREAST_HEIGHT)
    # lean from the straight part of the trunk only; the flare under the fork is lopsided
    straight = [q for q in sections if q["h"] <= max(0.7 * clear_trunk_top, sections[0]["h"] + 0.3)]
    top_s, bot_s = straight[-1], straight[0]
    lean = math.degrees(math.atan2(math.hypot(top_s["x"] - bot_s["x"], top_s["z"] - bot_s["z"]),
                                   max(top_s["h"] - bot_s["h"], 0.1)))

    # --- voxel occupancy and tree isolation -------------------------------
    nx = nz = int(2 * GRID_HALF / VOXEL)
    ny = int((GRID_TOP + 0.5) / VOXEL)
    gmin = np.array([-GRID_HALF, -0.5, -GRID_HALF])
    idx = np.floor((P - gmin) / VOXEL).astype(int)
    inside = (idx >= 0).all(1) & (idx < [nx, ny, nz]).all(1)
    counts = np.zeros((nx, ny, nz), np.int32)
    np.add.at(counts, tuple(idx[inside].T), 1)
    occ = counts >= 2

    yy = gmin[1] + (np.arange(ny) + 0.5) * VOXEL
    above = occ & (yy[None, :, None] > GROUND_CUT)
    lab, _ = ndi.label(above, structure=np.ones((3, 3, 3), bool))
    seed_ids = set()
    for s in sections:
        if s["h"] < GROUND_CUT + 0.1:
            continue
        ang = np.linspace(0, 2 * math.pi, 16, endpoint=False)
        ring_pts = np.c_[s["x"] + s["d"] / 2 * np.cos(ang), np.full(16, s["h"]), s["z"] + s["d"] / 2 * np.sin(ang)]
        ri = np.floor((ring_pts - gmin) / VOXEL).astype(int)
        ri = ri[(ri >= 0).all(1) & (ri < [nx, ny, nz]).all(1)]
        seed_ids.update(int(v) for v in lab[tuple(ri.T)] if v)
    tree_vox = np.isin(lab, list(seed_ids)) if seed_ids else np.zeros_like(occ)
    other_vox = above & ~tree_vox

    # ground height map: lowest occupied voxel per column, kept only where it agrees with the
    # fitted ground plane (elsewhere the lowest thing in the column is a wall or a shrub)
    ground = np.full((nx, nz), np.nan, np.float32)
    low = occ & (yy[None, :, None] <= GROUND_CUT)
    has = low.any(1)
    first_y = low.argmax(1)
    ground[has] = (gmin[1] + first_y[has] * VOXEL).astype(np.float32)
    # Beyond the scanned ground, assume the lawn sits one phone-height below the walk.
    A = np.c_[C[:, 0], C[:, 2], np.ones(len(C))]
    cam_plane, *_ = np.linalg.lstsq(A, C[:, 1], rcond=None)
    lawn = (float(cam_plane[0]), float(cam_plane[1]), float(cam_plane[2] - camera_height_m * scale_ratio))
    gx = gmin[0] + (np.arange(nx) + 0.5) * VOXEL
    gz = gmin[2] + (np.arange(nz) + 0.5) * VOXEL
    expected = lawn[0] * gx[:, None] + lawn[1] * gz[None, :] + lawn[2]
    ground[np.abs(ground - expected) > 0.6] = np.nan      # a wall or shrub, not ground

    # --- limbs above the fork ---------------------------------------------
    tree_pts_mask = np.zeros(len(P), bool)
    tree_pts_mask[inside] = tree_vox[tuple(idx[inside].T)]
    TP = P[tree_pts_mask]
    nodes_by_slice = []
    for hgt in np.arange(fork_h + 0.2, min(fork_h + 3.6, TP[:, 1].max() if len(TP) else 0), 0.2):
        sl = np.abs(TP[:, 1] - hgt) < 0.05
        xz = TP[sl][:, [0, 2]]
        if len(xz) < 20:
            nodes_by_slice.append((float(hgt), []))
            continue
        comps = _slice_components(xz, np.array([0.0, 0.0]), GRID_HALF, 0.03)
        nodes_by_slice.append((float(hgt), [(c[0], c[1], c[4], c[3]) for c in comps if 0.05 < c[2] < 0.9]))
    limbs = []
    open_tracks: list[dict] = []
    for hgt, comps in nodes_by_slice:
        used = set()
        for tr in open_tracks:
            if tr["closed"]:
                continue
            lx, lz = tr["nodes"][-1][1], tr["nodes"][-1][2]
            best, bd = None, 0.45
            for k, c in enumerate(comps):
                dd = math.hypot(c[0] - lx, c[1] - lz)
                if k not in used and dd < bd:
                    best, bd = k, dd
            if best is None:
                tr["closed"] = True
            else:
                used.add(best)
                c = comps[best]
                tr["nodes"].append((hgt, c[0], c[1], c[2]))
        for k, c in enumerate(comps):
            if k not in used:
                open_tracks.append(dict(nodes=[(hgt, c[0], c[1], c[2])], closed=False))
    for tr in open_tracks:
        n = tr["nodes"]
        if len(n) < 3:
            continue
        rise = n[-1][0] - n[0][0]
        run = math.hypot(n[-1][1] - n[0][1], n[-1][2] - n[0][2])
        dia = float(np.median([q[3] for q in n[:4]]))
        limbs.append(dict(
            id=f"L{len(limbs) + 1}",
            azimuth_deg=round(math.degrees(math.atan2(n[1][2], n[1][1])) % 360, 1),
            start_height=round(n[0][0], 2),
            diameter=round(dia, 3),
            angle_from_vertical_deg=round(math.degrees(math.atan2(run, max(rise, 1e-3))), 1),
            nodes=[[round(float(v), 3) for v in q] for q in n],
        ))
    limbs.sort(key=lambda l: -l["diameter"])
    for i, l in enumerate(limbs):
        l["id"] = f"L{i + 1}"

    # --- how much of the yard did the scan actually cover ------------------
    ground_pts = P[P[:, 1] < 0.3]
    coverage_r = float(np.percentile(np.hypot(ground_pts[:, 0], ground_pts[:, 2]), 95)) if len(ground_pts) else 0.0
    walk_r = float(np.median(np.hypot(C[:, 0], C[:, 2])))
    if dbh < 0.2:
        warnings.append("Trunk is under 8 in. across; too small to carry a platform. Use posts only.")
    if scale_source == "camera-height":
        warnings.append("Sizes are estimated from typical phone height. Enter a tape-measured trunk "
                        "circumference to lock the scale.")

    transform = np.eye(4)
    transform[:3, :3] = rot * scale
    transform[:3, 3] = -(origin * scale)
    # p_tree = scale * (rot @ p) - origin*scale

    analysis = dict(
        scale=dict(source=scale_source, metres_per_unit=round(scale, 4),
                   camera_height_m=camera_height_m, circumference_m=circumference_m),
        trunk=dict(dbh=round(dbh, 3), circumference=round(math.pi * dbh, 3), lean_deg=round(lean, 1),
                   clear_height=round(float(clear_trunk_top), 2), sections=sections),
        fork=dict(height=round(float(fork_h), 2), flare_height=round(float(flare_h), 2) if flare_h else None),
        limbs=limbs,
        coverage=dict(ground_radius=round(coverage_r, 2), walk_radius=round(walk_r, 2),
                      top=round(float(P[:, 1].max()), 2)),
        walk_path=[[round(float(c[0]), 2), round(float(c[2]), 2)] for c in C[::3]],
        grid=dict(voxel=VOXEL, min=gmin.tolist(), shape=[nx, ny, nz], ground_cut=GROUND_CUT),
        ground=dict(lawn=[round(v, 4) for v in lawn]),
        transform=[[round(float(v), 6) for v in row] for row in transform],
        warnings=warnings,
    )

    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "analysis.json").write_text(json.dumps(analysis))
    np.savez_compressed(out_dir / "space.npz", tree=tree_vox, other=other_vox, ground=ground)

    _export_glbs(mesh, rot, origin, scale, tree_vox, gmin, out_dir)
    if debug:
        _debug_plot(P, C, tree_pts_mask, analysis, out_dir / "analysis_debug.png")
    return analysis


# ---------------------------------------------------------------- exports

def _small_texture(material, size: int = 2048):
    img = getattr(material, "image", None)
    if img is None:
        img = getattr(material, "baseColorTexture", None)
    if img is None:
        return None
    img = img.convert("RGB").resize((size, size), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=82)
    buf.seek(0)
    out = Image.open(buf)
    out.load()
    return out


def _export_glbs(mesh, rot, origin, scale, tree_vox, gmin, out_dir: Path) -> None:
    m = mesh.copy()
    m.vertices = ((m.vertices @ rot.T) - origin) * scale
    tex = _small_texture(m.visual.material)

    def textured(part):
        if tex is not None:
            part.visual = trimesh.visual.TextureVisuals(
                uv=part.visual.uv,
                material=trimesh.visual.material.PBRMaterial(
                    baseColorTexture=tex, metallicFactor=0.0, roughnessFactor=1.0, doubleSided=True))
        return part

    # Tree-only: faces whose centre falls in (or right next to) a tree voxel,
    # plus the trunk base below the ground-cover cut.
    grown = ndi.binary_dilation(tree_vox, iterations=1)
    centers = m.triangles_center
    ci = np.floor((centers - gmin) / VOXEL).astype(int)
    ok = (ci >= 0).all(1) & (ci < grown.shape).all(1)
    keep = np.zeros(len(centers), bool)
    keep[ok] = grown[tuple(ci[ok].T)]
    low = ok & (centers[:, 1] <= GROUND_CUT + VOXEL) & (np.hypot(centers[:, 0], centers[:, 2]) < 0.9)
    keep |= low
    tree = m.submesh([np.nonzero(keep)[0]], append=True)
    yard = m.submesh([np.nonzero(~keep)[0]], append=True)
    textured(tree).export(out_dir / "tree.glb")
    textured(yard).export(out_dir / "yard.glb")


def _debug_plot(P, C, tree_mask, analysis, path: Path) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(1, 3, figsize=(18, 7))
    sub = np.random.default_rng(0).choice(len(P), 60000, replace=False)
    Q, tm = P[sub], tree_mask[sub]
    band = (Q[:, 1] > 1.0) & (Q[:, 1] < 4.0)
    ax[0].scatter(Q[band & ~tm, 0], Q[band & ~tm, 2], s=1, c="#c33", label="other 1-4 m")
    ax[0].scatter(Q[band & tm, 0], Q[band & tm, 2], s=1, c="#2a7", label="tree 1-4 m")
    ax[0].plot(C[:, 0], C[:, 2], "b-", lw=1, label="walk")
    for l in analysis["limbs"]:
        n = np.array(l["nodes"])
        ax[0].plot(n[:, 1], n[:, 2], "k-", lw=2)
        ax[0].text(n[-1, 1], n[-1, 2], f'{l["id"]} {l["diameter"] * 39.37:.0f}in')
    ax[0].set_aspect("equal"); ax[0].legend(); ax[0].set_title("plan")
    for k, (a, name) in enumerate(((0, "x"), (2, "z"))):
        ax[k + 1].scatter(Q[~tm, a], Q[~tm, 1], s=1, c="#bbb")
        ax[k + 1].scatter(Q[tm, a], Q[tm, 1], s=1, c="#2a7")
        s = analysis["trunk"]["sections"]
        key = "x" if a == 0 else "z"
        ax[k + 1].plot([q[key] - q["d"] / 2 for q in s], [q["h"] for q in s], "r-")
        ax[k + 1].plot([q[key] + q["d"] / 2 for q in s], [q["h"] for q in s], "r-")
        ax[k + 1].axhline(analysis["fork"]["height"], c="m", ls="--")
        ax[k + 1].scatter(C[:, a], C[:, 1], s=3, c="b")
        ax[k + 1].set_aspect("equal"); ax[k + 1].set_title(f"side ({name})")
    fig.tight_layout(); fig.savefig(path, dpi=70); plt.close(fig)


if __name__ == "__main__":
    scan = Path(sys.argv[1])
    circ = float(sys.argv[2]) if len(sys.argv) > 2 else None
    a = analyze(scan / "model", scan, circumference_m=circ, debug=True)
    print(json.dumps({k: a[k] for k in ("scale", "fork", "coverage", "warnings")}, indent=1))
    print("trunk dbh %.2f m (%.0f in), clear height %.2f m, lean %.1f deg" % (
        a["trunk"]["dbh"], a["trunk"]["dbh"] / 0.0254, a["trunk"]["clear_height"], a["trunk"]["lean_deg"]))
    for l in a["limbs"]:
        print(l["id"], "az", l["azimuth_deg"], "dia %.0f in" % (l["diameter"] / 0.0254),
              "from %.1f m" % l["start_height"], "tilt", l["angle_from_vertical_deg"], "nodes", len(l["nodes"]))
