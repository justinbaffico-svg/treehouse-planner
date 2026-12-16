"""Lumber sizes, connector catalog and preliminary sizing rules.

Everything here is data the design engine looks up, so it can be corrected or
extended without touching the layout code. Connector model numbers are from
memory of the Simpson Strong-Tie catalog and MUST be checked against the
current catalog before anyone builds from them; `asset` is where a real 3D
model file gets attached later (the viewer draws a placeholder until then).

Sizing rules are deliberately conservative rules of thumb in the spirit of the
IRC prescriptive deck tables (40 psf live load, #2 lumber, 16 in. joist
spacing). They are a starting point for a design review, not engineering.
"""
from __future__ import annotations

IN = 0.0254
FT = 0.3048

# nominal -> (thickness, depth) actual, metres
LUMBER = {
    "2x2": (1.5 * IN, 1.5 * IN),
    "2x4": (1.5 * IN, 3.5 * IN),
    "2x6": (1.5 * IN, 5.5 * IN),
    "2x8": (1.5 * IN, 7.25 * IN),
    "2x10": (1.5 * IN, 9.25 * IN),
    "2x12": (1.5 * IN, 11.25 * IN),
    "4x4": (3.5 * IN, 3.5 * IN),
    "6x6": (5.5 * IN, 5.5 * IN),
    "5/4x6": (1.0 * IN, 5.5 * IN),
}
STOCK_LENGTHS_FT = [8, 10, 12, 16]
LUMBER_NOTE = "Pressure-treated, ground-contact rated for posts; #2 or better."

# max clear span (m) -> size
JOIST_RULES = [(1.9, "2x6"), (3.1, "2x8"), (3.8, "2x10")]
BEAM_RULES = [(1.9, "2x8"), (2.5, "2x10"), (3.1, "2x12")]
JOIST_SPACING = 16 * IN
POST_4X4_MAX_HEIGHT = 2.4      # taller unbraced posts step up to 6x6
GUARD_HEIGHT = 36 * IN
BALUSTER_SPACING = 4.5 * IN    # keeps the clear gap under 4 in.
TRUNK_GAP = 2 * IN             # room for growth and sway
FOOTING_DIAMETER = 12 * IN
FOOTING_DEPTH = 36 * IN        # must reach below local frost depth


def pick(rules: list[tuple[float, str]], span: float) -> tuple[str, bool]:
    """Return (size, within_rule). Falls back to the largest size if over."""
    for limit, size in rules:
        if span <= limit:
            return size, True
    return rules[-1][1], False


# kind is used for layer toggles and placeholder shapes; size is the placeholder
# bounding box in metres (x, y, z).
CONNECTORS = {
    "LUS26Z": dict(maker="Simpson Strong-Tie", kind="hanger", desc="Face-mount joist hanger, 2x6", size=(0.040, 0.12, 0.045), fasteners={"SD9112": 8}),
    "LUS28Z": dict(maker="Simpson Strong-Tie", kind="hanger", desc="Face-mount joist hanger, 2x8", size=(0.040, 0.165, 0.045), fasteners={"SD9112": 10}),
    "LUS210Z": dict(maker="Simpson Strong-Tie", kind="hanger", desc="Face-mount joist hanger, 2x10", size=(0.040, 0.20, 0.045), fasteners={"SD9112": 12}),
    "BCS2-2/4Z": dict(maker="Simpson Strong-Tie", kind="post_cap", desc="Post cap, 2-ply 2x beam on 4x4 post", size=(0.10, 0.15, 0.10), fasteners={"SD9112": 12}),
    "BCS2-3/6Z": dict(maker="Simpson Strong-Tie", kind="post_cap", desc="Post cap, 3-ply 2x beam on 6x6 post", size=(0.15, 0.18, 0.15), fasteners={"SD9112": 16}),
    "ABU44Z": dict(maker="Simpson Strong-Tie", kind="post_base", desc="Adjustable standoff post base, 4x4", size=(0.10, 0.14, 0.10), fasteners={"SD9112": 12, "TITEN-HD-1/2": 1}),
    "ABU66Z": dict(maker="Simpson Strong-Tie", kind="post_base", desc="Adjustable standoff post base, 6x6", size=(0.15, 0.16, 0.15), fasteners={"SD9112": 12, "TITEN-HD-5/8": 1}),
    "DTT1Z": dict(maker="Simpson Strong-Tie", kind="tension_tie", desc="Deck tension tie for guard posts", size=(0.04, 0.18, 0.04), fasteners={"SD9112": 6, "SDWH-3/8": 1}),
    "H2.5AZ": dict(maker="Simpson Strong-Tie", kind="tie", desc="Hurricane tie, rafter to beam", size=(0.04, 0.13, 0.04), fasteners={"SD9112": 10}),
    "A35Z": dict(maker="Simpson Strong-Tie", kind="angle", desc="Framing angle", size=(0.04, 0.115, 0.04), fasteners={"SD9112": 12}),
    "KBS1Z": dict(maker="Simpson Strong-Tie", kind="brace", desc="Knee-brace stabilizer", size=(0.04, 0.20, 0.06), fasteners={"SD9112": 12}),
    "TAB": dict(maker="Other (not Simpson)", kind="tree_bolt", desc="Treehouse attachment bolt, 1-1/4 in., with floating bracket", size=(0.23, 0.07, 0.07), fasteners={}),
}

FASTENERS = {
    "SD9112": dict(maker="Simpson Strong-Tie", desc="Strong-Drive SD Connector screw, #9 x 1-1/2 in."),
    "SDWS-4": dict(maker="Simpson Strong-Tie", desc="Strong-Drive SDWS Timber screw, 4 in."),
    "SDWS-6": dict(maker="Simpson Strong-Tie", desc="Strong-Drive SDWS Timber screw, 6 in."),
    "SDWH-3/8": dict(maker="Simpson Strong-Tie", desc="Strong-Drive SDWH Timber-Hex screw, 6 in."),
    "SDWH-8": dict(maker="Simpson Strong-Tie", desc="Strong-Drive SDWH Timber-Hex screw, 8 in. (brace to trunk)"),
    "DSV-2.5": dict(maker="Simpson Strong-Tie", desc="Deck-Drive DSV Wood screw, #10 x 2-1/2 in."),
    "TITEN-HD-1/2": dict(maker="Simpson Strong-Tie", desc="Titen HD screw anchor, 1/2 x 6 in."),
    "TITEN-HD-5/8": dict(maker="Simpson Strong-Tie", desc="Titen HD screw anchor, 5/8 x 6 in."),
}

HANGER_FOR = {"2x6": "LUS26Z", "2x8": "LUS28Z", "2x10": "LUS210Z"}
