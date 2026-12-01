"use client";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import { EV, EV_FIN, type Nuevas } from "@/lib/nuevas";

const DURA = 9000;   // ms en pantalla (se para con el ratón encima o con el foco dentro)
const PARTES = [["ingreso", "ingresos", "ingreso"], ["gasto", "gastos", "gasto"], ["revisar", "por revisar", "por revisar"]] as const;

/** Tarjeta que entra desde abajo cuando llegan facturas nuevas: número que sube, barra con el reparto ingresos / gastos /
 *  por revisar, «Ver» y una línea que se va gastando. Una detrás de otra si llegan varias. Cerrar o «Ver» marca el
 *  aviso como leído; si se va sola, el aviso se queda en la barra de arriba (AvisosBarra). */
export function NuevasFacturas() {
  const [cola, setCola] = useState<Nuevas[]>([]);
  const [n, setN] = useState(0);
  const [pausa, setPausa] = useState(false);
  const resto = useRef(DURA), desde = useRef(0);
  const a = cola[0];
  const total = a ? a.counts.ingreso + a.counts.gasto + a.counts.revisar : 0;

  useEffect(() => {
    const llega = (e: Event) => setCola((q) => [...q, (e as CustomEvent<Nuevas>).detail]);
    window.addEventListener(EV, llega); return () => window.removeEventListener(EV, llega);
  }, []);

  const cerrar = (read: boolean) => {
    if (!a) return;
    if (a.id && read) api.readNotification(a.id).catch(() => {});
    window.dispatchEvent(new CustomEvent(EV_FIN, { detail: { id: a.id, read } }));
    resto.current = DURA; setCola((q) => q.slice(1));
  };

  useEffect(() => {   // el número sube de 0 al total
    if (!a) return;
    const reducir = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    if (reducir) { setN(total); return; }
    let raf = 0; const t0 = performance.now(), ms = Math.min(900, 250 + total * 60);
    const paso = (t: number) => { const p = Math.min(1, (t - t0) / ms); setN(Math.round(total * (1 - Math.pow(1 - p, 3)))); if (p < 1) raf = requestAnimationFrame(paso); };
    setN(0); raf = requestAnimationFrame(paso); return () => cancelAnimationFrame(raf);
  }, [a, total]);

  useEffect(() => {   // se va sola (sin marcar como leído) cuando se gasta la línea
    if (!a || pausa) return;
    desde.current = Date.now();
    const t = setTimeout(() => cerrar(false), resto.current);
    return () => { clearTimeout(t); resto.current = Math.max(1200, resto.current - (Date.now() - desde.current)); };
  }, [a, pausa]);   // eslint-disable-line react-hooks/exhaustive-deps

  if (!a) return null;
  const titulo = a.title.replace(/^\D*\d+\s*/, "");   // «Tu escaneo trajo 3 facturas nuevas» → el número va aparte, grande
  const origen = a.title.match(/^\D*?(?=\d)/)?.[0].replace(/\s*(trajo|:)\s*$/, "").trim();   // «Tu escaneo automático» / «Escaneo terminado»
  return (<div className="nf" role="status" aria-live="polite" key={(a.id || "") + total}
    onMouseEnter={() => setPausa(true)} onMouseLeave={() => setPausa(false)} onFocus={() => setPausa(true)} onBlur={() => setPausa(false)}>
    <div className="nf-top">
      <span className="nf-campana" aria-hidden="true"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8"><path d="M6 8a6 6 0 1 1 12 0c0 7 3 8 3 8H3s3-1 3-8M10 20a2 2 0 0 0 4 0" /></svg></span>
      <span className="nf-num" aria-label={`${total}`}>{n}</span>
      <div className="nf-t"><strong>{titulo}</strong>{origen && <span className="muted small">{origen}</span>}</div>
      <button className="iconbtn" aria-label="Cerrar el aviso" onClick={() => cerrar(true)}>✕</button>
    </div>
    <div className="nf-barra" aria-hidden="true">{PARTES.map(([k]) => a.counts[k] ? <i key={k} className={`nf-${k}`} style={{ flexGrow: a.counts[k] }} /> : null)}</div>
    <div className="nf-pie">
      <div className="nf-chips">{PARTES.map(([k, pl, sg], i) => a.counts[k] ? <span key={k} className="nf-chip" style={{ animationDelay: `${180 + i * 90}ms` }}><i className={`nf-${k}`} />{a.counts[k]} {a.counts[k] === 1 ? sg : pl}</span> : null)}</div>
      <Link className="btn sm" href={a.link || "/facturas"} onClick={() => cerrar(true)}>{a.counts.revisar ? "Revisar" : "Ver"}</Link>
    </div>
    <span className="nf-vida" style={{ animationDuration: `${DURA}ms`, animationPlayState: pausa ? "paused" : "running" }} aria-hidden="true" />
  </div>);
}
