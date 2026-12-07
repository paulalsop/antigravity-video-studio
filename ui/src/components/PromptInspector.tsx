import { useEffect, useMemo, useState } from "preact/hooks";
import type { GuardrailsConfig, QuotaInfo, Shot, VideoProject } from "../types";
import { IconAlert, IconCheck, IconChevronDown, IconChevronUp, IconImage, IconMic, IconRotateCcw, IconSend } from "./Icons";
import { FieldHead, shotCode, ToggleSwitch } from "./shared";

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
  onDirtyChange?: (dirty: boolean) => void;
}

const STYLE_PRESETS: Record<string, string[]> = {
  education: ["皮克斯 3D 卡通", "吉卜力绘本水彩", "科普 3D 扁平", "明亮清晨草地", "柔和棚拍"],
  ecommerce: ["微距流光", "高反差棚拍", "自然居家实景", "电影浅景深", "极简纯白"],
  game_cg: ["UE5 暗黑写实", "电影宽银幕", "高燃粒子爆发", "赛博霓虹暗调", "国风水墨"],
};

const MOTION_TEMPLATES = [
  ["formula_steps", "公式分步板书"], ["concept_diagram", "知识图谱卡片"], ["quiz_recap", "互动问答与口诀"],
  ["spec_callout", "卖点参数飞入"], ["price_cta", "价格对比 CTA"], ["cinematic_title", "宽银幕章节卡"],
  ["animatic_card", "分镜预演卡片"],
] as const;

const MODEL_RATES_CNY: Record<string, { draft: number; hd720: number; hd1080: number }> = {
  "seedance-2.5": { draft: 0.025, hd720: 0.072, hd1080: 0.105 },
  "seedance-2.0": { draft: 0.02, hd720: 0.058, hd1080: 0.085 },
  "seedance-flash": { draft: 0.015, hd720: 0.036, hd1080: 0.055 },
  "wan-3.0": { draft: 0.022, hd720: 0.06, hd1080: 0.095 },
};
const MODELS = Object.keys(MODEL_RATES_CNY);

interface DraftForm {
  anchorIds: string[]; actionPrompt: string; styleTags: string[]; camera: string; lighting: string;
  dialogue: string; sfxPrompt: string; model: string; draftMode: boolean; noTextLock: boolean;
  rawPrompt: string; motionTemplate: string; motionJson: string;
}

function fromShot(shot: Shot | null): DraftForm {
  return {
    anchorIds: shot?.anchor_ids || [], actionPrompt: shot?.action_prompt || "",
    styleTags: shot?.style_tags || [], camera: shot?.camera || "", lighting: shot?.lighting || "",
    dialogue: shot?.dialogue || "", sfxPrompt: shot?.sfx_prompt || "", model: shot?.model || "seedance-2.5",
    draftMode: Boolean(shot?.draft), noTextLock: shot?.no_embedded_text !== false,
    rawPrompt: shot?.custom_prompt_override || shot?.compiled_prompt || "",
    motionTemplate: shot?.motion_template || "formula_steps",
    motionJson: JSON.stringify(shot?.motion_payload || {}, null, 2),
  };
}

function computeSpeechPace(dialogue: string, durationSec: number): { rate: number; label: string; tone: "ok" | "warn" } | null {
  const cleaned = dialogue.replace(/[\s，。！？、；：""''（）()【】\[\]—…,.!?;:·]/g, "");
  if (!cleaned || durationSec <= 0) return null;
  const cjk = (cleaned.match(/[\u4e00-\u9fff]/g) || []).length;
  const rest = cleaned.replace(/[\u4e00-\u9fff]/g, " ");
  const digits = (rest.match(/[0-9]/g) || []).length;
  const words = (rest.match(/[A-Za-z]+/g) || []).length;
  const rate = Math.round(((cjk + Math.round(digits * 1.4) + words * 2) / durationSec) * 10) / 10;
  return rate > 5.0 ? { rate, label: "偏快", tone: "warn" } : rate < 2.2 ? { rate, label: "偏慢", tone: "warn" } : { rate, label: "舒适", tone: "ok" };
}

export function PromptInspector({
  project, shot, currencySymbol, currency, quota, guardrails, busyAction, onSaveShot, onRerollShot, onAttachToChat, onDirtyChange,
}: PromptInspectorProps) {
  const [viewMode, setViewMode] = useState<"card" | "source">("card");
  const [form, setForm] = useState<DraftForm>(() => fromShot(shot));
  const [showAdvanced, setShowAdvanced] = useState(false);

  // R2-BUG-06 fix: sync form when server-side updates modify the currently selected shot (upgrade/AI edit/chaining)
  const shotSyncKey = shot
    ? [shot.shot_id, shot.model, shot.resolution, shot.draft, shot.compiled_prompt, shot.action_prompt, shot.dialogue, shot.motion_template, (shot.anchor_ids || []).join(",")].join("|")
    : "";
  useEffect(() => { if (shot) setForm(fromShot(shot)); }, [shotSyncKey]);

  const isDirty = useMemo(() => (shot ? JSON.stringify(form) !== JSON.stringify(fromShot(shot)) : false), [form, shot]);
  const motionJsonError = useMemo(() => {
    if (shot?.kind !== "motion_card") return null;
    try {
      const parsed = JSON.parse(form.motionJson);
      return parsed && typeof parsed === "object" && !Array.isArray(parsed) ? null : "动效参数必须为 JSON 对象";
    } catch {
      return "JSON 语法有误，修正后方可保存";
    }
  }, [shot?.kind, form.motionJson]);

  useEffect(() => { onDirtyChange?.(isDirty); }, [isDirty, onDirtyChange]);

  const patch = <K extends keyof DraftForm>(key: K, val: DraftForm[K]) => setForm((prev) => ({ ...prev, [key]: val }));
  const toggleIn = (key: "anchorIds" | "styleTags", item: string) =>
    setForm((prev) => ({ ...prev, [key]: prev[key].includes(item) ? prev[key].filter((x) => x !== item) : [...prev[key], item] }));

  const pace = useMemo(() => computeSpeechPace(form.dialogue, shot?.duration || 0), [form.dialogue, shot?.duration]);

  const collectUpdates = (): Record<string, unknown> => {
    const base: Record<string, unknown> = {
      anchor_ids: form.anchorIds, action_prompt: form.actionPrompt, style_tags: form.styleTags,
      camera: form.camera, lighting: form.lighting, dialogue: form.dialogue, sfx_prompt: form.sfxPrompt,
      model: form.model, draft: form.draftMode, no_embedded_text: form.noTextLock,
    };
    if (viewMode === "source" && form.rawPrompt.trim() && form.rawPrompt.trim() !== (shot?.compiled_prompt || "").trim()) {
      base.custom_prompt_override = form.rawPrompt.trim();
    } else if (viewMode === "card") {
      base.custom_prompt_override = null;
    }
    if (shot?.kind === "motion_card") {
      base.motion_template = form.motionTemplate;
      base.motion_payload = JSON.parse(form.motionJson);
    }
    return base;
  };

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "s" && shot && busyAction === null && !motionJsonError) {
        e.preventDefault();
        onSaveShot(shot.shot_id, collectUpdates());
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [shot, form, viewMode, busyAction, motionJsonError]);

  if (!shot) {
    return (
      <aside class="col-right">
        <div class="insp-header"><div class="insp-heading">镜头精修</div></div>
        <div class="empty-note">在时间线中点选任意镜头以编辑参考锚点、画面动作、配音字幕与生成规格。</div>
      </aside>
    );
  }

  const trackStyles = STYLE_PRESETS[project.track] || STYLE_PRESETS.education;
  const spec = MODEL_RATES_CNY[form.model] || MODEL_RATES_CNY["seedance-2.5"];
  const rateCny = form.draftMode ? spec.draft : shot.resolution === "1080p" ? spec.hd1080 : spec.hd720;
  const effRate = currency === "USD" ? rateCny / 7.0 : rateCny;
  const nextCostNum = shot.kind === "motion_card" ? 0 : Math.round(effRate * (shot.duration || 5) * 100) / 100;
  const estReroll = nextCostNum === 0 ? "免费" : `${currencySymbol}${nextCostNum.toFixed(2)}`;
  const budgetCap = project.budget_limit || (currency === "USD" ? guardrails?.default_project_budget_usd : guardrails?.default_project_budget_cny) || 20;
  const projectedSpent = (project.charged_amount || 0) + (project.reserved_amount || 0) + nextCostNum;
  const exceedsBudget = nextCostNum > 0 && projectedSpent > budgetCap;
  const balanceFloor = currency === "USD" ? guardrails?.min_balance_floor_usd ?? null : guardrails?.min_balance_floor_cny ?? null;
  const exceedsFloor = nextCostNum > 0 && quota !== null && balanceFloor !== null && quota.available_balance - nextCostNum < balanceFloor;

  return (
    <aside class="col-right">
      <div class="insp-header">
        <div class="insp-heading">
          <span class="mono" style={{ color: "var(--accent)" }}>{shotCode(shot)}</span>
          <span>镜头精修</span>
          {isDirty && (
            <button class="btn-link" onClick={() => setForm(fromShot(shot))} title="放弃未保存的改动">还原</button>
          )}
        </div>
        <div class="mode-switch">
          {([["card", "参数"], ["source", "源码"]] as const).map(([m, lbl]) => (
            <button key={m} class={`mode-switch-btn ${viewMode === m ? "active" : ""}`} onClick={() => setViewMode(m)}>{lbl}</button>
          ))}
        </div>
      </div>

      <div class="insp-scroll">
        {viewMode === "source" ? (
          <div class="insp-section" style={{ flex: 1 }}>
            <FieldHead label="Prompt 源码" meta={<button class="btn-link" onClick={() => patch("rawPrompt", shot.compiled_prompt || "")}>恢复自动合成</button>} />
            <textarea class="studio-textarea mono" rows={14} value={form.rawPrompt} onInput={(e) => patch("rawPrompt", (e.currentTarget as HTMLTextAreaElement).value)} />
            <span class="field-meta">保存源码后将覆盖结构化参数；切回「参数」保存则恢复自动合成。</span>
          </div>
        ) : (
          <>
            <div class="insp-section">
              <FieldHead label="参考锚点" meta={<span class="field-meta mono">{shot.mode}</span>} />
              <div class="chip-list">
                {project.anchors.length === 0 ? (
                  <span class="field-meta">尚未添加素材，可在左栏拖入图片或录音</span>
                ) : project.anchors.map((anc) => {
                  const isBound = form.anchorIds.includes(anc.anchor_id);
                  return (
                    <button key={anc.anchor_id} class={`anchor-toggle ${isBound ? "bound" : ""}`} onClick={() => toggleIn("anchorIds", anc.anchor_id)} title={anc.name}>
                      <span class={`dot ${isBound ? "ok" : ""}`} />
                      {anc.asset_type === "audio" ? <IconMic size={11} /> : <IconImage size={11} />}
                      <span class="anchor-toggle-name">{anc.name}</span>
                    </button>
                  );
                })}
              </div>
            </div>

            {shot.kind === "motion_card" ? (
              <div class="insp-section">
                <FieldHead label="动效模板" meta={<span class="field-meta mono">60fps · 免费</span>} />
                <select class="studio-select" value={form.motionTemplate} onChange={(e) => patch("motionTemplate", (e.currentTarget as HTMLSelectElement).value)}>
                  {MOTION_TEMPLATES.map(([id, label]) => <option key={id} value={id}>{label}</option>)}
                </select>
                <textarea class="studio-textarea mono" rows={6} value={form.motionJson} onInput={(e) => patch("motionJson", (e.currentTarget as HTMLTextAreaElement).value)} />
                {motionJsonError && <div class="cost-warn"><IconAlert size={12} /><span>{motionJsonError}</span></div>}
              </div>
            ) : (
              <>
                <div class="insp-section">
                  <FieldHead label="画面动作" meta={<span class="field-meta mono">{Math.round(shot.duration)}s</span>} />
                  <textarea class="studio-textarea" rows={3} value={form.actionPrompt} onInput={(e) => patch("actionPrompt", (e.currentTarget as HTMLTextAreaElement).value)} placeholder="描述主体动作起止与物理细节..." />
                </div>

                <div class="insp-section">
                  <FieldHead label="风格与运镜" />
                  <div class="chip-list">
                    {trackStyles.map((tag) => (
                      <button key={tag} class={`tag-btn ${form.styleTags.includes(tag) ? "on" : ""}`} onClick={() => toggleIn("styleTags", tag)}>{tag}</button>
                    ))}
                  </div>
                  <div class="two-col-grid">
                    <input class="studio-input" value={form.camera} onInput={(e) => patch("camera", (e.currentTarget as HTMLInputElement).value)} placeholder="景别运镜" />
                    <input class="studio-input" value={form.lighting} onInput={(e) => patch("lighting", (e.currentTarget as HTMLInputElement).value)} placeholder="光影氛围" />
                  </div>
                </div>
              </>
            )}

            <div class="insp-section">
              <FieldHead
                label="配音与字幕"
                meta={pace && (
                  <span class="field-meta mono" title="理想中文口播语速为 3.8–4.5 字/秒">
                    <span class={`dot ${pace.tone}`} />
                    <span>{pace.rate.toFixed(1)} 字/秒 · {pace.label}</span>
                  </span>
                )}
              />
              <textarea class="studio-textarea" rows={2} value={form.dialogue} onInput={(e) => patch("dialogue", (e.currentTarget as HTMLTextAreaElement).value)} placeholder="输入台词，自动同步配音与外挂字幕..." />
            </div>

            {shot.kind === "ai_video" && (
              <div class="insp-section">
                <FieldHead label="生成规格" meta={<span class="field-meta mono">{form.draftMode ? "480p" : shot.resolution}</span>} />
                <div class="spec-row">
                  <select class="studio-select" value={form.model} onChange={(e) => patch("model", (e.currentTarget as HTMLSelectElement).value)}>
                    {MODELS.map((m) => <option key={m} value={m}>{m}</option>)}
                  </select>
                  <ToggleSwitch checked={form.draftMode} onToggle={() => patch("draftMode", !form.draftMode)} label="480p 样片" rowClass="toggle-label" labelFirst={false} />
                </div>
                <button class="disclosure-btn" onClick={() => setShowAdvanced((v) => !v)} aria-expanded={showAdvanced}>
                  <span>高级与防错</span>
                  {showAdvanced ? <IconChevronUp size={13} /> : <IconChevronDown size={13} />}
                </button>
                {showAdvanced && (
                  <div class="advanced-body">
                    <ToggleSwitch checked={form.noTextLock} onToggle={() => patch("noTextLock", !form.noTextLock)} label="禁止画面生成内嵌文字与水印" />
                    <input class="studio-input" value={form.sfxPrompt} onInput={(e) => patch("sfxPrompt", (e.currentTarget as HTMLInputElement).value)} placeholder="环境音效与配乐描述" />
                  </div>
                )}
              </div>
            )}
          </>
        )}
      </div>

      <div class="insp-footer">
        <div class="cost-line mono">
          <span>预计 <strong>{estReroll}</strong></span>
          <span style={{ color: exceedsBudget || exceedsFloor ? "var(--dot-err)" : "var(--text-tertiary)" }}>
            累计 {currencySymbol}{projectedSpent.toFixed(2)} / {currencySymbol}{budgetCap.toFixed(0)}
          </span>
        </div>

        {(exceedsBudget || exceedsFloor) && (
          <div class="cost-warn">
            <IconAlert size={12} />
            <span>{exceedsBudget ? "超出工程预算上限" : "扣除后将低于账户保底水位"}</span>
          </div>
        )}

        <div class="insp-actions-top">
          <button class={`btn-subtle ${isDirty ? "active" : ""}`} disabled={busyAction !== null || Boolean(motionJsonError)} onClick={() => onSaveShot(shot.shot_id, collectUpdates())} title="保存当前镜头修改 (Cmd/Ctrl+S)">
            {isDirty ? <span class="dot accent" /> : <IconCheck size={13} />}<span>{isDirty ? "保存 *" : "保存"}</span>
          </button>
          <button class="btn-subtle" disabled={Boolean(motionJsonError)} onClick={() => onAttachToChat(shot, collectUpdates())} title="将本镜改动打包为结构化修改单发给 AI">
            <IconSend size={12} /><span>发指令给 AI</span>
          </button>
        </div>

        <button class="btn-neutral-cta" disabled={busyAction !== null || Boolean(motionJsonError)} onClick={() => onRerollShot(shot.shot_id, collectUpdates(), form.draftMode)}>
          <IconRotateCcw size={13} />
          <span>{busyAction === `reroll:${shot.shot_id}` ? "渲染中..." : `${shot.kind === "motion_card" ? "重绘动效" : "重拍新 Take"} · ${estReroll}`}</span>
        </button>
      </div>
    </aside>
  );
}
