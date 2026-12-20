#!/usr/bin/env python3
"""
King's Gorge (王者峡谷) Articulated 1x Pixel-Art Animator, Honor of Kings VFX & Original SFX.

Transforms all 31 approved Honor of Kings pixel-art masters from tools/art_sources/ into
fluid multi-pose articulated animations (leg strides, weapon swings, magma club slams, wing
flaps, bounding pounces, cannon recoils, water-ring vortices) with authentic Honor of Kings
combat VFX (sword slashes, arcane circles, magma shockwaves, frost claws, Tyrant 227x225
thunderclap rings, Overlord 51x41 abyssal water-geyser knock-ups, tower energy comets) while
matching every exact 0.8.0 per-frame bounding box, duration, and staying strictly < 50 MiB VRAM.
"""

from __future__ import annotations

import argparse
import json
import math
import wave
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFilter


# ==================== SHEET PACKER ====================

def pack_fanim(
    anims: Dict[str, List[Tuple[float, Image.Image]]]
) -> Tuple[Image.Image, dict]:
    """2D shelf-pack variable-size animation frames tightly to minimize RGBA VRAM (< 50 MiB)."""
    items: List[Tuple[str, int, float, Image.Image]] = []
    for tag, frame_specs in anims.items():
        for idx, (dur, fr) in enumerate(frame_specs):
            items.append((tag, idx, dur, fr))

    if not items:
        return Image.new("RGBA", (1, 1), (0, 0, 0, 0)), {"anims": {}}

    # Sort descending by height then width for optimal shelf utilization
    order = sorted(range(len(items)), key=lambda i: (-items[i][3].height, -items[i][3].width))
    max_fw = max(items[i][3].width + 1 for i in order)
    total_area = sum((items[i][3].width + 1) * (items[i][3].height + 1) for i in order)
    sum_w = sum(items[i][3].width + 1 for i in order)

    def try_pack(limit_w: int):
        x, y, row_h, used_w = 0, 0, 0, 0
        pos: Dict[int, Tuple[int, int]] = {}
        for idx in order:
            fw, fh = items[idx][3].width + 1, items[idx][3].height + 1
            if x > 0 and x + fw > limit_w:
                y += row_h
                x = 0
                row_h = 0
            pos[idx] = (x, y)
            x += fw
            used_w = max(used_w, x)
            row_h = max(row_h, fh)
        total_h = max(1, y + row_h)
        return max(1, used_w), total_h, pos

    # Evaluate candidate widths and pick minimum W * H bounding atlas
    sqrt_a = int(math.sqrt(total_area))
    cands = sorted(set(
        [max_fw, sum_w]
        + [max(max_fw, int(sqrt_a * mult)) for mult in (0.75, 0.9, 1.0, 1.15, 1.3, 1.5, 1.8, 2.2, 2.8)]
    ))
    best = None
    for cw in cands:
        w, h, pos = try_pack(cw)
        if best is None or (w * h) < (best[0] * best[1]):
            best = (w, h, pos)

    assert best is not None
    atlas_w, atlas_h, positions = best
    sheet = Image.new("RGBA", (atlas_w, atlas_h), (0, 0, 0, 0))
    fanim_anims: Dict[str, dict] = {tag: {"frames": [None] * len(frame_specs)} for tag, frame_specs in anims.items()}
    for i, (tag, idx, dur, fr) in enumerate(items):
        px, py = positions[i]
        sheet.paste(fr, (px, py))
        fanim_anims[tag]["frames"][idx] = {
            "duration": round(dur, 4),
            "data": {"x": float(px), "y": float(py), "w": float(fr.width), "h": float(fr.height)},
        }
    return sheet, {"anims": fanim_anims}


# ==================== ART MASTER LOADER & SLICER ====================

def purge_stray_magenta(im: Image.Image) -> Image.Image:
    arr = np.array(im.convert("RGBA"), dtype=np.int16)
    r, g, b, a = arr[:, :, 0], arr[:, :, 1], arr[:, :, 2], arr[:, :, 3]
    pure_mag = (a > 64) & (r > 215) & (b > 205) & (g < 55) & (np.abs(r - b) < 35)
    if pure_mag.any():
        arr[pure_mag, 3] = 0
    return Image.fromarray(arr.astype(np.uint8), "RGBA")


def find_bands(counts: np.ndarray, expected: int, min_span: int = 20) -> List[Tuple[int, int]]:
    bands: List[Tuple[int, int]] = []
    in_b = False
    start = 0
    for i, v in enumerate(counts):
        if v > 2 and not in_b:
            start = i
            in_b = True
        elif v <= 2 and in_b:
            if i - start >= min_span:
                bands.append((start, i))
            in_b = False
    if in_b and len(counts) - start >= min_span:
        bands.append((start, len(counts)))
    if len(bands) != expected:
        step = len(counts) // expected
        return [(i * step, (i + 1) * step if i < expected - 1 else len(counts)) for i in range(expected)]
    return bands


def slice_grid_sheet(path: Path, cols: int, rows: int) -> List[List[Image.Image]]:
    im = purge_stray_magenta(Image.open(path).convert("RGBA"))
    a = np.array(im)[:, :, 3] > 64
    rb = find_bands(a.sum(axis=1), rows)
    cb = find_bands(a.sum(axis=0), cols)
    grid: List[List[Image.Image]] = []
    for y0, y1 in rb:
        row_imgs: List[Image.Image] = []
        for x0, x1 in cb:
            cell = im.crop((x0, y0, x1, y1))
            bb = cell.getbbox()
            row_imgs.append(cell.crop(bb) if bb else cell)
        grid.append(row_imgs)
    return grid


def load_single_master(path: Path) -> Image.Image:
    im = purge_stray_magenta(Image.open(path).convert("RGBA"))
    bb = im.getbbox()
    return im.crop(bb) if bb else im


def load_all_art_masters(art_dir: Path) -> Dict[str, Image.Image]:
    s2 = slice_grid_sheet(art_dir / "batch2_structures_clean.png", cols=2, rows=2)
    s3a = slice_grid_sheet(art_dir / "batch3a_minions_clean.png", cols=2, rows=4)
    s3b = slice_grid_sheet(art_dir / "batch3b_elite_clean.png", cols=2, rows=3)
    s4a = slice_grid_sheet(art_dir / "batch4a_buffs_clean.png", cols=2, rows=2)
    s4b = slice_grid_sheet(art_dir / "batch4b_jungle_clean.png", cols=2, rows=2)
    s5t = slice_grid_sheet(art_dir / "batch5_tyrant_clean.png", cols=2, rows=1)
    s5o = slice_grid_sheet(art_dir / "batch5_overlord_clean.png", cols=2, rows=1)
    storm = load_single_master(art_dir / "batch5_storm_dragon_clean.png")

    return {
        "tower_blue": s2[0][0],
        "tower_red": s2[0][1],
        "nexus_blue": s2[1][0],
        "nexus_red": s2[1][1],
        "minion_melee_blue": s3a[0][0],
        "minion_melee_red": s3a[0][1],
        "minion_range_blue": s3a[1][0],
        "minion_range_red": s3a[1][1],
        "minion_ballista_blue": s3a[2][0],
        "minion_ballista_red": s3a[2][1],
        "minion_cannon_blue": s3a[3][0],
        "minion_cannon_red": s3a[3][1],
        "minion_super_blue": s3b[0][0],
        "minion_super_red": s3b[0][1],
        "minion_vanguard_blue": s3b[1][0],
        "minion_vanguard_red": s3b[1][1],
        "minion_storm_vanguard_blue": s3b[2][0],
        "minion_storm_vanguard_red": s3b[2][1],
        "red_buff": s4a[0][0],
        "blue_buff": s4a[0][1],
        "lizard": s4a[1][0],
        "wolf": s4a[1][1],
        "boar": s4b[0][0],
        "bird": s4b[0][1],
        "space_spirit": s4b[1][0],
        "red_falcon": s4b[1][1],
        "tyrant": s5t[0][0],
        "shadow_tyrant": s5t[0][1],
        "overlord": s5o[0][0],
        "shadow_overlord": s5o[0][1],
        "storm_dragon": storm,
    }


# ==================== HIGH-RES ARTICULATED DEFORMATION RIGS ====================

def deform_articulated(
    master: Image.Image,
    rig: str,
    phase: float,
    state: str,
    idx: int,
    total: int,
    dir_sign: int = 1,
) -> Image.Image:
    """
    Perform genuine multi-zone articulated pose deformation on the high-res master BEFORE
    downscaling to 1x, giving every unit lively limb strides, wing flaps, body lean,
    weapon swings, spine gallops, or recoil kicks!
    """
    # Work at compact 160px working resolution for ultra-fast & crisp high-res warping
    mw, mh = master.size
    work_scale = min(1.0, 160.0 / max(mw, mh))
    ww = max(24, int(round(mw * work_scale)))
    wh = max(24, int(round(mh * work_scale)))
    base = master.resize((ww, wh), Image.Resampling.LANCZOS)

    # Pad generously so limb swings, wing flaps, and tilts never clip
    pad = max(24, int(max(ww, wh) * 0.28))
    cw, ch = ww + pad * 2, wh + pad * 2
    src = np.zeros((ch, cw, 4), dtype=np.uint8)
    src[pad:pad + wh, pad:pad + ww] = np.array(base)

    yy, xx = np.mgrid[0:ch, 0:cw].astype(np.float32)
    # Normalized coordinates inside sprite bbox: u in [-1, 1] (left..right), v in [0, 1] (top..bottom)
    cx = cw * 0.5
    u = (xx - cx) / (ww * 0.5)
    v = (yy - pad) / float(wh)

    # Source sampling coords (inverse warp: dst(xx,yy) samples src(sx, sy))
    sx = xx.copy()
    sy = yy.copy()

    w_sin = math.sin(phase * math.tau)
    w_cos = math.cos(phase * math.tau)
    t_att = idx / max(1, total - 1) if state.startswith("attack") else 0.0

    # Helper: apply global rotation around foot/center pivot
    def apply_rot(angle_deg: float, pivot_v: float = 0.85):
        nonlocal sx, sy
        if abs(angle_deg) < 0.1:
            return
        rad = math.radians(-angle_deg)  # inverse map
        c, s = math.cos(rad), math.sin(rad)
        py = pad + wh * pivot_v
        dx0 = sx - cx
        dy0 = sy - py
        sx = cx + dx0 * c - dy0 * s
        sy = py + dx0 * s + dy0 * c

    if rig == "biped":
        # Humanoid / Buff Golem / Minion / Super / Vanguard:
        # Upper torso leans & twists, weapon side swings, bottom legs stride wide in opposite phase!
        if state == "idle":
            # Organic chest breathing & gentle shoulder sway (feet stay planted at v=1!)
            upper = np.clip(1.0 - v, 0.0, 1.0)
            sy -= upper * (wh * 0.045 * w_sin)
            sx -= upper * (ww * 0.03 * w_cos)
        elif state == "run":
            # Forward hustle lean + dramatic alternating leg scissors + arm pump!
            apply_rot(dir_sign * (7.5 + 5.5 * w_sin), pivot_v=0.88)
            # Lower 35% legs scissor horizontally: left half vs right half alternate!
            leg_mask = np.clip((v - 0.62) / 0.30, 0.0, 1.0)
            left_side = np.clip(-u, 0.0, 1.0)
            right_side = np.clip(u, 0.0, 1.0)
            stride_px = ww * 0.14
            sx -= leg_mask * (left_side * stride_px * w_sin - right_side * stride_px * w_sin)
            # Stepping foot lifts cleanly upward!
            sy += leg_mask * (left_side * max(0.0, w_sin) + right_side * max(0.0, -w_sin)) * (wh * 0.11)
            # Upper torso bobs & weapon side pumps
            upper = np.clip(1.0 - v * 1.4, 0.0, 1.0)
            sy += upper * (wh * 0.06 * abs(w_sin))
        elif state.startswith("attack"):
            # Pronounced windup -> explosive lunge & downward weapon cleave -> recoil!
            if idx == 0:
                apply_rot(-dir_sign * 11.0, pivot_v=0.86)
                arm_zone = np.clip(1.0 - v * 1.25, 0.0, 1.0) * np.clip(u * dir_sign + 0.4, 0.0, 1.0)
                sy += arm_zone * (wh * 0.14)
            elif idx == 1 and total >= 5:
                apply_rot(-dir_sign * 15.0, pivot_v=0.86)
                arm_zone = np.clip(1.0 - v * 1.15, 0.0, 1.0)
                sy += arm_zone * (wh * 0.16)
                sx += dir_sign * arm_zone * (ww * 0.06)
            elif idx <= max(1, total - 2):
                # SMASH FORWARD (progressively peaking then following through!)
                ang = 15.0 if idx == max(1, total - 3) else 11.0
                apply_rot(dir_sign * ang, pivot_v=0.84)
                front = np.clip(u * dir_sign + 0.5, 0.0, 1.0) * np.clip(1.1 - v, 0.0, 1.0)
                sx -= dir_sign * front * (ww * 0.13)
                sy -= front * (wh * 0.08)
            else:
                apply_rot(dir_sign * 5.0, pivot_v=0.86)
        elif state == "dead":
            t = (idx + 1) / max(1, total)
            apply_rot(-dir_sign * (15.0 + t * 62.0), pivot_v=0.90)

    elif rig == "mage":
        # Ranged Mage Minion: stays upright & nimble; lifts staff high to conjure arcane orb, then thrusts forward!
        if state == "idle":
            upper = np.clip(1.0 - v, 0.0, 1.0)
            sy -= upper * (wh * 0.04 * w_sin)
        elif state == "run":
            apply_rot(dir_sign * (5.0 + 4.5 * w_sin), pivot_v=0.88)
            leg_mask = np.clip((v - 0.65) / 0.30, 0.0, 1.0)
            sx -= leg_mask * (np.clip(-u, 0.0, 1.0) - np.clip(u, 0.0, 1.0)) * (ww * 0.14 * w_sin)
            sy += leg_mask * (wh * 0.08 * abs(w_sin))
        elif state.startswith("attack"):
            if idx == 0:
                apply_rot(-dir_sign * 6.0, pivot_v=0.88)
            elif idx == 1:
                # Raise staff high & conjure!
                apply_rot(-dir_sign * 9.0, pivot_v=0.88)
                sy += np.clip(0.75 - v, 0.0, 1.0) * (wh * 0.12)
            elif idx == 2:
                # Thrust staff forward to launch glowing magic bolt!
                apply_rot(dir_sign * 8.0, pivot_v=0.86)
                sx -= dir_sign * np.clip(0.85 - v, 0.0, 1.0) * (ww * 0.10)
            else:
                apply_rot(dir_sign * 3.0, pivot_v=0.88)
        elif state == "dead":
            t = (idx + 1) / max(1, total)
            apply_rot(-dir_sign * (14.0 + t * 58.0), pivot_v=0.90)

    elif rig == "quadruped":
        # Wolf/Cheetah, Boar, Lizard, Tyrant:
        # Real galloping spine wave, paw bounding, roaring rear-up & pounce!
        if state == "idle":
            front = np.clip(0.5 - u * 0.5, 0.0, 1.0)
            tail = np.clip(u * 0.6, 0.0, 1.0)
            sy -= front * (wh * 0.04 * w_sin)
            sy -= tail * (wh * 0.06 * w_cos)
        elif state == "run":
            # Bounding gallop: front lifts while back pushes, spine flexes in S-wave!
            wave = np.sin(phase * math.tau + u * 2.2)
            sy -= wave * (wh * 0.085)
            # Paws scissor wide horizontally on lower 40%
            paw = np.clip((v - 0.58) / 0.35, 0.0, 1.0)
            sx -= paw * np.sign(u) * (ww * 0.15 * w_sin)
            apply_rot(dir_sign * (6.5 * w_cos), pivot_v=0.70)
        elif state.startswith("attack"):
            if idx == 0:
                # Coil & rear up high!
                apply_rot(-dir_sign * 16.0, pivot_v=0.80)
                sy += np.clip(1.0 - v, 0.0, 1.0) * (wh * 0.08)
            elif idx == 1 and total >= 5:
                # Peak roar / leap launch!
                apply_rot(-dir_sign * 10.0, pivot_v=0.75)
                sy += wh * 0.10
            elif idx <= max(1, total - 2):
                # Explosive forward pounce / slam!
                apply_rot(dir_sign * 14.0, pivot_v=0.75)
                sx -= dir_sign * np.clip(1.0 - v * 0.7, 0.0, 1.0) * (ww * 0.14)
                sy -= np.clip(v, 0.0, 1.0) * (wh * 0.05)
            else:
                apply_rot(dir_sign * 4.0, pivot_v=0.80)
        elif state == "dead":
            t = (idx + 1) / max(1, total)
            apply_rot(-dir_sign * (12.0 + t * 55.0), pivot_v=0.88)

    elif rig == "winged":
        # Firebird, Red Falcon, Storm Vanguard:
        # REAL WING-FLAPPING HINGE! Outer wing tips curve up on upstroke & sweep down on downstroke!
        wing_dist = np.clip(np.abs(u) - 0.18, 0.0, 1.2)
        if state in ("idle", "run"):
            flap = w_sin if state == "idle" else math.sin(phase * math.tau * 2.0)
            # Outer wings arc strongly upward/downward relative to body!
            sy += (wing_dist ** 1.35) * (wh * 0.28 * flap)
            # Slight inward wing fold at extreme flap
            sx += np.sign(u) * (wing_dist) * (ww * 0.08 * abs(flap))
            # Center torso counter-bobs gently opposite the wings!
            sy -= (1.0 - np.clip(wing_dist, 0.0, 1.0)) * (wh * 0.07 * flap)
            if state == "run":
                apply_rot(dir_sign * (6.0 + 4.0 * w_cos), pivot_v=0.55)
        elif state.startswith("attack"):
            if idx == 0:
                # Spread wings HIGH up before dive!
                sy += (wing_dist ** 1.25) * (wh * 0.34)
                apply_rot(-dir_sign * 12.0, pivot_v=0.55)
            elif idx <= max(1, total - 2):
                # Fierce downward wing-gust & forward swoop!
                sy -= (wing_dist ** 1.25) * (wh * 0.30)
                apply_rot(dir_sign * 15.0, pivot_v=0.55)
                sx -= dir_sign * (ww * 0.08)
            else:
                sy += (wing_dist ** 1.25) * (wh * 0.10)
        elif state == "dead":
            t = (idx + 1) / max(1, total)
            sy -= (wing_dist ** 1.2) * (wh * 0.25 * t)
            apply_rot(dir_sign * (t * 68.0), pivot_v=0.60)

    elif rig == "siege":
        # Ballista & Dragon Cannon: rolling bounce + sharp firing recoil kickback!
        if state == "idle":
            sy -= np.clip(1.0 - v, 0.0, 1.0) * (wh * 0.025 * w_sin)
        elif state == "run":
            # Cobblestone rumble bounce + subtle wheel wobble
            sy += wh * 0.045 * abs(w_sin)
            apply_rot(3.5 * w_sin, pivot_v=0.88)
        elif state.startswith("attack"):
            if idx == 0:
                # Aim barrel / pull crossbow string back
                apply_rot(-dir_sign * 7.0, pivot_v=0.82)
            elif idx == 1:
                # BOOM! Sharp recoil tilt & kickback!
                apply_rot(-dir_sign * 14.0, pivot_v=0.85)
                sx += dir_sign * (ww * 0.12)
            elif idx == 2:
                apply_rot(-dir_sign * 7.0, pivot_v=0.85)
                sx += dir_sign * (ww * 0.06)
        elif state == "dead":
            t = (idx + 1) / max(1, total)
            apply_rot(-dir_sign * (t * 48.0), pivot_v=0.88)

    elif rig == "water_titan":
        # Overlord / Shadow Overlord rising waist-up from swirling blue whirlpool!
        crest = np.clip(0.55 - v, 0.0, 1.0)
        arms = np.clip(np.abs(u) - 0.30, 0.0, 1.0) * np.clip(v - 0.25, 0.0, 1.0) * np.clip(0.92 - v, 0.0, 1.0)
        if state in ("idle", "base"):
            if state == "idle":
                sy -= (1.0 - np.clip(v - 0.72, 0.0, 1.0) * 3.0) * (wh * 0.045 * w_sin)
                sx -= crest * (ww * 0.055 * w_cos)
                sy -= arms * (wh * 0.08 * w_sin)
        elif state.startswith("attack"):
            if idx == 0:
                # Draw back & rise menacingly!
                apply_rot(-dir_sign * 8.0, pivot_v=0.85)
                sy += arms * (wh * 0.14)
            elif idx == 1:
                # Peak tower height — claws raised high!
                apply_rot(-dir_sign * 12.0, pivot_v=0.85)
                sy += np.clip(0.85 - v, 0.0, 1.0) * (wh * 0.12)
                sy += arms * (wh * 0.20)
            elif idx == 2:
                # Mid-swing smash!
                apply_rot(dir_sign * 10.0, pivot_v=0.85)
                sy -= arms * (wh * 0.18)
                sx -= dir_sign * arms * (ww * 0.12)
            elif idx == 3:
                # Full crushing slam into water!
                apply_rot(dir_sign * 14.0, pivot_v=0.85)
                sy -= np.clip(0.85 - v, 0.0, 1.0) * (wh * 0.10)
            else:
                apply_rot(dir_sign * 5.0, pivot_v=0.85)
        elif state == "dead":
            t = (idx + 1) / max(1, total)
            # Sinks back down into the whirlpool
            sy -= (wh * 0.42 * t)
            apply_rot(-dir_sign * (t * 20.0), pivot_v=0.90)

    elif rig == "spirit":
        # Space Sprite: liquid flame flicker & floating hover
        flame_top = np.clip(0.68 - v, 0.0, 1.0)
        sx -= flame_top * (ww * 0.12 * np.sin(phase * math.tau + v * 5.0))
        if state in ("idle", "run"):
            sy -= wh * 0.07 * w_sin
            if state == "run":
                apply_rot(dir_sign * 9.0, pivot_v=0.70)
        elif state.startswith("attack"):
            if idx == 0:
                sy += wh * 0.08
            elif idx <= max(1, total - 2):
                apply_rot(dir_sign * 14.0, pivot_v=0.75)
                sx -= dir_sign * flame_top * (ww * 0.16)
        elif state == "dead":
            t = (idx + 1) / max(1, total)
            sy -= wh * 0.18 * t

    # Bilinear resample from padded source array (fast pure-NumPy, crisp premultiplied alpha!)
    src_f = src.astype(np.float32)
    src_a = src_f[:, :, 3:4] / 255.0
    src_pre = np.concatenate([src_f[:, :, :3] * src_a, src_f[:, :, 3:4]], axis=2)

    x0 = np.floor(sx).astype(np.int32)
    y0 = np.floor(sy).astype(np.int32)
    fx = (sx - x0)[:, :, None]
    fy = (sy - y0)[:, :, None]

    valid = (x0 >= 0) & (x0 < cw - 1) & (y0 >= 0) & (y0 < ch - 1)
    x0c = np.clip(x0, 0, cw - 2)
    y0c = np.clip(y0, 0, ch - 2)

    p00 = src_pre[y0c, x0c]
    p10 = src_pre[y0c, x0c + 1]
    p01 = src_pre[y0c + 1, x0c]
    p11 = src_pre[y0c + 1, x0c + 1]

    interp = (
        p00 * (1.0 - fx) * (1.0 - fy)
        + p10 * fx * (1.0 - fy)
        + p01 * (1.0 - fx) * fy
        + p11 * fx * fy
    )
    interp[~valid] = 0.0

    oa = interp[:, :, 3]
    orgb = np.zeros_like(interp[:, :, :3])
    nz = oa > 1.5
    orgb[nz] = np.clip(interp[:, :, :3][nz] * (255.0 / oa[nz, None]), 0.0, 255.0)
    out = np.concatenate([orgb, np.clip(oa, 0.0, 255.0)[:, :, None]], axis=2).astype(np.uint8)
    out_im = Image.fromarray(out, "RGBA")
    bb = out_im.getbbox()
    return out_im.crop(bb) if bb else out_im


# ==================== CRISP 1x PIXEL DOWNSCALER ====================

def crisp_downscale(
    master: Image.Image,
    max_w: int,
    max_h: int,
    alpha_thresh: int = 92,
    sharpen: bool = True,
) -> Image.Image:
    mw, mh = master.size
    base_scale = min(max_w / mw, max_h / mh)
    nw = max(2, min(max_w, int(round(mw * base_scale))))
    nh = max(2, min(max_h, int(round(mh * base_scale))))

    arr = np.array(master, dtype=np.float32)
    alpha = arr[:, :, 3:4] / 255.0
    rgb_pre = arr[:, :, :3] * alpha
    pre_im = Image.fromarray(np.concatenate([rgb_pre, arr[:, :, 3:4]], axis=2).astype(np.uint8), "RGBA")
    resized = pre_im.resize((nw, nh), Image.Resampling.LANCZOS)

    rarr = np.array(resized, dtype=np.float32)
    ra = rarr[:, :, 3]
    out_rgb = np.zeros_like(rarr[:, :, :3])
    nz = ra > 1.0
    out_rgb[nz] = np.clip(rarr[:, :, :3][nz] * (255.0 / ra[nz, None]), 0.0, 255.0)
    out_a = np.where(ra >= alpha_thresh, 255.0, 0.0)

    out_im = Image.fromarray(
        np.concatenate([out_rgb, out_a[:, :, None]], axis=2).astype(np.uint8), "RGBA"
    )
    if sharpen and max(nw, nh) >= 14:
        rgb_only = out_im.convert("RGB").filter(ImageFilter.UnsharpMask(radius=0.7, percent=70, threshold=3))
        r_ch, g_ch, b_ch = rgb_only.split()
        out_im = Image.merge("RGBA", (r_ch, g_ch, b_ch, out_im.split()[3]))
    return out_im


def tint_brighten(
    im: Image.Image,
    brightness: float = 1.0,
    glow_rgb: Optional[Tuple[int, int, int]] = None,
    glow_amt: float = 0.0,
) -> Image.Image:
    arr = np.array(im, dtype=np.float32)
    mask = arr[:, :, 3] > 0
    if brightness != 1.0:
        arr[:, :, :3][mask] = np.clip(arr[:, :, :3][mask] * brightness, 0.0, 255.0)
    if glow_rgb is not None and glow_amt > 0.0:
        gcol = np.array(glow_rgb, dtype=np.float32)
        arr[:, :, :3][mask] = np.clip(arr[:, :, :3][mask] * (1.0 - glow_amt) + gcol * glow_amt, 0.0, 255.0)
    return Image.fromarray(arr.astype(np.uint8), "RGBA")


def draw_soft_shadow(canvas: Image.Image, cx: int, bottom_y: int, rx: int, ry: int, alpha: int = 96) -> None:
    d = ImageDraw.Draw(canvas)
    rx = max(3, rx)
    ry = max(1, ry)
    d.ellipse([cx - rx, bottom_y - ry, cx + rx, bottom_y + ry], fill=(12, 16, 22, alpha))


# ==================== HONOR OF KINGS PIXEL VFX PAINTERS ====================

def draw_crescent_slash(
    canvas: Image.Image,
    cx: int,
    cy: int,
    rx: int,
    ry: int,
    outer_col: Tuple[int, int, int, int],
    core_col: Tuple[int, int, int, int],
    dir_sign: int = 1,
    thickness: int = 3,
    sweep_deg: Tuple[int, int] = (-75, 75),
) -> None:
    """Draw a crisp Honor of Kings curved blade / claw / magma crescent slash arc!"""
    d = ImageDraw.Draw(canvas)
    a0, a1 = sweep_deg
    if dir_sign < 0:
        a0, a1 = 180 - a1, 180 - a0
    d.arc([cx - rx, cy - ry, cx + rx, cy + ry], start=a0, end=a1, fill=outer_col, width=max(2, thickness + 2))
    d.arc([cx - rx + 1, cy - ry + 1, cx + rx - 1, cy + ry - 1], start=a0 + 8, end=a1 - 8, fill=core_col, width=max(1, thickness))


def draw_jagged_lightning(
    d: ImageDraw.ImageDraw,
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    outer_col: Tuple[int, int, int, int],
    core_col: Tuple[int, int, int, int],
    segments: int = 5,
    jitter: float = 5.0,
    seed: int = 1,
    width: int = 2,
) -> None:
    """Draw a sharp Honor of Kings multi-segment lightning bolt."""
    pts = [(x0, y0)]
    dx, dy = x1 - x0, y1 - y0
    length = max(1.0, math.hypot(dx, dy))
    nx, ny = -dy / length, dx / length
    for k in range(1, segments):
        t = k / segments
        sgn = 1.0 if ((k + seed) % 2 == 0) else -1.0
        mag = jitter * (0.55 + 0.45 * math.sin(seed * 3.1 + k * 2.3))
        pts.append((x0 + dx * t + nx * sgn * mag, y0 + dy * t + ny * sgn * mag))
    pts.append((x1, y1))
    d.line(pts, fill=outer_col, width=width + 1)
    d.line(pts, fill=core_col, width=max(1, width - 1))


def draw_spark_burst(
    d: ImageDraw.ImageDraw,
    cx: int,
    cy: int,
    radius: int,
    col1: Tuple[int, int, int, int],
    col2: Tuple[int, int, int, int],
    count: int = 6,
    phase: float = 0.0,
) -> None:
    for k in range(count):
        ang = phase + k * math.tau / count
        x1 = int(round(cx + math.cos(ang) * radius))
        y1 = int(round(cy + math.sin(ang) * radius))
        x0 = int(round(cx + math.cos(ang) * max(1, radius * 0.45)))
        y0 = int(round(cy + math.sin(ang) * max(1, radius * 0.45)))
        d.line([(x0, y0), (x1, y1)], fill=col1, width=1)
        d.point([(x1, y1)], fill=col2)


def draw_minion_projectile_frame(is_blue: bool, step: int) -> Image.Image:
    """Crisp 9x9 Honor of Kings arcane magic bolt with spinning cross-flare & luminous core."""
    im = Image.new("RGBA", (9, 9), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    c_out = (42, 162, 255, 225) if is_blue else (255, 84, 52, 225)
    c_mid = (128, 228, 255, 255) if is_blue else (255, 178, 86, 255)
    c_core = (242, 254, 255, 255) if is_blue else (255, 248, 208, 255)
    c = 4
    r = 3 if step != 1 else 4
    if step % 2 == 0:
        d.polygon([(c, c - r), (c + r, c), (c, c + r), (c - r, c)], fill=c_out)
        d.rectangle([c - 1, c - 1, c + 1, c + 1], fill=c_mid)
    else:
        d.ellipse([c - 3, c - 3, c + 3, c + 3], fill=c_out)
        d.line([(c - 4, c), (c + 4, c)], fill=c_mid)
        d.line([(c, c - 4), (c, c + 4)], fill=c_mid)
    d.point([(c, c), (c - 1, c), (c + 1, c), (c, c - 1), (c, c + 1)], fill=c_core)
    return im


def draw_minion_hit_effect_frame(w: int, h: int, is_blue: bool, step: int) -> Image.Image:
    """Crisp 11x11 -> 15x15 expanding starburst shatter matching Honor of Kings ranged hit."""
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    cx, cy = w // 2, h // 2
    c_out = (58, 192, 255, 240) if is_blue else (255, 108, 62, 240)
    c_core = (238, 254, 255, 255) if is_blue else (255, 246, 196, 255)
    if step == 0:
        d.ellipse([cx - 4, cy - 4, cx + 4, cy + 4], fill=c_out)
        d.polygon([(cx, cy - 5), (cx + 5, cy), (cx, cy + 5), (cx - 5, cy)], fill=c_core)
    elif step == 1:
        d.ellipse([cx - 5, cy - 5, cx + 5, cy + 5], outline=c_out, width=2)
        for dx, dy in [(-5, -5), (5, -5), (-5, 5), (5, 5)]:
            d.line([(cx + dx // 2, cy + dy // 2), (cx + dx, cy + dy)], fill=c_core, width=1)
    else:
        for dx, dy in [(-6, -4), (6, -5), (-5, 6), (6, 5), (0, -6), (0, 6), (-6, 0), (6, 0)]:
            if 0 <= cx + dx < w and 0 <= cy + dy < h:
                d.point([(cx + dx, cy + dy)], fill=c_out)
                if 0 <= cx + dx // 2 < w and 0 <= cy + dy // 2 < h:
                    d.point([(cx + dx // 2, cy + dy // 2)], fill=c_core)
    return im


def draw_tower_projectile_comet(w: int, h: int, is_blue: bool) -> Image.Image:
    """64x21 Honor of Kings luminous energy comet bolt with plasma orb & trailing star sparks."""
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    cy = h // 2
    if is_blue:
        c_tail = (44, 152, 255, 130)
        c_mid = (96, 218, 255, 230)
        c_core = (238, 254, 255, 255)
    else:
        c_tail = (236, 62, 42, 130)
        c_mid = (255, 142, 66, 230)
        c_core = (255, 246, 198, 255)
    # Tapered comet tail
    d.polygon([(4, cy), (w - 14, cy - 7), (w - 4, cy), (w - 14, cy + 7)], fill=c_tail)
    d.polygon([(16, cy), (w - 12, cy - 4), (w - 5, cy), (w - 12, cy + 4)], fill=c_mid)
    # Glowing comet head orb
    d.ellipse([w - 20, cy - 8, w - 2, cy + 8], fill=c_tail)
    d.ellipse([w - 17, cy - 6, w - 4, cy + 6], fill=c_mid)
    d.ellipse([w - 14, cy - 4, w - 7, cy + 4], fill=c_core)
    # Trailing pixel sparks
    for sx, sy in [(8, cy - 3), (14, cy + 4), (22, cy - 5), (30, cy + 5), (36, cy - 6)]:
        d.point([(sx, sy), (sx + 1, sy)], fill=c_core)
    return im


def draw_tower_hit_spark(size: int, is_blue: bool, step: int) -> Image.Image:
    """7x7 -> 19x19 crisp expanding diamond-star crystal impact matching vanilla tower hit."""
    im = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    c = size // 2
    c_out = (72, 206, 255, 240) if is_blue else (255, 118, 62, 240)
    c_core = (242, 254, 255, 255) if is_blue else (255, 248, 206, 255)
    if step == 0:
        d.ellipse([c - 3, c - 3, c + 3, c + 3], fill=c_out)
        d.rectangle([c - 1, c - 1, c + 1, c + 1], fill=c_core)
    elif step == 1:
        d.rectangle([c - 3, c - 3, c + 3, c + 3], outline=c_out, width=2)
        d.rectangle([c - 1, c - 1, c + 1, c + 1], fill=c_core)
    elif step == 2:
        d.polygon([(c, 0), (size - 1, c), (c, size - 1), (0, c)], outline=c_out, width=2)
        d.rectangle([c - 2, c - 2, c + 2, c + 2], fill=c_core)
    elif step == 3:
        d.ellipse([1, 1, size - 2, size - 2], outline=c_out, width=2)
        draw_spark_burst(d, c, c, c - 1, c_out, c_core, count=8, phase=0.4)
    else:
        draw_spark_burst(d, c, c, c - 1, (*c_out[:3], 180), c_core, count=8, phase=0.8)
    return im


def draw_overlord_target_effect(w: int, h: int, step: int) -> Image.Image:
    """
    7-frame (31x41 -> 51x41) Honor of Kings Overlord Knock-up Water Geyser & Abyssal Claw Eruption!
    Replaces vanilla's purple tentacle strike directly beneath hit heroes!
    """
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    cx = w // 2
    by = h - 5

    c_water = (68, 212, 255, 230)
    c_foam = (224, 252, 255, 255)
    c_dark = (88, 34, 152, 245)
    c_vio = (168, 86, 255, 245)
    c_hi = (232, 188, 255, 255)

    if step == 0:
        # Glowing water & violet summoning ring opens on ground
        d.ellipse([cx - 12, by - 5, cx + 12, by + 4], outline=c_water, width=2)
        d.ellipse([cx - 8, by - 3, cx + 8, by + 2], fill=(128, 64, 212, 160))
    elif step == 1:
        # Swirling cerulean water splash + rising purple energy tendrils
        d.ellipse([cx - 15, by - 6, cx + 15, by + 4], outline=c_water, width=2)
        for sx in (-8, 0, 8):
            d.line([(cx + sx, by), (cx + sx * 0.6, by - 16)], fill=c_vio, width=3)
            d.line([(cx + sx, by - 2), (cx + sx * 0.6, by - 14)], fill=c_hi, width=1)
    elif step in (2, 3, 4):
        # HUGE TOWERS OF AMETHYST ABYSSAL CLAWS & BLUE WATER GEYSER ERUPTION!
        peak = 32 if step == 3 else (28 if step == 2 else 30)
        spread = 10 if step == 2 else (14 if step == 3 else 18)
        # Water geyser base ring
        d.ellipse([cx - spread - 3, by - 7, cx + spread + 3, by + 4], fill=(42, 146, 214, 145), outline=c_foam, width=2)
        # 3 curving abyssal dragon-claw spikes bursting skyward
        for k, (ox, tx) in enumerate([(-spread * 0.6, -spread), (0, 0), (spread * 0.6, spread)]):
            pts = [(cx + ox, by), (cx + ox * 1.1, by - peak * 0.55), (cx + tx * 0.8, by - peak)]
            d.line(pts, fill=c_dark, width=6)
            d.line(pts, fill=c_vio, width=4)
            d.line(pts, fill=c_hi, width=1)
        # Central surging water-lightning core
        d.polygon([(cx, by - peak - 3), (cx + 7, by - 4), (cx - 7, by - 4)], fill=(116, 224, 255, 190))
        d.line([(cx, by - 2), (cx, by - peak - 2)], fill=c_foam, width=2)
        # Crackling violet lightning sparks
        draw_jagged_lightning(d, cx - spread // 2, by - 4, cx + spread // 2, by - peak + 6, c_vio, c_foam, segments=4, jitter=4.0, seed=step)
    elif step == 5:
        # Water & violet petals bursting outward
        d.ellipse([cx - 20, by - 7, cx + 20, by + 4], outline=(*c_water[:3], 150), width=2)
        draw_spark_burst(d, cx, by - 16, 16, c_vio, c_foam, count=10, phase=0.2)
    else:
        # Fading water mist & sparks
        draw_spark_burst(d, cx, by - 14, 18, (*c_vio[:3], 150), (*c_foam[:3], 190), count=8, phase=0.7)
    return im


def draw_tyrant_thunderclap_frame(
    tyrant_m: Image.Image,
    shadow_tyrant_m: Image.Image,
    w: int,
    h: int,
    idx: int,
) -> Image.Image:
    """
    5-frame Tyrant -> Shadow Tyrant attack matching vanilla's HUGE VFX frames:
    (59,75), (89,75), (197,195), (201,199), (227,225)!
    Frames 2-4 unleash Honor of Kings' iconic Golden-Cyan Thunderclap Shockwave Ring + Lightning Bolts!
    """
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    cx, cy = w // 2, h // 2

    # 1. Draw massive expanding Honor of Kings Thunderclap Shockwave UNDER & AROUND the dragon on frames 2-4!
    if idx >= 2:
        t = (idx - 2) / 2.0  # 0.0, 0.5, 1.0
        r_outer = int((min(w, h) * 0.45) * (0.86 + 0.14 * t))
        r_inner = int(r_outer * 0.68)
        alpha_o = int(235 - 70 * t)
        alpha_i = int(210 - 80 * t)
        # Deep sapphire-gold ground energy wash + expanding peak flash
        if idx == 2:
            d.ellipse([cx - r_outer, cy - r_outer, cx + r_outer, cy + r_outer], fill=(42, 142, 236, 68))
            d.ellipse([cx - r_inner, cy - r_inner, cx + r_inner, cy + r_inner], fill=(255, 206, 74, 48))
        # Outer blazing electric-cyan shockwave ring + jagged thunder aura teeth
        if idx < 4:
            d.ellipse([cx - r_outer, cy - r_outer, cx + r_outer, cy + r_outer], outline=(62, 212, 255, alpha_o), width=6 if idx == 2 else 4)
            d.ellipse([cx - r_outer + 3, cy - r_outer + 3, cx + r_outer - 3, cy + r_outer - 3], outline=(232, 252, 255, alpha_o), width=2)
        else:
            # Frame 4: dramatic broken dissipating storm-ring arcs!
            for seg_a in range(0, 360, 45):
                d.arc([cx - r_outer, cy - r_outer, cx + r_outer, cy + r_outer], start=seg_a, end=seg_a + 26, fill=(78, 220, 255, alpha_o), width=4)
        # Inner golden-amber King's Gorge dragon rune ring
        d.ellipse([cx - r_inner, cy - r_inner, cx + r_inner, cy + r_inner], outline=(255, 198, 68, alpha_i), width=4 if idx == 2 else 2)
        d.ellipse([cx - r_inner + 2, cy - r_inner + 2, cx + r_inner - 2, cy + r_inner - 2], outline=(255, 246, 196, alpha_i), width=1)
        # 8 jagged radial Shadow Tyrant lightning bolts shooting from the dragon out to the shockwave ring!
        num_bolts = 8 if idx < 4 else 6
        for k in range(num_bolts):
            ang = k * math.tau / num_bolts + idx * 0.35
            x0 = cx + math.cos(ang) * 20
            y0 = cy + math.sin(ang) * 20
            x1 = cx + math.cos(ang) * (r_outer - 4)
            y1 = cy + math.sin(ang) * (r_outer - 4)
            c_bolt = (78, 224, 255, alpha_o) if k % 2 == 0 else (255, 206, 84, alpha_o)
            draw_jagged_lightning(d, x0, y0, x1, y1, c_bolt, (245, 254, 255, alpha_o), segments=6, jitter=8.0, seed=k * 7 + idx, width=2)

    # 2. Composite articulated roaring Tyrant / Shadow Tyrant in the center (EPIC 86x90 dragon scale!)
    src_m = tyrant_m if idx == 0 else shadow_tyrant_m
    pose = deform_articulated(src_m, "quadruped", idx / 5.0, "attack", idx, 5, dir_sign=1)
    sp = crisp_downscale(pose, min(w - 4, 86), min(h - 4, 90), alpha_thresh=92)
    if idx in (1, 2):
        sp = tint_brighten(sp, brightness=1.18, glow_rgb=(112, 232, 255), glow_amt=0.22)
    px = cx - sp.width // 2
    py = cy - sp.height // 2
    draw_soft_shadow(im, cx, py + sp.height - 2, sp.width // 3, 5, alpha=110)
    im.alpha_composite(sp, (px, py))

    # 3. Frame 1: electric gathering burst before the huge ring unleashes!
    if idx == 1:
        d2 = ImageDraw.Draw(im)
        d2.ellipse([cx - 44, cy - 34, cx + 44, cy + 34], outline=(92, 228, 255, 220), width=3)
        draw_spark_burst(d2, cx, cy, 46, (255, 206, 84, 230), (242, 254, 255, 255), count=8, phase=0.2)

    return im


def draw_overlord_attack_frame(
    overlord_m: Image.Image,
    shadow_overlord_m: Image.Image,
    w: int,
    h: int,
    idx: int,
    is_right: bool,
) -> Image.Image:
    """
    5-frame Overlord -> Shadow Overlord sweeping abyssal claw slam + sapphire water splash!
    Matches exact vanilla sizes: (109,133), (109,137), (109,141), (113,123), (113,119).
    """
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    dir_sign = 1 if is_right else -1
    src_m = overlord_m if idx == 0 else shadow_overlord_m
    if is_right:
        src_m = src_m.transpose(Image.Transpose.FLIP_LEFT_RIGHT)

    pose = deform_articulated(src_m, "water_titan", idx / 5.0, "attack", idx, 5, dir_sign=dir_sign)
    sp = crisp_downscale(pose, w - 6, h - 8, alpha_thresh=90)
    if idx in (2, 3):
        sp = tint_brighten(sp, brightness=1.15, glow_rgb=(196, 124, 255), glow_amt=0.18)

    px = (w - sp.width) // 2 + dir_sign * (3 if idx in (2, 3) else (-2 if idx == 0 else 0))
    px = max(0, min(w - sp.width, px))
    py = max(0, h - sp.height - 4)

    # Animated swirling water vortex ring at waist base
    base_y = h - 14
    wr = 36 + (6 if idx in (2, 3) else 0)
    d.ellipse([w // 2 - wr, base_y - 10, w // 2 + wr, base_y + 10], outline=(82, 218, 255, 205), width=3)
    d.ellipse([w // 2 - wr + 5, base_y - 7, w // 2 + wr - 5, base_y + 7], outline=(222, 252, 255, 190), width=1)

    im.alpha_composite(sp, (px, py))

    # Huge Honor of Kings sweeping amethyst claw-slash arc & water spray on slam frames (2, 3, 4)!
    if idx in (2, 3):
        sx = w // 2 + dir_sign * 14
        sy = h // 2 + 6
        draw_crescent_slash(
            im, sx, sy, 42, 44,
            outer_col=(162, 68, 255, 240),
            core_col=(242, 214, 255, 255),
            dir_sign=dir_sign,
            thickness=5,
            sweep_deg=(-65, 80),
        )
        # Secondary sapphire-cyan water splash arc
        draw_crescent_slash(
            im, sx - dir_sign * 4, sy + 6, 36, 36,
            outer_col=(72, 212, 255, 210),
            core_col=(228, 252, 255, 240),
            dir_sign=dir_sign,
            thickness=3,
            sweep_deg=(-45, 75),
        )
        d2 = ImageDraw.Draw(im)
        draw_jagged_lightning(d2, w // 2, py + 24, sx + dir_sign * 34, sy + 20, (192, 108, 255, 235), (248, 238, 255, 255), segments=5, jitter=6.0, seed=idx * 5)
    elif idx == 4:
        d2 = ImageDraw.Draw(im)
        draw_spark_burst(d2, w // 2 + dir_sign * 22, h // 2 + 12, 26, (176, 102, 255, 190), (224, 252, 255, 220), count=8, phase=0.5)
    return im


def draw_overlord_dead_frame(shadow_overlord_m: Image.Image, w: int, h: int, idx: int, total: int) -> Image.Image:
    """13-frame Overlord collapse & abyssal water-amethyst explosion (expands up to 191x149!)."""
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    cx, cy = w // 2, h // 2
    t = idx / max(1, total - 1)

    if idx < 10:
        pose = deform_articulated(shadow_overlord_m, "water_titan", t, "dead", idx, 10, dir_sign=1)
        sp = crisp_downscale(pose, min(105, w - 6), min(130, h - 8), alpha_thresh=90)
        fade = max(0.15, 1.0 - max(0.0, (idx - 5) / 5.0) * 0.85)
        sp = tint_brighten(sp, brightness=1.0 + t * 0.5, glow_rgb=(192, 118, 255), glow_amt=min(0.65, t * 0.8))
        arr = np.array(sp)
        arr[:, :, 3] = (arr[:, :, 3].astype(np.float32) * fade).astype(np.uint8)
        im.alpha_composite(Image.fromarray(arr, "RGBA"), (cx - sp.width // 2, h - sp.height - 6))
    # Final frames (9..12): MASSIVE abyssal purple & cerulean water explosion!
    if idx >= 8:
        et = (idx - 8) / 4.0
        r = int(28 + et * (min(w, h) * 0.44))
        a = int(245 * (1.0 - et * 0.72))
        d.ellipse([cx - r, cy - r * 0.75, cx + r, cy + r * 0.75], outline=(176, 92, 255, a), width=5)
        d.ellipse([cx - int(r * 0.75), cy - int(r * 0.55), cx + int(r * 0.75), cy + int(r * 0.55)], outline=(84, 218, 255, a), width=3)
        draw_spark_burst(d, cx, cy, r, (192, 116, 255, a), (236, 252, 255, a), count=12, phase=et * 0.9)
    return im


# ==================== ARTICULATED UNIT + VFX COMPOSITOR ====================

def render_unit_frame(
    master: Image.Image,
    w: int,
    h: int,
    rig: str,
    vfx_style: str,
    state: str,
    idx: int,
    total: int,
    *,
    is_blue: bool = True,
    floating: bool = False,
    water_base: bool = False,
    body_max_wh: Optional[Tuple[int, int]] = None,
) -> Image.Image:
    """
    Build one crisp 1x native frame combining high-res articulated deformation + signature
    Honor of Kings combat VFX (sword slash, arcane circle, magma slam, frost claw, flame burst,
    lightning cleave, cannon blast, dust trails).
    """
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    phase = idx / max(1, total)
    dir_sign = -1 if state == "attack_left" else 1

    # Deform high-res master into actual dynamic pose
    pose = deform_articulated(master, rig, phase, state, idx, total, dir_sign=dir_sign)

    # Size budget for the character body inside the frame (leaving extra room on wide VFX frames!)
    if body_max_wh is not None:
        bw_max, bh_max = body_max_wh
    else:
        bw_max = max(6, w - (4 if w >= 28 else 2))
        bh_max = max(6, h - (4 if h >= 28 else 2))
    bw_max = min(bw_max, w - 2)
    bh_max = min(bh_max, h - 2)

    a_thresh = 82 if max(w, h) <= 25 else 92
    sp = crisp_downscale(pose, bw_max, bh_max, alpha_thresh=a_thresh)

    # State brightness / flash / fade
    is_strike = state.startswith("attack") and (1 <= idx <= max(1, total - 2))
    fade = 1.0
    if state == "hit":
        sp = tint_brighten(sp, brightness=1.40, glow_rgb=(255, 255, 255), glow_amt=0.45)
    elif is_strike:
        tint_map = {
            "magma_slam": (255, 162, 68),
            "frost_claw": (108, 232, 255),
            "flame_feather": (255, 174, 68),
            "violet_claw": (204, 122, 255),
            "jade_bite": (92, 234, 198),
            "aqua_wave": (118, 240, 255),
            "storm_cleave": (132, 238, 255),
            "overlord_wave": (196, 124, 255),
        }
        g_rgb = tint_map.get(vfx_style, (124, 228, 255) if is_blue else (255, 142, 82))
        sp = tint_brighten(sp, brightness=1.14, glow_rgb=g_rgb, glow_amt=0.16)
    elif state == "dead":
        t = (idx + 1) / max(1, total)
        fade = max(0.14, 1.0 - max(0.0, (t - 0.25) / 0.75) * 0.86)
        sp = tint_brighten(sp, brightness=max(0.45, 1.0 - t * 0.45))
        arr = np.array(sp)
        arr[:, :, 3] = (arr[:, :, 3].astype(np.float32) * fade).astype(np.uint8)
        sp = Image.fromarray(arr, "RGBA")

    # Placement inside (w, h): on wide attack frames, shift body slightly toward back so VFX shoots forward!
    dx = 0
    dy = 0
    if state == "run":
        hop = abs(math.sin(phase * math.tau))
        dy = -int(round(hop * (2.5 if h >= 28 else 1.5)))
        dx = int(round(math.sin(phase * math.tau) * (1.8 if w >= 28 else 1.0)))
    elif state == "idle" and floating and total > 1:
        dy = int(round(math.sin(phase * math.tau) * 2.2)) - 2
    elif state.startswith("attack"):
        if idx == 0:
            dx = -dir_sign * max(1, min(4, w // 14))
        elif is_strike:
            # Leave generous front zone on expanded frames (like Red Buff 71x45!)
            extra_w = max(0, w - bw_max - 4)
            dx = dir_sign * max(1, min(4, w // 14)) - dir_sign * (extra_w // 3)
            dy = -1 if h >= 24 else 0
    elif state == "dead":
        dy = int(round(((idx + 1) / max(1, total)) * (h * 0.14)))

    px = max(0, min(w - sp.width, (w - sp.width) // 2 + dx))
    base_bottom = h - (4 if floating else 1)
    py = max(0, min(h - sp.height, base_bottom - sp.height + dy))

    # Crisp ground contact shadow
    if not water_base:
        sh_rx = max(3, int(sp.width * 0.34 * (1.0 - (0.45 if state == "dead" else 0.0))))
        sh_ry = max(1, min(4, h // 15))
        draw_soft_shadow(im, max(sh_rx, min(w - sh_rx - 1, px + sp.width // 2)), h - 2, sh_rx, sh_ry, alpha=int((72 if floating else 108) * fade))

    # Foot dust puff on run stride frames
    if state == "run" and not floating and (idx % 2 == 1) and w >= 17:
        dust_x = max(1, min(w - 4, px + (2 if dir_sign > 0 else sp.width - 3)))
        dust_y = h - 3
        d.ellipse([dust_x - 2, dust_y - 2, dust_x + 2, dust_y + 1], fill=(214, 204, 178, 120))

    # Subtle ambient VFX behind/around idle & run for elemental monsters
    if state in ("idle", "run"):
        if vfx_style == "magma_slam" and idx % 2 == 0:
            # Rising magma embers around Red Buff
            ex = px + sp.width - 6 - (idx * 3) % 10
            ey = max(2, py + sp.height - 10 - (idx * 5) % 14)
            d.point([(ex, ey), (ex + 1, ey - 1)], fill=(255, 198, 72, 220))
        elif vfx_style == "frost_claw" and idx % 2 == 1:
            ex = px + 5 + (idx * 4) % max(4, sp.width - 10)
            ey = max(2, py + 4 + (idx * 3) % 12)
            d.point([(ex, ey), (ex, ey + 1)], fill=(156, 242, 255, 225))
        elif vfx_style == "aqua_wave":
            # Swirling cyan water ring under Space Sprite
            ry = min(h - 3, py + sp.height - 1)
            rr = 7 + (idx % 2) * 2
            d.ellipse([w // 2 - rr, ry - 3, w // 2 + rr, ry + 2], outline=(108, 236, 255, 190), width=1)
        elif water_base:
            wr = min(w // 2 - 4, 34 + (idx % 2) * 3)
            d.ellipse([w // 2 - wr, h - 18, w // 2 + wr, h - 4], outline=(82, 218, 255, 195), width=2)

    im.alpha_composite(sp, (px, py))

    # ==================== SIGNATURE HONOR OF KINGS ATTACK VFX OVERLAYS ====================
    if state.startswith("attack"):
        d2 = ImageDraw.Draw(im)
        front_x = min(w - 2, px + sp.width) if dir_sign > 0 else max(1, px)
        mid_y = py + sp.height // 2

        if vfx_style == "sword_slash":
            # Melee Minion / Super Minion: progressive bright curved blade sweep!
            c_out = (72, 206, 255, 240) if is_blue else (255, 98, 56, 240)
            c_hi = (242, 254, 255, 255) if is_blue else (255, 244, 186, 255)
            if idx == 0:
                tx = max(1, min(w - 2, px + sp.width // 2 - dir_sign * 2))
                ty = max(1, py + 1)
                d2.point([(tx, ty), (tx - 1, ty), (tx + 1, ty), (tx, ty - 1), (tx, ty + 1)], fill=c_hi)
            elif idx == 1:
                rx = max(5, min(w // 2, sp.width // 2 + 2))
                ry = max(5, min(h // 2, sp.height // 2))
                draw_crescent_slash(im, px + sp.width // 2 + dir_sign * 2, mid_y, rx, ry, c_out, c_hi, dir_sign=dir_sign, thickness=2 if w < 26 else 3, sweep_deg=(-85, 35))
            elif is_strike:
                rx = max(5, min(w // 2, sp.width // 2 + 3))
                ry = max(5, min(h // 2, sp.height // 2))
                draw_crescent_slash(im, px + sp.width // 2 + dir_sign * 3, mid_y + 1, rx, ry, (*c_out[:3], 210), c_hi, dir_sign=dir_sign, thickness=2, sweep_deg=(-25, 85))
                d2 = ImageDraw.Draw(im)
                d2.point([(front_x - dir_sign, mid_y), (front_x - dir_sign * 2, mid_y + 2)], fill=c_hi)
            else:
                draw_spark_burst(d2, front_x - dir_sign * 2, mid_y, max(3, w // 5), (*c_out[:3], 180), c_hi, count=4, phase=0.5)

        elif vfx_style == "arcane_cast":
            # Ranged Mage: blooming glowing arcane orb & rune sparkles above staff!
            c_out = (62, 194, 255, 240) if is_blue else (255, 96, 58, 240)
            c_hi = (238, 254, 255, 255) if is_blue else (255, 246, 194, 255)
            sx = max(2, min(w - 3, px + sp.width - 3))
            sy = max(3, py + 2)
            if idx == 1:
                d2.ellipse([sx - 3, sy - 3, sx + 3, sy + 3], outline=c_out, width=1)
                d2.ellipse([sx - 1, sy - 1, sx + 1, sy + 1], fill=c_hi)
            elif idx == 2:
                d2.ellipse([sx - 4, sy - 4, sx + 4, sy + 4], fill=(*c_out[:3], 170), outline=c_hi, width=1)
                d2.ellipse([sx - 2, sy - 2, sx + 2, sy + 2], fill=c_hi)
            elif idx >= 3:
                draw_spark_burst(d2, sx, max(3, sy - 1), 5, c_out, c_hi, count=6, phase=0.3)

        elif vfx_style == "cannon_blast":
            # Dragon Cannon & Ballista: blazing muzzle explosion + smoke sparks!
            c_out = (72, 208, 255, 240) if is_blue else (255, 128, 44, 240)
            c_hi = (242, 254, 255, 255) if is_blue else (255, 246, 186, 255)
            mx = max(3, min(w - 4, px + sp.width - 2))
            my = max(3, min(h - 4, py + sp.height // 3 + 2))
            if idx == 0:
                d2.ellipse([mx - 2, my - 2, mx + 2, my + 2], fill=c_hi)
            elif idx in (1, 2):
                r = 6 if idx == 1 else 4
                d2.ellipse([mx - r, my - r, mx + r, my + r], fill=(*c_out[:3], 210))
                d2.ellipse([mx - r // 2, my - r // 2, mx + r // 2, my + r // 2], fill=c_hi)
                draw_spark_burst(d2, mx, my, r + 3, c_out, c_hi, count=6, phase=idx * 0.4)
            else:
                d2.ellipse([mx - 3, my - 4, mx + 3, my + 2], fill=(210, 214, 224, 110))

        elif vfx_style == "magma_slam":
            # RED BUFF (rhino 76x78 -> 98x80): HUGE FIERY MOLTEN GROUND SLAM & LAVA SHOCKWAVE!
            if idx in (0, 1):
                gx, gy = px + sp.width // 2 + 6, max(6, py + 12)
                d2.ellipse([gx - 11, gy - 11, gx + 11, gy + 11], outline=(255, 168, 48, 225), width=2)
                draw_spark_burst(d2, gx, gy, 14, (255, 96, 36, 235), (255, 240, 152, 255), count=8, phase=idx * 0.5)
            elif idx == 2:
                impact_x = min(w - 16, px + sp.width - 2)
                impact_y = min(h - 10, py + sp.height - 10)
                draw_crescent_slash(
                    im, px + sp.width // 2 + 12, mid_y, 32, 28,
                    outer_col=(255, 86, 28, 250), core_col=(255, 244, 148, 255),
                    dir_sign=1, thickness=5, sweep_deg=(-80, 68),
                )
                d2 = ImageDraw.Draw(im)
                d2.ellipse([impact_x - 15, impact_y - 7, impact_x + 15, impact_y + 7], fill=(255, 232, 128, 200), outline=(255, 96, 32, 245), width=2)
                draw_spark_burst(d2, impact_x, impact_y - 3, 18, (255, 96, 34, 245), (255, 248, 186, 255), count=10, phase=0.2)
            elif idx == 3:
                impact_x = min(w - 18, px + sp.width - 2)
                impact_y = min(h - 10, py + sp.height - 10)
                draw_crescent_slash(
                    im, px + sp.width // 2 + 14, mid_y + 3, 34, 24,
                    outer_col=(255, 108, 36, 190), core_col=(255, 224, 118, 220),
                    dir_sign=1, thickness=3, sweep_deg=(-20, 85),
                )
                d2 = ImageDraw.Draw(im)
                d2.ellipse([impact_x - 21, impact_y - 8, impact_x + 21, impact_y + 8], outline=(255, 148, 42, 235), width=3)
                draw_spark_burst(d2, impact_x, impact_y - 5, 22, (255, 118, 36, 230), (255, 244, 168, 255), count=12, phase=0.7)
            else:
                draw_spark_burst(d2, w - 18, h - 16, 16, (255, 118, 42, 190), (255, 232, 134, 215), count=8, phase=0.8)

        elif vfx_style == "frost_claw":
            # BLUE BUFF (mushroom 72x74 -> 90x76): SWEEPING AZURE FROST-CLAW CRESCENT & ICE SHARDS!
            if idx in (0, 1):
                gx, gy = px + sp.width // 2, py + sp.height // 2
                d2.ellipse([gx - 16, gy - 16, gx + 16, gy + 16], outline=(82, 224, 255, 220), width=2)
            elif idx == 2:
                draw_crescent_slash(
                    im, px + sp.width // 2 + 8, mid_y, 28, 28,
                    outer_col=(52, 198, 255, 250), core_col=(236, 254, 255, 255),
                    dir_sign=1, thickness=4, sweep_deg=(-85, 50),
                )
                draw_crescent_slash(
                    im, px + sp.width // 2 + 3, mid_y, 22, 22,
                    outer_col=(118, 232, 255, 230), core_col=(246, 254, 255, 255),
                    dir_sign=1, thickness=3, sweep_deg=(-65, 40),
                )
            elif idx == 3:
                draw_crescent_slash(
                    im, px + sp.width // 2 + 9, mid_y + 2, 30, 26,
                    outer_col=(62, 206, 255, 205), core_col=(224, 252, 255, 235),
                    dir_sign=1, thickness=3, sweep_deg=(-15, 85),
                )
                d2 = ImageDraw.Draw(im)
                draw_spark_burst(d2, min(w - 8, px + sp.width), mid_y + 2, 16, (74, 214, 255, 240), (240, 254, 255, 255), count=10, phase=0.5)
            else:
                draw_spark_burst(d2, w - 12, mid_y, 13, (92, 222, 255, 180), (236, 254, 255, 215), count=6, phase=0.6)

        elif vfx_style == "jade_bite":
            # LIZARD (stump 58x50 -> 68x52): snapping turquoise-jade bite slash + venom droplets!
            if is_strike:
                draw_crescent_slash(
                    im, px + sp.width // 2 + 6, mid_y, 22, 18,
                    outer_col=(52, 212, 174, 245), core_col=(228, 255, 216, 255),
                    dir_sign=1, thickness=4, sweep_deg=(-68, 68),
                )
                d2 = ImageDraw.Draw(im)
                draw_spark_burst(d2, min(w - 6, px + sp.width), mid_y, 12, (76, 232, 186, 230), (242, 255, 184, 255), count=7, phase=0.4)

        elif vfx_style == "flame_feather":
            # FIREBIRD (bee 50x52 -> 62x58) & RED FALCON (60x54): blazing crimson-gold flame-feather burst!
            if is_strike:
                draw_crescent_slash(
                    im, px + sp.width // 2 + 6, mid_y, min(w // 2 - 2, 24), min(h // 2 - 2, 24),
                    outer_col=(255, 96, 36, 245), core_col=(255, 242, 148, 255),
                    dir_sign=1, thickness=4, sweep_deg=(-72, 76),
                )
                d2 = ImageDraw.Draw(im)
                draw_spark_burst(d2, min(w - 6, px + sp.width - 1), mid_y, 14, (255, 136, 44, 240), (255, 248, 186, 255), count=8, phase=idx * 0.5)

        elif vfx_style == "violet_claw":
            # CHEETAH-WOLF (58x52 -> 70x54): progressive sweeping triple electric-violet claw slash!
            if idx == 1:
                draw_crescent_slash(im, px + sp.width // 2 + 6, mid_y - 4, 22, 17, (168, 72, 255, 240), (244, 212, 255, 255), dir_sign=1, thickness=3, sweep_deg=(-75, 10))
            elif idx == 2:
                for off_y in (-6, 0, 6):
                    draw_crescent_slash(im, px + sp.width // 2 + 7, mid_y + off_y, 24, 18, (168, 72, 255, 250), (248, 224, 255, 255), dir_sign=1, thickness=3, sweep_deg=(-55, 65))
                d2 = ImageDraw.Draw(im)
                draw_jagged_lightning(d2, px + sp.width // 2, mid_y - 6, w - 4, mid_y + 6, (186, 98, 255, 245), (248, 236, 255, 255), segments=5, jitter=4.5, seed=idx)
            elif idx == 3:
                draw_crescent_slash(im, px + sp.width // 2 + 8, mid_y + 4, 23, 15, (152, 68, 235, 185), (232, 192, 255, 215), dir_sign=1, thickness=2, sweep_deg=(-10, 75))
                d2 = ImageDraw.Draw(im)
                draw_spark_burst(d2, w - 8, mid_y + 3, 12, (182, 92, 255, 210), (246, 226, 255, 245), count=7, phase=0.5)

        elif vfx_style == "tusk_gore":
            # BOAR (56x48 -> 68x50): fierce tusk uppercut shockwave + golden dust sparks!
            if idx == 1:
                draw_crescent_slash(im, px + sp.width // 2 + 6, mid_y + 4, 19, 15, (236, 182, 108, 225), (255, 248, 216, 255), dir_sign=1, thickness=3, sweep_deg=(0, 80))
            elif idx == 2:
                draw_crescent_slash(im, px + sp.width // 2 + 8, mid_y, 23, 19, (236, 182, 108, 245), (255, 250, 224, 255), dir_sign=1, thickness=4, sweep_deg=(-65, 65))
                d2 = ImageDraw.Draw(im)
                draw_spark_burst(d2, min(w - 6, px + sp.width), mid_y, 13, (224, 178, 120, 235), (255, 250, 224, 255), count=8, phase=0.3)
            elif idx == 3:
                d2 = ImageDraw.Draw(im)
                draw_spark_burst(d2, min(w - 6, px + sp.width), mid_y - 3, 14, (214, 172, 120, 175), (255, 248, 214, 215), count=6, phase=0.8)

        elif vfx_style == "aqua_wave":
            # SPACE SPRITE (38x50 -> 48x54): expanding luminous cyan water-ripple pulse!
            if is_strike:
                r = 12 + (idx - 1) * 5
                a = 240 - (idx - 1) * 45
                d2.ellipse([w // 2 - r, mid_y - r // 2, w // 2 + r, mid_y + r // 2], outline=(98, 238, 255, a), width=2)
                draw_spark_burst(d2, w // 2, mid_y, r + 3, (108, 236, 255, a), (240, 254, 255, 255), count=7, phase=idx * 0.5)

        elif vfx_style == "overlord_wave":
            # OVERLORD VANGUARD: progressive amethyst-gold abyssal energy cleave!
            if idx == 1:
                draw_crescent_slash(im, px + sp.width // 2 + 5, mid_y - 3, min(w // 2 - 2, 22), min(h // 2 - 2, 22), (176, 78, 255, 235), (246, 218, 255, 255), dir_sign=1, thickness=3, sweep_deg=(-80, 15))
            elif idx == 2:
                draw_crescent_slash(im, px + sp.width // 2 + 6, mid_y, min(w // 2 - 2, 26), min(h // 2 - 2, 26), (176, 78, 255, 250), (252, 232, 255, 255), dir_sign=1, thickness=4, sweep_deg=(-70, 75))
                d2 = ImageDraw.Draw(im)
                draw_spark_burst(d2, min(w - 4, px + sp.width), mid_y, 13, (186, 98, 255, 240), (255, 238, 168, 255), count=8, phase=0.4)
            elif idx == 3:
                draw_crescent_slash(im, px + sp.width // 2 + 7, mid_y + 4, min(w // 2 - 2, 24), min(h // 2 - 2, 20), (162, 72, 235, 180), (242, 214, 255, 215), dir_sign=1, thickness=2, sweep_deg=(-10, 80))

        elif vfx_style == "storm_cleave":
            # STORM VANGUARD: progressive blazing golden-cyan storm lightning slash!
            if idx == 1:
                draw_crescent_slash(im, px + sp.width // 2 + 5, mid_y - 4, min(w // 2 - 2, 24), min(h // 2 - 2, 24), (82, 224, 255, 240), (255, 246, 174, 255), dir_sign=1, thickness=3, sweep_deg=(-85, 15))
            elif idx == 2:
                draw_crescent_slash(im, px + sp.width // 2 + 6, mid_y, min(w // 2 - 2, 28), min(h // 2 - 2, 28), (82, 224, 255, 255), (255, 252, 208, 255), dir_sign=1, thickness=4, sweep_deg=(-75, 80))
                d2 = ImageDraw.Draw(im)
                draw_jagged_lightning(d2, px + sp.width // 2, py + 5, w - 4, mid_y + 8, (92, 228, 255, 245), (255, 252, 218, 255), segments=5, jitter=5.0, seed=idx + 3)
            elif idx == 3:
                draw_crescent_slash(im, px + sp.width // 2 + 7, mid_y + 4, min(w // 2 - 2, 25), min(h // 2 - 2, 22), (72, 206, 245, 185), (255, 244, 178, 215), dir_sign=1, thickness=2, sweep_deg=(-15, 85))
                d2 = ImageDraw.Draw(im)
                draw_spark_burst(d2, w - 7, mid_y + 3, 13, (92, 228, 255, 220), (255, 250, 196, 250), count=8, phase=0.6)

    return im


# ==================== STRUCTURES (BATCH 2) ====================

def render_tower_frame(
    master: Image.Image, w: int, h: int, is_blue: bool, phase: float, attacking: bool, idx: int = 0
) -> Image.Image:
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    sp = crisp_downscale(master, w - 2, h - 3, alpha_thresh=90)
    px = (w - sp.width) // 2
    py = h - sp.height - 1
    draw_soft_shadow(im, w // 2, h - 2, max(6, sp.width // 2 - 2), 3, alpha=105)

    pulse = 0.5 + 0.5 * math.sin(phase * math.tau)
    if attacking:
        # Match vanilla blue_tower attack: bright white-hot crystal flash on frames 1-2 + glowing spire!
        top_cut = max(1, int(sp.height * 0.40))
        arr = np.array(sp, dtype=np.float32)
        top_mask = arr[:top_cut, :, 3] > 0
        flash_amt = 0.78 if idx == 1 else (0.45 if idx == 2 else 0.18 * pulse)
        gcol = np.array((240, 254, 255) if is_blue else (255, 246, 198), dtype=np.float32)
        arr[:top_cut, :, :3][top_mask] = np.clip(arr[:top_cut, :, :3][top_mask] * (1.0 - flash_amt) + gcol * flash_amt, 0, 255)
        sp = Image.fromarray(arr.astype(np.uint8), "RGBA")
    else:
        arr = np.array(sp, dtype=np.float32)
        top_cut = max(1, int(sp.height * 0.38))
        top_mask = arr[:top_cut, :, 3] > 0
        arr[:top_cut, :, :3][top_mask] = np.clip(arr[:top_cut, :, :3][top_mask] * (1.0 + 0.14 * pulse), 0, 255)
        sp = Image.fromarray(arr.astype(np.uint8), "RGBA")

    im.alpha_composite(sp, (px, py))

    # Crisp spire energy sparkles on attack
    if attacking:
        d = ImageDraw.Draw(im)
        cx = w // 2
        sy = max(4, py + int(sp.height * 0.17))
        c1 = (88, 222, 255, 220) if is_blue else (255, 134, 64, 220)
        c2 = (242, 254, 255, 255) if is_blue else (255, 248, 198, 255)
        if idx in (1, 2):
            draw_spark_burst(d, cx, sy, 8 if idx == 1 else 6, c1, c2, count=6, phase=idx * 0.5)
        else:
            d.point([(cx - 4 + idx, sy - 3), (cx + 4 - idx, sy + 2)], fill=c2)
    return im


def render_tower_orb_frame(w: int, h: int, is_blue: bool, phase: float, attacking: bool) -> Image.Image:
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    cx = w // 2
    bob = int(round(math.sin(phase * math.tau) * 2.0))
    gy = 10 + bob
    col = (108, 226, 255, 220) if is_blue else (255, 134, 72, 220)
    core = (240, 254, 255, 255) if is_blue else (255, 246, 194, 255)
    r = 5 if attacking else 3
    d.ellipse([cx - r, gy - r, cx + r, gy + r], fill=col)
    d.ellipse([cx - 2, gy - 2, cx + 2, gy + 2], fill=core)
    return im


def render_nexus_frame(
    master: Image.Image, w: int, h: int, is_blue: bool, phase: float, attacking: bool, idx: int = 0
) -> Image.Image:
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    sp = crisp_downscale(master, w - 2, min(62, h - 4), alpha_thresh=90)
    px = (w - sp.width) // 2
    py = h - sp.height - 2
    draw_soft_shadow(im, w // 2, h - 3, max(12, sp.width // 2 - 3), 5, alpha=110)

    split_y = int(sp.height * 0.54)
    pulse = 0.5 + 0.5 * math.sin(phase * math.tau)
    bob = int(round(math.sin(phase * math.tau) * 2.0)) - (2 if attacking else 0)

    base_part = sp.crop((0, split_y, sp.width, sp.height))
    top_part = sp.crop((0, 0, sp.width, split_y))

    if attacking:
        top_part = tint_brighten(top_part, brightness=1.18 + 0.22 * pulse,
                                 glow_rgb=(132, 236, 255) if is_blue else (255, 168, 92),
                                 glow_amt=0.22 + 0.25 * (1.0 if idx in (2, 3) else pulse))
    else:
        top_part = tint_brighten(top_part, brightness=1.0 + 0.12 * pulse)

    im.alpha_composite(base_part, (px, py + split_y))
    im.alpha_composite(top_part, (px, max(0, py + bob)))

    # Orbiting Honor of Kings crystal energy ring & sparks
    d = ImageDraw.Draw(im)
    ang = phase * math.tau
    c1 = (92, 224, 255, 225) if is_blue else (255, 134, 68, 225)
    c2 = (240, 254, 255, 255) if is_blue else (255, 246, 192, 255)
    for k in range(2):
        a = ang + k * math.pi
        ox = int(round(w / 2 + math.cos(a) * (sp.width * 0.34)))
        oy = int(round(py + sp.height * 0.34 + math.sin(a) * 5.0))
        if 1 <= ox < w - 1 and 1 <= oy < h - 1:
            d.ellipse([ox - 1, oy - 1, ox + 1, oy + 1], fill=c2)
    if attacking and idx >= 2:
        draw_spark_burst(d, w // 2, max(8, py + 12), 12, c1, c2, count=8, phase=ang)
    return im


def draw_nexus_destroy_frame(
    master: Image.Image, w: int, h: int, is_blue: bool, idx: int, total: int
) -> Image.Image:
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    cx, cy = w // 2, h // 2
    t = idx / max(1, total - 1)
    c1 = (88, 214, 255) if is_blue else (255, 114, 68)
    c2 = (232, 252, 255) if is_blue else (255, 240, 178)

    if t < 0.45:
        sp = crisp_downscale(master, 56, 62, alpha_thresh=90)
        flash = tint_brighten(sp, brightness=1.2 + t * 2.2, glow_rgb=c2, glow_amt=min(0.88, t * 1.9))
        arr = np.array(flash)
        arr[:, :, 3] = (arr[:, :, 3].astype(np.float32) * (1.0 - t * 1.8)).clip(0, 255).astype(np.uint8)
        im.alpha_composite(Image.fromarray(arr, "RGBA"), (cx - sp.width // 2, cy - sp.height // 2))

    r_ring = int(14 + t * (w * 0.44))
    alpha = int((1.0 - t * 0.82) * 245)
    d.ellipse([cx - r_ring, cy - r_ring, cx + r_ring, cy + r_ring], outline=(*c1, alpha), width=5)
    d.ellipse([cx - int(r_ring * 0.72), cy - int(r_ring * 0.72), cx + int(r_ring * 0.72), cy + int(r_ring * 0.72)], outline=(*c2, alpha), width=2)
    if t < 0.65:
        r_core = int((1.0 - t / 0.65) * 28)
        d.ellipse([cx - r_core, cy - r_core, cx + r_core, cy + r_core], fill=(*c2, int((1 - t) * 245)))
    for k in range(16):
        ang = k * math.tau / 16.0 + t * 0.55
        dist = 10 + t * (w * 0.44) * (0.65 + 0.35 * (k % 3) / 2.0)
        sx = int(cx + math.cos(ang) * dist)
        sy = int(cy + math.sin(ang) * dist)
        sr = max(2, int((1.0 - t) * 9))
        d.polygon([(sx, sy - sr), (sx + sr, sy), (sx, sy + sr), (sx - sr, sy)], fill=(*c1, alpha), outline=(*c2, alpha))
    return im


# ==================== SHEET BUILDERS (EXACT 0.8.0 PER-FRAME SPECS!) ====================

def build_minion_sheet(masters: Dict[str, Image.Image]) -> Tuple[Image.Image, dict]:
    """Build exact 0.8.0 UI_aseprite/minion#sheet & #anim matching ALL 36 tags & exact per-frame bounds!"""
    anims: Dict[str, List[Tuple[float, Image.Image]]] = {}

    def seq(mkey: str, specs: List[Tuple[int, int, float]], rig: str, vfx: str, state: str, is_b: bool):
        m = masters[mkey]
        n = len(specs)
        # Keep base body proportional across expanding attack frames so slash/cast VFX shines cleanly!
        base_w, base_h = specs[0][0], specs[0][1]
        return [
            (dur, render_unit_frame(m, fw, fh, rig, vfx, state, i, n, is_blue=is_b,
                                    body_max_wh=(base_w - 1, base_h - 1)))
            for i, (fw, fh, dur) in enumerate(specs)
        ]

    for team in ("blue", "red"):
        is_b = team == "blue"
        # Scaled crisp Honor of Kings lane minions (readable vs 29x50 champions, still clearly smaller than heroes!)
        anims[f"melee_{team}_idle"] = seq(f"minion_melee_{team}", [(25, 23, 0.10)], "biped", "sword_slash", "idle", is_b)
        anims[f"melee_{team}_run"] = seq(f"minion_melee_{team}", [(25, 23, 0.12), (27, 23, 0.12), (25, 23, 0.12), (27, 23, 0.12)], "biped", "sword_slash", "run", is_b)
        anims[f"melee_{team}_attack"] = seq(f"minion_melee_{team}", [(25, 23, 0.10), (29, 27, 0.10), (29, 25, 0.10), (27, 25, 0.10)], "biped", "sword_slash", "attack", is_b)
        anims[f"melee_{team}_dead"] = seq(f"minion_melee_{team}", [(25, 23, 0.15), (27, 23, 0.15), (27, 23, 0.15)], "biped", "sword_slash", "dead", is_b)

        anims[f"range_{team}_idle"] = seq(f"minion_range_{team}", [(21, 25, 0.10)], "mage", "arcane_cast", "idle", is_b)
        anims[f"range_{team}_run"] = seq(f"minion_range_{team}", [(21, 25, 0.12), (23, 27, 0.12), (21, 25, 0.12), (21, 27, 0.12)], "mage", "arcane_cast", "run", is_b)
        anims[f"range_{team}_attack"] = seq(f"minion_range_{team}", [(21, 25, 0.10), (23, 27, 0.10), (25, 29, 0.10), (25, 31, 0.10)], "mage", "arcane_cast", "attack", is_b)
        anims[f"range_{team}_dead"] = seq(f"minion_range_{team}", [(21, 25, 0.15), (25, 25, 0.15), (27, 25, 0.15)], "mage", "arcane_cast", "dead", is_b)

        # Morgard-buffed minions -> Overlord Vanguards (melee) & Dragon Cannons (ranged)!
        anims[f"melee_{team}_morgard_idle"] = seq(f"minion_vanguard_{team}", [(34, 38, 0.10)], "biped", "overlord_wave", "idle", is_b)
        anims[f"melee_{team}_morgard_run"] = seq(f"minion_vanguard_{team}", [(34, 38, 0.12), (38, 40, 0.12), (34, 38, 0.12), (36, 40, 0.12)], "biped", "overlord_wave", "run", is_b)
        anims[f"melee_{team}_morgard_attack"] = seq(f"minion_vanguard_{team}", [(34, 38, 0.10), (42, 40, 0.10), (42, 38, 0.10), (38, 38, 0.10)], "biped", "overlord_wave", "attack", is_b)
        anims[f"melee_{team}_morgard_dead"] = seq(f"minion_vanguard_{team}", [(34, 38, 0.15), (36, 36, 0.15), (38, 34, 0.15)], "biped", "overlord_wave", "dead", is_b)

        anims[f"range_{team}_morgard_idle"] = seq(f"minion_cannon_{team}", [(32, 34, 0.10)], "siege", "cannon_blast", "idle", is_b)
        anims[f"range_{team}_morgard_run"] = seq(f"minion_cannon_{team}", [(32, 34, 0.12), (34, 36, 0.12), (32, 34, 0.12), (34, 36, 0.12)], "siege", "cannon_blast", "run", is_b)
        anims[f"range_{team}_morgard_attack"] = seq(f"minion_cannon_{team}", [(32, 34, 0.10), (38, 36, 0.10), (38, 36, 0.10), (34, 34, 0.10)], "siege", "cannon_blast", "attack", is_b)
        anims[f"range_{team}_morgard_dead"] = seq(f"minion_cannon_{team}", [(32, 34, 0.15), (34, 32, 0.15), (36, 30, 0.15)], "siege", "cannon_blast", "dead", is_b)

        anims[f"{team}_projectile"] = [(0.10, draw_minion_projectile_frame(is_b, i)) for i in range(3)]
        anims[f"{team}_hit_effect"] = [
            (0.10, draw_minion_hit_effect_frame(sz, sz, is_b, i))
            for i, sz in enumerate((13, 15, 19))
        ]

    return pack_fanim(anims)


def build_standard_champion_unit(
    masters: Dict[str, Image.Image],
    mkey: str,
    w: int,
    h: int,
    rig: str,
    vfx_style: str,
    *,
    is_tower: bool = False,
    is_blue: bool = True,
    floating: bool = False,
) -> Tuple[Image.Image, dict]:
    """Fluid 6-frame run / 5-frame attack custom champion sheet with roomy Honor of Kings VFX."""
    if is_tower:
        tm = masters["tower_blue" if is_blue else "tower_red"]
        idle = [(0.12, render_tower_frame(tm, w, h, is_blue, i / 6.0, False, i)) for i in range(6)]
        atk = [(0.08, render_tower_frame(tm, w, h, is_blue, i / 6.0, True, i)) for i in range(6)]
        hit = [(0.08, render_unit_frame(tm, w, h, "biped", "sword_slash", "hit", 0, 1, is_blue=is_blue))]
        dead = [(0.10, render_unit_frame(tm, w, h, "biped", "sword_slash", "dead", i, 4, is_blue=is_blue)) for i in range(4)]
        return pack_fanim({"idle": idle, "run": idle[:4], "attack": atk, "hit": hit, "dead": dead})

    m = masters[mkey]
    atk_w = w + 10  # Extra front space for slash/claw/cannon/flame VFX!
    atk_h = h + 4
    body_box = (w - 4, h - 4)
    return pack_fanim({
        "idle": [(0.12, render_unit_frame(m, w, h, rig, vfx_style, "idle", i, 6, is_blue=is_blue, floating=floating, body_max_wh=body_box)) for i in range(6)],
        "run": [(0.08, render_unit_frame(m, w + 2, h + 2, rig, vfx_style, "run", i, 6, is_blue=is_blue, floating=floating, body_max_wh=body_box)) for i in range(6)],
        "attack": [(0.08, render_unit_frame(m, atk_w, atk_h, rig, vfx_style, "attack", i, 5, is_blue=is_blue, floating=floating, body_max_wh=body_box)) for i in range(5)],
        "hit": [(0.08, render_unit_frame(m, w, h, rig, vfx_style, "hit", 0, 1, is_blue=is_blue, floating=floating, body_max_wh=body_box))],
        "dead": [(0.10, render_unit_frame(m, w + 2, h, rig, vfx_style, "dead", i, 4, is_blue=is_blue, floating=floating, body_max_wh=body_box)) for i in range(4)],
    })


def build_hud_atlas(masters: Dict[str, Image.Image]) -> Image.Image:
    atlas = Image.new("RGBA", (240, 48), (0, 0, 0, 0))
    d = ImageDraw.Draw(atlas)
    spell_cols = [
        ((244, 206, 72, 255), (255, 248, 188, 255)),
        ((232, 138, 46, 255), (255, 224, 124, 255)),
        ((212, 48, 48, 255),  (255, 184, 152, 255)),
        ((86, 198, 242, 255), (222, 250, 255, 255)),
        ((64, 198, 108, 255), (206, 255, 214, 255)),
        ((164, 96, 212, 255), (232, 198, 255, 255)),
        ((232, 68, 86, 255),  (255, 196, 156, 255)),
        ((74, 168, 244, 255), (214, 244, 255, 255)),
        ((198, 114, 242, 255), (246, 218, 255, 255)),
        ((238, 184, 62, 255), (255, 242, 178, 255)),
    ]
    for i, (c1, c2) in enumerate(spell_cols):
        x0 = i * 24
        d.rounded_rectangle([x0 + 1, 1, x0 + 22, 22], radius=4, fill=(24, 28, 40, 240), outline=c1, width=2)
        d.polygon([(x0 + 12, 5), (x0 + 18, 12), (x0 + 12, 19), (x0 + 6, 12)], fill=c1)
        d.ellipse([x0 + 9, 9, x0 + 15, 15], fill=c2)

    obj_specs = [
        ("tyrant",          (236, 188, 72, 255)),
        ("shadow_overlord", (174, 104, 242, 255)),
        ("storm_dragon",    (102, 214, 255, 255)),
        ("blue_buff",       (74, 178, 255, 255)),
        ("red_buff",        (242, 86, 62, 255)),
        ("space_spirit",    (78, 224, 236, 255)),
        (None,              (78, 214, 118, 255)),
        (None,              (232, 218, 124, 255)),
    ]
    for i, (mkey, col) in enumerate(obj_specs):
        x0 = i * 24
        d.ellipse([x0 + 1, 25, x0 + 22, 46], fill=(18, 24, 36, 240), outline=col, width=2)
        if mkey and mkey in masters:
            mini = crisp_downscale(masters[mkey], 16, 16, alpha_thresh=80)
            atlas.alpha_composite(mini, (x0 + 12 - mini.width // 2, 36 - mini.height // 2))
        else:
            d.ellipse([x0 + 7, 31, x0 + 16, 40], fill=col)
            if i == 6:
                d.rectangle([x0 + 10, 32, x0 + 13, 39], fill=(232, 255, 236, 255))
                d.rectangle([x0 + 8, 34, x0 + 15, 37], fill=(232, 255, 236, 255))
    return atlas


# ==================== ORIGINAL LIGHTWEIGHT SYNTHESIZED SFX ====================

def write_wav(path: Path, samples: np.ndarray, sr: int = 44100) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # Soft saturation + fade edges to guarantee zero clicks or harsh clipping
    s = np.tanh(samples * 1.15) * 0.72
    fade = min(len(s) // 10, int(sr * 0.012))
    if fade > 1:
        s[:fade] *= np.linspace(0.0, 1.0, fade)
        s[-fade:] *= np.linspace(1.0, 0.0, fade)
    pcm = np.clip(s * 32767.0, -32767, 32767).astype(np.int16)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())


def synth_sfx(name: str, sr: int = 44100) -> np.ndarray:
    """Warm, pleasant, acoustic-modeled Oriental game SFX (zero harsh raw sine beeps!)."""
    rng = np.random.default_rng(abs(hash(name)) % (2**32))

    def lp_filter(sig: np.ndarray, cutoff_hz: float) -> np.ndarray:
        """Simple smooth 1-pole low-pass filter for warm natural timbre."""
        rc = 1.0 / (2.0 * math.pi * max(40.0, cutoff_hz))
        dt = 1.0 / sr
        alpha = dt / (rc + dt)
        out = np.empty_like(sig)
        y = 0.0
        for i in range(len(sig)):
            y += alpha * (sig[i] - y)
            out[i] = y
        return out

    def add_reverb(sig: np.ndarray, wet: float = 0.25) -> np.ndarray:
        """Light lush multi-tap hall tail."""
        out = sig.copy()
        for delay_ms, gain in ((29, 0.34), (53, 0.22), (83, 0.14), (127, 0.08)):
            d = int(sr * delay_ms / 1000.0)
            if d < len(out):
                out[d:] += sig[:-d] * (gain * wet)
        return out

    def guzheng_pluck(freq: float, dur: float, amp: float = 0.5) -> np.ndarray:
        """Warm Karplus-Strong plucked Oriental string (guzheng / pipa timbre)."""
        n = int(sr * dur)
        period = max(4, int(round(sr / freq)))
        # Filtered warm excitation burst
        buf = rng.normal(0.0, 1.0, period)
        buf = lp_filter(buf, freq * 3.2)
        buf -= buf.mean()
        out = np.zeros(n, dtype=np.float64)
        idx = 0
        damp = 0.9965 if freq < 600 else 0.9945
        for i in range(n):
            nxt = (idx + 1) % period
            out[i] = buf[idx]
            buf[idx] = 0.5 * (buf[idx] + buf[nxt]) * damp
            idx = nxt
        t = np.linspace(0.0, dur, n, endpoint=False)
        env = np.minimum(1.0, t / 0.006) * np.exp(-t * (2.6 / max(0.2, dur)))
        peak = np.max(np.abs(out)) + 1e-6
        return (out / peak) * env * amp

    def temple_bell(freq: float, dur: float, amp: float = 0.48) -> np.ndarray:
        """Warm Oriental bronze bell / chime with soft decaying overtones."""
        t = np.linspace(0.0, dur, int(sr * dur), endpoint=False)
        sig = np.zeros_like(t)
        for ratio, a, dec in ((1.0, 1.0, 2.2), (2.0, 0.38, 3.8), (2.756, 0.18, 5.5), (0.5, 0.30, 1.8)):
            sig += a * np.sin(2.0 * np.pi * freq * ratio * t) * np.exp(-t * dec / max(0.25, dur))
        env = np.minimum(1.0, t / 0.012)
        return sig * env * (amp / 1.4)

    def soft_whoosh(dur: float, f_lo: float, f_hi: float, amp: float = 0.45) -> np.ndarray:
        """Airy cinematic wind / energy whoosh (zero harsh buzz)."""
        n = int(sr * dur)
        t = np.linspace(0.0, dur, n, endpoint=False)
        noise = rng.normal(0.0, 1.0, n)
        warm = lp_filter(lp_filter(noise, f_hi), f_lo + (f_hi - f_lo) * 0.4)
        env = np.sin(np.pi * (t / dur)) ** 1.4
        peak = np.max(np.abs(warm)) + 1e-6
        return (warm / peak) * env * amp

    def mix_at(total_dur: float, parts: List[Tuple[float, np.ndarray]]) -> np.ndarray:
        out = np.zeros(int(sr * total_dur), dtype=np.float64)
        for start_s, clip in parts:
            s0 = int(start_s * sr)
            s1 = min(len(out), s0 + len(clip))
            if s1 > s0:
                out[s0:s1] += clip[: s1 - s0]
        return out

    if name == "kg_game_start":
        # Noble gentle Chang'an pentatonic guzheng arpeggio + warm temple gong (D4-F#4-A4-D5)
        sig = mix_at(1.25, [
            (0.00, temple_bell(146.83, 1.10, 0.42)),
            (0.04, guzheng_pluck(293.66, 0.85, 0.36)),
            (0.14, guzheng_pluck(369.99, 0.80, 0.36)),
            (0.24, guzheng_pluck(440.00, 0.80, 0.38)),
            (0.35, guzheng_pluck(587.33, 0.85, 0.42)),
        ])
        return add_reverb(sig, 0.35)

    if name == "kg_tyrant":
        # Deep resonant golden war-drum + subtle bronze horn chime
        sig = mix_at(0.85, [
            (0.00, temple_bell(110.0, 0.80, 0.50)),
            (0.00, soft_whoosh(0.45, 180, 620, 0.28)),
            (0.10, guzheng_pluck(220.0, 0.65, 0.32)),
        ])
        return add_reverb(sig, 0.32)

    if name == "kg_overlord":
        # Deep majestic abyssal gong + soft water rush
        sig = mix_at(0.95, [
            (0.00, temple_bell(87.31, 0.90, 0.52)),
            (0.05, soft_whoosh(0.55, 140, 480, 0.32)),
            (0.12, temple_bell(174.61, 0.70, 0.28)),
        ])
        return add_reverb(sig, 0.38)

    if name == "kg_storm_dragon":
        # Distant cinematic deep thunder roll + noble bell chord
        sig = mix_at(1.10, [
            (0.00, soft_whoosh(0.95, 70, 340, 0.48)),
            (0.04, temple_bell(98.0, 1.00, 0.48)),
            (0.18, guzheng_pluck(392.0, 0.80, 0.30)),
            (0.26, guzheng_pluck(587.33, 0.75, 0.28)),
        ])
        return add_reverb(sig, 0.40)

    if name == "kg_buff_get":
        # Delicate ascending jade chime sparkle
        sig = mix_at(0.50, [
            (0.00, guzheng_pluck(523.25, 0.38, 0.32)),
            (0.08, guzheng_pluck(659.25, 0.40, 0.35)),
        ])
        return add_reverb(sig, 0.28)

    if name == "kg_portal":
        # Silky ethereal wind chime whoosh
        sig = mix_at(0.65, [
            (0.00, soft_whoosh(0.55, 220, 1200, 0.34)),
            (0.06, temple_bell(392.0, 0.55, 0.26)),
            (0.18, temple_bell(587.33, 0.45, 0.24)),
        ])
        return add_reverb(sig, 0.35)

    if name == "kg_heal_pack":
        # Soft gentle water-harp heal chime
        sig = mix_at(0.45, [
            (0.00, guzheng_pluck(440.0, 0.35, 0.28)),
            (0.07, guzheng_pluck(587.33, 0.36, 0.30)),
        ])
        return add_reverb(sig, 0.25)

    if name == "kg_smite":
        # Crisp warm muffled thunder snap (low-passed, zero harsh static!)
        t = np.linspace(0.0, 0.35, int(sr * 0.35), endpoint=False)
        thump = np.sin(2.0 * np.pi * np.cumsum(np.linspace(190, 52, len(t))) / sr) * np.exp(-t * 11.0) * 0.48
        sig = thump + soft_whoosh(0.35, 160, 900, 0.36)
        return add_reverb(sig, 0.22)

    if name == "kg_execute":
        # Clean blade-draw whoosh + subtle low impact
        sig = mix_at(0.38, [
            (0.00, soft_whoosh(0.28, 320, 1450, 0.38)),
            (0.04, temple_bell(164.81, 0.32, 0.34)),
        ])
        return add_reverb(sig, 0.20)

    if name == "kg_flash":
        # Ultra-clean airy blink swish
        return soft_whoosh(0.22, 350, 1600, 0.34)

    if name == "kg_turret_warn":
        # Warm muted wooden/bronze alert knock (two gentle low notes)
        sig = mix_at(0.55, [
            (0.00, temple_bell(329.63, 0.26, 0.34)),
            (0.16, temple_bell(261.63, 0.34, 0.34)),
        ])
        return add_reverb(sig, 0.25)

    if name == "kg_crystal_warn":
        # Urgent yet warm bronze temple chime
        sig = mix_at(0.68, [
            (0.00, temple_bell(392.00, 0.25, 0.38)),
            (0.15, temple_bell(329.63, 0.25, 0.36)),
            (0.30, temple_bell(392.00, 0.35, 0.40)),
        ])
        return add_reverb(sig, 0.30)

    return add_reverb(guzheng_pluck(440.0, 0.35, 0.30), 0.20)


def save_sheet_and_fanim(roots: List[Path], rel_prefix: str, sheet: Image.Image, fanim: dict) -> Tuple[int, int]:
    for root in roots:
        sp = root / f"{rel_prefix}#sheet.png"
        ap = root / f"{rel_prefix}#anim.fanim"
        sp.parent.mkdir(parents=True, exist_ok=True)
        sheet.save(sp, optimize=True)
        ap.write_text(json.dumps(fanim, separators=(",", ":")), encoding="utf-8")
    return sheet.size


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--verify", action="store_true")
    args = ap.parse_args()

    mod_root = Path(__file__).resolve().parent.parent
    art_dir = mod_root / "tools" / "art_sources"
    deploy_root = mod_root.parent.parent / "mods" / "kings_gorge"
    roots = [mod_root / "assets", deploy_root]

    masters = load_all_art_masters(art_dir)
    print(f"[ART] Loaded {len(masters)} approved Honor of Kings pixel-art masters from {art_dir}")

    generated: List[Tuple[str, Tuple[int, int]]] = []

    # 1. Native Towers, Orbs & Nexus Crystals (exact 0.8.0 per-frame sizes!)
    for team, is_b in [("blue", True), ("red", False)]:
        tm = masters[f"tower_{team}"]
        nm = masters[f"nexus_{team}"]

        t_sheet, t_anim = pack_fanim({
            "idle": [(0.12, render_tower_frame(tm, 31, 63, is_b, i / 8.0, False, i)) for i in range(8)],
            "attack": [(0.08, render_tower_frame(tm, 31, 63, is_b, i / 6.0, True, i)) for i in range(6)],
            "hit_effect": [(0.08, draw_tower_hit_spark(sz, is_b, i)) for i, sz in enumerate((7, 9, 11, 17, 19))],
            "attack_projectile": [(0.08, draw_tower_projectile_comet(64, 21, is_b))],
        })
        generated.append((f"ingame/{team}_tower", save_sheet_and_fanim(roots, f"aseprite_resources/ingame/{team}_tower", t_sheet, t_anim)))

        o_sheet, o_anim = pack_fanim({
            "idle": [(0.12, render_tower_orb_frame(13, 59, is_b, i / 8.0, False)) for i in range(8)],
            "attack": [(0.08, render_tower_orb_frame(13, 59, is_b, i / 6.0, True)) for i in range(6)],
            "hit_effect": [(0.08, draw_tower_hit_spark(7, is_b, i)) for i in range(5)],
            "attack_projectile": [(0.08, draw_tower_projectile_comet(64, 21, is_b))],
        })
        generated.append((f"ingame/{team}_tower_orb", save_sheet_and_fanim(roots, f"aseprite_resources/ingame/{team}_tower_orb", o_sheet, o_anim)))

        n_idle_hs = (65, 63, 63, 63, 65, 67, 69, 67)
        n_atk_hs = (65, 65, 73, 79, 80, 80)
        n_sheet, n_anim = pack_fanim({
            "idle": [(0.12, render_nexus_frame(nm, 57, nh, is_b, i / 8.0, False, i)) for i, nh in enumerate(n_idle_hs)],
            "attack": [(0.08, render_nexus_frame(nm, 57, nh, is_b, i / 6.0, True, i)) for i, nh in enumerate(n_atk_hs)],
            "hit_effect": [(0.08, draw_tower_hit_spark(3, is_b, 0)) for _ in range(5)],
            "attack_projectile": [(0.08, draw_tower_hit_spark(3, is_b, 0))],
        })
        generated.append((f"ingame/{team}_nexus", save_sheet_and_fanim(roots, f"aseprite_resources/ingame/{team}_nexus", n_sheet, n_anim)))

        no_sheet, no_anim = pack_fanim({
            "idle": [(0.12, render_tower_orb_frame(31, 65, is_b, i / 8.0, False)) for i in range(8)],
            "attack": [(0.08, render_tower_orb_frame(31, 65, is_b, i / 6.0, True)) for i in range(6)],
            "hit_effect": [(0.08, draw_tower_hit_spark(3, is_b, 0)) for _ in range(5)],
            "attack_projectile": [(0.08, draw_tower_hit_spark(3, is_b, 0))],
        })
        generated.append((f"ingame/{team}_nexus_orb", save_sheet_and_fanim(roots, f"aseprite_resources/ingame/{team}_nexus_orb", no_sheet, no_anim)))

        nd_sheet, nd_anim = pack_fanim({
            "destroy": [(0.07, draw_nexus_destroy_frame(nm, 128, 134, is_b, i, 13)) for i in range(13)],
        })
        generated.append((f"ingame/{team}_nexus_destroy_effect", save_sheet_and_fanim(roots, f"aseprite_resources/ingame/{team}_nexus_destroy_effect", nd_sheet, nd_anim)))

    # 2. Native Minions (all 36 tags, articulated strides + sword slash / arcane cast VFX!)
    m_sheet, m_anim = build_minion_sheet(masters)
    generated.append(("UI_aseprite/minion", save_sheet_and_fanim(roots, "aseprite_resources/UI_aseprite/minion", m_sheet, m_anim)))

    # 3. Native 4 Jungle Camps — EPIC HONOR OF KINGS SCALE (clearly bulkier than 29x50 champions!)
    def build_jungle_camp(mkey: str, rig: str, vfx: str, specs: Dict[str, List[Tuple[int, int, float]]], body_box: Tuple[int, int], floating: bool = False):
        m = masters[mkey]
        out: Dict[str, List[Tuple[float, Image.Image]]] = {}
        for st, fr_list in specs.items():
            n = len(fr_list)
            out[st] = [
                (dur, render_unit_frame(m, fw, fh, rig, vfx, st, i, n, floating=floating, body_max_wh=body_box))
                for i, (fw, fh, dur) in enumerate(fr_list)
            ]
        return pack_fanim(out)

    # Red Buff (rhino): MASSIVE 76x78 Crimson Demon -> 98x80 molten magma slam!
    rhino_sh, rhino_an = build_jungle_camp(
        "red_buff", "biped", "magma_slam",
        {
            "idle": [(76, 78, 0.14)] * 4,
            "run": [(78, 78, 0.08)] * 8,
            "attack": [(78, 78, 0.08), (78, 78, 0.08), (98, 80, 0.08), (98, 80, 0.08), (92, 78, 0.08)],
            "dead": [(76, 78, 0.15)] * 4,
        },
        body_box=(72, 74),
    )
    generated.append(("ingame/rhino", save_sheet_and_fanim(roots, "aseprite_resources/ingame/rhino", rhino_sh, rhino_an)))

    # Blue Buff (mushroom): MASSIVE 72x74 Azure Spirit Golem -> 90x76 frost-claw sweep!
    mush_sh, mush_an = build_jungle_camp(
        "blue_buff", "biped", "frost_claw",
        {
            "idle": [(72, 74, 0.14)] * 4,
            "run": [(74, 74, 0.08)] * 8,
            "attack": [(74, 74, 0.08), (76, 76, 0.08), (90, 76, 0.08), (90, 74, 0.08), (82, 74, 0.08)],
            "dead": [(72, 74, 0.15)] * 4,
        },
        body_box=(68, 70),
    )
    generated.append(("ingame/mushroom", save_sheet_and_fanim(roots, "aseprite_resources/ingame/mushroom", mush_sh, mush_an)))

    # Lizard (stump): chunky 58x50 jungle lizard -> 68x52 turquoise bite-slash!
    stump_sh, stump_an = build_jungle_camp(
        "lizard", "quadruped", "jade_bite",
        {
            "idle": [(58, 50, 0.14)] * 4,
            "run": [(60, 50, 0.08)] * 8,
            "attack": [(62, 50, 0.08), (68, 52, 0.08), (68, 52, 0.08), (64, 50, 0.08), (60, 50, 0.08)],
            "dead": [(58, 50, 0.15)] * 4,
        },
        body_box=(54, 46),
    )
    generated.append(("ingame/stump", save_sheet_and_fanim(roots, "aseprite_resources/ingame/stump", stump_sh, stump_an)))

    # Three Boars / 三猪 (bee — TFM2's native 3-unit camp!): 3 crisp 44x38 boars -> 54x42 tusk gore!
    bee_sh, bee_an = build_jungle_camp(
        "boar", "quadruped", "tusk_gore",
        {
            "idle": [(44, 38, 0.08)] * 12,
            "run": [(46, 38, 0.06)] * 12,
            "attack": [(46, 38, 0.08), (48, 40, 0.08), (54, 42, 0.08), (50, 40, 0.08), (46, 38, 0.08)],
            "dead": [(44, 38, 0.15)] * 4,
        },
        body_box=(40, 34),
    )
    generated.append(("ingame/bee", save_sheet_and_fanim(roots, "aseprite_resources/ingame/bee", bee_sh, bee_an)))

    # 4. Native Epic Dragons: Serpen (90x96 Tyrant + 225x225 Thunderclap!) & Epic (120x144 Overlord + 60x48 Knock-up Geyser!)
    tyrant_m = masters["tyrant"]
    shadow_tyrant_m = masters["shadow_tyrant"]
    serp_atk_sizes = [(90, 94), (112, 96), (205, 205), (215, 215), (225, 225)]
    serp_dead_sizes = [(90, 94), (90, 94), (90, 98), (90, 98), (90, 98), (88, 98), (88, 98), (3, 3)]
    serp_sh, serp_an = pack_fanim({
        "base": [(0.10, render_unit_frame(tyrant_m, 90, 94, "quadruped", "storm_cleave", "idle", 0, 1, body_max_wh=(86, 90)))],
        "idle": [(0.16, render_unit_frame(tyrant_m, 90, 94, "quadruped", "storm_cleave", "idle", i, 4, body_max_wh=(86, 90))) for i in range(4)],
        "attack": [(0.08, draw_tyrant_thunderclap_frame(tyrant_m, shadow_tyrant_m, fw, fh, i)) for i, (fw, fh) in enumerate(serp_atk_sizes)],
        "dead": [(0.08, Image.new("RGBA", (3, 3), (0, 0, 0, 0)) if fw == 3 else render_unit_frame(tyrant_m, fw, fh, "quadruped", "storm_cleave", "dead", i, 7, body_max_wh=(86, 90))) for i, (fw, fh) in enumerate(serp_dead_sizes)],
    })
    generated.append(("ingame/serpen", save_sheet_and_fanim(roots, "aseprite_resources/ingame/serpen", serp_sh, serp_an)))

    overlord_m = masters["overlord"]
    shadow_overlord_m = masters["shadow_overlord"]
    epic_atk_sizes = [(120, 144), (120, 148), (122, 152), (126, 136), (126, 132)]
    epic_tgt_sizes = [(36, 46), (42, 46), (50, 48), (48, 48), (58, 48), (54, 44), (54, 40)]
    epic_dead_sizes = [(120, 146), (120, 150), (120, 152), (120, 152), (120, 152), (120, 152), (120, 152), (120, 152), (120, 152), (104, 140), (134, 146), (172, 150), (192, 154)]
    epic_sh, epic_an = pack_fanim({
        "base": [(0.10, render_unit_frame(overlord_m, 120, 140, "water_titan", "overlord_wave", "base", 0, 1, water_base=True, body_max_wh=(114, 134)))],
        "idle": [(0.16, render_unit_frame(overlord_m, 120, h_i, "water_titan", "overlord_wave", "idle", i, 4, water_base=True, body_max_wh=(114, 134))) for i, h_i in enumerate((144, 140, 136, 140))],
        "attack_left": [(0.08, draw_overlord_attack_frame(overlord_m, shadow_overlord_m, fw, fh, i, is_right=False)) for i, (fw, fh) in enumerate(epic_atk_sizes)],
        "attack_right": [(0.08, draw_overlord_attack_frame(overlord_m, shadow_overlord_m, fw, fh, i, is_right=True)) for i, (fw, fh) in enumerate(epic_atk_sizes)],
        "attack_target_effect": [(0.06, draw_overlord_target_effect(fw, fh, i)) for i, (fw, fh) in enumerate(epic_tgt_sizes)],
        "dead": [(0.06, draw_overlord_dead_frame(shadow_overlord_m, fw, fh, i, len(epic_dead_sizes))) for i, (fw, fh) in enumerate(epic_dead_sizes)],
    })
    generated.append(("ingame/epic", save_sheet_and_fanim(roots, "aseprite_resources/ingame/epic", epic_sh, epic_an)))

    # 5. Custom Native-1x Units (16 units — EPIC Honor of Kings scale matching champions & buffs!)
    custom_units = [
        ("kg_mid_tower_blue",      "tower_blue",                 (31, 63), "biped",     "sword_slash",   True,  True,  False),
        ("kg_mid_tower_red",       "tower_red",                  (31, 63), "biped",     "sword_slash",   True,  False, False),
        ("kg_wolf",                "wolf",                       (58, 52), "quadruped", "violet_claw",   False, True,  False),
        ("kg_bird",                "bird",                       (56, 54), "winged",    "flame_feather", False, False, False),
        ("kg_space_spirit",        "space_spirit",               (38, 50), "spirit",    "aqua_wave",     False, True,  True),
        ("kg_red_falcon",          "red_falcon",                 (60, 54), "winged",    "flame_feather", False, False, True),
        ("kg_ballista_blue",       "minion_ballista_blue",       (40, 38), "siege",     "cannon_blast",  False, True,  False),
        ("kg_ballista_red",        "minion_ballista_red",        (40, 38), "siege",     "cannon_blast",  False, False, False),
        ("kg_cannon_blue",         "minion_cannon_blue",         (44, 42), "siege",     "cannon_blast",  False, True,  False),
        ("kg_cannon_red",          "minion_cannon_red",          (44, 42), "siege",     "cannon_blast",  False, False, False),
        ("kg_super_blue",          "minion_super_blue",          (46, 48), "biped",     "sword_slash",   False, True,  False),
        ("kg_super_red",           "minion_super_red",           (46, 48), "biped",     "sword_slash",   False, False, False),
        ("kg_vanguard_blue",       "minion_vanguard_blue",       (52, 54), "biped",     "overlord_wave", False, True,  False),
        ("kg_vanguard_red",        "minion_vanguard_red",        (52, 54), "biped",     "overlord_wave", False, False, False),
        ("kg_storm_vanguard_blue", "minion_storm_vanguard_blue", (58, 60), "winged",    "storm_cleave",  False, True,  False),
        ("kg_storm_vanguard_red",  "minion_storm_vanguard_red",  (58, 60), "winged",    "storm_cleave",  False, False, False),
    ]
    for uname, mkey, sz, rig, vfx, is_tw, is_b, flt in custom_units:
        sh, an = build_standard_champion_unit(
            masters, mkey, sz[0], sz[1], rig, vfx, is_tower=is_tw, is_blue=is_b, floating=flt
        )
        generated.append((f"champions/{uname}", save_sheet_and_fanim(roots, f"aseprite_resources/champions/{uname}", sh, an)))

    # 6. Compact HUD Atlas
    hud = build_hud_atlas(masters)
    for r in roots:
        p = r / "aseprite_resources/ingame/kg_hud#sheet.png"
        p.parent.mkdir(parents=True, exist_ok=True)
        hud.save(p, optimize=True)
    generated.append(("ingame/kg_hud", hud.size))

    # 7. Original Synthesized SFX (.wav)
    sfx_names = [
        "kg_game_start", "kg_tyrant", "kg_overlord", "kg_storm_dragon",
        "kg_buff_get", "kg_portal", "kg_heal_pack", "kg_smite",
        "kg_execute", "kg_flash", "kg_turret_warn", "kg_crystal_warn",
    ]
    for sn in sfx_names:
        samples = synth_sfx(sn)
        for r in roots:
            write_wav(r / f"sound/sfx/{sn}.wav", samples)

    # 8. VRAM Budget & Frame-Bounds Verification
    ingame_vram_bytes = 0
    total_vram_bytes = 0
    all_pngs = sorted(deploy_root.rglob("*.png"))
    for png in all_pngs:
        with Image.open(png) as im:
            v = im.width * im.height * 4
            total_vram_bytes += v
            if png.name not in ("thumbnail.png", "preview.png"):
                ingame_vram_bytes += v
    ingame_mib = ingame_vram_bytes / (1024 * 1024)
    total_mib = total_vram_bytes / (1024 * 1024)

    fanim_count = 0
    for fa in sorted(deploy_root.rglob("*#anim.fanim")):
        sp = Path(str(fa).replace("#anim.fanim", "#sheet.png"))
        assert sp.exists(), f"Missing sheet for {fa}"
        with Image.open(sp) as im:
            sw, sh = im.size
        obj = json.loads(fa.read_text(encoding="utf-8"))
        for tag, spec in obj["anims"].items():
            assert len(spec["frames"]) > 0, f"Empty tag {tag} in {fa}"
            for fr in spec["frames"]:
                r = fr["data"]
                assert r["x"] >= 0 and r["y"] >= 0 and r["x"] + r["w"] <= sw and r["y"] + r["h"] <= sh, (
                    f"Out-of-bounds rect {r} in {fa}#{tag} (sheet {sw}x{sh})"
                )
        fanim_count += 1

    print(f"[OK] Packed {len(generated)} articulated 1x VFX sprite sheets, {fanim_count} verified .fanim files, {len(sfx_names)} original SFX.")
    print(f"[BUDGET] Total PNGs: {len(all_pngs)}, In-game RGBA VRAM: {ingame_mib:.2f} MiB (Total incl. preview/thumb: {total_mib:.2f} MiB, Limit: < 50.00 MiB)")
    assert ingame_mib < 50.0, f"In-game VRAM budget exceeded: {ingame_mib:.2f} MiB!"


if __name__ == "__main__":
    main()
