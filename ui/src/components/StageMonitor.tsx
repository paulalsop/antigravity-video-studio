import { useEffect, useMemo, useRef, useState } from "preact/hooks";
import type { SafeZoneMode, Shot, ShotTake, VideoProject } from "../types";

interface StageMonitorProps {
  project: VideoProject;
  selectedShot: Shot | null;
  currencySymbol: string;
  mediaBaseUrl: string;
  busyAction: string | null;
  onSelectShot: (shotId: string) => void;
  onUpgradeDraft: (shotId: string) => void;
  onSaveCopy: (localPath: string, filename: string) => void;
  onExtractCover: (shotId: string, timestamp: number) => Promise<void>;
  onRetryShot: (shotId: string) => Promise<void>;
  onCancelRun: () => Promise<void>;
  onPreviewAnimatic: () => Promise<void>;
}

function getActiveTake(shot: Shot | null): ShotTake | null {
  if (!shot || !shot.takes || shot.takes.length === 0) return null;
  const idx =
    shot.active_take_index >= 0 && shot.active_take_index < shot.takes.length
      ? shot.active_take_index
      : shot.takes.length - 1;
  return shot.takes[idx] || null;
}

function formatTime(sec: number): string {
  const s = Math.max(0, Math.floor(sec));
  const m = Math.floor(s / 60);
  const rem = s % 60;
  return `${String(m).padStart(2, "0")}:${String(rem).padStart(2, "0")}`;
}

function defaultSafeZoneFor(aspect: string): SafeZoneMode {
  if (aspect === "9:16") return "douyin_9x16";
  if (aspect === "21:9") return "cinema_21x9";
  return "subtitle_16x9";
}

export function StageMonitor({
  project,
  selectedShot,
  currencySymbol,
  busyAction,
  onSelectShot,
  onUpgradeDraft,
  onSaveCopy,
  onExtractCover,
  onRetryShot,
  onCancelRun,
  onPreviewAnimatic,
}: StageMonitorProps) {
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const [safeZone, setSafeZone] = useState<SafeZoneMode>(() => defaultSafeZoneFor(project.aspect_ratio));
  const [showSubtitle, setShowSubtitle] = useState(true);
  const [playlistMode, setPlaylistMode] = useState(false);
  const [isPlaying, setIsPlaying] = useState(false);
  const [currentTime, setCurrentTime] = useState(0);
  const [duration, setDuration] = useState(0);

  useEffect(() => {
    setSafeZone(defaultSafeZoneFor(project.aspect_ratio));
  }, [project.aspect_ratio]);

  const allShots = useMemo(
    () => project.chapters.flatMap((ch) => ch.shots),
    [project.chapters]
  );

  const activeTake = getActiveTake(selectedShot);
  const videoUrl = activeTake?.media_url || null;
  const posterUrl = activeTake?.poster_url || activeTake?.last_frame_media_url || null;

  const arClass =
    project.aspect_ratio === "9:16"
      ? "ar-9-16"
      : project.aspect_ratio === "21:9"
      ? "ar-21-9"
      : project.aspect_ratio === "1:1"
      ? "ar-1-1"
      : "ar-16-9";

  useEffect(() => {
    setCurrentTime(0);
    setDuration(selectedShot?.duration || 0);
    setIsPlaying(false);
    if (playlistMode && videoRef.current && videoUrl) {
      videoRef.current.play().catch(() => {});
    }
  }, [selectedShot?.shot_id, videoUrl]);

  const togglePlay = () => {
    const el = videoRef.current;
    if (!el || !videoUrl) return;
    if (el.paused) {
      el.play().catch(() => {});
      setIsPlaying(true);
    } else {
      el.pause();
      setIsPlaying(false);
    }
  };

  // Keyboard shortcuts: Space (Play/Pause), Left/Right (Prev/Next Shot), G (Cycle Safe Zone)
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      if (
        target &&
        (target.tagName === "INPUT" ||
          target.tagName === "TEXTAREA" ||
          target.tagName === "SELECT" ||
          target.isContentEditable)
      ) {
        return;
      }
      if (e.code === "Space") {
        if (videoRef.current && videoUrl) {
          e.preventDefault();
          togglePlay();
        }
      } else if (e.code === "ArrowLeft" || e.code === "ArrowRight") {
        if (!allShots.length || !selectedShot) return;
        const curIdx = allShots.findIndex((s) => s.shot_id === selectedShot.shot_id);
        if (curIdx < 0) return;
        const nextIdx = e.code === "ArrowLeft" ? curIdx - 1 : curIdx + 1;
        if (nextIdx >= 0 && nextIdx < allShots.length) {
          e.preventDefault();
          onSelectShot(allShots[nextIdx].shot_id);
        }
      } else if (e.key === "g" || e.key === "G") {
        const order: SafeZoneMode[] = ["off", "douyin_9x16", "subtitle_16x9", "cinema_21x9"];
        setSafeZone((cur) => order[(order.indexOf(cur) + 1) % order.length]);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [allShots, selectedShot, videoUrl, onSelectShot]);

  const startSeamlessPlaylist = () => {
    const ready = allShots.filter((s) => Boolean(getActiveTake(s)?.media_url));
    if (ready.length === 0) return;
    setPlaylistMode(true);
    onSelectShot(ready[0].shot_id);
    setTimeout(() => {
      videoRef.current?.play().catch(() => {});
      setIsPlaying(true);
    }, 60);
  };

  const handleVideoEnded = () => {
    if (!playlistMode || !selectedShot) {
      setIsPlaying(false);
      return;
    }
    const idx = allShots.findIndex((s) => s.shot_id === selectedShot.shot_id);
    const nextReady = allShots.slice(idx + 1).find((s) => Boolean(getActiveTake(s)?.media_url));
    if (nextReady) {
      onSelectShot(nextReady.shot_id);
    } else {
      setPlaylistMode(false);
      setIsPlaying(false);
    }
  };

  const totalTakes = selectedShot?.takes?.length || 0;
  const isDraftTake = Boolean(activeTake?.is_draft);
  const isGenerating = selectedShot?.status === "submitting" || selectedShot?.status === "running";
  const isFailedOrPaused = selectedShot?.status === "failed" || selectedShot?.status === "paused_budget";

  return (
    <section class="stage-box">
      <div class="stage-top">
        <div class="stage-title">
          <span class="stage-dot-label">
            ● {selectedShot ? `镜头 #${String(selectedShot.index).padStart(2, "0")}` : "监视器"}
          </span>
          <span class="stage-shot-name">{selectedShot?.title || project.title}</span>
          {activeTake && (
            <span class="take-pill">
              Take {activeTake.take_number}/{totalTakes} {activeTake.starred ? "★ 已锁定" : "· 当前选用"}
            </span>
          )}
          {playlistMode && <span class="take-pill">▶ 全片连播中</span>}
        </div>

        <div class="stage-actions">
          <select
            class="safezone-select"
            value={safeZone}
            onChange={(e) => setSafeZone((e.currentTarget as HTMLSelectElement).value as SafeZoneMode)}
            title="切换多平台安全区辅助线 (快捷键 G)"
          >
            <option value="off">安全线：关闭</option>
            <option value="douyin_9x16">安全线：抖音 / Reels 9:16</option>
            <option value="subtitle_16x9">安全线：16:9 字幕安全框</option>
            <option value="cinema_21x9">安全线：21:9 电影遮罩</option>
          </select>

          {selectedShot && (activeTake?.local_video_path || posterUrl) && (
            <button
              class="btn-ghost-sm"
              disabled={busyAction !== null}
              onClick={() => onExtractCover(selectedShot.shot_id, currentTime)}
              title="将当前监视器画面抽取为高清 cover.jpg 封面"
            >
              {busyAction === `cover:${selectedShot.shot_id}` ? "⏳ 抽帧中..." : "📸 抽高清封面"}
            </button>
          )}

          {activeTake?.local_video_path && (
            <button
              class="btn-ghost-sm"
              onClick={() =>
                onSaveCopy(
                  activeTake.local_video_path!,
                  `${project.slug}_${selectedShot?.shot_id}_take${activeTake.take_number}.mp4`
                )
              }
            >
              ⬇ 存本镜
            </button>
          )}

          {selectedShot && isDraftTake && (
            <button
              class="btn-upgrade"
              disabled={busyAction !== null}
              onClick={() => onUpgradeDraft(selectedShot.shot_id)}
            >
              {busyAction === `upgrade:${selectedShot.shot_id}`
                ? "⏳ 直升 1080p..."
                : "✨ 480p样片 → 直升1080p"}
            </button>
          )}
        </div>
      </div>

      {/* Inline error / paused banner with instant retry */}
      {selectedShot && isFailedOrPaused && (
        <div class={`stage-alert ${selectedShot.status === "failed" ? "error" : "warn"}`}>
          <span class="stage-alert-text">
            {selectedShot.status === "failed" ? "✕ 本镜生成失败：" : "⚠ 预算护栏暂停："}
            {selectedShot.error || "请检查参数或余额后重试"}
          </span>
          <button
            class="btn-retry-sm"
            disabled={busyAction !== null}
            onClick={() => onRetryShot(selectedShot.shot_id)}
          >
            ↻ 一键重试本镜
          </button>
        </div>
      )}

      <div class="video-viewport">
        <div class={`video-frame ${arClass}`}>
          {isGenerating ? (
            <div class="stage-skeleton">
              <div class="skeleton-shimmer" />
              <div class="skeleton-content">
                <div class="skeleton-badge">
                  {selectedShot?.status === "submitting" ? "正在提交至视频网关..." : `云端渲染中 ${selectedShot?.progress || 25}%`}
                </div>
                <div class="skeleton-bar-track">
                  <div class="skeleton-bar-fill" style={{ width: `${Math.max(12, selectedShot?.progress || 20)}%` }} />
                </div>
                <div class="skeleton-sub">
                  Idempotency-Key 幂等防重复扣费已启用 · 完成后自动双落盘
                </div>
                <button class="btn-ghost-sm" onClick={onCancelRun}>
                  ⏹ 取消当前任务并释放冻结额度
                </button>
              </div>
            </div>
          ) : videoUrl ? (
            <video
              ref={videoRef}
              key={videoUrl}
              src={videoUrl}
              poster={posterUrl || undefined}
              playsInline
              onPlay={() => setIsPlaying(true)}
              onPause={() => setIsPlaying(false)}
              onTimeUpdate={(e) => setCurrentTime((e.currentTarget as HTMLVideoElement).currentTime)}
              onLoadedMetadata={(e) =>
                setDuration((e.currentTarget as HTMLVideoElement).duration || selectedShot?.duration || 0)
              }
              onEnded={handleVideoEnded}
            />
          ) : posterUrl ? (
            <img src={posterUrl} alt={selectedShot?.title || "Shot preview frame"} class="stage-poster-img" />
          ) : (
            <div class="stage-empty-placeholder">
              <div class="stage-empty-title">
                {selectedShot ? selectedShot.title : "等待分镜生成"}
              </div>
              <div class="stage-empty-desc">
                {selectedShot?.kind === "motion_card"
                  ? "纯代码 60fps 矢量动效镜头（¥0.00 免费、零错别字），点击右侧「重绘动效」即可秒级渲染。"
                  : "建议先点击顶部「$0 预演」秒出全片节奏粗剪，满意后再在右侧试拍 480p 样片。"}
              </div>
              <button
                class="btn-ghost-sm active"
                disabled={busyAction !== null}
                onClick={onPreviewAnimatic}
              >
                {busyAction === "animatic" ? "⏳ 合成预演片中..." : "🎬 生成 $0 Animatic 预演片"}
              </button>
            </div>
          )}

          {/* Multi-Platform Safe-Zone Overlays */}
          {safeZone === "douyin_9x16" && (
            <>
              <div class="safe-guide-douyin-top">顶部状态栏 / 关注 Tab 避让区 (12%)</div>
              <div class="safe-guide-douyin-bottom">抖音 / Reels 底部文案与小黄车避让区 (22%)</div>
              <div class="safe-guide-douyin-right">
                <span>点赞/评论区</span>
              </div>
            </>
          )}
          {safeZone === "subtitle_16x9" && (
            <div class="safe-guide-box">
              <span class="safe-guide-tag">16:9 画面与字幕安全框 (90%)</span>
            </div>
          )}
          {safeZone === "cinema_21x9" && (
            <>
              <div class="safe-guide-cinema-top">2.39:1 电影遮幅参考线</div>
              <div class="safe-guide-cinema-bot" />
            </>
          )}

          {/* Floating Metadata Chips */}
          {selectedShot && (
            <div class="badge-overlay-tl">
              <span class="glass-chip">
                {selectedShot.kind === "motion_card"
                  ? `纯代码动效 · ${selectedShot.motion_template || "formula_steps"}`
                  : `${selectedShot.model} · ${selectedShot.mode}`}
              </span>
              {activeTake && (
                <span class={`glass-chip ${isDraftTake ? "draft" : ""}`}>
                  {isDraftTake ? "480p 样片" : activeTake.resolution || selectedShot.resolution} ·{" "}
                  {selectedShot.kind === "motion_card"
                    ? "免费 ¥0.00"
                    : `${currencySymbol}${activeTake.charged_amount.toFixed(2)}`}
                </span>
              )}
            </div>
          )}

          {/* Live Soft Subtitle Overlay */}
          {showSubtitle && selectedShot?.dialogue && (
            <div class={`subtitle-bar ${safeZone === "douyin_9x16" || project.aspect_ratio === "9:16" ? "vertical-safe" : ""}`}>
              {selectedShot.dialogue}
            </div>
          )}
        </div>
      </div>

      <div class="player-controls">
        <button class="play-circle" onClick={togglePlay} disabled={!videoUrl} title="播放/暂停 (Space)">
          {isPlaying ? "❚❚" : "▶"}
        </button>
        <span class="time-code">
          {formatTime(currentTime)} / {formatTime(duration || selectedShot?.duration || 0)}
        </span>
        <input
          type="range"
          class="scrubber-input"
          min={0}
          max={Math.max(1, duration || selectedShot?.duration || 1)}
          step={0.05}
          value={currentTime}
          disabled={!videoUrl}
          onInput={(e) => {
            const val = parseFloat((e.currentTarget as HTMLInputElement).value);
            if (videoRef.current) videoRef.current.currentTime = val;
            setCurrentTime(val);
          }}
        />
        <button
          class={`btn-ghost-sm ${playlistMode ? "active" : ""}`}
          onClick={() => (playlistMode ? setPlaylistMode(false) : startSeamlessPlaylist())}
        >
          {playlistMode ? "⏹ 停止连播" : "▶ 全片连播"}
        </button>
        <button
          class={`btn-ghost-sm ${showSubtitle ? "active" : ""}`}
          onClick={() => setShowSubtitle((v) => !v)}
        >
          字幕预览：{showSubtitle ? "开" : "关"}
        </button>
        <span class="kbd-hint" title="键盘快捷键">
          <kbd>Space</kbd> 播停 · <kbd>←</kbd><kbd>→</kbd> 切镜 · <kbd>G</kbd> 安全线
        </span>
      </div>
    </section>
  );
}
