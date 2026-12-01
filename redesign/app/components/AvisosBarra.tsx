"use client";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import { EV_FIN, mostrarNuevas } from "@/lib/nuevas";
import type { Notice } from "@/lib/types";

const VISTOS = "cuadrano-avisos-vistos";   // avisos que ya salieron como emergente en este navegador (no se repiten)
const CADA_MS = 60_000;                    // se vuelve a mirar cada minuto mientras la pestaña está a la vista
const DE_FACTURAS = new Set(["escaneo", "telegram", "email"]);
const leerVistos = (): string[] => { try { return JSON.parse(localStorage.getItem(VISTOS) || "[]"); } catch { return []; } };
const guardarVistos = (l: string[]) => { try { localStorage.setItem(VISTOS, JSON.stringify(l.slice(-50))); } catch { /* sin almacenamiento */ } };

/** Barra bajo la cabecera con el último aviso sin leer (p. ej. «Tu escaneo automático trajo 5 facturas nuevas»): «Ver» lo
 *  abre y lo marca como leído; ✕ solo lo cierra. Si el aviso es de facturas nuevas y aún no se ha visto en este navegador,
 *  sale antes como tarjeta emergente (NuevasFacturas) y la barra lo muestra solo si la tarjeta se va sin abrirlo.
 *  El de cancelación («cancelada») lleva además «Reactivar» (POST /billing/reactivate).
 *  Se vuelve a mirar al navegar, tras cada cambio (cuadrano:refresh) y cada minuto con la pestaña a la vista. */
export function AvisosBarra() {
  const [items, setItems] = useState<Notice[]>([]);
  const [fuera, setFuera] = useState<Set<string>>(new Set());   // en la tarjeta emergente ahora mismo
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState(false);
  const vistos = useRef<string[] | null>(null);
  useEffect(() => {
    const cargar = () => api.notifications().then((r) => {
      setItems(r.items);
      vistos.current ??= leerVistos();
      const nuevos = r.items.filter((a) => DE_FACTURAS.has(a.kind) && a.counts && !vistos.current!.includes(a.id + ":" + a.createdAt)).reverse();
      if (!nuevos.length) return;
      vistos.current = [...vistos.current, ...nuevos.map((a) => a.id + ":" + a.createdAt)]; guardarVistos(vistos.current);
      setFuera((s) => new Set([...s, ...nuevos.map((a) => a.id)]));
      for (const a of nuevos) mostrarNuevas({ id: a.id, counts: a.counts!, title: a.title, link: a.link });
    }).catch(() => {});
    const fin = (e: Event) => {
      const { id, read } = (e as CustomEvent<{ id?: string; read: boolean }>).detail;
      if (!id) return;
      setFuera((s) => { const n = new Set(s); n.delete(id); return n; });
      if (read) setItems((l) => l.filter((x) => x.id !== id));
    };
    const visible = () => { if (document.visibilityState === "visible") cargar(); };
    cargar(); const t = setInterval(visible, CADA_MS);
    window.addEventListener("cuadrano:refresh", cargar); window.addEventListener(EV_FIN, fin); document.addEventListener("visibilitychange", visible);
    return () => { clearInterval(t); window.removeEventListener("cuadrano:refresh", cargar); window.removeEventListener(EV_FIN, fin); document.removeEventListener("visibilitychange", visible); };
  }, []);
  const lista = items.filter((x) => !fuera.has(x.id));
  const a = lista[0];
  useEffect(() => { setBusy(false); setErr(false); }, [a?.id]);
  if (!a) return null;
  const cerrar = () => { setItems((l) => l.filter((x) => x.id !== a.id)); api.readNotification(a.id).catch(() => {}); };
  const reactivar = () => {
    if (busy) return;
    setBusy(true); setErr(false);
    api.reactivateSubscription().then(() => { cerrar(); window.dispatchEvent(new Event("cuadrano:refresh")); })
      .catch(() => { setErr(true); setBusy(false); });
  };
  return (<div className="avisobar" role="status">
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true"><path d="M6 8a6 6 0 1 1 12 0c0 7 3 8 3 8H3s3-1 3-8M10 20a2 2 0 0 0 4 0" /></svg>
    <div className="avisobar-t"><strong>{a.title}</strong>{a.text && <span className="muted"> · {a.text}</span>}{lista.length > 1 && <span className="muted"> · y {lista.length - 1} más</span>}</div>
    {a.kind === "cancelada" && <button className="btn sm" type="button" disabled={busy} onClick={reactivar}>{busy ? "Reactivando…" : "Reactivar"}</button>}
    {a.link && <Link className="btn sm" href={a.link} onClick={cerrar}>Ver</Link>}
    {err && <span className="muted small">No se ha podido reactivar.</span>}
    <button className="iconbtn" aria-label="Cerrar el aviso" onClick={cerrar}>✕</button>
  </div>);
}
