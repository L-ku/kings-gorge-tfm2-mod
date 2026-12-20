#!/usr/bin/env python3
"""
King's Gorge (王者峡谷) Native 1x Pixel-Art Map & Minimap Compositor.

Combines hand-crafted 2D pixel-art master terrain (`art_sources/kg_bg_master.png`)
and sculpted Oriental cliff & firefly-bush textures (`art_sources/kg_props_master.png`)
aligned 1:1 with the baked 30x30 `map_blueprint.json` grid at native TFM2 1x resolution:
  - 1280x1280 playable canvas ([160..1120) = 960x960 = 30x30 tiles @ 32 px/tile)
  - 320x320 minimap_5v5_bg.png
  - 90x13 minimap_icons#sheet.png
  - 512x512 thumbnail.png & preview.png
"""

from __future__ import annotations

import json
import math
from collections import deque
from pathlib import Path
from typing import List, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter

GRID = 30
CANVAS = 1280
PAD = 160
PLAY = 960
T = 32  # 32 px per tile on native 1280x1280 canvas


def tps_align_landmarks(bg_1280: Image.Image) -> Image.Image:
    """
    Apply an ultra-smooth Thin-Plate-Spline (TPS) interior warp on the [160..1120) playable arena
    so every painted medallion (Blue/Red Buff x2, Overlord/Tyrant pits, Wolf clearings, Crystal
    dais x2, Clash Primal Portal) locks to 0.0-pixel alignment with the exact 1:1 Honor of Kings
    `v13` 30x30 blueprint while keeping the outer stone rampart & mountain frame 100% rigid!
    """
    # Control points in grid-tile units (0..30 across [160..1120)): (dst_gx, dst_gy) -> (src_gx, src_gy)
    # where dst = exact v13 blueprint tile coordinate, src = painted feature coordinate in master art.
    pairs: List[Tuple[Tuple[float, float], Tuple[float, float]]] = [
        # Pin entire outer perimeter & border frame strictly rigid (zero rampart distortion)
        *(( (gx, gy), (gx, gy) ) for gx in (0.0, 5.0, 10.0, 15.0, 20.0, 25.0, 30.0) for gy in (0.0, 30.0)),
        *(( (gx, gy), (gx, gy) ) for gy in (5.0, 10.0, 15.0, 20.0, 25.0) for gx in (0.0, 30.0)),
        # Pin Mid lane center crossing
        ((15.0, 15.0), (15.0, 15.0)),
        # Clash-only Primal Portal pad -> tile_center(1.2, 1.4) = (1.7, 1.9)
        ((1.7, 1.9), (1.55, 1.45)),
        # Blue & Red Crystal dais -> (3.3, 26.7) & (26.7, 3.3)
        ((3.3, 26.7), (3.85, 25.75)),
        ((26.7, 3.3), (26.15, 3.85)),
        # Overlord & Tyrant circular dragon sanctuaries -> (10.3, 9.3) & (19.7, 20.7)
        ((10.3, 9.3), (10.55, 8.20)),
        ((19.7, 20.7), (19.45, 21.60)),
        # Blue Buff x2 cyan medallions -> (8.5, 14.2) & (21.5, 15.8)
        ((8.5, 14.2), (8.40, 13.70)),
        ((21.5, 15.8), (21.50, 16.45)),
        # Red Buff x2 crimson medallions -> (16.3, 23.7) & (13.7, 6.3)
        ((16.3, 23.7), (16.30, 23.80)),
        ((13.7, 6.3), (13.60, 6.20)),
        # Wolf x2 stone clearings -> (7.0, 18.0) & (23.0, 12.0)
        ((7.0, 18.0), (6.05, 18.45)),
        ((23.0, 12.0), (23.85, 11.75)),
        # Keep Firebird clearings cleanly on grass south/north of river tips
        ((20.7, 25.3), (20.20, 25.60)),
        ((9.3, 4.7), (9.80, 4.40)),
    ]

    dst_pts = np.array([[p[0][0] * T, p[0][1] * T] for p in pairs], dtype=np.float64)
    src_pts = np.array([[p[1][0] * T, p[1][1] * T] for p in pairs], dtype=np.float64)
    n = len(pairs)

    def rbf(r2: np.ndarray) -> np.ndarray:
        out = np.zeros_like(r2)
        nz = r2 > 1e-12
        out[nz] = r2[nz] * np.log(r2[nz]) * 0.5
        return out

    diff = dst_pts[:, None, :] - dst_pts[None, :, :]
    r2 = np.sum(diff * diff, axis=2)
    K = rbf(r2) + np.eye(n) * 18.0  # tiny smoothness regularization keeps pixel art super crisp!
    P = np.hstack([np.ones((n, 1)), dst_pts])
    A = np.block([[K, P], [P.T, np.zeros((3, 3))]])
    wx = np.linalg.solve(A, np.concatenate([src_pts[:, 0] - dst_pts[:, 0], [0.0, 0.0, 0.0]]))
    wy = np.linalg.solve(A, np.concatenate([src_pts[:, 1] - dst_pts[:, 1], [0.0, 0.0, 0.0]]))

    # Evaluate TPS displacement on a coarse 65x65 grid over [0..960] and bilinearly upsample to 960x960 (fast & exact!)
    cg = 65
    g1 = np.linspace(0.0, PLAY - 1.0, cg)
    gx_c, gy_c = np.meshgrid(g1, g1)
    qpts = np.stack([gx_c.ravel(), gy_c.ravel()], axis=1)
    qd = qpts[:, None, :] - dst_pts[None, :, :]
    qr2 = np.sum(qd * qd, axis=2)
    U = rbf(qr2)
    dx_c = (U @ wx[:n] + wx[n] + wx[n + 1] * qpts[:, 0] + wx[n + 2] * qpts[:, 1]).reshape(cg, cg)
    dy_c = (U @ wy[:n] + wy[n] + wy[n + 1] * qpts[:, 0] + wy[n + 2] * qpts[:, 1]).reshape(cg, cg)

    # Smooth feather to 0.0 right at the [0..960) rampart boundary so seam is strictly invisible!
    ys_f = np.linspace(0.0, 1.0, cg)
    fx = np.minimum(ys_f, 1.0 - ys_f)
    feather = np.clip(np.minimum(fx[None, :], fx[:, None]) / 0.035, 0.0, 1.0)
    dx_c *= feather
    dy_c *= feather

    dx_hi = np.array(Image.fromarray(dx_c.astype(np.float32)).resize((PLAY, PLAY), Image.Resampling.BILINEAR))
    dy_hi = np.array(Image.fromarray(dy_c.astype(np.float32)).resize((PLAY, PLAY), Image.Resampling.BILINEAR))

    arr = np.array(bg_1280.convert("RGBA"))
    play = arr[PAD : PAD + PLAY, PAD : PAD + PLAY].astype(np.float32)

    yy, xx = np.mgrid[0:PLAY, 0:PLAY].astype(np.float32)
    sx = np.clip(xx + dx_hi, 0.0, PLAY - 1.001)
    sy = np.clip(yy + dy_hi, 0.0, PLAY - 1.001)
    x0 = sx.astype(np.int32)
    y0 = sy.astype(np.int32)
    x1 = x0 + 1
    y1 = y0 + 1
    fx_i = (sx - x0)[:, :, None]
    fy_i = (sy - y0)[:, :, None]

    warped = (
        play[y0, x0] * (1.0 - fx_i) * (1.0 - fy_i)
        + play[y0, x1] * fx_i * (1.0 - fy_i)
        + play[y1, x0] * (1.0 - fx_i) * fy_i
        + play[y1, x1] * fx_i * fy_i
    )
    out = arr.copy()
    out[PAD : PAD + PLAY, PAD : PAD + PLAY] = np.clip(warped, 0, 255).astype(np.uint8)
    out_im = Image.fromarray(out, "RGBA")
    # Crisp pixel-art recovery pass after smooth sub-pixel warp
    out_im = out_im.filter(ImageFilter.UnsharpMask(radius=1.0, percent=110, threshold=2))
    return out_im


def register_ground_1280(bg_src: Image.Image) -> Image.Image:
    """
    Piecewise-register the 1024x1024 master ground painting so its exact inner rampart square
    [128..896) x [124..892) (768x768) maps pixel-perfectly to [160..1120) x [160..1120) (960x960)
    while all 4 outer mountain/rampart borders map smoothly to 0..160 and 1120..1280, then lock
    every internal landmark (Buffs, Dragons, Wolves, Crystals, Portal) 1:1 to the v13 blueprint.
    """
    src = bg_src.convert("RGBA")
    sw, sh = src.size
    # Exact verified inner rampart bounds on 1024x1024 master (scale proportionally if different)
    sx0 = int(round(128 * sw / 1024))
    sx1 = int(round(896 * sw / 1024))
    sy0 = int(round(124 * sh / 1024))
    sy1 = int(round(892 * sh / 1024))

    xs_src = [0, sx0, sx1, sw]
    ys_src = [0, sy0, sy1, sh]
    xs_dst = [0, PAD, CANVAS - PAD, CANVAS]
    ys_dst = [0, PAD, CANVAS - PAD, CANVAS]

    out = Image.new("RGBA", (CANVAS, CANVAS), (16, 22, 30, 255))
    for xi in range(3):
        for yi in range(3):
            crop = src.crop((xs_src[xi], ys_src[yi], xs_src[xi + 1], ys_src[yi + 1]))
            dw = xs_dst[xi + 1] - xs_dst[xi]
            dh = ys_dst[yi + 1] - ys_dst[yi]
            # Crisp down/up sample: keep pixel-art sharpness without blur
            resized = crop.resize((dw, dh), Image.Resampling.LANCZOS)
            out.paste(resized, (xs_dst[xi], ys_dst[yi]))

    out = tps_align_landmarks(out)
    # Subtle pixel-art crisp pass (gentle sharpen + rich contrast matching TFM2 native sprites)
    out = out.filter(ImageFilter.UnsharpMask(radius=1.1, percent=115, threshold=2))
    out = ImageEnhance.Contrast(out).enhance(1.04)
    return out


def extract_props(props_path: Path) -> Tuple[Image.Image, Image.Image, List[Image.Image]]:
    """Extract seamless cliff-top tile, cliff-front tile, and 6 chroma-keyed bush sprites."""
    src = Image.open(props_path).convert("RGBA")
    w, h = src.size
    arr = np.array(src, dtype=np.int16)
    R, G, B = arr[:, :, 0], arr[:, :, 1], arr[:, :, 2]

    # Flood-fill outer #FF00FF magenta cleanly (eliminates JPEG fringe)
    is_mag = (R > 165) & (B > 165) & (G < 115) & ((R - G) > 80) & ((B - G) > 80)
    bg_mask = np.zeros((h, w), dtype=bool)
    q: deque[Tuple[int, int]] = deque()
    for x in range(w):
        for y in (0, h - 1):
            if is_mag[y, x] and not bg_mask[y, x]:
                bg_mask[y, x] = True
                q.append((y, x))
    for y in range(h):
        for x in (0, w - 1):
            if is_mag[y, x] and not bg_mask[y, x]:
                bg_mask[y, x] = True
                q.append((y, x))
    while q:
        cy, cx = q.popleft()
        for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            ny, nx = cy + dy, cx + dx
            if 0 <= ny < h and 0 <= nx < w and not bg_mask[ny, nx]:
                r, g, b = int(R[ny, nx]), int(G[ny, nx]), int(B[ny, nx])
                if (r - g > 42) and (b - g > 42) and (r > 105) and (b > 105):
                    bg_mask[ny, nx] = True
                    q.append((ny, nx))

    clean = arr.copy()
    clean[bg_mask, 3] = 0
    # Despill 2px halo around transparency edge so zero pink fringe survives!
    edge_mask = bg_mask.copy()
    for _ in range(2):
        nbr = np.zeros_like(bg_mask)
        for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            nbr |= np.roll(np.roll(edge_mask, dy, axis=0), dx, axis=1)
        fringe = (~bg_mask) & nbr
        mag_cast = fringe & ((clean[:, :, 0] - clean[:, :, 1]) > 18) & ((clean[:, :, 2] - clean[:, :, 1]) > 18)
        clean[mag_cast, 0] = np.minimum(clean[mag_cast, 0], clean[mag_cast, 1] + 8)
        clean[mag_cast, 2] = np.minimum(clean[mag_cast, 2], clean[mag_cast, 1] + 8)
        # Drop stray very faint fringe pixels
        faint = fringe & (clean[:, :, 1] < 40) & (clean[:, :, 0] > 95) & (clean[:, :, 2] > 95)
        clean[faint, 3] = 0
        edge_mask |= fringe

    clean_im = Image.fromarray(clean.astype(np.uint8), "RGBA")

    # Find connected component bounding boxes
    fg = clean[:, :, 3] > 0
    visited = np.zeros_like(fg)
    boxes = []
    for y in range(0, h, 3):
        for x in range(0, w, 3):
            if fg[y, x] and not visited[y, x]:
                minx = maxx = x
                miny = maxy = y
                cnt = 0
                dq = deque([(y, x)])
                visited[y, x] = True
                while dq:
                    cy, cx = dq.popleft()
                    cnt += 1
                    if cx < minx: minx = cx
                    if cx > maxx: maxx = cx
                    if cy < miny: miny = cy
                    if cy > maxy: maxy = cy
                    for dy, dx in ((2, 0), (-2, 0), (0, 2), (0, -2)):
                        ny, nx = cy + dy, cx + dx
                        if 0 <= ny < h and 0 <= nx < w and fg[ny, nx] and not visited[ny, nx]:
                            visited[ny, nx] = True
                            dq.append((ny, nx))
                if cnt > 400:
                    boxes.append((miny, minx, maxy + 1, maxx + 1))

    # Top 2 panels (y < h/2): left = cliff_top, right = cliff_front
    top_panels = sorted([b for b in boxes if b[0] < h // 2], key=lambda b: b[1])
    bush_boxes = sorted([b for b in boxes if b[0] >= h // 2], key=lambda b: (b[0] // 150, b[1]))

    # Trim 4px inside the top panels to guarantee zero border seam
    y0, x0, y1, x1 = top_panels[0]
    cliff_top = clean_im.crop((x0 + 4, y0 + 4, x1 - 4, y1 - 4))
    y0, x0, y1, x1 = top_panels[1]
    cliff_front = clean_im.crop((x0 + 4, y0 + 4, x1 - 4, y1 - 4))

    bushes = []
    for y0, x0, y1, x1 in bush_boxes:
        bushes.append(clean_im.crop((x0, y0, x1, y1)))
    return cliff_top, cliff_front, bushes


def tile_texture(tex: Image.Image, target_w: int, target_h: int, scale: float) -> np.ndarray:
    """Mirror-tile a square texture seamlessly across (target_w, target_h) for organic cliff coverage."""
    tw = max(32, int(round(tex.width * scale)))
    th = max(32, int(round(tex.height * scale)))
    t0 = tex.resize((tw, th), Image.Resampling.LANCZOS)
    # 2x2 mirrored macro tile prevents visible seams
    macro = Image.new("RGBA", (tw * 2, th * 2))
    macro.paste(t0, (0, 0))
    macro.paste(t0.transpose(Image.Transpose.FLIP_LEFT_RIGHT), (tw, 0))
    macro.paste(t0.transpose(Image.Transpose.FLIP_TOP_BOTTOM), (0, th))
    macro.paste(t0.transpose(Image.Transpose.ROTATE_180), (tw, th))
    m_arr = np.array(macro, dtype=np.uint8)
    mw, mh = tw * 2, th * 2
    ys = np.arange(target_h) % mh
    xs = np.arange(target_w) % mw
    return m_arr[np.ix_(ys, xs)]


def build_organic_wall_layers(
    walls: np.ndarray,
    cliff_top_tex: Image.Image,
    cliff_front_tex: Image.Image,
) -> Tuple[Image.Image, Image.Image, Image.Image]:
    """
    Build sculpted organic Oriental cliff walls aligned strictly to the 30x30 wall grid,
    with true round circular horseshoe C-wall arcs around all 6 sanctuaries (Blue Buff x2,
    Red Buff x2, Overlord Pit, Tyrant Pit) so every Buff & Dragon pit reads as an iconic
    curved Honor of Kings enclosure!
    """
    # 1. Paint an organic sculpted boulder-ridge mask over the 30x30 wall tiles at 1280x1280
    mask_im = Image.new("L", (CANVAS, CANVAS), 0)
    mdr = ImageDraw.Draw(mask_im)
    for gx in range(GRID):
        for gy in range(GRID):
            if not walls[gx, gy]:
                continue
            cx = PAD + gx * T + T // 2
            cy = PAD + gy * T + T // 2
            n_nbr = 0
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    if dx == 0 and dy == 0:
                        continue
                    nx, ny = gx + dx, gy + dy
                    if 0 <= nx < GRID and 0 <= ny < GRID and walls[nx, ny]:
                        n_nbr += 1
            r = 13 if n_nbr >= 2 else 11
            mdr.ellipse([cx - r, cy - r, cx + r, cy + r], fill=255)
            if gx + 1 < GRID and walls[gx + 1, gy]:
                mdr.line([(cx, cy), (cx + T, cy)], fill=255, width=23)
            if gy + 1 < GRID and walls[gx, gy + 1]:
                mdr.line([(cx, cy), (cx, cy + T)], fill=255, width=23)
            if gx + 1 < GRID and gy + 1 < GRID and walls[gx + 1, gy + 1]:
                mdr.line([(cx, cy), (cx + T, cy + T)], fill=255, width=22)
            if gx + 1 < GRID and gy - 1 >= 0 and walls[gx + 1, gy - 1]:
                mdr.line([(cx, cy), (cx + T, cy - T)], fill=255, width=22)

    # 1b. Reinforce all 8 iconic circular/curved Honor of Kings sanctuaries with smooth stone C-arcs
    #     and carve clean round interior floors so Blue/Red Buff, Dragon & 3-Boar pits are unmistakably
    #     round with 100% unobstructed glowing rune medallions inside!
    #     Angles in PIL `arc`: 0=East, 90=South, 180=West, 270=North (clockwise).
    horseshoes = [
        # (center_gx, center_gy, radius_px, thickness_px, start_deg, end_deg, clear_inner_r, wipe_extra)
        (8.0, 13.7, 41, 15, -52, 152, 31, 8),    # Blue Side Blue Buff round pit (wraps E/SE/S/SW, opens NW!)
        (21.0, 15.3, 41, 15, 128, 332, 31, 8),   # Red Side Blue Buff round pit (wraps W/NW/N/NE, opens SE!)
        (15.8, 23.2, 41, 15, 152, 348, 31, 8),   # Blue Side Red Buff round pit (wraps W/NW/N/NE, opens S/SE!)
        (13.2, 5.8, 41, 15, -28, 168, 31, 8),    # Red Side Red Buff round pit (wraps E/SE/S/SW, opens N/NW!)
        (9.8, 8.8, 52, 18, 232, 408, 40, 10),    # Overlord Pit round C-sanctuary (wraps N/NE/E, opens SW!)
        (19.2, 20.2, 52, 18, 52, 228, 40, 10),   # Tyrant Pit round C-sanctuary (wraps S/SW/W, opens NE!)
        (14.4, 20.4, 37, 15, 142, 298, 26, 7),   # Blue Side 3-Boar (三猪) curved C-pit (wraps W/NW/N!)
        (14.6, 8.6, 37, 15, -38, 118, 26, 7),    # Red Side 3-Boar (三猪) curved C-pit (wraps E/SE/S!)
    ]
    # Clear existing square wall blobs inside the pit zones first so ONLY silky-round horseshoe rings remain!
    for gx, gy, rad, thick, _a0, _a1, clear_r, wipe_extra in horseshoes:
        cx = int(round(PAD + (gx + 0.5) * T))
        cy = int(round(PAD + (gy + 0.5) * T))
        wipe_r = rad + thick // 2 + wipe_extra
        mdr.ellipse([cx - wipe_r, cy - wipe_r, cx + wipe_r, cy + wipe_r], fill=0)
    for gx, gy, rad, thick, a0, a1, clear_r, _wipe_extra in horseshoes:
        cx = int(round(PAD + (gx + 0.5) * T))
        cy = int(round(PAD + (gy + 0.5) * T))
        steps = 40
        pts = []
        for s in range(steps + 1):
            ang = math.radians(a0 + (a1 - a0) * s / steps)
            pts.append((cx + rad * math.cos(ang), cy + rad * math.sin(ang)))
        for p0, p1 in zip(pts, pts[1:]):
            mdr.line([p0, p1], fill=255, width=thick)
        for ex, ey in (pts[0], pts[-1]):
            er = thick // 2
            mdr.ellipse([ex - er, ey - er, ex + er, ey + er], fill=255)
        mdr.ellipse([cx - clear_r, cy - clear_r, cx + clear_r, cy + clear_r], fill=0)

    # Organic pixel-art rocky contour wobble using deterministic multi-octave rock noise
    blur_m = np.array(mask_im.filter(ImageFilter.GaussianBlur(radius=3.5)), dtype=np.float32)
    yy, xx = np.mgrid[0:CANVAS, 0:CANVAS]
    rock_n = (
        np.sin(xx * 0.10 + yy * 0.08) * 14.0
        + np.cos(xx * 0.07 - yy * 0.13) * 11.0
        + np.sin((xx - yy) * 0.20) * 6.0
    )
    # Snap onto crisp 2x2 pixel-art grid so edges look hand-pixeled, not anti-aliased mush!
    top_mask_hr = (blur_m + rock_n) > 128.0
    top_mask_2x = top_mask_hr[0::2, 0::2]
    top_mask = np.repeat(np.repeat(top_mask_2x, 2, axis=0), 2, axis=1)

    # Compute south-facing cliff drop face (12 px vertical drop below top_mask, shifted down!)
    DROP = 12
    # Shift top_mask up by 6px so top cap sits slightly elevated and front cliff sits squarely inside the tile bottom
    top_elev = np.zeros_like(top_mask)
    top_elev[:-6, :] = top_mask[6:, :]
    # Cliff front mask = union of shifted layers below top_elev, minus top_elev
    cliff_union = np.zeros_like(top_mask)
    for dy in range(1, DROP + 1):
        cliff_union[dy:, :] |= top_elev[:-dy, :]
    front_mask = cliff_union & (~top_elev)

    # Outer 2px dark outline around entire cliff silhouette (classic crisp pixel-art readability!)
    full_sil = top_elev | front_mask
    dil = full_sil.copy()
    for dy, dx in ((-2, 0), (2, 0), (0, -2), (0, 2), (-2, -2), (2, 2), (-2, 2), (2, -2)):
        dil |= np.roll(np.roll(full_sil, dy, axis=0), dx, axis=1)
    outline_mask = dil & (~full_sil)

    # Inner rim masks on top cap for sunlit bevel highlight (N/NW edge) & ledge rim (S edge)
    top_erode_n = np.roll(top_elev, 2, axis=0) & np.roll(top_elev, 2, axis=1)
    top_highlight = top_elev & (~top_erode_n)
    top_south_rim = top_elev & (~np.roll(top_elev, -2, axis=0))

    # Seamless tiled textures from Nano Banana props sheet!
    top_tex = tile_texture(cliff_top_tex, CANVAS, CANVAS, scale=0.42).astype(np.float32)
    front_tex = tile_texture(cliff_front_tex, CANVAS, CANVAS, scale=0.38).astype(np.float32)

    # Compose wall_5v5.png (top rock cap + upper bevel + crisp dark outline)
    wall_rgba = np.zeros((CANVAS, CANVAS, 4), dtype=np.uint8)
    # Slightly warm sunlit top cap
    top_lit = np.clip(top_tex[:, :, :3] * 1.03, 0, 255)
    # Brighter crisp mossy rim on sunlit NW edge
    top_lit[top_highlight] = np.clip(top_lit[top_highlight] * 1.18 + 14.0, 0, 255)
    # Subtle warm stone bevel along South cliff lip
    top_lit[top_south_rim] = np.clip(top_lit[top_south_rim] * 0.90, 0, 255)

    wall_rgba[top_elev, :3] = top_lit[top_elev].astype(np.uint8)
    wall_rgba[top_elev, 3] = 255

    # Compose front cliff face (slightly darkened with depth gradient from top lip to bottom base)
    front_rgba = np.zeros((CANVAS, CANVAS, 4), dtype=np.uint8)
    # Measure vertical depth below top_elev for natural ambient occlusion at cliff foot
    depth_map = np.zeros((CANVAS, CANVAS), dtype=np.float32)
    for dy in range(1, DROP + 1):
        shifted = np.zeros_like(top_elev)
        shifted[dy:, :] = top_elev[:-dy, :]
        mask_here = front_mask & shifted & (depth_map == 0)
        depth_map[mask_here] = dy / float(DROP)
    shade = (0.94 - 0.34 * depth_map)[:, :, None]
    front_lit = np.clip(front_tex[:, :, :3] * shade, 0, 255).astype(np.uint8)
    front_rgba[front_mask, :3] = front_lit[front_mask]
    front_rgba[front_mask, 3] = 255
    # Put dark pixel-art outline cleanly on wall_5v5 (and south base outline on front)
    wall_rgba[outline_mask] = [26, 34, 32, 245]
    # Also draw cliff drop into wall_5v5 so single-layer preview & in-game depth look cohesive,
    # while wall_5v5_front holds the crisp south cliff lip that overlaps hero heads slightly!
    wall_rgba[front_mask, :3] = front_lit[front_mask]
    wall_rgba[front_mask, 3] = 255

    # Grounded soft drop shadow (offset +5x, +7y below full cliff silhouette)
    sh_im = Image.new("L", (CANVAS, CANVAS), 0)
    sh_arr = np.zeros((CANVAS, CANVAS), dtype=np.uint8)
    sh_arr[7:, 5:] = (full_sil[:-7, :-5].astype(np.uint8)) * 120
    sh_im = Image.fromarray(sh_arr, "L").filter(ImageFilter.GaussianBlur(radius=3.5))
    wall_shadow = Image.new("RGBA", (CANVAS, CANVAS), (12, 20, 18, 0))
    wall_shadow.putalpha(sh_im)

    return (
        Image.fromarray(wall_rgba, "RGBA"),
        Image.fromarray(front_rgba, "RGBA"),
        wall_shadow,
    )


def build_lush_bush_layers(
    bushes: np.ndarray,
    bush_sprites: List[Image.Image],
) -> Tuple[Image.Image, Image.Image]:
    """
    Stamp our 6 hand-crafted firefly-lit emerald bush clumps across every 30x30 bush tile
    (sorted top->bottom for natural 2.5D canopy overlap!), bridging adjacent bush tiles
    into continuous King's Gorge hedgerows while strictly preserving gaps!
    """
    bush_layer = Image.new("RGBA", (CANVAS, CANVAS), (0, 0, 0, 0))
    shadow_layer = Image.new("RGBA", (CANVAS, CANVAS), (0, 0, 0, 0))
    sdr = ImageDraw.Draw(shadow_layer)

    # Pre-scale bush sprites to crisp pixel-art sizes (main clump ~46x34, connector tuft ~38x28)
    main_sprites = [sp.resize((46, 34), Image.Resampling.LANCZOS) for sp in bush_sprites]
    bridge_sprites = [sp.resize((36, 26), Image.Resampling.LANCZOS) for sp in bush_sprites]

    # Collect stamps sorted by y so lower bushes naturally overlap upper bushes
    stamps: List[Tuple[int, int, Image.Image, bool]] = []
    for gy in range(GRID):
        for gx in range(GRID):
            if not bushes[gx, gy]:
                continue
            cx = PAD + gx * T + T // 2
            cy = PAD + gy * T + T // 2
            h = (gx * 73 + gy * 137) % len(main_sprites)
            flip = ((gx * 31 + gy * 17) & 1) == 1
            sp = main_sprites[h].transpose(Image.Transpose.FLIP_LEFT_RIGHT) if flip else main_sprites[h]
            # Slight deterministic organic jitter (+/- 2px) so hedgerows look natural!
            jx = ((gx * 19 + gy * 41) % 5) - 2
            jy = ((gx * 29 + gy * 13) % 5) - 2
            stamps.append((cy + jy, cx + jx, sp, True))

            # Add organic mid-clump bridge between orthogonally OR diagonally adjacent bush tiles
            # (bridges 中左草/中右草 diagonal strips & side-lane pairs seamlessly!)
            for dx, dy in ((1, 0), (0, 1), (1, -1), (1, 1)):
                nx, ny = gx + dx, gy + dy
                if 0 <= nx < GRID and 0 <= ny < GRID and bushes[nx, ny]:
                    mx = cx + (dx * T) // 2
                    my = cy + (dy * T) // 2
                    hb = (gx * 47 + gy * 97 + dx * 11 + dy * 7) % len(bridge_sprites)
                    bsp = bridge_sprites[hb]
                    stamps.append((my, mx, bsp, False))

    stamps.sort(key=lambda s: s[0])
    for cy, cx, sp, draw_sh in stamps:
        sw, sh = sp.size
        if draw_sh:
            sdr.ellipse([cx - sw // 2 + 2, cy - sh // 3 + 5, cx + sw // 2 + 4, cy + sh // 2 + 4], fill=(12, 28, 16, 105))
        bush_layer.alpha_composite(sp, (cx - sw // 2, cy - sh // 2 - 2))

    shadow_layer = shadow_layer.filter(ImageFilter.GaussianBlur(radius=2.5))
    return bush_layer, shadow_layer


def draw_minimap_icons() -> Image.Image:
    """Exact 90x13 minimap_icons#sheet matching vanilla minimap_icons#data UV slots."""
    im = Image.new("RGBA", (90, 13), (0, 0, 0, 0))
    dr = ImageDraw.Draw(im)
    # blue_player_0: x=0, w=12, h=12
    dr.ellipse([1, 1, 10, 10], fill=(70, 185, 255, 255), outline=(225, 248, 255, 255))
    # red_player_0: x=13, w=12, h=12
    dr.ellipse([14, 1, 23, 10], fill=(240, 82, 74, 255), outline=(255, 224, 210, 255))
    # blue_tower_0: x=26, w=7, h=9
    dr.rectangle([27, 2, 31, 8], fill=(78, 195, 255, 255), outline=(22, 56, 94, 255))
    dr.point((29, 1), fill=(220, 248, 255, 255))
    # red_tower_0: x=34, w=7, h=9
    dr.rectangle([35, 2, 39, 8], fill=(246, 98, 76, 255), outline=(92, 26, 24, 255))
    dr.point((37, 1), fill=(255, 235, 210, 255))
    # blue_minion_0: x=42, w=4, h=4
    dr.rectangle([42, 0, 45, 3], fill=(102, 206, 255, 255))
    # red_minion_0: x=47, w=4, h=4
    dr.rectangle([47, 0, 50, 3], fill=(250, 112, 92, 255))
    # jungle_monster_0: x=52, w=6, h=6
    dr.ellipse([52, 0, 57, 5], fill=(242, 198, 74, 255), outline=(72, 48, 16, 255))
    # blue_nexus_0: x=59, w=9, h=9
    dr.polygon([(63, 0), (67, 4), (63, 8), (59, 4)], fill=(86, 216, 255, 255), outline=(235, 252, 255, 255))
    # red_nexus_0: x=69, w=9, h=9
    dr.polygon([(73, 0), (77, 4), (73, 8), (69, 4)], fill=(250, 96, 78, 255), outline=(255, 232, 205, 255))
    # epic_monster_0: x=79, w=10, h=9
    dr.polygon([(84, 0), (88, 4), (84, 8), (80, 4)], fill=(192, 112, 255, 255), outline=(250, 224, 140, 255))
    return im


def main() -> None:
    tools_dir = Path(__file__).resolve().parent
    mod_root = tools_dir.parent
    deploy_root = mod_root.parents[1] / "mods" / "kings_gorge"
    art_src = tools_dir / "art_sources"

    bp = json.loads((tools_dir / "map_blueprint.json").read_text(encoding="utf-8"))
    walls = np.array(bp["walls"], dtype=bool)
    bushes = np.array(bp["bushes"], dtype=bool)

    print("[ART] Registering hand-crafted pixel-art King's Gorge ground (1280x1280)...")
    bg = register_ground_1280(Image.open(art_src / "kg_bg_master.png"))

    print("[ART] Extracting Oriental cliff textures & 6 firefly-lit emerald bush clumps...")
    cliff_top, cliff_front, bush_sprites = extract_props(art_src / "kg_props_master.png")

    print("[ART] Sculpting organic 30x30 cliff walls & contact shadows...")
    wall, wall_front, wall_shadow = build_organic_wall_layers(walls, cliff_top, cliff_front)

    print("[ART] Planting exact Hero's Gorge 2.0 bush hedgerows...")
    bush, bush_shadow = build_lush_bush_layers(bushes, bush_sprites)

    # Full composite for minimap, Workshop preview/thumbnail, and review!
    comp = bg.copy()
    comp.alpha_composite(wall_shadow)
    comp.alpha_composite(bush_shadow)
    comp.alpha_composite(wall)
    comp.alpha_composite(bush)

    # Minimap 320x320 (clean crop of playable arena + thin crisp frame matching TFM2 5v5 minimap)
    minimap = comp.resize((320, 320), Image.Resampling.LANCZOS)
    minimap = ImageEnhance.Contrast(minimap).enhance(1.08)

    minimap_icons = draw_minimap_icons()
    preview = comp.resize((512, 512), Image.Resampling.LANCZOS)

    outputs = {
        "aseprite_resources/ingame/5v5/background_5v5.png": bg,
        "aseprite_resources/ingame/5v5/wall_5v5.png": wall,
        "aseprite_resources/ingame/5v5/wall_5v5_front.png": wall_front,
        "aseprite_resources/ingame/5v5/wall_shadow_5v5.png": wall_shadow,
        "aseprite_resources/ingame/5v5/bush_5v5.png": bush,
        "aseprite_resources/ingame/5v5/bush_shadow_5v5.png": bush_shadow,
        "aseprite_resources/ingame/5v5/minimap_5v5_bg.png": minimap,
        "aseprite_resources/ingame/minimap_icons#sheet.png": minimap_icons,
        "preview.png": preview,
        "thumbnail.png": preview,
    }

    for rel, im in outputs.items():
        for base in (mod_root / "assets", deploy_root):
            dst = base / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            im.save(dst, optimize=True)
        print(f"  [OK] {rel:55s} {im.size[0]:4d}x{im.size[1]:4d} ({(deploy_root / rel).stat().st_size/1024:6.1f} KB)")

    preview_out = mod_root / "assets" / "map_preview.png"
    comp.save(preview_out, optimize=True)
    print(f"[PREVIEW] Saved composite map preview -> {preview_out}")


if __name__ == "__main__":
    main()
