import { useRef, useState } from "preact/hooks";
import type { AnchorAsset, IPLibraryItem, StarterTemplate, VideoProject } from "../types";

interface AssetVaultProps {
  project: VideoProject | null;
  ipLibrary: IPLibraryItem[];
  starterTemplates: StarterTemplate[];
  mediaBaseUrl: string;
  busyAction: string | null;
  onUploadedAnchor: (localPath: string, name: string, assetType: string, cropMode: string) => Promise<void>;
  onSelectTemplate: (templateId: string) => Promise<void>;
  onRefresh: () => Promise<void>;
  onRevealPath: (path: string) => Promise<void>;
  onSaveCopy: (path: string, filename: string) => Promise<void>;
  onCompose: () => Promise<void>;
  onNotify: (msg: string) => void;
}

export function AssetVault({
  project,
  ipLibrary,
  starterTemplates,
  mediaBaseUrl,
  busyAction,
  onUploadedAnchor,
  onSelectTemplate,
  onRefresh,
  onRevealPath,
  onSaveCopy,
  onCompose,
  onNotify,
}: AssetVaultProps) {
  const [tab, setTab] = useState<"project" | "ip" | "templates">("project");
  const [dragOver, setDragOver] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [cropModal, setCropModal] = useState<{
    anchor: AnchorAsset;
    mode: "crop" | "blur_pad";
    aspect: string;
    previewUrl: string | null;
    croppedPath: string | null;
  } | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const handleFiles = async (files: FileList | null) => {
    if (!files || files.length === 0) return;
    const file = files[0];
    setUploading(true);
    try {
      const fd = new FormData();
      fd.append("file", file);
      fd.append("target", tab === "ip" ? "ip_library" : "project");
      if (project?.project_dir) fd.append("project_dir", project.project_dir);
      const resp = await fetch(`${mediaBaseUrl}/upload`, { method: "POST", body: fd });
      const data = await resp.json();
      if (!data.ok) throw new Error(data.error || "Upload failed");

      if (tab === "ip") {
        onNotify(`已存入全局常驻 IP 资产库：${data.filename}`);
        await onRefresh();
      } else if (project) {
        await onUploadedAnchor(data.local_path, data.filename, data.asset_type || "image", "crop");
        onNotify(`已上传并计算 SHA256：${data.filename}`);
      }
    } catch (err) {
      onNotify(`上传失败：${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setUploading(false);
    }
  };

  const runCropPreview = async (
    anchor: AnchorAsset,
    aspect: string,
    mode: "crop" | "blur_pad"
  ) => {
    try {
      const resp = await fetch(`${mediaBaseUrl}/crop-preview`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          local_path: anchor.local_path,
          aspect_ratio: aspect,
          mode,
        }),
      });
      const data = await resp.json();
      if (!data.ok) throw new Error(data.error || "Crop preview failed");
      setCropModal({
        anchor,
        mode,
        aspect,
        previewUrl: data.media_url,
        croppedPath: data.local_path,
      });
    } catch (err) {
      onNotify(`裁切预览失败：${err instanceof Error ? err.message : String(err)}`);
    }
  };

  const saveToIPLibrary = async (anc: AnchorAsset) => {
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
        onNotify(`已将「${anc.name}」收藏为全局常驻 IP！`);
        await onRefresh();
      }
    } catch (err) {
      onNotify(`收藏失败：${err instanceof Error ? err.message : String(err)}`);
    }
  };

  const deleteIPItem = async (id: string) => {
    try {
      await fetch(`${mediaBaseUrl}/ip-library/${id}`, { method: "DELETE" });
      await onRefresh();
    } catch {
      // ignore
    }
  };

  const deliv = project?.deliverables;

  return (
    <aside class="col-left">
      <div class="seg-tabs">
        <button
          class={`seg-tab ${tab === "project" ? "active" : ""}`}
          onClick={() => setTab("project")}
        >
          本片素材 ({project?.anchors?.length || 0})
        </button>
        <button
          class={`seg-tab ${tab === "ip" ? "active" : ""}`}
          onClick={() => setTab("ip")}
        >
          常驻IP库 ({ipLibrary.length})
        </button>
        <button
          class={`seg-tab ${tab === "templates" ? "active" : ""}`}
          onClick={() => setTab("templates")}
        >
          赛道模板
        </button>
      </div>

      {tab !== "templates" && (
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
            {uploading ? "⏳ 正在高速写入本地工程..." : "＋ 拖拽上传图片 / 参考视频 / 录音"}
          </div>
          <div class="dropzone-sub">
            直连本地 127.0.0.1 高速通道 · 自动计算 SHA256
            <br />
            首帧图支持 16:9 / 9:16 智能安全裁切预览
          </div>
        </div>
      )}

      {tab === "project" && (
        <>
          <div class="sec-label">
            <span>已绑定视觉与声音锚点</span>
            <span style={{ color: "var(--accent-green)" }}>SHA256 去重复用</span>
          </div>

          <div class="asset-list">
            {(project?.anchors || []).length === 0 ? (
              <div style={{ fontSize: "11px", color: "var(--text-muted)", padding: "8px 4px" }}>
                尚未上传参考素材。拖入商品实拍图、角色定妆图或 8 秒老师录音即可全局锁定视觉与音色！
              </div>
            ) : (
              project!.anchors.map((anc) => (
                <div key={anc.anchor_id} class={`asset-item ${anc.asset_id ? "locked" : ""}`}>
                  <div class="asset-thumb">
                    {anc.asset_type === "image" && anc.media_url ? (
                      <img src={anc.media_url} alt={anc.name} />
                    ) : anc.asset_type === "audio" ? (
                      "🎙️"
                    ) : anc.asset_type === "video" ? (
                      "🎞️"
                    ) : (
                      "🖼️"
                    )}
                  </div>
                  <div class="asset-meta">
                    <div class="asset-name" title={anc.name}>{anc.name}</div>
                    <div class="asset-tags">
                      <span class="mini-tag orange">
                        {anc.asset_type === "audio" ? "声音锚点" : "视觉锚点"}
                      </span>
                      {anc.asset_id ? (
                        <span class="mini-tag ok">✓ {anc.asset_id.slice(0, 10)} 就绪</span>
                      ) : (
                        <span class="mini-tag">本地草稿</span>
                      )}
                      {anc.reused_from_cache && <span class="mini-tag purple">SHA256复用</span>}
                    </div>
                    <div class="asset-mini-actions">
                      {anc.asset_type === "image" && (
                        <button
                          class="link-btn"
                          onClick={() =>
                            runCropPreview(anc, project?.aspect_ratio || "16:9", "crop")
                          }
                        >
                          ✂️ 首帧裁切
                        </button>
                      )}
                      <button class="link-btn" onClick={() => saveToIPLibrary(anc)}>
                        ⭐ 存常驻IP
                      </button>
                    </div>
                  </div>
                </div>
              ))
            )}
          </div>
        </>
      )}

      {tab === "ip" && (
        <div class="asset-list">
          <div class="sec-label">
            <span>跨项目常驻 IP 资产库</span>
            <span>永久复用</span>
          </div>
          {ipLibrary.length === 0 ? (
            <div style={{ fontSize: "11px", color: "var(--text-muted)", padding: "8px 4px" }}>
              暂无常驻 IP。可将本片满意的角色形象、专属音色或品牌 Logo 点击「存常驻IP」跨工程复用。
            </div>
          ) : (
            ipLibrary.map((it) => (
              <div key={it.id} class="asset-item">
                <div class="asset-thumb">
                  {it.asset_type === "image" && it.media_url ? (
                    <img src={it.media_url} alt={it.name} />
                  ) : it.asset_type === "audio" ? (
                    "🎙️"
                  ) : (
                    "⭐"
                  )}
                </div>
                <div class="asset-meta">
                  <div class="asset-name">{it.name}</div>
                  <div class="asset-mini-actions">
                    {project && (
                      <button
                        class="link-btn"
                        onClick={() =>
                          onUploadedAnchor(it.local_path, it.name, it.asset_type, "crop")
                        }
                      >
                        ＋ 引入本片
                      </button>
                    )}
                    <button
                      class="link-btn"
                      style={{ color: "#f87171" }}
                      onClick={() => deleteIPItem(it.id)}
                    >
                      删除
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
          <div class="sec-label">
            <span>三赛道开箱商用模板</span>
            <span>一键建工程</span>
          </div>
          {starterTemplates.map((tpl) => (
            <button
              key={tpl.id}
              class="tpl-card"
              disabled={busyAction !== null}
              onClick={() => onSelectTemplate(tpl.id)}
            >
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <span class="proj-badge">{tpl.badge}</span>
                <span class="mini-tag">{tpl.aspect_ratio}</span>
              </div>
              <div style={{ fontWeight: 700, fontSize: "12px" }}>{tpl.title}</div>
              <div style={{ fontSize: "10.5px", color: "var(--text-muted)" }}>{tpl.subtitle}</div>
            </button>
          ))}
        </div>
      )}

      {/* Commercial Export & Permanent Local Archive Box */}
      <div class="export-card">
        <div class="export-card-title">
          <span>💾 本地归档与商业交付箱</span>
          <span style={{ color: "var(--accent-green)", fontSize: "10px" }}>永久防过期</span>
        </div>

        {deliv?.subtitled_mp4 ? (
          <>
            <div class="export-row">
              <span>① 含字幕直发成片.mp4</span>
              <span style={{ display: "flex", gap: "8px" }}>
                <button class="link-btn" onClick={() => onRevealPath(deliv.subtitled_mp4!)}>
                  Finder ↗
                </button>
                <button
                  class="link-btn"
                  onClick={() =>
                    onSaveCopy(deliv.subtitled_mp4!, `${project?.slug || "avt"}_含字幕直发.mp4`)
                  }
                >
                  存桌面 ⬇
                </button>
              </span>
            </div>
            {deliv.clean_mp4 && (
              <div class="export-row">
                <span>② 纯净无字幕母片 + .srt</span>
                <span style={{ display: "flex", gap: "8px" }}>
                  <button class="link-btn" onClick={() => onRevealPath(deliv.clean_mp4!)}>
                    母片 ↗
                  </button>
                  {deliv.srt_path && (
                    <button
                      class="link-btn"
                      onClick={() =>
                        onSaveCopy(deliv.srt_path!, `${project?.slug || "avt"}.srt`)
                      }
                    >
                      SRT ⬇
                    </button>
                  )}
                </span>
              </div>
            )}
            {deliv.chapter_pack && deliv.chapter_pack.length > 0 && (
              <div class="export-row">
                <span>③ 分章节独立包 ({deliv.chapter_pack.length} 章)</span>
                <button
                  class="link-btn"
                  onClick={() => onRevealPath(deliv.chapter_pack![0].path)}
                >
                  打开目录 📂
                </button>
              </div>
            )}
          </>
        ) : (
          <div class="export-row">
            <span>尚待 FFmpeg 母带合成</span>
            <button
              class="link-btn"
              disabled={!project || busyAction !== null}
              onClick={onCompose}
            >
              立即合成交付 →
            </button>
          </div>
        )}
      </div>

      {/* Smart First-Frame Aspect Cropper Modal */}
      {cropModal && (
        <div class="modal-backdrop" onClick={() => setCropModal(null)}>
          <div class="modal-card" onClick={(e) => e.stopPropagation()}>
            <div class="modal-title">
              <span>✂️ Seedance 2.5 首帧智能安全裁切器</span>
              <button class="btn-icon" onClick={() => setCropModal(null)}>✕</button>
            </div>
            <div style={{ fontSize: "11.5px", color: "var(--text-muted)" }}>
              Seedance 2.5 首帧模式强制 <code>ratio=&quot;adaptive&quot;</code>，提前裁切适配可彻底防止主体头顶或商品边缘被误裁。
            </div>
            <div style={{ display: "flex", gap: "8px", flexWrap: "wrap" }}>
              {(["16:9", "9:16", "21:9"] as const).map((ar) => (
                <button
                  key={ar}
                  class={`chap-pill ${cropModal.aspect === ar ? "active" : ""}`}
                  onClick={() => runCropPreview(cropModal.anchor, ar, cropModal.mode)}
                >
                  {ar}
                </button>
              ))}
              <button
                class={`chap-pill ${cropModal.mode === "crop" ? "active" : ""}`}
                onClick={() => runCropPreview(cropModal.anchor, cropModal.aspect, "crop")}
              >
                居中智能裁切
              </button>
              <button
                class={`chap-pill ${cropModal.mode === "blur_pad" ? "active" : ""}`}
                onClick={() => runCropPreview(cropModal.anchor, cropModal.aspect, "blur_pad")}
              >
                毛玻璃背景留白填充
              </button>
            </div>
            {cropModal.previewUrl && (
              <div style={{ background: "#05070b", borderRadius: "8px", padding: "8px", textAlign: "center" }}>
                <img
                  src={`${cropModal.previewUrl}&t=${Date.now()}`}
                  alt="Crop Preview"
                  style={{ maxWidth: "100%", maxHeight: "260px", borderRadius: "6px" }}
                />
              </div>
            )}
            <div style={{ display: "flex", justifyContent: "flex-end", gap: "8px" }}>
              <button class="btn-icon" onClick={() => setCropModal(null)}>取消</button>
              <button
                class="btn-export"
                onClick={async () => {
                  if (cropModal.croppedPath) {
                    await onUploadedAnchor(
                      cropModal.croppedPath,
                      `${cropModal.anchor.name} (${cropModal.aspect})`,
                      "image",
                      cropModal.mode
                    );
                    onNotify(`已保存 ${cropModal.aspect} 安全裁切首帧！`);
                  }
                  setCropModal(null);
                }}
              >
                ✓ 应用为本片首帧锚点
              </button>
            </div>
          </div>
        </div>
      )}
    </aside>
  );
}
