import { useEffect, useMemo, useRef, useState } from "preact/hooks";
import type { SafeZoneMode, Shot, VideoProject } from "../types";
import {
  IconCamera, IconDownload, IconFilm, IconPause, IconPlay, IconPlaylist,
  IconRefresh, IconSafeZone, IconStar, IconStop, IconSubtitles,
  IconUpgrade, IconVolume, IconVolumeMute,
} from "./Icons";
import { formatTimeMMSS, getActiveTake, shotCode } from "./shared";

interface StageMonitorProps {
  project: VideoProject;
  selectedShot: Shot | null;
  currencySymbol: string;
  mediaBaseUrl: string;
  busyAction: string | null;
  onSelectShot: (shotId: string) => void;
  onSelectTake: (shotId: string, takeNumber: number) => void;
  onToggleTakeStar: (shotId: string, takeNumber: number) => Promise<void>;
  onUpgradeDraft: (shotId: string) => void;
  onSaveCopy: (localPath: string, filename: string) => void;
  onExtractCover: (shotId: string, timestamp: number) => Promise<void>;
  onRetryShot: (shotId: string) => Promise<void>;
  onCancelRun: () => Promise<void>;
  onPreviewAnimatic: () => Promise<void>;
}

const AR_CLASSES: Record<string, string> = { "9:16": "ar-9-16", "21:9": "ar-21-9", "1:1": "ar-1-1" };
const SAFE_ZONE_DEFAULTS: Record<string, SafeZoneMode> = { "9:16": "douyin_9x16", "21:9": "cinema_21x9" };

export function StageMonitor({
  project, selectedShot, currencySymbol, busyAction,
  onSelectShot, onSelectTake, onToggleTakeStar, onUpgradeDraft,
  onSaveCopy, onExtractCover, onRetryShot, onCancelRun, onPreviewAnimatic,
}: StageMonitorProps) {
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const [safeZone, setSafeZone] = useState<SafeZoneMode>("off");
  const [showSubtitle, setShowSubtitle] = useState(true);
  const [playlistMode, setPlaylistMode] = useState(false);
  const [isPlaying, setIsPlaying] = useState(false);
  const [isMuted, setIsMuted] = useState(false);
  const [playbackRate, setPlaybackRate] = useState<1 | 1.5 | 2>(1);
  const [currentTime, setCurrentTime] = useState(0);
  const [duration, setDuration] = useState(0);

  const allShots = useMemo(() => project.chapters.flatMap((ch) => ch.shots), [project.chapters]);
  const activeTake = getActiveTake(selectedShot);
  const videoUrl = activeTake?.media_url || null;
  const posterUrl = activeTake?.poster_url || activeTake?.last_frame_media_url || null;

  useEffect(() => {
    setCurrentTime(0);
    setDuration(selectedShot?.duration || 0);
    setIsPlaying(false);
    if (playlistMode && videoRef.current && videoUrl) videoRef.current.play().catch(() => {});
  }, [selectedShot?.shot_id, videoUrl]);

  useEffect(() => {
    if (!videoRef.current) return;
    videoRef.current.muted = isMuted;
    videoRef.current.playbackRate = playbackRate;
  }, [isMuted, playbackRate, videoUrl]);

  const togglePlay = () => {
    const el = videoRef.current;
    if (!el || !videoUrl) return;
    if (el.paused) { el.play().catch(() => {}); setIsPlaying(true); }
    else { el.pause(); setIsPlaying(false); }
  };

  const toggleSafeZone = () =>
    setSafeZone((cur) => (cur === "off" ? SAFE_ZONE_DEFAULTS[project.aspect_ratio] || "subtitle_16x9" : "off"));

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (document.querySelector(".modal-backdrop")) return;
      const target = e.target as HTMLElement | null;
      if (target && (["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName) || target.isContentEditable)) return;
      if (e.code === "Space" && videoRef.current && videoUrl) {
        e.preventDefault();
        togglePlay();
      } else if ((e.code === "ArrowLeft" || e.code === "ArrowRight") && allShots.length && selectedShot) {
        const curIdx = allShots.findIndex((s) => s.shot_id === selectedShot.shot_id);
        const nextIdx = curIdx + (e.code === "ArrowLeft" ? -1 : 1);
        if (curIdx >= 0 && nextIdx >= 0 && nextIdx < allShots.length) {
          e.preventDefault();
          onSelectShot(allShots[nextIdx].shot_id);
        }
      } else if (e.key === "g" || e.key === "G") {
        toggleSafeZone();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [allShots, selectedShot, videoUrl, onSelectShot, project.aspect_ratio]);

  const startSeamlessPlaylist = () => {
    const firstReady = allShots.find((s) => Boolean(getActiveTake(s)?.media_url));
    if (!firstReady) return;
    setPlaylistMode(true);
    onSelectShot(firstReady.shot_id);
    setTimeout(() => { videoRef.current?.play().catch(() => {}); setIsPlaying(true); }, 60);
  };

  const handleVideoEnded = () => {
    if (!playlistMode || !selectedShot) return setIsPlaying(false);
    const idx = allShots.findIndex((s) => s.shot_id === selectedShot.shot_id);
    const nextReady = allShots.slice(idx + 1).find((s) => Boolean(getActiveTake(s)?.media_url));
    if (nextReady) onSelectShot(nextReady.shot_id);
    else { setPlaylistMode(false); setIsPlaying(false); }
  };

  const totalTakes = selectedShot?.takes?.length || 0;
  const isDraftTake = Boolean(activeTake?.is_draft);
  const isGenerating = selectedShot?.status === "submitting" || selectedShot?.status === "running";
  const isFailedOrPaused = selectedShot?.status === "failed" || selectedShot?.status === "paused_budget";

  return (
    <section class="stage-pane">
      <div class="stage-header">
        <div class="stage-header-left">
          <span class="stage-shot-code mono">{selectedShot ? shotCode(selectedShot) : "MON"}</span>
          <span style={{ color: "var(--text-tertiary)" }}>·</span>
          <span class="stage-shot-title">{selectedShot?.title || project.title}</span>

          {selectedShot && activeTake && (
            <div class="take-inline-wrap">
              <select
                class="take-select mono"
                value={String(activeTake.take_number)}
                onChange={(e) => onSelectTake(selectedShot.shot_id, parseInt((e.currentTarget as HTMLSelectElement).value, 10))}
                title="切换当前镜头版本 (Take)"
              >
                {selectedShot.takes.map((tk) => (
                  <option key={tk.take_number} value={String(tk.take_number)}>Take {tk.take_number}/{totalTakes}</option>
                ))}
              </select>
              <button
                class="btn-icon-only"
                style={{ width: "22px", height: "22px", color: activeTake.starred ? "var(--accent)" : "var(--text-tertiary)" }}
                onClick={() => onToggleTakeStar(selectedShot.shot_id, activeTake.take_number)}
                title={activeTake.starred ? "取消星标锁定" : "星标锁定当前 Take"}
              >
                <IconStar size={12} filled={Boolean(activeTake.starred)} />
              </button>
            </div>
          )}
        </div>

        <div class="stage-header-right">
          <button class={`btn-ghost ${safeZone !== "off" ? "active" : ""}`} onClick={toggleSafeZone} title="安全框参考线 (快捷键 G)">
            <IconSafeZone size={13} /><span>安全框</span>
          </button>

          {safeZone !== "off" && (
            <select class="safezone-inline-select" value={safeZone} onChange={(e) => setSafeZone((e.currentTarget as HTMLSelectElement).value as SafeZoneMode)} aria-label="选择安全框规格">
              <option value="subtitle_16x9">16:9 字幕</option>
              <option value="douyin_9x16">9:16 抖音</option>
              <option value="cinema_21x9">21:9 电影</option>
            </select>
          )}

          {selectedShot && (activeTake?.local_video_path || posterUrl) && (
            <button class="btn-ghost" disabled={busyAction !== null} onClick={() => onExtractCover(selectedShot.shot_id, currentTime)} title="将当前监视器画面抽取为 cover.jpg">
              <IconCamera size={13} /><span>{busyAction === `cover:${selectedShot.shot_id}` ? "抽帧中" : "抽封面"}</span>
            </button>
          )}

          {activeTake?.local_video_path && (
            <button
              class="btn-icon-only"
              onClick={() => onSaveCopy(activeTake.local_video_path!, `${project.slug}_${selectedShot?.shot_id}_take${activeTake.take_number}.mp4`)}
              title="保存当前镜头副本至桌面"
            >
              <IconDownload size={13} />
            </button>
          )}

          {selectedShot && isDraftTake && (
            <button class="btn-subtle" disabled={busyAction !== null} onClick={() => onUpgradeDraft(selectedShot.shot_id)} title="保留原种子无损升级为 1080p 成片">
              <IconUpgrade size={13} /><span>{busyAction === `upgrade:${selectedShot.shot_id}` ? "升级中" : "直升 1080p"}</span>
            </button>
          )}
        </div>
      </div>

      {selectedShot && isFailedOrPaused && (
        <div class="stage-alert">
          <div class="stage-alert-left">
            <span class={`dot ${selectedShot.status === "failed" ? "err" : "warn"}`} />
            <strong>{selectedShot.status === "failed" ? "生成失败" : "预算暂停"}</strong>
            <span class="stage-alert-msg">{selectedShot.error || "请检查参数或余额后重试"}</span>
          </div>
          <button class="btn-subtle" disabled={busyAction !== null} onClick={() => onRetryShot(selectedShot.shot_id)}>
            <IconRefresh size={12} /><span>重试</span>
          </button>
        </div>
      )}

      <div class="video-viewport">
        <div class={`video-frame ${AR_CLASSES[project.aspect_ratio] || "ar-16-9"}`}>
          {isGenerating ? (
            <div class="stage-placeholder">
              <div class="stage-placeholder-title mono">
                {selectedShot?.status === "submitting" ? "正在提交生成任务..." : `渲染中 ${selectedShot?.progress || 25}%`}
              </div>
              <div class="render-progress-track">
                <div class="render-progress-fill" style={{ width: `${Math.max(12, selectedShot?.progress || 20)}%` }} />
              </div>
              <div class="stage-placeholder-desc">完成后将自动落盘并更新当前镜头版本。</div>
              <button class="btn-subtle" onClick={onCancelRun}><IconStop size={11} /><span>取消任务</span></button>
            </div>
          ) : videoUrl ? (
            <video
              ref={videoRef} key={videoUrl} src={videoUrl} poster={posterUrl || undefined} playsInline
              style={{ cursor: "pointer" }} onClick={togglePlay}
              onPlay={() => setIsPlaying(true)} onPause={() => setIsPlaying(false)}
              onTimeUpdate={(e) => setCurrentTime((e.currentTarget as HTMLVideoElement).currentTime)}
              onLoadedMetadata={(e) => setDuration((e.currentTarget as HTMLVideoElement).duration || selectedShot?.duration || 0)}
              onEnded={handleVideoEnded}
            />
          ) : posterUrl ? (
            <img src={posterUrl} alt={selectedShot?.title || "Shot preview"} class="stage-poster-img" />
          ) : (
            <div class="stage-placeholder">
              <div class="stage-placeholder-title">{selectedShot ? selectedShot.title : "等待生成"}</div>
              <div class="stage-placeholder-desc">
                {selectedShot?.kind === "motion_card"
                  ? "纯代码 60fps 动效镜头（免费），可在右侧重绘或直接合成预演。"
                  : "可先生成 $0 预演片确认整体节奏，或在右侧试拍 480p 样片。"}
              </div>
              <button class="btn-subtle" disabled={busyAction !== null} onClick={onPreviewAnimatic}>
                <IconFilm size={13} /><span>{busyAction === "animatic" ? "合成预演中..." : "生成 $0 预演"}</span>
              </button>
            </div>
          )}

          {safeZone === "douyin_9x16" && (
            <>
              <div class="safe-guide-douyin-top">顶部状态避让 12%</div>
              <div class="safe-guide-douyin-bottom">底部文案与挂载避让 22%</div>
              <div class="safe-guide-douyin-right">互动区 14%</div>
            </>
          )}
          {safeZone === "subtitle_16x9" && <div class="safe-guide-box"><span class="safe-guide-tag mono">16:9 SAFE 90%</span></div>}
          {safeZone === "cinema_21x9" && <><div class="safe-guide-cinema-top mono">2.39:1 LETTERBOX</div><div class="safe-guide-cinema-bot" /></>}

          {selectedShot && (
            <div class="viewport-hud-tl mono">
              <span class="hud-tag">
                {selectedShot.kind === "motion_card"
                  ? `code · ${selectedShot.motion_template || "motion"}`
                  : `${selectedShot.model} · ${activeTake ? (isDraftTake ? "480p 样片" : activeTake.resolution || selectedShot.resolution) : selectedShot.resolution}`}
                {activeTake ? (selectedShot.kind === "motion_card" ? " · 免费" : ` · ${currencySymbol}${activeTake.charged_amount.toFixed(2)}`) : ""}
              </span>
            </div>
          )}

          {showSubtitle && selectedShot?.dialogue && (
            <div class={`subtitle-bar ${safeZone === "douyin_9x16" || project.aspect_ratio === "9:16" ? "vertical-safe" : ""}`}>
              {selectedShot.dialogue}
            </div>
          )}
        </div>
      </div>

      <div class="transport-bar">
        <button class="play-btn" onClick={togglePlay} disabled={!videoUrl} title="播放 / 暂停 (Space)" aria-label="播放或暂停">
          {isPlaying ? <IconPause size={11} /> : <IconPlay size={11} />}
        </button>

        <span class="timecode mono">{formatTimeMMSS(currentTime)} / {formatTimeMMSS(duration || selectedShot?.duration || 0)}</span>

        <div class="scrubber-wrap">
          <input
            type="range" class="scrubber-input" min={0} max={Math.max(1, duration || selectedShot?.duration || 1)}
            step={0.05} value={currentTime} disabled={!videoUrl} aria-label="播放进度"
            onInput={(e) => {
              const val = parseFloat((e.currentTarget as HTMLInputElement).value);
              if (videoRef.current) videoRef.current.currentTime = val;
              setCurrentTime(val);
            }}
          />
        </div>

        <div class="transport-tools">
          <button class="transport-btn" onClick={() => setIsMuted((m) => !m)} title={isMuted ? "取消静音" : "静音"}>
            {isMuted ? <IconVolumeMute size={13} /> : <IconVolume size={13} />}
          </button>
          <button class="transport-btn mono" onClick={() => setPlaybackRate((r) => (r === 1 ? 1.5 : r === 1.5 ? 2 : 1))} title="切换倍速 (1x / 1.5x / 2x)">
            {playbackRate}x
          </button>
          <button class={`transport-btn ${playlistMode ? "active" : ""}`} onClick={() => (playlistMode ? setPlaylistMode(false) : startSeamlessPlaylist())} title="从头连续播放所有已就绪镜头">
            {playlistMode ? <IconStop size={11} /> : <IconPlaylist size={13} />}<span>连播</span>
          </button>
          <button class={`transport-btn ${showSubtitle ? "active" : ""}`} onClick={() => setShowSubtitle((v) => !v)} title="预览软字幕（← / → 切换镜头）">
            <IconSubtitles size={13} /><span>字幕</span>
          </button>
        </div>
      </div>
    </section>
  );
}
