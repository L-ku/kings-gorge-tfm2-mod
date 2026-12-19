//! Persistent configuration for King's Gorge (`config/kings_gorge/settings.json`).
//! Zero external dependencies — deterministic, human-readable JSON with instant reload.

use std::fs;
use std::path::PathBuf;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{OnceLock, RwLock};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum DragonFocus {
    TyrantFirst = 0,
    Balanced = 1,
    OverlordFirst = 2,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum EarlyJungleStyle {
    ProtectFarm = 0,
    Balanced = 1,
    AggressiveInvade = 2,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum BuffHandoff {
    KeepForJungle = 0,
    ShareAfter10m = 1,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum AggressionLevel {
    Low = 0,
    Balanced = 1,
    High = 2,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum StormDragonStyle {
    AggressiveStart = 0,
    Balanced = 1,
    SafeSteal = 2,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum PacePreset {
    Standard = 0, // 4:00 Tyrant/Overlord, 10:00 Shadow, 20:00 Storm Dragon
    FastHalf = 1, // 0.5x: 2:00 Tyrant/Overlord, 5:00 Shadow, 10:00 Storm Dragon
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum SummonerSpell {
    Flash = 0,   // 闪现
    Smite = 1,   // 惩击
    Execute = 2, // 终结
    Purify = 3,  // 净化
    Heal = 4,    // 治疗
    Weaken = 5,  // 弱化
    Frenzy = 6,  // 狂暴
    Sprint = 7,  // 疾跑
    Disrupt = 8, // 干扰
    Stun = 9,    // 晕眩
}

impl SummonerSpell {
    pub const COUNT: usize = 10;

    pub fn from_u8(v: u8) -> Self {
        match v {
            0 => Self::Flash,
            1 => Self::Smite,
            2 => Self::Execute,
            3 => Self::Purify,
            4 => Self::Heal,
            5 => Self::Weaken,
            6 => Self::Frenzy,
            7 => Self::Sprint,
            8 => Self::Disrupt,
            9 => Self::Stun,
            _ => Self::Flash,
        }
    }

    pub fn code(self) -> u8 {
        self as u8
    }

    pub fn next(self) -> Self {
        Self::from_u8((self.code() + 1) % (Self::COUNT as u8))
    }

    pub fn name_sc(self) -> &'static str {
        match self {
            Self::Flash => "闪现",
            Self::Smite => "惩击",
            Self::Execute => "终结",
            Self::Purify => "净化",
            Self::Heal => "治疗",
            Self::Weaken => "弱化",
            Self::Frenzy => "狂暴",
            Self::Sprint => "疾跑",
            Self::Disrupt => "干扰",
            Self::Stun => "晕眩",
        }
    }

    pub fn name_en(self) -> &'static str {
        match self {
            Self::Flash => "Flash",
            Self::Smite => "Smite",
            Self::Execute => "Execute",
            Self::Purify => "Purify",
            Self::Heal => "Heal",
            Self::Weaken => "Weaken",
            Self::Frenzy => "Frenzy",
            Self::Sprint => "Sprint",
            Self::Disrupt => "Disrupt",
            Self::Stun => "Stun",
        }
    }

    /// Standard Honor of Kings cooldown in seconds (scaled by pace preset at runtime).
    pub fn cooldown_sec(self) -> usize {
        match self {
            Self::Flash => 120,
            Self::Smite => 30,
            Self::Execute => 90,
            Self::Purify => 120,
            Self::Heal => 120,
            Self::Weaken => 90,
            Self::Frenzy => 60,
            Self::Sprint => 90,
            Self::Disrupt => 60,
            Self::Stun => 90,
        }
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct TacticsConfig {
    pub dragon_focus: DragonFocus,
    pub early_jungle: EarlyJungleStyle,
    pub buff_handoff: BuffHandoff,
    pub portal_aggression: AggressionLevel,
    pub river_contest: AggressionLevel,
    pub storm_dragon_style: StormDragonStyle,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct SummonerConfig {
    pub enabled: bool,
    pub auto_assign: bool,
    /// Per-lane configured spell: [Top, Jungle, Mid, Bottom, Support]
    pub lane_spells: [SummonerSpell; 5],
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct RulesConfig {
    pub pace: PacePreset,
    pub red_blue_buff: bool,
    pub tower_rules_and_heal: bool,
    pub siege_and_super: bool,
    pub epic_dragons: bool,
    pub portal_and_spirit: bool,
    pub red_falcon: bool,
    pub vision_spirit: bool,
    pub banners: bool,
    pub sfx: bool,
    pub custom_voices: bool,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct TuningConfig {
    pub tower_hp_pct: u32,
    pub tower_atk_pct: u32,
    pub crystal_hp_pct: u32,
    pub jungle_hp_pct: u32,
    pub minion_hp_pct: u32,
    pub buff_duration_sec: u32,
    pub buff_respawn_sec: u32,
    pub blue_cdr_pct: u32,
    pub red_burn_dmg: u32,
    pub red_slow_pct: u32,
    pub heal_pack_pct: u32,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct KingsGorgeConfig {
    pub tactics: TacticsConfig,
    pub summoner: SummonerConfig,
    pub rules: RulesConfig,
    pub tuning: TuningConfig,
}

impl Default for KingsGorgeConfig {
    fn default() -> Self {
        Self {
            tactics: TacticsConfig {
                dragon_focus: DragonFocus::Balanced,
                early_jungle: EarlyJungleStyle::Balanced,
                buff_handoff: BuffHandoff::ShareAfter10m,
                portal_aggression: AggressionLevel::Balanced,
                river_contest: AggressionLevel::Balanced,
                storm_dragon_style: StormDragonStyle::Balanced,
            },
            summoner: SummonerConfig {
                enabled: true,
                auto_assign: true,
                lane_spells: [
                    SummonerSpell::Flash,
                    SummonerSpell::Smite,
                    SummonerSpell::Flash,
                    SummonerSpell::Flash,
                    SummonerSpell::Heal,
                ],
            },
            rules: RulesConfig {
                pace: PacePreset::FastHalf,
                red_blue_buff: true,
                tower_rules_and_heal: true,
                siege_and_super: true,
                epic_dragons: true,
                portal_and_spirit: true,
                red_falcon: true,
                vision_spirit: true,
                banners: true,
                sfx: true,
                custom_voices: true,
            },
            tuning: TuningConfig {
                tower_hp_pct: 100,
                tower_atk_pct: 100,
                crystal_hp_pct: 100,
                jungle_hp_pct: 100,
                minion_hp_pct: 100,
                buff_duration_sec: 45,
                buff_respawn_sec: 45,
                blue_cdr_pct: 20,
                red_burn_dmg: 55,
                red_slow_pct: 18,
                heal_pack_pct: 15,
            },
        }
    }
}

impl KingsGorgeConfig {
    /// Convert standard Honor of Kings seconds to simulation ticks (60 ticks/sec), respecting pace preset.
    pub fn sec_to_ticks(&self, std_sec: usize) -> usize {
        let scaled = match self.rules.pace {
            PacePreset::Standard => std_sec,
            PacePreset::FastHalf => (std_sec + 1) / 2,
        };
        scaled * 60
    }

    pub fn to_json(&self) -> String {
        format!(
            concat!(
                "{{\n",
                "  \"dragon_focus\": {},\n",
                "  \"early_jungle\": {},\n",
                "  \"buff_handoff\": {},\n",
                "  \"portal_aggression\": {},\n",
                "  \"river_contest\": {},\n",
                "  \"storm_dragon_style\": {},\n",
                "  \"summoner_enabled\": {},\n",
                "  \"summoner_auto\": {},\n",
                "  \"lane_spell_0\": {},\n",
                "  \"lane_spell_1\": {},\n",
                "  \"lane_spell_2\": {},\n",
                "  \"lane_spell_3\": {},\n",
                "  \"lane_spell_4\": {},\n",
                "  \"pace\": {},\n",
                "  \"red_blue_buff\": {},\n",
                "  \"tower_rules_and_heal\": {},\n",
                "  \"siege_and_super\": {},\n",
                "  \"epic_dragons\": {},\n",
                "  \"portal_and_spirit\": {},\n",
                "  \"red_falcon\": {},\n",
                "  \"vision_spirit\": {},\n",
                "  \"banners\": {},\n",
                "  \"sfx\": {},\n",
                "  \"custom_voices\": {},\n",
                "  \"tower_hp_pct\": {},\n",
                "  \"tower_atk_pct\": {},\n",
                "  \"crystal_hp_pct\": {},\n",
                "  \"jungle_hp_pct\": {},\n",
                "  \"minion_hp_pct\": {},\n",
                "  \"buff_duration_sec\": {},\n",
                "  \"buff_respawn_sec\": {},\n",
                "  \"blue_cdr_pct\": {},\n",
                "  \"red_burn_dmg\": {},\n",
                "  \"red_slow_pct\": {},\n",
                "  \"heal_pack_pct\": {}\n",
                "}}\n"
            ),
            self.tactics.dragon_focus as u8,
            self.tactics.early_jungle as u8,
            self.tactics.buff_handoff as u8,
            self.tactics.portal_aggression as u8,
            self.tactics.river_contest as u8,
            self.tactics.storm_dragon_style as u8,
            self.summoner.enabled,
            self.summoner.auto_assign,
            self.summoner.lane_spells[0].code(),
            self.summoner.lane_spells[1].code(),
            self.summoner.lane_spells[2].code(),
            self.summoner.lane_spells[3].code(),
            self.summoner.lane_spells[4].code(),
            self.rules.pace as u8,
            self.rules.red_blue_buff,
            self.rules.tower_rules_and_heal,
            self.rules.siege_and_super,
            self.rules.epic_dragons,
            self.rules.portal_and_spirit,
            self.rules.red_falcon,
            self.rules.vision_spirit,
            self.rules.banners,
            self.rules.sfx,
            self.rules.custom_voices,
            self.tuning.tower_hp_pct,
            self.tuning.tower_atk_pct,
            self.tuning.crystal_hp_pct,
            self.tuning.jungle_hp_pct,
            self.tuning.minion_hp_pct,
            self.tuning.buff_duration_sec,
            self.tuning.buff_respawn_sec,
            self.tuning.blue_cdr_pct,
            self.tuning.red_burn_dmg,
            self.tuning.red_slow_pct,
            self.tuning.heal_pack_pct,
        )
    }

    pub fn from_json(s: &str) -> Self {
        let mut cfg = Self::default();
        for line in s.lines() {
            let trimmed = line.trim().trim_end_matches(',');
            let Some((k_raw, v_raw)) = trimmed.split_once(':') else { continue };
            let key = k_raw.trim().trim_matches('"');
            let val = v_raw.trim();
            let as_u32 = || val.parse::<u32>().ok();
            let as_bool = || match val {
                "true" => Some(true),
                "false" => Some(false),
                _ => None,
            };
            match key {
                "dragon_focus" => if let Some(v) = as_u32() {
                    cfg.tactics.dragon_focus = match v { 0 => DragonFocus::TyrantFirst, 2 => DragonFocus::OverlordFirst, _ => DragonFocus::Balanced };
                },
                "early_jungle" => if let Some(v) = as_u32() {
                    cfg.tactics.early_jungle = match v { 0 => EarlyJungleStyle::ProtectFarm, 2 => EarlyJungleStyle::AggressiveInvade, _ => EarlyJungleStyle::Balanced };
                },
                "buff_handoff" => if let Some(v) = as_u32() {
                    cfg.tactics.buff_handoff = if v == 0 { BuffHandoff::KeepForJungle } else { BuffHandoff::ShareAfter10m };
                },
                "portal_aggression" => if let Some(v) = as_u32() {
                    cfg.tactics.portal_aggression = match v { 0 => AggressionLevel::Low, 2 => AggressionLevel::High, _ => AggressionLevel::Balanced };
                },
                "river_contest" => if let Some(v) = as_u32() {
                    cfg.tactics.river_contest = match v { 0 => AggressionLevel::Low, 2 => AggressionLevel::High, _ => AggressionLevel::Balanced };
                },
                "storm_dragon_style" => if let Some(v) = as_u32() {
                    cfg.tactics.storm_dragon_style = match v { 0 => StormDragonStyle::AggressiveStart, 2 => StormDragonStyle::SafeSteal, _ => StormDragonStyle::Balanced };
                },
                "summoner_enabled" => if let Some(b) = as_bool() { cfg.summoner.enabled = b; },
                "summoner_auto" => if let Some(b) = as_bool() { cfg.summoner.auto_assign = b; },
                "lane_spell_0" => if let Some(v) = as_u32() { cfg.summoner.lane_spells[0] = SummonerSpell::from_u8(v as u8); },
                "lane_spell_1" => if let Some(v) = as_u32() { cfg.summoner.lane_spells[1] = SummonerSpell::from_u8(v as u8); },
                "lane_spell_2" => if let Some(v) = as_u32() { cfg.summoner.lane_spells[2] = SummonerSpell::from_u8(v as u8); },
                "lane_spell_3" => if let Some(v) = as_u32() { cfg.summoner.lane_spells[3] = SummonerSpell::from_u8(v as u8); },
                "lane_spell_4" => if let Some(v) = as_u32() { cfg.summoner.lane_spells[4] = SummonerSpell::from_u8(v as u8); },
                "pace" => if let Some(v) = as_u32() { cfg.rules.pace = if v == 1 { PacePreset::FastHalf } else { PacePreset::Standard }; },
                "red_blue_buff" => if let Some(b) = as_bool() { cfg.rules.red_blue_buff = b; },
                "tower_rules_and_heal" => if let Some(b) = as_bool() { cfg.rules.tower_rules_and_heal = b; },
                "siege_and_super" => if let Some(b) = as_bool() { cfg.rules.siege_and_super = b; },
                "epic_dragons" => if let Some(b) = as_bool() { cfg.rules.epic_dragons = b; },
                "portal_and_spirit" => if let Some(b) = as_bool() { cfg.rules.portal_and_spirit = b; },
                "red_falcon" => if let Some(b) = as_bool() { cfg.rules.red_falcon = b; },
                "vision_spirit" => if let Some(b) = as_bool() { cfg.rules.vision_spirit = b; },
                "banners" => if let Some(b) = as_bool() { cfg.rules.banners = b; },
                "sfx" => if let Some(b) = as_bool() { cfg.rules.sfx = b; },
                "custom_voices" => if let Some(b) = as_bool() { cfg.rules.custom_voices = b; },
                "tower_hp_pct" => if let Some(v) = as_u32() { cfg.tuning.tower_hp_pct = v.clamp(50, 200); },
                "tower_atk_pct" => if let Some(v) = as_u32() { cfg.tuning.tower_atk_pct = v.clamp(50, 200); },
                "crystal_hp_pct" => if let Some(v) = as_u32() { cfg.tuning.crystal_hp_pct = v.clamp(50, 200); },
                "jungle_hp_pct" => if let Some(v) = as_u32() { cfg.tuning.jungle_hp_pct = v.clamp(50, 200); },
                "minion_hp_pct" => if let Some(v) = as_u32() { cfg.tuning.minion_hp_pct = v.clamp(50, 200); },
                "buff_duration_sec" => if let Some(v) = as_u32() { cfg.tuning.buff_duration_sec = v.clamp(40, 120); },
                "buff_respawn_sec" => if let Some(v) = as_u32() { cfg.tuning.buff_respawn_sec = v.clamp(45, 150); },
                "blue_cdr_pct" => if let Some(v) = as_u32() { cfg.tuning.blue_cdr_pct = v.clamp(10, 35); },
                "red_burn_dmg" => if let Some(v) = as_u32() { cfg.tuning.red_burn_dmg = v.clamp(20, 120); },
                "red_slow_pct" => if let Some(v) = as_u32() { cfg.tuning.red_slow_pct = v.clamp(10, 35); },
                "heal_pack_pct" => if let Some(v) = as_u32() { cfg.tuning.heal_pack_pct = v.clamp(8, 30); },
                _ => {}
            }
        }
        cfg
    }
}

static CONFIG_LOCK: OnceLock<RwLock<KingsGorgeConfig>> = OnceLock::new();
static CONFIG_GEN: AtomicU64 = AtomicU64::new(1);

#[inline]
pub fn config_generation() -> u64 {
    CONFIG_GEN.load(Ordering::Relaxed)
}

pub fn config_path() -> PathBuf {
    // Next to the game executable: <game_dir>/config/kings_gorge/settings.json
    if let Ok(exe) = std::env::current_exe() {
        if let Some(dir) = exe.parent() {
            return dir.join("config").join("kings_gorge").join("settings.json");
        }
    }
    PathBuf::from("config/kings_gorge/settings.json")
}

pub fn load_global_config() -> KingsGorgeConfig {
    let lock = CONFIG_LOCK.get_or_init(|| {
        let p = config_path();
        let cfg = fs::read_to_string(&p)
            .map(|s| KingsGorgeConfig::from_json(&s))
            .unwrap_or_default();
        RwLock::new(cfg)
    });
    lock.read().map(|g| g.clone()).unwrap_or_default()
}

pub fn update_global_config(f: impl FnOnce(&mut KingsGorgeConfig)) -> KingsGorgeConfig {
    let _ = load_global_config();
    let lock = CONFIG_LOCK.get().unwrap();
    let snapshot = {
        let mut guard = lock.write().unwrap();
        f(&mut guard);
        CONFIG_GEN.fetch_add(1, Ordering::Release);
        guard.clone()
    };
    let p = config_path();
    if let Some(parent) = p.parent() {
        let _ = fs::create_dir_all(parent);
    }
    let _ = fs::write(&p, snapshot.to_json());
    snapshot
}
