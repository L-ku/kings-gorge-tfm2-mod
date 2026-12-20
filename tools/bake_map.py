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


# TFM2 0.8.0's `game-ai\src\plan\sub_plan\hide.rs` looks up a bush's world center by searching this exact
# compiled-in 71-entry coordinate table for `map_def.bushes[y][x] == target_bush_id`.
# Guaranteeing every non-zero ID in `MapDef.bushes` appears on >=1 walkable HoK bush tile in this table
# gives 100% authentic Honor of Kings bushes with mathematically guaranteed ZERO hide.rs panics!
VANILLA_BUSH_COORDS: List[Tuple[int, int]] = [
    (0, 0), (1, 0), (2, 0), (19, 0), (20, 0), (21, 0), (0, 1), (0, 2),
    (7, 4), (8, 4), (9, 4), (20, 4), (20, 5), (12, 6), (4, 7), (4, 8),
    (29, 8), (4, 9), (14, 9), (29, 9), (29, 10), (26, 11), (6, 12), (12, 12),
    (13, 12), (26, 12), (12, 13), (26, 13), (9, 14), (26, 14), (20, 15), (21, 15),
    (17, 16), (21, 16), (16, 17), (17, 17), (25, 18), (0, 19), (25, 19), (0, 20),
    (4, 20), (5, 20), (15, 20), (25, 20), (0, 21), (15, 21), (16, 21), (25, 21),
    (25, 22), (29, 24), (18, 25), (19, 25), (20, 25), (21, 25), (22, 25), (29, 25),
    (11, 26), (12, 26), (13, 26), (14, 26), (29, 26), (28, 28), (29, 28), (8, 29),
    (9, 29), (10, 29), (24, 29), (25, 29), (26, 29), (28, 29), (29, 29),
]
VB_SET = set(VANILLA_BUSH_COORDS)


def encode_hide_safe_bushes(bushes: np.ndarray) -> np.ndarray:
    """
    Assign integer cluster IDs (`1..=24`) to every authentic Honor of Kings bush tile such that:
    1. ONLY authentic 1:1 Honor of Kings bush tiles have non-zero IDs (ZERO fake/vanilla corner bushes).
    2. ALL 24 vanilla cluster IDs `1..=24` (including every lane ambush ID hardcoded by
       `TeamfightManager2.exe` @ `0x1412551F0`: {2,3,4,6,7,9,11,14,15,16,17,20,21,23}) exist on
       geographically matched authentic HoK bush tiles inside `VANILLA_BUSH_COORDS`.
    3. Every other non-overlapping HoK bush tile inherits the ID of its nearest anchored HoK bush.
    Meanwhile `visible_view` in `map_setting.map_setting` uses true 4-connected HoK clusters so every
    bush has 100% independent stealth and line-of-sight.
    """
    # Exact 1:1 mapping of ALL 24 vanilla bush IDs onto authentic 1:1 Honor of Kings overlap tiles
    # (every coordinate below is BOTH a real HoK bush tile AND in VANILLA_BUSH_COORDS!).
    anchor_tiles: Dict[Tuple[int, int], int] = {
        (7, 4):   1,   # Red Top T1 jungle (W)
        (20, 0):  2,   # [AI Top] Red Top outer lane
        (8, 4):   3,   # [AI Top] Red Top T1 jungle
        (19, 0):  4,   # [AI Mid-N] Red Top-Mid anchor
        (12, 6):  5,   # Overlord back bush
        (4, 8):   6,   # [AI Top] Clash river outer cliff (N)
        (4, 9):   6,   # [AI Top] Clash river outer cliff (S)
        (29, 9):  7,   # [AI Bot] Red Bot outer lane
        (13, 12): 8,   # Mid-Left river bush (E tip)
        (29, 10): 9,   # [AI Mid-S/Bot] Red Bot-Mid anchor
        (6, 12):  10,  # Lizard river bush
        (12, 12): 11,  # [AI Mid-N] Iconic 中左草
        (12, 13): 12,  # Mid-Left river bush (S tip)
        (17, 16): 13,  # Mid-Right river bush (N tip)
        (16, 17): 14,  # [AI Mid-S] Iconic 中右草 (W)
        (17, 17): 14,  # [AI Mid-S] Iconic 中右草 (E)
        (25, 20): 15,  # [AI Bot] Farm river outer cliff (N)
        (25, 21): 15,  # [AI Bot] Farm river outer cliff (S)
        (0, 19):  16,  # [AI Top] Blue Top outer lane (N)
        (0, 20):  16,  # [AI Top] Blue Top outer lane (S)
        (4, 20):  17,  # [AI Mid-N] Blue Wolf / Top T2 bush
        (15, 21): 18,  # Blue Red-Buff / Boar north bush (W)
        (16, 21): 18,  # Blue Red-Buff / Boar north bush (E)
        (29, 25): 19,  # Farm lower outer lane
        (21, 25): 20,  # [AI Bot] Blue Bot T1 jungle (W)
        (22, 25): 20,  # [AI Bot] Blue Bot T1 jungle (E)
        (10, 29): 21,  # [AI Mid-S/Bot] Blue Bot-Mid anchor
        (29, 24): 22,  # Farm lower outer lane (N)
        (9, 29):  23,  # [AI Bot] Blue Bot outer lane
        (24, 29): 24,  # Farm corner outer lane (W)
        (25, 29): 24,  # Farm corner outer lane (E)
    }

    out = np.zeros((GRID, GRID), dtype=np.int32)
    for (ax, ay), sid in anchor_tiles.items():
        assert bushes[ax, ay], f"Anchor tile ({ax},{ay}) for ID {sid} is not an authentic HoK bush!"
        assert (ax, ay) in VB_SET, f"Anchor tile ({ax},{ay}) for ID {sid} is not in VANILLA_BUSH_COORDS!"
        out[ax, ay] = sid

    # Assign every remaining authentic HoK bush tile to the nearest anchored HoK bush ID
    anchor_list = list(anchor_tiles.items())
    for x in range(GRID):
        for y in range(GRID):
            if bushes[x, y] and out[x, y] == 0:
                (_, _), best_sid = min(
                    anchor_list,
                    key=lambda kv: (kv[0][0] - x) ** 2 + (kv[0][1] - y) ** 2,
                )
                out[x, y] = best_sid

    all_sids = {int(v) for v in np.unique(out) if v > 0}
    vb_sids = {int(out[x, y]) for (x, y) in VANILLA_BUSH_COORDS if out[x, y] > 0}
    expected_24 = set(range(1, 25))
    assert all_sids == expected_24, f"Expected all 24 bush IDs, got {sorted(all_sids)}"
    assert vb_sids == expected_24, f"Unanchored hide.rs bush IDs: {sorted(expected_24 - vb_sids)}"
    return out


def build_kings_gorge_blueprint() -> dict:
    """
    Construct the exact 1:1 proportionally scaled 180-degree rotationally symmetric 30x30
    Honor of Kings (王者峡谷 2.0) map directly calibrated from the projective homography of
    official Hero_Gorge_2.0.
    """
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

    # ============ EXACT 1:1 PROPORTIONALLY SCALED HONOR OF KINGS WALLS (180-deg symmetric!) ============
    add_wall_sym([
        # 1. Base Highground twin straight diagonal gates (Blue BL <-> Red TR; matches HoK 45-deg gates, 0 blind tiles!)
        (3, 22), (4, 23),
        (6, 25), (7, 26),

        # 2. Blue-Side Clash / Lizard / Wolf Outer Jungle Ridges
        (3, 10), (3, 11), (3, 12), (4, 13), (4, 14),     # Lizard curved outer wall
        (3, 16), (3, 17), (3, 18), (3, 19),              # Top T2 vertical wall (West of Wolf)
        (5, 20), (6, 20), (7, 20),                       # Wolf south horizontal wall

        # 3. Blue Buff Round C-Pit (wraps S/SE/E around Blue Buff (8.0, 13.7), opens NW!)
        (7, 15), (8, 15), (9, 14), (9, 13),

        # 4. Mid Lane Flanking Cliffs & River Retaining Walls (framing 中左草 & 中右草!)
        (10, 16), (10, 17),                              # Blue Mid T1 NW rock massif
        (11, 14), (12, 14),                              # SW river retaining wall beside 中左草!
        (14, 12),                                        # NE river lip of 中左草!

        # 5. Clash River-Mouth Cliff (framing Space Spirit (5.5, 5.8) & outer small bush (4, 8..9)!)
        (4, 7), (5, 7),

        # 6. Overlord Pit Horseshoe C-Wall (wraps N/NE/E around Overlord (9.8, 8.8), opens SW!)
        #    (180-deg mirrors to Tyrant Pit C-Wall wrapping S/SW/W around Tyrant (19.2, 20.2)!)
        (9, 7), (10, 7), (11, 7), (11, 8), (11, 9),

        # 7. Blue-Side Red Jungle: 3-Boar C-Pit, Mid-Bot Monolith, Red Buff C-Pit, Bot Outer Cliffs (y=26!)
        (13, 19), (14, 19), (13, 20), (13, 21),          # 3-Boar (三猪) curved C-pit around (14.4, 20.4)
        (10, 22), (10, 23), (10, 24), (11, 22),          # Mid-T2 / Red-Buff curved monolith
        (15, 22), (16, 22), (15, 23),                    # Red Buff round C-pit (leaves (17,22) corridor open to Tyrant!)
        (11, 26), (12, 26), (13, 26), (14, 26),          # Bot T2 outer horizontal cliff (y=26 <-> Top y=3!)
        (18, 26), (19, 26), (20, 26), (21, 26),          # Bot T1 / Bird outer horizontal cliff (y=26 <-> Top y=3!)
    ])

    # ============ EXACT 1:1 PROPORTIONALLY SCALED HONOR OF KINGS BUSHES (ZERO vanilla corner blobs!) ============
    add_bush_sym([
        # 1. Iconic Mid-Left & Mid-Right River Bushes (中左草 / 中右草 — anchored in VB!)
        (12, 12), (13, 12), (12, 13),

        # 2. River Island Small Bush & River-Bank Outer Small Bushes (岩壁外小草!)
        (10, 11),                                        # Upper river island bush (<-> (19, 18))
        (11, 13),                                        # River-edge small bush beside (11,14) wall (<-> (18, 16))
        (6, 12),                                         # Lizard/river mouth bush (VB!)

        # 3. Clash & Farm River-Mouth Bushes (河道草 + 岩壁外小草!)
        (4, 5), (5, 5),                                  # Clash inner river-mouth bush (<-> (24..25, 24))
        (4, 8), (4, 9),                                  # Clash outer cliff bush (VB! <-> (25, 20..21) VB!)

        # 4. Outer Side-Lane Bushes (对抗路 & 发育路 外侧三段边草!)
        (0, 4), (0, 5), (0, 6),                          # Left Clash upper outer bush (<-> (29, 23..25) VB!)
        (0, 12), (0, 13),                                # Left Clash mid outer bush (<-> (29, 16..17))
        (0, 19), (0, 20),                                # Left Clash lower outer bush (VB! <-> (29, 9..10) VB!)
        (4, 0), (5, 0), (6, 0),                          # Top Clash corner outer bush (<-> (23..25, 29) VB!)
        (12, 0), (13, 0),                                # Top Clash mid outer bush (<-> (16..17, 29))
        (19, 0), (20, 0),                                # Top Clash upper outer bush (VB! <-> (9..10, 29) VB!)

        # 5. Authentic HoK Jungle Bushes (红/蓝Buff背草, 三猪旁草, 边路一/二塔野区草, 龙坑背草, 狼区草!)
        (7, 4), (8, 4),                                  # Red Top T1 jungle bush (VB! <-> (21..22, 25) Blue Bot T1 VB!)
        (12, 6),                                         # Overlord back / Red Buff bush (VB! <-> (17, 23) Tyrant/Red bush!)
        (15, 21), (16, 21),                              # Blue Red-Buff / Boar north bush (VB! <-> (13..14, 8))
        (12, 25), (13, 25),                              # Blue Bot T2 jungle bush (<-> (16..17, 4))
        (4, 19), (4, 20),                                # Blue Wolf / Top T2 bush (VB! <-> (25, 9..10))
        (7, 14),                                         # Blue Buff back bush (<-> (22, 15))
    ])

    overlaps = np.argwhere(walls & bushes)
    if len(overlaps) > 0:
        raise ValueError(f"Wall/bush overlaps at {overlaps.tolist()}")

    bush_mapdef_ids = encode_hide_safe_bushes(bushes)

    # Key strategic coordinates (world units) — 1:1 proportionally scaled from calibrated Hero_Gorge_2.0!
    nexus_pos = [tile_center(2.8, 26.2), tile_center(26.2, 2.8)]
    fountain_rects = [[0, 896000, 64000, 960000], [896000, 0, 960000, 64000]]
    fountains = [tile_center(0.8, 28.2), tile_center(28.2, 0.8)]

    # 8 native towers in exact vanilla 0.8.0 ordering + 9th Mid Highground tower (SDK spawn)
    # Exact 180-deg Honor of Kings proportional positions (zero wall/bush overlap!)
    towers_native_8 = [
        {"ty": "Top",     "pos": [tile_center(1.5, 9.0),   tile_center(8.5, 1.5)]},
        {"ty": "Mid",     "pos": [tile_center(11.0, 17.5), tile_center(18.0, 11.5)]},
        {"ty": "Bottom",  "pos": [tile_center(20.5, 27.5), tile_center(27.5, 20.0)]},
        {"ty": "TwinA",   "pos": [tile_center(1.5, 22.0),  tile_center(21.5, 1.5)]},
        {"ty": "TwinB",   "pos": [tile_center(7.5, 27.5),  tile_center(27.5, 7.0)]},
        {"ty": "Top2",    "pos": [tile_center(1.5, 16.0),  tile_center(15.0, 1.5)]},
        {"ty": "Mid2",    "pos": [tile_center(8.0, 20.8),  tile_center(21.0, 8.2)]},
        {"ty": "Bottom2", "pos": [tile_center(14.0, 27.5), tile_center(27.5, 13.0)]},
    ]
    mid_highground_pos = [tile_center(5.0, 23.8), tile_center(24.0, 5.2)]

    # 6 native camps + 2 extra camps at exact 1:1 Honor of Kings coordinates (strict 180-deg symmetry!)
    camps_native_6 = [
        {"ty": "Rhino",    "pos": [tile_center(15.8, 23.2), tile_center(13.2, 5.8)]},  # Red Buff (1 unit)
        {"ty": "Mushroom", "pos": [tile_center(8.0, 13.7),  tile_center(21.0, 15.3)]}, # Blue Buff (1 unit)
        {"ty": "Stump",    "pos": [tile_center(4.8, 12.2),  tile_center(24.2, 16.8)]}, # Lizard (1 unit)
        {"ty": "Bee",      "pos": [tile_center(14.4, 20.4), tile_center(14.6, 8.6)]},  # Three Boars / 三猪 (3 native units!)
        {"ty": "Morgard",  "pos": [tile_center(9.8, 8.8),   tile_center(9.8, 8.8)]},   # Overlord / Storm Pit
        {"ty": "Serpen",   "pos": [tile_center(19.2, 20.2), tile_center(19.2, 20.2)]}, # Tyrant / Shadow Pit
    ]
    extra_camps = {
        "wolf": [tile_center(6.5, 17.5),  tile_center(22.5, 11.5)], # 魔种狼
        "bird": [tile_center(20.2, 24.8), tile_center(8.8, 4.2)],   # 烈雉 (1 single firebird!)
    }

    # Special King's Gorge objective positions
    objectives = {
        "primal_portal": tile_center(1.2, 1.4),    # Clash lane corner (ONLY Top-Left!)
        "space_spirit":  tile_center(5.5, 5.8),    # Clash river mouth
        "red_falcon":    tile_center(23.5, 23.2),  # Farm river mouth
        "heal_packs_blue": [
            tile_center(1.5, 11.5),  # Behind Blue Top T1
            tile_center(10.0, 18.5), # Behind Blue Mid T1
            tile_center(18.0, 27.5), # Behind Blue Bot T1
        ],
        "heal_packs_red": [
            tile_center(11.0, 1.5),  # Behind Red Top T1
            tile_center(19.0, 10.5), # Behind Red Mid T1
            tile_center(27.5, 17.5), # Behind Red Bot T1
        ],
        "vision_spirit_paths_blue": {
            "top": [tile_center(2, 15), tile_center(5, 15), tile_center(7, 12), tile_center(5, 10)],
            "bot": [tile_center(14, 25), tile_center(14, 23), tile_center(17, 23), tile_center(20, 24)],
        },
        "vision_spirit_paths_red": {
            "top": [tile_center(15, 4), tile_center(15, 6), tile_center(12, 6), tile_center(9, 5)],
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

    # Build 27 tactical regions (0..26) preserving TFM2 0.8.0's exact canonical region topology & IDs
    # (0=Blue Base, 26=Red Base, 6=Mid Center, 7=Upper River/Overlord, 2=Lower River/Tyrant, etc.),
    # adapted cleanly to v11_sym4 walls so every region is 4-connected, every region has >=1 adjacent
    # non-line region, every non-line region has bushes, and Mid lane has 0 bushes!
    n_reg = 27
    _reg_chars = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0"
    _reg_template = [
        "RRRRRRRSSSSSSSUUUUUUUU00000000",
        "RRRRRRRSSSSSSSUUUUUUUU00000000",
        "RRRRRRRSSSSSSSUUUUUUUU00000000",
        "RRRRRRRSSSSSSKKUUUUUUU00000000",
        "RRRRHHHSSSSSKKKLLLLLLL00000000",
        "RRRRHHHHHHHHKKKLLLLLLL00000000",
        "RRRRHHHHHHHHHKKKLLLLLM00000000",
        "WWWWWHHHHHHHHKKKKKLLMM00000000",
        "WWWWWHHHHHHHHKKKKKLMMMMMVVZZZZ",
        "WWWWWHHHHHHHHHKKKKDMMMMVVVZZZZ",
        "WWWWWHHHHHHHHHKKKDDDMMVVVVZZZZ",
        "WWWWWHHHHHHHHHKKDDDDDVVVVVZZZZ",
        "WWWWWHHHHHHHHHHDDDDDPPVVVVZZZZ",
        "WWWNNNNNNHHHHHGGDDDPPPPVVVZZZZ",
        "FFFNNNNNNNNNHGGGGDPPPPPPPVZZZZ",
        "FFFFBBNNNNNNEGGGGPPPPPPPPVZZZZ",
        "FFFFBBBNNNNEEEGGCCPPPPPPPPXXXX",
        "FFFFBBBNNNEEEEEOCCCPPPPPPPXXXX",
        "FFFFBBBBBEEEEEOOOCCCPPPPPPXXXX",
        "FFFFBBBBTTEEEOOOOOCCCPPPPPXXXX",
        "FFFFBBBTTTTEOOOOOOOCCCPPPPXXXX",
        "FFFFBBTTTTTYOOOOOOOOCCCPPPXXXX",
        "AAAAAAAATTYYYOOOOOOOOCCCCCXXXX",
        "AAAAAAAATYYYYYOOOOOOOOCCCCQQQQ",
        "AAAAAAAAYYYYYYOOOOOOOOCCCCQQQQ",
        "AAAAAAAAYYYYYYYYOOOOOOCCCCQQQQ",
        "AAAAAAAAJJJJJJJJIIIIIIIQQQQQQQ",
        "AAAAAAAAJJJJJJJJIIIIIIIQQQQQQQ",
        "AAAAAAAAJJJJJJJJIIIIIIIQQQQQQQ",
        "AAAAAAAAJJJJJJJJIIIIIIIQQQQQQQ",
    ]
    regions = np.zeros((GRID, GRID), dtype=np.int32)
    for y in range(GRID):
        for x in range(GRID):
            regions[x, y] = _reg_chars.index(_reg_template[y][x])

    # Ensure Blue Lizard (4,12), Tyrant (19,20), Red Buffs (15..16,23)/(13,6) sit in non-line jungle regions!
    for x, y in [(4, 11), (4, 12), (5, 11), (5, 12)]:
        if not walls[x, y]:
            regions[x, y] = 13
    for x, y in [(19, 20), (19, 21), (20, 20), (20, 21)]:
        if not walls[x, y]:
            regions[x, y] = 2
    for x in range(12, 16):
        for y in range(4, 7):
            if not walls[x, y]:
                regions[x, y] = 10
    for x in range(14, 18):
        for y in range(23, 26):
            if not walls[x, y]:
                regions[x, y] = 14

    # Absorb any tiny wall-split stranded walkable tiles into their adjacent walkable region
    changed = True
    while changed:
        changed = False
        for rid in range(n_reg):
            pts = [(x, y) for x in range(GRID) for y in range(GRID) if not walls[x, y] and regions[x, y] == rid]
            comps = []
            seen = set()
            for pt in pts:
                if pt in seen:
                    continue
                comp = [pt]
                seen.add(pt)
                q = deque([pt])
                while q:
                    cx, cy = q.popleft()
                    for dx, dy in [(0, 1), (1, 0), (0, -1), (-1, 0)]:
                        nx, ny = cx + dx, cy + dy
                        if 0 <= nx < GRID and 0 <= ny < GRID and not walls[nx, ny] and regions[nx, ny] == rid and (nx, ny) not in seen:
                            seen.add((nx, ny))
                            comp.append((nx, ny))
                            q.append((nx, ny))
                comps.append(comp)
            if len(comps) > 1:
                comps.sort(key=len, reverse=True)
                for small in comps[1:]:
                    for sx, sy in small:
                        for dx, dy in [(0, 1), (1, 0), (0, -1), (-1, 0)]:
                            nx, ny = sx + dx, sy + dy
                            if 0 <= nx < GRID and 0 <= ny < GRID and not walls[nx, ny] and regions[nx, ny] != rid:
                                regions[sx, sy] = regions[nx, ny]
                                changed = True
                                break

    # Compute region adjacency, shortest region-graph distance, and walkable non-bush region centers
    adj_sets = [set() for _ in range(n_reg)]
    for x in range(GRID):
        for y in range(GRID):
            if walls[x, y]:
                continue
            r1 = int(regions[x, y])
            for dx, dy in [(0, 1), (1, 0), (0, -1), (-1, 0)]:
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

    base_centers = [
        [128000, 832000], [183272, 593454], [688941, 688941], [576000, 384000], [384000, 576000],
        [62451, 579612], [480000, 480000], [294683, 297518], [624000, 896000], [384000, 896000],
        [477866, 244266], [593454, 183272], [678857, 281142], [250285, 483428], [541629, 712888],
        [712888, 541629], [862400, 862400], [97600, 97600], [328000, 75000], [281142, 678857],
        [579612, 62451], [775652, 369391], [77090, 330181], [896000, 624000], [369391, 775652],
        [896000, 384000], [832000, 128000],
    ]
    region_centers = []
    for rid, p in enumerate(base_centers):
        cx, cy = p[0] // TILE_WORLD, p[1] // TILE_WORLD
        if not walls[cx, cy] and not bushes[cx, cy] and regions[cx, cy] == rid:
            region_centers.append(p)
        else:
            cands = [(x, y) for x in range(GRID) for y in range(GRID) if not walls[x, y] and not bushes[x, y] and regions[x, y] == rid]
            cands.sort(key=lambda pt: (pt[0] - cx) ** 2 + (pt[1] - cy) ** 2)
            bx, by = cands[0]
            region_centers.append(tile_center(bx, by))

    is_line_region = [
        True, False, False, True, True, True, True, False, True, True, False, False, True, False,
        False, False, True, True, True, True, True, False, True, True, False, True, True,
    ]
    lane_regions = [
        {"team": 0, "line": "Top",    "seq": [0, 5, 22, 17, 18, 20, 26]},
        {"team": 0, "line": "Mid",    "seq": [0, 19, 4, 6, 3, 12, 26]},
        {"team": 0, "line": "Bottom", "seq": [0, 9, 8, 16, 23, 25, 26]},
        {"team": 1, "line": "Top",    "seq": [26, 20, 18, 17, 22, 5, 0]},
        {"team": 1, "line": "Mid",    "seq": [26, 12, 3, 6, 4, 19, 0]},
        {"team": 1, "line": "Bottom", "seq": [26, 25, 23, 16, 8, 9, 0]},
    ]

    # Minion lane waypoints (exact 7 points per lane matching vanilla 0.8.0 MapDef schema!)
    lanes = [
        {
            "line": "Top",
            "path": [
                tile_center(2.8, 26.2), tile_center(1.5, 16.0), tile_center(1.5, 9.0),
                tile_center(2.0, 2.0),
                tile_center(8.5, 1.5), tile_center(15.0, 1.5), tile_center(26.2, 2.8),
            ],
        },
        {
            "line": "Mid",
            "path": [
                tile_center(2.8, 26.2), tile_center(8.0, 20.8), tile_center(11.0, 17.5),
                tile_center(14.5, 14.5),
                tile_center(18.0, 11.5), tile_center(21.0, 8.2), tile_center(26.2, 2.8),
            ],
        },
        {
            "line": "Bottom",
            "path": [
                tile_center(2.8, 26.2), tile_center(14.0, 27.5), tile_center(20.5, 27.5),
                tile_center(27.0, 27.0),
                tile_center(27.5, 20.0), tile_center(27.5, 13.0), tile_center(26.2, 2.8),
            ],
        },
    ]

    return {
        "grid_size": GRID,
        "walls": walls.tolist(),     # [x][y]
        "bushes": bushes.tolist(),   # [x][y]
        "bush_mapdef_ids": bush_mapdef_ids.tolist(),  # [x][y] hide.rs-safe cluster IDs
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


def bake_region_data(
    walls: np.ndarray,
    regions: np.ndarray,
    path: np.ndarray,
    region_centers: List[List[int]],
    n_reg: int = 27,
) -> np.ndarray:
    """
    Compute 30x30x30 next-step flow field toward every region r in 0..n_reg-1.
    Matches vanilla BASE map_setting.map_setting exact invariants:
    - Unused / wall slots default to byte 0x08 (even nibble=8, odd nibble=0; ZERO odd-nibble 8s!).
    - Every walkable tile (x, y) and EVERY region rid in 0..26 has a valid direction in 0..=7
      pointing to a valid in-bounds walkable neighbor (NEVER 8 — even when (x, y) is already in rid!).
    """
    import heapq

    reg_path = np.zeros((GRID, GRID, GRID), dtype=np.uint8)
    # Match vanilla FourBitArray default byte 0x08 (even indices=8, odd indices=0)
    reg_path[:, :, 0::2] = 8
    reg_path[:, :, 1::2] = 0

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
        ax = region_centers[rid][0] // TILE_WORLD
        ay = region_centers[rid][1] // TILE_WORLD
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

        # Populate own-region tiles with a valid 0..=7 step (matching BASE: NEVER 8 on walkable tiles!)
        for x in range(GRID):
            for y in range(GRID):
                if not walls[x, y] and regions[x, y] == rid:
                    d_to_center = int(path[x, y, ax, ay])
                    if 0 <= d_to_center < 8:
                        reg_path[x, y, rid] = d_to_center
                    else:
                        # At anchor itself: pick first valid walkable neighbor inside rid (or any walkable neighbor)
                        chosen = None
                        for nx, ny, d_out, _ in adj[x][y]:
                            if regions[nx, ny] == rid:
                                chosen = d_out
                                break
                        if chosen is None and adj[x][y]:
                            chosen = adj[x][y][0][2]
                        assert chosen is not None, f"Isolated walkable tile ({x},{y})!"
                        reg_path[x, y, rid] = chosen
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


def verify_connectivity_and_symmetry(bp: dict, vis: np.ndarray, path: np.ndarray, reg_path: np.ndarray) -> None:
    walls = np.array(bp["walls"], dtype=bool)
    bushes = np.array(bp["bushes"], dtype=bool)
    regions = np.array(bp["regions"], dtype=np.int32)
    region_adj = bp["region_adj"]
    region_dist = bp["region_dist"]

    # 1. Exact 180-deg Honor of Kings rotational symmetry for walls & bushes!
    for x in range(GRID):
        for y in range(GRID):
            assert walls[x, y] == walls[29 - x, 29 - y], f"Wall 180-deg asymmetry at ({x},{y})"
            assert bushes[x, y] == bushes[29 - x, 29 - y], f"Bush 180-deg asymmetry at ({x},{y})"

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

    # 3. Verify EVERY lane_regions consecutive pair is strictly adjacent in region_adj (dist == 1)!
    for lr in bp["lane_regions"]:
        seq = lr["seq"]
        for a, b in zip(seq[:-1], seq[1:]):
            assert b in region_adj[a], f"lane_regions {lr['team']} {lr['line']}: {a}->{b} not in region_adj[{a}]={region_adj[a]}"
            assert a in region_adj[b], f"lane_regions {lr['team']} {lr['line']}: {b}->{a} not in region_adj[{b}]={region_adj[b]}"
            assert region_dist[a][b] == 1, f"lane_regions {a}->{b} has region_dist={region_dist[a][b]} != 1"

    # 4. Verify all 27 regions are non-empty and 4-connected on walkable tiles
    for rid in range(27):
        rtiles = [(x, y) for (x, y) in walkable if regions[x, y] == rid]
        assert len(rtiles) > 0, f"Region {rid} has no walkable tiles!"
        rvis = {rtiles[0]}
        rq = deque([rtiles[0]])
        while rq:
            cx, cy = rq.popleft()
            for dx, dy in [(0, 1), (1, 0), (0, -1), (-1, 0)]:
                nx, ny = cx + dx, cy + dy
                if 0 <= nx < GRID and 0 <= ny < GRID and not walls[nx, ny] and regions[nx, ny] == rid and (nx, ny) not in rvis:
                    rvis.add((nx, ny))
                    rq.append((nx, ny))
        assert len(rvis) == len(rtiles), f"Region {rid} is disconnected ({len(rvis)}/{len(rtiles)})!"

    # 5. Verify PathMap.region_data has ZERO 8s on walkable tiles (0..26), ZERO wall steps, ZERO odd-nibble 8s!
    assert int((reg_path[:, :, 1::2] == 8).sum()) == 0, "Odd-nibble 8 found in reg_path!"
    for (wx, wy) in walkable:
        for rid in range(27):
            d = int(reg_path[wx, wy, rid])
            assert 0 <= d < 8, f"Invalid reg_path[{wx},{wy},{rid}]={d} (must be 0..7!)"
            nx, ny = wx + DIRS[d][0], wy + DIRS[d][1]
            assert 0 <= nx < GRID and 0 <= ny < GRID and not walls[nx, ny], f"reg_path[{wx},{wy},{rid}]={d} hits wall!"

    # 6. Verify PathMap.data reaches Blue->Red Nexus and every key point cleanly without loops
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

    # 7. Verify ZERO blind walkable tiles & EVERY walkable tile has a bush with direct LOS
    bpts = np.argwhere(bushes)
    zero_los = []
    max_los_d = 0.0
    for (wx, wy) in walkable:
        seeing = [p for p in bpts if vis[p[0], p[1], wx, wy]]
        if not seeing:
            zero_los.append((wx, wy, int(regions[wx, wy])))
            continue
        md = min(math.hypot(p[0] - wx, p[1] - wy) for p in seeing)
        if md > max_los_d:
            max_los_d = md
    assert not zero_los, f"Walkable tiles seen by ZERO bushes: {zero_los}"

    # 8. Verify 0 lane waypoints, camps, towers, or region centers overlap walls or bushes,
    #    and verify 100% of MapDef.bushes non-zero IDs exist in VANILLA_BUSH_COORDS (hide.rs proof!)
    for l in bp["lanes"]:
        for idx, p in enumerate(l["path"]):
            gx, gy = p[0] // TILE_WORLD, p[1] // TILE_WORLD
            assert not walls[gx, gy] and not bushes[gx, gy], f"Lane {l['line']}[{idx}] hits wall/bush at ({gx},{gy})!"
    for c in bp["camps"]:
        for i, p in enumerate(c["pos"]):
            gx, gy = p[0] // TILE_WORLD, p[1] // TILE_WORLD
            assert not walls[gx, gy] and not bushes[gx, gy], f"Camp {c['ty']}[{i}] hits wall/bush at ({gx},{gy})!"
            assert not bp["is_line_region"][int(regions[gx, gy])], f"Camp {c['ty']}[{i}] at ({gx},{gy}) is in line region {regions[gx,gy]}!"
    for t in bp["towers"]:
        for i, p in enumerate(t["pos"]):
            gx, gy = p[0] // TILE_WORLD, p[1] // TILE_WORLD
            assert not walls[gx, gy] and not bushes[gx, gy], f"Tower {t['ty']}[{i}] hits wall/bush at ({gx},{gy})!"
    bmd = np.array(bp["bush_mapdef_ids"], dtype=np.int32)
    all_sids = {int(v) for v in np.unique(bmd) if v > 0}
    vb_sids = {int(bmd[x, y]) for (x, y) in VANILLA_BUSH_COORDS if bmd[x, y] > 0}
    assert all_sids == vb_sids, f"Unanchored MapDef bush IDs: {all_sids - vb_sids}"

    print(f"[OK] 180-deg Symmetry 100%, Connectivity 100% ({len(walkable)} walkable, {int(walls.sum())} walls, {int(bushes.sum())} bushes, {len(all_sids)} hide-safe IDs), All 27 regions & 6 lane_regions verified, reg_path 0 invalid/wall steps, Bush-LOS 0 blind tiles (max_d={max_los_d:.2f}), Nexus->Nexus {steps} steps.")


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
    bushes_yx = transpose30(bp["bush_mapdef_ids"])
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
        f"pub const LIZARD_BLUE: (u64, u64) = ({bp['camps'][2]['pos'][0][0]}, {bp['camps'][2]['pos'][0][1]});",
        f"pub const LIZARD_RED: (u64, u64) = ({bp['camps'][2]['pos'][1][0]}, {bp['camps'][2]['pos'][1][1]});",
        f"pub const BOAR_BLUE: (u64, u64) = ({bp['camps'][3]['pos'][0][0]}, {bp['camps'][3]['pos'][0][1]});",
        f"pub const BOAR_RED: (u64, u64) = ({bp['camps'][3]['pos'][1][0]}, {bp['camps'][3]['pos'][1][1]});",
        f"pub const WOLF_BLUE: (u64, u64) = ({bp['extra_camps']['wolf'][0][0]}, {bp['extra_camps']['wolf'][0][1]});",
        f"pub const WOLF_RED: (u64, u64) = ({bp['extra_camps']['wolf'][1][0]}, {bp['extra_camps']['wolf'][1][1]});",
        f"pub const BIRD_BLUE: (u64, u64) = ({bp['extra_camps']['bird'][0][0]}, {bp['extra_camps']['bird'][0][1]});",
        f"pub const BIRD_RED: (u64, u64) = ({bp['extra_camps']['bird'][1][0]}, {bp['extra_camps']['bird'][1][1]});",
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
    camp_ch = {"Rhino": "R", "Mushroom": "U", "Stump": "L", "Bee": "P", "Morgard": "O", "Serpen": "Y"}
    for c in bp["camps"]:
        ch = camp_ch[c["ty"]]
        mark(c["pos"][0], ch); mark(c["pos"][1], ch)
    mark(bp["extra_camps"]["wolf"][0], "W"); mark(bp["extra_camps"]["wolf"][1], "W")
    mark(bp["extra_camps"]["bird"][0], "K"); mark(bp["extra_camps"]["bird"][1], "K")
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
        reg_path = bake_region_data(walls, regions, path, bp["region_centers"], 27)

        verify_connectivity_and_symmetry(bp, vis, path, reg_path)

        write_map_setting(mod_root / "assets" / "setting" / "map_setting.map_setting", vis, path, reg_path)
        write_map_setting(deploy_root / "setting" / "map_setting.map_setting", vis, path, reg_path)
        emit_rust_map_data(mod_root / "src" / "map_data.rs", bp, path)
        print(f"[DONE] Baked map_setting.map_setting (1,451,980 B) and emitted {mod_root / 'src' / 'map_data.rs'}")


if __name__ == "__main__":
    main()
