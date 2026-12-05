import { render } from "preact";
import { useCallback, useEffect, useMemo, useRef, useState } from "preact/hooks";
import { App } from "@modelcontextprotocol/ext-apps";
import { AssetVault } from "./components/AssetVault";
import {
  AvtMark,
  IconActivity,
  IconCheck,
  IconClose,
  IconExport,
  IconExternalLink,
  IconFilm,
  IconLedger,
  IconLock,
  IconMoon,
  IconRefresh,
  IconShield,
  IconSun,
  IconTrash,
} from "./components/Icons";
import { PromptInspector } from "./components/PromptInspector";
import { StageMonitor } from "./components/StageMonitor";
import { StoryboardDeck } from "./components/StoryboardDeck";
import { buildDemoDoctorReport, buildDemoSnapshot } from "./demoSnapshot";
import type {
  BrowserAuthSession,
  ConnectivityResult,
  DoctorReport,
  Shot,
  StationId,
  StudioSnapshot,
  ThemeMode,
} from "./types";

const TRACK_LABELS: Record<string, string> = {
  education: "教育课",
  ecommerce: "商品广告",
  game_cg: "游戏 CG",
};

function parseToolPayload(result: unknown): Record<string, unknown> | null {
  if (!result || typeof result !== "object") return null;
  const r = result as { content?: Array<{ type?: string; text?: string }> };
  const txt = r.content?.find((c) => c.type === "text" && c.text)?.text;
  if (!txt) return null;
  try {
    return JSON.parse(txt) as Record<string, unknown>;
  } catch {
    return null;
  }
}

function getUrlParams(): URLSearchParams {
  try {
    return new URLSearchParams(window.location.search);
  } catch {
    return new URLSearchParams();
  }
}

function formatDirectorChangeOrder(
  project: StudioSnapshot["active_project"],
  shot: Shot,
  draft: Record<string, unknown>
): string {
  const diffs: string[] = [];
  const checkField = (key: keyof Shot, label: string) => {
    if (!(key in draft)) return;
    const prev = JSON.stringify(shot[key] ?? "");
    const next = JSON.stringify(draft[key] ?? "");
    if (prev !== next) {
      const valStr = Array.isArray(draft[key]) ? (draft[key] as string[]).join(" / ") : String(draft[key] ?? "");
      diffs.push(`- ${label} (${String(key)}): ${valStr}`);
    }
  };

  checkField("action_prompt", "画面动作");
  checkField("dialogue", "配音与字幕");
  checkField("style_tags", "视觉风格");
  checkField("camera", "景别运镜");
  checkField("lighting", "光影氛围");
  checkField("model", "生成模型");
  checkField("draft", "480p样片");
  checkField("anchor_ids", "参考锚点");
  checkField("sfx_prompt", "音效配乐");

  const shotCode = `S${String(shot.index).padStart(2, "0")}`;
  const boundAnchors = ((draft.anchor_ids as string[]) || shot.anchor_ids || []).join(", ") || "无";
  const lines = [
    `[AVT 导演修改单]`,
    `project_dir: ${project?.project_dir || ""}`,
    `project_id: ${project?.project_id || ""}`,
    `shot_id: ${shot.shot_id} (${shotCode} · ${shot.title} · ${shot.kind} · ${Math.round(shot.duration)}s)`,
  ];

  if (diffs.length > 0) {
    lines.push("改动字段:");
    lines.push(...diffs);
  } else {
    lines.push(`当前动作: ${String(draft.action_prompt || shot.action_prompt || "(空)")}`);
    lines.push(`当前台词: ${String(draft.dialogue || shot.dialogue || "(空)")}`);
  }

  lines.push(
    `预期效果: 保持绑定锚点 (${boundAnchors}) 与字幕同步一致，确认修改后请调用 avt_update_shot(project_id="${project?.project_id || ""}", shot_id="${shot.shot_id}", updates={...}) 并执行 avt_run_shots(shot_ids=["${shot.shot_id}"], force_reroll=True)。`
  );
  return lines.join("\n");
}

function StudioApp() {
  const appRef = useRef<App | null>(null);
  const urlParams = useMemo(() => getUrlParams(), []);
  const isDemoMode = urlParams.get("demo") === "1";

  const [connected, setConnected] = useState(false);
  const [snapshot, setSnapshot] = useState<StudioSnapshot | null>(null);
  const [selectedShotId, setSelectedShotId] = useState<string | null>(null);
  const [theme, setTheme] = useState<ThemeMode>(
    urlParams.get("theme") === "light" ? "light" : "dark"
  );
  const [compactTab, setCompactTab] = useState<"stage" | "inspector" | "vault">("stage");
  const [selectedPreset, setSelectedPreset] = useState<string>("");
  const [busyAction, setBusyAction] = useState<string | null>(null);
  const [toast, setToast] = useState<{ msg: string; tone: "info" | "ok" | "error" } | null>(null);

  // Modals
  const [showAuthModal, setShowAuthModal] = useState(urlParams.get("modal") === "auth");
  const [showGuardModal, setShowGuardModal] = useState(urlParams.get("modal") === "guardrails");
  const [showDoctorModal, setShowDoctorModal] = useState(urlParams.get("modal") === "doctor");
  const [showLedgerModal, setShowLedgerModal] = useState(urlParams.get("modal") === "ledger");

  const [doctorReport, setDoctorReport] = useState<DoctorReport | null>(
    isDemoMode ? buildDemoDoctorReport() : null
  );
  const [connResult, setConnResult] = useState<ConnectivityResult | null>(null);
  const [connError, setConnError] = useState<string | null>(null);

  const [apiKeyInput, setApiKeyInput] = useState("");
  const [stationChoice, setStationChoice] = useState<StationId>("cn");
  const [authSession, setAuthSession] = useState<BrowserAuthSession | null>(null);

  // Guardrail form fields
  const [floorInput, setFloorInput] = useState("20");
  const [budgetInput, setBudgetInput] = useState("50");
  const [pilotGateInput, setPilotGateInput] = useState(true);

  const notify = useCallback((msg: string, tone: "info" | "ok" | "error" = "info") => {
    setToast({ msg, tone });
    setTimeout(() => {
      setToast((cur) => (cur?.msg === msg ? null : cur));
    }, 3400);
  }, []);

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
  }, [theme]);

  const applySnapshot = useCallback((next: StudioSnapshot) => {
    setSnapshot(next);
    setStationChoice(next.auth.station);
    const isUsd = next.auth.currency === "USD";
    setFloorInput(
      String(
        isUsd
          ? next.guardrails.min_balance_floor_usd ?? 0
          : next.guardrails.min_balance_floor_cny ?? 0
      )
    );
    setBudgetInput(
      String(
        isUsd
          ? next.guardrails.default_project_budget_usd
          : next.guardrails.default_project_budget_cny
      )
    );
    setPilotGateInput(Boolean(next.guardrails.require_pilot_for_long_projects));

    const firstShot = next.active_project?.chapters?.[0]?.shots?.[0]?.shot_id || null;
    setSelectedShotId((prev) => {
      if (!prev) return firstShot;
      const stillExists = next.active_project?.chapters?.some((c) =>
        c.shots.some((s) => s.shot_id === prev)
      );
      return stillExists ? prev : firstShot;
    });
  }, []);

  const callTool = useCallback(async (name: string, args: Record<string, unknown> = {}) => {
    const app = appRef.current;
    if (!app) {
      throw new Error("MCP App 服务未连接");
    }
    const res = await app.callServerTool({ name, arguments: args });
    const data = parseToolPayload(res);
    if (data && data.ok === false) {
      const msg = String(data.message || data.error || "操作失败");
      const hint = data.fix_hint ? `（${String(data.fix_hint)}）` : "";
      throw new Error(`${msg}${hint}`);
    }
    return data;
  }, []);

  const refreshStudio = useCallback(
    async (fetchRemote = true, projectId?: string) => {
      if (isDemoMode && !connected) {
        applySnapshot(buildDemoSnapshot({ unauth: urlParams.get("view") === "unauth" }));
        return;
      }
      try {
        const data = await callTool("app_refresh_studio", {
          fetch_remote: fetchRemote,
          ...(projectId ? { project_id: projectId } : {}),
        });
        if (data?.snapshot) {
          applySnapshot(data.snapshot as StudioSnapshot);
        }
      } catch (err) {
        notify(`刷新失败：${err instanceof Error ? err.message : String(err)}`, "error");
      }
    },
    [callTool, applySnapshot, notify, isDemoMode, connected, urlParams]
  );

  // Connect to Antigravity MCP App host via @modelcontextprotocol/ext-apps
  useEffect(() => {
    if (isDemoMode) {
      applySnapshot(buildDemoSnapshot({ unauth: urlParams.get("view") === "unauth" }));
      return;
    }

    const app = new App({ name: "Antigravity Video Studio", version: "0.3.0" });
    appRef.current = app;

    app.ontoolresult = (params) => {
      const payload = parseToolPayload(params);
      if (!payload) return;
      if (payload.snapshot) {
        applySnapshot(payload.snapshot as StudioSnapshot);
      } else if (payload.project) {
        setSnapshot((prev) =>
          prev
            ? {
                ...prev,
                active_project: payload.project as StudioSnapshot["active_project"],
              }
            : prev
        );
      }
      if (payload.view === "login") {
        setShowAuthModal(true);
        if (payload.browser_session) {
          setAuthSession(payload.browser_session as BrowserAuthSession);
        }
      }
    };

    app.onhostcontextchanged = (ctx) => {
      if (ctx?.theme === "light" || ctx?.theme === "dark") {
        setTheme(ctx.theme);
      }
    };

    app
      .connect()
      .then(() => {
        setConnected(true);
        refreshStudio(true);
      })
      .catch(() => {
        setConnected(false);
        applySnapshot(buildDemoSnapshot({ unauth: urlParams.get("view") === "unauth" }));
      });
  }, [applySnapshot, refreshStudio, isDemoMode, urlParams]);

  // Background polling while any shot is submitting/running
  useEffect(() => {
    if (!connected || !snapshot?.active_project) return;
    const hasRunning = snapshot.active_project.chapters.some((ch) =>
      ch.shots.some((s) => s.status === "submitting" || s.status === "running")
    );
    if (!hasRunning) return;
    const id = window.setInterval(() => {
      refreshStudio(false, snapshot.active_project?.project_id);
    }, 3000);
    return () => window.clearInterval(id);
  }, [connected, snapshot?.active_project, refreshStudio]);

  // Poll active browser one-click auth session
  useEffect(() => {
    if (!authSession || authSession.status !== "pending") return;
    const id = window.setInterval(async () => {
      try {
        const res = await callTool("app_poll_browser_auth", {
          session_id: authSession.session_id,
        });
        const nextSess = res?.session as BrowserAuthSession | undefined;
        if (nextSess) {
          setAuthSession(nextSess);
          if (nextSess.status === "completed") {
            if (res?.snapshot) applySnapshot(res.snapshot as StudioSnapshot);
            setShowAuthModal(false);
            notify("网页授权已完成，密钥已本地加密落盘", "ok");
          } else if (nextSess.status === "expired" || nextSess.status === "error") {
            notify(`授权会话已结束：${nextSess.error || nextSess.status}`, "error");
          }
        }
      } catch {
        // ignore transient poll errors
      }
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

  const budgetLimit =
    project?.budget_limit ||
    snapshot?.cost_estimate?.project_budget_limit ||
    (currency === "USD"
      ? snapshot?.guardrails?.default_project_budget_usd
      : snapshot?.guardrails?.default_project_budget_cny) ||
    20;

  const balanceFloor =
    currency === "USD"
      ? snapshot?.guardrails?.min_balance_floor_usd ?? null
      : snapshot?.guardrails?.min_balance_floor_cny ?? null;

  const spentAmount = project?.charged_amount || 0;
  const budgetPct = Math.min(100, Math.round((spentAmount / Math.max(0.01, budgetLimit)) * 100));
  const isNearFloor =
    snapshot?.quota !== null &&
    snapshot?.quota !== undefined &&
    balanceFloor !== null &&
    snapshot.quota.available_balance <= balanceFloor * 1.15;
  const isBudgetHigh = budgetPct >= 85;

  const typedKeyStation = useMemo<StationId | null>(() => {
    const trimmed = apiKeyInput.trim();
    if (trimmed.length < 4) return null;
    return trimmed.startsWith("sk-cn-") ? "cn" : "global";
  }, [apiKeyInput]);

  // Action Handlers
  const handleSaveApiKey = async () => {
    if (!apiKeyInput.trim()) return;
    setBusyAction("auth");
    setConnError(null);
    try {
      const res = await callTool("app_save_api_key", { api_key: apiKeyInput.trim() });
      if (res?.snapshot) applySnapshot(res.snapshot as StudioSnapshot);
      setApiKeyInput("");
      setShowAuthModal(false);
      notify("密钥已安全保存并自动路由", "ok");
    } catch (err) {
      notify(`保存失败：${err instanceof Error ? err.message : String(err)}`, "error");
    } finally {
      setBusyAction(null);
    }
  };

  const handleTestConnectivity = async () => {
    setBusyAction("test_conn");
    setConnResult(null);
    setConnError(null);
    if (!connected) {
      setTimeout(() => {
        setConnResult({
          ok: true,
          station: stationChoice,
          station_label: stationChoice === "cn" ? "国内站 cn.aitoken.tools" : "国际站 aitoken.tools",
          api_base:
            stationChoice === "cn" ? "https://cn-api.aitoken.tools/v1" : "https://api.aitoken.tools/v1",
          latency_ms: 38.4,
          currency: stationChoice === "cn" ? "CNY" : "USD",
          available_balance: 186.4,
          frozen_amount: 0,
          models_count: 12,
        });
        setBusyAction(null);
      }, 160);
      return;
    }
    try {
      const res = await callTool("app_test_connectivity", { station: stationChoice });
      setConnResult(res as unknown as ConnectivityResult);
      notify("连通性测试通过", "ok");
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      setConnError(msg);
      notify(`连通性异常：${msg}`, "error");
    } finally {
      setBusyAction(null);
    }
  };

  const handleRunDoctor = async (autoCleanupTmp = false) => {
    setShowDoctorModal(true);
    setBusyAction("doctor");
    if (!connected) {
      setDoctorReport(buildDemoDoctorReport());
      setBusyAction(null);
      return;
    }
    try {
      const res = await callTool("app_run_doctor", {
        test_connectivity: true,
        auto_cleanup_tmp: autoCleanupTmp,
        project_id: project?.project_id,
      });
      setDoctorReport(res as unknown as DoctorReport);
      if (autoCleanupTmp) notify("临时文件已清理", "ok");
    } catch (err) {
      notify(`体检失败：${err instanceof Error ? err.message : String(err)}`, "error");
    } finally {
      setBusyAction(null);
    }
  };

  const handleStartBrowserAuth = async () => {
    setBusyAction("browser_auth");
    try {
      const res = await callTool("app_start_browser_auth", { station: stationChoice });
      const sess = res?.session as BrowserAuthSession | undefined;
      if (sess) {
        setAuthSession(sess);
        try {
          await appRef.current?.openLink({ url: sess.auth_url });
        } catch {
          window.open(sess.auth_url, "_blank", "noopener");
        }
        notify("已在浏览器打开授权页");
      }
    } catch (err) {
      notify(`启动授权失败：${err instanceof Error ? err.message : String(err)}`, "error");
    } finally {
      setBusyAction(null);
    }
  };

  const handleSwitchStation = async (sid: StationId) => {
    setStationChoice(sid);
    setConnResult(null);
    setConnError(null);
    if (!connected) return;
    setBusyAction("station");
    try {
      const res = await callTool("app_switch_station", { station: sid });
      if (res?.snapshot) applySnapshot(res.snapshot as StudioSnapshot);
      notify(`已切换至${sid === "cn" ? "国内站 (CNY)" : "国际站 (USD)"}`, "ok");
    } catch (err) {
      notify(`切换失败：${err instanceof Error ? err.message : String(err)}`, "error");
    } finally {
      setBusyAction(null);
    }
  };

  const handleSaveGuardrails = async () => {
    setBusyAction("guardrails");
    try {
      await callTool("app_update_guardrails", {
        min_balance_floor: parseFloat(floorInput) || 0,
        default_project_budget: parseFloat(budgetInput) || 20,
        require_pilot_for_long_projects: pilotGateInput,
      });
      await refreshStudio(false, project?.project_id);
      setShowGuardModal(false);
      notify("预算护栏已保存", "ok");
    } catch (err) {
      notify(`更新失败：${err instanceof Error ? err.message : String(err)}`, "error");
    } finally {
      setBusyAction(null);
    }
  };

  const handleSelectTemplate = async (templateId: string) => {
    setBusyAction(`tpl:${templateId}`);
    try {
      const res = await callTool("app_select_project", { template_id: templateId });
      if (res?.snapshot) applySnapshot(res.snapshot as StudioSnapshot);
      notify("已载入模板分镜", "ok");
    } catch (err) {
      notify(`载入失败：${err instanceof Error ? err.message : String(err)}`, "error");
    } finally {
      setBusyAction(null);
    }
  };

  const handleSaveShot = async (shotId: string, updates: Record<string, unknown>) => {
    setBusyAction(`save:${shotId}`);
    try {
      const res = await callTool("app_update_shot", {
        project_id: project?.project_id,
        shot_id: shotId,
        updates,
      });
      if (res?.project && snapshot) {
        setSnapshot({ ...snapshot, active_project: res.project as StudioSnapshot["active_project"] });
      }
      notify("镜头参数已保存", "ok");
    } catch (err) {
      notify(`保存失败：${err instanceof Error ? err.message : String(err)}`, "error");
    } finally {
      setBusyAction(null);
    }
  };

  const handleRerollShot = async (
    shotId: string,
    updates: Record<string, unknown>,
    draft?: boolean
  ) => {
    setBusyAction(`reroll:${shotId}`);
    try {
      const res = await callTool("app_reroll_shot", {
        project_id: project?.project_id,
        shot_id: shotId,
        updates,
        draft,
      });
      if (res?.project && snapshot) {
        setSnapshot({ ...snapshot, active_project: res.project as StudioSnapshot["active_project"] });
      }
      notify("新 Take 已生成并保留历史版本", "ok");
    } catch (err) {
      notify(`重拍失败：${err instanceof Error ? err.message : String(err)}`, "error");
    } finally {
      setBusyAction(null);
    }
  };

  const handleQuickReroll = async (shotId: string) => {
    const target = project?.chapters.flatMap((c) => c.shots).find((s) => s.shot_id === shotId);
    await handleRerollShot(shotId, {}, target?.draft);
  };

  const handleUpgradeDraft = async (shotId: string) => {
    setBusyAction(`upgrade:${shotId}`);
    try {
      const res = await callTool("app_upgrade_draft_shot", {
        project_id: project?.project_id,
        shot_id: shotId,
        target_resolution: "1080p",
      });
      if (res?.project && snapshot) {
        setSnapshot({ ...snapshot, active_project: res.project as StudioSnapshot["active_project"] });
      }
      notify("已无损升级至 1080p", "ok");
    } catch (err) {
      notify(`升级失败：${err instanceof Error ? err.message : String(err)}`, "error");
    } finally {
      setBusyAction(null);
    }
  };

  const handleSelectTake = async (shotId: string, takeNumber: number) => {
    if (!connected && project) {
      const updated = {
        ...project,
        chapters: project.chapters.map((c) => ({
          ...c,
          shots: c.shots.map((s) =>
            s.shot_id === shotId
              ? { ...s, active_take_index: s.takes.findIndex((t) => t.take_number === takeNumber) }
              : s
          ),
        })),
      };
      setSnapshot((prev) => (prev ? { ...prev, active_project: updated } : prev));
      notify(`已切换至 Take ${takeNumber}`);
      return;
    }
    try {
      const res = await callTool("app_select_take", {
        project_id: project?.project_id,
        shot_id: shotId,
        take_number: takeNumber,
      });
      if (res?.project && snapshot) {
        setSnapshot({ ...snapshot, active_project: res.project as StudioSnapshot["active_project"] });
      }
      notify(`已切换至 Take ${takeNumber}`, "ok");
    } catch (err) {
      notify(`切换失败：${err instanceof Error ? err.message : String(err)}`, "error");
    }
  };

  const handleToggleTakeStar = async (shotId: string, takeNumber: number) => {
    if (!connected && project) {
      const updated = {
        ...project,
        chapters: project.chapters.map((c) => ({
          ...c,
          shots: c.shots.map((s) =>
            s.shot_id === shotId
              ? {
                  ...s,
                  takes: s.takes.map((t) =>
                    t.take_number === takeNumber ? { ...t, starred: !t.starred } : t
                  ),
                }
              : s
          ),
        })),
      };
      setSnapshot((prev) => (prev ? { ...prev, active_project: updated } : prev));
      return;
    }
    try {
      const res = await callTool("app_toggle_take_star", {
        project_id: project?.project_id,
        shot_id: shotId,
        take_number: takeNumber,
      });
      if (res?.project && snapshot) {
        setSnapshot({ ...snapshot, active_project: res.project as StudioSnapshot["active_project"] });
      }
      notify(`已更新 Take ${takeNumber} 星标`, "ok");
    } catch (err) {
      notify(`星标更新失败：${err instanceof Error ? err.message : String(err)}`, "error");
    }
  };

  const handleMoveShot = async (shotId: string, direction: "up" | "down") => {
    setBusyAction(`move:${shotId}`);
    try {
      const res = await callTool("app_reorder_shots", {
        project_id: project?.project_id,
        move_shot_id: shotId,
        direction,
      });
      if (res?.project && snapshot) {
        setSnapshot({ ...snapshot, active_project: res.project as StudioSnapshot["active_project"] });
      }
      notify("镜头顺序已更新", "ok");
    } catch (err) {
      notify(`重排失败：${err instanceof Error ? err.message : String(err)}`, "error");
    } finally {
      setBusyAction(null);
    }
  };

  const handleReorderChapterShots = async (chapterId: string, orderedShotIds: string[]) => {
    setBusyAction("reorder");
    try {
      const res = await callTool("app_reorder_shots", {
        project_id: project?.project_id,
        chapter_id: chapterId,
        ordered_shot_ids: orderedShotIds,
      });
      if (res?.project && snapshot) {
        setSnapshot({ ...snapshot, active_project: res.project as StudioSnapshot["active_project"] });
      }
      notify("时间线顺序已更新", "ok");
    } catch (err) {
      notify(`重排失败：${err instanceof Error ? err.message : String(err)}`, "error");
    } finally {
      setBusyAction(null);
    }
  };

  const handleChainLastFrame = async (shotId: string) => {
    setBusyAction(`chain:${shotId}`);
    try {
      const res = await callTool("app_chain_last_frame", {
        project_id: project?.project_id,
        shot_id: shotId,
      });
      if (res?.project && snapshot) {
        setSnapshot({ ...snapshot, active_project: res.project as StudioSnapshot["active_project"] });
      }
      notify("已提取尾帧并绑定至下一镜", "ok");
    } catch (err) {
      notify(`尾帧续接失败：${err instanceof Error ? err.message : String(err)}`, "error");
    } finally {
      setBusyAction(null);
    }
  };

  const handleExtractCover = async (shotId: string, timestamp: number) => {
    setBusyAction(`cover:${shotId}`);
    try {
      const res = await callTool("app_extract_cover", {
        project_id: project?.project_id,
        shot_id: shotId,
        timestamp,
      });
      if (res?.project && snapshot) {
        setSnapshot({ ...snapshot, active_project: res.project as StudioSnapshot["active_project"] });
      }
      notify("已抽取封面 cover.jpg", "ok");
    } catch (err) {
      notify(`抽帧失败：${err instanceof Error ? err.message : String(err)}`, "error");
    } finally {
      setBusyAction(null);
    }
  };

  const handlePreviewAnimatic = async () => {
    if (!project) return;
    setBusyAction("animatic");
    try {
      const res = await callTool("app_preview_animatic", {
        project_id: project.project_id,
        resolution: "720p",
      });
      if (res?.project && snapshot) {
        setSnapshot({ ...snapshot, active_project: res.project as StudioSnapshot["active_project"] });
      }
      notify("$0 预演片已合成，可在左栏交付区查看", "ok");
    } catch (err) {
      notify(`预演失败：${err instanceof Error ? err.message : String(err)}`, "error");
    } finally {
      setBusyAction(null);
    }
  };

  const handleCancelRun = async () => {
    if (!project) return;
    setBusyAction("cancel");
    try {
      const res = await callTool("app_cancel_run", { project_id: project.project_id });
      if (res?.project && snapshot) {
        setSnapshot({ ...snapshot, active_project: res.project as StudioSnapshot["active_project"] });
      }
      notify("已取消在途任务", "ok");
    } catch (err) {
      notify(`取消失败：${err instanceof Error ? err.message : String(err)}`, "error");
    } finally {
      setBusyAction(null);
    }
  };

  const handleCompose = async () => {
    if (!project) return;
    setBusyAction("compose");
    try {
      const res = await callTool("app_compose_project", {
        project_id: project.project_id,
        ...(selectedPreset ? { platform_preset: selectedPreset } : {}),
        burn_subtitles: true,
        export_chapter_packs: true,
      });
      if (res?.project && snapshot) {
        setSnapshot({ ...snapshot, active_project: res.project as StudioSnapshot["active_project"] });
      }
      notify("母带合成完成，成片与字幕已就绪", "ok");
    } catch (err) {
      notify(`合成失败：${err instanceof Error ? err.message : String(err)}`, "error");
    } finally {
      setBusyAction(null);
    }
  };

  const handleAttachToChat = async (shot: Shot, draftState: Record<string, unknown>) => {
    const contextText = formatDirectorChangeOrder(project, shot, draftState);
    try {
      await appRef.current?.updateModelContext({
        content: [{ type: "text", text: contextText }],
      });
      notify(`已发送 S${String(shot.index).padStart(2, "0")} 导演修改单给 AI`, "ok");
    } catch {
      await navigator.clipboard?.writeText(contextText).catch(() => {});
      notify("已复制导演修改单到剪贴板，可粘贴发送给 AI");
    }
  };

  const handleUploadedAnchor = async (
    localPath: string,
    name: string,
    assetType: string,
    cropMode: string
  ) => {
    if (!project) return;
    const res = await callTool("app_bind_uploaded_anchor", {
      project_id: project.project_id,
      local_path: localPath,
      name,
      asset_type: assetType,
      crop_mode: cropMode,
      sync_cloud: Boolean(snapshot?.auth?.authenticated),
    });
    if (res?.project && snapshot) {
      setSnapshot({ ...snapshot, active_project: res.project as StudioSnapshot["active_project"] });
    }
  };

  const mediaBaseUrl = snapshot?.media_daemon?.base_url || "";

  const handleRevealPath = async (p: string) => {
    if (!mediaBaseUrl) return;
    await fetch(`${mediaBaseUrl}/reveal`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ path: p }),
    });
    notify("已在文件管理器中定位", "ok");
  };

  const handleSaveCopy = async (p: string, filename: string) => {
    if (!mediaBaseUrl) return;
    const resp = await fetch(`${mediaBaseUrl}/save-copy`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ path: p, destination: "desktop", filename }),
    });
    const data = await resp.json();
    if (data.ok) {
      notify(`已保存至桌面：${filename}`, "ok");
    }
  };

  const ledger = snapshot?.cost_ledger || null;
  const stationLabel = snapshot?.auth?.station === "global" ? "国际站" : "国内站";

  return (
    <div class="app-shell">
      {/* Compact 44px Studio Topbar */}
      <header class="topbar">
        <div class="brand-group">
          <div class="brand-wordmark">
            <AvtMark size={20} />
            <span class="brand-code">AVT</span>
          </div>
          {project && (
            <>
              <span class="crumb-sep">/</span>
              <span class="project-title-text" title={project.title}>
                {project.title}
              </span>
              <span class="track-label">{TRACK_LABELS[project.track] || "视频工程"}</span>
            </>
          )}
        </div>

        <div class="top-right">
          {/* Station & Balance Readout */}
          <button
            class="station-btn"
            onClick={() => setShowAuthModal(true)}
            title="连接站点与密钥配置"
          >
            <span class={`dot ${snapshot?.auth?.authenticated ? "ok" : "warn"}`} />
            {snapshot?.auth?.authenticated ? (
              <>
                <span>{stationLabel}</span>
                <span style={{ color: "var(--text-tertiary)" }}>·</span>
                <span class="station-val mono">
                  {snapshot.quota
                    ? `${currencySymbol}${snapshot.quota.available_balance.toFixed(2)}`
                    : "--"}
                </span>
              </>
            ) : (
              <span>未连接</span>
            )}
          </button>

          {/* Minimal Budget Progress Meter */}
          <button
            class={`budget-btn mono ${isNearFloor || isBudgetHigh ? "warn" : ""}`}
            onClick={() => setShowGuardModal(true)}
            title="预算上限与保底水位设置"
          >
            <span>
              {currencySymbol}
              {spentAmount.toFixed(2)} / {currencySymbol}
              {budgetLimit}
            </span>
            <div class="budget-track">
              <div
                class={`budget-fill ${budgetPct >= 90 ? "danger" : budgetPct >= 70 ? "warn" : ""}`}
                style={{ width: `${budgetPct}%` }}
              />
            </div>
          </button>

          <span class="topbar-divider" />

          <button class="btn-ghost" onClick={() => handleRunDoctor(false)} title="环境与连通性体检">
            <IconActivity size={13} />
            <span>体检</span>
          </button>

          <button class="btn-ghost" onClick={() => setShowLedgerModal(true)} title="工程成本账本">
            <IconLedger size={13} />
            <span>账本</span>
          </button>

          {project && (
            <button
              class="btn-ghost"
              disabled={busyAction !== null}
              onClick={handlePreviewAnimatic}
              title="生成 $0 预演片"
            >
              <IconFilm size={13} />
              <span>{busyAction === "animatic" ? "预演中" : "预演"}</span>
            </button>
          )}

          <button
            class="btn-icon-only"
            onClick={() => setTheme((t) => (t === "dark" ? "light" : "dark"))}
            title={theme === "dark" ? "切换至亮色模式" : "切换至暗色模式"}
            aria-label="切换主题"
          >
            {theme === "dark" ? <IconSun size={14} /> : <IconMoon size={14} />}
          </button>

          <button
            class="btn-primary"
            disabled={!project || busyAction !== null}
            onClick={handleCompose}
          >
            <IconExport size={13} />
            <span>{busyAction === "compose" ? "合成中..." : "导出成片"}</span>
          </button>
        </div>
      </header>

      {/* Slim 36px Unauthenticated Notice Strip */}
      {snapshot && !snapshot.auth.authenticated && (
        <div class="unauth-strip">
          <div class="unauth-strip-left">
            <span class="dot warn" />
            <span>未连接密钥 · 免费动效与 $0 预演已就绪</span>
          </div>
          <button class="btn-link accent" onClick={() => setShowAuthModal(true)}>
            配置密钥
          </button>
        </div>
      )}

      {/* Narrow Aux Pane Underline Tab Bar */}
      <nav class="compact-nav">
        <button
          class={`compact-tab ${compactTab === "stage" ? "active" : ""}`}
          onClick={() => setCompactTab("stage")}
        >
          监视器
        </button>
        <button
          class={`compact-tab ${compactTab === "inspector" ? "active" : ""}`}
          onClick={() => setCompactTab("inspector")}
        >
          精修
        </button>
        <button
          class={`compact-tab ${compactTab === "vault" ? "active" : ""}`}
          onClick={() => setCompactTab("vault")}
        >
          素材与交付
        </button>
      </nav>

      {/* Architectural 3-Column Hairline Split-Pane Workspace */}
      <div class="workspace" data-compact-tab={compactTab}>
        <AssetVault
          project={project}
          ipLibrary={snapshot?.ip_library || []}
          starterTemplates={snapshot?.starter_templates || []}
          platformPresets={snapshot?.platform_presets || []}
          selectedPreset={selectedPreset}
          mediaBaseUrl={mediaBaseUrl}
          busyAction={busyAction}
          onChangePreset={setSelectedPreset}
          onUploadedAnchor={handleUploadedAnchor}
          onSelectTemplate={handleSelectTemplate}
          onRefresh={() => refreshStudio(false, project?.project_id)}
          onRevealPath={handleRevealPath}
          onSaveCopy={handleSaveCopy}
          onCompose={handleCompose}
          onNotify={(m) => notify(m, "info")}
        />

        <main class="col-center">
          {project ? (
            <>
              <StageMonitor
                project={project}
                selectedShot={selectedShot}
                currencySymbol={currencySymbol}
                mediaBaseUrl={mediaBaseUrl}
                busyAction={busyAction}
                onSelectShot={setSelectedShotId}
                onSelectTake={handleSelectTake}
                onToggleTakeStar={handleToggleTakeStar}
                onUpgradeDraft={handleUpgradeDraft}
                onSaveCopy={handleSaveCopy}
                onExtractCover={handleExtractCover}
                onRetryShot={handleQuickReroll}
                onCancelRun={handleCancelRun}
                onPreviewAnimatic={handlePreviewAnimatic}
              />
              <StoryboardDeck
                project={project}
                selectedShotId={selectedShot?.shot_id || null}
                currencySymbol={currencySymbol}
                validation={snapshot?.validation}
                busyAction={busyAction}
                onSelectShot={setSelectedShotId}
                onSelectTake={handleSelectTake}
                onToggleTakeStar={handleToggleTakeStar}
                onMoveShot={handleMoveShot}
                onReorderChapterShots={handleReorderChapterShots}
                onChainLastFrame={handleChainLastFrame}
                onQuickReroll={handleQuickReroll}
              />
            </>
          ) : (
            <div class="empty-gallery">
              <AvtMark size={32} />
              <div class="empty-gallery-title">Antigravity Video Studio</div>
              <div class="empty-gallery-sub">
                选择一个赛道模板开始，或直接在对话中描述你的视频想法。
              </div>
              <div class="empty-tpl-grid">
                {(snapshot?.starter_templates || []).map((tpl) => (
                  <button
                    key={tpl.id}
                    class="empty-tpl-card"
                    onClick={() => handleSelectTemplate(tpl.id)}
                  >
                    <div class="tpl-row-top">
                      <span>{tpl.badge}</span>
                      <span class="mono">{tpl.aspect_ratio}</span>
                    </div>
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
            project={project}
            shot={selectedShot}
            currencySymbol={currencySymbol}
            currency={currency}
            quota={snapshot?.quota || null}
            guardrails={snapshot?.guardrails || null}
            busyAction={busyAction}
            onSaveShot={handleSaveShot}
            onRerollShot={handleRerollShot}
            onAttachToChat={handleAttachToChat}
          />
        ) : (
          <aside class="col-right">
            <div class="insp-header">
              <div class="insp-heading">镜头精修</div>
            </div>
            <div class="empty-note">打开工程后，可在此精确调整参考锚点、画面动作、配音字幕与模型档位。</div>
          </aside>
        )}
      </div>

      {/* Dual-Station Auth & Connectivity Modal */}
      {showAuthModal && (
        <div class="modal-backdrop" onClick={() => setShowAuthModal(false)}>
          <div class="modal-card" onClick={(e) => e.stopPropagation()}>
            <div class="modal-header">
              <div class="modal-title">
                <IconLock size={14} />
                <span>站点连接与密钥</span>
              </div>
              <button class="btn-icon-only" onClick={() => setShowAuthModal(false)} aria-label="关闭">
                <IconClose size={14} />
              </button>
            </div>

            <div class="modal-body">
              <div class="seg-pair">
                <button
                  class={`seg-pair-btn ${stationChoice === "cn" ? "active" : ""}`}
                  onClick={() => handleSwitchStation("cn")}
                >
                  国内站 cn-api (CNY)
                </button>
                <button
                  class={`seg-pair-btn ${stationChoice === "global" ? "active" : ""}`}
                  onClick={() => handleSwitchStation("global")}
                >
                  国际站 api (USD)
                </button>
              </div>

              <div class="modal-section">
                <div class="field-head">
                  <span class="field-label">私密配置 API Key</span>
                  {typedKeyStation && (
                    <span class="field-meta mono">
                      自动路由：{typedKeyStation === "cn" ? "国内站" : "国际站"}
                    </span>
                  )}
                </div>
                <input
                  type="password"
                  class="studio-input mono"
                  placeholder="输入 sk-cn-... 或 sk-..."
                  value={apiKeyInput}
                  onInput={(e) => setApiKeyInput((e.currentTarget as HTMLInputElement).value)}
                />
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "8px" }}>
                  <span class="field-meta">本地 0600 权限存储，不会暴露给对话模型</span>
                  <button
                    class="btn-primary"
                    disabled={!apiKeyInput.trim() || busyAction !== null}
                    onClick={handleSaveApiKey}
                  >
                    保存密钥
                  </button>
                </div>
              </div>

              <div class="modal-section">
                <div class="field-head">
                  <span class="field-label">浏览器一键授权</span>
                  <span class="field-meta">127.0.0.1 临时回调</span>
                </div>
                <button
                  class="btn-subtle"
                  disabled={busyAction !== null}
                  onClick={handleStartBrowserAuth}
                >
                  <IconExternalLink size={13} />
                  <span>{authSession?.status === "pending" ? "等待浏览器回调..." : "打开浏览器授权"}</span>
                </button>
              </div>

              {snapshot?.auth?.authenticated && (
                <div class="modal-section">
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "8px" }}>
                    <div style={{ display: "flex", alignItems: "center", gap: "7px", fontSize: "11.5px" }}>
                      <span class="dot ok" />
                      <span>{stationLabel}</span>
                      <span class="mono" style={{ color: "var(--text-tertiary)" }}>
                        {snapshot.auth.key_masked}
                      </span>
                    </div>
                    <div style={{ display: "flex", gap: "8px", alignItems: "center" }}>
                      <button
                        class="btn-subtle"
                        disabled={busyAction !== null}
                        onClick={handleTestConnectivity}
                      >
                        <IconRefresh size={12} />
                        <span>{busyAction === "test_conn" ? "测试中" : "测速"}</span>
                      </button>
                      <button
                        class="btn-link danger"
                        onClick={async () => {
                          const res = await callTool("app_logout", { station: stationChoice });
                          if (res?.snapshot) applySnapshot(res.snapshot as StudioSnapshot);
                          setConnResult(null);
                          notify("已断开当前站点连接");
                        }}
                      >
                        断开
                      </button>
                    </div>
                  </div>
                  {connResult && (
                    <div class="conn-status mono">
                      <span class="dot ok" />
                      <span>
                        延迟 {connResult.latency_ms}ms · 余额 {connResult.currency === "USD" ? "$" : "¥"}
                        {connResult.available_balance.toFixed(2)} · {connResult.models_count} 个模型
                      </span>
                    </div>
                  )}
                  {connError && (
                    <div class="conn-status">
                      <span class="dot err" />
                      <span>{connError}</span>
                    </div>
                  )}
                </div>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Doctor Diagnostics Modal */}
      {showDoctorModal && (
        <div class="modal-backdrop" onClick={() => setShowDoctorModal(false)}>
          <div class="modal-card modal-wide" onClick={(e) => e.stopPropagation()}>
            <div class="modal-header">
              <div class="modal-title">
                <IconActivity size={14} />
                <span>环境与连通性体检</span>
              </div>
              <button class="btn-icon-only" onClick={() => setShowDoctorModal(false)} aria-label="关闭">
                <IconClose size={14} />
              </button>
            </div>

            <div class="modal-body">
              {doctorReport ? (
                <>
                  <div class="doctor-summary">
                    <div class="doctor-summary-left">
                      <span
                        class={`dot ${
                          doctorReport.overall_status === "healthy"
                            ? "ok"
                            : doctorReport.overall_status === "degraded"
                            ? "warn"
                            : "err"
                        }`}
                      />
                      <span>
                        {doctorReport.overall_status === "healthy"
                          ? "全部核心引擎就绪"
                          : doctorReport.overall_status === "degraded"
                          ? "可运行，含优化提醒"
                          : "存在阻塞项，请按提示处理"}
                      </span>
                    </div>
                    <span class="mono" style={{ fontSize: "11px", color: "var(--text-secondary)" }}>
                      通过 {doctorReport.passed} · 提醒 {doctorReport.warnings} · 失败 {doctorReport.failed}
                    </span>
                  </div>

                  <div class="doctor-list">
                    {doctorReport.checks.map((chk) => (
                      <div key={chk.id} class="doctor-row">
                        <span
                          class={`dot doctor-row-dot ${
                            chk.status === "pass" ? "ok" : chk.status === "warn" ? "warn" : "err"
                          }`}
                        />
                        <div style={{ flex: 1, minWidth: 0 }}>
                          <div class="doc-name">{chk.name}</div>
                          <div class="doc-detail">{chk.detail}</div>
                          {chk.fix_hint && <div class="doc-hint">建议：{chk.fix_hint}</div>}
                        </div>
                      </div>
                    ))}
                  </div>
                </>
              ) : (
                <div style={{ padding: "28px", textAlign: "center", color: "var(--text-tertiary)" }}>
                  正在检查 FFmpeg、字体、磁盘与网关连通性...
                </div>
              )}
            </div>

            <div class="modal-footer">
              <button
                class="btn-ghost"
                disabled={busyAction !== null}
                onClick={() => handleRunDoctor(true)}
              >
                <IconTrash size={13} />
                <span>清理临时文件</span>
              </button>
              <div style={{ display: "flex", gap: "6px" }}>
                <button
                  class="btn-subtle"
                  disabled={busyAction !== null}
                  onClick={() => handleRunDoctor(false)}
                >
                  <IconRefresh size={12} />
                  <span>重新检查</span>
                </button>
                <button class="btn-primary" onClick={() => setShowDoctorModal(false)}>
                  完成
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Cost Ledger Modal */}
      {showLedgerModal && (
        <div class="modal-backdrop" onClick={() => setShowLedgerModal(false)}>
          <div class="modal-card modal-wide" onClick={(e) => e.stopPropagation()}>
            <div class="modal-header">
              <div class="modal-title">
                <IconLedger size={14} />
                <span>工程成本账本</span>
              </div>
              <button class="btn-icon-only" onClick={() => setShowLedgerModal(false)} aria-label="关闭">
                <IconClose size={14} />
              </button>
            </div>

            <div class="modal-body">
              {ledger ? (
                <>
                  <div class="ledger-kpis">
                    <div class="kpi-cell">
                      <span class="kpi-label">累计真实扣费</span>
                      <span class="kpi-val mono">
                        {ledger.currency_symbol}
                        {ledger.total_charged.toFixed(2)}
                      </span>
                    </div>
                    <div class="kpi-cell">
                      <span class="kpi-label">480p 样片试拍</span>
                      <span class="kpi-val mono">
                        {ledger.currency_symbol}
                        {ledger.draft_charged.toFixed(2)}
                      </span>
                    </div>
                    <div class="kpi-cell">
                      <span class="kpi-label">1080p 成片直升</span>
                      <span class="kpi-val mono">
                        {ledger.currency_symbol}
                        {ledger.final_hd_charged.toFixed(2)}
                      </span>
                    </div>
                    <div class="kpi-cell">
                      <span class="kpi-label">$0 动效与预演</span>
                      <span class="kpi-val mono">
                        {ledger.free_motion_renders + ledger.simulated_dry_runs} 次
                      </span>
                    </div>
                  </div>

                  <div class="ledger-table-wrap">
                    <table class="ledger-table">
                      <thead>
                        <tr>
                          <th>时间</th>
                          <th>镜头</th>
                          <th>模型与类型</th>
                          <th>规格</th>
                          <th style={{ textAlign: "right" }}>费用</th>
                        </tr>
                      </thead>
                      <tbody>
                        {ledger.entries.length === 0 ? (
                          <tr>
                            <td colSpan={5} style={{ textAlign: "center", color: "var(--text-tertiary)", padding: "20px" }}>
                              暂无调用记录
                            </td>
                          </tr>
                        ) : (
                          [...ledger.entries].reverse().map((row) => (
                            <tr key={row.entry_id}>
                              <td class="mono">{row.timestamp.slice(11, 19)}</td>
                              <td class="mono">
                                {row.shot_id
                                  ? `${row.shot_id.toUpperCase()}${row.take_number ? ` · T${row.take_number}` : ""}`
                                  : "工程"}
                              </td>
                              <td>
                                <span class="mono">{row.model}</span>
                                {row.simulated && <span class="table-tag">预演</span>}
                                {row.is_draft && <span class="table-tag">样片</span>}
                              </td>
                              <td class="mono">{row.resolution || "-"}</td>
                              <td class="mono" style={{ textAlign: "right", color: "var(--text-primary)", fontWeight: 600 }}>
                                {row.amount === 0
                                  ? `${ledger.currency_symbol}0.00`
                                  : `${ledger.currency_symbol}${row.amount.toFixed(2)}`}
                              </td>
                            </tr>
                          ))
                        )}
                      </tbody>
                    </table>
                  </div>
                </>
              ) : (
                <div style={{ padding: "24px", textAlign: "center", color: "var(--text-tertiary)" }}>
                  打开工程后即可查看逐笔成本明细。
                </div>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Budget Guardrails Modal */}
      {showGuardModal && (
        <div class="modal-backdrop" onClick={() => setShowGuardModal(false)}>
          <div class="modal-card" onClick={(e) => e.stopPropagation()}>
            <div class="modal-header">
              <div class="modal-title">
                <IconShield size={14} />
                <span>预算与安全护栏</span>
              </div>
              <button class="btn-icon-only" onClick={() => setShowGuardModal(false)} aria-label="关闭">
                <IconClose size={14} />
              </button>
            </div>

            <div class="modal-body">
              <div class="modal-section">
                <div class="field-head">
                  <span class="field-label">账户保底余额水位 ({currencySymbol})</span>
                  <span class="field-meta">低于此水位自动暂停批量任务</span>
                </div>
                <input
                  type="number"
                  class="studio-input mono"
                  value={floorInput}
                  onInput={(e) => setFloorInput((e.currentTarget as HTMLInputElement).value)}
                />
              </div>

              <div class="modal-section">
                <div class="field-head">
                  <span class="field-label">单工程预算上限 ({currencySymbol})</span>
                  <span class="field-meta">含已扣费与在途冻结</span>
                </div>
                <input
                  type="number"
                  class="studio-input mono"
                  value={budgetInput}
                  onInput={(e) => setBudgetInput((e.currentTarget as HTMLInputElement).value)}
                />
              </div>

              <div class="modal-section">
                <label
                  class="check-row"
                  onClick={(e) => {
                    e.preventDefault();
                    setPilotGateInput((v) => !v);
                  }}
                >
                  <span>多章节工程强制先试拍第 1 章确认</span>
                  <span
                    class={`toggle-switch ${pilotGateInput ? "on" : ""}`}
                    role="switch"
                    aria-checked={pilotGateInput}
                  />
                </label>
              </div>
            </div>

            <div class="modal-footer end">
              <button class="btn-subtle" onClick={() => setShowGuardModal(false)}>
                取消
              </button>
              <button class="btn-primary" onClick={handleSaveGuardrails}>
                <IconCheck size={13} />
                <span>保存设置</span>
              </button>
            </div>
          </div>
        </div>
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
if (mount) {
  render(<StudioApp />, mount);
}
