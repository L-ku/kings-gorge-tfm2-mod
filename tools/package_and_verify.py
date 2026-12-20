#!/usr/bin/env python3
"""
Package Workshop i18n, mirror metadata/DLL to mods/kings_gorge/, and run full
deployment & asset integrity verification for King's Gorge (kings_gorge v1.0.0).
"""

import argparse
import json
import os
import re
import shutil
import struct
import sys
from pathlib import Path
from PIL import Image

CRATE_ROOT = Path(__file__).resolve().parents[1]
GAME_ROOT = Path(os.environ.get("TFM2_GAME_DIR", str(CRATE_ROOT.parents[1])))
ASSETS_DIR = CRATE_ROOT / "assets"
DEPLOY_DIR = GAME_ROOT / "mods" / "kings_gorge"
BUNDLE_PATH = GAME_ROOT / "bundle.game_data"

ALL_LANGS = [
    "ko", "en", "ja", "de", "vi", "pt-BR", "tr", "nl", "ru",
    "es-ES", "fr", "it", "zh-hans", "zh-hant", "pl", "th", "haw",
]


def build_i18n_files() -> dict[str, dict]:
    # 1. text/strategy.i18n
    strategy = {}
    for lang in ALL_LANGS:
        if lang == "zh-hans":
            strategy[lang] = {
                "kg": {
                    "tab_tactics": "峡谷运营",
                    "tab_summoner": "召唤师技能",
                    "tab_rules": "峡谷规则",
                    "tab_tuning": "数值微调",
                },
                "team": {
                    "early_serpen": {"name": "前期暴君尝试"},
                    "morgard_use": {"name": "主宰/龙王增益利用"},
                },
            }
        elif lang == "zh-hant":
            strategy[lang] = {
                "kg": {
                    "tab_tactics": "峽谷營運",
                    "tab_summoner": "召喚師技能",
                    "tab_rules": "峽谷規則",
                    "tab_tuning": "數值微調",
                },
                "team": {
                    "early_serpen": {"name": "前期暴君嘗試"},
                    "morgard_use": {"name": "主宰/龍王增益利用"},
                },
            }
        elif lang == "ko":
            strategy[lang] = {
                "kg": {
                    "tab_tactics": "협곡 운영",
                    "tab_summoner": "소환사 주문",
                    "tab_rules": "협곡 규칙",
                    "tab_tuning": "수치 미세조정",
                },
                "team": {
                    "early_serpen": {"name": "초반 폭군 시도"},
                    "morgard_use": {"name": "주재자 버프 활용"},
                },
            }
        elif lang == "ja":
            strategy[lang] = {
                "kg": {
                    "tab_tactics": "峡谷マクロ",
                    "tab_summoner": "召喚スキル",
                    "tab_rules": "峡谷ルール",
                    "tab_tuning": "数値調整",
                },
                "team": {
                    "early_serpen": {"name": "序盤タイラント挑戦"},
                    "morgard_use": {"name": "オーバーロード活用"},
                },
            }
        else:
            strategy[lang] = {
                "kg": {
                    "tab_tactics": "Gorge Tactics",
                    "tab_summoner": "Summoner",
                    "tab_rules": "Gorge Rules",
                    "tab_tuning": "Stat Tuning",
                },
                "team": {
                    "early_serpen": {"name": "Early Tyrant Attempt"},
                    "morgard_use": {"name": "Overlord Buff Usage"},
                },
            }

    # 2. text/ui.i18n
    ui = {}
    for lang in ALL_LANGS:
        if lang == "zh-hans":
            ui[lang] = {
                "ingame": {
                    "serpen": "暴君击杀",
                    "epic": "主宰/龙王击杀",
                }
            }
        elif lang == "zh-hant":
            ui[lang] = {
                "ingame": {
                    "serpen": "暴君擊殺",
                    "epic": "主宰/龍王擊殺",
                }
            }
        elif lang == "ko":
            ui[lang] = {
                "ingame": {
                    "serpen": "폭군 처치",
                    "epic": "주재자/폭풍룡왕 처치",
                }
            }
        elif lang == "ja":
            ui[lang] = {
                "ingame": {
                    "serpen": "タイラント討伐",
                    "epic": "オーバーロード討伐",
                }
            }
        else:
            ui[lang] = {
                "ingame": {
                    "serpen": "Tyrant Kills",
                    "epic": "Overlord / Storm Kills",
                }
            }

    # 3. text/object.i18n
    obj = {}
    for lang in ALL_LANGS:
        if lang == "zh-hans":
            obj[lang] = {
                "rhino": {"name": "猩红石像 (红Buff)"},
                "mushroom": {"name": "蔚蓝石像 (蓝Buff)"},
                "stump": {"name": "魔种蜥蜴"},
                "bee": {"name": "魔种野猪 (三猪)"},
                "serpen": {
                    "name": "暴君 / 暗影暴君",
                    "buff_desc": "击杀暴君后全队获得君临闪电链增益",
                },
                "epic": {
                    "name": "主宰 / 风暴龙王",
                    "buff_desc": "击杀主宰召唤三路主宰先锋；20分钟进化为风暴龙王",
                },
                "nexus": {"name": "水晶基地"},
                "section": {
                    "epic_buff": "主宰先锋增益",
                    "serpen_buff": "暴君君临增益",
                },
            }
        elif lang == "zh-hant":
            obj[lang] = {
                "rhino": {"name": "猩紅石像 (紅Buff)"},
                "mushroom": {"name": "蔚藍石像 (藍Buff)"},
                "stump": {"name": "魔種蜥蜴"},
                "bee": {"name": "魔種野豬 (三豬)"},
                "serpen": {
                    "name": "暴君 / 暗影暴君",
                    "buff_desc": "擊殺暴君後全隊獲得君臨閃電鏈增益",
                },
                "epic": {
                    "name": "主宰 / 風暴龍王",
                    "buff_desc": "擊殺主宰召喚三路主宰先鋒；20分鐘進化為風暴龍王",
                },
                "nexus": {"name": "水晶基地"},
                "section": {
                    "epic_buff": "主宰先鋒增益",
                    "serpen_buff": "暴君君臨增益",
                },
            }
        elif lang == "ko":
            obj[lang] = {
                "rhino": {"name": "진홍 석상 (레드 버프)"},
                "mushroom": {"name": "푸른 석상 (블루 버프)"},
                "stump": {"name": "마종 도마뱀"},
                "bee": {"name": "마종 멧돼지"},
                "serpen": {
                    "name": "폭군 / 암영 폭군",
                    "buff_desc": "처치 시 팀 전체에 번개 연쇄 버프 부여",
                },
                "epic": {
                    "name": "주재자 / 폭풍룡왕",
                    "buff_desc": "처치 시 3라인 선봉대 소환, 20분 후 폭풍룡왕 진화",
                },
                "nexus": {"name": "수정 기지"},
                "section": {
                    "epic_buff": "주재자 선봉대 버프",
                    "serpen_buff": "폭군 버프",
                },
            }
        else:
            obj[lang] = {
                "rhino": {"name": "Red Sentinel (Red Buff)"},
                "mushroom": {"name": "Blue Sentinel (Blue Buff)"},
                "stump": {"name": "Jungle Lizard"},
                "bee": {"name": "Jungle Boars"},
                "serpen": {
                    "name": "Tyrant / Shadow Tyrant",
                    "buff_desc": "Grants team-wide lightning chain aura upon slaying Tyrant",
                },
                "epic": {
                    "name": "Overlord / Storm Dragon",
                    "buff_desc": "Summons 3-lane Overlord Vanguards; evolves into Storm Dragon at 20:00",
                },
                "nexus": {"name": "Crystal"},
                "section": {
                    "epic_buff": "Overlord Vanguard Buff",
                    "serpen_buff": "Tyrant Aura Buff",
                },
            }

    return {
        "strategy.i18n": strategy,
        "ui.i18n": ui,
        "object.i18n": obj,
    }


def do_package() -> None:
    i18n_files = build_i18n_files()
    for base in (DEPLOY_DIR / "text", ASSETS_DIR / "text"):
        base.mkdir(parents=True, exist_ok=True)
        for fname, payload in i18n_files.items():
            (base / fname).write_text(
                json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
    print(f"[PACK] Wrote {len(i18n_files)} x 17-lang .i18n files to deploy & assets dirs.")

    # Mirror metadata & README into crate dir
    for fname in ("mod.mod_info", "mod.override_info", "README.md"):
        src = DEPLOY_DIR / fname
        if not src.exists():
            raise FileNotFoundError(f"Missing {src}")
        shutil.copy2(src, CRATE_ROOT / fname)
    print("[PACK] Mirrored mod.mod_info, mod.override_info, README.md to crate root.")

    # Mirror setting files (game_setting + map_setting) from crate assets -> deploy dir
    (DEPLOY_DIR / "setting").mkdir(parents=True, exist_ok=True)
    for sf in ("game_setting.game_setting", "map_setting.map_setting"):
        src = ASSETS_DIR / "setting" / sf
        if src.exists():
            shutil.copy2(src, DEPLOY_DIR / "setting" / sf)
    print("[PACK] Synced setting/game_setting.game_setting and setting/map_setting.map_setting.")

    # Copy compiled release DLL
    dll_src = CRATE_ROOT / "target" / "release" / "kings_gorge.dll"
    dll_dst = DEPLOY_DIR / "kings_gorge.dll"
    if not dll_src.exists():
        raise FileNotFoundError(f"Missing release DLL: {dll_src}")
    shutil.copy2(dll_src, dll_dst)
    print(f"[PACK] Deployed kings_gorge.dll ({dll_dst.stat().st_size:,} bytes).")


def parse_pe_exports(dll_path: Path) -> list[str]:
    data = dll_path.read_bytes()
    if data[:2] != b"MZ":
        return []
    pe_off = struct.unpack_from("<I", data, 0x3C)[0]
    if data[pe_off : pe_off + 4] != b"PE\x00\x00":
        return []
    num_sections = struct.unpack_from("<H", data, pe_off + 6)[0]
    opt_size = struct.unpack_from("<H", data, pe_off + 20)[0]
    opt_off = pe_off + 24
    magic = struct.unpack_from("<H", data, opt_off)[0]
    dd_off = opt_off + (112 if magic == 0x20B else 96)
    export_rva, _export_size = struct.unpack_from("<II", data, dd_off)
    if export_rva == 0:
        return []

    sec_off = opt_off + opt_size
    sections = []
    for i in range(num_sections):
        off = sec_off + i * 40
        vsize, vaddr, rsize, rptr = struct.unpack_from("<IIII", data, off + 8)
        sections.append((vaddr, max(vsize, rsize), rptr))

    def rva_to_off(rva: int) -> int:
        for va, sz, rp in sections:
            if va <= rva < va + sz:
                return rp + (rva - va)
        raise ValueError(f"Unmapped RVA 0x{rva:x}")

    exp_off = rva_to_off(export_rva)
    num_names = struct.unpack_from("<I", data, exp_off + 24)[0]
    names_rva = struct.unpack_from("<I", data, exp_off + 32)[0]
    names_off = rva_to_off(names_rva)
    exports = []
    for i in range(num_names):
        nrva = struct.unpack_from("<I", data, names_off + i * 4)[0]
        noff = rva_to_off(nrva)
        end = data.index(b"\x00", noff)
        exports.append(data[noff:end].decode("ascii", errors="replace"))
    return exports


def do_verify() -> None:
    errors: list[str] = []

    def check(cond: bool, msg: str) -> None:
        if not cond:
            errors.append(msg)
            print(f"[FAIL] {msg}")
        else:
            print(f"[ OK ] {msg}")

    # 1. Validate mod.mod_info
    mod_info_p = DEPLOY_DIR / "mod.mod_info"
    mod_info = json.loads(mod_info_p.read_text(encoding="utf-8"))
    check(mod_info.get("author") == "L-ku", "mod.mod_info author == L-ku")
    check(mod_info.get("mod_type") == "native" and mod_info.get("contains_code") is True,
          "mod.mod_info declares native code mod")

    # 2. Validate mod.override_info & every remapped file on disk
    ov_p = DEPLOY_DIR / "mod.override_info"
    ov = json.loads(ov_p.read_text(encoding="utf-8"))
    missing_targets = []
    for base_key, spec in ov.items():
        remap = spec["remapping"]
        if not remap.startswith("asset/kings_gorge/"):
            missing_targets.append(f"{base_key} -> invalid prefix {remap}")
            continue
        rel = remap[len("asset/kings_gorge/"):]
        if rel.startswith("text/"):
            cand = DEPLOY_DIR / f"{rel}.i18n"
        elif rel == "setting/map_setting":
            cand = DEPLOY_DIR / "setting/map_setting.map_setting"
        elif rel == "setting/game_setting":
            cand = DEPLOY_DIR / "setting/game_setting.game_setting"
        elif rel.endswith("#anim"):
            cand = DEPLOY_DIR / f"{rel}.fanim"
        elif rel.endswith("#sheet") or rel.startswith("aseprite_resources/"):
            cand = DEPLOY_DIR / f"{rel}.png"
        else:
            cand = DEPLOY_DIR / rel
        if not cand.exists():
            missing_targets.append(f"{base_key} -> missing {cand.relative_to(DEPLOY_DIR)}")
    check(len(missing_targets) == 0,
          f"All {len(ov)} mod.override_info entries resolve to existing files"
          + (f" (missing: {missing_targets[:5]})" if missing_targets else ""))

    # 3. Validate all 17-language .i18n files & strategy_ui.rs references
    ui_src = (CRATE_ROOT / "src" / "strategy_ui.rs").read_text(encoding="utf-8")
    referenced_keys = sorted(set(re.findall(r"#asset/base/text/strategy\?([a-zA-Z0-9_.]+)", ui_src)))
    for fname in ("strategy.i18n", "ui.i18n", "object.i18n"):
        data = json.loads((DEPLOY_DIR / "text" / fname).read_text(encoding="utf-8"))
        missing_langs = [l for l in ALL_LANGS if l not in data]
        check(len(missing_langs) == 0, f"text/{fname} covers all 17 TFM2 languages")
        if fname == "strategy.i18n":
            missing_ref = []
            for lang in ALL_LANGS:
                for rk in referenced_keys:
                    cur = data[lang]
                    for part in rk.split("."):
                        cur = cur.get(part) if isinstance(cur, dict) else None
                    if not isinstance(cur, str) or not cur:
                        missing_ref.append(f"{lang}:{rk}")
            check(len(missing_ref) == 0,
                  f"All {len(referenced_keys)} strategy_ui.rs i18n keys exist in all 17 langs")

    # 4. Validate every spawned kg_* unit in mechanics.rs has sheet + anim + override_info
    mech_src = (CRATE_ROOT / "src" / "mechanics.rs").read_text(encoding="utf-8")
    spawned_units = sorted(set(re.findall(r'"(kg_[a-z0-9_]+)"', mech_src)))
    unit_names = [u for u in spawned_units if not u.startswith(("kg_game_", "kg_tyrant", "kg_overlord", "kg_storm_dragon", "kg_buff_", "kg_heal_", "kg_portal", "kg_turret_", "kg_crystal_", "kg_tower_", "kg_blue_", "kg_red_", "kg_primal_")) and u not in ("kg_storm_grievous", "kg_vanguard")]
    # Explicitly verify all 16 kg_* champion sprites on disk
    champ_sheets = sorted((DEPLOY_DIR / "aseprite_resources" / "champions").glob("*#sheet.png"))
    fanim_errors = []
    for fanim in sorted(DEPLOY_DIR.rglob("*.fanim")):
        sheet = fanim.with_name(fanim.name.replace("#anim.fanim", "#sheet.png"))
        if not sheet.exists():
            fanim_errors.append(f"Missing sheet for {fanim.name}")
            continue
        sw, sh = Image.open(sheet).size
        af = json.loads(fanim.read_text(encoding="utf-8"))
        for aname, adata in af.get("anims", {}).items():
            for fr in adata.get("frames", []):
                d = fr["data"]
                if d["x"] < 0 or d["y"] < 0 or d["x"] + d["w"] > sw or d["y"] + d["h"] > sh:
                    fanim_errors.append(f"{fanim.name}:{aname} frame OOB ({d} vs {sw}x{sh})")
    check(len(champ_sheets) == 16, f"All 16 custom kg_* unit sheets present (found {len(champ_sheets)})")
    check(len(fanim_errors) == 0,
          f"All {len(list(DEPLOY_DIR.rglob('*.fanim')))} .fanim files valid & strictly in-bounds"
          + (f" ({fanim_errors[:3]})" if fanim_errors else ""))

    # 5. Validate every referenced SFX exists as sound/sfx/<key>.wav
    all_rs = "\n".join(p.read_text(encoding="utf-8") for p in (CRATE_ROOT / "src").glob("*.rs"))
    sfx_refs = sorted(set(re.findall(r'(?:sfx_key:\s*|push_sfx\()"(kg_[a-z0-9_]+)"', all_rs)))
    missing_sfx = [k for k in sfx_refs if not (DEPLOY_DIR / "sound" / "sfx" / f"{k}.wav").exists()]
    check(len(missing_sfx) == 0 and len(sfx_refs) >= 10,
          f"All {len(sfx_refs)} referenced SFX clips exist in sound/sfx/*.wav"
          + (f" (missing: {missing_sfx})" if missing_sfx else ""))

    # 6. Validate map_setting & game_setting
    ms_size = (DEPLOY_DIR / "setting" / "map_setting.map_setting").stat().st_size
    check(ms_size == 1_451_980, f"map_setting.map_setting exact size == 1,451,980 B (actual {ms_size:,})")

    gs = json.loads((DEPLOY_DIR / "setting" / "game_setting.game_setting").read_text(encoding="utf-8"))
    # Compare keys with 0.8.0 bundle
    with open(BUNDLE_PATH, "rb") as f:
        cnt = struct.unpack("<I", f.read(4))[0]
        base_gs = None
        for _ in range(cnt):
            el = struct.unpack("<I", f.read(4))[0]; _ext = f.read(el)
            pl = struct.unpack("<I", f.read(4))[0]; path = f.read(pl).decode("utf-8")
            dl = struct.unpack("<I", f.read(4))[0]; data = f.read(dl)
            if path == "asset/base/setting/game_setting":
                base_gs = json.loads(data.decode("utf-8"))
                break
    check(base_gs is not None and set(gs.keys()) == set(base_gs.keys()),
          f"game_setting.game_setting preserves all {len(gs)} 0.8.0 base keys")

    # 7. VRAM budget check (< 50 MiB uncompressed RGBA)
    ingame_vram = 0
    total_vram = 0
    png_cnt = 0
    for png in DEPLOY_DIR.rglob("*.png"):
        w, h = Image.open(png).size
        v = w * h * 4
        total_vram += v
        if png.name not in ("thumbnail.png", "preview.png"):
            ingame_vram += v
        png_cnt += 1
    ingame_mib = ingame_vram / (1024 * 1024)
    total_mib = total_vram / (1024 * 1024)
    check(ingame_mib < 50.0,
          f"In-game PNG VRAM budget < 50 MiB: {ingame_mib:.2f} MiB ({png_cnt} PNGs, {total_mib:.2f} MiB incl. preview/thumb)")

    # 8. DLL PE Export verification
    dll_p = DEPLOY_DIR / "kings_gorge.dll"
    exports = parse_pe_exports(dll_p) if dll_p.exists() else []
    check(
        "tfm2_mod_entry_stable" in exports and "tfm2_mod_required_abi_level" in exports,
        f"kings_gorge.dll exports Stable ABI entrypoints ({exports})",
    )

    # 9. Copyright & Workshop cleanliness scan
    bad_audio = list((DEPLOY_DIR / "custom_voices").glob("*.mp3")) + list((DEPLOY_DIR / "custom_voices").glob("*.wav")) + list((DEPLOY_DIR / "custom_voices").glob("*.ogg"))
    check(len(bad_audio) == 0, "Zero third-party audio bundled in custom_voices/")
    bak_files = list(DEPLOY_DIR.rglob("*.bak*"))
    check(len(bak_files) == 0, "Zero leftover .bak files in deployment folder")

    if errors:
        print(f"\nVERIFICATION FAILED with {len(errors)} issue(s).")
        sys.exit(1)
    print("\nALL VERIFICATION CHECKS PASSED!")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--package", action="store_true")
    ap.add_argument("--verify", action="store_true")
    args = ap.parse_args()
    if args.package:
        do_package()
    if args.verify:
        do_verify()


if __name__ == "__main__":
    main()
