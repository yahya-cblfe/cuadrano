"use client";
import { useEffect, useRef, type ReactNode } from "react";
/** Panel lateral derecho (dialog modal): «Cómo conectar» de cada fuente. Esc o × cierran. */
export function Drawer({ open, title, sub, children, onClose }: { open: boolean; title: string; sub?: string; children: ReactNode; onClose: () => void }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => { const d = ref.current; if (!d) return; if (open && !d.open) d.showModal(); if (!open && d.open) d.close(); }, [open]);
  return (<dialog ref={ref} className="drawer" onClose={onClose} aria-labelledby="drw-t" onClick={(e) => { if (e.target === ref.current) onClose(); }}>
    <div className="drawer-in">
      <button className="drawer-x" aria-label="Cerrar" onClick={onClose}>×</button>
      <h2 id="drw-t">{title}</h2>{sub && <p className="muted small" style={{ margin: "0 0 14px" }}>{sub}</p>}
      {children}
    </div>
  </dialog>);
}
