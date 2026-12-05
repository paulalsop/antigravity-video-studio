import { useMemo, useRef, useState } from "preact/hooks";
import type { AnchorAsset, IPLibraryItem, PlatformPreset, StarterTemplate, VideoProject } from "../types";
import {
  IconCheck,
  IconClose,
  IconImage,
  IconMic,
  IconPlus,
  IconScissors,
  IconSearch,
  IconStar,
  IconTrash,
  IconUpload,
  IconVideo,
} from "./Icons";

interface AssetVaultProps {
  project: VideoProject | null;
  ipLibrary: IPLibraryItem[];
  starterTemplates: StarterTemplate[];
  platformPresets: PlatformPreset[];
  selectedPreset: string;
  mediaBaseUrl: string;
  busyAction: string | null;
  onChangePreset: (presetId: string) => void;
  onUploadedAnchor: (localPath: string, name: string, assetType: string, cropMode: string) => Promise<void>;
  onSelectTemplate: (templateId: string) => Promise<void>;
  onRefresh: () => Promise<void>;
  onRevealPath: (path: string) => Promise<void>;
  onSaveCopy: (path: string, filename: string) => Promise<void>;
  onCompose: () => Promise<void>;
  onNotify: (msg: string) => void;
}

interface CropCompareState {
  anchor: AnchorAsset;
  aspect: string;
  selectedMode: "crop" | "blur_pad";
  loading: boolean;
  crop: { local_path: string; width: number; height: number; media_url: string } | null;
  blur_pad: { local_path: string; width: number; height: number; media_url: string } | null;
}

export function AssetVault({
  project,
  ipLibrary,
  starterTemplates,
  platformPresets,
  selectedPreset,
  mediaBaseUrl,
  busyAction,
  onChangePreset,
  onUploadedAnchor,
  onSelectTemplate,
  onRefresh,
  onRevealPath,
  onSaveCopy,
  onCompose,
  onNotify,
}: AssetVaultProps) {
  const [tab, setTab] = useState<"project" | "ip" | "templates">("project");
  const [searchQuery, setSearchQuery] = useState("");
  const [typeFilter, setTypeFilter] = useState<"all" | "image" | "audio" | "video">("all");
  const [dragOver, setDragOver] = useState(false);
  const [uploadPct, setUploadPct] = useState<number | null>(null);
  const [cropModal, setCropModal] = useState<CropCompareState | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const handleFiles = async (files: FileList | null) => {
    if (!files || files.length === 0) return;
    if (!mediaBaseUrl) {
      onNotify("本地上传通道未连接，请在 Antigravity 中打开工作台");
      return;
    }
    const file = files[0];
    setUploadPct(6);
    try {
      const fd = new FormData();
      fd.append("file", file);
      fd.append("target", tab === "ip" ? "ip_library" : "project");
      if (project?.project_dir) fd.append("project_dir", project.project_dir);

      const data = await new Promise<Record<string, unknown>>((resolve, reject) => {
        const xhr = new XMLHttpRequest();
        xhr.open("POST", `${mediaBaseUrl}/upload`);
        xhr.upload.onprogress = (ev) => {
          if (ev.lengthComputable) {
            setUploadPct(Math.max(8, Math.min(96, Math.round((ev.loaded / ev.total) * 100))));
          }
        };
        xhr.onload = () => {
          try {
            const parsed = JSON.parse(xhr.responseText || "{}");
            if (xhr.status >= 200 && xhr.status < 300 && parsed.ok) {
              resolve(parsed);
            } else {
              reject(new Error(parsed.error || `HTTP ${xhr.status}`));
            }
          } catch {
            reject(new Error(`响应解析失败 (${xhr.status})`));
          }
        };
        xhr.onerror = () => reject(new Error("无法连接本地媒体服务"));
        xhr.send(fd);
      });

      setUploadPct(100);
      if (tab === "ip") {
        onNotify(`已存入常驻 IP 库：${String(data.filename)}`);
        await onRefresh();
      } else if (project) {
        await onUploadedAnchor(
          String(data.local_path),
          String(data.filename),
          String(data.asset_type || "image"),
          "crop"
        );
        onNotify(`已添加参考素材：${String(data.filename)}`);
      }
    } catch (err) {
      onNotify(`上传失败：${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setTimeout(() => setUploadPct(null), 450);
    }
  };

  const runCropCompare = async (
    anchor: AnchorAsset,
    aspect: string,
    preferredMode: "crop" | "blur_pad" = "crop"
  ) => {
    setCropModal({
      anchor,
      aspect,
      selectedMode: preferredMode,
      loading: true,
      crop: null,
      blur_pad: null,
    });
    if (!mediaBaseUrl) {
      setCropModal({
        anchor,
        aspect,
        selectedMode: preferredMode,
        loading: false,
        crop: anchor.media_url
          ? { local_path: anchor.local_path, width: 1920, height: 1080, media_url: anchor.media_url }
          : null,
        blur_pad: anchor.media_url
          ? { local_path: anchor.local_path, width: 1920, height: 1080, media_url: anchor.media_url }
          : null,
      });
      return;
    }
    try {
      const resp = await fetch(`${mediaBaseUrl}/crop-compare`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ local_path: anchor.local_path, aspect_ratio: aspect }),
      });
      const data = await resp.json();
      if (!data.ok) throw new Error(data.error || "裁切预览失败");
      setCropModal({
        anchor,
        aspect,
        selectedMode: preferredMode,
        loading: false,
        crop: data.crop,
        blur_pad: data.blur_pad,
      });
    } catch (err) {
      setCropModal(null);
      onNotify(`裁切对比失败：${err instanceof Error ? err.message : String(err)}`);
    }
  };

  const saveToIPLibrary = async (anc: AnchorAsset) => {
    if (!mediaBaseUrl) {
      onNotify(`已收藏至常驻 IP 库：${anc.name}`);
      return;
    }
    try {
      const resp = await fetch(`${mediaBaseUrl}/ip-library`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          local_path: anc.local_path,
          name: anc.name,
          asset_type: anc.asset_type,
          asset_id: anc.asset_id,
          tags: [project?.track || "general"],
        }),
      });
      const data = await resp.json();
      if (data.ok) {
        onNotify(`已收藏至常驻 IP 库：${anc.name}`);
        await onRefresh();
      }
    } catch (err) {
      onNotify(`收藏失败：${err instanceof Error ? err.message : String(err)}`);
    }
  };

  const deleteIPItem = async (id: string) => {
    if (!mediaBaseUrl) return;
    try {
      await fetch(`${mediaBaseUrl}/ip-library/${id}`, { method: "DELETE" });
      await onRefresh();
    } catch {
      // ignore
    }
  };

  const q = searchQuery.trim().toLowerCase();

  const filteredAnchors = useMemo(() => {
    return (project?.anchors || []).filter((anc) => {
      if (typeFilter !== "all" && anc.asset_type !== typeFilter) return false;
      if (!q) return true;
      return (
        anc.name.toLowerCase().includes(q) ||
        anc.anchor_id.toLowerCase().includes(q) ||
        (anc.tags || []).some((t) => t.toLowerCase().includes(q))
      );
    });
  }, [project?.anchors, typeFilter, q]);

  const filteredIP = useMemo(() => {
    return ipLibrary.filter((it) => {
      if (typeFilter !== "all" && it.asset_type !== typeFilter) return false;
      if (!q) return true;
      return (
        it.name.toLowerCase().includes(q) ||
        (it.tags || []).some((t) => t.toLowerCase().includes(q))
      );
    });
  }, [ipLibrary, typeFilter, q]);

  const deliv = project?.deliverables;

  return (
    <aside class="col-left">
      <div class="pane-tabs">
        <button
          class={`pane-tab ${tab === "project" ? "active" : ""}`}
          onClick={() => setTab("project")}
        >
          <span>素材</span>
          <span class="pane-tab-count mono">{project?.anchors?.length || 0}</span>
        </button>
        <button
          class={`pane-tab ${tab === "ip" ? "active" : ""}`}
          onClick={() => setTab("ip")}
        >
          <span>IP 库</span>
          <span class="pane-tab-count mono">{ipLibrary.length}</span>
        </button>
        <button
          class={`pane-tab ${tab === "templates" ? "active" : ""}`}
          onClick={() => setTab("templates")}
        >
          <span>模板</span>
        </button>
      </div>

      <div class="vault-scroll">
        {tab !== "templates" && (
          <div class="vault-controls">
            <div
              class={`dropzone ${dragOver ? "drag-over" : ""}`}
              onClick={() => fileInputRef.current?.click()}
              onDragOver={(e) => {
                e.preventDefault();
                setDragOver(true);
              }}
              onDragLeave={() => setDragOver(false)}
              onDrop={(e) => {
                e.preventDefault();
                setDragOver(false);
                handleFiles(e.dataTransfer?.files || null);
              }}
            >
              <input
                ref={fileInputRef}
                type="file"
                style={{ display: "none" }}
                accept="image/*,video/*,audio/*"
                onChange={(e) => handleFiles((e.currentTarget as HTMLInputElement).files)}
              />
              <div class="dropzone-title">
                <IconUpload size={13} />
                <span>{uploadPct !== null ? `正在导入 ${uploadPct}%` : "拖入参考图、视频或录音"}</span>
              </div>
              {uploadPct !== null ? (
                <div class="upload-progress-track">
                  <div class="upload-progress-fill" style={{ width: `${uploadPct}%` }} />
                </div>
              ) : (
                <div class="dropzone-sub">支持图片、音视频 · 自动去重</div>
              )}
            </div>

            <div class="search-wrap">
              <span class="search-icon">
                <IconSearch size={13} />
              </span>
              <input
                type="search"
                class="search-input"
                placeholder="筛选素材"
                value={searchQuery}
                onInput={(e) => setSearchQuery((e.currentTarget as HTMLInputElement).value)}
              />
            </div>

            <div class="filter-seg">
              {(
                [
                  ["all", "全部"],
                  ["image", "图片"],
                  ["audio", "音频"],
                  ["video", "视频"],
                ] as const
              ).map(([key, label]) => (
                <button
                  key={key}
                  class={`filter-seg-btn ${typeFilter === key ? "active" : ""}`}
                  onClick={() => setTypeFilter(key)}
                >
                  {label}
                </button>
              ))}
            </div>
          </div>
        )}

        {tab === "project" && (
          <div class="asset-list">
            {filteredAnchors.length === 0 ? (
              <div class="empty-note">
                {(project?.anchors || []).length === 0
                  ? "暂无参考素材。拖入角色定妆图、商品实拍图或人声样本后即可在镜头中绑定。"
                  : "当前筛选条件下无匹配素材。"}
              </div>
            ) : (
              filteredAnchors.map((anc) => (
                <div key={anc.anchor_id} class="asset-row">
                  <div class="asset-thumb">
                    {anc.asset_type === "image" && anc.media_url ? (
                      <img src={anc.media_url} alt={anc.name} />
                    ) : anc.asset_type === "audio" ? (
                      <IconMic size={16} />
                    ) : anc.asset_type === "video" ? (
                      <IconVideo size={16} />
                    ) : (
                      <IconImage size={16} />
                    )}
                  </div>
                  <div class="asset-info">
                    <div class="asset-name" title={anc.name}>
                      {anc.name}
                    </div>
                    <div class="asset-meta-line">
                      <span class={`dot ${anc.asset_id ? "ok" : ""}`} />
                      <span>{anc.asset_type === "audio" ? "声音" : anc.asset_type === "video" ? "视频" : "视觉"}</span>
                      <span>·</span>
                      <span>{anc.asset_id ? (anc.reused_from_cache ? "已复用" : "已同步") : "本地"}</span>
                    </div>
                    <div class="asset-actions-row">
                      {anc.asset_type === "image" && (
                        <button
                          class="btn-link"
                          onClick={() =>
                            runCropCompare(
                              anc,
                              project?.aspect_ratio || "16:9",
                              anc.crop_mode === "blur_pad" ? "blur_pad" : "crop"
                            )
                          }
                        >
                          <IconScissors size={11} />
                          <span>裁切</span>
                        </button>
                      )}
                      <button class="btn-link" onClick={() => saveToIPLibrary(anc)}>
                        <IconStar size={11} />
                        <span>存 IP</span>
                      </button>
                    </div>
                  </div>
                </div>
              ))
            )}
          </div>
        )}

        {tab === "ip" && (
          <div class="asset-list">
            {filteredIP.length === 0 ? (
              <div class="empty-note">
                {ipLibrary.length === 0
                  ? "暂无常驻 IP 素材。可在素材列表中将角色、音色或品牌视觉存为跨工程复用资产。"
                  : "无匹配的常驻 IP 素材。"}
              </div>
            ) : (
              filteredIP.map((it) => (
                <div key={it.id} class="asset-row">
                  <div class="asset-thumb">
                    {it.asset_type === "image" && it.media_url ? (
                      <img src={it.media_url} alt={it.name} />
                    ) : it.asset_type === "audio" ? (
                      <IconMic size={16} />
                    ) : (
                      <IconImage size={16} />
                    )}
                  </div>
                  <div class="asset-info">
                    <div class="asset-name" title={it.name}>
                      {it.name}
                    </div>
                    <div class="asset-meta-line">
                      <span>{(it.tags || []).slice(0, 2).join(" · ") || it.asset_type}</span>
                    </div>
                    <div class="asset-actions-row">
                      {project && (
                        <button
                          class="btn-link"
                          onClick={() => onUploadedAnchor(it.local_path, it.name, it.asset_type, "crop")}
                        >
                          <IconPlus size={11} />
                          <span>引入</span>
                        </button>
                      )}
                      <button class="btn-link danger" onClick={() => deleteIPItem(it.id)}>
                        <IconTrash size={11} />
                        <span>移除</span>
                      </button>
                    </div>
                  </div>
                </div>
              ))
            )}
          </div>
        )}

        {tab === "templates" && (
          <div class="asset-list">
            {starterTemplates.map((tpl) => (
              <button
                key={tpl.id}
                class="tpl-row"
                disabled={busyAction !== null}
                onClick={() => onSelectTemplate(tpl.id)}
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
        )}
      </div>

      {/* Pinned Delivery Rack */}
      <div class="delivery-rack">
        <div class="delivery-head">
          <span>交付与预设</span>
          <span class="mono" style={{ fontSize: "10px", color: "var(--text-tertiary)", fontWeight: 500 }}>
            {project?.aspect_ratio || "16:9"} · {project?.resolution || "1080p"}
          </span>
        </div>

        <select
          class="studio-select"
          value={selectedPreset}
          onChange={(e) => onChangePreset((e.currentTarget as HTMLSelectElement).value)}
          title="发布平台预设（画幅、码率、EBU 响度）"
        >
          <option value="">工程原生规格</option>
          {platformPresets.map((p) => (
            <option key={p.id} value={p.id}>
              {p.label}
            </option>
          ))}
        </select>

        {deliv?.subtitled_mp4 ? (
          <div class="delivery-list">
            <div class="delivery-row">
              <span class="delivery-row-name">含字幕成片.mp4</span>
              <span class="delivery-links">
                <button class="btn-link" onClick={() => onRevealPath(deliv.subtitled_mp4!)}>
                  定位
                </button>
                <button
                  class="btn-link"
                  onClick={() => onSaveCopy(deliv.subtitled_mp4!, `${project?.slug || "avt"}_subtitled.mp4`)}
                >
                  存桌面
                </button>
              </span>
            </div>
            {deliv.clean_mp4 && (
              <div class="delivery-row">
                <span class="delivery-row-name">母片与字幕</span>
                <span class="delivery-links">
                  <button class="btn-link" onClick={() => onRevealPath(deliv.clean_mp4!)}>
                    母片
                  </button>
                  {deliv.srt_path && (
                    <button
                      class="btn-link mono"
                      onClick={() => onSaveCopy(deliv.srt_path!, `${project?.slug || "avt"}.srt`)}
                    >
                      SRT
                    </button>
                  )}
                  {deliv.vtt_path && (
                    <button
                      class="btn-link mono"
                      onClick={() => onSaveCopy(deliv.vtt_path!, `${project?.slug || "avt"}.vtt`)}
                    >
                      VTT
                    </button>
                  )}
                </span>
              </div>
            )}
            {deliv.cover_jpg && (
              <div class="delivery-row">
                <span class="delivery-row-name">封面 cover.jpg</span>
                <span class="delivery-links">
                  <button class="btn-link" onClick={() => onRevealPath(deliv.cover_jpg!)}>
                    定位
                  </button>
                  <button
                    class="btn-link"
                    onClick={() => onSaveCopy(deliv.cover_jpg!, `${project?.slug || "avt"}_cover.jpg`)}
                  >
                    存桌面
                  </button>
                </span>
              </div>
            )}
            {deliv.animatic_mp4 && (
              <div class="delivery-row">
                <span class="delivery-row-name">$0 预演片</span>
                <button class="btn-link" onClick={() => onRevealPath(deliv.animatic_mp4!)}>
                  定位
                </button>
              </div>
            )}
            {deliv.chapter_pack && deliv.chapter_pack.length > 0 && (
              <div class="delivery-row">
                <span class="delivery-row-name">分章节包 ({deliv.chapter_pack.length})</span>
                <button class="btn-link" onClick={() => onRevealPath(deliv.chapter_pack![0].path)}>
                  目录
                </button>
              </div>
            )}
          </div>
        ) : (
          <div class="delivery-row">
            <span>尚未导出成片</span>
            <button
              class="btn-link accent"
              disabled={!project || busyAction !== null}
              onClick={onCompose}
            >
              立即合成
            </button>
          </div>
        )}
      </div>

      {/* First-Frame Crop Comparison Modal */}
      {cropModal && (
        <div class="modal-backdrop" onClick={() => setCropModal(null)}>
          <div class="modal-card modal-wide" onClick={(e) => e.stopPropagation()}>
            <div class="modal-header">
              <div class="modal-title">
                <IconScissors size={14} />
                <span>首帧构图适配</span>
              </div>
              <button class="btn-icon-only" onClick={() => setCropModal(null)} aria-label="关闭">
                <IconClose size={14} />
              </button>
            </div>

            <div class="modal-body">
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "8px", flexWrap: "wrap" }}>
                <span style={{ fontSize: "11.5px", color: "var(--text-secondary)" }}>
                  对比居中裁切与毛玻璃留白，避免人物头顶或商品包装被裁切。
                </span>
                <div style={{ display: "flex", gap: "4px" }}>
                  {(["16:9", "9:16", "21:9", "1:1"] as const).map((ar) => (
                    <button
                      key={ar}
                      class={`btn-subtle mono ${cropModal.aspect === ar ? "active" : ""}`}
                      onClick={() => runCropCompare(cropModal.anchor, ar, cropModal.selectedMode)}
                    >
                      {ar}
                    </button>
                  ))}
                </div>
              </div>

              {cropModal.loading ? (
                <div style={{ padding: "32px", textAlign: "center", color: "var(--text-tertiary)" }}>
                  正在生成适配预览...
                </div>
              ) : (
                <div class="compare-grid">
                  <button
                    class={`compare-option ${cropModal.selectedMode === "crop" ? "selected" : ""}`}
                    onClick={() => setCropModal({ ...cropModal, selectedMode: "crop" })}
                  >
                    <div class="compare-opt-head">
                      <span>居中智能裁切</span>
                      <span class="mono" style={{ fontSize: "10.5px", color: "var(--text-tertiary)" }}>
                        {cropModal.crop ? `${cropModal.crop.width}×${cropModal.crop.height}` : ""}
                      </span>
                    </div>
                    <div class="compare-media">
                      {cropModal.crop?.media_url && (
                        <img
                          src={`${cropModal.crop.media_url}${cropModal.crop.media_url.startsWith("http") ? `&t=${Date.now()}` : ""}`}
                          alt="Center Crop"
                        />
                      )}
                    </div>
                    <div class="compare-desc">满屏无留白，适合场景与中近景主体</div>
                  </button>

                  <button
                    class={`compare-option ${cropModal.selectedMode === "blur_pad" ? "selected" : ""}`}
                    onClick={() => setCropModal({ ...cropModal, selectedMode: "blur_pad" })}
                  >
                    <div class="compare-opt-head">
                      <span>毛玻璃留白填充</span>
                      <span class="mono" style={{ fontSize: "10.5px", color: "var(--text-tertiary)" }}>
                        {cropModal.blur_pad ? `${cropModal.blur_pad.width}×${cropModal.blur_pad.height}` : ""}
                      </span>
                    </div>
                    <div class="compare-media">
                      {cropModal.blur_pad?.media_url && (
                        <img
                          src={`${cropModal.blur_pad.media_url}${cropModal.blur_pad.media_url.startsWith("http") ? `&t=${Date.now()}` : ""}`}
                          alt="Blur Pad"
                        />
                      )}
                    </div>
                    <div class="compare-desc">完整保留原图边缘、包装与头顶空间</div>
                  </button>
                </div>
              )}
            </div>

            <div class="modal-footer end">
              <button class="btn-subtle" onClick={() => setCropModal(null)}>
                取消
              </button>
              <button
                class="btn-primary"
                disabled={cropModal.loading}
                onClick={async () => {
                  const chosen = cropModal.selectedMode === "blur_pad" ? cropModal.blur_pad : cropModal.crop;
                  if (chosen?.local_path) {
                    await onUploadedAnchor(
                      chosen.local_path,
                      `${cropModal.anchor.name} (${cropModal.aspect})`,
                      "image",
                      cropModal.selectedMode
                    );
                    onNotify(`已应用 ${cropModal.aspect} 首帧方案`);
                  }
                  setCropModal(null);
                }}
              >
                <IconCheck size={13} />
                <span>应用方案</span>
              </button>
            </div>
          </div>
        </div>
      )}
    </aside>
  );
}
