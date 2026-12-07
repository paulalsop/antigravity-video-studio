import { render } from "preact";
import { useCallback, useEffect, useMemo, useRef, useState } from "preact/hooks";
import { App } from "@modelcontextprotocol/ext-apps";
import { AssetVault } from "./components/AssetVault";
import {
  AvtMark, IconActivity, IconCheck, IconExport, IconExternalLink, IconFilm,
  IconLedger, IconLock, IconMoon, IconRefresh, IconShield, IconSun, IconTrash,
} from "./components/Icons";
import { PromptInspector } from "./components/PromptInspector";
import { FieldHead, Modal, shotCode, ToggleSwitch } from "./components/shared";
import { StageMonitor } from "./components/StageMonitor";
import { StoryboardDeck } from "./components/StoryboardDeck";
import { buildDemoDoctorReport, buildDemoSnapshot } from "./demoSnapshot";
import type {
  BrowserAuthSession, ConnectivityResult, DoctorReport,
  Shot, StationId, StudioSnapshot, ThemeMode, VideoProject,
} from "./types";

const TRACK_LABELS: Record<string, string> = { education: "教育课", ecommerce: "商品广告", game_cg: "游戏 CG" };
const COMPACT_TABS = [["stage", "监视器"], ["inspector", "精修"], ["vault", "素材与交付"]] as const;
const CHANGE_FIELDS: Array<[keyof Shot, string]> = [
  ["action_prompt", "画面动作"], ["dialogue", "配音与字幕"], ["style_tags", "视觉风格"],
  ["camera", "景别运镜"], ["lighting", "光影氛围"], ["model", "生成模型"],
  ["draft", "480p样片"], ["anchor_ids", "参考锚点"], ["sfx_prompt", "音效配乐"],
];
type ModalKind = "auth" | "guardrails" | "doctor" | "ledger" | null;

const errMsg = (err: unknown): string => (err instanceof Error ? err.message : String(err));

function parseToolPayload(result: unknown): Record<string, unknown> | null {
  if (!result || typeof result !== "object") return null;
  const txt = (result as { content?: Array<{ type?: string; text?: string }> }).content?.find((c) => c.type === "text" && c.text)?.text;
  if (!txt) return null;
  try { return JSON.parse(txt) as Record<string, unknown>; } catch { return null; }
}

function getUrlParams(): URLSearchParams {
  try { return new URLSearchParams(window.location.search); } catch { return new URLSearchParams(); }
}

function formatDirectorChangeOrder(project: VideoProject | null, shot: Shot, draft: Record<string, unknown>): string {
  const diffs: string[] = [];
  for (const [key, label] of CHANGE_FIELDS) {
    if (key in draft && JSON.stringify(shot[key] ?? "") !== JSON.stringify(draft[key] ?? "")) {
      const valStr = Array.isArray(draft[key]) ? (draft[key] as string[]).join(" / ") : String(draft[key] ?? "");
      diffs.push(`- ${label} (${String(key)}): ${valStr}`);
    }
  }
  const boundAnchors = ((draft.anchor_ids as string[]) || shot.anchor_ids || []).join(", ") || "无";
  const lines = [
    "[AVT 导演修改单]",
    `project_dir: ${project?.project_dir || ""}`,
    `project_id: ${project?.project_id || ""}`,
    `shot_id: ${shot.shot_id} (${shotCode(shot)} · ${shot.title} · ${shot.kind} · ${Math.round(shot.duration)}s)`,
  ];
  if (diffs.length > 0) lines.push("改动字段:", ...diffs);
  else lines.push(`当前动作: ${String(draft.action_prompt || shot.action_prompt || "(空)")}`, `当前台词: ${String(draft.dialogue || shot.dialogue || "(空)")}`);
  lines.push(`预期效果: 保持绑定锚点 (${boundAnchors}) 与字幕同步一致，确认修改后请调用 avt_update_shot(project_id="${project?.project_id || ""}", shot_id="${shot.shot_id}", updates={...}) 并执行 avt_run_shots(shot_ids=["${shot.shot_id}"], force_reroll=True)。`);
  return lines.join("\n");
}

function StudioApp() {
  const appRef = useRef<App | null>(null);
  const urlParams = useMemo(() => getUrlParams(), []);
  const isDemoMode = urlParams.get("demo") === "1";
  const initialModal = (["auth", "guardrails", "doctor", "ledger"] as const).find((m) => m === urlParams.get("modal")) || null;

  const [connected, setConnected] = useState(false);
  const [snapshot, setSnapshot] = useState<StudioSnapshot | null>(null);
  const [selectedShotId, setSelectedShotId] = useState<string | null>(null);
  const [theme, setTheme] = useState<ThemeMode>(urlParams.get("theme") === "light" ? "light" : "dark");
  const [compactTab, setCompactTab] = useState<"stage" | "inspector" | "vault">("stage");
  const [inspectorDirty, setInspectorDirty] = useState(false);
  const [selectedPreset, setSelectedPreset] = useState("");
  const [busyAction, setBusyAction] = useState<string | null>(null);
  const [toast, setToast] = useState<{ msg: string; tone: "info" | "ok" | "error" } | null>(null);
  const [activeModal, setActiveModal] = useState<ModalKind>(initialModal);
  const [doctorReport, setDoctorReport] = useState<DoctorReport | null>(isDemoMode ? buildDemoDoctorReport() : null);
  const [connResult, setConnResult] = useState<ConnectivityResult | null>(null);
  const [connError, setConnError] = useState<string | null>(null);
  const [apiKeyInput, setApiKeyInput] = useState("");
  const [stationChoice, setStationChoice] = useState<StationId>("cn");
  const [authSession, setAuthSession] = useState<BrowserAuthSession | null>(null);
  const [floorInput, setFloorInput] = useState("20");
  const [budgetInput, setBudgetInput] = useState("50");
  const [pilotGateInput, setPilotGateInput] = useState(true);

  const notify = useCallback((msg: string, tone: "info" | "ok" | "error" = "info") => {
    setToast({ msg, tone });
    setTimeout(() => setToast((cur) => (cur?.msg === msg ? null : cur)), 3400);
  }, []);

  useEffect(() => { document.documentElement.setAttribute("data-theme", theme); }, [theme]);

  // BUG-04 fix: functional updater avoids stale snapshot closures across async tool responses
  const patchActiveProject = useCallback((nextProject: VideoProject) => {
    setSnapshot((prev) => (prev ? { ...prev, active_project: nextProject } : prev));
  }, []);

  const applySnapshot = useCallback((next: StudioSnapshot) => {
    setSnapshot(next);
    setStationChoice(next.auth.station);
    const isUsd = next.auth.currency === "USD";
    setFloorInput(String(isUsd ? next.guardrails.min_balance_floor_usd ?? 0 : next.guardrails.min_balance_floor_cny ?? 0));
    setBudgetInput(String(isUsd ? next.guardrails.default_project_budget_usd : next.guardrails.default_project_budget_cny));
    setPilotGateInput(Boolean(next.guardrails.require_pilot_for_long_projects));
    const firstShot = next.active_project?.chapters?.[0]?.shots?.[0]?.shot_id || null;
    setSelectedShotId((prev) => (prev && next.active_project?.chapters?.some((c) => c.shots.some((s) => s.shot_id === prev)) ? prev : firstShot));
  }, []);

  const callTool = useCallback(async (name: string, args: Record<string, unknown> = {}) => {
    const app = appRef.current;
    if (!app) throw new Error("MCP App 服务未连接");
    const data = parseToolPayload(await app.callServerTool({ name, arguments: args }));
    if (data && data.ok === false) {
      throw new Error(`${String(data.message || data.error || "操作失败")}${data.fix_hint ? `（${String(data.fix_hint)}）` : ""}`);
    }
    return data;
  }, []);

  const refreshStudio = useCallback(async (fetchRemote = true, projectId?: string) => {
    if (isDemoMode && !connected) return applySnapshot(buildDemoSnapshot({ unauth: urlParams.get("view") === "unauth" }));
    try {
      const data = await callTool("app_refresh_studio", { fetch_remote: fetchRemote, ...(projectId ? { project_id: projectId } : {}) });
      if (data?.snapshot) applySnapshot(data.snapshot as StudioSnapshot);
    } catch (err) {
      notify(`刷新失败：${errMsg(err)}`, "error");
    }
  }, [callTool, applySnapshot, notify, isDemoMode, connected, urlParams]);

  const runToolAction = useCallback(
    async (busyKey: string | null, toolName: string, args: Record<string, unknown>, okMsg: string, errPrefix: string, onData?: (res: Record<string, unknown> | null) => void) => {
      if (busyKey) setBusyAction(busyKey);
      try {
        const res = await callTool(toolName, args);
        if (res?.snapshot) applySnapshot(res.snapshot as StudioSnapshot);
        else if (res?.project) patchActiveProject(res.project as VideoProject);
        onData?.(res);
        if (okMsg) notify(okMsg, "ok");
        return res;
      } catch (err) {
        notify(`${errPrefix}：${errMsg(err)}`, "error");
        return null;
      } finally {
        if (busyKey) setBusyAction(null);
      }
    },
    [callTool, applySnapshot, patchActiveProject, notify]
  );

  useEffect(() => {
    if (isDemoMode) return applySnapshot(buildDemoSnapshot({ unauth: urlParams.get("view") === "unauth" }));
    const app = new App({ name: "Antigravity Video Studio", version: "0.4.0" });
    appRef.current = app;
    app.ontoolresult = (params) => {
      const payload = parseToolPayload(params);
      if (!payload) return;
      if (payload.snapshot) applySnapshot(payload.snapshot as StudioSnapshot);
      else if (payload.project) patchActiveProject(payload.project as VideoProject);
      if (payload.view === "login") {
        setActiveModal("auth");
        if (payload.browser_session) setAuthSession(payload.browser_session as BrowserAuthSession);
      }
    };
    app.onhostcontextchanged = (ctx) => { if (ctx?.theme === "light" || ctx?.theme === "dark") setTheme(ctx.theme); };
    app.connect()
      .then(() => { setConnected(true); refreshStudio(true); })
      .catch(() => { setConnected(false); applySnapshot(buildDemoSnapshot({ unauth: urlParams.get("view") === "unauth" })); });
  }, [applySnapshot, patchActiveProject, refreshStudio, isDemoMode, urlParams]);

  useEffect(() => {
    if (!connected || !snapshot?.active_project) return;
    if (!snapshot.active_project.chapters.some((ch) => ch.shots.some((s) => s.status === "submitting" || s.status === "running"))) return;
    const id = window.setInterval(() => refreshStudio(false, snapshot.active_project?.project_id), 3000);
    return () => window.clearInterval(id);
  }, [connected, snapshot?.active_project, refreshStudio]);

  useEffect(() => {
    if (!authSession || authSession.status !== "pending") return;
    const id = window.setInterval(async () => {
      try {
        const res = await callTool("app_poll_browser_auth", { session_id: authSession.session_id });
        const nextSess = res?.session as BrowserAuthSession | undefined;
        if (!nextSess) return;
        setAuthSession(nextSess);
        if (nextSess.status === "completed") {
          if (res?.snapshot) applySnapshot(res.snapshot as StudioSnapshot);
          setActiveModal(null);
          notify("网页授权已完成，密钥已本地加密落盘", "ok");
        } else if (nextSess.status === "expired" || nextSess.status === "error") {
          notify(`授权会话已结束：${nextSess.error || nextSess.status}`, "error");
        }
      } catch { /* ignore transient poll errors */ }
    }, 1500);
    return () => window.clearInterval(id);
  }, [authSession, callTool, applySnapshot, notify]);

  const project = snapshot?.active_project || null;
  const currency = snapshot?.auth?.currency || "CNY";
  const currencySymbol = snapshot?.auth?.currency_symbol || "¥";

  const selectedShot: Shot | null = useMemo(() => {
    if (!project || !selectedShotId) return null;
    for (const ch of project.chapters) {
      const hit = ch.shots.find((s) => s.shot_id === selectedShotId);
      if (hit) return hit;
    }
    return project.chapters[0]?.shots[0] || null;
  }, [project, selectedShotId]);

  const budgetLimit = project?.budget_limit || snapshot?.cost_estimate?.project_budget_limit
    || (currency === "USD" ? snapshot?.guardrails?.default_project_budget_usd : snapshot?.guardrails?.default_project_budget_cny) || 20;
  const balanceFloor = currency === "USD" ? snapshot?.guardrails?.min_balance_floor_usd ?? null : snapshot?.guardrails?.min_balance_floor_cny ?? null;
  const spentAmount = project?.charged_amount || 0;
  const budgetPct = Math.min(100, Math.round((spentAmount / Math.max(0.01, budgetLimit)) * 100));
  const isNearFloor = snapshot?.quota != null && balanceFloor !== null && snapshot.quota.available_balance <= balanceFloor * 1.15;
  const typedKeyStation = useMemo<StationId | null>(() => {
    const t = apiKeyInput.trim();
    return t.length < 4 ? null : t.startsWith("sk-cn-") ? "cn" : "global";
  }, [apiKeyInput]);

  const handleSaveShot = async (shotId: string, updates: Record<string, unknown>) => {
    if (!connected) {
      mutateDemoShot(shotId, (s) => ({ ...s, ...(updates as Partial<Shot>) }));
      return notify("演示模式：镜头参数已本地更新", "ok");
    }
    await runToolAction(`save:${shotId}`, "app_update_shot", { project_id: project?.project_id, shot_id: shotId, updates }, "镜头参数已保存", "保存失败");
  };

  const handleMoveShot = async (shotId: string, dir: "up" | "down") => {
    if (!connected && project) {
      const nextChs = project.chapters.map((c) => {
        const idx = c.shots.findIndex((s) => s.shot_id === shotId);
        const swap = dir === "up" ? idx - 1 : idx + 1;
        if (idx < 0 || swap < 0 || swap >= c.shots.length) return c;
        const arr = [...c.shots];
        [arr[idx], arr[swap]] = [arr[swap], arr[idx]];
        return { ...c, shots: arr };
      });
      patchActiveProject({ ...project, chapters: nextChs });
      return notify("演示模式：镜头顺序已更新", "ok");
    }
    await runToolAction(`move:${shotId}`, "app_reorder_shots", { project_id: project?.project_id, move_shot_id: shotId, direction: dir }, "镜头顺序已更新", "重排失败");
  };

  const handleReorderChapterShots = async (chId: string, ids: string[]) => {
    if (!connected && project) {
      const nextChs = project.chapters.map((c) => {
        if (c.chapter_id !== chId) return c;
        const byId = new Map(c.shots.map((s) => [s.shot_id, s]));
        return { ...c, shots: ids.map((i) => byId.get(i)).filter((s): s is Shot => Boolean(s)) };
      });
      patchActiveProject({ ...project, chapters: nextChs });
      return notify("演示模式：时间线顺序已更新", "ok");
    }
    await runToolAction("reorder", "app_reorder_shots", { project_id: project?.project_id, chapter_id: chId, ordered_shot_ids: ids }, "时间线顺序已更新", "重排失败");
  };

  const handleSelectProject = async (opts: { project_id?: string; template_id?: string }, okMsg: string) => {
    if (!connected && opts.template_id && snapshot) {
      const tpl = snapshot.starter_templates.find((t) => t.id === opts.template_id);
      if (tpl) {
        patchActiveProject({
          project_id: tpl.id, slug: tpl.id, title: tpl.title, track: tpl.track,
          aspect_ratio: tpl.aspect_ratio, resolution: tpl.resolution, budget_limit: tpl.budget_limit,
          anchors: [], chapters: tpl.chapters, charged_amount: 0, reserved_amount: 0,
        });
        setSelectedShotId(tpl.chapters[0]?.shots[0]?.shot_id || null);
        return notify(`演示模式：已切换至模板「${tpl.title}」`, "ok");
      }
    }
    await runToolAction(`proj:${opts.template_id || opts.project_id || ""}`, "app_select_project", opts, okMsg, "切换失败");
  };

  const handleCompose = async () => {
    if (!project) return;
    if (!connected) return notify("当前为离线演示模式，请在 Antigravity 中打开工作台以调用本地 FFmpeg 合成", "info");
    await runToolAction("compose", "app_compose_project", {
      project_id: project.project_id, ...(selectedPreset ? { platform_preset: selectedPreset } : {}),
      burn_subtitles: true, export_chapter_packs: true,
    }, "母带合成完成，成片与字幕已就绪", "合成失败");
  };

  const handlePreviewAnimatic = async () => {
    if (!project) return;
    if (!connected) return notify("当前为离线演示模式，请在 Antigravity 中打开工作台生成 $0 预演片", "info");
    await runToolAction("animatic", "app_preview_animatic", { project_id: project.project_id, resolution: "720p" }, "$0 预演片已合成，可在左栏交付区查看", "预演失败");
  };

  const handleTestConnectivity = async () => {
    setBusyAction("test_conn");
    setConnResult(null);
    setConnError(null);
    if (!connected) {
      setTimeout(() => {
        setConnResult({
          ok: true, station: stationChoice, latency_ms: 38.4, available_balance: 186.4, frozen_amount: 0, models_count: 12,
          station_label: stationChoice === "cn" ? "国内站 cn.aitoken.tools" : "国际站 aitoken.tools",
          api_base: stationChoice === "cn" ? "https://cn-api.aitoken.tools/v1" : "https://api.aitoken.tools/v1",
          currency: stationChoice === "cn" ? "CNY" : "USD",
        });
        setBusyAction(null);
      }, 160);
      return;
    }
    try {
      setConnResult((await callTool("app_test_connectivity", { station: stationChoice })) as unknown as ConnectivityResult);
      notify("连通性测试通过", "ok");
    } catch (err) {
      setConnError(errMsg(err));
      notify(`连通性异常：${errMsg(err)}`, "error");
    } finally {
      setBusyAction(null);
    }
  };

  const handleRunDoctor = async (autoCleanupTmp = false) => {
    setActiveModal("doctor");
    if (!connected) return setDoctorReport(buildDemoDoctorReport());
    await runToolAction(
      "doctor", "app_run_doctor",
      { test_connectivity: true, auto_cleanup_tmp: autoCleanupTmp, project_id: project?.project_id },
      autoCleanupTmp ? "临时文件已清理" : "", "体检失败",
      (res) => setDoctorReport(res as unknown as DoctorReport)
    );
  };

  const mutateDemoShot = (shotId: string, fn: (s: Shot) => Shot) =>
    setSnapshot((prev) => prev?.active_project ? {
      ...prev,
      active_project: {
        ...prev.active_project,
        chapters: prev.active_project.chapters.map((c) => ({ ...c, shots: c.shots.map((s) => (s.shot_id === shotId ? fn(s) : s)) })),
      },
    } : prev);

  const handleSelectTake = async (shotId: string, takeNumber: number) => {
    if (!connected) {
      mutateDemoShot(shotId, (s) => ({ ...s, active_take_index: s.takes.findIndex((t) => t.take_number === takeNumber) }));
      return notify(`已切换至 Take ${takeNumber}`);
    }
    await runToolAction(null, "app_select_take", { project_id: project?.project_id, shot_id: shotId, take_number: takeNumber }, `已切换至 Take ${takeNumber}`, "切换失败");
  };

  const handleToggleTakeStar = async (shotId: string, takeNumber: number) => {
    if (!connected) {
      return mutateDemoShot(shotId, (s) => ({
        ...s, takes: s.takes.map((t) => (t.take_number === takeNumber ? { ...t, starred: !t.starred } : t)),
      }));
    }
    await runToolAction(null, "app_toggle_take_star", { project_id: project?.project_id, shot_id: shotId, take_number: takeNumber }, `已更新 Take ${takeNumber} 星标`, "星标更新失败");
  };

  const handleRerollShot = async (shotId: string, updates: Record<string, unknown>, draft?: boolean) => {
    await runToolAction(`reroll:${shotId}`, "app_reroll_shot", { project_id: project?.project_id, shot_id: shotId, updates, draft }, "新 Take 已生成并保留历史版本", "重拍失败");
  };

  const handleQuickReroll = async (shotId: string) => {
    const target = project?.chapters.flatMap((c) => c.shots).find((s) => s.shot_id === shotId);
    await handleRerollShot(shotId, {}, target?.draft);
  };

  const handleAttachToChat = async (shot: Shot, draftState: Record<string, unknown>) => {
    const contextText = formatDirectorChangeOrder(project, shot, draftState);
    try {
      await appRef.current?.updateModelContext({ content: [{ type: "text", text: contextText }] });
      notify(`已发送 ${shotCode(shot)} 导演修改单给 AI`, "ok");
    } catch {
      await navigator.clipboard?.writeText(contextText).catch(() => {});
      notify("已复制导演修改单到剪贴板，可粘贴发送给 AI");
    }
  };

  const handleUploadedAnchor = async (localPath: string, name: string, assetType: string, cropMode: string) => {
    if (!project) return;
    const res = await callTool("app_bind_uploaded_anchor", {
      project_id: project.project_id, local_path: localPath, name, asset_type: assetType, crop_mode: cropMode,
      sync_cloud: Boolean(snapshot?.auth?.authenticated),
    });
    if (res?.project) patchActiveProject(res.project as VideoProject);
  };

  const mediaBaseUrl = snapshot?.media_daemon?.base_url || "";
  const postMediaLocal = (path: string, body: Record<string, unknown>) =>
    fetch(`${mediaBaseUrl}${path}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

  const handleRevealPath = async (p: string) => {
    if (!mediaBaseUrl) return notify("当前为离线演示模式，本地文件定位需连接工作台服务", "info");
    await postMediaLocal("/reveal", { path: p });
    notify("已在文件管理器中定位", "ok");
  };

  const handleSaveCopy = async (p: string, filename: string) => {
    if (!mediaBaseUrl) return notify("当前为离线演示模式，保存副本需连接工作台服务", "info");
    const data = await (await postMediaLocal("/save-copy", { path: p, destination: "desktop", filename })).json();
    if (data.ok) notify(`已保存至桌面：${filename}`, "ok");
  };

  const ledger = snapshot?.cost_ledger || null;
  const stationLabel = snapshot?.auth?.station === "global" ? "国际站" : "国内站";

  return (
    <div class="app-shell">
      <header class="topbar">
        <div class="brand-group">
          <div class="brand-wordmark"><AvtMark size={20} /><span class="brand-code">AVT</span></div>
          {project && (
            <>
              <span class="crumb-sep">/</span>
              {(snapshot?.recent_projects?.length || 0) > 1 ? (
                <select
                  class="project-switcher" value={project.project_id} title="切换最近工程" aria-label="切换工程"
                  onChange={(e) => handleSelectProject({ project_id: (e.currentTarget as HTMLSelectElement).value }, "已切换工程")}
                >
                  {snapshot!.recent_projects.map((rp) => <option key={rp.project_id} value={rp.project_id}>{rp.title}</option>)}
                </select>
              ) : <span class="project-title-text" title={project.title}>{project.title}</span>}
              <span class="track-label">{TRACK_LABELS[project.track] || "视频工程"}</span>
            </>
          )}
        </div>

        <div class="top-right">
          <button class="station-btn" onClick={() => setActiveModal("auth")} title="连接站点与密钥配置">
            <span class={`dot ${snapshot?.auth?.authenticated ? "ok" : "warn"}`} />
            {snapshot?.auth?.authenticated ? (
              <>
                <span>{stationLabel}</span><span style={{ color: "var(--text-tertiary)" }}>·</span>
                <span class="station-val mono">{snapshot.quota ? `${currencySymbol}${snapshot.quota.available_balance.toFixed(2)}` : "--"}</span>
              </>
            ) : <span>未连接</span>}
          </button>

          <button class={`budget-btn mono ${isNearFloor || budgetPct >= 85 ? "warn" : ""}`} onClick={() => setActiveModal("guardrails")} title="预算上限与保底水位设置">
            <span>{currencySymbol}{spentAmount.toFixed(2)} / {currencySymbol}{budgetLimit}</span>
            <div class="budget-track">
              <div class={`budget-fill ${budgetPct >= 90 ? "danger" : budgetPct >= 70 ? "warn" : ""}`} style={{ width: `${budgetPct}%` }} />
            </div>
          </button>

          <span class="topbar-divider" />
          <button class="btn-ghost" onClick={() => handleRunDoctor(false)} title="环境与连通性体检"><IconActivity size={13} /><span>体检</span></button>
          <button class="btn-ghost" onClick={() => setActiveModal("ledger")} title="工程成本账本"><IconLedger size={13} /><span>账本</span></button>
          {project && (
            <button class="btn-ghost" disabled={busyAction !== null} onClick={handlePreviewAnimatic} title="生成 $0 预演片">
              <IconFilm size={13} /><span>{busyAction === "animatic" ? "预演中" : "预演"}</span>
            </button>
          )}
          <button class="btn-icon-only" onClick={() => setTheme((t) => (t === "dark" ? "light" : "dark"))} title={theme === "dark" ? "切换至亮色模式" : "切换至暗色模式"} aria-label="切换主题">
            {theme === "dark" ? <IconSun size={14} /> : <IconMoon size={14} />}
          </button>
          <button class="btn-primary" disabled={!project || busyAction !== null} onClick={handleCompose}>
            <IconExport size={13} /><span>{busyAction === "compose" ? "合成中..." : "导出成片"}</span>
          </button>
        </div>
      </header>

      {snapshot && !snapshot.auth.authenticated && (
        <div class="unauth-strip">
          <div class="unauth-strip-left"><span class="dot warn" /><span>未连接密钥 · 免费动效与 $0 预演已就绪</span></div>
          <button class="btn-link accent" onClick={() => setActiveModal("auth")}>配置密钥</button>
        </div>
      )}

      <nav class="compact-nav">
        {COMPACT_TABS.map(([id, label]) => (
          <button key={id} class={`compact-tab ${compactTab === id ? "active" : ""}`} onClick={() => setCompactTab(id)}>
            <span>
              {id === "inspector" && selectedShot ? `${label} ${shotCode(selectedShot)}`
                : id === "vault" && project ? `素材 (${project.anchors.length})`
                : label}
            </span>
            {id === "inspector" && inspectorDirty && <span class="dot accent" style={{ marginLeft: "5px" }} />}
          </button>
        ))}
      </nav>

      <div class="workspace" data-compact-tab={compactTab}>
        <AssetVault
          project={project} ipLibrary={snapshot?.ip_library || []} starterTemplates={snapshot?.starter_templates || []}
          platformPresets={snapshot?.platform_presets || []} selectedPreset={selectedPreset} mediaBaseUrl={mediaBaseUrl}
          busyAction={busyAction} onChangePreset={setSelectedPreset} onUploadedAnchor={handleUploadedAnchor}
          onSelectTemplate={async (id) => { await handleSelectProject({ template_id: id }, "已载入模板分镜"); }}
          onRefresh={() => refreshStudio(false, project?.project_id)} onRevealPath={handleRevealPath}
          onSaveCopy={handleSaveCopy} onCompose={handleCompose} onNotify={(m) => notify(m, "info")}
        />

        <main class="col-center">
          {project ? (
            <>
              <StageMonitor
                project={project} selectedShot={selectedShot} currencySymbol={currencySymbol} mediaBaseUrl={mediaBaseUrl}
                busyAction={busyAction} onSelectShot={setSelectedShotId} onSelectTake={handleSelectTake}
                onToggleTakeStar={handleToggleTakeStar} onSaveCopy={handleSaveCopy} onRetryShot={handleQuickReroll}
                onUpgradeDraft={(id) => runToolAction(`upgrade:${id}`, "app_upgrade_draft_shot", { project_id: project.project_id, shot_id: id, target_resolution: "1080p" }, "已无损升级至 1080p", "升级失败")}
                onExtractCover={async (id, ts) => { await runToolAction(`cover:${id}`, "app_extract_cover", { project_id: project.project_id, shot_id: id, timestamp: ts }, "已抽取封面 cover.jpg", "抽帧失败"); }}
                onCancelRun={async () => { await runToolAction("cancel", "app_cancel_run", { project_id: project.project_id }, "已取消在途任务", "取消失败"); }}
                onPreviewAnimatic={handlePreviewAnimatic}
              />
              <StoryboardDeck
                project={project} selectedShotId={selectedShot?.shot_id || null} currencySymbol={currencySymbol}
                validation={snapshot?.validation} busyAction={busyAction} onSelectShot={setSelectedShotId}
                onSelectTake={handleSelectTake} onToggleTakeStar={handleToggleTakeStar} onQuickReroll={handleQuickReroll}
                onMoveShot={handleMoveShot}
                onReorderChapterShots={handleReorderChapterShots}
                onChainLastFrame={async (id) => { await runToolAction(`chain:${id}`, "app_chain_last_frame", { project_id: project.project_id, shot_id: id }, "已提取尾帧并绑定至下一镜", "尾帧续接失败"); }}
                onInspectShot={() => setCompactTab("inspector")}
              />
            </>
          ) : (
            <div class="empty-gallery">
              <AvtMark size={32} />
              <div class="empty-gallery-title">Antigravity Video Studio</div>
              <div class="empty-gallery-sub">选择一个赛道模板开始，或直接在对话中描述你的视频想法。</div>
              <div class="empty-tpl-grid">
                {(snapshot?.starter_templates || []).map((tpl) => (
                  <button key={tpl.id} class="empty-tpl-card" onClick={() => runToolAction(`tpl:${tpl.id}`, "app_select_project", { template_id: tpl.id }, "已载入模板分镜", "载入失败")}>
                    <div class="tpl-row-top"><span>{tpl.badge}</span><span class="mono">{tpl.aspect_ratio}</span></div>
                    <div class="tpl-row-title">{tpl.title}</div>
                    <div class="tpl-row-sub">{tpl.subtitle}</div>
                  </button>
                ))}
              </div>
            </div>
          )}
        </main>

        {project ? (
          <PromptInspector
            project={project} shot={selectedShot} currencySymbol={currencySymbol} currency={currency}
            quota={snapshot?.quota || null} guardrails={snapshot?.guardrails || null} busyAction={busyAction}
            onSaveShot={handleSaveShot}
            onRerollShot={handleRerollShot} onAttachToChat={handleAttachToChat}
            onDirtyChange={setInspectorDirty}
          />
        ) : (
          <aside class="col-right">
            <div class="insp-header"><div class="insp-heading">镜头精修</div></div>
            <div class="empty-note">打开工程后，可在此精确调整参考锚点、画面动作、配音字幕与模型档位。</div>
          </aside>
        )}
      </div>

      {activeModal === "auth" && (
        <Modal title="站点连接与密钥" icon={<IconLock size={14} />} onClose={() => setActiveModal(null)}>
          <div class="seg-pair">
            {([["cn", "国内站 cn-api (CNY)"], ["global", "国际站 api (USD)"]] as const).map(([sid, lbl]) => (
              <button
                key={sid}
                class={`seg-pair-btn ${stationChoice === sid ? "active" : ""}`}
                onClick={async () => {
                  setStationChoice(sid); setConnResult(null); setConnError(null);
                  if (connected) await runToolAction("station", "app_switch_station", { station: sid }, `已切换至${sid === "cn" ? "国内站 (CNY)" : "国际站 (USD)"}`, "切换失败");
                }}
              >
                {lbl}
              </button>
            ))}
          </div>

          <div class="modal-section">
            <FieldHead label="私密配置 API Key" meta={typedKeyStation && <span class="field-meta mono">自动路由：{typedKeyStation === "cn" ? "国内站" : "国际站"}</span>} />
            <input type="password" class="studio-input mono" placeholder="输入 sk-cn-... 或 sk-..." value={apiKeyInput} onInput={(e) => setApiKeyInput((e.currentTarget as HTMLInputElement).value)} />
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "8px" }}>
              <span class="field-meta">本地 0600 权限存储，不会暴露给对话模型</span>
              <button
                class="btn-primary" disabled={!apiKeyInput.trim() || busyAction !== null}
                onClick={async () => {
                  if (!apiKeyInput.trim()) return;
                  setConnError(null);
                  await runToolAction("auth", "app_save_api_key", { api_key: apiKeyInput.trim() }, "密钥已安全保存并自动路由", "保存失败", () => { setApiKeyInput(""); setActiveModal(null); });
                }}
              >
                保存密钥
              </button>
            </div>
          </div>

          <div class="modal-section">
            <FieldHead label="浏览器一键授权" meta={<span class="field-meta">127.0.0.1 临时回调</span>} />
            <button
              class="btn-subtle" disabled={busyAction !== null}
              onClick={() => runToolAction("browser_auth", "app_start_browser_auth", { station: stationChoice }, "", "启动授权失败", async (res) => {
                const sess = res?.session as BrowserAuthSession | undefined;
                if (!sess) return;
                setAuthSession(sess);
                try { await appRef.current?.openLink({ url: sess.auth_url }); } catch { window.open(sess.auth_url, "_blank", "noopener"); }
                notify("已在浏览器打开授权页");
              })}
            >
              <IconExternalLink size={13} />
              <span>{authSession?.status === "pending" ? "等待浏览器回调..." : "打开浏览器授权"}</span>
            </button>
          </div>

          {snapshot?.auth?.authenticated && (
            <div class="modal-section">
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "8px" }}>
                <div style={{ display: "flex", alignItems: "center", gap: "7px", fontSize: "11.5px" }}>
                  <span class="dot ok" /><span>{stationLabel}</span>
                  <span class="mono" style={{ color: "var(--text-tertiary)" }}>{snapshot.auth.key_masked}</span>
                </div>
                <div style={{ display: "flex", gap: "8px", alignItems: "center" }}>
                  <button class="btn-subtle" disabled={busyAction !== null} onClick={handleTestConnectivity}>
                    <IconRefresh size={12} /><span>{busyAction === "test_conn" ? "测试中" : "测速"}</span>
                  </button>
                  <button class="btn-link danger" onClick={() => runToolAction(null, "app_logout", { station: stationChoice }, "已断开当前站点连接", "断开失败", () => setConnResult(null))}>
                    断开
                  </button>
                </div>
              </div>
              {connResult && (
                <div class="conn-status mono">
                  <span class="dot ok" />
                  <span>延迟 {connResult.latency_ms}ms · 余额 {connResult.currency === "USD" ? "$" : "¥"}{connResult.available_balance.toFixed(2)} · {connResult.models_count} 个模型</span>
                </div>
              )}
              {connError && <div class="conn-status"><span class="dot err" /><span>{connError}</span></div>}
            </div>
          )}
        </Modal>
      )}

      {activeModal === "doctor" && (
        <Modal
          title="环境与连通性体检" icon={<IconActivity size={14} />} wide onClose={() => setActiveModal(null)}
          footer={
            <>
              <button class="btn-ghost" disabled={busyAction !== null} onClick={() => handleRunDoctor(true)}><IconTrash size={13} /><span>清理临时文件</span></button>
              <div style={{ display: "flex", gap: "6px" }}>
                <button class="btn-subtle" disabled={busyAction !== null} onClick={() => handleRunDoctor(false)}><IconRefresh size={12} /><span>重新检查</span></button>
                <button class="btn-primary" onClick={() => setActiveModal(null)}>完成</button>
              </div>
            </>
          }
        >
          {doctorReport ? (
            <>
              <div class="doctor-summary">
                <div class="doctor-summary-left">
                  <span class={`dot ${doctorReport.overall_status === "healthy" ? "ok" : doctorReport.overall_status === "degraded" ? "warn" : "err"}`} />
                  <span>{doctorReport.overall_status === "healthy" ? "全部核心引擎就绪" : doctorReport.overall_status === "degraded" ? "可运行，含优化提醒" : "存在阻塞项，请按提示处理"}</span>
                </div>
                <span class="mono" style={{ fontSize: "11px", color: "var(--text-secondary)" }}>
                  通过 {doctorReport.passed} · 提醒 {doctorReport.warnings} · 失败 {doctorReport.failed}
                </span>
              </div>
              <div class="doctor-list">
                {doctorReport.checks.map((chk) => (
                  <div key={chk.id} class="doctor-row">
                    <span class={`dot doctor-row-dot ${chk.status === "pass" ? "ok" : chk.status === "warn" ? "warn" : "err"}`} />
                    <div style={{ flex: 1, minWidth: 0 }}>
                      <div class="doc-name">{chk.name}</div>
                      <div class="doc-detail">{chk.detail}</div>
                      {chk.fix_hint && <div class="doc-hint">建议：{chk.fix_hint}</div>}
                    </div>
                  </div>
                ))}
              </div>
            </>
          ) : <div style={{ padding: "28px", textAlign: "center", color: "var(--text-tertiary)" }}>正在检查 FFmpeg、字体、磁盘与网关连通性...</div>}
        </Modal>
      )}

      {activeModal === "ledger" && (
        <Modal title="工程成本账本" icon={<IconLedger size={14} />} wide onClose={() => setActiveModal(null)}>
          {ledger ? (
            <>
              <div class="ledger-kpis">
                {[
                  ["累计真实扣费", `${ledger.currency_symbol}${ledger.total_charged.toFixed(2)}`],
                  ["480p 样片试拍", `${ledger.currency_symbol}${ledger.draft_charged.toFixed(2)}`],
                  ["1080p 成片直升", `${ledger.currency_symbol}${ledger.final_hd_charged.toFixed(2)}`],
                  ["$0 动效与预演", `${ledger.free_motion_renders + ledger.simulated_dry_runs} 次`],
                ].map(([label, val]) => (
                  <div key={label} class="kpi-cell"><span class="kpi-label">{label}</span><span class="kpi-val mono">{val}</span></div>
                ))}
              </div>
              <div class="ledger-table-wrap">
                <table class="ledger-table">
                  <thead>
                    <tr><th>时间</th><th>镜头</th><th>模型与类型</th><th>规格</th><th style={{ textAlign: "right" }}>费用</th></tr>
                  </thead>
                  <tbody>
                    {ledger.entries.length === 0 ? (
                      <tr><td colSpan={5} style={{ textAlign: "center", color: "var(--text-tertiary)", padding: "20px" }}>暂无调用记录</td></tr>
                    ) : [...ledger.entries].reverse().map((row) => (
                      <tr key={row.entry_id}>
                        <td class="mono">{row.timestamp.slice(11, 19)}</td>
                        <td class="mono">{row.shot_id ? `${row.shot_id.toUpperCase()}${row.take_number ? ` · T${row.take_number}` : ""}` : "工程"}</td>
                        <td>
                          <span class="mono">{row.model}</span>
                          {row.simulated && <span class="table-tag">预演</span>}
                          {row.is_draft && <span class="table-tag">样片</span>}
                        </td>
                        <td class="mono">{row.resolution || "-"}</td>
                        <td class="mono" style={{ textAlign: "right", color: "var(--text-primary)", fontWeight: 600 }}>{ledger.currency_symbol}{row.amount.toFixed(2)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          ) : <div style={{ padding: "24px", textAlign: "center", color: "var(--text-tertiary)" }}>打开工程后即可查看逐笔成本明细。</div>}
        </Modal>
      )}

      {activeModal === "guardrails" && (
        <Modal
          title="预算与安全护栏" icon={<IconShield size={14} />} onClose={() => setActiveModal(null)} footerEnd
          footer={
            <>
              <button class="btn-subtle" onClick={() => setActiveModal(null)}>取消</button>
              <button
                class="btn-primary"
                onClick={async () => {
                  const floorVal = parseFloat(floorInput) || 0;
                  const budgetVal = parseFloat(budgetInput) || 20;
                  if (!connected && snapshot) {
                    const isUsd = currency === "USD";
                    setSnapshot((prev) => prev ? {
                      ...prev,
                      guardrails: {
                        ...prev.guardrails,
                        ...(isUsd ? { min_balance_floor_usd: floorVal, default_project_budget_usd: budgetVal } : { min_balance_floor_cny: floorVal, default_project_budget_cny: budgetVal }),
                        require_pilot_for_long_projects: pilotGateInput,
                      },
                    } : prev);
                    setActiveModal(null);
                    return notify("演示模式：预算护栏已本地更新", "ok");
                  }
                  const res = await runToolAction("guardrails", "app_update_guardrails", {
                    min_balance_floor: floorVal, default_project_budget: budgetVal,
                    require_pilot_for_long_projects: pilotGateInput,
                  }, "预算护栏已保存", "更新失败");
                  if (res) { await refreshStudio(false, project?.project_id); setActiveModal(null); }
                }}
              >
                <IconCheck size={13} /><span>保存设置</span>
              </button>
            </>
          }
        >
          <div class="modal-section">
            <FieldHead label={`账户保底余额水位 (${currencySymbol})`} meta={<span class="field-meta">低于此水位自动暂停批量任务</span>} />
            <input type="number" class="studio-input mono" value={floorInput} onInput={(e) => setFloorInput((e.currentTarget as HTMLInputElement).value)} />
          </div>
          <div class="modal-section">
            <FieldHead label={`单工程预算上限 (${currencySymbol})`} meta={<span class="field-meta">含已扣费与在途冻结</span>} />
            <input type="number" class="studio-input mono" value={budgetInput} onInput={(e) => setBudgetInput((e.currentTarget as HTMLInputElement).value)} />
          </div>
          <div class="modal-section">
            <ToggleSwitch checked={pilotGateInput} onToggle={() => setPilotGateInput((v) => !v)} label="多章节工程强制先试拍第 1 章确认" />
          </div>
        </Modal>
      )}

      {toast && (
        <div class="toast-banner">
          <span class={`dot ${toast.tone === "ok" ? "ok" : toast.tone === "error" ? "err" : "accent"}`} />
          <span>{toast.msg}</span>
        </div>
      )}
    </div>
  );
}

const mount = document.getElementById("root");
if (mount) render(<StudioApp />, mount);
