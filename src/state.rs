//! Shared zero-churn state bridging MatchHook (simulation), PlayerAi (decisions), and Client HUD/Audio.

use std::collections::VecDeque;
use std::sync::{Mutex, OnceLock};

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

/// Live targets exposed in O(1) to `StablePlayerAi` so heroes actively fight & contest every custom unit!
#[derive(Clone, Copy, Debug, Default)]
pub struct AiObjectives {
    pub match_tick: usize,
    pub mid_hg_id: [usize; 2],       // [blue_mid_hg, red_mid_hg], usize::MAX if dead/native
    pub mid_hg_alive: [bool; 2],
    pub wolf_id: [usize; 2],         // [blue_wolf, red_wolf]
    pub boar_id: [usize; 2],         // [blue_boar, red_boar]
    pub space_spirit_id: usize,
    pub red_falcon_id: usize,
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

#[derive(Clone, Copy, Debug)]
pub struct SpellCastRequest {
    pub player_id: usize,
    pub caster_entity: usize,
    pub spell: SummonerSpell,
    pub target_entity: Option<usize>,
    pub target_pos: (u64, u64),
}

pub struct SharedBus {
    pub render: RenderSnapshot,
    pub ai_obj: AiObjectives,
    pub pending_spells: Vec<SpellCastRequest>,
    pub banners: VecDeque<BannerEvent>,
    pub pending_sfx: VecDeque<&'static str>,
    pub pending_vfx: VecDeque<VfxEvent>,
}

impl Default for SharedBus {
    fn default() -> Self {
        Self {
            render: RenderSnapshot::default(),
            ai_obj: AiObjectives {
                mid_hg_id: [usize::MAX; 2],
                wolf_id: [usize::MAX; 2],
                boar_id: [usize::MAX; 2],
                space_spirit_id: usize::MAX,
                red_falcon_id: usize::MAX,
                ..Default::default()
            },
            pending_spells: Vec::with_capacity(16),
            banners: VecDeque::with_capacity(16),
            pending_sfx: VecDeque::with_capacity(8),
            pending_vfx: VecDeque::with_capacity(48),
        }
    }
}

static BUS: OnceLock<Mutex<SharedBus>> = OnceLock::new();

pub fn bus() -> &'static Mutex<SharedBus> {
    BUS.get_or_init(|| Mutex::new(SharedBus::default()))
}

pub fn push_banner(ev: BannerEvent) {
    if let Ok(mut b) = bus().lock() {
        if b.banners.len() >= 12 {
            b.banners.pop_front();
        }
        b.banners.push_back(ev);
    }
}

pub fn push_sfx(key: &'static str) {
    if let Ok(mut b) = bus().lock() {
        if b.pending_sfx.len() >= 8 {
            b.pending_sfx.pop_front();
        }
        b.pending_sfx.push_back(key);
    }
}

pub fn push_vfx(ev: VfxEvent) {
    if let Ok(mut b) = bus().lock() {
        if b.pending_vfx.len() >= 48 {
            b.pending_vfx.pop_front();
        }
        b.pending_vfx.push_back(ev);
    }
}

pub fn queue_spell_cast(req: SpellCastRequest) {
    if let Ok(mut b) = bus().lock() {
        // Deduplicate same player in same tick
        if !b.pending_spells.iter().any(|r| r.player_id == req.player_id) {
            b.pending_spells.push(req);
        }
    }
}
