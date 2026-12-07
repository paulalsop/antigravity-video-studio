#!/usr/bin/env node
/**
 * Antigravity Video Studio (avt) — Deterministic Hotpath Benchmark Suite
 *
 * Benchmarks 9 real production hotpaths in server/*.py with exact output
 * checksums (`check`) to guarantee zero semantic drift during optimization.
 *
 * Usage:
 *   node scripts/bench-hotpaths.mjs                 # Run & compare vs baseline if present
 *   node scripts/bench-hotpaths.mjs --save-baseline # Run & lock scripts/bench-baseline.json
 */

import { spawnSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const repoRoot = path.resolve(__dirname, "..");
const serverDir = path.join(repoRoot, "server");
const baselinePath = path.join(__dirname, "bench-baseline.json");
const saveBaseline = process.argv.includes("--save-baseline");

const venvPython = path.join(serverDir, ".venv", "bin", "python");
const pythonBin = fs.existsSync(venvPython) ? venvPython : "python3";

const pyBenchScript = String.raw`
import hashlib, json, os, sys, tempfile, time
from pathlib import Path
from PIL import Image, ImageDraw

sys.path.insert(0, os.environ["AVT_SERVER_DIR"])

import budget_guard
import composer
import media_daemon
import motion_renderer
import project_engine
import redaction
import avt_server

def sha_check(obj) -> str:
    raw = json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]

def run_bench(name: str, ops: int, fn):
    # Warmup 1 call? No — include real first-call cost for honest cold/steady mix, or measure full batch.
    t0 = time.perf_counter()
    result = fn()
    dt_s = max(1e-9, time.perf_counter() - t0)
    total_ms = dt_s * 1000.0
    us_per_op = (dt_s * 1e6) / max(1, ops)
    ops_per_sec = ops / dt_s
    return {
        "name": name,
        "ops": ops,
        "total_ms": round(total_ms, 3),
        "us_per_op": round(us_per_op, 3),
        "ops_per_sec": round(ops_per_sec, 1),
        "check": sha_check(result),
    }

results = []

with tempfile.TemporaryDirectory(prefix="avt_bench_") as tmp:
    tmp_path = Path(tmp)

    # 1. motion_font_fit_60fps: 600 frames x 5 calls/frame = 3,000 fit_single_line calls (10s @ 60fps card)
    draw = ImageDraw.Draw(Image.new("RGBA", (1920, 1080)))
    fit_inputs = [
        ("鸡兔同笼：35 个头，94 只脚 —— 抬脚魔法分步公式推导", 59, 1670, True),
        ("① 全部抬起 2 只脚：35 × 2 = 70 (只)", 38, 1548, True),
        ("② 地上剩下的脚：94 - 70 = 24 (只) 全部是小兔后腿", 38, 1548, True),
        ("小鸡 0 只脚着地，每只兔子还剩 2 只脚，差额除腿差秒出答案！", 23, 1548, False),
        ("★ 记忆口诀：吹哨齐抬两只脚，剩脚除以二得兔，超长测试文案 Antigravity Video Studio 2026 Pro Edition!", 34, 620, True),
    ]
    def b_motion_fit():
        sample = []
        for f in range(600):
            for txt, sz, mw, bold in fit_inputs:
                ft, font = motion_renderer.fit_single_line(draw, txt, sz, mw, bold=bold)
                if f in (0, 299, 599):
                    sample.append([ft, getattr(font, "size", 0)])
        return sample
    results.append(run_bench("motion_font_fit_60fps", 3000, b_motion_fit))

    # 2. motion_wrap_text_60fps: 300 frames x 4 multi-line CJK/English blocks = 1,200 wrap_text calls
    body_font = motion_renderer.load_font(30, bold=False)
    wrap_inputs = [
        "阳光明媚的卡通农场草地上，猫头鹰数学博士拿着木质点名板清点小鸡和小兔，Antigravity Video Studio 自动渲染 60fps 矢量板书！",
        "All objects remain at rest or in uniform motion in a straight line unless compelled to change state by external force F=ma. 牛顿第一定律核心解析。",
        "99.9% 医用级纯钛抑菌内胆，仅重 185g 比手机更轻盈，24小时长效锁温保冰，https://cn.aitoken.tools/v1/videos/generations?demo=1234567890",
        "深渊领主阿尔托斯在暴风雪中的哥特圣殿苏醒，面甲缝隙燃起熔岩金光，地面石砖寸寸龟裂并悬浮起金色火星。",
    ]
    def b_motion_wrap():
        sample = []
        for f in range(300):
            for txt in wrap_inputs:
                lines = motion_renderer.wrap_text(draw, txt, body_font, 460)
                if f in (0, 299):
                    sample.append(lines)
        return sample
    results.append(run_bench("motion_wrap_text_60fps", 1200, b_motion_wrap))

    # 3. composer_paginate_subtitles: 160 long course subtitle segments (vertical + horizontal, incl. unpunctuated)
    long_unpunct = "这是一段没有任何标点符号的超长语音识别口播文本用于测试中英文混合视觉宽度计算以及自动分页性能AntigravityVideoStudioCommercialPipeline2026" * 3
    base_segs = []
    for i in range(80):
        t0 = i * 8.0
        txt = (
            long_unpunct
            if i % 4 == 0
            else f"第{i+1}讲：我们把总脚数94减去假设全部抬脚的70只，地上还剩24只脚，每只兔子留2只脚，所以24除以2等于12只兔子，Antigravity课程字幕自动分页测试第{i+1}段！"
        )
        base_segs.append(composer.SubtitleSegment(start=t0, end=t0 + 7.5, text=txt))
    def b_paginate():
        out_v = composer.paginate_subtitle_segments(base_segs, is_vertical=True)
        out_h = composer.paginate_subtitle_segments(base_segs, is_vertical=False)
        return [
            [(s.start, s.end, s.text) for s in out_v],
            [(s.start, s.end, s.text) for s in out_h],
        ]
    results.append(run_bench("composer_paginate_subtitles", 160, b_paginate))

    # 4. budget_estimate_course_catalog: 10 chapters x 150 shots x 250-model catalog, repeated 10x
    bgm = budget_guard.BudgetGuardManager(tmp_path / "budget_data")
    catalog = [
        {"id": f"vendor-model-{m:03d}", "pricing": {"per_second": 0.04 + (m % 7) * 0.01}}
        for m in range(246)
    ] + [
        {"id": "seedance-2.5", "pricing": {"480p_per_second": 0.025, "720p_per_second": 0.072, "1080p_per_second": 0.105}},
        {"id": "seedance-2.0", "pricing": {"480p_per_second": 0.020, "720p_per_second": 0.058, "1080p_per_second": 0.085}},
        {"id": "seedance-flash", "pricing": {"480p_per_second": 0.015, "720p_per_second": 0.036, "1080p_per_second": 0.055}},
        {"id": "wan-3.0", "pricing": {"480p_per_second": 0.022, "720p_per_second": 0.060, "1080p_per_second": 0.095}},
    ]
    models_cycle = ["seedance-2.5", "seedance-2.0", "seedance-flash", "wan-3.0"]
    big_project = {
        "project_id": "course_45m",
        "budget_limit": 200.0,
        "chapters": [
            {
                "chapter_id": f"ch{c+1:02d}",
                "title": f"Chapter {c+1}",
                "shots": [
                    {
                        "shot_id": f"c{c+1:02d}_s{s+1:02d}",
                        "title": f"Shot {c+1}-{s+1}",
                        "kind": "motion_card" if s % 5 == 0 else "ai_video",
                        "duration": 5.0 + (s % 6),
                        "model": models_cycle[(c + s) % 4],
                        "resolution": "720p" if s % 2 == 0 else "1080p",
                        "draft": (s % 3 == 0),
                    }
                    for s in range(15)
                ],
            }
            for c in range(10)
        ],
    }
    def b_budget_est():
        last = None
        for _ in range(10):
            last = bgm.estimate_project_cost(big_project, currency="CNY", models_catalog=catalog)
        return last
    results.append(run_bench("budget_estimate_course_catalog", 1500, b_budget_est))

    # 5. project_reorder_shots_large: reorder 1,200-shot chapter (exercises O(N^2) set rebuild)
    pm = project_engine.ProjectManager(tmp_path / "pm_data", default_projects_root=tmp_path / "projects")
    large_shots = [
        {"shot_id": f"s{i:04d}", "title": f"Shot {i}", "kind": "ai_video", "duration": 5}
        for i in range(1200)
    ]
    proj_big, pdir_big = pm.create_or_update_project(
        title="Large Course Reorder",
        slug="large-reorder",
        chapters=[{"chapter_id": "ch01", "title": "Ch1", "shots": large_shots}],
    )
    partial_order = [f"s{i:04d}" for i in range(1199, 200, -1)]
    def b_reorder():
        last_ids = None
        for _ in range(5):
            p, _ = pm.reorder_shots(str(pdir_big), chapter_id="ch01", ordered_shot_ids=partial_order)
            last_ids = [s["shot_id"] for s in p["chapters"][0]["shots"]]
        return last_ids
    results.append(run_bench("project_reorder_shots_large", 5, b_reorder))

    # 6. redaction_scrub_studio_snapshot: 200x redact_obj on rich 40-shot studio snapshot
    snap_sample = {
        "auth": {"authenticated": True, "station": "cn", "api_key": "sk-cn-abcdef1234567890", "key_masked": "sk-cn-abcd...7890"},
        "remote_error": "HTTP 401 on https://cn-api.aitoken.tools/v1/quota?api_key=mySecretToken999&foo=bar Bearer eyJhbGciOiJIUzI1NiJ9.payload",
        "chapters": [
            {
                "chapter_id": f"ch{c:02d}",
                "title": f"第 {c} 章 物理教学实验",
                "shots": [
                    {
                        "shot_id": f"c{c:02d}_s{s:02d}",
                        "title": f"实验演示镜头 #{s}",
                        "kind": "ai_video",
                        "model": "seedance-2.5",
                        "resolution": "1080p",
                        "status": "succeeded",
                        "action_prompt": "高清科普实验室桌面镜头，慢推展示斜面滑块匀速运动，光线柔和通透。",
                        "dialogue": "现在观察滑块在光滑斜面上的加速度变化，注意读数。",
                        "style_tags": ["科普3D", "柔和棚拍", "高清特写"],
                        "takes": [
                            {"take_number": 1, "task_id": f"vid_{c}_{s}", "charged_amount": 0.42, "resolution": "480p"},
                            {"take_number": 2, "task_id": f"vid_{c}_{s}_hd", "charged_amount": 1.05, "resolution": "1080p"},
                        ],
                    }
                    for s in range(10)
                ],
            }
            for c in range(4)
        ],
    }
    def b_redaction():
        last = None
        for _ in range(200):
            last = redaction.redact_obj(snap_sample)
        return last
    results.append(run_bench("redaction_scrub_studio_snapshot", 200, b_redaction))

    # 7. composer_ffmpeg_filter_probe: 20 calls to _ffmpeg_has_filter
    filter_names = ["ass", "loudnorm", "sidechaincompress", "overlay"]
    def b_ff_filter():
        out = []
        for _ in range(5):
            for fn in filter_names:
                out.append(composer._ffmpeg_has_filter(fn))
        return out
    results.append(run_bench("composer_ffmpeg_filter_probe", 20, b_ff_filter))

    # 8. media_daemon_path_acl_check: 4,000 ACL checks across allowed roots, exact files & traversal attacks
    md = media_daemon.MediaDaemon(tmp_path / "md_data", allowed_roots=[tmp_path / "projects"])
    allowed_file = tmp_path / "projects" / "demo" / "takes" / "s01.mp4"
    allowed_file.parent.mkdir(parents=True, exist_ok=True)
    allowed_file.write_bytes(b"mp4")
    exact_file = tmp_path / "external_single.png"
    exact_file.write_bytes(b"png")
    md.register_file(exact_file)
    probe_paths = [
        (allowed_file, str(allowed_file)),
        (exact_file, str(exact_file)),
        (Path("/etc/passwd"), "/etc/passwd"),
        (tmp_path / "projects" / ".." / "secret.txt", str(tmp_path / "projects") + "/../secret.txt"),
    ]
    def b_acl():
        acc = []
        for i in range(1000):
            for p, raw in probe_paths:
                ok = md._is_path_allowed(p, raw_input=raw)
                if i == 0 or i == 999:
                    acc.append(ok)
        return acc
    results.append(run_bench("media_daemon_path_acl_check", 4000, b_acl))

    # 9. project_enrich_urls_clone: 100x _enrich_project_urls on a 40-shot project with real files
    app = avt_server.AVTStudioApp(
        data_dir=tmp_path / "app_data",
        projects_root=tmp_path / "app_projects",
        start_media_daemon=False,
    )
    try:
        ep_dir = tmp_path / "app_projects" / "enrich_demo"
        (ep_dir / "takes").mkdir(parents=True, exist_ok=True)
        (ep_dir / "assets").mkdir(parents=True, exist_ok=True)
        dummy_v = ep_dir / "takes" / "clip.mp4"
        dummy_v.write_bytes(b"0" * 16)
        dummy_a = ep_dir / "assets" / "anc.png"
        dummy_a.write_bytes(b"1" * 16)
        e_proj = {
            "project_id": "enrich_demo",
            "slug": "enrich_demo",
            "title": "Enrich Benchmark",
            "anchors": [{"anchor_id": f"a{i}", "name": f"Anchor {i}", "local_path": str(dummy_a)} for i in range(6)],
            "chapters": [
                {
                    "chapter_id": f"ch{c:02d}",
                    "title": f"Ch {c}",
                    "shots": [
                        {
                            "shot_id": f"c{c}_s{s}",
                            "title": f"Shot {s}",
                            "anchor_ids": ["a0", "a1"],
                            "action_prompt": "猫头鹰老师指向黑板推导方程。",
                            "style_tags": ["皮克斯3D"],
                            "camera": "中景缓推",
                            "lighting": "晨光",
                            "dialogue": "请注意这一步移项变号。",
                            "takes": [
                                {"take_number": 1, "local_video_path": str(dummy_v), "local_last_frame_path": str(dummy_a)},
                                {"take_number": 2, "local_video_path": str(dummy_v), "local_last_frame_path": str(dummy_a)},
                            ],
                        }
                        for s in range(10)
                    ],
                }
                for c in range(4)
            ],
            "deliverables": {"subtitled_mp4": str(dummy_v), "clean_mp4": str(dummy_v)},
        }
        def b_enrich():
            last = None
            for _ in range(100):
                last = app._enrich_project_urls(e_proj, ep_dir)
            # Normalize random session token & temp path out of check hash so baseline/after compare cleanly across runs!
            norm_urls = []
            for ch in last["chapters"]:
                for sh in ch["shots"]:
                    norm_urls.append([sh["compiled_prompt"], len(sh["takes"]), bool(sh["takes"][0].get("media_url"))])
            return [len(last["anchors"]), bool(last["anchors"][0].get("media_url")), bool(last["deliverables"].get("subtitled_mp4_url")), norm_urls]
        results.append(run_bench("project_enrich_urls_clone", 100, b_enrich))
    finally:
        app.close()

print(json.dumps(results, ensure_ascii=False))
`;

const proc = spawnSync(pythonBin, ["-c", pyBenchScript], {
  env: { ...process.env, AVT_SERVER_DIR: serverDir },
  encoding: "utf8",
  maxBuffer: 16 * 1024 * 1024,
});

if (proc.status !== 0) {
  console.error("[bench-hotpaths] Python benchmark failed:\n", proc.stderr || proc.stdout);
  process.exit(proc.status || 1);
}

const rows = JSON.parse(proc.stdout.trim());

if (saveBaseline) {
  fs.writeFileSync(
    baselinePath,
    JSON.stringify({ recorded_at: new Date().toISOString(), benchmarks: rows }, null, 2) + "\n",
    "utf8"
  );
  console.log(`[bench-hotpaths] Saved baseline to ${baselinePath}\n`);
}

let baselineMap = null;
if (fs.existsSync(baselinePath) && !saveBaseline) {
  const baseDoc = JSON.parse(fs.readFileSync(baselinePath, "utf8"));
  baselineMap = new Map(baseDoc.benchmarks.map((b) => [b.name, b]));
}

const pad = (s, n, right = false) => {
  const str = String(s);
  return right ? str.padStart(n) : str.padEnd(n);
};

if (baselineMap) {
  console.log(
    `${pad("Benchmark", 34)} | ${pad("Base(ms)", 10, true)} | ${pad("Curr(ms)", 10, true)} | ${pad("Speedup", 10, true)} | ${pad("us/op", 10, true)} | ${pad("ops/s", 12, true)} | ${pad("Check", 18)}`
  );
  console.log("-".repeat(118));
} else {
  console.log(
    `${pad("Benchmark", 34)} | ${pad("Time(ms)", 10, true)} | ${pad("us/op", 10, true)} | ${pad("ops/s", 12, true)} | ${pad("Check", 18)}`
  );
  console.log("-".repeat(94));
}

let checksumMismatch = false;
let anySlower = false;

for (const r of rows) {
  if (baselineMap) {
    const base = baselineMap.get(r.name);
    const ratio = base ? base.total_ms / Math.max(0.001, r.total_ms) : 1.0;
    const match = base ? base.check === r.check : true;
    if (!match) checksumMismatch = true;
    if (base && ratio < 1.0) anySlower = true;
    const status = match ? `OK ${r.check}` : `MISMATCH ${r.check}`;
    console.log(
      `${pad(r.name, 34)} | ${pad(base ? base.total_ms.toFixed(2) : "-", 10, true)} | ${pad(r.total_ms.toFixed(2), 10, true)} | ${pad(`${ratio.toFixed(2)}x`, 10, true)} | ${pad(r.us_per_op.toFixed(2), 10, true)} | ${pad(r.ops_per_sec.toFixed(1), 12, true)} | ${status}`
    );
  } else {
    console.log(
      `${pad(r.name, 34)} | ${pad(r.total_ms.toFixed(2), 10, true)} | ${pad(r.us_per_op.toFixed(2), 10, true)} | ${pad(r.ops_per_sec.toFixed(1), 12, true)} | ${r.check}`
    );
  }
}

if (checksumMismatch) {
  console.error("\n[bench-hotpaths] ERROR: Output checksum mismatch detected vs baseline!");
  process.exit(1);
}
if (baselineMap) {
  console.log(`\n[bench-hotpaths] All ${rows.length} output checksums MATCH baseline bit-for-bit.${anySlower ? " (Warning: some items slower)" : ""}`);
}
