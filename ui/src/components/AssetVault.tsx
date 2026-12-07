import type { ComponentChildren } from "preact";
import { useMemo, useRef, useState } from "preact/hooks";
import type { AnchorAsset, IPLibraryItem, PlatformPreset, StarterTemplate, VideoProject } from "../types";
import {
  IconCheck, IconImage, IconMic, IconPlus, IconScissors,
  IconSearch, IconStar, IconTrash, IconUpload, IconVideo,
} from "./Icons";
import { Modal } from "./shared";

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

interface CropVariant { local_path: string; width: number; height: number; media_url: string; }
interface CropCompareState {
  anchor: AnchorAsset; aspect: string; selectedMode: "crop" | "blur_pad";
  loading: boolean; crop: CropVariant | null; blur_pad: CropVariant | null;
}

const FILTER_OPTIONS = [["all", "全部"], ["image", "图片"], ["audio", "音频"], ["video", "视频"]] as const;
const ASPECT_OPTIONS = ["16:9", "9:16", "21:9", "1:1"] as const;
const CROP_OPTIONS = [
  { mode: "crop" as const, title: "居中智能裁切", alt: "Center Crop", desc: "满屏无留白，适合场景与中近景主体" },
  { mode: "blur_pad" as const, title: "毛玻璃留白填充", alt: "Blur Pad", desc: "完整保留原图边缘、包装与头顶空间" },
];

function AssetRow({
  type, url, name, meta, actions,
}: { type: string; url?: string | null; name: string; meta: ComponentChildren; actions: ComponentChildren }) {
  return (
    <div class="asset-row">
      <div class="asset-thumb">
        {type === "image" && url ? <img src={url} alt={name} />
          : type === "audio" ? <IconMic size={16} />
          : type === "video" ? <IconVideo size={16} />
          : <IconImage size={16} />}
      </div>
      <div class="asset-info">
        <div class="asset-name" title={name}>{name}</div>
        <div class="asset-meta-line">{meta}</div>
        <div class="asset-actions-row">{actions}</div>
      </div>
    </div>
  );
}

export function AssetVault({
  project, ipLibrary, starterTemplates, platformPresets, selectedPreset,
  mediaBaseUrl, busyAction, onChangePreset, onUploadedAnchor,
  onSelectTemplate, onRefresh, onRevealPath, onSaveCopy, onCompose, onNotify,
}: AssetVaultProps) {
  const [tab, setTab] = useState<"project" | "ip" | "templates">("project");
  const [searchQuery, setSearchQuery] = useState("");
  const [typeFilter, setTypeFilter] = useState<"all" | "image" | "audio" | "video">("all");
  const [dragOver, setDragOver] = useState(false);
  const [uploadPct, setUploadPct] = useState<number | null>(null);
  const [cropModal, setCropModal] = useState<CropCompareState | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const postMedia = async (path: string, body: Record<string, unknown>) =>
    (await fetch(`${mediaBaseUrl}${path}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    })).json();

  const handleFiles = async (files: FileList | null) => {
    if (!files?.length) return;
    if (!mediaBaseUrl) return onNotify("本地上传通道未连接，请在 Antigravity 中打开工作台");
    setUploadPct(6);
    try {
      const fd = new FormData();
      fd.append("file", files[0]);
      fd.append("target", tab === "ip" ? "ip_library" : "project");
      if (project?.project_dir) fd.append("project_dir", project.project_dir);

      const data = await new Promise<Record<string, unknown>>((resolve, reject) => {
        const xhr = new XMLHttpRequest();
        xhr.open("POST", `${mediaBaseUrl}/upload`);
        xhr.upload.onprogress = (ev) => {
          if (ev.lengthComputable) setUploadPct(Math.max(8, Math.min(96, Math.round((ev.loaded / ev.total) * 100))));
        };
        xhr.onload = () => {
          try {
            const parsed = JSON.parse(xhr.responseText || "{}");
            if (xhr.status >= 200 && xhr.status < 300 && parsed.ok) resolve(parsed);
            else reject(new Error(parsed.error || `HTTP ${xhr.status}`));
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
        await onUploadedAnchor(String(data.local_path), String(data.filename), String(data.asset_type || "image"), "crop");
        onNotify(`已添加参考素材：${String(data.filename)}`);
      }
    } catch (err) {
      onNotify(`上传失败：${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setTimeout(() => setUploadPct(null), 450);
    }
  };

  const runCropCompare = async (anchor: AnchorAsset, aspect: string, selectedMode: "crop" | "blur_pad" = "crop") => {
    setCropModal({ anchor, aspect, selectedMode, loading: true, crop: null, blur_pad: null });
    if (!mediaBaseUrl) {
      const mock = anchor.media_url ? { local_path: anchor.local_path, width: 1920, height: 1080, media_url: anchor.media_url } : null;
      return setCropModal({ anchor, aspect, selectedMode, loading: false, crop: mock, blur_pad: mock });
    }
    try {
      const data = await postMedia("/crop-compare", { local_path: anchor.local_path, aspect_ratio: aspect });
      if (!data.ok) throw new Error(data.error || "裁切预览失败");
      setCropModal({ anchor, aspect, selectedMode, loading: false, crop: data.crop, blur_pad: data.blur_pad });
    } catch (err) {
      setCropModal(null);
      onNotify(`裁切对比失败：${err instanceof Error ? err.message : String(err)}`);
    }
  };

  const saveToIPLibrary = async (anc: AnchorAsset) => {
    if (!mediaBaseUrl) return onNotify(`已收藏至常驻 IP 库：${anc.name}`);
    try {
      const data = await postMedia("/ip-library", {
        local_path: anc.local_path, name: anc.name, asset_type: anc.asset_type,
        asset_id: anc.asset_id, tags: [project?.track || "general"],
      });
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
    } catch { /* ignore */ }
  };

  const q = searchQuery.trim().toLowerCase();
  const matchFilter = (type: string, fields: string[]) =>
    (typeFilter === "all" || type === typeFilter) && (!q || fields.some((f) => f.toLowerCase().includes(q)));

  const filteredAnchors = useMemo(
    () => (project?.anchors || []).filter((a) => matchFilter(a.asset_type, [a.name, a.anchor_id, ...(a.tags || [])])),
    [project?.anchors, typeFilter, q]
  );
  const filteredIP = useMemo(
    () => ipLibrary.filter((it) => matchFilter(it.asset_type, [it.name, ...(it.tags || [])])),
    [ipLibrary, typeFilter, q]
  );

  const deliv = project?.deliverables;
  const slug = project?.slug || "avt";

  return (
    <aside class="col-left">
      <div class="pane-tabs">
        {([["project", "素材", project?.anchors?.length || 0], ["ip", "IP 库", ipLibrary.length], ["templates", "模板", null]] as const).map(
          ([key, label, count]) => (
            <button key={key} class={`pane-tab ${tab === key ? "active" : ""}`} onClick={() => setTab(key)}>
              <span>{label}</span>
              {count !== null && <span class="pane-tab-count mono">{count}</span>}
            </button>
          )
        )}
      </div>

      <div class="vault-scroll">
        {tab !== "templates" && (
          <div class="vault-controls">
            <div
              class={`dropzone ${dragOver ? "drag-over" : ""}`}
              onClick={() => fileInputRef.current?.click()}
              onDragOver={(e) => { e.preventDefault(); setDragOver(true); }}
              onDragLeave={() => setDragOver(false)}
              onDrop={(e) => { e.preventDefault(); setDragOver(false); handleFiles(e.dataTransfer?.files || null); }}
            >
              <input ref={fileInputRef} type="file" style={{ display: "none" }} accept="image/*,video/*,audio/*" onChange={(e) => handleFiles((e.currentTarget as HTMLInputElement).files)} />
              <div class="dropzone-title">
                <IconUpload size={13} />
                <span>{uploadPct !== null ? `正在导入 ${uploadPct}%` : "拖入参考图、视频或录音"}</span>
              </div>
              {uploadPct !== null ? (
                <div class="upload-progress-track"><div class="upload-progress-fill" style={{ width: `${uploadPct}%` }} /></div>
              ) : (
                <div class="dropzone-sub">支持图片、音视频 · 自动去重</div>
              )}
            </div>

            <div class="search-wrap">
              <span class="search-icon"><IconSearch size={13} /></span>
              <input type="search" class="search-input" placeholder="筛选素材" value={searchQuery} onInput={(e) => setSearchQuery((e.currentTarget as HTMLInputElement).value)} />
            </div>

            <div class="filter-seg">
              {FILTER_OPTIONS.map(([key, label]) => (
                <button key={key} class={`filter-seg-btn ${typeFilter === key ? "active" : ""}`} onClick={() => setTypeFilter(key)}>{label}</button>
              ))}
            </div>
          </div>
        )}

        {tab === "project" && (
          <div class="asset-list">
            {filteredAnchors.length === 0 ? (
              <div class="empty-note">
                {(project?.anchors || []).length === 0 ? "暂无参考素材。拖入角色定妆图、商品实拍图或人声样本后即可在镜头中绑定。" : "当前筛选条件下无匹配素材。"}
              </div>
            ) : filteredAnchors.map((anc) => (
              <AssetRow
                key={anc.anchor_id}
                type={anc.asset_type}
                url={anc.media_url}
                name={anc.name}
                meta={
                  <>
                    <span class={`dot ${anc.asset_id ? "ok" : ""}`} />
                    <span>{anc.asset_type === "audio" ? "声音" : anc.asset_type === "video" ? "视频" : "视觉"}</span>
                    <span>·</span>
                    <span>{anc.asset_id ? (anc.reused_from_cache ? "已复用" : "已同步") : "本地"}</span>
                  </>
                }
                actions={
                  <>
                    {anc.asset_type === "image" && (
                      <button class="btn-link" onClick={() => runCropCompare(anc, project?.aspect_ratio || "16:9", anc.crop_mode === "blur_pad" ? "blur_pad" : "crop")}>
                        <IconScissors size={11} /><span>裁切</span>
                      </button>
                    )}
                    <button class="btn-link" onClick={() => saveToIPLibrary(anc)}><IconStar size={11} /><span>存 IP</span></button>
                  </>
                }
              />
            ))}
          </div>
        )}

        {tab === "ip" && (
          <div class="asset-list">
            {filteredIP.length === 0 ? (
              <div class="empty-note">
                {ipLibrary.length === 0 ? "暂无常驻 IP 素材。可在素材列表中将角色、音色或品牌视觉存为跨工程复用资产。" : "无匹配的常驻 IP 素材。"}
              </div>
            ) : filteredIP.map((it) => (
              <AssetRow
                key={it.id}
                type={it.asset_type}
                url={it.media_url}
                name={it.name}
                meta={<span>{(it.tags || []).slice(0, 2).join(" · ") || it.asset_type}</span>}
                actions={
                  <>
                    {project && (
                      <button class="btn-link" onClick={() => onUploadedAnchor(it.local_path, it.name, it.asset_type, "crop")}>
                        <IconPlus size={11} /><span>引入</span>
                      </button>
                    )}
                    <button class="btn-link danger" onClick={() => deleteIPItem(it.id)}><IconTrash size={11} /><span>移除</span></button>
                  </>
                }
              />
            ))}
          </div>
        )}

        {tab === "templates" && (
          <div class="asset-list">
            {starterTemplates.map((tpl) => (
              <button key={tpl.id} class="tpl-row" disabled={busyAction !== null} onClick={() => onSelectTemplate(tpl.id)}>
                <div class="tpl-row-top"><span>{tpl.badge}</span><span class="mono">{tpl.aspect_ratio}</span></div>
                <div class="tpl-row-title">{tpl.title}</div>
                <div class="tpl-row-sub">{tpl.subtitle}</div>
              </button>
            ))}
          </div>
        )}
      </div>

      <div class="delivery-rack">
        <div class="delivery-head">
          <span>交付与预设</span>
          <span class="mono" style={{ fontSize: "10px", color: "var(--text-tertiary)", fontWeight: 500 }}>
            {project?.aspect_ratio || "16:9"} · {project?.resolution || "1080p"}
          </span>
        </div>

        <select class="studio-select" value={selectedPreset} onChange={(e) => onChangePreset((e.currentTarget as HTMLSelectElement).value)} title="发布平台预设（画幅、码率、EBU 响度）">
          <option value="">工程原生规格</option>
          {platformPresets.map((p) => <option key={p.id} value={p.id}>{p.label}</option>)}
        </select>

        {deliv?.subtitled_mp4 ? (
          <div class="delivery-list">
            <div class="delivery-row">
              <span class="delivery-row-name">含字幕成片.mp4</span>
              <span class="delivery-links">
                <button class="btn-link" onClick={() => onRevealPath(deliv.subtitled_mp4!)}>定位</button>
                <button class="btn-link" onClick={() => onSaveCopy(deliv.subtitled_mp4!, `${slug}_subtitled.mp4`)}>存桌面</button>
              </span>
            </div>
            {deliv.clean_mp4 && (
              <div class="delivery-row">
                <span class="delivery-row-name">母片与字幕</span>
                <span class="delivery-links">
                  <button class="btn-link" onClick={() => onRevealPath(deliv.clean_mp4!)}>母片</button>
                  {deliv.srt_path && <button class="btn-link mono" onClick={() => onSaveCopy(deliv.srt_path!, `${slug}.srt`)}>SRT</button>}
                  {deliv.vtt_path && <button class="btn-link mono" onClick={() => onSaveCopy(deliv.vtt_path!, `${slug}.vtt`)}>VTT</button>}
                </span>
              </div>
            )}
            {deliv.cover_jpg && (
              <div class="delivery-row">
                <span class="delivery-row-name">封面 cover.jpg</span>
                <span class="delivery-links">
                  <button class="btn-link" onClick={() => onRevealPath(deliv.cover_jpg!)}>定位</button>
                  <button class="btn-link" onClick={() => onSaveCopy(deliv.cover_jpg!, `${slug}_cover.jpg`)}>存桌面</button>
                </span>
              </div>
            )}
            {deliv.animatic_mp4 && (
              <div class="delivery-row">
                <span class="delivery-row-name">$0 预演片</span>
                <button class="btn-link" onClick={() => onRevealPath(deliv.animatic_mp4!)}>定位</button>
              </div>
            )}
            {deliv.chapter_pack && deliv.chapter_pack.length > 0 && (
              <div class="delivery-row">
                <span class="delivery-row-name">分章节包 ({deliv.chapter_pack.length})</span>
                <button class="btn-link" onClick={() => onRevealPath(deliv.chapter_pack![0].path)}>目录</button>
              </div>
            )}
          </div>
        ) : (
          <div class="delivery-row">
            <span>尚未导出成片</span>
            <button class="btn-link accent" disabled={!project || busyAction !== null} onClick={onCompose}>立即合成</button>
          </div>
        )}
      </div>

      {cropModal && (
        <Modal
          title="首帧构图适配"
          icon={<IconScissors size={14} />}
          wide
          onClose={() => setCropModal(null)}
          footerEnd
          footer={
            <>
              <button class="btn-subtle" onClick={() => setCropModal(null)}>取消</button>
              <button
                class="btn-primary"
                disabled={cropModal.loading}
                onClick={async () => {
                  const chosen = cropModal[cropModal.selectedMode];
                  if (chosen?.local_path) {
                    await onUploadedAnchor(chosen.local_path, `${cropModal.anchor.name} (${cropModal.aspect})`, "image", cropModal.selectedMode);
                    onNotify(`已应用 ${cropModal.aspect} 首帧方案`);
                  }
                  setCropModal(null);
                }}
              >
                <IconCheck size={13} /><span>应用方案</span>
              </button>
            </>
          }
        >
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "8px", flexWrap: "wrap" }}>
            <span style={{ fontSize: "11.5px", color: "var(--text-secondary)" }}>对比居中裁切与毛玻璃留白，避免人物头顶或商品包装被裁切。</span>
            <div style={{ display: "flex", gap: "4px" }}>
              {ASPECT_OPTIONS.map((ar) => (
                <button key={ar} class={`btn-subtle mono ${cropModal.aspect === ar ? "active" : ""}`} onClick={() => runCropCompare(cropModal.anchor, ar, cropModal.selectedMode)}>
                  {ar}
                </button>
              ))}
            </div>
          </div>

          {cropModal.loading ? (
            <div style={{ padding: "32px", textAlign: "center", color: "var(--text-tertiary)" }}>正在生成适配预览...</div>
          ) : (
            <div class="compare-grid">
              {CROP_OPTIONS.map((opt) => {
                const variant = cropModal[opt.mode];
                return (
                  <button key={opt.mode} class={`compare-option ${cropModal.selectedMode === opt.mode ? "selected" : ""}`} onClick={() => setCropModal({ ...cropModal, selectedMode: opt.mode })}>
                    <div class="compare-opt-head">
                      <span>{opt.title}</span>
                      <span class="mono" style={{ fontSize: "10.5px", color: "var(--text-tertiary)" }}>{variant ? `${variant.width}×${variant.height}` : ""}</span>
                    </div>
                    <div class="compare-media">
                      {variant?.media_url && <img src={`${variant.media_url}${variant.media_url.startsWith("http") ? `&t=${Date.now()}` : ""}`} alt={opt.alt} />}
                    </div>
                    <div class="compare-desc">{opt.desc}</div>
                  </button>
                );
              })}
            </div>
          )}
        </Modal>
      )}
    </aside>
  );
}
