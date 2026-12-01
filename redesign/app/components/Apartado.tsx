"use client";
// Tarjeta «Apartar para impuestos» (Inicio, plan Pro). Lo marcado lo guarda el usuario; el total sale del 303 y del 130.
import { useEffect, useState } from "react";
import Link from "next/link";
import { api, ApiError } from "@/lib/api";
import type { SetAsideQuarter } from "@/lib/types";
import { eur, fechaLarga } from "./fmt";

const clave = (q: SetAsideQuarter) => `${q.year}-${q.q}`;
/** «1.284,50» o «400» → número. El punto es miles solo si también hay coma. */
function euros(s: string): number | null {
  const t = s.trim().replace(/\s/g, "");
  if (!t) return null;
  const n = t.includes(",") && t.includes(".") ? t.replace(/\./g, "").replace(",", ".") : t.includes(",") ? t.replace(",", ".") : t;
  if (!/^\d+(\.\d+)?$/.test(n)) return null;
  const v = Number(n);
  return Number.isFinite(v) ? Math.round(v * 100) / 100 : null;
}
const texto = (n: number) => n.toLocaleString("es-ES", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

export function Apartado() {
  const [rows, setRows] = useState<SetAsideQuarter[] | null>(null);
  const [estado, setEstado] = useState<"cargando" | "ok" | "bloqueado" | "error">("cargando");
  const [err, setErr] = useState("");
  const [open, setOpen] = useState<string | null>(null);
  const [amount, setAmount] = useState("");
  const [saving, setSaving] = useState(false);
  const [formErr, setFormErr] = useState("");
  const [saved, setSaved] = useState("");
  const cargar = () => {
    setEstado("cargando"); setErr("");
    api.setAside().then((r) => { setRows(r.quarters); setEstado("ok"); })
      .catch((e) => { if (e instanceof ApiError && e.code === "plan_required") setEstado("bloqueado"); else { setErr(e instanceof Error ? e.message : "No hemos podido calcularlo."); setEstado("error"); } });
  };
  useEffect(() => { cargar(); }, []);
  const guardar = async (q: SetAsideQuarter) => {
    const n = euros(amount);
    setFormErr("");
    if (n === null || n < 0) { setFormErr("Escribe un importe de 0 o más."); return; }
    if (n > 1e9) { setFormErr("El importe es demasiado alto."); return; }
    setSaving(true);
    try {
      const u = await api.saveSetAside({ year: q.year, q: q.q, amount: n });
      setRows((l) => (l ?? []).map((x) => (clave(x) === clave(q) ? u : x)));
      setOpen(null); setSaved(clave(q));
    } catch (e) { setFormErr(e instanceof Error ? e.message : "No hemos podido guardarlo."); }
    finally { setSaving(false); }
  };
  if (estado === "cargando") return null;
  if (estado === "bloqueado") return (
    <section className="card" aria-labelledby="apartado-t">
      <div className="between"><h2 id="apartado-t" className="h2 tight">Apartar para impuestos</h2><span className="tag">Pro</span></div>
      <p className="muted" style={{ margin: "8px 0 0" }}>Marca cuánto has apartado del 303 y del 130. Disponible en el plan Pro.</p>
      <div className="actions"><Link className="btn" href="/ajustes#plan">Mejorar a Pro</Link></div>
    </section>);
  if (estado === "error") return <p className="err small" role="alert">{err} <button className="linkbtn" onClick={cargar}>Reintentar</button></p>;
  if (!rows?.length) return null;
  const aprox = rows.some((q) => q.toReview > 0);
  return (
    <section className="card" aria-labelledby="apartado-t">
      <div className="between"><h2 id="apartado-t" className="h2 tight">Apartar para impuestos</h2>{aprox && <span className="tag">aprox.</span>}</div>
      {rows.map((q, i) => {
        const k = clave(q), falta = Math.round((q.total - q.setAside) * 100) / 100, pct = q.total > 0 ? Math.min(100, (100 * q.setAside) / q.total) : (q.setAside > 0 ? 100 : 0);
        return (
          <div key={k} style={i ? { borderTop: "1px solid var(--line)", marginTop: 14, paddingTop: 14 } : { marginTop: 12 }}>
            <div className="between wrapflex">
              <div><strong>{q.q}.º trimestre {q.year}</strong><div className="muted small">Hasta el {fechaLarga(q.deadline)}{q.estimated ? " · estimado" : ""}</div></div>
              <div className="amt">{eur(q.total)}</div>
            </div>
            <div className="meter" aria-hidden="true" style={{ maxWidth: "none", margin: "10px 0" }}><i style={{ width: `${pct}%` }} /></div>
            <p className="muted small" style={{ margin: "0 0 8px" }}>
              {q.m303 < 0 ? <>IVA a devolver {eur(q.m303)} (no resta)</> : <>IVA {eur(q.m303)}</>}
              {" · "}IRPF {eur(q.m130)}
              {q.toReview > 0 && <> · {q.toReview} {q.toReview === 1 ? "factura" : "facturas"} por revisar</>}
            </p>
            <p style={{ margin: "0 0 4px" }}>{q.setAside > 0 ? <>Marcado: <strong>{eur(q.setAside)}</strong></> : "Aún no has marcado nada."}
              {q.total > 0 && falta > 0 && <> · faltan {eur(falta)}</>}
              {q.total > 0 && falta <= 0 && <> · cubierto</>}
              {saved === k && <span className="muted small"> · Guardado.</span>}
            </p>
            {open === k ? (
              <form className="actions" style={{ marginTop: 8 }} onSubmit={(e) => { e.preventDefault(); void guardar(q); }}>
                <label style={{ margin: 0 }}><span className="sr">Importe apartado, en euros</span>
                  <input className="input narrow" inputMode="decimal" autoFocus value={amount} onChange={(e) => setAmount(e.target.value)} aria-invalid={!!formErr} /></label>
                <button className="btn sm" type="submit" disabled={saving}>{saving ? "Guardando…" : "Guardar"}</button>
                <button className="btn sm ghost" type="button" onClick={() => { setOpen(null); setFormErr(""); }}>Cancelar</button>
                {formErr && <span className="err small" role="alert">{formErr}</span>}
              </form>
            ) : <div className="actions" style={{ margin: "8px 0 0" }}><button className="btn sm" onClick={() => { setOpen(k); setAmount(q.setAside ? texto(q.setAside) : ""); setFormErr(""); setSaved(""); }}>Marcar lo apartado</button></div>}
          </div>
        );
      })}
      <details className="howto">
        <summary>¿Cómo se calcula?</summary>
        <div>
          <p style={{ margin: "0 0 8px" }}>El importe a apartar es el modelo 303 (IVA), si sale a pagar, más el modelo 130 (IRPF). Si el 303 sale a devolver, no lo restamos.</p>
          <p style={{ margin: 0 }}>El trimestre en curso es una estimación hasta hoy. Si hay facturas por revisar, lo marcamos como aproximado. Tú decides cuánto apartas: guardamos el importe de esta cuenta. Es una estimación: confírmala con tu gestor.</p>
        </div>
      </details>
    </section>
  );
}
