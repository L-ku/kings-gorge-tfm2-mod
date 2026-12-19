//! Lightweight zero-lag in-match HUD & Honor of Kings world-space combat VFX renderer.
//! Draws via official `post_render` on `"Game"` (2048x2048 match world) and `"UI"` (screen space):
//! - Rotating hollow Honor of Kings Red/Blue/Storm Buff foot rings (never obscuring champions!)
//! - Primal Portal glowing cyan rune vortex & 3s channel bar, T1 Heal Packs, Vision Spirit radar
//! - Real-time explosive combat VFX: Smite sky thunder pillar, Storm Dragon sky thunderbolts,
//!   Tyrant/Shadow Tyrant jagged chain-lightning arcs, Red Buff crimson flame bursts, Flash
//!   starbursts, Execute X-slashes, Heal emerald lotuses, Mid Highground Tower energy comets!

use std::f32::consts::TAU;
use std::sync::atomic::{AtomicBool, Ordering};

use mod_api_stable::{ClientSceneKindV1, SceneKindV1, StableClient, TextAlignXV1, TextAlignYV1};

use crate::audio::{play_event_audio, play_sfx_only};
use crate::config::{config_path, load_global_config};

/// True ONLY while the player is actually viewing a live match battlefield (never on career Main/Office/Lineup/BanPick/Result!).
#[inline]
fn is_match_scene(ctx: &StableClient<'_>) -> bool {
    match ctx.scene_kind() {
        Some(SceneKindV1::GameTest | SceneKindV1::Exhibition) => true,
        Some(SceneKindV1::InGame) => matches!(
            ctx.client_scene_kind(),
            Some(
                ClientSceneKindV1::InGame
                    | ClientSceneKindV1::Tutorial5v5
                    | ClientSceneKindV1::TutorialMorgad
                    | ClientSceneKindV1::TutorialSerpen
            )
        ),
        _ => false,
    }
}
use crate::map_data;
use crate::state::{bus, hud_has_data, mark_hud_data, BannerEvent, DragonPhase, RenderSnapshot, VfxEvent, VfxKind};

static WROTE_HUD_DIAG: AtomicBool = AtomicBool::new(false);

#[derive(Clone, Copy)]
struct ActiveVfx {
    ev: VfxEvent,
    age: f32,
    duration: f32,
}

#[derive(Default)]
pub struct HudState {
    cached: RenderSnapshot,
    active_banner: Option<(BannerEvent, f32)>,
    active_vfx: Vec<ActiveVfx>,
    anim_time: f32,
}

fn vfx_duration(kind: VfxKind) -> f32 {
    match kind {
        VfxKind::MidTowerShot => 0.28,
        VfxKind::RedBuffBurn => 0.48,
        VfxKind::TyrantLightning | VfxKind::ShadowLightning => 0.36,
        VfxKind::StormThunder | VfxKind::Smite => 0.52,
        VfxKind::Flash | VfxKind::Execute | VfxKind::Purify | VfxKind::Stun => 0.45,
        VfxKind::Heal | VfxKind::HealPackPickup | VfxKind::Frenzy | VfxKind::Sprint => 0.58,
        VfxKind::Weaken | VfxKind::Disrupt | VfxKind::PortalTeleport => 0.72,
    }
}

#[inline]
fn with_alpha(rgb_hex: u32, alpha: f32) -> u32 {
    let a = (alpha.clamp(0.0, 1.0) * 255.0) as u32;
    (rgb_hex << 8) | a
}

/// Draw a crisp hollow Honor of Kings glowing ring using line segments (never blocks heroes!).
fn draw_ring(
    ctx: &mut StableClient<'_>,
    cx: f32,
    cy: f32,
    rx: f32,
    ry: f32,
    width: f32,
    z: i32,
    color: u32,
    segments: usize,
    rot_offset: f32,
) {
    let n = segments.max(8);
    for i in 0..n {
        let a0 = rot_offset + (i as f32 / n as f32) * TAU;
        let a1 = rot_offset + ((i + 1) as f32 / n as f32) * TAU;
        let x0 = cx + a0.cos() * rx;
        let y0 = cy + a0.sin() * ry;
        let x1 = cx + a1.cos() * rx;
        let y1 = cy + a1.sin() * ry;
        ctx.draw_line("Game", x0, y0, x1, y1, width, z, color);
    }
}

/// Draw a jagged multi-segment Honor of Kings lightning bolt between two world points.
fn draw_lightning(
    ctx: &mut StableClient<'_>,
    x0: f32,
    y0: f32,
    x1: f32,
    y1: f32,
    z: i32,
    outer_col: u32,
    core_col: u32,
    seed: f32,
    jitter: f32,
) {
    let dx = x1 - x0;
    let dy = y1 - y0;
    let len = (dx * dx + dy * dy).sqrt().max(1.0);
    let nx = -dy / len;
    let ny = dx / len;
    let segs = 6usize;
    let mut px = x0;
    let mut py = y0;
    for i in 1..=segs {
        let t = i as f32 / segs as f32;
        let (qx, qy) = if i == segs {
            (x1, y1)
        } else {
            let sgn = if i % 2 == 0 { 1.0 } else { -1.0 };
            let off = jitter * sgn * (0.55 + 0.45 * (seed * 7.3 + i as f32 * 2.1).sin());
            (x0 + dx * t + nx * off, y0 + dy * t + ny * off)
        };
        ctx.draw_line("Game", px, py, qx, qy, 4.2, z, outer_col);
        ctx.draw_line("Game", px, py, qx, qy, 1.8, z + 1, core_col);
        px = qx;
        py = qy;
    }
}

impl HudState {
    pub fn update(&mut self, ctx: &mut StableClient<'_>, dt_micros: u64) {
        let dt = (dt_micros as f32 / 1_000_000.0).clamp(0.0, 0.1);
        self.anim_time += dt;

        if !is_match_scene(ctx) {
            self.cached.active = false;
            self.active_banner = None;
            self.active_vfx.clear();
            // Actively drain & discard any stale events ONLY if the visible HUD bus actually received data!
            if hud_has_data() {
                if let Ok(mut b) = bus().lock() {
                    b.banners.clear();
                    b.pending_sfx.clear();
                    b.pending_vfx.clear();
                    b.render.active = false;
                }
                mark_hud_data(false);
            }
            return;
        }

        let cfg = load_global_config();
        let mut next_banner = None;
        let mut queued_sfx: Vec<&'static str> = Vec::new();
        if let Ok(mut b) = bus().lock() {
            if b.render.active {
                self.cached = b.render.clone();
            }
            if self.active_banner.is_none() {
                next_banner = b.banners.pop_front();
            }
            while let Some(k) = b.pending_sfx.pop_front() {
                queued_sfx.push(k);
            }
            while let Some(ev) = b.pending_vfx.pop_front() {
                if self.active_vfx.len() < 64 {
                    self.active_vfx.push(ActiveVfx {
                        ev,
                        age: 0.0,
                        duration: vfx_duration(ev.kind),
                    });
                }
            }
        }

        for sfx_key in queued_sfx {
            play_sfx_only(ctx, &cfg, sfx_key);
        }

        if let Some(ev) = next_banner {
            play_event_audio(ctx, &cfg, ev.sfx_key, ev.voice_key);
            if cfg.rules.banners {
                self.active_banner = Some((ev, 3.2));
            }
        }

        if let Some((_, rem)) = &mut self.active_banner {
            *rem -= dt;
            if *rem <= 0.0 {
                self.active_banner = None;
            }
        }

        for v in &mut self.active_vfx {
            v.age += dt;
        }
        self.active_vfx.retain(|v| v.age < v.duration);
    }

    pub fn pre_render(&self, _ctx: &mut StableClient<'_>) {
        // World VFX are drawn in post_render at visible z-layers so the opaque background map never hides them.
    }

    /// World-space Honor of Kings Auras + Explosive Combat VFX (`"Game"`) & HUD Banner (`"UI"`).
    pub fn post_render(&self, ctx: &mut StableClient<'_>) {
        if !is_match_scene(ctx) || !self.cached.active {
            return;
        }

        // ==================== A. WORLD-SPACE AURAS & COMBAT VFX ON "Game" ====================
        if let Some((mw, mh)) = ctx.draw_map_size("Game") {
            if !WROTE_HUD_DIAG.swap(true, Ordering::Relaxed) {
                let diag = format!(
                    "scene={:?}, client_scene={:?}, Game map_size=({mw:.1}, {mh:.1}), active_buffs={}\n",
                    ctx.scene_kind(),
                    ctx.client_scene_kind(),
                    self.cached.buff_visuals.len()
                );
                let p = config_path().with_file_name("hud_diag.txt");
                if let Some(dir) = p.parent() {
                    let _ = std::fs::create_dir_all(dir);
                }
                let _ = std::fs::write(p, diag);
            }
            let ox = (mw - 960.0) * 0.5;
            let oy = (mh - 960.0) * 0.5;
            let to_g = |wx: u64, wy: u64| -> (f32, f32) {
                (ox + wx as f32 / 1000.0, oy + wy as f32 / 1000.0)
            };
            let pulse = 0.5 + 0.5 * (self.anim_time * 4.5).sin();
            let spin = self.anim_time * 1.6;

            // 1. Iconic Honor of Kings Rotating Hollow Buff Foot Rings (Red / Blue / Storm Awakening)
            for bv in &self.cached.buff_visuals {
                let (gx, gy) = to_g(bv.x, bv.y);
                let fy = gy + 5.0;
                if bv.has_storm {
                    let r = 24.0 + pulse * 2.0;
                    draw_ring(ctx, gx, fy, r, r * 0.62, 2.8, 112, 0x62DEFFDD, 16, spin);
                    draw_ring(ctx, gx, fy, r - 3.0, (r - 3.0) * 0.62, 1.5, 113, 0xFFF2AAEE, 12, -spin * 1.4);
                }
                if bv.has_red {
                    // Outer Crimson-Gold Ring (猩红石像之力) + orbiting flame pips
                    let r = 19.5 + pulse * 1.4;
                    draw_ring(ctx, gx, fy, r, r * 0.60, 2.6, 114, 0xFF522CE6, 14, spin * 1.2);
                    draw_ring(ctx, gx, fy, r - 2.2, (r - 2.2) * 0.60, 1.3, 115, 0xFFD262DD, 14, spin * 1.2);
                    for k in 0..3 {
                        let a = spin * 2.2 + k as f32 * (TAU / 3.0);
                        ctx.draw_circle("Game", gx + a.cos() * r, fy + a.sin() * r * 0.60, 2.4, 116, 0xFFE278EE);
                    }
                }
                if bv.has_blue {
                    // Inner Azure-Cyan Ring (蔚蓝石像之力) + orbiting arcane runes
                    let r = 14.0 + pulse * 1.1;
                    draw_ring(ctx, gx, fy, r, r * 0.60, 2.4, 117, 0x42C4FFEB, 14, -spin * 1.3);
                    draw_ring(ctx, gx, fy, r - 2.0, (r - 2.0) * 0.60, 1.2, 118, 0xD8FAFFEE, 14, -spin * 1.3);
                    for k in 0..3 {
                        let a = -spin * 2.4 + k as f32 * (TAU / 3.0);
                        ctx.draw_circle("Game", gx + a.cos() * r, fy + a.sin() * r * 0.60, 2.0, 119, 0xB8F6FFEE);
                    }
                }
            }

            // 2. Primal Portal (对抗路原初法阵) rotating cyan double rune circle + 3s channel bar
            if self.cached.portal.unlocked && !self.cached.portal.closed {
                let (px, py) = to_g(self.cached.portal.x, self.cached.portal.y);
                let r = 21.0 + pulse * 4.0;
                draw_ring(ctx, px, py, r, r * 0.72, 2.8, 110, 0x4CE8FFCC, 16, spin);
                draw_ring(ctx, px, py, 13.0, 9.5, 2.0, 111, 0xD4FCFFDD, 12, -spin * 1.5);
                if self.cached.portal.channel_progress > 0.01 {
                    let bar_w = 38.0;
                    ctx.draw_rect("Game", px - bar_w * 0.5, py - 26.0, bar_w, 6.0, 190, 2.0, 0x101624DD);
                    ctx.draw_rect("Game", px - bar_w * 0.5, py - 26.0, bar_w * self.cached.portal.channel_progress, 6.0, 191, 2.0, 0x5AF6FFFF);
                }
            }

            // 3. T1 Heal Packs (emerald '+' floating rune behind each T1 tower)
            for i in 0..6 {
                if !self.cached.heal_packs_ready[i] { continue; }
                let pos = if i < 3 { map_data::HEAL_PACKS_BLUE[i] } else { map_data::HEAL_PACKS_RED[i - 3] };
                let (hx, hy) = to_g(pos.0, pos.1);
                draw_ring(ctx, hx, hy, 10.0 + pulse * 2.2, 7.5 + pulse * 1.6, 2.2, 110, 0x48E882DD, 12, spin);
                ctx.draw_rect("Game", hx - 4.5, hy - 1.5, 9.0, 3.0, 112, 0.5, 0xE6FFECFF);
                ctx.draw_rect("Game", hx - 1.5, hy - 4.5, 3.0, 9.0, 112, 0.5, 0xE6FFECFF);
            }

            // 4. Patrolling Vision Spirits (scouting radar ring + glowing spirit core)
            for vs in &self.cached.vision_spirits {
                if !vs.active { continue; }
                let (vx, vy) = to_g(vs.x, vs.y);
                let col = if vs.team == 0 { 0x62CEFFAA } else { 0xFF8866AA };
                draw_ring(ctx, vx, vy, 28.0 + pulse * 5.0, 22.0 + pulse * 4.0, 2.0, 111, col, 16, spin);
                ctx.draw_circle("Game", vx, vy, 5.5, 113, 0xFFF298EE);
            }

            // 5. Buff 10s pre-respawn glowing countdown ring on pedestals
            let b_spots = [map_data::BLUE_BUFF_BLUE, map_data::BLUE_BUFF_RED];
            let r_spots = [map_data::RED_BUFF_BLUE, map_data::RED_BUFF_RED];
            for side in 0..2 {
                if (1..=10).contains(&self.cached.blue_buff_respawn[side]) {
                    let (bx, by) = to_g(b_spots[side].0, b_spots[side].1);
                    draw_ring(ctx, bx, by, 15.0 + pulse * 3.0, 10.5 + pulse * 2.0, 2.2, 110, 0x56CCFFCC, 12, spin);
                }
                if (1..=10).contains(&self.cached.red_buff_respawn[side]) {
                    let (rx, ry) = to_g(r_spots[side].0, r_spots[side].1);
                    draw_ring(ctx, rx, ry, 15.0 + pulse * 3.0, 10.5 + pulse * 2.0, 2.2, 110, 0xFF6A48CC, 12, -spin);
                }
            }

            // 6. EXPLOSIVE REAL-TIME HONOR OF KINGS COMBAT & SUMMONER SPELL VFX (z = 185..215)
            for v in &self.active_vfx {
                let t = (v.age / v.duration).clamp(0.0, 1.0);
                let fade = 1.0 - t;
                let (x1, y1) = to_g(v.ev.x1, v.ev.y1);
                let (x2, y2) = to_g(v.ev.x2, v.ev.y2);

                match v.ev.kind {
                    VfxKind::RedBuffBurn => {
                        let r = 8.0 + t * 14.0;
                        draw_ring(ctx, x2, y2, r, r * 0.72, 2.8, 190, with_alpha(0xFF5A24, fade * 0.95), 12, t * 3.0);
                        draw_ring(ctx, x2, y2 - t * 8.0, r * 0.55, r * 0.45, 2.0, 191, with_alpha(0xFFD658, fade), 10, -t * 4.0);
                    }
                    VfxKind::TyrantLightning => {
                        draw_lightning(ctx, x1, y1 - 8.0, x2, y2 - 8.0, 195, with_alpha(0xFFB838, fade), with_alpha(0xFFFCE6, fade), self.anim_time * 12.0, 9.0);
                        draw_ring(ctx, x2, y2, 7.0 + t * 18.0, (7.0 + t * 18.0) * 0.65, 2.6, 194, with_alpha(0xFFE066, fade), 12, t * 4.0);
                    }
                    VfxKind::ShadowLightning => {
                        draw_lightning(ctx, x1, y1 - 8.0, x2, y2 - 8.0, 195, with_alpha(0x4CE2FF, fade), with_alpha(0xF0FEFF, fade), self.anim_time * 15.0, 11.0);
                        draw_ring(ctx, x2, y2, 8.0 + t * 22.0, (8.0 + t * 22.0) * 0.65, 3.0, 194, with_alpha(0x9C68FF, fade), 14, -t * 5.0);
                    }
                    VfxKind::StormThunder => {
                        // Towering vertical golden-cyan heavenly thunderbolt slamming from sky!
                        draw_lightning(ctx, x2 + 4.0, y2 - 125.0, x2, y2, 200, with_alpha(0x4EE0FF, fade), with_alpha(0xFFFCE4, fade), self.anim_time * 18.0, 12.0);
                        let r = 10.0 + t * 32.0;
                        draw_ring(ctx, x2, y2, r, r * 0.62, 3.4, 198, with_alpha(0x52E2FF, fade), 16, t * 3.0);
                        draw_ring(ctx, x2, y2, r * 0.65, r * 0.40, 2.4, 199, with_alpha(0xFFDC62, fade), 12, -t * 4.0);
                    }
                    VfxKind::Smite => {
                        // Iconic Honor of Kings golden-orange Smite sky pillar + impact ring!
                        ctx.draw_line("Game", x2, y2 - 110.0, x2, y2, 10.0 * fade + 2.0, 200, with_alpha(0xFF9E2C, fade * 0.85));
                        ctx.draw_line("Game", x2, y2 - 110.0, x2, y2, 4.0 * fade + 1.0, 201, with_alpha(0xFFF8CC, fade));
                        let r = 10.0 + t * 28.0;
                        draw_ring(ctx, x2, y2, r, r * 0.65, 3.2, 199, with_alpha(0xFFB438, fade), 14, t * 2.5);
                        if t < 0.45 {
                            ctx.draw_circle("Game", x2, y2, 11.0 * (1.0 - t * 2.0), 202, with_alpha(0xFFF6C8, fade));
                        }
                    }
                    VfxKind::Flash => {
                        // Golden starburst at origin + blink streak + landing ring!
                        ctx.draw_line("Game", x1, y1, x2, y2, 3.5 * fade + 1.0, 194, with_alpha(0xFFE46B, fade * 0.85));
                        let r1 = 6.0 + t * 20.0;
                        draw_ring(ctx, x1, y1, r1, r1 * 0.72, 2.8, 195, with_alpha(0xFFD84A, fade), 12, t * 4.0);
                        draw_ring(ctx, x2, y2, r1 * 1.1, r1 * 0.78, 3.2, 196, with_alpha(0xFFF6B8, fade), 12, -t * 4.0);
                    }
                    VfxKind::Execute => {
                        // Crimson-gold X-slash cross + shockwave ring!
                        let s = 14.0 + t * 18.0;
                        ctx.draw_line("Game", x1 - s, y1 - s, x1 + s, y1 + s, 4.5, 200, with_alpha(0xFF3A32, fade));
                        ctx.draw_line("Game", x1 + s, y1 - s, x1 - s, y1 + s, 4.5, 200, with_alpha(0xFF3A32, fade));
                        ctx.draw_line("Game", x1 - s * 0.8, y1 - s * 0.8, x1 + s * 0.8, y1 + s * 0.8, 2.0, 201, with_alpha(0xFFE898, fade));
                        ctx.draw_line("Game", x1 + s * 0.8, y1 - s * 0.8, x1 - s * 0.8, y1 + s * 0.8, 2.0, 201, with_alpha(0xFFE898, fade));
                        let r = 12.0 + t * 34.0;
                        draw_ring(ctx, x1, y1, r, r * 0.68, 3.0, 198, with_alpha(0xFF5638, fade), 14, t * 2.0);
                    }
                    VfxKind::Heal | VfxKind::HealPackPickup => {
                        let max_r = if v.ev.kind == VfxKind::Heal { 46.0 } else { 22.0 };
                        let r = 8.0 + t * max_r;
                        draw_ring(ctx, x1, y1, r, r * 0.68, 3.2, 192, with_alpha(0x44EB84, fade), 16, t * 2.0);
                        draw_ring(ctx, x1, y1, r * 0.62, r * 0.42, 2.0, 193, with_alpha(0xD6FFE4, fade), 12, -t * 3.0);
                        ctx.draw_rect("Game", x1 - 5.0, y1 - 14.0 - t * 12.0, 10.0, 3.0, 195, 0.5, with_alpha(0xB8FFCC, fade));
                        ctx.draw_rect("Game", x1 - 1.5, y1 - 17.5 - t * 12.0, 3.0, 10.0, 195, 0.5, with_alpha(0xB8FFCC, fade));
                    }
                    VfxKind::Stun => {
                        let r = 10.0 + t * 38.0;
                        draw_ring(ctx, x1, y1, r, r * 0.68, 3.6, 196, with_alpha(0xFFDC48, fade), 16, t * 3.0);
                        draw_ring(ctx, x1, y1, r * 0.72, r * 0.48, 2.0, 197, with_alpha(0xFFFAD0, fade), 12, -t * 3.0);
                    }
                    VfxKind::Purify => {
                        let r = 8.0 + t * 28.0;
                        draw_ring(ctx, x1, y1, r, r * 0.72, 3.4, 196, with_alpha(0x7AE4FF, fade), 14, t * 4.0);
                        draw_ring(ctx, x1, y1, r * 0.6, r * 0.45, 2.0, 197, with_alpha(0xF0FEFF, fade), 12, -t * 5.0);
                    }
                    VfxKind::Weaken => {
                        let r = 16.0 + t * 42.0;
                        draw_ring(ctx, x1, y1, r, r * 0.68, 3.2, 192, with_alpha(0xB466FF, fade * 0.9), 16, -t * 2.0);
                    }
                    VfxKind::Disrupt => {
                        // Electric purple turret-silence dome!
                        draw_lightning(ctx, x1, y1, x2, y2, 195, with_alpha(0xC068FF, fade), with_alpha(0xF8E4FF, fade), self.anim_time * 10.0, 7.0);
                        let r = 18.0 + t * 24.0;
                        draw_ring(ctx, x2, y2, r, r * 0.75, 3.4, 196, with_alpha(0xC868FF, fade), 16, t * 3.0);
                    }
                    VfxKind::Frenzy => {
                        let r = 10.0 + t * 24.0;
                        draw_ring(ctx, x1, y1, r, r * 0.68, 3.4, 194, with_alpha(0xFF3E58, fade), 14, t * 4.0);
                    }
                    VfxKind::Sprint => {
                        let r = 10.0 + t * 26.0;
                        draw_ring(ctx, x1, y1, r, r * 0.65, 2.8, 194, with_alpha(0x52C8FF, fade), 14, t * 5.0);
                    }
                    VfxKind::PortalTeleport => {
                        ctx.draw_line("Game", x1, y1 - 80.0, x1, y1, 8.0 * fade + 2.0, 198, with_alpha(0x4EE8FF, fade));
                        ctx.draw_line("Game", x2, y2 - 80.0, x2, y2, 8.0 * fade + 2.0, 198, with_alpha(0x5AF6FF, fade));
                        let r = 12.0 + t * 28.0;
                        draw_ring(ctx, x1, y1, r, r * 0.68, 3.0, 199, with_alpha(0x7CF4FF, fade), 14, t * 4.0);
                        draw_ring(ctx, x2, y2, r, r * 0.68, 3.0, 199, with_alpha(0xB8FCFF, fade), 14, -t * 4.0);
                    }
                    VfxKind::MidTowerShot => {
                        // Glowing comet projectile traveling from Mid Highground Tower spire to target!
                        let sx = x1;
                        let sy = y1 - 24.0;
                        let bx = sx + (x2 - sx) * t;
                        let by = sy + (y2 - sy) * t;
                        let tx = sx + (x2 - sx) * (t - 0.22).max(0.0);
                        let ty = sy + (y2 - sy) * (t - 0.22).max(0.0);
                        let (c_out, c_core) = if v.ev.team == 0 { (0x4CC2FF, 0xE6FCFF) } else { (0xFF5E3A, 0xFFF2B8) };
                        ctx.draw_line("Game", tx, ty, bx, by, 5.0, 196, with_alpha(c_out, 0.90));
                        ctx.draw_line("Game", tx, ty, bx, by, 2.2, 197, with_alpha(c_core, 1.0));
                        ctx.draw_circle("Game", bx, by, 5.5, 198, with_alpha(c_out, 0.92));
                        ctx.draw_circle("Game", bx, by, 2.8, 199, with_alpha(c_core, 1.0));
                    }
                }
            }
        }

        // ==================== B. SCREEN-SPACE DRAGON TIMER BAR & BANNER ON "UI" ====================
        let font = "asset/base/font/set/bold";
        let (uw, _uh) = ctx.draw_map_size("UI").unwrap_or((1920.0, 1080.0));
        let bw = 476.0;
        let bx = (uw - bw) * 0.5;
        let by = 56.0;
        let bh = 26.0;
        ctx.draw_rect("UI", bx, by, bw, bh, 50, 6.0, 0x141824CC);

        let tyrant_name = match self.cached.dragon_phase {
            DragonPhase::Shadow | DragonPhase::Storm => "暗影暴君",
            _ => "暴君",
        };
        let overlord_name = match self.cached.dragon_phase {
            DragonPhase::Storm => "风暴龙王",
            DragonPhase::Shadow => "暗影主宰",
            _ => "主宰",
        };
        let t_str = if self.cached.tyrant_alive {
            format!("{tyrant_name}: 已刷新")
        } else {
            format!("{tyrant_name}: {}:{:02}", self.cached.tyrant_respawn_sec / 60, self.cached.tyrant_respawn_sec % 60)
        };
        let o_str = if self.cached.overlord_alive {
            format!("{overlord_name}: 已刷新")
        } else {
            format!("{overlord_name}: {}:{:02}", self.cached.overlord_respawn_sec / 60, self.cached.overlord_respawn_sec % 60)
        };
        let status_tag = if self.cached.storm_active {
            "龙王决战"
        } else if self.cached.tower_shield_active {
            "塔保生效"
        } else if self.cached.portal.unlocked && !self.cached.portal.closed {
            "法阵已开"
        } else {
            "王者峡谷"
        };

        ctx.draw_text("UI", &t_str, font, (bx + 10.0, by, 156.0, bh), 51, 13.0, 0xF0C458FF, TextAlignXV1::Left, TextAlignYV1::Center);
        ctx.draw_text("UI", &o_str, font, (bx + 174.0, by, 170.0, bh), 51, 13.0, 0xC688FFFF, TextAlignXV1::Center, TextAlignYV1::Center);
        ctx.draw_text("UI", status_tag, font, (bx + 352.0, by, 114.0, bh), 51, 13.0, 0x62E2F0FF, TextAlignXV1::Right, TextAlignYV1::Center);

        if let Some((ev, rem)) = &self.active_banner {
            let alpha = if *rem < 0.5 {
                (*rem / 0.5).clamp(0.0, 1.0)
            } else if *rem > 2.8 {
                ((3.2 - *rem) / 0.4).clamp(0.0, 1.0)
            } else {
                1.0
            };
            let a_u32 = (alpha * 235.0) as u32;
            let bg = (0x141824 << 8) | a_u32;
            let acc = (ev.accent_rgba & 0xFFFFFF00) | ((alpha * 255.0) as u32);
            let sub_c = 0xD2D8E600 | ((alpha * 240.0) as u32);

            let w = 520.0;
            let x = (uw - w) * 0.5;
            let y = 92.0;
            let h = 58.0;
            ctx.draw_rect("UI", x, y, w, h, 80, 10.0, bg);
            ctx.draw_rect("UI", x, y, 5.0, h, 81, 2.0, acc);
            ctx.draw_rect("UI", x + w - 5.0, y, 5.0, h, 81, 2.0, acc);
            ctx.draw_text("UI", &ev.title, font, (x + 14.0, y + 6.0, w - 28.0, 26.0), 82, 20.0, acc, TextAlignXV1::Center, TextAlignYV1::Center);
            ctx.draw_text("UI", &ev.subtitle, font, (x + 14.0, y + 32.0, w - 28.0, 22.0), 82, 14.0, sub_c, TextAlignXV1::Center, TextAlignYV1::Center);
        }
    }
}
