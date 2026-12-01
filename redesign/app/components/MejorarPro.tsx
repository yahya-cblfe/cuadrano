"use client";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import { EV_MEJORAR, type Mejorar } from "@/lib/mejorar";

/** Ventana «Mejorar a Pro»: sale cuando una acción del usuario choca con algo de Pro (plan_required) o con un límite
 *  (subidas, escaneos, volver a leer). En Gratis invita a Pro; a quien ya es Pro solo le explica el límite. Como mucho
 *  una vez por minuto y código, para no encadenar ventanas si fallan varias llamadas seguidas. */
const VISTO_MS = 60_000;
const TEXTOS: Record<string, string> = {
  plan_required: "Esto es del plan Pro",
  upload_limit: "Has llegado al límite de subidas",
  scan_limit: "Has llegado al límite de escaneos",
  reread_limit: "Has llegado al límite de hoy",
};

export function MejorarPro() {
  const [m, setM] = useState<Mejorar | null>(null);
  const [esPro, setEsPro] = useState<boolean | null>(null);
  const ref = useRef<HTMLDialogElement>(null);
  const ultimo = useRef<Record<string, number>>({});
  useEffect(() => {
    const abre = (e: Event) => {
      const d = (e as CustomEvent<Mejorar>).detail;
      const ahora = Date.now();
      if (ahora - (ultimo.current[d.code] ?? 0) < VISTO_MS) return;
      ultimo.current[d.code] = ahora;
      setM(d); setEsPro(null);
      api.me().then((a) => setEsPro(a.plan === "pro" && a.basePlan !== "gratis")).catch(() => setEsPro(false));
    };
    window.addEventListener(EV_MEJORAR, abre); return () => window.removeEventListener(EV_MEJORAR, abre);
  }, []);
  useEffect(() => { const d = ref.current; if (!d) return; if (m && !d.open) d.showModal(); if (!m && d.open) d.close(); }, [m]);
  const cerrar = () => setM(null);
  const pro = m?.code === "plan_required" ? false : esPro;   // «es de Pro» siempre invita; un límite solo si es Gratis
  return (<dialog ref={ref} className="dialog mejorar" onClose={cerrar} aria-labelledby="mej-t" onClick={(e) => { if (e.target === ref.current) cerrar(); }}>
    {m && <>
      <span className="mejorar-ico" aria-hidden="true"><svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8"><path d="M12 3l2.6 5.3 5.9.9-4.3 4.1 1 5.8L12 16.4 6.8 19.1l1-5.8L3.5 9.2l5.9-.9z" /></svg></span>
      <h2 id="mej-t">{TEXTOS[m.code] ?? "Has llegado al límite"}</h2>
      <p className="muted">{m.message}</p>
      {pro === false && <ul className="mejorar-list small">
        <li>Gmail, Drive y Telegram traen tus facturas solos</li>
        <li>Hasta 1.000 facturas al mes, buscadas solas cada día</li>
        <li>Cuánto apartar y aviso antes de cada plazo</li>
        <li>Modelos anuales 390 y 347</li>
      </ul>}
      <div className="actions">
        {pro === false ? <><Link className="btn" href="/ajustes#plan" onClick={cerrar} autoFocus>Mejorar a Pro</Link><button className="btn ghost" onClick={cerrar}>Ahora no</button></>
          : <button className="btn" onClick={cerrar} autoFocus>Entendido</button>}
      </div>
    </>}
  </dialog>);
}
