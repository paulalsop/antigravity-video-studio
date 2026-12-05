import { useState } from "preact/hooks";
import type { Chapter, Shot, StoryboardValidation, VideoProject } from "../types";

interface StoryboardDeckProps {
  project: VideoProject;
  selectedShotId: string | null;
  currencySymbol: string;
  validation?: StoryboardValidation | null;
  busyAction: string | null;
  onSelectShot: (shotId: string) => void;
  onSelectTake: (shotId: string, takeNumber: number) => void;
  onToggleTakeStar: (shotId: string, takeNumber: number) => Promise<void>;
  onMoveShot: (shotId: string, direction: "up" | "down") => Promise<void>;
  onReorderChapterShots: (chapterId: string, orderedShotIds: string[]) => Promise<void>;
  onChainLastFrame: (shotId: string) => Promise<void>;
  onQuickReroll: (shotId: string) => Promise<void>;
}

function statusBadge(shot: Shot): { text: string; color: string } {
  const active = shot.takes?.[shot.active_take_index];
  if (shot.status === "running" || shot.status === "submitting") {
    return { text: `↻ 生成中 ${shot.progress || 20}%`, color: "#38bdf8" };
  }
  if (shot.status === "paused_budget") {
    return { text: "⚠ 护栏暂停", color: "#f59e0b" };
  }
  if (shot.status === "cancelled") {
    return { text: "⏹ 已取消", color: "#94a3b8" };
  }
  if (shot.status === "failed") {
    return { text: "✕ 失败重试", color: "#f87171" };
  }
  if (shot.status === "succeeded") {
    if (shot.kind === "motion_card") return { text: "✓ 60fps直出", color: "#34d399" };
    if (active?.is_draft) return { text: "★ 待升1080p", color: "#fde047" };
    return { text: "✓ 已完成", color: "#34d399" };
  }
  return { text: "○ 待拍摄", color: "#94a3b8" };
}

export function StoryboardDeck({
  project,
  selectedShotId,
  currencySymbol,
  validation,
  busyAction,
  onSelectShot,
  onSelectTake,
  onToggleTakeStar,
  onMoveShot,
  onReorderChapterShots,
  onChainLastFrame,
  onQuickReroll,
}: StoryboardDeckProps) {
  const [activeChapterId, setActiveChapterId] = useState<string>(
    project.chapters[0]?.chapter_id || ""
  );
  const [dragShotId, setDragShotId] = useState<string | null>(null);
  const [dragOverShotId, setDragOverShotId] = useState<string | null>(null);
  const [compareOpen, setCompareOpen] = useState(false);
  const [showValidationDetail, setShowValidationDetail] = useState(false);

  const currentChapter: Chapter | undefined =
    project.chapters.find((c) => c.chapter_id === activeChapterId) || project.chapters[0];

  const allShots = project.chapters.flatMap((c) => c.shots);
  const selectedShot =
    currentChapter?.shots.find((s) => s.shot_id === selectedShotId) ||
    allShots.find((s) => s.shot_id === selectedShotId) ||
    null;

  const handleDropOnShot = (targetShotId: string) => {
    if (!currentChapter || !dragShotId || dragShotId === targetShotId) {
      setDragShotId(null);
      setDragOverShotId(null);
      return;
    }
    const ids = currentChapter.shots.map((s) => s.shot_id);
    const fromIdx = ids.indexOf(dragShotId);
    const toIdx = ids.indexOf(targetShotId);
    if (fromIdx >= 0 && toIdx >= 0) {
      const next = [...ids];
      const [moved] = next.splice(fromIdx, 1);
      next.splice(toIdx, 0, moved);
      onReorderChapterShots(currentChapter.chapter_id, next);
    }
    setDragShotId(null);
    setDragOverShotId(null);
  };

  const blockingCount = validation?.blocking_errors?.length || 0;
  const warningCount = validation?.warnings?.length || 0;

  return (
    <section class="storyboard-panel">
      <div class="chapter-bar">
        <div class="chapter-tabs">
          {project.chapters.map((ch) => {
            const totalSec = Math.round(ch.shots.reduce((acc, s) => acc + (s.duration || 0), 0));
            const isActive = currentChapter?.chapter_id === ch.chapter_id;
            return (
              <button
                key={ch.chapter_id}
                class={`chap-pill ${isActive ? "active" : ""}`}
                onClick={() => {
                  setActiveChapterId(ch.chapter_id);
                  if (ch.shots[0]) onSelectShot(ch.shots[0].shot_id);
                }}
              >
                {ch.title} ({ch.shots.length} 镜 · {totalSec}s)
              </button>
            );
          })}
        </div>

        <div style={{ display: "flex", alignItems: "center", gap: "8px", flexWrap: "wrap" }}>
          {validation && (
            <button
              class={`val-pill ${blockingCount > 0 ? "err" : warningCount > 0 ? "warn" : "ok"}`}
              onClick={() => setShowValidationDetail((v) => !v)}
              title="开拍前自动校验器：检查时长、画幅、参考音频视觉约束与预算护栏"
            >
              {blockingCount > 0
                ? `✕ ${blockingCount} 项阻塞错误`
                : warningCount > 0
                ? `⚠ ${warningCount} 项预检提示`
                : "✓ 分镜预检通过"}
            </button>
          )}
          <span style={{ fontSize: "10.5px", color: "var(--text-muted)" }}>
            拖拽或 ↑↓ 重排 · 全部 Takes 留存
          </span>
        </div>
      </div>

      {/* Expandable Pre-flight Validation Panel */}
      {showValidationDetail && validation && (blockingCount > 0 || warningCount > 0) && (
        <div class="validation-drawer">
          {validation.blocking_errors.map((err, i) => (
            <div key={`be-${i}`} class="val-row err">
              <strong>[阻塞 · {err.shot_id || "全工程"}]</strong> {err.message} — <em>{err.fix_hint}</em>
            </div>
          ))}
          {validation.warnings.map((w, i) => (
            <div key={`w-${i}`} class="val-row warn">
              <strong>[提示 · {w.shot_id || "全工程"}]</strong> {w.message} — <em>{w.fix_hint}</em>
            </div>
          ))}
        </div>
      )}

      <div class="shot-grid">
        {(currentChapter?.shots || []).map((shot, idxInChap) => {
          const isSelected = shot.shot_id === selectedShotId;
          const activeTake =
            shot.takes?.[shot.active_take_index] || shot.takes?.[shot.takes.length - 1] || null;
          const st = statusBadge(shot);
          const isDraft = Boolean(activeTake?.is_draft ?? shot.draft);
          const kindLabel =
            shot.kind === "motion_card" ? "代码板书" : isDraft ? "AI样片" : "AI视频";
          const globalIdx = allShots.findIndex((s) => s.shot_id === shot.shot_id);
          const hasNextShot = globalIdx >= 0 && globalIdx < allShots.length - 1;
          const canChainTail = hasNextShot && Boolean(activeTake?.local_video_path || activeTake?.local_last_frame_path || activeTake?.poster_url);

          return (
            <div
              key={shot.shot_id}
              draggable
              onDragStart={() => setDragShotId(shot.shot_id)}
              onDragOver={(e) => {
                e.preventDefault();
                if (dragOverShotId !== shot.shot_id) setDragOverShotId(shot.shot_id);
              }}
              onDragLeave={() => {
                if (dragOverShotId === shot.shot_id) setDragOverShotId(null);
              }}
              onDrop={(e) => {
                e.preventDefault();
                handleDropOnShot(shot.shot_id);
              }}
              onDragEnd={() => {
                setDragShotId(null);
                setDragOverShotId(null);
              }}
              class={`shot-card ${isSelected ? "selected" : ""} ${dragOverShotId === shot.shot_id ? "drag-target" : ""}`}
              onClick={() => onSelectShot(shot.shot_id)}
            >
              <div
                class="shot-preview"
                onMouseEnter={(e) => {
                  const v = e.currentTarget.querySelector("video");
                  if (v) v.play().catch(() => {});
                }}
                onMouseLeave={(e) => {
                  const v = e.currentTarget.querySelector("video");
                  if (v) {
                    v.pause();
                    v.currentTime = 0;
                  }
                }}
              >
                {activeTake?.media_url ? (
                  <video src={activeTake.media_url} muted loop playsInline preload="metadata" />
                ) : activeTake?.poster_url ? (
                  <img src={activeTake.poster_url} alt={shot.title} class="shot-poster-thumb" />
                ) : null}
                <div class="shot-top-row">
                  <span class="shot-num">#{String(shot.index).padStart(2, "0")}</span>
                  <div style={{ display: "flex", gap: "3px", alignItems: "center" }}>
                    {shot.chain_from_previous_last_frame && (
                      <span class="shot-chain-tag" title="自动承接上一镜尾帧">🔗</span>
                    )}
                    <span class={shot.kind === "motion_card" ? "shot-kind-code" : "shot-kind-ai"}>
                      {kindLabel}
                    </span>
                  </div>
                </div>
                <div class="shot-bottom-row">
                  <span>
                    {Math.round(shot.duration)}s ·{" "}
                    {activeTake?.resolution || (shot.kind === "motion_card" ? "60fps" : shot.resolution)}
                  </span>
                  <span style={{ color: st.color }}>{st.text}</span>
                </div>
              </div>

              <div class="shot-desc" title={shot.action_prompt || shot.title}>
                {shot.title}
                {shot.dialogue ? `：${shot.dialogue}` : ""}
              </div>

              {/* Compact Reorder + Quick Action Bar */}
              <div class="shot-quick-bar" onClick={(e) => e.stopPropagation()}>
                <div style={{ display: "flex", gap: "3px" }}>
                  <button
                    class="micro-btn"
                    disabled={idxInChap === 0 || busyAction !== null}
                    onClick={() => onMoveShot(shot.shot_id, "up")}
                    title="前移镜头"
                  >
                    ↑
                  </button>
                  <button
                    class="micro-btn"
                    disabled={idxInChap >= (currentChapter?.shots.length || 1) - 1 || busyAction !== null}
                    onClick={() => onMoveShot(shot.shot_id, "down")}
                    title="后移镜头"
                  >
                    ↓
                  </button>
                </div>
                <div style={{ display: "flex", gap: "4px" }}>
                  {canChainTail && (
                    <button
                      class="micro-btn"
                      disabled={busyAction !== null}
                      onClick={() => onChainLastFrame(shot.shot_id)}
                      title="提取本镜尾帧并绑定为下一镜首帧续接"
                    >
                      🔗 续镜
                    </button>
                  )}
                  <button
                    class="micro-btn accent"
                    disabled={busyAction !== null}
                    onClick={() => onQuickReroll(shot.shot_id)}
                    title="保留旧版并重生成新 Take"
                  >
                    {shot.status === "failed" ? "↻ 重试" : "🔄 重拍"}
                  </button>
                </div>
              </div>

              <div class="shot-foot">
                <span style={{ color: isSelected ? "var(--accent-orange)" : "var(--text-muted)" }}>
                  {shot.kind === "motion_card"
                    ? "零误差公式/字卡"
                    : shot.takes.length > 0
                    ? `Take ${activeTake?.take_number || 1}/${shot.takes.length}${activeTake?.starred ? " ★" : ""}`
                    : "尚未抽卡"}
                </span>
                <span
                  class="tabular-num"
                  style={{
                    color: shot.kind === "motion_card" ? "var(--accent-green)" : "var(--wallet-val)",
                    fontWeight: 600,
                  }}
                >
                  {shot.kind === "motion_card"
                    ? `${currencySymbol}0.00 免费`
                    : activeTake
                    ? `${currencySymbol}${activeTake.charged_amount.toFixed(2)}`
                    : shot.reserved_amount
                    ? `冻结 ${currencySymbol}${shot.reserved_amount.toFixed(2)}`
                    : "待计费"}
                </span>
              </div>
            </div>
          );
        })}
      </div>

      {/* Takes Multi-Version History & Comparison Drawer */}
      {selectedShot && selectedShot.takes.length > 0 && (
        <div class="takes-drawer">
          <div class="takes-header">
            <span style={{ fontSize: "10.5px", fontWeight: 700, color: "var(--text-muted)" }}>
              🎞️ 镜头 #{String(selectedShot.index).padStart(2, "0")} 抽卡历史 Takes ({selectedShot.takes.length} 版)：
            </span>
            {selectedShot.takes.length >= 2 && (
              <button
                class={`micro-btn ${compareOpen ? "accent" : ""}`}
                onClick={() => setCompareOpen((v) => !v)}
              >
                {compareOpen ? "收起版本对比" : "⇄ 历史 Take 并排对比"}
              </button>
            )}
          </div>

          <div class="takes-chips-row">
            {selectedShot.takes.map((tk, idx) => {
              const isCur = idx === selectedShot.active_take_index;
              return (
                <div key={tk.take_number} class={`take-chip ${isCur ? "active" : ""}`}>
                  <button
                    class="take-chip-main"
                    onClick={() => onSelectTake(selectedShot.shot_id, tk.take_number)}
                    title="一键切换当前选用的 Take（绝不删除其他版本）"
                  >
                    <span>{isCur ? "●" : "○"} Take {tk.take_number}</span>
                    <span style={{ opacity: 0.78 }}>
                      {tk.is_draft ? "480p样片" : tk.resolution || "1080p"}
                    </span>
                    <span class="tabular-num">
                      {tk.charged_amount > 0 ? `${currencySymbol}${tk.charged_amount.toFixed(2)}` : "免费"}
                    </span>
                  </button>
                  <button
                    class={`star-btn ${tk.starred ? "starred" : ""}`}
                    onClick={() => onToggleTakeStar(selectedShot.shot_id, tk.take_number)}
                    title={tk.starred ? "取消星标锁定" : "星标锁定此 Take 为首选版本"}
                  >
                    {tk.starred ? "★" : "☆"}
                  </button>
                </div>
              );
            })}
          </div>

          {/* Side-by-Side Take Version Comparison Strip */}
          {compareOpen && selectedShot.takes.length >= 2 && (
            <div class="takes-compare-grid">
              {selectedShot.takes.slice(-2).map((tk) => {
                const isCur = selectedShot.takes[selectedShot.active_take_index]?.take_number === tk.take_number;
                return (
                  <div key={tk.take_number} class={`compare-card ${isCur ? "active" : ""}`}>
                    <div class="compare-head">
                      <strong>
                        Take #{tk.take_number} · {tk.is_draft ? "480p 样片" : tk.resolution || "1080p"}
                        {tk.starred ? " ★" : ""}
                      </strong>
                      <span class="tabular-num">
                        {currencySymbol}{tk.charged_amount.toFixed(2)}
                      </span>
                    </div>
                    <div class="compare-media">
                      {tk.media_url ? (
                        <video src={tk.media_url} muted controls playsInline preload="metadata" />
                      ) : tk.poster_url ? (
                        <img src={tk.poster_url} alt={`Take ${tk.take_number}`} />
                      ) : (
                        <div class="compare-empty">无预览画面</div>
                      )}
                    </div>
                    {tk.prompt_used && (
                      <div class="compare-prompt" title={tk.prompt_used}>
                        {tk.prompt_used}
                      </div>
                    )}
                    <button
                      class={`micro-btn ${isCur ? "accent" : ""}`}
                      onClick={() => onSelectTake(selectedShot.shot_id, tk.take_number)}
                    >
                      {isCur ? "✓ 当前采用中" : `采用 Take #${tk.take_number}`}
                    </button>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}
    </section>
  );
}
