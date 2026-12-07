import type { DoctorReport, StudioSnapshot } from "./types";

const svgDataUri = (svg: string) => `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`;

const OWL_THUMB = svgDataUri(
  `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 120"><defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#273244"/><stop offset="100%" stop-color="#171d28"/></linearGradient></defs><rect width="120" height="120" fill="url(#g)"/><circle cx="60" cy="60" r="32" fill="#e8dcc8"/><circle cx="48" cy="54" r="9" fill="#faf8f5"/><circle cx="72" cy="54" r="9" fill="#faf8f5"/><circle cx="48" cy="54" r="4" fill="#181b20"/><circle cx="72" cy="54" r="4" fill="#181b20"/><polygon points="60,58 54,67 66,67" fill="#d97742"/></svg>`
);
const FARM_THUMB = svgDataUri(
  `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 120"><defs><linearGradient id="s" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="#304352"/><stop offset="58%" stop-color="#7c8f99"/><stop offset="58%" stop-color="#355245"/><stop offset="100%" stop-color="#23382f"/></linearGradient></defs><rect width="120" height="120" fill="url(#s)"/><circle cx="88" cy="30" r="12" fill="#e6c896" fill-opacity="0.9"/></svg>`
);
const SHOT_01_STILL = svgDataUri(
  `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 960 540"><defs><linearGradient id="sky" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="#18202c"/><stop offset="52%" stop-color="#2a394a"/><stop offset="100%" stop-color="#4e616b"/></linearGradient><radialGradient id="sun" cx="74%" cy="32%" r="34%"><stop offset="0%" stop-color="#f2c48d" stop-opacity="0.58"/><stop offset="55%" stop-color="#d98752" stop-opacity="0.18"/><stop offset="100%" stop-color="#18202c" stop-opacity="0"/></radialGradient><linearGradient id="hill1" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="#2e4a3d"/><stop offset="100%" stop-color="#1d3228"/></linearGradient><linearGradient id="hill2" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="#3b5e4b"/><stop offset="100%" stop-color="#223a2e"/></linearGradient></defs><rect width="960" height="540" fill="url(#sky)"/><rect width="960" height="540" fill="url(#sun)"/><circle cx="712" cy="172" r="34" fill="#f7dec0" fill-opacity="0.82"/><path d="M0 360 Q220 308 470 348 T960 328 L960 540 L0 540 Z" fill="url(#hill1)"/><path d="M0 412 Q310 370 630 404 T960 382 L960 540 L0 540 Z" fill="url(#hill2)"/><g transform="translate(270,224)"><ellipse cx="82" cy="164" rx="52" ry="12" fill="#13221a" fill-opacity="0.45"/><ellipse cx="82" cy="108" rx="46" ry="54" fill="#dfd3bf"/><ellipse cx="82" cy="118" rx="31" ry="38" fill="#f2eadc"/><circle cx="65" cy="86" r="14" fill="#fbfaf8"/><circle cx="99" cy="86" r="14" fill="#fbfaf8"/><circle cx="67" cy="86" r="6" fill="#181b20"/><circle cx="101" cy="86" r="6" fill="#181b20"/><polygon points="82,94 74,107 90,107" fill="#d97742"/><rect x="128" y="88" width="52" height="62" rx="4" fill="#5e4736" stroke="#856851" stroke-width="2"/><line x1="138" y1="106" x2="170" y2="106" stroke="#d8c8b0" stroke-width="2.5"/><line x1="138" y1="119" x2="164" y2="119" stroke="#d8c8b0" stroke-width="2.5"/><line x1="138" y1="132" x2="160" y2="132" stroke="#d8c8b0" stroke-width="2.5"/></g><g transform="translate(565,332)" fill="#ebe4d8"><ellipse cx="26" cy="52" rx="19" ry="14"/><circle cx="40" cy="40" r="11"/><polygon points="50,40 57,43 50,46" fill="#d97742"/></g><g transform="translate(650,320)" fill="#f3efe8"><ellipse cx="32" cy="58" rx="24" ry="18"/><circle cx="18" cy="42" r="13"/><ellipse cx="14" cy="18" rx="4.5" ry="15"/><ellipse cx="24" cy="16" rx="4.5" ry="15"/></g></svg>`
);
const SHOT_02_STILL = svgDataUri(
  `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 960 540"><defs><linearGradient id="sky2" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="#1c2734"/><stop offset="60%" stop-color="#3c5263"/><stop offset="100%" stop-color="#5d727c"/></linearGradient><radialGradient id="glow2" cx="46%" cy="38%" r="42%"><stop offset="0%" stop-color="#e59762" stop-opacity="0.34"/><stop offset="100%" stop-color="#1c2734" stop-opacity="0"/></radialGradient></defs><rect width="960" height="540" fill="url(#sky2)"/><rect width="960" height="540" fill="url(#glow2)"/><path d="M0 375 Q280 340 560 368 T960 352 L960 540 L0 540 Z" fill="#2c493b"/><path d="M0 432 Q360 398 720 426 T960 412 L960 540 L0 540 Z" fill="#21382d"/><circle cx="320" cy="290" r="46" fill="#e4d8c3"/><circle cx="305" cy="282" r="11" fill="#fff"/><circle cx="335" cy="282" r="11" fill="#fff"/><circle cx="305" cy="282" r="4.5" fill="#181b20"/><circle cx="335" cy="282" r="4.5" fill="#181b20"/><polygon points="320,289 312,300 328,300" fill="#d97742"/><path d="M372 288 Q396 270 420 278 M374 300 Q402 292 426 300" stroke="#e8c28a" stroke-width="3" fill="none" stroke-linecap="round"/><g transform="translate(570,275)" fill="#f3efe8"><ellipse cx="44" cy="76" rx="22" ry="30"/><circle cx="44" cy="40" r="16"/><ellipse cx="36" cy="14" rx="5" ry="18"/><ellipse cx="52" cy="14" rx="5" ry="18"/><rect x="34" y="102" width="6" height="24" rx="3"/><rect x="48" y="102" width="6" height="24" rx="3"/></g></svg>`
);
const SHOT_03_STILL = svgDataUri(
  `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 960 540"><rect width="960" height="540" fill="#12161c"/><rect x="56" y="48" width="848" height="444" rx="12" fill="#171c24" stroke="#ffffff" stroke-opacity="0.09" stroke-width="2"/><text x="104" y="116" fill="#9ba1aa" font-family="sans-serif" font-size="22" letter-spacing="2">FORMULA STEPS</text><text x="104" y="164" fill="#edeef0" font-family="sans-serif" font-size="36" font-weight="600">35 个头 · 94 只脚</text><line x1="104" y1="192" x2="856" y2="192" stroke="#ffffff" stroke-opacity="0.1" stroke-width="1.5"/><text x="104" y="254" fill="#edeef0" font-family="monospace" font-size="30">01  35 × 2 = 70</text><text x="510" y="254" fill="#9ba1aa" font-family="sans-serif" font-size="22">全部抬起 2 只脚</text><text x="104" y="324" fill="#edeef0" font-family="monospace" font-size="30">02  94 - 70 = 24</text><text x="510" y="324" fill="#9ba1aa" font-family="sans-serif" font-size="22">地上余脚皆为兔后腿</text><text x="104" y="394" fill="#e5673b" font-family="monospace" font-size="32" font-weight="700">03  24 ÷ 2 = 12 只兔</text><text x="510" y="394" fill="#9ba1aa" font-family="sans-serif" font-size="22">小鸡 = 35 - 12 = 23</text></svg>`
);

export function buildDemoDoctorReport(): DoctorReport {
  const checks: DoctorReport["checks"] = [
    { id: "runtime", name: "Python & Pillow 渲染引擎", status: "pass", detail: "Python 3.12 · Pillow 11.1 (Darwin arm64)", fix_hint: "" },
    { id: "ffmpeg", name: "FFmpeg / FFprobe 母带管线", status: "pass", detail: "ffmpeg 7.1 · loudnorm / sidechaincompress / overlay 就绪", fix_hint: "" },
    { id: "cjk_font", name: "中文字体（板书与字幕）", status: "pass", detail: "PingFang SC (/System/Library/Fonts/PingFang.ttc)", fix_hint: "" },
    { id: "disk_space", name: "工程磁盘剩余空间", status: "pass", detail: "128.40 GB 可用 (~/avt-projects)", fix_hint: "" },
    { id: "media_daemon", name: "本地流媒体与直传服务", status: "pass", detail: "http://127.0.0.1:54120 · HTTP 206 Range 已启用", fix_hint: "" },
    { id: "aitoken_auth", name: "aitoken 双站密钥与连通性", status: "pass", detail: "国内站 (sk-cn-ab12...9f0e) · 延迟 38.4ms · 余额 ¥186.40 · 12 个模型", fix_hint: "" },
    { id: "colab_gpu", name: "/colab-gpu 语音克隆联动", status: "pass", detail: "已检测到 colab-gpu 插件（CosyVoice 2 / IndexTTS-2）", fix_hint: "" },
    { id: "temp_hygiene", name: "临时文件检查", status: "warn", detail: "本地演示预览模式", fix_hint: "连接工作台服务后可执行 .tmp 残留清理。" },
  ];
  return {
    ok: true,
    overall_status: "healthy",
    passed: 7,
    warnings: 1,
    failed: 0,
    summary_lines: checks.map((c) => `${c.status.toUpperCase()} ${c.name}: ${c.detail}`),
    checks,
  };
}

export function buildDemoSnapshot(opts?: { unauth?: boolean }): StudioSnapshot {
  const authenticated = !opts?.unauth;
  const masked = authenticated ? "sk-cn-ab12...9f0e" : "";
  return {
    auth: {
      authenticated,
      station: "cn",
      station_label: "国内站 cn.aitoken.tools",
      station_short: "国内站",
      web_base: "https://cn.aitoken.tools",
      api_base: "https://cn-api.aitoken.tools/v1",
      currency: "CNY",
      currency_symbol: "¥",
      key_masked: masked,
      configured_stations: {
        cn: { station: "cn", label: "国内站 cn.aitoken.tools", short_label: "国内站", authenticated, key_masked: masked, currency: "CNY", currency_symbol: "¥", web_base: "https://cn.aitoken.tools", api_base: "https://cn-api.aitoken.tools/v1" },
        global: { station: "global", label: "国际站 aitoken.tools", short_label: "国际站", authenticated: false, key_masked: "", currency: "USD", currency_symbol: "$", web_base: "https://aitoken.tools", api_base: "https://api.aitoken.tools/v1" },
      },
    },
    quota: authenticated ? { station: "cn", currency: "CNY", currency_symbol: "¥", available_balance: 186.4, frozen_amount: 0.0, key_limit: 500.0 } : null,
    remote_error: null,
    models: [
      { id: "seedance-2.5", type: "video", supports_draft: true },
      { id: "seedance-2.0", type: "video", supports_draft: false },
      { id: "seedance-flash", type: "video", supports_draft: false },
      { id: "wan-3.0", type: "video", supports_draft: false },
    ],
    guardrails: { min_balance_floor_cny: 20.0, min_balance_floor_usd: 5.0, default_project_budget_cny: 20.0, default_project_budget_usd: 10.0, require_pilot_for_long_projects: true, pilot_shot_threshold: 8 },
    ffmpeg: { available: true, ffmpeg_path: "/opt/homebrew/bin/ffmpeg", ffprobe_path: "/opt/homebrew/bin/ffprobe", version: "ffmpeg version 7.1" },
    media_daemon: { origin: "http://127.0.0.1:54120", base_url: "" },
    platform_presets: [
      { id: "bilibili_16x9", label: "B站 / YouTube / 网课 (16:9)", aspect_ratio: "16:9", resolution: "1080p", width: 1920, height: 1080, fps: 30, loudnorm_i: -16, safe_zone: "subtitle_16x9" },
      { id: "douyin_9x16", label: "抖音 / Reels (9:16 竖屏)", aspect_ratio: "9:16", resolution: "1080p", width: 1080, height: 1920, fps: 30, loudnorm_i: -14, safe_zone: "douyin_9x16" },
      { id: "cinema_21x9", label: "宽银幕电影 / CG (21:9)", aspect_ratio: "21:9", resolution: "1080p", width: 2520, height: 1080, fps: 24, loudnorm_i: -16, safe_zone: "cinema_21x9" },
      { id: "square_1x1", label: "信息流 / 主图 (1:1)", aspect_ratio: "1:1", resolution: "1080p", width: 1080, height: 1080, fps: 30, loudnorm_i: -15, safe_zone: "square_1x1" },
    ],
    active_project: {
      project_id: "edu_chicken_rabbit", slug: "edu_chicken_rabbit", title: "60秒趣味讲题：鸡兔同笼抬脚魔法",
      track: "education", aspect_ratio: "16:9", resolution: "1080p", budget_limit: 20.0, pilot_approved: true,
      project_dir: "/demo/avt-projects/edu_chicken_rabbit", charged_amount: 1.83, reserved_amount: 0.0,
      anchors: [
        { anchor_id: "anc_owl", name: "猫头鹰数学博士定妆图", asset_type: "image", local_path: "/demo/assets/owl_prof.png", sha256: "a82e9f0c", asset_id: "asset_owl_9921", reused_from_cache: true, crop_mode: "crop", aspect_ratio: "16:9", status: "available", media_url: OWL_THUMB, tags: ["角色", "教育"] },
        { anchor_id: "anc_farm", name: "清晨卡通农场草地场景", asset_type: "image", local_path: "/demo/assets/farm_bg.png", sha256: "b19d4412", asset_id: "asset_farm_3018", reused_from_cache: false, crop_mode: "blur_pad", aspect_ratio: "16:9", status: "available", media_url: FARM_THUMB, tags: ["场景", "教育"] },
        { anchor_id: "anc_voice", name: "王老师 8s 专属音色", asset_type: "audio", local_path: "/demo/assets/teacher_voice.wav", sha256: "c740118e", asset_id: "asset_aud_7740", status: "available", tags: ["配音"] },
      ],
      chapters: [{
        chapter_id: "ch01", title: "第 1 章：情境引入与抬脚魔法",
        shots: [
          {
            shot_id: "s01", chapter_id: "ch01", index: 1, title: "农场清晨点名悬念", kind: "ai_video", duration: 10,
            model: "seedance-2.5", mode: "reference", resolution: "480p", draft: true, anchor_ids: ["anc_owl", "anc_farm"],
            action_prompt: "阳光明媚的卡通农场草地上，猫头鹰数学博士拿着木质点名板清点小鸡和小兔，小动物们好奇探头，营造轻松有趣的问题悬念。",
            style_tags: ["皮克斯 3D 卡通", "明亮清晨草地"], camera: "中景缓推", lighting: "温暖晨光柔和投影",
            dialogue: "农场里一共有 35 个头、94 只脚，到底有几只小鸡、几只小兔呢？", sfx_prompt: "清脆鸟鸣与轻快木琴背景音",
            no_embedded_text: true, compiled_prompt: "主体保持参考图特征一致（猫头鹰数学博士定妆图, 清晨卡通农场草地场景）。阳光明媚的卡通农场草地上，猫头鹰数学博士拿着木质点名板清点小鸡和小兔。",
            status: "succeeded", progress: 100, active_take_index: 1,
            takes: [
              { take_number: 1, task_id: "vid_demo_001", kind: "ai_video", model: "seedance-2.5", resolution: "480p", is_draft: true, starred: false, poster_url: SHOT_01_STILL, charged_amount: 0.25, prompt_used: "初版草稿：猫头鹰点名悬念（镜头略偏右）", created_at: "2026-12-05T10:12:00Z" },
              { take_number: 2, task_id: "vid_demo_002", kind: "ai_video", model: "seedance-2.5", resolution: "480p", is_draft: true, starred: true, poster_url: SHOT_01_STILL, charged_amount: 0.25, prompt_used: "精修版：中景缓推，小鸡小兔眼神灵动", created_at: "2026-12-05T10:15:30Z" },
            ],
          },
          {
            shot_id: "s02", chapter_id: "ch01", index: 2, title: "吹哨抬脚魔法演绎", kind: "ai_video", duration: 12,
            model: "seedance-2.5", mode: "first_frame", resolution: "1080p", draft: false, chain_from_previous_last_frame: true, anchor_ids: ["anc_owl"],
            action_prompt: "猫头鹰博士吹响金色口哨，草地上的小鸡齐刷刷抬起两只脚一屁股坐到草地上；白兔抬起两只前爪，稳稳用后腿站立并欢快招手。",
            style_tags: ["皮克斯 3D 卡通", "明亮清晨草地"], camera: "中景平视缓推", lighting: "通透日光立体质感",
            dialogue: "假如吹一声口哨，让每只动物都抬起 2 只脚——站着的就全是小兔子啦！", sfx_prompt: "清脆口哨声配合欢快草地轻音乐",
            no_embedded_text: true, status: "succeeded", progress: 100, active_take_index: 0,
            takes: [{ take_number: 1, task_id: "vid_demo_003", kind: "ai_video", model: "seedance-2.5", resolution: "1080p", is_draft: false, starred: true, poster_url: SHOT_02_STILL, charged_amount: 1.26, created_at: "2026-12-05T10:18:10Z" }],
          },
          {
            shot_id: "s03", chapter_id: "ch01", index: 3, title: "分步竖式公式板书", kind: "motion_card", duration: 10,
            model: "code", mode: "motion_card", resolution: "1080p", draft: false, anchor_ids: [],
            action_prompt: "", style_tags: [], camera: "", lighting: "",
            dialogue: "总共抬起 35 乘 2 等于 70 只脚，地上还剩 24 只脚，所以兔子有 12 只！", sfx_prompt: "",
            no_embedded_text: true, motion_template: "formula_steps",
            motion_payload: {
              badge: "抬脚法 · 分步公式推导", title: "鸡兔同笼：35 个头，94 只脚",
              steps: [
                { expr: "35 × 2 = 70 (只)", note: "全部抬起 2 只脚" },
                { expr: "94 - 70 = 24 (只)", note: "地上剩下的全是兔子后腿" },
                { expr: "24 ÷ 2 = 12 (只兔)", note: "小鸡 = 35 - 12 = 23 只" },
              ],
              takeaway: "吹哨齐抬两只脚，剩脚除以二得兔！",
            },
            status: "succeeded", progress: 100, active_take_index: 0,
            takes: [{ take_number: 1, kind: "motion_card", template: "formula_steps", resolution: "1920x1080", is_draft: false, poster_url: SHOT_03_STILL, charged_amount: 0.0, created_at: "2026-12-05T10:19:02Z" }],
          },
          {
            shot_id: "s04", chapter_id: "ch01", index: 4, title: "随堂互动与口诀收尾", kind: "motion_card", duration: 8,
            model: "code", mode: "motion_card", resolution: "1080p", draft: false, anchor_ids: [],
            action_prompt: "", style_tags: [], camera: "", lighting: "",
            dialogue: "考考你：20 个头、54 只脚，小兔子有几只？记住口诀三秒出答案！", sfx_prompt: "",
            no_embedded_text: true, motion_template: "quiz_recap",
            motion_payload: { question: "20 个头、54 只脚，兔子有几只？", answer: "(54 - 20×2) ÷ 2 = 7 只小兔！", recap: "总脚减假设，差额除腿差！" },
            status: "pending", progress: 0, active_take_index: -1, takes: [],
          },
        ],
      }],
      deliverables: {
        platform_preset: "bilibili_16x9", subtitled_mp4: "/demo/exports/edu_chicken_rabbit_subtitled.mp4",
        clean_mp4: "/demo/exports/edu_chicken_rabbit_clean.mp4", srt_path: "/demo/exports/edu_chicken_rabbit.srt",
        vtt_path: "/demo/exports/edu_chicken_rabbit.vtt", cover_jpg: "/demo/exports/edu_chicken_rabbit_cover.jpg",
        cover_jpg_url: SHOT_01_STILL, animatic_mp4: "/demo/exports/edu_chicken_rabbit_animatic.mp4",
        subtitles_burned: true, subtitle_count: 6,
        chapter_pack: [{ chapter_id: "ch01", title: "第 1 章：情境引入与抬脚魔法", path: "/demo/exports/ch01.mp4", duration: 40 }],
      },
    },
    cost_estimate: { currency: "CNY", currency_symbol: "¥", estimated_total_configured: 1.51, estimated_all_draft_480p: 0.55, estimated_all_1080p: 2.31, project_budget_limit: 20.0, min_balance_floor: 20.0, exceeds_project_budget: false },
    validation: { valid: true, blocking_errors: [], warnings: [], summary: { chapters: 1, total_shots: 4, ai_shots: 2, motion_card_shots: 2, total_duration_seconds: 40, aspect_ratio: "16:9", blocking_error_count: 0, warning_count: 0 } },
    cost_ledger: {
      currency: "CNY", currency_symbol: "¥", entry_count: 5, total_charged: 1.91, draft_charged: 0.5, final_hd_charged: 1.26,
      image_anchor_charged: 0.15, free_motion_renders: 1, simulated_dry_runs: 1,
      by_model: { "seedance-2.5": 1.76, "seedream-5.5": 0.15, "code:formula_steps": 0.0 },
      by_shot: { s01: 0.5, s02: 1.26, s03: 0.0 }, budget_limit: 20.0,
      entries: [
        { entry_id: "led_01", timestamp: "2026-12-05T10:08:12Z", operation: "animatic_dry_run", model: "code:animatic_card", resolution: "720p", is_draft: false, simulated: true, currency: "CNY", amount: 0.0, note: "$0 免费预演片合成（4 镜，40s）" },
        { entry_id: "led_02", timestamp: "2026-12-05T10:10:05Z", operation: "image_anchor", model: "seedream-5.5", resolution: "1920x1080", is_draft: false, simulated: false, currency: "CNY", amount: 0.15, note: "定妆图生成: anc_owl" },
        { entry_id: "led_03", timestamp: "2026-12-05T10:12:00Z", operation: "ai_video", shot_id: "s01", take_number: 1, model: "seedance-2.5", resolution: "480p", is_draft: true, simulated: false, currency: "CNY", amount: 0.25, task_id: "vid_demo_001", note: "480p 样片试拍" },
        { entry_id: "led_04", timestamp: "2026-12-05T10:15:30Z", operation: "ai_video", shot_id: "s01", take_number: 2, model: "seedance-2.5", resolution: "480p", is_draft: true, simulated: false, currency: "CNY", amount: 0.25, task_id: "vid_demo_002", note: "480p 样片重拍" },
        { entry_id: "led_05", timestamp: "2026-12-05T10:18:10Z", operation: "draft_upgrade", shot_id: "s02", take_number: 1, model: "seedance-2.5", resolution: "1080p", is_draft: false, simulated: false, currency: "CNY", amount: 1.26, task_id: "vid_demo_003", note: "原种子直升 1080p" },
      ],
    },
    recent_projects: [{ project_id: "edu_chicken_rabbit", slug: "edu_chicken_rabbit", title: "60秒趣味讲题：鸡兔同笼抬脚魔法", track: "education", project_dir: "/demo/avt-projects/edu_chicken_rabbit", updated_at: "2026-12-05T10:20:00Z" }],
    ip_library: [
      { id: "ip_owl_01", name: "猫头鹰数学博士 (常驻IP)", asset_type: "image", tags: ["教育", "角色"], local_path: "/demo/ip/owl.png", sha256: "a82e9f0c", media_url: OWL_THUMB },
      { id: "ip_voice_01", name: "王老师温和女声 8s", asset_type: "audio", tags: ["配音", "网课"], local_path: "/demo/ip/voice.wav", sha256: "c740118e" },
    ],
    starter_templates: [
      { id: "edu_chicken_rabbit", track: "education", badge: "教育课", title: "60秒趣味讲题：鸡兔同笼抬脚魔法", subtitle: "AI情景动画 + 纯代码分步竖式板书（16:9）", aspect_ratio: "16:9", resolution: "1080p", budget_limit: 20, chapters: [] },
      { id: "ecom_thermos_ad", track: "ecommerce", badge: "商品广告", title: "15秒痛点带货：纯钛轻量保温杯", subtitle: "9:16 竖屏抖音安全区 · 480p样片 + 参数卡", aspect_ratio: "9:16", resolution: "1080p", budget_limit: 15, chapters: [] },
      { id: "cg_boss_awakening", track: "game_cg", badge: "游戏 CG", title: "宽银幕 Boss 登场：深渊领主苏醒", subtitle: "21:9 电影画幅 · 尾帧续接 + 章节黑幕", aspect_ratio: "21:9", resolution: "1080p", budget_limit: 30, chapters: [] },
    ],
  };
}
