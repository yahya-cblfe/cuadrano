"use client";
import { useEffect, useRef, useState } from "react";
/** Hora HH:MM escrita a mano, con los «:» fijos: dos casillas (horas 0-23, minutos de 15 en 15). Las flechas suben y bajan
 *  (hora ±1, minutos ±15); se guarda al salir del campo o con Intro, solo si cambió. Sin el selector nativo (AM/PM en
 *  algunos navegadores, y no dejaba tocar los minutos). */
export function HoraMinutos({ hora, minuto, disabled, onSave, label }: { hora: number; minuto: number; disabled?: boolean; label: string;
  onSave: (h: number, m: number) => void }) {
  const [h, setH] = useState(String(hora).padStart(2, "0")), [m, setM] = useState(String(minuto).padStart(2, "0"));
  const mRef = useRef<HTMLInputElement>(null), caja = useRef<HTMLDivElement>(null);
  useEffect(() => { setH(String(hora).padStart(2, "0")); setM(String(minuto).padStart(2, "0")); }, [hora, minuto]);
  const limpio = (hh: string, mm: string): [number, number] => {
    const a = Math.min(23, Math.max(0, parseInt(hh || "0", 10) || 0)), b = Math.min(59, Math.max(0, parseInt(mm || "0", 10) || 0));
    return [a, Math.floor(b / 15) * 15];
  };
  const guardar = (hh = h, mm = m) => {
    const [a, b] = limpio(hh, mm);
    setH(String(a).padStart(2, "0")); setM(String(b).padStart(2, "0"));
    if (a !== hora || b !== minuto) onSave(a, b);
  };
  const tecla = (campo: "h" | "m") => (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "Enter") { e.currentTarget.blur(); return; }
    if (e.key !== "ArrowUp" && e.key !== "ArrowDown") return;
    e.preventDefault();
    const d = e.key === "ArrowUp" ? 1 : -1;
    if (campo === "h") setH(String((((parseInt(h || "0", 10) || 0) + d) % 24 + 24) % 24).padStart(2, "0"));
    else setM(String((((Math.floor((parseInt(m || "0", 10) || 0) / 15) * 15) + 15 * d) % 60 + 60) % 60).padStart(2, "0"));
  };
  const fuera = (e: React.FocusEvent) => { if (!caja.current?.contains(e.relatedTarget as Node)) guardar(); };   // al salir de las dos casillas
  return (<div className="hhmm" ref={caja} role="group" aria-label={label}>
    <input className="input" inputMode="numeric" maxLength={2} aria-label="Hora" disabled={disabled} value={h} onKeyDown={tecla("h")} onBlur={fuera}
      onFocus={(e) => e.currentTarget.select()} onChange={(e) => { const v = e.target.value.replace(/\D/g, "").slice(0, 2); setH(v); if (v.length === 2) mRef.current?.focus(); }} />
    <span aria-hidden="true">:</span>
    <input ref={mRef} className="input" inputMode="numeric" maxLength={2} aria-label="Minutos" disabled={disabled} value={m} onKeyDown={tecla("m")} onBlur={fuera}
      onFocus={(e) => e.currentTarget.select()} onChange={(e) => setM(e.target.value.replace(/\D/g, "").slice(0, 2))} />
  </div>);
}
