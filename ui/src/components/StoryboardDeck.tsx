import { Fragment } from "preact";
import { useState } from "preact/hooks";
import type { Chapter, Shot, StoryboardValidation, VideoProject } from "../types";
import {
  IconCheck,
  IconChevronLeft,
  IconChevronRight,
  IconClose,
  IconColumns,
  IconFilm,
  IconLink,
  IconRotateCcw,
  IconStar,
} from "./Icons";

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

function formatDurationMMSS(totalSec: number): string {
  const s = Math.max(0, Math.round(totalSec));
  const m = Math.floor(s / 60);
  const rem = s % 60;
  return `${String(m).padStart(2, "0")}:${String(rem).padStart(2, "0")}`;
}

function shotStatusDot(shot: Shot): "ok" | "warn" | "err" | "accent" | "" {
  if (shot.status === "running" || shot.status === "submitting") return "accent";
  if (shot.status === "failed") return "err";
  if (shot.status === "paused_budget") return "warn";
  if (shot.status === "succeeded") return "ok";
  return "";
}

function clipBadgeLabel(shot: Shot): string {
  if (shot.status === "running" || shot.status === "submitting") return `${shot.progress || 20}%`;
  if (shot.status === "failed") return "失败";
  if (shot.kind === "motion_card") return "板书";
  const active = shot.takes?.[shot.active_take_index] || shot.takes?.[shot.takes.length - 1];
  if (!active) return "待拍";
  return active.is_draft ? "样片" : "成片";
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

  const chapterTotalSec = (currentChapter?.shots || []).reduce((acc, s) => acc + (s.duration || 0), 0);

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
  const shotsInChapter = currentChapter?.shots || [];

  return (
    <section class="timeline-pane">
      {/* Track Ruler Header */}
      <div class="timeline-ruler">
        <div class="ruler-left">
          {project.chapters.map((ch) => {
            const isActive = currentChapter?.chapter_id === ch.chapter_id;
            return (
              <button
                key={ch.chapter_id}
                class={`chapter-tab ${isActive ? "active" : ""}`}
                onClick={() => {
                  setActiveChapterId(ch.chapter_id);
                  if (ch.shots[0]) onSelectShot(ch.shots[0].shot_id);
                }}
              >
                {ch.title}
              </button>
            );
          })}

          {validation && (
            <button
              class="val-status-btn"
              onClick={() => setShowValidationDetail((v) => !v)}
              title="分镜预检状态"
            >
              <span class={`dot ${blockingCount > 0 ? "err" : warningCount > 0 ? "warn" : "ok"}`} />
              <span>
                {blockingCount > 0
                  ? `${blockingCount} 项错误`
                  : warningCount > 0
                  ? `${warningCount} 项提醒`
                  : "分镜就绪"}
              </span>
            </button>
          )}
        </div>

        <div class="ruler-right">
          <span class="total-tc mono" title="当前章节总时长">
            {formatDurationMMSS(chapterTotalSec)}
          </span>
          {selectedShot && selectedShot.takes.length >= 2 && (
            <button class="btn-ghost" onClick={() => setCompareOpen(true)}>
              <IconColumns size={13} />
              <span>并排对比 Takes</span>
            </button>
          )}
        </div>
      </div>

      {/* Expandable Validation Details (only when issues exist & expanded) */}
      {showValidationDetail && validation && (blockingCount > 0 || warningCount > 0) && (
        <div class="validation-drawer">
          {validation.blocking_errors.map((err, i) => (
            <div key={`be-${i}`} class="val-row">
              <span class="dot err" />
              <strong>{err.shot_id || "工程"}</strong>
              <span>{err.message}</span>
            </div>
          ))}
          {validation.warnings.map((w, i) => (
            <div key={`w-${i}`} class="val-row">
              <span class="dot warn" />
              <strong>{w.shot_id || "工程"}</strong>
              <span>{w.message}</span>
            </div>
          ))}
        </div>
      )}

      {/* Horizontal NLE Filmstrip Track */}
      <div class="filmstrip-track">
        {shotsInChapter.map((shot, idxInChap) => {
          const isSelected = shot.shot_id === selectedShotId;
          const activeTake =
            shot.takes?.[shot.active_take_index] || shot.takes?.[shot.takes.length - 1] || null;
          const globalIdx = allShots.findIndex((s) => s.shot_id === shot.shot_id);
          const hasNextShot = globalIdx >= 0 && globalIdx < allShots.length - 1;
          const canChainTail =
            hasNextShot &&
            Boolean(activeTake?.local_video_path || activeTake?.local_last_frame_path || activeTake?.poster_url);
          const nextClipInChap = shotsInChapter[idxInChap + 1];
          const isChainedToNext = Boolean(nextClipInChap?.chain_from_previous_last_frame);
          // Duration-proportional width weight (clamped so every clip stays legible)
          const durWeight = Math.max(0.85, Math.min(1.45, (shot.duration || 8) / 10));
          const shotCodeStr = `S${String(shot.index).padStart(2, "0")}`;

          return (
            <Fragment key={shot.shot_id}>
              <div
                draggable
                style={{ flex: `${durWeight} 1 ${Math.round(156 * durWeight)}px` }}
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
                class={`film-clip ${isSelected ? "selected" : ""} ${
                  dragOverShotId === shot.shot_id ? "drag-target" : ""
                }`}
                onClick={() => onSelectShot(shot.shot_id)}
              >
                <div
                  class="clip-thumb"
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
                    <img src={activeTake.poster_url} alt={shot.title} />
                  ) : (
                    <div class="clip-thumb-empty">
                      <IconFilm size={20} strokeWidth={1.2} />
                    </div>
                  )}

                  {/* Hover / Selected Floating Micro-Toolbar */}
                  <div class="clip-hover-tools" onClick={(e) => e.stopPropagation()}>
                    <button
                      class="clip-tool-btn"
                      disabled={idxInChap === 0 || busyAction !== null}
                      onClick={() => onMoveShot(shot.shot_id, "up")}
                      title="左移镜头"
                    >
                      <IconChevronLeft size={12} />
                    </button>
                    <button
                      class="clip-tool-btn"
                      disabled={idxInChap >= shotsInChapter.length - 1 || busyAction !== null}
                      onClick={() => onMoveShot(shot.shot_id, "down")}
                      title="右移镜头"
                    >
                      <IconChevronRight size={12} />
                    </button>
                    {canChainTail && (
                      <button
                        class="clip-tool-btn"
                        disabled={busyAction !== null}
                        onClick={() => onChainLastFrame(shot.shot_id)}
                        title="尾帧续接至下一镜"
                      >
                        <IconLink size={12} />
                      </button>
                    )}
                    <button
                      class="clip-tool-btn"
                      disabled={busyAction !== null}
                      onClick={() => onQuickReroll(shot.shot_id)}
                      title="重拍新 Take"
                    >
                      <IconRotateCcw size={12} />
                    </button>
                  </div>

                  {/* Minimal Top-Right Single Badge */}
                  <span class="clip-kind-badge">{clipBadgeLabel(shot)}</span>

                  {/* Bottom-Left Shot Code + Duration */}
                  <span class="clip-code-label mono">
                    {shotCodeStr} · {Math.round(shot.duration)}s
                  </span>
                </div>

                {/* Single-line Clean Footer */}
                <div class="clip-meta">
                  <span class="clip-title" title={shot.title}>
                    {shot.title}
                  </span>
                  <span class="clip-right mono">
                    <span class={`dot ${shotStatusDot(shot)}`} />
                    <span>
                      {shot.kind === "motion_card"
                        ? "免费"
                        : activeTake
                        ? `${currencySymbol}${activeTake.charged_amount.toFixed(2)}`
                        : "--"}
                    </span>
                  </span>
                </div>
              </div>

              {/* Inter-clip spacer or subtle chain-link SVG connector */}
              {idxInChap < shotsInChapter.length - 1 &&
                (isChainedToNext ? (
                  <div class="film-connector chained" title="尾帧无缝续接">
                    <div class="film-connector-badge">
                      <IconLink size={10} />
                    </div>
                  </div>
                ) : (
                  <div class="film-spacer" />
                ))}
            </Fragment>
          );
        })}
      </div>

      {/* Compact Inline Takes Switcher (only shown when current shot has >= 2 takes) */}
      {selectedShot && selectedShot.takes.length > 1 && (
        <div class="takes-strip">
          <div class="takes-seg-group">
            <span class="takes-strip-label mono">
              S{String(selectedShot.index).padStart(2, "0")} Takes
            </span>
            {selectedShot.takes.map((tk, idx) => {
              const isCur = idx === selectedShot.active_take_index;
              return (
                <div key={tk.take_number} class={`take-seg ${isCur ? "active" : ""}`}>
                  <button
                    class="take-seg-main mono"
                    onClick={() => onSelectTake(selectedShot.shot_id, tk.take_number)}
                  >
                    <span class={`dot ${isCur ? "accent" : ""}`} />
                    <span>Take {tk.take_number}</span>
                    <span style={{ color: "var(--text-tertiary)" }}>
                      {tk.is_draft ? "480p" : tk.resolution || "1080p"}
                    </span>
                    <span style={{ color: "var(--text-tertiary)" }}>
                      {tk.charged_amount > 0 ? `${currencySymbol}${tk.charged_amount.toFixed(2)}` : "免费"}
                    </span>
                  </button>
                  <button
                    class={`take-seg-star ${tk.starred ? "starred" : ""}`}
                    onClick={() => onToggleTakeStar(selectedShot.shot_id, tk.take_number)}
                    title={tk.starred ? "取消星标" : "星标首选"}
                  >
                    <IconStar size={11} filled={Boolean(tk.starred)} />
                  </button>
                </div>
              );
            })}
          </div>
          <button class="btn-link" onClick={() => setCompareOpen(true)}>
            <IconColumns size={12} />
            <span>对比</span>
          </button>
        </div>
      )}

      {/* Side-by-Side Takes Comparison Modal */}
      {compareOpen && selectedShot && selectedShot.takes.length >= 2 && (
        <div class="modal-backdrop" onClick={() => setCompareOpen(false)}>
          <div class="modal-card modal-wide" onClick={(e) => e.stopPropagation()}>
            <div class="modal-header">
              <div class="modal-title">
                <IconColumns size={14} />
                <span>
                  S{String(selectedShot.index).padStart(2, "0")} 版本对比 ({selectedShot.takes.length} Takes)
                </span>
              </div>
              <button class="btn-icon-only" onClick={() => setCompareOpen(false)} aria-label="关闭">
                <IconClose size={14} />
              </button>
            </div>

            <div class="modal-body">
              <div class="compare-grid">
                {selectedShot.takes.slice(-2).map((tk) => {
                  const isCur =
                    selectedShot.takes[selectedShot.active_take_index]?.take_number === tk.take_number;
                  return (
                    <div key={tk.take_number} class={`compare-option ${isCur ? "selected" : ""}`}>
                      <div class="compare-opt-head mono">
                        <span>
                          Take {tk.take_number} · {tk.is_draft ? "480p 样片" : tk.resolution || "1080p"}
                        </span>
                        <span style={{ color: "var(--text-secondary)", fontWeight: 500 }}>
                          {currencySymbol}
                          {tk.charged_amount.toFixed(2)}
                        </span>
                      </div>
                      <div class="compare-media">
                        {tk.media_url ? (
                          <video src={tk.media_url} muted controls playsInline preload="metadata" />
                        ) : tk.poster_url ? (
                          <img src={tk.poster_url} alt={`Take ${tk.take_number}`} />
                        ) : (
                          <span style={{ color: "var(--text-tertiary)", fontSize: "11px" }}>暂无画面</span>
                        )}
                      </div>
                      {tk.prompt_used && <div class="compare-desc">{tk.prompt_used}</div>}
                      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "8px" }}>
                        <button
                          class="btn-ghost"
                          style={{ color: tk.starred ? "var(--accent)" : undefined }}
                          onClick={() => onToggleTakeStar(selectedShot.shot_id, tk.take_number)}
                        >
                          <IconStar size={12} filled={Boolean(tk.starred)} />
                          <span>{tk.starred ? "已星标" : "星标"}</span>
                        </button>
                        <button
                          class={isCur ? "btn-subtle active" : "btn-primary"}
                          onClick={() => {
                            onSelectTake(selectedShot.shot_id, tk.take_number);
                            setCompareOpen(false);
                          }}
                        >
                          {isCur && <IconCheck size={12} />}
                          <span>{isCur ? "当前采用" : `采用 Take ${tk.take_number}`}</span>
                        </button>
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          </div>
        </div>
      )}
    </section>
  );
}
