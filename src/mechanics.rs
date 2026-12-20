//! Core King's Gorge `StableMatchHook`: per-simulation isolated, vanilla-TFM2-paced, ultra-low-CPU
//! simulation of every Honor of Kings 5v5 system — Red & Blue Buffs (with kill transfer), 9 Towers
//! (incl. Mid Highground & light early shield / backdoor guard / T1 Heal Packs / Crystal regen),
//! 6 Jungle Camps (incl. Wolf & Boar), Space Spirit & Primal Portal, Farm Lane Red Falcon, T2 Vision
//! Spirits, Ballista/Cannon/Super Minions, Tyrant/Overlord -> Shadow Evolution -> Storm Dragon +
//! Primal Bond, and 10 Summoner Spells.
//!
//! Performance & concurrency guarantees:
//! - `on_match_tick` exits in 1 modulo on 11 out of 12 ticks (91.7% of all simulation ticks do
//!   ZERO locks, ZERO entity queries, ZERO allocations — 100% deterministic across presim & view!).
//! - Captures all 10 champions ONCE every 12 ticks into `SimSlot::ai_obj.champs`, eliminating 95%+
//!   of redundant FFI queries across all 10 `KingsGorgePlayerAi` instances.
//! - Every concurrent match gets its own isolated `MatchRuntime` + `SimSlot` via `SimKey` and
//!   `thread_local!` fast-path — zero cross-match contention or state pollution across worker threads.

use std::cell::RefCell;
use std::collections::HashMap;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Arc, Mutex, RwLock};

use mod_api_stable::{
    AttackTypeV1, DamageTypeV1, EntityKindV1, LaneV1, SimOriginKindV1, StableMatchHook, StableSim,
    StatV1, UnitAttackV1,
};

use crate::config::{
    load_global_config, BuffHandoff, DragonFocus, EarlyJungleStyle, KingsGorgeConfig,
    StormDragonStyle, SummonerSpell,
};
use crate::map_data;
use crate::map_def::{NEEDS_SDK_EXTRA_CAMPS, NEEDS_SDK_MID_HG};
use crate::state::{
    bus, is_active_visible_sim, push_banner, push_sfx, push_vfx, register_sim_bridge,
    remove_sim_bridge, reset_visible_bus, set_visible_record_tick, sim_key, BannerEvent,
    BuffVisual, ChampSnap, DragonPhase, PortalVisual, RenderSnapshot, SimKey, SimSlot, VfxEvent,
    VfxKind, VisionVisual,
};
use crate::summoner::{dist_sq_pos, execute_spell, make_timed_buff, resolve_lane_spell};

#[derive(Clone, Copy, Default)]
struct BuffTimer {
    entity_id: usize,
    until_tick: usize,
    last_proc_tick: usize,
    last_scan_tick: usize,
}

#[derive(Clone, Copy, Default)]
struct VisionSpirit {
    active: bool,
    team: usize,
    pos: (u64, u64),
    wp_idx: usize,
}

/// Reused single-pass entity snapshot buffers (zero heap allocations per tick!).
#[derive(Default)]
struct UnifiedScan {
    red_now: [bool; 2],
    blue_now: [bool; 2],
    tyrant_now: bool,
    overlord_now: bool,
    overlord_id: Option<usize>,
    overlord_hp: (usize, usize),
    smite_targets: [usize; 12],
    smite_target_count: u8,
    mid_hg_enemy_near: [bool; 2],
    minions: Vec<(u8, u64, u64)>,
    towers: Vec<(usize, u8, u64, u64)>,
    nexuses: Vec<(usize, u8, u64, u64, usize, usize)>,
}

impl UnifiedScan {
    fn reset(&mut self) {
        self.red_now = [false; 2];
        self.blue_now = [false; 2];
        self.tyrant_now = false;
        self.overlord_now = false;
        self.overlord_id = None;
        self.overlord_hp = (0, 0);
        self.smite_targets = [usize::MAX; 12];
        self.smite_target_count = 0;
        self.mid_hg_enemy_near = [false; 2];
        self.minions.clear();
        self.towers.clear();
        self.nexuses.clear();
    }

    #[inline]
    fn push_smite_target(&mut self, eid: usize) {
        let n = self.smite_target_count as usize;
        if n < self.smite_targets.len() && eid != usize::MAX {
            self.smite_targets[n] = eid;
            self.smite_target_count += 1;
        }
    }
}

struct MatchRuntime {
    seq: u64,
    match_active: bool,
    cfg: KingsGorgeConfig,
    bridge: Arc<SimSlot>,
    /// Cached champion snapshot captured ONCE every 12 ticks (5 Hz) & shared with all 10 AI players!
    champs: [ChampSnap; 10],
    champ_count: u8,

    /// Native buff camp tracking: [blue_side_red, red_side_red], [blue_side_blue, red_side_blue]
    red_camp_alive: [bool; 2],
    blue_camp_alive: [bool; 2],
    red_camp_respawn: [usize; 2],
    blue_camp_respawn: [usize; 2],
    /// Active Red & Blue Buff holders (up to 10 champions)
    red_buffs: [BuffTimer; 10],
    blue_buffs: [BuffTimer; 10],
    any_red_buff: bool,
    /// Track processed kill logs incrementally (O(new kills), never re-scans!)
    last_kill_log_idx: usize,

    /// Mid Highground 9th Towers (matched to vanilla TFM2 tower stats)
    mid_hg_id: [usize; 2],
    mid_hg_alive: [bool; 2],
    mid_hg_last_atk: [usize; 2],
    mid_hg_atk: usize,
    mid_hg_enemy_near: [bool; 2],

    /// Extra Jungle Camps (Wolf & Single Firebird/烈雉 — 3-unit Boars/三猪 use native `bee_monster`!)
    wolf_id: [usize; 2],
    wolf_respawn: [usize; 2],
    bird_id: [usize; 2],
    bird_respawn: [usize; 2],

    /// 6 T1 Heal Packs (0..3 Blue, 3..6 Red)
    heal_ready: [bool; 6],
    heal_respawn: [usize; 6],

    /// Space Spirit & Primal Portal
    space_spirit_id: usize,
    space_spirit_respawn: usize,
    space_spirit_spawns: usize,
    portal_unlocked: bool,
    portal_closed: bool,
    portal_cd_until: usize,
    portal_channeler: usize,
    portal_channel_start: usize,

    /// Farm Lane Red Falcon (respawns every 70s / 35s FastHalf until 4:00 / 2:00 FastHalf!)
    red_falcon_id: usize,
    red_falcon_respawn: usize,
    red_falcon_spawns: usize,
    red_falcon_last_kb: usize,

    /// 4 Vision Spirits (Blue Top, Blue Bot, Red Top, Red Bot)
    vision: [VisionSpirit; 4],
    any_vision_active: bool,

    /// Crystal out-of-combat regen tracking
    nexus_last_hp: [usize; 2],
    nexus_last_dmg_tick: [usize; 2],

    /// Epic Dragons (Tyrant = Serpen, Overlord / Storm = Morgard)
    tyrant_alive: bool,
    tyrant_respawn: usize,
    overlord_alive: bool,
    overlord_respawn: usize,
    announced_shadow: bool,
    announced_storm: bool,
    tyrant_buff_until: [usize; 2],
    tyrant_buff_shadow: [bool; 2],
    storm_buff_until: [usize; 2],
    storm_last_strike: [usize; 2],
    storm_last_shield: [usize; 2],
    primal_bond_until: [usize; 2],
    overlord_pending_waves: [u8; 2],
    overlord_next_wave_tick: [usize; 2],
    overlord_is_storm_vg: [bool; 2],

    /// Capped custom lane Siege/Super & Vanguard tracking (max 1 active per lane/team)
    last_siege_tick: usize,
    lane_siege_id: [[usize; 3]; 2],
    lane_vanguard_id: [[usize; 3]; 2],

    /// Summoner Spell state (10 players)
    player_spells: [SummonerSpell; 10],
    player_spell_ready: [usize; 10],

    /// Highground tower alive bitmask per team (bit0=Top, bit1=Mid, bit2=Bot)
    hg_alive_mask: [u8; 2],
    last_turret_warn: usize,
    last_crystal_warn: usize,

    last_seen_entity_count: usize,

    /// Pre-allocated unified entity scan buffers
    scan: UnifiedScan,
}

impl MatchRuntime {
    fn new(seq: u64, cfg: KingsGorgeConfig, bridge: Arc<SimSlot>) -> Self {
        Self {
            seq,
            match_active: true,
            cfg,
            bridge,
            champs: [ChampSnap::default(); 10],
            champ_count: 0,
            red_camp_alive: [false; 2],
            blue_camp_alive: [false; 2],
            red_camp_respawn: [600; 2],
            blue_camp_respawn: [600; 2],
            red_buffs: [BuffTimer::default(); 10],
            blue_buffs: [BuffTimer::default(); 10],
            any_red_buff: false,
            last_kill_log_idx: 0,
            mid_hg_id: [usize::MAX; 2],
            mid_hg_alive: [false; 2],
            mid_hg_last_atk: [0; 2],
            mid_hg_atk: 600,
            mid_hg_enemy_near: [false; 2],
            wolf_id: [usize::MAX; 2],
            wolf_respawn: [600; 2],
            bird_id: [usize::MAX; 2],
            bird_respawn: [600; 2],
            heal_ready: [false; 6],
            heal_respawn: [1800; 6],
            space_spirit_id: usize::MAX,
            space_spirit_respawn: 1800,
            space_spirit_spawns: 0,
            portal_unlocked: false,
            portal_closed: false,
            portal_cd_until: 0,
            portal_channeler: usize::MAX,
            portal_channel_start: 0,
            red_falcon_id: usize::MAX,
            red_falcon_respawn: 600,
            red_falcon_spawns: 0,
            red_falcon_last_kb: 0,
            vision: [VisionSpirit::default(); 4],
            any_vision_active: false,
            nexus_last_hp: [0; 2],
            nexus_last_dmg_tick: [0; 2],
            tyrant_alive: false,
            tyrant_respawn: 7_200,
            overlord_alive: false,
            overlord_respawn: 12_000,
            announced_shadow: false,
            announced_storm: false,
            tyrant_buff_until: [0; 2],
            tyrant_buff_shadow: [false; 2],
            storm_buff_until: [0; 2],
            storm_last_strike: [0; 2],
            storm_last_shield: [0; 2],
            primal_bond_until: [0; 2],
            overlord_pending_waves: [0; 2],
            overlord_next_wave_tick: [0; 2],
            overlord_is_storm_vg: [false; 2],
            last_siege_tick: 0,
            lane_siege_id: [[usize::MAX; 3]; 2],
            lane_vanguard_id: [[usize::MAX; 3]; 2],
            player_spells: [SummonerSpell::Flash; 10],
            player_spell_ready: [0; 10],
            hg_alive_mask: [0b111, 0b111],
            last_turret_warn: 0,
            last_crystal_warn: 0,
            last_seen_entity_count: 0,
            scan: UnifiedScan {
                minions: Vec::with_capacity(48),
                towers: Vec::with_capacity(18),
                nexuses: Vec::with_capacity(2),
                ..Default::default()
            },
        }
    }
}

static NEXT_RT_SEQ: AtomicU64 = AtomicU64::new(1);

type RtHandle = (Arc<SimSlot>, Arc<Mutex<MatchRuntime>>);

thread_local! {
    static TL_RT: RefCell<Option<(SimKey, RtHandle)>> = const { RefCell::new(None) };
}

pub struct KingsGorgeMatchHook {
    sims: RwLock<HashMap<SimKey, RtHandle>>,
}

impl Default for KingsGorgeMatchHook {
    fn default() -> Self {
        Self { sims: RwLock::new(HashMap::with_capacity(32)) }
    }
}

impl KingsGorgeMatchHook {
    #[inline]
    fn lookup_rt(&self, key: SimKey) -> Option<RtHandle> {
        let cached = TL_RT.with(|cell| {
            let b = cell.borrow();
            if let Some((k, h)) = b.as_ref() {
                if *k == key {
                    return Some((h.0.clone(), h.1.clone()));
                }
            }
            None
        });
        if cached.is_some() {
            return cached;
        }
        let found = self
            .sims
            .read()
            .ok()?
            .get(&key)
            .map(|h| (h.0.clone(), h.1.clone()));
        if let Some(ref h) = found {
            TL_RT.with(|cell| {
                *cell.borrow_mut() = Some((key, (h.0.clone(), h.1.clone())));
            });
        }
        found
    }

    fn remove_rt(&self, key: SimKey) {
        TL_RT.with(|cell| {
            let mut b = cell.borrow_mut();
            if b.as_ref().is_some_and(|(k, _)| *k == key) {
                *b = None;
            }
        });
        if let Ok(mut map) = self.sims.write() {
            map.remove(&key);
        }
        remove_sim_bridge(key);
    }
}

#[inline]
fn is_visible_sim(sim: &StableSim<'_>) -> bool {
    matches!(
        sim.sim_origin().and_then(|o| SimOriginKindV1::from_code(o.kind)),
        Some(
            SimOriginKindV1::ClientMatchView
                | SimOriginKindV1::ClientSpectate
                | SimOriginKindV1::ClientReplay
        )
    )
}

impl StableMatchHook for KingsGorgeMatchHook {
    fn on_match_start(&self, sim: &mut StableSim<'_>) {
        // Strictly 5v5 only!
        if sim.player_count() != 10 {
            return;
        }

        // Clean up any previous match left on this worker thread whose final tick wasn't a multiple of 12.
        let prev_key = TL_RT.with(|cell| cell.borrow().as_ref().map(|(pk, _)| *pk));
        if let Some(pk) = prev_key {
            self.remove_rt(pk);
        }

        let key = sim_key(sim);
        let cfg = load_global_config();
        let seq = NEXT_RT_SEQ.fetch_add(1, Ordering::Relaxed);
        let bridge = register_sim_bridge(key);
        let mut rt = MatchRuntime::new(seq, cfg.clone(), bridge.clone());

        // Scale initial spawn clocks cleanly to match vanilla TFM2's fast 4–7 min pace!
        let camp_first = 600; // 10s (aligned with vanilla-paced game_setting.game_setting)
        rt.red_camp_respawn = [camp_first; 2];
        rt.blue_camp_respawn = [camp_first; 2];
        rt.wolf_respawn = [camp_first; 2];
        rt.bird_respawn = [camp_first; 2];
        rt.red_falcon_respawn = camp_first;
        rt.heal_respawn = [cfg.sec_to_ticks(60); 6];
        rt.space_spirit_respawn = cfg.sec_to_ticks(60);
        rt.tyrant_respawn = 7_200; // 2:00 (matches vanilla serpen first_spawn_tick)
        rt.overlord_respawn = 12_000; // 3:20 (matches epic_jungle first_spawn_tick)

        // Configure Vision Spirit patrol definitions
        for i in 0..4 {
            rt.vision[i] = VisionSpirit {
                active: false,
                team: i / 2,
                pos: match i {
                    0 => map_data::VISION_PATH_BLUE_TOP[0],
                    1 => map_data::VISION_PATH_BLUE_BOT[0],
                    2 => map_data::VISION_PATH_RED_TOP[0],
                    _ => map_data::VISION_PATH_RED_BOT[0],
                },
                wp_idx: 0,
            };
        }

        // Sample vanilla tower stats (and apply custom Stat Tuning only when != 100%)
        let native_tower_stat = apply_initial_structure_tuning(sim, &cfg, &mut rt);

        // Apply Strategy Panel Macro Tactics onto Team 0's live macro weights
        apply_macro_tactics(sim, &cfg);

        // Assign Summoner Spells to all 10 players
        for i in 0..10 {
            if let Some(pl) = sim.player_at(i) {
                let lane = pl.lane();
                let stat = pl.champion().map(|c| c.stat()).unwrap_or_default();
                let sp = resolve_lane_spell(&cfg, lane, &stat, i);
                rt.player_spells[i] = sp;
                rt.player_spell_ready[i] = 0;
            }
        }

        // Spawn 9th Tower (Mid Highground Tower) with brisk vanilla-aligned HP so mid pushes stay lively!
        if NEEDS_SDK_MID_HG.load(Ordering::Relaxed) {
            let mut tower_stat = native_tower_stat;
            tower_stat.hp = ((tower_stat.hp * 80) / 100).max(1400);
            tower_stat.defence = tower_stat.defence.min(45);
            tower_stat.move_speed = 0;
            tower_stat.hp_regen = 0;
            rt.mid_hg_atk = tower_stat.attack.max(120);
            let attack = UnitAttackV1 {
                attack_ratio: 100,
                attack: 0,
                range: 75_000,
                cooltime: 40,
                duration: 24,
                start_timing: 14,
                cancelable: false,
                attack_type: AttackTypeV1::BaseAttack.code(),
            };
            for team in 0..2 {
                let pos = if team == 0 { map_data::MID_HG_BLUE } else { map_data::MID_HG_RED };
                let name = if team == 0 { "kg_mid_tower_blue" } else { "kg_mid_tower_red" };
                let anchor = find_team_anchor_entity(sim, team);
                if let Some(eid) =
                    sim.spawn_unit(name, anchor, team, pos.0, pos.1, 60 * 60 * 60, &tower_stat, &attack)
                {
                    rt.mid_hg_id[team] = eid;
                    rt.mid_hg_alive[team] = true;
                }
            }
        }

        snapshot_alive_champions(sim, &mut rt);
        let visible = is_visible_sim(sim);
        if visible {
            reset_visible_bus(key);
        }
        sync_bus_state(&rt, 0, visible);
        if visible && cfg.rules.banners {
            push_banner(BannerEvent {
                title: "欢迎来到王者峡谷".to_string(),
                subtitle: "敌军还有 5 秒到达战场，请做好准备！".to_string(),
                accent_rgba: 0xD8B868FF,
                sfx_key: "kg_game_start",
                voice_key: "game_start",
            });
        }

        let rt_arc = Arc::new(Mutex::new(rt));
        if let Ok(mut map) = self.sims.write() {
            if map.len() >= 64 {
                let cutoff = seq.saturating_sub(48);
                map.retain(|_, (_, v)| v.try_lock().map_or(true, |g| g.seq >= cutoff));
            }
            map.insert(key, (bridge.clone(), rt_arc.clone()));
        }
        TL_RT.with(|cell| {
            *cell.borrow_mut() = Some((key, (bridge, rt_arc)));
        });
    }

    fn on_match_tick(&self, sim: &mut StableSim<'_>, rng_seed: u64) {
        let tick = sim.tick();
        let ended = sim.is_end();
        // ULTRA-FAST DETERMINISTIC GATE:
        // 11 out of 12 ticks exit after ONE integer check + ONE bool check!
        if !ended && tick % 12 != 0 {
            return;
        }

        let key = sim_key(sim);
        let Some((bridge, rt_arc)) = self.lookup_rt(key) else {
            return;
        };

        let Ok(mut rt) = rt_arc.lock() else { return };
        if !rt.match_active {
            return;
        }
        if ended {
            drop(rt);
            self.remove_rt(key);
            return;
        }
        let visible = is_visible_sim(sim) && is_active_visible_sim(key);
        if visible {
            set_visible_record_tick(tick);
        }

        // 1. Execute queued Summoner Spells (isolated per-sim, 5 Hz = <=0.2s deterministic response!)
        if bridge.has_pending_spells.load(Ordering::Acquire) {
            let pending = if let Ok(mut b) = bridge.inner.lock() {
                bridge.has_pending_spells.store(false, Ordering::Release);
                std::mem::take(&mut b.pending_spells)
            } else {
                Vec::new()
            };
            if !pending.is_empty() {
                let cfg_copy = rt.cfg.clone();
                for req in pending {
                    if req.player_id < 10 && tick >= rt.player_spell_ready[req.player_id] {
                        if execute_spell(sim, &req, &cfg_copy, visible) {
                            let cd_ticks = cfg_copy.sec_to_ticks(req.spell.cooldown_sec());
                            rt.player_spell_ready[req.player_id] = tick + cd_ticks;
                        }
                    }
                }
            }
        }

        // 2. Relocate any freshly spawned/respawned native Jungle / Serpen / Epic monsters from TFM2 0.8.0's
        //    hardcoded vanilla spawn coordinates onto our exact King's Gorge runes & dragon medallions!
        let cur_ecnt = sim.entity_count();
        if cur_ecnt != rt.last_seen_entity_count || tick % 48 == 0 || tick == 600 || tick == 7200 || tick == 12000 {
            rt.last_seen_entity_count = cur_ecnt;
            relocate_native_neutrals_to_kings_gorge(sim);
        }

        // 3. Capture ALL 10 alive champions ONCE every 12 ticks (shared with ALL 10 AI players -> 0 AI FFI loops!)
        snapshot_alive_champions(sim, &mut rt);

        // 3. Fast-cadence systems (5 Hz / 2.5 Hz using the cached champion snapshot!)
        if tick % 24 == 0 && rt.cfg.rules.tower_rules_and_heal {
            tick_heal_packs(sim, &mut rt, tick, visible);
        }
        if rt.cfg.rules.portal_and_spirit
            && rt.portal_unlocked
            && !rt.portal_closed
            && tick >= rt.portal_cd_until
        {
            tick_primal_portal(sim, &mut rt, tick, visible);
        }
        if rt.any_red_buff
            || rt.tyrant_buff_until[0] > tick
            || rt.tyrant_buff_until[1] > tick
            || rt.storm_buff_until[0] > tick
            || rt.storm_buff_until[1] > tick
        {
            tick_red_buff_burn_and_storm_aura(sim, &mut rt, tick, rng_seed, visible);
        }
        tick_mid_hg_towers(sim, &mut rt, tick, visible);

        // 4. Medium-cadence systems (every 24 ticks = 2.5 Hz): Extra Camps, Space Spirit, Red Falcon, Vision
        if tick % 24 == 0 {
            if NEEDS_SDK_EXTRA_CAMPS.load(Ordering::Relaxed) {
                tick_extra_jungle_camps(sim, &mut rt, tick);
            }
            if rt.cfg.rules.portal_and_spirit {
                tick_space_spirit(sim, &mut rt, tick, visible);
            }
            if rt.cfg.rules.red_falcon {
                tick_red_falcon(sim, &mut rt, tick);
            }
            if rt.cfg.rules.vision_spirit && rt.any_vision_active {
                tick_vision_spirits(sim, &mut rt, tick);
            }
        }

        // 5. Macro-cadence systems (every 48 ticks = 0.8s): ONE unified O(E) scan for Buffs, Towers, Dragons & Smite!
        if tick % 48 == 0 {
            run_unified_entity_scan(sim, &mut rt);
            if rt.cfg.rules.red_blue_buff {
                tick_red_blue_buffs(sim, &mut rt, tick, visible);
            }
            if rt.cfg.rules.tower_rules_and_heal && tick % 96 == 0 {
                tick_tower_protection_and_crystal(sim, &mut rt, tick, visible);
            }
            if rt.cfg.rules.epic_dragons {
                tick_epic_dragons(sim, &mut rt, tick, visible);
            }
            if rt.cfg.rules.siege_and_super {
                tick_siege_and_super_waves(sim, &mut rt, tick);
            }
        }

        // 6. Publish cached champion snapshot + AI objectives to THIS sim's isolated bridge (and HUD ONLY if visible!)
        sync_bus_state(&rt, tick, visible);
    }
}

/// TFM2 0.8.0 spawns native `Jungle` / `Serpen` / `Epic` entities at hardcoded vanilla coordinates
/// even when `MapDef.camps` is customized (while `MapDef.camps` steers AI macro).
/// Immediately relocate each freshly spawned/respawned (full-HP) neutral monster onto its exact
/// King's Gorge rune or dragon medallion; `move_speed = 0` keeps them anchored there permanently!
fn relocate_native_neutrals_to_kings_gorge(sim: &mut StableSim<'_>) {
    let e_cnt = sim.entity_count();
    let mut moves: Vec<(usize, u64, u64)> = Vec::new();
    let mut blue_bee_idx = 0usize;
    let mut red_bee_idx = 0usize;
    const BEE_OFFSETS: [(i64, i64); 3] = [(-11_000, -7_000), (11_000, -7_000), (0, 9_000)];
    let r2_placed = 6_000u64 * 6_000u64;
    let r2_bee_placed = 24_000u64 * 24_000u64;

    for i in 0..e_cnt {
        let Some(e) = sim.entity_at(i) else { continue };
        if !e.is_alive() {
            continue;
        }
        let kind = e.kind();
        if !matches!(kind, Some(EntityKindV1::Jungle | EntityKindV1::Serpen | EntityKindV1::Epic)) {
            continue;
        }
        // Only relocate freshly spawned/respawned full-HP monsters (never interfere with mid-fight knockback!)
        let (hp, mhp) = e.hp();
        if hp < mhp {
            continue;
        }
        let (ex, ey) = e.pos();
        let target: Option<(u64, u64)> = match kind {
            Some(EntityKindV1::Serpen) => {
                if dist_sq_pos(ex, ey, map_data::TYRANT_POS.0, map_data::TYRANT_POS.1) <= r2_placed {
                    None
                } else {
                    Some(map_data::TYRANT_POS)
                }
            }
            Some(EntityKindV1::Epic) => {
                if dist_sq_pos(ex, ey, map_data::OVERLORD_POS.0, map_data::OVERLORD_POS.1) <= r2_placed {
                    None
                } else {
                    Some(map_data::OVERLORD_POS)
                }
            }
            Some(EntityKindV1::Jungle) => {
                let nm = e.name().unwrap_or_default();
                if nm.contains("rhino") {
                    if dist_sq_pos(ex, ey, map_data::RED_BUFF_BLUE.0, map_data::RED_BUFF_BLUE.1) <= r2_placed
                        || dist_sq_pos(ex, ey, map_data::RED_BUFF_RED.0, map_data::RED_BUFF_RED.1) <= r2_placed
                    {
                        None
                    } else {
                        // Vanilla Blue=(496k,752k) y>600k vs Red=(752k,496k) y<600k
                        Some(if ey > 600_000 { map_data::RED_BUFF_BLUE } else { map_data::RED_BUFF_RED })
                    }
                } else if nm.contains("mushroom") {
                    if dist_sq_pos(ex, ey, map_data::BLUE_BUFF_BLUE.0, map_data::BLUE_BUFF_BLUE.1) <= r2_placed
                        || dist_sq_pos(ex, ey, map_data::BLUE_BUFF_RED.0, map_data::BLUE_BUFF_RED.1) <= r2_placed
                    {
                        None
                    } else {
                        // Vanilla Blue=(176k,592k) x<380k vs Red=(592k,176k) x>=380k
                        Some(if ex < 380_000 { map_data::BLUE_BUFF_BLUE } else { map_data::BLUE_BUFF_RED })
                    }
                } else if nm.contains("stump") {
                    if dist_sq_pos(ex, ey, map_data::LIZARD_BLUE.0, map_data::LIZARD_BLUE.1) <= r2_placed
                        || dist_sq_pos(ex, ey, map_data::LIZARD_RED.0, map_data::LIZARD_RED.1) <= r2_placed
                    {
                        None
                    } else {
                        // Vanilla Blue=(256k,448k) x<350k vs Red=(448k,256k) x>=350k
                        Some(if ex < 350_000 { map_data::LIZARD_BLUE } else { map_data::LIZARD_RED })
                    }
                } else if nm.contains("bee") {
                    // TFM2's native 3-monster `bee_monster` camp maps 1:1 to Honor of Kings' 3-Boar (三猪) camp!
                    if dist_sq_pos(ex, ey, map_data::BOAR_BLUE.0, map_data::BOAR_BLUE.1) <= r2_bee_placed
                        || dist_sq_pos(ex, ey, map_data::BOAR_RED.0, map_data::BOAR_RED.1) <= r2_bee_placed
                    {
                        None
                    } else if ey > 480_000 {
                        let (ox, oy) = BEE_OFFSETS[blue_bee_idx % 3];
                        blue_bee_idx += 1;
                        Some(((map_data::BOAR_BLUE.0 as i64 + ox) as u64, (map_data::BOAR_BLUE.1 as i64 + oy) as u64))
                    } else {
                        let (ox, oy) = BEE_OFFSETS[red_bee_idx % 3];
                        red_bee_idx += 1;
                        Some(((map_data::BOAR_RED.0 as i64 + ox) as u64, (map_data::BOAR_RED.1 as i64 + oy) as u64))
                    }
                } else {
                    None
                }
            }
            _ => None,
        };
        if let Some((tx, ty)) = target {
            moves.push((e.id(), tx, ty));
        }
    }
    for (eid, tx, ty) in moves {
        sim.entity_set_pos(eid, tx, ty);
    }
}

#[inline]
fn snapshot_alive_champions(sim: &StableSim<'_>, rt: &mut MatchRuntime) {
    let mut len = 0usize;
    let p_cnt = sim.player_count().min(10);
    for i in 0..p_cnt {
        if let Some(p) = sim.player_at(i) {
            if let Some(e) = p.champion() {
                if !e.is_alive() {
                    continue;
                }
                let (x, y) = e.pos();
                let (hp, mhp) = e.hp();
                rt.champs[len] = ChampSnap {
                    player_id: p.id() as u16,
                    entity_id: e.id(),
                    team: p.team() as u8,
                    lane_code: p.lane().map_or(255, |l| l.code() as u8),
                    level: e.level().min(255) as u8,
                    x,
                    y,
                    hp,
                    mhp,
                    cc: e.cc_count().min(u16::MAX as usize) as u16,
                };
                len += 1;
            }
        }
    }
    rt.champ_count = len as u8;
}

/// Perform ONE O(E) scan every 48 ticks (0.8s) for ALL macro subsystems + O(1) Smite targets.
fn run_unified_entity_scan(sim: &StableSim<'_>, rt: &mut MatchRuntime) {
    let r2_buff = 65_000u64 * 65_000u64;
    let r2_hg_alert = 145_000u64 * 145_000u64;
    let red_spots = [map_data::RED_BUFF_BLUE, map_data::RED_BUFF_RED];
    let blue_spots = [map_data::BLUE_BUFF_BLUE, map_data::BLUE_BUFF_RED];

    let wolf_ids = rt.wolf_id;
    let bird_ids = rt.bird_id;
    let space_id = rt.space_spirit_id;
    let falcon_id = rt.red_falcon_id;

    let e_cnt = sim.entity_count();
    rt.scan.reset();

    for i in 0..e_cnt {
        let Some(e) = sim.entity_at(i) else { continue };
        if !e.is_alive() {
            continue;
        }
        let kind = e.kind();
        let team = e.team();
        let (ex, ey) = e.pos();

        if team < 2 && matches!(kind, Some(EntityKindV1::Champion | EntityKindV1::Minion | EntityKindV1::Summon)) {
            let def_team = 1 - team;
            let hg_pos = if def_team == 0 { map_data::MID_HG_BLUE } else { map_data::MID_HG_RED };
            if dist_sq_pos(ex, ey, hg_pos.0, hg_pos.1) <= r2_hg_alert {
                rt.scan.mid_hg_enemy_near[def_team] = true;
            }
        }

        match kind {
            Some(EntityKindV1::Minion) => {
                if team < 2 {
                    rt.scan.minions.push((team as u8, ex, ey));
                }
            }
            Some(EntityKindV1::Summon) => {
                let eid = e.id();
                if eid == wolf_ids[0]
                    || eid == wolf_ids[1]
                    || eid == bird_ids[0]
                    || eid == bird_ids[1]
                    || eid == space_id
                    || eid == falcon_id
                {
                    rt.scan.push_smite_target(eid);
                } else if team < 2 && eid != rt.mid_hg_id[0] && eid != rt.mid_hg_id[1] {
                    rt.scan.minions.push((team as u8, ex, ey));
                }
            }
            Some(EntityKindV1::Jungle) => {
                rt.scan.push_smite_target(e.id());
                for side in 0..2 {
                    if dist_sq_pos(ex, ey, red_spots[side].0, red_spots[side].1) <= r2_buff {
                        rt.scan.red_now[side] = true;
                    } else if dist_sq_pos(ex, ey, blue_spots[side].0, blue_spots[side].1) <= r2_buff {
                        rt.scan.blue_now[side] = true;
                    }
                }
            }
            Some(EntityKindV1::Serpen) => {
                rt.scan.tyrant_now = true;
                rt.scan.push_smite_target(e.id());
            }
            Some(EntityKindV1::Epic) => {
                rt.scan.overlord_now = true;
                let eid = e.id();
                rt.scan.overlord_id = Some(eid);
                rt.scan.overlord_hp = e.hp();
                rt.scan.push_smite_target(eid);
            }
            Some(EntityKindV1::Tower) => {
                if team < 2 {
                    rt.scan.towers.push((e.id(), team as u8, ex, ey));
                }
            }
            Some(EntityKindV1::Nexus) => {
                if team < 2 {
                    let (hp, mhp) = e.hp();
                    rt.scan.nexuses.push((e.id(), team as u8, ex, ey, hp, mhp));
                }
            }
            _ => {}
        }
    }

    rt.mid_hg_enemy_near = rt.scan.mid_hg_enemy_near;
}

fn apply_initial_structure_tuning(
    sim: &mut StableSim<'_>,
    cfg: &KingsGorgeConfig,
    rt: &mut MatchRuntime,
) -> StatV1 {
    let custom_tower = cfg.tuning.tower_hp_pct != 100 || cfg.tuning.tower_atk_pct != 100;
    let custom_nexus = cfg.tuning.crystal_hp_pct != 100;

    let e_cnt = sim.entity_count();
    let mut edits = Vec::new();
    let mut sample_tower = StatV1 {
        attack: 600,
        hp: 2000,
        defence: 70,
        magic_resistance: 0,
        ..Default::default()
    };
    let mut got_tower = false;

    for i in 0..e_cnt {
        if let Some(e) = sim.entity_at(i) {
            match e.kind() {
                Some(EntityKindV1::Tower) => {
                    let mut st = e.stat();
                    if custom_tower {
                        st.hp = (st.hp * cfg.tuning.tower_hp_pct as usize) / 100;
                        st.attack = (st.attack * cfg.tuning.tower_atk_pct as usize) / 100;
                        edits.push((e.id(), st, false, e.team()));
                    }
                    if !got_tower {
                        sample_tower = st;
                        got_tower = true;
                    }
                }
                Some(EntityKindV1::Nexus) => {
                    let mut st = e.stat();
                    let team = e.team();
                    if custom_nexus {
                        st.hp = (st.hp * cfg.tuning.crystal_hp_pct as usize) / 100;
                        edits.push((e.id(), st, true, team));
                    } else if team < 2 {
                        rt.nexus_last_hp[team] = st.hp;
                    }
                }
                _ => {}
            }
        }
    }
    for (eid, st, is_nexus, team) in edits {
        sim.entity_set_base_stat(eid, &st);
        sim.entity_set_hp(eid, st.hp);
        if is_nexus && team < 2 {
            rt.nexus_last_hp[team] = st.hp;
        }
    }
    sample_tower
}

fn apply_macro_tactics(sim: &mut StableSim<'_>, cfg: &KingsGorgeConfig) {
    match cfg.tactics.dragon_focus {
        DragonFocus::TyrantFirst => {
            let _ = sim.strategy_set_json(0, "early_serpen", "\"Must\"");
        }
        DragonFocus::OverlordFirst => {
            let _ = sim.strategy_set_json(0, "early_serpen", "\"Giveup\"");
        }
        DragonFocus::Balanced => {
            let _ = sim.strategy_set_json(0, "early_serpen", "\"Flexible\"");
        }
    }
    let jg_val = match cfg.tactics.early_jungle {
        EarlyJungleStyle::AggressiveInvade => "\"CounterJungle\"",
        EarlyJungleStyle::ProtectFarm => "\"GrowthAndCover\"",
        EarlyJungleStyle::Balanced => "\"Ganking\"",
    };
    let _ = sim.strategy_set_json(0, "early_jungle", jg_val);
    let obj_val = match cfg.tactics.storm_dragon_style {
        StormDragonStyle::AggressiveStart => "\"KillPriority\"",
        StormDragonStyle::Balanced | StormDragonStyle::SafeSteal => "\"BattlePriority\"",
    };
    let _ = sim.strategy_set_json(0, "object_finish", obj_val);
}

// ==================== 1. RED & BLUE BUFF SYSTEM (猩红石像 & 蔚蓝石像) ====================

fn tick_red_blue_buffs(
    sim: &mut StableSim<'_>,
    rt: &mut MatchRuntime,
    tick: usize,
    visible: bool,
) {
    let red_spots = [map_data::RED_BUFF_BLUE, map_data::RED_BUFF_RED];
    let blue_spots = [map_data::BLUE_BUFF_BLUE, map_data::BLUE_BUFF_RED];
    let red_now = rt.scan.red_now;
    let blue_now = rt.scan.blue_now;

    let dur_ticks = (rt.cfg.tuning.buff_duration_sec as usize) * 60;
    let resp_ticks = (rt.cfg.tuning.buff_respawn_sec as usize) * 60;

    for side in 0..2 {
        if rt.red_camp_alive[side] && !red_now[side] {
            rt.red_camp_respawn[side] = tick + resp_ticks;
            if let Some((slot, champ_id)) = find_nearest_cached_champ(rt, red_spots[side], 175_000) {
                grant_red_buff(sim, rt, slot, champ_id, tick, dur_ticks, visible);
            }
        }
        rt.red_camp_alive[side] = red_now[side];

        if rt.blue_camp_alive[side] && !blue_now[side] {
            rt.blue_camp_respawn[side] = tick + resp_ticks;
            if let Some((slot, champ_id)) = find_nearest_cached_champ(rt, blue_spots[side], 175_000) {
                grant_blue_buff(sim, rt, slot, champ_id, tick, dur_ticks, visible);
            }
        }
        rt.blue_camp_alive[side] = blue_now[side];
    }

    // Kill-transfer via incremental kill_log scan!
    let k_cnt = sim.kill_log_count();
    while rt.last_kill_log_idx < k_cnt {
        if let Some(kl) = sim.kill_log_at(rt.last_kill_log_idx) {
            let k_team = kl.killer_team;
            let v_team = 1usize.saturating_sub(k_team);
            if let (Some(k_lane), Some(v_lane)) = (
                LaneV1::from_code(kl.killer_position),
                LaneV1::from_code(kl.killed_position),
            ) {
                if let (Some((k_slot, k_eid)), Some((_, v_eid))) = (
                    find_player_slot_by_team_lane(sim, k_team, k_lane),
                    find_player_slot_by_team_lane(sim, v_team, v_lane),
                ) {
                    for s in 0..10 {
                        if rt.red_buffs[s].entity_id == v_eid && rt.red_buffs[s].until_tick > tick {
                            rt.red_buffs[s].until_tick = 0;
                            grant_red_buff(sim, rt, k_slot, k_eid, tick, dur_ticks, visible);
                        }
                        if rt.blue_buffs[s].entity_id == v_eid && rt.blue_buffs[s].until_tick > tick {
                            rt.blue_buffs[s].until_tick = 0;
                            grant_blue_buff(sim, rt, k_slot, k_eid, tick, dur_ticks, visible);
                        }
                    }
                }
            }
        }
        rt.last_kill_log_idx += 1;
    }

    rt.any_red_buff = rt.red_buffs.iter().any(|b| b.until_tick > tick);
}

fn grant_blue_buff(
    sim: &mut StableSim<'_>,
    rt: &mut MatchRuntime,
    slot: usize,
    champ_id: usize,
    tick: usize,
    dur_ticks: usize,
    visible: bool,
) {
    if slot >= 10 {
        return;
    }
    rt.blue_buffs[slot] = BuffTimer {
        entity_id: champ_id,
        until_tick: tick + dur_ticks,
        last_proc_tick: tick,
        last_scan_tick: tick,
    };
    sim.entity_remove_buff(champ_id, "kg_blue_buff");
    let mut b = make_timed_buff("kg_blue_buff", dur_ticks);
    b.skill_cooldown_mult = -(rt.cfg.tuning.blue_cdr_pct as i32);
    b.ult_cooldown_mult = -(rt.cfg.tuning.blue_cdr_pct as i32 / 2);
    b.magic_power_mult = 10;
    b.attack_mult = 5;
    b.hp_regen = 12;
    sim.add_buff(champ_id, &b);
    if visible {
        push_sfx("kg_buff_get");
    }
}

fn grant_red_buff(
    sim: &mut StableSim<'_>,
    rt: &mut MatchRuntime,
    slot: usize,
    champ_id: usize,
    tick: usize,
    dur_ticks: usize,
    visible: bool,
) {
    if slot >= 10 {
        return;
    }
    rt.red_buffs[slot] = BuffTimer {
        entity_id: champ_id,
        until_tick: tick + dur_ticks,
        last_proc_tick: tick,
        last_scan_tick: tick,
    };
    rt.any_red_buff = true;
    sim.entity_remove_buff(champ_id, "kg_red_buff");
    let mut b = make_timed_buff("kg_red_buff", dur_ticks);
    b.attack_mult = 8;
    b.attack_speed_mult = 8;
    sim.add_buff(champ_id, &b);
    if visible {
        push_sfx("kg_buff_get");
    }
}

/// Active procs computed purely in L1 cache over `rt.champs` (ZERO champion query FFI loops!).
fn tick_red_buff_burn_and_storm_aura(
    sim: &mut StableSim<'_>,
    rt: &mut MatchRuntime,
    tick: usize,
    _rng_seed: u64,
    visible: bool,
) {
    let n = (rt.champ_count as usize).min(10);

    // A. Red Buff slow + true burn proc (every 72 ticks = 1.2s in combat)
    if rt.any_red_buff {
        let mut still_any = false;
        let r2 = 95_000u64 * 95_000u64;
        for s in 0..10 {
            let holder = rt.red_buffs[s];
            if holder.until_tick <= tick {
                continue;
            }
            still_any = true;
            if tick.saturating_sub(holder.last_proc_tick) < 72
                || tick.saturating_sub(holder.last_scan_tick) < 24
            {
                continue;
            }
            rt.red_buffs[s].last_scan_tick = tick;
            let Some(me) = rt.champs[..n].iter().find(|c| c.entity_id == holder.entity_id).copied() else {
                continue;
            };
            let mut best: Option<(usize, u64, u64, u64)> = None;
            for c in &rt.champs[..n] {
                if c.team != me.team {
                    let d2 = dist_sq_pos(me.x, me.y, c.x, c.y);
                    if d2 <= r2 && best.map_or(true, |b| d2 < b.1) {
                        best = Some((c.entity_id, d2, c.x, c.y));
                    }
                }
            }
            if let Some((target_id, _, tx, ty)) = best {
                let burn = rt.cfg.tuning.red_burn_dmg as usize + (me.level.max(1) as usize) * 7;
                sim.deal_damage_typed(holder.entity_id, target_id, burn, DamageTypeV1::Fixed, AttackTypeV1::Dot);
                let mut slow = make_timed_buff("kg_red_slow", 90);
                slow.move_speed_mult = -(rt.cfg.tuning.red_slow_pct as i32);
                sim.add_buff(target_id, &slow);
                rt.red_buffs[s].last_proc_tick = tick;
                if visible {
                    push_vfx(VfxEvent {
                        kind: VfxKind::RedBuffBurn,
                        x1: me.x, y1: me.y, x2: tx, y2: ty,
                        team: me.team,
                    });
                }
            }
        }
        rt.any_red_buff = still_any;
    }

    // B. Tyrant / Shadow Tyrant Chain Lightning (every 2.4s = 144 ticks in hero combat)
    if tick % 144 == 0 {
        let r2 = 110_000u64 * 110_000u64;
        for team in 0..2 {
            if rt.tyrant_buff_until[team] <= tick {
                continue;
            }
            let is_shadow = rt.tyrant_buff_shadow[team];
            let dmg = if is_shadow { 145 } else { 85 };
            for i in 0..n {
                let me = rt.champs[i];
                if me.team as usize != team {
                    continue;
                }
                let mut best: Option<(usize, u64, u64, u64)> = None;
                for j in 0..n {
                    let en = rt.champs[j];
                    if en.team != me.team {
                        let d2 = dist_sq_pos(me.x, me.y, en.x, en.y);
                        if d2 <= r2 && best.map_or(true, |b| d2 < b.1) {
                            best = Some((en.entity_id, d2, en.x, en.y));
                        }
                    }
                }
                if let Some((tid, _, tx, ty)) = best {
                    sim.deal_damage_typed(me.entity_id, tid, dmg, DamageTypeV1::Ap, AttackTypeV1::Skill);
                    if visible {
                        push_vfx(VfxEvent {
                            kind: if is_shadow { VfxKind::ShadowLightning } else { VfxKind::TyrantLightning },
                            x1: me.x, y1: me.y, x2: tx, y2: ty,
                            team: team as u8,
                        });
                    }
                }
            }
        }
    }

    // C. Storm Dragon Awakening (90s: refreshing 20% max-HP shield every 5s + automatic true-damage thunder every 1.6s)
    for team in 0..2 {
        if rt.storm_buff_until[team] <= tick {
            continue;
        }
        if tick.saturating_sub(rt.storm_last_shield[team]) >= 300 {
            rt.storm_last_shield[team] = tick;
            for i in 0..n {
                let me = rt.champs[i];
                if me.team as usize == team {
                    let sh = ((me.mhp * 20) / 100).max(250);
                    sim.entity_add_shield(me.entity_id, sh, 300);
                }
            }
        }
        if tick.saturating_sub(rt.storm_last_strike[team]) >= 96 {
            rt.storm_last_strike[team] = tick;
            let r2 = 120_000u64 * 120_000u64;
            for i in 0..n {
                let me = rt.champs[i];
                if me.team as usize != team {
                    continue;
                }
                let mut best: Option<(usize, u64, usize, u64, u64)> = None;
                for j in 0..n {
                    let en = rt.champs[j];
                    if en.team != me.team {
                        let d2 = dist_sq_pos(me.x, me.y, en.x, en.y);
                        if d2 <= r2 && best.map_or(true, |b| d2 < b.1) {
                            best = Some((en.entity_id, d2, ((en.mhp * 4) / 100).max(90), en.x, en.y));
                        }
                    }
                }
                if let Some((tid, _, dmg, tx, ty)) = best {
                    sim.deal_damage_typed(me.entity_id, tid, dmg, DamageTypeV1::Fixed, AttackTypeV1::Skill);
                    if visible {
                        push_vfx(VfxEvent {
                            kind: VfxKind::StormThunder,
                            x1: me.x, y1: me.y, x2: tx, y2: ty,
                            team: team as u8,
                        });
                    }
                }
            }
        }
    }
}

// ==================== 2. TOWERS, HEAL PACKS & CRYSTAL ====================

fn tick_mid_hg_towers(sim: &mut StableSim<'_>, rt: &mut MatchRuntime, tick: usize, visible: bool) {
    for team in 0..2 {
        if !rt.mid_hg_alive[team] || rt.mid_hg_id[team] == usize::MAX {
            continue;
        }
        let eid = rt.mid_hg_id[team];
        if !rt.mid_hg_enemy_near[team] && tick % 48 != 0 {
            continue;
        }
        let alive = sim.get_entity(eid).is_some_and(|e| e.is_alive());
        if !alive {
            rt.mid_hg_alive[team] = false;
            rt.mid_hg_id[team] = usize::MAX;
            rt.hg_alive_mask[team] &= !0b010;
            if visible && tick.saturating_sub(rt.last_turret_warn) >= 300 {
                rt.last_turret_warn = tick;
                if rt.cfg.rules.banners {
                    push_banner(BannerEvent {
                        title: if team == 0 {
                            "蓝方中路高地塔已被摧毁！"
                        } else {
                            "红方中路高地塔已被摧毁！"
                        }
                        .to_string(),
                        subtitle: "敌军中路超级兵即将出动！".to_string(),
                        accent_rgba: 0xF0A048FF,
                        sfx_key: "kg_turret_warn",
                        voice_key: "turret_destroyed",
                    });
                } else {
                    push_sfx("kg_turret_warn");
                }
            }
            continue;
        }
        if !rt.mid_hg_enemy_near[team] {
            continue;
        }
        let pos = if team == 0 { map_data::MID_HG_BLUE } else { map_data::MID_HG_RED };
        if tick.saturating_sub(rt.mid_hg_last_atk[team]) >= 42 {
            if let Some(tgt) = find_nearest_enemy_in_range(sim, team, pos, 78_000) {
                let tpos = if visible { sim.get_entity(tgt).map(|e| e.pos()) } else { None };
                sim.deal_damage(eid, tgt, rt.mid_hg_atk, 0, AttackTypeV1::BaseAttack);
                rt.mid_hg_last_atk[team] = tick;
                if let Some((tx, ty)) = tpos {
                    push_vfx(VfxEvent {
                        kind: VfxKind::MidTowerShot,
                        x1: pos.0, y1: pos.1, x2: tx, y2: ty,
                        team: team as u8,
                    });
                }
            } else {
                rt.mid_hg_last_atk[team] = tick.saturating_sub(24);
            }
        }
    }
}

fn tick_heal_packs(
    sim: &mut StableSim<'_>,
    rt: &mut MatchRuntime,
    tick: usize,
    visible: bool,
) {
    let respawn_cd = rt.cfg.sec_to_ticks(60);
    let r2 = 44_000u64 * 44_000u64;
    let n = (rt.champ_count as usize).min(10);
    for idx in 0..6 {
        let team = (idx / 3) as u8;
        let lane_i = idx % 3;
        if !rt.heal_ready[idx] {
            if tick >= rt.heal_respawn[idx] {
                rt.heal_ready[idx] = true;
            }
            continue;
        }
        let pos = if team == 0 {
            map_data::HEAL_PACKS_BLUE[lane_i]
        } else {
            map_data::HEAL_PACKS_RED[lane_i]
        };
        let mut picker = None;
        for c in &rt.champs[..n] {
            if c.team == team
                && c.mhp > 0
                && c.hp * 100 / c.mhp <= 88
                && dist_sq_pos(c.x, c.y, pos.0, pos.1) <= r2
            {
                picker = Some((c.entity_id, (c.mhp * rt.cfg.tuning.heal_pack_pct as usize) / 100));
                break;
            }
        }
        if let Some((cid, amt)) = picker {
            sim.heal(cid, cid, amt.max(80));
            let mut b = make_timed_buff("kg_heal_pack_haste", 120);
            b.move_speed_mult = 12;
            sim.add_buff(cid, &b);
            rt.heal_ready[idx] = false;
            rt.heal_respawn[idx] = tick + respawn_cd;
            if visible {
                push_sfx("kg_heal_pack");
                push_vfx(VfxEvent {
                    kind: VfxKind::HealPackPickup,
                    x1: pos.0, y1: pos.1, x2: pos.0, y2: pos.1,
                    team,
                });
            }
        }
    }
}

fn tick_tower_protection_and_crystal(
    sim: &mut StableSim<'_>,
    rt: &mut MatchRuntime,
    tick: usize,
    visible: bool,
) {
    let early_guard_end = rt.cfg.sec_to_ticks(240); // 2:00 FastHalf / 4:00 Standard
    let mut top_t2_alive = [false; 2];
    let mut bot_t2_alive = [false; 2];
    let mut top_hg_alive = [false; 2];
    let mut bot_hg_alive = [false; 2];

    let r2_tower = 95_000u64 * 95_000u64;
    let r2_nexus = 115_000u64 * 115_000u64;

    // 1. Light, non-stalling tower shield & backdoor protection purely in CPU memory!
    let mut backdoor_buffs: [(usize, usize); 18] = [(0, 0); 18];
    let mut bd_len = 0usize;

    for &(tid, team_u8, tx, ty) in &rt.scan.towers {
        let team = team_u8 as usize;
        if team == 0 {
            if dist_sq_pos(tx, ty, 64_000, 480_000) < 75_000u64 * 75_000u64 { top_t2_alive[0] = true; }
            if dist_sq_pos(tx, ty, 528_000, 912_000) < 75_000u64 * 75_000u64 { bot_t2_alive[0] = true; }
            if dist_sq_pos(tx, ty, 48_000, 688_000) < 75_000u64 * 75_000u64 { top_hg_alive[0] = true; }
            if dist_sq_pos(tx, ty, 272_000, 912_000) < 75_000u64 * 75_000u64 { bot_hg_alive[0] = true; }
        } else {
            if dist_sq_pos(tx, ty, 432_000, 48_000) < 75_000u64 * 75_000u64 { top_t2_alive[1] = true; }
            if dist_sq_pos(tx, ty, 896_000, 480_000) < 75_000u64 * 75_000u64 { bot_t2_alive[1] = true; }
            if dist_sq_pos(tx, ty, 688_000, 48_000) < 75_000u64 * 75_000u64 { top_hg_alive[1] = true; }
            if dist_sq_pos(tx, ty, 912_000, 272_000) < 75_000u64 * 75_000u64 { bot_hg_alive[1] = true; }
        }

        let has_enemy_minion = rt.scan.minions.iter().any(|&(mt, mx, my)| {
            mt != team_u8 && dist_sq_pos(mx, my, tx, ty) <= r2_tower
        });
        let mut reduce = 0usize;
        if tick < early_guard_end {
            reduce += 15;
        }
        if !has_enemy_minion {
            reduce += 20;
        }
        if reduce > 0 && bd_len < backdoor_buffs.len() {
            backdoor_buffs[bd_len] = (tid, reduce.min(25));
            bd_len += 1;
        }
    }

    for &(tid, reduce) in &backdoor_buffs[..bd_len] {
        sim.entity_remove_buff(tid, "kg_tower_guard");
        let mut b = make_timed_buff("kg_tower_guard", 115);
        b.damaged_reduce = reduce;
        sim.add_buff(tid, &b);
    }

    // 2. Crystal backdoor guard (no-minion only; never soft-locks winning pushes!) & gentle regen
    let mut crystal_buf: [(usize, usize, usize, usize, bool); 2] = [(0, 0, 0, 0, false); 2];
    let mut c_len = 0usize;
    for &(nid, team_u8, nx, ny, hp, mhp) in &rt.scan.nexuses {
        if c_len >= 2 {
            break;
        }
        let team = team_u8 as usize;
        let has_minion = rt.scan.minions.iter().any(|&(mt, mx, my)| {
            mt != team_u8 && dist_sq_pos(mx, my, nx, ny) <= r2_nexus
        });
        crystal_buf[c_len] = (nid, team, hp, mhp, has_minion);
        c_len += 1;
    }

    for &(nid, team, hp, mhp, has_minion) in &crystal_buf[..c_len] {
        if hp < rt.nexus_last_hp[team] {
            rt.nexus_last_dmg_tick[team] = tick;
            if visible && tick.saturating_sub(rt.last_crystal_warn) >= 900 {
                rt.last_crystal_warn = tick;
                if rt.cfg.rules.banners {
                    push_banner(BannerEvent {
                        title: if team == 0 {
                            "蓝方水晶正在被攻击！"
                        } else {
                            "红方水晶正在被攻击！"
                        }
                        .to_string(),
                        subtitle: "全员火速回防高地！".to_string(),
                        accent_rgba: 0xEB4B55FF,
                        sfx_key: "kg_crystal_warn",
                        voice_key: "crystal_attacked",
                    });
                }
            }
        }
        rt.nexus_last_hp[team] = hp;

        sim.entity_remove_buff(nid, "kg_crystal_guard");
        if !has_minion {
            let mut b = make_timed_buff("kg_crystal_guard", 115);
            b.damaged_reduce = 15;
            sim.add_buff(nid, &b);
        }

        // Gentle Crystal out-of-combat regen after 15s (0.5% max HP per 1.6s)
        if hp < mhp && tick.saturating_sub(rt.nexus_last_dmg_tick[team]) >= 900 {
            let regen = (mhp / 200).max(10);
            let new_hp = (hp + regen).min(mhp);
            sim.entity_set_hp(nid, new_hp);
            rt.nexus_last_hp[team] = new_hp;
        }
    }

    // 3. Update highground bitmasks & trigger Vision Spirits when side T2 falls
    if tick > 600 {
        for team in 0..2 {
            let mut mask = 0u8;
            if top_hg_alive[team] { mask |= 0b001; }
            if rt.mid_hg_alive[team] { mask |= 0b010; }
            if bot_hg_alive[team] { mask |= 0b100; }
            rt.hg_alive_mask[team] = mask;

            if !top_t2_alive[team] && !rt.vision[team * 2].active {
                rt.vision[team * 2].active = true;
                rt.any_vision_active = true;
            }
            if !bot_t2_alive[team] && !rt.vision[team * 2 + 1].active {
                rt.vision[team * 2 + 1].active = true;
                rt.any_vision_active = true;
            }
        }
    }
}

// ==================== 3. EXTRA JUNGLE CAMPS (WOLF & BOAR), SPACE SPIRIT, PORTAL, RED FALCON, VISION ====================

fn tick_extra_jungle_camps(sim: &mut StableSim<'_>, rt: &mut MatchRuntime, tick: usize) {
    let resp_cd = 2400; // 40s (matches vanilla TFM2 small camp respawn_tick!)
    let hp_scale = rt.cfg.tuning.jungle_hp_pct as usize;

    for team in 0..2 {
        // Wolf (魔种狼) — aligned to vanilla TFM2 small camp stats (300..500 HP)
        if rt.wolf_id[team] != usize::MAX {
            let alive = sim.get_entity(rt.wolf_id[team]).is_some_and(|e| e.is_alive());
            if !alive {
                rt.wolf_id[team] = usize::MAX;
                rt.wolf_respawn[team] = tick + resp_cd;
                let pos = if team == 0 { map_data::WOLF_BLUE } else { map_data::WOLF_RED };
                reward_nearest_killer(sim, rt, pos, 50, 0);
            }
        } else if tick >= rt.wolf_respawn[team] {
            let pos = if team == 0 { map_data::WOLF_BLUE } else { map_data::WOLF_RED };
            let hostile_team = 1 - team;
            let anchor = find_team_anchor_entity(sim, hostile_team);
            let st = StatV1 {
                attack: 22 + (tick / 3600) * 3,
                hp: ((400 + (tick / 3600) * 60) * hp_scale) / 100,
                defence: 8,
                move_speed: 0,
                ..Default::default()
            };
            let atk = UnitAttackV1 {
                attack_ratio: 100, attack: 0, range: 26_000, cooltime: 36, duration: 24,
                start_timing: 14, cancelable: false, attack_type: AttackTypeV1::BaseAttack.code(),
            };
            if let Some(eid) =
                sim.spawn_unit("kg_wolf", anchor, hostile_team, pos.0, pos.1, 60 * 60 * 30, &st, &atk)
            {
                rt.wolf_id[team] = eid;
            }
        }

        // Single Crimson Bird / 烈雉 (1 unit in outer Red Jungle clearing — aligned to vanilla small camp stats)
        if rt.bird_id[team] != usize::MAX {
            let alive = sim.get_entity(rt.bird_id[team]).is_some_and(|e| e.is_alive());
            if !alive {
                rt.bird_id[team] = usize::MAX;
                rt.bird_respawn[team] = tick + resp_cd;
                let pos = if team == 0 { map_data::BIRD_BLUE } else { map_data::BIRD_RED };
                reward_nearest_killer(sim, rt, pos, 55, 0);
            }
        } else if tick >= rt.bird_respawn[team] {
            let pos = if team == 0 { map_data::BIRD_BLUE } else { map_data::BIRD_RED };
            let hostile_team = 1 - team;
            let anchor = find_team_anchor_entity(sim, hostile_team);
            let st = StatV1 {
                attack: 24 + (tick / 3600) * 3,
                hp: ((440 + (tick / 3600) * 65) * hp_scale) / 100,
                defence: 9,
                move_speed: 0,
                ..Default::default()
            };
            let atk = UnitAttackV1 {
                attack_ratio: 100, attack: 0, range: 28_000, cooltime: 36, duration: 24,
                start_timing: 14, cancelable: false, attack_type: AttackTypeV1::BaseAttack.code(),
            };
            if let Some(eid) =
                sim.spawn_unit("kg_bird", anchor, hostile_team, pos.0, pos.1, 60 * 60 * 30, &st, &atk)
            {
                rt.bird_id[team] = eid;
            }
        }
    }
}

fn tick_space_spirit(
    sim: &mut StableSim<'_>,
    rt: &mut MatchRuntime,
    tick: usize,
    visible: bool,
) {
    let portal_close_tick = rt.cfg.sec_to_ticks(600); // 5:00 FastHalf / 10:00 Standard
    if tick >= portal_close_tick {
        rt.portal_closed = true;
        rt.portal_unlocked = false;
        return;
    }

    if rt.space_spirit_id != usize::MAX {
        let alive = sim.get_entity(rt.space_spirit_id).is_some_and(|e| e.is_alive());
        if !alive {
            rt.space_spirit_id = usize::MAX;
            if tick < rt.cfg.sec_to_ticks(240) {
                rt.space_spirit_respawn = tick + rt.cfg.sec_to_ticks(60);
            } else {
                rt.space_spirit_respawn = usize::MAX;
            }
            reward_nearest_killer(sim, rt, map_data::SPACE_SPIRIT_POS, 25, 10);
            if !rt.portal_unlocked {
                rt.portal_unlocked = true;
                if visible && rt.cfg.rules.banners {
                    push_banner(BannerEvent {
                        title: "对抗路 · 原初法阵已激活".to_string(),
                        subtitle: "英雄可借法阵吟唱 3 秒传送支援正面战场！".to_string(),
                        accent_rgba: 0x4EDCE8FF,
                        sfx_key: "kg_portal",
                        voice_key: "portal_open",
                    });
                }
            }
        }
    } else if tick >= rt.space_spirit_respawn && tick < rt.cfg.sec_to_ticks(240) {
        let pos = map_data::SPACE_SPIRIT_POS;
        let hostile_team = if rt.space_spirit_spawns % 2 == 0 { 1 } else { 0 };
        let anchor = find_team_anchor_entity(sim, hostile_team);
        let st = StatV1 {
            attack: 12,
            hp: ((420 + (tick / 3600) * 50) * rt.cfg.tuning.jungle_hp_pct as usize) / 100,
            defence: 8,
            move_speed: 0,
            ..Default::default()
        };
        let atk = UnitAttackV1 {
            attack_ratio: 100, attack: 0, range: 24_000, cooltime: 45, duration: 24,
            start_timing: 12, cancelable: false, attack_type: AttackTypeV1::BaseAttack.code(),
        };
        if let Some(eid) =
            sim.spawn_unit("kg_space_spirit", anchor, hostile_team, pos.0, pos.1, 60 * 60 * 5, &st, &atk)
        {
            rt.space_spirit_id = eid;
            rt.space_spirit_spawns += 1;
        }
    }
}

fn tick_primal_portal(
    sim: &mut StableSim<'_>,
    rt: &mut MatchRuntime,
    tick: usize,
    visible: bool,
) {
    let portal = map_data::PRIMAL_PORTAL_POS;
    let r2 = 42_000u64 * 42_000u64;
    let n = (rt.champ_count as usize).min(10);

    if rt.portal_channeler != usize::MAX {
        let ch = rt.champs[..n].iter().find(|c| c.entity_id == rt.portal_channeler).copied();
        let still_on = ch.is_some_and(|c| c.cc == 0 && dist_sq_pos(c.x, c.y, portal.0, portal.1) <= r2);
        if !still_on {
            rt.portal_channeler = usize::MAX;
        } else if tick.saturating_sub(rt.portal_channel_start) >= 180 {
            let eid = rt.portal_channeler;
            let team = ch.map_or(0, |c| c.team as usize);
            let dest = if team == 0 {
                map_data::nearest_walkable(640_000, 864_000)
            } else {
                map_data::nearest_walkable(864_000, 640_000)
            };
            sim.entity_set_pos(eid, dest.0, dest.1);
            rt.portal_channeler = usize::MAX;
            rt.portal_cd_until = tick + rt.cfg.sec_to_ticks(90);
            if visible {
                push_sfx("kg_portal");
                push_vfx(VfxEvent {
                    kind: VfxKind::PortalTeleport,
                    x1: portal.0, y1: portal.1, x2: dest.0, y2: dest.1,
                    team: team as u8,
                });
            }
            return;
        }
    }

    if rt.portal_channeler == usize::MAX {
        for c in &rt.champs[..n] {
            if c.cc == 0 && dist_sq_pos(c.x, c.y, portal.0, portal.1) <= r2 {
                rt.portal_channeler = c.entity_id;
                rt.portal_channel_start = tick;
                break;
            }
        }
    }
}

fn tick_red_falcon(sim: &mut StableSim<'_>, rt: &mut MatchRuntime, tick: usize) {
    let end_tick = rt.cfg.sec_to_ticks(240); // Despawns / stops respawning at 4:00 (2:00 FastHalf) just like real HoK!
    if rt.red_falcon_id != usize::MAX {
        let Some(f) = sim.get_entity(rt.red_falcon_id) else {
            rt.red_falcon_id = usize::MAX;
            rt.red_falcon_respawn = if tick < end_tick { tick + rt.cfg.sec_to_ticks(70) } else { usize::MAX };
            reward_nearest_killer(sim, rt, map_data::RED_FALCON_POS, 35, 15);
            return;
        };
        if !f.is_alive() {
            rt.red_falcon_id = usize::MAX;
            rt.red_falcon_respawn = if tick < end_tick { tick + rt.cfg.sec_to_ticks(70) } else { usize::MAX };
            reward_nearest_killer(sim, rt, map_data::RED_FALCON_POS, 35, 15);
            return;
        }
        let (hp, mhp) = f.hp();
        let fpos = f.pos();
        if hp < mhp && tick.saturating_sub(rt.red_falcon_last_kb) >= 240 {
            let n = (rt.champ_count as usize).min(10);
            let mut hit = false;
            for i in 0..n {
                let c = rt.champs[i];
                if dist_sq_pos(c.x, c.y, fpos.0, fpos.1) <= 55_000u64 * 55_000u64 {
                    sim.entity_knockback(rt.red_falcon_id, c.entity_id, 2400, 12);
                    hit = true;
                }
            }
            if hit {
                rt.red_falcon_last_kb = tick;
            }
        }
    } else if tick >= rt.red_falcon_respawn && tick < end_tick {
        let pos = map_data::RED_FALCON_POS;
        let hostile_team = if rt.red_falcon_spawns % 2 == 0 { 0 } else { 1 };
        let anchor = find_team_anchor_entity(sim, hostile_team);
        let st = StatV1 {
            attack: 18,
            hp: ((420 + (tick / 3600) * 50) * rt.cfg.tuning.jungle_hp_pct as usize) / 100,
            defence: 8,
            move_speed: 0,
            ..Default::default()
        };
        let atk = UnitAttackV1 {
            attack_ratio: 100, attack: 0, range: 28_000, cooltime: 40, duration: 24,
            start_timing: 14, cancelable: false, attack_type: AttackTypeV1::BaseAttack.code(),
        };
        if let Some(eid) =
            sim.spawn_unit("kg_red_falcon", anchor, hostile_team, pos.0, pos.1, 60 * 60 * 5, &st, &atk)
        {
            rt.red_falcon_id = eid;
            rt.red_falcon_spawns += 1;
        }
    }
}

fn tick_vision_spirits(sim: &mut StableSim<'_>, rt: &mut MatchRuntime, _tick: usize) {
    let n = (rt.champ_count as usize).min(10);
    for i in 0..4 {
        if !rt.vision[i].active {
            continue;
        }
        let path = match i {
            0 => &map_data::VISION_PATH_BLUE_TOP,
            1 => &map_data::VISION_PATH_BLUE_BOT,
            2 => &map_data::VISION_PATH_RED_TOP,
            _ => &map_data::VISION_PATH_RED_BOT,
        };
        let target = path[rt.vision[i].wp_idx % path.len()];
        let (vx, vy) = rt.vision[i].pos;
        let dx = target.0 as i64 - vx as i64;
        let dy = target.1 as i64 - vy as i64;
        let dist = ((dx * dx + dy * dy) as f64).sqrt();
        if dist < 14_000.0 {
            rt.vision[i].wp_idx = (rt.vision[i].wp_idx + 1) % path.len();
        } else {
            let step = 17_600.0;
            rt.vision[i].pos = (
                (vx as f64 + (dx as f64 / dist) * step) as u64,
                (vy as f64 + (dy as f64 / dist) * step) as u64,
            );
        }
        let my_team = rt.vision[i].team as u8;
        let vpos = rt.vision[i].pos;
        for c in &rt.champs[..n] {
            if c.team != my_team
                && dist_sq_pos(c.x, c.y, vpos.0, vpos.1) <= 115_000u64 * 115_000u64
            {
                sim.entity_set_invisible(c.entity_id, 0);
            }
        }
    }
}

// ==================== 4. EPIC DRAGONS (TYRANT / OVERLORD -> SHADOW -> STORM DRAGON) ====================

fn tick_epic_dragons(
    sim: &mut StableSim<'_>,
    rt: &mut MatchRuntime,
    tick: usize,
    visible: bool,
) {
    let shadow_tick = rt.cfg.sec_to_ticks(600); // 5:00 FastHalf / 10:00 Standard
    let storm_tick = rt.cfg.sec_to_ticks(1200); // 10:00 FastHalf / 20:00 Standard
    let dragon_resp = 7_200; // 2:00 (matches vanilla serpen & epic respawn_tick)

    if tick >= shadow_tick && !rt.announced_shadow {
        rt.announced_shadow = true;
        if visible && rt.cfg.rules.banners {
            push_banner(BannerEvent {
                title: "暗影进化 · 决战中后期".to_string(),
                subtitle: "暴君与主宰进化为暗影暴君与暗影主宰，炮车加入兵线！".to_string(),
                accent_rgba: 0xA85CE8FF,
                sfx_key: "kg_overlord",
                voice_key: "overlord_spawn",
            });
        }
    }
    if tick >= storm_tick && !rt.announced_storm {
        rt.announced_storm = true;
        if visible && rt.cfg.rules.banners {
            push_banner(BannerEvent {
                title: "风暴龙王降临王者峡谷！".to_string(),
                subtitle: "击杀风暴龙王获得「风暴觉醒」与三路风暴先锋，终结比赛！".to_string(),
                accent_rgba: 0x5AD2FFFF,
                sfx_key: "kg_storm_dragon",
                voice_key: "storm_dragon_spawn",
            });
        }
    }

    let tyrant_now = rt.scan.tyrant_now;
    let overlord_now = rt.scan.overlord_now;
    let overlord_id = rt.scan.overlord_id;
    let overlord_hp = rt.scan.overlord_hp;

    // Storm Dragon active combat lightning + anti-heal!
    if tick >= storm_tick && overlord_now && overlord_hp.0 < overlord_hp.1 {
        if let Some(oid) = overlord_id {
            if tick % 144 == 0 {
                let n = (rt.champ_count as usize).min(10);
                let mut hits = 0usize;
                for i in 0..n {
                    let c = rt.champs[i];
                    if dist_sq_pos(c.x, c.y, map_data::OVERLORD_POS.0, map_data::OVERLORD_POS.1)
                        <= 135_000u64 * 135_000u64
                    {
                        let dmg = ((c.mhp * 7) / 100).max(110);
                        sim.deal_damage_typed(oid, c.entity_id, dmg, DamageTypeV1::Fixed, AttackTypeV1::Skill);
                        let mut anti = make_timed_buff("kg_storm_grievous", 180);
                        anti.heal_reduce = 50;
                        sim.add_buff(c.entity_id, &anti);
                        hits += 1;
                        if hits >= 3 {
                            break;
                        }
                    }
                }
            }
        }
    }

    // Tyrant kill transition
    if rt.tyrant_alive && !tyrant_now {
        rt.tyrant_respawn = tick + dragon_resp;
        if let Some((team, _)) = find_nearest_team_cached(rt, map_data::TYRANT_POS, 210_000) {
            let is_shadow = tick >= shadow_tick;
            rt.tyrant_buff_until[team] = tick + rt.cfg.sec_to_ticks(90);
            rt.tyrant_buff_shadow[team] = is_shadow;
            rt.primal_bond_until[team] = tick + rt.cfg.sec_to_ticks(90);
            grant_team_gold(sim, team, if is_shadow { 90 } else { 55 });
            if visible && rt.cfg.rules.banners {
                push_banner(BannerEvent {
                    title: format!(
                        "{}击杀了{}！",
                        if team == 0 { "蓝方" } else { "红方" },
                        if is_shadow { "暗影暴君" } else { "暴君" }
                    ),
                    subtitle: "全队获得君临闪电链增益！".to_string(),
                    accent_rgba: 0xECBC48FF,
                    sfx_key: "kg_tyrant",
                    voice_key: "tyrant_kill",
                });
            }
        }
    }
    rt.tyrant_alive = tyrant_now;

    // Overlord / Storm Dragon kill transition
    if rt.overlord_alive && !overlord_now {
        rt.overlord_respawn = tick + dragon_resp;
        if let Some((team, _)) = find_nearest_team_cached(rt, map_data::OVERLORD_POS, 210_000) {
            let is_storm = tick >= storm_tick;
            let is_shadow = tick >= shadow_tick;
            if is_storm {
                rt.storm_buff_until[team] = tick + rt.cfg.sec_to_ticks(90);
                rt.overlord_pending_waves[team] = 3;
                rt.overlord_is_storm_vg[team] = true;
                rt.overlord_next_wave_tick[team] = tick + 60;
                grant_team_gold(sim, team, 130);
                if visible && rt.cfg.rules.banners {
                    push_banner(BannerEvent {
                        title: format!("{}击杀了风暴龙王！", if team == 0 { "蓝方" } else { "红方" }),
                        subtitle: "全队觉醒风暴天雷与护盾，三路风暴先锋出击！".to_string(),
                        accent_rgba: 0x5AD2FFFF,
                        sfx_key: "kg_storm_dragon",
                        voice_key: "storm_dragon_kill",
                    });
                }
            } else {
                rt.overlord_pending_waves[team] = 2;
                rt.overlord_is_storm_vg[team] = false;
                rt.overlord_next_wave_tick[team] = tick + 60;
                rt.primal_bond_until[team] = tick + rt.cfg.sec_to_ticks(90);
                grant_team_gold(sim, team, if is_shadow { 95 } else { 75 });
                if visible && rt.cfg.rules.banners {
                    push_banner(BannerEvent {
                        title: format!(
                            "{}击杀了{}！",
                            if team == 0 { "蓝方" } else { "红方" },
                            if is_shadow { "暗影主宰" } else { "主宰" }
                        ),
                        subtitle: "三路主宰先锋集结推进！".to_string(),
                        accent_rgba: 0xA85CE8FF,
                        sfx_key: "kg_overlord",
                        voice_key: "overlord_kill",
                    });
                }
            }
        }
    }
    rt.overlord_alive = overlord_now;

    // Spawn pending Overlord / Storm Vanguards down all 3 lanes (capped 1 active/lane/team)!
    for team in 0..2 {
        if rt.overlord_pending_waves[team] > 0 && tick >= rt.overlord_next_wave_tick[team] {
            rt.overlord_pending_waves[team] -= 1;
            rt.overlord_next_wave_tick[team] = tick + rt.cfg.sec_to_ticks(30);
            let is_storm = rt.overlord_is_storm_vg[team];
            spawn_lane_vanguards(sim, rt, team, tick, is_storm);
        }
    }
}

fn spawn_lane_vanguards(
    sim: &mut StableSim<'_>,
    rt: &mut MatchRuntime,
    team: usize,
    tick: usize,
    is_storm: bool,
) {
    let mins = tick / 3600;
    let base_hp = if is_storm { 1350 + mins * 110 } else { 900 + mins * 80 };
    let hp = (base_hp * rt.cfg.tuning.minion_hp_pct as usize) / 100;
    let atk = if is_storm { 105 + mins * 10 } else { 70 + mins * 7 };
    let name = match (team, is_storm) {
        (0, false) => "kg_vanguard_blue",
        (1, false) => "kg_vanguard_red",
        (0, true) => "kg_storm_vanguard_blue",
        _ => "kg_storm_vanguard_red",
    };
    let spawns = if team == 0 {
        [(48_000, 688_000), (208_000, 752_000), (272_000, 912_000)]
    } else {
        [(688_000, 48_000), (752_000, 208_000), (912_000, 272_000)]
    };
    let st = StatV1 {
        attack: atk,
        hp,
        defence: if is_storm { 20 } else { 15 },
        magic_resistance: 12,
        move_speed: 880,
        ..Default::default()
    };
    let ua = UnitAttackV1 {
        attack_ratio: 100, attack: 0, range: 36_000, cooltime: 44, duration: 24,
        start_timing: 14, cancelable: false, attack_type: AttackTypeV1::BaseAttack.code(),
    };
    let dur = if is_storm { 60 * 55 } else { 60 * 50 };
    let anchor = find_team_anchor_entity(sim, team);
    for (lane_i, &(x, y)) in spawns.iter().enumerate() {
        let prev = rt.lane_vanguard_id[team][lane_i];
        if prev != usize::MAX && sim.get_entity(prev).is_some_and(|e| e.is_alive()) {
            continue;
        }
        if let Some(eid) = sim.spawn_unit(name, anchor, team, x, y, dur, &st, &ua) {
            rt.lane_vanguard_id[team][lane_i] = eid;
        }
    }
}

// ==================== 5. BALLISTA -> CANNON & HIGHGROUND SUPER MINIONS (VANILLA-ALIGNED HP) ====================

fn tick_siege_and_super_waves(sim: &mut StableSim<'_>, rt: &mut MatchRuntime, tick: usize) {
    let ballista_start = rt.cfg.sec_to_ticks(240); // 2:00 FastHalf / 4:00 Standard
    let cannon_start = rt.cfg.sec_to_ticks(600); // 5:00 FastHalf / 10:00 Standard
    let period = 2400; // 40s

    if tick < ballista_start || tick.saturating_sub(rt.last_siege_tick) < period {
        return;
    }
    rt.last_siege_tick = tick;
    let mins = tick / 3600;
    let is_cannon = tick >= cannon_start;

    for team in 0..2 {
        let enemy = 1 - team;
        let spawns = if team == 0 {
            [(48_000, 720_000), (192_000, 768_000), (240_000, 912_000)]
        } else {
            [(720_000, 48_000), (768_000, 192_000), (912_000, 240_000)]
        };
        let anchor = find_team_anchor_entity(sim, team);
        for lane_i in 0..3 {
            let prev = rt.lane_siege_id[team][lane_i];
            if prev != usize::MAX && sim.get_entity(prev).is_some_and(|e| e.is_alive()) {
                continue;
            }
            let enemy_hg_broken = (rt.hg_alive_mask[enemy] & (1 << lane_i)) == 0;
            let (name, base_hp, atk, def, range, dur) = if enemy_hg_broken {
                (
                    if team == 0 { "kg_super_blue" } else { "kg_super_red" },
                    850 + mins * 75,
                    65 + mins * 7,
                    15,
                    28_000,
                    60 * 50,
                )
            } else if is_cannon {
                (
                    if team == 0 { "kg_cannon_blue" } else { "kg_cannon_red" },
                    700 + mins * 60,
                    58 + mins * 6,
                    12,
                    46_000,
                    60 * 45,
                )
            } else {
                (
                    if team == 0 { "kg_ballista_blue" } else { "kg_ballista_red" },
                    550 + mins * 50,
                    45 + mins * 5,
                    10,
                    44_000,
                    60 * 45,
                )
            };
            let hp = (base_hp * rt.cfg.tuning.minion_hp_pct as usize) / 100;
            let st = StatV1 {
                attack: atk,
                hp,
                defence: def,
                magic_resistance: 10,
                move_speed: 850,
                ..Default::default()
            };
            let ua = UnitAttackV1 {
                attack_ratio: 100, attack: 0, range, cooltime: 48, duration: 24,
                start_timing: 14, cancelable: false, attack_type: AttackTypeV1::BaseAttack.code(),
            };
            let (x, y) = spawns[lane_i];
            if let Some(eid) = sim.spawn_unit(name, anchor, team, x, y, dur, &st, &ua) {
                rt.lane_siege_id[team][lane_i] = eid;
            }
        }
    }
}

// ==================== SNAPSHOT SYNC & HELPERS ====================

fn sync_bus_state(rt: &MatchRuntime, tick: usize, publish_render: bool) {
    // 1. Update THIS simulation's isolated per-sim AI objectives + shared champion snapshot (ZERO global lock!)
    if let Ok(mut b) = rt.bridge.inner.lock() {
        b.ai_obj.match_tick = tick;
        b.ai_obj.champs = rt.champs;
        b.ai_obj.champ_count = rt.champ_count;
        b.ai_obj.mid_hg_id = rt.mid_hg_id;
        b.ai_obj.mid_hg_alive = rt.mid_hg_alive;
        b.ai_obj.wolf_id = rt.wolf_id;
        b.ai_obj.bird_id = rt.bird_id;
        b.ai_obj.space_spirit_id = rt.space_spirit_id;
        b.ai_obj.red_falcon_id = rt.red_falcon_id;
        b.ai_obj.smite_targets = rt.scan.smite_targets;
        b.ai_obj.smite_target_count = rt.scan.smite_target_count;
        b.ai_obj.portal_unlocked = rt.portal_unlocked;
        b.ai_obj.portal_closed = rt.portal_closed;
        b.ai_obj.portal_cd_until = rt.portal_cd_until;
        b.ai_obj.heal_packs_ready = rt.heal_ready;
        for i in 0..10 {
            b.ai_obj.player_spell[i] = rt.player_spells[i].code();
            b.ai_obj.player_spell_ready_tick[i] = rt.player_spell_ready[i];
        }
        b.ai_obj.share_buff_active = rt.cfg.tactics.buff_handoff == BuffHandoff::ShareAfter10m
            && tick >= rt.cfg.sec_to_ticks(600);
    }

    // 2. Background sims NEVER touch the global HUD bus!
    if !publish_render {
        return;
    }

    let phase = if tick >= rt.cfg.sec_to_ticks(1200) {
        DragonPhase::Storm
    } else if tick >= rt.cfg.sec_to_ticks(600) {
        DragonPhase::Shadow
    } else if tick >= rt.cfg.sec_to_ticks(240) {
        DragonPhase::Normal
    } else {
        DragonPhase::Early
    };

    let n = (rt.champ_count as usize).min(10);
    let mut buff_vis = Vec::with_capacity(n);
    for c in &rt.champs[..n] {
        let cid = c.entity_id;
        let has_blue = rt.blue_buffs.iter().any(|bt| bt.entity_id == cid && bt.until_tick > tick);
        let has_red = rt.red_buffs.iter().any(|bt| bt.entity_id == cid && bt.until_tick > tick);
        let has_storm = (c.team as usize) < 2 && rt.storm_buff_until[c.team as usize] > tick;
        if has_blue || has_red || has_storm {
            buff_vis.push(BuffVisual { x: c.x, y: c.y, has_blue, has_red, has_storm });
        }
    }

    let channel_prog = if rt.portal_channeler != usize::MAX {
        (tick.saturating_sub(rt.portal_channel_start) as f32 / 180.0).clamp(0.0, 1.0)
    } else {
        0.0
    };

    let mut vis_arr = [VisionVisual { active: false, team: 0, x: 0, y: 0 }; 4];
    for i in 0..4 {
        vis_arr[i] = VisionVisual {
            active: rt.vision[i].active,
            team: rt.vision[i].team,
            x: rt.vision[i].pos.0,
            y: rt.vision[i].pos.1,
        };
    }

    if let Ok(mut b) = bus().lock() {
        let len = b.timeline.len();
        // Record every 12 ticks (5 Hz) up to 4000 snapshots (~13.3 min), then every 24 ticks (2.5 Hz)
        // up to 6000 snapshots (~26+ min) — <1.2 MB max, 100% locked to playback clock!
        let should_push = len < 6000 && (len < 4000 || tick % 24 == 0);
        if should_push {
            b.timeline.push(RenderSnapshot {
                tick,
                active: true,
                dragon_phase: phase,
                tyrant_alive: rt.tyrant_alive,
                tyrant_respawn_sec: (rt.tyrant_respawn.saturating_sub(tick) / 60) as u32,
                overlord_alive: rt.overlord_alive,
                overlord_respawn_sec: (rt.overlord_respawn.saturating_sub(tick) / 60) as u32,
                storm_active: phase == DragonPhase::Storm,
                tower_shield_active: tick < rt.cfg.sec_to_ticks(240),
                buff_visuals: buff_vis,
                heal_packs_ready: rt.heal_ready,
                portal: PortalVisual {
                    unlocked: rt.portal_unlocked,
                    closed: rt.portal_closed,
                    x: map_data::PRIMAL_PORTAL_POS.0,
                    y: map_data::PRIMAL_PORTAL_POS.1,
                    channel_progress: channel_prog,
                },
                vision_spirits: vis_arr,
                blue_buff_respawn: [
                    if rt.blue_camp_alive[0] { 0 } else { (rt.blue_camp_respawn[0].saturating_sub(tick) / 60) as u32 },
                    if rt.blue_camp_alive[1] { 0 } else { (rt.blue_camp_respawn[1].saturating_sub(tick) / 60) as u32 },
                ],
                red_buff_respawn: [
                    if rt.red_camp_alive[0] { 0 } else { (rt.red_camp_respawn[0].saturating_sub(tick) / 60) as u32 },
                    if rt.red_camp_alive[1] { 0 } else { (rt.red_camp_respawn[1].saturating_sub(tick) / 60) as u32 },
                ],
            });
        }
    }
}

fn find_team_anchor_entity(sim: &StableSim<'_>, team: usize) -> usize {
    for i in 0..sim.champion_count() {
        let cid = sim.champion_id_at(i);
        if let Some(e) = sim.get_entity(cid) {
            if e.team() == team {
                return cid;
            }
        }
    }
    for i in 0..sim.entity_count() {
        if let Some(e) = sim.entity_at(i) {
            if e.team() == team && e.kind() == Some(EntityKindV1::Nexus) {
                return e.id();
            }
        }
    }
    0
}

fn find_nearest_cached_champ(rt: &MatchRuntime, pos: (u64, u64), max_r: u64) -> Option<(usize, usize)> {
    let n = (rt.champ_count as usize).min(10);
    let r2 = max_r * max_r;
    let mut best: Option<(usize, usize, u64)> = None;
    for c in &rt.champs[..n] {
        let d2 = dist_sq_pos(c.x, c.y, pos.0, pos.1);
        if d2 <= r2 && best.map_or(true, |b| d2 < b.2) {
            best = Some((c.player_id as usize, c.entity_id, d2));
        }
    }
    best.map(|(s, id, _)| (s, id))
}

fn find_nearest_team_cached(rt: &MatchRuntime, pos: (u64, u64), max_r: u64) -> Option<(usize, usize)> {
    let n = (rt.champ_count as usize).min(10);
    let r2 = max_r * max_r;
    let mut best: Option<(usize, usize, u64)> = None;
    for c in &rt.champs[..n] {
        let d2 = dist_sq_pos(c.x, c.y, pos.0, pos.1);
        if d2 <= r2 && (c.team as usize) < 2 && best.map_or(true, |b| d2 < b.2) {
            best = Some((c.team as usize, c.player_id as usize, d2));
        }
    }
    best.map(|(team, slot, _)| (team, slot))
}

fn find_player_slot_by_team_lane(
    sim: &StableSim<'_>,
    team: usize,
    lane: LaneV1,
) -> Option<(usize, usize)> {
    for i in 0..sim.player_count().min(10) {
        if let Some(p) = sim.player_at(i) {
            if p.team() == team && p.lane() == Some(lane) {
                if let Some(c) = p.champion() {
                    return Some((i, c.id()));
                }
            }
        }
    }
    None
}

fn find_nearest_enemy_in_range(
    sim: &StableSim<'_>,
    my_team: usize,
    pos: (u64, u64),
    max_r: u64,
) -> Option<usize> {
    let r2 = max_r * max_r;
    let mut best: Option<(usize, u64)> = None;
    for i in 0..sim.entity_count() {
        if let Some(e) = sim.entity_at(i) {
            if e.is_alive() && e.team() != my_team && e.team() < 2 {
                let d2 = dist_sq_pos(e.pos().0, e.pos().1, pos.0, pos.1);
                if d2 <= r2 && best.map_or(true, |b| d2 < b.1) {
                    best = Some((e.id(), d2));
                }
            }
        }
    }
    best.map(|(id, _)| id)
}

fn reward_nearest_killer(sim: &mut StableSim<'_>, rt: &MatchRuntime, pos: (u64, u64), killer_gold: i64, team_gold: i64) {
    let n = (rt.champ_count as usize).min(10);
    let r2 = 180_000u64 * 180_000u64;
    let mut best: Option<(usize, usize, u64)> = None;
    for c in &rt.champs[..n] {
        let d2 = dist_sq_pos(c.x, c.y, pos.0, pos.1);
        if d2 <= r2 && best.map_or(true, |b| d2 < b.2) {
            best = Some((c.player_id as usize, c.team as usize, d2));
        }
    }
    if let Some((pid, team, _)) = best {
        sim.player_add_gold(pid, killer_gold);
        if team_gold > 0 && team < 2 {
            grant_team_gold(sim, team, team_gold);
        }
    }
}

fn grant_team_gold(sim: &mut StableSim<'_>, team: usize, gold: i64) {
    let mut pids = [0usize; 5];
    let mut len = 0usize;
    for i in 0..sim.player_count() {
        if let Some(p) = sim.player_at(i) {
            if p.team() == team && len < 5 {
                pids[len] = p.id();
                len += 1;
            }
        }
    }
    for &pid in &pids[..len] {
        sim.player_add_gold(pid, gold);
    }
}
