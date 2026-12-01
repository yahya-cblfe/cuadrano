import { api, isMock } from "./api";
export type Period = "mes" | "año";
/** Normal Pro price (IVA incl.) from GET /billing/precios (normal_mes / normal_año); 12/120 only if the fields are missing. */
export const normalPrice = (pr: { normal_mes?: number; "normal_año"?: number } | null | undefined, p: Period): number =>
  (p === "mes" ? pr?.normal_mes : pr?.["normal_año"]) ?? (p === "mes" ? 12 : 120);
/** ?period=mes|año (also 'ano' / 'anual' -> 'año'); anything else -> 'mes'. */
export const normPeriod = (v: string | null | undefined): Period => (v === "año" || v === "ano" || v === "anual" ? "año" : "mes");
/** Where to go after login / e-mail verification: Inicio starts the pending checkout (checkout_pendiente) once. */
export const afterAuth = (r?: { checkout_pendiente?: unknown } | null) => { location.href = r?.checkout_pendiente ? "/?checkout=1" : "/"; };
/** Stripe Checkout for Pro (founder also pays plan 'pro'). Skipped in demo/mock mode (returns false). */
export async function goCheckout(period: Period): Promise<boolean> {
  if (isMock) return false;
  const { url } = await api.checkout("pro", period);
  if (!url || url === "#") throw new Error("No hemos podido abrir el pago.");
  window.location.href = url;
  return true;
}
