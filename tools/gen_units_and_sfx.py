#!/usr/bin/env python3
"""
King's Gorge (王者峡谷) Native 1x Pixel-Art Unit Sprites, .fanim Specs & Original Synthesized SFX.

Every sprite sheet is authored strictly at TFM2's native 1x pixel scale (zero 3x/4x supersampling
bloat, zero runtime vtable/display hooks) and matches 0.8.0 exact animation tag names and frame bounds.
"""

from __future__ import annotations

import argparse
import json
import math
import struct
import wave
from pathlib import Path
from typing import Callable, Dict, List, Tuple

import numpy as np
from PIL import Image, ImageDraw

# Helper to pack animated sequences horizontally with 1px gap into a single sprite sheet + .fanim JSON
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


# ==================== PIXEL-ART DRAWERS ====================

def draw_tower_frame(w: int, h: int, is_blue: bool, phase: float, attacking: bool) -> Image.Image:
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    cx = w // 2
    if is_blue:
        stone_d, stone_m, stone_l = (66, 86, 102, 255), (126, 148, 164, 255), (192, 210, 222, 255)
        gem_d, gem_m, gem_l = (32, 134, 212, 255), (86, 206, 255, 255), (210, 248, 255, 255)
        trim = (212, 184, 108, 255)
    else:
        stone_d, stone_m, stone_l = (88, 52, 46, 255), (148, 96, 78, 255), (206, 152, 122, 255)
        gem_d, gem_m, gem_l = (196, 48, 38, 255), (255, 114, 68, 255), (255, 226, 154, 255)
        trim = (224, 166, 78, 255)
    out = (24, 26, 32, 255)

    # Stepped Chang'an stone pedestal (bottom)
    d.rectangle([cx - 11, h - 10, cx + 11, h - 2], fill=stone_d, outline=out)
    d.rectangle([cx - 9, h - 14, cx + 9, h - 9], fill=stone_m, outline=out)
    d.line([(cx - 8, h - 13), (cx + 8, h - 13)], fill=stone_l)
    # Tapered carved tower body
    d.polygon([(cx - 7, h - 14), (cx + 7, h - 14), (cx + 5, 24), (cx - 5, 24)], fill=stone_m, outline=out)
    d.line([(cx - 4, 25), (cx - 5, h - 15)], fill=stone_l)
    d.line([(cx + 4, 25), (cx + 5, h - 15)], fill=stone_d)
    # Gold collar & carved eaves
    d.rectangle([cx - 9, 21, cx + 9, 25], fill=trim, outline=out)
    d.polygon([(cx - 10, 21), (cx + 10, 21), (cx + 7, 16), (cx - 7, 16)], fill=stone_l, outline=out)
    # Vertical energy inlay along shaft
    d.rectangle([cx - 1, 28, cx + 1, h - 18], fill=gem_m if attacking else gem_d)
    # Floating spirit crystal hovering above eaves
    bob = int(round(math.sin(phase * math.tau) * 2.0))
    gy = 10 + bob
    r = 5 if attacking else 4
    if attacking:
        d.ellipse([cx - r - 2, gy - r - 2, cx + r + 2, gy + r + 2], fill=(gem_m[0], gem_m[1], gem_m[2], 120))
    d.polygon([(cx, gy - r - 1), (cx + r, gy), (cx, gy + r + 1), (cx - r, gy)], fill=gem_m, outline=out)
    d.polygon([(cx, gy - r + 1), (cx + r - 2, gy), (cx, gy + r - 1), (cx - r + 2, gy)], fill=gem_l)
    return im


def draw_tower_orb_frame(w: int, h: int, is_blue: bool, phase: float, attacking: bool) -> Image.Image:
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    cx = w // 2
    bob = int(round(math.sin(phase * math.tau) * 2.0))
    gy = 10 + bob
    col = (118, 226, 255, 220) if is_blue else (255, 138, 86, 220)
    core = (232, 252, 255, 255) if is_blue else (255, 236, 178, 255)
    r = 4 if attacking else 3
    d.ellipse([cx - r, gy - r, cx + r, gy + r], fill=col)
    d.ellipse([cx - 1, gy - 1, cx + 1, gy + 1], fill=core)
    return im


def draw_projectile_bolt(w: int, h: int, is_blue: bool) -> Image.Image:
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    cy = h // 2
    c1 = (66, 184, 255, 220) if is_blue else (255, 92, 58, 220)
    c2 = (218, 248, 255, 255) if is_blue else (255, 232, 152, 255)
    d.ellipse([w - 16, cy - 5, w - 2, cy + 5], fill=c1)
    d.polygon([(12, cy), (w - 10, cy - 4), (w - 4, cy), (w - 10, cy + 4)], fill=c1)
    d.ellipse([w - 13, cy - 3, w - 5, cy + 3], fill=c2)
    return im


def draw_hit_spark(size: int, is_blue: bool, step: int) -> Image.Image:
    im = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    c = size // 2
    r = max(1, min(c, step + 1))
    col = (98, 214, 255, 235) if is_blue else (255, 122, 72, 235)
    d.ellipse([c - r, c - r, c + r, c + r], fill=col)
    if r >= 2:
        d.ellipse([c - r // 2, c - r // 2, c + r // 2, c + r // 2], fill=(255, 255, 240, 255))
    return im


def draw_nexus_frame(w: int, h: int, is_blue: bool, phase: float, attacking: bool) -> Image.Image:
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    cx = w // 2
    out = (22, 24, 32, 255)
    if is_blue:
        st_d, st_m, st_l = (66, 84, 102, 255), (144, 166, 182, 255), (212, 226, 234, 255)
        c_d, c_m, c_l = (34, 134, 224, 255), (86, 210, 255, 255), (222, 250, 255, 255)
    else:
        st_d, st_m, st_l = (92, 52, 46, 255), (162, 102, 80, 255), (222, 164, 128, 255)
        c_d, c_m, c_l = (198, 46, 36, 255), (255, 110, 62, 255), (255, 234, 162, 255)
    gold = (222, 188, 104, 255)

    # Grand octagonal stone base + 4 winged pylons
    d.ellipse([cx - 24, h - 22, cx + 24, h - 3], fill=st_d, outline=out)
    d.ellipse([cx - 20, h - 24, cx + 20, h - 7], fill=st_m, outline=gold)
    d.ellipse([cx - 14, h - 22, cx + 14, h - 10], fill=st_l)
    # 4 flanking crystal-cradle claws
    for sx in (-1, 1):
        d.polygon([(cx + sx * 16, h - 16), (cx + sx * 21, h - 28), (cx + sx * 15, h - 34), (cx + sx * 11, h - 18)], fill=st_m, outline=out)
        d.line([(cx + sx * 15, h - 32), (cx + sx * 13, h - 19)], fill=gold)

    # Levitating giant Honor of Kings Crystal!
    bob = int(round(math.sin(phase * math.tau) * 3.0))
    cy = 24 + bob
    if attacking:
        d.ellipse([cx - 15, cy - 17, cx + 15, cy + 17], fill=(c_m[0], c_m[1], c_m[2], 95))
    d.polygon([(cx, cy - 17), (cx + 11, cy - 2), (cx, cy + 16), (cx - 11, cy - 2)], fill=c_d, outline=out)
    d.polygon([(cx, cy - 15), (cx + 8, cy - 2), (cx, cy + 13), (cx - 8, cy - 2)], fill=c_m)
    d.polygon([(cx - 1, cy - 12), (cx + 3, cy - 3), (cx - 1, cy + 8), (cx - 5, cy - 3)], fill=c_l)
    # Orbiting gold ring
    d.arc([cx - 16, cy - 4, cx + 16, cy + 8], start=10, end=170, fill=gold, width=2)
    return im


def draw_nexus_destroy_frame(w: int, h: int, is_blue: bool, idx: int, total: int) -> Image.Image:
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    cx, cy = w // 2, h // 2
    t = idx / max(1, total - 1)
    c1 = (88, 212, 255) if is_blue else (255, 114, 68)
    c2 = (232, 252, 255) if is_blue else (255, 238, 174)
    # Expanding shockwave ring + flying crystal shards
    r_ring = int(12 + t * (w * 0.44))
    alpha = int((1.0 - t * 0.85) * 240)
    d.ellipse([cx - r_ring, cy - r_ring, cx + r_ring, cy + r_ring], outline=(*c1, alpha), width=4)
    if t < 0.65:
        r_core = int((1.0 - t / 0.65) * 28)
        d.ellipse([cx - r_core, cy - r_core, cx + r_core, cy + r_core], fill=(*c2, int((1 - t) * 255)))
    for k in range(12):
        ang = k * math.tau / 12.0 + t * 0.6
        dist = 10 + t * (w * 0.42) * (0.7 + 0.3 * (k % 3) / 2.0)
        sx = int(cx + math.cos(ang) * dist)
        sy = int(cy + math.sin(ang) * dist)
        sr = max(2, int((1.0 - t) * 8))
        d.polygon([(sx, sy - sr), (sx + sr, sy), (sx, sy + sr), (sx - sr, sy)], fill=(*c1, alpha), outline=(*c2, alpha))
    return im


def draw_creature_frame(
    w: int, h: int, kind: str, state: str, idx: int, total: int
) -> Image.Image:
    """Crisp native 1x pixel-art creature/unit drawer for buff golems, jungle camps, dragons, minions & sieges."""
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    cx, cy = w // 2, h // 2
    phase = idx / max(1, total)
    bob = int(round(math.sin(phase * math.tau) * (1.5 if w < 45 else 2.5)))
    lunge = (3 if w < 45 else 6) if (state.startswith("attack") and 1 <= idx <= max(1, total - 2)) else 0
    if state == "attack_left":
        lunge = -lunge
    dead_t = (idx + 1) / max(1, total) if state == "dead" else 0.0
    out = (20, 22, 28, 255)

    # Fade/sink on death
    if state == "dead":
        cy += int(dead_t * (h * 0.22))

    # Ground shadow
    sh_r = max(4, int(w * 0.28 * (1.0 - dead_t * 0.5)))
    d.ellipse([cx - sh_r, h - 6, cx + sh_r, h - 1], fill=(16, 20, 26, 110))

    if kind == "red_buff":
        # 猩红石像 (Fiery Crimson Stone Golem with magma cracks & horned shoulders)
        body_c, hi_c, glow_c = (158, 52, 42, 255), (218, 92, 58, 255), (255, 206, 88, 255)
        y0 = cy + bob
        # Massive stone shoulders & torso
        d.rounded_rectangle([cx - 16 + lunge, y0 - 12, cx + 16 + lunge, y0 + 10], radius=5, fill=body_c, outline=out)
        d.polygon([(cx - 19 + lunge, y0 - 8), (cx - 10 + lunge, y0 - 17), (cx - 5 + lunge, y0 - 8)], fill=hi_c, outline=out)
        d.polygon([(cx + 19 + lunge, y0 - 8), (cx + 10 + lunge, y0 - 17), (cx + 5 + lunge, y0 - 8)], fill=hi_c, outline=out)
        # Glowing magma chest core & eyes
        d.polygon([(cx + lunge, y0 - 4), (cx + 5 + lunge, y0 + 2), (cx + lunge, y0 + 8), (cx - 5 + lunge, y0 + 2)], fill=glow_c)
        d.rectangle([cx - 5 + lunge, y0 - 9, cx - 2 + lunge, y0 - 7], fill=glow_c)
        d.rectangle([cx + 2 + lunge, y0 - 9, cx + 5 + lunge, y0 - 7], fill=glow_c)
        # Heavy fists
        swing = int(math.sin(phase * math.tau) * 3)
        d.ellipse([cx - 23 + lunge, y0 - 2 + swing, cx - 13 + lunge, y0 + 10 + swing], fill=hi_c, outline=out)
        d.ellipse([cx + 13 + lunge, y0 - 2 - swing, cx + 23 + lunge, y0 + 10 - swing], fill=hi_c, outline=out)

    elif kind == "blue_buff":
        # 蔚蓝石像 (Arcane Azure Rune Golem with floating sapphire shoulder crystals)
        body_c, hi_c, glow_c = (48, 102, 168, 255), (92, 164, 228, 255), (166, 244, 255, 255)
        y0 = cy + bob
        d.rounded_rectangle([cx - 13 + lunge, y0 - 11, cx + 13 + lunge, y0 + 10], radius=5, fill=body_c, outline=out)
        # Floating sapphire crystal crown & shoulders
        d.polygon([(cx + lunge, y0 - 19), (cx + 5 + lunge, y0 - 12), (cx - 5 + lunge, y0 - 12)], fill=glow_c, outline=out)
        d.polygon([(cx - 17 + lunge, y0 - 6), (cx - 12 + lunge, y0 - 14), (cx - 9 + lunge, y0 - 4)], fill=hi_c, outline=out)
        d.polygon([(cx + 17 + lunge, y0 - 6), (cx + 12 + lunge, y0 - 14), (cx + 9 + lunge, y0 - 4)], fill=hi_c, outline=out)
        # Glowing arcane core & eyes
        d.ellipse([cx - 4 + lunge, y0 - 2, cx + 4 + lunge, y0 + 6], fill=glow_c)
        d.rectangle([cx - 4 + lunge, y0 - 8, cx - 2 + lunge, y0 - 6], fill=glow_c)
        d.rectangle([cx + 2 + lunge, y0 - 8, cx + 4 + lunge, y0 - 6], fill=glow_c)

    elif kind == "lizard":
        # 魔种蜥蜴 (Jade-teal armored jungle lizard)
        y0 = cy + bob
        d.ellipse([cx - 11 + lunge, y0 - 7, cx + 11 + lunge, y0 + 9], fill=(56, 134, 96, 255), outline=out)
        d.ellipse([cx - 8 + lunge, y0 - 12, cx + 8 + lunge, y0 - 1], fill=(82, 172, 118, 255), outline=out)
        d.polygon([(cx - 4 + lunge, y0 - 12), (cx + lunge, y0 - 16), (cx + 4 + lunge, y0 - 12)], fill=(214, 198, 92, 255))
        d.point([(cx - 3 + lunge, y0 - 8), (cx + 3 + lunge, y0 - 8)], fill=(255, 224, 96, 255))

    elif kind == "bird":
        # 魔种烈雉 (Fiery crimson-gold feathered jungle bird)
        y0 = cy + bob
        flap = int(math.sin(phase * math.tau * 2) * 3)
        d.polygon([(cx - 10 + lunge, y0 - 2 + flap), (cx - 3 + lunge, y0 - 5), (cx - 4 + lunge, y0 + 4)], fill=(218, 92, 48, 255), outline=out)
        d.polygon([(cx + 10 + lunge, y0 - 2 + flap), (cx + 3 + lunge, y0 - 5), (cx + 4 + lunge, y0 + 4)], fill=(218, 92, 48, 255), outline=out)
        d.ellipse([cx - 6 + lunge, y0 - 6, cx + 6 + lunge, y0 + 6], fill=(238, 128, 56, 255), outline=out)
        d.polygon([(cx + lunge, y0 - 9), (cx + 3 + lunge, y0 - 5), (cx - 3 + lunge, y0 - 5)], fill=(255, 214, 78, 255))
        d.point([(cx - 2 + lunge, y0 - 2), (cx + 2 + lunge, y0 - 2)], fill=(255, 250, 210, 255))

    elif kind == "wolf":
        # 魔种狼 (Silver-violet agile jungle wolf)
        y0 = cy + bob
        d.ellipse([cx - 10 + lunge, y0 - 6, cx + 10 + lunge, y0 + 8], fill=(104, 114, 146, 255), outline=out)
        d.ellipse([cx - 7 + lunge, y0 - 11, cx + 7 + lunge, y0], fill=(142, 152, 186, 255), outline=out)
        d.polygon([(cx - 6 + lunge, y0 - 10), (cx - 8 + lunge, y0 - 16), (cx - 2 + lunge, y0 - 11)], fill=(142, 152, 186, 255), outline=out)
        d.polygon([(cx + 6 + lunge, y0 - 10), (cx + 8 + lunge, y0 - 16), (cx + 2 + lunge, y0 - 11)], fill=(142, 152, 186, 255), outline=out)
        d.point([(cx - 3 + lunge, y0 - 6), (cx + 3 + lunge, y0 - 6)], fill=(146, 232, 255, 255))

    elif kind == "boar":
        # 魔种野猪 (Tusker bronze-brown jungle boar)
        y0 = cy + bob
        d.ellipse([cx - 11 + lunge, y0 - 7, cx + 11 + lunge, y0 + 8], fill=(146, 98, 66, 255), outline=out)
        d.ellipse([cx - 7 + lunge, y0 - 10, cx + 7 + lunge, y0 + 1], fill=(184, 128, 86, 255), outline=out)
        # Ivory tusks
        d.line([(cx - 6 + lunge, y0 - 2), (cx - 10 + lunge, y0 - 6)], fill=(246, 238, 210, 255), width=2)
        d.line([(cx + 6 + lunge, y0 - 2), (cx + 10 + lunge, y0 - 6)], fill=(246, 238, 210, 255), width=2)
        d.point([(cx - 3 + lunge, y0 - 6), (cx + 3 + lunge, y0 - 6)], fill=(255, 192, 92, 255))

    elif kind == "space_spirit":
        # 空间之灵 (Floating turquoise-gold Chang'an portal spirit)
        y0 = cy + bob - 2
        d.ellipse([cx - 9, y0 - 9, cx + 9, y0 + 9], fill=(54, 188, 218, 220), outline=(228, 202, 118, 255))
        d.ellipse([cx - 5, y0 - 5, cx + 5, y0 + 5], fill=(176, 246, 255, 255))
        d.point([(cx - 2, y0 - 1), (cx + 2, y0 - 1)], fill=(24, 52, 74, 255))

    elif kind == "red_falcon":
        # 发育路红隼 (Golden-crimson crested swift hawk)
        y0 = cy + bob - 2
        flap = int(math.sin(phase * math.tau * 2) * 3)
        d.polygon([(cx - 13, y0 - 3 + flap), (cx - 3, y0 - 6), (cx - 4, y0 + 4)], fill=(214, 62, 54, 255), outline=out)
        d.polygon([(cx + 13, y0 - 3 + flap), (cx + 3, y0 - 6), (cx + 4, y0 + 4)], fill=(214, 62, 54, 255), outline=out)
        d.ellipse([cx - 6, y0 - 7, cx + 6, y0 + 6], fill=(242, 168, 66, 255), outline=out)
        d.polygon([(cx, y0 - 11), (cx + 3, y0 - 6), (cx - 3, y0 - 6)], fill=(255, 236, 134, 255))

    elif kind == "tyrant":
        # 暴君 (Tyrant Dragon: golden-teal horned beast with lightning spines)
        y0 = cy + bob
        # Wings / dorsal thunder fins
        d.polygon([(cx - 26 + lunge, y0 - 16), (cx - 10 + lunge, y0 - 28), (cx - 8 + lunge, y0 + 4)], fill=(44, 124, 146, 255), outline=out)
        d.polygon([(cx + 26 + lunge, y0 - 16), (cx + 10 + lunge, y0 - 28), (cx + 8 + lunge, y0 + 4)], fill=(44, 124, 146, 255), outline=out)
        # Scaled dragon torso
        d.ellipse([cx - 16 + lunge, y0 - 12, cx + 16 + lunge, y0 + 22], fill=(56, 152, 168, 255), outline=out)
        # Golden chest plates
        d.polygon([(cx + lunge, y0 - 6), (cx + 9 + lunge, y0 + 6), (cx + lunge, y0 + 18), (cx - 9 + lunge, y0 + 6)], fill=(232, 186, 78, 255))
        # Fierce horned dragon head
        d.ellipse([cx - 11 + lunge, y0 - 26, cx + 11 + lunge, y0 - 8], fill=(74, 182, 194, 255), outline=out)
        d.polygon([(cx - 10 + lunge, y0 - 24), (cx - 16 + lunge, y0 - 34), (cx - 5 + lunge, y0 - 25)], fill=(244, 206, 98, 255), outline=out)
        d.polygon([(cx + 10 + lunge, y0 - 24), (cx + 16 + lunge, y0 - 34), (cx + 5 + lunge, y0 - 25)], fill=(244, 206, 98, 255), outline=out)
        # Glowing thunder eyes
        d.rectangle([cx - 6 + lunge, y0 - 19, cx - 2 + lunge, y0 - 16], fill=(255, 244, 134, 255))
        d.rectangle([cx + 2 + lunge, y0 - 19, cx + 6 + lunge, y0 - 16], fill=(255, 244, 134, 255))

    elif kind == "overlord":
        # 主宰 (Overlord Dragon: majestic violet-gold eastern serpent-dragon rising from pit)
        y0 = cy + bob
        # Twin sweeping shadow-violet dragon wings / cloud fins
        d.polygon([(cx - 48 + lunge, y0 - 18), (cx - 20 + lunge, y0 - 46), (cx - 14 + lunge, y0 + 16)], fill=(86, 46, 136, 255), outline=out)
        d.polygon([(cx + 48 + lunge, y0 - 18), (cx + 20 + lunge, y0 - 46), (cx + 14 + lunge, y0 + 16)], fill=(86, 46, 136, 255), outline=out)
        d.polygon([(cx - 38 + lunge, y0 - 14), (cx - 20 + lunge, y0 - 36), (cx - 16 + lunge, y0 + 6)], fill=(142, 86, 212, 255))
        d.polygon([(cx + 38 + lunge, y0 - 14), (cx + 20 + lunge, y0 - 36), (cx + 16 + lunge, y0 + 6)], fill=(142, 86, 212, 255))
        # Coiled armored body & glowing purple core
        d.ellipse([cx - 28 + lunge, y0 - 16, cx + 28 + lunge, y0 + 38], fill=(108, 62, 168, 255), outline=out)
        d.polygon([(cx + lunge, y0 - 8), (cx + 14 + lunge, y0 + 12), (cx + lunge, y0 + 30), (cx - 14 + lunge, y0 + 12)], fill=(228, 186, 92, 255), outline=out)
        d.ellipse([cx - 7 + lunge, y0 + 4, cx + 7 + lunge, y0 + 18], fill=(208, 138, 255, 255))
        # Sovereign horned eastern dragon head
        d.ellipse([cx - 18 + lunge, y0 - 44, cx + 18 + lunge, y0 - 12], fill=(138, 86, 206, 255), outline=out)
        # Golden antlers
        d.polygon([(cx - 14 + lunge, y0 - 40), (cx - 28 + lunge, y0 - 58), (cx - 6 + lunge, y0 - 42)], fill=(246, 208, 98, 255), outline=out)
        d.polygon([(cx + 14 + lunge, y0 - 40), (cx + 28 + lunge, y0 - 58), (cx + 6 + lunge, y0 - 42)], fill=(246, 208, 98, 255), outline=out)
        # Crown gem + piercing eyes
        d.polygon([(cx + lunge, y0 - 46), (cx + 5 + lunge, y0 - 36), (cx - 5 + lunge, y0 - 36)], fill=(255, 236, 136, 255))
        d.rectangle([cx - 10 + lunge, y0 - 30, cx - 4 + lunge, y0 - 26], fill=(255, 234, 128, 255))
        d.rectangle([cx + 4 + lunge, y0 - 30, cx + 10 + lunge, y0 - 26], fill=(255, 234, 128, 255))

    elif kind.startswith("minion_"):
        # Minions / Ballistas / Cannons / Super Minions / Vanguards
        is_blue = kind.endswith("_blue")
        c_main = (58, 148, 234, 255) if is_blue else (224, 68, 56, 255)
        c_hi = (146, 220, 255, 255) if is_blue else (255, 162, 118, 255)
        gold = (228, 194, 98, 255)
        y0 = cy + bob
        if "vanguard" in kind:
            # Purple-gold Overlord/Storm Vanguard
            v_col = (132, 76, 208, 255) if "storm" not in kind else (78, 184, 236, 255)
            d.ellipse([cx - 11 + lunge, y0 - 10, cx + 11 + lunge, y0 + 10], fill=v_col, outline=out)
            d.polygon([(cx - 10 + lunge, y0 - 12), (cx + lunge, y0 - 16), (cx + 10 + lunge, y0 - 12)], fill=gold, outline=out)
            d.rectangle([cx - 5 + lunge, y0 - 4, cx + 5 + lunge, y0 + 4], fill=c_main, outline=gold)
        elif "super" in kind:
            # Heavy Armored Super Minion with giant halberd/shield
            d.rounded_rectangle([cx - 9 + lunge, y0 - 9, cx + 9 + lunge, y0 + 9], radius=3, fill=c_main, outline=out)
            d.rectangle([cx - 7 + lunge, y0 - 12, cx + 7 + lunge, y0 - 6], fill=gold, outline=out)
            d.line([(cx + 9 + lunge, y0 - 12), (cx + 9 + lunge, y0 + 8)], fill=c_hi, width=2)
        elif "cannon" in kind or "ballista" in kind:
            # Siege Engine (wooden frame + team armor + bronze barrel/bow)
            d.rectangle([cx - 10 + lunge, y0 - 5, cx + 10 + lunge, y0 + 7], fill=(122, 84, 52, 255), outline=out)
            d.rectangle([cx - 7 + lunge, y0 - 8, cx + 7 + lunge, y0 + 2], fill=c_main, outline=gold)
            d.ellipse([cx - 11 + lunge, y0 + 3, cx - 5 + lunge, y0 + 9], fill=(64, 52, 42, 255), outline=out)
            d.ellipse([cx + 5 + lunge, y0 + 3, cx + 11 + lunge, y0 + 9], fill=(64, 52, 42, 255), outline=out)
            if "cannon" in kind:
                d.rectangle([cx - 3 + lunge, y0 - 11, cx + 11 + lunge, y0 - 4], fill=gold, outline=out)
            else:
                d.arc([cx - 10 + lunge, y0 - 12, cx + 10 + lunge, y0], start=190, end=350, fill=c_hi, width=2)
        elif "range" in kind:
            # Cloaked mage minion
            d.polygon([(cx + lunge, y0 - 8), (cx + 6 + lunge, y0 + 7), (cx - 6 + lunge, y0 + 7)], fill=c_main, outline=out)
            d.ellipse([cx - 3 + lunge, y0 - 7, cx + 3 + lunge, y0 - 1], fill=c_hi, outline=out)
            d.line([(cx + 5 + lunge, y0 - 6), (cx + 5 + lunge, y0 + 6)], fill=gold)
        else:
            # Sword-and-shield infantry minion
            d.rounded_rectangle([cx - 6 + lunge, y0 - 5, cx + 6 + lunge, y0 + 6], radius=2, fill=c_main, outline=out)
            d.ellipse([cx - 4 + lunge, y0 - 8, cx + 4 + lunge, y0 - 2], fill=c_hi, outline=out)
            d.rectangle([cx - 8 + lunge, y0 - 3, cx - 5 + lunge, y0 + 4], fill=gold, outline=out)

    # Apply subtle alpha fade on death
    if state == "dead" and dead_t > 0.4:
        arr = np.array(im)
        fade = max(0.1, min(1.0, 1.0 - (dead_t - 0.4) * 1.4))
        arr[:, :, 3] = (arr[:, :, 3].astype(np.float32) * fade).astype(np.uint8)
        im = Image.fromarray(arr, mode="RGBA")
    return im


def build_minion_sheet() -> Tuple[Image.Image, dict]:
    """Build exact 0.8.0 UI_aseprite/minion#sheet & #anim matching all 36 animation tags!"""
    anims: Dict[str, Tuple[float, List[Image.Image]]] = {}

    def seq(kind: str, w: int, h: int, state: str, count: int, dur: float):
        return (dur, [draw_creature_frame(w, h, kind, state, i, count) for i in range(count)])

    for team in ("blue", "red"):
        anims[f"melee_{team}_idle"] = seq(f"minion_melee_{team}", 19, 17, "idle", 1, 0.12)
        anims[f"melee_{team}_run"] = seq(f"minion_melee_{team}", 17 if team == "blue" else 19, 17, "run", 4, 0.10)
        anims[f"melee_{team}_attack"] = seq(f"minion_melee_{team}", 19, 17, "attack", 4, 0.08)
        anims[f"melee_{team}_dead"] = seq(f"minion_melee_{team}", 19, 17, "dead", 3, 0.08)

        anims[f"range_{team}_idle"] = seq(f"minion_range_{team}", 15, 19, "idle", 1, 0.12)
        anims[f"range_{team}_run"] = seq(f"minion_range_{team}", 15, 19, "run", 4, 0.10)
        anims[f"range_{team}_attack"] = seq(f"minion_range_{team}", 15, 19, "attack", 4, 0.08)
        anims[f"range_{team}_dead"] = seq(f"minion_range_{team}", 15, 19, "dead", 3, 0.08)

        # Morgard-buffed minions -> Overlord Vanguards & Siege Cannons!
        anims[f"melee_{team}_morgard_idle"] = seq(f"minion_vanguard_{team}", 23, 25, "idle", 1, 0.12)
        anims[f"melee_{team}_morgard_run"] = seq(f"minion_vanguard_{team}", 21, 25, "run", 4, 0.10)
        anims[f"melee_{team}_morgard_attack"] = seq(f"minion_vanguard_{team}", 21, 25, "attack", 4, 0.08)
        anims[f"melee_{team}_morgard_dead"] = seq(f"minion_vanguard_{team}", 23, 25, "dead", 3, 0.08)

        anims[f"range_{team}_morgard_idle"] = seq(f"minion_cannon_{team}", 19, 25, "idle", 1, 0.12)
        anims[f"range_{team}_morgard_run"] = seq(f"minion_cannon_{team}", 19, 25, "run", 4, 0.10)
        anims[f"range_{team}_morgard_attack"] = seq(f"minion_cannon_{team}", 19, 25, "attack", 4, 0.08)
        anims[f"range_{team}_morgard_dead"] = seq(f"minion_cannon_{team}", 19, 25, "dead", 3, 0.08)

        is_b = team == "blue"
        anims[f"{team}_projectile"] = (0.08, [draw_hit_spark(9, is_b, i + 1) for i in range(3)])
        anims[f"{team}_hit_effect"] = (0.06, [draw_hit_spark(11, is_b, i + 1) for i in range(3)])

    return pack_fanim(anims)


def build_standard_champion_unit(kind: str, w: int, h: int, is_tower: bool = False, is_blue: bool = True) -> Tuple[Image.Image, dict]:
    """Build standard champion-style #sheet/#anim (idle, run, attack, hit, dead) for spawn_unit."""
    if is_tower:
        idle = [draw_tower_frame(w, h, is_blue, i / 6.0, False) for i in range(6)]
        atk = [draw_tower_frame(w, h, is_blue, i / 4.0, True) for i in range(4)]
        hit = [draw_tower_frame(w, h, is_blue, 0.0, True)]
        dead = [draw_creature_frame(w, h, f"minion_super_{'blue' if is_blue else 'red'}", "dead", i, 4) for i in range(4)]
        return pack_fanim({
            "idle": (0.12, idle),
            "run": (0.12, idle[:4]),
            "attack": (0.08, atk),
            "hit": (0.08, hit),
            "dead": (0.08, dead),
        })
    return pack_fanim({
        "idle": (0.12, [draw_creature_frame(w, h, kind, "idle", i, 4) for i in range(4)]),
        "run": (0.10, [draw_creature_frame(w, h, kind, "run", i, 4) for i in range(4)]),
        "attack": (0.08, [draw_creature_frame(w, h, kind, "attack", i, 4) for i in range(4)]),
        "hit": (0.08, [draw_creature_frame(w, h, kind, "idle", 0, 1)]),
        "dead": (0.08, [draw_creature_frame(w, h, kind, "dead", i, 4) for i in range(4)]),
    })


def build_hud_atlas() -> Image.Image:
    """Compact 240x48 pixel-art HUD & Summoner Spell icon atlas (10 spells row 0 + 10 objective icons row 1)."""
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
        ((198, 114, 242, 255),(246, 218, 255, 255)),  # Disrupt
        ((238, 184, 62, 255), (255, 242, 178, 255)),  # Stun
    ]
    for i, (c1, c2) in enumerate(spell_cols):
        x0 = i * 24
        d.rounded_rectangle([x0 + 1, 1, x0 + 22, 22], radius=4, fill=(24, 28, 40, 240), outline=c1, width=2)
        d.polygon([(x0 + 12, 5), (x0 + 18, 12), (x0 + 12, 19), (x0 + 6, 12)], fill=c1)
        d.ellipse([x0 + 9, 9, x0 + 15, 15], fill=c2)

    # Row 1: Objective icons (0=Tyrant, 1=Overlord, 2=StormDragon, 3=BlueBuff, 4=RedBuff, 5=Portal, 6=HealPack, 7=VisionSpirit)
    obj_cols = [
        (236, 188, 72, 255), (168, 92, 232, 255), (98, 214, 255, 255),
        (74, 178, 255, 255), (242, 86, 62, 255),  (78, 224, 236, 255),
        (78, 214, 118, 255), (232, 218, 124, 255),
    ]
    for i, col in enumerate(obj_cols):
        x0 = i * 24
        d.ellipse([x0 + 2, 26, x0 + 21, 45], fill=(22, 26, 36, 230), outline=col, width=2)
        d.ellipse([x0 + 7, 31, x0 + 16, 40], fill=col)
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
        # Noble pentatonic brass/chime fanfare (C5 -> E5 -> G5 -> C6)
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
    deploy_root = mod_root.parent.parent / "mods" / "kings_gorge"
    roots = [mod_root / "assets", deploy_root]

    generated: List[Tuple[str, Tuple[int, int]]] = []

    # 1. Native Towers & Orbs (Blue / Red)
    for team, is_b in [("blue", True), ("red", False)]:
        t_sheet, t_anim = pack_fanim({
            "idle": (0.12, [draw_tower_frame(31, 63, is_b, i / 8.0, False) for i in range(8)]),
            "attack": (0.08, [draw_tower_frame(31, 63, is_b, i / 6.0, True) for i in range(6)]),
            "hit_effect": (0.08, [draw_hit_spark(7 + i * 2 if i < 4 else 19, is_b, i + 1) for i in range(5)]),
            "attack_projectile": (0.08, [draw_projectile_bolt(64, 21, is_b)]),
        })
        generated.append((f"ingame/{team}_tower", save_sheet_and_fanim(roots, f"aseprite_resources/ingame/{team}_tower", t_sheet, t_anim)))

        o_sheet, o_anim = pack_fanim({
            "idle": (0.12, [draw_tower_orb_frame(13, 59, is_b, i / 8.0, False) for i in range(8)]),
            "attack": (0.08, [draw_tower_orb_frame(13, 59, is_b, i / 6.0, True) for i in range(6)]),
            "hit_effect": (0.08, [draw_hit_spark(7, is_b, i + 1) for i in range(5)]),
            "attack_projectile": (0.08, [draw_projectile_bolt(64, 21, is_b)]),
        })
        generated.append((f"ingame/{team}_tower_orb", save_sheet_and_fanim(roots, f"aseprite_resources/ingame/{team}_tower_orb", o_sheet, o_anim)))

        # Native Nexus & Orbs & 13-frame shatter destruction
        n_sheet, n_anim = pack_fanim({
            "idle": (0.12, [draw_nexus_frame(57, 65, is_b, i / 8.0, False) for i in range(8)]),
            "attack": (0.08, [draw_nexus_frame(57, 65, is_b, i / 6.0, True) for i in range(6)]),
            "hit_effect": (0.08, [draw_hit_spark(3, is_b, 1) for _ in range(5)]),
            "attack_projectile": (0.08, [draw_hit_spark(3, is_b, 1)]),
        })
        generated.append((f"ingame/{team}_nexus", save_sheet_and_fanim(roots, f"aseprite_resources/ingame/{team}_nexus", n_sheet, n_anim)))

        no_sheet, no_anim = pack_fanim({
            "idle": (0.12, [draw_tower_orb_frame(31, 65, is_b, i / 8.0, False) for i in range(8)]),
            "attack": (0.08, [draw_tower_orb_frame(31, 65, is_b, i / 6.0, True) for i in range(6)]),
            "hit_effect": (0.08, [draw_hit_spark(3, is_b, 1) for _ in range(5)]),
            "attack_projectile": (0.08, [draw_hit_spark(3, is_b, 1)]),
        })
        generated.append((f"ingame/{team}_nexus_orb", save_sheet_and_fanim(roots, f"aseprite_resources/ingame/{team}_nexus_orb", no_sheet, no_anim)))

        nd_sheet, nd_anim = pack_fanim({
            "destroy": (0.07, [draw_nexus_destroy_frame(157, 165, is_b, i, 13) for i in range(13)]),
        })
        generated.append((f"ingame/{team}_nexus_destroy_effect", save_sheet_and_fanim(roots, f"aseprite_resources/ingame/{team}_nexus_destroy_effect", nd_sheet, nd_anim)))

    # 2. Native Minions (all 36 tags)
    m_sheet, m_anim = build_minion_sheet()
    generated.append(("UI_aseprite/minion", save_sheet_and_fanim(roots, "aseprite_resources/UI_aseprite/minion", m_sheet, m_anim)))

    # 3. Native 4 Jungle Camps: Rhino (Red Buff), Mushroom (Blue Buff), Stump (Lizard), Bee (Bird)
    jungle_specs = [
        ("rhino", "red_buff", (59, 45), (59, 43), (57, 45), (59, 45), 4, 8, 5, 4),
        ("mushroom", "blue_buff", (41, 43), (43, 41), (45, 43), (43, 41), 4, 8, 5, 4),
        ("stump", "lizard", (33, 41), (35, 41), (39, 41), (35, 41), 4, 8, 5, 4),
        ("bee", "bird", (27, 23), (27, 23), (29, 21), (25, 31), 16, 16, 5, 4),
    ]
    for name, kind, si, sr_sz, sa, sd, ci, cr, ca, cd in jungle_specs:
        sh, an = pack_fanim({
            "idle": (0.12, [draw_creature_frame(*si, kind, "idle", i, ci) for i in range(ci)]),
            "run": (0.10, [draw_creature_frame(*sr_sz, kind, "run", i, cr) for i in range(cr)]),
            "attack": (0.08, [draw_creature_frame(*sa, kind, "attack", i, ca) for i in range(ca)]),
            "dead": (0.09, [draw_creature_frame(*sd, kind, "dead", i, cd) for i in range(cd)]),
        })
        generated.append((f"ingame/{name}", save_sheet_and_fanim(roots, f"aseprite_resources/ingame/{name}", sh, an)))

    # 4. Native Epic Dragons: Serpen (Tyrant) & Epic (Overlord)
    serp_sh, serp_an = pack_fanim({
        "base": (0.12, [draw_creature_frame(59, 79, "tyrant", "idle", 0, 1)]),
        "idle": (0.14, [draw_creature_frame(59, 79, "tyrant", "idle", i, 4) for i in range(4)]),
        "attack": (0.08, [draw_creature_frame(59, 75, "tyrant", "attack", i, 5) for i in range(5)]),
        "dead": (0.08, [draw_creature_frame(59, 79, "tyrant", "dead", i, 8) for i in range(8)]),
    })
    generated.append(("ingame/serpen", save_sheet_and_fanim(roots, "aseprite_resources/ingame/serpen", serp_sh, serp_an)))

    epic_sh, epic_an = pack_fanim({
        "base": (0.12, [draw_creature_frame(109, 129, "overlord", "idle", 0, 1)]),
        "idle": (0.16, [draw_creature_frame(109, 133, "overlord", "idle", i, 4) for i in range(4)]),
        "attack_left": (0.08, [draw_creature_frame(109, 133, "overlord", "attack_left", i, 5) for i in range(5)]),
        "attack_right": (0.08, [draw_creature_frame(109, 133, "overlord", "attack_right", i, 5) for i in range(5)]),
        "attack_target_effect": (0.06, [draw_hit_spark(31 + (i % 3) * 6, False, i + 2) for i in range(7)]),
        "dead": (0.07, [draw_creature_frame(109, 137, "overlord", "dead", i, 13) for i in range(13)]),
    })
    generated.append(("ingame/epic", save_sheet_and_fanim(roots, "aseprite_resources/ingame/epic", epic_sh, epic_an)))

    # 5. Custom Native-1x Units for spawn_unit (Mid Highground Towers, Wolf, Boar, Space Spirit, Red Falcon, Siege/Super/Vanguard)
    custom_units = [
        ("kg_mid_tower_blue", "", (31, 63), True, True),
        ("kg_mid_tower_red", "", (31, 63), True, False),
        ("kg_wolf", "wolf", (33, 35), False, True),
        ("kg_boar", "boar", (33, 35), False, True),
        ("kg_space_spirit", "space_spirit", (29, 31), False, True),
        ("kg_red_falcon", "red_falcon", (33, 31), False, False),
        ("kg_ballista_blue", "minion_ballista_blue", (29, 29), False, True),
        ("kg_ballista_red", "minion_ballista_red", (29, 29), False, False),
        ("kg_cannon_blue", "minion_cannon_blue", (31, 31), False, True),
        ("kg_cannon_red", "minion_cannon_red", (31, 31), False, False),
        ("kg_super_blue", "minion_super_blue", (31, 33), False, True),
        ("kg_super_red", "minion_super_red", (31, 33), False, False),
        ("kg_vanguard_blue", "minion_vanguard_blue", (35, 37), False, True),
        ("kg_vanguard_red", "minion_vanguard_red", (35, 37), False, False),
        ("kg_storm_vanguard_blue", "minion_storm_vanguard_blue", (39, 41), False, True),
        ("kg_storm_vanguard_red", "minion_storm_vanguard_red", (39, 41), False, False),
    ]
    for uname, kind, sz, is_tw, is_b in custom_units:
        sh, an = build_standard_champion_unit(kind, sz[0], sz[1], is_tower=is_tw, is_blue=is_b)
        generated.append((f"champions/{uname}", save_sheet_and_fanim(roots, f"aseprite_resources/champions/{uname}", sh, an)))

    # 6. Compact HUD & Summoner Spell Icon Atlas
    hud = build_hud_atlas()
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

    # Custom voice drop-in guide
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
    total_vram_bytes = 0
    all_pngs = sorted(deploy_root.rglob("*.png"))
    for png in all_pngs:
        with Image.open(png) as im:
            total_vram_bytes += im.width * im.height * 4
    vram_mib = total_vram_bytes / (1024 * 1024)

    # Verify every .fanim frame rect lies inside its matching #sheet.png!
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

    print(f"[OK] Generated {len(generated)} native 1x sprite sheets, {fanim_count} verified .fanim files, {len(sfx_names)} original SFX.")
    print(f"[BUDGET] Total PNGs: {len(all_pngs)}, Total Uncompressed RGBA VRAM: {vram_mib:.2f} MiB (Limit: < 50.00 MiB)")
    assert vram_mib < 50.0, f"VRAM budget exceeded: {vram_mib:.2f} MiB!"


if __name__ == "__main__":
    main()
