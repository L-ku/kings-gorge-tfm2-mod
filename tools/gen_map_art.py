#!/usr/bin/env python3
"""
King's Gorge (王者峡谷) Native 1x Pixel-Art Map & Minimap Generator.

Renders crisp pixel art at native TFM2 resolution (1280x1280 map layers, 320x320 minimap,
90x13 minimap_icons) using a true 640x640 pixel-art grid upscaled 2x nearest-neighbor for
authentic chunky pixel craft matching TFM2's native champions and Hero_Gorge_2.0 aesthetics.

Total uncompressed GPU footprint for all 5v5 map layers + minimap: ~40 MiB (vs ~1024 MiB old mod).
"""

from __future__ import annotations

import json
import math
import shutil
from pathlib import Path
from typing import List, Tuple

import numpy as np
from PIL import Image, ImageDraw

GRID = 30
TILE_WORLD = 32_000
# Native map canvas is 1280x1280; playable area is [160..1120) = 960x960 (32 px/tile).
# We author at 640x640 (playable [80..560) = 480x480, 16 px/tile) and scale 2x nearest
# for genuine crisp pixel art!
W = 640
PAD = 80
T = 16  # pixels per tile on 640x640 grid

BAYER4 = np.array([
    [ 0,  8,  2, 10],
    [12,  4, 14,  6],
    [ 3, 11,  1,  9],
    [15,  7, 13,  5],
], dtype=np.float32) / 16.0 - 0.5


def value_noise(w: int, h: int, cell: int, seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    gw = w // cell + 3
    gh = h // cell + 3
    grid = rng.random((gh, gw), dtype=np.float32)
    yy, xx = np.mgrid[0:h, 0:w]
    fx = (xx / cell)
    fy = (yy / cell)
    ix = fx.astype(np.int32)
    iy = fy.astype(np.int32)
    tx = fx - ix
    ty = fy - iy
    # Smoothstep
    tx = tx * tx * (3 - 2 * tx)
    ty = ty * ty * (3 - 2 * ty)
    v00 = grid[iy, ix]
    v10 = grid[iy, ix + 1]
    v01 = grid[iy + 1, ix]
    v11 = grid[iy + 1, ix + 1]
    return (v00 * (1 - tx) + v10 * tx) * (1 - ty) + (v01 * (1 - tx) + v11 * tx) * ty


def fbm(w: int, h: int, seed: int) -> np.ndarray:
    return (
        0.55 * value_noise(w, h, 32, seed)
        + 0.30 * value_noise(w, h, 14, seed + 17)
        + 0.15 * value_noise(w, h, 5, seed + 53)
    )


def dist_to_segment(px: np.ndarray, py: np.ndarray, x0: float, y0: float, x1: float, y1: float) -> np.ndarray:
    dx, dy = x1 - x0, y1 - y0
    l2 = dx * dx + dy * dy + 1e-9
    t = np.clip(((px - x0) * dx + (py - y0) * dy) / l2, 0.0, 1.0)
    cx = x0 + t * dx
    cy = y0 + t * dy
    return np.hypot(px - cx, py - cy)


def w2p(wx: float, wy: float) -> Tuple[float, float]:
    """Convert world coord (0..960_000) to 640x640 pixel coord."""
    return (PAD + wx / 2000.0, PAD + wy / 2000.0)


def t2p(tx: float, ty: float) -> Tuple[float, float]:
    return (PAD + (tx + 0.5) * T, PAD + (ty + 0.5) * T)


def quantize_palette(rgb: np.ndarray, palette: List[Tuple[int, int, int]], dither_amp: float = 10.0) -> np.ndarray:
    """Ordered Bayer-dithered nearest palette color mapping for crisp pixel art."""
    h, w, _ = rgb.shape
    bayer = np.tile(BAYER4, (h // 4 + 1, w // 4 + 1))[:h, :w, None]
    d = rgb.astype(np.float32) + bayer * dither_amp
    pal = np.array(palette, dtype=np.float32)  # (K, 3)
    # Compute distance in chunks of rows to keep RAM tiny
    out = np.empty((h, w, 3), dtype=np.uint8)
    for y0 in range(0, h, 64):
        chunk = d[y0 : y0 + 64]  # (ch, w, 3)
        diff = chunk[:, :, None, :] - pal[None, None, :, :]
        dist2 = np.sum(diff * diff, axis=-1)
        idx = np.argmin(dist2, axis=-1)
        out[y0 : y0 + 64] = pal[idx].astype(np.uint8)
    return out


def generate_background(bp: dict) -> Image.Image:
    yy, xx = np.mgrid[0:W, 0:W].astype(np.float32)
    n1 = fbm(W, W, 101)
    n2 = fbm(W, W, 202)
    bayer = np.tile(BAYER4, (W // 4, W // 4))

    # --- 1. Outer Mountain Abyss & Cloud Sea (outside playable [80..560]) ---
    rgb = np.zeros((W, W, 3), dtype=np.float32)
    # Deep twilight canyon sky/mist gradient + cloud wisps
    cloud = fbm(W, W, 303)
    cloud2 = value_noise(W, W, 48, 309)
    cmix = np.clip((cloud * 0.65 + cloud2 * 0.35 - 0.38) * 2.4, 0.0, 1.0)
    abyss_base = np.array([22, 36, 48], dtype=np.float32)
    abyss_mist = np.array([56, 82, 104], dtype=np.float32)
    abyss_cloud = np.array([124, 152, 174], dtype=np.float32)
    rgb = abyss_base * (1 - cmix[:, :, None]) + abyss_mist * cmix[:, :, None]
    high_c = np.clip((cmix - 0.55) * 2.2, 0.0, 1.0)[:, :, None]
    rgb = rgb * (1 - high_c) + abyss_cloud * high_c

    # Playable island mask with slightly organic rocky cliff edge
    edge_jit = (n1 - 0.5) * 10.0
    in_island = (
        (xx >= PAD - 10 + edge_jit) & (xx < W - PAD + 10 + edge_jit)
        & (yy >= PAD - 10 + edge_jit) & (yy < W - PAD + 10 + edge_jit)
    )
    in_cliff = (
        (xx >= PAD - 18 + edge_jit) & (xx < W - PAD + 18 + edge_jit)
        & (yy >= PAD - 18 + edge_jit) & (yy < W - PAD + 18 + edge_jit)
    ) & (~in_island)

    # Dark cliff rim around island
    cliff_col = np.array([46, 56, 58], dtype=np.float32) + (n2[:, :, None] - 0.5) * 24.0
    rgb[in_cliff] = cliff_col[in_cliff]

    # --- 2. Sunlit Emerald-Olive King's Gorge Turf ---
    # Warm sunlit grass palette matching Hero_Gorge_2.0
    grass_pal = [
        (68, 102, 50),   # shaded moss
        (82, 120, 58),   # deep emerald
        (96, 136, 66),   # mid sunlit grass
        (112, 152, 74),  # bright turf
        (128, 166, 82),  # warm highlight
    ]
    # Subtle warm-to-cool tint from Blue (bottom-left) to Red (top-right)
    diag_t = np.clip((xx - yy + W) / (2.0 * W), 0.0, 1.0)
    grass_val = n1 * 0.72 + n2 * 0.28 + bayer * 0.14
    grass_idx = np.clip((grass_val * len(grass_pal)).astype(np.int32), 0, len(grass_pal) - 1)
    grass_lut = np.array(grass_pal, dtype=np.float32)
    grass_rgb = grass_lut[grass_idx]
    # Red-side top-right gets subtle golden-autumn warmth; Blue-side bottom-left gets crisp jade freshness
    grass_rgb[:, :, 0] += (diag_t - 0.5) * 14.0
    grass_rgb[:, :, 2] += (0.5 - diag_t) * 10.0
    rgb[in_island] = grass_rgb[in_island]

    # --- 3. Jungle Footpaths (subtle trodden earth connecting camps) ---
    trails = [
        # Blue jungle trails
        ((8, 13), (5, 11)), ((8, 13), (7, 17)), ((8, 13), (11, 14)),
        ((5, 11), (2, 10)), ((7, 17), (10, 18)), ((7, 17), (4, 18)),
        ((16, 20), (13, 19)), ((16, 20), (19, 24)), ((16, 20), (16, 25)),
        ((13, 19), (12, 18)), ((19, 24), (20, 27)), ((16, 20), (19, 20)),
        # Red jungle trails (180-deg mirror)
        ((21, 16), (24, 18)), ((21, 16), (22, 12)), ((21, 16), (18, 15)),
        ((24, 18), (27, 19)), ((22, 12), (19, 11)), ((22, 12), (25, 11)),
        ((13, 9), (16, 10)), ((13, 9), (10, 5)), ((13, 9), (13, 4)),
        ((16, 10), (17, 11)), ((10, 5), (9, 2)), ((13, 9), (10, 9)),
    ]
    trail_d = np.full((W, W), 999.0, dtype=np.float32)
    for (ax, ay), (bx, by) in trails:
        p0 = t2p(ax, ay)
        p1 = t2p(bx, by)
        trail_d = np.minimum(trail_d, dist_to_segment(xx, yy, p0[0], p0[1], p1[0], p1[1]))
    trail_mask = in_island & ((trail_d + (n2 - 0.5) * 6.0) < 7.5)
    dirt_col = np.array([138, 132, 98], dtype=np.float32) + (n1[:, :, None] - 0.5) * 24.0
    rgb[trail_mask] = rgb[trail_mask] * 0.45 + dirt_col[trail_mask] * 0.55

    # --- 4. Three Warm Sandstone Lanes (Top / Mid / Bot) ---
    lane_d = np.full((W, W), 999.0, dtype=np.float32)
    # Top Lane: Blue Base -> (1.5, 1.5) -> Red Base
    top_pts = [t2p(1.2, 23.0), t2p(1.2, 2.2), t2p(2.2, 1.2), t2p(23.0, 1.2)]
    for p0, p1 in zip(top_pts[:-1], top_pts[1:]):
        lane_d = np.minimum(lane_d, dist_to_segment(xx, yy, p0[0], p0[1], p1[0], p1[1]))
    # Bot Lane: Blue Base -> (27.8, 27.8) -> Red Base
    bot_pts = [t2p(6.0, 27.8), t2p(26.8, 27.8), t2p(27.8, 26.8), t2p(27.8, 6.0)]
    for p0, p1 in zip(bot_pts[:-1], bot_pts[1:]):
        lane_d = np.minimum(lane_d, dist_to_segment(xx, yy, p0[0], p0[1], p1[0], p1[1]))
    # Mid Lane: Blue Base -> Red Base straight diagonal
    m0, m1 = t2p(4.0, 25.0), t2p(25.0, 4.0)
    mid_d = dist_to_segment(xx, yy, m0[0], m0[1], m1[0], m1[1])
    lane_d = np.minimum(lane_d, mid_d)

    # Sandstone pavers with subtle tile joints & gold/stone curb
    curb_mask = in_island & (lane_d >= 11.5) & (lane_d < 15.0)
    road_mask = in_island & (lane_d < 11.5)
    # Stone flagstone grid pattern
    slab = (((xx.astype(np.int32) // 6) + (yy.astype(np.int32) // 6)) & 1).astype(np.float32)
    seam = ((xx.astype(np.int32) % 6 == 0) | (yy.astype(np.int32) % 6 == 0)).astype(np.float32)
    road_col = (
        np.array([176, 165, 134], dtype=np.float32)
        + slab[:, :, None] * 9.0
        - seam[:, :, None] * 16.0
        + (n2[:, :, None] - 0.5) * 18.0
    )
    # Subtle Blue/Red team lane accent tint
    road_col[:, :, 0] += (diag_t - 0.5) * 16.0
    road_col[:, :, 2] += (0.5 - diag_t) * 14.0
    curb_col = np.array([124, 114, 90], dtype=np.float32) + (n1[:, :, None] - 0.5) * 16.0
    rgb[curb_mask] = curb_col[curb_mask]
    rgb[road_mask] = road_col[road_mask]

    # --- 5. Diagonal Jade-Cyan River & Dragon Pit Basins ---
    r_p0 = t2p(4.5, 4.5)
    r_p1 = t2p(9.5, 10.2)
    r_p2 = t2p(14.5, 14.5)
    r_p3 = t2p(19.5, 18.8)
    r_p4 = t2p(24.5, 24.5)
    river_d = np.full((W, W), 999.0, dtype=np.float32)
    for a, b in [(r_p0, r_p1), (r_p1, r_p2), (r_p2, r_p3), (r_p3, r_p4)]:
        river_d = np.minimum(river_d, dist_to_segment(xx, yy, a[0], a[1], b[0], b[1]))
    # Widen into natural round river coves around Overlord (9,9) and Tyrant (20,20)
    ox, oy = t2p(9.0, 9.0)
    yx, yy_pit = t2p(20.0, 20.0)
    d_over = np.hypot(xx - ox, yy - oy)
    d_tyr = np.hypot(xx - yx, yy - yy_pit)
    river_eff = np.minimum(river_d + (n1 - 0.5) * 7.0, np.minimum(d_over - 8.0, d_tyr - 8.0))

    shore_mask = in_island & (river_eff < 23.0) & (river_eff >= 17.5)
    water_mask = in_island & (river_eff < 17.5)
    deep_mask = in_island & (river_eff < 10.5)

    # Sandy/mossy riverbank
    shore_col = np.array([112, 134, 104], dtype=np.float32) + (n2[:, :, None] - 0.5) * 18.0
    rgb[shore_mask] = shore_col[shore_mask]

    # Shallow turquoise & deep jade water with organic pixel ripples & shoreline foam
    n3 = value_noise(W, W, 8, 505)
    ripple = ((np.sin(xx * 0.35 + n2 * 7.0) * np.cos(yy * 0.28 + n1 * 6.0)) > 0.62) & (n3 > 0.45)
    foam = in_island & (river_eff < 17.5) & (river_eff >= 15.2) & (n3 > 0.38)
    shallow_col = np.array([46, 128, 138], dtype=np.float32) + (n2[:, :, None] - 0.5) * 18.0
    deep_col = np.array([26, 88, 106], dtype=np.float32) + (n1[:, :, None] - 0.5) * 14.0
    rgb[water_mask] = shallow_col[water_mask]
    rgb[deep_mask] = deep_col[deep_mask]
    rgb[water_mask & ripple] += np.array([34, 48, 46], dtype=np.float32)
    rgb[foam] = np.array([124, 192, 188], dtype=np.float32)

    # Mid-lane shallow stone ford across the river (iconic Hero's Gorge river crossing!)
    ford_mask = water_mask & (mid_d < 13.5)
    ford_col = np.array([128, 158, 148], dtype=np.float32) + slab[:, :, None] * 12.0 - seam[:, :, None] * 12.0
    rgb[ford_mask] = ford_col[ford_mask]

    # Dragon Pit Circular Terraced Stone Arenas (Overlord = violet-gold, Tyrant = amber-jade)
    for (px, py, accent) in [
        (ox, oy, np.array([154, 106, 214], dtype=np.float32)),   # Overlord purple rune
        (yx, yy_pit, np.array([224, 168, 68], dtype=np.float32)), # Tyrant gold rune
    ]:
        dp = np.hypot(xx - px, yy - py)
        pit_rim = (dp >= 17.0) & (dp < 22.0)
        pit_floor = dp < 17.0
        pit_rune = ((dp >= 9.0) & (dp < 11.0)) | (dp < 4.0)
        rgb[pit_rim] = np.array([124, 132, 120], dtype=np.float32)
        rgb[pit_floor] = np.array([72, 104, 106], dtype=np.float32) + (n2[pit_floor, None] - 0.5) * 14.0
        rgb[pit_rune] = rgb[pit_rune] * 0.4 + accent * 0.6

    # --- 6. Blue & Red Highground Terraces (Chang'an Ivory-Jade vs Crimson-Gold Altar) ---
    # Blue Base centered near corner (PAD, W-PAD) = (80, 560) — rim aligns all 3 Highground towers!
    d_blue_base = np.hypot(xx - (PAD + 14), yy - (W - PAD - 14))
    blue_outer = in_island & (d_blue_base < 118.0)
    blue_inner = in_island & (d_blue_base < 110.0)
    blue_trim = in_island & (d_blue_base >= 106.0) & (d_blue_base < 112.0)
    blue_inner_ring = in_island & (d_blue_base >= 64.0) & (d_blue_base < 67.0)
    blue_floor = (
        np.array([186, 198, 206], dtype=np.float32)
        + slab[:, :, None] * 10.0
        - seam[:, :, None] * 14.0
    )
    rgb[blue_outer] = np.array([120, 136, 148], dtype=np.float32)
    rgb[blue_inner] = blue_floor[blue_inner]
    rgb[blue_inner_ring] = np.array([138, 174, 198], dtype=np.float32)
    rgb[blue_trim] = np.array([204, 180, 114], dtype=np.float32)  # Chang'an gold border

    # Red Base centered near corner (W-PAD, PAD) = (560, 80)
    d_red_base = np.hypot(xx - (W - PAD - 14), yy - (PAD + 14))
    red_outer = in_island & (d_red_base < 118.0)
    red_inner = in_island & (d_red_base < 110.0)
    red_trim = in_island & (d_red_base >= 106.0) & (d_red_base < 112.0)
    red_inner_ring = in_island & (d_red_base >= 64.0) & (d_red_base < 67.0)
    red_floor = (
        np.array([178, 140, 114], dtype=np.float32)
        + slab[:, :, None] * 10.0
        - seam[:, :, None] * 14.0
    )
    rgb[red_outer] = np.array([114, 80, 64], dtype=np.float32)
    rgb[red_inner] = red_floor[red_inner]
    rgb[red_inner_ring] = np.array([188, 118, 86], dtype=np.float32)
    rgb[red_trim] = np.array([214, 160, 82], dtype=np.float32)

    # Convert to PIL Image for crisp geometric pixel details (pads, shrines, fountains, trees)
    img = Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8), mode="RGB").convert("RGBA")
    draw = ImageDraw.Draw(img)

    # Fountains & Crystal Sanctuaries
    def draw_sanctuary(wx: int, wy: int, r: int, ring_c, core_c, glow_c):
        cx, cy = w2p(wx, wy)
        draw.ellipse([cx - r - 3, cy - r - 3, cx + r + 3, cy + r + 3], fill=(56, 62, 70, 255))
        draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=ring_c, outline=(228, 204, 134, 255))
        draw.ellipse([cx - r + 5, cy - r + 5, cx + r - 5, cy + r - 5], fill=core_c)
        draw.ellipse([cx - r // 3, cy - r // 3, cx + r // 3, cy + r // 3], fill=glow_c)

    draw_sanctuary(*bp["fountains"][0], 14, (74, 128, 168, 255), (56, 174, 224, 255), (168, 236, 255, 255))
    draw_sanctuary(*bp["fountains"][1], 14, (164, 72, 62, 255), (218, 84, 58, 255), (255, 198, 136, 255))
    draw_sanctuary(*bp["nexus_pos"][0], 18, (132, 158, 178, 255), (84, 162, 212, 255), (192, 240, 255, 255))
    draw_sanctuary(*bp["nexus_pos"][1], 18, (158, 108, 86, 255), (206, 98, 66, 255), (255, 210, 148, 255))

    # All 18 Tower Octagonal Stone Pads (9 Blue + 9 Red)
    def draw_tower_pad(wx: int, wy: int, is_blue: bool):
        cx, cy = w2p(wx, wy)
        r = 10
        pts = [(cx + r * math.cos(a), cy + r * math.sin(a)) for a in [i * math.pi / 4 + math.pi / 8 for i in range(8)]]
        accent = (82, 164, 218, 255) if is_blue else (218, 94, 68, 255)
        stone = (156, 164, 166, 255) if is_blue else (164, 136, 114, 255)
        draw.polygon(pts, fill=stone, outline=(66, 62, 54, 255))
        draw.ellipse([cx - 5, cy - 5, cx + 5, cy + 5], fill=(208, 186, 124, 255), outline=accent)
        draw.ellipse([cx - 2, cy - 2, cx + 2, cy + 2], fill=accent)

    for t in bp["towers"]:
        draw_tower_pad(*t["pos"][0], True)
        draw_tower_pad(*t["pos"][1], False)
    draw_tower_pad(*bp["mid_highground_pos"][0], True)
    draw_tower_pad(*bp["mid_highground_pos"][1], False)

    # Jungle Camp Stone Clearings (Blue Buff = azure rune, Red Buff = crimson ember, others = mossy stone ring)
    def draw_camp_pad(wx: int, wy: int, kind: str):
        cx, cy = w2p(wx, wy)
        if kind == "blue":
            draw.ellipse([cx - 11, cy - 11, cx + 11, cy + 11], fill=(92, 112, 118, 255), outline=(44, 60, 68, 255))
            draw.ellipse([cx - 7, cy - 7, cx + 7, cy + 7], fill=(66, 118, 152, 255), outline=(120, 210, 255, 255))
            draw.ellipse([cx - 3, cy - 3, cx + 3, cy + 3], fill=(166, 236, 255, 255))
        elif kind == "red":
            draw.ellipse([cx - 11, cy - 11, cx + 11, cy + 11], fill=(118, 96, 86, 255), outline=(66, 46, 40, 255))
            draw.ellipse([cx - 7, cy - 7, cx + 7, cy + 7], fill=(154, 76, 56, 255), outline=(244, 128, 72, 255))
            draw.ellipse([cx - 3, cy - 3, cx + 3, cy + 3], fill=(255, 198, 122, 255))
        else:
            draw.ellipse([cx - 9, cy - 9, cx + 9, cy + 9], fill=(116, 122, 92, 255), outline=(74, 82, 58, 255))
            draw.ellipse([cx - 5, cy - 5, cx + 5, cy + 5], fill=(134, 134, 102, 255))

    for c in bp["camps"]:
        if c["ty"] == "Mushroom":
            draw_camp_pad(*c["pos"][0], "blue"); draw_camp_pad(*c["pos"][1], "blue")
        elif c["ty"] == "Rhino":
            draw_camp_pad(*c["pos"][0], "red"); draw_camp_pad(*c["pos"][1], "red")
        elif c["ty"] in ("Stump", "Bee"):
            draw_camp_pad(*c["pos"][0], "small"); draw_camp_pad(*c["pos"][1], "small")
    for pair in bp["extra_camps"].values():
        draw_camp_pad(*pair[0], "small"); draw_camp_pad(*pair[1], "small")

    # Primal Portal Rune Seal at Top-Left Clash Corner (1,1)
    px, py = w2p(*bp["objectives"]["primal_portal"])
    draw.ellipse([px - 11, py - 11, px + 11, py + 11], fill=(64, 96, 122, 255), outline=(216, 192, 122, 255))
    draw.ellipse([px - 7, py - 7, px + 7, py + 7], fill=(76, 178, 218, 255), outline=(188, 244, 255, 255))
    draw.ellipse([px - 3, py - 3, px + 3, py + 3], fill=(224, 252, 255, 255))

    # Perimeter Stone Parapet & Irregular Clustered Pine/Plum Foliage (matching Hero_Gorge_2.0 border!)
    draw.rectangle([PAD - 8, PAD - 8, W - PAD + 7, W - PAD + 7], outline=(98, 102, 94, 255), width=3)
    draw.rectangle([PAD - 9, PAD - 9, W - PAD + 8, W - PAD + 8], outline=(38, 44, 44, 255), width=1)
    rng = np.random.default_rng(777)
    tree_spots = []
    for k in range(38):
        pos = PAD - 14 + k * 13 + int(rng.integers(-4, 5))
        if rng.random() > 0.12:
            tree_spots.append((pos, PAD - 15 + int(rng.integers(-7, 3))))
        if rng.random() > 0.12:
            tree_spots.append((pos, W - PAD + 14 + int(rng.integers(-3, 8))))
        if rng.random() > 0.12:
            tree_spots.append((PAD - 15 + int(rng.integers(-7, 3)), pos))
        if rng.random() > 0.12:
            tree_spots.append((W - PAD + 14 + int(rng.integers(-3, 8)), pos))
    for tx, ty in tree_spots:
        is_red_zone = (tx - ty) > 70
        r = int(rng.integers(5, 11))
        draw.ellipse([tx - r + 2, ty - r + 3, tx + r + 2, ty + r + 3], fill=(18, 28, 34, 165))
        if is_red_zone:
            c_dark, c_mid, c_hi = (68, 48, 92, 255), (108, 78, 136, 255), (168, 128, 194, 255)
        else:
            c_dark, c_mid, c_hi = (28, 58, 42, 255), (46, 92, 60, 255), (82, 138, 86, 255)
        # Multi-lobed scalloped canopy silhouette
        for ox_t, oy_t, rr in [(0, 0, r), (-r // 2, 1, r - 2), (r // 2, 1, r - 2), (0, -r // 2, r - 2)]:
            draw.ellipse([tx + ox_t - rr, ty + oy_t - rr, tx + ox_t + rr, ty + oy_t + rr], fill=c_dark)
        for ox_t, oy_t, rr in [(0, -1, r - 2), (-r // 3, 0, r - 3), (r // 3, 0, r - 3)]:
            draw.ellipse([tx + ox_t - rr, ty + oy_t - rr, tx + ox_t + rr, ty + oy_t + rr], fill=c_mid)
        draw.ellipse([tx - r // 2, ty - r // 2 - 1, tx + 1, ty], fill=c_hi)

    # Upscale 2x nearest-neighbor -> crisp 1280x1280 pixel art!
    return img.resize((1280, 1280), Image.Resampling.NEAREST)


def generate_walls_and_bushes(bp: dict) -> Tuple[Image.Image, Image.Image, Image.Image, Image.Image, Image.Image]:
    """Generate pixel-accurate wall, wall_front, wall_shadow, bush, bush_shadow (1280x1280)."""
    walls = np.array(bp["walls"], dtype=bool)
    bushes = np.array(bp["bushes"], dtype=bool)

    w_img = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    wf_img = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    ws_img = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    b_img = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    bs_img = Image.new("RGBA", (W, W), (0, 0, 0, 0))

    dw = ImageDraw.Draw(w_img)
    dwf = ImageDraw.Draw(wf_img)
    dws = ImageDraw.Draw(ws_img)
    db = ImageDraw.Draw(b_img)
    dbs = ImageDraw.Draw(bs_img)

    rng = np.random.default_rng(404)

    # --- 1. Autotiled Mossy Ancient Stone Walls (exact 1:1 with walls[x][y]) ---
    # Draw back-to-front (y increasing) for natural 3/4 isometric cliff depth!
    for y in range(GRID):
        for x in range(GRID):
            if not walls[x, y]:
                continue
            x0, y0 = PAD + x * T, PAD + y * T
            x1, y1 = x0 + T - 1, y0 + T - 1

            # Soft cast shadow offset down-right
            dws.rounded_rectangle([x0 + 2, y0 + 4, x1 + 4, y1 + 5], radius=3, fill=(14, 24, 22, 115))

            has_n = y > 0 and walls[x, y - 1]
            has_s = y < GRID - 1 and walls[x, y + 1]
            has_w = x > 0 and walls[x - 1, y]
            has_e = x < GRID - 1 and walls[x + 1, y]

            # 3/4 extruded vertical stone face (visible on south edge or bottom strip)
            face_h = 6 if not has_s else 0
            # Top plateau rises 4 px upward for crisp 3D relief
            top_y0 = y0 - 4
            top_y1 = y1 - face_h

            # Rock tint slightly warmer near Red pits, cooler mossy granite elsewhere
            is_red_pit = (14 <= x <= 18 and 20 <= y <= 23) or (11 <= x <= 15 and 6 <= y <= 9)
            is_blue_pit = (5 <= x <= 8 and 11 <= y <= 15) or (21 <= x <= 24 and 14 <= y <= 18)

            if is_red_pit:
                c_top, c_hi, c_face, c_dark = (128, 108, 92, 255), (156, 134, 112, 255), (86, 68, 58, 255), (46, 36, 32, 255)
            elif is_blue_pit:
                c_top, c_hi, c_face, c_dark = (102, 122, 126, 255), (132, 152, 156, 255), (64, 82, 88, 255), (34, 46, 52, 255)
            else:
                c_top, c_hi, c_face, c_dark = (108, 122, 104, 255), (138, 152, 128, 255), (68, 78, 70, 255), (34, 42, 38, 255)

            # Vertical cliff front face
            if not has_s:
                dw.rectangle([x0, top_y1, x1, y1], fill=c_face)
                dw.line([(x0, y1), (x1, y1)], fill=c_dark)
                # Subtle masonry / rock crack lines on cliff face
                for cx in range(x0 + 3, x1 - 1, 5):
                    dw.line([(cx, top_y1 + 1), (cx, y1 - 1)], fill=(48, 56, 52, 255))
                # Slight overhang lip into wall_5v5_front so heroes walking right behind south edge tuck cleanly
                dwf.rectangle([x0 + 1, top_y0, x1 - 1, top_y0 + 3], fill=c_top)

            # Top rock plateau
            dw.rectangle([x0, top_y0, x1, top_y1], fill=c_top)
            # Crisp outer outlines only on exposed sides (true autotiling!)
            if not has_n:
                dw.line([(x0, top_y0), (x1, top_y0)], fill=c_dark)
                dw.line([(x0 + 1, top_y0 + 1), (x1 - 1, top_y0 + 1)], fill=c_hi)
            if not has_w:
                dw.line([(x0, top_y0), (x0, y1 if not has_s else top_y1)], fill=c_dark)
                dw.line([(x0 + 1, top_y0 + 1), (x0 + 1, top_y1 - 1)], fill=c_hi)
            if not has_e:
                dw.line([(x1, top_y0), (x1, y1 if not has_s else top_y1)], fill=c_dark)
            if not has_s:
                dw.line([(x0, top_y1), (x1, top_y1)], fill=(54, 64, 58, 255))

            # Pixel-art moss patches & carved rune stones on wall tops
            for _ in range(3):
                mx = int(rng.integers(x0 + 2, x1 - 2))
                my = int(rng.integers(top_y0 + 2, max(top_y0 + 3, top_y1 - 1)))
                dw.rectangle([mx, my, mx + 2, my + 1], fill=(74, 112, 62, 255))
            if is_blue_pit and (x + y) % 2 == 0:
                dw.rectangle([x0 + 6, top_y0 + 4, x0 + 9, top_y0 + 7], fill=(92, 206, 255, 255))
            elif is_red_pit and (x + y) % 2 == 0:
                dw.rectangle([x0 + 6, top_y0 + 4, x0 + 9, top_y0 + 7], fill=(255, 128, 66, 255))

    # --- 2. Autotiled Connected King's Gorge Tall-Grass Bushes (exact 1:1 with bushes[x][y]) ---
    # Pass A: Connected base silhouettes & ground shadows (fusing adjacent bush tiles seamlessly!)
    for y in range(GRID):
        for x in range(GRID):
            if not bushes[x, y]:
                continue
            x0, y0 = PAD + x * T, PAD + y * T
            x1, y1 = x0 + T - 1, y0 + T - 1
            has_n = y > 0 and bushes[x, y - 1]
            has_s = y < GRID - 1 and bushes[x, y + 1]
            has_w = x > 0 and bushes[x - 1, y]
            has_e = x < GRID - 1 and bushes[x + 1, y]

            # Expand slightly into connected neighbor tiles so multi-tile bushes look organically continuous!
            ex0 = x0 - (2 if has_w else -1)
            ey0 = y0 - (2 if has_n else -2)
            ex1 = x1 + (2 if has_e else -1)
            ey1 = y1 + (2 if has_s else -1)

            dbs.rounded_rectangle([ex0 + 1, ey0 + 4, ex1 + 2, ey1 + 3], radius=4, fill=(14, 34, 18, 100))
            db.rounded_rectangle([ex0, ey0, ex1, ey1], radius=4, fill=(26, 56, 28, 255))

    # Pass B: Mid-tone foliage body
    for y in range(GRID):
        for x in range(GRID):
            if not bushes[x, y]:
                continue
            x0, y0 = PAD + x * T, PAD + y * T
            x1, y1 = x0 + T - 1, y0 + T - 1
            has_n = y > 0 and bushes[x, y - 1]
            has_s = y < GRID - 1 and bushes[x, y + 1]
            has_w = x > 0 and bushes[x - 1, y]
            has_e = x < GRID - 1 and bushes[x + 1, y]
            ex0 = x0 - (2 if has_w else -2)
            ey0 = y0 - (2 if has_n else -3)
            ex1 = x1 + (2 if has_e else -2)
            ey1 = y1 + (2 if has_s else -2)
            db.rounded_rectangle([ex0, ey0, ex1, ey1], radius=3, fill=(44, 98, 44, 255))

    # Pass C: Individual sunlit grass blade tufts across the connected canopies
    for y in range(GRID):
        for x in range(GRID):
            if not bushes[x, y]:
                continue
            x0, y0 = PAD + x * T, PAD + y * T
            tufts = [(x0 + 4, y0 + 5), (x0 + 11, y0 + 4), (x0 + 7, y0 + 9), (x0 + 13, y0 + 10), (x0 + 3, y0 + 11)]
            for tx, ty in tufts:
                db.ellipse([tx - 3, ty - 2, tx + 3, ty + 2], fill=(68, 140, 56, 255))
                db.line([(tx - 1, ty - 2), (tx, ty - 4)], fill=(128, 194, 82, 255))
                db.line([(tx + 1, ty - 1), (tx + 2, ty - 3)], fill=(166, 222, 104, 255))

    return (
        w_img.resize((1280, 1280), Image.Resampling.NEAREST),
        wf_img.resize((1280, 1280), Image.Resampling.NEAREST),
        ws_img.resize((1280, 1280), Image.Resampling.NEAREST),
        b_img.resize((1280, 1280), Image.Resampling.NEAREST),
        bs_img.resize((1280, 1280), Image.Resampling.NEAREST),
    )


def generate_minimap(bg: Image.Image, wall: Image.Image, bush: Image.Image) -> Tuple[Image.Image, Image.Image]:
    """Composite crisp 320x320 tactical minimap and 90x13 minimap_icons#sheet.png."""
    comp = bg.copy()
    comp.alpha_composite(wall)
    comp.alpha_composite(bush)
    # Crop exact playable 960x960 [160..1120] and scale cleanly to 320x320
    playable = comp.crop((160, 160, 1120, 1120))
    mm = playable.resize((320, 320), Image.Resampling.LANCZOS)

    # Subtle tactical darkening + crisp gilded corner border matching King's Gorge HUD
    arr = np.array(mm, dtype=np.float32)
    arr[:, :, :3] *= 0.88
    mm = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), mode="RGBA")
    d = ImageDraw.Draw(mm)
    d.rectangle([0, 0, 319, 319], outline=(196, 170, 108, 255), width=2)
    d.rectangle([2, 2, 317, 317], outline=(38, 46, 56, 255), width=1)

    # Minimap icons sheet (exact 90x13 layout matching vanilla minimap_icons#data.sprite_sheet!)
    # UVs in 90x13:
    #   blue_player_0:    x=0  w=12 h=12
    #   red_player_0:     x=13 w=12 h=12
    #   blue_tower_0:     x=26 w=7  h=9
    #   red_tower_0:      x=34 w=7  h=9
    #   blue_minion_0:    x=42 w=4  h=4
    #   red_minion_0:     x=47 w=4  h=4
    #   jungle_monster_0: x=52 w=6  h=6
    #   blue_nexus_0:     x=59 w=9  h=9
    #   red_nexus_0:      x=69 w=9  h=9
    #   epic_monster_0:   x=79 w=10 h=9
    icons = Image.new("RGBA", (90, 13), (0, 0, 0, 0))
    di = ImageDraw.Draw(icons)
    # Blue & Red player rings
    di.ellipse([0, 0, 11, 11], fill=(54, 152, 248, 255), outline=(228, 246, 255, 255))
    di.ellipse([13, 0, 24, 11], fill=(238, 72, 68, 255), outline=(255, 232, 218, 255))
    # Blue & Red King's Gorge Turret emblems (7x9)
    di.polygon([(29, 0), (32, 3), (31, 8), (27, 8), (26, 3)], fill=(76, 198, 255, 255), outline=(20, 44, 68, 255))
    di.polygon([(37, 0), (40, 3), (39, 8), (35, 8), (34, 3)], fill=(255, 96, 72, 255), outline=(68, 22, 18, 255))
    # Blue & Red minions (4x4)
    di.rectangle([42, 0, 45, 3], fill=(104, 212, 255, 255))
    di.rectangle([47, 0, 50, 3], fill=(255, 118, 96, 255))
    # Jungle monster (gold diamond 6x6)
    di.polygon([(55, 0), (57, 3), (55, 5), (52, 3)], fill=(246, 206, 78, 255), outline=(74, 52, 16, 255))
    # Blue & Red Crystal emblems (9x9)
    di.polygon([(63, 0), (67, 4), (63, 8), (59, 4)], fill=(122, 232, 255, 255), outline=(240, 216, 136, 255))
    di.polygon([(73, 0), (77, 4), (73, 8), (69, 4)], fill=(255, 118, 86, 255), outline=(240, 216, 136, 255))
    # Epic monster (violet-gold dragon icon 10x9)
    di.polygon([(84, 0), (88, 3), (86, 8), (82, 8), (79, 3)], fill=(192, 112, 255, 255), outline=(248, 216, 108, 255))
    return mm, icons


def generate_thumbnail(mm: Image.Image) -> Image.Image:
    """Create crisp 512x512 Steam Workshop cover thumbnail."""
    thumb = mm.resize((512, 512), Image.Resampling.NEAREST)
    d = ImageDraw.Draw(thumb)
    # Top and bottom dark-gold banners
    d.rectangle([0, 0, 511, 56], fill=(18, 22, 32, 220))
    d.rectangle([0, 456, 511, 511], fill=(18, 22, 32, 220))
    d.line([(0, 56), (511, 56)], fill=(216, 184, 104, 255), width=2)
    d.line([(0, 456), (511, 456)], fill=(216, 184, 104, 255), width=2)
    return thumb


def main():
    mod_root = Path(__file__).resolve().parent.parent
    deploy_root = mod_root.parent.parent / "mods" / "kings_gorge"
    bp = json.loads((mod_root / "tools" / "map_blueprint.json").read_text(encoding="utf-8"))

    print("Generating King's Gorge 1280x1280 pixel-art background...")
    bg = generate_background(bp)
    print("Generating autotiled walls, front layer, bushes & shadows...")
    wall, wall_front, wall_shadow, bush, bush_shadow = generate_walls_and_bushes(bp)
    print("Generating 320x320 tactical minimap & minimap icons...")
    mm, mm_icons = generate_minimap(bg, wall, bush)
    thumb = generate_thumbnail(mm)

    outputs = {
        "aseprite_resources/ingame/5v5/background_5v5.png": bg,
        "aseprite_resources/ingame/5v5/wall_5v5.png": wall,
        "aseprite_resources/ingame/5v5/wall_5v5_front.png": wall_front,
        "aseprite_resources/ingame/5v5/wall_shadow_5v5.png": wall_shadow,
        "aseprite_resources/ingame/5v5/bush_5v5.png": bush,
        "aseprite_resources/ingame/5v5/bush_shadow_5v5.png": bush_shadow,
        "aseprite_resources/ingame/5v5/minimap_5v5_bg.png": mm,
        "aseprite_resources/ingame/minimap_icons#sheet.png": mm_icons,
        "thumbnail.png": thumb,
        "preview.png": thumb,
    }

    for rel, im in outputs.items():
        for base in [mod_root / "assets", deploy_root]:
            dst = base / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            im.save(dst, optimize=True)
        print(f"  [OK] {rel:55s} {im.size[0]:4d}x{im.size[1]:4d} ({(deploy_root / rel).stat().st_size/1024:6.1f} KB)")

    # Save a combined preview next to tools/ for quick visual inspection
    comp = bg.copy()
    comp.alpha_composite(wall_shadow)
    comp.alpha_composite(bush_shadow)
    comp.alpha_composite(wall)
    comp.alpha_composite(bush)
    preview_out = mod_root / "assets" / "map_preview.png"
    comp.save(preview_out, optimize=True)
    print(f"[PREVIEW] Saved composite map preview -> {preview_out}")


if __name__ == "__main__":
    main()
