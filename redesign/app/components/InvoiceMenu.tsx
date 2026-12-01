"use client";
import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
export type MenuItem = { label: string; onClick: () => void; danger?: boolean; hidden?: boolean };
/** Menú de tres puntos de una factura: se abre con clic o teclado, se cierra con Esc, al elegir, al pulsar fuera o al hacer
 *  scroll. Se pinta fuera de la lista (portal, posición fija): las filas animadas quedaban por encima del menú. */
export function InvoiceMenu({ label, items }: { label: string; items: MenuItem[] }) {
  const [pos, setPos] = useState<{ top?: number; bottom?: number; right: number } | null>(null);
  const btn = useRef<HTMLButtonElement>(null);
  const menu = useRef<HTMLDivElement>(null);
  const abrir = () => {   // hacia arriba si no cabe debajo (las últimas filas de la lista)
    const r = btn.current?.getBoundingClientRect(); if (!r) return;
    const alto = items.filter((x) => !x.hidden).length * 40 + 10, right = window.innerWidth - r.right;
    setPos(r.bottom + 4 + alto > window.innerHeight && r.top - 4 - alto > 0 ? { bottom: window.innerHeight - r.top + 4, right } : { top: r.bottom + 4, right });
  };
  useEffect(() => {
    if (!pos) return;
    const cierra = () => setPos(null);
    const fuera = (e: MouseEvent) => { const t = e.target as Node; if (!btn.current?.contains(t) && !menu.current?.contains(t)) cierra(); };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") { cierra(); btn.current?.focus(); } };
    document.addEventListener("mousedown", fuera); document.addEventListener("keydown", esc);
    window.addEventListener("scroll", cierra, true); window.addEventListener("resize", cierra);
    menu.current?.querySelector<HTMLButtonElement>("[role=menuitem]")?.focus();
    return () => { document.removeEventListener("mousedown", fuera); document.removeEventListener("keydown", esc); window.removeEventListener("scroll", cierra, true); window.removeEventListener("resize", cierra); };
  }, [pos]);
  const nav = (e: React.KeyboardEvent) => {
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
    e.preventDefault();
    const b = [...(menu.current?.querySelectorAll<HTMLButtonElement>("[role=menuitem]") ?? [])];
    const i = b.indexOf(document.activeElement as HTMLButtonElement);
    b[(i + (e.key === "ArrowDown" ? 1 : b.length - 1)) % b.length]?.focus();
  };
  return (<div className="kmenu">
    <button ref={btn} className="iconbtn" aria-label={label} aria-haspopup="menu" aria-expanded={!!pos} title="Más acciones" onClick={(e) => { e.stopPropagation(); if (pos) setPos(null); else abrir(); }}>
      <svg viewBox="0 0 24 24" width="18" height="18" fill="currentColor" aria-hidden="true"><circle cx="12" cy="5" r="1.7" /><circle cx="12" cy="12" r="1.7" /><circle cx="12" cy="19" r="1.7" /></svg></button>
    {pos && createPortal(<div className="menu" ref={menu} role="menu" style={{ top: pos.top, bottom: pos.bottom, right: pos.right }} onKeyDown={nav}>{items.filter((x) => !x.hidden).map((x) => (
      <button key={x.label} role="menuitem" className={x.danger ? "danger" : ""} onClick={(e) => { e.stopPropagation(); setPos(null); x.onClick(); }}>{x.label}</button>))}</div>, document.body)}
  </div>);
}
