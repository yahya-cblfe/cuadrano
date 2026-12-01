"use client";
import Link from "next/link";
import { useState } from "react";
import { Shell } from "@/components/Shell";
import { api } from "@/lib/api";
import { useLoad } from "@/lib/useLoad";
import { Empty, ErrorBox, Loading } from "@/components/State";
import type { TaxModel } from "@/lib/types";
import { eur, eur0 } from "@/components/fmt";
import { Anuales } from "@/components/Anuales";
import { Apartado } from "@/components/Apartado";
import { Plazos } from "@/components/Plazos";
import { Drawer } from "@/components/Drawer";

const fechaCorta = (iso: string) => new Date(iso + "T12:00:00").toLocaleDateString("es-ES", { day: "numeric", month: "long" });

/** Impuestos: el 303 y el 130 del trimestre (también en Gratis), el plazo y pasárselo al gestor. Lo demás (apartar, avisos,
 *  modelos anuales, cómo presentarlo), plegado en «Más opciones». */
export default function Impuestos() {
  const r = useLoad(() => api.taxes());
  const sum = useLoad(() => api.summary());
  const [abierto, setAbierto] = useState<"" | "303" | "130" | "exportar">("");
  const [mas, setMas] = useState(false);
  const [copied, setCopied] = useState("");
  const [err, setErr] = useState("");
  const copy = (t: TaxModel) => { navigator.clipboard?.writeText(t.boxes.map((b) => `${b.box}\t${b.value.toFixed(2).replace(".", ",")}`).join("\n")).catch(() => {}); setCopied(t.model); setTimeout(() => setCopied(""), 1500); };
  const filed = async (t: TaxModel) => { setErr(""); try { const u = await api.markFiled(t.model, t.quarter.year, t.quarter.q, !t.filed); r.setData((r.data ?? []).map((x) => (x.model === u.model ? u : x))); } catch (e) { setErr((e as Error).message); } };
  const q = r.data?.[0]?.quarter;
  const modelo = (m: "303" | "130") => r.data?.find((t) => t.model === m);
  const toReview = sum.data?.toReview ?? 0;
  const tModel = abierto === "303" || abierto === "130" ? modelo(abierto) : undefined;

  return (<Shell>
    <h1 className="h1" style={{ marginBottom: 4 }}>Impuestos</h1>
    {q && <p className="muted" style={{ margin: "0 0 16px" }}>{q.q}.º trimestre {q.year} · presentar antes del {fechaCorta(q.deadline)}</p>}
    {r.loading && !r.data ? <Loading rows={3} /> : r.error ? <ErrorBox message={r.error} onRetry={r.reload} /> : !r.data?.length ? (
      <Empty title="Necesitamos tus datos fiscales.">Completa tu NIF y régimen de IVA en <Link href="/ajustes#datos">Ajustes</Link>.</Empty>) : (<>
      {err && <p className="err small" role="alert">{err}</p>}
      <div className="imp-grid">
        {(["303", "130"] as const).filter((m) => modelo(m)).map((m) => { const t = modelo(m)!; return (
          <button key={m} className="card imp-tile" onClick={() => setAbierto(m)} aria-haspopup="dialog">
            <span className="imp-t"><strong>Modelo {m}</strong><span className="muted small">{t.filed ? "Presentado ✓" : m === "303" ? "IVA" : "IRPF"}</span></span>
            <span className="imp-n"><span className="imp-v">{eur0(t.result)}</span><span className="muted small">{t.result >= 0 ? "a ingresar" : "a compensar"}</span></span>
          </button>); })}
      </div>
      {toReview > 0 && <p className="small"><Link href="/facturas/revision">{toReview} {toReview === 1 ? "factura" : "facturas"} por revisar</Link> pueden cambiar estas cifras.</p>}
      <div className="actions"><Link className="btn" href="/ajustes#gestor">Enviar a mi gestor</Link><button className="btn ghost" onClick={() => setAbierto("exportar")}>Exportar</button></div>
      <button className="linkbtn mas" aria-expanded={mas} onClick={() => setMas(!mas)}>{mas ? "Menos opciones" : "Más opciones"}</button>
      {mas && <div className="fadein">
        <h2 className="h2">Apartar para impuestos</h2><Apartado />
        <h2 className="h2">Avisos de plazos</h2><Plazos />
        {q && <Anuales year={q.year} />}
        <h2 className="h2">Cómo presentarlo</h2>
        <ol className="steps"><li>Entra en la sede de la AEAT con tu certificado o Cl@ve.</li><li>Abre el modelo y pega las casillas copiadas.</li><li>Presenta y márcalo aquí como presentado.</li></ol>
      </div>}
      <p className="muted small">Estimación: confírmala con tu gestor. Cuadrano no presenta nada a Hacienda.</p></>)}

    <Drawer open={!!tModel} title={tModel ? `Modelo ${tModel.model} · ${tModel.model === "303" ? "IVA" : "IRPF"}` : ""} sub={tModel ? `${tModel.quarter.q}T ${tModel.quarter.year} · estimado` : ""} onClose={() => setAbierto("")}>
      {tModel && <><table className="boxes"><tbody>{tModel.boxes.map((b) => (<tr key={b.box}><td className="muted">[{b.box}]</td><td>{b.label}</td><td className="amt">{eur(b.value)}</td></tr>))}</tbody></table>
        <div className="actions"><button className="btn" onClick={() => copy(tModel)}>{copied === tModel.model ? "Copiado ✓" : "Copiar casillas"}</button><button className="btn ghost" onClick={() => filed(tModel)}>{tModel.filed ? "Desmarcar" : "Marcar presentado"}</button></div></>}
    </Drawer>
    <Drawer open={abierto === "exportar"} title="Exportar el trimestre" onClose={() => setAbierto("")}>
      {q && <div className="actions" style={{ flexDirection: "column", alignItems: "stretch" }}>{([["csv", "CSV"], ["xlsx", "Excel"], ["zip", "PDFs de las facturas (.zip)"]] as const).map(([f, l]) => <a key={f} className="btn ghost" href={api.exportUrl(q.year, q.q, f)}>{l}</a>)}</div>}
    </Drawer>
  </Shell>);
}
