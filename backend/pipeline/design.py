"""Rule-based treehouse layout: where platforms fit, what holds them up, what
has to be pruned, and what to buy.

Input : analysis.json + space.npz from analyze.py, plus user options
Output: a design dict (parts with transforms, connectors, feasibility report,
        plan-view space map, bill of materials)

All geometry is in the tree frame (origin = trunk centre at ground, +Y up, m).
Each platform has a local frame: `b` runs radially away from the trunk, `a`
runs along the trunk-side edge, `y` is height.
"""
from __future__ import annotations

import json
import math
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
from scipy import ndimage as ndi

from . import catalog as cat
from .catalog import FT, IN, LUMBER

Y = np.array([0.0, 1.0, 0.0])
DECK_T = LUMBER["5/4x6"][0]
HEADROOM = 2.0
ROOF_HEADROOM = 2.4
SIZES = {"S": (6 * FT, 6 * FT), "M": (8 * FT, 8 * FT), "L": (10 * FT, 8 * FT)}   # (width along trunk side, depth outward)
SECOND_SIZES = [(8 * FT, 6 * FT), (6 * FT, 6 * FT)]
LEVEL_STEP = 1.2

DEFAULT_OPTIONS = dict(levels=1, size="auto", height_ft=None, azimuth=None,
                       roof=False, walls="none", support="auto")


# ------------------------------------------------------------------ space

class Space:
    """Voxel occupancy around the tree, split into tree vs. everything else."""

    def __init__(self, scan_dir: Path, analysis: dict):
        z = np.load(scan_dir / "space.npz")
        g = analysis["grid"]
        self.voxel = g["voxel"]
        self.gmin = np.array(g["min"])
        self.tree_grid = z["tree"]
        self.other_grid = z["other"]
        self.ground = z["ground"]
        self.lawn = analysis.get("ground", {}).get("lawn", [0.0, 0.0, 0.0])
        self.tree = self._centers(z["tree"])
        self.other = self._centers(z["other"])
        cov = analysis["coverage"]
        walk = np.array(analysis["walk_path"])
        self.walk = walk
        self.known_r = max(cov["ground_radius"], float(np.percentile(np.hypot(walk[:, 0], walk[:, 1]), 90)))

    def _centers(self, grid: np.ndarray) -> np.ndarray:
        return self.gmin + (np.argwhere(grid) + 0.5) * self.voxel

    def ground_at(self, x: float, z: float) -> float:
        """Ground height at a point: measured where the scan saw the ground, otherwise the
        lawn level implied by the height the phone was carried at."""
        plane = float(np.clip(self.lawn[0] * x + self.lawn[1] * z + self.lawn[2], -0.8, 0.8))
        i = int((x - self.gmin[0]) / self.voxel)
        j = int((z - self.gmin[2]) / self.voxel)
        n = self.ground.shape
        seen = []
        for di in range(-2, 3):
            for dj in range(-2, 3):
                if 0 <= i + di < n[0] and 0 <= j + dj < n[1]:
                    v = self.ground[i + di, j + dj]
                    if not np.isnan(v):
                        seen.append(v)
        return float(np.median(seen)) if len(seen) >= 3 else plane


class Frame:
    def __init__(self, ox: float, oz: float, theta: float):
        self.o = np.array([ox, 0.0, oz])
        self.theta = theta
        self.u = np.array([math.cos(theta), 0.0, math.sin(theta)])
        self.w = np.array([-math.sin(theta), 0.0, math.cos(theta)])

    def p(self, a: float, b: float, y: float) -> np.ndarray:
        return self.o + a * self.w + b * self.u + y * Y

    def local(self, pts: np.ndarray) -> np.ndarray:
        d = pts - self.o
        return np.c_[d @ self.w, d @ self.u, d[:, 1]]


def trunk_at(analysis: dict, h: float):
    s = min(analysis["trunk"]["sections"], key=lambda q: abs(q["h"] - h))
    return s["x"], s["z"], s["d"] / 2


def box_hits(pts: np.ndarray, fr: Frame, a0, a1, b0, b1, y0, y1) -> np.ndarray:
    if len(pts) == 0:
        return np.zeros(0, bool)
    q = fr.local(pts)
    return (q[:, 0] > a0) & (q[:, 0] < a1) & (q[:, 1] > b0) & (q[:, 1] < b1) & (q[:, 2] > y0) & (q[:, 2] < y1)


def tall_obstacles_near(space: Space, x: float, z: float, y_top: float) -> int:
    """Obstacle voxels more than 1.2 m tall within 0.25 m of a post location.
    Low plants are ignored: they can be moved, a fence or wall cannot."""
    if len(space.other) == 0:
        return 0
    o = space.other
    return int(((np.hypot(o[:, 0] - x, o[:, 2] - z) < 0.25) & (o[:, 1] > 1.2) & (o[:, 1] < y_top)).sum())


def evaluate(space: Space, fr: Frame, a0, a1, b0, b1, H, headroom) -> dict:
    """Score one candidate deck rectangle at height H."""
    y0, y1 = H - 0.35, H + headroom
    limb = box_hits(space.tree, fr, a0, a1, b0 + 0.12, b1, y0, y1)
    other = box_hits(space.other, fr, a0 - 0.1, a1 + 0.1, b0, b1 + 0.1, y0, y1)
    aa, bb = np.meshgrid(np.linspace(a0, a1, 7), np.linspace(b0, b1, 7))
    pts = fr.o[None, :] + aa.reshape(-1, 1) * fr.w + bb.reshape(-1, 1) * fr.u
    unknown = float((np.hypot(pts[:, 0], pts[:, 2]) > space.known_r).mean())
    area = (a1 - a0) * (b1 - b0)
    n_limb, n_other = int(limb.sum()), int(other.sum())
    n_post = 0
    for a in (a0 + 0.05, a1 - 0.05):
        x, z = fr.p(a, b1 - 0.04, 0)[[0, 2]]
        n_post += tall_obstacles_near(space, x, z, H - 0.3)
    score = area - 0.03 * n_limb - 0.25 * n_other - 3.0 * unknown - 0.5 * n_post
    return dict(score=score, area=area, limb_vox=n_limb, other_vox=n_other, unknown=unknown,
                limb_pts=space.tree[limb])


# ---------------------------------------------------------------- builder

class Builder:
    def __init__(self):
        self.parts: list[dict] = []
        self.connectors: list[dict] = []
        self.fasteners: Counter = Counter()
        self.notes: list[str] = []

    @staticmethod
    def _matrix(center, x, up):
        x = x / np.linalg.norm(x)
        yv = up - (up @ x) * x
        if np.linalg.norm(yv) < 1e-6:
            yv = np.array([1.0, 0.0, 0.0]) - x[0] * x
        yv /= np.linalg.norm(yv)
        z = np.cross(x, yv)
        m = np.eye(4)
        m[:3, 0], m[:3, 1], m[:3, 2], m[:3, 3] = x, yv, z, center
        return [round(float(v), 4) for v in m.reshape(-1)]

    def member(self, stock, a, b, up, kind, layer, level, label=None):
        """Lumber piece whose centreline runs a->b; `up` is the direction of its depth."""
        a, b = np.asarray(a, float), np.asarray(b, float)
        t, d = LUMBER[stock]
        length = float(np.linalg.norm(b - a))
        self.parts.append(dict(id=f"p{len(self.parts)}", kind=kind, layer=layer, level=level, stock=stock,
                               shape="box", dims=[round(length, 4), round(d, 4), round(t, 4)],
                               m=self._matrix((a + b) / 2, b - a, up), label=label or kind))
        return length

    def solid(self, kind, layer, level, center, size, x_axis, up, label, shape="box", material=None):
        self.parts.append(dict(id=f"p{len(self.parts)}", kind=kind, layer=layer, level=level, stock=material,
                               shape=shape, dims=[round(float(s), 4) for s in size],
                               m=self._matrix(np.asarray(center, float), np.asarray(x_axis, float), np.asarray(up, float)),
                               label=label))

    def connector(self, model, pos, x_axis, level, up=Y, count_fasteners=True):
        c = cat.CONNECTORS[model]
        self.connectors.append(dict(id=f"c{len(self.connectors)}", model=model, kind=c["kind"], level=level,
                                    dims=list(c["size"]),
                                    m=self._matrix(np.asarray(pos, float), np.asarray(x_axis, float), np.asarray(up, float))))
        if count_fasteners:
            self.fasteners.update(c["fasteners"])


# ----------------------------------------------------------- level layout

EDGES = ("back", "front", "left", "right")


def edge_geometry(L: dict, edge: str):
    """Return (start(a,b), end(a,b), outward normal as (da, db)) for a deck edge."""
    a0, a1, b0, b1 = L["a0"], L["a1"], L["b0"], L["b1"]
    return {
        "back": ((a0, b0), (a1, b0), (0, -1)),
        "front": ((a0, b1), (a1, b1), (0, 1)),
        "left": ((a0, b0), (a0, b1), (-1, 0)),
        "right": ((a1, b0), (a1, b1), (1, 0)),
    }[edge]


def build_level(B: Builder, space: Space, L: dict) -> None:
    fr: Frame = L["frame"]
    a0, a1, b0, b1, H, lvl = L["a0"], L["a1"], L["b0"], L["b1"], L["H"], L["index"]
    W, D = a1 - a0, b1 - b0
    P = fr.p
    top = H - DECK_T                     # top of framing
    t2 = LUMBER["2x4"][0]

    # --- sizing -----------------------------------------------------------
    joist, joist_ok = cat.pick(cat.JOIST_RULES, D - 2 * 2 * t2)
    dj = LUMBER[joist][1]
    beam, beam_ok = cat.pick(cat.BEAM_RULES, W)
    if LUMBER[beam][1] < dj:
        beam = joist
    db = LUMBER[beam][1]
    beam_bottom = top - db
    post_h = beam_bottom - min(space.ground_at(*P(a0, b1, 0)[[0, 2]]), space.ground_at(*P(a1, b1, 0)[[0, 2]]))
    post = "4x4" if post_h <= cat.POST_4X4_MAX_HEIGHT else "6x6"
    plies = 2 if post == "4x4" else 3
    bt = plies * t2
    pw = LUMBER[post][0]
    L["sizing"] = dict(joist=joist, beam=f"({plies}) {beam}", post=post,
                       joist_spacing_in=16, within_rules=bool(joist_ok and beam_ok))
    if not (joist_ok and beam_ok):
        L["issues"].append(("caution", "Span exceeds the built-in sizing table; needs engineered beams."))

    # --- beams ------------------------------------------------------------
    yb = top - db / 2
    for k in range(plies):
        B.member(beam, P(a0, b0 + t2 / 2 + k * t2, yb), P(a1, b0 + t2 / 2 + k * t2, yb), Y, "beam", "framing", lvl, "Tree-side beam")
        B.member(beam, P(a0, b1 - t2 / 2 - k * t2, yb), P(a1, b1 - t2 / 2 - k * t2, yb), Y, "beam", "framing", lvl, "Outer beam")
    B.fasteners["SDWS-4"] += 2 * int(W / 0.4) * (plies - 1)     # ply lamination

    # --- joists -----------------------------------------------------------
    yj = top - dj / 2
    xs = [a0 + t2 / 2]
    a = a0 + cat.JOIST_SPACING
    while a < a1 - t2 - 0.08:
        xs.append(a)
        a += cat.JOIST_SPACING
    xs.append(a1 - t2 / 2)
    hanger = cat.HANGER_FOR[joist]
    for i, a in enumerate(xs):
        rim = i in (0, len(xs) - 1)
        B.member(joist, P(a, b0 + bt, yj), P(a, b1 - bt, yj), Y, "joist", "framing", lvl, "Rim joist" if rim else "Joist")
        if rim:
            B.fasteners["SDWS-6"] += 4
        else:
            B.connector(hanger, P(a, b0 + bt + 0.02, yj), fr.w, lvl)
            B.connector(hanger, P(a, b1 - bt - 0.02, yj), fr.w, lvl)

    # --- decking ----------------------------------------------------------
    pitch = LUMBER["5/4x6"][1] + 0.125 * IN
    n_boards = int(D // pitch)
    start = b0 + (D - n_boards * pitch) / 2 + pitch / 2
    for k in range(n_boards):
        b = start + k * pitch
        B.member("5/4x6", P(a0, b, H - DECK_T / 2), P(a1, b, H - DECK_T / 2), fr.u, "decking", "decking", lvl, "Deck board")
    B.fasteners["DSV-2.5"] += n_boards * len(xs) * 2

    # --- posts and footings -----------------------------------------------
    def add_post(a, b, brace_dirs):
        x, z = P(a, b, 0)[[0, 2]]
        g = space.ground_at(x, z)
        foot_top = g + 0.05
        bottom = foot_top + 0.025
        B.solid("footing", "foundation", lvl, P(a, b, foot_top - cat.FOOTING_DEPTH / 2),
                (cat.FOOTING_DIAMETER / 2, cat.FOOTING_DEPTH), fr.w, Y, "Concrete pier", shape="cyl", material="concrete")
        B.member(post, P(a, b, bottom), P(a, b, beam_bottom), fr.u, "post", "posts", lvl, "Post")
        B.connector("ABU44Z" if post == "4x4" else "ABU66Z", P(a, b, bottom + 0.03), fr.w, lvl)
        B.connector("BCS2-2/4Z" if post == "4x4" else "BCS2-3/6Z", P(a, b, beam_bottom + 0.03), fr.w, lvl)
        run = min(0.6, (beam_bottom - bottom) * 0.4)
        for da, dbd in brace_dirs:
            B.member("2x4", P(a, b, beam_bottom - run), P(a + da * run, b + dbd * run, beam_bottom - 0.02),
                     fr.u if da else fr.w, "brace", "posts", lvl, "Post knee brace")
            B.fasteners["SDWS-4"] += 4
        L["posts"].append([float(x), float(z)])
        tall = tall_obstacles_near(space, x, z, beam_bottom)
        if tall > 4:
            L["issues"].append(("blocked", "A support post lands on a fence, wall or other tall structure."))

    bc_out = b1 - bt / 2
    add_post(a0 + pw / 2, bc_out, [(1, 0), (0, -1)])
    add_post(a1 - pw / 2, bc_out, [(-1, 0), (0, -1)])
    bc_in = b0 + bt / 2

    # --- tree-side support --------------------------------------------------
    if L["support"] == "posts":
        add_post(a0 + pw / 2, bc_in, [(1, 0), (0, 1)])
        add_post(a1 - pw / 2, bc_in, [(-1, 0), (0, 1)])
        L["support_text"] = "Four posts; no load on the tree"
    else:
        cxh, czh, rh = trunk_at(L["analysis"], beam_bottom)
        tc = np.array([cxh, 0, czh])
        # treehouse attachment bolt under the beam where it passes the trunk
        tab_a = float(np.clip((tc - fr.o) @ fr.w, a0 + 0.2, a1 - 0.2))
        tab_y = beam_bottom - 0.035
        tab_b0 = float((tc - fr.o) @ fr.u) + rh - 0.08
        B.connector("TAB", P(tab_a, (tab_b0 + b0 + bt) / 2 + 0.02, tab_y), fr.u, lvl)
        L["tab"] = [round(float(v), 3) for v in P(tab_a, b0, tab_y)]
        n_posts_extra = 0
        for sign, end in ((-1, a0), (1, a1)):
            arm = abs(end - tab_a)
            if arm > 1.6 or sign in L.get("force_post", ()):
                add_post(end - sign * pw / 2, bc_in, [(-sign, 0), (0, 1)])
                n_posts_extra += 1
            elif arm > 0.6:
                ka = min(0.75 * arm, 1.2)
                y_low = beam_bottom - 0.9 * ka
                lx, lz, lr = trunk_at(L["analysis"], y_low)
                direction = 0.45 * fr.u + sign * 0.9 * fr.w
                direction /= np.linalg.norm(direction)
                foot = np.array([lx, y_low, lz]) + lr * direction
                B.member("4x4", foot, P(tab_a + sign * ka, bc_in, beam_bottom - 0.02), fr.u, "brace", "framing", lvl,
                         "Knee brace to trunk")
                B.fasteners["SDWH-8"] += 2
                B.fasteners["SDWS-6"] += 2
        L["support_text"] = ("One tree bolt + knee braces at the trunk, two posts at the outer edge"
                             if not n_posts_extra else
                             f"One tree bolt at the trunk, {2 + n_posts_extra} posts")

    # --- guard rails / walls ------------------------------------------------
    roofed = L["roof"]
    walls = L["walls"]
    wall_top = H + 1.9
    seen_posts: set = set()
    for edge in EDGES:
        (sa, sb), (ea, eb), (na, nb) = edge_geometry(L, edge)
        length = math.hypot(ea - sa, eb - sb)
        da, dbd = (ea - sa) / length, (eb - sb) / length
        cuts = sorted(L["openings"].get(edge, []))
        segs, cur = [], 0.0
        for c0, c1 in cuts:
            if c0 - cur > 0.25:
                segs.append((cur, c0))
            cur = max(cur, c1)
        if length - cur > 0.25:
            segs.append((cur, length))
        mode = "rail"
        if walls == "half":
            mode = "half"
        elif walls == "full" and roofed:
            mode = "half" if edge == "front" else "full"
        off = LUMBER["4x4"][0] / 2
        skin = 2 * off + 0.008          # sheathing goes on the outside face of the posts and studs
        normal = na * fr.w + nb * fr.u
        along = da * fr.w + dbd * fr.u

        def at(t, y, out=off):
            return P(sa + da * t + na * out, sb + dbd * t + nb * out, y)

        for s0, s1 in segs:
            n_bays = max(1, math.ceil((s1 - s0) / 1.5))
            stations = [s0 + 0.045 + i * ((s1 - s0 - 0.09) / n_bays) for i in range(n_bays + 1)]
            for t in stations:
                key = tuple(np.round(at(t, 0)[[0, 2]] / 0.08).astype(int))
                if key in seen_posts:
                    continue
                seen_posts.add(key)
                B.member("4x4", at(t, top - dj), at(t, H + cat.GUARD_HEIGHT), normal, "rail_post", "rails", lvl, "Guard post")
                B.connector("DTT1Z", at(t, top - dj / 2, out=-0.03), along, lvl)
                B.fasteners["SDWS-6"] += 2
            if mode == "full":
                h = wall_top - H
                seg_len = s1 - s0
                B.member("2x4", at(s0, H + 0.02), at(s1, H + 0.02), normal, "plate", "walls", lvl, "Wall plate")
                B.member("2x4", at(s0, wall_top - 0.02), at(s1, wall_top - 0.02), normal, "plate", "walls", lvl, "Wall plate")
                n_st = max(1, math.ceil(seg_len / 0.61))
                for i in range(n_st + 1):
                    t = s0 + 0.02 + i * (seg_len - 0.04) / n_st
                    B.member("2x4", at(t, H + 0.04), at(t, wall_top - 0.04), normal, "stud", "walls", lvl, "Wall stud")
                mid = (s0 + s1) / 2
                if seg_len > 1.5:       # leave a window
                    ww, w0, w1 = 0.7, H + 0.9, H + 1.5
                    pieces = [(s0, mid - ww / 2, H, wall_top), (mid + ww / 2, s1, H, wall_top),
                              (mid - ww / 2, mid + ww / 2, H, w0), (mid - ww / 2, mid + ww / 2, w1, wall_top)]
                else:
                    pieces = [(s0, s1, H, wall_top)]
                for p0, p1, y0, y1 in pieces:
                    B.solid("wall", "walls", lvl, at((p0 + p1) / 2, (y0 + y1) / 2, skin), (p1 - p0, y1 - y0, 0.016),
                            along, Y, "Wall sheathing", material="siding")
                L["wall_area"] += seg_len * h
            else:
                B.member("2x4", at(s0, H + cat.GUARD_HEIGHT + 0.019), at(s1, H + cat.GUARD_HEIGHT + 0.019), normal,
                         "rail", "rails", lvl, "Top rail")
                if mode == "half":
                    B.solid("wall", "walls", lvl, at((s0 + s1) / 2, H + cat.GUARD_HEIGHT / 2 + 0.03, skin),
                            (s1 - s0, cat.GUARD_HEIGHT - 0.06, 0.016), along, Y, "Half-wall sheathing", material="siding")
                    L["wall_area"] += (s1 - s0) * cat.GUARD_HEIGHT
                else:
                    B.member("2x4", at(s0, H + 0.09), at(s1, H + 0.09), Y, "rail", "rails", lvl, "Bottom rail")
                    n_bal = max(1, int((s1 - s0 - 0.1) / cat.BALUSTER_SPACING))
                    for i in range(1, n_bal):
                        t = s0 + 0.05 + i * (s1 - s0 - 0.1) / n_bal
                        B.member("2x2", at(t, H + 0.13), at(t, H + cat.GUARD_HEIGHT), normal, "baluster", "rails", lvl, "Baluster")
                    B.fasteners["DSV-2.5"] += 2 * n_bal

    # --- roof ---------------------------------------------------------------
    if roofed:
        hi, lo = H + 2.25, H + 1.95        # shed roof, high side at the trunk
        ins = 0.06
        corners = [(a0 + ins, b0 + ins, hi), (a1 - ins, b0 + ins, hi), (a0 + ins, b1 - ins, lo), (a1 - ins, b1 - ins, lo)]
        for a, b, yt in corners:
            B.member("4x4", P(a, b, H), P(a, b, yt), fr.u, "roof_post", "roof", lvl, "Roof post")
            B.connector("A35Z", P(a, b, H + 0.06), fr.w, lvl)
            B.connector("A35Z", P(a, b, yt - 0.06), fr.w, lvl)
        d6 = LUMBER["2x6"][1]
        for b, yt in ((b0 + ins, hi), (b1 - ins, lo)):
            B.member("2x6", P(a0 - 0.15, b, yt + d6 / 2), P(a1 + 0.15, b, yt + d6 / 2), Y, "roof_beam", "roof", lvl, "Roof beam")
        slope = (lo - hi) / (D - 2 * ins)
        over = 0.3
        d4 = LUMBER["2x4"][1]
        n_r = max(2, math.ceil((W + 0.3) / 0.61))
        for i in range(n_r + 1):
            a = a0 - 0.15 + 0.02 + i * (W + 0.3 - 0.04) / n_r
            pa = P(a, b0 + ins - over, hi + d6 + d4 / 2 - slope * over)
            pb = P(a, b1 - ins + over, lo + d6 + d4 / 2 + slope * over)
            B.member("2x4", pa, pb, Y, "rafter", "roof", lvl, "Rafter")
            B.connector("H2.5AZ", P(a, b0 + ins, hi + d6), fr.u, lvl)
            B.connector("H2.5AZ", P(a, b1 - ins, lo + d6), fr.u, lvl)
        ra = P((a0 + a1) / 2, b0 + ins - over, hi + d6 + d4 + 0.012 - slope * over)
        rb = P((a0 + a1) / 2, b1 - ins + over, lo + d6 + d4 + 0.012 + slope * over)
        roof_len = float(np.linalg.norm(rb - ra))
        B.solid("roofing", "roof", lvl, (ra + rb) / 2, (roof_len, 0.02, W + 0.5), rb - ra, Y, "Roof panels", material="roofing")
        L["roof_area"] = roof_len * (W + 0.5)


def build_ladder(B: Builder, space: Space, L: dict, edge: str, t: float, y_base: float | None, label: str) -> dict:
    """Ladder up to level L at parameter t along `edge`. y_base=None means from the ground."""
    fr: Frame = L["frame"]
    (sa, sb), (ea, eb), (na, nb) = edge_geometry(L, edge)
    length = math.hypot(ea - sa, eb - sb)
    da, dbd = (ea - sa) / length, (eb - sb) / length
    H = L["H"]
    lean = math.tan(math.radians(15))
    width = 0.46

    def pt(side, y):
        out = (H - y) * lean + 0.05
        return fr.p(sa + da * (t + side * width / 2) + na * out, sb + dbd * (t + side * width / 2) + nb * out, y)

    if y_base is None:
        foot = fr.p(sa + da * t + na * H * lean, sb + dbd * t + nb * H * lean, 0)
        y_base = space.ground_at(foot[0], foot[2])
    normal = na * fr.w + nb * fr.u
    for side in (-1, 1):
        B.member("2x4", pt(side, y_base), pt(side, H + 0.9), normal, "ladder_rail", "access", L["index"], label)
    y = y_base + 0.28
    n = 0
    while y < H - 0.05:
        B.member("2x4", pt(-1, y), pt(1, y), normal, "rung", "access", L["index"], "Ladder rung")
        y += 0.28
        n += 1
    B.fasteners["SDWS-4"] += 4 * n + 4
    L["openings"].setdefault(edge, []).append((t - 0.36, t + 0.36))
    foot = (pt(-1, y_base) + pt(1, y_base)) / 2
    return dict(foot=[round(float(foot[0]), 2), round(float(foot[2]), 2)], rise=round(H - y_base, 2), rungs=n)


# ------------------------------------------------------------- feasibility

def describe_conflicts(space: Space, analysis: dict, L: dict, ev: dict) -> list[dict]:
    """Group tree voxels inside a level's headroom into individual limbs."""
    pts = ev["limb_pts"]
    if len(pts) == 0:
        return []
    idx = np.floor((pts - space.gmin) / space.voxel).astype(int)
    lo = idx.min(0)
    grid = np.zeros(idx.max(0) - lo + 1, bool)
    grid[tuple((idx - lo).T)] = True
    lab, n = ndi.label(grid, structure=np.ones((3, 3, 3), bool))
    out = []
    for i in range(1, n + 1):
        vox = np.argwhere(lab == i)
        if len(vox) < 3:
            continue
        p = space.gmin + (vox + lo + 0.5) * space.voxel
        c = p.mean(0)
        ext = p.max(0) - p.min(0) + space.voxel
        run = float(np.linalg.norm(ext))
        # thickness from volume / length; voxels over-count thin limbs, so cap by nearby traced limb size
        thick = math.sqrt(max(len(vox) * space.voxel ** 3 / max(run, 0.1), 1e-4))
        near = [l for l in analysis["limbs"]
                if min(math.hypot(q[1] - c[0], q[2] - c[2]) + abs(q[0] - c[1]) * 0.3 for q in l["nodes"]) < 0.6]
        limb_id = near[0]["id"] if near else None
        dia = min(thick, near[0]["diameter"]) if near else thick
        major = dia >= 0.12
        out.append(dict(
            center=[round(float(v), 2) for v in c], size=[round(float(v), 2) for v in ext],
            diameter=round(dia, 2), limb=limb_id, height_above_deck=round(float(p[:, 1].min() - L["H"]), 2),
            action="work-around" if major else "prune",
            text=(f"Limb about {dia / IN:.0f} in. thick crosses this level "
                  f"{max(0.0, (p[:, 1].min() - L['H'])) / FT:.1f} ft above the deck. "
                  + ("Too big to cut safely - frame an opening around it or shift the platform."
                     if major else "Small enough to prune back to the parent limb."))))
    out.sort(key=lambda q: -q["diameter"])
    return out[:8]


def plan_map(space: Space, y0: float, y1: float, cell: float = 0.2, half: float = 5.0) -> dict:
    """Top-down map for a height band: 0 free, 1 tree, 2 obstacle, 3 not scanned."""
    n = int(2 * half / cell)
    grid = np.zeros((n, n), np.uint8)
    xs = -half + (np.arange(n) + 0.5) * cell
    xx, zz = np.meshgrid(xs, xs, indexing="ij")
    grid[np.hypot(xx, zz) > space.known_r] = 3
    for pts, code in ((space.other, 2), (space.tree, 1)):
        if len(pts) == 0:
            continue
        sel = pts[(pts[:, 1] > y0) & (pts[:, 1] < y1)]
        ij = np.floor((sel[:, [0, 2]] + half) / cell).astype(int)
        ok = (ij >= 0).all(1) & (ij < n).all(1)
        grid[ij[ok, 0], ij[ok, 1]] = code
    return dict(cell=cell, half=half, n=n, band=[round(y0, 2), round(y1, 2)],
                rows=["".join(map(str, row)) for row in grid])


# ---------------------------------------------------------------- driver

def _level(index, name, frame, a0, a1, b0, D, H, support, roof, walls, analysis):
    return dict(index=index, name=name, frame=frame, a0=a0, a1=a1, b0=b0, b1=b0 + D, H=H, support=support,
                roof=roof, walls=walls, analysis=analysis, openings={}, issues=[], posts=[],
                wall_area=0.0, roof_area=0.0)


def _u0(analysis, fr: Frame, H: float) -> float:
    """Distance from the layout origin to the deck's trunk-side edge at height H."""
    worst = 0.0
    for h in (H - 0.3, H, H + 0.6):
        x, z, r = trunk_at(analysis, min(h, analysis["trunk"]["clear_height"]))
        worst = max(worst, (np.array([x, 0, z]) - fr.o) @ fr.u + r)
    return float(worst + cat.TRUNK_GAP)


def generate(scan_dir: Path, options: dict | None = None) -> dict:
    opt = {**DEFAULT_OPTIONS, **(options or {})}
    analysis = json.loads((scan_dir / "analysis.json").read_text())
    space = Space(scan_dir, analysis)
    clear = analysis["trunk"]["clear_height"]
    warnings = list(analysis["warnings"])

    # --- main level height --------------------------------------------------
    if opt["height_ft"]:
        H1 = float(opt["height_ft"]) * FT
    else:
        H1 = float(np.clip(clear - 0.25, 1.5, 2.6))
    H1 = float(np.clip(H1, 0.9, 4.5))
    ox, oz, _ = trunk_at(analysis, H1)
    top_roof = bool(opt["roof"])
    n_levels = 2 if int(opt["levels"]) >= 2 else 1

    def main_support(H):
        if opt["support"] == "posts" or analysis["trunk"]["dbh"] < 0.2:
            return "posts"
        return "hybrid" if H - 0.3 <= clear else "posts"

    # --- search placements for the main level -------------------------------
    sizes = [SIZES[opt["size"]]] if opt["size"] in SIZES else [SIZES["L"], SIZES["M"], SIZES["S"]]
    if n_levels == 2:
        sizes = [s for s in sizes if s[0] >= 8 * FT - 1e-6] or [SIZES["M"]]
    thetas = ([math.radians(float(opt["azimuth"]))] if opt["azimuth"] is not None
              else [math.radians(d) for d in range(0, 360, 15)])
    head1 = ROOF_HEADROOM if (top_roof and n_levels == 1) else HEADROOM
    cands = []
    for th in thetas:
        fr = Frame(ox, oz, th)
        u0 = _u0(analysis, fr, H1)
        for W, D in sizes:
            ev = evaluate(space, fr, -W / 2, W / 2, u0, u0 + D, H1, head1)
            cands.append(dict(theta=th, W=W, D=D, u0=u0, ev=ev, fr=fr))
    cands.sort(key=lambda c: -c["ev"]["score"])

    # --- optional second level (pinwheel around the trunk) ------------------
    def second_options(c):
        out = []
        for kind, H2 in (("upper", H1 + LEVEL_STEP), ("lower", H1 - LEVEL_STEP)):
            if H2 < 0.8:
                continue
            for s in (1, -1):
                fr2 = Frame(ox, oz, c["theta"] + s * math.pi / 2)
                u0b = _u0(analysis, fr2, H2) if H2 - 0.3 <= clear else _u0(analysis, fr2, clear)
                if c["W"] / 2 - u0b < 0.75:
                    continue
                for W2, D2 in SECOND_SIZES:
                    a0, a1 = (-c["u0"], W2 - c["u0"]) if s == 1 else (c["u0"] - W2, c["u0"])
                    head = ROOF_HEADROOM if (top_roof and kind == "upper") else HEADROOM
                    ev = evaluate(space, fr2, a0, a1, u0b, u0b + D2, H2, head)
                    out.append(dict(kind=kind, H=H2, s=s, fr=fr2, a0=a0, a1=a1, u0=u0b, W=W2, D=D2, ev=ev))
        return sorted(out, key=lambda q: -q["ev"]["score"])

    best, best2 = cands[0], None
    if n_levels == 2:
        top = None
        for c in cands[:6]:
            opts2 = second_options(c)
            if not opts2:
                continue
            total = c["ev"]["score"] + opts2[0]["ev"]["score"]
            if top is None or total > top[0]:
                top = (total, c, opts2[0])
        if top:
            _, best, best2 = top
        else:
            warnings.append("No room was found for a second level; showing one level.")
            n_levels = 1

    # --- assemble levels -----------------------------------------------------
    B = Builder()
    levels = []
    main_is_top = not (best2 and best2["kind"] == "upper")
    walls = opt["walls"] if opt["walls"] in ("none", "half", "full") else "none"
    Lm = _level(0, "Main level", best["fr"], -best["W"] / 2, best["W"] / 2, best["u0"], best["D"], H1,
                main_support(H1), top_roof and main_is_top, walls, analysis)
    Lm["ev"] = best["ev"]
    levels.append(Lm)
    if best2:
        nm = "Upper level" if best2["kind"] == "upper" else "Lower level"
        L2 = _level(1, nm, best2["fr"], best2["a0"], best2["a1"], best2["u0"], best2["D"], best2["H"],
                    main_support(best2["H"]), top_roof and not main_is_top, walls, analysis)
        L2["ev"] = best2["ev"]
        levels.append(L2)

    # trunk opening in the tree-side rail of each level
    for L in levels:
        x, z, r = trunk_at(analysis, min(L["H"] + 0.5, clear))
        ta = (np.array([x, 0, z]) - L["frame"].o) @ L["frame"].w
        if L["a0"] < ta < L["a1"]:
            L["openings"].setdefault("back", []).append((ta - L["a0"] - r - 0.05, ta - L["a0"] + r + 0.05))

    access = []
    lowest = min(levels, key=lambda q: q["H"])
    # link between levels along the edge they share
    if best2:
        s, u0b = best2["s"], best2["u0"]
        hi_l, lo_l = (levels[1], Lm) if best2["kind"] == "upper" else (Lm, levels[1])
        shared0, shared1 = u0b, min(best["W"] / 2, u0b + best2["D"])
        mid_main = (shared0 + shared1) / 2 * s            # a-coordinate on the main level's back edge
        t_main = mid_main - Lm["a0"]
        edge2 = "left" if s == 1 else "right"
        t_second = (shared0 + shared1) / 2 - u0b          # distance along the second level's side edge
        if hi_l is Lm:
            Lm["force_post"] = (s,)      # a knee brace here would cut through the lower deck's headroom
            info = build_ladder(B, space, Lm, "back", t_main, lo_l["H"], "Ladder between levels")
            levels[1]["openings"].setdefault(edge2, []).append((t_second - 0.36, t_second + 0.36))
        else:
            info = build_ladder(B, space, levels[1], edge2, t_second, lo_l["H"], "Ladder between levels")
            Lm["openings"].setdefault("back", []).append((t_main - 0.36, t_main + 0.36))
        access.append(dict(kind="between-levels", **info))

    # ground ladder on the lowest level: pick the free edge with the clearest landing
    def ladder_score(L, edge):
        (sa, sb), (ea, eb), (na, nb) = edge_geometry(L, edge)
        mid = L["frame"].p((sa + ea) / 2 + na * (L["H"] * 0.27 + 0.4), (sb + eb) / 2 + nb * (L["H"] * 0.27 + 0.4), 0)
        blocked = 0
        if len(space.other):
            near = np.hypot(space.other[:, 0] - mid[0], space.other[:, 2] - mid[2]) < 0.5
            blocked = int((near & (space.other[:, 1] < 2.0)).sum())
        if len(space.tree):
            near = np.hypot(space.tree[:, 0] - mid[0], space.tree[:, 2] - mid[2]) < 0.4
            blocked += int((near & (space.tree[:, 1] < 2.0)).sum())
        walk_d = float(np.min(np.hypot(space.walk[:, 0] - mid[0], space.walk[:, 1] - mid[2])))
        beyond = max(0.0, math.hypot(mid[0], mid[2]) - space.known_r)
        return blocked * 1.0 + walk_d * 0.5 + beyond * 2.0

    free_edges = [e for e in ("front", "left", "right") if e not in lowest["openings"]]
    edge = min(free_edges, key=lambda e: ladder_score(lowest, e))
    (sa, sb), (ea, eb), _ = edge_geometry(lowest, edge)
    info = build_ladder(B, space, lowest, edge, math.hypot(ea - sa, eb - sb) / 2, None, "Ladder")
    access.insert(0, dict(kind="ground", edge=edge, **info))

    for L in levels:
        build_level(B, space, L)

    # --- feasibility report --------------------------------------------------
    report = []
    prune = []
    for L in levels:
        ev = L["ev"]
        conflicts = describe_conflicts(space, analysis, L, ev)
        issues = list(L["issues"])
        if ev["other_vox"] > 6:
            issues.append(("blocked", "Overlaps a fence, building or other structure in the scan."))
        elif ev["other_vox"] > 0:
            issues.append(("caution", "Very close to a fence, building or other structure."))
        majors = [c for c in conflicts if c["action"] == "work-around"]
        minors = [c for c in conflicts if c["action"] == "prune"]
        if majors:
            issues.append(("caution", f"{len(majors)} large limb(s) pass through the headroom."))
        if minors:
            issues.append(("note", f"{len(minors)} small limb(s) to prune."))
        if ev["unknown"] > 0.15:
            issues.append(("caution", "Part of this platform is outside the scanned area; walk a wider circle to confirm it is clear."))
        if L["support"] == "posts" and L["H"] - 0.3 > clear:
            issues.append(("note", "Sits above the main fork, so it stands on posts and does not load the tree."))
        if L["H"] > 3.0:
            issues.append(("caution", "Deck is over 10 ft up; taller guards and an engineered design are advisable."))
        worst = "good"
        for sev, _ in issues:
            if sev == "blocked":
                worst = "blocked"
            elif sev == "caution" and worst != "blocked":
                worst = "caution"
        for c in conflicts:
            prune.append(dict(level=L["name"], **c))
        fr = L["frame"]
        corners = [fr.p(a, b, 0) for a, b in ((L["a0"], L["b0"]), (L["a1"], L["b0"]), (L["a1"], L["b1"]), (L["a0"], L["b1"]))]
        report.append(dict(
            index=L["index"], name=L["name"], status=worst, height=round(L["H"], 2),
            width=round(L["a1"] - L["a0"], 2), depth=round(L["b1"] - L["b0"], 2),
            area=round(ev["area"], 2), azimuth_deg=round(math.degrees(fr.theta) % 360, 0),
            support=L["support"], support_text=L.get("support_text", ""), sizing=L.get("sizing", {}),
            roof=L["roof"], walls=L["walls"],
            issues=[dict(severity=s, text=t) for s, t in issues], conflicts=conflicts,
            footprint=[[round(float(c[0]), 2), round(float(c[2]), 2)] for c in corners],
            posts=[[round(v, 2) for v in p] for p in L["posts"]],
            tab=L.get("tab")))

    overall = "good"
    if any(r["status"] == "blocked" for r in report):
        overall = "blocked"
    elif any(r["status"] == "caution" for r in report):
        overall = "caution"

    # alternatives for the main level, one per distinct direction
    alts, seen = [], set()
    for c in cands:
        key = round(math.degrees(c["theta"]))
        if key in seen:
            continue
        seen.add(key)
        ev = c["ev"]
        alts.append(dict(azimuth_deg=key % 360, width=round(c["W"], 2), depth=round(c["D"], 2),
                         score=round(ev["score"], 2),
                         status="blocked" if ev["other_vox"] > 6 else ("caution" if ev["limb_vox"] > 40 or ev["unknown"] > 0.15 else "good")))
    lo_band = min(L["H"] for L in levels) - 0.3
    hi_band = max(L["H"] for L in levels) + HEADROOM

    design = dict(
        options=opt,
        summary=dict(status=overall, levels=len(levels),
                     total_area=round(sum(r["area"] for r in report), 2),
                     trunk_diameter=analysis["trunk"]["dbh"], fork_height=analysis["fork"]["height"],
                     scale_source=analysis["scale"]["source"]),
        levels=report, access=access, prune=prune, alternatives=alts[:24],
        plan=plan_map(space, lo_band, hi_band),
        walk_path=analysis["walk_path"],
        trunk=dict(sections=analysis["trunk"]["sections"]),
        limbs=[dict(id=l["id"], diameter=l["diameter"], nodes=l["nodes"]) for l in analysis["limbs"]],
        parts=B.parts, connectors=B.connectors,
        bom=bill_of_materials(B, levels),
        warnings=warnings,
        disclaimer=("Concept layout only. Member sizes, connectors and tree attachments are preliminary "
                    "rules of thumb and must be reviewed by a qualified engineer, and the tree by an "
                    "arborist, before building. Check local permit rules."),
    )
    return design


# ------------------------------------------------------------------- BOM

def _pack(lengths_m: list[float]) -> Counter:
    """First-fit-decreasing cut packing into stock lengths. Returns {stock_ft: count}."""
    kerf = 0.004
    longest = cat.STOCK_LENGTHS_FT[-1] * FT
    bins: list[float] = []
    for length in sorted(lengths_m, reverse=True):
        length = min(length, longest)
        for i, used in enumerate(bins):
            if used + length + kerf <= 12 * FT or (used == 0):
                bins[i] = used + length + kerf
                break
        else:
            bins.append(length + kerf)
    out: Counter = Counter()
    for used in bins:
        ft = next((s for s in cat.STOCK_LENGTHS_FT if s * FT >= used - kerf - 1e-6), cat.STOCK_LENGTHS_FT[-1])
        out[ft] += 1
    return out


def bill_of_materials(B: Builder, levels: list[dict]) -> dict:
    by_stock = defaultdict(list)
    cuts: Counter = Counter()
    for p in B.parts:
        if p["shape"] != "box" or p["stock"] not in LUMBER:
            continue
        by_stock[p["stock"]].append(p["dims"][0])
        cuts[(p["stock"], p["label"], round(p["dims"][0] / IN * 8) / 8)] += 1
    lumber = []
    for stock, lengths in sorted(by_stock.items()):
        for ft, n in sorted(_pack(lengths).items()):
            lumber.append(dict(item=f"{stock} x {ft} ft", stock=stock, length_ft=ft, qty=n))
    cut_list = [dict(stock=s, use=u, length_in=l, qty=n) for (s, u, l), n in sorted(cuts.items())]

    conn = Counter(c["model"] for c in B.connectors)
    hardware = [dict(model=m, qty=n, desc=cat.CONNECTORS[m]["desc"], maker=cat.CONNECTORS[m]["maker"])
                for m, n in sorted(conn.items())]
    fasteners = [dict(model=m, qty=int(n), desc=cat.FASTENERS[m]["desc"], maker=cat.FASTENERS[m]["maker"])
                 for m, n in sorted(B.fasteners.items()) if n > 0]

    other = []
    footings = sum(1 for p in B.parts if p["kind"] == "footing")
    if footings:
        vol = math.pi * (cat.FOOTING_DIAMETER / 2) ** 2 * cat.FOOTING_DEPTH / (FT ** 3)
        other.append(dict(item="Concrete mix, 80 lb bag", qty=math.ceil(footings * vol / 0.6),
                          note=f"{footings} piers, 12 in. diameter x 36 in. deep (adjust to local frost depth)"))
        other.append(dict(item="Concrete form tube, 12 in. x 4 ft", qty=footings, note=""))
    wall_area = sum(L["wall_area"] for L in levels)
    if wall_area:
        other.append(dict(item="Plywood siding panel, 4 x 8 ft", qty=math.ceil(wall_area / (32 * FT * FT) * 1.1), note="walls"))
    roof_area = sum(L["roof_area"] for L in levels)
    if roof_area:
        other.append(dict(item="Corrugated roof panel, 26 in. x 8 ft", qty=math.ceil(roof_area / (2.0 * 8 * FT * FT) * 1.1), note="roof"))
    return dict(lumber=lumber, cut_list=cut_list, hardware=hardware, fasteners=fasteners, other=other,
                lumber_note=cat.LUMBER_NOTE)
