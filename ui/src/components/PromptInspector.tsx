import { useEffect, useMemo, useState } from "preact/hooks";
import type { GuardrailsConfig, QuotaInfo, Shot, VideoProject } from "../types";
import {
  IconAlert,
  IconCheck,
  IconChevronDown,
  IconChevronUp,
  IconImage,
  IconMic,
  IconRotateCcw,
  IconSend,
} from "./Icons";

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
  education: ["皮克斯 3D 卡通", "吉卜力绘本水彩", "科普 3D 扁平", "明亮清晨草地", "柔和棚拍"],
  ecommerce: ["微距流光", "高反差棚拍", "自然居家实景", "电影浅景深", "极简纯白"],
  game_cg: ["UE5 暗黑写实", "电影宽银幕", "高燃粒子爆发", "赛博霓虹暗调", "国风水墨"],
};

const MOTION_TEMPLATES = [
  { id: "formula_steps", label: "公式分步板书" },
  { id: "concept_diagram", label: "知识图谱卡片" },
  { id: "quiz_recap", label: "互动问答与口诀" },
  { id: "spec_callout", label: "卖点参数飞入" },
  { id: "price_cta", label: "价格对比 CTA" },
  { id: "cinematic_title", label: "宽银幕章节卡" },
  { id: "animatic_card", label: "分镜预演卡片" },
];

const MODEL_RATES_CNY: Record<string, { draft: number; hd720: number; hd1080: number }> = {
  "seedance-2.5": { draft: 0.025, hd720: 0.072, hd1080: 0.105 },
  "seedance-2.0": { draft: 0.02, hd720: 0.058, hd1080: 0.085 },
  "seedance-flash": { draft: 0.015, hd720: 0.036, hd1080: 0.055 },
  "wan-3.0": { draft: 0.022, hd720: 0.06, hd1080: 0.095 },
};

function computeSpeechPace(
  dialogue: string,
  durationSec: number
): { rate: number; label: string; tone: "ok" | "warn" } | null {
  const cleaned = dialogue.replace(/[\s，。！？、；：""''（）()【】\[\]—…,.!?;:·]/g, "");
  if (!cleaned || durationSec <= 0) return null;
  const cjkChars = (cleaned.match(/[\u4e00-\u9fff]/g) || []).length;
  // Digits & English words count approximately as spoken syllables (e.g. "35" -> 3 chars, "AI" -> 2)
  const rest = cleaned.replace(/[\u4e00-\u9fff]/g, " ");
  const digitChars = (rest.match(/[0-9]/g) || []).length;
  const wordTokens = (rest.match(/[A-Za-z]+/g) || []).length;
  const effectiveChars = cjkChars + Math.round(digitChars * 1.4) + wordTokens * 2;
  const rate = Math.round((effectiveChars / durationSec) * 10) / 10;
  if (rate > 5.0) return { rate, label: "偏快", tone: "warn" };
  if (rate < 2.2) return { rate, label: "偏慢", tone: "warn" };
  return { rate, label: "舒适", tone: "ok" };
}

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
  const [showAdvanced, setShowAdvanced] = useState(false);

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

  const pace = useMemo(
    () => computeSpeechPace(dialogue, shot?.duration || 0),
    [dialogue, shot?.duration]
  );

  if (!shot) {
    return (
      <aside class="col-right">
        <div class="insp-header">
          <div class="insp-heading">镜头精修</div>
        </div>
        <div class="empty-note">在时间线中点选任意镜头以编辑参考锚点、画面动作、配音字幕与生成规格。</div>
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
        // Keep previous payload while typing invalid JSON
      }
    }
    return base;
  };

  const trackStyles = STYLE_PRESETS[project.track] || STYLE_PRESETS.education;

  const rateSpec = MODEL_RATES_CNY[model] || MODEL_RATES_CNY["seedance-2.5"];
  const rateCny = draftMode ? rateSpec.draft : shot.resolution === "1080p" ? rateSpec.hd1080 : rateSpec.hd720;
  const effRate = currency === "USD" ? rateCny / 7.0 : rateCny;
  const nextCostNum = shot.kind === "motion_card" ? 0 : Math.round(effRate * (shot.duration || 5) * 100) / 100;
  const estReroll = nextCostNum === 0 ? "免费" : `${currencySymbol}${nextCostNum.toFixed(2)}`;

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

  const shotCodeStr = `S${String(shot.index).padStart(2, "0")}`;

  return (
    <aside class="col-right">
      <div class="insp-header">
        <div class="insp-heading">
          <span class="mono" style={{ color: "var(--accent)" }}>
            {shotCodeStr}
          </span>
          <span>镜头精修</span>
        </div>
        <div class="mode-switch">
          <button
            class={`mode-switch-btn ${viewMode === "card" ? "active" : ""}`}
            onClick={() => setViewMode("card")}
          >
            参数
          </button>
          <button
            class={`mode-switch-btn ${viewMode === "source" ? "active" : ""}`}
            onClick={() => setViewMode("source")}
          >
            源码
          </button>
        </div>
      </div>

      <div class="insp-scroll">
        {viewMode === "source" ? (
          <div class="insp-section" style={{ flex: 1 }}>
            <div class="field-head">
              <span class="field-label">Prompt 源码</span>
              <button class="btn-link" onClick={() => setRawPrompt(shot.compiled_prompt || "")}>
                恢复自动合成
              </button>
            </div>
            <textarea
              class="studio-textarea mono"
              rows={14}
              value={rawPrompt}
              onInput={(e) => setRawPrompt((e.currentTarget as HTMLTextAreaElement).value)}
            />
            <span class="field-meta">保存源码后将覆盖结构化参数；切回「参数」保存则恢复自动合成。</span>
          </div>
        ) : (
          <>
            {/* 1. Reference Anchors */}
            <div class="insp-section">
              <div class="field-head">
                <span class="field-label">参考锚点</span>
                <span class="field-meta mono">{shot.mode}</span>
              </div>
              <div class="chip-list">
                {project.anchors.length === 0 ? (
                  <span class="field-meta">尚未添加素材，可在左栏拖入图片或录音</span>
                ) : (
                  project.anchors.map((anc) => {
                    const isBound = anchorIds.includes(anc.anchor_id);
                    const isVoice = anc.asset_type === "audio";
                    return (
                      <button
                        key={anc.anchor_id}
                        class={`anchor-toggle ${isBound ? "bound" : ""}`}
                        onClick={() => toggleAnchor(anc.anchor_id)}
                        title={anc.name}
                      >
                        <span class={`dot ${isBound ? "ok" : ""}`} />
                        {isVoice ? <IconMic size={11} /> : <IconImage size={11} />}
                        <span class="anchor-toggle-name">{anc.name}</span>
                      </button>
                    );
                  })
                )}
              </div>
            </div>

            {shot.kind === "motion_card" ? (
              <div class="insp-section">
                <div class="field-head">
                  <span class="field-label">动效模板</span>
                  <span class="field-meta mono">60fps · 免费</span>
                </div>
                <select
                  class="studio-select"
                  value={motionTemplate}
                  onChange={(e) => setMotionTemplate((e.currentTarget as HTMLSelectElement).value)}
                >
                  {MOTION_TEMPLATES.map((t) => (
                    <option key={t.id} value={t.id}>
                      {t.label}
                    </option>
                  ))}
                </select>
                <textarea
                  class="studio-textarea mono"
                  rows={6}
                  value={motionJson}
                  onInput={(e) => setMotionJson((e.currentTarget as HTMLTextAreaElement).value)}
                />
              </div>
            ) : (
              <>
                {/* 2. Scene Action */}
                <div class="insp-section">
                  <div class="field-head">
                    <span class="field-label">画面动作</span>
                    <span class="field-meta mono">{Math.round(shot.duration)}s</span>
                  </div>
                  <textarea
                    class="studio-textarea"
                    rows={3}
                    value={actionPrompt}
                    onInput={(e) => setActionPrompt((e.currentTarget as HTMLTextAreaElement).value)}
                    placeholder="描述主体动作起止与物理细节..."
                  />
                </div>

                {/* 3. Style & Camera */}
                <div class="insp-section">
                  <div class="field-head">
                    <span class="field-label">风格与运镜</span>
                  </div>
                  <div class="chip-list">
                    {trackStyles.map((tag) => (
                      <button
                        key={tag}
                        class={`tag-btn ${styleTags.includes(tag) ? "on" : ""}`}
                        onClick={() => toggleStyle(tag)}
                      >
                        {tag}
                      </button>
                    ))}
                  </div>
                  <div class="two-col-grid">
                    <input
                      class="studio-input"
                      value={camera}
                      onInput={(e) => setCamera((e.currentTarget as HTMLInputElement).value)}
                      placeholder="景别运镜"
                    />
                    <input
                      class="studio-input"
                      value={lighting}
                      onInput={(e) => setLighting((e.currentTarget as HTMLInputElement).value)}
                      placeholder="光影氛围"
                    />
                  </div>
                </div>
              </>
            )}

            {/* 4. Voiceover & Synced Subtitles with Live Speech Pace Indicator */}
            <div class="insp-section">
              <div class="field-head">
                <span class="field-label">配音与字幕</span>
                {pace && (
                  <span class="field-meta mono" title="理想中文口播语速为 3.8–4.5 字/秒">
                    <span class={`dot ${pace.tone}`} />
                    <span>
                      {pace.rate.toFixed(1)} 字/秒 · {pace.label}
                    </span>
                  </span>
                )}
              </div>
              <textarea
                class="studio-textarea"
                rows={2}
                value={dialogue}
                onInput={(e) => setDialogue((e.currentTarget as HTMLTextAreaElement).value)}
                placeholder="输入台词，自动同步配音与外挂字幕..."
              />
            </div>

            {/* 5. Generation Spec + Collapsible Advanced */}
            {shot.kind === "ai_video" && (
              <div class="insp-section">
                <div class="field-head">
                  <span class="field-label">生成规格</span>
                  <span class="field-meta mono">{draftMode ? "480p" : shot.resolution}</span>
                </div>

                <div class="spec-row">
                  <select
                    class="studio-select"
                    value={model}
                    onChange={(e) => setModel((e.currentTarget as HTMLSelectElement).value)}
                  >
                    <option value="seedance-2.5">seedance-2.5</option>
                    <option value="seedance-2.0">seedance-2.0</option>
                    <option value="seedance-flash">seedance-flash</option>
                    <option value="wan-3.0">wan-3.0</option>
                  </select>

                  <label class="toggle-label" onClick={(e) => { e.preventDefault(); setDraftMode((v) => !v); }}>
                    <span class={`toggle-switch ${draftMode ? "on" : ""}`} role="switch" aria-checked={draftMode} />
                    <span>480p 样片</span>
                  </label>
                </div>

                <button
                  class="disclosure-btn"
                  onClick={() => setShowAdvanced((v) => !v)}
                  aria-expanded={showAdvanced}
                >
                  <span>高级与防错</span>
                  {showAdvanced ? <IconChevronUp size={13} /> : <IconChevronDown size={13} />}
                </button>

                {showAdvanced && (
                  <div class="advanced-body">
                    <label
                      class="check-row"
                      onClick={(e) => {
                        e.preventDefault();
                        setNoTextLock((v) => !v);
                      }}
                    >
                      <span>禁止画面生成内嵌文字与水印</span>
                      <span
                        class={`toggle-switch ${noTextLock ? "on" : ""}`}
                        role="switch"
                        aria-checked={noTextLock}
                      />
                    </label>
                    <input
                      class="studio-input"
                      value={sfxPrompt}
                      onInput={(e) => setSfxPrompt((e.currentTarget as HTMLInputElement).value)}
                      placeholder="环境音效与配乐描述"
                    />
                  </div>
                )}
              </div>
            )}
          </>
        )}
      </div>

      {/* Pinned Footer: Cost Readout + Actions */}
      <div class="insp-footer">
        <div class="cost-line mono">
          <span>
            预计 <strong>{estReroll}</strong>
          </span>
          <span style={{ color: exceedsBudget || exceedsFloor ? "var(--dot-err)" : "var(--text-tertiary)" }}>
            累计 {currencySymbol}
            {projectedSpent.toFixed(2)} / {currencySymbol}
            {budgetCap.toFixed(0)}
          </span>
        </div>

        {(exceedsBudget || exceedsFloor) && (
          <div class="cost-warn">
            <IconAlert size={12} />
            <span>{exceedsBudget ? "超出工程预算上限" : "扣除后将低于账户保底水位"}</span>
          </div>
        )}

        <div class="insp-actions-top">
          <button
            class="btn-subtle"
            disabled={busyAction !== null}
            onClick={() => onSaveShot(shot.shot_id, collectUpdates())}
          >
            <IconCheck size={13} />
            <span>保存</span>
          </button>
          <button
            class="btn-subtle"
            onClick={() => onAttachToChat(shot, collectUpdates())}
            title="将本镜改动打包为结构化修改单发给 AI"
          >
            <IconSend size={12} />
            <span>发指令给 AI</span>
          </button>
        </div>

        <button
          class="btn-neutral-cta"
          disabled={busyAction !== null}
          onClick={() => onRerollShot(shot.shot_id, collectUpdates(), draftMode)}
        >
          <IconRotateCcw size={13} />
          <span>
            {busyAction === `reroll:${shot.shot_id}`
              ? "渲染中..."
              : `${shot.kind === "motion_card" ? "重绘动效" : "重拍新 Take"} · ${estReroll}`}
          </span>
        </button>
      </div>
    </aside>
  );
}
