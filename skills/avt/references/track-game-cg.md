# Track Playbook: Game CG, Boss Intros & Cutscenes (`game_cg`)

## Target Scenarios
- **Boss Entrance Cinematics & Phase-2 Transformations**
- **Ultimate Skill / Finisher Showcases**
- **Chapter Opening / Ending Cutscenes & Indie World-Building Trailers**

## Emotional Pacing Arc (Build-Up → Eruption → Aftermath)

| Beat | Engine | Configuration | Visual & Audio Direction |
| :--- | :--- | :--- | :--- |
| **1. Widescreen Title / Boss Nameplate** | `motion_card` (¥0.00) | `cinematic_title` | 2.35:1 black letterbox bars, drifting ember particles, metallic gold rule, chapter/boss title & optional RPG dialogue line |
| **2. Atmospheric Build-Up** | `ai_video` (`seedance-2.5`) | `first_frame` / `reference` (`draft=True` first) | Low-angle slow push-in, environmental tension (cracking stone, wind, glowing runes, heavy organ/sub-bass drone) |
| **3. Seamless Eruption (Chained)** | `ai_video` (`seedance-2.5`) | `chain_from_previous_last_frame=True` | Seamlessly continues from Shot 2's downloaded `last_frame_url` into explosive weapon draw, shockwave, or spell cast |
| **4. Aftermath / Heroic Stance** | `ai_video` or `motion_card` | `chain_from_previous_last_frame=True` or `cinematic_title` | Dust settling, dramatic rim light, game title / release date / "PLAY NOW" end card |

## Technical Excellence Rules for Game CG
1. **Cinema Aspect Ratios**: Recommend **`21:9` (`2520x1080`)** for epic widescreen trailers or **`16:9` (`1080p`)** for direct in-engine cutscene playback (Unity / Unreal Engine / Godot).
2. **Seamless Multi-Shot Continuity (`last_frame_url` Chaining)**:
   - Enable `chain_from_previous_last_frame=True` whenever Shot N+1 continues directly from Shot N's ending pose or camera position.
   - `avt` automatically downloads `last_frame_url` immediately on completion, adapts it to the project aspect ratio, caches its `SHA256`, and feeds it as `first_frame_asset_id` for the next shot!
3. **Rich Native Sound Design**: Specify layered SFX in `sfx_prompt` (e.g., *metallic armor clank, deep orchestral brass swell, sub-bass shockwave impact, crackling arcane fire*) while keeping `no_embedded_text=True` so no unintended UI text appears in-frame.
4. **Engine-Ready Delivery**: Always point indie devs to **Deliverable Package 2 (`<slug>_clean.mp4` + `<slug>.srt`)** so cutscenes import directly into Unity/Unreal with localized subtitle tracks.
