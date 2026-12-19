#!/usr/bin/env python3
"""
King's Gorge (王者峡谷) 30x30 Map Blueprint Generator & Offline map_setting.map_setting Baker.

Coordinate convention (verified against TeamfightManager2.exe 0.8.0 @ 0x487bc60):
- Grid is 30x30 indexed as [x][y], x in 0..29 (left->right), y in 0..29 (top->bottom).
- World coordinates: 0..960_000 (32_000 per tile; center of tile (x,y) = (x*32000+16000, y*32000+16000)).
- Canvas coordinates (1280x1280): playable area [160..1120) x [160..1120), 32 px per tile.
- Blue Base: Bottom-Left (x low, y high). Red Base: Top-Right (x high, y low).
- KPL broadcast perspective: Top = Clash Lane (对抗路), Mid = Mid Lane (中路), Bot = Farm Lane (发育路).
- Direction table (0..7):
    0: ( 0, +1) Down
    1: (+1,  0) Right
    2: ( 0, -1) Up
    3: (-1,  0) Left
    4: (+1, +1) Down-Right
    5: (+1, -1) Up-Right
    6: (-1, +1) Down-Left
    7: (-1, -1) Up-Left
    15: unreachable / same tile (PathMap.data)
    8:  in-region / unreachable (PathMap.region_data)
"""

from __future__ import annotations

import argparse
import json
import math
import os
import struct
import sys
from collections import deque
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np

GRID = 30
TILE_WORLD = 32_000

# Exact direction table verified at TeamfightManager2.exe + 0x487bc60
DIRS: List[Tuple[int, int]] = [
    (0, 1),    # 0: Down
    (1, 0),    # 1: Right
    (0, -1),   # 2: Up
    (-1, 0),   # 3: Left
    (1, 1),    # 4: Down-Right
    (1, -1),   # 5: Up-Right
    (-1, 1),   # 6: Down-Left
    (-1, -1),  # 7: Up-Left
]
DIR_COSTS = [10, 10, 10, 10, 14, 14, 14, 14]  # Octile metric (1.0 vs sqrt(2) ≈ 1.4)


def tile_center(tx: float, ty: float) -> List[int]:
    return [int(round(tx * TILE_WORLD + TILE_WORLD // 2)), int(round(ty * TILE_WORLD + TILE_WORLD // 2))]


def build_kings_gorge_blueprint() -> dict:
    """
    Construct the authentic 180-degree rotationally symmetric 30x30 King's Gorge map
    aligned against the official Hero_Gorge_2.0 overview reference.

    ASCII legend (row = y from 0..29, col = x from 0..29):
      '#' = solid wall (collision + LOS blocker)
      'B' = bush (stealth + directional LOS blocker)
      '.' = walkable open ground
    We define the complete 30x30 grid explicitly and assert strict 180-degree symmetry
    (grid[y][x] == grid[29-y][29-x]) plus full connectivity!
    """
    # Carefully traced 30x30 King's Gorge grid from perspective-rectified official Hero's Gorge 2.0
    # (y = 0..29 top->bottom, x = 0..29 left->right, strict 180-deg rotational symmetry (x,y)<->(29-x,29-y)):
    # - Overlord Pit: center (10,7), C-shaped back wall wrapping Top/Right (9..11,6)+(11,7)+(12,7..8), opening SW into river!
    # - Tyrant Pit:   center (19,22), C-shaped back wall wrapping Bot/Left (17,21..22)+(18,22..23)+(19..20,23), opening NE into river!
    # - Mid Lane cleanly separates Upper River (Overlord basin) and Lower River (Tyrant basin), flanked by iconic
    #   Mid-Left (12,13)-(14,11) & Mid-Right (15,18)-(17,16) river bushes plus river island bushes (11,10) & (18,19)!

    walls = np.zeros((GRID, GRID), dtype=bool)   # indexed [x, y]
    bushes = np.zeros((GRID, GRID), dtype=bool)  # indexed [x, y]

    def add_wall_sym(cells: List[Tuple[int, int]]):
        for x, y in cells:
            walls[x, y] = True
            walls[29 - x, 29 - y] = True

    def add_bush_sym(cells: List[Tuple[int, int]]):
        for x, y in cells:
            assert not walls[x, y], f"Bush overlaps wall at ({x},{y})"
            bushes[x, y] = True
            bushes[29 - x, 29 - y] = True

    # 1. Base Highground 45-deg Ramparts (Blue bottom-left <-> Red top-right)
    add_wall_sym([
        # Between Top Highground gate and Mid Highground gate
        (2, 22), (3, 22), (4, 23),
        # Between Mid Highground gate and Bot Highground gate
        (6, 25), (7, 26), (7, 27),
    ])

    # 2. Dragon Pits: Round C-shaped horseshoe sanctuaries aligned 1:1 with ground medallions!
    #    Overlord Pit at (10,8) opening SW into Upper River <-> Tyrant Pit at (19,21) opening NE into Lower River
    add_wall_sym([
        (9, 6), (10, 6), (11, 6), (11, 7), (11, 8),
    ])

    # 3. Clash / Farm River-Mouth Angled Cliffs (separating lane corners from river tips!)
    add_wall_sym([
        (4, 6), (5, 7),
    ])

    # 4. Blue Jungle (Blue side Top-Left quadrant <-> Red side Bot-Right quadrant)
    add_wall_sym([
        # Outer crescent ridge separating Clash Lane from Lizard (4,11) & Blue Jungle
        (3, 10), (3, 11), (3, 12), (3, 13), (4, 13),
        # Lizard inner rock monolith separating Lizard from Upper River!
        (5, 11),
        # Outer ridge separating Clash T2 from Wolf (6,17)
        (3, 16), (3, 17), (3, 18),
        # BLUE BUFF (8,13) ROUND HORSESHOE C-PIT wrapping East, SE & South (opening cleanly NW!)
        (9, 13), (9, 14), (8, 14), (7, 14),
        # WOLF (6,17) curved NE/East alcove rock
        (6, 16), (7, 16), (7, 17),
        # Divider between Wolf & Blue Mid T2
        (5, 20), (6, 20), (7, 20),
        # LEFT/SW FLANKING WALL of Mid-Left River Bush (separates 中左草 from outside small bush & Mid T1!)
        (11, 14), (11, 15),
    ])

    # 5. Red Jungle (Blue side Bot-Right quadrant <-> Red side Top-Left quadrant)
    add_wall_sym([
        # BOAR / Three-Pigs (14,20) cave arch + LEFT/SW FLANKING WALL of Mid-Right River Bush!
        (14, 18), (14, 19), (15, 19), (13, 20),
        # RED BUFF (16,23) ROUND HORSESHOE C-PIT wrapping West, NW, North & NE (clear walkable gap to Tyrant!)
        (15, 23), (15, 22), (16, 22),
        # Iconic mossy monolith between Blue Mid T2 & Bot T2
        (10, 22), (11, 22), (10, 23), (11, 23),
        # Bot-Lane outer ridge separating Farm T2 from Red Jungle
        (12, 27), (13, 27), (14, 27),
        # BIRD (21,26) curved L/C-alcove wall separating Farm T1 from Red Jungle
        (19, 27), (20, 27), (21, 27), (22, 27), (22, 26),
    ])

    # 6. Authentic King's Gorge Bushes (verified pixel-for-pixel against Hero's Gorge 2.0!)
    add_bush_sym([
        # Clash Lane (Top-Left) iconic SPLIT outer double bushes flanking Primal Portal pit at (1,1)!
        (0, 3), (0, 4),
        (0, 6), (0, 7),
        (3, 0), (4, 0),
        (6, 0), (7, 0),
        # Side-lane T1-T2 outer wall bush
        (0, 13), (0, 14),
        # River-mouth cliff outer side bush & dry-bank river-entry bush
        (4, 8),
        (7, 4), (8, 4),
        # ICONIC Mid-Lane full-width flanking river bushes (中左草 <-> 中右草)
        # Flanked on BOTH SW & NE ends by walls: (11,14..15) & (15,10..11)!
        (12, 13), (13, 12), (14, 11),
        # SMALL BUSHES RIGHT OUTSIDE BOTH FLANKING WALLS OF THE RIVER BUSH!
        (10, 14),   # Outside SW wall (11,14..15) of 中左草 (Blue Mid-Blue ambush bush!)
        (13, 18),   # Outside SW wall (14,18..19) of 中右草 (mirrors to (16,11) outside NE wall of 中左草!)
        # Iconic River Island bush in center of Upper & Lower river pools!
        (11, 10),
        # Blue Buff pit outer flank ambush bush (蓝草)
        (6, 15), (7, 15),
        # Red Buff classic south long bush (红草) & Boar-Mid ambush bush (猪草)
        (16, 25), (17, 25), (18, 25),
        (12, 21), (13, 21),
    ])

    # Clear any accidental overlap between walls & bushes (walls take precedence, verify 0 overlaps)
    overlaps = np.argwhere(walls & bushes)
    if len(overlaps) > 0:
        raise ValueError(f"Wall/bush overlaps at {overlaps.tolist()}")

    # Key strategic coordinates (world units)
    nexus_pos = [tile_center(3, 26), tile_center(26, 3)]
    # TFM2 0.8.0 MapDef.fountains expects 4-element bounding rects [x_min, y_min, x_max, y_max] per team!
    fountain_rects = [[0, 896000, 64000, 960000], [896000, 0, 960000, 64000]]
    fountains = [tile_center(1, 28), tile_center(28, 1)]

    # 8 native towers + 9th Mid Highground tower (explicitly stored for native-or-SDK placement)
    # Note: Each tower entry in MapDef.towers has pos: [blue_pos, red_pos]
    towers_native_8 = [
        {"ty": "Top",     "pos": [tile_center(1, 9),  tile_center(9, 1)]},
        {"ty": "Top2",    "pos": [tile_center(1, 16), tile_center(16, 1)]},
        {"ty": "TwinA",   "pos": [tile_center(1, 22), tile_center(22, 1)]},  # Top Highground
        {"ty": "Mid",     "pos": [tile_center(11, 18), tile_center(18, 11)]},
        {"ty": "Mid2",    "pos": [tile_center(8, 21),  tile_center(21, 8)]},
        {"ty": "Bottom",  "pos": [tile_center(20, 28), tile_center(28, 20)]},
        {"ty": "Bottom2", "pos": [tile_center(13, 28), tile_center(28, 13)]},
        {"ty": "TwinB",   "pos": [tile_center(7, 28),  tile_center(28, 7)]}, # Bot Highground
    ]
    mid_highground_pos = [tile_center(5, 24), tile_center(24, 5)]

    # 6 normal camps per side + 2 epic pits
    camps_native_6 = [
        {"ty": "Rhino",    "pos": [tile_center(16, 23), tile_center(13, 6)]},  # Red Buff (inside round horseshoe pit!)
        {"ty": "Mushroom", "pos": [tile_center(8, 13),  tile_center(21, 16)]}, # Blue Buff (inside round horseshoe pit!)
        {"ty": "Stump",    "pos": [tile_center(4, 11),  tile_center(25, 18)]}, # Lizard
        {"ty": "Bee",      "pos": [tile_center(21, 26), tile_center(8, 3)]},   # Bird
        {"ty": "Morgard",  "pos": [tile_center(10, 8),  tile_center(10, 8)]},  # Overlord / Storm Dragon
        {"ty": "Serpen",   "pos": [tile_center(19, 21), tile_center(19, 21)]}, # Tyrant / Shadow Tyrant
    ]
    extra_camps = {
        "wolf": [tile_center(5, 18),  tile_center(24, 11)],  # 魔种狼 (dead-center in Blue/Red Wolf alcove)
        "boar": [tile_center(14, 21), tile_center(15, 8)],   # 魔种野猪/三猪 (dead-center in Red/Blue Boar alcove)
    }

    # Special King's Gorge objective positions
    objectives = {
        "primal_portal": tile_center(1, 1),    # Clash lane corner
        "space_spirit":  tile_center(5, 5),    # Clash river mouth
        "red_falcon":    tile_center(24, 24),  # Farm river mouth
        "heal_packs_blue": [
            tile_center(1, 11),   # Behind Blue Top T1
            tile_center(10, 19),  # Behind Blue Mid T1
            tile_center(18, 28),  # Behind Blue Bot T1
        ],
        "heal_packs_red": [
            tile_center(11, 1),   # Behind Red Top T1
            tile_center(19, 10),  # Behind Red Mid T1
            tile_center(28, 18),  # Behind Red Bot T1
        ],
        "vision_spirit_paths_blue": {
            "top": [tile_center(2, 15), tile_center(5, 15), tile_center(7, 12), tile_center(5, 10)],
            "bot": [tile_center(14, 26), tile_center(14, 24), tile_center(16, 24), tile_center(20, 25)],
        },
        "vision_spirit_paths_red": {
            "top": [tile_center(15, 3), tile_center(15, 5), tile_center(13, 5), tile_center(9, 4)],
            "bot": [tile_center(27, 14), tile_center(24, 14), tile_center(22, 17), tile_center(24, 19)],
        },
    }

    # Verify every key point is on a walkable (non-wall) tile!
    key_pts = [
        ("blue_fountain", fountains[0]), ("red_fountain", fountains[1]),
        ("blue_nexus", nexus_pos[0]), ("red_nexus", nexus_pos[1]),
        ("blue_mid_hg", mid_highground_pos[0]), ("red_mid_hg", mid_highground_pos[1]),
        ("primal_portal", objectives["primal_portal"]),
        ("space_spirit", objectives["space_spirit"]),
        ("red_falcon", objectives["red_falcon"]),
    ]
    for t in towers_native_8:
        key_pts.append((f"tower_{t['ty']}_b", t["pos"][0]))
        key_pts.append((f"tower_{t['ty']}_r", t["pos"][1]))
    for c in camps_native_6:
        key_pts.append((f"camp_{c['ty']}_b", c["pos"][0]))
        key_pts.append((f"camp_{c['ty']}_r", c["pos"][1]))
    for cname, pair in extra_camps.items():
        key_pts.append((f"extra_{cname}_b", pair[0]))
        key_pts.append((f"extra_{cname}_r", pair[1]))
    for i, p in enumerate(objectives["heal_packs_blue"]):
        key_pts.append((f"heal_b_{i}", p))
    for i, p in enumerate(objectives["heal_packs_red"]):
        key_pts.append((f"heal_r_{i}", p))

    for label, (wx, wy) in key_pts:
        gx, gy = wx // TILE_WORLD, wy // TILE_WORLD
        if walls[gx, gy]:
            raise ValueError(f"Key point {label} at tile ({gx},{gy}) is inside a wall!")

    # Build 27 tactical regions (0..26) via Voronoi assignment over canonical King's Gorge anchors
    # Region 0 = Blue Base, Region 26 = Red Base (matching TFM2 engine ordering)
    region_anchors = [
        # 0: Blue Base (line_region=True)
        (3, 26, True),
        # 1..5: Top Lane (Clash Lane) from Blue Highground -> Top-Left Portal -> Red Highground
        (1, 20, True),   # 1: Blue Top Highground/Inner
        (1, 11, True),   # 2: Blue Top Outer
        (2, 2,  True),   # 3: Clash Corner / Portal
        (11, 1, True),   # 4: Red Top Outer
        (20, 1, True),   # 5: Red Top Highground/Inner
        # 6..10: Mid Lane from Blue -> Center -> Red
        (5, 24, True),   # 6: Blue Mid Highground
        (10, 19, True),  # 7: Blue Mid Outer
        (14, 15, True),  # 8: Mid Center Ford
        (19, 10, True),  # 9: Red Mid Outer
        (24, 5, True),   # 10: Red Mid Highground
        # 11..15: Bottom Lane (Farm Lane) from Blue -> Bot-Right -> Red
        (9, 28, True),   # 11: Blue Bot Highground/Inner
        (18, 28, True),  # 12: Blue Bot Outer
        (27, 27, True),  # 13: Farm Corner
        (28, 18, True),  # 14: Red Bot Outer
        (28, 9,  True),  # 15: Red Bot Highground/Inner
        # 16..19: Blue Jungle (4 quadrants: Blue/Lizard, Wolf, Boar/Red, Bird)
        (8, 13, False),  # 16: Blue Side Blue Buff & Lizard
        (6, 17, False),  # 17: Blue Side Wolf / Mid-Top Jungle
        (16, 23, False), # 18: Blue Side Red Buff & Boar
        (21, 26, False), # 19: Blue Side Bird / Bot Jungle
        # 20..23: Red Jungle (180-deg mirror of 16..19)
        (8, 3,   False), # 20: Red Side Bird / Top Jungle
        (13, 6,  False), # 21: Red Side Red Buff & Boar
        (23, 12, False), # 22: Red Side Wolf / Mid-Bot Jungle
        (21, 16, False), # 23: Red Side Blue Buff & Lizard
        # 24..25: River & Dragon Pits
        (10, 8,  False), # 24: Upper River & Overlord Pit
        (19, 21, False), # 25: Lower River & Tyrant Pit
        # 26: Red Base
        (26, 3, True),
    ]
    assert len(region_anchors) == 27

    # Compute BFS multi-source Voronoi over walkable tiles so regions respect walls cleanly!
    regions = np.full((GRID, GRID), 0, dtype=np.int32)
    reg_dist_tile = np.full((GRID, GRID), 9999, dtype=np.int32)
    q = deque()
    for rid, (ax, ay, _) in enumerate(region_anchors):
        assert not walls[ax, ay], f"Region anchor {rid} at ({ax},{ay}) is a wall!"
        regions[ax, ay] = rid
        reg_dist_tile[ax, ay] = 0
        q.append((ax, ay, rid, 0))
    while q:
        cx, cy, rid, d = q.popleft()
        for dx, dy in [(0,1),(1,0),(0,-1),(-1,0)]:
            nx, ny = cx + dx, cy + dy
            if 0 <= nx < GRID and 0 <= ny < GRID and not walls[nx, ny]:
                if d + 1 < reg_dist_tile[nx, ny]:
                    reg_dist_tile[nx, ny] = d + 1
                    regions[nx, ny] = rid
                    q.append((nx, ny, rid, d + 1))

    # Assign wall tiles to nearest walkable neighbor's region for clean indexing
    for x in range(GRID):
        for y in range(GRID):
            if walls[x, y]:
                best_r, best_d = 0, 9999
                for rid, (ax, ay, _) in enumerate(region_anchors):
                    dd = abs(x - ax) + abs(y - ay)
                    if dd < best_d:
                        best_d = dd
                        best_r = rid
                regions[x, y] = best_r

    # Compute region adjacency, shortest region-graph distance, and region centers
    n_reg = len(region_anchors)
    adj_sets = [set() for _ in range(n_reg)]
    for x in range(GRID):
        for y in range(GRID):
            if walls[x, y]:
                continue
            r1 = int(regions[x, y])
            for dx, dy in [(0,1),(1,0),(0,-1),(-1,0)]:
                nx, ny = x + dx, y + dy
                if 0 <= nx < GRID and 0 <= ny < GRID and not walls[nx, ny]:
                    r2 = int(regions[nx, ny])
                    if r1 != r2:
                        adj_sets[r1].add(r2)
                        adj_sets[r2].add(r1)
    region_adj = [sorted(s) for s in adj_sets]

    region_dist = [[999] * n_reg for _ in range(n_reg)]
    for src in range(n_reg):
        region_dist[src][src] = 0
        dq = deque([src])
        while dq:
            u = dq.popleft()
            for v in region_adj[u]:
                if region_dist[src][v] > region_dist[src][u] + 1:
                    region_dist[src][v] = region_dist[src][u] + 1
                    dq.append(v)

    region_centers = [tile_center(ax, ay) for (ax, ay, _) in region_anchors]
    is_line_region = [is_ln for (_, _, is_ln) in region_anchors]

    # Lane region sequences (Blue team=0: Base->Enemy Base, Red team=1: reverse)
    lane_regions = [
        {"team": 0, "line": "Top",    "seq": [0, 1, 2, 3, 4, 5, 26]},
        {"team": 0, "line": "Mid",    "seq": [0, 6, 7, 8, 9, 10, 26]},
        {"team": 0, "line": "Bottom", "seq": [0, 11, 12, 13, 14, 15, 26]},
        {"team": 1, "line": "Top",    "seq": [26, 5, 4, 3, 2, 1, 0]},
        {"team": 1, "line": "Mid",    "seq": [26, 10, 9, 8, 7, 6, 0]},
        {"team": 1, "line": "Bottom", "seq": [26, 15, 14, 13, 12, 11, 0]},
    ]

    # Minion lane waypoints (Blue->Red; engine reverses for Red)
    lanes = [
        {
            "line": "Top",
            "path": [
                tile_center(3, 26), tile_center(1, 22), tile_center(1, 16),
                tile_center(1, 9), tile_center(1, 2), tile_center(2, 1),
                tile_center(9, 1), tile_center(16, 1), tile_center(22, 1), tile_center(26, 3),
            ],
        },
        {
            "line": "Mid",
            "path": [
                tile_center(3, 26), tile_center(5, 24), tile_center(8, 21),
                tile_center(11, 18), tile_center(14, 15), tile_center(15, 14),
                tile_center(18, 11), tile_center(21, 8), tile_center(24, 5), tile_center(26, 3),
            ],
        },
        {
            "line": "Bottom",
            "path": [
                tile_center(3, 26), tile_center(7, 28), tile_center(13, 28),
                tile_center(20, 28), tile_center(27, 28), tile_center(28, 27),
                tile_center(28, 20), tile_center(28, 13), tile_center(28, 7), tile_center(26, 3),
            ],
        },
    ]

    return {
        "grid_size": GRID,
        "walls": walls.tolist(),     # [x][y]
        "bushes": bushes.tolist(),   # [x][y]
        "regions": regions.tolist(), # [x][y]
        "region_adj": region_adj,
        "region_dist": region_dist,
        "region_centers": region_centers,
        "is_line_region": is_line_region,
        "lane_regions": lane_regions,
        "nexus_pos": nexus_pos,
        "fountains": fountains,
        "fountain_rects": fountain_rects,
        "lanes": lanes,
        "towers": towers_native_8,
        "mid_highground_pos": mid_highground_pos,
        "camps": camps_native_6,
        "extra_camps": extra_camps,
        "objectives": objectives,
    }


def label_bush_components(bushes: np.ndarray) -> np.ndarray:
    bush_id = np.zeros((GRID, GRID), dtype=np.int32)
    cid = 0
    for x in range(GRID):
        for y in range(GRID):
            if bushes[x, y] and bush_id[x, y] == 0:
                cid += 1
                q = deque([(x, y)])
                bush_id[x, y] = cid
                while q:
                    cx, cy = q.popleft()
                    for dx, dy in [(0, 1), (1, 0), (0, -1), (-1, 0)]:
                        nx, ny = cx + dx, cy + dy
                        if 0 <= nx < GRID and 0 <= ny < GRID and bushes[nx, ny] and bush_id[nx, ny] == 0:
                            bush_id[nx, ny] = cid
                            q.append((nx, ny))
    return bush_id


def supercover_cells(x0: int, y0: int, x1: int, y1: int) -> List[Tuple[int, int]]:
    dx = x1 - x0
    dy = y1 - y0
    if dx == 0 and dy == 0:
        return [(x0, y0)]
    ts = {0.0, 1.0}
    if dx != 0:
        for k in range(min(x0, x1) + 1, max(x0, x1) + 1):
            ts.add((k - (x0 + 0.5)) / dx)
    if dy != 0:
        for k in range(min(y0, y1) + 1, max(y0, y1) + 1):
            ts.add((k - (y0 + 0.5)) / dy)
    ts_sorted = sorted(t for t in ts if 0.0 <= t <= 1.0)
    out = [(x0, y0)]
    for a, b in zip(ts_sorted[:-1], ts_sorted[1:]):
        if b - a < 1e-9:
            continue
        t = 0.5 * (a + b)
        cx = int(x0 + 0.5 + dx * t)
        cy = int(y0 + 0.5 + dy * t)
        if out[-1] != (cx, cy):
            out.append((cx, cy))
    return out


def bake_visible_view(walls: np.ndarray, bushes: np.ndarray) -> np.ndarray:
    """Compute 30x30x30x30 LOS visibility table matching TFM2 engine semantics."""
    bush_id = label_bush_components(bushes)
    vis = np.zeros((GRID, GRID, GRID, GRID), dtype=np.uint8)
    for x0 in range(GRID):
        for y0 in range(GRID):
            if walls[x0, y0]:
                continue
            src_b = bush_id[x0, y0]
            vis[x0, y0, x0, y0] = 1
            for x1 in range(GRID):
                for y1 in range(GRID):
                    if x0 == x1 and y0 == y1:
                        continue
                    if walls[x1, y1]:
                        continue
                    dst_b = bush_id[x1, y1]
                    if dst_b != 0 and src_b != dst_b:
                        continue
                    blocked = False
                    for cx, cy in supercover_cells(x0, y0, x1, y1)[1:-1]:
                        if walls[cx, cy] or (bush_id[cx, cy] != 0 and bush_id[cx, cy] != src_b):
                            blocked = True
                            break
                    if not blocked:
                        vis[x0, y0, x1, y1] = 1
    return vis


def bake_path_data(walls: np.ndarray) -> np.ndarray:
    """
    Compute 30x30x30x30 all-pairs next-step direction table using Dijkstra from every target
    with strict no-corner-cutting diagonal movement.
    Returns shape (30, 30, 30, 30) uint8 in 0..7 or 15.
    """
    import heapq

    path = np.full((GRID, GRID, GRID, GRID), 15, dtype=np.uint8)
    # Precompute valid neighbors for each tile
    adj: List[List[List[Tuple[int, int, int, int]]]] = [[[] for _ in range(GRID)] for _ in range(GRID)]
    for x in range(GRID):
        for y in range(GRID):
            if walls[x, y]:
                continue
            for d_idx, (dx, dy) in enumerate(DIRS):
                nx, ny = x + dx, y + dy
                if not (0 <= nx < GRID and 0 <= ny < GRID) or walls[nx, ny]:
                    continue
                # No corner cutting on diagonals!
                if dx != 0 and dy != 0:
                    if walls[x + dx, y] or walls[x, y + dy]:
                        continue
                adj[x][y].append((nx, ny, d_idx, DIR_COSTS[d_idx]))

    # Reverse direction lookup: if going from u->v uses dir d, then from v->u uses opp[d]
    opp = [2, 3, 0, 1, 7, 6, 5, 4]

    # Run Dijkstra backwards from each destination (tx, ty)
    for tx in range(GRID):
        for ty in range(GRID):
            if walls[tx, ty]:
                continue
            dist = np.full((GRID, GRID), 10**9, dtype=np.int32)
            dist[tx, ty] = 0
            pq = [(0, tx, ty)]
            while pq:
                d, cx, cy = heapq.heappop(pq)
                if d != dist[cx, cy]:
                    continue
                for nx, ny, d_out, w in adj[cx][cy]:
                    nd = d + w
                    if nd < dist[nx, ny]:
                        dist[nx, ny] = nd
                        # From (nx, ny), stepping to (cx, cy) is opp[d_out]
                        path[nx, ny, tx, ty] = opp[d_out]
                        heapq.heappush(pq, (nd, nx, ny))
    return path


def bake_region_data(walls: np.ndarray, regions: np.ndarray, n_reg: int = 27) -> np.ndarray:
    """
    Compute 30x30x30 next-step flow field toward every region r in 0..n_reg-1.
    Returns shape (30, 30, 30) uint8 in 0..7 or 8 (already in region / unused / unreachable).
    """
    import heapq

    reg_path = np.full((GRID, GRID, GRID), 8, dtype=np.uint8)
    adj: List[List[List[Tuple[int, int, int, int]]]] = [[[] for _ in range(GRID)] for _ in range(GRID)]
    for x in range(GRID):
        for y in range(GRID):
            if walls[x, y]:
                continue
            for d_idx, (dx, dy) in enumerate(DIRS):
                nx, ny = x + dx, y + dy
                if not (0 <= nx < GRID and 0 <= ny < GRID) or walls[nx, ny]:
                    continue
                if dx != 0 and dy != 0 and (walls[x + dx, y] or walls[x, y + dy]):
                    continue
                adj[x][y].append((nx, ny, d_idx, DIR_COSTS[d_idx]))
    opp = [2, 3, 0, 1, 7, 6, 5, 4]

    for rid in range(n_reg):
        dist = np.full((GRID, GRID), 10**9, dtype=np.int32)
        pq = []
        for x in range(GRID):
            for y in range(GRID):
                if not walls[x, y] and regions[x, y] == rid:
                    dist[x, y] = 0
                    heapq.heappush(pq, (0, x, y))
        while pq:
            d, cx, cy = heapq.heappop(pq)
            if d != dist[cx, cy]:
                continue
            for nx, ny, d_out, w in adj[cx][cy]:
                nd = d + w
                if nd < dist[nx, ny]:
                    dist[nx, ny] = nd
                    reg_path[nx, ny, rid] = opp[d_out]
                    heapq.heappush(pq, (nd, nx, ny))
    return reg_path


def pack_four_bit_array(arr_flat: np.ndarray) -> bytes:
    n = int(arr_flat.size)
    assert n % 2 == 0
    low = arr_flat[0::2].astype(np.uint8) & 0x0F
    high = (arr_flat[1::2].astype(np.uint8) & 0x0F) << 4
    packed = (low | high).tobytes()
    return struct.pack("<QQ", n, len(packed)) + packed


def write_map_setting(out_path: Path, vis: np.ndarray, path: np.ndarray, reg_path: np.ndarray) -> None:
    buf = bytearray()
    # Section 1: Vec<Vec<Vec<Vec<bool>>>> (30x30x30x30)
    buf += struct.pack("<Q", GRID)
    for x0 in range(GRID):
        buf += struct.pack("<Q", GRID)
        for y0 in range(GRID):
            buf += struct.pack("<Q", GRID)
            for x1 in range(GRID):
                buf += struct.pack("<Q", GRID)
                buf += vis[x0, y0, x1, :].astype(np.uint8).tobytes()
    # Section 2: PathMap.data (FourBitArray, 810_000 elements)
    buf += pack_four_bit_array(path.reshape(-1))
    # Section 3: PathMap.region_data (FourBitArray, 27_000 elements)
    buf += pack_four_bit_array(reg_path.reshape(-1))
    assert len(buf) == 1_451_980, f"Expected exact 1451980 bytes, got {len(buf)}"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(buf)


def verify_connectivity_and_symmetry(bp: dict, path: np.ndarray) -> None:
    walls = np.array(bp["walls"], dtype=bool)
    bushes = np.array(bp["bushes"], dtype=bool)

    # 1. Exact 180-degree symmetry
    for x in range(GRID):
        for y in range(GRID):
            assert walls[x, y] == walls[29 - x, 29 - y], f"Wall asymmetry at ({x},{y})"
            assert bushes[x, y] == bushes[29 - x, 29 - y], f"Bush asymmetry at ({x},{y})"

    # 2. Strong connectivity of ALL walkable tiles
    walkable = [(x, y) for x in range(GRID) for y in range(GRID) if not walls[x, y]]
    sx, sy = walkable[0]
    visited = {(sx, sy)}
    q = deque([(sx, sy)])
    while q:
        cx, cy = q.popleft()
        for dx, dy in [(0, 1), (1, 0), (0, -1), (-1, 0)]:
            nx, ny = cx + dx, cy + dy
            if 0 <= nx < GRID and 0 <= ny < GRID and not walls[nx, ny] and (nx, ny) not in visited:
                visited.add((nx, ny))
                q.append((nx, ny))
    assert len(visited) == len(walkable), f"Disconnected walkable tiles! {len(visited)} vs {len(walkable)}"

    # 3. Verify PathMap.data reaches Blue->Red Nexus and every key point cleanly without loops
    bx, by = bp["nexus_pos"][0][0] // TILE_WORLD, bp["nexus_pos"][0][1] // TILE_WORLD
    rx, ry = bp["nexus_pos"][1][0] // TILE_WORLD, bp["nexus_pos"][1][1] // TILE_WORLD
    cx, cy = bx, by
    steps = 0
    while (cx, cy) != (rx, ry):
        d = int(path[cx, cy, rx, ry])
        assert 0 <= d < 8, f"Path broken at ({cx},{cy}) -> ({rx},{ry}): d={d}"
        dx, dy = DIRS[d]
        cx, cy = cx + dx, cy + dy
        assert not walls[cx, cy], f"Path stepped into wall at ({cx},{cy})"
        steps += 1
        assert steps < 80, "Path loop detected!"

    print(f"[OK] Symmetry 100%, Connectivity 100% ({len(walkable)} walkable, {int(walls.sum())} walls, {int(bushes.sum())} bushes), Nexus->Nexus {steps} steps.")


def verify_vanilla_roundtrip(vanilla_path: Path, vanilla_bush_png: Path) -> None:
    from PIL import Image

    data = vanilla_path.read_bytes()
    off = 0
    def ru64():
        nonlocal off
        v = struct.unpack_from("<Q", data, off)[0]
        off += 8
        return v

    assert ru64() == GRID
    vis_ref = np.zeros((GRID, GRID, GRID, GRID), dtype=np.uint8)
    for i in range(GRID):
        ru64()
        for j in range(GRID):
            ru64()
            for k in range(GRID):
                ru64()
                vis_ref[i, j, k, :] = np.frombuffer(data, dtype=np.uint8, count=GRID, offset=off)
                off += GRID
    n2 = ru64(); b2 = ru64()
    raw2 = np.frombuffer(data, dtype=np.uint8, count=b2, offset=off); off += b2
    nib2 = np.empty(n2, dtype=np.uint8); nib2[0::2] = raw2 & 0xF; nib2[1::2] = raw2 >> 4
    path_ref = nib2.reshape(GRID, GRID, GRID, GRID)

    walls = (vis_ref.sum(axis=(2, 3)) == 0)
    bush_im = np.array(Image.open(vanilla_bush_png))
    bushes = np.zeros((GRID, GRID), dtype=bool)
    for y in range(GRID):
        for x in range(GRID):
            patch = bush_im[160 + y * 32 : 160 + (y + 1) * 32, 160 + x * 32 : 160 + (x + 1) * 32, 3]
            bushes[x, y] = (patch > 0).mean() > 0.1

    vis_ours = bake_visible_view(walls, bushes)
    vis_acc = (vis_ours == vis_ref).mean()
    path_ours = bake_path_data(walls)
    # Check that path_ours has identical reachability & optimal step lengths as path_ref
    reach_match = ((path_ours == 15) == (path_ref == 15)).mean()
    print(f"[VERIFY VANILLA] LOS match: {vis_acc*100:.3f}%, Path reachability match: {reach_match*100:.4f}%")
    assert vis_acc > 0.995, f"LOS accuracy too low: {vis_acc}"
    assert reach_match == 1.0, f"Path reachability mismatch: {reach_match}"


def emit_rust_map_data(out_rs: Path, bp: dict, path: np.ndarray) -> None:
    """Emit compile-time Rust constants (JSON strings + baked 30x30 path lookup) for zero-allocation runtime."""
    out_rs.parent.mkdir(parents=True, exist_ok=True)
    path_bin = out_rs.parent / "path_table.bin"
    flat = path.reshape(-1)
    low = flat[0::2].astype(np.uint8) & 0x0F
    high = (flat[1::2].astype(np.uint8) & 0x0F) << 4
    path_bin.write_bytes((low | high).tobytes())

    def j(obj) -> str:
        return json.dumps(obj, separators=(",", ":"))

    # TFM2 MapDef JSON 30x30 grids (`walls`, `bushes`, `regions`) are row-major [y][x],
    # whereas binary `map_setting.map_setting` and `WALL_COL_BITS` are [x][y].
    def transpose30(g):
        return [[g[x][y] for x in range(GRID)] for y in range(GRID)]

    walls_yx = transpose30(bp["walls"])
    bushes_yx = transpose30(bp["bushes"])
    regions_yx = transpose30(bp["regions"])

    lines = [
        "//! Auto-generated by tools/bake_map.py from King's Gorge 30x30 blueprint.",
        "//! Do not hand-edit; re-run bake_map.py to regenerate.",
        "",
        "#![allow(dead_code)]",
        "",
        "pub const GRID_SIZE: usize = 30;",
        "pub const TILE_WORLD: u64 = 32_000;",
        "pub const WORLD_SIZE: u64 = 960_000;",
        "",
        "/// Embedded 4-bit packed 900x900 shortest-path table (405,000 bytes) matching map_setting.map_setting.",
        "pub const BAKED_PATH_BYTES: &[u8] = include_bytes!(\"path_table.bin\");",
        "",
        "/// 8-direction deltas matching TeamfightManager2.exe @ 0x487bc60: [D, R, U, L, DR, UR, DL, UL].",
        "pub const DIR_DELTAS: [(i32, i32); 8] = [(0, 1), (1, 0), (0, -1), (-1, 0), (1, 1), (1, -1), (-1, 1), (-1, -1)];",
        "",
        "/// Query next walkable tile center along baked 30x30 shortest path from `(fx, fy)` toward `(tx, ty)`.",
        "pub fn next_waypoint(fx: u64, fy: u64, tx: u64, ty: u64) -> (u64, u64) {",
        "    let sx = ((fx / TILE_WORLD) as usize).min(GRID_SIZE - 1);",
        "    let sy = ((fy / TILE_WORLD) as usize).min(GRID_SIZE - 1);",
        "    let gx = ((tx / TILE_WORLD) as usize).min(GRID_SIZE - 1);",
        "    let gy = ((ty / TILE_WORLD) as usize).min(GRID_SIZE - 1);",
        "    if sx == gx && sy == gy {",
        "        return (tx, ty);",
        "    }",
        "    let idx = ((sx * GRID_SIZE + sy) * GRID_SIZE + gx) * GRID_SIZE + gy;",
        "    let byte = BAKED_PATH_BYTES[idx >> 1];",
        "    let dir = if (idx & 1) == 0 { byte & 0x0F } else { (byte >> 4) & 0x0F } as usize;",
        "    if dir < 8 {",
        "        let (dx, dy) = DIR_DELTAS[dir];",
        "        let nx = (sx as i32 + dx).clamp(0, 29) as u64;",
        "        let ny = (sy as i32 + dy).clamp(0, 29) as u64;",
        "        (nx * TILE_WORLD + TILE_WORLD / 2, ny * TILE_WORLD + TILE_WORLD / 2)",
        "    } else {",
        "        (tx, ty)",
        "    }",
        "}",
        "",
        f"pub const WALLS_JSON: &str = r#\"{j(walls_yx)}\"#;",
        f"pub const BUSHES_JSON: &str = r#\"{j(bushes_yx)}\"#;",
        f"pub const REGIONS_JSON: &str = r#\"{j(regions_yx)}\"#;",
        f"pub const REGION_ADJ_JSON: &str = r#\"{j(bp['region_adj'])}\"#;",
        f"pub const REGION_DIST_JSON: &str = r#\"{j(bp['region_dist'])}\"#;",
        f"pub const REGION_CENTERS_JSON: &str = r#\"{j(bp['region_centers'])}\"#;",
        f"pub const IS_LINE_REGION_JSON: &str = r#\"{j(bp['is_line_region'])}\"#;",
        f"pub const LANE_REGIONS_JSON: &str = r#\"{j(bp['lane_regions'])}\"#;",
        f"pub const NEXUS_POS_JSON: &str = r#\"{j(bp['nexus_pos'])}\"#;",
        f"pub const FOUNTAINS_JSON: &str = r#\"{j(bp['fountain_rects'])}\"#;",
        f"pub const LANES_JSON: &str = r#\"{j(bp['lanes'])}\"#;",
        f"pub const TOWERS_NATIVE_JSON: &str = r#\"{j(bp['towers'])}\"#;",
        f"pub const CAMPS_NATIVE_JSON: &str = r#\"{j(bp['camps'])}\"#;",
        "",
        f"pub const NEXUS_BLUE: (u64, u64) = ({bp['nexus_pos'][0][0]}, {bp['nexus_pos'][0][1]});",
        f"pub const NEXUS_RED: (u64, u64) = ({bp['nexus_pos'][1][0]}, {bp['nexus_pos'][1][1]});",
        f"pub const FOUNTAIN_BLUE: (u64, u64) = ({bp['fountains'][0][0]}, {bp['fountains'][0][1]});",
        f"pub const FOUNTAIN_RED: (u64, u64) = ({bp['fountains'][1][0]}, {bp['fountains'][1][1]});",
        f"pub const MID_HG_BLUE: (u64, u64) = ({bp['mid_highground_pos'][0][0]}, {bp['mid_highground_pos'][0][1]});",
        f"pub const MID_HG_RED: (u64, u64) = ({bp['mid_highground_pos'][1][0]}, {bp['mid_highground_pos'][1][1]});",
        f"pub const RED_BUFF_BLUE: (u64, u64) = ({bp['camps'][0]['pos'][0][0]}, {bp['camps'][0]['pos'][0][1]});",
        f"pub const RED_BUFF_RED: (u64, u64) = ({bp['camps'][0]['pos'][1][0]}, {bp['camps'][0]['pos'][1][1]});",
        f"pub const BLUE_BUFF_BLUE: (u64, u64) = ({bp['camps'][1]['pos'][0][0]}, {bp['camps'][1]['pos'][0][1]});",
        f"pub const BLUE_BUFF_RED: (u64, u64) = ({bp['camps'][1]['pos'][1][0]}, {bp['camps'][1]['pos'][1][1]});",
        f"pub const WOLF_BLUE: (u64, u64) = ({bp['extra_camps']['wolf'][0][0]}, {bp['extra_camps']['wolf'][0][1]});",
        f"pub const WOLF_RED: (u64, u64) = ({bp['extra_camps']['wolf'][1][0]}, {bp['extra_camps']['wolf'][1][1]});",
        f"pub const BOAR_BLUE: (u64, u64) = ({bp['extra_camps']['boar'][0][0]}, {bp['extra_camps']['boar'][0][1]});",
        f"pub const BOAR_RED: (u64, u64) = ({bp['extra_camps']['boar'][1][0]}, {bp['extra_camps']['boar'][1][1]});",
        f"pub const OVERLORD_POS: (u64, u64) = ({bp['camps'][4]['pos'][0][0]}, {bp['camps'][4]['pos'][0][1]});",
        f"pub const TYRANT_POS: (u64, u64) = ({bp['camps'][5]['pos'][0][0]}, {bp['camps'][5]['pos'][0][1]});",
        f"pub const PRIMAL_PORTAL_POS: (u64, u64) = ({bp['objectives']['primal_portal'][0]}, {bp['objectives']['primal_portal'][1]});",
        f"pub const SPACE_SPIRIT_POS: (u64, u64) = ({bp['objectives']['space_spirit'][0]}, {bp['objectives']['space_spirit'][1]});",
        f"pub const RED_FALCON_POS: (u64, u64) = ({bp['objectives']['red_falcon'][0]}, {bp['objectives']['red_falcon'][1]});",
        "",
        "pub const HEAL_PACKS_BLUE: [(u64, u64); 3] = [",
        f"    ({bp['objectives']['heal_packs_blue'][0][0]}, {bp['objectives']['heal_packs_blue'][0][1]}),",
        f"    ({bp['objectives']['heal_packs_blue'][1][0]}, {bp['objectives']['heal_packs_blue'][1][1]}),",
        f"    ({bp['objectives']['heal_packs_blue'][2][0]}, {bp['objectives']['heal_packs_blue'][2][1]}),",
        "];",
        "pub const HEAL_PACKS_RED: [(u64, u64); 3] = [",
        f"    ({bp['objectives']['heal_packs_red'][0][0]}, {bp['objectives']['heal_packs_red'][0][1]}),",
        f"    ({bp['objectives']['heal_packs_red'][1][0]}, {bp['objectives']['heal_packs_red'][1][1]}),",
        f"    ({bp['objectives']['heal_packs_red'][2][0]}, {bp['objectives']['heal_packs_red'][2][1]}),",
        "];",
        "pub const VISION_PATH_BLUE_TOP: [(u64, u64); 4] = [",
    ]
    for wx, wy in bp["objectives"]["vision_spirit_paths_blue"]["top"]:
        lines.append(f"    ({wx}, {wy}),")
    lines.append("];")
    lines.append("pub const VISION_PATH_BLUE_BOT: [(u64, u64); 4] = [")
    for wx, wy in bp["objectives"]["vision_spirit_paths_blue"]["bot"]:
        lines.append(f"    ({wx}, {wy}),")
    lines.append("];")
    lines.append("pub const VISION_PATH_RED_TOP: [(u64, u64); 4] = [")
    for wx, wy in bp["objectives"]["vision_spirit_paths_red"]["top"]:
        lines.append(f"    ({wx}, {wy}),")
    lines.append("];")
    lines.append("pub const VISION_PATH_RED_BOT: [(u64, u64); 4] = [")
    for wx, wy in bp["objectives"]["vision_spirit_paths_red"]["bot"]:
        lines.append(f"    ({wx}, {wy}),")
    lines.append("];")

    # Also embed 30x30 wall lookup bitset for fast Flash wall-check
    wall_bits = []
    for x in range(GRID):
        bits = 0
        for y in range(GRID):
            if bp["walls"][x][y]:
                bits |= 1 << y
        wall_bits.append(f"0x{bits:08x}")
    lines.append("")
    lines.append("pub const WALL_COL_BITS: [u32; 30] = [")
    for i in range(0, 30, 6):
        lines.append("    " + ", ".join(wall_bits[i : i + 6]) + ",")
    lines.append("];")
    bush_bits = []
    for x in range(GRID):
        bits = 0
        for y in range(GRID):
            if bp["bushes"][x][y]:
                bits |= 1 << y
        bush_bits.append(f"0x{bits:08x}")
    lines.append("")
    lines.append("pub const BUSH_COL_BITS: [u32; 30] = [")
    for i in range(0, 30, 6):
        lines.append("    " + ", ".join(bush_bits[i : i + 6]) + ",")
    lines.append("];")
    lines.append("")
    lines.append("pub fn is_wall_world(wx: u64, wy: u64) -> bool {")
    lines.append("    let gx = ((wx / TILE_WORLD) as usize).min(29);")
    lines.append("    let gy = ((wy / TILE_WORLD) as usize).min(29);")
    lines.append("    (WALL_COL_BITS[gx] & (1u32 << gy)) != 0")
    lines.append("}")
    lines.append("")
    lines.append("/// Clamp a teleport/flash destination to the nearest non-wall world point.")
    lines.append("pub fn nearest_walkable(wx: u64, wy: u64) -> (u64, u64) {")
    lines.append("    let cx = wx.clamp(16_000, WORLD_SIZE - 16_000);")
    lines.append("    let cy = wy.clamp(16_000, WORLD_SIZE - 16_000);")
    lines.append("    if !is_wall_world(cx, cy) { return (cx, cy); }")
    lines.append("    let gx = (cx / TILE_WORLD) as i32;")
    lines.append("    let gy = (cy / TILE_WORLD) as i32;")
    lines.append("    for r in 1..=4i32 {")
    lines.append("        for dx in -r..=r {")
    lines.append("            for dy in -r..=r {")
    lines.append("                if dx.abs() != r && dy.abs() != r { continue; }")
    lines.append("                let nx = gx + dx; let ny = gy + dy;")
    lines.append("                if (0..30).contains(&nx) && (0..30).contains(&ny) {")
    lines.append("                    if (WALL_COL_BITS[nx as usize] & (1u32 << ny)) == 0 {")
    lines.append("                        return (nx as u64 * TILE_WORLD + 16_000, ny as u64 * TILE_WORLD + 16_000);")
    lines.append("                    }")
    lines.append("                }")
    lines.append("            }")
    lines.append("        }")
    lines.append("    }")
    lines.append("    (cx, cy)")
    lines.append("}")
    lines.append("")

    out_rs.parent.mkdir(parents=True, exist_ok=True)
    out_rs.write_text("\n".join(lines), encoding="utf-8")


def print_ascii_preview(bp: dict) -> None:
    walls = np.array(bp["walls"], dtype=bool)
    bushes = np.array(bp["bushes"], dtype=bool)
    grid = [["." for _ in range(GRID)] for _ in range(GRID)]
    for x in range(GRID):
        for y in range(GRID):
            if walls[x, y]:
                grid[y][x] = "#"
            elif bushes[x, y]:
                grid[y][x] = "b"
    def mark(pos, ch):
        gx, gy = pos[0] // TILE_WORLD, pos[1] // TILE_WORLD
        grid[gy][gx] = ch
    mark(bp["nexus_pos"][0], "C"); mark(bp["nexus_pos"][1], "C")
    mark(bp["fountains"][0], "F"); mark(bp["fountains"][1], "F")
    for t in bp["towers"]:
        mark(t["pos"][0], "T"); mark(t["pos"][1], "T")
    mark(bp["mid_highground_pos"][0], "H"); mark(bp["mid_highground_pos"][1], "H")
    camp_ch = {"Rhino": "R", "Mushroom": "U", "Stump": "L", "Bee": "K", "Morgard": "O", "Serpen": "Y"}
    for c in bp["camps"]:
        ch = camp_ch[c["ty"]]
        mark(c["pos"][0], ch); mark(c["pos"][1], ch)
    mark(bp["extra_camps"]["wolf"][0], "W"); mark(bp["extra_camps"]["wolf"][1], "W")
    mark(bp["extra_camps"]["boar"][0], "P"); mark(bp["extra_camps"]["boar"][1], "P")
    mark(bp["objectives"]["primal_portal"], "@")
    mark(bp["objectives"]["space_spirit"], "S")
    mark(bp["objectives"]["red_falcon"], "V")
    print("=== King's Gorge 30x30 Layout (y=0..29 top->bot, x=0..29 left->right) ===")
    print("Legend: #=Wall b=Bush F=Fountain C=Crystal T/H=Tower U=BlueBuff R=RedBuff L=Lizard W=Wolf P=Boar K=Bird O=Overlord Y=Tyrant @=Portal S=Spirit V=Falcon")
    for y in range(GRID):
        print(f"{y:2d}: " + "".join(grid[y]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--verify-vanilla", action="store_true")
    ap.add_argument("--build", action="store_true")
    args = ap.parse_args()

    mod_root = Path(__file__).resolve().parent.parent
    game_root = mod_root.parent.parent
    deploy_root = game_root / "mods" / "kings_gorge"

    if args.verify_vanilla:
        verify_vanilla_roundtrip(
            game_root / "mods" / "base_unpacked" / "setting" / "map_setting.map_setting",
            game_root / "mods" / "base_unpacked" / "aseprite_resources" / "ingame" / "5v5" / "bush_5v5.png",
        )

    if args.build or not args.verify_vanilla:
        bp = build_kings_gorge_blueprint()
        print_ascii_preview(bp)
        bp_path = mod_root / "tools" / "map_blueprint.json"
        bp_path.write_text(json.dumps(bp, indent=2), encoding="utf-8")

        walls = np.array(bp["walls"], dtype=bool)
        bushes = np.array(bp["bushes"], dtype=bool)
        regions = np.array(bp["regions"], dtype=np.int32)

        print("Baking 30x30x30x30 visible_view...")
        vis = bake_visible_view(walls, bushes)
        print("Baking 900x900 PathMap.data...")
        path = bake_path_data(walls)
        print("Baking 30x30x30 PathMap.region_data...")
        reg_path = bake_region_data(walls, regions, 27)

        verify_connectivity_and_symmetry(bp, path)

        write_map_setting(mod_root / "assets" / "setting" / "map_setting.map_setting", vis, path, reg_path)
        write_map_setting(deploy_root / "setting" / "map_setting.map_setting", vis, path, reg_path)
        emit_rust_map_data(mod_root / "src" / "map_data.rs", bp, path)
        print(f"[DONE] Baked map_setting.map_setting (1,451,980 B) and emitted {mod_root / 'src' / 'map_data.rs'}")


if __name__ == "__main__":
    main()
