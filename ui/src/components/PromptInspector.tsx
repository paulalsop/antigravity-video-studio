import { useEffect, useState } from "preact/hooks";
import type { GuardrailsConfig, QuotaInfo, Shot, VideoProject } from "../types";

interface PromptInspectorProps {
  project: VideoProject;
  shot: Shot | null;
  currencySymbol: string;
  currency: string;
  quota: QuotaInfo | null;
  guardrails: GuardrailsConfig | null;
  busyAction: string | null;
  onSaveShot: (shotId: string, updates: Record<string, unknown>) => Promise<void>;
  onRerollShot: (shotId: string, updates: Record<string, unknown>, draft?: boolean) => Promise<void>;
  onAttachToChat: (shot: Shot, draftState: Record<string, unknown>) => Promise<void>;
}

const STYLE_PRESETS: Record<string, string[]> = {
  education: ["皮克斯 3D 卡通", "吉卜力绘本水彩", "科普 3D 扁平", "明亮清晨草地", "温暖柔和棚拍"],
  ecommerce: ["商业微距流光", "棚拍高反差质感", "自然居家实景", "电影级浅景深", "极简高级白"],
  game_cg: ["UE5 暗黑写实", "电影宽银幕史诗", "高燃粒子爆发", "赛博霓虹暗调", "国风水墨厚涂"],
};

const MOTION_TEMPLATES = [
  { id: "formula_steps", label: "数学公式分步板书" },
  { id: "concept_diagram", label: "知识图谱/对比卡片" },
  { id: "quiz_recap", label: "互动提问与口诀卡" },
  { id: "spec_callout", label: "商品卖点胶囊飞入" },
  { id: "price_cta", label: "价格对比促销 CTA" },
  { id: "cinematic_title", label: "游戏CG黑幕章节卡" },
  { id: "animatic_card", label: "$0 分镜预演卡片" },
];

const MODEL_RATES_CNY: Record<string, { draft: number; hd720: number; hd1080: number }> = {
  "seedance-2.5": { draft: 0.025, hd720: 0.072, hd1080: 0.105 },
  "seedance-2.0": { draft: 0.02, hd720: 0.058, hd1080: 0.085 },
  "seedance-flash": { draft: 0.015, hd720: 0.036, hd1080: 0.055 },
  "wan-3.0": { draft: 0.022, hd720: 0.06, hd1080: 0.095 },
};

export function PromptInspector({
  project,
  shot,
  currencySymbol,
  currency,
  quota,
  guardrails,
  busyAction,
  onSaveShot,
  onRerollShot,
  onAttachToChat,
}: PromptInspectorProps) {
  const [viewMode, setViewMode] = useState<"card" | "source">("card");
  const [anchorIds, setAnchorIds] = useState<string[]>([]);
  const [actionPrompt, setActionPrompt] = useState("");
  const [styleTags, setStyleTags] = useState<string[]>([]);
  const [camera, setCamera] = useState("");
  const [lighting, setLighting] = useState("");
  const [dialogue, setDialogue] = useState("");
  const [sfxPrompt, setSfxPrompt] = useState("");
  const [model, setModel] = useState("seedance-2.5");
  const [draftMode, setDraftMode] = useState(true);
  const [noTextLock, setNoTextLock] = useState(true);
  const [rawPrompt, setRawPrompt] = useState("");
  const [motionTemplate, setMotionTemplate] = useState("formula_steps");
  const [motionJson, setMotionJson] = useState("{}");

  useEffect(() => {
    if (!shot) return;
    setAnchorIds(shot.anchor_ids || []);
    setActionPrompt(shot.action_prompt || "");
    setStyleTags(shot.style_tags || []);
    setCamera(shot.camera || "");
    setLighting(shot.lighting || "");
    setDialogue(shot.dialogue || "");
    setSfxPrompt(shot.sfx_prompt || "");
    setModel(shot.model || "seedance-2.5");
    setDraftMode(Boolean(shot.draft));
    setNoTextLock(shot.no_embedded_text !== false);
    setRawPrompt(shot.custom_prompt_override || shot.compiled_prompt || "");
    setMotionTemplate(shot.motion_template || "formula_steps");
    setMotionJson(JSON.stringify(shot.motion_payload || {}, null, 2));
  }, [shot?.shot_id]);

  if (!shot) {
    return (
      <aside class="col-right">
        <div class="insp-title">🎯 五维提示词与台词精修台</div>
        <div style={{ color: "var(--text-muted)", marginTop: "12px" }}>
          点击故事板中的任意镜头，即可在此精修视觉锚点、动作演变、风格运镜与音画字联动字幕。
        </div>
      </aside>
    );
  }

  const toggleAnchor = (aid: string) => {
    setAnchorIds((prev) => (prev.includes(aid) ? prev.filter((x) => x !== aid) : [...prev, aid]));
  };

  const toggleStyle = (tag: string) => {
    setStyleTags((prev) => (prev.includes(tag) ? prev.filter((x) => x !== tag) : [...prev, tag]));
  };

  const collectUpdates = (): Record<string, unknown> => {
    const base: Record<string, unknown> = {
      anchor_ids: anchorIds,
      action_prompt: actionPrompt,
      style_tags: styleTags,
      camera,
      lighting,
      dialogue,
      sfx_prompt: sfxPrompt,
      model,
      draft: draftMode,
      no_embedded_text: noTextLock,
    };
    if (viewMode === "source" && rawPrompt.trim() && rawPrompt.trim() !== (shot.compiled_prompt || "").trim()) {
      base.custom_prompt_override = rawPrompt.trim();
    } else if (viewMode === "card") {
      base.custom_prompt_override = null;
    }
    if (shot.kind === "motion_card") {
      base.motion_template = motionTemplate;
      try {
        base.motion_payload = JSON.parse(motionJson);
      } catch {
        // Keep previous payload if invalid JSON during typing
      }
    }
    return base;
  };

  const trackStyles = STYLE_PRESETS[project.track] || STYLE_PRESETS.education;

  // Real-time cost estimate vs budget cap & balance floor
  const rateSpec = MODEL_RATES_CNY[model] || MODEL_RATES_CNY["seedance-2.5"];
  const rateCny = draftMode ? rateSpec.draft : shot.resolution === "1080p" ? rateSpec.hd1080 : rateSpec.hd720;
  const effRate = currency === "USD" ? rateCny / 7.0 : rateCny;
  const nextCostNum = shot.kind === "motion_card" ? 0 : Math.round(effRate * (shot.duration || 5) * 100) / 100;
  const estReroll = nextCostNum === 0 ? "免费 ¥0.00" : `${currencySymbol}${nextCostNum.toFixed(2)}`;

  const budgetCap =
    project.budget_limit ||
    (currency === "USD" ? guardrails?.default_project_budget_usd : guardrails?.default_project_budget_cny) ||
    20;
  const projectedSpent = (project.charged_amount || 0) + (project.reserved_amount || 0) + nextCostNum;
  const exceedsBudget = nextCostNum > 0 && projectedSpent > budgetCap;

  const balanceFloor =
    currency === "USD" ? guardrails?.min_balance_floor_usd ?? null : guardrails?.min_balance_floor_cny ?? null;
  const exceedsFloor =
    nextCostNum > 0 &&
    quota !== null &&
    balanceFloor !== null &&
    quota.available_balance - nextCostNum < balanceFloor;

  return (
    <aside class="col-right">
      <div class="insp-head">
        <div class="insp-title">🎯 镜头 #{String(shot.index).padStart(2, "0")} 五维精修台</div>
        <div class="view-toggle">
          <button
            class={`vt-item ${viewMode === "card" ? "active" : ""}`}
            onClick={() => setViewMode("card")}
          >
            卡片视图
          </button>
          <button
            class={`vt-item ${viewMode === "source" ? "active" : ""}`}
            onClick={() => setViewMode("source")}
          >
            Prompt源码
          </button>
        </div>
      </div>

      {viewMode === "source" ? (
        <div class="dim-block" style={{ flex: 1 }}>
          <div class="dim-label">
            <span>完整 Prompt 源码视图（专业导演直编）</span>
            <button
              class="link-btn"
              onClick={() => setRawPrompt(shot.compiled_prompt || "")}
            >
              恢复五维自动编译
            </button>
          </div>
          <textarea
            class="prompt-textarea"
            rows={13}
            value={rawPrompt}
            onInput={(e) => setRawPrompt((e.currentTarget as HTMLTextAreaElement).value)}
          />
          <div class="dim-sub">
            提示：在源码视图修改后保存将作为本镜自定义 Prompt 生效；切回卡片视图保存则恢复五维结构化合成。
          </div>
        </div>
      ) : (
        <>
          {/* Dimension 1: Anchors */}
          <div class="dim-block">
            <div class="dim-label">
              <span>1. 锁定参考资产（防变脸 / 锁商品 / 锁音色）</span>
              <span class="dim-sub">{shot.mode}</span>
            </div>
            <div class="anchor-chips">
              {project.anchors.length === 0 ? (
                <span class="dim-sub">暂未绑定锚点，可在左栏拖入商品图/角色定妆图</span>
              ) : (
                project.anchors.map((anc) => {
                  const isBound = anchorIds.includes(anc.anchor_id);
                  const isVoice = anc.asset_type === "audio";
                  return (
                    <button
                      key={anc.anchor_id}
                      class={`anchor-chip ${isVoice ? "voice" : ""} ${isBound ? "bound" : ""}`}
                      onClick={() => toggleAnchor(anc.anchor_id)}
                    >
                      {isVoice ? "🎙️" : "🖼️"} {anc.name} {isBound ? "✓" : "＋"}
                    </button>
                  );
                })
              )}
            </div>
          </div>

          {shot.kind === "motion_card" ? (
            <div class="dim-block">
              <div class="dim-label">
                <span>2. 纯代码 60fps 动效模板配置</span>
                <span class="dim-sub" style={{ color: "var(--accent-green)" }}>¥0 零误差</span>
              </div>
              <select
                class="select-input"
                value={motionTemplate}
                onChange={(e) => setMotionTemplate((e.currentTarget as HTMLSelectElement).value)}
              >
                {MOTION_TEMPLATES.map((t) => (
                  <option key={t.id} value={t.id}>
                    {t.label} ({t.id})
                  </option>
                ))}
              </select>
              <textarea
                class="prompt-textarea"
                rows={5}
                value={motionJson}
                onInput={(e) => setMotionJson((e.currentTarget as HTMLTextAreaElement).value)}
              />
            </div>
          ) : (
            <>
              {/* Dimension 2: Action evolution */}
              <div class="dim-block">
                <div class="dim-label">
                  <span>2. 画面动作演变（具体物理细节）</span>
                  <span class="dim-sub">大白话直填</span>
                </div>
                <textarea
                  class="prompt-textarea"
                  rows={3}
                  value={actionPrompt}
                  onInput={(e) => setActionPrompt((e.currentTarget as HTMLTextAreaElement).value)}
                  placeholder="描述主体如何动作、表情变化与环境互动..."
                />
              </div>

              {/* Dimension 3: Style & Camera */}
              <div class="dim-block">
                <div class="dim-label">
                  <span>3. 视觉风格与景别运镜</span>
                  <span class="dim-sub">胶囊一键切换</span>
                </div>
                <div class="style-pills">
                  {trackStyles.map((tag) => (
                    <button
                      key={tag}
                      class={`style-pill ${styleTags.includes(tag) ? "on" : ""}`}
                      onClick={() => toggleStyle(tag)}
                    >
                      {tag}
                    </button>
                  ))}
                </div>
                <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "6px" }}>
                  <input
                    class="text-input"
                    value={camera}
                    onInput={(e) => setCamera((e.currentTarget as HTMLInputElement).value)}
                    placeholder="景别运镜（如 中景缓推）"
                  />
                  <input
                    class="text-input"
                    value={lighting}
                    onInput={(e) => setLighting((e.currentTarget as HTMLInputElement).value)}
                    placeholder="光影氛围（如 清晨柔光）"
                  />
                </div>
              </div>
            </>
          )}

          {/* Dimension 4: Synced Dialogue & Subtitles */}
          <div class="dim-block hl-script">
            <div class="dim-label">
              <span style={{ color: "var(--accent-gold)" }}>4. 口播台词与精准字幕</span>
              <span style={{ color: "var(--accent-green)", fontSize: "10px", whiteSpace: "nowrap" }}>✓ 音画字三端同步</span>
            </div>
            <textarea
              class="prompt-textarea"
              rows={2}
              value={dialogue}
              onInput={(e) => setDialogue((e.currentTarget as HTMLTextAreaElement).value)}
              placeholder="修改此处自动联动更新模型配音台词、Colab克隆脚本与最终ASS/SRT/VTT字幕"
            />
          </div>

          {/* Dimension 5: Model & Anti-Garble Guardrails */}
          {shot.kind === "ai_video" && (
            <div class="dim-block">
              <div class="dim-label">
                <span>5. 模型档位与防废片护栏锁</span>
                <span class="dim-sub">{model}</span>
              </div>
              <div style={{ display: "grid", gridTemplateColumns: "1fr auto", gap: "6px", alignItems: "center" }}>
                <select
                  class="select-input"
                  value={model}
                  onChange={(e) => setModel((e.currentTarget as HTMLSelectElement).value)}
                >
                  <option value="seedance-2.5">seedance-2.5 (推荐·支持480p样片直升)</option>
                  <option value="seedance-2.0">seedance-2.0 (高性价比有声)</option>
                  <option value="seedance-flash">seedance-flash (极速草稿)</option>
                  <option value="wan-3.0">wan-3.0 (动作表现强)</option>
                </select>
                <label style={{ display: "flex", alignItems: "center", gap: "4px", fontSize: "11px" }}>
                  <input
                    type="checkbox"
                    checked={draftMode}
                    onChange={(e) => setDraftMode((e.currentTarget as HTMLInputElement).checked)}
                  />
                  480p样片
                </label>
              </div>
              <label class="lock-row">
                <span>🚫 禁止画面原生乱码字 / 水印</span>
                <input
                  type="checkbox"
                  checked={noTextLock}
                  onChange={(e) => setNoTextLock((e.currentTarget as HTMLInputElement).checked)}
                />
              </label>
              <input
                class="text-input"
                value={sfxPrompt}
                onInput={(e) => setSfxPrompt((e.currentTarget as HTMLInputElement).value)}
                placeholder="环境音效与配乐（如：清脆口哨声+欢快草地轻音乐）"
              />
            </div>
          )}
        </>
      )}

      {/* Real-Time Cost Forecast & Budget Guardrail Bar */}
      <div class={`cost-forecast-bar ${exceedsBudget || exceedsFloor ? "danger" : ""}`}>
        <div class="cost-forecast-row">
          <span>本次操作预计</span>
          <strong class="tabular-num">{estReroll}</strong>
        </div>
        <div class="cost-forecast-sub tabular-num">
          <span>
            累计预计 {currencySymbol}{projectedSpent.toFixed(2)} / 上限 {currencySymbol}{budgetCap.toFixed(0)}
          </span>
          {balanceFloor !== null && (
            <span>保底水位 {currencySymbol}{balanceFloor.toFixed(0)}</span>
          )}
        </div>
        {exceedsBudget && (
          <div class="cost-warn-msg">
            ⚠ 超出工程预算上限！建议勾选「480p样片」或在顶部调高预算上限。
          </div>
        )}
        {exceedsFloor && (
          <div class="cost-warn-msg">
            ⚠ 本次扣除后将低于账户保底水位，提交将被护栏自动拦截。
          </div>
        )}
      </div>

      <div class="insp-footer">
        <button
          class="btn-save-5d"
          disabled={busyAction !== null}
          onClick={() => onSaveShot(shot.shot_id, collectUpdates())}
        >
          💾 保存五维参数与联动字幕
        </button>
        <button
          class="btn-ai-chat"
          onClick={() => onAttachToChat(shot, collectUpdates())}
          title="将本镜完整上下文挂载到对话输入框，让 AI 精准局部改镜"
        >
          💬 挂载到对话让AI改镜
        </button>
        <button
          class="btn-reroll"
          disabled={busyAction !== null}
          onClick={() => onRerollShot(shot.shot_id, collectUpdates(), draftMode)}
        >
          {busyAction === `reroll:${shot.shot_id}`
            ? "⏳ 渲染中..."
            : `🔄 ${shot.kind === "motion_card" ? "重绘动效" : "重拍新Take"} (${estReroll})`}
        </button>
      </div>
    </aside>
  );
}
