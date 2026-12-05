import { render } from "preact";
import { useCallback, useEffect, useMemo, useRef, useState } from "preact/hooks";
import { App } from "@modelcontextprotocol/ext-apps";
import { AssetVault } from "./components/AssetVault";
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
  education: "教育精品课",
  ecommerce: "商品带货广告",
  game_cg: "游戏 CG 过场",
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
    }, 3600);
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
      throw new Error("MCP App host is not connected.");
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

    const app = new App({ name: "Antigravity Video Studio", version: "0.2.0" });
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
        // Standalone browser preview fallback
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
            notify("一键网页授权成功，API Key 已以 0600 权限本地原子落盘", "ok");
          } else if (nextSess.status === "expired" || nextSess.status === "error") {
            notify(`授权会话结束：${nextSess.error || nextSess.status}`, "error");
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

  const totalShots = useMemo(
    () => (project ? project.chapters.reduce((n, c) => n + c.shots.length, 0) : 0),
    [project]
  );

  const totalDuration = useMemo(
    () =>
      project
        ? Math.round(
            project.chapters.reduce(
              (acc, c) => acc + c.shots.reduce((s, sh) => s + (sh.duration || 0), 0),
              0
            )
          )
        : 0,
    [project]
  );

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

  // Detected station preview while typing API Key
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
      notify("API Key 已以 0600 权限原子保存，双站自动路由已生效", "ok");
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
          api_base: stationChoice === "cn" ? "https://cn-api.aitoken.tools/v1" : "https://api.aitoken.tools/v1",
          latency_ms: 38.4,
          currency: stationChoice === "cn" ? "CNY" : "USD",
          available_balance: 186.4,
          frozen_amount: 0,
          models_count: 12,
        });
        setBusyAction(null);
      }, 180);
      return;
    }
    try {
      const res = await callTool("app_test_connectivity", { station: stationChoice });
      setConnResult(res as unknown as ConnectivityResult);
      notify("连通性测试通过，密钥有效", "ok");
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
      if (autoCleanupTmp) notify("已完成环境体检与临时文件清理", "ok");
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
        notify("已打开浏览器授权页，确认后将自动回调连接");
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
      notify(`已切换至 ${sid === "cn" ? "CN · cn-api (CNY ¥)" : "Global · api (USD $)"}`, "ok");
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
      notify("预算护栏规则已保存", "ok");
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
      notify("已载入赛道模板分镜骨架", "ok");
    } catch (err) {
      notify(`载入模板失败：${err instanceof Error ? err.message : String(err)}`, "error");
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
      notify("已保存五维提示词与联动字幕", "ok");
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
      notify("新 Take 生成完毕，全部历史版本已保留", "ok");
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
      notify("480p 样片已通过原种子无损直升 1080p 成片", "ok");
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
      notify(`已切换当前选用为 Take #${takeNumber}`);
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
      notify(`已切换镜头当前选用为 Take #${takeNumber}`, "ok");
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
      notify(`已更新 Take #${takeNumber} 星标锁定状态`, "ok");
    } catch (err) {
      notify(`星标操作失败：${err instanceof Error ? err.message : String(err)}`, "error");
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
      notify("已通过拖拽更新镜头时间线顺序", "ok");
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
      notify("已提取尾帧并绑定为下一镜首帧续接锚点", "ok");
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
      notify("已抽取高清封面 cover.jpg 并归档至交付箱", "ok");
    } catch (err) {
      notify(`抽取封面失败：${err instanceof Error ? err.message : String(err)}`, "error");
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
      notify("$0 Animatic 粗剪预演片已合成，已归档至左下角交付箱", "ok");
    } catch (err) {
      notify(`预演合成失败：${err instanceof Error ? err.message : String(err)}`, "error");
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
      notify("已取消在途任务并释放冻结预算", "ok");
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
      notify("FFmpeg 母带合成完成！成片、母片、.srt/.vtt 与高清封面已就绪", "ok");
    } catch (err) {
      notify(`合成失败：${err instanceof Error ? err.message : String(err)}`, "error");
    } finally {
      setBusyAction(null);
    }
  };

  const handleAttachToChat = async (shot: Shot, draftState: Record<string, unknown>) => {
    const contextText = [
      `[Antigravity Video Studio 镜头上下文挂载]`,
      `工程: ${project?.title} (${project?.project_id}, ${project?.aspect_ratio})`,
      `镜头: #${String(shot.index).padStart(2, "0")} ${shot.title} (${shot.shot_id}, ${shot.kind})`,
      `当前动作描述: ${String(draftState.action_prompt || shot.action_prompt || "")}`,
      `当前口播台词/字幕: ${String(draftState.dialogue || shot.dialogue || "")}`,
      `视觉风格: ${((draftState.style_tags as string[]) || shot.style_tags || []).join(" / ")}`,
      `请根据我接下来的自然语言要求局部精修此镜头，保持参考锚点与字幕同步一致。`,
    ].join("\n");

    try {
      await appRef.current?.updateModelContext({
        content: [{ type: "text", text: contextText }],
      });
      notify(`已将镜头 #${String(shot.index).padStart(2, "0")} 上下文挂载回对话`, "ok");
    } catch {
      await navigator.clipboard?.writeText(contextText).catch(() => {});
      notify("已复制镜头上下文到剪贴板，可直接在对话中粘贴让 AI 局部改镜");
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
    notify("已在系统文件管理器中定位文件", "ok");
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
      notify(`已另存至桌面：${filename}`, "ok");
    }
  };

  const ledger = snapshot?.cost_ledger || null;

  return (
    <div class="app-shell">
      {/* Top Bar */}
      <header class="topbar">
        <div class="brand-group">
          <div class="logo-mark">AVT</div>
          <div class="brand-name">Antigravity Video Studio</div>
          {project && (
            <div class="proj-pill">
              <span class="proj-badge">{TRACK_LABELS[project.track] || "视频工程"}</span>
              <span class="proj-pill-title">
                {project.title} · {project.chapters.length}章 {totalShots}镜 ({Math.floor(totalDuration / 60)}:{String(totalDuration % 60).padStart(2, "0")})
              </span>
            </div>
          )}
        </div>

        <div class="top-right">
          {/* Station Auto-Routing Badge */}
          <button
            class={`station-pill ${snapshot?.auth?.authenticated ? snapshot.auth.station : "offline"}`}
            onClick={() => setShowAuthModal(true)}
            title="点击切换国内站 cn-api / 国际站 api 或测试连通性"
          >
            <span class={`dot-live ${snapshot?.auth?.authenticated ? "" : "offline"}`} />
            <span>
              {snapshot?.auth?.authenticated
                ? snapshot.auth.station_short || (snapshot.auth.station === "cn" ? "CN · cn-api" : "Global · api")
                : "未连接 · 配置密钥"}
            </span>
          </button>

          {/* Balance & Budget Watermark Bar */}
          <button
            class={`wallet-bar ${isNearFloor || isBudgetHigh ? "warn" : ""}`}
            onClick={() => setShowGuardModal(true)}
            title="点击设置保底水位与单工程预算上限"
          >
            <span>
              余额{" "}
              <span class="wallet-val tabular-num">
                {snapshot?.quota
                  ? `${currencySymbol}${snapshot.quota.available_balance.toFixed(2)}`
                  : "--"}
              </span>
            </span>
            <span style={{ opacity: 0.3 }}>|</span>
            <div class="budget-mini tabular-num">
              <span>
                {currencySymbol}{spentAmount.toFixed(2)}/{currencySymbol}{budgetLimit}
              </span>
              <div class="budget-track">
                <div
                  class={`budget-fill ${budgetPct >= 90 ? "danger" : budgetPct >= 70 ? "warn" : ""}`}
                  style={{ width: `${budgetPct}%` }}
                />
              </div>
            </div>
          </button>

          <button
            class="btn-icon"
            onClick={() => handleRunDoctor(false)}
            title="一键环境与连通性体检 (avt_doctor)"
          >
            🩺 体检
          </button>

          <button
            class="btn-icon"
            onClick={() => setShowLedgerModal(true)}
            title="查看全工程成本账本明细"
          >
            💰 账本
          </button>

          {project && (
            <button
              class="btn-icon"
              disabled={busyAction !== null}
              onClick={handlePreviewAnimatic}
              title="零成本合成全片分镜预演片 ($0 Animatic)"
            >
              {busyAction === "animatic" ? "⏳ 预演中..." : "🎬 $0预演"}
            </button>
          )}

          <button
            class="btn-icon"
            onClick={() => setTheme((t) => (t === "dark" ? "light" : "dark"))}
            title="切换影视暗黑 / 高雅亮白双主题"
          >
            {theme === "dark" ? "☀️" : "🌙"}
          </button>

          <button
            class="btn-export"
            disabled={!project || busyAction !== null}
            onClick={handleCompose}
          >
            {busyAction === "compose"
              ? "⏳ FFmpeg 合成中..."
              : "🎞️ 导出成片 (.MP4/.SRT/.VTT)"}
          </button>
        </div>
      </header>

      {/* Friendly Unauthenticated Zero-Friction Onboarding Banner */}
      {snapshot && !snapshot.auth.authenticated && (
        <div class="unauth-banner">
          <div class="unauth-text">
            <strong>欢迎使用 Antigravity Video Studio</strong> — 当前未绑定 aitoken 密钥。您现在即可免费使用
            <strong> 60fps 纯代码动效卡</strong> 与 <strong>$0 Animatic 预演</strong>；连接密钥后自动识别
            <code>sk-cn-*</code>（国内站 CNY）与 <code>sk-*</code>（国际站 USD）。
          </div>
          <div style={{ display: "flex", gap: "8px", flexShrink: 0 }}>
            <button class="btn-export" onClick={() => setShowAuthModal(true)}>
              🔐 立即配置 API Key / 一键登录
            </button>
            <button class="btn-icon" onClick={() => handleRunDoctor(false)}>
              🩺 检查本机环境
            </button>
          </div>
        </div>
      )}

      {/* Compact Responsive Navigation Bar (Aux Pane narrow width) */}
      <nav class="compact-nav">
        <button
          class={`seg-tab ${compactTab === "stage" ? "active" : ""}`}
          onClick={() => setCompactTab("stage")}
        >
          🎬 监视器与分镜
        </button>
        <button
          class={`seg-tab ${compactTab === "inspector" ? "active" : ""}`}
          onClick={() => setCompactTab("inspector")}
        >
          🎯 五维精修台
        </button>
        <button
          class={`seg-tab ${compactTab === "vault" ? "active" : ""}`}
          onClick={() => setCompactTab("vault")}
        >
          📦 素材与交付箱
        </button>
      </nav>

      {/* 3-Column Commercial Workspace */}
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
            <div class="empty-stage-gallery">
              <div style={{ fontSize: "34px" }}>🎬</div>
              <h2 style={{ fontSize: "18px", fontWeight: 800 }}>
                欢迎进入 Antigravity Video Studio
              </h2>
              <p style={{ color: "var(--text-muted)", maxWidth: "520px", fontSize: "12.5px" }}>
                选一个成熟的三赛道开箱骨架即刻开拍，先用 $0 Animatic 预演审节奏，再按需跑 480p 样片直升 1080p。
              </p>
              <div class="empty-tpl-grid">
                {(snapshot?.starter_templates || []).map((tpl) => (
                  <button
                    key={tpl.id}
                    class="tpl-card"
                    onClick={() => handleSelectTemplate(tpl.id)}
                  >
                    <div style={{ display: "flex", justifyContent: "space-between" }}>
                      <span class="proj-badge">{tpl.badge}</span>
                      <span class="mini-tag">{tpl.aspect_ratio}</span>
                    </div>
                    <div style={{ fontWeight: 700, fontSize: "12.5px" }}>{tpl.title}</div>
                    <div style={{ fontSize: "11px", color: "var(--text-muted)" }}>{tpl.subtitle}</div>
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
            <div class="insp-title">🎯 五维提示词与音画字精修台</div>
            <div class="dim-block" style={{ marginTop: "8px" }}>
              <div class="dim-label">零抽卡四原则</div>
              <div style={{ fontSize: "11.5px", color: "var(--text-muted)", lineHeight: 1.65 }}>
                1. 先跑 $0 Animatic 预演确认节奏与口播时长<br />
                2. 锁定定妆图 / 商品实物图锚点（SHA256 跨镜复用）<br />
                3. 商业/CG 先跑 480p 样片确认，满意后原种子直升 1080p<br />
                4. 公式推导与卖点价格用 60fps 纯代码动效卡，零费用零错字
              </div>
            </div>
          </aside>
        )}
      </div>

      {/* Dual-Station Auth & Connectivity Modal */}
      {showAuthModal && (
        <div class="modal-backdrop" onClick={() => setShowAuthModal(false)}>
          <div class="modal-card" onClick={(e) => e.stopPropagation()}>
            <div class="modal-title">
              <span>🔐 双站连接、私密鉴权与连通性测试</span>
              <button class="btn-icon" onClick={() => setShowAuthModal(false)}>✕</button>
            </div>

            <div class="seg-tabs" style={{ gridTemplateColumns: "1fr 1fr" }}>
              <button
                class={`seg-tab ${stationChoice === "cn" ? "active" : ""}`}
                onClick={() => handleSwitchStation("cn")}
              >
                🇨🇳 国内站 cn-api (CNY ¥)
              </button>
              <button
                class={`seg-tab ${stationChoice === "global" ? "active" : ""}`}
                onClick={() => handleSwitchStation("global")}
              >
                🌐 国际站 api (USD $)
              </button>
            </div>

            <div class="dim-block">
              <div class="dim-label">
                <span>通道一：私密粘贴 API Key（自动识别路由）</span>
                {typedKeyStation && (
                  <span class="mini-tag ok">
                    自动识别：{typedKeyStation === "cn" ? "CN · cn-api" : "Global · api"}
                  </span>
                )}
              </div>
              <input
                type="password"
                class="text-input"
                placeholder="粘贴 sk-cn-... 或 sk-...（本地 0600 原子落盘，绝不暴露给 LLM）"
                value={apiKeyInput}
                onInput={(e) => setApiKeyInput((e.currentTarget as HTMLInputElement).value)}
              />
              <button
                class="btn-export"
                disabled={!apiKeyInput.trim() || busyAction !== null}
                onClick={handleSaveApiKey}
              >
                🔒 私密保存并自动路由连接
              </button>
            </div>

            <div class="dim-block">
              <div class="dim-label">通道二：浏览器一键登录授权（127.0.0.1 临时回调）</div>
              <div style={{ fontSize: "11px", color: "var(--text-muted)" }}>
                开启一次性随机 State 防重放回调监听，官网确认后自动落盘专用 Key。
              </div>
              <button
                class="btn-ai-chat"
                disabled={busyAction !== null}
                onClick={handleStartBrowserAuth}
              >
                {authSession?.status === "pending"
                  ? "⏳ 等待浏览器授权回调中..."
                  : "🚀 打开浏览器一键授权"}
              </button>
            </div>

            {snapshot?.auth?.authenticated && (
              <div class="dim-block">
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "8px" }}>
                  <span style={{ color: "var(--accent-green)", fontSize: "11.5px", fontWeight: 600 }}>
                    ✓ 已连接 {snapshot.auth.station_short || snapshot.auth.station} · {snapshot.auth.key_masked}
                  </span>
                  <div style={{ display: "flex", gap: "8px" }}>
                    <button
                      class="btn-icon"
                      disabled={busyAction !== null}
                      onClick={handleTestConnectivity}
                    >
                      {busyAction === "test_conn" ? "⏳ 测试中..." : "⚡ 测试连通性"}
                    </button>
                    <button
                      class="link-btn"
                      style={{ color: "#f87171" }}
                      onClick={async () => {
                        const res = await callTool("app_logout", { station: stationChoice });
                        if (res?.snapshot) applySnapshot(res.snapshot as StudioSnapshot);
                        setConnResult(null);
                        notify("已退出当前站点登录");
                      }}
                    >
                      退出
                    </button>
                  </div>
                </div>
                {connResult && (
                  <div class="conn-badge ok tabular-num">
                    ✓ 连通正常 · 延迟 {connResult.latency_ms}ms · 可用余额{" "}
                    {connResult.currency === "USD" ? "$" : "¥"}
                    {connResult.available_balance.toFixed(2)} · 可用模型 {connResult.models_count} 个
                  </div>
                )}
                {connError && <div class="conn-badge err">✕ {connError}</div>}
              </div>
            )}
          </div>
        </div>
      )}

      {/* Doctor Diagnostics Modal */}
      {showDoctorModal && (
        <div class="modal-backdrop" onClick={() => setShowDoctorModal(false)}>
          <div class="modal-card modal-wide" onClick={(e) => e.stopPropagation()}>
            <div class="modal-title">
              <span>🩺 AVT Studio 全链路环境体检（avt_doctor）</span>
              <button class="btn-icon" onClick={() => setShowDoctorModal(false)}>✕</button>
            </div>

            {doctorReport ? (
              <>
                <div class="doctor-summary-bar">
                  <span class={`doc-pill ${doctorReport.overall_status}`}>
                    {doctorReport.overall_status === "healthy"
                      ? "✓ 全部核心引擎健康就绪"
                      : doctorReport.overall_status === "degraded"
                      ? "⚠ 可运行（含优化建议）"
                      : "✕ 发现阻塞项，请按提示修复"}
                  </span>
                  <span class="tabular-num" style={{ fontSize: "11px", color: "var(--text-muted)" }}>
                    通过 {doctorReport.passed} · 提醒 {doctorReport.warnings} · 失败 {doctorReport.failed}
                  </span>
                </div>

                <div class="doctor-list">
                  {doctorReport.checks.map((chk) => (
                    <div key={chk.id} class={`doctor-row ${chk.status}`}>
                      <span class={`doc-dot ${chk.status}`}>
                        {chk.status === "pass" ? "✓" : chk.status === "warn" ? "!" : "✕"}
                      </span>
                      <div style={{ flex: 1, minWidth: 0 }}>
                        <div class="doc-name">{chk.name}</div>
                        <div class="doc-detail">{chk.detail}</div>
                        {chk.fix_hint && <div class="doc-hint">修复建议：{chk.fix_hint}</div>}
                      </div>
                    </div>
                  ))}
                </div>
              </>
            ) : (
              <div style={{ padding: "24px", textAlign: "center", color: "var(--text-muted)" }}>
                ⏳ 正在执行 FFmpeg / 字体 / 磁盘 / 网关连通性体检...
              </div>
            )}

            <div style={{ display: "flex", justifyContent: "space-between", gap: "8px" }}>
              <button
                class="btn-icon"
                disabled={busyAction !== null}
                onClick={() => handleRunDoctor(true)}
              >
                🧹 一键清理残留 .tmp 文件
              </button>
              <div style={{ display: "flex", gap: "8px" }}>
                <button
                  class="btn-icon"
                  disabled={busyAction !== null}
                  onClick={() => handleRunDoctor(false)}
                >
                  ↻ 重新体检
                </button>
                <button class="btn-export" onClick={() => setShowDoctorModal(false)}>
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
            <div class="modal-title">
              <span>💰 全工程成本账本（Cost Ledger）</span>
              <button class="btn-icon" onClick={() => setShowLedgerModal(false)}>✕</button>
            </div>

            {ledger ? (
              <>
                <div class="ledger-kpis">
                  <div class="kpi-box">
                    <div class="kpi-label">累计真实扣费</div>
                    <div class="kpi-val tabular-num">
                      {ledger.currency_symbol}{ledger.total_charged.toFixed(2)}
                    </div>
                  </div>
                  <div class="kpi-box">
                    <div class="kpi-label">480p 样片试拍</div>
                    <div class="kpi-val tabular-num">
                      {ledger.currency_symbol}{ledger.draft_charged.toFixed(2)}
                    </div>
                  </div>
                  <div class="kpi-box">
                    <div class="kpi-label">1080p 成片直升</div>
                    <div class="kpi-val tabular-num">
                      {ledger.currency_symbol}{ledger.final_hd_charged.toFixed(2)}
                    </div>
                  </div>
                  <div class="kpi-box">
                    <div class="kpi-label">$0 动效/预演</div>
                    <div class="kpi-val tabular-num" style={{ color: "var(--accent-green)" }}>
                      {ledger.free_motion_renders + ledger.simulated_dry_runs} 次
                    </div>
                  </div>
                </div>

                <div class="ledger-table-wrap">
                  <table class="ledger-table">
                    <thead>
                      <tr>
                        <th>时间</th>
                        <th>镜头</th>
                        <th>模型 / 类型</th>
                        <th>规格</th>
                        <th style={{ textAlign: "right" }}>费用</th>
                      </tr>
                    </thead>
                    <tbody>
                      {ledger.entries.length === 0 ? (
                        <tr>
                          <td colSpan={5} style={{ textAlign: "center", color: "var(--text-muted)", padding: "18px" }}>
                            暂无调用记录。运行 $0 预演或镜头拍摄后自动记账。
                          </td>
                        </tr>
                      ) : (
                        [...ledger.entries].reverse().map((row) => (
                          <tr key={row.entry_id}>
                            <td class="tabular-num">{row.timestamp.slice(11, 19)}</td>
                            <td>{row.shot_id ? `${row.shot_id}${row.take_number ? ` #${row.take_number}` : ""}` : "工程级"}</td>
                            <td>
                              {row.model}
                              {row.simulated && <span class="mini-tag purple" style={{ marginLeft: "4px" }}>模拟</span>}
                              {row.is_draft && <span class="mini-tag orange" style={{ marginLeft: "4px" }}>样片</span>}
                            </td>
                            <td>{row.resolution || "-"}</td>
                            <td class="tabular-num" style={{ textAlign: "right", fontWeight: 700 }}>
                              {row.amount === 0 ? "¥0.00" : `${ledger.currency_symbol}${row.amount.toFixed(2)}`}
                            </td>
                          </tr>
                        ))
                      )}
                    </tbody>
                  </table>
                </div>
              </>
            ) : (
              <div style={{ padding: "20px", textAlign: "center", color: "var(--text-muted)" }}>
                请先打开或创建一个视频工程以查看成本账本。
              </div>
            )}
          </div>
        </div>
      )}

      {/* Budget Guardrails Modal */}
      {showGuardModal && (
        <div class="modal-backdrop" onClick={() => setShowGuardModal(false)}>
          <div class="modal-card" onClick={(e) => e.stopPropagation()}>
            <div class="modal-title">
              <span>🛡️ 预算护栏与防超支门禁</span>
              <button class="btn-icon" onClick={() => setShowGuardModal(false)}>✕</button>
            </div>
            <div class="dim-block">
              <label class="dim-label">
                <span>账户保底余额水位 ({currencySymbol})</span>
                <span class="dim-sub">低于水位自动暂停批量任务</span>
              </label>
              <input
                type="number"
                class="text-input"
                value={floorInput}
                onInput={(e) => setFloorInput((e.currentTarget as HTMLInputElement).value)}
              />
            </div>
            <div class="dim-block">
              <label class="dim-label">
                <span>默认单工程最高预算上限 ({currencySymbol})</span>
                <span class="dim-sub">含已结算 + 在途冻结</span>
              </label>
              <input
                type="number"
                class="text-input"
                value={budgetInput}
                onInput={(e) => setBudgetInput((e.currentTarget as HTMLInputElement).value)}
              />
            </div>
            <label class="lock-row">
              <span>🚦 多章节长课强制先跑第 1 章试拍确认门禁</span>
              <input
                type="checkbox"
                checked={pilotGateInput}
                onChange={(e) => setPilotGateInput((e.currentTarget as HTMLInputElement).checked)}
              />
            </label>
            <div style={{ display: "flex", justifyContent: "flex-end", gap: "8px" }}>
              <button class="btn-icon" onClick={() => setShowGuardModal(false)}>取消</button>
              <button class="btn-export" onClick={handleSaveGuardrails}>
                ✓ 保存护栏规则
              </button>
            </div>
          </div>
        </div>
      )}

      {toast && <div class={`toast-banner ${toast.tone}`}>{toast.msg}</div>}
    </div>
  );
}

const mount = document.getElementById("root");
if (mount) {
  render(<StudioApp />, mount);
}
