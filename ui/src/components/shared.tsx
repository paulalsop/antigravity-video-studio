import type { ComponentChildren } from "preact";
import { useEffect } from "preact/hooks";
import type { Shot, ShotTake } from "../types";
import { IconClose } from "./Icons";

export const shotCode = (shot: Pick<Shot, "index">): string => `S${String(shot.index).padStart(2, "0")}`;

export function getActiveTake(shot: Shot | null | undefined): ShotTake | null {
  if (!shot?.takes?.length) return null;
  const idx = shot.active_take_index >= 0 && shot.active_take_index < shot.takes.length
    ? shot.active_take_index : shot.takes.length - 1;
  return shot.takes[idx] || null;
}

export function formatTimeMMSS(totalSec: number, round = false): string {
  const s = Math.max(0, round ? Math.round(totalSec) : Math.floor(totalSec));
  return `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
}

export function ToggleSwitch({
  checked, onToggle, label, rowClass = "check-row", labelFirst = true,
}: {
  checked: boolean; onToggle: () => void; label: string; rowClass?: string; labelFirst?: boolean;
}) {
  const sw = <span class={`toggle-switch ${checked ? "on" : ""}`} role="switch" aria-checked={checked} />;
  return (
    <label class={rowClass} onClick={(e) => { e.preventDefault(); onToggle(); }}>
      {labelFirst ? <><span>{label}</span>{sw}</> : <>{sw}<span>{label}</span></>}
    </label>
  );
}

export function FieldHead({ label, meta }: { label: ComponentChildren; meta?: ComponentChildren }) {
  return (
    <div class="field-head">
      <span class="field-label">{label}</span>
      {meta}
    </div>
  );
}

export function Modal({
  title, icon, wide = false, onClose, footer, footerEnd = false, children,
}: {
  title: ComponentChildren; icon: ComponentChildren; wide?: boolean;
  onClose: () => void; footer?: ComponentChildren; footerEnd?: boolean; children: ComponentChildren;
}) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") { e.preventDefault(); onClose(); } };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <div class="modal-backdrop" role="dialog" aria-modal="true" onClick={onClose}>
      <div class={`modal-card ${wide ? "modal-wide" : ""}`} onClick={(e) => e.stopPropagation()}>
        <div class="modal-header">
          <div class="modal-title">{icon}<span>{title}</span></div>
          <button class="btn-icon-only" onClick={onClose} aria-label="关闭" title="关闭 (Esc)"><IconClose size={14} /></button>
        </div>
        <div class="modal-body">{children}</div>
        {footer && <div class={`modal-footer ${footerEnd ? "end" : ""}`}>{footer}</div>}
      </div>
    </div>
  );
}
