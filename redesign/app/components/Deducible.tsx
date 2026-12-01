"use client";
import { useState } from "react";
import { api } from "@/lib/api";
import type { DeductibleHint, Invoice } from "@/lib/types";

const NIVELES: DeductibleHint["level"][] = ["deducible", "50", "no"];
const ETIQUETA: Record<string, string> = { deducible: "Deducible", "50": "50 %", no: "No deducible" };

/** Gastos: deducible, 50 % o no deducible, con el motivo de la regla y el aviso fijo. El usuario puede cambiarlo. */
export function Deducible({ invoice, onChange }: { invoice: Invoice; onChange?: (i: Invoice) => void }) {
  const d = invoice.deductible;
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  if (invoice.kind !== "gasto" || !d) return null;
  const poner = async (level: DeductibleHint["level"]) => {
    setBusy(true); setErr("");
    try { onChange?.(await api.setDeductible(invoice.id, level)); }
    catch (e) { setErr((e as Error).message || "No se ha podido guardar."); }
    finally { setBusy(false); }
  };
  return (<div className="card" style={{ marginTop: 12 }}>
    <div className="between"><strong>¿Es deducible?</strong>{d.label && <span className="tag">{d.label}</span>}</div>
    <p className="small" style={{ marginBottom: 8 }}>{d.category ? `${d.category}. ` : ""}{d.reason}</p>
    <div className="seg small" role="group" aria-label="Deducible">{NIVELES.map((n) => <button key={n} className={d.level === n ? "on" : ""} aria-pressed={d.level === n} disabled={busy} onClick={() => poner(n)}>{ETIQUETA[n!]}</button>)}</div>
    {d.override && <div className="actions"><button className="btn sm ghost" disabled={busy} onClick={() => poner(null)}>Volver a la regla</button></div>}
    <p className="muted tiny" style={{ marginBottom: 0 }}>{d.note} No cambia el 303 ni el 130.</p>
    {err && <p className="err small" role="alert">{err}</p>}
  </div>);
}
