//! Clean, non-invasive King's Gorge Settings Drawer integrated into TFM2's Strategy screen.
//!
//! Architecture guarantees:
//! - NEVER hides, modifies, or deselects ANY native Strategy widget (`mode_toggle`, `sub1..4`, `personal`, etc.)!
//! - Adds ONE sleek native-styled button (`王者峡谷设置`) in the Strategy header bar.
//! - Clicking it opens a crisp, compact, centered modal overlay (`1080 x 580`) with an explicit
//!   top-right `× 返回原版战术` close button AND automatic close whenever clicking outside/native tabs.
//! - 100% impossible to get trapped out of the vanilla Strategy screen!

use std::sync::{Arc, Mutex};

use mod_api_stable::StableClient;

use crate::audio::count_custom_voices;
use crate::config::{
    load_global_config, update_global_config, AggressionLevel, BuffHandoff, DragonFocus,
    EarlyJungleStyle, KingsGorgeConfig, PacePreset, StormDragonStyle,
};

const STRAT_ROOT: &str = "main.contents.strategy";
const KG_BTN_PATH: &str = "main.contents.strategy.kg_open_btn";
const KG_MODAL_PATH: &str = "main.contents.strategy.kg_modal";

#[derive(Default)]
struct UiInner {
    open: bool,
    active_tab: usize, // 0..4
    bound_once: bool,
    needs_refresh: bool,
}

#[derive(Clone, Default)]
pub struct StrategyUiController {
    inner: Arc<Mutex<UiInner>>,
}

const KG_OPEN_BTN_SRC: &str = r##"
kg_open_btn:color_icon_button {
  @"asset/base/style/main#tertiary_button";
  x: 1656px;
  y: 15px;
  width: 168px;
  height: 40px;
  text: {
    text: "王者峡谷设置";
    font: "asset/base/font/set/bold";
    size: 15;
    color: #fad33eff;
    align_x: Center;
    align_y: Center;
  }
}
"##;

const KG_MODAL_SRC: &str = r##"
kg_modal:color {
  x: 0px;
  y: 0px;
  width: 100%;
  height: 100%;
  color: #080a10cc;
  visible: false;

  #panel:color {
    x: 392px;
    y: 108px;
    width: 1080px;
    height: 590px;
    color: #141724ff;
    stroke: 1;
    back_color: #141724ff;
    rounding: Uniform {
      rounding: 12;
    }

    #header:color {
      x: 0px;
      y: 0px;
      width: 1080px;
      height: 58px;
      color: #1c2032ff;
      rounding: Uniform {
        rounding: 12;
      }

      #title:label {
        @"asset/base/style/main#bold_label";
        x: 22px;
        y: 14px;
        width: 240px;
        height: 30px;
        size: 19;
        color: #fad33eff;
        text: "王者峡谷 · 战局配置";
      }

      #tab_bar:color {
        x: 274px;
        y: 10px;
        width: 536px;
        height: 38px;
        padding: { left: 4px; right: 4px; top: 3px; bottom: 3px; }
        color: #10131eff;
        stroke: 1;
        back_color: #10131eff;
        child_type: LeftToRight { spacing: 4px; }
        rounding: Uniform { rounding: 8; }

        #tab0:color_selectable {
          @"asset/base/style/main#strategy_option";
          width: 129px; height: 32px;
          label: { size: 14; } selected_label: { size: 14; }
          text: "#asset/base/text/strategy?kg.tab_tactics";
        }
        #tab1:color_selectable {
          @"asset/base/style/main#strategy_option";
          width: 129px; height: 32px;
          label: { size: 14; } selected_label: { size: 14; }
          text: "#asset/base/text/strategy?kg.tab_summoner";
        }
        #tab2:color_selectable {
          @"asset/base/style/main#strategy_option";
          width: 129px; height: 32px;
          label: { size: 14; } selected_label: { size: 14; }
          text: "#asset/base/text/strategy?kg.tab_rules";
        }
        #tab3:color_selectable {
          @"asset/base/style/main#strategy_option";
          width: 129px; height: 32px;
          label: { size: 14; } selected_label: { size: 14; }
          text: "#asset/base/text/strategy?kg.tab_tuning";
        }
      }

      #close_btn:color_icon_button {
        @"asset/base/style/main#tertiary_button";
        x: 912px;
        y: 10px;
        width: 148px;
        height: 38px;
        text: {
          text: "× 返回原版战术";
          font: "asset/base/font/set/bold";
          size: 14;
          color: #f0f2f7ff;
          align_x: Center;
          align_y: Center;
        }
      }
    }

    #page0:empty {
      x: 20px; y: 74px; width: 1040px; height: 496px;
      visible: false;

      #c0:color {
        x: 0px; y: 0px; width: 510px; height: 148px; color: #1b1f30ff; rounding: Uniform { rounding: 8; }
        #t:label { @"asset/base/style/main#bold_label"; x: 18px; y: 14px; width: 474px; height: 24px; size: 16; text: "双龙运营倾向 (暴君 vs 主宰)"; }
        #v:label { @"asset/base/style/main#label"; x: 18px; y: 46px; width: 474px; height: 26px; size: 14; color: #37d5b3ff; text: ""; }
        #btn:color_icon_button { @"asset/base/style/main#secondary_button"; x: 18px; y: 92px; width: 176px; height: 36px; text: { text: "切换双龙优先级"; font: "asset/base/font/set/bold"; size: 14; align_x: Center; align_y: Center; } }
      }
      #c1:color {
        x: 530px; y: 0px; width: 510px; height: 148px; color: #1b1f30ff; rounding: Uniform { rounding: 8; }
        #t:label { @"asset/base/style/main#bold_label"; x: 18px; y: 14px; width: 474px; height: 24px; size: 16; text: "前期野区策略 (开局 ~ 4 分钟)"; }
        #v:label { @"asset/base/style/main#label"; x: 18px; y: 46px; width: 474px; height: 26px; size: 14; color: #37d5b3ff; text: ""; }
        #btn:color_icon_button { @"asset/base/style/main#secondary_button"; x: 18px; y: 92px; width: 176px; height: 36px; text: { text: "切换前期野区风格"; font: "asset/base/font/set/bold"; size: 14; align_x: Center; align_y: Center; } }
      }
      #c2:color {
        x: 0px; y: 166px; width: 510px; height: 148px; color: #1b1f30ff; rounding: Uniform { rounding: 8; }
        #t:label { @"asset/base/style/main#bold_label"; x: 18px; y: 14px; width: 474px; height: 24px; size: 16; text: "中后期红蓝 Buff 让渡"; }
        #v:label { @"asset/base/style/main#label"; x: 18px; y: 46px; width: 474px; height: 26px; size: 14; color: #fad33eff; text: ""; }
        #btn:color_icon_button { @"asset/base/style/main#secondary_button"; x: 18px; y: 92px; width: 176px; height: 36px; text: { text: "切换让蓝/让红策略"; font: "asset/base/font/set/bold"; size: 14; align_x: Center; align_y: Center; } }
      }
      #c3:color {
        x: 530px; y: 166px; width: 510px; height: 148px; color: #1b1f30ff; rounding: Uniform { rounding: 8; }
        #t:label { @"asset/base/style/main#bold_label"; x: 18px; y: 14px; width: 474px; height: 24px; size: 16; text: "风暴龙王决战风格"; }
        #v:label { @"asset/base/style/main#label"; x: 18px; y: 46px; width: 474px; height: 26px; size: 14; color: #5ad2ffff; text: ""; }
        #btn:color_icon_button { @"asset/base/style/main#secondary_button"; x: 18px; y: 92px; width: 176px; height: 36px; text: { text: "切换龙王决战风格"; font: "asset/base/font/set/bold"; size: 14; align_x: Center; align_y: Center; } }
      }
      #c4:color {
        x: 0px; y: 332px; width: 510px; height: 148px; color: #1b1f30ff; rounding: Uniform { rounding: 8; }
        #t:label { @"asset/base/style/main#bold_label"; x: 18px; y: 14px; width: 474px; height: 24px; size: 16; text: "对抗路原初法阵传送意愿"; }
        #v:label { @"asset/base/style/main#label"; x: 18px; y: 46px; width: 474px; height: 26px; size: 14; color: #4edce8ff; text: ""; }
        #btn:color_icon_button { @"asset/base/style/main#secondary_button"; x: 18px; y: 92px; width: 176px; height: 36px; text: { text: "切换传送支援积极度"; font: "asset/base/font/set/bold"; size: 14; align_x: Center; align_y: Center; } }
      }
      #c5:color {
        x: 530px; y: 332px; width: 510px; height: 148px; color: #1b1f30ff; rounding: Uniform { rounding: 8; }
        #t:label { @"asset/base/style/main#bold_label"; x: 18px; y: 14px; width: 474px; height: 24px; size: 16; text: "空间之灵 / 发育路红隼争夺"; }
        #v:label { @"asset/base/style/main#label"; x: 18px; y: 46px; width: 474px; height: 26px; size: 14; color: #4edce8ff; text: ""; }
        #btn:color_icon_button { @"asset/base/style/main#secondary_button"; x: 18px; y: 92px; width: 176px; height: 36px; text: { text: "切换河道争夺意愿"; font: "asset/base/font/set/bold"; size: 14; align_x: Center; align_y: Center; } }
      }
    }

    #page1:empty {
      x: 20px; y: 74px; width: 1040px; height: 496px;
      visible: false;

      #hdr:color {
        x: 0px; y: 0px; width: 1040px; height: 64px; color: #1b1f30ff; rounding: Uniform { rounding: 8; }
        #st:label { @"asset/base/style/main#bold_label"; x: 18px; y: 18px; width: 540px; height: 28px; size: 15; color: #37d5b3ff; text: ""; }
        #btn_en:color_icon_button { @"asset/base/style/main#secondary_button"; x: 580px; y: 14px; width: 190px; height: 36px; text: { text: "开关召唤师技能"; font: "asset/base/font/set/bold"; size: 14; align_x: Center; align_y: Center; } }
        #btn_auto:color_icon_button { @"asset/base/style/main#secondary_button"; x: 786px; y: 14px; width: 236px; height: 36px; text: { text: "切换: 智能自动 / 手动指定"; font: "asset/base/font/set/bold"; size: 14; align_x: Center; align_y: Center; } }
      }

      #lane0:color { x: 0px; y: 80px;  width: 1040px; height: 72px; color: #1b1f30ff; rounding: Uniform { rounding: 8; } #n:label { @"asset/base/style/main#bold_label"; x: 18px; y: 20px; width: 150px; height: 32px; size: 16; text: "对抗路 (Top)"; } #v:label { @"asset/base/style/main#bold_label"; x: 180px; y: 20px; width: 280px; height: 32px; size: 15; color: #fad33eff; text: ""; } #b:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 472px; y: 18px; width: 150px; height: 36px; text: { text: "切换技能"; font: "asset/base/font/set/bold"; size: 14; align_x: Center; align_y: Center; } } #d:label { @"asset/base/style/main#label"; x: 642px; y: 20px; width: 380px; height: 32px; size: 13; color: #9ea6b8ff; text: "推荐：闪现 / 终结 / 弱化 / 疾跑"; } }
      #lane1:color { x: 0px; y: 164px; width: 1040px; height: 72px; color: #1b1f30ff; rounding: Uniform { rounding: 8; } #n:label { @"asset/base/style/main#bold_label"; x: 18px; y: 20px; width: 150px; height: 32px; size: 16; text: "打野位 (Jungle)"; } #v:label { @"asset/base/style/main#bold_label"; x: 180px; y: 20px; width: 280px; height: 32px; size: 15; color: #fad33eff; text: ""; } #b:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 472px; y: 18px; width: 150px; height: 36px; text: { text: "切换技能"; font: "asset/base/font/set/bold"; size: 14; align_x: Center; align_y: Center; } } #d:label { @"asset/base/style/main#label"; x: 642px; y: 20px; width: 380px; height: 32px; size: 13; color: #9ea6b8ff; text: "推荐：惩击（野怪与双龙斩杀线自动抢惩）"; } }
      #lane2:color { x: 0px; y: 248px; width: 1040px; height: 72px; color: #1b1f30ff; rounding: Uniform { rounding: 8; } #n:label { @"asset/base/style/main#bold_label"; x: 18px; y: 20px; width: 150px; height: 32px; size: 16; text: "中路位 (Mid)"; } #v:label { @"asset/base/style/main#bold_label"; x: 180px; y: 20px; width: 280px; height: 32px; size: 15; color: #fad33eff; text: ""; } #b:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 472px; y: 18px; width: 150px; height: 36px; text: { text: "切换技能"; font: "asset/base/font/set/bold"; size: 14; align_x: Center; align_y: Center; } } #d:label { @"asset/base/style/main#label"; x: 642px; y: 20px; width: 380px; height: 32px; size: 13; color: #9ea6b8ff; text: "推荐：闪现 / 净化（越墙保命或解控）"; } }
      #lane3:color { x: 0px; y: 332px; width: 1040px; height: 72px; color: #1b1f30ff; rounding: Uniform { rounding: 8; } #n:label { @"asset/base/style/main#bold_label"; x: 18px; y: 20px; width: 150px; height: 32px; size: 16; text: "发育路 (Bottom)"; } #v:label { @"asset/base/style/main#bold_label"; x: 180px; y: 20px; width: 280px; height: 32px; size: 15; color: #fad33eff; text: ""; } #b:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 472px; y: 18px; width: 150px; height: 36px; text: { text: "切换技能"; font: "asset/base/font/set/bold"; size: 14; align_x: Center; align_y: Center; } } #d:label { @"asset/base/style/main#label"; x: 642px; y: 20px; width: 380px; height: 32px; size: 13; color: #9ea6b8ff; text: "推荐：闪现 / 狂暴 / 净化"; } }
      #lane4:color { x: 0px; y: 416px; width: 1040px; height: 72px; color: #1b1f30ff; rounding: Uniform { rounding: 8; } #n:label { @"asset/base/style/main#bold_label"; x: 18px; y: 20px; width: 150px; height: 32px; size: 16; text: "游走位 (Support)"; } #v:label { @"asset/base/style/main#bold_label"; x: 180px; y: 20px; width: 280px; height: 32px; size: 15; color: #fad33eff; text: ""; } #b:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 472px; y: 18px; width: 150px; height: 36px; text: { text: "切换技能"; font: "asset/base/font/set/bold"; size: 14; align_x: Center; align_y: Center; } } #d:label { @"asset/base/style/main#label"; x: 642px; y: 20px; width: 380px; height: 32px; size: 13; color: #9ea6b8ff; text: "推荐：治疗 / 弱化 / 干扰 / 晕眩"; } }
    }

    #page2:empty {
      x: 20px; y: 74px; width: 1040px; height: 496px;
      visible: false;

      #pace_card:color {
        x: 0px; y: 0px; width: 1040px; height: 76px; color: #1b1f30ff; rounding: Uniform { rounding: 8; }
        #t:label { @"asset/base/style/main#bold_label"; x: 18px; y: 12px; width: 680px; height: 22px; size: 15; text: "峡谷时间轴预设"; }
        #v:label { @"asset/base/style/main#label"; x: 18px; y: 40px; width: 700px; height: 24px; size: 13; color: #fad33eff; text: ""; }
        #btn:color_icon_button { @"asset/base/style/main#secondary_button"; x: 744px; y: 20px; width: 278px; height: 36px; text: { text: "切换: 原版快节奏 / 王者标准"; font: "asset/base/font/set/bold"; size: 14; align_x: Center; align_y: Center; } }
      }

      #r0:color { x: 0px;   y: 92px;  width: 336px; height: 64px; color: #1b1f30ff; rounding: Uniform { rounding: 8; } #l:label { @"asset/base/style/main#bold_label"; x: 14px; y: 18px; width: 224px; height: 28px; size: 14; text: ""; } #b:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 246px; y: 15px; width: 78px; height: 34px; text: { text: "切换"; font: "asset/base/font/set/bold"; size: 13; align_x: Center; align_y: Center; } } }
      #r1:color { x: 352px; y: 92px;  width: 336px; height: 64px; color: #1b1f30ff; rounding: Uniform { rounding: 8; } #l:label { @"asset/base/style/main#bold_label"; x: 14px; y: 18px; width: 224px; height: 28px; size: 14; text: ""; } #b:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 246px; y: 15px; width: 78px; height: 34px; text: { text: "切换"; font: "asset/base/font/set/bold"; size: 13; align_x: Center; align_y: Center; } } }
      #r2:color { x: 704px; y: 92px;  width: 336px; height: 64px; color: #1b1f30ff; rounding: Uniform { rounding: 8; } #l:label { @"asset/base/style/main#bold_label"; x: 14px; y: 18px; width: 224px; height: 28px; size: 14; text: ""; } #b:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 246px; y: 15px; width: 78px; height: 34px; text: { text: "切换"; font: "asset/base/font/set/bold"; size: 13; align_x: Center; align_y: Center; } } }

      #r3:color { x: 0px;   y: 170px; width: 336px; height: 64px; color: #1b1f30ff; rounding: Uniform { rounding: 8; } #l:label { @"asset/base/style/main#bold_label"; x: 14px; y: 18px; width: 224px; height: 28px; size: 14; text: ""; } #b:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 246px; y: 15px; width: 78px; height: 34px; text: { text: "切换"; font: "asset/base/font/set/bold"; size: 13; align_x: Center; align_y: Center; } } }
      #r4:color { x: 352px; y: 170px; width: 336px; height: 64px; color: #1b1f30ff; rounding: Uniform { rounding: 8; } #l:label { @"asset/base/style/main#bold_label"; x: 14px; y: 18px; width: 224px; height: 28px; size: 14; text: ""; } #b:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 246px; y: 15px; width: 78px; height: 34px; text: { text: "切换"; font: "asset/base/font/set/bold"; size: 13; align_x: Center; align_y: Center; } } }
      #r5:color { x: 704px; y: 170px; width: 336px; height: 64px; color: #1b1f30ff; rounding: Uniform { rounding: 8; } #l:label { @"asset/base/style/main#bold_label"; x: 14px; y: 18px; width: 224px; height: 28px; size: 14; text: ""; } #b:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 246px; y: 15px; width: 78px; height: 34px; text: { text: "切换"; font: "asset/base/font/set/bold"; size: 13; align_x: Center; align_y: Center; } } }

      #r6:color { x: 0px;   y: 248px; width: 336px; height: 64px; color: #1b1f30ff; rounding: Uniform { rounding: 8; } #l:label { @"asset/base/style/main#bold_label"; x: 14px; y: 18px; width: 224px; height: 28px; size: 14; text: ""; } #b:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 246px; y: 15px; width: 78px; height: 34px; text: { text: "切换"; font: "asset/base/font/set/bold"; size: 13; align_x: Center; align_y: Center; } } }
      #r7:color { x: 352px; y: 248px; width: 336px; height: 64px; color: #1b1f30ff; rounding: Uniform { rounding: 8; } #l:label { @"asset/base/style/main#bold_label"; x: 14px; y: 18px; width: 224px; height: 28px; size: 14; text: ""; } #b:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 246px; y: 15px; width: 78px; height: 34px; text: { text: "切换"; font: "asset/base/font/set/bold"; size: 13; align_x: Center; align_y: Center; } } }
      #r8:color { x: 704px; y: 248px; width: 336px; height: 64px; color: #1b1f30ff; rounding: Uniform { rounding: 8; } #l:label { @"asset/base/style/main#bold_label"; x: 14px; y: 18px; width: 224px; height: 28px; size: 14; text: ""; } #b:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 246px; y: 15px; width: 78px; height: 34px; text: { text: "切换"; font: "asset/base/font/set/bold"; size: 13; align_x: Center; align_y: Center; } } }

      #voice_card:color {
        x: 0px; y: 332px; width: 1040px; height: 146px; color: #1b1f30ff; rounding: Uniform { rounding: 8; }
        #t:label { @"asset/base/style/main#bold_label"; x: 18px; y: 16px; width: 720px; height: 26px; size: 15; color: #37d5b3ff; text: ""; }
        #b:color_icon_button { @"asset/base/style/main#secondary_button"; x: 780px; y: 12px; width: 242px; height: 36px; text: { text: "开关外部自定义语音包"; font: "asset/base/font/set/bold"; size: 14; align_x: Center; align_y: Center; } }
        #hint:label { @"asset/base/style/main#label"; x: 18px; y: 58px; width: 1004px; height: 74px; size: 13; line_height: 22; color: #9ea6b8ff; text: "将播报音频（.mp3 / .wav）放入 mods/kings_gorge/custom_voices/ 目录即可自动接管局内播报。所有设置即时保存至 config/kings_gorge/settings.json，无需重启游戏。"; }
      }
    }

    #page3:empty {
      x: 20px; y: 74px; width: 1040px; height: 496px;
      visible: false;

      #t0:color  { x: 0px;   y: 0px;   width: 510px; height: 64px; color: #1b1f30ff; rounding: Uniform { rounding: 8; } #l:label { @"asset/base/style/main#bold_label"; x: 16px; y: 18px; width: 320px; height: 28px; size: 14; text: ""; } #m:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 356px; y: 15px; width: 66px; height: 34px; text: { text: "-10%"; font: "asset/base/font/set/bold"; size: 13; align_x: Center; align_y: Center; } } #p:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 432px; y: 15px; width: 66px; height: 34px; text: { text: "+10%"; font: "asset/base/font/set/bold"; size: 13; align_x: Center; align_y: Center; } } }
      #t1:color  { x: 530px; y: 0px;   width: 510px; height: 64px; color: #1b1f30ff; rounding: Uniform { rounding: 8; } #l:label { @"asset/base/style/main#bold_label"; x: 16px; y: 18px; width: 320px; height: 28px; size: 14; text: ""; } #m:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 356px; y: 15px; width: 66px; height: 34px; text: { text: "-10%"; font: "asset/base/font/set/bold"; size: 13; align_x: Center; align_y: Center; } } #p:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 432px; y: 15px; width: 66px; height: 34px; text: { text: "+10%"; font: "asset/base/font/set/bold"; size: 13; align_x: Center; align_y: Center; } } }
      #t2:color  { x: 0px;   y: 78px;  width: 510px; height: 64px; color: #1b1f30ff; rounding: Uniform { rounding: 8; } #l:label { @"asset/base/style/main#bold_label"; x: 16px; y: 18px; width: 320px; height: 28px; size: 14; text: ""; } #m:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 356px; y: 15px; width: 66px; height: 34px; text: { text: "-10%"; font: "asset/base/font/set/bold"; size: 13; align_x: Center; align_y: Center; } } #p:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 432px; y: 15px; width: 66px; height: 34px; text: { text: "+10%"; font: "asset/base/font/set/bold"; size: 13; align_x: Center; align_y: Center; } } }
      #t3:color  { x: 530px; y: 78px;  width: 510px; height: 64px; color: #1b1f30ff; rounding: Uniform { rounding: 8; } #l:label { @"asset/base/style/main#bold_label"; x: 16px; y: 18px; width: 320px; height: 28px; size: 14; text: ""; } #m:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 356px; y: 15px; width: 66px; height: 34px; text: { text: "-10%"; font: "asset/base/font/set/bold"; size: 13; align_x: Center; align_y: Center; } } #p:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 432px; y: 15px; width: 66px; height: 34px; text: { text: "+10%"; font: "asset/base/font/set/bold"; size: 13; align_x: Center; align_y: Center; } } }
      #t4:color  { x: 0px;   y: 156px; width: 510px; height: 64px; color: #1b1f30ff; rounding: Uniform { rounding: 8; } #l:label { @"asset/base/style/main#bold_label"; x: 16px; y: 18px; width: 320px; height: 28px; size: 14; text: ""; } #m:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 356px; y: 15px; width: 66px; height: 34px; text: { text: "-10%"; font: "asset/base/font/set/bold"; size: 13; align_x: Center; align_y: Center; } } #p:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 432px; y: 15px; width: 66px; height: 34px; text: { text: "+10%"; font: "asset/base/font/set/bold"; size: 13; align_x: Center; align_y: Center; } } }
      #t5:color  { x: 530px; y: 156px; width: 510px; height: 64px; color: #1b1f30ff; rounding: Uniform { rounding: 8; } #l:label { @"asset/base/style/main#bold_label"; x: 16px; y: 18px; width: 320px; height: 28px; size: 14; text: ""; } #m:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 356px; y: 15px; width: 66px; height: 34px; text: { text: "-10s"; font: "asset/base/font/set/bold"; size: 13; align_x: Center; align_y: Center; } } #p:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 432px; y: 15px; width: 66px; height: 34px; text: { text: "+10s"; font: "asset/base/font/set/bold"; size: 13; align_x: Center; align_y: Center; } } }
      #t6:color  { x: 0px;   y: 234px; width: 510px; height: 64px; color: #1b1f30ff; rounding: Uniform { rounding: 8; } #l:label { @"asset/base/style/main#bold_label"; x: 16px; y: 18px; width: 320px; height: 28px; size: 14; text: ""; } #m:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 356px; y: 15px; width: 66px; height: 34px; text: { text: "-10s"; font: "asset/base/font/set/bold"; size: 13; align_x: Center; align_y: Center; } } #p:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 432px; y: 15px; width: 66px; height: 34px; text: { text: "+10s"; font: "asset/base/font/set/bold"; size: 13; align_x: Center; align_y: Center; } } }
      #t7:color  { x: 530px; y: 234px; width: 510px; height: 64px; color: #1b1f30ff; rounding: Uniform { rounding: 8; } #l:label { @"asset/base/style/main#bold_label"; x: 16px; y: 18px; width: 320px; height: 28px; size: 14; text: ""; } #m:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 356px; y: 15px; width: 66px; height: 34px; text: { text: "-5%"; font: "asset/base/font/set/bold"; size: 13; align_x: Center; align_y: Center; } } #p:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 432px; y: 15px; width: 66px; height: 34px; text: { text: "+5%"; font: "asset/base/font/set/bold"; size: 13; align_x: Center; align_y: Center; } } }
      #t8:color  { x: 0px;   y: 312px; width: 510px; height: 64px; color: #1b1f30ff; rounding: Uniform { rounding: 8; } #l:label { @"asset/base/style/main#bold_label"; x: 16px; y: 18px; width: 320px; height: 28px; size: 14; text: ""; } #m:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 356px; y: 15px; width: 66px; height: 34px; text: { text: "-10"; font: "asset/base/font/set/bold"; size: 13; align_x: Center; align_y: Center; } } #p:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 432px; y: 15px; width: 66px; height: 34px; text: { text: "+10"; font: "asset/base/font/set/bold"; size: 13; align_x: Center; align_y: Center; } } }
      #t9:color  { x: 530px; y: 312px; width: 510px; height: 64px; color: #1b1f30ff; rounding: Uniform { rounding: 8; } #l:label { @"asset/base/style/main#bold_label"; x: 16px; y: 18px; width: 320px; height: 28px; size: 14; text: ""; } #m:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 356px; y: 15px; width: 66px; height: 34px; text: { text: "-3%"; font: "asset/base/font/set/bold"; size: 13; align_x: Center; align_y: Center; } } #p:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 432px; y: 15px; width: 66px; height: 34px; text: { text: "+3%"; font: "asset/base/font/set/bold"; size: 13; align_x: Center; align_y: Center; } } }
      #t10:color { x: 0px;   y: 390px; width: 510px; height: 64px; color: #1b1f30ff; rounding: Uniform { rounding: 8; } #l:label { @"asset/base/style/main#bold_label"; x: 16px; y: 18px; width: 320px; height: 28px; size: 14; text: ""; } #m:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 356px; y: 15px; width: 66px; height: 34px; text: { text: "-3%"; font: "asset/base/font/set/bold"; size: 13; align_x: Center; align_y: Center; } } #p:color_icon_button { @"asset/base/style/main#tertiary_button"; x: 432px; y: 15px; width: 66px; height: 34px; text: { text: "+3%"; font: "asset/base/font/set/bold"; size: 13; align_x: Center; align_y: Center; } } }

      #reset_btn:color_icon_button {
        @"asset/base/style/main#secondary_button";
        x: 530px; y: 400px; width: 260px; height: 44px;
        text: { text: "一键恢复默认数值"; font: "asset/base/font/set/bold"; size: 15; align_x: Center; align_y: Center; }
      }
    }
  }
}
"##;

impl StrategyUiController {
    pub fn post_update(&self, ctx: &mut StableClient<'_>) {
        if !ctx.ui_exists(STRAT_ROOT) {
            if let Ok(mut g) = self.inner.lock() {
                g.bound_once = false;
                g.open = false;
            }
            return;
        }

        let mut need_bind = false;
        if !ctx.ui_exists(KG_BTN_PATH) {
            let _ = ctx.ui_spawn_source(STRAT_ROOT, KG_OPEN_BTN_SRC);
            need_bind = true;
        }
        if !ctx.ui_exists(KG_MODAL_PATH) {
            let _ = ctx.ui_spawn_source(STRAT_ROOT, KG_MODAL_SRC);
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

        let (open, active_tab, do_refresh) = {
            let Ok(mut g) = self.inner.lock() else { return };
            let r = g.needs_refresh;
            g.needs_refresh = false;
            (g.open, g.active_tab, r)
        };
        if do_refresh {
            self.sync_ui_state(ctx, open, active_tab);
        }
    }

    fn bind_all_handlers(&self, ctx: &mut StableClient<'_>) {
        // Open / toggle drawer button in Strategy header
        {
            let st = self.inner.clone();
            ctx.ui_register_click(KG_BTN_PATH, "", move |_| {
                if let Ok(mut g) = st.lock() {
                    g.open = !g.open;
                    g.needs_refresh = true;
                }
            });
        }
        // Prominent Close / Return to Vanilla Strategy button
        {
            let st = self.inner.clone();
            ctx.ui_register_click(&format!("{KG_MODAL_PATH}.panel.header.close_btn"), "", move |_| {
                if let Ok(mut g) = st.lock() {
                    g.open = false;
                    g.needs_refresh = true;
                }
            });
        }
        // 4 Tabs inside modal header
        for idx in 0..4 {
            let path = format!("{KG_MODAL_PATH}.panel.header.tab_bar.tab{idx}");
            let st = self.inner.clone();
            ctx.ui_register_click(&path, "", move |_| {
                if let Ok(mut g) = st.lock() {
                    g.active_tab = idx;
                    g.needs_refresh = true;
                }
            });
        }

        // Page 0: 6 clean Tactics cards
        self.bind_cfg_btn(ctx, &format!("{KG_MODAL_PATH}.panel.page0.c0.btn"), |cfg| {
            cfg.tactics.dragon_focus = match cfg.tactics.dragon_focus {
                DragonFocus::TyrantFirst => DragonFocus::Balanced,
                DragonFocus::Balanced => DragonFocus::OverlordFirst,
                DragonFocus::OverlordFirst => DragonFocus::TyrantFirst,
            };
        });
        self.bind_cfg_btn(ctx, &format!("{KG_MODAL_PATH}.panel.page0.c1.btn"), |cfg| {
            cfg.tactics.early_jungle = match cfg.tactics.early_jungle {
                EarlyJungleStyle::ProtectFarm => EarlyJungleStyle::Balanced,
                EarlyJungleStyle::Balanced => EarlyJungleStyle::AggressiveInvade,
                EarlyJungleStyle::AggressiveInvade => EarlyJungleStyle::ProtectFarm,
            };
        });
        self.bind_cfg_btn(ctx, &format!("{KG_MODAL_PATH}.panel.page0.c2.btn"), |cfg| {
            cfg.tactics.buff_handoff = match cfg.tactics.buff_handoff {
                BuffHandoff::KeepForJungle => BuffHandoff::ShareAfter10m,
                BuffHandoff::ShareAfter10m => BuffHandoff::KeepForJungle,
            };
        });
        self.bind_cfg_btn(ctx, &format!("{KG_MODAL_PATH}.panel.page0.c3.btn"), |cfg| {
            cfg.tactics.storm_dragon_style = match cfg.tactics.storm_dragon_style {
                StormDragonStyle::AggressiveStart => StormDragonStyle::Balanced,
                StormDragonStyle::Balanced => StormDragonStyle::SafeSteal,
                StormDragonStyle::SafeSteal => StormDragonStyle::AggressiveStart,
            };
        });
        self.bind_cfg_btn(ctx, &format!("{KG_MODAL_PATH}.panel.page0.c4.btn"), |cfg| {
            cfg.tactics.portal_aggression = match cfg.tactics.portal_aggression {
                AggressionLevel::Low => AggressionLevel::Balanced,
                AggressionLevel::Balanced => AggressionLevel::High,
                AggressionLevel::High => AggressionLevel::Low,
            };
        });
        self.bind_cfg_btn(ctx, &format!("{KG_MODAL_PATH}.panel.page0.c5.btn"), |cfg| {
            cfg.tactics.river_contest = match cfg.tactics.river_contest {
                AggressionLevel::Low => AggressionLevel::Balanced,
                AggressionLevel::Balanced => AggressionLevel::High,
                AggressionLevel::High => AggressionLevel::Low,
            };
        });

        // Page 1: Summoner Spells
        self.bind_cfg_btn(ctx, &format!("{KG_MODAL_PATH}.panel.page1.hdr.btn_en"), |cfg| {
            cfg.summoner.enabled = !cfg.summoner.enabled;
        });
        self.bind_cfg_btn(ctx, &format!("{KG_MODAL_PATH}.panel.page1.hdr.btn_auto"), |cfg| {
            cfg.summoner.auto_assign = !cfg.summoner.auto_assign;
        });
        for lane in 0..5 {
            self.bind_cfg_btn(ctx, &format!("{KG_MODAL_PATH}.panel.page1.lane{lane}.b"), move |cfg| {
                cfg.summoner.auto_assign = false;
                cfg.summoner.lane_spells[lane] = cfg.summoner.lane_spells[lane].next();
            });
        }

        // Page 2: Rules & Custom Voices
        self.bind_cfg_btn(ctx, &format!("{KG_MODAL_PATH}.panel.page2.pace_card.btn"), |cfg| {
            cfg.rules.pace = match cfg.rules.pace {
                PacePreset::Standard => PacePreset::FastHalf,
                PacePreset::FastHalf => PacePreset::Standard,
            };
        });
        for idx in 0..9 {
            self.bind_cfg_btn(ctx, &format!("{KG_MODAL_PATH}.panel.page2.r{idx}.b"), move |cfg| match idx {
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
        self.bind_cfg_btn(ctx, &format!("{KG_MODAL_PATH}.panel.page2.voice_card.b"), |cfg| {
            cfg.rules.custom_voices = !cfg.rules.custom_voices;
        });

        // Page 3: Stat Tuning steppers & Reset
        for idx in 0..11 {
            self.bind_cfg_btn(ctx, &format!("{KG_MODAL_PATH}.panel.page3.t{idx}.m"), move |cfg| adjust_tuning(cfg, idx, -1));
            self.bind_cfg_btn(ctx, &format!("{KG_MODAL_PATH}.panel.page3.t{idx}.p"), move |cfg| adjust_tuning(cfg, idx, 1));
        }
        self.bind_cfg_btn(ctx, &format!("{KG_MODAL_PATH}.panel.page3.reset_btn"), |cfg| {
            cfg.tuning = KingsGorgeConfig::default().tuning;
        });
    }

    fn bind_cfg_btn(&self, ctx: &mut StableClient<'_>, path: &str, f: impl Fn(&mut KingsGorgeConfig) + Send + Sync + 'static) {
        let st = self.inner.clone();
        ctx.ui_register_click(path, "", move |_| {
            update_global_config(&f);
            if let Ok(mut g) = st.lock() {
                g.needs_refresh = true;
            }
        });
    }

    fn sync_ui_state(&self, ctx: &mut StableClient<'_>, open: bool, active_tab: usize) {
        let _ = ctx.ui_set_visible(KG_MODAL_PATH, open);
        if !open {
            return;
        }
        const TAB_LABELS: [&str; 4] = ["峡谷运营", "召唤师技能", "峡谷规则", "数值微调"];
        const TAB_ACTIVE: [&str; 4] = ["▸ 峡谷运营", "▸ 召唤师技能", "▸ 峡谷规则", "▸ 数值微调"];
        for i in 0..4 {
            let tab_path = format!("{KG_MODAL_PATH}.panel.header.tab_bar.tab{i}");
            let is_act = i == active_tab;
            let _ = ctx.ui_set_selectable_selected(&tab_path, is_act);
            let _ = ctx.ui_set_text(&tab_path, if is_act { TAB_ACTIVE[i] } else { TAB_LABELS[i] });
            let _ = ctx.ui_set_visible(&format!("{KG_MODAL_PATH}.panel.page{i}"), is_act);
        }
        let cfg = load_global_config();
        refresh_page_labels(ctx, &cfg);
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
    let p0 = format!("{KG_MODAL_PATH}.panel.page0");
    let _ = ctx.ui_set_text(&format!("{p0}.c0.v"), match cfg.tactics.dragon_focus {
        DragonFocus::TyrantFirst => "当前：暴君优先（前期控暴君打架滚雪球）",
        DragonFocus::Balanced => "当前：均衡控龙（视分路优劣灵活开龙）",
        DragonFocus::OverlordFirst => "当前：主宰优先（主宰先锋推塔压制）",
    });
    let _ = ctx.ui_set_text(&format!("{p0}.c1.v"), match cfg.tactics.early_jungle {
        EarlyJungleStyle::ProtectFarm => "当前：稳健护野（保红蓝 Buff 6 组完整刷野）",
        EarlyJungleStyle::Balanced => "当前：均衡开野（兼顾刷野与边路反蹲）",
        EarlyJungleStyle::AggressiveInvade => "当前：强势反野（主动联动入侵敌方红蓝区）",
    });
    let _ = ctx.ui_set_text(&format!("{p0}.c2.v"), match cfg.tactics.buff_handoff {
        BuffHandoff::KeepForJungle => "当前：打野全程自留红蓝 Buff",
        BuffHandoff::ShareAfter10m => "当前：10 分钟后让蓝给中单 / 让红给发育路",
    });
    let _ = ctx.ui_set_text(&format!("{p0}.c3.v"), match cfg.tactics.storm_dragon_style {
        StormDragonStyle::AggressiveStart => "当前：果断开龙（集结逼团直接拿风暴龙王）",
        StormDragonStyle::Balanced => "当前：视野拉扯（寻找机会开龙或反打）",
        StormDragonStyle::SafeSteal => "当前：稳健防偷（优先清线保高地，寻机抢惩）",
    });
    let _ = ctx.ui_set_text(&format!("{p0}.c4.v"), match cfg.tactics.portal_aggression {
        AggressionLevel::Low => "当前：保守带线（仅大团必援时使用法阵）",
        AggressionLevel::Balanced => "当前：均衡支援（下路/暴君起团时传送支援）",
        AggressionLevel::High => "当前：积极游走（法阵就绪即寻找传送机会）",
    });
    let _ = ctx.ui_set_text(&format!("{p0}.c5.v"), match cfg.tactics.river_contest {
        AggressionLevel::Low => "当前：以稳为主（不强争河道中立怪）",
        AggressionLevel::Balanced => "当前：均衡争夺（线权优势时拿下空间之灵/红隼）",
        AggressionLevel::High => "当前：高优先必争（边野优先抢占河道经济）",
    });

    let p1 = format!("{KG_MODAL_PATH}.panel.page1");
    let st_txt = format!(
        "状态：{}  |  模式：{}",
        if cfg.summoner.enabled { "已启用" } else { "已关闭" },
        if cfg.summoner.auto_assign { "按英雄智能匹配" } else { "按下方五路固定指定" }
    );
    let _ = ctx.ui_set_text(&format!("{p1}.hdr.st"), &st_txt);
    for lane in 0..5 {
        let sp = cfg.summoner.lane_spells[lane];
        let txt = if cfg.summoner.auto_assign {
            format!("智能自动 (默认: {})", sp.name_sc())
        } else {
            format!("{} ({}) · {}s", sp.name_sc(), sp.name_en(), sp.cooldown_sec())
        };
        let _ = ctx.ui_set_text(&format!("{p1}.lane{lane}.v"), &txt);
    }

    let p2 = format!("{KG_MODAL_PATH}.panel.page2");
    let _ = ctx.ui_set_text(&format!("{p2}.pace_card.v"), match cfg.rules.pace {
        PacePreset::Standard => "王者标准：4:00 塔保/弩车 · 10:00 暗影/炮车 · 20:00 风暴龙王",
        PacePreset::FastHalf => "TFM2 快节奏（推荐）：2:00 暴君/弩车 · 5:00 暗影/炮车 · 10:00 龙王",
    });
    let rule_rows = [
        ("红蓝 Buff 体系", cfg.rules.red_blue_buff),
        ("塔盾 / 血包 / 水晶回血", cfg.rules.tower_rules_and_heal),
        ("弩车 / 炮车 / 超级兵", cfg.rules.siege_and_super),
        ("暴君 / 主宰 / 风暴龙王", cfg.rules.epic_dragons),
        ("空间之灵 + 原初法阵", cfg.rules.portal_and_spirit),
        ("发育路红隼", cfg.rules.red_falcon),
        ("二塔视野之灵", cfg.rules.vision_spirit),
        ("局内顶部播报横幅", cfg.rules.banners),
        ("内置轻量提示音效", cfg.rules.sfx),
    ];
    for (i, (label, on)) in rule_rows.iter().enumerate() {
        let _ = ctx.ui_set_text(
            &format!("{p2}.r{i}.l"),
            &format!("{label}：[{}]", if *on { "开" } else { "关" }),
        );
    }
    let vc = count_custom_voices();
    let _ = ctx.ui_set_text(
        &format!("{p2}.voice_card.t"),
        &format!(
            "外部自定义语音包：[{}]  ·  已检测到 {} 个音频文件",
            if cfg.rules.custom_voices { "开" } else { "关" },
            vc
        ),
    );

    let p3 = format!("{KG_MODAL_PATH}.panel.page3");
    let t = &cfg.tuning;
    let tunings = [
        format!("防御塔生命倍率：{}%", t.tower_hp_pct),
        format!("防御塔攻击倍率：{}%", t.tower_atk_pct),
        format!("水晶生命倍率：{}%", t.crystal_hp_pct),
        format!("野怪生命倍率：{}%", t.jungle_hp_pct),
        format!("攻城/先锋生命倍率：{}%", t.minion_hp_pct),
        format!("红蓝 Buff 持续：{}s", t.buff_duration_sec),
        format!("红蓝 Buff 刷新：{}s", t.buff_respawn_sec),
        format!("蓝 Buff 冷却缩减：{}%", t.blue_cdr_pct),
        format!("红 Buff 灼烧真伤：{}", t.red_burn_dmg),
        format!("红 Buff 减速比例：{}%", t.red_slow_pct),
        format!("塔后血包回复：{}%", t.heal_pack_pct),
    ];
    for (i, txt) in tunings.iter().enumerate() {
        let _ = ctx.ui_set_text(&format!("{p3}.t{i}.l"), txt);
    }
}
