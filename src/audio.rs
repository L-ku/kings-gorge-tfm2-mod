//! Audio & optional external custom voice pack resolver (`mods/kings_gorge/custom_voices/`).
//! Keeps the Workshop mod 100% copyright-clean while supporting drop-in user voice clips.

use std::path::PathBuf;

use mod_api_stable::StableClient;

use crate::config::KingsGorgeConfig;

pub fn custom_voices_dir() -> PathBuf {
    if let Ok(exe) = std::env::current_exe() {
        if let Some(dir) = exe.parent() {
            return dir.join("mods").join("kings_gorge").join("custom_voices");
        }
    }
    PathBuf::from("mods/kings_gorge/custom_voices")
}

/// Count how many user-dropped `.mp3`/`.wav` voice files exist in `custom_voices/`.
pub fn count_custom_voices() -> usize {
    let dir = custom_voices_dir();
    let Ok(rd) = std::fs::read_dir(dir) else { return 0 };
    rd.flatten()
        .filter(|e| {
            e.path()
                .extension()
                .and_then(|s| s.to_str())
                .map(|ext| matches!(ext.to_ascii_lowercase().as_str(), "mp3" | "wav" | "ogg"))
                .unwrap_or(false)
        })
        .count()
}

/// Play the appropriate sound for a match banner event: prefers user drop-in custom voice if enabled
/// and present in `mods/kings_gorge/custom_voices/`, otherwise falls back to original built-in SFX.
pub fn play_event_audio(
    ctx: &mut StableClient<'_>,
    cfg: &KingsGorgeConfig,
    sfx_key: &str,
    voice_key: &str,
) {
    if cfg.rules.custom_voices && !voice_key.is_empty() {
        let dir = custom_voices_dir();
        for ext in ["mp3", "wav", "ogg"] {
            let p = dir.join(format!("{voice_key}.{ext}"));
            if p.exists() {
                let asset = format!("asset/kings_gorge/custom_voices/{voice_key}");
                if ctx.play_sound(&asset, 0.95) {
                    return;
                }
            }
        }
    }
    if cfg.rules.sfx && !sfx_key.is_empty() {
        let asset = format!("asset/kings_gorge/sound/sfx/{sfx_key}");
        let _ = ctx.play_sound(&asset, 0.80);
    }
}

/// Play a built-in King's Gorge SFX clip directly via `StableClient::play_sound`.
pub fn play_sfx_only(ctx: &mut StableClient<'_>, cfg: &KingsGorgeConfig, sfx_key: &str) {
    if cfg.rules.sfx && !sfx_key.is_empty() {
        let asset = format!("asset/kings_gorge/sound/sfx/{sfx_key}");
        let _ = ctx.play_sound(&asset, 0.72);
    }
}
