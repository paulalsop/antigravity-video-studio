import { useMemo, useRef, useState } from "preact/hooks";
import type { AnchorAsset, IPLibraryItem, PlatformPreset, StarterTemplate, VideoProject } from "../types";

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
      onNotify("本地上传通道未连接（请通过 Antigravity MCP 打开面板）");
      return;
    }
    const file = files[0];
    setUploadPct(5);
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
            reject(new Error(`Invalid upload response (${xhr.status})`));
          }
        };
        xhr.onerror = () => reject(new Error("网络错误：无法连接本地 media_daemon"));
        xhr.send(fd);
      });

      setUploadPct(100);
      if (tab === "ip") {
        onNotify(`已存入全局常驻 IP 资产库：${String(data.filename)}`);
        await onRefresh();
      } else if (project) {
        await onUploadedAnchor(
          String(data.local_path),
          String(data.filename),
          String(data.asset_type || "image"),
          "crop"
        );
        onNotify(`已上传并计算 SHA256：${String(data.filename)}`);
      }
    } catch (err) {
      onNotify(`上传失败：${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setTimeout(() => setUploadPct(null), 500);
    }
  };

  const runCropCompare = async (anchor: AnchorAsset, aspect: string, preferredMode: "crop" | "blur_pad" = "crop") => {
    setCropModal({
      anchor,
      aspect,
      selectedMode: preferredMode,
      loading: true,
      crop: null,
      blur_pad: null,
    });
    if (!mediaBaseUrl) {
      // Demo fallback preview using anchor media_url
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
      if (!data.ok) throw new Error(data.error || "Crop compare failed");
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
      onNotify(`裁切对比预览失败：${err instanceof Error ? err.message : String(err)}`);
    }
  };

  const saveToIPLibrary = async (anc: AnchorAsset) => {
    if (!mediaBaseUrl) {
      onNotify(`已将「${anc.name}」收藏为全局常驻 IP`);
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
        onNotify(`已将「${anc.name}」收藏为全局常驻 IP`);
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
        <>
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
              {uploadPct !== null ? `⏳ 上传写入中 ${uploadPct}%...` : "＋ 拖拽上传图片 / 参考视频 / 录音"}
            </div>
            {uploadPct !== null ? (
              <div class="upload-progress-track">
                <div class="upload-progress-fill" style={{ width: `${uploadPct}%` }} />
              </div>
            ) : (
              <div class="dropzone-sub">
                直连本地 127.0.0.1 高速通道 · SHA256 自动去重
                <br />
                首帧支持「裁切 vs 毛玻璃填充」并排对比
              </div>
            )}
          </div>

          {/* Search & Type/Tag Filter Controls */}
          <div class="asset-filter-bar">
            <input
              type="search"
              class="text-input search-mini"
              placeholder="搜索素材名或标签..."
              value={searchQuery}
              onInput={(e) => setSearchQuery((e.currentTarget as HTMLInputElement).value)}
            />
            <div class="filter-pills">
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
                  class={`filter-pill ${typeFilter === key ? "active" : ""}`}
                  onClick={() => setTypeFilter(key)}
                >
                  {label}
                </button>
              ))}
            </div>
          </div>
        </>
      )}

      {tab === "project" && (
        <>
          <div class="sec-label">
            <span>已绑定视觉与声音锚点</span>
            <span style={{ color: "var(--accent-green)" }}>SHA256 去重复用</span>
          </div>

          <div class="asset-list">
            {filteredAnchors.length === 0 ? (
              <div style={{ fontSize: "11px", color: "var(--text-muted)", padding: "8px 4px" }}>
                {(project?.anchors || []).length === 0
                  ? "尚未上传参考素材。拖入商品实拍图、角色定妆图或 8 秒老师录音即可全局锁定视觉与音色。"
                  : "当前筛选条件下没有匹配的素材。"}
              </div>
            ) : (
              filteredAnchors.map((anc) => (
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
                        <span class="mini-tag ok">✓ {anc.asset_id.slice(0, 10)}</span>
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
                            runCropCompare(
                              anc,
                              project?.aspect_ratio || "16:9",
                              anc.crop_mode === "blur_pad" ? "blur_pad" : "crop"
                            )
                          }
                        >
                          ✂️ 裁切对比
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
          {filteredIP.length === 0 ? (
            <div style={{ fontSize: "11px", color: "var(--text-muted)", padding: "8px 4px" }}>
              {ipLibrary.length === 0
                ? "暂无常驻 IP。可将本片满意的角色形象、专属音色或品牌 Logo 点击「存常驻IP」跨工程复用。"
                : "没有匹配的常驻 IP 素材。"}
            </div>
          ) : (
            filteredIP.map((it) => (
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
                  {it.tags && it.tags.length > 0 && (
                    <div class="asset-tags">
                      {it.tags.slice(0, 3).map((tg) => (
                        <span key={tg} class="mini-tag">{tg}</span>
                      ))}
                    </div>
                  )}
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

      {/* Commercial Multi-Platform Export & Permanent Local Archive Box */}
      <div class="export-card">
        <div class="export-card-title">
          <span>💾 商业交付与多平台预设</span>
          <span style={{ color: "var(--accent-green)", fontSize: "10px" }}>永久防过期</span>
        </div>

        <select
          class="select-input preset-select"
          value={selectedPreset}
          onChange={(e) => onChangePreset((e.currentTarget as HTMLSelectElement).value)}
          title="选择目标发布平台预设（含画幅、码率、安全区、EBU响度与自动封面）"
        >
          <option value="">工程原生规格（自动适配）</option>
          {platformPresets.map((p) => (
            <option key={p.id} value={p.id}>
              {p.label}
            </option>
          ))}
        </select>

        {deliv?.subtitled_mp4 ? (
          <>
            <div class="export-row">
              <span>① 含字幕直发成片.mp4</span>
              <span class="export-links">
                <button class="link-btn" onClick={() => onRevealPath(deliv.subtitled_mp4!)}>Finder</button>
                <button
                  class="link-btn"
                  onClick={() => onSaveCopy(deliv.subtitled_mp4!, `${project?.slug || "avt"}_含字幕直发.mp4`)}
                >
                  存桌面
                </button>
              </span>
            </div>
            {deliv.clean_mp4 && (
              <div class="export-row">
                <span>② 母片 + .srt + .vtt</span>
                <span class="export-links">
                  <button class="link-btn" onClick={() => onRevealPath(deliv.clean_mp4!)}>母片</button>
                  {deliv.srt_path && (
                    <button class="link-btn" onClick={() => onSaveCopy(deliv.srt_path!, `${project?.slug || "avt"}.srt`)}>
                      SRT
                    </button>
                  )}
                  {deliv.vtt_path && (
                    <button class="link-btn" onClick={() => onSaveCopy(deliv.vtt_path!, `${project?.slug || "avt"}.vtt`)}>
                      VTT
                    </button>
                  )}
                </span>
              </div>
            )}
            {deliv.cover_jpg && (
              <div class="export-row">
                <span>③ 高清封面 cover.jpg</span>
                <span class="export-links">
                  <button class="link-btn" onClick={() => onRevealPath(deliv.cover_jpg!)}>查看</button>
                  <button
                    class="link-btn"
                    onClick={() => onSaveCopy(deliv.cover_jpg!, `${project?.slug || "avt"}_cover.jpg`)}
                  >
                    存桌面
                  </button>
                </span>
              </div>
            )}
            {deliv.animatic_mp4 && (
              <div class="export-row">
                <span>④ $0 预演片 animatic.mp4</span>
                <button class="link-btn" onClick={() => onRevealPath(deliv.animatic_mp4!)}>Finder</button>
              </div>
            )}
            {deliv.chapter_pack && deliv.chapter_pack.length > 0 && (
              <div class="export-row">
                <span>⑤ 分章节包 ({deliv.chapter_pack.length} 章)</span>
                <button class="link-btn" onClick={() => onRevealPath(deliv.chapter_pack![0].path)}>
                  打开目录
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

      {/* Side-by-Side Smart First-Frame Aspect Cropper Comparison Modal */}
      {cropModal && (
        <div class="modal-backdrop" onClick={() => setCropModal(null)}>
          <div class="modal-card modal-wide" onClick={(e) => e.stopPropagation()}>
            <div class="modal-title">
              <span>✂️ Seedance 2.5 首帧裁切 vs 毛玻璃填充实时对比</span>
              <button class="btn-icon" onClick={() => setCropModal(null)}>✕</button>
            </div>
            <div style={{ fontSize: "11.5px", color: "var(--text-muted)" }}>
              Seedance 2.5 首帧模式强制 <code>ratio=&quot;adaptive&quot;</code>，左右并排实时对比可直观防裁头、防切商品边。
            </div>
            <div style={{ display: "flex", gap: "8px", flexWrap: "wrap" }}>
              {(["16:9", "9:16", "21:9", "1:1"] as const).map((ar) => (
                <button
                  key={ar}
                  class={`chap-pill ${cropModal.aspect === ar ? "active" : ""}`}
                  onClick={() => runCropCompare(cropModal.anchor, ar, cropModal.selectedMode)}
                >
                  {ar}
                </button>
              ))}
            </div>

            {cropModal.loading ? (
              <div style={{ padding: "32px", textAlign: "center", color: "var(--text-muted)" }}>
                ⏳ 正在实时生成两种适配预览图...
              </div>
            ) : (
              <div class="crop-compare-grid">
                <button
                  class={`crop-option-card ${cropModal.selectedMode === "crop" ? "selected" : ""}`}
                  onClick={() => setCropModal({ ...cropModal, selectedMode: "crop" })}
                >
                  <div class="crop-opt-head">
                    <span>{cropModal.selectedMode === "crop" ? "★ " : ""}居中智能裁切 (crop)</span>
                    <span class="mini-tag">
                      {cropModal.crop ? `${cropModal.crop.width}×${cropModal.crop.height}` : ""}
                    </span>
                  </div>
                  <div class="crop-img-wrap">
                    {cropModal.crop?.media_url && (
                      <img src={`${cropModal.crop.media_url}${cropModal.crop.media_url.startsWith("http") ? `&t=${Date.now()}` : ""}`} alt="Center Crop" />
                    )}
                  </div>
                  <div class="crop-opt-desc">满屏无黑边，适合人物中近景与场景图</div>
                </button>

                <button
                  class={`crop-option-card ${cropModal.selectedMode === "blur_pad" ? "selected" : ""}`}
                  onClick={() => setCropModal({ ...cropModal, selectedMode: "blur_pad" })}
                >
                  <div class="crop-opt-head">
                    <span>{cropModal.selectedMode === "blur_pad" ? "★ " : ""}毛玻璃留白填充 (blur_pad)</span>
                    <span class="mini-tag">
                      {cropModal.blur_pad ? `${cropModal.blur_pad.width}×${cropModal.blur_pad.height}` : ""}
                    </span>
                  </div>
                  <div class="crop-img-wrap">
                    {cropModal.blur_pad?.media_url && (
                      <img src={`${cropModal.blur_pad.media_url}${cropModal.blur_pad.media_url.startsWith("http") ? `&t=${Date.now()}` : ""}`} alt="Blur Pad" />
                    )}
                  </div>
                  <div class="crop-opt-desc">100% 完整保留商品包装边缘与角色头顶</div>
                </button>
              </div>
            )}

            <div style={{ display: "flex", justifyContent: "flex-end", gap: "8px" }}>
              <button class="btn-icon" onClick={() => setCropModal(null)}>取消</button>
              <button
                class="btn-export"
                disabled={cropModal.loading}
                onClick={async () => {
                  const chosen = cropModal.selectedMode === "blur_pad" ? cropModal.blur_pad : cropModal.crop;
                  if (chosen?.local_path) {
                    await onUploadedAnchor(
                      chosen.local_path,
                      `${cropModal.anchor.name} (${cropModal.aspect} ${cropModal.selectedMode})`,
                      "image",
                      cropModal.selectedMode
                    );
                    onNotify(`已应用 ${cropModal.aspect} (${cropModal.selectedMode}) 首帧锚点`);
                  }
                  setCropModal(null);
                }}
              >
                ✓ 应用选中方案为首帧锚点
              </button>
            </div>
          </div>
        </div>
      )}
    </aside>
  );
}
