//! Honor of Kings Summoner Spells (10 iconic spells): smart auto-assignment & simulation execution.

use mod_api_stable::{
    AttackTypeV1, BuffDurationV1, BuffV1, CcKindV1, CcV1, DamageTypeV1, LaneV1, StableSim, StatV1,
};

use crate::config::{KingsGorgeConfig, SummonerSpell};
use crate::map_data;
use crate::state::{push_sfx, push_vfx, SpellCastRequest, VfxEvent, VfxKind};

pub fn make_timed_buff(name: &str, ticks: usize) -> BuffV1 {
    let mut b = BuffV1::default();
    let bytes = name.as_bytes();
    let n = bytes.len().min(b.name_buf.len());
    b.name_buf[..n].copy_from_slice(&bytes[..n]);
    b.name_len = n;
    b.duration_kind = BuffDurationV1::Time.code();
    b.duration_tick = ticks;
    b
}

/// Automatically recommend an authentic Honor of Kings Summoner Spell for a lane + champion stats.
pub fn auto_assign_spell(lane: Option<LaneV1>, stat: &StatV1, player_idx: usize) -> SummonerSpell {
    match lane {
        Some(LaneV1::Jungle) => SummonerSpell::Smite,
        Some(LaneV1::Top) => {
            // Tanky bruisers/warriors mix Flash, Execute, Sprint, and Weaken
            if stat.defence >= 35 && player_idx % 3 == 0 {
                SummonerSpell::Weaken
            } else if stat.attack >= 60 && player_idx % 2 == 0 {
                SummonerSpell::Execute
            } else if stat.move_speed >= 900 && player_idx % 3 == 1 {
                SummonerSpell::Sprint
            } else {
                SummonerSpell::Flash
            }
        }
        Some(LaneV1::Mid) => {
            if stat.magic_power >= 50 && player_idx % 4 == 0 {
                SummonerSpell::Purify
            } else {
                SummonerSpell::Flash
            }
        }
        Some(LaneV1::Bottom) => {
            if player_idx % 3 == 0 {
                SummonerSpell::Frenzy
            } else if player_idx % 4 == 1 {
                SummonerSpell::Purify
            } else {
                SummonerSpell::Flash
            }
        }
        Some(LaneV1::Support) => {
            match player_idx % 4 {
                0 => SummonerSpell::Heal,
                1 => SummonerSpell::Weaken,
                2 => SummonerSpell::Disrupt,
                _ => SummonerSpell::Stun,
            }
        }
        None => SummonerSpell::Flash,
    }
}

pub fn resolve_lane_spell(
    cfg: &KingsGorgeConfig,
    lane: Option<LaneV1>,
    stat: &StatV1,
    player_idx: usize,
) -> SummonerSpell {
    if !cfg.summoner.auto_assign {
        let idx = match lane {
            Some(LaneV1::Top) => 0,
            Some(LaneV1::Jungle) => 1,
            Some(LaneV1::Mid) => 2,
            Some(LaneV1::Bottom) => 3,
            Some(LaneV1::Support) => 4,
            None => 0,
        };
        return cfg.summoner.lane_spells[idx];
    }
    auto_assign_spell(lane, stat, player_idx)
}

/// Execute a queued Summoner Spell cast inside `on_match_tick` where `&mut StableSim` is authoritative.
/// Returns `true` if the spell fired and should enter cooldown.
pub fn execute_spell(sim: &mut StableSim<'_>, req: &SpellCastRequest, _cfg: &KingsGorgeConfig, visible: bool) -> bool {
    let Some(caster) = sim.get_entity(req.caster_entity) else { return false };
    if !caster.is_alive() {
        return false;
    }
    let caster_team = caster.team();
    let (cx, cy) = caster.pos();
    let level = caster.level().max(1);

    match req.spell {
        SummonerSpell::Flash => {
            // Blink up to 110,000 world units toward `target_pos`, snapping to the exact center
            // of a walkable tile so the champion hitbox (radius 10k) never clips adjacent cliff walls!
            let dx = req.target_pos.0 as i64 - cx as i64;
            let dy = req.target_pos.1 as i64 - cy as i64;
            let dist = ((dx * dx + dy * dy) as f64).sqrt().max(1.0);
            let step = dist.min(115_000.0);
            let nx = (cx as f64 + (dx as f64 / dist) * step).clamp(16_000.0, 944_000.0) as u64;
            let ny = (cy as f64 + (dy as f64 / dist) * step).clamp(16_000.0, 944_000.0) as u64;
            let (wx, wy) = map_data::nearest_walkable(nx, ny);
            let sx = (wx / map_data::TILE_WORLD).min(29) * map_data::TILE_WORLD + map_data::TILE_WORLD / 2;
            let sy = (wy / map_data::TILE_WORLD).min(29) * map_data::TILE_WORLD + map_data::TILE_WORLD / 2;
            sim.entity_set_pos(req.caster_entity, sx, sy);
            if visible {
                push_sfx("kg_flash");
                push_vfx(VfxEvent { kind: VfxKind::Flash, x1: cx, y1: cy, x2: sx, y2: sy, team: caster_team as u8 });
            }
            true
        }
        SummonerSpell::Smite => {
            let Some(tid) = req.target_entity else { return false };
            let Some(target) = sim.get_entity(tid) else { return false };
            if !target.is_alive() {
                return false;
            }
            let (tx, ty) = target.pos();
            let is_champ = target.is_champion();
            let dmg = if is_champ {
                // Chilling Smite vs hero: moderate true damage + 2s slow
                120 + level * 22
            } else {
                // Objective Smite vs monsters/dragons: heavy true damage execute
                850 + level * 125
            };
            sim.deal_damage_typed(req.caster_entity, tid, dmg, DamageTypeV1::Fixed, AttackTypeV1::Skill);
            if is_champ {
                let mut slow = make_timed_buff("kg_chilling_smite", 120);
                slow.move_speed_mult = -35;
                sim.add_buff(tid, &slow);
            }
            if visible {
                push_sfx("kg_smite");
                push_vfx(VfxEvent { kind: VfxKind::Smite, x1: cx, y1: cy, x2: tx, y2: ty, team: caster_team as u8 });
            }
            true
        }
        SummonerSpell::Execute => {
            // 终结: AoE true damage equal to 14% of enemy missing HP within 85,000 range
            let mut hit_any = false;
            let count = sim.champion_count();
            let mut victims = Vec::new();
            for i in 0..count {
                let cid = sim.champion_id_at(i);
                if let Some(e) = sim.get_entity(cid) {
                    if e.is_alive() && e.team() != caster_team {
                        let (ex, ey) = e.pos();
                        let d2 = dist_sq_pos(cx, cy, ex, ey);
                        if d2 <= 85_000u64 * 85_000u64 {
                            let (hp, max_hp) = e.hp();
                            let missing = max_hp.saturating_sub(hp);
                            let dmg = 90 + (missing * 16) / 100;
                            victims.push((cid, dmg));
                        }
                    }
                }
            }
            for (vid, dmg) in victims {
                sim.deal_damage_typed(req.caster_entity, vid, dmg, DamageTypeV1::Fixed, AttackTypeV1::Skill);
                hit_any = true;
            }
            if hit_any && visible {
                push_sfx("kg_execute");
                push_vfx(VfxEvent { kind: VfxKind::Execute, x1: cx, y1: cy, x2: cx, y2: cy, team: caster_team as u8 });
            }
            hit_any
        }
        SummonerSpell::Purify => {
            sim.entity_clear_cc(req.caster_entity);
            let mut b = make_timed_buff("kg_purify", 90);
            b.cc_immune = true;
            b.move_speed_mult = 20;
            sim.add_buff(req.caster_entity, &b);
            if visible {
                push_vfx(VfxEvent { kind: VfxKind::Purify, x1: cx, y1: cy, x2: cx, y2: cy, team: caster_team as u8 });
            }
            true
        }
        SummonerSpell::Heal => {
            let count = sim.champion_count();
            let mut allies = Vec::new();
            for i in 0..count {
                let cid = sim.champion_id_at(i);
                if let Some(e) = sim.get_entity(cid) {
                    if e.is_alive() && e.team() == caster_team {
                        let (ex, ey) = e.pos();
                        if dist_sq_pos(cx, cy, ex, ey) <= 130_000u64 * 130_000u64 {
                            let (_, max_hp) = e.hp();
                            allies.push((cid, (max_hp * 15) / 100));
                        }
                    }
                }
            }
            for (aid, amt) in allies {
                sim.heal(req.caster_entity, aid, amt.max(80));
                let mut haste = make_timed_buff("kg_heal_haste", 120);
                haste.move_speed_mult = 15;
                sim.add_buff(aid, &haste);
            }
            if visible {
                push_vfx(VfxEvent { kind: VfxKind::Heal, x1: cx, y1: cy, x2: cx, y2: cy, team: caster_team as u8 });
            }
            true
        }
        SummonerSpell::Weaken => {
            let mut self_b = make_timed_buff("kg_weaken_self", 240);
            self_b.damaged_reduce = 20;
            sim.add_buff(req.caster_entity, &self_b);

            let count = sim.champion_count();
            let mut enemies = Vec::new();
            for i in 0..count {
                let cid = sim.champion_id_at(i);
                if let Some(e) = sim.get_entity(cid) {
                    if e.is_alive() && e.team() != caster_team {
                        let (ex, ey) = e.pos();
                        if dist_sq_pos(cx, cy, ex, ey) <= 115_000u64 * 115_000u64 {
                            enemies.push(cid);
                        }
                    }
                }
            }
            for eid in enemies {
                let mut debuff = make_timed_buff("kg_weaken_debuff", 240);
                debuff.attack_mult = -25;
                debuff.magic_power_mult = -25;
                sim.add_buff(eid, &debuff);
            }
            if visible {
                push_vfx(VfxEvent { kind: VfxKind::Weaken, x1: cx, y1: cy, x2: cx, y2: cy, team: caster_team as u8 });
            }
            true
        }
        SummonerSpell::Frenzy => {
            let mut b = make_timed_buff("kg_frenzy", 420); // 7s
            b.attack_mult = 12;
            b.magic_power_mult = 12;
            b.attack_speed_mult = 20;
            b.vamp = 25;
            b.toughness = 25;
            sim.add_buff(req.caster_entity, &b);
            if visible {
                push_vfx(VfxEvent { kind: VfxKind::Frenzy, x1: cx, y1: cy, x2: cx, y2: cy, team: caster_team as u8 });
            }
            true
        }
        SummonerSpell::Sprint => {
            let mut b = make_timed_buff("kg_sprint", 600); // 10s
            b.move_speed_mult = 30;
            b.toughness = 35;
            sim.add_buff(req.caster_entity, &b);
            if visible {
                push_vfx(VfxEvent { kind: VfxKind::Sprint, x1: cx, y1: cy, x2: cx, y2: cy, team: caster_team as u8 });
            }
            true
        }
        SummonerSpell::Disrupt => {
            // 干扰: silence nearest enemy tower for 3s, or shield nearest allied tower
            let t_cnt = sim.tower_count();
            let mut best_enemy_t = None;
            let mut best_ally_t = None;
            for i in 0..t_cnt {
                let tid = sim.tower_id_at(i);
                if let Some(t) = sim.get_entity(tid) {
                    if !t.is_alive() { continue; }
                    let (tx, ty) = t.pos();
                    let d2 = dist_sq_pos(cx, cy, tx, ty);
                    if d2 <= 165_000u64 * 165_000u64 {
                        if t.team() != caster_team {
                            best_enemy_t = Some((tid, tx, ty));
                        } else {
                            best_ally_t = Some((tid, tx, ty));
                        }
                    }
                }
            }
            if let Some((et, tx, ty)) = best_enemy_t {
                let mut cc = CcV1::default();
                cc.kind = CcKindV1::BlockAttack.code();
                cc.tick = 180; // 3s tower silence!
                sim.apply_cc(et, &cc);
                if visible {
                    push_vfx(VfxEvent { kind: VfxKind::Disrupt, x1: cx, y1: cy, x2: tx, y2: ty, team: caster_team as u8 });
                }
                return true;
            }
            if let Some((at, tx, ty)) = best_ally_t {
                sim.entity_add_shield(at, 1200, 240);
                if visible {
                    push_vfx(VfxEvent { kind: VfxKind::Disrupt, x1: cx, y1: cy, x2: tx, y2: ty, team: caster_team as u8 });
                }
                return true;
            }
            false
        }
        SummonerSpell::Stun => {
            let count = sim.champion_count();
            let mut targets = Vec::new();
            for i in 0..count {
                let cid = sim.champion_id_at(i);
                if let Some(e) = sim.get_entity(cid) {
                    if e.is_alive() && e.team() != caster_team {
                        let (ex, ey) = e.pos();
                        if dist_sq_pos(cx, cy, ex, ey) <= 85_000u64 * 85_000u64 {
                            targets.push(cid);
                        }
                    }
                }
            }
            if targets.is_empty() {
                return false;
            }
            let mut cc = CcV1::default();
            cc.kind = CcKindV1::Stun.code();
            cc.tick = 45; // 0.75s AoE stun
            for tid in targets {
                sim.apply_cc(tid, &cc);
            }
            if visible {
                push_vfx(VfxEvent { kind: VfxKind::Stun, x1: cx, y1: cy, x2: cx, y2: cy, team: caster_team as u8 });
            }
            true
        }
    }
}

#[inline]
pub fn dist_sq_pos(x1: u64, y1: u64, x2: u64, y2: u64) -> u64 {
    let dx = x1.abs_diff(x2);
    let dy = y1.abs_diff(y2);
    dx.saturating_mul(dx).saturating_add(dy.saturating_mul(dy))
}
