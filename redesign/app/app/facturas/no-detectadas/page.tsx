"use client";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { Shell } from "@/components/Shell";
import { FacturasTabs } from "@/components/FacturasTabs";
import { api, ApiError } from "@/lib/api";
import type { Undetected, UndetectedPage } from "@/lib/types";
import { useLoad } from "@/lib/useLoad";
import { Empty, Loading } from "@/components/State";
import { Confirm } from "@/components/ui";

const fechaA = (d: string) => (d ? new Date(d + "T12:00:00").toLocaleDateString("es-ES", { day: "numeric", month: "short", year: "numeric" }) : "");
const SRC: Record<string, string> = { gmail: "Gmail", drive: "Drive", telegram: "Telegram", upload: "Subida", email: "Correo" };
const srcName = (s: string) => SRC[s] ?? (s ? s.charAt(0).toUpperCase() + s.slice(1) : "—");
const Ico = ({ s }: { s: string }) => s === "gmail" || s === "email"
  ? <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true"><rect x="3" y="5" width="18" height="14" rx="2" /><path d="m3.5 6.5 8.5 7 8.5-7" /></svg>
  : s === "drive"
    ? <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinejoin="round" aria-hidden="true"><path d="M8 3h8l6 10.5-4 6.5H6l-4-6.5zM8 3l6 10.5M16 3 10 13.5M2 13.5h20" /></svg>
    : <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true"><path d="M6 3h9l4 4v14H6z" /></svg>;
/** Etiqueta corta del motivo (la frase entera, al pasar el ratón): las largas se salían de la columna. */
const CORTO: Record<string, string> = { repetida: "Ya la tenías", duplicada: "Duplicada", sin_nif_titular: "Sin tu NIF", nif_distinto: "Otro NIF",
  no_parece_factura: "No parece factura", no_es_tuya: "No es tuya", plantilla: "Plantilla vacía", antigua: "Antigua", mas_de_10_paginas: "Más de 10 páginas",
  demasiado_grande: "Demasiado grande", formato_no_soportado: "Formato no admitido", movida: "La quitaste tú", segun_correcciones: "Por tu corrección", descartada: "Descartada",
  imagen_correo: "Logo o firma", ya_descartada: "Ya descartada" };
const corto = (x: { reason: string; reasonCode?: string }) => (x.reasonCode && CORTO[x.reasonCode]) || (x.reason.length > 28 ? x.reason.slice(0, 26).trimEnd() + "…" : x.reason);
const clsMotivo = (m: string) => (m === "Duplicada" ? "dup" : m === "Plantilla" ? "tpl" : "");
const VACIA: UndetectedPage = { items: [], total: 0, bySource: {}, byReason: [] };

export default function NoDetectadas() {
  const [src, setSrc] = useState("");
  const [mot, setMot] = useState("");
  const [q, setQ] = useState(""); const [dq, setDq] = useState("");
  useEffect(() => { const t = setTimeout(() => setDq(q.trim()), 250); return () => clearTimeout(t); }, [q]);
  // una página (50) con los filtros aplicados en el servidor; «Cargar más» añade la siguiente
  const r = useLoad(() => api.undetectedPage({ source: src || undefined, reason: mot || undefined, q: dq || undefined })
    .catch((e) => { if (e instanceof ApiError && (e.status === 404 || e.status === 403 || e.status === 501)) return VACIA; throw e; }), [src, mot, dq]);
  const [extra, setExtra] = useState(false);
  const pg = r.data ?? VACIA;
  const rows = pg.items;
  const totalCuenta = Object.values(pg.bySource).reduce((a, n) => a + n, 0);   // todas las vivas, sin filtros
  const [msg, setMsg] = useState<{ t: string; err?: boolean; link?: boolean } | null>(null);
  const [ask, setAsk] = useState<"vaciar" | string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);   // "vaciar" mientras se vacía
  const vivo = useRef(true); useEffect(() => () => { vivo.current = false; }, []);
  const quita = (ids: string[]) => r.setData((d) => d ? { ...d, items: d.items.filter((x) => !ids.includes(x.id)), total: Math.max(0, d.total - ids.length) } : d);
  const marca = (id: string, p: Partial<Undetected>) => r.setData((d) => d ? { ...d, items: d.items.map((x) => (x.id === id ? { ...x, ...p } : x)) } : d);
  const masPagina = async () => {
    if (!pg.next) return; setExtra(true);
    try { const n = await api.undetectedPage({ source: src || undefined, reason: mot || undefined, q: dq || undefined, cursor: pg.next }); r.setData((d) => d ? { ...n, items: [...d.items, ...n.items.filter((x) => !d.items.some((y) => y.id === x.id))] } : n); }
    catch (e) { setMsg({ t: (e as Error).message, err: true }); } finally { setExtra(false); }
  };
  /** Restaurar al momento: la fila pasa a «Procesando…» y el servidor lo lee en segundo plano; se sigue su estado. */
  const restaurar = async (x: Undetected) => {
    setMsg(null); marca(x.id, { restoreState: "restoring", restoreMessage: undefined });
    try {
      const st = await api.restoreUndetected(x.id);
      let s = st.state;
      for (let i = 0; s === "restoring" && i < 120 && vivo.current; i++) {   // hasta ~3 min (la IA puede tardar)
        await new Promise((ok) => setTimeout(ok, i < 10 ? 1000 : 2000));
        const e = await api.restoreStatus(x.id).catch(() => null); if (!e) continue;
        s = e.state; if (e.state === "failed") { marca(x.id, { restoreState: "failed", restoreMessage: e.message_es }); return; }
      }
      if (s === "done" || s === "none") { quita([x.id]); setMsg({ t: `«${x.name}»: restaurada, revísala. Está en la bandeja de revisión.`, link: true }); }
      else if (s === "failed") marca(x.id, { restoreState: "failed", restoreMessage: st.message_es });
    } catch (e) { marca(x.id, { restoreState: "failed", restoreMessage: (e as Error).message || "No hemos podido recuperar el archivo." }); }
  };
  const borrar = async () => {
    const what = ask; setAsk(null); if (what === null) return;
    setMsg(null);
    if (what === "vaciar") {
      setBusy("vaciar");
      try { const res = await api.clearUndetected(); r.setData(VACIA); setMsg({ t: res.deleted === 1 ? "Lista vaciada: 1 archivo quitado." : "Lista vaciada." }); }
      catch (e) { setMsg({ t: (e as Error).message || "No hemos podido vaciar la lista.", err: true }); r.reload(); }
      finally { setBusy(null); }
    } else {
      const fila = rows.find((x) => x.id === what); quita([what]);   // al momento; si falla, vuelve
      try { await api.deleteUndetected(what); setMsg({ t: "Archivo eliminado de la lista." }); }
      catch (e) { if (fila) r.setData((d) => d ? { ...d, items: [fila, ...d.items] } : d); setMsg({ t: (e as Error).message || "No hemos podido eliminar el archivo.", err: true }); }
    }
  };
  const filtrado = !!src || !!mot || !!q.trim();
  const fuentes = Object.keys(pg.bySource);
  return (<Shell>
    <h1 className="h1">Facturas</h1>
    <FacturasTabs on="no-detectadas" ndCount={r.data ? totalCuenta : undefined} />
    <div className="between wrapflex" style={{ alignItems: "flex-start", marginTop: 20 }}>
      <div><h2 className="h2 tight">Descartadas</h2>
        <p className="lede small">Lo que no hemos contado como factura. Se borra solo a los 30 días. «Restaurar» lo vuelve a leer.</p></div>
      {totalCuenta > 0 && <button className="btn sm ghost" disabled={busy !== null} onClick={() => setAsk("vaciar")}>Vaciar lista</button>}
    </div>
    {r.loading && !r.data ? <Loading rows={4} /> : r.error ? (
      <Empty title="No hemos podido cargar esta lista." action={<button className="btn ghost" onClick={r.reload}>Reintentar</button>}>Tus facturas no se ven afectadas. Vuelve a intentarlo en unos segundos.</Empty>
    ) : (<>
      {(totalCuenta > 0 || filtrado) && (<div className="fbar">
        <label className="fg wide"><span>Buscar</span><input className="input" placeholder="Nombre del archivo" value={q} onChange={(e) => setQ(e.target.value)} /></label>
        <label className="fg"><span>Origen</span><select className="input" value={src} onChange={(e) => setSrc(e.target.value)}><option value="">Todos</option>{fuentes.map((s) => <option key={s} value={s}>{srcName(s)} ({pg.bySource[s]})</option>)}</select></label>
        <label className="fg w2"><span>Motivo</span><select className="input" value={mot} onChange={(e) => setMot(e.target.value)}><option value="">Todos</option>{pg.byReason.map((m) => <option key={m.code} value={m.code}>{m.reason} ({m.n})</option>)}</select></label>
      </div>)}
      {totalCuenta === 0 && !filtrado ? (
        <Empty title="Nada descartado." action={<Link className="btn ghost" href="/ajustes#fuentes">Ver fuentes</Link>}>Si algo no parece una factura, aparecerá aquí para que puedas recuperarlo.</Empty>
      ) : rows.length === 0 ? (
        <Empty title="Ningún archivo coincide con el filtro." action={<button className="btn ghost" onClick={() => { setSrc(""); setMot(""); setQ(""); }}>Ver todos</button>} />
      ) : (<>
        <p className="muted small" role="status" style={{ margin: "12px 0 0" }}>{pg.total} {pg.total === 1 ? "archivo descartado" : "archivos descartados"}{filtrado && pg.total !== totalCuenta ? ` de ${totalCuenta}` : ""} · últimos 30 días{r.loading ? " · actualizando…" : ""}</p>
        <div className="nd">
          <div className="cols" aria-hidden="true"><span>Archivo</span><span>Origen</span><span>Fecha</span><span>Motivo</span><span /></div>
          <ul style={{ listStyle: "none", padding: 0, margin: 0, display: "contents" }}>{rows.map((x) => (<li key={x.id} aria-busy={x.restoreState === "restoring"}>
            <div className="c-name"><div className="fname">{x.name}</div></div>
            <div className="c-meta"><span className="srcb"><Ico s={x.source} />{srcName(x.source)}</span><span className="srcb">{fechaA(x.date)}</span></div>
            <div className="c-reason"><div className={"rs " + clsMotivo(x.reason)}><span className="tag" title={x.reason}>{corto(x)}</span>{x.detail && <span className="muted small">{x.detail}</span>}
              {x.restoreState === "failed" && <span className="small err" role="alert">{x.restoreMessage || "No se ha podido recuperar."}</span>}</div></div>
            <div className="rowact">{x.restoreState === "restoring"
              ? <span className="small muted" role="status">Procesando…</span>
              : <button className="btn sm ghost" disabled={busy !== null || x.hasFile === false} title={x.hasFile === false ? "No guardamos copia de este archivo" : undefined} onClick={() => restaurar(x)}>{x.restoreState === "failed" ? "Reintentar" : "Restaurar"}</button>}
              <button className="btn sm ghost" disabled={busy !== null || x.restoreState === "restoring"} aria-label={`Eliminar ${x.name}`} onClick={() => setAsk(x.id)}>Eliminar</button></div>
          </li>))}</ul>
        </div>
        {pg.next && <div className="actions"><button className="btn ghost" disabled={extra} onClick={masPagina}>{extra ? "Cargando…" : `Cargar más (${pg.total - rows.length})`}</button></div>}</>)}
    </>)}
    {busy === "vaciar" && <p className="small muted" role="status">Vaciando la lista…</p>}
    {msg && <p className={"small " + (msg.err ? "err" : "muted")} role={msg.err ? "alert" : "status"}>{msg.t}{msg.link && <> <Link href="/facturas/revision">Revisarla ahora</Link></>}</p>}
    <Confirm open={ask !== null} title={ask === "vaciar" ? "¿Vaciar la lista?" : "¿Eliminar este archivo de la lista?"} confirmLabel="Eliminar" onConfirm={borrar} onClose={() => setAsk(null)}>{ask === "vaciar" ? "Se quitan todos de Cuadrano. No tocamos tus archivos en Gmail ni en Drive." : "Solo lo quitamos de Cuadrano. No tocamos tu archivo en Gmail ni en Drive."}</Confirm>
  </Shell>);
}
