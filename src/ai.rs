//! King's Gorge `StablePlayerAi`: guarantees heroes genuinely fight, farm, contest objectives,
//! rotate through Primal Portal, pick up T1 Heal Packs, and cast all 10 Summoner Spells cleanly
//! — with ZERO per-tick champion FFI loops!
//!
//! Performance design:
//! - Idle players run staggered 5 Hz (`12`-tick) decision cadence (11/12 ticks exit in ~2 ns!).
//! - Reads all 10 champions' `(id, team, lane, level, x, y, hp, mhp, cc)` directly from the
//!   per-simulation `SimSlot::ai_obj.champs` snapshot captured ONCE by `mechanics.rs` — ZERO
//!   `sim.champion_count()` / `sim.get_entity()` / `sim.get_player()` loops per player!
//! - 8 of 10 Summoner Spells + PvP preemption + lower-map roam checks run 100% in L1 CPU cache
//!   with ZERO FFI calls into `StableSim`!

use std::sync::Arc;

use mod_api_stable::{
    InputKindV1, InputTargetV1, InputV1, LaneV1, StableAiContext, StableAiInit, StablePlayerAi,
};

use crate::config::{
    config_generation, load_global_config, AggressionLevel, KingsGorgeConfig, SummonerSpell,
};
use crate::map_data;
use crate::state::{
    get_sim_bridge, queue_spell_cast_in, sim_key, AiObjectives, ChampSnap, SimKey, SimSlot,
    SpellCastRequest,
};
use crate::summoner::dist_sq_pos;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum AiTask {
    None,
    AttackEntity { id: usize, x: u64, y: u64, kind: TaskKind },
    WalkToPoint { x: u64, y: u64, kind: TaskKind },
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum TaskKind {
    MidHighground,
    ExtraCamp,
    SpaceSpirit,
    RedFalcon,
    HealPack,
    PrimalPortal,
}

#[derive(Clone)]
pub struct KingsGorgePlayerAi {
    task: AiTask,
    task_start_tick: usize,
    task_cooldown_until: usize,
    last_check_tick: usize,
    last_check_pos: (u64, u64),
    last_seen_tick: usize,
    rethink_at_tick: usize,
    cached_input: Option<InputV1>,
    is_5v5: Option<bool>,
    cached_cfg_gen: u64,
    cached_cfg: KingsGorgeConfig,
    cached_sim_key: Option<SimKey>,
    cached_bridge: Option<Arc<SimSlot>>,
}

impl Default for KingsGorgePlayerAi {
    fn default() -> Self {
        Self {
            task: AiTask::None,
            task_start_tick: 0,
            task_cooldown_until: 0,
            last_check_tick: 0,
            last_check_pos: (0, 0),
            last_seen_tick: usize::MAX,
            rethink_at_tick: 0,
            cached_input: None,
            is_5v5: None,
            cached_cfg_gen: 0,
            cached_cfg: KingsGorgeConfig::default(),
            cached_sim_key: None,
            cached_bridge: None,
        }
    }
}

impl KingsGorgePlayerAi {
    #[inline]
    fn ensure_cfg(&mut self) {
        let g = config_generation();
        if self.cached_cfg_gen != g {
            self.cached_cfg = load_global_config();
            self.cached_cfg_gen = g;
        }
    }
}

impl StablePlayerAi for KingsGorgePlayerAi {
    fn clone_box(&self) -> Box<dyn StablePlayerAi> {
        Box::new(self.clone())
    }

    fn id(&self) -> String {
        "kings_gorge_ai".to_string()
    }

    fn priority(&self) -> i32 {
        15
    }

    fn matches(&self, _init: &StableAiInit) -> bool {
        true
    }

    fn think(
        &mut self,
        ctx: &mut StableAiContext<'_>,
        _base_input: Option<InputV1>,
    ) -> Option<InputV1> {
        let tick = ctx.tick();
        if tick < self.last_seen_tick {
            self.task = AiTask::None;
            self.task_start_tick = 0;
            self.task_cooldown_until = 0;
            self.last_check_tick = 0;
            self.rethink_at_tick = 0;
            self.cached_input = None;
            self.is_5v5 = None;
            self.cached_sim_key = None;
            self.cached_bridge = None;
        }
        self.last_seen_tick = tick;

        // Non-5v5 matches (1v1/3v3/DeathMatch) exit immediately!
        if self.is_5v5 == Some(false) {
            return None;
        }

        // ULTRA-FAST STAGGERED CADENCE:
        // - Idle: 5 Hz (`12` ticks -> 11/12 ticks exit in ~2 ns with ZERO FFI calls & ZERO locks!)
        // - Walking on task: reuse smooth `cached_input` for 6 ticks (10 Hz)
        // - Actively attacking in range: 20 Hz (3 ticks)
        if tick < self.rethink_at_tick {
            if self.task != AiTask::None {
                if let Some(inp) = self.cached_input {
                    // NEVER replay stale Action/Skill inputs across ticks; only smooth Move inputs if still valid!
                    if inp.kind == InputKindV1::Move.code() && ctx.is_valid_input(&inp) {
                        return Some(inp);
                    }
                }
            }
            return None;
        }
        self.think_active(ctx, tick)
    }
}

impl KingsGorgePlayerAi {
    fn think_active(&mut self, ctx: &mut StableAiContext<'_>, tick: usize) -> Option<InputV1> {

        let player_id = ctx.player_id();
        self.rethink_at_tick = tick + 12 - ((tick + player_id) % 12).min(11);
        self.ensure_cfg();

        // Resolve THIS match's isolated per-sim `SimSlot` ONCE per match (cached in `self.cached_bridge`!)
        if self.is_5v5.is_none() || self.cached_bridge.is_none() {
            let Some(sim) = ctx.sim() else { return None };
            if self.is_5v5.is_none() {
                let ok = sim.player_count() == 10;
                self.is_5v5 = Some(ok);
                if !ok {
                    return None;
                }
            }
            let key = sim_key(&sim);
            self.cached_sim_key = Some(key);
            self.cached_bridge = get_sim_bridge(key);
        }
        let Some(bridge) = self.cached_bridge.clone() else {
            return None;
        };
        let obj = match bridge.inner.lock() {
            Ok(b) => b.ai_obj,
            Err(_) => return None,
        };
        if obj.match_tick == 0 && tick > 180 {
            return None;
        }

        // Read self & ALL 9 other champions PURELY FROM L1 CACHE (`obj.champs`) — ZERO FFI CALLS!!
        let n = (obj.champ_count as usize).min(10);
        let Some(me) = obj.champs[..n].iter().find(|c| c.player_id as usize == player_id).copied() else {
            self.task = AiTask::None;
            self.cached_input = None;
            return None;
        };

        let team = me.team as usize;
        let lane = LaneV1::from_code(me.lane_code as u32);
        let (sx, sy) = (me.x, me.y);
        let hp_pct = if me.mhp > 0 { me.hp * 100 / me.mhp } else { 100 };

        let mut nearest_enemy_champ: Option<(usize, u64, u64, u64, usize, usize)> = None;
        let mut nearby_enemy_count = 0usize;
        let mut low_ally_pct = 100usize;
        for c in &obj.champs[..n] {
            let d2 = dist_sq_pos(sx, sy, c.x, c.y);
            if c.team != me.team {
                if d2 <= 130_000u64 * 130_000u64 {
                    nearby_enemy_count += 1;
                }
                if nearest_enemy_champ.map_or(true, |b| d2 < b.1) {
                    nearest_enemy_champ = Some((c.entity_id, d2, c.x, c.y, c.hp, c.mhp));
                }
            } else if c.entity_id != me.entity_id && d2 <= 125_000u64 * 125_000u64 && c.mhp > 0 {
                low_ally_pct = low_ally_pct.min(c.hp * 100 / c.mhp);
            }
        }

        // Evaluate Summoner Spell cast trigger (8/10 spells use ZERO FFI calls; Smite checks <=12 cached IDs!)
        if self.cached_cfg.summoner.enabled
            && player_id < 10
            && tick >= obj.player_spell_ready_tick[player_id]
        {
            let spell = SummonerSpell::from_u8(obj.player_spell[player_id]);
            evaluate_summoner_spell(
                ctx, &bridge, player_id, &me, hp_pct,
                nearest_enemy_champ, nearby_enemy_count, low_ally_pct, spell, &obj,
            );
        }

        // ------------------------------------------------------------------
        // ANTI-JANK SAFEGUARD 1: Hard CC or close PvP combat ALWAYS yields to native AI!
        // ------------------------------------------------------------------
        if me.cc > 0 {
            self.task = AiTask::None;
            self.cached_input = None;
            return None;
        }
        let enemy_in_pvp_range = nearest_enemy_champ
            .is_some_and(|(_, d2, _, _, _, _)| d2 <= 110_000u64 * 110_000u64);
        if enemy_in_pvp_range && nearby_enemy_count > 0 {
            if !matches!(self.task, AiTask::AttackEntity { kind: TaskKind::MidHighground, .. }) {
                self.task = AiTask::None;
                self.cached_input = None;
                return None;
            }
        }

        // ------------------------------------------------------------------
        // ANTI-JANK SAFEGUARD 2: Anti-stuck displacement monitor (never freeze on a wall!)
        // ------------------------------------------------------------------
        if self.task != AiTask::None {
            if tick.saturating_sub(self.last_check_tick) >= 48 {
                let moved_d2 = dist_sq_pos(sx, sy, self.last_check_pos.0, self.last_check_pos.1);
                let is_channeling_portal = matches!(
                    self.task,
                    AiTask::WalkToPoint { kind: TaskKind::PrimalPortal, .. }
                ) && dist_sq_pos(
                    sx,
                    sy,
                    map_data::PRIMAL_PORTAL_POS.0,
                    map_data::PRIMAL_PORTAL_POS.1,
                ) <= 45_000u64 * 45_000u64;
                let is_attacking = matches!(self.task, AiTask::AttackEntity { .. });
                if !is_channeling_portal && !is_attacking && moved_d2 < 3_500u64 * 3_500u64 {
                    self.task = AiTask::None;
                    self.cached_input = None;
                    self.task_cooldown_until = tick + 1200;
                    return None;
                }
                self.last_check_tick = tick;
                self.last_check_pos = (sx, sy);
            }
            if tick.saturating_sub(self.task_start_tick) > 840 {
                self.task = AiTask::None;
                self.cached_input = None;
                self.task_cooldown_until = tick + 600;
                return None;
            }
        }

        // ------------------------------------------------------------------
        // ANTI-JANK SAFEGUARD 3: Late-game Buff Handoff (share Blue to Mid / Red to Bot)
        // ------------------------------------------------------------------
        if obj.share_buff_active && lane == Some(LaneV1::Jungle) {
            let my_blue = if team == 0 { map_data::BLUE_BUFF_BLUE } else { map_data::BLUE_BUFF_RED };
            let my_red = if team == 0 { map_data::RED_BUFF_BLUE } else { map_data::RED_BUFF_RED };
            let near_blue = dist_sq_pos(sx, sy, my_blue.0, my_blue.1) <= 75_000u64 * 75_000u64;
            let near_red = dist_sq_pos(sx, sy, my_red.0, my_red.1) <= 75_000u64 * 75_000u64;
            if near_blue
                && has_nearby_lane_ally_cached(&obj.champs[..n], me.team, LaneV1::Mid, my_blue, 140_000)
                && ctx.sim().is_some_and(|s| has_low_hp_camp_near(&s, &obj, my_blue, 35))
            {
                let away = map_data::next_waypoint(sx, sy, map_data::OVERLORD_POS.0, map_data::OVERLORD_POS.1);
                let inp = InputV1::move_to(away.0, away.1);
                if ctx.is_valid_input(&inp) {
                    self.cached_input = Some(inp);
                    self.rethink_at_tick = tick + 6;
                    return Some(inp);
                }
            }
            if near_red
                && has_nearby_lane_ally_cached(&obj.champs[..n], me.team, LaneV1::Bottom, my_red, 140_000)
                && ctx.sim().is_some_and(|s| has_low_hp_camp_near(&s, &obj, my_red, 35))
            {
                let away = map_data::next_waypoint(sx, sy, map_data::TYRANT_POS.0, map_data::TYRANT_POS.1);
                let inp = InputV1::move_to(away.0, away.1);
                if ctx.is_valid_input(&inp) {
                    self.cached_input = Some(inp);
                    self.rethink_at_tick = tick + 6;
                    return Some(inp);
                }
            }
        }

        // ------------------------------------------------------------------
        // TASK SELECTION (only when idle & off cooldown!)
        // ------------------------------------------------------------------
        if self.task == AiTask::None && tick >= self.task_cooldown_until {
            self.task = pick_best_task(
                ctx, &self.cached_cfg, &obj, &obj.champs[..n], team, lane, (sx, sy), hp_pct, tick,
            );
            if self.task != AiTask::None {
                self.task_start_tick = tick;
                self.last_check_tick = tick;
                self.last_check_pos = (sx, sy);
            }
        }

        // ------------------------------------------------------------------
        // TASK EXECUTION (Verified `is_valid_input` combat + baked `next_waypoint` pathing!)
        // ------------------------------------------------------------------
        let mut in_combat_range = false;
        let out = match self.task {
            AiTask::None => None,
            AiTask::WalkToPoint { x, y, kind } => {
                let still_valid = match kind {
                    TaskKind::HealPack => hp_pct < 85 && is_any_ally_heal_ready(&obj, team, (x, y)),
                    TaskKind::PrimalPortal => {
                        obj.portal_unlocked && !obj.portal_closed && tick >= obj.portal_cd_until && hp_pct >= 45
                    }
                    _ => false,
                };
                if !still_valid {
                    self.task = AiTask::None;
                    None
                } else {
                    let d2 = dist_sq_pos(sx, sy, x, y);
                    let target_pt = if d2 <= 22_000u64 * 22_000u64 {
                        (x, y)
                    } else {
                        map_data::next_waypoint(sx, sy, x, y)
                    };
                    let mv = InputV1::move_to(target_pt.0, target_pt.1);
                    if ctx.is_valid_input(&mv) {
                        Some(mv)
                    } else {
                        let direct = InputV1::move_to(x, y);
                        ctx.is_valid_input(&direct).then_some(direct)
                    }
                }
            }
            AiTask::AttackEntity { id, x, y, kind } => {
                if hp_pct < 28 && kind != TaskKind::MidHighground {
                    self.task = AiTask::None;
                    self.task_cooldown_until = tick + 900;
                    None
                } else {
                    let live_pos = ctx.sim().and_then(|sim| match sim.get_entity(id) {
                        Some(t) if t.is_alive() => Some(t.pos()),
                        _ => None,
                    });
                    let Some((tx, ty)) = live_pos else {
                        self.task = AiTask::None;
                        self.cached_input = None;
                        return None;
                    };
                    let _ = (x, y);

                    let d2 = dist_sq_pos(sx, sy, tx, ty);
                    let mut chosen = None;
                    if d2 <= 135_000u64 * 135_000u64 {
                        in_combat_range = true;
                        // Use ONLY validated basic Attack on custom units (never force Skill/Skill2 with guessed
                        // InputTargetV1 variants, which can panic champion-specific skill handlers!).
                        let atk = InputV1::action(InputKindV1::Attack, InputTargetV1::target(id));
                        if ctx.is_valid_input(&atk) {
                            chosen = Some(atk);
                        }
                    }
                    chosen.or_else(|| {
                        if in_combat_range && d2 <= 45_000u64 * 45_000u64 {
                            // Already in melee/attack range while auto-attack is on swing CD: yield cleanly to native AI
                            return None;
                        }
                        let wp = map_data::next_waypoint(sx, sy, tx, ty);
                        let mv = InputV1::move_to(wp.0, wp.1);
                        if ctx.is_valid_input(&mv) {
                            Some(mv)
                        } else {
                            let direct = InputV1::move_to(tx, ty);
                            ctx.is_valid_input(&direct).then_some(direct)
                        }
                    })
                }
            }
        };

        self.rethink_at_tick = if self.task == AiTask::None {
            tick + 12
        } else if in_combat_range {
            tick + 3
        } else {
            tick + 6
        };
        // Cache ONLY validated Move inputs; never cache Attack/Skill actions across ticks!
        self.cached_input = out.filter(|i| i.kind == InputKindV1::Move.code());
        out
    }
}

#[allow(clippy::too_many_arguments)]
fn pick_best_task(
    ctx: &mut StableAiContext<'_>,
    cfg: &KingsGorgeConfig,
    obj: &AiObjectives,
    champs: &[ChampSnap],
    team: usize,
    lane: Option<LaneV1>,
    (sx, sy): (u64, u64),
    hp_pct: usize,
    tick: usize,
) -> AiTask {
    let enemy_team = 1 - team;

    // 1. Mid Highground Tower focus
    if obj.mid_hg_alive[enemy_team] && obj.mid_hg_id[enemy_team] != usize::MAX && hp_pct >= 35 {
        let hg_pos = if enemy_team == 0 { map_data::MID_HG_BLUE } else { map_data::MID_HG_RED };
        if dist_sq_pos(sx, sy, hg_pos.0, hg_pos.1) <= 135_000u64 * 135_000u64 {
            return AiTask::AttackEntity {
                id: obj.mid_hg_id[enemy_team],
                x: hg_pos.0,
                y: hg_pos.1,
                kind: TaskKind::MidHighground,
            };
        }
    }

    // 2. T1 Heal Pack pickup when hurt (25%..72% HP)
    if cfg.rules.tower_rules_and_heal && (25..=72).contains(&hp_pct) {
        let packs = if team == 0 { &map_data::HEAL_PACKS_BLUE } else { &map_data::HEAL_PACKS_RED };
        let base_idx = team * 3;
        for i in 0..3 {
            if obj.heal_packs_ready[base_idx + i] {
                let (hx, hy) = packs[i];
                if dist_sq_pos(sx, sy, hx, hy) <= 155_000u64 * 155_000u64 {
                    return AiTask::WalkToPoint { x: hx, y: hy, kind: TaskKind::HealPack };
                }
            }
        }
    }

    // 3. Jungler 6-Camp Clear: Wolf & Single Bird (烈雉; 3-Boar/三猪 is farmed natively as `bee_monster`!)
    if lane == Some(LaneV1::Jungle) && hp_pct >= 42 {
        let candidates = [
            (obj.wolf_id[team], if team == 0 { map_data::WOLF_BLUE } else { map_data::WOLF_RED }),
            (obj.bird_id[team], if team == 0 { map_data::BIRD_BLUE } else { map_data::BIRD_RED }),
        ];
        let mut best: Option<(usize, u64, u64, u64)> = None;
        for (eid, (cx, cy)) in candidates {
            if eid == usize::MAX {
                continue;
            }
            let d2 = dist_sq_pos(sx, sy, cx, cy);
            if d2 > 210_000u64 * 210_000u64 {
                continue;
            }
            let hostile = ctx
                .sim()
                .is_some_and(|s| s.get_entity(eid).is_some_and(|e| e.is_alive() && e.team() != team));
            if hostile && best.map_or(true, |b| d2 < b.1) {
                best = Some((eid, d2, cx, cy));
            }
        }
        if let Some((eid, _, cx, cy)) = best {
            return AiTask::AttackEntity { id: eid, x: cx, y: cy, kind: TaskKind::ExtraCamp };
        }
    }

    // 4. Clash Lane Space Spirit & Primal Portal Rotation
    if cfg.rules.portal_and_spirit && (lane == Some(LaneV1::Top) || lane == Some(LaneV1::Jungle)) && hp_pct >= 48 {
        let contest_range: u64 = match cfg.tactics.river_contest {
            AggressionLevel::Low => 140_000,
            AggressionLevel::Balanced => 220_000,
            AggressionLevel::High => 310_000,
        };
        if obj.space_spirit_id != usize::MAX {
            let (px, py) = map_data::SPACE_SPIRIT_POS;
            if dist_sq_pos(sx, sy, px, py) <= contest_range * contest_range
                && ctx.sim().is_some_and(|s| {
                    s.get_entity(obj.space_spirit_id)
                        .is_some_and(|e| e.is_alive() && e.team() != team)
                })
            {
                return AiTask::AttackEntity {
                    id: obj.space_spirit_id,
                    x: px,
                    y: py,
                    kind: TaskKind::SpaceSpirit,
                };
            }
        }
        if lane == Some(LaneV1::Top) && obj.portal_unlocked && !obj.portal_closed && tick >= obj.portal_cd_until {
            let portal_range: u64 = match cfg.tactics.portal_aggression {
                AggressionLevel::Low => 110_000,
                AggressionLevel::Balanced => 210_000,
                AggressionLevel::High => 320_000,
            };
            let (px, py) = map_data::PRIMAL_PORTAL_POS;
            if dist_sq_pos(sx, sy, px, py) <= portal_range * portal_range {
                let want_roam = cfg.tactics.portal_aggression == AggressionLevel::High
                    || has_lower_map_action_cached(champs, team as u8);
                if want_roam {
                    return AiTask::WalkToPoint { x: px, y: py, kind: TaskKind::PrimalPortal };
                }
            }
        }
    }

    // 5. Farm Lane Red Falcon contest
    if cfg.rules.red_falcon
        && matches!(lane, Some(LaneV1::Bottom) | Some(LaneV1::Support) | Some(LaneV1::Jungle))
        && hp_pct >= 48
        && obj.red_falcon_id != usize::MAX
    {
        let contest_range: u64 = match cfg.tactics.river_contest {
            AggressionLevel::Low => 140_000,
            AggressionLevel::Balanced => 220_000,
            AggressionLevel::High => 300_000,
        };
        let (fx, fy) = map_data::RED_FALCON_POS;
        if dist_sq_pos(sx, sy, fx, fy) <= contest_range * contest_range
            && ctx.sim().is_some_and(|s| {
                s.get_entity(obj.red_falcon_id)
                    .is_some_and(|e| e.is_alive() && e.team() != team)
            })
        {
            return AiTask::AttackEntity {
                id: obj.red_falcon_id,
                x: fx,
                y: fy,
                kind: TaskKind::RedFalcon,
            };
        }
    }

    AiTask::None
}

#[allow(clippy::too_many_arguments)]
fn evaluate_summoner_spell(
    ctx: &mut StableAiContext<'_>,
    bridge: &SimSlot,
    player_id: usize,
    me: &ChampSnap,
    hp_pct: usize,
    nearest_enemy: Option<(usize, u64, u64, u64, usize, usize)>,
    nearby_enemy_cnt: usize,
    low_ally_pct: usize,
    spell: SummonerSpell,
    obj: &AiObjectives,
) {
    let caster_entity = me.entity_id;
    let team = me.team as usize;
    let (sx, sy) = (me.x, me.y);

    match spell {
        SummonerSpell::Smite => {
            let smite_dmg = 850 + (me.level.max(1) as usize) * 125;
            let count = (obj.smite_target_count as usize).min(obj.smite_targets.len());
            if count > 0 {
                if let Some(sim) = ctx.sim() {
                    for &eid in &obj.smite_targets[..count] {
                        if eid == usize::MAX {
                            continue;
                        }
                        if let Some(e) = sim.get_entity(eid) {
                            if !e.is_alive() || e.team() == team {
                                continue;
                            }
                            let (ex, ey) = e.pos();
                            if dist_sq_pos(sx, sy, ex, ey) <= 115_000u64 * 115_000u64 {
                                let (ehp, _) = e.hp();
                                if ehp > 0 && ehp <= smite_dmg {
                                    queue_spell_cast_in(
                                        bridge,
                                        SpellCastRequest {
                                            player_id, caster_entity, spell,
                                            target_entity: Some(eid), target_pos: (ex, ey),
                                        },
                                    );
                                    return;
                                }
                            }
                        }
                    }
                }
            }
            if let Some((eid, d2, ex, ey, ehp, emhp)) = nearest_enemy {
                if d2 <= 95_000u64 * 95_000u64 && emhp > 0 && ehp * 100 / emhp <= 38 {
                    queue_spell_cast_in(
                        bridge,
                        SpellCastRequest {
                            player_id, caster_entity, spell,
                            target_entity: Some(eid), target_pos: (ex, ey),
                        },
                    );
                }
            }
        }
        SummonerSpell::Flash => {
            if let Some((_, d2, ex, ey, ehp, emhp)) = nearest_enemy {
                if hp_pct <= 22 && d2 <= 95_000u64 * 95_000u64 {
                    let home = if team == 0 { map_data::FOUNTAIN_BLUE } else { map_data::FOUNTAIN_RED };
                    queue_spell_cast_in(
                        bridge,
                        SpellCastRequest {
                            player_id, caster_entity, spell,
                            target_entity: None, target_pos: home,
                        },
                    );
                } else if hp_pct >= 55
                    && emhp > 0
                    && ehp * 100 / emhp <= 20
                    && d2 > 65_000u64 * 65_000u64
                    && d2 <= 165_000u64 * 165_000u64
                {
                    queue_spell_cast_in(
                        bridge,
                        SpellCastRequest {
                            player_id, caster_entity, spell,
                            target_entity: None, target_pos: (ex, ey),
                        },
                    );
                }
            }
        }
        SummonerSpell::Execute => {
            if let Some((eid, d2, ex, ey, ehp, emhp)) = nearest_enemy {
                if d2 <= 82_000u64 * 82_000u64 && emhp > 0 {
                    let missing = emhp.saturating_sub(ehp);
                    let est = 90 + (missing * 16) / 100;
                    if ehp <= est + 40 {
                        queue_spell_cast_in(
                            bridge,
                            SpellCastRequest {
                                player_id, caster_entity, spell,
                                target_entity: Some(eid), target_pos: (ex, ey),
                            },
                        );
                    }
                }
            }
        }
        SummonerSpell::Purify => {
            if me.cc > 0 && (hp_pct <= 75 || nearby_enemy_cnt >= 1) {
                queue_spell_cast_in(
                    bridge,
                    SpellCastRequest {
                        player_id, caster_entity, spell,
                        target_entity: None, target_pos: (sx, sy),
                    },
                );
            }
        }
        SummonerSpell::Heal => {
            if (hp_pct <= 34 && nearby_enemy_cnt >= 1) || (low_ally_pct <= 32 && nearby_enemy_cnt >= 1) {
                queue_spell_cast_in(
                    bridge,
                    SpellCastRequest {
                        player_id, caster_entity, spell,
                        target_entity: None, target_pos: (sx, sy),
                    },
                );
            }
        }
        SummonerSpell::Weaken => {
            if nearby_enemy_cnt >= 2 || (nearby_enemy_cnt >= 1 && hp_pct <= 52) {
                queue_spell_cast_in(
                    bridge,
                    SpellCastRequest {
                        player_id, caster_entity, spell,
                        target_entity: None, target_pos: (sx, sy),
                    },
                );
            }
        }
        SummonerSpell::Frenzy => {
            if nearby_enemy_cnt >= 1 && hp_pct <= 82 && hp_pct >= 22 {
                queue_spell_cast_in(
                    bridge,
                    SpellCastRequest {
                        player_id, caster_entity, spell,
                        target_entity: None, target_pos: (sx, sy),
                    },
                );
            }
        }
        SummonerSpell::Sprint => {
            if (hp_pct <= 32 && nearby_enemy_cnt >= 1) || (nearby_enemy_cnt >= 2 && hp_pct >= 55) {
                queue_spell_cast_in(
                    bridge,
                    SpellCastRequest {
                        player_id, caster_entity, spell,
                        target_entity: None, target_pos: (sx, sy),
                    },
                );
            }
        }
        SummonerSpell::Disrupt => {
            if nearby_enemy_cnt >= 1 {
                if let Some(sim) = ctx.sim() {
                    let tc = sim.tower_count();
                    for i in 0..tc {
                        let tid = sim.tower_id_at(i);
                        if let Some(t) = sim.get_entity(tid) {
                            if t.is_alive() && dist_sq_pos(sx, sy, t.pos().0, t.pos().1) <= 155_000u64 * 155_000u64 {
                                queue_spell_cast_in(
                                    bridge,
                                    SpellCastRequest {
                                        player_id, caster_entity, spell,
                                        target_entity: Some(tid), target_pos: t.pos(),
                                    },
                                );
                                return;
                            }
                        }
                    }
                }
            }
        }
        SummonerSpell::Stun => {
            if let Some((eid, d2, ex, ey, _, _)) = nearest_enemy {
                if d2 <= 80_000u64 * 80_000u64 && (nearby_enemy_cnt >= 2 || hp_pct <= 60) {
                    queue_spell_cast_in(
                        bridge,
                        SpellCastRequest {
                            player_id, caster_entity, spell,
                            target_entity: Some(eid), target_pos: (ex, ey),
                        },
                    );
                }
            }
        }
    }
}

#[inline]
fn is_any_ally_heal_ready(obj: &AiObjectives, team: usize, (hx, hy): (u64, u64)) -> bool {
    let packs = if team == 0 { &map_data::HEAL_PACKS_BLUE } else { &map_data::HEAL_PACKS_RED };
    for i in 0..3 {
        if packs[i] == (hx, hy) {
            return obj.heal_packs_ready[team * 3 + i];
        }
    }
    false
}

#[inline]
fn has_lower_map_action_cached(champs: &[ChampSnap], team: u8) -> bool {
    let mut enemies_bot = 0usize;
    for c in champs {
        if c.team != team && c.x + c.y >= 1_050_000 {
            enemies_bot += 1;
        }
    }
    enemies_bot >= 2
}

#[inline]
fn has_nearby_lane_ally_cached(
    champs: &[ChampSnap],
    team: u8,
    want_lane: LaneV1,
    center: (u64, u64),
    radius: u64,
) -> bool {
    let r2 = radius * radius;
    let code = want_lane.code() as u8;
    champs.iter().any(|c| {
        c.team == team && c.lane_code == code && dist_sq_pos(c.x, c.y, center.0, center.1) <= r2
    })
}

/// O(1) buff-camp HP check using pre-cached `obj.smite_targets` (NEVER scans all entities!).
fn has_low_hp_camp_near(
    sim: &mod_api_stable::StableSim<'_>,
    obj: &AiObjectives,
    center: (u64, u64),
    max_pct: usize,
) -> bool {
    let r2 = 65_000u64 * 65_000u64;
    let count = (obj.smite_target_count as usize).min(obj.smite_targets.len());
    for &eid in &obj.smite_targets[..count] {
        if eid == usize::MAX {
            continue;
        }
        if let Some(e) = sim.get_entity(eid) {
            if e.is_alive()
                && e.kind() == Some(mod_api_stable::EntityKindV1::Jungle)
                && dist_sq_pos(e.pos().0, e.pos().1, center.0, center.1) <= r2
            {
                let (hp, mhp) = e.hp();
                if mhp > 0 && hp * 100 / mhp <= max_pct {
                    return true;
                }
            }
        }
    }
    false
}
