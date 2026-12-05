import { useEffect, useMemo, useRef, useState } from "preact/hooks";
import type { Shot, ShotTake, VideoProject } from "../types";

interface StageMonitorProps {
  project: VideoProject;
  selectedShot: Shot | null;
  currencySymbol: string;
  mediaBaseUrl: string;
  busyAction: string | null;
  onSelectShot: (shotId: string) => void;
  onUpgradeDraft: (shotId: string) => void;
  onSaveCopy: (localPath: string, filename: string) => void;
}

function getActiveTake(shot: Shot | null): ShotTake | null {
  if (!shot || !shot.takes || shot.takes.length === 0) return null;
  const idx = shot.active_take_index >= 0 && shot.active_take_index < shot.takes.length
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

export function StageMonitor({
  project,
  selectedShot,
  currencySymbol,
  busyAction,
  onSelectShot,
  onUpgradeDraft,
  onSaveCopy,
}: StageMonitorProps) {
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const [showSafeGuide, setShowSafeGuide] = useState(true);
  const [showSubtitle, setShowSubtitle] = useState(true);
  const [playlistMode, setPlaylistMode] = useState(false);
  const [isPlaying, setIsPlaying] = useState(false);
  const [currentTime, setCurrentTime] = useState(0);
  const [duration, setDuration] = useState(0);

  // Ordered list of all shots across all chapters for seamless full-film preview
  const allShots = useMemo(
    () => project.chapters.flatMap((ch) => ch.shots),
    [project.chapters]
  );

  const activeTake = getActiveTake(selectedShot);
  const videoUrl = activeTake?.media_url || null;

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

  return (
    <section class="stage-box">
      <div class="stage-top">
        <div class="stage-title">
          <span style={{ color: "#fb923c" }}>
            ● {selectedShot ? `镜头 #${String(selectedShot.index).padStart(2, "0")}` : "监视器"}
          </span>
          <span>{selectedShot?.title || project.title}</span>
          {activeTake && (
            <span class="take-pill">
              Take {activeTake.take_number}/{totalTakes} ★ 当前选用
            </span>
          )}
          {playlistMode && <span class="take-pill">▶ 全片连播中</span>}
        </div>

        <div class="stage-actions">
          <button
            class={`btn-ghost-sm ${showSafeGuide ? "active" : ""}`}
            onClick={() => setShowSafeGuide((v) => !v)}
            title="切换抖音/小红书及字幕安全参考框"
          >
            📐 {project.aspect_ratio} 安全框
          </button>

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
              ⬇ 单独保存本镜
            </button>
          )}

          {selectedShot && isDraftTake && (
            <button
              class="btn-upgrade"
              disabled={busyAction !== null}
              onClick={() => onUpgradeDraft(selectedShot.shot_id)}
            >
              {busyAction === `upgrade:${selectedShot.shot_id}`
                ? "⏳ 正在直升 1080p..."
                : "✨ 480p样片满意 → 直升1080p"}
            </button>
          )}
        </div>
      </div>

      <div class="video-viewport">
        <div class={`video-frame ${arClass}`}>
          {videoUrl ? (
            <video
              ref={videoRef}
              key={videoUrl}
              src={videoUrl}
              playsInline
              onPlay={() => setIsPlaying(true)}
              onPause={() => setIsPlaying(false)}
              onTimeUpdate={(e) => setCurrentTime((e.currentTarget as HTMLVideoElement).currentTime)}
              onLoadedMetadata={(e) => setDuration((e.currentTarget as HTMLVideoElement).duration || selectedShot?.duration || 0)}
              onEnded={handleVideoEnded}
            />
          ) : (
            <div style={{ padding: "24px", textAlign: "center", color: "#94a3b8" }}>
              <div style={{ fontSize: "28px", marginBottom: "8px" }}>
                {selectedShot?.kind === "motion_card" ? "🧮" : "🎬"}
              </div>
              <div style={{ fontWeight: 700, color: "#e2e8f0", marginBottom: "4px" }}>
                {selectedShot ? selectedShot.title : "等待分镜生成"}
              </div>
              <div style={{ fontSize: "11px" }}>
                {selectedShot?.kind === "motion_card"
                  ? "纯代码 60fps 矢量动效镜头（零 API 费用），点击右侧“局部重拍”即可秒级渲染预览"
                  : "点击右侧“局部重拍”或在对话中让导演试拍本镜，完成后自动 HTTP 206 流式秒播"}
              </div>
            </div>
          )}

          {/* Safe-zone Guides */}
          {showSafeGuide && project.aspect_ratio === "9:16" && (
            <>
              <div class="safe-guide-douyin-bottom">抖音 / 小红书底部文案遮挡避让区</div>
              <div class="safe-guide-douyin-right" />
            </>
          )}
          {showSafeGuide && project.aspect_ratio !== "9:16" && <div class="safe-guide-box" />}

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
            <div class={`subtitle-bar ${project.aspect_ratio === "9:16" ? "vertical-safe" : ""}`}>
              {selectedShot.dialogue}
            </div>
          )}
        </div>
      </div>

      <div class="player-controls">
        <button class="play-circle" onClick={togglePlay} disabled={!videoUrl} title="播放/暂停">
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
          {playlistMode ? "⏹ 停止连播" : "▶ 全片无缝连播预览"}
        </button>
        <button
          class={`btn-ghost-sm ${showSubtitle ? "active" : ""}`}
          onClick={() => setShowSubtitle((v) => !v)}
        >
          🔊 ASS字幕预览：{showSubtitle ? "开启" : "关闭"}
        </button>
      </div>
    </section>
  );
}
