//! King's Gorge `StablePlayerAi`: guarantees heroes genuinely fight, farm, contest objectives,
//! rotate through Primal Portal, pick up T1 Heal Packs, and cast all 10 Summoner Spells cleanly
//! — with zero wall-stuck jitter and strict PvP/survival preemption.

use mod_api_stable::{
    InputKindV1, InputTargetV1, InputV1, LaneV1, StableAiContext, StableAiInit, StablePlayerAi,
};

use crate::config::{load_global_config, AggressionLevel, KingsGorgeConfig, SummonerSpell};
use crate::map_data;
use crate::state::{bus, queue_spell_cast, AiObjectives, SpellCastRequest};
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
}

impl Default for KingsGorgePlayerAi {
    fn default() -> Self {
        Self {
            task: AiTask::None,
            task_start_tick: 0,
            task_cooldown_until: 0,
            last_check_tick: 0,
            last_check_pos: (0, 0),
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
        let team = ctx.team();
        let lane = ctx.lane();
        let player_id = ctx.player_id();
        let hp_pct = ctx.hp_ratio_percent().unwrap_or(100);

        let cfg = load_global_config();
        let obj = match bus().lock() {
            Ok(b) => b.ai_obj,
            Err(_) => return None,
        };
        // Only engage in active 5v5 King's Gorge matches (match_hook updates match_tick)
        if obj.match_tick == 0 && tick > 180 {
            return None;
        }

        // Gather self entity & nearby combat awareness from read-only sim view
        let (self_id, sx, sy, self_cc, self_hp, self_max_hp, nearest_enemy_champ, nearby_enemy_count, nearest_low_ally) = {
            let Some(sim) = ctx.sim() else { return None };
            // Only operate on 5v5 (10 players)
            if sim.player_count() != 10 {
                return None;
            }
            let Some(pl) = sim.get_player(player_id) else { return None };
            let Some(me) = pl.champion() else { return None };
            if !me.is_alive() {
                self.task = AiTask::None;
                return None;
            }
            let sid = me.id();
            let (x, y) = me.pos();
            let cc = me.cc_count();
            let (hp, mhp) = me.hp();

            let mut best_enemy: Option<(usize, u64, u64, u64, usize, usize)> = None;
            let mut enemy_cnt = 0usize;
            let mut low_ally_pct = 100usize;
            let c_cnt = sim.champion_count();
            for i in 0..c_cnt {
                let cid = sim.champion_id_at(i);
                if let Some(e) = sim.get_entity(cid) {
                    if !e.is_alive() { continue; }
                    let (ex, ey) = e.pos();
                    let d2 = dist_sq_pos(x, y, ex, ey);
                    if e.team() != team {
                        if d2 <= 130_000u64 * 130_000u64 {
                            enemy_cnt += 1;
                        }
                        if best_enemy.map_or(true, |b| d2 < b.1) {
                            let (ehp, emhp) = e.hp();
                            best_enemy = Some((cid, d2, ex, ey, ehp, emhp));
                        }
                    } else if cid != sid && d2 <= 125_000u64 * 125_000u64 {
                        let (ahp, amhp) = e.hp();
                        if amhp > 0 {
                            low_ally_pct = low_ally_pct.min(ahp * 100 / amhp);
                        }
                    }
                }
            }

            // Evaluate Summoner Spell cast trigger (queues request executed immediately in mechanics::on_match_tick!)
            if cfg.summoner.enabled && player_id < 10 && tick >= obj.player_spell_ready_tick[player_id] {
                let spell = SummonerSpell::from_u8(obj.player_spell[player_id]);
                evaluate_summoner_spell(
                    &sim, tick, player_id, sid, team, (x, y), hp, mhp, cc,
                    best_enemy, enemy_cnt, low_ally_pct, spell, &obj,
                );
            }

            (sid, x, y, cc, hp, mhp, best_enemy, enemy_cnt, low_ally_pct)
        };
        let _ = (self_id, self_hp, self_max_hp, nearest_low_ally);

        // ------------------------------------------------------------------
        // ANTI-JANK SAFEGUARD 1: Hard CC or close PvP combat ALWAYS yields to native AI!
        // ------------------------------------------------------------------
        if self_cc > 0 {
            self.task = AiTask::None;
            return None;
        }
        let enemy_in_pvp_range = nearest_enemy_champ
            .is_some_and(|(_, d2, _, _, _, _)| d2 <= 110_000u64 * 110_000u64);
        if enemy_in_pvp_range && nearby_enemy_count > 0 {
            // Only keep Mid Highground focus if very close to tower; otherwise fight the enemy hero natively!
            if !matches!(self.task, AiTask::AttackEntity { kind: TaskKind::MidHighground, .. }) {
                self.task = AiTask::None;
                return None;
            }
        }

        // ------------------------------------------------------------------
        // ANTI-JANK SAFEGUARD 2: Anti-stuck displacement monitor (never freeze on a wall!)
        // ------------------------------------------------------------------
        if self.task != AiTask::None {
            if tick.saturating_sub(self.last_check_tick) >= 48 {
                let moved_d2 = dist_sq_pos(sx, sy, self.last_check_pos.0, self.last_check_pos.1);
                let is_channeling_portal = matches!(self.task, AiTask::WalkToPoint { kind: TaskKind::PrimalPortal, .. })
                    && dist_sq_pos(sx, sy, map_data::PRIMAL_PORTAL_POS.0, map_data::PRIMAL_PORTAL_POS.1) <= 45_000u64 * 45_000u64;
                let is_attacking = matches!(self.task, AiTask::AttackEntity { .. });
                if !is_channeling_portal && !is_attacking && moved_d2 < 3_500u64 * 3_500u64 {
                    // Stuck: abort task & cool down 20s
                    self.task = AiTask::None;
                    self.task_cooldown_until = tick + 1200;
                    return None;
                }
                self.last_check_tick = tick;
                self.last_check_pos = (sx, sy);
            }
            // Max single task duration cap (14s) so nobody tunnels forever
            if tick.saturating_sub(self.task_start_tick) > 840 {
                self.task = AiTask::None;
                self.task_cooldown_until = tick + 600;
                return None;
            }
        }

        // ------------------------------------------------------------------
        // ANTI-JANK SAFEGUARD 3: Late-game Buff Handoff (10m+ share Blue to Mid / Red to Bot)
        // ------------------------------------------------------------------
        if obj.share_buff_active && lane == Some(LaneV1::Jungle) {
            if let Some(sim) = ctx.sim() {
                let my_blue = if team == 0 { map_data::BLUE_BUFF_BLUE } else { map_data::BLUE_BUFF_RED };
                let my_red = if team == 0 { map_data::RED_BUFF_BLUE } else { map_data::RED_BUFF_RED };
                // If Jungler is right next to a low-HP allied buff camp and Mid/Bot ally is nearby, back off 1 step!
                if dist_sq_pos(sx, sy, my_blue.0, my_blue.1) <= 75_000u64 * 75_000u64
                    && has_nearby_lane_ally(&sim, team, LaneV1::Mid, my_blue, 140_000)
                    && has_low_hp_camp_near(&sim, my_blue, 35)
                {
                    let away = map_data::next_waypoint(sx, sy, map_data::OVERLORD_POS.0, map_data::OVERLORD_POS.1);
                    return Some(InputV1::move_to(away.0, away.1));
                }
                if dist_sq_pos(sx, sy, my_red.0, my_red.1) <= 75_000u64 * 75_000u64
                    && has_nearby_lane_ally(&sim, team, LaneV1::Bottom, my_red, 140_000)
                    && has_low_hp_camp_near(&sim, my_red, 35)
                {
                    let away = map_data::next_waypoint(sx, sy, map_data::TYRANT_POS.0, map_data::TYRANT_POS.1);
                    return Some(InputV1::move_to(away.0, away.1));
                }
            }
        }

        // ------------------------------------------------------------------
        // TASK SELECTION (only when idle & off cooldown; honors Hysteresis commit window!)
        // ------------------------------------------------------------------
        if self.task == AiTask::None && tick >= self.task_cooldown_until {
            self.task = pick_best_task(ctx, &cfg, &obj, team, lane, (sx, sy), hp_pct, tick);
            if self.task != AiTask::None {
                self.task_start_tick = tick;
                self.last_check_tick = tick;
                self.last_check_pos = (sx, sy);
            }
        }

        // ------------------------------------------------------------------
        // TASK EXECUTION (Verified `is_valid_input` combat + baked `next_waypoint` pathing!)
        // ------------------------------------------------------------------
        match self.task {
            AiTask::None => None,
            AiTask::WalkToPoint { x, y, kind } => {
                // Re-validate task is still active
                let still_valid = match kind {
                    TaskKind::HealPack => hp_pct < 85 && is_any_ally_heal_ready(&obj, team, (x, y)),
                    TaskKind::PrimalPortal => {
                        obj.portal_unlocked && !obj.portal_closed && tick >= obj.portal_cd_until && hp_pct >= 45
                    }
                    _ => false,
                };
                if !still_valid {
                    self.task = AiTask::None;
                    return None;
                }
                let d2 = dist_sq_pos(sx, sy, x, y);
                if d2 <= 22_000u64 * 22_000u64 {
                    // Hold steady on portal/pack center
                    return Some(InputV1::move_to(x, y));
                }
                let wp = map_data::next_waypoint(sx, sy, x, y);
                Some(InputV1::move_to(wp.0, wp.1))
            }
            AiTask::AttackEntity { id, x, y, kind } => {
                if hp_pct < 28 && kind != TaskKind::MidHighground {
                    self.task = AiTask::None;
                    self.task_cooldown_until = tick + 900;
                    return None;
                }
                // Check target still alive & grab live coordinates
                let live_pos = {
                    let Some(sim) = ctx.sim() else { return None };
                    match sim.get_entity(id) {
                        Some(t) if t.is_alive() => Some(t.pos()),
                        _ => None,
                    }
                };
                let Some((tx, ty)) = live_pos else {
                    self.task = AiTask::None;
                    return None;
                };
                let _ = (x, y);

                // Verified combat loop: try Skill -> Skill2 -> BaseAttack ONLY when engine confirms `is_valid_input`!
                let target_ref = InputTargetV1::target(id);
                let pos_ref = InputTargetV1::pos(tx, ty);
                for candidate in [
                    InputV1::action(InputKindV1::Skill, target_ref),
                    InputV1::action(InputKindV1::Skill2, target_ref),
                    InputV1::action(InputKindV1::Attack, target_ref),
                    InputV1::action(InputKindV1::Skill, pos_ref),
                    InputV1::action(InputKindV1::Skill2, pos_ref),
                ] {
                    if ctx.is_valid_input(&candidate) {
                        return Some(candidate);
                    }
                }

                // Out of attack/skill range: walk cleanly via baked 30x30 shortest-path grid!
                let wp = map_data::next_waypoint(sx, sy, tx, ty);
                Some(InputV1::move_to(wp.0, wp.1))
            }
        }
    }
}

fn pick_best_task(
    ctx: &mut StableAiContext<'_>,
    cfg: &KingsGorgeConfig,
    obj: &AiObjectives,
    team: usize,
    lane: Option<LaneV1>,
    (sx, sy): (u64, u64),
    hp_pct: usize,
    tick: usize,
) -> AiTask {
    let enemy_team = 1 - team;

    // 1. Mid Highground Tower focus: if hero is pushing Mid near living enemy Mid Highground Tower, engage it!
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

    // 2. T1 Heal Pack pickup when hurt (25%..72% HP) and close to own lane's ready heal pack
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

    // 3. Jungler 6-Camp Clear: Wolf & Boar (ensures ALL 6 jungle camps are actively farmed!)
    if lane == Some(LaneV1::Jungle) && hp_pct >= 42 {
        let candidates = [
            (obj.wolf_id[team], if team == 0 { map_data::WOLF_BLUE } else { map_data::WOLF_RED }),
            (obj.boar_id[team], if team == 0 { map_data::BOAR_BLUE } else { map_data::BOAR_RED }),
        ];
        let mut best: Option<(usize, u64, u64, u64)> = None;
        for (eid, (cx, cy)) in candidates {
            if eid == usize::MAX { continue; }
            let hostile = ctx.sim().is_some_and(|s| s.get_entity(eid).is_some_and(|e| e.is_alive() && e.team() != team));
            if !hostile { continue; }
            let d2 = dist_sq_pos(sx, sy, cx, cy);
            if d2 <= 210_000u64 * 210_000u64 && best.map_or(true, |b| d2 < b.1) {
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
        if obj.space_spirit_id != usize::MAX
            && ctx.sim().is_some_and(|s| {
                s.get_entity(obj.space_spirit_id)
                    .is_some_and(|e| e.is_alive() && e.team() != team)
            })
        {
            let (px, py) = map_data::SPACE_SPIRIT_POS;
            if dist_sq_pos(sx, sy, px, py) <= contest_range * contest_range {
                return AiTask::AttackEntity {
                    id: obj.space_spirit_id,
                    x: px,
                    y: py,
                    kind: TaskKind::SpaceSpirit,
                };
            }
        }
        // Primal Portal rotation for Top laner when unlocked!
        if lane == Some(LaneV1::Top) && obj.portal_unlocked && !obj.portal_closed && tick >= obj.portal_cd_until {
            let portal_range: u64 = match cfg.tactics.portal_aggression {
                AggressionLevel::Low => 110_000,
                AggressionLevel::Balanced => 210_000,
                AggressionLevel::High => 320_000,
            };
            let (px, py) = map_data::PRIMAL_PORTAL_POS;
            if dist_sq_pos(sx, sy, px, py) <= portal_range * portal_range {
                // Only take portal if a skirmish or Bot/Tyrant pressure is happening in the lower half!
                let want_roam = ctx.sim().is_some_and(|sim| has_lower_map_action(&sim, team));
                if want_roam || cfg.tactics.portal_aggression == AggressionLevel::High {
                    return AiTask::WalkToPoint { x: px, y: py, kind: TaskKind::PrimalPortal };
                }
            }
        }
    }

    // 5. Farm Lane Red Falcon contest (Bot / Support / Jungle)
    if cfg.rules.red_falcon
        && matches!(lane, Some(LaneV1::Bottom) | Some(LaneV1::Support) | Some(LaneV1::Jungle))
        && hp_pct >= 48
        && obj.red_falcon_id != usize::MAX
        && ctx.sim().is_some_and(|s| {
            s.get_entity(obj.red_falcon_id)
                .is_some_and(|e| e.is_alive() && e.team() != team)
        })
    {
        let contest_range: u64 = match cfg.tactics.river_contest {
            AggressionLevel::Low => 140_000,
            AggressionLevel::Balanced => 220_000,
            AggressionLevel::High => 300_000,
        };
        let (fx, fy) = map_data::RED_FALCON_POS;
        if dist_sq_pos(sx, sy, fx, fy) <= contest_range * contest_range {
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
    sim: &mod_api_stable::StableSim<'_>,
    _tick: usize,
    player_id: usize,
    caster_entity: usize,
    team: usize,
    (sx, sy): (u64, u64),
    hp: usize,
    max_hp: usize,
    cc_count: usize,
    nearest_enemy: Option<(usize, u64, u64, u64, usize, usize)>,
    nearby_enemy_cnt: usize,
    low_ally_pct: usize,
    spell: SummonerSpell,
    obj: &AiObjectives,
) {
    let hp_pct = if max_hp > 0 { hp * 100 / max_hp } else { 100 };
    let level = sim.get_entity(caster_entity).map_or(1, |e| e.level().max(1));

    match spell {
        SummonerSpell::Smite => {
            // Priority 1: Execute any nearby Jungle / Epic / Serpen / Space Spirit / Red Falcon within Smite threshold!
            let smite_dmg = 850 + level * 125;
            let e_cnt = sim.entity_count();
            for i in 0..e_cnt {
                if let Some(e) = sim.entity_at(i) {
                    if !e.is_alive() || e.team() == team { continue; }
                    let eid = e.id();
                    let is_custom_obj = eid == obj.space_spirit_id
                        || eid == obj.red_falcon_id
                        || eid == obj.wolf_id[0] || eid == obj.wolf_id[1]
                        || eid == obj.boar_id[0] || eid == obj.boar_id[1];
                    let is_monster = matches!(
                        e.kind(),
                        Some(mod_api_stable::EntityKindV1::Jungle)
                            | Some(mod_api_stable::EntityKindV1::Epic)
                            | Some(mod_api_stable::EntityKindV1::Serpen)
                    ) || is_custom_obj;
                    if !is_monster { continue; }
                    let (ex, ey) = e.pos();
                    if dist_sq_pos(sx, sy, ex, ey) <= 115_000u64 * 115_000u64 {
                        let (ehp, _) = e.hp();
                        if ehp > 0 && ehp <= smite_dmg {
                            queue_spell_cast(SpellCastRequest {
                                player_id, caster_entity, spell,
                                target_entity: Some(eid), target_pos: (ex, ey),
                            });
                            return;
                        }
                    }
                }
            }
            // Priority 2: Chilling Smite on low-HP enemy champion in close range
            if let Some((eid, d2, ex, ey, ehp, emhp)) = nearest_enemy {
                if d2 <= 95_000u64 * 95_000u64 && emhp > 0 && ehp * 100 / emhp <= 38 {
                    queue_spell_cast(SpellCastRequest {
                        player_id, caster_entity, spell,
                        target_entity: Some(eid), target_pos: (ex, ey),
                    });
                }
            }
        }
        SummonerSpell::Flash => {
            if let Some((_, d2, ex, ey, ehp, emhp)) = nearest_enemy {
                // Defensive Flash out toward own fountain when critical HP under attack
                if hp_pct <= 22 && d2 <= 95_000u64 * 95_000u64 {
                    let home = if team == 0 { map_data::FOUNTAIN_BLUE } else { map_data::FOUNTAIN_RED };
                    queue_spell_cast(SpellCastRequest {
                        player_id, caster_entity, spell,
                        target_entity: None, target_pos: home,
                    });
                } else if hp_pct >= 55 && emhp > 0 && ehp * 100 / emhp <= 20
                    && d2 > 65_000u64 * 65_000u64 && d2 <= 165_000u64 * 165_000u64
                {
                    // Aggressive Flash onto escaping killable enemy!
                    queue_spell_cast(SpellCastRequest {
                        player_id, caster_entity, spell,
                        target_entity: None, target_pos: (ex, ey),
                    });
                }
            }
        }
        SummonerSpell::Execute => {
            if let Some((eid, d2, ex, ey, ehp, emhp)) = nearest_enemy {
                if d2 <= 82_000u64 * 82_000u64 && emhp > 0 {
                    let missing = emhp.saturating_sub(ehp);
                    let est = 90 + (missing * 16) / 100;
                    if ehp <= est + 40 {
                        queue_spell_cast(SpellCastRequest {
                            player_id, caster_entity, spell,
                            target_entity: Some(eid), target_pos: (ex, ey),
                        });
                    }
                }
            }
        }
        SummonerSpell::Purify => {
            if cc_count > 0 && (hp_pct <= 75 || nearby_enemy_cnt >= 1) {
                queue_spell_cast(SpellCastRequest {
                    player_id, caster_entity, spell,
                    target_entity: None, target_pos: (sx, sy),
                });
            }
        }
        SummonerSpell::Heal => {
            if (hp_pct <= 34 && nearby_enemy_cnt >= 1) || (low_ally_pct <= 32 && nearby_enemy_cnt >= 1) {
                queue_spell_cast(SpellCastRequest {
                    player_id, caster_entity, spell,
                    target_entity: None, target_pos: (sx, sy),
                });
            }
        }
        SummonerSpell::Weaken => {
            if nearby_enemy_cnt >= 2 || (nearby_enemy_cnt >= 1 && hp_pct <= 52) {
                queue_spell_cast(SpellCastRequest {
                    player_id, caster_entity, spell,
                    target_entity: None, target_pos: (sx, sy),
                });
            }
        }
        SummonerSpell::Frenzy => {
            if nearby_enemy_cnt >= 1 && hp_pct <= 82 && hp_pct >= 22 {
                queue_spell_cast(SpellCastRequest {
                    player_id, caster_entity, spell,
                    target_entity: None, target_pos: (sx, sy),
                });
            }
        }
        SummonerSpell::Sprint => {
            if (hp_pct <= 32 && nearby_enemy_cnt >= 1)
                || (nearby_enemy_cnt >= 2 && hp_pct >= 55)
            {
                queue_spell_cast(SpellCastRequest {
                    player_id, caster_entity, spell,
                    target_entity: None, target_pos: (sx, sy),
                });
            }
        }
        SummonerSpell::Disrupt => {
            if nearby_enemy_cnt >= 1 {
                // Check if within range of any living tower
                let tc = sim.tower_count();
                for i in 0..tc {
                    let tid = sim.tower_id_at(i);
                    if let Some(t) = sim.get_entity(tid) {
                        if t.is_alive() && dist_sq_pos(sx, sy, t.pos().0, t.pos().1) <= 155_000u64 * 155_000u64 {
                            queue_spell_cast(SpellCastRequest {
                                player_id, caster_entity, spell,
                                target_entity: Some(tid), target_pos: t.pos(),
                            });
                            return;
                        }
                    }
                }
            }
        }
        SummonerSpell::Stun => {
            if let Some((eid, d2, ex, ey, _, _)) = nearest_enemy {
                if d2 <= 80_000u64 * 80_000u64 && (nearby_enemy_cnt >= 2 || hp_pct <= 60) {
                    queue_spell_cast(SpellCastRequest {
                        player_id, caster_entity, spell,
                        target_entity: Some(eid), target_pos: (ex, ey),
                    });
                }
            }
        }
    }
}

fn is_any_ally_heal_ready(obj: &AiObjectives, team: usize, (hx, hy): (u64, u64)) -> bool {
    let packs = if team == 0 { &map_data::HEAL_PACKS_BLUE } else { &map_data::HEAL_PACKS_RED };
    for i in 0..3 {
        if packs[i] == (hx, hy) {
            return obj.heal_packs_ready[team * 3 + i];
        }
    }
    false
}

fn has_lower_map_action(sim: &mod_api_stable::StableSim<'_>, team: usize) -> bool {
    let mut enemies_bot = 0usize;
    let cnt = sim.champion_count();
    for i in 0..cnt {
        let cid = sim.champion_id_at(i);
        if let Some(e) = sim.get_entity(cid) {
            if e.is_alive() && e.team() != team {
                let (x, y) = e.pos();
                if x + y >= 1_050_000 {
                    enemies_bot += 1;
                }
            }
        }
    }
    enemies_bot >= 2
}

fn has_nearby_lane_ally(
    sim: &mod_api_stable::StableSim<'_>,
    team: usize,
    want_lane: LaneV1,
    center: (u64, u64),
    radius: u64,
) -> bool {
    let r2 = radius * radius;
    for i in 0..sim.player_count() {
        if let Some(p) = sim.player_at(i) {
            if p.team() == team && p.lane() == Some(want_lane) {
                if let Some(c) = p.champion() {
                    if c.is_alive() && dist_sq_pos(c.pos().0, c.pos().1, center.0, center.1) <= r2 {
                        return true;
                    }
                }
            }
        }
    }
    false
}

fn has_low_hp_camp_near(sim: &mod_api_stable::StableSim<'_>, center: (u64, u64), max_pct: usize) -> bool {
    let r2 = 65_000u64 * 65_000u64;
    for i in 0..sim.entity_count() {
        if let Some(e) = sim.entity_at(i) {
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
