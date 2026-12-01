"use client";
import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { Shell } from "@/components/Shell";
import { FacturasTabs } from "@/components/FacturasTabs";
import { InvoiceMenu } from "@/components/InvoiceMenu";
import { InvoiceDetail } from "@/components/InvoiceDetail";
import { api } from "@/lib/api";
import type { Invoice, InvoicePage, InvoiceSort } from "@/lib/types";
import { useLoad } from "@/lib/useLoad";
import { Empty, ErrorBox, Loading } from "@/components/State";
import { eur, fuente } from "@/components/fmt";
import { Confirm } from "@/components/ui";
type Per = { year?: number; q?: 1 | 2 | 3 | 4 };
const ORDENES: [InvoiceSort, string][] = [["number_asc", "Número (1 → …)"], ["number_desc", "Número (… → 1)"], ["date_desc", "Más recientes"], ["date_asc", "Más antiguas"], ["amount_desc", "Mayor importe"], ["amount_asc", "Menor importe"]];
const fechaA = (d: string) => (d ? new Date(d + "T12:00:00").toLocaleDateString("es-ES", { day: "numeric", month: "short", year: "numeric" }) : "Sin fecha");   // con año: la lista abarca todos los períodos
const DESHACER_MS = 8000;
type Toast = { t: string; undo?: () => void; link?: { href: string; label: string } };

/** Facturas: una página (50) con filtros, búsqueda y orden en el servidor; «Cargar más» trae la siguiente. La búsqueda mira
 *  también el texto del propio documento (y el NIF normalizado). Cada factura tiene su menú de tres puntos y su detalle. */
export default function Facturas() {
  const [k, setK] = useState<"todo" | "ingreso" | "gasto">("todo");
  const [q, setQ] = useState(""); const [dq, setDq] = useState("");
  useEffect(() => { const t = setTimeout(() => setDq(q.trim()), 250); return () => clearTimeout(t); }, [q]);
  const [abierta, setAbierta] = useState<string | null>(null);
  const [editando, setEditando] = useState(false);
  useEffect(() => {   // /facturas?q=... (buscar) y /facturas?id=... (enlace a una factura)
    const p = new URLSearchParams(location.search); const v = p.get("q"); if (v) { setQ(v); setDq(v); }
    const id = p.get("id"); if (id) setAbierta(id);
  }, []);
  const [per, setPer] = useState<Per>({}); const [orden, setOrden] = useState<InvoiceSort>("date_desc");
  const [elegido, setElegido] = useState(false);   // si el usuario no elige orden: ingresos por número (1 → …), el resto por fecha
  useEffect(() => { if (!elegido) setOrden(k === "ingreso" ? "number_asc" : "date_desc"); }, [k, elegido]);
  const filtros = { kind: k === "todo" ? undefined : k, q: dq || undefined, year: per.year, quarter: per.q, sort: orden } as const;
  const r = useLoad(() => api.invoices({ ...filtros, limit: 50 }), [k, dq, per.year, per.q, orden]);
  const periodos = useLoad(() => api.periods().catch(() => []));
  const [mas, setMas] = useState(false);
  const [sel, setSel] = useState<string[]>([]);
  const [ask, setAsk] = useState<{ ids: string[]; que: "borrar" | "mover" } | null>(null);
  const [toast, setToast] = useState<Toast | null>(null);
  const [ver, setVer] = useState(0);   // sube tras borrar, mover o revisar: las pestañas vuelven a contar
  const [filtrar, setFiltrar] = useState(false);   // los filtros, plegados: lo primero que se ve son las facturas
  const pendiente = useRef<{ ids: string[]; timer: ReturnType<typeof setTimeout> } | null>(null);
  useEffect(() => { setSel([]); }, [k, dq, per.year, per.q, orden]);
  const claves = periodos.data ?? [];
  const anios = [...new Set(claves.map((c) => c.year))];
  const pg: InvoicePage = r.data ?? { items: [] };
  const items = pg.items;
  const total = pg.total ?? items.length;
  const filtrado = !!(per.year || per.q);
  const verTodos = () => { setPer({}); setK("todo"); setQ(""); setDq(""); };
  const toggle = (id: string) => setSel((l) => (l.includes(id) ? l.filter((x) => x !== id) : [...l, id]));
  const all = items.length > 0 && sel.length === items.length;
  const quita = (ids: string[]) => r.setData((d) => d ? { ...d, items: d.items.filter((i) => !ids.includes(i.id)), total: Math.max(0, (d.total ?? d.items.length) - ids.length) } : d);
  const cargarMas = async () => {
    if (!pg.next) return; setMas(true);
    try { const n = await api.invoices({ ...filtros, limit: 50, cursor: pg.next }); r.setData((d) => d ? { ...n, items: [...d.items, ...n.items.filter((x) => !d.items.some((y) => y.id === x.id))] } : n); }
    catch (e) { setToast({ t: (e as Error).message }); } finally { setMas(false); }
  };
  /** Borrar con «Deshacer»: la factura desaparece al momento y se borra de verdad a los 8 s (o al cerrar la pestaña). */
  const confirmarBorrado = useCallback(() => { const p = pendiente.current; if (!p) return; clearTimeout(p.timer); pendiente.current = null; api.deleteInvoicesNow(p.ids); }, []);
  useEffect(() => { const f = () => confirmarBorrado(); window.addEventListener("pagehide", f); return () => { window.removeEventListener("pagehide", f); f(); }; }, [confirmarBorrado]);
  const borrar = (ids: string[]) => {
    confirmarBorrado();   // si había otro pendiente, ese ya se borra
    const antes = r.data;
    quita(ids); setSel([]); setAbierta(null);
    pendiente.current = { ids, timer: setTimeout(() => { confirmarBorrado(); setToast(null); setVer((v) => v + 1); }, DESHACER_MS) };
    setToast({ t: ids.length === 1 ? "Factura eliminada." : `${ids.length} facturas eliminadas.`, undo: () => {
      const p = pendiente.current; if (p) clearTimeout(p.timer); pendiente.current = null; r.setData(antes); setToast({ t: "Recuperada." }); } });
  };
  const mover = async (ids: string[]) => {
    setAbierta(null); setSel([]); quita(ids); let ok = 0;
    for (const id of ids) { try { await api.moveToUndetected(id); ok++; } catch (e) { setToast({ t: (e as Error).message }); r.reload(); return; } }
    setVer((v) => v + 1);
    setToast({ t: ok === 1 ? "Movida a Descartadas: ahí puedes restaurarla." : `${ok} facturas movidas a Descartadas.`, link: { href: "/facturas/descartadas", label: "Ver Descartadas" } });
  };
  const revisada = async (i: Invoice) => {
    try { const n = await api.confirmInvoice(i.id, { kind: i.kind }); r.setData((d) => d ? { ...d, items: d.items.map((x) => (x.id === i.id ? { ...x, ...n } : x)) } : d); setAbierta(null); setSel([]); setVer((v) => v + 1); setToast({ t: "Marcada como revisada." }); }
    catch (e) { setToast({ t: (e as Error).message }); }
  };
  useEffect(() => { if (!toast || toast.undo) return; const t = setTimeout(() => setToast(null), 4000); return () => clearTimeout(t); }, [toast]);
  /** Pro: vuelve a leer las seleccionadas que están por revisar (20 por vez y 20 al día); la lista se recarga en un rato. */
  const releer = async (ids: string[]) => {
    const rev = ids.filter((id) => items.find((x) => x.id === id)?.status === "por_revisar");
    if (!rev.length) { setToast({ t: "Solo se pueden volver a leer las facturas por revisar." }); return; }
    try {
      const res = await api.rereadInvoices(rev.slice(0, 20)); setSel([]);
      setToast({ t: res.message_es + (rev.length > 20 ? " (como mucho 20 a la vez)" : "") });
      setTimeout(() => { r.reload(); setVer((v) => v + 1); }, 30000);   // las releídas cambian de id: la lista se recarga
    } catch (e) { setToast({ t: (e as Error).message }); }
  };
  const acciones = { onReviewed: revisada, onChanged: (n: Invoice) => { r.setData((d) => d ? { ...d, items: d.items.map((x) => (x.id === n.id ? { ...x, ...n } : x)) } : d); setVer((v) => v + 1); }, onMove: (i: Invoice) => setAsk({ ids: [i.id], que: "mover" }), onDelete: (i: Invoice) => setAsk({ ids: [i.id], que: "borrar" }) };
  return (<Shell>
    <h1 className="h1">Facturas</h1>
    <FacturasTabs on="todas" version={ver} />
    <div className="fsearch">
      <input className="input" type="search" aria-label="Buscar facturas" placeholder="Buscar por nombre, NIF o número" value={q} onChange={(e) => setQ(e.target.value)} />
      <button type="button" className={"btn ghost filtrar" + (filtrar ? " on" : "")} aria-expanded={filtrar} onClick={() => setFiltrar(!filtrar)}>Filtrar{(k !== "todo" ? 1 : 0) + (filtrado ? 1 : 0) > 0 && <span className="count">{(k !== "todo" ? 1 : 0) + (filtrado ? 1 : 0)}</span>}</button>
    </div>
    {filtrar && <div className="fbar fadein">
      <div className="fg fx"><span id="f-tipo">Tipo</span><div className="seg small fill" role="group" aria-labelledby="f-tipo">{(["todo", "ingreso", "gasto"] as const).map((x) => (<button key={x} className={k === x ? "on" : ""} aria-pressed={k === x} onClick={() => setK(x)}>{x === "todo" ? "Todas" : x === "ingreso" ? "Ingresos" : "Gastos"}</button>))}</div></div>
      <label className="fg"><span>Periodo</span><select className="input" value={per.year ? (per.q ? `${per.year}-${per.q}` : `${per.year}`) : ""} onChange={(e) => { const [y, n] = e.target.value.split("-"); setPer(!e.target.value ? {} : n ? { year: +y, q: +n as 1 | 2 | 3 | 4 } : { year: +y }); }}>
        <option value="">Todo</option>{anios.map((y) => (<optgroup key={y} label={String(y)}><option value={`${y}`}>Todo {y}</option>
          {claves.filter((c) => c.year === y).map((c) => <option key={`${y}-${c.q}`} value={`${y}-${c.q}`}>T{c.q} {y} ({c.n})</option>)}</optgroup>))}</select></label>
      <label className="fg"><span>Orden</span><select className="input" value={orden} onChange={(e) => { setElegido(true); setOrden(e.target.value as InvoiceSort); }}>{ORDENES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>
    </div>}
    {r.loading && !r.data ? <Loading rows={6} /> : r.error ? <ErrorBox message={r.error} onRetry={r.reload} /> :
      !items.length ? (dq || k !== "todo" || filtrado ? <Empty title={filtrado && !dq && k === "todo" ? "No hay facturas en este período." : "Ninguna factura coincide con la búsqueda."} action={<button className="btn ghost" onClick={verTodos}>Ver todos</button>} /> : <Empty title="Aún no hay facturas.">Pulsa «+» para hacer una foto o subir un archivo.</Empty>) : (
      <div aria-busy={r.loading}>
      <p className="muted small" role="status" style={{ margin: "12px 0 0" }}>{total} {total === 1 ? "factura" : "facturas"}{r.loading ? " · actualizando…" : ""}</p>
      {sel.length > 0 ? (<div className="bulk" role="region" aria-label="Selección"><span>{sel.length} {sel.length === 1 ? "seleccionada" : "seleccionadas"}</span>
        <div className="actions" style={{ margin: 0 }}>{!all && <button className="btn sm ghost" onClick={() => setSel(items.map((i) => i.id))}>Todas</button>}<button className="btn sm ghost" onClick={() => setSel([])}>Quitar selección</button><button className="btn sm ghost" onClick={() => releer(sel)}>Volver a leer</button><button className="btn sm ghost" onClick={() => setAsk({ ids: sel, que: "mover" })}>Mover a Descartadas</button><button className="btn sm" onClick={() => setAsk({ ids: sel, que: "borrar" })}>Eliminar</button></div></div>)
        : null}
      <ul className="list anim">{items.map((i) => (<li key={i.id}>
        <div className="sel"><input type="checkbox" aria-label={`Seleccionar ${i.issuer}`} checked={sel.includes(i.id)} onChange={() => toggle(i.id)} />
          <button className="rowlink" onClick={() => setAbierta(i.id)} aria-label={`Ver detalle de ${i.issuer}`}><div>{i.issuer || "Sin nombre"}{i.status === "por_revisar" && <span className="tag">por revisar</span>}</div><div className="muted small">{fechaA(i.date)}{i.number ? ` · ${i.number}` : ""} · {i.category} · {fuente[i.source]}</div></button></div>
        <div className="sel"><div className="amt">{i.kind === "ingreso" ? "+" : "−"}{eur(i.total)}</div>
          <InvoiceMenu label={`Acciones de ${i.issuer}`} items={[
            { label: "Marcar como revisada", onClick: () => revisada(i), hidden: i.status !== "por_revisar" },
            { label: "Volver a leer", onClick: () => releer([i.id]), hidden: i.status !== "por_revisar" },
            { label: "Editar", onClick: () => { setEditando(true); setAbierta(i.id); } },
            { label: "Ver documento", onClick: () => window.open(api.invoiceFile(i.id), "_blank", "noopener") },
            { label: "Descargar", onClick: () => { location.href = api.invoiceDownload(i.id); } },
            { label: "Eliminar", onClick: () => setAsk({ ids: [i.id], que: "borrar" }), danger: true },
          ]} /></div></li>))}</ul>
      {pg.next && <div className="actions"><button className="btn ghost" disabled={mas} onClick={cargarMas}>{mas ? "Cargando…" : `Cargar más (${total - items.length})`}</button></div>}
      </div>)}
    <InvoiceDetail id={abierta} startEditing={editando} onClose={() => { setAbierta(null); setEditando(false); }} actions={acciones} />
    <Confirm open={!!ask} title={!ask ? "" : ask.que === "mover" ? (ask.ids.length > 1 ? `¿Mover ${ask.ids.length} facturas a Descartadas?` : "¿Mover a Descartadas?") : ask.ids.length > 1 ? `¿Eliminar ${ask.ids.length} facturas?` : "¿Eliminar esta factura?"}
      confirmLabel={ask?.que === "mover" ? "Mover" : "Eliminar"} onConfirm={() => { const a = ask; setAsk(null); if (!a) return; if (a.que === "mover") mover(a.ids); else borrar(a.ids); }} onClose={() => setAsk(null)}>
      {ask?.que === "mover" ? "Dejan de contar en tus impuestos. Las tendrás en Descartadas 30 días por si quieres restaurarlas." : "Se quita de Cuadrano con su documento y deja de contar en tus impuestos. Podrás deshacerlo durante unos segundos."}</Confirm>
    {toast && <div className="toast" role="status">{toast.t}{toast.undo && <button onClick={toast.undo}>Deshacer</button>}{toast.link && <Link href={toast.link.href}>{toast.link.label}</Link>}</div>}
  </Shell>);
}
