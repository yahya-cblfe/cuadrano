"use client";
// Franja y tarjeta «Avisos de plazos» (Impuestos, plan Pro). El próximo plazo lo calcula el backend.
import { useEffect, useState } from "react";
import Link from "next/link";
import { api, ApiError } from "@/lib/api";
import type { Deadline, DeadlineModel } from "@/lib/types";
import { eur, fechaLarga } from "./fmt";

const y = (xs: string[]) => xs.length <= 1 ? (xs[0] ?? "") : xs.slice(0, -1).join(", ") + " y " + xs[xs.length - 1];
const quedan = (n: number) => n <= 0 ? "Hoy es el último día" : n === 1 ? "Falta 1 día" : `Faltan ${n} días`;
const detalle = (m: DeadlineModel) => {
  const bits: string[] = [];
  if (m.missing.toReview > 0) bits.push(`${m.missing.toReview} ${m.missing.toReview === 1 ? "factura" : "facturas"} por revisar`);
  if (m.missing.noNif > 0) bits.push(`${m.missing.noNif} ${m.missing.noNif === 1 ? "gasto sin NIF" : "gastos sin NIF"}`);
  if (m.model === "347") bits.push(m.amount > 0 ? "Suma de operaciones, no es un impuesto" : "Nada que declarar");
  return bits.length ? bits.join(" · ") : "Sin facturas pendientes ni gastos sin NIF.";
};

export function Plazos() {
  const [next, setNext] = useState<Deadline | null>(null);
  const [estado, setEstado] = useState<"cargando" | "ok" | "bloqueado" | "error">("cargando");
  const [err, setErr] = useState("");
  const cargar = () => {
    setEstado("cargando"); setErr("");
    api.deadlines().then((r) => { setNext(r.next); setEstado("ok"); })
      .catch((e) => { if (e instanceof ApiError && e.code === "plan_required") setEstado("bloqueado"); else { setErr(e instanceof Error ? e.message : "No hemos podido cargar los plazos."); setEstado("error"); } });
  };
  useEffect(() => { cargar(); }, []);
  if (estado === "cargando") return null;
  if (estado === "bloqueado") return (
    <section className="card" aria-labelledby="plazos-t">
      <div className="between"><h2 id="plazos-t" className="h2 tight">Avisos de plazos</h2><span className="tag">Pro</span></div>
      <p className="muted" style={{ margin: "8px 0 0" }}>Te avisamos 10 y 3 días antes de cada plazo. Disponible en el plan Pro.</p>
      <div className="actions"><Link className="btn" href="/ajustes#plan">Mejorar a Pro</Link></div>
    </section>);
  if (estado === "error") return <p className="err small" role="alert">{err} <button className="linkbtn" onClick={cargar}>Reintentar</button></p>;
  if (!next) return null;
  const listo = next.models.every((m) => m.status === "ready");
  const cuando = next.q ? `${next.q}.º trimestre ${next.year}` : `año ${next.year}`;
  return (<>
    <div className="card callout" role="status">
      <div>
        <strong>{quedan(next.daysLeft)} · {fechaLarga(next.date)}</strong>
        <div className="muted small">{cuando} · {y(next.models.map((m) => m.model))} · {listo ? "listo para presentar" : "faltan datos"}</div>
      </div>
    </div>
    <section className="card" aria-labelledby="plazos-t">
      <div className="between"><h2 id="plazos-t" className="h2 tight">Avisos de plazos</h2><span className="tag">{listo ? "listo" : "faltan datos"}</span></div>
      <p className="muted small">Te avisamos 10 y 3 días antes: en la app, y por correo si lo tienes activo en <Link href="/ajustes#preferencias">Ajustes › Preferencias</Link>.</p>
      <ul className="list">{next.models.map((m) => (
        <li key={m.model}>
          <div><div>{m.label} <span className="tag">{m.status === "ready" ? "listo" : "faltan datos"}</span></div><div className="muted small">{detalle(m)}</div></div>
          <div className="amt">{m.model === "347" && m.amount === 0 ? "—" : eur(m.amount)}</div>
        </li>))}</ul>
    </section>
  </>);
}
