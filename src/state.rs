//! Shared zero-churn state bridging MatchHook (simulation), PlayerAi (decisions), and Client HUD/Audio.
//!
//! Critical performance architecture:
//! - Background career simulations run concurrently across TFM2's multi-threaded worker pool.
//! - Each concurrent `StableSim` gets its OWN isolated `SimBridge` (`AiObjectives` + `pending_spells`)
//!   keyed by `SimKey` with a `thread_local!` fast-path -> ZERO cross-match corruption and ZERO global
//!   mutex contention during career day-advances!
//! - The global `bus()` (`VisibleHudBus`) is ONLY touched by visible client matches (`ClientMatchView` /
//!   `ClientSpectate` / `ClientReplay`), so background day-advance simulations acquire ZERO global locks.

use std::cell::RefCell;
use std::collections::{HashMap, VecDeque};
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::{Arc, Mutex, OnceLock, RwLock};

use mod_api_stable::{SimOriginV1, StableSim};

use crate::config::SummonerSpell;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum DragonPhase {
    Early = 0,  // 0:00..4:00 (pre-spawn)
    Normal = 1, // 4:00..10:00 (Tyrant & Overlord)
    Shadow = 2, // 10:00..20:00 (Shadow Tyrant & Shadow Overlord)
    Storm = 3,  // 20:00+ (Storm Dragon)
}

#[derive(Clone, Copy, Debug)]
pub struct BuffVisual {
    pub x: u64,
    pub y: u64,
    pub has_blue: bool,
    pub has_red: bool,
    pub has_storm: bool,
}

#[derive(Clone, Copy, Debug)]
pub struct PortalVisual {
    pub unlocked: bool,
    pub closed: bool,
    pub x: u64,
    pub y: u64,
    pub channel_progress: f32, // 0.0..1.0
}

#[derive(Clone, Copy, Debug)]
pub struct VisionVisual {
    pub active: bool,
    pub team: usize,
    pub x: u64,
    pub y: u64,
}

#[derive(Clone, Debug)]
pub struct BannerEvent {
    pub title: String,
    pub subtitle: String,
    pub accent_rgba: u32,
    pub sfx_key: &'static str,
    pub voice_key: &'static str,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum VfxKind {
    RedBuffBurn,
    TyrantLightning,
    ShadowLightning,
    StormThunder,
    Flash,
    Smite,
    Execute,
    Heal,
    Stun,
    Purify,
    Weaken,
    Disrupt,
    Frenzy,
    Sprint,
    PortalTeleport,
    HealPackPickup,
    MidTowerShot,
}

#[derive(Clone, Copy, Debug)]
pub struct VfxEvent {
    pub kind: VfxKind,
    pub x1: u64,
    pub y1: u64,
    pub x2: u64,
    pub y2: u64,
    pub team: u8,
}

#[derive(Clone, Debug)]
pub struct RenderSnapshot {
    pub active: bool,
    pub dragon_phase: DragonPhase,
    pub tyrant_alive: bool,
    pub tyrant_respawn_sec: u32,
    pub overlord_alive: bool,
    pub overlord_respawn_sec: u32,
    pub storm_active: bool,
    pub tower_shield_active: bool,
    pub buff_visuals: Vec<BuffVisual>,
    pub heal_packs_ready: [bool; 6], // 0..3 blue, 3..6 red
    pub portal: PortalVisual,
    pub vision_spirits: [VisionVisual; 4],
    pub blue_buff_respawn: [u32; 2], // [blue_side, red_side] sec until respawn (0 = alive/unknown)
    pub red_buff_respawn: [u32; 2],
}

impl Default for RenderSnapshot {
    fn default() -> Self {
        Self {
            active: false,
            dragon_phase: DragonPhase::Early,
            tyrant_alive: false,
            tyrant_respawn_sec: 240,
            overlord_alive: false,
            overlord_respawn_sec: 240,
            storm_active: false,
            tower_shield_active: true,
            buff_visuals: Vec::new(),
            heal_packs_ready: [false; 6],
            portal: PortalVisual {
                unlocked: false,
                closed: false,
                x: crate::map_data::PRIMAL_PORTAL_POS.0,
                y: crate::map_data::PRIMAL_PORTAL_POS.1,
                channel_progress: 0.0,
            },
            vision_spirits: [VisionVisual { active: false, team: 0, x: 0, y: 0 }; 4],
            blue_buff_respawn: [30, 30],
            red_buff_respawn: [30, 30],
        }
    }
}

/// Compact snapshot of one alive champion captured ONCE every 12 ticks in `mechanics.rs`
/// and shared across all 10 `KingsGorgePlayerAi` instances with ZERO redundant FFI calls!
#[derive(Clone, Copy, Debug, Default)]
pub struct ChampSnap {
    pub player_id: u16,
    pub entity_id: usize,
    pub team: u8,
    pub lane_code: u8,
    pub level: u8,
    pub x: u64,
    pub y: u64,
    pub hp: usize,
    pub mhp: usize,
    pub cc: u16,
}

/// Live targets exposed in O(1) to `StablePlayerAi` so heroes actively fight & contest every custom unit!
#[derive(Clone, Copy, Debug)]
pub struct AiObjectives {
    pub match_tick: usize,
    pub champs: [ChampSnap; 10],
    pub champ_count: u8,
    pub mid_hg_id: [usize; 2],       // [blue_mid_hg, red_mid_hg], usize::MAX if dead/native
    pub mid_hg_alive: [bool; 2],
    pub wolf_id: [usize; 2],         // [blue_wolf, red_wolf]
    pub boar_id: [usize; 2],         // [blue_boar, red_boar]
    pub space_spirit_id: usize,
    pub red_falcon_id: usize,
    /// Pre-cached live monster entity IDs (Jungle / Serpen / Epic / custom monsters) so Smite is O(1)
    /// and NEVER scans `0..sim.entity_count()`!
    pub smite_targets: [usize; 12],
    pub smite_target_count: u8,
    pub portal_unlocked: bool,
    pub portal_closed: bool,
    pub portal_cd_until: usize,
    pub heal_packs_ready: [bool; 6],
    /// Assigned summoner spell per player slot (0..10) & next ready tick
    pub player_spell: [u8; 10],
    pub player_spell_ready_tick: [usize; 10],
    /// When true, jungler should yield low-HP allied buff to Mid (Blue) / Bot (Red)
    pub share_buff_active: bool,
}

impl Default for AiObjectives {
    fn default() -> Self {
        Self {
            match_tick: 0,
            champs: [ChampSnap::default(); 10],
            champ_count: 0,
            mid_hg_id: [usize::MAX; 2],
            mid_hg_alive: [false; 2],
            wolf_id: [usize::MAX; 2],
            boar_id: [usize::MAX; 2],
            space_spirit_id: usize::MAX,
            red_falcon_id: usize::MAX,
            smite_targets: [usize::MAX; 12],
            smite_target_count: 0,
            portal_unlocked: false,
            portal_closed: false,
            portal_cd_until: 0,
            heal_packs_ready: [false; 6],
            player_spell: [0; 10],
            player_spell_ready_tick: [0; 10],
            share_buff_active: false,
        }
    }
}

#[derive(Clone, Copy, Debug)]
pub struct SpellCastRequest {
    pub player_id: usize,
    pub caster_entity: usize,
    pub spell: SummonerSpell,
    pub target_entity: Option<usize>,
    pub target_pos: (u64, u64),
}

// ==================== PER-SIMULATION ISOLATED BRIDGE (ZERO CROSS-MATCH CONTENTION) ====================

/// Unique deterministic identity of a running `StableSim` instance.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub struct SimKey {
    pub origin_kind: u32,
    pub match_id: u64,
    pub replay_id: u64,
    pub set_index: u64,
    pub seed: u64,
}

#[inline]
pub fn sim_key(sim: &StableSim<'_>) -> SimKey {
    let origin = sim.sim_origin().unwrap_or_default();
    let has_explicit_id =
        origin.match_id != SimOriginV1::NONE || origin.replay_id != SimOriginV1::NONE;
    SimKey {
        origin_kind: origin.kind,
        match_id: origin.match_id,
        replay_id: origin.replay_id,
        set_index: origin.set_index,
        // Use explicit fixture/replay IDs when present; fall back to match seed for anonymous sims.
        seed: if has_explicit_id { 0 } else { sim.seed() },
    }
}

/// Per-simulation bridge shared ONLY between this match's `MatchHook` and its own `PlayerAi` instances.
/// On a given simulation thread, access is 100% uncontended!
pub struct SimBridge {
    pub seq: u64,
    pub ai_obj: AiObjectives,
    pub pending_spells: Vec<SpellCastRequest>,
}

/// Lock-free atomic fast-flag wrapper around `SimBridge` so `on_match_tick` skips locking on
/// non-cadence ticks when no Summoner Spell was queued (99.9% of ticks!).
pub struct SimSlot {
    pub has_pending_spells: AtomicBool,
    pub inner: Mutex<SimBridge>,
}

impl SimSlot {
    fn new(seq: u64) -> Self {
        Self {
            has_pending_spells: AtomicBool::new(false),
            inner: Mutex::new(SimBridge {
                seq,
                ai_obj: AiObjectives::default(),
                pending_spells: Vec::with_capacity(10),
            }),
        }
    }
}

static NEXT_SIM_SEQ: AtomicU64 = AtomicU64::new(1);
static SIM_BRIDGES: OnceLock<RwLock<HashMap<SimKey, Arc<SimSlot>>>> = OnceLock::new();

fn bridge_map() -> &'static RwLock<HashMap<SimKey, Arc<SimSlot>>> {
    SIM_BRIDGES.get_or_init(|| RwLock::new(HashMap::with_capacity(32)))
}

thread_local! {
    static TL_BRIDGE: RefCell<Option<(SimKey, Arc<SimSlot>)>> = const { RefCell::new(None) };
}

/// Create/reset an isolated `SimSlot` for a freshly started match and pin it in the thread-local cache.
pub fn register_sim_bridge(key: SimKey) -> Arc<SimSlot> {
    let seq = NEXT_SIM_SEQ.fetch_add(1, Ordering::Relaxed);
    let slot = Arc::new(SimSlot::new(seq));
    if let Ok(mut map) = bridge_map().write() {
        // Bound memory across thousands of career matches
        if map.len() >= 64 {
            let cutoff = seq.saturating_sub(48);
            map.retain(|_, v| v.inner.try_lock().map_or(true, |g| g.seq >= cutoff));
        }
        map.insert(key, slot.clone());
    }
    TL_BRIDGE.with(|cell| {
        *cell.borrow_mut() = Some((key, slot.clone()));
    });
    slot
}

/// Fast-path lookup for a running match's isolated `SimSlot` (99.99% thread-local cache hit, 0 global locks!).
#[inline]
pub fn get_sim_bridge(key: SimKey) -> Option<Arc<SimSlot>> {
    let cached = TL_BRIDGE.with(|cell| {
        let borrow = cell.borrow();
        if let Some((k, arc)) = borrow.as_ref() {
            if *k == key {
                return Some(arc.clone());
            }
        }
        None
    });
    if cached.is_some() {
        return cached;
    }
    let found = bridge_map().read().ok()?.get(&key).cloned();
    if let Some(ref arc) = found {
        TL_BRIDGE.with(|cell| {
            *cell.borrow_mut() = Some((key, arc.clone()));
        });
    }
    found
}

/// Remove a completed match's `SimSlot` when `sim.is_end()` is reached.
pub fn remove_sim_bridge(key: SimKey) {
    TL_BRIDGE.with(|cell| {
        let mut b = cell.borrow_mut();
        if b.as_ref().is_some_and(|(k, _)| *k == key) {
            *b = None;
        }
    });
    if let Ok(mut map) = bridge_map().write() {
        map.remove(&key);
    }
}

/// Queue a Summoner Spell cast strictly onto THIS simulation's isolated `SimSlot` (zero global lock!).
#[inline]
pub fn queue_spell_cast_in(slot: &SimSlot, req: SpellCastRequest) {
    if let Ok(mut b) = slot.inner.lock() {
        if !b.pending_spells.iter().any(|r| r.player_id == req.player_id) {
            b.pending_spells.push(req);
            slot.has_pending_spells.store(true, Ordering::Release);
        }
    }
}

// ==================== ULTRA-LIGHTWEIGHT NANOSECOND SELF-PROFILER ====================

pub struct PerfCounters {
    pub customize_ns: AtomicU64,
    pub customize_calls: AtomicU64,
    pub start_ns: AtomicU64,
    pub start_calls: AtomicU64,
    pub tick_ns: AtomicU64,
    pub tick_active_calls: AtomicU64,
    pub tick_total_calls: AtomicU64,
    pub ai_ns: AtomicU64,
    pub ai_active_calls: AtomicU64,
    pub ai_total_calls: AtomicU64,
    pub matches_done: AtomicU64,
    pub sum_end_ticks: AtomicU64,
    pub min_end_tick: AtomicU64,
    pub max_end_tick: AtomicU64,
    pub sum_wall_ms: AtomicU64,
    pub max_entity_slots: AtomicU64,
    pub max_alive_entities: AtomicU64,
    pub last_flush_ms: AtomicU64,
}

static PERF: OnceLock<PerfCounters> = OnceLock::new();
static PERF_EPOCH: OnceLock<std::time::Instant> = OnceLock::new();

#[inline]
pub fn perf() -> &'static PerfCounters {
    PERF.get_or_init(|| PerfCounters {
        customize_ns: AtomicU64::new(0),
        customize_calls: AtomicU64::new(0),
        start_ns: AtomicU64::new(0),
        start_calls: AtomicU64::new(0),
        tick_ns: AtomicU64::new(0),
        tick_active_calls: AtomicU64::new(0),
        tick_total_calls: AtomicU64::new(0),
        ai_ns: AtomicU64::new(0),
        ai_active_calls: AtomicU64::new(0),
        ai_total_calls: AtomicU64::new(0),
        matches_done: AtomicU64::new(0),
        sum_end_ticks: AtomicU64::new(0),
        min_end_tick: AtomicU64::new(u64::MAX),
        max_end_tick: AtomicU64::new(0),
        sum_wall_ms: AtomicU64::new(0),
        max_entity_slots: AtomicU64::new(0),
        max_alive_entities: AtomicU64::new(0),
        last_flush_ms: AtomicU64::new(0),
    })
}

pub fn record_completed_match(
    end_tick: usize,
    wall_ms: u64,
    max_slots: usize,
    max_alive: usize,
    peak_concurrent: usize,
) {
    if end_tick < 600 {
        return;
    }
    let p = perf();
    let n = p.matches_done.fetch_add(1, Ordering::Relaxed) + 1;
    p.sum_end_ticks.fetch_add(end_tick as u64, Ordering::Relaxed);
    p.min_end_tick.fetch_min(end_tick as u64, Ordering::Relaxed);
    p.max_end_tick.fetch_max(end_tick as u64, Ordering::Relaxed);
    p.sum_wall_ms.fetch_add(wall_ms, Ordering::Relaxed);
    p.max_entity_slots.fetch_max(max_slots as u64, Ordering::Relaxed);
    p.max_alive_entities.fetch_max(max_alive as u64, Ordering::Relaxed);

    // Flush summary at most once every 1500ms (or on very first completed match)
    let now_ms = PERF_EPOCH.get_or_init(std::time::Instant::now).elapsed().as_millis() as u64;
    let prev = p.last_flush_ms.load(Ordering::Relaxed);
    if n > 1 && now_ms.saturating_sub(prev) < 1500 {
        return;
    }
    if p.last_flush_ms.compare_exchange(prev, now_ms, Ordering::Relaxed, Ordering::Relaxed).is_err() {
        return;
    }

    let avg_tick = p.sum_end_ticks.load(Ordering::Relaxed) / n;
    let avg_wall = p.sum_wall_ms.load(Ordering::Relaxed) / n;
    let c_ms = p.customize_ns.load(Ordering::Relaxed) as f64 / 1_000_000.0;
    let s_ms = p.start_ns.load(Ordering::Relaxed) as f64 / 1_000_000.0;
    let t_ms = p.tick_ns.load(Ordering::Relaxed) as f64 / 1_000_000.0;
    let a_ms = p.ai_ns.load(Ordering::Relaxed) as f64 / 1_000_000.0;
    let total_kg = c_ms + s_ms + t_ms + a_ms;

    let report = format!(
        "matches_done={} peak_concurrent={} max_entity_slots={} max_alive_entities={}\n\
         avg_end_tick={} ({:.1}s) min_end_tick={} max_end_tick={} avg_match_wall_ms={}\n\
         kings_gorge_self_cpu_ms (cumulative across all threads):\n\
           map_customize = {:.2} ms ({} calls)\n\
           match_start   = {:.2} ms ({} calls)\n\
           match_tick    = {:.2} ms ({} active / {} total)\n\
           player_ai     = {:.2} ms ({} active / {} total)\n\
           TOTAL_KG_CPU  = {:.2} ms (avg {:.2} ms/match)\n",
        n,
        peak_concurrent,
        p.max_entity_slots.load(Ordering::Relaxed),
        p.max_alive_entities.load(Ordering::Relaxed),
        avg_tick,
        avg_tick as f64 / 60.0,
        p.min_end_tick.load(Ordering::Relaxed),
        p.max_end_tick.load(Ordering::Relaxed),
        avg_wall,
        c_ms,
        p.customize_calls.load(Ordering::Relaxed),
        s_ms,
        p.start_calls.load(Ordering::Relaxed),
        t_ms,
        p.tick_active_calls.load(Ordering::Relaxed),
        p.tick_total_calls.load(Ordering::Relaxed),
        a_ms,
        p.ai_active_calls.load(Ordering::Relaxed),
        p.ai_total_calls.load(Ordering::Relaxed),
        total_kg,
        total_kg / n as f64,
    );
    let path = crate::config::config_path().with_file_name("perf_diag.txt");
    if let Some(dir) = path.parent() {
        let _ = std::fs::create_dir_all(dir);
    }
    let _ = std::fs::write(path, report);
}

// ==================== VISIBLE CLIENT HUD / AUDIO / VFX BUS (NEVER TOUCHED BY BACKGROUND SIMS!) ====================

pub struct SharedBus {
    pub render: RenderSnapshot,
    pub banners: VecDeque<BannerEvent>,
    pub pending_sfx: VecDeque<&'static str>,
    pub pending_vfx: VecDeque<VfxEvent>,
}

impl Default for SharedBus {
    fn default() -> Self {
        Self {
            render: RenderSnapshot::default(),
            banners: VecDeque::with_capacity(16),
            pending_sfx: VecDeque::with_capacity(8),
            pending_vfx: VecDeque::with_capacity(48),
        }
    }
}

static BUS: OnceLock<Mutex<SharedBus>> = OnceLock::new();
static HUD_HAS_DATA: AtomicBool = AtomicBool::new(false);

pub fn bus() -> &'static Mutex<SharedBus> {
    BUS.get_or_init(|| Mutex::new(SharedBus::default()))
}

#[inline]
pub fn hud_has_data() -> bool {
    HUD_HAS_DATA.load(Ordering::Relaxed)
}

#[inline]
pub fn mark_hud_data(active: bool) {
    HUD_HAS_DATA.store(active, Ordering::Relaxed);
}

pub fn push_banner(ev: BannerEvent) {
    if let Ok(mut b) = bus().lock() {
        if b.banners.len() >= 12 {
            b.banners.pop_front();
        }
        b.banners.push_back(ev);
        HUD_HAS_DATA.store(true, Ordering::Relaxed);
    }
}

pub fn push_sfx(key: &'static str) {
    if let Ok(mut b) = bus().lock() {
        if b.pending_sfx.len() >= 8 {
            b.pending_sfx.pop_front();
        }
        b.pending_sfx.push_back(key);
        HUD_HAS_DATA.store(true, Ordering::Relaxed);
    }
}

pub fn push_vfx(ev: VfxEvent) {
    if let Ok(mut b) = bus().lock() {
        if b.pending_vfx.len() >= 48 {
            b.pending_vfx.pop_front();
        }
        b.pending_vfx.push_back(ev);
        HUD_HAS_DATA.store(true, Ordering::Relaxed);
    }
}
