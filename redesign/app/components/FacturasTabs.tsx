"use client";
import Link from "next/link";
import { api } from "@/lib/api";
import { useLoad } from "@/lib/useLoad";
/** Pestañas de Facturas: «Por revisar» y «Todas»; lo descartado, como enlace discreto. Los números salen de recuentos (no de
 *  descargar las listas); count / ndCount los pasa la pantalla cuando ya los tiene, para no pedirlos dos veces. Subir se hace
 *  con el «+» de siempre (Shell). */
export function FacturasTabs({ on, count, ndCount, version = 0 }: { on: "todas" | "revision" | "no-detectadas"; count?: number; ndCount?: number; version?: number }) {
  const rev = useLoad(() => (count === undefined ? api.countInvoices({ status: "por_revisar" }) : Promise.resolve(count)).catch(() => 0), [count, version]);
  const nd = useLoad(() => (ndCount === undefined ? api.undetectedCount() : Promise.resolve(ndCount)).catch(() => 0), [ndCount, version]);
  const nRev = count ?? rev.data ?? 0, nNd = ndCount ?? nd.data ?? 0;
  return (<div className="ftabs">
    <div className="seg tabs">
      <Link href="/facturas/revision" className={on === "revision" ? "on" : ""}>Por revisar {!!nRev && <span className="count">{nRev}</span>}</Link>
      <Link href="/facturas" className={on === "todas" ? "on" : ""}>Todas</Link>
    </div>
    {on === "no-detectadas" ? <Link className="linkbtn small" href="/facturas">← Volver a facturas</Link>
      : !!nNd && <Link className="linkbtn small muted" href="/facturas/descartadas">Descartadas ({nNd})</Link>}
  </div>);
}
