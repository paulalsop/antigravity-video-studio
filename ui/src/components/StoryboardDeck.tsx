import { Fragment } from "preact";
import { useEffect, useState } from "preact/hooks";
import type { Chapter, Shot, StoryboardValidation, VideoProject } from "../types";
import { IconCheck, IconChevronLeft, IconChevronRight, IconColumns, IconFilm, IconLink, IconRotateCcw, IconStar } from "./Icons";
import { formatTimeMMSS, getActiveTake, Modal, shotCode } from "./shared";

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
  onInspectShot?: (shotId: string) => void;
}

const STATUS_DOTS: Record<string, "ok" | "warn" | "err" | "accent" | ""> = {
  running: "accent", submitting: "accent", failed: "err", paused_budget: "warn", succeeded: "ok",
};

function clipBadgeLabel(shot: Shot): string {
  if (shot.status === "running" || shot.status === "submitting") return `${shot.progress || 20}%`;
  if (shot.status === "failed") return "失败";
  if (shot.kind === "motion_card") return "板书";
  const active = getActiveTake(shot);
  return !active ? "待拍" : active.is_draft ? "样片" : "成片";
}

export function StoryboardDeck({
  project, selectedShotId, currencySymbol, validation, busyAction,
  onSelectShot, onSelectTake, onToggleTakeStar, onMoveShot,
  onReorderChapterShots, onChainLastFrame, onQuickReroll, onInspectShot,
}: StoryboardDeckProps) {
  const [activeChapterId, setActiveChapterId] = useState(project.chapters[0]?.chapter_id || "");
  const [dragShotId, setDragShotId] = useState<string | null>(null);
  const [dragOverShotId, setDragOverShotId] = useState<string | null>(null);
  const [compareOpen, setCompareOpen] = useState(false);
  const [showValidationDetail, setShowValidationDetail] = useState(false);

  // R2-BUG-05 fix: keep activeChapterId synced when switching projects or navigating across chapters via StageMonitor
  useEffect(() => {
    const owner = selectedShotId ? project.chapters.find((c) => c.shots.some((s) => s.shot_id === selectedShotId)) : undefined;
    const targetId = owner?.chapter_id || project.chapters[0]?.chapter_id || "";
    if (targetId && targetId !== activeChapterId) setActiveChapterId(targetId);
  }, [project.project_id, selectedShotId]);

  const currentChapter: Chapter | undefined = project.chapters.find((c) => c.chapter_id === activeChapterId) || project.chapters[0];
  const allShots = project.chapters.flatMap((c) => c.shots);
  const shotsInChapter = currentChapter?.shots || [];
  const selectedShot = shotsInChapter.find((s) => s.shot_id === selectedShotId) || allShots.find((s) => s.shot_id === selectedShotId) || null;
  const chapterTotalSec = shotsInChapter.reduce((acc, s) => acc + (s.duration || 0), 0);

  const handleDropOnShot = (targetShotId: string) => {
    if (currentChapter && dragShotId && dragShotId !== targetShotId) {
      const ids = currentChapter.shots.map((s) => s.shot_id);
      const fromIdx = ids.indexOf(dragShotId);
      const toIdx = ids.indexOf(targetShotId);
      if (fromIdx >= 0 && toIdx >= 0) {
        const next = [...ids];
        next.splice(toIdx, 0, next.splice(fromIdx, 1)[0]);
        onReorderChapterShots(currentChapter.chapter_id, next);
      }
    }
    setDragShotId(null);
    setDragOverShotId(null);
  };

  const blockingCount = validation?.blocking_errors?.length || 0;
  const warningCount = validation?.warnings?.length || 0;

  return (
    <section class="timeline-pane">
      <div class="timeline-ruler">
        <div class="ruler-left">
          {project.chapters.map((ch) => (
            <button
              key={ch.chapter_id}
              class={`chapter-tab ${currentChapter?.chapter_id === ch.chapter_id ? "active" : ""}`}
              onClick={() => { setActiveChapterId(ch.chapter_id); if (ch.shots[0]) onSelectShot(ch.shots[0].shot_id); }}
            >
              {ch.title}
            </button>
          ))}

          {validation && (
            <button class="val-status-btn" onClick={() => setShowValidationDetail((v) => !v)} title="分镜预检状态">
              <span class={`dot ${blockingCount > 0 ? "err" : warningCount > 0 ? "warn" : "ok"}`} />
              <span>{blockingCount > 0 ? `${blockingCount} 项错误` : warningCount > 0 ? `${warningCount} 项提醒` : "分镜就绪"}</span>
            </button>
          )}
        </div>

        <div class="ruler-right">
          <span class="total-tc mono" title="当前章节总时长">{formatTimeMMSS(chapterTotalSec, true)}</span>
          {selectedShot && selectedShot.takes.length >= 2 && (
            <button class="btn-ghost" onClick={() => setCompareOpen(true)}><IconColumns size={13} /><span>并排对比 Takes</span></button>
          )}
        </div>
      </div>

      {showValidationDetail && validation && (blockingCount > 0 || warningCount > 0) && (
        <div class="validation-drawer">
          {[
            ...validation.blocking_errors.map((e, i) => ({ ...e, dot: "err", k: `be-${i}` })),
            ...validation.warnings.map((w, i) => ({ ...w, dot: "warn", k: `w-${i}` })),
          ].map((row) => (
            <div key={row.k} class="val-row">
              <span class={`dot ${row.dot}`} /><strong>{row.shot_id || "工程"}</strong><span>{row.message}</span>
            </div>
          ))}
        </div>
      )}

      <div class="filmstrip-track">
        {shotsInChapter.map((shot, idxInChap) => {
          const activeTake = getActiveTake(shot);
          const globalIdx = allShots.findIndex((s) => s.shot_id === shot.shot_id);
          const canChainTail = globalIdx >= 0 && globalIdx < allShots.length - 1 && Boolean(activeTake?.local_video_path || activeTake?.local_last_frame_path || activeTake?.poster_url);
          const isChainedToNext = Boolean(shotsInChapter[idxInChap + 1]?.chain_from_previous_last_frame);
          const durWeight = Math.max(0.85, Math.min(1.45, (shot.duration || 8) / 10));

          return (
            <Fragment key={shot.shot_id}>
              <div
                draggable
                style={{ flex: `${durWeight} 1 ${Math.round(156 * durWeight)}px` }}
                onDragStart={() => setDragShotId(shot.shot_id)}
                onDragOver={(e) => { e.preventDefault(); if (dragOverShotId !== shot.shot_id) setDragOverShotId(shot.shot_id); }}
                onDragLeave={() => { if (dragOverShotId === shot.shot_id) setDragOverShotId(null); }}
                onDrop={(e) => { e.preventDefault(); handleDropOnShot(shot.shot_id); }}
                onDragEnd={() => { setDragShotId(null); setDragOverShotId(null); }}
                class={`film-clip ${shot.shot_id === selectedShotId ? "selected" : ""} ${dragOverShotId === shot.shot_id ? "drag-target" : ""}`}
                onClick={() => onSelectShot(shot.shot_id)}
                onDblClick={() => { onSelectShot(shot.shot_id); onInspectShot?.(shot.shot_id); }}
              >
                <div
                  class="clip-thumb"
                  onMouseEnter={(e) => e.currentTarget.querySelector("video")?.play().catch(() => {})}
                  onMouseLeave={(e) => { const v = e.currentTarget.querySelector("video"); if (v) { v.pause(); v.currentTime = 0; } }}
                >
                  {activeTake?.media_url ? <video src={activeTake.media_url} muted loop playsInline preload="metadata" />
                    : activeTake?.poster_url ? <img src={activeTake.poster_url} alt={shot.title} />
                    : <div class="clip-thumb-empty"><IconFilm size={20} strokeWidth={1.2} /></div>}

                  <div class="clip-hover-tools" onClick={(e) => e.stopPropagation()}>
                    <button class="clip-tool-btn" disabled={idxInChap === 0 || busyAction !== null} onClick={() => onMoveShot(shot.shot_id, "up")} title="左移镜头">
                      <IconChevronLeft size={12} />
                    </button>
                    <button class="clip-tool-btn" disabled={idxInChap >= shotsInChapter.length - 1 || busyAction !== null} onClick={() => onMoveShot(shot.shot_id, "down")} title="右移镜头">
                      <IconChevronRight size={12} />
                    </button>
                    {canChainTail && (
                      <button class="clip-tool-btn" disabled={busyAction !== null} onClick={() => onChainLastFrame(shot.shot_id)} title="尾帧续接至下一镜">
                        <IconLink size={12} />
                      </button>
                    )}
                    <button class="clip-tool-btn" disabled={busyAction !== null} onClick={() => onQuickReroll(shot.shot_id)} title="重拍新 Take">
                      <IconRotateCcw size={12} />
                    </button>
                  </div>

                  <span class="clip-kind-badge">{clipBadgeLabel(shot)}</span>
                  <span class="clip-code-label mono">{shotCode(shot)} · {Math.round(shot.duration)}s</span>
                </div>

                <div class="clip-meta">
                  <span class="clip-title" title={shot.title}>{shot.title}</span>
                  <span class="clip-right mono">
                    <span class={`dot ${STATUS_DOTS[shot.status] || ""}`} />
                    <span>{shot.kind === "motion_card" ? "免费" : activeTake ? `${currencySymbol}${activeTake.charged_amount.toFixed(2)}` : "--"}</span>
                  </span>
                </div>
              </div>

              {idxInChap < shotsInChapter.length - 1 && (isChainedToNext
                ? <div class="film-connector chained" title="尾帧无缝续接"><div class="film-connector-badge"><IconLink size={10} /></div></div>
                : <div class="film-spacer" />)}
            </Fragment>
          );
        })}
      </div>

      {selectedShot && selectedShot.takes.length > 1 && (
        <div class="takes-strip">
          <div class="takes-seg-group">
            <span class="takes-strip-label mono">{shotCode(selectedShot)} Takes</span>
            {selectedShot.takes.map((tk, idx) => {
              const isCur = idx === selectedShot.active_take_index;
              return (
                <div key={tk.take_number} class={`take-seg ${isCur ? "active" : ""}`}>
                  <button class="take-seg-main mono" onClick={() => onSelectTake(selectedShot.shot_id, tk.take_number)}>
                    <span class={`dot ${isCur ? "accent" : ""}`} />
                    <span>Take {tk.take_number}</span>
                    <span style={{ color: "var(--text-tertiary)" }}>{tk.is_draft ? "480p" : tk.resolution || "1080p"}</span>
                    <span style={{ color: "var(--text-tertiary)" }}>{tk.charged_amount > 0 ? `${currencySymbol}${tk.charged_amount.toFixed(2)}` : "免费"}</span>
                  </button>
                  <button class={`take-seg-star ${tk.starred ? "starred" : ""}`} onClick={() => onToggleTakeStar(selectedShot.shot_id, tk.take_number)} title={tk.starred ? "取消星标" : "星标首选"}>
                    <IconStar size={11} filled={Boolean(tk.starred)} />
                  </button>
                </div>
              );
            })}
          </div>
          <button class="btn-link" onClick={() => setCompareOpen(true)}><IconColumns size={12} /><span>对比</span></button>
        </div>
      )}

      {compareOpen && selectedShot && selectedShot.takes.length >= 2 && (
        <Modal title={`${shotCode(selectedShot)} 版本对比 (${selectedShot.takes.length} Takes)`} icon={<IconColumns size={14} />} wide onClose={() => setCompareOpen(false)}>
          <div class="compare-grid">
            {selectedShot.takes.slice(-2).map((tk) => {
              const isCur = selectedShot.takes[selectedShot.active_take_index]?.take_number === tk.take_number;
              return (
                <div key={tk.take_number} class={`compare-option ${isCur ? "selected" : ""}`}>
                  <div class="compare-opt-head mono">
                    <span>Take {tk.take_number} · {tk.is_draft ? "480p 样片" : tk.resolution || "1080p"}</span>
                    <span style={{ color: "var(--text-secondary)", fontWeight: 500 }}>{currencySymbol}{tk.charged_amount.toFixed(2)}</span>
                  </div>
                  <div class="compare-media">
                    {tk.media_url ? <video src={tk.media_url} muted controls playsInline preload="metadata" />
                      : tk.poster_url ? <img src={tk.poster_url} alt={`Take ${tk.take_number}`} />
                      : <span style={{ color: "var(--text-tertiary)", fontSize: "11px" }}>暂无画面</span>}
                  </div>
                  {tk.prompt_used && <div class="compare-desc">{tk.prompt_used}</div>}
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "8px" }}>
                    <button class="btn-ghost" style={{ color: tk.starred ? "var(--accent)" : undefined }} onClick={() => onToggleTakeStar(selectedShot.shot_id, tk.take_number)}>
                      <IconStar size={12} filled={Boolean(tk.starred)} /><span>{tk.starred ? "已星标" : "星标"}</span>
                    </button>
                    <button class={isCur ? "btn-subtle active" : "btn-primary"} onClick={() => { onSelectTake(selectedShot.shot_id, tk.take_number); setCompareOpen(false); }}>
                      {isCur && <IconCheck size={12} />}<span>{isCur ? "当前采用" : `采用 Take ${tk.take_number}`}</span>
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        </Modal>
      )}
    </section>
  );
}
