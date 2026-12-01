"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import { goCheckout, normPeriod } from "@/lib/checkout";
import { Shell } from "@/components/Shell";
import { Automatico } from "@/components/Automatico";
import { api } from "@/lib/api";
import { useLoad } from "@/lib/useLoad";
import { ErrorBox, Loading } from "@/components/State";
import { eur, eur0 } from "@/components/fmt";

const fechaCorta = (iso: string) => new Date(iso + "T12:00:00").toLocaleDateString("es-ES", { day: "numeric", month: "long" });

/** Inicio: tres respuestas y nada más. ¿Llegan solas? · ¿Cuánto aparto para Hacienda este trimestre? · ¿Hay algo por revisar? */
export default function Inicio() {
  const s = useLoad(() => api.summary());
  const total = useLoad(() => api.countInvoices({}).catch(() => null));   // facturas en todos los trimestres (un recuento)
  const use = useLoad(() => api.usage());
  const me = useLoad(() => api.me());
  const pend = me.data?.checkout_pendiente ?? null;   // {plan, period} elegido al darse de alta, hasta pagar o descartarlo
  const [pay, setPay] = useState<"" | "busy" | "error">("");
  const [auto, setAuto] = useState(false);
  const [hidden, setHidden] = useState(false);
  const startPay = () => { setPay("busy"); goCheckout(normPeriod(pend?.period)).then((went) => { if (!went) setPay(""); }).catch(() => setPay("error")); };
  const notNow = () => { setPay(""); setHidden(true); api.discardPendingCheckout().catch(() => {}); };
  useEffect(() => {   // ?checkout=… tras entrar, verificar el correo o darse de alta con Google: abre el pago una vez
    const u = new URL(location.href);
    if (!u.searchParams.has("checkout")) return;
    u.searchParams.delete("checkout"); history.replaceState(null, "", u.pathname + u.search + u.hash);
    setAuto(true);
  }, []);
  useEffect(() => { if (auto && pend) { setAuto(false); startPay(); } }, [auto, pend]); // eslint-disable-line react-hooks/exhaustive-deps
  if (pay === "busy") return <Shell><p className="muted" role="status">Abriendo el pago…</p></Shell>;
  if (pay === "error") return <Shell><div className="errorbox" role="alert"><strong>No hemos podido abrir el pago.</strong><div className="actions"><button className="btn" onClick={startPay}>Reintentar</button><button className="btn ghost" onClick={notNow}>Ahora no</button></div></div></Shell>;
  if (s.loading && !s.data) return <Shell><Loading rows={4} /></Shell>;
  if (s.error || !s.data) return <Shell><ErrorBox message={s.error ?? ""} onRetry={s.reload} /></Shell>;
  const d = s.data;
  const vacio = (total.data ?? d.invoiceCount) === 0;
  const nombre = (me.data?.name || "").trim().split(/\s+/)[0];
  return (<Shell>
    <h1 className="h1 ini-h">{nombre ? `Hola, ${nombre}` : "Inicio"}</h1>
    {pend && !hidden && (<div className="card callout" role="status"><div><strong>Te falta un paso para activar Pro</strong><div className="muted small">{me.data?.trial?.used ? `${pend.period === "año" ? "Pago anual" : "Pago mensual"} con tarjeta.` : "14 días gratis. Pones tu tarjeta y no se cobra nada hasta el día 15. Cancela cuando quieras."}</div></div><div className="actions"><button className="btn" onClick={startPay}>Continuar</button><button className="btn ghost" onClick={notNow}>Ahora no</button></div></div>)}
    <Automatico vacio={vacio} />
    {!vacio && <>
      <Link className="card ini-hero" href="/impuestos">
        <span className="muted small">Para Hacienda · {d.quarter.q}.º trimestre{d.toReview > 0 && <span className="tag">aprox.</span>}</span>
        <span className="hero-num">{eur0(d.setAside)}</span>
        <span className="muted small">IVA {eur(d.vatDue)} · IRPF {eur(d.irpfDue)} · antes del {fechaCorta(d.quarter.deadline)}</span>
      </Link>
      {d.toReview > 0
        ? <Link className="card ini-rev" href="/facturas/revision"><span><strong>{d.toReview} {d.toReview === 1 ? "factura por revisar" : "facturas por revisar"}</strong><span className="muted small">La IA tiene dudas: un vistazo y listo.</span></span><span className="btn sm">Revisar</span></Link>
        : <p className="muted small ini-ok">✓ Todo revisado</p>}
      <p className="muted small">Estimación: confírmala con tu gestor.</p>
    </>}
    {use.data && use.data.limit > 0 && use.data.used >= 0.8 * use.data.limit && (
      <div className="card callout usage" role="status"><div><strong>{use.data.used >= use.data.limit ? "Has llegado al límite de este mes." : `Llevas ${use.data.used.toLocaleString("es-ES")} de ${use.data.limit.toLocaleString("es-ES")} facturas este mes`}</strong></div><div className="meter" aria-hidden="true"><i style={{ width: `${Math.min(100, (100 * use.data.used) / use.data.limit)}%` }} /></div></div>)}
  </Shell>);
}
