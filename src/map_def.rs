//! `StableMapCustomizer`: installs the authentic 30x30 King's Gorge walls, bushes,
//! 27 tactical regions, lanes, nexus/fountain positions, towers, and jungle camps.
//!
//! Automatically detects the exact runtime JSON shape of `walls`, `bushes`, `towers`,
//! and `camps` from the host's vanilla document so schema validation always passes cleanly.

use std::collections::VecDeque;
use std::sync::atomic::{AtomicBool, Ordering};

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
fn compute_clusters(bits: &[u32; 30]) -> ([[usize; 30]; 30], Vec<Vec<(usize, usize)>>) {
    let mut ids = [[0usize; 30]; 30];
    let mut clusters = Vec::new();
    let mut next_id = 1usize;
    for x in 0..30 {
        for y in 0..30 {
            if !bit_set(bits, x, y) || ids[x][y] != 0 {
                continue;
            }
            let cid = next_id;
            next_id += 1;
            let mut cells = Vec::new();
            let mut q = VecDeque::new();
            ids[x][y] = cid;
            q.push_back((x, y));
            while let Some((cx, cy)) = q.pop_front() {
                cells.push((cx, cy));
                for (dx, dy) in [(1i32, 0), (-1, 0), (0, 1), (0, -1)] {
                    let nx = cx as i32 + dx;
                    let ny = cy as i32 + dy;
                    if (0..30).contains(&nx) && (0..30).contains(&ny) {
                        let (ux, uy) = (nx as usize, ny as usize);
                        if bit_set(bits, ux, uy) && ids[ux][uy] == 0 {
                            ids[ux][uy] = cid;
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
pub fn format_grid_for_schema(bits: &[u32; 30], schema: GridSchema, use_cluster_ids: bool) -> String {
    match schema {
        GridSchema::BoolGrid30 => {
            let mut out = String::with_capacity(6000);
            out.push('[');
            for x in 0..30 {
                if x > 0 { out.push(','); }
                out.push('[');
                for y in 0..30 {
                    if y > 0 { out.push(','); }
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
            for x in 0..30 {
                if x > 0 { out.push(','); }
                out.push('[');
                for y in 0..30 {
                    if y > 0 { out.push(','); }
                    let v = if use_cluster_ids {
                        ids[x][y]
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

fn maybe_write_schema_diag(doc: &StableJsonDoc<'_>) {
    static WROTE_ONCE: AtomicBool = AtomicBool::new(false);
    if WROTE_ONCE.swap(true, Ordering::Relaxed) {
        return;
    }
    let path = crate::config::config_path().with_file_name("map_schema_diag.txt");
    if path.exists() {
        return;
    }
    let fields = [
        "walls", "bushes", "regions", "region_adj", "region_dist",
        "region_centers", "is_line_region", "lane_regions",
        "nexus_pos", "fountains", "lanes", "towers", "camps",
    ];
    let mut report = String::new();
    for f in fields {
        let val = doc.get_json(f).unwrap_or_else(|| "<None>".to_string());
        let snip: String = val.chars().take(180).collect();
        report.push_str(&format!("{f} (len={}): {snip}\n", val.len()));
    }
    if let Some(p) = path.parent() {
        let _ = std::fs::create_dir_all(p);
    }
    let _ = std::fs::write(path, report);
}

pub struct KingsGorgeMapCustomizer;

impl StableMapCustomizer for KingsGorgeMapCustomizer {
    fn customize(&self, mode: Option<GameModeKindV1>, doc: &mut StableJsonDoc<'_>) {
        // Only transform 5v5 MOBA matches; leave SingleLane / DeathMatch completely untouched!
        if mode != Some(GameModeKindV1::Moba) {
            return;
        }

        maybe_write_schema_diag(doc);

        let mut log = String::new();
        fn set_log(log: &mut String, doc: &mut StableJsonDoc<'_>, key: &str, val: &str) {
            let ok = doc.set_json(key, val);
            log.push_str(&format!("{key}: ok={ok} (len={})\n", val.len()));
        }

        // 1. Adapt `walls` and `bushes` strictly to the host's exact serde representation!
        if let Some(w_sample) = doc.get_json("walls") {
            let schema = detect_grid_schema(&w_sample);
            let encoded = format_grid_for_schema(&map_data::WALL_COL_BITS, schema, false);
            set_log(&mut log, doc, "walls", &encoded);
        }
        if let Some(b_sample) = doc.get_json("bushes") {
            let schema = detect_grid_schema(&b_sample);
            let encoded = format_grid_for_schema(&map_data::BUSH_COL_BITS, schema, true);
            set_log(&mut log, doc, "bushes", &encoded);
        }

        // 2. Apply full 30x30 macro graph & coordinates (synchronized 1:1 with map_setting.map_setting!)
        set_log(&mut log, doc, "regions", map_data::REGIONS_JSON);
        set_log(&mut log, doc, "region_adj", map_data::REGION_ADJ_JSON);
        set_log(&mut log, doc, "region_dist", map_data::REGION_DIST_JSON);
        set_log(&mut log, doc, "region_centers", map_data::REGION_CENTERS_JSON);
        set_log(&mut log, doc, "is_line_region", map_data::IS_LINE_REGION_JSON);
        set_log(&mut log, doc, "lane_regions", map_data::LANE_REGIONS_JSON);
        set_log(&mut log, doc, "nexus_pos", map_data::NEXUS_POS_JSON);

        // 3. Fountains: match host schema (4-int bounding rects [[x0,y0,x1,y1],...] in 0.8.0!)
        if let Some(f_sample) = doc.get_json("fountains") {
            let commas_in_first = f_sample
                .split("],[")
                .next()
                .map_or(0, |s| s.matches(',').count());
            if commas_in_first >= 3 {
                set_log(&mut log, doc, "fountains", map_data::FOUNTAINS_JSON);
            } else {
                let pts = format!(
                    "[[{},{}],[{},{}]]",
                    map_data::FOUNTAIN_BLUE.0,
                    map_data::FOUNTAIN_BLUE.1,
                    map_data::FOUNTAIN_RED.0,
                    map_data::FOUNTAIN_RED.1
                );
                set_log(&mut log, doc, "fountains", &pts);
            }
        }
        set_log(&mut log, doc, "lanes", map_data::LANES_JSON);

        // 4. Apply authentic King's Gorge 8 native towers + 4 core camps + Overlord/Tyrant
        if let Some(t_orig) = doc.get_json("towers") {
            log.push_str(&format!("orig_towers={t_orig}\n"));
            if t_orig.contains("\"ty\"") && t_orig.contains("\"pos\":[[") {
                set_log(&mut log, doc, "towers", map_data::TOWERS_NATIVE_JSON);
            }
        }
        NEEDS_SDK_MID_HG.store(true, Ordering::Relaxed);

        if let Some(c_orig) = doc.get_json("camps") {
            log.push_str(&format!("orig_camps={c_orig}\n"));
            if c_orig.contains("\"ty\"") && c_orig.contains("\"pos\":[[") {
                set_log(&mut log, doc, "camps", map_data::CAMPS_NATIVE_JSON);
            }
        }
        NEEDS_SDK_EXTRA_CAMPS.store(true, Ordering::Relaxed);

        // Write lightweight diagnostic report to verify every field committed cleanly
        let diag_path = crate::config::config_path().with_file_name("map_apply_diag.txt");
        if let Some(p) = diag_path.parent() {
            let _ = std::fs::create_dir_all(p);
        }
        let _ = std::fs::write(diag_path, log);
    }
}
