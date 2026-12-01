"use client";
import { useEffect, useState } from "react";
import { api, isMock } from "@/lib/api";
import { useLoad } from "@/lib/useLoad";
import { ErrorBox, Loading } from "./State";

/** Ajustes → Tu gestor: enlace de solo lectura (30 días) y el ZIP para enviarlo por correo. */
export function TuGestor() {
  const g = useLoad(() => api.gestor());
  const s = useLoad(() => api.summary().catch(() => null));
  const [busy, setBusy] = useState("");
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");
  useEffect(() => { if (!msg) return; const t = setTimeout(() => setMsg(""), 5000); return () => clearTimeout(t); }, [msg]);   // los avisos de éxito se van solos
  const q = s.data?.quarter;
  const year = q?.year ?? new Date().getFullYear();
  const tri = q?.q ?? (Math.floor(new Date().getMonth() / 3) + 1) as 1 | 2 | 3 | 4;
  const hacer = async (accion: "crear" | "revocar") => {
    setBusy(accion); setErr(""); setMsg("");
    try {
      if (accion === "crear") { g.setData(await api.gestorCreate()); setMsg("Enlace listo. Caduca a los 30 días."); }
      else { await api.gestorRevoke(); g.setData(await api.gestor()); setMsg("Enlace revocado."); }
    } catch (e) { setErr((e as Error).message || "No se ha podido."); }
    finally { setBusy(""); }
  };
  const copiar = async () => {
    const url = g.data?.url; if (!url) return;
    try { await navigator.clipboard.writeText(url); setMsg("Enlace copiado."); } catch { setMsg("Selecciona el enlace y cópialo."); }
  };
  if (g.loading) return <Loading rows={2} />;
  if (g.error) return <ErrorBox message={g.error} onRetry={g.reload} />;
  const d = g.data;
  const hasta = d?.expires ? new Date(d.expires).toLocaleDateString("es-ES", { day: "numeric", month: "long", year: "numeric" }) : "";
  return (<section className="block" id="gestor">
    <h3 className="h3">Tu gestor</h3>
    <p className="muted small">Enlace de solo lectura durante 30 días, sin cuenta. Lo puedes revocar cuando quieras.</p>
    {d?.active && d.url ? (<div className="card">
      <p className="small" style={{ marginTop: 0 }}>Activo hasta el {hasta}.</p>
      <div className="copyrow"><code>{d.url}</code></div>
      <div className="actions"><button className="btn sm" onClick={copiar}>Copiar enlace</button>
        <button className="btn sm ghost" disabled={!!busy} onClick={() => hacer("crear")}>{busy === "crear" ? "Creando…" : "Crear otro"}</button>
        <button className="btn sm ghost" disabled={!!busy} onClick={() => hacer("revocar")}>{busy === "revocar" ? "Revocando…" : "Revocar"}</button></div>
    </div>) : (<div className="actions">
      <button className="btn" disabled={!!busy} onClick={() => hacer("crear")}>{busy === "crear" ? "Creando…" : "Crear enlace"}</button>
      {d?.revoked && <span className="muted small">El anterior está revocado.</span>}
      {d?.expired && <span className="muted small">El anterior caducó el {hasta}.</span>}
    </div>)}
    <div className="actions"><a className="btn ghost" href={api.gestorZipUrl(year, tri)}>Descargar ZIP</a>
      <span className="muted small">{tri}T {year}{isMock ? " · en la demo no se descarga" : ""}</span></div>
    {!!d?.log.length && <ul className="list">{d.log.slice(0, 8).map((x, i) => <li key={x.at + i}><span className="small">{x.what}</span><span className="muted tiny">{new Date(x.at).toLocaleString("es-ES", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })}{x.ip ? ` · ${x.ip}` : ""}</span></li>)}</ul>}
    {msg && <p className="saved small" role="status">{msg}</p>}
    {err && <p className="err small" role="alert">{err}</p>}
  </section>);
}
