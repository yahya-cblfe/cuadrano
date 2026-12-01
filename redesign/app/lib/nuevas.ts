// Aviso emergente «facturas nuevas» (components/NuevasFacturas): lo lanzan AvisosBarra (escaneos, Telegram, correo
// reenviado) y las subidas. Un evento de ventana para no tener que pasar estado por todo el árbol.
import type { Invoice } from "@/lib/types";

export interface Cuentas { ingreso: number; gasto: number; revisar: number }
export interface Nuevas { id?: string; counts: Cuentas; title: string; link: string }
export const EV = "cuadrano:nuevas", EV_FIN = "cuadrano:nuevas-fin";   // fin: {id, read} al cerrarse

export const mostrarNuevas = (n: Nuevas) => window.dispatchEvent(new CustomEvent<Nuevas>(EV, { detail: n }));

/** Lo que devuelve POST /invoices/upload, contado como en el aviso del escaneo (por revisar aparte). */
export function deSubida(items: Invoice[]): Nuevas | null {
  if (!items.length) return null;
  const counts: Cuentas = { ingreso: 0, gasto: 0, revisar: 0 };
  for (const f of items) counts[f.status === "por_revisar" ? "revisar" : f.kind === "ingreso" ? "ingreso" : "gasto"] += 1;
  const n = items.length;
  return { counts, title: `${n === 1 ? "factura subida" : "facturas subidas"}`, link: counts.revisar ? "/facturas/revision" : "/facturas" };
}
