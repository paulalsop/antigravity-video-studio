import { useState } from "preact/hooks";
import type { Chapter, Shot, VideoProject } from "../types";

interface StoryboardDeckProps {
  project: VideoProject;
  selectedShotId: string | null;
  currencySymbol: string;
  onSelectShot: (shotId: string) => void;
  onSelectTake: (shotId: string, takeNumber: number) => void;
}

function statusBadge(shot: Shot): { text: string; color: string } {
  const active = shot.takes?.[shot.active_take_index];
  if (shot.status === "running" || shot.status === "submitting") {
    return { text: `↻ 生成中 ${shot.progress || 20}%`, color: "#38bdf8" };
  }
  if (shot.status === "paused_budget") {
    return { text: "⚠ 预算护栏暂停", color: "#f59e0b" };
  }
  if (shot.status === "failed") {
    return { text: "✕ 失败可重拍", color: "#f87171" };
  }
  if (shot.status === "succeeded") {
    if (shot.kind === "motion_card") return { text: "✓ 秒级直出", color: "#6ee7b7" };
    if (active?.is_draft) return { text: "★ 待升1080p", color: "#fef08a" };
    return { text: "✓ 已完成", color: "#6ee7b7" };
  }
  return { text: "○ 待拍摄", color: "#94a3b8" };
}

export function StoryboardDeck({
  project,
  selectedShotId,
  currencySymbol,
  onSelectShot,
  onSelectTake,
}: StoryboardDeckProps) {
  const [activeChapterId, setActiveChapterId] = useState<string>(
    project.chapters[0]?.chapter_id || ""
  );

  const currentChapter: Chapter | undefined =
    project.chapters.find((c) => c.chapter_id === activeChapterId) || project.chapters[0];

  const selectedShot = currentChapter?.shots.find((s) => s.shot_id === selectedShotId)
    || project.chapters.flatMap((c) => c.shots).find((s) => s.shot_id === selectedShotId)
    || null;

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
        <span style={{ fontSize: "10.5px", color: "var(--text-muted)" }}>
          悬停静音预览 · 全部抽卡 Takes 永久留存
        </span>
      </div>

      <div class="shot-grid">
        {(currentChapter?.shots || []).map((shot) => {
          const isSelected = shot.shot_id === selectedShotId;
          const activeTake =
            shot.takes?.[shot.active_take_index] || shot.takes?.[shot.takes.length - 1] || null;
          const st = statusBadge(shot);
          const isDraft = Boolean(activeTake?.is_draft ?? shot.draft);
          const kindLabel =
            shot.kind === "motion_card" ? "代码板书" : isDraft ? "AI样片" : "AI视频";

          return (
            <div
              key={shot.shot_id}
              class={`shot-card ${isSelected ? "selected" : ""}`}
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
                {activeTake?.media_url && (
                  <video src={activeTake.media_url} muted loop playsInline preload="metadata" />
                )}
                <div class="shot-top-row">
                  <span class="shot-num">#{String(shot.index).padStart(2, "0")}</span>
                  <span class={shot.kind === "motion_card" ? "shot-kind-code" : "shot-kind-ai"}>
                    {kindLabel}
                  </span>
                </div>
                <div class="shot-bottom-row">
                  <span>
                    {Math.round(shot.duration)}s · {activeTake?.resolution || (shot.kind === "motion_card" ? "60fps" : shot.resolution)}
                  </span>
                  <span style={{ color: st.color }}>{st.text}</span>
                </div>
              </div>

              <div class="shot-desc" title={shot.action_prompt || shot.title}>
                {shot.title}
                {shot.dialogue ? `：${shot.dialogue}` : ""}
              </div>

              <div class="shot-foot">
                <span style={{ color: isSelected ? "var(--accent-orange)" : "var(--text-muted)" }}>
                  {shot.kind === "motion_card"
                    ? "零误差公式/字卡"
                    : shot.takes.length > 0
                    ? `Take ${(activeTake?.take_number || 1)}/${shot.takes.length}`
                    : "尚未抽卡"}
                </span>
                <span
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

      {/* Takes Multi-Version History Drawer */}
      {selectedShot && selectedShot.takes.length > 0 && (
        <div class="takes-drawer">
          <span style={{ fontSize: "10.5px", fontWeight: 700, color: "var(--text-muted)" }}>
            🎞️ 镜头 #{String(selectedShot.index).padStart(2, "0")} 抽卡历史 Takes：
          </span>
          {selectedShot.takes.map((tk, idx) => {
            const isCur = idx === selectedShot.active_take_index;
            return (
              <button
                key={tk.take_number}
                class={`take-chip ${isCur ? "active" : ""}`}
                onClick={() => onSelectTake(selectedShot.shot_id, tk.take_number)}
                title="一键切换当前选用的 Take（绝不删除其他版本）"
              >
                <span>{isCur ? "★" : "○"} Take {tk.take_number}</span>
                <span style={{ opacity: 0.78 }}>
                  {tk.is_draft ? "480p样片" : tk.resolution || "1080p"}
                </span>
                <span>
                  {tk.charged_amount > 0 ? `${currencySymbol}${tk.charged_amount.toFixed(2)}` : "免费"}
                </span>
              </button>
            );
          })}
        </div>
      )}
    </section>
  );
}
