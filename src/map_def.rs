//! `StableMapCustomizer`: installs the authentic 30x30 King's Gorge walls, bushes,
//! 27 tactical regions, lanes, nexus/fountain positions, towers, and jungle camps.

use std::sync::atomic::{AtomicBool, Ordering};

use mod_api_stable::{GameModeKindV1, StableJsonDoc, StableMapCustomizer};

use crate::map_data;

/// True when `mechanics.rs` should spawn the 9th Mid Highground tower via lightweight SDK `spawn_unit`.
/// (Engine `TowerType` has 8 enum variants; `TwinA`/`TwinB` map to Top/Bot Highground towers.)
pub static NEEDS_SDK_MID_HG: AtomicBool = AtomicBool::new(true);

/// True when `mechanics.rs` should spawn the 5th/6th jungle camps (Wolf & Boar) via lightweight SDK `spawn_unit`.
pub static NEEDS_SDK_EXTRA_CAMPS: AtomicBool = AtomicBool::new(true);

pub struct KingsGorgeMapCustomizer;

impl StableMapCustomizer for KingsGorgeMapCustomizer {
    fn customize(&self, mode: Option<GameModeKindV1>, doc: &mut StableJsonDoc<'_>) {
        // Only transform 5v5 MOBA matches; leave SingleLane / DeathMatch completely untouched!
        if mode != Some(GameModeKindV1::Moba) {
            return;
        }

        // Apply full 30x30 authentic King's Gorge geometry & macro graph (synchronized 1:1 with map_setting.map_setting!)
        let _ = doc.set_json("walls", map_data::WALLS_JSON);
        let _ = doc.set_json("bushes", map_data::BUSHES_JSON);
        let _ = doc.set_json("regions", map_data::REGIONS_JSON);
        let _ = doc.set_json("region_adj", map_data::REGION_ADJ_JSON);
        let _ = doc.set_json("region_dist", map_data::REGION_DIST_JSON);
        let _ = doc.set_json("region_centers", map_data::REGION_CENTERS_JSON);
        let _ = doc.set_json("is_line_region", map_data::IS_LINE_REGION_JSON);
        let _ = doc.set_json("lane_regions", map_data::LANE_REGIONS_JSON);
        let _ = doc.set_json("nexus_pos", map_data::NEXUS_POS_JSON);
        let _ = doc.set_json("fountains", map_data::FOUNTAINS_JSON);
        let _ = doc.set_json("lanes", map_data::LANES_JSON);

        // Apply authentic King's Gorge 8 native tower positions (Top/Top2/TwinA=TopHG, Mid/Mid2, Bot/Bot2/TwinB=BotHG)
        // Mid Highground is cleanly handled via lightweight SDK unit (`kg_mid_tower_blue`/`red`) so all 9 towers work
        // without risking duplicate TowerType enum collisions inside the engine's tower lookup maps.
        let _ = doc.set_json("towers", map_data::TOWERS_NATIVE_JSON);
        NEEDS_SDK_MID_HG.store(true, Ordering::Relaxed);

        // Apply authentic King's Gorge 4 core native jungle camps (Red Buff=Rhino, Blue Buff=Mushroom, Lizard=Stump, Bird=Bee)
        // + Overlord (Morgard) + Tyrant (Serpen).
        // Wolf & Boar (5th & 6th camps) are cleanly managed by `mechanics.rs` + `ai.rs` so native TeamPlan enum indexing stays 100% safe!
        let _ = doc.set_json("camps", map_data::CAMPS_NATIVE_JSON);
        NEEDS_SDK_EXTRA_CAMPS.store(true, Ordering::Relaxed);
    }
}
