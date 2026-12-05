import { render } from "preact";
import { useCallback, useEffect, useMemo, useRef, useState } from "preact/hooks";
import { App } from "@modelcontextprotocol/ext-apps";
import { AssetVault } from "./components/AssetVault";
import { PromptInspector } from "./components/PromptInspector";
import { StageMonitor } from "./components/StageMonitor";
import { StoryboardDeck } from "./components/StoryboardDeck";
import type {
  BrowserAuthSession,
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

function StudioApp() {
  const appRef = useRef<App | null>(null);
  const [connected, setConnected] = useState(false);
  const [snapshot, setSnapshot] = useState<StudioSnapshot | null>(null);
  const [selectedShotId, setSelectedShotId] = useState<string | null>(null);
  const [theme, setTheme] = useState<ThemeMode>("dark");
  const [compactTab, setCompactTab] = useState<"stage" | "inspector" | "vault">("stage");
  const [busyAction, setBusyAction] = useState<string | null>(null);
  const [toast, setToast] = useState<string | null>(null);

  // Modals
  const [showAuthModal, setShowAuthModal] = useState(false);
  const [showGuardModal, setShowGuardModal] = useState(false);
  const [apiKeyInput, setApiKeyInput] = useState("");
  const [stationChoice, setStationChoice] = useState<StationId>("cn");
  const [authSession, setAuthSession] = useState<BrowserAuthSession | null>(null);

  // Guardrail form fields
  const [floorInput, setFloorInput] = useState("20");
  const [budgetInput, setBudgetInput] = useState("50");
  const [pilotGateInput, setPilotGateInput] = useState(true);

  const notify = useCallback((msg: string) => {
    setToast(msg);
    setTimeout(() => {
      setToast((cur) => (cur === msg ? null : cur));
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

  const callTool = useCallback(
    async (name: string, args: Record<string, unknown> = {}) => {
      const app = appRef.current;
      if (!app) {
        throw new Error("MCP App host is not connected.");
      }
      const res = await app.callServerTool({ name, arguments: args });
      const data = parseToolPayload(res);
      if (data && data.ok === false && data.error) {
        throw new Error(String(data.error));
      }
      return data;
    },
    []
  );

  const refreshStudio = useCallback(
    async (fetchRemote = true, projectId?: string) => {
      try {
        const data = await callTool("app_refresh_studio", {
          fetch_remote: fetchRemote,
          ...(projectId ? { project_id: projectId } : {}),
        });
        if (data?.snapshot) {
          applySnapshot(data.snapshot as StudioSnapshot);
        }
      } catch (err) {
        notify(`刷新失败：${err instanceof Error ? err.message : String(err)}`);
      }
    },
    [callTool, applySnapshot, notify]
  );

  // Connect to Antigravity MCP App host via @modelcontextprotocol/ext-apps
  useEffect(() => {
    const app = new App({ name: "Antigravity Video Studio", version: "0.1.0" });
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
      });
  }, [applySnapshot, refreshStudio]);

  // Background polling while any shot is submitting/running (keeps video & cursor untouched via Preact VDOM)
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
            notify("一键网页授权成功，API Key 已 0600 本地加密保存！");
          } else if (nextSess.status === "expired" || nextSess.status === "error") {
            notify(`授权会话结束：${nextSess.error || nextSess.status}`);
          }
        }
      } catch {
        // ignore transient poll errors
      }
    }, 1500);
    return () => window.clearInterval(id);
  }, [authSession, callTool, applySnapshot, notify]);

  const project = snapshot?.active_project || null;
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
    (snapshot?.auth?.currency === "USD"
      ? snapshot.guardrails.default_project_budget_usd
      : snapshot?.guardrails?.default_project_budget_cny) ||
    20;

  const spentAmount = project?.charged_amount || 0;
  const budgetPct = Math.min(100, Math.round((spentAmount / Math.max(0.01, budgetLimit)) * 100));

  // Action Handlers
  const handleSaveApiKey = async () => {
    if (!apiKeyInput.trim()) return;
    setBusyAction("auth");
    try {
      const res = await callTool("app_save_api_key", {
        api_key: apiKeyInput.trim(),
      });
      if (res?.snapshot) applySnapshot(res.snapshot as StudioSnapshot);
      setApiKeyInput("");
      setShowAuthModal(false);
      notify("API Key 已安全保存（0600 权限），双站路由已自动生效！");
    } catch (err) {
      notify(`保存失败：${err instanceof Error ? err.message : String(err)}`);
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
        notify("已打开浏览器授权页，完成确认后将自动回调连接...");
      }
    } catch (err) {
      notify(`启动授权失败：${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setBusyAction(null);
    }
  };

  const handleSwitchStation = async (sid: StationId) => {
    setStationChoice(sid);
    setBusyAction("station");
    try {
      const res = await callTool("app_switch_station", { station: sid });
      if (res?.snapshot) applySnapshot(res.snapshot as StudioSnapshot);
      notify(`已切换至 ${sid === "cn" ? "国内站 cn.aitoken.tools (CNY)" : "国际站 aitoken.tools (USD)"}`);
    } catch (err) {
      notify(`切换失败：${err instanceof Error ? err.message : String(err)}`);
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
      notify("费用护栏规则已更新！");
    } catch (err) {
      notify(`更新失败：${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setBusyAction(null);
    }
  };

  const handleSelectTemplate = async (templateId: string) => {
    setBusyAction(`tpl:${templateId}`);
    try {
      const res = await callTool("app_select_project", { template_id: templateId });
      if (res?.snapshot) applySnapshot(res.snapshot as StudioSnapshot);
      notify("已载入赛道模板分镜骨架！");
    } catch (err) {
      notify(`载入模板失败：${err instanceof Error ? err.message : String(err)}`);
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
      notify("已保存五维提示词与联动字幕！");
    } catch (err) {
      notify(`保存失败：${err instanceof Error ? err.message : String(err)}`);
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
      notify("局部重拍完成，已作为新 Take 保留全部历史版本！");
    } catch (err) {
      notify(`重拍失败：${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setBusyAction(null);
    }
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
      notify("480p 样片已通过原种子无损直升 1080p 成片！");
    } catch (err) {
      notify(`升级失败：${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setBusyAction(null);
    }
  };

  const handleSelectTake = async (shotId: string, takeNumber: number) => {
    try {
      const res = await callTool("app_select_take", {
        project_id: project?.project_id,
        shot_id: shotId,
        take_number: takeNumber,
      });
      if (res?.project && snapshot) {
        setSnapshot({ ...snapshot, active_project: res.project as StudioSnapshot["active_project"] });
      }
      notify(`已切换镜头当前选用为 Take #${takeNumber}`);
    } catch (err) {
      notify(`切换失败：${err instanceof Error ? err.message : String(err)}`);
    }
  };

  const handleCompose = async () => {
    if (!project) return;
    setBusyAction("compose");
    try {
      const res = await callTool("app_compose_project", {
        project_id: project.project_id,
        burn_subtitles: true,
        export_chapter_packs: true,
      });
      if (res?.project && snapshot) {
        setSnapshot({ ...snapshot, active_project: res.project as StudioSnapshot["active_project"] });
      }
      notify("FFmpeg 母带合成完成！含字幕成片、纯净母片+.srt与分章节包已就绪。");
    } catch (err) {
      notify(`合成失败：${err instanceof Error ? err.message : String(err)}`);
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
      notify(`已将镜头 #${String(shot.index).padStart(2, "0")} 上下文挂载回对话，直接发消息让 AI 精修吧！`);
    } catch {
      await navigator.clipboard?.writeText(contextText).catch(() => {});
      notify("已复制镜头上下文到剪贴板，可直接在对话中粘贴让 AI 局部改镜。");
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
    notify("已在 Finder 中高亮定位文件！");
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
      notify(`已另存至桌面：${filename}`);
    }
  };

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
                {project.title} · 共 {project.chapters.length} 章 {totalShots} 镜 ({Math.floor(totalDuration / 60)}:{String(totalDuration % 60).padStart(2, "0")})
              </span>
            </div>
          )}
        </div>

        <div class="top-right">
          <button
            class={`station-pill ${snapshot?.auth?.authenticated ? "" : "offline"}`}
            onClick={() => setShowAuthModal(true)}
            title="点击切换国内站/国际站或配置 API Key"
          >
            <span class={`dot-live ${snapshot?.auth?.authenticated ? "" : "offline"}`} />
            <span>
              {snapshot?.auth?.authenticated
                ? snapshot.auth.station_label
                : "未连接 · 点击配置 API Key"}
            </span>
          </button>

          <button
            class="wallet-bar"
            onClick={() => setShowGuardModal(true)}
            title="点击设置余额保底水位与单工程预算护栏"
          >
            <span>
              可用{" "}
              <span class="wallet-val">
                {snapshot?.quota
                  ? `${currencySymbol}${snapshot.quota.available_balance.toFixed(2)}`
                  : "--"}
              </span>
            </span>
            <span style={{ opacity: 0.35 }}>|</span>
            <div class="budget-mini">
              <span>
                本片 {currencySymbol}
                {spentAmount.toFixed(2)} / {currencySymbol}
                {budgetLimit}
              </span>
              <div class="budget-track">
                <div class="budget-fill" style={{ width: `${budgetPct}%` }} />
              </div>
            </div>
          </button>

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
              : "🎞️ 一键导出成片 (.MP4 + .SRT)"}
          </button>
        </div>
      </header>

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
          mediaBaseUrl={mediaBaseUrl}
          busyAction={busyAction}
          onUploadedAnchor={handleUploadedAnchor}
          onSelectTemplate={handleSelectTemplate}
          onRefresh={() => refreshStudio(false, project?.project_id)}
          onRevealPath={handleRevealPath}
          onSaveCopy={handleSaveCopy}
          onCompose={handleCompose}
          onNotify={notify}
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
              />
              <StoryboardDeck
                project={project}
                selectedShotId={selectedShot?.shot_id || null}
                currencySymbol={currencySymbol}
                onSelectShot={setSelectedShotId}
                onSelectTake={handleSelectTake}
              />
            </>
          ) : (
            <div class="empty-stage-gallery">
              <div style={{ fontSize: "34px" }}>🎬</div>
              <h2 style={{ fontSize: "18px", fontWeight: 800 }}>
                欢迎进入 Antigravity Video Studio
              </h2>
              <p style={{ color: "var(--text-muted)", maxWidth: "520px", fontSize: "12.5px" }}>
                选一个成熟的三赛道开箱骨架即刻开拍，或在左侧聊天框直接告诉导演你想做什么视频（教育讲解、商品带货、游戏 CG 或 45 分钟多章节精品网课）。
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
            busyAction={busyAction}
            onSaveShot={handleSaveShot}
            onRerollShot={handleRerollShot}
            onAttachToChat={handleAttachToChat}
          />
        ) : (
          <aside class="col-right">
            <div class="insp-title">🎯 五维提示词与音画字精修台</div>
            <div class="dim-block" style={{ marginTop: "8px" }}>
              <div class="dim-label">零抽卡三原则</div>
              <div style={{ fontSize: "11.5px", color: "var(--text-muted)", lineHeight: 1.6 }}>
                1. 先锁定定妆图 / 商品实物图锚点（SHA256 跨镜复用）<br />
                2. 商业/CG 先跑 480p 样片确认，满意后原种子无损直升 1080p<br />
                3. 公式推导与卖点价格用 60fps 纯代码动效卡，零费用、零错别字
              </div>
            </div>
          </aside>
        )}
      </div>

      {/* Dual-Station Auth Modal */}
      {showAuthModal && (
        <div class="modal-backdrop" onClick={() => setShowAuthModal(false)}>
          <div class="modal-card" onClick={(e) => e.stopPropagation()}>
            <div class="modal-title">
              <span>🔐 双站连接与私密鉴权</span>
              <button class="btn-icon" onClick={() => setShowAuthModal(false)}>✕</button>
            </div>

            <div class="seg-tabs" style={{ gridTemplateColumns: "1fr 1fr" }}>
              <button
                class={`seg-tab ${stationChoice === "cn" ? "active" : ""}`}
                onClick={() => handleSwitchStation("cn")}
              >
                🇨🇳 国内站 cn.aitoken.tools (CNY ¥)
              </button>
              <button
                class={`seg-tab ${stationChoice === "global" ? "active" : ""}`}
                onClick={() => handleSwitchStation("global")}
              >
                🌐 国际站 aitoken.tools (USD $)
              </button>
            </div>

            <div class="dim-block">
              <div class="dim-label">通道一：私密粘贴 API Key（自动识别 sk-cn- / sk-）</div>
              <input
                type="password"
                class="text-input"
                placeholder="粘贴 sk-cn-... 或 sk-...（仅本地 0600 存储，绝不暴露给大模型）"
                value={apiKeyInput}
                onInput={(e) => setApiKeyInput((e.currentTarget as HTMLInputElement).value)}
              />
              <button
                class="btn-export"
                disabled={!apiKeyInput.trim() || busyAction !== null}
                onClick={handleSaveApiKey}
              >
                🔒 私密保存并连接
              </button>
            </div>

            <div class="dim-block">
              <div class="dim-label">通道二：浏览器一键登录授权（127.0.0.1 临时回调）</div>
              <div style={{ fontSize: "11px", color: "var(--text-muted)" }}>
                自动开启一次性随机 State 防伪回调监听，在官网点击确认后自动落盘专用 Key。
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
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", fontSize: "11px" }}>
                <span style={{ color: "var(--accent-green)" }}>
                  当前已连接：{snapshot.auth.key_masked}
                </span>
                <button
                  class="link-btn"
                  style={{ color: "#f87171" }}
                  onClick={async () => {
                    const res = await callTool("app_logout", { station: stationChoice });
                    if (res?.snapshot) applySnapshot(res.snapshot as StudioSnapshot);
                    notify("已退出当前站点登录");
                  }}
                >
                  退出登录
                </button>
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

      {toast && <div class="toast-banner">{toast}</div>}
    </div>
  );
}

const mount = document.getElementById("root");
if (mount) {
  render(<StudioApp />, mount);
}
