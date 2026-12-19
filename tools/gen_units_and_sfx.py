#!/usr/bin/env python3
"""
King's Gorge (王者峡谷) Native 1x Pixel-Art Unit Sprites, .fanim Specs & Original Synthesized SFX.

Packs all approved Honor of Kings pixel-art masters from tools/art_sources/ strictly at TFM2's
native 1x pixel scale (zero 3x/4x supersampling bloat, zero runtime vtable/display hooks) while
preserving every exact 0.8.0 animation tag name, frame count, and bounding box.
"""

from __future__ import annotations

import argparse
import json
import math
import wave
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter


# ==================== SHEET PACKER ====================

def pack_fanim(
    anims: Dict[str, Tuple[float, List[Image.Image]]]
) -> Tuple[Image.Image, dict]:
    total_w = 0
    max_h = 1
    for _tag, (_dur, frames) in anims.items():
        for fr in frames:
            total_w += fr.width + 1
            max_h = max(max_h, fr.height)
    sheet = Image.new("RGBA", (max(1, total_w), max_h), (0, 0, 0, 0))
    fanim_anims = {}
    x = 0
    for tag, (dur, frames) in anims.items():
        f_list = []
        for fr in frames:
            sheet.paste(fr, (x, 0))
            f_list.append({
                "duration": dur,
                "data": {"x": float(x), "y": 0.0, "w": float(fr.width), "h": float(fr.height)},
            })
            x += fr.width + 1
        fanim_anims[tag] = {"frames": f_list}
    return sheet, {"anims": fanim_anims}


# ==================== ART MASTER LOADER & SLICER ====================

def purge_stray_magenta(im: Image.Image) -> Image.Image:
    """Remove any tiny lingering pure-#FF00FF interior holes without touching violet/purple art."""
    arr = np.array(im.convert("RGBA"), dtype=np.int16)
    r, g, b, a = arr[:, :, 0], arr[:, :, 1], arr[:, :, 2], arr[:, :, 3]
    pure_mag = (a > 64) & (r > 215) & (b > 205) & (g < 55) & (np.abs(r - b) < 35)
    if pure_mag.any():
        arr[pure_mag, 3] = 0
    return Image.fromarray(arr.astype(np.uint8), "RGBA")


def find_bands(counts: np.ndarray, expected: int, min_span: int = 20) -> List[Tuple[int, int]]:
    """Find contiguous non-empty projection bands along an axis."""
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
        # Fallback uniform split if unexpected gap count
        step = len(counts) // expected
        return [(i * step, (i + 1) * step if i < expected - 1 else len(counts)) for i in range(expected)]
    return bands


def slice_grid_sheet(path: Path, cols: int, rows: int) -> List[List[Image.Image]]:
    """Slice a clean RGBA sheet by non-empty projection bands so zero pixels are ever clipped."""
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
    """Load all approved pixel-art unit masters from tools/art_sources/."""
    s2 = slice_grid_sheet(art_dir / "batch2_structures_clean.png", cols=2, rows=2)
    s3a = slice_grid_sheet(art_dir / "batch3a_minions_clean.png", cols=2, rows=4)
    s3b = slice_grid_sheet(art_dir / "batch3b_elite_clean.png", cols=2, rows=3)
    s4a = slice_grid_sheet(art_dir / "batch4a_buffs_clean.png", cols=2, rows=2)
    s4b = slice_grid_sheet(art_dir / "batch4b_jungle_clean.png", cols=2, rows=2)
    s5t = slice_grid_sheet(art_dir / "batch5_tyrant_clean.png", cols=2, rows=1)
    s5o = slice_grid_sheet(art_dir / "batch5_overlord_clean.png", cols=2, rows=1)
    storm = load_single_master(art_dir / "batch5_storm_dragon_clean.png")

    return {
        # Batch 2 — Structures
        "tower_blue": s2[0][0],
        "tower_red": s2[0][1],
        "nexus_blue": s2[1][0],
        "nexus_red": s2[1][1],
        # Batch 3A — Lane Minions & Siege (Col 0 = Blue, Col 1 = Red)
        "minion_melee_blue": s3a[0][0],
        "minion_melee_red": s3a[0][1],
        "minion_range_blue": s3a[1][0],
        "minion_range_red": s3a[1][1],
        "minion_ballista_blue": s3a[2][0],
        "minion_ballista_red": s3a[2][1],
        "minion_cannon_blue": s3a[3][0],
        "minion_cannon_red": s3a[3][1],
        # Batch 3B — Super Minion & Vanguards (Col 0 = Blue, Col 1 = Red)
        "minion_super_blue": s3b[0][0],
        "minion_super_red": s3b[0][1],
        "minion_vanguard_blue": s3b[1][0],
        "minion_vanguard_red": s3b[1][1],
        "minion_storm_vanguard_blue": s3b[2][0],
        "minion_storm_vanguard_red": s3b[2][1],
        # Batch 4A — Red/Blue Buffs & Blue Jungle
        "red_buff": s4a[0][0],
        "blue_buff": s4a[0][1],
        "lizard": s4a[1][0],
        "wolf": s4a[1][1],
        # Batch 4B — Red Jungle & River
        "boar": s4b[0][0],
        "bird": s4b[0][1],
        "space_spirit": s4b[1][0],
        "red_falcon": s4b[1][1],
        # Batch 5 — Epic Dragons
        "tyrant": s5t[0][0],
        "shadow_tyrant": s5t[0][1],
        "overlord": s5o[0][0],
        "shadow_overlord": s5o[0][1],
        "storm_dragon": storm,
    }


# ==================== PIXEL-ART 1x DOWNSCALER & ANIMATOR ====================

def crisp_downscale(
    master: Image.Image,
    max_w: int,
    max_h: int,
    scale_x: float = 1.0,
    scale_y: float = 1.0,
    alpha_thresh: int = 100,
    sharpen: bool = True,
) -> Image.Image:
    """High-contrast pixel-art downscaler keeping silhouettes razor-crisp at 1x native scale."""
    mw, mh = master.size
    base_scale = min(max_w / mw, max_h / mh)
    nw = max(2, min(max_w, int(round(mw * base_scale * scale_x))))
    nh = max(2, min(max_h, int(round(mh * base_scale * scale_y))))

    # Premultiply alpha before LANCZOS to prevent dark/color bleeding along edges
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
    if sharpen and max(nw, nh) >= 16:
        # Sharpen RGB only while keeping crisp binary alpha mask
        rgb_only = out_im.convert("RGB").filter(ImageFilter.UnsharpMask(radius=0.7, percent=65, threshold=3))
        r_ch, g_ch, b_ch = rgb_only.split()
        out_im = Image.merge("RGBA", (r_ch, g_ch, b_ch, out_im.split()[3]))
    return out_im


def tint_brighten(im: Image.Image, brightness: float = 1.0, glow_rgb: Optional[Tuple[int, int, int]] = None, glow_amt: float = 0.0) -> Image.Image:
    """Apply crisp brightness boost or additive energy tint strictly inside opaque pixels."""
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


def draw_hit_spark(size: int, is_blue: bool, step: int, custom_col: Optional[Tuple[int, int, int]] = None) -> Image.Image:
    im = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    c = size // 2
    r = max(1, min(c, step + 1))
    base_rgb = custom_col if custom_col else ((98, 214, 255) if is_blue else (255, 122, 72))
    d.ellipse([c - r, c - r, c + r, c + r], fill=(*base_rgb, 235))
    if r >= 2:
        ir = max(1, r // 2)
        d.ellipse([c - ir, c - ir, c + ir, c + ir], fill=(255, 255, 240, 255))
    return im


def draw_projectile_bolt(w: int, h: int, is_blue: bool) -> Image.Image:
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    cy = h // 2
    c1 = (66, 194, 255, 230) if is_blue else (255, 92, 58, 230)
    c2 = (224, 250, 255, 255) if is_blue else (255, 236, 160, 255)
    d.ellipse([w - 16, cy - 5, w - 2, cy + 5], fill=c1)
    d.polygon([(12, cy), (w - 10, cy - 4), (w - 4, cy), (w - 10, cy + 4)], fill=c1)
    d.ellipse([w - 13, cy - 3, w - 5, cy + 3], fill=c2)
    return im


# ==================== STRUCTURE ANIMATORS (BATCH 2) ====================

def render_tower_frame(
    master: Image.Image, w: int, h: int, is_blue: bool, phase: float, attacking: bool
) -> Image.Image:
    """Render 1x tower frame from Batch 2 master with live hovering spire crystal glow."""
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    sp = crisp_downscale(master, w - 2, h - 3, alpha_thresh=90)
    px = (w - sp.width) // 2
    py = h - sp.height - 1
    draw_soft_shadow(im, w // 2, h - 2, max(6, sp.width // 2 - 2), 3, alpha=105)

    # Animate spire pulse / attack flare on top 34% crystal crown
    pulse = 0.5 + 0.5 * math.sin(phase * math.tau)
    if attacking:
        sp = tint_brighten(sp, brightness=1.08 + 0.16 * pulse,
                           glow_rgb=(110, 224, 255) if is_blue else (255, 134, 72),
                           glow_amt=0.14 + 0.18 * pulse)
    else:
        # Gentle luminance pulse strictly on top spire region
        arr = np.array(sp, dtype=np.float32)
        top_cut = max(1, int(sp.height * 0.36))
        top_mask = arr[:top_cut, :, 3] > 0
        boost = 1.0 + 0.12 * pulse
        arr[:top_cut, :, :3][top_mask] = np.clip(arr[:top_cut, :, :3][top_mask] * boost, 0, 255)
        sp = Image.fromarray(arr.astype(np.uint8), "RGBA")

    im.alpha_composite(sp, (px, py))

    # Subtle glowing spire aura spark when attacking
    if attacking:
        d = ImageDraw.Draw(im)
        cx = w // 2
        sy = max(4, py + int(sp.height * 0.16))
        r = 3 + int(round(pulse * 2))
        aura = (96, 222, 255, 130) if is_blue else (255, 138, 72, 130)
        core = (232, 252, 255, 220) if is_blue else (255, 240, 184, 220)
        d.ellipse([cx - r, sy - r, cx + r, sy + r], fill=aura)
        d.ellipse([cx - 1, sy - 1, cx + 1, sy + 1], fill=core)
    return im


def render_tower_orb_frame(w: int, h: int, is_blue: bool, phase: float, attacking: bool) -> Image.Image:
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    cx = w // 2
    bob = int(round(math.sin(phase * math.tau) * 2.0))
    gy = 10 + bob
    col = (112, 226, 255, 215) if is_blue else (255, 134, 78, 215)
    core = (236, 252, 255, 255) if is_blue else (255, 240, 184, 255)
    r = 4 if attacking else 3
    d.ellipse([cx - r, gy - r, cx + r, gy + r], fill=col)
    d.ellipse([cx - 1, gy - 1, cx + 1, gy + 1], fill=core)
    return im


def render_nexus_frame(
    master: Image.Image, w: int, h: int, is_blue: bool, phase: float, attacking: bool
) -> Image.Image:
    """Render 1x Honor of Kings Crystal (Nexus) from Batch 2 master with levitating crystal bob & shimmer."""
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    sp = crisp_downscale(master, w - 2, h - 4, alpha_thresh=90)
    px = (w - sp.width) // 2
    py = h - sp.height - 2
    draw_soft_shadow(im, w // 2, h - 3, max(12, sp.width // 2 - 3), 5, alpha=110)

    # Split lower pedestal (stationary) vs upper levitating crystal (gentle +-1px bob + gleam)
    split_y = int(sp.height * 0.54)
    pulse = 0.5 + 0.5 * math.sin(phase * math.tau)
    bob = int(round(math.sin(phase * math.tau) * 1.2))

    base_part = sp.crop((0, split_y, sp.width, sp.height))
    top_part = sp.crop((0, 0, sp.width, split_y))

    if attacking:
        top_part = tint_brighten(top_part, brightness=1.10 + 0.16 * pulse,
                                 glow_rgb=(120, 232, 255) if is_blue else (255, 148, 86),
                                 glow_amt=0.14 + 0.18 * pulse)
    else:
        top_part = tint_brighten(top_part, brightness=1.0 + 0.10 * pulse)

    im.alpha_composite(base_part, (px, py + split_y))
    im.alpha_composite(top_part, (px, max(0, py + bob)))

    # Orbiting energy sparkle around crystal
    d = ImageDraw.Draw(im)
    ang = phase * math.tau
    ox = int(round(w / 2 + math.cos(ang) * (sp.width * 0.28)))
    oy = int(round(py + sp.height * 0.34 + math.sin(ang) * 4.0))
    spark = (228, 252, 255, 225) if is_blue else (255, 238, 178, 225)
    if 1 <= ox < w - 1 and 1 <= oy < h - 1:
        d.point([(ox, oy), (ox + 1, oy), (ox, oy + 1)], fill=spark)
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

    # First 5 frames: show fracturing Nexus flashing bright white-gold before shattering
    if t < 0.45:
        sp = crisp_downscale(master, 56, 62, alpha_thresh=90)
        flash = tint_brighten(sp, brightness=1.2 + t * 2.0, glow_rgb=c2, glow_amt=min(0.85, t * 1.8))
        arr = np.array(flash)
        arr[:, :, 3] = (arr[:, :, 3].astype(np.float32) * (1.0 - t * 1.8)).clip(0, 255).astype(np.uint8)
        im.alpha_composite(Image.fromarray(arr, "RGBA"), (cx - sp.width // 2, cy - sp.height // 2))

    # Expanding shockwave ring + flying crystal shards
    r_ring = int(14 + t * (w * 0.44))
    alpha = int((1.0 - t * 0.85) * 245)
    d.ellipse([cx - r_ring, cy - r_ring, cx + r_ring, cy + r_ring], outline=(*c1, alpha), width=4)
    if t < 0.65:
        r_core = int((1.0 - t / 0.65) * 26)
        d.ellipse([cx - r_core, cy - r_core, cx + r_core, cy + r_core], fill=(*c2, int((1 - t) * 240)))
    for k in range(14):
        ang = k * math.tau / 14.0 + t * 0.55
        dist = 10 + t * (w * 0.43) * (0.68 + 0.32 * (k % 3) / 2.0)
        sx = int(cx + math.cos(ang) * dist)
        sy = int(cy + math.sin(ang) * dist)
        sr = max(2, int((1.0 - t) * 8))
        d.polygon([(sx, sy - sr), (sx + sr, sy), (sx, sy + sr), (sx - sr, sy)], fill=(*c1, alpha), outline=(*c2, alpha))
    return im


# ==================== CREATURE / MINION / DRAGON ANIMATOR (BATCHES 3, 4, 5) ====================

def render_unit_frame(
    master: Image.Image,
    w: int,
    h: int,
    state: str,
    idx: int,
    total: int,
    *,
    alt_attack_master: Optional[Image.Image] = None,
    glow_rgb: Optional[Tuple[int, int, int]] = None,
    floating: bool = False,
    water_base: bool = False,
    flip_x: bool = False,
) -> Image.Image:
    """
    Animate any approved pixel-art master into a crisp 1x native frame strictly bounded inside (w, h).
    Supports evolved attack swaps (Tyrant -> Shadow Tyrant, Overlord -> Shadow Overlord)!
    """
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    phase = idx / max(1, total)

    # Choose active master (swap to Shadow Tyrant / Shadow Overlord on strike frames!)
    is_strike = state.startswith("attack") and (1 <= idx <= max(1, total - 2))
    src = alt_attack_master if (alt_attack_master is not None and is_strike) else master
    if flip_x:
        src = src.transpose(Image.Transpose.FLIP_LEFT_RIGHT)

    # Compute motion deltas strictly bounded inside canvas
    dx = 0
    dy = 0
    sx = 1.0
    sy = 1.0
    bright = 1.0
    glow_amt = 0.0
    fade = 1.0

    margin_x = 2 if w >= 24 else 1
    margin_y = 3 if h >= 24 else 2
    max_w = max(4, w - margin_x * 2)
    max_h = max(4, h - margin_y)

    if state in ("idle", "base"):
        if state == "idle" and total > 1:
            s_wave = math.sin(phase * math.tau)
            if floating:
                dy = int(round(s_wave * (2.0 if h >= 30 else 1.0))) - 1
            else:
                # Subtle breathing squash-and-stretch
                sy = 1.0 + 0.03 * s_wave
                sx = 1.0 - 0.02 * s_wave
                if water_base:
                    dy = int(round(s_wave * 1.0))
    elif state == "run":
        hop = abs(math.sin(phase * math.tau))
        dy = -int(round(hop * (2.0 if h >= 28 else 1.0)))
        stride = math.sin(phase * math.tau)
        dx = int(round(stride * (1.5 if w >= 28 else 1.0)))
        sy = 1.0 + 0.04 * hop
    elif state.startswith("attack"):
        # Windup (0) -> Strike lunge (1..total-2) -> Recover (last)
        dir_sign = -1 if state == "attack_left" else 1
        step_mag = max(1, min(5, w // 12))
        if idx == 0:
            dx = -dir_sign * max(1, step_mag // 2)
            sx = 0.96
            sy = 1.04
        elif is_strike:
            dx = dir_sign * step_mag
            dy = -1 if h >= 24 else 0
            sx = 1.04
            sy = 0.97
            bright = 1.12
            glow_amt = 0.22 if glow_rgb else 0.0
        else:
            dx = dir_sign * max(1, step_mag // 3)
    elif state == "hit":
        dx = -1
        bright = 1.35
        glow_rgb = (255, 255, 255)
        glow_amt = 0.45
    elif state == "dead":
        t = (idx + 1) / max(1, total)
        sy = max(0.35, 1.0 - t * 0.58)
        sx = min(1.12, 1.0 + t * 0.10)
        dy = int(round(t * (h * 0.14)))
        fade = max(0.12, 1.0 - max(0.0, (t - 0.25) / 0.75) * 0.88)
        bright = max(0.45, 1.0 - t * 0.45)

    # Slightly tighter alpha threshold on tiny minions so outlines stay crisp & punchy
    a_thresh = 85 if max(w, h) <= 25 else 98
    sp = crisp_downscale(src, max_w, max_h, scale_x=sx, scale_y=sy, alpha_thresh=a_thresh)

    if bright != 1.0 or (glow_rgb and glow_amt > 0.0):
        sp = tint_brighten(sp, brightness=bright, glow_rgb=glow_rgb, glow_amt=glow_amt)

    if fade < 0.99:
        arr = np.array(sp)
        arr[:, :, 3] = (arr[:, :, 3].astype(np.float32) * fade).astype(np.uint8)
        sp = Image.fromarray(arr, "RGBA")

    # Compute placement clamped strictly inside (0..w, 0..h)
    px = max(0, min(w - sp.width, (w - sp.width) // 2 + dx))
    base_bottom = h - (4 if floating else 1)
    py = max(0, min(h - sp.height, base_bottom - sp.height + dy))

    # Crisp ground contact shadow (skip for water-ring Overlord which has its own glowing pool!)
    if not water_base:
        sh_rx = max(3, int(sp.width * 0.34 * (1.0 - (0.45 if state == "dead" else 0.0))))
        sh_ry = max(1, min(4, h // 16))
        sh_alpha = int((75 if floating else 105) * fade)
        draw_soft_shadow(im, max(sh_rx, min(w - sh_rx - 1, px + sp.width // 2)), h - 2, sh_rx, sh_ry, alpha=sh_alpha)

    im.alpha_composite(sp, (px, py))

    # Crisp directional energy slash/flash accent on strike frames for bosses & elite units
    if is_strike and glow_rgb and w >= 26:
        d = ImageDraw.Draw(im)
        dir_sign = -1 if state == "attack_left" else 1
        ex = max(2, min(w - 3, px + (sp.width - 2 if dir_sign > 0 else 2)))
        ey = max(2, min(h - 3, py + sp.height // 2))
        sr = max(2, min(6, w // 14))
        d.ellipse([ex - sr, ey - sr, ex + sr, ey + sr], fill=(*glow_rgb, 140))
        d.ellipse([ex - max(1, sr // 2), ey - max(1, sr // 2), ex + max(1, sr // 2), ey + max(1, sr // 2)], fill=(255, 255, 245, 220))

    return im


# ==================== SHEET BUILDERS ====================

def build_minion_sheet(masters: Dict[str, Image.Image]) -> Tuple[Image.Image, dict]:
    """Build exact 0.8.0 UI_aseprite/minion#sheet & #anim matching all 36 animation tags!"""
    anims: Dict[str, Tuple[float, List[Image.Image]]] = {}

    def seq(mkey: str, w: int, h: int, state: str, count: int, dur: float, glow: Tuple[int, int, int]):
        m = masters[mkey]
        return (dur, [render_unit_frame(m, w, h, state, i, count, glow_rgb=glow) for i in range(count)])

    for team in ("blue", "red"):
        is_b = team == "blue"
        glow = (116, 224, 255) if is_b else (255, 134, 82)
        vg_glow = (196, 134, 255)

        anims[f"melee_{team}_idle"] = seq(f"minion_melee_{team}", 19, 17, "idle", 1, 0.12, glow)
        anims[f"melee_{team}_run"] = seq(f"minion_melee_{team}", 17 if is_b else 19, 17, "run", 4, 0.10, glow)
        anims[f"melee_{team}_attack"] = seq(f"minion_melee_{team}", 19, 17, "attack", 4, 0.08, glow)
        anims[f"melee_{team}_dead"] = seq(f"minion_melee_{team}", 19, 17, "dead", 3, 0.08, glow)

        anims[f"range_{team}_idle"] = seq(f"minion_range_{team}", 15, 19, "idle", 1, 0.12, glow)
        anims[f"range_{team}_run"] = seq(f"minion_range_{team}", 15, 19, "run", 4, 0.10, glow)
        anims[f"range_{team}_attack"] = seq(f"minion_range_{team}", 15, 19, "attack", 4, 0.08, glow)
        anims[f"range_{team}_dead"] = seq(f"minion_range_{team}", 15, 19, "dead", 3, 0.08, glow)

        # Morgard-buffed minions -> Overlord Vanguards (melee) & Dragon Cannons (ranged)!
        anims[f"melee_{team}_morgard_idle"] = seq(f"minion_vanguard_{team}", 23, 25, "idle", 1, 0.12, vg_glow)
        anims[f"melee_{team}_morgard_run"] = seq(f"minion_vanguard_{team}", 21, 25, "run", 4, 0.10, vg_glow)
        anims[f"melee_{team}_morgard_attack"] = seq(f"minion_vanguard_{team}", 21, 25, "attack", 4, 0.08, vg_glow)
        anims[f"melee_{team}_morgard_dead"] = seq(f"minion_vanguard_{team}", 23, 25, "dead", 3, 0.08, vg_glow)

        anims[f"range_{team}_morgard_idle"] = seq(f"minion_cannon_{team}", 19, 25, "idle", 1, 0.12, glow)
        anims[f"range_{team}_morgard_run"] = seq(f"minion_cannon_{team}", 19, 25, "run", 4, 0.10, glow)
        anims[f"range_{team}_morgard_attack"] = seq(f"minion_cannon_{team}", 19, 25, "attack", 4, 0.08, glow)
        anims[f"range_{team}_morgard_dead"] = seq(f"minion_cannon_{team}", 19, 25, "dead", 3, 0.08, glow)

        anims[f"{team}_projectile"] = (0.08, [draw_hit_spark(9, is_b, i + 1) for i in range(3)])
        anims[f"{team}_hit_effect"] = (0.06, [draw_hit_spark(11, is_b, i + 1) for i in range(3)])

    return pack_fanim(anims)


def build_standard_champion_unit(
    masters: Dict[str, Image.Image],
    mkey: str,
    w: int,
    h: int,
    *,
    is_tower: bool = False,
    is_blue: bool = True,
    floating: bool = False,
    glow_rgb: Optional[Tuple[int, int, int]] = None,
) -> Tuple[Image.Image, dict]:
    """Build standard champion-style #sheet/#anim (idle, run, attack, hit, dead) for spawn_unit."""
    if is_tower:
        tm = masters["tower_blue" if is_blue else "tower_red"]
        idle = [render_tower_frame(tm, w, h, is_blue, i / 6.0, False) for i in range(6)]
        atk = [render_tower_frame(tm, w, h, is_blue, i / 4.0, True) for i in range(4)]
        hit = [render_unit_frame(tm, w, h, "hit", 0, 1)]
        dead = [render_unit_frame(tm, w, h, "dead", i, 4) for i in range(4)]
        return pack_fanim({
            "idle": (0.12, idle),
            "run": (0.12, idle[:4]),
            "attack": (0.08, atk),
            "hit": (0.08, hit),
            "dead": (0.08, dead),
        })

    m = masters[mkey]
    return pack_fanim({
        "idle": (0.12, [render_unit_frame(m, w, h, "idle", i, 4, floating=floating, glow_rgb=glow_rgb) for i in range(4)]),
        "run": (0.10, [render_unit_frame(m, w, h, "run", i, 4, floating=floating, glow_rgb=glow_rgb) for i in range(4)]),
        "attack": (0.08, [render_unit_frame(m, w, h, "attack", i, 4, floating=floating, glow_rgb=glow_rgb) for i in range(4)]),
        "hit": (0.08, [render_unit_frame(m, w, h, "hit", 0, 1, floating=floating)]),
        "dead": (0.08, [render_unit_frame(m, w, h, "dead", i, 4, floating=floating) for i in range(4)]),
    })


def build_hud_atlas(masters: Dict[str, Image.Image]) -> Image.Image:
    """Compact 240x48 pixel-art HUD & Summoner Spell atlas (10 spells row 0 + 8 real miniature objective portraits row 1)."""
    atlas = Image.new("RGBA", (240, 48), (0, 0, 0, 0))
    d = ImageDraw.Draw(atlas)

    # Row 0: 10 Summoner Spells (24x24 each):
    # 0=Flash, 1=Smite, 2=Execute, 3=Purify, 4=Heal, 5=Weaken, 6=Frenzy, 7=Sprint, 8=Disrupt, 9=Stun
    spell_cols = [
        ((244, 206, 72, 255), (255, 248, 188, 255)),  # Flash
        ((232, 138, 46, 255), (255, 224, 124, 255)),  # Smite
        ((212, 48, 48, 255),  (255, 184, 152, 255)),  # Execute
        ((86, 198, 242, 255), (222, 250, 255, 255)),  # Purify
        ((64, 198, 108, 255), (206, 255, 214, 255)),  # Heal
        ((164, 96, 212, 255), (232, 198, 255, 255)),  # Weaken
        ((232, 68, 86, 255),  (255, 196, 156, 255)),  # Frenzy
        ((74, 168, 244, 255), (214, 244, 255, 255)),  # Sprint
        ((198, 114, 242, 255), (246, 218, 255, 255)), # Disrupt
        ((238, 184, 62, 255), (255, 242, 178, 255)),  # Stun
    ]
    for i, (c1, c2) in enumerate(spell_cols):
        x0 = i * 24
        d.rounded_rectangle([x0 + 1, 1, x0 + 22, 22], radius=4, fill=(24, 28, 40, 240), outline=c1, width=2)
        d.polygon([(x0 + 12, 5), (x0 + 18, 12), (x0 + 12, 19), (x0 + 6, 12)], fill=c1)
        d.ellipse([x0 + 9, 9, x0 + 15, 15], fill=c2)

    # Row 1: Objective icons (0=Tyrant, 1=Overlord, 2=StormDragon, 3=BlueBuff, 4=RedBuff, 5=Portal, 6=HealPack, 7=VisionSpirit)
    obj_specs = [
        ("tyrant",          (236, 188, 72, 255)),
        ("shadow_overlord", (174, 104, 242, 255)),
        ("storm_dragon",    (102, 214, 255, 255)),
        ("blue_buff",       (74, 178, 255, 255)),
        ("red_buff",        (242, 86, 62, 255)),
        ("space_spirit",    (78, 224, 236, 255)),
        (None,              (78, 214, 118, 255)),  # Heal Pack
        (None,              (232, 218, 124, 255)), # Vision Spirit
    ]
    for i, (mkey, col) in enumerate(obj_specs):
        x0 = i * 24
        d.ellipse([x0 + 1, 25, x0 + 22, 46], fill=(18, 24, 36, 240), outline=col, width=2)
        if mkey and mkey in masters:
            mini = crisp_downscale(masters[mkey], 16, 16, alpha_thresh=80)
            atlas.alpha_composite(mini, (x0 + 12 - mini.width // 2, 36 - mini.height // 2))
        else:
            d.ellipse([x0 + 7, 31, x0 + 16, 40], fill=col)
            if i == 6:  # Green cross for Heal Pack
                d.rectangle([x0 + 10, 32, x0 + 13, 39], fill=(232, 255, 236, 255))
                d.rectangle([x0 + 8, 34, x0 + 15, 37], fill=(232, 255, 236, 255))
    return atlas


# ==================== ORIGINAL LIGHTWEIGHT SYNTHESIZED SFX ====================

def write_wav(path: Path, samples: np.ndarray, sr: int = 22050) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pcm = np.clip(samples * 32767.0, -32767, 32767).astype(np.int16)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())


def synth_sfx(name: str, sr: int = 22050) -> np.ndarray:
    """Pure-DSP 100% original crisp game SFX (tiny ~15-40 KB .wav each, zero copyright risk)."""
    rng = np.random.default_rng(abs(hash(name)) % (2**32))

    def tone(freqs: List[Tuple[float, float, float]], dur: float) -> np.ndarray:
        t = np.linspace(0.0, dur, int(sr * dur), endpoint=False)
        sig = np.zeros_like(t)
        for f0, f1, amp in freqs:
            f = np.linspace(f0, f1, len(t))
            phase = 2.0 * np.pi * np.cumsum(f) / sr
            sig += amp * np.sin(phase)
        env = np.minimum(1.0, t / 0.015) * np.exp(-t * (4.5 / max(0.15, dur)))
        return sig * env * 0.45

    if name == "kg_game_start":
        parts = [tone([(f, f * 1.005, 0.7), (f * 2, f * 2, 0.25)], 0.24) for f in (523.25, 659.25, 783.99, 1046.5)]
        return np.concatenate(parts)
    if name == "kg_tyrant":
        return tone([(180, 95, 0.7), (360, 190, 0.35), (540, 280, 0.2)], 0.55)
    if name == "kg_overlord":
        return tone([(130, 68, 0.8), (260, 136, 0.4), (390, 200, 0.2)], 0.65)
    if name == "kg_storm_dragon":
        t = np.linspace(0.0, 0.75, int(sr * 0.75), endpoint=False)
        noise = rng.normal(0.0, 0.22, len(t)) * np.exp(-t * 5.0)
        return tone([(110, 58, 0.75), (880, 440, 0.25)], 0.75) + noise
    if name == "kg_buff_get":
        return np.concatenate([tone([(587.3, 587.3, 0.6)], 0.12), tone([(880.0, 880.0, 0.7)], 0.22)])
    if name == "kg_portal":
        return tone([(320, 960, 0.55), (640, 1280, 0.3)], 0.45)
    if name == "kg_heal_pack":
        return np.concatenate([tone([(523.2, 659.2, 0.55)], 0.14), tone([(784.0, 1046.5, 0.5)], 0.20)])
    if name == "kg_smite":
        t = np.linspace(0.0, 0.28, int(sr * 0.28), endpoint=False)
        crack = rng.normal(0.0, 0.35, len(t)) * np.exp(-t * 18.0)
        return tone([(1100, 220, 0.6)], 0.28) + crack
    if name == "kg_execute":
        return tone([(620, 140, 0.75), (310, 85, 0.45)], 0.30)
    if name == "kg_flash":
        return tone([(700, 1500, 0.5), (1400, 2200, 0.25)], 0.18)
    if name == "kg_turret_warn":
        return np.concatenate([tone([(740, 740, 0.6)], 0.12), tone([(554, 554, 0.6)], 0.18)])
    if name == "kg_crystal_warn":
        return np.concatenate([tone([(880, 880, 0.7)], 0.14), tone([(659, 659, 0.7)], 0.14), tone([(880, 880, 0.7)], 0.20)])
    return tone([(440, 660, 0.5)], 0.2)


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

    # 1. Native Towers, Orbs & Nexus Crystals (Batch 2)
    for team, is_b in [("blue", True), ("red", False)]:
        tm = masters[f"tower_{team}"]
        nm = masters[f"nexus_{team}"]

        t_sheet, t_anim = pack_fanim({
            "idle": (0.12, [render_tower_frame(tm, 31, 63, is_b, i / 8.0, False) for i in range(8)]),
            "attack": (0.08, [render_tower_frame(tm, 31, 63, is_b, i / 6.0, True) for i in range(6)]),
            "hit_effect": (0.08, [draw_hit_spark(7 + i * 2 if i < 4 else 19, is_b, i + 1) for i in range(5)]),
            "attack_projectile": (0.08, [draw_projectile_bolt(64, 21, is_b)]),
        })
        generated.append((f"ingame/{team}_tower", save_sheet_and_fanim(roots, f"aseprite_resources/ingame/{team}_tower", t_sheet, t_anim)))

        o_sheet, o_anim = pack_fanim({
            "idle": (0.12, [render_tower_orb_frame(13, 59, is_b, i / 8.0, False) for i in range(8)]),
            "attack": (0.08, [render_tower_orb_frame(13, 59, is_b, i / 6.0, True) for i in range(6)]),
            "hit_effect": (0.08, [draw_hit_spark(7, is_b, i + 1) for i in range(5)]),
            "attack_projectile": (0.08, [draw_projectile_bolt(64, 21, is_b)]),
        })
        generated.append((f"ingame/{team}_tower_orb", save_sheet_and_fanim(roots, f"aseprite_resources/ingame/{team}_tower_orb", o_sheet, o_anim)))

        n_sheet, n_anim = pack_fanim({
            "idle": (0.12, [render_nexus_frame(nm, 57, 65, is_b, i / 8.0, False) for i in range(8)]),
            "attack": (0.08, [render_nexus_frame(nm, 57, 65, is_b, i / 6.0, True) for i in range(6)]),
            "hit_effect": (0.08, [draw_hit_spark(3, is_b, 1) for _ in range(5)]),
            "attack_projectile": (0.08, [draw_hit_spark(3, is_b, 1)]),
        })
        generated.append((f"ingame/{team}_nexus", save_sheet_and_fanim(roots, f"aseprite_resources/ingame/{team}_nexus", n_sheet, n_anim)))

        no_sheet, no_anim = pack_fanim({
            "idle": (0.12, [render_tower_orb_frame(31, 65, is_b, i / 8.0, False) for i in range(8)]),
            "attack": (0.08, [render_tower_orb_frame(31, 65, is_b, i / 6.0, True) for i in range(6)]),
            "hit_effect": (0.08, [draw_hit_spark(3, is_b, 1) for _ in range(5)]),
            "attack_projectile": (0.08, [draw_hit_spark(3, is_b, 1)]),
        })
        generated.append((f"ingame/{team}_nexus_orb", save_sheet_and_fanim(roots, f"aseprite_resources/ingame/{team}_nexus_orb", no_sheet, no_anim)))

        nd_sheet, nd_anim = pack_fanim({
            "destroy": (0.07, [draw_nexus_destroy_frame(nm, 157, 165, is_b, i, 13) for i in range(13)]),
        })
        generated.append((f"ingame/{team}_nexus_destroy_effect", save_sheet_and_fanim(roots, f"aseprite_resources/ingame/{team}_nexus_destroy_effect", nd_sheet, nd_anim)))

    # 2. Native Minions — all 36 tags (Batch 3)
    m_sheet, m_anim = build_minion_sheet(masters)
    generated.append(("UI_aseprite/minion", save_sheet_and_fanim(roots, "aseprite_resources/UI_aseprite/minion", m_sheet, m_anim)))

    # 3. Native 4 Jungle Camps: Rhino (Red Buff), Mushroom (Blue Buff), Stump (Lizard), Bee (Firebird) (Batch 4)
    jungle_specs = [
        ("rhino",    "red_buff",  (59, 45), (59, 43), (57, 45), (59, 45), 4, 8, 5, 4, (255, 148, 64), False),
        ("mushroom", "blue_buff", (41, 43), (43, 41), (45, 43), (43, 41), 4, 8, 5, 4, (112, 232, 255), False),
        ("stump",    "lizard",    (33, 41), (35, 41), (39, 41), (35, 41), 4, 8, 5, 4, (108, 224, 196), False),
        ("bee",      "bird",      (27, 23), (27, 23), (29, 21), (25, 31), 16, 16, 5, 4, (255, 174, 72), False),
    ]
    for name, mkey, si, sr_sz, sa, sd, ci, cr, ca, cd, glow, flt in jungle_specs:
        m = masters[mkey]
        sh, an = pack_fanim({
            "idle": (0.12, [render_unit_frame(m, *si, "idle", i, ci, floating=flt) for i in range(ci)]),
            "run": (0.10, [render_unit_frame(m, *sr_sz, "run", i, cr, floating=flt) for i in range(cr)]),
            "attack": (0.08, [render_unit_frame(m, *sa, "attack", i, ca, floating=flt, glow_rgb=glow) for i in range(ca)]),
            "dead": (0.09, [render_unit_frame(m, *sd, "dead", i, cd, floating=flt) for i in range(cd)]),
        })
        generated.append((f"ingame/{name}", save_sheet_and_fanim(roots, f"aseprite_resources/ingame/{name}", sh, an)))

    # 4. Native Epic Dragons: Serpen (Tyrant -> Shadow Tyrant strike) & Epic (Overlord -> Shadow Overlord strike) (Batch 5)
    tyrant_m = masters["tyrant"]
    shadow_tyrant_m = masters["shadow_tyrant"]
    serp_sh, serp_an = pack_fanim({
        "base": (0.12, [render_unit_frame(tyrant_m, 59, 79, "base", 0, 1)]),
        "idle": (0.14, [render_unit_frame(tyrant_m, 59, 79, "idle", i, 4) for i in range(4)]),
        "attack": (0.08, [render_unit_frame(tyrant_m, 59, 75, "attack", i, 5,
                                            alt_attack_master=shadow_tyrant_m, glow_rgb=(116, 232, 255)) for i in range(5)]),
        "dead": (0.08, [render_unit_frame(tyrant_m, 59, 79, "dead", i, 8) for i in range(8)]),
    })
    generated.append(("ingame/serpen", save_sheet_and_fanim(roots, "aseprite_resources/ingame/serpen", serp_sh, serp_an)))

    overlord_m = masters["overlord"]
    shadow_overlord_m = masters["shadow_overlord"]
    epic_sh, epic_an = pack_fanim({
        "base": (0.12, [render_unit_frame(overlord_m, 109, 129, "base", 0, 1, water_base=True)]),
        "idle": (0.16, [render_unit_frame(overlord_m, 109, 133, "idle", i, 4, water_base=True) for i in range(4)]),
        "attack_left": (0.08, [render_unit_frame(overlord_m, 109, 133, "attack_left", i, 5,
                                                 alt_attack_master=shadow_overlord_m, glow_rgb=(196, 126, 255),
                                                 water_base=True) for i in range(5)]),
        "attack_right": (0.08, [render_unit_frame(overlord_m, 109, 133, "attack_right", i, 5,
                                                  alt_attack_master=shadow_overlord_m, glow_rgb=(196, 126, 255),
                                                  water_base=True, flip_x=True) for i in range(5)]),
        "attack_target_effect": (0.06, [draw_hit_spark(31 + (i % 3) * 6, False, i + 2, custom_col=(186, 114, 255)) for i in range(7)]),
        "dead": (0.07, [render_unit_frame(shadow_overlord_m, 109, 137, "dead", i, 13, water_base=True) for i in range(13)]),
    })
    generated.append(("ingame/epic", save_sheet_and_fanim(roots, "aseprite_resources/ingame/epic", epic_sh, epic_an)))

    # 5. Custom Native-1x Units for spawn_unit (16 units: Mid HG Towers, Wolf, Boar, Space Spirit, Red Falcon, Siege/Super/Vanguard)
    custom_units = [
        # (uname, mkey, size, is_tower, is_blue, floating, glow_rgb)
        ("kg_mid_tower_blue",      "tower_blue",                 (31, 63), True,  True,  False, (112, 224, 255)),
        ("kg_mid_tower_red",       "tower_red",                  (31, 63), True,  False, False, (255, 132, 78)),
        ("kg_wolf",                "wolf",                       (41, 39), False, True,  False, (186, 124, 255)),
        ("kg_boar",                "boar",                       (39, 33), False, True,  False, (242, 184, 126)),
        ("kg_space_spirit",        "space_spirit",               (25, 35), False, True,  True,  (124, 236, 255)),
        ("kg_red_falcon",          "red_falcon",                 (37, 33), False, False, True,  (255, 166, 78)),
        ("kg_ballista_blue",       "minion_ballista_blue",       (29, 29), False, True,  False, (116, 224, 255)),
        ("kg_ballista_red",        "minion_ballista_red",        (29, 29), False, False, False, (255, 134, 82)),
        ("kg_cannon_blue",         "minion_cannon_blue",         (31, 31), False, True,  False, (116, 224, 255)),
        ("kg_cannon_red",          "minion_cannon_red",          (31, 31), False, False, False, (255, 134, 82)),
        ("kg_super_blue",          "minion_super_blue",          (33, 35), False, True,  False, (116, 224, 255)),
        ("kg_super_red",           "minion_super_red",           (33, 35), False, False, False, (255, 134, 82)),
        ("kg_vanguard_blue",       "minion_vanguard_blue",       (37, 39), False, True,  False, (196, 126, 255)),
        ("kg_vanguard_red",        "minion_vanguard_red",        (37, 39), False, False, False, (255, 128, 168)),
        ("kg_storm_vanguard_blue", "minion_storm_vanguard_blue", (41, 43), False, True,  False, (124, 236, 255)),
        ("kg_storm_vanguard_red",  "minion_storm_vanguard_red",  (41, 43), False, False, False, (255, 174, 92)),
    ]
    for uname, mkey, sz, is_tw, is_b, flt, glow in custom_units:
        sh, an = build_standard_champion_unit(
            masters, mkey, sz[0], sz[1], is_tower=is_tw, is_blue=is_b, floating=flt, glow_rgb=glow
        )
        generated.append((f"champions/{uname}", save_sheet_and_fanim(roots, f"aseprite_resources/champions/{uname}", sh, an)))

    # 6. Compact HUD & Summoner Spell Icon Atlas (with real miniature boss/buff icons!)
    hud = build_hud_atlas(masters)
    for r in roots:
        p = r / "aseprite_resources/ingame/kg_hud#sheet.png"
        p.parent.mkdir(parents=True, exist_ok=True)
        hud.save(p, optimize=True)
    generated.append(("ingame/kg_hud", hud.size))

    # 7. Original Lightweight Synthesized SFX (.wav) + custom_voices drop-in folder
    sfx_names = [
        "kg_game_start", "kg_tyrant", "kg_overlord", "kg_storm_dragon",
        "kg_buff_get", "kg_portal", "kg_heal_pack", "kg_smite",
        "kg_execute", "kg_flash", "kg_turret_warn", "kg_crystal_warn",
    ]
    for sn in sfx_names:
        samples = synth_sfx(sn)
        for r in roots:
            write_wav(r / f"sound/sfx/{sn}.wav", samples)

    voice_readme = """# 王者峡谷自定义语音包目录 / Custom Voice Pack Folder

为了遵守 Steam 创意工坊版权规范，本模组本体仅打包 100% 原创轻量提示音效。
如果你想使用自己收藏的王者荣耀官方语音播报，只需将 `.wav` 或 `.mp3` 文件按以下文件名放入本目录即可自动接管播报（无需重启配置，或在游戏内战术面板「峡谷规则」页勾选开启）：

- game_start.mp3 / .wav          开局播报（欢迎来到王者荣耀 / 敌军还有5秒到达战场）
- tyrant_spawn.mp3 / .wav        暴君 / 暗影暴君刷新
- overlord_spawn.mp3 / .wav      主宰 / 暗影主宰刷新
- storm_dragon_spawn.mp3 / .wav  风暴龙王降临
- tyrant_kill.mp3 / .wav         击杀暴君 / 暗影暴君
- overlord_kill.mp3 / .wav       击杀主宰 / 暗影主宰
- storm_dragon_kill.mp3 / .wav   击杀风暴龙王
- turret_attacked.mp3 / .wav     我方防御塔正在被攻击
- crystal_attacked.mp3 / .wav    我方水晶正在被攻击
- portal_open.mp3 / .wav         原初法阵激活
"""
    for r in roots:
        vp = r / "custom_voices/README.txt"
        vp.parent.mkdir(parents=True, exist_ok=True)
        vp.write_text(voice_readme, encoding="utf-8")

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

    print(f"[OK] Packed {len(generated)} native 1x sprite sheets from approved pixel-art masters, {fanim_count} verified .fanim files, {len(sfx_names)} original SFX.")
    print(f"[BUDGET] Total PNGs: {len(all_pngs)}, In-game RGBA VRAM: {ingame_mib:.2f} MiB (Total incl. preview/thumb: {total_mib:.2f} MiB, Limit: < 50.00 MiB)")
    assert ingame_mib < 50.0, f"In-game VRAM budget exceeded: {ingame_mib:.2f} MiB!"


if __name__ == "__main__":
    main()
