# Antigravity Video Studio (`avt`) — Deep Audit, 100× Hotpath Acceleration & ≥50% Lossless Distillation Report

- **Repository**: `antigravity-video-studio` (`https://github.com/paulalsop/antigravity-video-studio.git`)
- **Baseline Commit (`main`)**: `d6222b6` (untouched & synced to `origin/main`)
- **Work Branch**: `feat/avt-100x-distill` (isolated `git worktree`)
- **Source Scope**: `server/*.py` (excluding `server/tests/`) + `ui/src/**`

---

## 1. Executive Summary (All 6 Acceptance Gates PASS)

| Gate | Requirement | Baseline (`d6222b6`) | Final (`feat/avt-100x-distill`) | Status |
| :--- | :--- | ---: | ---: | :---: |
| **LOC Reduction** | `<= 8,405` lines (`<= 50%`) | 16,810 lines (20 files) | **8,308 lines** (22 files, **-50.58%**) | **PASS** |
| **Anti-Cheat Line Length** | `<= 75.0 chars/line` | 37.45 c/l | **58.23 c/l** | **PASS** |
| **Peak Hotpath Speedup** | `>= 100×` on `>= 1–2` paths, 100% bit-exact `check` | 1.0× | **987×** (`motion_font_fit_60fps`), **282×** (`motion_wrap_text_60fps`), 9/9 faster, 9/9 `check` OK | **PASS** |
| **TypeScript Typecheck** | `npm run typecheck` -> 0 errors | 0 errors | **0 errors** | **PASS** |
| **Full Test Suite** | 100% PASS, 0 skipped, 0 warnings (`-W error`) | 28 passed | **35 passed** (incl. 28 Formal Invariants + 1,700+ Seeded PBT cases) | **PASS** |
| **Production UI Build & Chrome** | Build PASS + 0 console/page errors + 0 overflow | 799.3 KB (818,494 B) | **788.0 KB** (806,916 B, **-11.3 KB**), 5/5 Chrome views 0 errors | **PASS** |

### Phased Checkpoint History

1. **Phase 0 (`7ac5cac`)**: Locked baseline metrics (`16,810` lines, `629,523` chars, `37.45 c/l`), created `scripts/check-loc.mjs`, `scripts/bench-hotpaths.mjs`, and `scripts/bench-baseline.json`.
2. **Phase 1 (`6f634ac`)**: Accelerated all 9 real hotpaths (up to ~1,000×) and fixed audit bugs `BUG-01..BUG-03` with 9/9 bit-exact output checksums.
3. **Phase 2 (`c601838`)**: Landed `INV-001..INV-028` executable formal invariants (`server/invariants.py`, `docs/INVARIANTS.md`, `server/tests/test_invariants_formal.py`) and deterministic PRNG-seeded PBT (`server/tests/test_pbt_historical_bugs.py`, seed `20261207`).
4. **Phase 3 (`da20ff6`)**: Completed lossless ≥50% architectural distillation across backend & frontend (`8,308` lines, `-50.58%`, `58.23 c/l`) and fixed frontend stale-closure bug `BUG-04`.
5. **Phase 4 (current commit)**: Rebuilt `ui/dist/app.html`, verified 5 live views in real local Google Chrome 158 (0 errors, 0 overflow), and finalized `docs/DISTILL_REPORT.md`.

---

## 2. Deep Audit Findings & Real Bugs Fixed

Beyond the earlier v0.2.x audit items (`SEC-01..06`, `CON-01`, `FF-03/04`), our full-repository audit of `v0.3.0 @ d6222b6` surfaced **4 real functional bugs** and **9 severe performance bottlenecks**:

| ID | File | Root Cause | Fix Applied |
| :--- | :--- | :--- | :--- |
| **BUG-01** | `server/avt_server.py` | `avt_run_shots` checked `run_res.get("paused_reason")`, a key never populated by `ProjectManager.run_shots` (which returns `paused_budget` count + per-shot `reason`), causing budget-paused runs to emit misleading next-step guidance. | Inspect both `run_res.get("paused_budget")` and the first paused shot's `reason` in `results`. |
| **BUG-02** | `server/project_engine.py` | `reorder_shots` rebuilt `set(ordered_shot_ids)` on every iteration ($O(N^2)$) and duplicated shots whenever `ordered_shot_ids` contained duplicate IDs. | Single-pass `seen: set[str]` deduplication ($O(N)$), locked by `INV-013` and seeded PBT. |
| **BUG-03** | `server/project_engine.py` | `run_shots` scanned `shot_ids` linearly (`in shot_ids`) inside nested loops, and `_recalculate_spend` did not clamp negative ledger drift. | Pre-convert `shot_id_set = set(shot_ids)` ($O(1)$ lookup) and clamp `max(0.0, ...)` on both `charged_amount` and `reserved_amount`. |
| **BUG-04** | `ui/src/app.tsx` | 12 async tool handlers mutated state with `if (res?.project && snapshot) setSnapshot({ ...snapshot, ... })`, risking stale-closure overwrites when overlapping async calls (e.g., polling + shot edit) resolved out of order. | Unified all tool actions through `runToolAction` using functional updater `setSnapshot((prev) => prev ? { ...prev, active_project } : prev)`. |

---

## 3. Directive 1 — 9-Hotpath Deterministic Acceleration (`scripts/bench-hotpaths.mjs`)

Every benchmark computes a deterministic SHA-256 digest (`check`) over its full output and compares it bit-for-bit against `scripts/bench-baseline.json`.

| Hotpath Benchmark | Baseline (ms) | Optimized (ms) | Speedup | us/op | ops/s | Checksum Match |
| :--- | ---: | ---: | ---: | ---: | ---: | :--- |
| `motion_font_fit_60fps` | 5,398.68 | **5.47** | **987.32×** | 1.82 | 548,613 | `OK 22a0ea2bdeb914ed` |
| `motion_wrap_text_60fps` | 3,262.39 | **11.55** | **282.36×** | 9.63 | 103,858 | `OK c80012c21e90c1cb` |
| `project_enrich_urls_clone` | 783.80 | **11.02** | **71.16×** | 110.15 | 9,078 | `OK 7f701812353412fe` |
| `media_daemon_path_acl_check` | 61.41 | **2.15** | **28.56×** | 0.54 | 1,860,033 | `OK 48a8053ea4dac5d0` |
| `composer_ffmpeg_filter_probe` | 440.19 | **23.95** | **18.38×** | 1,197.46 | 835 | `OK 637a49143b84bc22` |
| `budget_estimate_course_catalog` | 32.43 | **1.93** | **16.81×** | 1.29 | 777,521 | `OK 34a48a38e66e5d26` |
| `redaction_scrub_studio_snapshot` | 145.75 | **24.88** | **5.86×** | 124.38 | 8,040 | `OK 68c2c7946bea645e` |
| `composer_paginate_subtitles` | 9.50 | **3.73** | **2.55×** | 23.29 | 42,931 | `OK 1b84fffeb1a7f8b2` |
| `project_reorder_shots_large` | 56.57 | **25.64** | **2.21×** | 5,126.93 | 195 | `OK 6c22c8276726fbb2` |

**Core architectural optimizations applied**:
- `motion_renderer.py`: LRU-cached FreeType font handles (`_load_font_cached`), binary-search truncation + memoized single-line fitting (`_fit_single_line_cached`), memoized word-wrap layout (`_wrap_text_cached`), and pre-compiled `_WRAP_TOKEN_RE` + reusable `_MEASURE_DRAW` surface (eliminating thousands of redundant `ImageFont.truetype` disk opens and `textbbox` calls per 60fps clip).
- `avt_server.py`: Replaced `json.loads(json.dumps(project))` deep-copy with direct recursive Python container cloning (`_clone_json_obj`) and per-snapshot `url_cache` deduplicating `os.path.exists` + `realpath` syscalls.
- `media_daemon.py`: Cached pre-computed `(root_str, root_prefix)` tuples and TTL-bounded `os.path.realpath` memoization (`_fast_realpath`) with zero `Path.resolve()` overhead on repeat ACL checks.
- `composer.py`: Cached `ffmpeg -filters` probe (`_ffmpeg_filters_output`), pre-compiled sentence splitter, and $O(L)$ running-unit subtitle pagination without repeated string slicing.
- `budget_guard.py`: Indexed model pricing catalog in $O(M)$ (`_index_models_catalog`) + per-call `(model, res, draft)` rate cache turning $O(S \cdot M)$ estimation into $O(M + S)$.
- `redaction.py`: Combined secret token patterns into a fast pre-filter regex + single-pass scanner skipping clean strings in $O(1)$ without allocating replacement objects.

---

## 4. Directive 2 — Lossless ≥50% Architectural Distillation (`scripts/check-loc.mjs`)

### Overall Before / After

| Scope | Baseline Files | Baseline Lines | Final Files | Final Lines | Delta | Final Avg c/l |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| `server/*.py` | 11 | 9,535 | 12 *(+`invariants.py`)* | **5,201** | **-45.45%** | 59.38 c/l |
| `ui/src/**` | 9 | 7,275 | 10 *(+`shared.tsx`)* | **3,107** | **-57.29%** | 56.31 c/l |
| **TOTAL** | **20** | **16,810** | **22** | **8,308** | **-50.58%** | **58.23 c/l** |

### Per-File Final Breakdown

- **`server/*.py` (5,201 lines, 59.38 c/l)**:
  - `aitoken_client.py`: 469 lines (54.8 c/l) — extracted `_atomic_save`, table-driven optional payload & output downloads
  - `auth_store.py`: 388 lines (49.1 c/l) — shared `_BASE_SEC_HEADERS`, `_resolve_sid`, `_send`/`_reply`
  - `avt_server.py`: 937 lines (79.4 c/l) — data-driven `_TOOL_SPECS` registry (42 tools), `_UI_META` table, shared `_run_animatic`
  - `budget_guard.py`: 281 lines (52.7 c/l) — comprehension-built `DEFAULT_PER_SECOND_CNY`, streamlined config updates
  - `colab_voice_bridge.py`: 161 lines (47.2 c/l) — concise template generation & binding
  - `composer.py`: 583 lines (57.7 c/l) — `_PRESET_ROWS` table, `_ffmpeg_atomic`, `_write_subtitle_bundle`, `_burn_subtitles_unified`
  - `errors.py`: 205 lines (45.4 c/l) — data-driven `_CLASSIFY_RULES` table + `_unlink_quietly`
  - `invariants.py`: 101 lines (85.9 c/l) — newly added `INV-001..INV-028` executable registry
  - `media_daemon.py`: 466 lines (49.2 c/l) — `_MEDIA_SEC_HEADERS`, `_send_empty`, `_crop_variant`
  - `motion_renderer.py`: 636 lines (56.7 c/l) — `_BG_SPECS` table, `_new_overlay`, `_draw_fitted`
  - `project_engine.py`: 831 lines (61.3 c/l) — `_active_take`, `_iter_shots`, `_adjacent_shot`, `_mutate_take`
  - `redaction.py`: 143 lines (39.3 c/l) — unified fast-path regex + recursive scrubber
- **`ui/src/**` (3,107 lines, 56.31 c/l)**:
  - `app.tsx`: 682 lines (53.6 c/l) — unified `runToolAction` (also fixing BUG-04), single `activeModal` state, shared `<Modal>`/`<FieldHead>`/`<ToggleSwitch>`
  - `components/AssetVault.tsx`: 430 lines (44.2 c/l) — shared `<AssetRow>`, data-driven filter/crop options
  - `components/Icons.tsx`: 90 lines (81.3 c/l) — `mk`/`pIcon` SVG icon factories (all 38 exports preserved)
  - `components/PromptInspector.tsx`: 262 lines (53.8 c/l) — unified `DraftForm` state + `<FieldHead>`
  - `components/shared.tsx`: 59 lines (40.0 c/l) — cross-component `<Modal>`, `<ToggleSwitch>`, `<FieldHead>`, `shotCode`, `getActiveTake`, `formatTimeMMSS`
  - `components/StageMonitor.tsx`: 300 lines (48.7 c/l) — lookup maps `AR_CLASSES`/`SAFE_ZONE_DEFAULTS`
  - `components/StoryboardDeck.tsx`: 238 lines (55.5 c/l) — `STATUS_DOTS` map + shared `<Modal>`
  - `demoSnapshot.ts`: 177 lines (111.5 c/l) — compact realistic demo fixture data
  - `styles.css`: 741 lines (54.6 c/l) — deduplicated tokens & grouped selector primitives (down from 2,452 lines, 100% identical computed styling)
  - `types.ts`: 128 lines (59.3 c/l) — shared `CurrencyBase` / `StationNetBase` interfaces

---

## 5. Directive 3 & 4 — Formal Invariants (`INV-001..INV-028`) & Seeded PBT

- **Tri-source Formal Invariants**:
  - Registry & executable checkers: `server/invariants.py` (`INVARIANT_REGISTRY`, `check_project_state_invariants`, `run_invariant_suite`)
  - Formal specification: `docs/INVARIANTS.md` (all 28 invariants with mathematical/logical definitions, violation consequences, and enforcement points)
  - Automated gate: `server/tests/test_invariants_formal.py` (verifies all 28 invariants live)
- **Deterministic Seeded PBT** (`server/tests/test_pbt_historical_bugs.py`, `SEED = 20261207`):
  - `test_pbt_sec05_redaction_never_leaks_and_is_idempotent` (300 seeded cases)
  - `test_pbt_sec01_sec03_sec06_path_acl_filename_and_cors` (400 seeded cases)
  - `test_pbt_con01_budget_floor_cap_and_ledger_conservation` (300 seeded cases)
  - `test_pbt_bug02_reorder_shots_and_slugify_bijection` (250 seeded cases)
  - `test_pbt_ff03_ff04_subtitle_pagination_timestamps_and_wrap` (250 seeded cases)
  - `test_pbt_media_aspect_crop_and_payload_rules` (200 seeded cases)
- **Pytest Full Gate**: `35 passed in 18.06s` under `-W error` (zero warnings, zero skipped, zero flake).

---

## 6. UI Bundle & Real Google Chrome Verification

- **Bundle Size**: `ui/dist/app.html` reduced from **799.3 KB** (`818,494` bytes) to **788.0 KB** (`806,916` bytes, **-11.3 KB**).
- **Zero-Emoji Check**: `0` decorative emojis across all `ui/src/**/*.{ts,tsx}` files (`npm test` PASS).
- **Real Chrome 158 (`--headless=new` via CDP) Verification**:

| View | Viewport | Theme | Horizontal Overflow | Console / Page Errors | Key DOM Checks | Status |
| :--- | :--- | :--- | :---: | :---: | :--- | :---: |
| Desktop Main | `1440×900` | `dark` | `false` (`1440/1440`) | `0` | Topbar `44px`, `4` clips, `977` chars | **PASS** |
| Desktop Light | `1440×900` | `light` | `false` (`1440/1440`) | `0` | Topbar `44px`, `4` clips, `977` chars | **PASS** |
| Doctor Modal | `1440×900` | `dark` | `false` (`1440/1440`) | `0` | `1` modal, `1,502` chars | **PASS** |
| Cost Ledger Modal | `1440×900` | `dark` | `false` (`1440/1440`) | `0` | `1` modal, `1,277` chars | **PASS** |
| Narrow Aux Unauth | `520×900` | `dark` | `false` (`520/520`) | `0` | Unauth strip visible, `4` clips (2-col grid) | **PASS** |

---

## 7. Round-2 Post-Merge Deep Audit Addendum (on `main`)

After fast-forward merging `feat/avt-100x-distill` (`a6b5ba9`) into `main`, a second adversarial full-repo audit uncovered and fixed **10 additional security, concurrency, UI state & parity defects**, locked by **4 new formal invariants (`INV-029..INV-032`)** and **250 additional seeded PBT fuzz cases**:

| ID | Severity | File | Root Cause | Fix & Verification |
| :--- | :---: | :--- | :--- | :--- |
| **R2-SEC-01** | HIGH | `server/avt_server.py` | `avt_render_motion_shot(output_path=...)` only rejected `..` parts, allowing arbitrary absolute system paths to be overwritten via `os.replace` and exposed in `media_daemon`. | Enforced `media_daemon._is_path_allowed` containment on `output_path` (`PATH_NOT_ALLOWED`, HTTP 403), locked by `INV-030`. |
| **R2-SEC-02** | HIGH | `server/media_daemon.py` | `_fast_realpath` 0.5s TTL cache could allow symlink-swap TOCTOU between ACL check and `open()` in `_serve_media` / `_require_allowed` / `_handle_upload`. | Added uncached live `_resolve_allowed_live()` for all HTTP I/O endpoints + symlink rejection on upload target, locked by `INV-030`. |
| **R2-SEC-03** | HIGH | `server/redaction.py` | `_KV_SECRET_PATTERN` omitted `password`, `bearer_token`, `auth_token`, `id_token`, `private_key`, `apikey` despite `SENSITIVE_DICT_KEYS` covering them, risking log/traceback leaks. | Aligned `_KV_SECRET_PATTERN` to 100% parity with `SENSITIVE_DICT_KEYS`, locked by `INV-031` + 100 seeded PBT cases. |
| **R2-BUG-05** | HIGH | `ui/src/components/StoryboardDeck.tsx` | `activeChapterId` initialized once on mount and never synced when switching projects or navigating across chapters via `StageMonitor` (`ArrowRight` / playlist). | Added `useEffect` syncing `activeChapterId` on `[project.project_id, selectedShotId]`. |
| **R2-BUG-06** | HIGH | `ui/src/components/PromptInspector.tsx` | Form state only re-synced on `[shot?.shot_id]`, so server-side updates to the same shot (1080p upgrade, AI `avt_update_shot`, tail-frame chaining) left stale form fields that overwrote changes on save. | Re-keyed `useEffect` on server-state fingerprint (`shotSyncKey`). |
| **R2-BUG-07** | HIGH | `server/motion_renderer.py` | `wrap_text` keyed LRU cache by `id(font)` (holding strong refs + address-reuse collision risk), and `detect_cjk_font_info()` ignored runtime `AVT_CJK_FONT` env changes. | Replaced with bounded `_WRAP_CACHE` keyed on `(path, size, index, text, limit)` and env-parameterized `_detect_cjk_font_cached(env_font)`. |
| **R2-BUG-08** | HIGH | `server/budget_guard.py` | `NaN` / `Inf` float comparisons return `False` in Python, silently bypassing `min_balance_floor` and `project_budget_limit` in `check_can_submit` and `_opt_floor`. | Added `math.isfinite()` fail-closed guard (`invalid_numeric_budget_parameter`) & `ValueError` in config updates, locked by `INV-029` + 100 seeded PBT cases. |
| **R2-BUG-09** | MEDIUM | `server/project_engine.py` | `upgrade_draft_shot` did not register `new_tid` in `_active_tasks` or pass `cancel_event`, so `avt_cancel_run` could not cancel in-flight 1080p upgrades. | Registered `new_tid` in `_active_tasks`, wired `cancel_event`, and cancelled upstream on `CancelledError` with `finally` cleanup. |
| **R2-BUG-10** | MEDIUM | `server/colab_voice_bridge.py` | `output_filename` interpolated raw `shot_id` without sanitizing `/` or `..`. | Sanitized `shot_id` via `re.sub(r'[^\w\-]+', '_', ...)`, locked by `INV-032` + 50 seeded PBT cases. |
| **R2-BUG-11** | MEDIUM | `skills/avt/SKILL.md`, `plugin.json`, `ui/package.json`, `server/pyproject.toml`, `ui/src/app.tsx` | `SKILL.md` referenced non-existent error code `FFMPEG_NOT_FOUND` (actual: `FFMPEG_MISSING`), and versions drifted across `0.1.0` / `0.3.0` / `0.4.0`. | Fixed error code to `FFMPEG_MISSING` and unified version to `0.4.0` across all manifests, locked by `INV-028` & `INV-032`. |

**Round-2 Post-Fix Verification**:
- `node scripts/check-loc.mjs --enforce`: **8,376 lines (-50.17% vs 16,810)**, **58.27 c/l <= 75.0** (PASS)
- `pytest -v -W error`: **36/36 PASSED** (incl. `INV-001..INV-032` + 1,950+ seeded PBT cases, 0 warnings)
- `npm run typecheck && npm test`: **0 errors**, `ui/dist/app.html` = **788.3 KB**, 0 emojis (PASS)
- `node scripts/bench-hotpaths.mjs`: **9/9 faster** (up to **826× / 280×**), **9/9 bit-exact checksum MATCH**

---

## 8. Round-3 Adversarial Audit & Creator-UX Optimization Addendum (`feat/avt-ux-audit-r3`)

From a real creator's end-to-end editing workflow and adversarial input boundary audit, Round 3 resolved **3 backend security/integrity edge cases** (locked by **3 new formal invariants `INV-033..INV-035`** + **50 additional seeded PBT cases**, bringing totals to **35 formal invariants** and **2,000+ PBT cases**) and shipped **7 hands-on workbench UX improvements**:

| ID | Category | File(s) | Root Cause / UX Friction | Fix & Verification |
| :--- | :---: | :--- | :--- | :--- |
| **R3-AUDIT-01** | Security | `server/avt_server.py` | `avt_prepare_anchor(local_path=...)`, `avt_preview_animatic(bgm_path=...)`, and `avt_compose_video(bgm_path=...)` accepted non-regular files (directories, `/dev/zero`, NUL bytes), risking hang/OOM on SHA-256 read or FFmpeg hang. | Added `_require_regular_file(raw_path, label)` rejecting NUL bytes, missing paths, directories, and non-regular device/FIFO files; locked by `INV-033`. |
| **R3-AUDIT-02** | Integrity | `server/project_engine.py` | `update_shot_5d()` blindly accepted `NaN`/`Inf`/negative `duration`, string `anchor_ids="anc_1"` (iterating into `['a','n','c','_','1']`!), and non-dict `motion_payload`. | Enforced finite `0.5 <= duration <= 60.0`, safe list normalization (`str -> [str]`, rejecting bad types), and `dict`-only `motion_payload`; locked by `INV-034` + 50 seeded PBT cases. |
| **R3-AUDIT-03** | Security | `server/aitoken_client.py` | `download_file(url, dest_path)` allowed arbitrary URL schemes (`file://`, `ftp://`) and unbounded streaming response size. | Enforced `http://`/`https://` scheme allowlist and streaming `max_bytes` cap (default 2 GiB); locked by `INV-035`. |
| **R3-UX-01** | Creator UX | `ui/src/app.tsx`, `ui/src/styles.css` | Users with multiple projects had no direct way to switch recent projects in the topbar. | Added subtle topbar `.project-switcher` `<select>` when `recent_projects.length > 1` wired to `app_select_project`. |
| **R3-UX-02** | Creator UX | `ui/src/components/shared.tsx`, `ui/src/components/StageMonitor.tsx` | Modals lacked `Escape`-to-close and `role="dialog" aria-modal="true"`, and pressing `Space`/`←`/`→`/`G` while a modal was open still manipulated the background stage. | Added `Escape` close + ARIA dialog attributes to `<Modal>` and gated `StageMonitor` hotkeys when `.modal-backdrop` is open. |
| **R3-UX-03** | Creator UX | `ui/src/components/PromptInspector.tsx`, `ui/src/app.tsx` | Editing shot parameters had no dirty indicator, no one-click revert, and no `Cmd+S / Ctrl+S` shortcut. | Added live `isDirty` tracking, accent dot + `保存 *`, one-click `还原`, `Cmd+S / Ctrl+S` save shortcut, and propagated dirty dot to narrow compact nav. |
| **R3-UX-04** | Creator UX | `ui/src/app.tsx` | In offline/demo mode (`!connected`), clicking Save, Move/Reorder, Templates, Guardrails, or Reveal/SaveCopy threw raw `"MCP App 服务未连接"` errors or silently did nothing. | Made offline/demo mode cleanly interactive for shot edits, timeline reordering, template switching, and guardrail edits, with clear info toasts for local FFmpeg/file operations. |
| **R3-UX-05** | Creator UX | `ui/src/components/AssetVault.tsx`, `ui/src/components/StageMonitor.tsx` | Re-uploading an edited file with the same filename failed to fire `<input type="file">` `onChange`; clicking the monitor `<video>` did not toggle play/pause. | Reset `fileInputRef.current.value = ""` in `finally`; wired click-on-`<video>` to `togglePlay()`. |
| **R3-UX-06** | Creator UX | `ui/src/app.tsx`, `ui/src/components/StoryboardDeck.tsx` | Narrow-pane users couldn't tell which shot they were editing or asset count without switching tabs, and had to tap twice to inspect a filmstrip clip. | Added dynamic badges (`精修 S01` + dirty dot, `素材 (N)`) in `.compact-nav` and double-click on `.film-clip` to jump directly to inspector. |
| **R3-UX-07** | Creator UX | `ui/src/components/PromptInspector.tsx` | Broken JSON in a `motion_card` shot's payload textarea was silently discarded on Save. | Added live `motionJsonError` inline warning and disabled Save/Reroll until valid JSON object is entered. |

**Round-3 Post-Fix Verification**:
- `node scripts/check-loc.mjs --enforce`: **8,392 lines (-50.08% vs 16,810)**, **58.83 c/l <= 75.0** (PASS)
- `pytest -v -W error`: **36/36 PASSED** (incl. `INV-001..INV-035` + 2,000+ seeded PBT cases, 0 warnings)
- `npm run typecheck && npm test`: **0 errors**, `ui/dist/app.html` = **790.5 KB**, 0 emojis (PASS)
- `node scripts/bench-hotpaths.mjs`: **9/9 faster** (up to **853× / 291×**), **9/9 bit-exact checksum MATCH**
- Real Google Chrome 158 CDP: **5/5 viewports + 6/6 interactive UX checks PASS** (`0` console/page errors, `0` horizontal overflow)


