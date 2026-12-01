"use client";
import { useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import type { Invoice } from "@/lib/types";
import { useLoad } from "@/lib/useLoad";
import { ErrorBox, Loading } from "@/components/State";
import { eur, fuente } from "@/components/fmt";
import { Deducible } from "@/components/Deducible";
const fechaL = (d?: string | null) => (d ? new Date(d.length > 10 ? d : d + "T12:00:00").toLocaleDateString("es-ES", { day: "numeric", month: "long", year: "numeric" }) : "—");
const ESTADO: Record<string, string> = { confirmada: "Confirmada", por_revisar: "Por revisar", descartada: "Descartada" };
export type DetailActions = { onReviewed: (i: Invoice) => void; onMove: (i: Invoice) => void; onDelete: (i: Invoice) => void;
  /** tras editar o pasar a revisión: la lista pone la factura nueva */ onChanged?: (i: Invoice) => void };
type Form = { kind: "ingreso" | "gasto"; issuer: string; issuerNif: string; date: string; base: string; vat: string; irpf: string; total: string };
const num = (s: string) => Number(String(s).replace(/\s/g, "").replace(/\.(?=\d{3}(\D|$))/g, "").replace(",", "."));
/** Detalle de una factura (diálogo): partes con sus NIF, número, importes, desglose de IVA, origen y el texto del
 *  documento (el que usa la búsqueda), con las acciones. Los NIF solo se enseñan aquí, no en la lista. */
export function InvoiceDetail({ id, onClose, actions, startEditing }: { id: string | null; onClose: () => void; actions: DetailActions; startEditing?: boolean }) {
  const ref = useRef<HTMLDialogElement>(null);
  const r = useLoad(() => (id ? api.invoice(id) : Promise.resolve(null)), [id]);
  const [copiado, setCopiado] = useState(false);
  const [ed, setEd] = useState<Form | null>(null);
  const [st, setSt] = useState<{ busy: boolean; err: string }>({ busy: false, err: "" });
  const [learn, setLearn] = useState(true);
  useEffect(() => { const d = ref.current; if (!d) return; if (id && !d.open) d.showModal(); if (!id && d.open) d.close(); setCopiado(false); setEd(null); setSt({ busy: false, err: "" }); }, [id]);
  const i = r.data, d = i?.detail;
  const editar = () => i && setEd({ kind: i.kind === "ingreso" ? "ingreso" : "gasto", issuer: i.issuer || "", issuerNif: i.issuerNif || "", date: (i.date || "").slice(0, 10),
    base: String(i.base ?? ""), vat: String(i.vat ?? ""), irpf: String(i.irpf ?? 0), total: String(i.total ?? "") });
  const guardar = async () => {
    if (!i || !ed) return;
    const n = { base: num(ed.base), vat: num(ed.vat), irpf: num(ed.irpf || "0"), total: num(ed.total) };
    if (Object.values(n).some((x) => !Number.isFinite(x))) { setSt({ busy: false, err: "Revisa los importes: solo números (p. ej. 1.234,56)." }); return; }
    if (!/^\d{4}-\d{2}-\d{2}$/.test(ed.date)) { setSt({ busy: false, err: "Pon una fecha válida." }); return; }
    setSt({ busy: true, err: "" });
    try { const x = await api.updateInvoice(i.id, { kind: ed.kind, issuer: ed.issuer.trim(), issuerNif: ed.issuerNif.trim(), date: ed.date, ...n, learn }); r.reload(); actions.onChanged?.(x); setEd(null); setSt({ busy: false, err: "" }); }
    catch (e) { setSt({ busy: false, err: (e as Error).message || "No se ha podido guardar." }); }
  };
  const aRevisar = async () => {
    if (!i) return; setSt({ busy: true, err: "" });
    try { const x = await api.toReview(i.id); r.reload(); actions.onChanged?.(x); setSt({ busy: false, err: "" }); }
    catch (e) { setSt({ busy: false, err: (e as Error).message || "No se ha podido." }); }
  };
  useEffect(() => { if (startEditing && i && i.id === id) editar(); }, [i?.id, startEditing]); // eslint-disable-line react-hooks/exhaustive-deps
  const campo = (k: keyof Form, label: string, extra: React.InputHTMLAttributes<HTMLInputElement> = {}) => ed && (
    <label>{label}<input className="input" value={ed[k]} onChange={(e) => setEd({ ...ed, [k]: e.target.value })} {...extra} /></label>);
  const copiar = async (t: string) => { try { await navigator.clipboard.writeText(t); setCopiado(true); setTimeout(() => setCopiado(false), 1500); } catch { /* sin permiso: no pasa nada */ } };
  return (<dialog ref={ref} className="dialog wide" onClose={onClose} aria-labelledby="det-t">
    {!id ? null : r.loading && !i ? <Loading rows={6} /> : r.error ? <ErrorBox message={r.error} onRetry={r.reload} /> : !i ? null : (<>
      <div className="between"><h2 id="det-t" style={{ margin: 0 }}>{i.issuer || "Sin nombre"}</h2><button className="iconbtn" aria-label="Cerrar" onClick={onClose}>✕</button></div>
      <p className="muted small" style={{ margin: "4px 0 0" }}>{i.kind === "ingreso" ? "Ingreso" : "Gasto"} · {ESTADO[i.status] ?? i.status} · {fechaL(i.date)}</p>
      {i.autoRule && <p className="small"><span className="tag">según tus correcciones</span></p>}
      {i.reason && i.status !== "confirmada" && <p className="small" role="note">{i.reason}</p>}
      <div className="hero-num" style={{ fontSize: 32, margin: "12px 0 4px" }}>{i.kind === "ingreso" ? "+" : "−"}{eur(i.total)}</div>
      {i.kind === "gasto" && i.deductible && <Deducible invoice={i} onChange={(n) => { r.setData(n); actions.onChanged?.(n); }} />}
      {ed ? (<div role="group" aria-label="Editar factura">
        <div className="seg small" style={{ margin: "8px 0" }}>{(["gasto", "ingreso"] as const).map((k) => <button key={k} className={ed.kind === k ? "on" : ""} aria-pressed={ed.kind === k} onClick={() => setEd({ ...ed, kind: k })}>{k === "gasto" ? "Gasto" : "Ingreso"}</button>)}</div>
        <div className="fgrid">
          {campo("issuer", ed.kind === "ingreso" ? "Cliente" : "Proveedor")}{campo("issuerNif", "NIF/CIF", { autoCapitalize: "characters" })}
          {campo("date", "Fecha", { type: "date" })}{campo("base", "Base", { inputMode: "decimal" })}
          {campo("vat", "IVA (€)", { inputMode: "decimal" })}{campo("irpf", "IRPF (€)", { inputMode: "decimal" })}
          {campo("total", "Total", { inputMode: "decimal" })}
        </div>
        <label className="sel small" style={{ flexDirection: "row", alignItems: "center", gap: 8 }}><input type="checkbox" checked={learn} onChange={(e) => setLearn(e.target.checked)} />Aplicar a las próximas facturas de {ed.kind === "ingreso" ? "este cliente" : "este proveedor"}</label>
        {st.err && <p className="err small" role="alert">{st.err}</p>}
        <div className="actions"><button className="btn sm" disabled={st.busy} onClick={guardar}>{st.busy ? "Guardando…" : "Guardar cambios"}</button><button className="btn sm ghost" disabled={st.busy} onClick={() => { setEd(null); setSt({ busy: false, err: "" }); }}>Cancelar</button></div>
      </div>) : (<>
      <dl className="fields">
        <dt>Número</dt><dd>{d?.number || i.number || "—"} {(d?.number || i.number) && <button className="btn sm ghost" style={{ marginLeft: 8 }} onClick={() => copiar(d?.number || i.number || "")}>{copiado ? "Copiado" : "Copiar"}</button>}</dd>
        <dt>Emisor</dt><dd>{d?.issuerName || "—"}{d?.issuerNif && <span className="muted"> · {d.issuerNif}</span>}</dd>
        <dt>Receptor</dt><dd>{d?.recipientName || "—"}{d?.recipientNif && <span className="muted"> · {d.recipientNif}</span>}</dd>
        <dt>Base</dt><dd>{eur(i.base)}</dd>
        <dt>IVA</dt><dd>{(d?.vatLines?.length ?? 0) > 1 ? d!.vatLines.map((l) => `${l.rate}%: ${eur(l.vat)} sobre ${eur(l.base)}`).join(" · ") : `${i.vatRate}% · ${eur(i.vat)}`}</dd>
        {!!i.irpf && <><dt>IRPF</dt><dd>−{eur(i.irpf)}</dd></>}
        {d?.rectifies && <><dt>Rectifica</dt><dd>{d.rectifies}</dd></>}
        <dt>Origen</dt><dd>{d?.origin || fuente[i.source]}{d?.addedAt && <span className="muted"> · entró el {fechaL(d.addedAt)}</span>}</dd>
        <dt>Archivo</dt><dd>{d?.fileName || "—"}</dd>
      </dl>
      {d?.text ? <details className="small"><summary>Texto del documento {d.textSource === "ia" ? "(transcrito de la imagen)" : ""}</summary><pre className="doctext">{d.text}</pre></details>
        : <p className="muted small">Aún no tenemos el texto de este documento para buscar (las fotos se transcriben en unos minutos).</p>}
      {st.err && <p className="err small" role="alert">{st.err}</p>}
      <div className="actions wrapflex">
        <a className="btn sm" href={api.invoiceFile(i.id)} target="_blank" rel="noopener noreferrer">Ver original</a>
        <button className="btn sm ghost" onClick={editar}>Editar</button>
        {i.status === "por_revisar" && <button className="btn sm ghost" onClick={() => actions.onReviewed(i)}>Marcar como revisada</button>}
        {i.status === "confirmada" && <button className="btn sm ghost" disabled={st.busy} onClick={aRevisar}>Pasar a revisión</button>}
        <a className="btn sm ghost" href={api.invoiceDownload(i.id)}>Descargar</a>
        <button className="btn sm ghost" onClick={() => actions.onMove(i)}>Mover a Descartadas</button>
        <button className="btn sm ghost danger" onClick={() => actions.onDelete(i)}>Eliminar</button>
      </div></>)}
    </>)}
  </dialog>);
}
