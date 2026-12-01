"use client";
import { useEffect, useRef, type ReactNode } from "react";
/** Accessible on/off switch (role=switch; Space/Enter toggle natively as a button). */
export function Switch({ checked, onChange, label, disabled }: { checked: boolean; onChange: (v: boolean) => void; label: string; disabled?: boolean }) {
  return (<button type="button" role="switch" aria-checked={checked} className="switch" disabled={disabled} onClick={() => onChange(!checked)}>
    <span className="track" aria-hidden="true" /><span>{label}</span></button>);
}
/** Modal confirmation built on <dialog> (focus trap + Esc for free). */
export function Confirm({ open, title, children, confirmLabel, busy, onConfirm, onClose }: { open: boolean; title: string; children?: ReactNode; confirmLabel: string; busy?: boolean; onConfirm: () => void; onClose: () => void }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => { const d = ref.current; if (!d) return; if (open && !d.open) d.showModal(); if (!open && d.open) d.close(); }, [open]);
  return (<dialog ref={ref} className="dialog" onClose={onClose} aria-labelledby="dlg-t">
    <h2 id="dlg-t">{title}</h2>{children && <p>{children}</p>}
    <div className="actions"><button className="btn" disabled={busy} onClick={onConfirm} autoFocus>{busy ? "Un momento…" : confirmLabel}</button><button className="btn ghost" onClick={onClose}>Cancelar</button></div>
  </dialog>);
}
