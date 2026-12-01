"use client";
import { useEffect, useState } from "react";
import { api, ApiError } from "@/lib/api";
import type { Model347, Model390 } from "@/lib/types";
import { eur } from "@/components/fmt";

/** Modelos anuales 390 y 347 (plan Pro; la prueba cuenta). Gratis ve la tarjeta bloqueada con el paso a Pro. */
export function Anuales({ year }: { year: number }) {
  const [m390, setM390] = useState<Model390 | null>(null);
  const [m347, setM347] = useState<Model347 | null>(null);
  const [estado, setEstado] = useState<"cargando" | "ok" | "bloqueado" | "error">("cargando");
  const [err, setErr] = useState("");
  useEffect(() => {
    setEstado("cargando");
    Promise.all([api.model390(year).catch((e) => (e instanceof ApiError && e.code === "vat_exempt" ? null : Promise.reject(e))), api.model347(year)])
      .then(([a, b]) => { setM390(a); setM347(b); setEstado("ok"); })
      .catch((e) => { if (e instanceof ApiError && e.code === "plan_required") setEstado("bloqueado"); else { setErr((e as Error).message); setEstado("error"); } });
  }, [year]);
  return (<section className="anuales">
    <h2 className="h2">Modelos anuales {year}</h2>
    {estado === "cargando" ? <p className="muted small">Calculando…</p> : estado === "error" ? <p className="err small" role="alert">{err}</p> : estado === "bloqueado" ? (
      <div className="card model locked">
        <div className="between"><strong>Modelos 390 y 347</strong><span className="tag">Pro</span></div>
        <p className="muted">Modelos 390 y 347, calculados con tus facturas. En Pro.</p>
        <div className="actions"><a className="btn" href="/ajustes#plan">Mejorar a Pro</a></div>
      </div>) : (<div className="models">
      {m390 && <div className="card model fadein">
        <div className="between"><strong>Modelo 390 · Resumen anual de IVA</strong><span className="tag">Pro</span></div>
        <div className="model-num">{eur(m390.result)}</div><div className="muted small">resultado del año · estimación, confírmalo con tu gestor</div>
        <table className="boxes"><tbody>{m390.boxes.map((b) => (<tr key={b.label}><td>{b.label}</td><td className="amt">{eur(b.value)}</td></tr>))}
          {m390.quarters.map((x) => (<tr key={x.q}><td className="muted">Modelo 303 del {x.q}T</td><td className="amt">{eur(x.result)}</td></tr>))}
          <tr><td><strong>Suma de los 303 del año</strong></td><td className="amt"><strong>{eur(m390.sum303)}</strong></td></tr></tbody></table>
        <div className="actions"><a className="btn ghost" href={api.annualCsvUrl("390", year)}>Exportar CSV</a></div>
      </div>}
      {m347 && <div className="card model fadein">
        <div className="between"><strong>Modelo 347 · Operaciones con terceros</strong><span className="tag">Pro</span></div>
        <p className="muted small">Clientes y proveedores con más de {eur(m347.threshold)} en el año, IVA incluido. Ventas: clave B · Compras: clave A.</p>
        {m347.parties.length === 0 ? <p className="muted">Este año no hay terceros que superen el umbral.</p> : (
          <div className="tablewrap"><table className="boxes"><thead><tr><th>NIF</th><th>Nombre</th><th>Clave</th><th className="amt">1T</th><th className="amt">2T</th><th className="amt">3T</th><th className="amt">4T</th><th className="amt">Total</th></tr></thead>
            <tbody>{m347.parties.map((p) => (<tr key={p.nif + p.key}><td>{p.nif}</td><td>{p.name || "—"}</td><td>{p.key}</td>{p.quarters.map((v, i) => <td key={i} className="amt">{eur(v)}</td>)}<td className="amt"><strong>{eur(p.total)}</strong></td></tr>))}</tbody></table></div>)}
        {(m347.excludedWithholding > 0 || m347.excludedNoNif > 0) && <p className="muted small">No incluidas: {m347.excludedWithholding} con retención de IRPF (van en otros modelos) y {m347.excludedNoNif} sin NIF del tercero.</p>}
        <div className="actions"><a className="btn ghost" href={api.annualCsvUrl("347", year)}>Exportar CSV</a></div>
      </div>}
    </div>)}
  </section>);
}
