//! Lightweight zero-lag in-match HUD & world-space visual overlays via official `pre_render`/`post_render`.
//! Draws: Red/Blue double-ring foot auras, Storm Awakening ring, Primal Portal pulse & channel ring,
//! T1 Heal Pack indicators, Vision Spirit scout pulse, Buff 10s pre-respawn indicators, compact
//! Dragon/Rift timer bar, and smooth King's Gorge announcement banners.

use mod_api_stable::{StableClient, TextAlignXV1, TextAlignYV1};

use crate::audio::{play_event_audio, play_sfx_only};
use crate::config::load_global_config;
use crate::map_data;
use crate::state::{bus, BannerEvent, DragonPhase, RenderSnapshot};

#[derive(Default)]
pub struct HudState {
    cached: RenderSnapshot,
    active_banner: Option<(BannerEvent, f32)>, // (event, seconds_remaining)
    anim_time: f32,
}

impl HudState {
    pub fn update(&mut self, ctx: &mut StableClient<'_>, dt_micros: u64) {
        let dt = (dt_micros as f32 / 1_000_000.0).clamp(0.0, 0.1);
        self.anim_time += dt;

        if !ctx.is_in_game() {
            self.cached.active = false;
            self.active_banner = None;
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
    }

    /// World-space floor overlays drawn UNDER entities (`pre_render` on `"Game"` map).
    pub fn pre_render(&self, ctx: &mut StableClient<'_>) {
        if !ctx.is_in_game() || !self.cached.active {
            return;
        }
        let Some((mw, mh)) = ctx.draw_map_size("Game") else { return };
        let ox = (mw - 960.0) * 0.5;
        let oy = (mh - 960.0) * 0.5;
        let to_g = |wx: u64, wy: u64| -> (f32, f32) {
            (ox + wx as f32 / 1000.0, oy + wy as f32 / 1000.0)
        };
        let pulse = 0.5 + 0.5 * (self.anim_time * 4.0).sin();

        // 1. Red & Blue Buff Double-Ring Foot Auras + Storm Awakening Ring (iconic Honor of Kings visual!)
        for bv in &self.cached.buff_visuals {
            let (gx, gy) = to_g(bv.x, bv.y);
            if bv.has_storm {
                let r = 24.0 + pulse * 2.5;
                ctx.draw_circle("Game", gx, gy + 4.0, r, 4, 0x5AD2FF55);
                ctx.draw_circle("Game", gx, gy + 4.0, r - 2.5, 4, 0xD8F8FF70);
            }
            if bv.has_red {
                // Outer Crimson-Gold Ring (猩红石像之力)
                let r = 19.0 + pulse * 1.5;
                ctx.draw_circle("Game", gx, gy + 4.0, r, 5, 0xFF5A3C66);
                ctx.draw_circle("Game", gx, gy + 4.0, r - 2.0, 5, 0xFFB85A44);
            }
            if bv.has_blue {
                // Inner Azure-Cyan Ring (蔚蓝石像之力)
                let r = 14.0 + pulse * 1.2;
                ctx.draw_circle("Game", gx, gy + 4.0, r, 6, 0x48C2FF77);
                ctx.draw_circle("Game", gx, gy + 4.0, r - 2.0, 6, 0xA8ECFF55);
            }
        }

        // 2. Primal Portal active cyan pulse & 3s channel indicator
        if self.cached.portal.unlocked && !self.cached.portal.closed {
            let (px, py) = to_g(self.cached.portal.x, self.cached.portal.y);
            ctx.draw_circle("Game", px, py, 20.0 + pulse * 5.0, 3, 0x4CE2F548);
            ctx.draw_circle("Game", px, py, 12.0, 3, 0x9EF6FF75);
            if self.cached.portal.channel_progress > 0.01 {
                let bar_w = 34.0;
                ctx.draw_rect("Game", px - bar_w * 0.5, py - 24.0, bar_w, 5.0, 20, 2.0, 0x121824CC);
                ctx.draw_rect(
                    "Game",
                    px - bar_w * 0.5,
                    py - 24.0,
                    bar_w * self.cached.portal.channel_progress,
                    5.0,
                    21,
                    2.0,
                    0x5AF2FFFF,
                );
            }
        }

        // 3. T1 Heal Packs (emerald '+' floor glow behind each T1 tower)
        for i in 0..6 {
            if !self.cached.heal_packs_ready[i] { continue; }
            let pos = if i < 3 { map_data::HEAL_PACKS_BLUE[i] } else { map_data::HEAL_PACKS_RED[i - 3] };
            let (hx, hy) = to_g(pos.0, pos.1);
            ctx.draw_circle("Game", hx, hy, 9.0 + pulse * 2.0, 3, 0x46DC7866);
            ctx.draw_rect("Game", hx - 4.0, hy - 1.5, 8.0, 3.0, 4, 0.0, 0xD8FFE4EE);
            ctx.draw_rect("Game", hx - 1.5, hy - 4.0, 3.0, 8.0, 4, 0.0, 0xD8FFE4EE);
        }

        // 4. Patrolling Vision Spirits (golden-jade scouting radar ring)
        for vs in &self.cached.vision_spirits {
            if !vs.active { continue; }
            let (vx, vy) = to_g(vs.x, vs.y);
            let col = if vs.team == 0 { 0x62C8FF44 } else { 0xFF826444 };
            ctx.draw_circle("Game", vx, vy, 28.0 + pulse * 6.0, 4, col);
            ctx.draw_circle("Game", vx, vy, 6.0, 5, 0xF8E888DD);
        }

        // 5. Red/Blue Buff 10s pre-respawn micro-rings on buff pedestals
        let b_spots = [map_data::BLUE_BUFF_BLUE, map_data::BLUE_BUFF_RED];
        let r_spots = [map_data::RED_BUFF_BLUE, map_data::RED_BUFF_RED];
        for side in 0..2 {
            let bs = self.cached.blue_buff_respawn[side];
            if (1..=10).contains(&bs) {
                let (bx, by) = to_g(b_spots[side].0, b_spots[side].1);
                ctx.draw_circle("Game", bx, by, 14.0 + pulse * 3.0, 3, 0x52C8FF66);
            }
            let rs = self.cached.red_buff_respawn[side];
            if (1..=10).contains(&rs) {
                let (rx, ry) = to_g(r_spots[side].0, r_spots[side].1);
                ctx.draw_circle("Game", rx, ry, 14.0 + pulse * 3.0, 3, 0xFF6A4866);
            }
        }
    }

    /// Screen-space compact Dragon Timer HUD & Announcement Banner (`post_render` on `"UI"` map).
    pub fn post_render(&self, ctx: &mut StableClient<'_>) {
        if !ctx.is_in_game() || !self.cached.active {
            return;
        }
        let font = "asset/base/font/set/bold";

        // 1. Compact King's Gorge Top Objective Bar (dynamically centered across any UI resolution)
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

        // 2. Active Announcement Banner (smooth fade in/out)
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
