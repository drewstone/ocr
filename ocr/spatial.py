"""Adjacency graph + coarse page zones derived from text-box geometry.

Privacy is the point of this module: by default (OCR_GEOMETRY=zone) the raw
coordinates are DISCARDED after this step. What survives in the database is
which page a snippet was on, which ninth of the page it sat in (3x3 zone), and
which snippets sat next to which (an unordered edge list). That is enough to
answer every "what was next to what, where" question — and not enough to
re-plot the drawing the labels came from. OCR_GEOMETRY=full keeps exact boxes;
OCR_GEOMETRY=none stores no layout at all.

All thresholds are in normalized page units (0..1)."""

import math

SAME_LINE_GAP = 0.06   # max horizontal gap for left/right adjacency
STACK_GAP = 0.035      # max vertical gap for above/below adjacency
NEAR_MAX = 0.18        # max center distance for 'near' edges
NEAR_CLOSE = 0.08      # 'adjacent' vs 'close' bucket boundary
K_NEAR = 4             # nearest-neighbor edges per block
MAX_BLOCKS = 1500      # O(n^2) guard; pages beyond this are extremely rare

_COLS = ["left", "center", "right"]
_ROWS = ["top", "middle", "bottom"]


def zone(b):
    cx = b["x"] + b["w"] / 2
    cy = b["y"] + b["h"] / 2
    return f"{_ROWS[min(2, max(0, int(cy * 3)))]}-{_COLS[min(2, max(0, int(cx * 3)))]}"


def page_relations(blocks):
    """Edges [(a_idx, b_idx, relation, bucket)], meaning: block b <relation> block a
    (relation is one of right_of | below | near; near is symmetric).

    Structural pass first (visual rows and stacks), then k-nearest fallback so
    isolated callouts on a drawing still get connected to their labels."""
    n = min(len(blocks), MAX_BLOCKS)
    if n < 2:
        return []
    bs = blocks[:n]
    cs = [(b["x"] + b["w"] / 2, b["y"] + b["h"] / 2) for b in bs]
    edges = {}

    for i in range(n):
        a = bs[i]
        for j in range(i + 1, n):
            b = bs[j]
            ov_y = min(a["y"] + a["h"], b["y"] + b["h"]) - max(a["y"], b["y"])
            ov_x = min(a["x"] + a["w"], b["x"] + b["w"]) - max(a["x"], b["x"])
            if ov_y > 0.5 * min(a["h"], b["h"]):
                left, right = (i, j) if cs[i][0] <= cs[j][0] else (j, i)
                gap = bs[right]["x"] - (bs[left]["x"] + bs[left]["w"])
                if gap <= SAME_LINE_GAP:
                    edges[(left, right)] = ("right_of", "adjacent")
                    continue
            if ov_x > 0.3 * min(a["w"], b["w"]):
                top, bot = (i, j) if cs[i][1] <= cs[j][1] else (j, i)
                gap = bs[bot]["y"] - (bs[top]["y"] + bs[top]["h"])
                if 0 <= gap <= STACK_GAP:
                    edges[(top, bot)] = ("below", "adjacent")

    for i in range(n):
        dists = sorted((math.dist(cs[i], cs[j]), j) for j in range(n) if j != i)
        for dist, j in dists[:K_NEAR]:
            if dist > NEAR_MAX:
                break
            key = (min(i, j), max(i, j))
            if key not in edges:
                edges[key] = ("near", "adjacent" if dist <= NEAR_CLOSE else "close")

    return [(a, b, r, bk) for (a, b), (r, bk) in sorted(edges.items())]
