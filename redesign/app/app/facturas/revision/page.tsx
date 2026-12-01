"use client";
import { useEffect, useState } from "react";
import { Shell } from "@/components/Shell";
import { FacturasTabs } from "@/components/FacturasTabs";
import { api, isMock } from "@/lib/api";
import { useLoad } from "@/lib/useLoad";
import { Empty, ErrorBox, Loading } from "@/components/State";
import type { Kind } from "@/lib/types";
import { eur, fecha, fuente } from "@/components/fmt";
import { InvoiceDetail } from "@/components/InvoiceDetail";
import { Deducible } from "@/components/Deducible";
/** Vista previa del original. Se descarga con fetch y se muestra desde un blob: así un archivo que el servidor marca como «attachment»
 *  (xml, docx…) o un PDF con CSP sandbox NUNCA se convierte en una descarga al cambiar de factura. */
function Preview({ id }: { id: string }) {
  const [st, setSt] = useState<"loading" | "none" | "other" | { url: string; pdf: boolean }>("loading");
  useEffect(() => {
    let dead = false, obj = ""; const ac = new AbortController();
    setSt("loading");
    fetch(api.invoiceFile(id), { credentials: "include", signal: ac.signal }).then(async (r) => {
      if (!r.ok) throw new Error();
      const t = (r.headers.get("content-type") || "").split(";")[0].trim().toLowerCase();
      if (t !== "application/pdf" && !t.startsWith("image/")) { ac.abort(); if (!dead) setSt("other"); return; }
      const b = await r.blob(); if (dead) return;
      obj = URL.createObjectURL(b); setSt({ url: obj, pdf: t === "application/pdf" });
    }).catch(() => { if (!dead && !ac.signal.aborted) setSt("none"); });
    return () => { dead = true; ac.abort(); if (obj) URL.revokeObjectURL(obj); };
  }, [id]);
  const link = <a className="small" href={api.invoiceFile(id)} target="_blank" rel="noopener noreferrer">Ver original</a>;
  if (st === "loading") return <div className="muted small center">Cargando documento…</div>;
  if (st === "none") return <div className="muted small center">El documento original no está disponible.</div>;
  if (st === "other") return <div className="muted small center"><p>No se puede mostrar este tipo de archivo aquí.</p>{link}</div>;
  return (<>{st.pdf ? <iframe title="Factura" src={st.url} className="pdf" /> : <img alt="Factura" src={st.url} style={{ maxWidth: "100%" }} />}<div className="center" style={{ marginTop: 8 }}>{link}</div></>);
}
export default function Revision() {
  const r = useLoad(() => api.invoices({ status: "por_revisar", limit: 200 }));   // la bandeja trae hasta 200; al acabarlas, las siguientes
  const [done, setDone] = useState<string[]>([]);
  const [idx, setIdx] = useState(0);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [undo, setUndo] = useState<string | null>(null);
  const [editar, setEditar] = useState<string | null>(null);
  const items = r.data?.items ?? [];
  const left = items.filter((i) => !done.includes(i.id));
  const pos = Math.min(idx, Math.max(0, left.length - 1));
  const cur = left[pos];
  const ir = (d: number) => setIdx(Math.min(Math.max(pos + d, 0), left.length - 1));
  const pendientes = Math.max(0, (r.data?.total ?? items.length) - done.length);   // todas las por revisar, no solo las cargadas
  useEffect(() => { if (r.data && !left.length && pendientes > 0) { setDone([]); setIdx(0); r.reload(); } }, [left.length, pendientes]); // eslint-disable-line react-hooks/exhaustive-deps
  const [kind, setKind] = useState<Kind>("gasto");
  useEffect(() => { if (cur) setKind(cur.kind); }, [cur?.id]);
  const act = async (fn: () => Promise<unknown>, label: string) => {
    if (!cur || busy) return; setBusy(true); setErr("");
    try { await fn(); setDone((d) => [...d, cur.id]); setUndo(label === "discard" ? cur.id : null); window.dispatchEvent(new Event("cuadrano:refresh")); } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  };
  const confirm = () => cur && act(() => api.confirmInvoice(cur.id, { kind }), "confirm");
  const discard = () => cur && act(() => api.discardInvoice(cur.id), "discard");
  const [aviso, setAviso] = useState("");
  const releer = async () => {   // Pro: se lee otra vez con el escáner de hoy; vuelve a la bandeja actualizada en unos minutos
    if (!cur || busy) return; setBusy(true); setErr(""); setAviso("");
    try { const r = await api.rereadInvoices([cur.id]); setAviso(r.message_es); setDone((d) => [...d, cur.id]); setTimeout(() => r && window.dispatchEvent(new Event("cuadrano:refresh")), 30000); }
    catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  };
  useEffect(() => {
    const h = (e: KeyboardEvent) => { const t = (e.target as HTMLElement).tagName; if (t === "INPUT" || t === "BUTTON" || t === "A") return;
      if (e.key === "Enter") confirm(); if (e.key === "ArrowRight") ir(1); if (e.key === "ArrowLeft") ir(-1); };
    window.addEventListener("keydown", h); return () => window.removeEventListener("keydown", h);
  });
  return (<Shell>
    <h1 className="h1">Facturas</h1>
    <FacturasTabs on="revision" count={pendientes} />
    {r.loading ? <Loading rows={6} /> : r.error ? <ErrorBox message={r.error} onRetry={r.reload} /> : !cur ? (
      <Empty title="Todo cuadrado.">No hay nada que revisar.</Empty>) : (<>
      <p className="muted">Confirma lo que no tenemos claro. Lo demás ya está.</p>
      <div className="review fadein" key={cur.id}>
        <div className="doc" aria-label="Vista previa del documento">{isMock ? (
          <div className="paper"><div className="pl w60" /><div className="pl w40" /><div className="pl w80" /><div className="pl w70" /><div className="pl w30" /><div className="muted small center">Vista previa del PDF (ejemplo)</div></div>
        ) : <Preview id={cur.id} />}</div>
        <div>
          {cur.reason && <div className="why">{cur.reason}</div>}
          <h2 className="h2 tight">{cur.issuer}</h2>
          <p className="muted small">Recibida por {fuente[cur.source].toLowerCase()} · {fecha(cur.receivedAt)}</p>
          <dl className="fields">
            <dt>Tipo</dt><dd><div className="seg small">{(["gasto", "ingreso"] as const).map((x) => <button key={x} className={kind === x ? "on" : ""} onClick={() => setKind(x)}>{x === "gasto" ? "Gasto" : "Ingreso"}</button>)}</div></dd>
            <dt>Fecha</dt><dd>{cur.date && !isNaN(new Date(cur.date.slice(0, 10) + "T12:00:00").getTime()) ? new Date(cur.date.slice(0, 10) + "T12:00:00").toLocaleDateString("es-ES") : "Sin fecha"}</dd>
            <dt>NIF/CIF</dt><dd>{cur.issuerNif || "—"}</dd>
            <dt>Base</dt><dd>{eur(cur.base)}</dd>
            <dt>IVA {cur.vatRate} %</dt><dd>{eur(cur.vat)}</dd>
            {cur.irpf > 0 && (<><dt>IRPF</dt><dd>−{eur(cur.irpf)}</dd></>)}
            <dt>Total</dt><dd><strong>{eur(cur.total)}</strong></dd>
            <dt>Categoría</dt><dd>{cur.category}</dd>
          </dl>
          {cur.kind === "gasto" && cur.deductible && <Deducible invoice={cur} onChange={(n) => r.setData((d) => d ? { ...d, items: d.items.map((x) => x.id === n.id ? { ...x, ...n } : x) } : d)} />}
          {err && <p className="err small" role="alert">{err}</p>}
          {aviso && <p className="saved small" role="status">{aviso}</p>}
          <div className="actions"><button className="btn" disabled={busy} onClick={confirm}>{busy ? "Guardando…" : <>Confirmar <kbd>↵</kbd></>}</button><button className="btn ghost" disabled={busy} onClick={() => setEditar(cur.id)}>Editar datos</button><button className="btn ghost" disabled={busy} onClick={releer} title="Pro: la leemos otra vez con el escáner actual">Volver a leer</button><button className="btn ghost" disabled={busy} onClick={discard}>No es factura</button></div>
          <div className="revnav"><button className="iconbtn" aria-label="Anterior" disabled={pos <= 0} onClick={() => ir(-1)}>←</button>
            <span className="muted small" aria-live="polite">{pos + 1} de {pendientes}</span>
            <button className="iconbtn" aria-label="Siguiente" disabled={pos >= left.length - 1} onClick={() => ir(1)}>→</button>
            <span className="muted tiny">o usa ← → del teclado</span></div>
        </div>
      </div></>)}
    <InvoiceDetail id={editar} onClose={() => setEditar(null)} startEditing actions={{ onReviewed: () => { setEditar(null); confirm(); }, onMove: () => setEditar(null), onDelete: () => setEditar(null),
      onChanged: (n) => { r.setData((d) => d ? { ...d, items: d.items.map((x) => (x.id === n.id ? { ...x, ...n } : x)) } : d); setEditar(null); } }} />
    {undo && <div className="toast" role="status">Descartada. <button onClick={async () => { try { await api.restoreInvoice(undo); setDone((d) => d.filter((x) => x !== undo)); setUndo(null); window.dispatchEvent(new Event("cuadrano:refresh")); } catch (e) { setErr((e as Error).message || "No hemos podido deshacerlo."); setUndo(null); } }}>Deshacer</button></div>}
  </Shell>);
}
