"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { useLoad } from "@/lib/useLoad";
import { automatico, buscarAhora, useEscaneo } from "@/lib/escaneo";

const OCULTA = "cuadrano:auto-oculta";
const hora = (h?: number, m?: number) => `${String(h ?? 7).padStart(2, "0")}:${String(m ?? 0).padStart(2, "0")}`;

/** Inicio: cómo llegan las facturas. Cuenta nueva → «¿Cómo te llegan?» con cuatro opciones. Con una fuente conectada →
 *  «Llegan solas» y «Buscar ahora» a mano. Con facturas pero sin nada automático → una invitación que se puede cerrar. */
export function Automatico({ vacio }: { vacio: boolean }) {
  const esc = useEscaneo();
  const me = useLoad(() => api.me());
  const [oculta, setOculta] = useState(true);
  useEffect(() => { try { setOculta(localStorage.getItem(OCULTA) === "1"); } catch { setOculta(false); } }, []);
  if (!esc.fuentes || !me.data) return null;
  const pro = me.data.canUseSources ?? me.data.plan === "pro";
  const l = esc.fuentes;
  if (!automatico(l)) {
    if (vacio) return <Elegir pro={pro} />;
    if (oculta) return null;
    const cerrar = () => { setOculta(true); try { localStorage.setItem(OCULTA, "1"); } catch { /* solo esta vez */ } };
    return (<section className="card auto">
      <div className="auto-t"><strong>¿Que lleguen solas?</strong><span className="muted small">Reenvíalas desde tu correo y no tendrás que subir nada.</span></div>
      <div className="auto-a"><Link className="btn sm" href="/ajustes#fuentes">Configurar</Link><button className="iconbtn" aria-label="Ocultar" onClick={cerrar}>✕</button></div>
    </section>);
  }
  const google = l.find((s) => s.type === "google" && !s.locked);
  const imap = l.some((s) => s.type === "imap" && s.active);
  const nombres = [google && "Gmail y Drive", imap && (pro ? "tu correo" : "tu correo · una vez por semana"), l.some((s) => s.type === "telegram" && s.active) && "Telegram"].filter(Boolean).join(", ");   // Gratis: IMAP semanal (core.imap_sync.toca_auto)
  const cuando = google && google.scanEnabled !== false ? ` · cada día a las ${google.scanTimes?.length ? google.scanTimes.join(" y ") : hora(google.scanHour, google.scanMinute)}` : "";
  return (<section className="card auto on">
    <div className="auto-t">{google?.needsReconnect
      ? <><strong>Google necesita que lo vuelvas a conectar</strong><span className="muted small">Hasta entonces no llegan facturas de Gmail ni Drive.</span></>
      : <><strong><span className="auto-dot" aria-hidden="true" />Llegan solas</strong><span className="muted small">{nombres}{cuando}</span></>}</div>
    <div className="auto-a">{google?.needsReconnect ? <Link className="btn sm" href="/ajustes#fuentes">Reconectar</Link>
      : esc.fuente && <button className="btn sm ghost" disabled={esc.busy} onClick={buscarAhora}>{esc.busy ? <><span className="spin" aria-hidden="true" />Buscando…</> : "Buscar ahora"}</button>}</div>
  </section>);
}

function Elegir({ pro }: { pro: boolean }) {
  const ops: { t: string; d: string; pro?: boolean; href?: string }[] = [
    { t: "Reenvío por correo", d: "Un filtro de Gmail u Outlook te las manda solas.", href: "/ajustes#fuentes" },
    { t: "Gmail y Drive", d: "Las buscamos cada día en tu cuenta.", pro: true, href: "/ajustes#fuentes" },
    { t: "Telegram", d: "Mándalas al bot desde el móvil.", pro: true, href: "/ajustes#fuentes" },
    { t: "Fotos y archivos", d: "Haz una foto o sube un PDF cuando quieras." },
  ];
  return (<section className="elige" aria-labelledby="elige-t">
    <h2 className="h2" id="elige-t">¿Cómo te llegan las facturas?</h2>
    <div className="elige-grid">{ops.map((o) => {
      const dentro = <><strong>{o.t}{o.pro && !pro && <span className="tag">Pro</span>}</strong><span className="muted small">{o.d}</span></>;
      return o.href ? <Link key={o.t} className="card elige-op" href={o.href}>{dentro}</Link>
        : <button key={o.t} type="button" className="card elige-op" onClick={() => window.dispatchEvent(new Event("cuadrano:anadir"))}>{dentro}</button>;
    })}</div>
  </section>);
}
