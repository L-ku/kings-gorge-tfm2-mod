//! Seamless 4-Tab Integration into TFM2's native Strategy screen (`asset/base/ui/layout/strategy`).
//!
//! Injects `#kg_tabs` into `main.contents.strategy` right next to native `#mode_toggle` (`团队` | `个人`)
//! and `#item_info_btn`, providing 4 full native-styled King's Gorge pages:
//!   0. 峡谷运营 (Macro Tactics & Late-Game Buff Handoff)
//!   1. 召唤师技能 (10 Summoner Spells Auto/Manual per Lane)
//!   2. 峡谷规则 (Standard 4/10/20m vs Fast 0.5x Preset + Feature & Voice Toggles)
//!   3. 数值微调 (Turret / Crystal / Jungle / Minion / Red & Blue Buff Stat Sliders/Steppers)
//!
//! Zero `//` comments in `.ui` DSL strings; zero child `z:` overrides; clean alive-probe rebinding!

use std::sync::{Arc, Mutex};

use mod_api_stable::StableClient;

use crate::audio::count_custom_voices;
use crate::config::{
    load_global_config, update_global_config, AggressionLevel, BuffHandoff, DragonFocus,
    EarlyJungleStyle, KingsGorgeConfig, PacePreset, StormDragonStyle,
};

const STRAT_ROOT: &str = "main.contents.strategy";
const KG_TABS_PATH: &str = "main.contents.strategy.kg_tabs";
const KG_PAGES_PATH: &str = "main.contents.strategy.kg_pages";
const NATIVE_TEAM_BTN: &str = "main.contents.strategy.mode_toggle.team";
const NATIVE_PERS_BTN: &str = "main.contents.strategy.mode_toggle.personal";
const NATIVE_DESC: &str = "main.contents.strategy.desc";

const NATIVE_BODY_NODES: [&str; 6] = [
    "main.contents.strategy.sub1",
    "main.contents.strategy.sub2",
    "main.contents.strategy.sub3",
    "main.contents.strategy.sub4",
    "main.contents.strategy.personal",
    "main.contents.strategy.chat_panel",
];

#[derive(Default)]
struct UiInner {
    active_tab: Option<usize>, // None = native Team/Personal; Some(0..4) = King's Gorge page
    bound_once: bool,
    needs_refresh: bool,
    native_hidden_snapshot: [bool; 6],
}

#[derive(Clone, Default)]
pub struct StrategyUiController {
    inner: Arc<Mutex<UiInner>>,
}

const KG_TABS_SRC: &str = r##"
kg_tabs:color {
  width: 536px;
  height: 40px;
  x: 716px;
  y: 15px;
  padding: {
    left: 4px;
    right: 4px;
    top: 4px;
    bottom: 4px;
  }
  color: #4a4c56ff;
  stroke: 1;
  back_color: #10131dff;
  child_type: LeftToRight {
    spacing: 4px;
  }
  rounding: Uniform {
    rounding: 8;
  }

  #tab0:color_selectable {
    @"asset/base/style/main#strategy_option";
    width: 128px;
    height: 32px;
    label: { size: 15; }
    selected_label: { size: 15; }
    text: "#asset/base/text/strategy?kg.tab_tactics";
  }
  #tab1:color_selectable {
    @"asset/base/style/main#strategy_option";
    width: 128px;
    height: 32px;
    label: { size: 15; }
    selected_label: { size: 15; }
    text: "#asset/base/text/strategy?kg.tab_summoner";
  }
  #tab2:color_selectable {
    @"asset/base/style/main#strategy_option";
    width: 128px;
    height: 32px;
    label: { size: 15; }
    selected_label: { size: 15; }
    text: "#asset/base/text/strategy?kg.tab_rules";
  }
  #tab3:color_selectable {
    @"asset/base/style/main#strategy_option";
    width: 128px;
    height: 32px;
    label: { size: 15; }
    selected_label: { size: 15; }
    text: "#asset/base/text/strategy?kg.tab_tuning";
  }
}
"##;

const KG_PAGES_SRC: &str = r##"
kg_pages:empty {
  x: 16px;
  y: 68px;
  width: 1832px;
  height: 654px;
  visible: false;

  #page0:empty {
    width: 1832px;
    height: 654px;
    visible: false;

    #card_dragon:color {
      x: 0px; y: 0px; width: 594px; height: 296px;
      color: #1d1f2cff; rounding: Uniform { rounding: 10; }
      #t:label { @"asset/base/style/main#bold_label"; x: 18px; y: 14px; width: 558px; height: 28px; size: 19; text: "双龙运营倾向 (暴君 vs 主宰)"; }
      #v:label { @"asset/base/style/main#label"; x: 18px; y: 50px; width: 558px; height: 24px; size: 16; color: #37d5b3ff; text: ""; }
      #btn:color_icon_button { @"asset/base/style/main#secondary_button"; x: 18px; y: 92px; width: 240px; height: 42px; text: { text: "切换双龙优先级"; font: "asset/base/font/set/bold"; size: 16; align_x: Center; align_y: Center; } }
      #sub_t:label { @"asset/base/style/main#bold_label"; x: 18px; y: 156px; width: 558px; height: 28px; size: 19; text: "前期野区策略 (0:00 ~ 4:00)"; }
      #sub_v:label { @"asset/base/style/main#label"; x: 18px; y: 190px; width: 558px; height: 24px; size: 16; color: #37d5b3ff; text: ""; }
      #sub_btn:color_icon_button { @"asset/base/style/main#secondary_button"; x: 18px; y: 230px; width: 240px; height: 42px; text: { text: "切换前期野区风格"; font: "asset/base/font/set/bold"; size: 16; align_x: Center; align_y: Center; } }
    }

    #card_buff:color {
      x: 618px; y: 0px; width: 594px; height: 296px;
      color: #1d1f2cff; rounding: Uniform { rounding: 10; }
      #t:label { @"asset/base/style/main#bold_label"; x: 18px; y: 14px; width: 558px; height: 28px; size: 19; text: "中后期红蓝 Buff 分配策略"; }
      #v:label { @"asset/base/style/main#label"; x: 18px; y: 50px; width: 558px; height: 24px; size: 16; color: #fad33eff; text: ""; }
      #btn:color_icon_button { @"asset/base/style/main#secondary_button"; x: 18px; y: 92px; width: 260px; height: 42px; text: { text: "切换让蓝/让红策略"; font: "asset/base/font/set/bold"; size: 16; align_x: Center; align_y: Center; } }
      #sub_t:label { @"asset/base/style/main#bold_label"; x: 18px; y: 156px; width: 558px; height: 28px; size: 19; text: "20 分钟风暴龙王决战风格"; }
      #sub_v:label { @"asset/base/style/main#label"; x: 18px; y: 190px; width: 558px; height: 24px; size: 16; color: #5ad2ffff; text: ""; }
      #sub_btn:color_icon_button { @"asset/base/style/main#secondary_button"; x: 18px; y: 230px; width: 260px; height: 42px; text: { text: "切换龙王决战风格"; font: "asset/base/font/set/bold"; size: 16; align_x: Center; align_y: Center; } }
    }

    #card_portal:color {
      x: 1236px; y: 0px; width: 596px; height: 296px;
      color: #1d1f2cff; rounding: Uniform { rounding: 10; }
      #t:label { @"asset/base/style/main#bold_label"; x: 18px; y: 14px; width: 560px; height: 28px; size: 19; text: "对抗路原初法阵传送意愿"; }
      #v:label { @"asset/base/style/main#label"; x: 18px; y: 50px; width: 560px; height: 24px; size: 16; color: #4edce8ff; text: ""; }
      #btn:color_icon_button { @"asset/base/style/main#secondary_button"; x: 18px; y: 92px; width: 250px; height: 42px; text: { text: "切换传送支援积极度"; font: "asset/base/font/set/bold"; size: 16; align_x: Center; align_y: Center; } }
      #sub_t:label { @"asset/base/style/main#bold_label"; x: 18px; y: 156px; width: 560px; height: 28px; size: 19; text: "空间之灵 / 发育路红隼争夺"; }
      #sub_v:label { @"asset/base/style/main#label"; x: 18px; y: 190px; width: 560px; height: 24px; size: 16; color: #4edce8ff; text: ""; }
      #sub_btn:color_icon_button { @"asset/base/style/main#secondary_button"; x: 18px; y: 230px; width: 250px; height: 42px; text: { text: "切换河道资源争夺意愿"; font: "asset/base/font/set/bold"; size: 16; align_x: Center; align_y: Center; } }
    }

    #card_summary:color {
      x: 0px; y: 318px; width: 1832px; height: 320px;
      color: #1d1f2cff; rounding: Uniform { rounding: 10; }
      #t:label { @"asset/base/style/main#bold_label"; x: 20px; y: 16px; width: 1790px; height: 30px; size: 19; color: #fad33eff; text: "王者峡谷 30x30 真实地形与 AI 运营联动说明"; }
      #body:label { @"asset/base/style/main#label"; x: 20px; y: 56px; width: 1790px; height: 248px; size: 16; line_height: 28; color: #cfd5e2ff; text: "本模组已完整重构 30x30 王者峡谷地形（上路=对抗路 / 中路=中路 / 下路=发育路），并离线重算了全图视线与寻路流场。\n• 红蓝 Buff：蓝区蔚蓝石像（20% 冷却缩减 + 回复/技攻强化）、红区猩红石像（普攻减速 + 真实伤害灼烧），击杀持有者自动转移，支持 10 分钟后让蓝给中单 / 让红给发育路。\n• 六组野怪与九座防御塔：打野 AI 主动清完红/蓝/蜥蜴/狼/野猪/鸟全野区；三高地塔与中路高地塔协同守卫孤立水晶。\n• 全部修改即时保存至 config/kings_gorge/settings.json，无需重启游戏，下一场 5v5 比赛自动生效。"; }
    }
  }

  #page1:empty {
    width: 1832px;
    height: 654px;
    visible: false;

    #hdr:color {
      x: 0px; y: 0px; width: 1832px; height: 78px;
      color: #1d1f2cff; rounding: Uniform { rounding: 10; }
      #st:label { @"asset/base/style/main#bold_label"; x: 20px; y: 20px; width: 520px; height: 38px; size: 18; color: #37d5b3ff; text: ""; }
      #btn_en:color_icon_button { @"asset/base/style/main#secondary_button"; x: 560px; y: 18px; width: 220px; height: 42px; text: { text: "开关召唤师技能系统"; font: "asset/base/font/set/bold"; size: 15; align_x: Center; align_y: Center; } }
      #btn_auto:color_icon_button { @"asset/base/style/main#secondary_button"; x: 800px; y: 18px; width: 260px; height: 42px; text: { text: "切换: 智能自动 / 按路指定"; font: "asset/base/font/set/bold"; size: 15; align_x: Center; align_y: Center; } }
    }

    #lane0:color { x: 0px; y: 98px; width: 1832px; height: 84px; color: #1d1f2cff; rounding: Uniform { rounding: 10; } #n:label { @"asset/base/style/main#bold_label"; x: 24px; y: 24px; width: 260px; height: 36px; size: 18; text: "对抗路 (Top)"; } #v:label { @"asset/base/style/main#bold_label"; x: 310px; y: 24px; width: 320px; height: 36px; size: 18; color: #fad33eff; text: ""; } #b:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 660px; y: 21px; width: 220px; height: 42px; text: { text: "切换召唤师技能"; font: "asset/base/font/set/bold"; size: 15; align_x: Center; align_y: Center; } } #d:label { @"asset/base/style/main#label"; x: 910px; y: 24px; width: 890px; height: 36px; size: 15; color: #a3a9b6ff; text: "推荐：闪现 / 终结 / 弱化 / 疾跑（自动模式下按英雄攻防属性动态匹配）"; } }
    #lane1:color { x: 0px; y: 196px; width: 1832px; height: 84px; color: #1d1f2cff; rounding: Uniform { rounding: 10; } #n:label { @"asset/base/style/main#bold_label"; x: 24px; y: 24px; width: 260px; height: 36px; size: 18; text: "打野位 (Jungle)"; } #v:label { @"asset/base/style/main#bold_label"; x: 310px; y: 24px; width: 320px; height: 36px; size: 18; color: #fad33eff; text: ""; } #b:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 660px; y: 21px; width: 220px; height: 42px; text: { text: "切换召唤师技能"; font: "asset/base/font/set/bold"; size: 15; align_x: Center; align_y: Center; } } #d:label { @"asset/base/style/main#label"; x: 910px; y: 24px; width: 890px; height: 36px; size: 15; color: #a3a9b6ff; text: "强烈推荐：惩击（AI 会在红蓝 Buff、双龙与风暴龙王进入斩杀线时自动抢惩）"; } }
    #lane2:color { x: 0px; y: 294px; width: 1832px; height: 84px; color: #1d1f2cff; rounding: Uniform { rounding: 10; } #n:label { @"asset/base/style/main#bold_label"; x: 24px; y: 24px; width: 260px; height: 36px; size: 18; text: "中路位 (Mid)"; } #v:label { @"asset/base/style/main#bold_label"; x: 310px; y: 24px; width: 320px; height: 36px; size: 18; color: #fad33eff; text: ""; } #b:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 660px; y: 21px; width: 220px; height: 42px; text: { text: "切换召唤师技能"; font: "asset/base/font/set/bold"; size: 15; align_x: Center; align_y: Center; } } #d:label { @"asset/base/style/main#label"; x: 910px; y: 24px; width: 890px; height: 36px; size: 15; color: #a3a9b6ff; text: "推荐：闪现 / 净化（残血越墙逃生、致命追杀或受硬控时秒解霸体）"; } }
    #lane3:color { x: 0px; y: 392px; width: 1832px; height: 84px; color: #1d1f2cff; rounding: Uniform { rounding: 10; } #n:label { @"asset/base/style/main#bold_label"; x: 24px; y: 24px; width: 260px; height: 36px; size: 18; text: "发育路 (Bottom)"; } #v:label { @"asset/base/style/main#bold_label"; x: 310px; y: 24px; width: 320px; height: 36px; size: 18; color: #fad33eff; text: ""; } #b:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 660px; y: 21px; width: 220px; height: 42px; text: { text: "切换召唤师技能"; font: "asset/base/font/set/bold"; size: 15; align_x: Center; align_y: Center; } } #d:label { @"asset/base/style/main#label"; x: 910px; y: 24px; width: 890px; height: 36px; size: 15; color: #a3a9b6ff; text: "推荐：闪现 / 狂暴 / 净化（持续吸血攻速爆发或保命解控）"; } }
    #lane4:color { x: 0px; y: 490px; width: 1832px; height: 84px; color: #1d1f2cff; rounding: Uniform { rounding: 10; } #n:label { @"asset/base/style/main#bold_label"; x: 24px; y: 24px; width: 260px; height: 36px; size: 18; text: "游走位 (Support)"; } #v:label { @"asset/base/style/main#bold_label"; x: 310px; y: 24px; width: 320px; height: 36px; size: 18; color: #fad33eff; text: ""; } #b:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 660px; y: 21px; width: 220px; height: 42px; text: { text: "切换召唤师技能"; font: "asset/base/font/set/bold"; size: 15; align_x: Center; align_y: Center; } } #d:label { @"asset/base/style/main#label"; x: 910px; y: 24px; width: 890px; height: 36px; size: 15; color: #a3a9b6ff; text: "推荐：治疗 / 弱化 / 干扰（沉默敌塔 3 秒越塔强杀） / 晕眩"; } }
  }

  #page2:empty {
    width: 1832px;
    height: 654px;
    visible: false;

    #pace_card:color {
      x: 0px; y: 0px; width: 1832px; height: 96px;
      color: #1d1f2cff; rounding: Uniform { rounding: 10; }
      #t:label { @"asset/base/style/main#bold_label"; x: 20px; y: 14px; width: 700px; height: 28px; size: 19; text: "峡谷时间轴预设 (双龙 / 暗影进化 / 风暴龙王 / 攻城车)"; }
      #v:label { @"asset/base/style/main#label"; x: 20px; y: 50px; width: 920px; height: 28px; size: 16; color: #fad33eff; text: ""; }
      #btn:color_icon_button { @"asset/base/style/main#secondary_button"; x: 980px; y: 26px; width: 320px; height: 44px; text: { text: "切换: 王者标准 / 0.5x 速通预设"; font: "asset/base/font/set/bold"; size: 15; align_x: Center; align_y: Center; } }
    }

    #r0:color { x: 0px; y: 114px; width: 594px; height: 74px; color: #1d1f2cff; rounding: Uniform { rounding: 8; } #l:label { @"asset/base/style/main#bold_label"; x: 18px; y: 20px; width: 360px; height: 34px; size: 16; text: ""; } #b:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 430px; y: 18px; width: 144px; height: 38px; text: { text: "切换开关"; font: "asset/base/font/set/bold"; size: 14; align_x: Center; align_y: Center; } } }
    #r1:color { x: 618px; y: 114px; width: 594px; height: 74px; color: #1d1f2cff; rounding: Uniform { rounding: 8; } #l:label { @"asset/base/style/main#bold_label"; x: 18px; y: 20px; width: 360px; height: 34px; size: 16; text: ""; } #b:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 430px; y: 18px; width: 144px; height: 38px; text: { text: "切换开关"; font: "asset/base/font/set/bold"; size: 14; align_x: Center; align_y: Center; } } }
    #r2:color { x: 1236px; y: 114px; width: 596px; height: 74px; color: #1d1f2cff; rounding: Uniform { rounding: 8; } #l:label { @"asset/base/style/main#bold_label"; x: 18px; y: 20px; width: 360px; height: 34px; size: 16; text: ""; } #b:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 430px; y: 18px; width: 144px; height: 38px; text: { text: "切换开关"; font: "asset/base/font/set/bold"; size: 14; align_x: Center; align_y: Center; } } }

    #r3:color { x: 0px; y: 204px; width: 594px; height: 74px; color: #1d1f2cff; rounding: Uniform { rounding: 8; } #l:label { @"asset/base/style/main#bold_label"; x: 18px; y: 20px; width: 360px; height: 34px; size: 16; text: ""; } #b:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 430px; y: 18px; width: 144px; height: 38px; text: { text: "切换开关"; font: "asset/base/font/set/bold"; size: 14; align_x: Center; align_y: Center; } } }
    #r4:color { x: 618px; y: 204px; width: 594px; height: 74px; color: #1d1f2cff; rounding: Uniform { rounding: 8; } #l:label { @"asset/base/style/main#bold_label"; x: 18px; y: 20px; width: 360px; height: 34px; size: 16; text: ""; } #b:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 430px; y: 18px; width: 144px; height: 38px; text: { text: "切换开关"; font: "asset/base/font/set/bold"; size: 14; align_x: Center; align_y: Center; } } }
    #r5:color { x: 1236px; y: 204px; width: 596px; height: 74px; color: #1d1f2cff; rounding: Uniform { rounding: 8; } #l:label { @"asset/base/style/main#bold_label"; x: 18px; y: 20px; width: 360px; height: 34px; size: 16; text: ""; } #b:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 430px; y: 18px; width: 144px; height: 38px; text: { text: "切换开关"; font: "asset/base/font/set/bold"; size: 14; align_x: Center; align_y: Center; } } }

    #r6:color { x: 0px; y: 294px; width: 594px; height: 74px; color: #1d1f2cff; rounding: Uniform { rounding: 8; } #l:label { @"asset/base/style/main#bold_label"; x: 18px; y: 20px; width: 360px; height: 34px; size: 16; text: ""; } #b:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 430px; y: 18px; width: 144px; height: 38px; text: { text: "切换开关"; font: "asset/base/font/set/bold"; size: 14; align_x: Center; align_y: Center; } } }
    #r7:color { x: 618px; y: 294px; width: 594px; height: 74px; color: #1d1f2cff; rounding: Uniform { rounding: 8; } #l:label { @"asset/base/style/main#bold_label"; x: 18px; y: 20px; width: 360px; height: 34px; size: 16; text: ""; } #b:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 430px; y: 18px; width: 144px; height: 38px; text: { text: "切换开关"; font: "asset/base/font/set/bold"; size: 14; align_x: Center; align_y: Center; } } }
    #r8:color { x: 1236px; y: 294px; width: 596px; height: 74px; color: #1d1f2cff; rounding: Uniform { rounding: 8; } #l:label { @"asset/base/style/main#bold_label"; x: 18px; y: 20px; width: 360px; height: 34px; size: 16; text: ""; } #b:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 430px; y: 18px; width: 144px; height: 38px; text: { text: "切换开关"; font: "asset/base/font/set/bold"; size: 14; align_x: Center; align_y: Center; } } }

    #voice_card:color {
      x: 0px; y: 392px; width: 1832px; height: 180px;
      color: #1d1f2cff; rounding: Uniform { rounding: 10; }
      #t:label { @"asset/base/style/main#bold_label"; x: 20px; y: 16px; width: 900px; height: 28px; size: 18; color: #37d5b3ff; text: ""; }
      #b:color_icon_button { @"asset/base/style/main#secondary_button"; x: 1520px; y: 14px; width: 280px; height: 42px; text: { text: "开关外部自定义语音包"; font: "asset/base/font/set/bold"; size: 15; align_x: Center; align_y: Center; } }
      #hint:label { @"asset/base/style/main#label"; x: 20px; y: 62px; width: 1780px; height: 100px; size: 15; line_height: 24; color: #b6becdff; text: "将你自己的王者官方播报音频（.mp3 / .wav）放入 mods/kings_gorge/custom_voices/ 目录（如 game_start.mp3、tyrant_kill.mp3、overlord_kill.mp3、storm_dragon_spawn.mp3），即可自动接管播报；未放文件时自动回落至 100% 原创轻量提示音。"; }
    }
  }

  #page3:empty {
    width: 1832px;
    height: 654px;
    visible: false;

    #t0:color { x: 0px; y: 0px; width: 896px; height: 68px; color: #1d1f2cff; rounding: Uniform { rounding: 8; } #l:label { @"asset/base/style/main#bold_label"; x: 18px; y: 18px; width: 520px; height: 32px; size: 16; text: ""; } #m:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 640px; y: 15px; width: 100px; height: 38px; text: { text: "-10%"; font: "asset/base/font/set/bold"; size: 15; align_x: Center; align_y: Center; } } #p:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 760px; y: 15px; width: 100px; height: 38px; text: { text: "+10%"; font: "asset/base/font/set/bold"; size: 15; align_x: Center; align_y: Center; } } }
    #t1:color { x: 936px; y: 0px; width: 896px; height: 68px; color: #1d1f2cff; rounding: Uniform { rounding: 8; } #l:label { @"asset/base/style/main#bold_label"; x: 18px; y: 18px; width: 520px; height: 32px; size: 16; text: ""; } #m:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 640px; y: 15px; width: 100px; height: 38px; text: { text: "-10%"; font: "asset/base/font/set/bold"; size: 15; align_x: Center; align_y: Center; } } #p:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 760px; y: 15px; width: 100px; height: 38px; text: { text: "+10%"; font: "asset/base/font/set/bold"; size: 15; align_x: Center; align_y: Center; } } }
    #t2:color { x: 0px; y: 82px; width: 896px; height: 68px; color: #1d1f2cff; rounding: Uniform { rounding: 8; } #l:label { @"asset/base/style/main#bold_label"; x: 18px; y: 18px; width: 520px; height: 32px; size: 16; text: ""; } #m:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 640px; y: 15px; width: 100px; height: 38px; text: { text: "-10%"; font: "asset/base/font/set/bold"; size: 15; align_x: Center; align_y: Center; } } #p:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 760px; y: 15px; width: 100px; height: 38px; text: { text: "+10%"; font: "asset/base/font/set/bold"; size: 15; align_x: Center; align_y: Center; } } }
    #t3:color { x: 936px; y: 82px; width: 896px; height: 68px; color: #1d1f2cff; rounding: Uniform { rounding: 8; } #l:label { @"asset/base/style/main#bold_label"; x: 18px; y: 18px; width: 520px; height: 32px; size: 16; text: ""; } #m:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 640px; y: 15px; width: 100px; height: 38px; text: { text: "-10%"; font: "asset/base/font/set/bold"; size: 15; align_x: Center; align_y: Center; } } #p:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 760px; y: 15px; width: 100px; height: 38px; text: { text: "+10%"; font: "asset/base/font/set/bold"; size: 15; align_x: Center; align_y: Center; } } }
    #t4:color { x: 0px; y: 164px; width: 896px; height: 68px; color: #1d1f2cff; rounding: Uniform { rounding: 8; } #l:label { @"asset/base/style/main#bold_label"; x: 18px; y: 18px; width: 520px; height: 32px; size: 16; text: ""; } #m:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 640px; y: 15px; width: 100px; height: 38px; text: { text: "-10%"; font: "asset/base/font/set/bold"; size: 15; align_x: Center; align_y: Center; } } #p:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 760px; y: 15px; width: 100px; height: 38px; text: { text: "+10%"; font: "asset/base/font/set/bold"; size: 15; align_x: Center; align_y: Center; } } }
    #t5:color { x: 936px; y: 164px; width: 896px; height: 68px; color: #1d1f2cff; rounding: Uniform { rounding: 8; } #l:label { @"asset/base/style/main#bold_label"; x: 18px; y: 18px; width: 520px; height: 32px; size: 16; text: ""; } #m:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 640px; y: 15px; width: 100px; height: 38px; text: { text: "-10s"; font: "asset/base/font/set/bold"; size: 15; align_x: Center; align_y: Center; } } #p:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 760px; y: 15px; width: 100px; height: 38px; text: { text: "+10s"; font: "asset/base/font/set/bold"; size: 15; align_x: Center; align_y: Center; } } }
    #t6:color { x: 0px; y: 246px; width: 896px; height: 68px; color: #1d1f2cff; rounding: Uniform { rounding: 8; } #l:label { @"asset/base/style/main#bold_label"; x: 18px; y: 18px; width: 520px; height: 32px; size: 16; text: ""; } #m:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 640px; y: 15px; width: 100px; height: 38px; text: { text: "-10s"; font: "asset/base/font/set/bold"; size: 15; align_x: Center; align_y: Center; } } #p:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 760px; y: 15px; width: 100px; height: 38px; text: { text: "+10s"; font: "asset/base/font/set/bold"; size: 15; align_x: Center; align_y: Center; } } }
    #t7:color { x: 936px; y: 246px; width: 896px; height: 68px; color: #1d1f2cff; rounding: Uniform { rounding: 8; } #l:label { @"asset/base/style/main#bold_label"; x: 18px; y: 18px; width: 520px; height: 32px; size: 16; text: ""; } #m:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 640px; y: 15px; width: 100px; height: 38px; text: { text: "-5%"; font: "asset/base/font/set/bold"; size: 15; align_x: Center; align_y: Center; } } #p:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 760px; y: 15px; width: 100px; height: 38px; text: { text: "+5%"; font: "asset/base/font/set/bold"; size: 15; align_x: Center; align_y: Center; } } }
    #t8:color { x: 0px; y: 328px; width: 896px; height: 68px; color: #1d1f2cff; rounding: Uniform { rounding: 8; } #l:label { @"asset/base/style/main#bold_label"; x: 18px; y: 18px; width: 520px; height: 32px; size: 16; text: ""; } #m:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 640px; y: 15px; width: 100px; height: 38px; text: { text: "-10"; font: "asset/base/font/set/bold"; size: 15; align_x: Center; align_y: Center; } } #p:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 760px; y: 15px; width: 100px; height: 38px; text: { text: "+10"; font: "asset/base/font/set/bold"; size: 15; align_x: Center; align_y: Center; } } }
    #t9:color { x: 936px; y: 328px; width: 896px; height: 68px; color: #1d1f2cff; rounding: Uniform { rounding: 8; } #l:label { @"asset/base/style/main#bold_label"; x: 18px; y: 18px; width: 520px; height: 32px; size: 16; text: ""; } #m:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 640px; y: 15px; width: 100px; height: 38px; text: { text: "-3%"; font: "asset/base/font/set/bold"; size: 15; align_x: Center; align_y: Center; } } #p:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 760px; y: 15px; width: 100px; height: 38px; text: { text: "+3%"; font: "asset/base/font/set/bold"; size: 15; align_x: Center; align_y: Center; } } }
    #t10:color { x: 0px; y: 410px; width: 896px; height: 68px; color: #1d1f2cff; rounding: Uniform { rounding: 8; } #l:label { @"asset/base/style/main#bold_label"; x: 18px; y: 18px; width: 520px; height: 32px; size: 16; text: ""; } #m:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 640px; y: 15px; width: 100px; height: 38px; text: { text: "-3%"; font: "asset/base/font/set/bold"; size: 15; align_x: Center; align_y: Center; } } #p:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 760px; y: 15px; width: 100px; height: 38px; text: { text: "+3%"; font: "asset/base/font/set/bold"; size: 15; align_x: Center; align_y: Center; } } }

    #reset_btn:color_icon_button {
      @"asset/base/style/main#secondary_button";
      x: 936px; y: 422px; width: 320px; height: 46px;
      text: { text: "一键恢复王者标准默认数值"; font: "asset/base/font/set/bold"; size: 16; align_x: Center; align_y: Center; }
    }
  }
}
"##;

impl StrategyUiController {
    pub fn post_update(&self, ctx: &mut StableClient<'_>) {
        // Only run when native Strategy screen (`main.contents.strategy`) is mounted!
        if !ctx.ui_exists(STRAT_ROOT) {
            if let Ok(mut g) = self.inner.lock() {
                g.bound_once = false;
                g.active_tab = None;
            }
            return;
        }

        // Inject our 4-tab bar + 4 page container if missing (e.g., fresh entry to Strategy scene)
        let mut need_bind = false;
        if !ctx.ui_exists(KG_TABS_PATH) {
            let _ = ctx.ui_spawn_source(STRAT_ROOT, KG_TABS_SRC);
            need_bind = true;
        }
        if !ctx.ui_exists(KG_PAGES_PATH) {
            let _ = ctx.ui_spawn_source(STRAT_ROOT, KG_PAGES_SRC);
            need_bind = true;
        }

        let already_bound = self.inner.lock().map(|g| g.bound_once).unwrap_or(false);
        if need_bind || !already_bound {
            self.bind_all_handlers(ctx);
            if let Ok(mut g) = self.inner.lock() {
                g.bound_once = true;
                g.needs_refresh = true;
            }
        }

        // Detect if user clicked native Team / Personal tabs so we yield back seamlessly!
        let native_team_sel = ctx.ui_selectable_selected(NATIVE_TEAM_BTN).unwrap_or(false);
        let native_pers_sel = ctx.ui_selectable_selected(NATIVE_PERS_BTN).unwrap_or(false);
        let (active_tab, do_refresh) = {
            let Ok(mut g) = self.inner.lock() else { return };
            if g.active_tab.is_some() && (native_team_sel || native_pers_sel) {
                g.active_tab = None;
                g.needs_refresh = true;
            }
            let r = g.needs_refresh;
            g.needs_refresh = false;
            (g.active_tab, r)
        };

        if do_refresh {
            self.sync_ui_state(ctx, active_tab);
        }
    }

    fn bind_all_handlers(&self, ctx: &mut StableClient<'_>) {
        // 4 Top Tab Selectables
        for idx in 0..4 {
            let path = format!("{KG_TABS_PATH}.tab{idx}");
            let st = self.inner.clone();
            ctx.ui_register_click(&path, "", move |c| {
                if let Ok(mut g) = st.lock() {
                    if g.active_tab.is_none() {
                        for (i, n) in NATIVE_BODY_NODES.iter().enumerate() {
                            g.native_hidden_snapshot[i] = c.ui_visible(n).unwrap_or(false);
                        }
                    }
                    g.active_tab = Some(idx);
                    g.needs_refresh = true;
                }
                let _ = c.ui_set_selectable_selected(NATIVE_TEAM_BTN, false);
                let _ = c.ui_set_selectable_selected(NATIVE_PERS_BTN, false);
            });
        }

        // Page 0: Tactics buttons
        self.bind_cfg_btn(ctx, &format!("{KG_PAGES_PATH}.page0.card_dragon.btn"), |cfg| {
            cfg.tactics.dragon_focus = match cfg.tactics.dragon_focus {
                DragonFocus::TyrantFirst => DragonFocus::Balanced,
                DragonFocus::Balanced => DragonFocus::OverlordFirst,
                DragonFocus::OverlordFirst => DragonFocus::TyrantFirst,
            };
        });
        self.bind_cfg_btn(ctx, &format!("{KG_PAGES_PATH}.page0.card_dragon.sub_btn"), |cfg| {
            cfg.tactics.early_jungle = match cfg.tactics.early_jungle {
                EarlyJungleStyle::ProtectFarm => EarlyJungleStyle::Balanced,
                EarlyJungleStyle::Balanced => EarlyJungleStyle::AggressiveInvade,
                EarlyJungleStyle::AggressiveInvade => EarlyJungleStyle::ProtectFarm,
            };
        });
        self.bind_cfg_btn(ctx, &format!("{KG_PAGES_PATH}.page0.card_buff.btn"), |cfg| {
            cfg.tactics.buff_handoff = match cfg.tactics.buff_handoff {
                BuffHandoff::KeepForJungle => BuffHandoff::ShareAfter10m,
                BuffHandoff::ShareAfter10m => BuffHandoff::KeepForJungle,
            };
        });
        self.bind_cfg_btn(ctx, &format!("{KG_PAGES_PATH}.page0.card_buff.sub_btn"), |cfg| {
            cfg.tactics.storm_dragon_style = match cfg.tactics.storm_dragon_style {
                StormDragonStyle::AggressiveStart => StormDragonStyle::Balanced,
                StormDragonStyle::Balanced => StormDragonStyle::SafeSteal,
                StormDragonStyle::SafeSteal => StormDragonStyle::AggressiveStart,
            };
        });
        self.bind_cfg_btn(ctx, &format!("{KG_PAGES_PATH}.page0.card_portal.btn"), |cfg| {
            cfg.tactics.portal_aggression = match cfg.tactics.portal_aggression {
                AggressionLevel::Low => AggressionLevel::Balanced,
                AggressionLevel::Balanced => AggressionLevel::High,
                AggressionLevel::High => AggressionLevel::Low,
            };
        });
        self.bind_cfg_btn(ctx, &format!("{KG_PAGES_PATH}.page0.card_portal.sub_btn"), |cfg| {
            cfg.tactics.river_contest = match cfg.tactics.river_contest {
                AggressionLevel::Low => AggressionLevel::Balanced,
                AggressionLevel::Balanced => AggressionLevel::High,
                AggressionLevel::High => AggressionLevel::Low,
            };
        });

        // Page 1: Summoner Spells
        self.bind_cfg_btn(ctx, &format!("{KG_PAGES_PATH}.page1.hdr.btn_en"), |cfg| {
            cfg.summoner.enabled = !cfg.summoner.enabled;
        });
        self.bind_cfg_btn(ctx, &format!("{KG_PAGES_PATH}.page1.hdr.btn_auto"), |cfg| {
            cfg.summoner.auto_assign = !cfg.summoner.auto_assign;
        });
        for lane in 0..5 {
            self.bind_cfg_btn(ctx, &format!("{KG_PAGES_PATH}.page1.lane{lane}.b"), move |cfg| {
                cfg.summoner.auto_assign = false;
                cfg.summoner.lane_spells[lane] = cfg.summoner.lane_spells[lane].next();
            });
        }

        // Page 2: Rules & Pacing & Custom Voice Toggle
        self.bind_cfg_btn(ctx, &format!("{KG_PAGES_PATH}.page2.pace_card.btn"), |cfg| {
            cfg.rules.pace = match cfg.rules.pace {
                PacePreset::Standard => PacePreset::FastHalf,
                PacePreset::FastHalf => PacePreset::Standard,
            };
        });
        for idx in 0..9 {
            self.bind_cfg_btn(ctx, &format!("{KG_PAGES_PATH}.page2.r{idx}.b"), move |cfg| match idx {
                0 => cfg.rules.red_blue_buff = !cfg.rules.red_blue_buff,
                1 => cfg.rules.tower_rules_and_heal = !cfg.rules.tower_rules_and_heal,
                2 => cfg.rules.siege_and_super = !cfg.rules.siege_and_super,
                3 => cfg.rules.epic_dragons = !cfg.rules.epic_dragons,
                4 => cfg.rules.portal_and_spirit = !cfg.rules.portal_and_spirit,
                5 => cfg.rules.red_falcon = !cfg.rules.red_falcon,
                6 => cfg.rules.vision_spirit = !cfg.rules.vision_spirit,
                7 => cfg.rules.banners = !cfg.rules.banners,
                _ => cfg.rules.sfx = !cfg.rules.sfx,
            });
        }
        self.bind_cfg_btn(ctx, &format!("{KG_PAGES_PATH}.page2.voice_card.b"), |cfg| {
            cfg.rules.custom_voices = !cfg.rules.custom_voices;
        });

        // Page 3: Stat Tuning steppers & Reset button
        for idx in 0..11 {
            self.bind_cfg_btn(ctx, &format!("{KG_PAGES_PATH}.page3.t{idx}.m"), move |cfg| adjust_tuning(cfg, idx, -1));
            self.bind_cfg_btn(ctx, &format!("{KG_PAGES_PATH}.page3.t{idx}.p"), move |cfg| adjust_tuning(cfg, idx, 1));
        }
        self.bind_cfg_btn(ctx, &format!("{KG_PAGES_PATH}.page3.reset_btn"), |cfg| {
            cfg.tuning = KingsGorgeConfig::default().tuning;
        });
    }

    fn bind_cfg_btn(&self, ctx: &mut StableClient<'_>, path: &str, f: impl Fn(&mut KingsGorgeConfig) + Send + Sync + 'static) {
        let st = self.inner.clone();
        ctx.ui_register_click(path, "", move |_c| {
            update_global_config(&f);
            if let Ok(mut g) = st.lock() {
                g.needs_refresh = true;
            }
        });
    }

    fn sync_ui_state(&self, ctx: &mut StableClient<'_>, active_tab: Option<usize>) {
        // Sync tab selected visual state
        for i in 0..4 {
            let _ = ctx.ui_set_selectable_selected(&format!("{KG_TABS_PATH}.tab{i}"), active_tab == Some(i));
        }

        if let Some(tab) = active_tab {
            for n in NATIVE_BODY_NODES {
                let _ = ctx.ui_set_visible(n, false);
            }
            let _ = ctx.ui_set_visible(KG_PAGES_PATH, true);
            for i in 0..4 {
                let _ = ctx.ui_set_visible(&format!("{KG_PAGES_PATH}.page{i}"), i == tab);
            }
            let cfg = load_global_config();
            refresh_page_labels(ctx, &cfg);
            let desc = match tab {
                0 => "【峡谷运营】调整我方 AI 在王者峡谷中的双龙优先级、前期防反野、10 分钟后让蓝让红、对抗路传送支援与风暴龙王决战策略。",
                1 => "【召唤师技能】支持 10 种王者召唤师技能（闪现/惩击/终结/净化/治疗/弱化/狂暴/疾跑/干扰/晕眩），默认按英雄属性与分路智能分配，也可手动按路指定。",
                2 => "【峡谷规则】一键切换王者标准时间轴（4:00 双龙 / 10:00 暗影 / 20:00 龙王）与 0.5x 速通预设，逐项开关局内机制与外部自定义语音包。",
                _ => "【数值微调】精细调节防御塔、水晶、野怪、兵线与红蓝 Buff（持续时长、刷新间隔、减 CD%、红灼烧真伤与减速）参数，实时写入 JSON 配置文件。",
            };
            let _ = ctx.ui_set_text(NATIVE_DESC, desc);
        } else {
            let _ = ctx.ui_set_visible(KG_PAGES_PATH, false);
            if let Ok(g) = self.inner.lock() {
                for (i, n) in NATIVE_BODY_NODES.iter().enumerate() {
                    if g.native_hidden_snapshot[i] {
                        let _ = ctx.ui_set_visible(n, true);
                    }
                }
            }
        }
    }
}

fn adjust_tuning(cfg: &mut KingsGorgeConfig, idx: usize, dir: i32) {
    let step = |cur: u32, delta: i32, lo: u32, hi: u32| -> u32 {
        (cur as i32 + delta).clamp(lo as i32, hi as i32) as u32
    };
    let t = &mut cfg.tuning;
    match idx {
        0 => t.tower_hp_pct = step(t.tower_hp_pct, dir * 10, 50, 200),
        1 => t.tower_atk_pct = step(t.tower_atk_pct, dir * 10, 50, 200),
        2 => t.crystal_hp_pct = step(t.crystal_hp_pct, dir * 10, 50, 200),
        3 => t.jungle_hp_pct = step(t.jungle_hp_pct, dir * 10, 50, 200),
        4 => t.minion_hp_pct = step(t.minion_hp_pct, dir * 10, 50, 200),
        5 => t.buff_duration_sec = step(t.buff_duration_sec, dir * 10, 40, 120),
        6 => t.buff_respawn_sec = step(t.buff_respawn_sec, dir * 10, 45, 150),
        7 => t.blue_cdr_pct = step(t.blue_cdr_pct, dir * 5, 10, 35),
        8 => t.red_burn_dmg = step(t.red_burn_dmg, dir * 10, 20, 120),
        9 => t.red_slow_pct = step(t.red_slow_pct, dir * 3, 10, 35),
        _ => t.heal_pack_pct = step(t.heal_pack_pct, dir * 3, 8, 30),
    }
}

fn refresh_page_labels(ctx: &mut StableClient<'_>, cfg: &KingsGorgeConfig) {
    // Page 0
    let _ = ctx.ui_set_text(&format!("{KG_PAGES_PATH}.page0.card_dragon.v"), match cfg.tactics.dragon_focus {
        DragonFocus::TyrantFirst => "当前：暴君优先（前期控暴君打架滚雪球）",
        DragonFocus::Balanced => "当前：均衡控龙（视分路优劣灵活开龙）",
        DragonFocus::OverlordFirst => "当前：主宰优先（主宰先锋推塔压制）",
    });
    let _ = ctx.ui_set_text(&format!("{KG_PAGES_PATH}.page0.card_dragon.sub_v"), match cfg.tactics.early_jungle {
        EarlyJungleStyle::ProtectFarm => "当前：稳健护野（优先保红蓝 Buff 完整 6 组刷野）",
        EarlyJungleStyle::Balanced => "当前：均衡开野（兼顾刷野与边路反蹲）",
        EarlyJungleStyle::AggressiveInvade => "当前：强势反野（主动联动入侵敌方红蓝区）",
    });
    let _ = ctx.ui_set_text(&format!("{KG_PAGES_PATH}.page0.card_buff.v"), match cfg.tactics.buff_handoff {
        BuffHandoff::KeepForJungle => "当前：打野全程自留红蓝 Buff",
        BuffHandoff::ShareAfter10m => "当前：10 分钟后让蓝给中单 / 让红给发育路（推荐）",
    });
    let _ = ctx.ui_set_text(&format!("{KG_PAGES_PATH}.page0.card_buff.sub_v"), match cfg.tactics.storm_dragon_style {
        StormDragonStyle::AggressiveStart => "当前：果断开龙（20 分钟直接集结逼团拿龙王）",
        StormDragonStyle::Balanced => "当前：视野拉扯（找机会开龙或反打）",
        StormDragonStyle::SafeSteal => "当前：稳健防偷（优先清线保高地，寻机抢惩）",
    });
    let _ = ctx.ui_set_text(&format!("{KG_PAGES_PATH}.page0.card_portal.v"), match cfg.tactics.portal_aggression {
        AggressionLevel::Low => "当前：保守带线（仅大团必援时使用法阵）",
        AggressionLevel::Balanced => "当前：均衡支援（下路/暴君起团时传送支援）",
        AggressionLevel::High => "当前：积极游走（法阵就绪即寻找传送机会）",
    });
    let _ = ctx.ui_set_text(&format!("{KG_PAGES_PATH}.page0.card_portal.sub_v"), match cfg.tactics.river_contest {
        AggressionLevel::Low => "当前：以稳为主（不强争河道中立怪）",
        AggressionLevel::Balanced => "当前：均衡争夺（线权优势时积极拿下空间之灵与红隼）",
        AggressionLevel::High => "当前：高优先必争（边路与打野优先抢占河道经济）",
    });

    // Page 1
    let st_txt = format!(
        "系统状态：{}  |  分配方式：{}",
        if cfg.summoner.enabled { "已启用" } else { "已关闭" },
        if cfg.summoner.auto_assign { "按英雄定位智能自动匹配" } else { "按下方五路配置固定分配" }
    );
    let _ = ctx.ui_set_text(&format!("{KG_PAGES_PATH}.page1.hdr.st"), &st_txt);
    for lane in 0..5 {
        let sp = cfg.summoner.lane_spells[lane];
        let txt = if cfg.summoner.auto_assign {
            format!("智能自动 (手动默认: {} / {})", sp.name_sc(), sp.name_en())
        } else {
            format!("{} ({}) · 冷却 {}s", sp.name_sc(), sp.name_en(), sp.cooldown_sec())
        };
        let _ = ctx.ui_set_text(&format!("{KG_PAGES_PATH}.page1.lane{lane}.v"), &txt);
    }

    // Page 2
    let _ = ctx.ui_set_text(&format!("{KG_PAGES_PATH}.page2.pace_card.v"), match cfg.rules.pace {
        PacePreset::Standard => "当前：王者标准时间轴（0:30 红蓝/红隼 · 1:00 空间之灵/血包 · 4:00 暴君主宰/弩车 · 10:00 暗影/炮车 · 20:00 风暴龙王）",
        PacePreset::FastHalf => "当前：0.5x 速通预设（0:15 红蓝/红隼 · 0:30 空间之灵/血包 · 2:00 暴君主宰/弩车 · 5:00 暗影/炮车 · 10:00 风暴龙王）",
    });
    let rule_rows = [
        ("红蓝 Buff 体系 (减CD/灼烧/转移)", cfg.rules.red_blue_buff),
        ("4 分钟塔保 / 防偷塔 / 血包 / 水晶回血", cfg.rules.tower_rules_and_heal),
        ("兵线弩车 / 炮车 / 破高地超级兵", cfg.rules.siege_and_super),
        ("暴君 / 主宰 / 暗影进化 / 风暴龙王", cfg.rules.epic_dragons),
        ("对抗路空间之灵 + 原初法阵传送", cfg.rules.portal_and_spirit),
        ("发育路红隼 (击退 + 全队赏金)", cfg.rules.red_falcon),
        ("边路二塔破后巡逻「视野之灵」", cfg.rules.vision_spirit),
        ("局内顶部王者播报横幅", cfg.rules.banners),
        ("内置原创轻量局内提示音效", cfg.rules.sfx),
    ];
    for (i, (label, on)) in rule_rows.iter().enumerate() {
        let _ = ctx.ui_set_text(
            &format!("{KG_PAGES_PATH}.page2.r{i}.l"),
            &format!("{label}：[{}]", if *on { "开" } else { "关" }),
        );
    }
    let vc = count_custom_voices();
    let _ = ctx.ui_set_text(
        &format!("{KG_PAGES_PATH}.page2.voice_card.t"),
        &format!(
            "外部自定义语音包：[{}]  ·  当前在 custom_voices/ 检测到 {} 个音频文件",
            if cfg.rules.custom_voices { "已启用" } else { "已关闭" },
            vc
        ),
    );

    // Page 3
    let t = &cfg.tuning;
    let tunings = [
        format!("防御塔生命倍率：{}%", t.tower_hp_pct),
        format!("防御塔攻击倍率：{}%", t.tower_atk_pct),
        format!("水晶生命倍率：{}%", t.crystal_hp_pct),
        format!("野怪生命倍率：{}%", t.jungle_hp_pct),
        format!("攻城车 / 先锋 / 超级兵生命倍率：{}%", t.minion_hp_pct),
        format!("红蓝 Buff 持续时长：{} 秒", t.buff_duration_sec),
        format!("红蓝 Buff 重生间隔：{} 秒", t.buff_respawn_sec),
        format!("蓝 Buff 技能冷却缩减：{}%", t.blue_cdr_pct),
        format!("红 Buff 基础真实灼烧伤害：{}", t.red_burn_dmg),
        format!("红 Buff 普攻减速幅度：{}%", t.red_slow_pct),
        format!("一塔后血包回复比例：{}% 最大生命", t.heal_pack_pct),
    ];
    for (i, txt) in tunings.iter().enumerate() {
        let _ = ctx.ui_set_text(&format!("{KG_PAGES_PATH}.page3.t{i}.l"), txt);
    }
}
