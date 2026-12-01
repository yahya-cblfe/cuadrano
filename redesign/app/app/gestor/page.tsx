"use client";
import { useEffect, useState } from "react";
import { Mark } from "@/components/Logo";
import { api, isMock } from "@/lib/api";
import { useLoad } from "@/lib/useLoad";
import { ErrorBox, Loading } from "@/components/State";
import { eur } from "@/components/fmt";
import type { GestorView } from "@/lib/types";

/** Enlace de solo lectura: sin Shell (no hay sesión) y sin redirigir a entrar. */
export default function GestorPublico() {
  const [listo, setListo] = useState(false);
  const [t, setT] = useState("");
  const [year, setYear] = useState(0);
  const [tri, setTri] = useState(0);
  useEffect(() => {
    const p = new URLSearchParams(location.search), ahora = new Date();
    setT(p.get("t") || "");
    setYear(Number(p.get("year")) || ahora.getFullYear());
    setTri(Number(p.get("q")) || Math.floor(ahora.getMonth() / 3) + 1);
    setListo(true);
  }, []);
  const r = useLoad<GestorView>(() => !listo ? new Promise<GestorView>(() => {}) : t ? api.gestorPublic(t, year, tri) : Promise.reject(new Error("Este enlace no es válido o ha caducado.")), [listo, t, year, tri]);
  const ir = (y: number, q: number) => {
    const p = new URLSearchParams(location.search);
    p.set("year", String(y)); p.set("q", String(q));
    history.replaceState(null, "", location.pathname + "?" + p.toString());
    setYear(y); setTri(q);
  };
  const d = r.data;
  return (<div className="main" style={{ maxWidth: 880, margin: "0 auto" }}>
    <header className="row" style={{ marginBottom: 24 }}><span className="brand"><Mark />Cuadrano</span><span className="muted small">Enlace para tu gestor</span></header>
    {!listo || r.loading ? <Loading rows={6} /> : r.error ? <ErrorBox message={r.error} onRetry={r.reload} /> : d && (<>
      <h1 className="h1">{d.business || "Trimestre"}</h1>
      <p className="muted">{d.nif ? `NIF ${d.nif} · ` : ""}Solo lectura. Los libros incluyen las facturas que ya cuentan.</p>
      <div className="seg small" role="group" aria-label="Trimestre">
        {([1, 2, 3, 4] as const).map((q) => <button key={q} className={tri === q ? "on" : ""} aria-pressed={tri === q} onClick={() => ir(year, q)}>{q}T {year}</button>)}
      </div>
      {d.toReview > 0 && <p className="small">Hay {d.toReview} {d.toReview === 1 ? "factura" : "facturas"} por revisar: no entran en estos libros ni en los modelos.</p>}
      {!d.models.length ? <p className="muted">Sin modelos para este trimestre.</p> : <div className="models">{d.models.map((m) => (<div key={m.model} className="card model">
        <div className="between"><strong>Modelo {m.model} · {m.model === "303" ? "IVA" : "IRPF"}</strong><span className="tag">{m.filed ? "presentado" : "pendiente"}</span></div>
        <div className="model-num">{eur(m.result)}</div><div className="muted small">{m.result >= 0 ? "a ingresar (estimado)" : "a compensar (estimado)"}</div>
        <table className="boxes"><tbody>{m.boxes.map((b) => (<tr key={b.box}><td className="muted">[{b.box}]</td><td>{b.label}</td><td className="amt">{eur(b.value)}</td></tr>))}</tbody></table>
      </div>))}</div>}
      <h2 className="h2">Libros</h2>
      <p className="small">Emitidas: {d.books.emitidas} · Recibidas: {d.books.recibidas}</p>
      <div className="actions">
        <a className="btn ghost" href={api.gestorBookUrl(t, "emitidas", year, tri)}>CSV emitidas</a>
        <a className="btn ghost" href={api.gestorBookUrl(t, "recibidas", year, tri)}>CSV recibidas</a>
        <a className="btn" href={api.gestorPublicZipUrl(t, year, tri)}>Descargar ZIP</a>
      </div>
      {isMock && <p className="muted tiny">En la demo los enlaces no descargan un archivo.</p>}
      <p className="muted small">Cuadrano prepara las cifras; no presenta nada a Hacienda.</p>
    </>)}
  </div>);
}
