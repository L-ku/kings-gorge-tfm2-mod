//! # King's Gorge (`kings_gorge` v1.0.0)
//!
//! Workshop-ready, 100% original, zero-lag Honor of Kings 5v5 map & rules overhaul
//! for Teamfight Manager 2 (`0.8.0+`, Stable ABI level 13).
//!
//! Author: L-ku

mod ai;
mod audio;
mod config;
mod hud;
mod map_data;
mod map_def;
mod mechanics;
mod state;
mod strategy_ui;
mod summoner;

use std::sync::Mutex;

use mod_api_stable::{
    declare_stable_mod, LogLevel, StableClient, StableExtension, StableHost, StableMod,
};

use crate::ai::KingsGorgePlayerAi;
use crate::config::load_global_config;
use crate::hud::HudState;
use crate::map_def::KingsGorgeMapCustomizer;
use crate::mechanics::KingsGorgeMatchHook;
use crate::strategy_ui::StrategyUiController;

struct KingsGorgeClientExt {
    strategy_ui: StrategyUiController,
    hud: Mutex<HudState>,
}

impl Default for KingsGorgeClientExt {
    fn default() -> Self {
        Self {
            strategy_ui: StrategyUiController::default(),
            hud: Mutex::new(HudState::default()),
        }
    }
}

impl StableExtension for KingsGorgeClientExt {
    fn on_init(&self, _ctx: &mut StableClient<'_>) {
        let _ = load_global_config();
    }

    fn post_update(&self, ctx: &mut StableClient<'_>, dt_micros: u64) {
        self.strategy_ui.post_update(ctx);
        if let Ok(mut h) = self.hud.lock() {
            h.update(ctx, dt_micros);
        }
    }

    fn pre_render(&self, ctx: &mut StableClient<'_>) {
        if let Ok(h) = self.hud.lock() {
            h.pre_render(ctx);
        }
    }

    fn post_render(&self, ctx: &mut StableClient<'_>) {
        if let Ok(h) = self.hud.lock() {
            h.post_render(ctx);
        }
    }
}

fn init(host: &StableHost) -> StableMod {
    let v = host.game_version();
    host.log(
        LogLevel::Info,
        &format!(
            "kings_gorge v1.0.0 loaded (game {}.{}.{}, host ABI {})",
            v.major,
            v.minor,
            v.patch,
            host.abi_level()
        ),
    );

    let mut m = StableMod::new("kings_gorge");
    m.set_map_customizer(KingsGorgeMapCustomizer);
    m.set_match_hook(KingsGorgeMatchHook::default());
    m.add_player_input_ai(KingsGorgePlayerAi::default());
    m.set_extension(KingsGorgeClientExt::default());
    m
}

declare_stable_mod!(init);

#[cfg(test)]
mod tests {
    use super::*;
    use crate::config::{KingsGorgeConfig, PacePreset, SummonerSpell};

    #[test]
    fn config_json_roundtrip_preserves_all_fields() {
        let mut cfg = KingsGorgeConfig::default();
        cfg.rules.pace = PacePreset::FastHalf;
        cfg.rules.red_blue_buff = false;
        cfg.summoner.auto_assign = false;
        cfg.summoner.lane_spells[0] = SummonerSpell::Execute;
        cfg.summoner.lane_spells[4] = SummonerSpell::Disrupt;
        cfg.tuning.blue_cdr_pct = 25;
        cfg.tuning.red_burn_dmg = 80;
        cfg.tuning.red_slow_pct = 24;
        cfg.tuning.buff_duration_sec = 80;

        let encoded = cfg.to_json();
        let decoded = KingsGorgeConfig::from_json(&encoded);
        assert_eq!(cfg, decoded);
    }

    #[test]
    fn pace_scaling_matches_standard_and_fast_presets() {
        let mut cfg = KingsGorgeConfig::default();
        cfg.rules.pace = PacePreset::Standard;
        assert_eq!(cfg.sec_to_ticks(240), 14_400);  // 4:00
        assert_eq!(cfg.sec_to_ticks(600), 36_000);  // 10:00
        assert_eq!(cfg.sec_to_ticks(1200), 72_000); // 20:00

        cfg.rules.pace = PacePreset::FastHalf;
        assert_eq!(cfg.sec_to_ticks(240), 7_200);   // 2:00
        assert_eq!(cfg.sec_to_ticks(600), 18_000);  // 5:00
        assert_eq!(cfg.sec_to_ticks(1200), 36_000); // 10:00
    }

    #[test]
    fn baked_path_navigates_cleanly_without_hitting_walls() {
        let (mut cx, mut cy) = map_data::NEXUS_BLUE;
        let (tx, ty) = map_data::NEXUS_RED;
        assert!(!map_data::is_wall_world(cx, cy));
        assert!(!map_data::is_wall_world(tx, ty));

        let mut steps = 0;
        while (cx / map_data::TILE_WORLD, cy / map_data::TILE_WORLD)
            != (tx / map_data::TILE_WORLD, ty / map_data::TILE_WORLD)
        {
            let (nx, ny) = map_data::next_waypoint(cx, cy, tx, ty);
            assert!(!map_data::is_wall_world(nx, ny), "Stepped into wall at ({nx},{ny})");
            cx = nx;
            cy = ny;
            steps += 1;
            assert!(steps < 64, "Pathing loop detected");
        }
        assert!(steps >= 20 && steps <= 40);
    }

    #[test]
    fn nearest_walkable_escapes_every_wall_tile() {
        for gx in 0..30u64 {
            for gy in 0..30u64 {
                let wx = gx * map_data::TILE_WORLD + 16_000;
                let wy = gy * map_data::TILE_WORLD + 16_000;
                let (nx, ny) = map_data::nearest_walkable(wx, wy);
                assert!(!map_data::is_wall_world(nx, ny));
            }
        }
    }

    #[test]
    fn key_objectives_and_buffs_are_on_walkable_tiles() {
        let pts = [
            map_data::NEXUS_BLUE, map_data::NEXUS_RED,
            map_data::FOUNTAIN_BLUE, map_data::FOUNTAIN_RED,
            map_data::MID_HG_BLUE, map_data::MID_HG_RED,
            map_data::RED_BUFF_BLUE, map_data::RED_BUFF_RED,
            map_data::BLUE_BUFF_BLUE, map_data::BLUE_BUFF_RED,
            map_data::WOLF_BLUE, map_data::WOLF_RED,
            map_data::BOAR_BLUE, map_data::BOAR_RED,
            map_data::OVERLORD_POS, map_data::TYRANT_POS,
            map_data::PRIMAL_PORTAL_POS, map_data::SPACE_SPIRIT_POS, map_data::RED_FALCON_POS,
        ];
        for (x, y) in pts {
            assert!(!map_data::is_wall_world(x, y), "Objective ({x},{y}) inside wall!");
        }
    }

    #[test]
    fn blue_red_objectives_have_exact_180_degree_symmetry() {
        let pairs = [
            (map_data::NEXUS_BLUE, map_data::NEXUS_RED),
            (map_data::FOUNTAIN_BLUE, map_data::FOUNTAIN_RED),
            (map_data::MID_HG_BLUE, map_data::MID_HG_RED),
            (map_data::RED_BUFF_BLUE, map_data::RED_BUFF_RED),
            (map_data::BLUE_BUFF_BLUE, map_data::BLUE_BUFF_RED),
            (map_data::WOLF_BLUE, map_data::WOLF_RED),
            (map_data::BOAR_BLUE, map_data::BOAR_RED),
            (map_data::OVERLORD_POS, map_data::TYRANT_POS),
            (map_data::SPACE_SPIRIT_POS, map_data::RED_FALCON_POS),
        ];
        for ((bx, by), (rx, ry)) in pairs {
            assert_eq!(bx + rx, map_data::WORLD_SIZE, "X symmetry mismatch: {bx} + {rx}");
            assert_eq!(by + ry, map_data::WORLD_SIZE, "Y symmetry mismatch: {by} + {ry}");
        }
    }

    #[test]
    fn summoner_spell_cycle_and_lane_auto_assign() {
        use mod_api_stable::{LaneV1, StatV1};
        let mut s = SummonerSpell::Flash;
        for _ in 0..10 {
            assert!(s.cooldown_sec() >= 30);
            s = s.next();
        }
        assert_eq!(s, SummonerSpell::Flash);

        let st = StatV1 { attack: 70, magic_power: 60, defence: 40, move_speed: 920, ..Default::default() };
        assert_eq!(summoner::auto_assign_spell(Some(LaneV1::Jungle), &st, 1), SummonerSpell::Smite);
        assert_eq!(summoner::auto_assign_spell(Some(LaneV1::Support), &st, 0), SummonerSpell::Heal);
        assert_eq!(summoner::auto_assign_spell(Some(LaneV1::Support), &st, 2), SummonerSpell::Disrupt);

        let mut cfg = KingsGorgeConfig::default();
        cfg.summoner.auto_assign = false;
        cfg.summoner.lane_spells[2] = SummonerSpell::Purify;
        assert_eq!(summoner::resolve_lane_spell(&cfg, Some(LaneV1::Mid), &st, 2), SummonerSpell::Purify);
    }

    #[test]
    fn sfx_and_banner_queues_enforce_bounded_memory() {
        let key = state::SimKey { origin_kind: 2, match_id: 999, replay_id: u64::MAX, set_index: 0, seed: 0 };
        state::reset_visible_bus(key);
        for i in 0..600 {
            state::set_visible_record_tick(i * 12);
            state::push_sfx("kg_buff_get");
            state::push_banner(state::BannerEvent {
                title: "t".to_string(),
                subtitle: "s".to_string(),
                accent_rgba: 0xFFFFFFFF,
                sfx_key: "kg_tyrant",
                voice_key: "tyrant_kill",
            });
        }
        let b = state::bus().lock().unwrap();
        assert!(b.timed_sfx.len() <= 512);
        assert!(b.timed_banners.len() <= 128);
        assert_eq!(hud::parse_clock_mm_ss("02:21"), Some(141));
        assert_eq!(hud::parse_clock_mm_ss("00:04"), Some(4));
        assert_eq!(hud::parse_clock_mm_ss("bad"), None);
    }

    #[test]
    fn timed_buff_encodes_name_and_duration_correctly() {
        let b = summoner::make_timed_buff("kg_blue_buff", 4200);
        assert_eq!(b.name_len, "kg_blue_buff".len());
        assert_eq!(&b.name_buf[..b.name_len], b"kg_blue_buff");
        assert_eq!(b.duration_tick, 4200);
    }

    #[test]
    fn map_def_grid_schema_detection_and_formatting() {
        use crate::map_def::{detect_grid_schema, format_grid_for_schema, GridSchema};
        assert_eq!(detect_grid_schema("[[3,10],[3,11]]"), GridSchema::CoordPairs);
        assert_eq!(detect_grid_schema("[[[0,3],[0,4]],[[3,0]]]"), GridSchema::CoordClusters);
        assert_eq!(detect_grid_schema("[[0,0,0,0,0,0,0,0,0,0]]"), GridSchema::UsizeGrid30);
        assert_eq!(detect_grid_schema("[[false,false,true]]"), GridSchema::BoolGrid30);

        let w_pairs = format_grid_for_schema(&map_data::WALL_COL_BITS, GridSchema::CoordPairs, false);
        assert!(w_pairs.starts_with("[[") && !w_pairs.contains("false"));
        let b_clusters = format_grid_for_schema(&map_data::BUSH_COL_BITS, GridSchema::CoordClusters, true);
        assert!(b_clusters.starts_with("[[[") && !b_clusters.contains("false"));
        let b_ugrid = format_grid_for_schema(&map_data::BUSH_COL_BITS, GridSchema::UsizeGrid30, true);
        assert!(b_ugrid.starts_with("[[") && b_ugrid.ends_with("]]"));
        assert!(!b_ugrid.contains("false") && !b_ugrid.contains("true"));
        // Verify exact 30x30 row-major [y][x] integer grid matching TFM2 MapDef schema
        let rows: Vec<&str> = b_ugrid[2..b_ugrid.len() - 2].split("],[").collect();
        assert_eq!(rows.len(), 30);
        let mut max_cluster = 0usize;
        for (y, row) in rows.iter().enumerate() {
            let vals: Vec<usize> = row.split(',').map(|s| s.parse().unwrap()).collect();
            assert_eq!(vals.len(), 30);
            for (x, &v) in vals.iter().enumerate() {
                let is_b = (map_data::BUSH_COL_BITS[x] >> y) & 1 != 0;
                assert_eq!(v > 0, is_b);
                max_cluster = max_cluster.max(v);
            }
        }
        assert!(max_cluster >= 10, "expected >=10 distinct bush clusters, got {max_cluster}");

        // Verify REGIONS_JSON is row-major [y][x]: row 0 ends at Red Nexus (26), row 29 starts at Blue Nexus (0)!
        let r_rows: Vec<&str> = map_data::REGIONS_JSON[2..map_data::REGIONS_JSON.len() - 2]
            .split("],[")
            .collect();
        assert_eq!(r_rows.len(), 30);
        let row0: Vec<usize> = r_rows[0].split(',').map(|s| s.parse().unwrap()).collect();
        let row29: Vec<usize> = r_rows[29].split(',').map(|s| s.parse().unwrap()).collect();
        assert_eq!(row0[29], 26, "top-right (y=0,x=29) must be Red Nexus region 26");
        assert_eq!(row29[0], 0, "bottom-left (y=29,x=0) must be Blue Nexus region 0");

        // Verify EVERY consecutive pair in all 6 lane_regions is strictly adjacent in REGION_ADJ_JSON!
        let adj_lists: Vec<Vec<usize>> = map_data::REGION_ADJ_JSON[2..map_data::REGION_ADJ_JSON.len() - 2]
            .split("],[")
            .map(|s| s.split(',').map(|n| n.parse().unwrap()).collect())
            .collect();
        assert_eq!(adj_lists.len(), 27);
        // Parse every `"seq":[...]` directly from `LANE_REGIONS_JSON` and verify strict adjacency!
        let mut rest = map_data::LANE_REGIONS_JSON;
        let mut seq_count = 0usize;
        while let Some(pos) = rest.find("\"seq\":[") {
            let after = &rest[pos + 7..];
            let end = after.find(']').expect("closing ] for lane_regions seq");
            let seq: Vec<usize> = after[..end].split(',').map(|n| n.parse().unwrap()).collect();
            assert_eq!(seq.len(), 7, "expected 7 regions per lane sequence");
            for w in seq.windows(2) {
                assert!(
                    adj_lists[w[0]].contains(&w[1]),
                    "lane_region step {} -> {} missing from region_adj[{}]={:?}",
                    w[0], w[1], w[0], adj_lists[w[0]]
                );
            }
            seq_count += 1;
            rest = &after[end + 1..];
        }
        assert_eq!(seq_count, 6, "expected 6 lane_regions sequences");
    }

    #[test]
    fn per_sim_bridge_isolates_concurrent_matches() {
        use std::sync::atomic::Ordering;
        let k1 = state::SimKey { origin_kind: 1, match_id: 101, replay_id: u64::MAX, set_index: 0, seed: 0 };
        let k2 = state::SimKey { origin_kind: 1, match_id: 102, replay_id: u64::MAX, set_index: 0, seed: 0 };
        let s1 = state::register_sim_bridge(k1);
        let s2 = state::register_sim_bridge(k2);

        state::queue_spell_cast_in(
            &s1,
            state::SpellCastRequest {
                player_id: 1,
                caster_entity: 11,
                spell: SummonerSpell::Smite,
                target_entity: Some(99),
                target_pos: (100_000, 200_000),
            },
        );
        assert!(s1.has_pending_spells.load(Ordering::Acquire));
        assert!(!s2.has_pending_spells.load(Ordering::Acquire));
        assert_eq!(state::get_sim_bridge(k1).unwrap().inner.lock().unwrap().pending_spells.len(), 1);
        assert_eq!(state::get_sim_bridge(k2).unwrap().inner.lock().unwrap().pending_spells.len(), 0);

        state::remove_sim_bridge(k1);
        state::remove_sim_bridge(k2);
        assert!(state::get_sim_bridge(k1).is_none());
    }
}
