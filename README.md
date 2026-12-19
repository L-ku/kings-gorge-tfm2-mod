# 王者荣耀 · 王者峡谷 / Honor of Kings: King's Gorge (`kings_gorge` v1.0.0)

![King's Gorge Preview](assets/preview.png)

**Author**: L-ku  
**Game**: Teamfight Manager 2 (`0.8.0+`, Official Stable ABI Level 13)  
**Architecture**: 100% Native Rust (`mod-api-stable`), Zero Memory/Vtable Hooks, Native 1× Pixel Art (< 50 MiB Total VRAM)  
**License**: MIT

---

## 核心特性 / Features

### 1. 高还原王者峡谷 30×30 地形与离线重烘培寻路
- 严格对照《王者荣耀》王者峡谷 2.0（KPL 观赛视角：蓝方左下、红方右上）180° 中心对称重建对抗路（上）、中路（中）、发育路（下）、红蓝双野区、河道三段草丛、主宰坑与暴君坑及高地阶台。
- 使用 [tools/bake_map.py](tools/bake_map.py) 离线完整重烘培 `map_setting.map_setting`（900×900 视野遮挡 + 8 方向最短路径流场 + 30 区域导航）与嵌入式 4-bit 路径表，保证原版寻路与自定义 AI 完全贴合新地形，丝滑绕墙零卡顿。
- 全部地图与单位素材严格采用 TFM2 原生 1× 像素画规格（地图 `1280×1280`、小地图 `320×320`），游戏内总显存占用仅 **45.81 MiB**，杜绝高倍放大贴图与内存钩子带来的卡顿与闪退。

### 2. 完整红蓝 Buff 与 6 组野怪/侧
- **蔚蓝石像（蓝 Buff）**：击败获得 70 秒（可微调）20% 冷却缩减 + 持续回复 + 双攻增幅，脚底亮起**内层天蓝光环**。
- **猩红石像（红 Buff）**：击败获得 70 秒攻速/攻击加成 + 普攻减速 + 周期真实伤害灼烧，脚底亮起**外层绯红金光环**（双 Buff 共存呈经典双环光效）。
- **击杀转移与让 Buff**：携带红蓝 Buff 被敌方击杀时自动转移并刷新持续时间；可在战术面板开启「10 分钟后让蓝给中路、让红给射手」。
- **完整 6 组野怪**：红 Buff、蓝 Buff、魔种蜥蜴、魔种烈雉（原版 AI 原生打野）+ 魔种狼、魔种野猪（定制 AI 主动刷野）。

### 3. 9 座防御塔、血包与水晶规则
- 每侧完整 9 座防御塔（上/中/下 外塔、二塔、高地塔，含中路高地第 9 塔）+ 独立水晶基地（取消原版双门牙塔）。
- 0–4 分钟防御塔前期保护减伤、无兵线偷塔减伤、一塔塔后 1:00 起每 60 秒刷新回复血包、三路高地健在时水晶高额保护与脱战回血。

### 4. 河道与史诗野怪全节点
- **0:30 发育路红隼**：周期击退 + 击杀团队经济奖励。
- **1:00 对抗路空间之灵 & 原初法阵**：击杀解锁原初法阵，站立引导 3 秒传送至发育路支援（10:00 自动关闭）。
- **边路视野之灵**：边路二塔被摧毁后激活，在己方野区巡逻反隐。
- **史诗双龙进化**：4:00 暴君（全队闪电链）/ 主宰（2 波三路主宰先锋）→ 10:00 暗影暴君 / 暗影主宰 + 90 秒原初羁绊 → 20:00 风暴龙王（天雷 + 重伤，击杀获 90 秒风暴觉醒护盾、自动真伤天雷与 3 波三路风暴先锋）。
- **兵线进化**：4:00 弩车、10:00 炮车、破敌方高地塔对应分路出超级兵。

### 5. 10 大经典召唤师技能与无缝战前战术面板
- 内置 **闪现、惩击、终结、净化、治疗术、弱化、狂暴、疾跑、干扰、晕眩** 10 种技能，默认按分路智能分配（打野固定惩击），也支持在战前战术界面手动指定。
- 直接在原版战术界面顶部无缝嵌入 4 个原生风格页签：**「峡谷运营」「召唤师技能」「峡谷规则」「数值微调」**，支持 **标准节奏（4/10/20m）** 与 **快速体验 0.5×（2/5/10m）** 切换，配置自动保存至 `config/kings_gorge/settings.json`。

---

## 目录结构 / Repository Layout

```text
kings_gorge/
├── Cargo.toml                 # Rust cdylib crate (depends on ../mod-api-stable)
├── mod.mod_info               # TFM2 Workshop & native mod manifest
├── mod.override_info          # 79 asset overrides & 17-language i18n merges
├── src/
│   ├── lib.rs                 # declare_stable_mod! entry & 9 unit tests
│   ├── map_data.rs            # Baked 30x30 terrain & 4-bit path lookup (path_table.bin)
│   ├── map_def.rs             # StableMapCustomizer (5v5 Moba structures, jungle, lanes)
│   ├── mechanics.rs           # StableMatchHook (Buffs, Towers, Dragons, Portal, Waves)
│   ├── ai.rs                  # StablePlayerAi (active combat/clear/heal/portal + anti-stuck)
│   ├── summoner.rs            # 10 Summoner Spells auto-assign & simulation execution
│   ├── strategy_ui.rs         # 4-tab native Strategy panel injection
│   ├── hud.rs                 # World-space buff rings & screen-space Dragon HUD/banners
│   ├── audio.rs               # Built-in SFX & optional drop-in custom_voices/ resolver
│   ├── config.rs              # Persistent JSON settings & pace scaling
│   └── state.rs               # Bounded lock-minimized cross-hook bus
├── assets/                    # Native 1x PNGs, .fanim specs, 17-lang .i18n, baked settings, SFX
└── tools/
    ├── bake_map.py            # Offline 30x30 LOS/PathMap baker & verifier
    ├── gen_map_art.py         # Native 1x King's Gorge map & minimap generator
    ├── gen_units_and_sfx.py   # Native 1x unit sprite/fanim & procedural WAV SFX generator
    └── package_and_verify.py  # Deployment packager & 16-point integrity/VRAM verifier
```

---

## 从源码构建与部署 / Build from Source

1. 将本仓库放入游戏目录的 `mod-sdk-stable/kings_gorge/`（与官方 `mod-sdk-stable/mod-api-stable/` 同级）。
2. 运行单元测试与发布构建：
   ```bash
   cargo test
   cargo build --release
   ```
3. 同步资源并将 `kings_gorge.dll` 打包部署到 `<TFM2>/mods/kings_gorge/` 并校验：
   ```bash
   python tools/package_and_verify.py --package --verify
   ```
   *(若仓库放在游戏目录外，可设置环境变量 `TFM2_GAME_DIR` 指向游戏根目录。)*

---

## 自定义播报语音 / Optional Custom Voice Pack

本 Mod **不包含任何第三方受版权保护音频**，默认使用 100% 原创合成音效。  
如需自定义播报语音，可将个人合法拥有的 `.mp3` / `.wav` / `.ogg` 音频放入 `mods/kings_gorge/custom_voices/`（文件名见 `custom_voices/README.txt`），并在战术面板「峡谷规则」中开启「自定义语音」。

---

## 安装与兼容性 / Installation & Compatibility

1. 在游戏「模组」列表中启用 **王者荣耀 · 王者峡谷 (`kings_gorge`)**。
2. **重要**：请先关闭其他修改 5v5 地图的 Mod，避免地图资源与规则冲突。
3. 完全兼容 KPL 真实战队数据包 (`kpl_real`)、KPL SAB 赛制 (`kpl_sab`)、KPL 球探 (`kpl_scout`)、元歌 (`yuange`) 等 Mod。
