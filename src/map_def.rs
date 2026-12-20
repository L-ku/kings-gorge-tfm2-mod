//! `StableMapCustomizer`: installs the authentic 30x30 King's Gorge walls, bushes,
//! 27 tactical regions, lanes, nexus/fountain positions, towers, and jungle camps.
//!
//! Automatically detects the exact runtime JSON shape of `walls`, `bushes`, `towers`,
//! and `camps` from the host's vanilla document so schema validation always passes cleanly.

use std::collections::VecDeque;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::OnceLock;

use mod_api_stable::{GameModeKindV1, StableJsonDoc, StableMapCustomizer};

use crate::map_data;

/// True when `mechanics.rs` should spawn the 9th Mid Highground tower via lightweight SDK `spawn_unit`.
/// (Engine `TowerType` has 8 enum variants; `TwinA`/`TwinB` map to Top/Bot Highground towers.)
pub static NEEDS_SDK_MID_HG: AtomicBool = AtomicBool::new(true);

/// True when `mechanics.rs` should spawn the 5th/6th jungle camps (Wolf & Boar) via lightweight SDK `spawn_unit`.
pub static NEEDS_SDK_EXTRA_CAMPS: AtomicBool = AtomicBool::new(true);

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum GridSchema {
    BoolGrid30,
    UsizeGrid30,
    CoordPairs,
    CoordClusters,
}

/// Detect the exact serde JSON layout of `walls` or `bushes` from the host's vanilla JSON.
pub fn detect_grid_schema(sample: &str) -> GridSchema {
    let s = sample.trim();
    if s.starts_with("[[[") {
        return GridSchema::CoordClusters;
    }
    if s.contains("true") || s.contains("false") {
        return GridSchema::BoolGrid30;
    }
    // Distinguish `[[x,y],[x,y],...]` (1 comma inside first inner `[...]`) vs `[[0,0,...],...]` (29 commas)
    if let Some(after_outer) = s.strip_prefix('[') {
        if let Some(inner_start) = after_outer.find('[') {
            if let Some(inner_end_rel) = after_outer[inner_start + 1..].find(']') {
                let inner = &after_outer[inner_start + 1..inner_start + 1 + inner_end_rel];
                let commas = inner.bytes().filter(|&b| b == b',').count();
                if commas <= 2 {
                    return GridSchema::CoordPairs;
                }
            }
        }
    }
    GridSchema::UsizeGrid30
}

fn bit_set(bits: &[u32; 30], x: usize, y: usize) -> bool {
    (bits[x] & (1u32 << y)) != 0
}

/// Group 4-connected bush tiles into cluster IDs (1..=K) and coordinate lists.
/// Returns `ids[y][x]` (row-major `[y][x]`, matching TFM2's `MapDef` 30x30 JSON layout!).
fn compute_clusters(bits: &[u32; 30]) -> ([[usize; 30]; 30], Vec<Vec<(usize, usize)>>) {
    let mut ids = [[0usize; 30]; 30];
    let mut clusters = Vec::new();
    let mut next_id = 1usize;
    for y in 0..30 {
        for x in 0..30 {
            if !bit_set(bits, x, y) || ids[y][x] != 0 {
                continue;
            }
            let cid = next_id;
            next_id += 1;
            let mut cells = Vec::new();
            let mut q = VecDeque::new();
            ids[y][x] = cid;
            q.push_back((x, y));
            while let Some((cx, cy)) = q.pop_front() {
                cells.push((cx, cy));
                for (dx, dy) in [(1i32, 0), (-1, 0), (0, 1), (0, -1)] {
                    let nx = cx as i32 + dx;
                    let ny = cy as i32 + dy;
                    if (0..30).contains(&nx) && (0..30).contains(&ny) {
                        let (ux, uy) = (nx as usize, ny as usize);
                        if bit_set(bits, ux, uy) && ids[uy][ux] == 0 {
                            ids[uy][ux] = cid;
                            q.push_back((ux, uy));
                        }
                    }
                }
            }
            clusters.push(cells);
        }
    }
    (ids, clusters)
}

/// Format 30x30 bitmask according to the host's exact detected serde schema.
/// Note: TFM2 `MapDef` 30x30 grids (`walls`, `bushes`, `regions`) are row-major `[y][x]`!
pub fn format_grid_for_schema(bits: &[u32; 30], schema: GridSchema, use_cluster_ids: bool) -> String {
    match schema {
        GridSchema::BoolGrid30 => {
            let mut out = String::with_capacity(6000);
            out.push('[');
            for y in 0..30 {
                if y > 0 { out.push(','); }
                out.push('[');
                for x in 0..30 {
                    if x > 0 { out.push(','); }
                    out.push_str(if bit_set(bits, x, y) { "true" } else { "false" });
                }
                out.push(']');
            }
            out.push(']');
            out
        }
        GridSchema::UsizeGrid30 => {
            let (ids, _) = if use_cluster_ids {
                compute_clusters(bits)
            } else {
                ([[0usize; 30]; 30], Vec::new())
            };
            let mut out = String::with_capacity(2400);
            out.push('[');
            for y in 0..30 {
                if y > 0 { out.push(','); }
                out.push('[');
                for x in 0..30 {
                    if x > 0 { out.push(','); }
                    let v = if use_cluster_ids {
                        ids[y][x]
                    } else if bit_set(bits, x, y) {
                        1
                    } else {
                        0
                    };
                    out.push_str(&v.to_string());
                }
                out.push(']');
            }
            out.push(']');
            out
        }
        GridSchema::CoordPairs => {
            let mut out = String::with_capacity(1024);
            out.push('[');
            let mut first = true;
            for x in 0..30 {
                for y in 0..30 {
                    if bit_set(bits, x, y) {
                        if !first { out.push(','); }
                        first = false;
                        out.push_str(&format!("[{x},{y}]"));
                    }
                }
            }
            out.push(']');
            out
        }
        GridSchema::CoordClusters => {
            let (_, clusters) = compute_clusters(bits);
            let mut out = String::with_capacity(1024);
            out.push('[');
            for (ci, cells) in clusters.iter().enumerate() {
                if ci > 0 { out.push(','); }
                out.push('[');
                for (i, (x, y)) in cells.iter().enumerate() {
                    if i > 0 { out.push(','); }
                    out.push_str(&format!("[{x},{y}]"));
                }
                out.push(']');
            }
            out.push(']');
            out
        }
    }
}

/// Pre-computed, host-schema-matched JSON payloads computed ONCE on the first MOBA match.
/// Eliminates all per-match `doc.get_json()`, string allocations, and disk I/O during
/// rapid career day-advances!
struct CachedMapPayload {
    walls: String,
    bushes: String,
    fountains: String,
    apply_towers: bool,
    apply_camps: bool,
}

static CACHED_PAYLOAD: OnceLock<CachedMapPayload> = OnceLock::new();

fn build_cached_payload(doc: &StableJsonDoc<'_>) -> CachedMapPayload {
    let walls = doc
        .get_json("walls")
        .map(|s| format_grid_for_schema(&map_data::WALL_COL_BITS, detect_grid_schema(&s), false))
        .unwrap_or_else(|| map_data::WALLS_JSON.to_string());

    // Use `map_data::BUSHES_JSON` directly when host expects `[[usize; 30]; 30]` so our exact
    // hide.rs-anchored Honor of Kings cluster IDs are preserved verbatim (0 panics guaranteed!).
    let bushes = doc
        .get_json("bushes")
        .map(|s| match detect_grid_schema(&s) {
            GridSchema::UsizeGrid30 => map_data::BUSHES_JSON.to_string(),
            other => format_grid_for_schema(&map_data::BUSH_COL_BITS, other, true),
        })
        .unwrap_or_else(|| map_data::BUSHES_JSON.to_string());

    let fountains = if let Some(f_sample) = doc.get_json("fountains") {
        let commas_in_first = f_sample
            .split("],[")
            .next()
            .map_or(0, |s| s.matches(',').count());
        if commas_in_first >= 3 {
            map_data::FOUNTAINS_JSON.to_string()
        } else {
            format!(
                "[[{},{}],[{},{}]]",
                map_data::FOUNTAIN_BLUE.0,
                map_data::FOUNTAIN_BLUE.1,
                map_data::FOUNTAIN_RED.0,
                map_data::FOUNTAIN_RED.1
            )
        }
    } else {
        map_data::FOUNTAINS_JSON.to_string()
    };

    let apply_towers = doc
        .get_json("towers")
        .is_some_and(|t| t.contains("\"ty\"") && t.contains("\"pos\":[["));
    let apply_camps = doc
        .get_json("camps")
        .is_some_and(|c| c.contains("\"ty\"") && c.contains("\"pos\":[["));

    CachedMapPayload {
        walls,
        bushes,
        fountains,
        apply_towers,
        apply_camps,
    }
}

pub struct KingsGorgeMapCustomizer;

impl StableMapCustomizer for KingsGorgeMapCustomizer {
    fn customize(&self, mode: Option<GameModeKindV1>, doc: &mut StableJsonDoc<'_>) {
        // Only transform 5v5 MOBA matches; leave SingleLane / DeathMatch completely untouched!
        if mode != Some(GameModeKindV1::Moba) {
            return;
        }

        let payload = CACHED_PAYLOAD.get_or_init(|| {
            NEEDS_SDK_MID_HG.store(true, Ordering::Relaxed);
            NEEDS_SDK_EXTRA_CAMPS.store(true, Ordering::Relaxed);
            build_cached_payload(doc)
        });

        // Ultra-fast zero-alloc, zero-disk-I/O path for every career & live match.
        // Every non-zero ID in `payload.bushes` is guaranteed to exist in TFM2 0.8.0's
        // `hide.rs` coordinate table while keeping 100% authentic Honor of Kings geometry!
        let _ = doc.set_json("walls", &payload.walls);
        let _ = doc.set_json("bushes", &payload.bushes);
        let _ = doc.set_json("regions", map_data::REGIONS_JSON);
        let _ = doc.set_json("region_adj", map_data::REGION_ADJ_JSON);
        let _ = doc.set_json("region_dist", map_data::REGION_DIST_JSON);
        let _ = doc.set_json("region_centers", map_data::REGION_CENTERS_JSON);
        let _ = doc.set_json("is_line_region", map_data::IS_LINE_REGION_JSON);
        let _ = doc.set_json("lane_regions", map_data::LANE_REGIONS_JSON);
        let _ = doc.set_json("nexus_pos", map_data::NEXUS_POS_JSON);
        let _ = doc.set_json("fountains", &payload.fountains);
        let _ = doc.set_json("lanes", map_data::LANES_JSON);
        if payload.apply_towers {
            let _ = doc.set_json("towers", map_data::TOWERS_NATIVE_JSON);
        }
        if payload.apply_camps {
            let _ = doc.set_json("camps", map_data::CAMPS_NATIVE_JSON);
        }
    }
}
