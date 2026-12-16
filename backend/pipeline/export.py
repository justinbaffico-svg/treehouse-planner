"""Build a GLB of the treehouse (real-world metres) for phone AR viewers."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import trimesh

COLORS = {
    "framing": (201, 160, 104, 255), "posts": (176, 138, 88, 255), "decking": (222, 190, 140, 255),
    "rails": (214, 178, 126, 255), "access": (190, 150, 96, 255), "roof": (96, 110, 118, 255),
    "walls": (188, 170, 140, 255), "foundation": (170, 170, 165, 255), "hardware": (150, 158, 164, 255),
}


def treehouse_glb(design: dict, path: Path, trunk_proxy: bool = True) -> None:
    meshes = []
    for p in design["parts"]:
        if p["shape"] == "cyl":
            # AR viewers rest the lowest point of the model on the floor, so only the top
            # of each concrete pier is included; the buried shaft would lift the whole
            # treehouse off the ground.
            cap = 0.08
            g = trimesh.creation.cylinder(radius=p["dims"][0], height=cap, sections=20)
            g.apply_transform(trimesh.transformations.rotation_matrix(-np.pi / 2, [1, 0, 0]))   # axis Z -> Y
            g.apply_translation([0, p["dims"][1] / 2 - cap / 2, 0])
        else:
            g = trimesh.creation.box(extents=p["dims"])
        g.apply_transform(np.array(p["m"]).reshape(4, 4))
        g.visual.face_colors = COLORS.get(p["layer"], (200, 200, 200, 255))
        meshes.append(g)
    for c in design["connectors"]:
        g = trimesh.creation.box(extents=c["dims"])
        g.apply_transform(np.array(c["m"]).reshape(4, 4))
        g.visual.face_colors = COLORS["hardware"]
        meshes.append(g)
    if trunk_proxy:
        # a simple stand-in for the trunk so the model can be lined up with the real tree
        sections = design["trunk"]["sections"]
        for i, s in enumerate(sections[::3]):
            base = 0.0 if i == 0 else s["h"]          # first slice reaches down to the ground
            top = s["h"] + 0.3
            g = trimesh.creation.cylinder(radius=s["d"] / 2, height=top - base, sections=18)
            g.apply_transform(trimesh.transformations.rotation_matrix(-np.pi / 2, [1, 0, 0]))
            g.apply_translation([s["x"], (top + base) / 2, s["z"]])
            g.visual.face_colors = (110, 96, 80, 255)
            meshes.append(g)
    trimesh.util.concatenate(meshes).export(path)
