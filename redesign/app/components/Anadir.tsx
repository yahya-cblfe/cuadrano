"use client";
import { useEffect, useRef } from "react";
import { prepararFoto } from "@/lib/foto";
import { buscarAhora, useEscaneo } from "@/lib/escaneo";

const ACEPTA = "application/pdf,image/*,.xml,.xlsx,.xls,.csv,.ods,.docx,.odt";
const subir = (files: File[]) => { if (files.length) window.dispatchEvent(new CustomEvent("cuadrano:subir", { detail: files })); };
const abrir = () => window.dispatchEvent(new Event("cuadrano:anadir"));
/** Las opciones con archivo son <label>: Enter o espacio abren el selector, como un botón. */
const teclado = (e: React.KeyboardEvent<HTMLLabelElement>) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); e.currentTarget.querySelector("input")?.click(); } };

/** El botón «+»: en el móvil, en el centro de la barra de abajo; en el ordenador, «+ Añadir» arriba. Cualquier pantalla puede
 *  abrir la hoja con el evento cuadrano:anadir. Las fotos se reducen antes de subirlas (lib/foto); todo entra por la subida
 *  de siempre (SoltarArchivos: aviso y refresco). */
export function BotonAnadir({ fab }: { fab?: boolean }) {
  return fab
    ? <button type="button" className="fab" onClick={abrir} aria-label="Añadir facturas"><svg viewBox="0 0 24 24" width="26" height="26" fill="none" stroke="currentColor" strokeWidth="2.2" aria-hidden="true"><path d="M12 5v14M5 12h14" /></svg></button>
    : <button type="button" className="btn sm anadir" onClick={abrir}>+ Añadir</button>;
}

export function HojaAnadir() {
  const ref = useRef<HTMLDialogElement>(null);
  const esc = useEscaneo();
  useEffect(() => {
    const f = () => { const d = ref.current; if (d && !d.open) d.showModal(); };
    window.addEventListener("cuadrano:anadir", f); return () => window.removeEventListener("cuadrano:anadir", f);
  }, []);
  const cerrar = () => ref.current?.close();
  const elegidas = async (e: React.ChangeEvent<HTMLInputElement>, foto: boolean) => {
    const l = Array.from(e.target.files ?? []); e.target.value = ""; cerrar();
    subir(foto ? await Promise.all(l.map(prepararFoto)) : l);
  };
  return (<dialog ref={ref} className="dialog hoja" aria-label="Añadir facturas" onClick={(e) => { if (e.target === ref.current) cerrar(); }}>
    <div className="hoja-in">
      <label className="hoja-op" tabIndex={0} role="button" onKeyDown={teclado}><span className="hoja-ico" aria-hidden="true"><svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" strokeWidth="1.8"><path d="M4 8h3l2-3h6l2 3h3v11H4z" /><circle cx="12" cy="13" r="3.5" /></svg></span>
        <span><strong>Hacer una foto</strong><span className="muted small">De un ticket o una factura en papel</span></span>
        <input type="file" hidden accept="image/*" capture="environment" onChange={(e) => elegidas(e, true)} /></label>
      <label className="hoja-op" tabIndex={0} role="button" onKeyDown={teclado}><span className="hoja-ico" aria-hidden="true"><svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" strokeWidth="1.8"><path d="M12 16V4M7 9l5-5 5 5M4 16v4h16v-4" /></svg></span>
        <span><strong>Subir archivos</strong><span className="muted small">PDF, fotos, Excel o XML</span></span>
        <input type="file" hidden multiple accept={ACEPTA} onChange={(e) => elegidas(e, false)} /></label>
      {esc.fuente && <button type="button" className="hoja-op" disabled={esc.busy} onClick={() => { buscarAhora(); cerrar(); }}>
        <span className="hoja-ico" aria-hidden="true">{esc.busy ? <span className="spin" /> : <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" strokeWidth="1.8"><path d="M21 12a9 9 0 1 1-2.6-6.4M21 4v5h-5" /></svg>}</span>
        <span><strong>{esc.busy ? "Buscando…" : "Buscar en mi correo ahora"}</strong><span className="muted small">{esc.fuente.type === "google" ? "Gmail y Drive" : esc.fuente.label}</span></span></button>}
      <button type="button" className="btn ghost block" onClick={cerrar}>Cancelar</button>
    </div>
  </dialog>);
}
