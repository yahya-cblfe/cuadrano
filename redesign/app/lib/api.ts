// Cliente tipado del backend Python (ver API_CONTRACT.md).
// NEXT_PUBLIC_API_MODE=mock -> datos de ejemplo (lib/mock.ts); live -> NEXT_PUBLIC_API_URL con cookies (credentials: "include").
import { pedirMejorar } from "./mejorar";
import { deMemoria, olvidarPeticiones, olvidarTodo } from "./cache";
import * as M from "./mock";
import type { Notice, LearnedRule, InvoicePage, InvoiceSort, Period, RestoreStatus, UndetectedPage, Reminder, Undetected, UsageDetail, ScanJob, Account, FounderOffer, Invoice, InvoiceStatus, Kind, Source, Summary, TaxModel, Usage, CheckoutPendiente, Precios, Fiscal, Model390, Model347, SetAside, SetAsideQuarter, Deadlines, GestorLink, GestorView, DeductibleHint } from "./types";

export const API_MODE: "mock" | "live" = process.env.NEXT_PUBLIC_API_MODE === "live" ? "live" : "mock";
export const API_URL = (process.env.NEXT_PUBLIC_API_URL ?? "https://api.cuadrano.com/v1").replace(/\/$/, "");
export const isMock = API_MODE === "mock";

export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string) { super(message); }
}
const GENERIC = "No hemos podido conectar con Cuadrano. Inténtalo de nuevo en unos segundos.";

/** GET: una sola petición a la vez por ruta y unos segundos de memoria (lib/cache). Cualquier otra cosa la vacía; entrar o
 *  salir de la cuenta borra también lo que recuerdan las pantallas. */
function call<T>(method: string, path: string, body?: unknown, opts?: { public?: boolean }): Promise<T> {
  if (method === "GET") return deMemoria<T>(path + (opts?.public ? "#p" : ""), path, () => pedir<T>(method, path, body, opts));
  const sesion = path.startsWith("/auth/") || (path === "/me" && method === "DELETE");
  if (sesion) olvidarTodo(); else olvidarPeticiones();
  return pedir<T>(method, path, body, opts).finally(() => { if (sesion) olvidarTodo(); else olvidarPeticiones(); });
}

async function pedir<T>(method: string, path: string, body?: unknown, opts?: { public?: boolean }): Promise<T> {
  let r: Response;
  try {
    r = await fetch(API_URL + path, {
      method, credentials: opts?.public ? "omit" : "include",
      headers: body instanceof FormData ? { Accept: "application/json" } : { "Content-Type": "application/json", Accept: "application/json" },
      body: body instanceof FormData ? body : body !== undefined ? JSON.stringify(body) : undefined,
    });
  } catch { throw new ApiError(0, "network", GENERIC); }
  if (!r.ok) {
    let code = "http_" + r.status, msg = r.status === 401 ? "Tu sesión ha caducado. Vuelve a entrar." : GENERIC;
    try { const j = await r.json(); if (j?.error?.message_es) { msg = j.error.message_es; code = j.error.code ?? code; } else if (typeof j?.message_es === "string") { msg = j.message_es; if (typeof j.error === "string") code = j.error; } } catch {}
    if (r.status === 401 && !opts?.public && typeof window !== "undefined" && !location.pathname.startsWith("/entrar") && !location.pathname.startsWith("/gestor")) location.href = "/entrar";
    if (method !== "GET") pedirMejorar(code, msg);   // solo acciones del usuario: una carga de página no abre ventanas
    throw new ApiError(r.status, code, msg);
  }
  return r.status === 204 ? (undefined as T) : (r.json() as Promise<T>);
}

// --- Mock: misma interfaz, latencia simulada ---
const wait = <T,>(v: T, ms = 350) => new Promise<T>((res) => setTimeout(() => res(structuredClone(v)), ms));
const mockState = { invoices: structuredClone(M.invoices), undetected: structuredClone(M.undetected), reminders: structuredClone(M.reminders), setAside: structuredClone(M.setAside) };
const patchInv = (id: string, p: Partial<Invoice>) => { const i = mockState.invoices.find((x) => x.id === id)!; Object.assign(i, p); return wait(i, 150); };

// Demo: el escaneo avanza un archivo cada 0,8 s (14 en total) y termina con 4 facturas nuevas
const mockScan = { t0: Date.now(), running: false, cancelled: false };
const mockScanStatusSync = (): ScanJob => {
  const total = 14, el = Date.now() - mockScan.t0, LIST = 1800, DOWN = 3200, processed = Math.max(0, Math.floor((el - DOWN) / 800)), started_at = new Date(mockScan.t0).toISOString();   // demo: listing (0-1,8 s) → downloading (hasta 3,2 s) → processing
  if (mockScan.cancelled) { mockScan.running = false; return { jobId: "demo", state: "cancelled", phase: "processing", files_found: total, processed: Math.min(processed, total), total, started_at, finished_at: new Date().toISOString(), found: 0 }; }
  if (processed >= total) { mockScan.running = false; return { jobId: "demo", state: "done", phase: "processing", files_found: total, found: 4, processed: total, total, started_at, finished_at: new Date(mockScan.t0 + DOWN + total * 800).toISOString() }; }
  if (el < DOWN) return { jobId: "demo", state: "running", phase: el < LIST ? "listing" : "downloading", files_found: Math.min(total, Math.floor(el / 130)), processed: 0, total: null, started_at, finished_at: null, found: 0 };
  return { jobId: "demo", state: "running", phase: "processing", files_found: total, processed, total, started_at, finished_at: null, found: 0 };
};
const mockScanStatus = (): Promise<ScanJob> => wait(mockScanStatusSync(), 100);

type InvoiceQuery = { status?: InvoiceStatus; kind?: Kind; from?: string; to?: string; q?: string; cursor?: string; year?: number; quarter?: number; sort?: InvoiceSort; limit?: number };
/** Demo: los mismos filtros, orden y paginación que el servidor. */
const mockInvoices = (p: InvoiceQuery): InvoicePage => {
  const q = (p.q ?? "").trim().toLowerCase();
  const t = mockState.invoices.filter((i) => (!p.status ? i.status !== "descartada" : i.status === p.status) && (!p.kind || i.kind === p.kind) && (!p.from || i.date >= p.from) && (!p.to || i.date <= p.to)
    && (!p.year || +i.date.slice(0, 4) === p.year) && (!p.quarter || Math.ceil(+i.date.slice(5, 7) / 3) === p.quarter)
    && (!q || (i.issuer + " " + i.issuerNif + " " + (i.number ?? "")).toLowerCase().includes(q) || i.issuerNif.replace(/[^a-z0-9]/gi, "").toLowerCase().includes(q.replace(/[^a-z0-9]/gi, ""))));
  const s = p.sort ?? "date_desc";
  const nat = (a: Invoice, b: Invoice) => (a.number || "").localeCompare(b.number || "", "es", { numeric: true });
  t.sort((a, b) => s === "number_asc" ? nat(a, b) : s === "number_desc" ? nat(b, a) : s === "amount_desc" ? b.total - a.total : s === "amount_asc" ? a.total - b.total : s === "date_asc" ? a.date.localeCompare(b.date) : b.date.localeCompare(a.date));
  const from = Number(p.cursor ?? 0), n = p.limit ?? 50;
  return { items: t.slice(from, from + n), total: t.length, next: from + n < t.length ? String(from + n) : undefined };
};
const mockPeriods = (): Period[] => {
  const m = new Map<string, number>();
  for (const i of mockState.invoices) if (i.status !== "descartada") { const k = `${i.date.slice(0, 4)}-${Math.ceil(+i.date.slice(5, 7) / 3)}`; m.set(k, (m.get(k) ?? 0) + 1); }
  return [...m.entries()].map(([k, n]) => ({ year: +k.slice(0, 4), q: +k.slice(5) as 1 | 2 | 3 | 4, n })).sort((a, b) => b.year - a.year || b.q - a.q);
};
type UndetectedQuery = { source?: string; reason?: string; q?: string; cursor?: string; limit?: number };
const mockUndetectedPage = (p: UndetectedQuery): UndetectedPage => {
  const all = demoPlan() === "gratis" ? [] : mockState.undetected;
  const t = all.filter((x) => (!p.source || x.source === p.source) && (!p.reason || (x.reasonCode ?? x.reason) === p.reason) && (!p.q || x.name.toLowerCase().includes(p.q.toLowerCase())));
  const from = Number(p.cursor ?? 0), n = p.limit ?? 50, bySource: Record<string, number> = {}, byR = new Map<string, number>();
  for (const x of all) { bySource[x.source] = (bySource[x.source] ?? 0) + 1; byR.set(x.reason, (byR.get(x.reason) ?? 0) + 1); }
  return { items: t.slice(from, from + n), total: t.length, next: from + n < t.length ? String(from + n) : undefined, bySource, byReason: [...byR.entries()].map(([r, k]) => ({ code: r, reason: r, n: k })) };
};
/** Demo: el trimestre por defecto es el de M.summary; los demás se calculan con las facturas de muestra. */
/** Demo: ?demo=gratis (o ?demo=pro) elige el plan de la cuenta de ejemplo; se recuerda en la sesión del navegador. */
const demoPlan = (): "gratis" | "pro" => {
  if (typeof window === "undefined") return "pro";
  const v = new URLSearchParams(location.search).get("demo");
  if (v === "gratis" || v === "pro") sessionStorage.setItem("cuadrano-demo", v);
  return sessionStorage.getItem("cuadrano-demo") === "gratis" ? "gratis" : "pro";
};
const mockMe = (): Account => demoPlan() === "gratis" ? { ...M.account, plan: "gratis", basePlan: "gratis", founder: false, canUseSources: false, trial: { active: false, endsAt: null, used: false }, subscription: null } : { ...M.account, canUseSources: true };
/** Demo gratis: las fuentes de pago responden como el backend (403 plan_required). */
const gate = <T,>(f: () => Promise<T>): Promise<T> => demoPlan() === "gratis" ? Promise.reject(new ApiError(403, "plan_required", "Esta función es del plan Pro.")) : f();
const mockSummary = (p?: { year: number; q: number }): Summary => {
  if (!p || (p.year === M.summary.quarter.year && p.q === M.summary.quarter.q)) return M.summary;
  const inQ = mockState.invoices.filter((i) => i.status !== "descartada" && +i.date.slice(0, 4) === p.year && Math.ceil(+i.date.slice(5, 7) / 3) === p.q);
  const sum = (f: (i: Invoice) => number, k?: "ingreso" | "gasto") => inQ.filter((i) => i.status === "confirmada" && (!k || i.kind === k)).reduce((a, i) => a + f(i), 0);
  const vatDue = Math.max(0, sum((i) => i.vat, "ingreso") - sum((i) => i.vat, "gasto")), irpfDue = Math.max(0, 0.2 * (sum((i) => i.base, "ingreso") - sum((i) => i.base, "gasto")));
  return { ...M.summary, quarter: { year: p.year, q: p.q as 1 | 2 | 3 | 4, deadline: p.q === 4 ? `${p.year + 1}-01-30` : `${p.year}-${["04-20", "07-20", "10-20"][p.q - 1]}` }, today: M.summary.today, setAside: Math.round(vatDue + irpfDue), vatDue: Math.round(vatDue), irpfDue: Math.round(irpfDue), income: Math.round(sum((i) => i.base, "ingreso")), expenses: Math.round(sum((i) => i.base, "gasto")), invoiceCount: inQ.length, toReview: inQ.filter((i) => i.status === "por_revisar").length };
};
/** El backend puede responder con un array o con {items:[...]}. */
// eslint-disable-next-line @typescript-eslint/no-explicit-any
const CAD = ["mensual", "trimestral", "anual"] as const;
const normReminder = (r: any): Reminder => ({
  key: String(r?.key ?? r?.id ?? ""), kind: r?.kind === "ingreso" || r?.kind === "gasto" ? r.kind : undefined, name: String(r?.name ?? r?.nombre ?? ""), nif: String(r?.nif ?? ""),
  cadence: (CAD as readonly string[]).includes(r?.cadence) ? r.cadence : "mensual", period: String(r?.period ?? r?.periodo ?? ""),
  expectedDate: String(r?.expectedDate ?? r?.expected_date ?? ""), lastDate: String(r?.lastDate ?? r?.last_date ?? ""), avgTotal: Number(r?.avgTotal ?? r?.avg_total ?? 0) || 0,
});
const lista = (r: any): any[] => (Array.isArray(r) ? r : Array.isArray(r?.items) ? r.items : []);
const MOTIVO = (s: string) => { const t = s.toLowerCase(); return !t.trim() ? "No es una factura" : /sin nif del titular/.test(t) ? "Sin NIF del titular" : /nif distinto/.test(t) ? "NIF distinto al del titular" : /dupl/.test(t) ? "Duplicada" : /plantilla|template/.test(t) ? "Plantilla" : /presupuesto|quote/.test(t) ? "Presupuesto" : /ilegible|illegible|unreadable/.test(t) ? "Ilegible" : /no.*factura|not.?invoice|not_an/.test(t) ? "No es una factura" : s.replace(/\.$/, ""); };
// eslint-disable-next-line @typescript-eslint/no-explicit-any
const normUndetected = (r: any): Undetected => ({ id: String(r?.id ?? r?.file_id ?? ""), name: String(r?.name ?? r?.filename ?? r?.file_name ?? r?.file ?? r?.nombre ?? "Archivo sin nombre"), source: String(r?.source ?? r?.origen ?? "").toLowerCase(), date: String(r?.date ?? r?.fecha ?? r?.detected_at ?? r?.created_at ?? "").slice(0, 10), reason: MOTIVO(String(r?.reason ?? r?.motivo ?? "")), detail: typeof (r?.detail ?? r?.detalle ?? r?.reason_detail) === "string" ? (r.detail ?? r.detalle ?? r.reason_detail) : undefined,
  reasonCode: typeof r?.reasonCode === "string" ? r.reasonCode : undefined, hasFile: r?.hasFile !== false, restoreState: r?.restoreState === "restoring" || r?.restoreState === "failed" ? r.restoreState : undefined, restoreMessage: typeof r?.restoreMessage === "string" ? r.restoreMessage : undefined });
const qs = (p: Record<string, string | number | undefined>) => new URLSearchParams(Object.entries(p).filter(([, v]) => v !== undefined && v !== "").map(([k, v]) => [k, String(v)])).toString();

/** verify:true = e-mail must be confirmed first, no session cookie yet. */
type RegisterResult = { ok?: boolean; verify?: boolean; plan: string; checkout: boolean; checkout_pendiente?: CheckoutPendiente | null };
type AuthResult = { ok: true; checkout_pendiente?: CheckoutPendiente | null };

export const api = {
  // Auth (email + contraseña PBKDF2 en el servidor, o Google OpenID)
  register: (b: { name: string; email: string; password: string; acepta_terminos: true; terminos_aceptados_en: string; plan?: "free" | "pro" | "founder"; period?: "mes" | "año"; nif?: string }) => isMock ? wait<RegisterResult>({ plan: b.plan ?? "free", checkout: false }) : call<RegisterResult>("POST", "/auth/register", b),
  login: (b: { email: string; password: string; code?: string }) => isMock ? wait<AuthResult>({ ok: true }) : call<AuthResult>("POST", "/auth/login", b),
  verifyEmail: (b: { email: string; code: string }) => isMock ? wait<AuthResult>({ ok: true }) : call<AuthResult>("POST", "/auth/email/verify", b),
  resendEmailCode: (b: { email: string }) => isMock ? wait({ ok: true }) : call<{ ok: boolean }>("POST", "/auth/email/resend", b),
  logout: () => isMock ? wait(undefined) : call<void>("POST", "/auth/logout"),
  forgotPassword: (b: { email: string }) => isMock ? wait({ ok: true as const }) : call<{ ok: true }>("POST", "/auth/password/forgot", b),
  resetPassword: (b: { token: string; password: string }) => isMock ? wait({ ok: true as const }) : call<{ ok: true }>("POST", "/auth/password/reset", b),
  googleLoginUrl: (next = "/", extra: Record<string, string> = {}) => isMock ? "/" : `${API_URL}/auth/google/start?${qs({ next, ...extra })}`,
  me: () => isMock ? wait(mockMe()) : call<Account>("GET", "/me"),
  updateMe: (b: Partial<Pick<Account, "name" | "nif" | "vatRegime">>) => isMock ? wait(Object.assign(M.account, b)) : call<Account>("PATCH", "/me", b),
  /** Cambiar NIF o nombre (cuenta con NIF): primero el código al correo; responde a dónde y cuántas facturas cambiarían de tipo. */
  requestFiscalCode: (b: { nif?: string; nombre?: string }) => isMock ? wait({ sent: true, to: "an•••@ejemplo.com", expiresIn: 900, affects: 3, stub: true }, 400) : call<{ sent: boolean; to: string; expiresIn: number; affects: number; stub?: boolean }>("POST", "/me/fiscal/code", b),
  /** PATCH /me/fiscal (all optional; code al cambiar NIF o nombre); 422 nif_invalid; returns the account (+ reclassified) */
  updateFiscal: (b: Partial<Fiscal> & { code?: string }) => isMock ? wait(Object.assign(M.account, { fiscal: { ...M.account.fiscal!, ...b }, ...(b.nif ? { nif: b.nif, needsNif: false } : {}), ...(b.nombre ? { name: b.nombre } : {}) })) : call<Account & { reclassified?: number }>("PATCH", "/me/fiscal", b),
  deleteMe: (b: { password?: string; code?: string } = {}) => isMock ? wait(undefined) : call<void>("DELETE", "/me", b),
  exportMyData: () => `${API_URL}/me/export`,
  // Inicio
  /** Facturas este mes frente al tope del plan (Pro: 1.000). null si el backend aún no expone el contador. */
  usage: (): Promise<Usage | null> => isMock ? Promise.resolve(null) : call<{ usadas?: number; limite?: number; used?: number; limit?: number }>("GET", "/usage")
    .then((u) => { const used = u.usadas ?? u.used, limit = u.limite ?? u.limit; return typeof used === "number" && typeof limit === "number" ? { used, limit } : null; }).catch(() => null),
  /** Pantalla Uso de Ajustes: GET /usage con el desglose por fuente cuando el backend lo envíe; si no, solo el total del mes. */
  usageDetail: (): Promise<UsageDetail> => isMock ? wait(M.usageDetail) : call<Record<string, any>>("GET", "/usage").then((r) => {  // eslint-disable-line @typescript-eslint/no-explicit-any
    const num = (v: unknown) => (typeof v === "number" && Number.isFinite(v) ? v : null);
    const counts = (c: any) => (c && num(c.total) !== null ? { total: c.total, manual: num(c.manual) ?? 0, drive: num(c.drive) ?? 0, gmail: num(c.gmail) ?? 0, telegram: num(c.telegram) ?? 0, email: num(c.email) ?? 0 } : null);  // eslint-disable-line @typescript-eslint/no-explicit-any
    const month = counts(r.month);
    return { plan: typeof r.plan === "string" ? r.plan : undefined, limit: r.limits ? num(r.limits.mes) : num(r.limite ?? r.limit), used: num(r.usadas ?? r.used) ?? month?.total ?? null, month, all: counts(r.all),
      rereads: r.rereads && num(r.rereads.today) !== null && num(r.rereads.limit) !== null ? { today: r.rereads.today, limit: r.rereads.limit } : null };
  }),
  summary: (p?: { year: number; q: number }) => isMock ? wait(mockSummary(p)) : call<Summary>("GET", "/summary" + (p ? "?" + qs(p) : "")),
  // Facturas
  /** Una página (50 por defecto, hasta 200): filtros, búsqueda (texto del documento, nombre, número, NIF) y orden en el servidor; total = cuántas cumplen los filtros. */
  invoices: (p: InvoiceQuery = {}) => isMock ? wait(mockInvoices(p), 200) : call<InvoicePage>("GET", "/invoices?" + qs(p)),
  /** Cuántas facturas cumplen un filtro (p. ej. por revisar), sin traerlas: limit=1 y total. */
  countInvoices: (p: InvoiceQuery = {}) => (isMock ? wait(mockInvoices({ ...p, limit: 1 }), 120) : call<InvoicePage>("GET", "/invoices?" + qs({ ...p, limit: 1 }))).then((r) => r.total ?? r.items.length),
  /** Trimestres con facturas, para los selectores de periodo (en vez de descargar todas las facturas). */
  periods: (): Promise<Period[]> => isMock ? wait(mockPeriods(), 120) : call<Period[]>("GET", "/invoices/periods"),
  invoice: (id: string) => isMock ? wait(mockState.invoices.find((i) => i.id === id)!) : call<Invoice>("GET", `/invoices/${id}`),
  invoiceFile: (id: string) => `${API_URL}/invoices/${id}/file`,
  invoiceDownload: (id: string) => `${API_URL}/invoices/${id}/file?download=1`,
  /** «No es una factura mía»: sale de Facturas y queda en No detectadas (restaurable). */
  moveToUndetected: (id: string) => isMock ? (mockState.invoices = mockState.invoices.filter((i) => i.id !== id), wait({ ok: true, undetectedId: "u0", hasFile: true }, 200)) : call<{ ok: boolean; undetectedId: string; hasFile: boolean }>("POST", `/invoices/${id}/move-to-undetected`),
  /** Borrado diferido (deshacer): al cerrar la pestaña, la petición sale igualmente (keepalive). */
  deleteInvoicesNow: (ids: string[]) => { if (isMock) { mockState.invoices = mockState.invoices.filter((i) => !ids.includes(i.id)); return; } try { fetch(API_URL + "/invoices/delete", { method: "POST", credentials: "include", keepalive: true, headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ids }) }); } catch { /* sin red: la factura sigue */ } },
  deleteInvoice: (id: string) => isMock ? (mockState.invoices = mockState.invoices.filter((i) => i.id !== id), wait({ ok: true, deleted: 1 }, 150)) : call<{ ok: true; deleted: number }>("DELETE", `/invoices/${id}`),
  deleteInvoices: (ids: string[]) => isMock ? (mockState.invoices = mockState.invoices.filter((i) => !ids.includes(i.id)), wait({ deleted: ids.length }, 250)) : call<{ deleted: number }>("POST", "/invoices/delete", { ids }),
  /** GET /notifications: avisos sin leer y si quiere el correo tras cada escaneo automático; POST /notifications/read; PATCH /notifications/prefs */
  notifications: () => isMock ? wait({ items: [] as Notice[], prefs: { email: true } }) : call<{ items: Notice[]; prefs: { email: boolean } }>("GET", "/notifications"),
  readNotification: (id?: string) => isMock ? wait({ ok: true, read: 1 }) : call<{ ok: boolean; read: number }>("POST", "/notifications/read", id ? { id } : {}),
  setNotifyEmail: (email: boolean) => isMock ? wait({ ok: true, email }) : call<{ ok: boolean; email: boolean }>("PATCH", "/notifications/prefs", { email }),
  /** GET /rules y DELETE /rules/{id}: lo aprendido de tus correcciones */
  rules: () => isMock ? wait({ items: [] as LearnedRule[] }) : call<{ items: LearnedRule[] }>("GET", "/rules"),
  deleteRule: (id: string) => isMock ? wait({ ok: true }) : call<{ ok: boolean }>("DELETE", `/rules/${id}`),
  updateInvoice: (id: string, b: Partial<Invoice> & { learn?: boolean }) => isMock ? patchInv(id, b) : call<Invoice>("PATCH", `/invoices/${id}`, b),
  /** POST /invoices/{id}/deducible: el usuario marca el gasto. null vuelve a la regla. No cambia los modelos. */
  setDeductible: (id: string, level: DeductibleHint["level"]) => {
    if (!isMock) return call<Invoice>("POST", `/invoices/${id}/deducible`, { level });
    const i = mockState.invoices.find((x) => x.id === id)!;
    const orig = M.invoices.find((x) => x.id === id)?.deductible;
    const labels = { deducible: "Deducible", "50": "50 %", no: "No deducible" } as const;
    if (i?.deductible) i.deductible = level ? { ...i.deductible, level, label: labels[level], override: true, reason: "Lo has marcado tú." } : structuredClone(orig ?? i.deductible);
    return wait(i, 150);
  },
  /** POST /invoices/reread: vuelve a leer facturas por revisar (Pro; 20 por petición y 20 al día). En segundo plano. */
  rereadInvoices: (ids: string[]) => isMock ? wait({ ok: true, accepted: ids.length, skipped: 0, remainingToday: 20 - ids.length, message_es: `Volviendo a leer ${ids.length} facturas.` }) : call<{ ok: boolean; accepted: number; skipped: number; remainingToday: number; message_es: string }>("POST", "/invoices/reread", { ids: ids.map(Number) }),
  /** POST /invoices/{id}/review: una confirmada vuelve a «por revisar» (sigue siendo ingreso o gasto). */
  toReview: (id: string) => isMock ? patchInv(id, { status: "por_revisar", reason: "La pasaste a revisión." }) : call<Invoice>("POST", `/invoices/${id}/review`),
  confirmInvoice: (id: string, b?: Partial<Invoice>) => isMock ? patchInv(id, { ...b, status: "confirmada" }) : call<Invoice>("POST", `/invoices/${id}/confirm`, b),
  discardInvoice: (id: string) => isMock ? patchInv(id, { status: "descartada" }) : call<Invoice>("POST", `/invoices/${id}/discard`),
  restoreInvoice: (id: string) => isMock ? patchInv(id, { status: "por_revisar" }) : call<Invoice>("POST", `/invoices/${id}/restore`),
  /** skipped: lo que no se guardó como factura, con el motivo (p. ej. «Sin NIF del titular»): la app se lo dice al usuario. */
  upload: (files: File[]) => { if (isMock) return wait({ items: [] as Invoice[], skipped: [] as { name: string; reason: string }[] }, 800); const f = new FormData(); files.forEach((x) => f.append("files", x)); return call<{ items: Invoice[]; skipped?: { name: string; reason: string }[] }>("POST", "/invoices/upload", f); },
  // Fuentes
  sources: () => isMock ? wait(demoPlan() === "gratis" ? M.sources.map((s) => s.type === "google" ? { ...s, locked: true } : s.type === "telegram" ? { ...s, locked: true, active: false, detail: "Disponible en el plan Pro" } : s) : M.sources) : call<Source[]>("GET", "/sources"),
  imapTest: (b: { host: string; port: number; user: string; password: string }) => isMock ? wait({ ok: true, found: 23, folders: ["INBOX", "Sent"] }, 900) : call<{ ok: boolean; found: number; folders: string[] }>("POST", "/sources/imap/test", b),
  imapConnect: (b: { host: string; port: number; user: string; password: string; folders: string[] }) => isMock ? wait(M.sources[0]) : call<Source>("POST", "/sources/imap", b),
  syncSource: (id: string) => isMock ? gate(() => (mockScan.t0 = Date.now(), mockScan.running = true, mockScan.cancelled = false, wait({ jobId: "job1" }))) : call<{ jobId: string }>("POST", `/sources/${id}/sync`),
  /** Cancela el escaneo en curso: POST /scan/cancel (404 si el backend aún no lo tiene). */
  cancelScan: () => isMock ? (mockScan.running && (mockScan.cancelled = true), wait({ ok: true, state: mockScan.running ? "cancelled" : "idle" })) : call<{ ok: boolean; state: "cancelled" | "idle" }>("POST", "/scan/cancel"),   // idle = no había escaneo en curso (ya había terminado)
  /** Escaneo actual o último de Google (idle si no hay): permite retomar la barra tras recargar la página. */
  googleScan: () => isMock ? Promise.resolve<ScanJob>(mockScan.running ? mockScanStatusSync() : { state: "idle" }) : call<ScanJob>("GET", "/sources/google/scan"),
  scanStatus: (jobId: string) => isMock ? mockScanStatus() : call<ScanJob>("GET", `/jobs/${jobId}`),
  toggleSource: (id: string, active: boolean) => isMock ? wait({ ...M.sources.find((s) => s.id === id)!, active }) : call<Source>("PATCH", `/sources/${id}`, { active }),
  updateSource: (id: string, b: { active?: boolean; scanHour?: number; scanMinute?: number; scanTimes?: string[] }) => isMock ? gate(() => wait(Object.assign(M.sources.find((s) => s.id === id || s.type === id)!, b) as Source)) : call<Source>("PATCH", `/sources/${id}`, b),
  deleteSource: (id: string) => isMock ? wait(undefined) : call<void>("DELETE", `/sources/${id}`),
  telegramLink: () => isMock ? gate(() => wait({ url: "https://t.me/", groupUrl: "https://t.me/", code: "EJEMPLO" })) : call<{ url: string; code: string; groupUrl?: string }>("POST", "/sources/telegram/link"),
  googleBetaConnectUrl: () => isMock ? "#" : `${API_URL}/sources/google/connect`,
  // No detectadas (Gmail/Drive, solo Pro): archivos que el escaneo descartó. Si la ruta no existe o el plan no la incluye, la pantalla muestra la lista vacía.
  undetected: (): Promise<Undetected[]> => isMock ? wait(demoPlan() === "gratis" ? [] : mockState.undetected, 250) : call<unknown>("GET", "/undetected").then((r) => lista(r).map(normUndetected).filter((x) => x.id)),
  /** Una página de No detectadas (filtros en el servidor) con los recuentos por origen y motivo. */
  undetectedPage: (p: UndetectedQuery = {}): Promise<UndetectedPage> => isMock ? wait(mockUndetectedPage(p), 200)
    : call<any>("GET", "/undetected?" + qs({ limit: 50, ...p })).then((r) => ({ items: lista(r).map(normUndetected).filter((x) => x.id), total: Number(r?.total ?? 0), next: r?.next ?? undefined, bySource: r?.bySource ?? {}, byReason: Array.isArray(r?.byReason) ? r.byReason.map((x: any) => ({ code: String(x.code), reason: MOTIVO(String(x.reason ?? "")), n: Number(x.n) || 0 })) : [] })),  // eslint-disable-line @typescript-eslint/no-explicit-any
  /** Número de la pestaña «No detectadas» sin traer la lista. */
  undetectedCount: (): Promise<number> => isMock ? wait(demoPlan() === "gratis" ? 0 : mockState.undetected.length, 100) : call<{ total: number }>("GET", "/undetected/count").then((r) => Number(r?.total ?? 0)),
  /** Estado de «Restaurar» (va en segundo plano). */
  restoreStatus: (id: string): Promise<RestoreStatus> => isMock ? wait({ state: "done" as const, message_es: "Documento recuperado." }, 400) : call<RestoreStatus>("GET", `/undetected/${encodeURIComponent(id)}`),
  clearUndetected: () => isMock ? (mockState.undetected = [], wait({ ok: true, deleted: 0 }, 200)) : call<{ ok: boolean; deleted: number }>("DELETE", "/undetected"),
  reminders: (): Promise<Reminder[]> => isMock ? wait(mockState.reminders, 250) : call<unknown>("GET", "/reminders").then((r) => lista(r).map(normReminder).filter((x) => x.key && x.name)),
  dismissReminder: (key: string, b: { period: string; action: "have_it" | "ignore" | "none_this_period" }) => isMock ? (mockState.reminders = mockState.reminders.filter((x) => x.key !== key), wait({ ok: true }, 200)) : call<unknown>("POST", `/reminders/${encodeURIComponent(key)}/dismiss`, b),
  /** Responde al momento ({state: restoring}); el documento se lee en segundo plano: seguir con restoreStatus. */
  restoreUndetected: (id: string) => isMock ? (mockState.undetected = mockState.undetected.filter((x) => x.id !== id), wait<RestoreStatus & { ok: boolean }>({ ok: true, state: "restoring" }, 150)) : call<RestoreStatus & { ok: boolean }>("POST", `/undetected/${encodeURIComponent(id)}/restore`),
  deleteUndetected: (id: string) => isMock ? (mockState.undetected = mockState.undetected.filter((x) => x.id !== id), wait({ ok: true }, 120)) : call<unknown>("DELETE", `/undetected/${encodeURIComponent(id)}`),
  // Impuestos
  taxes: (p?: { year: number; q: number }) => isMock ? wait(M.taxes) : call<TaxModel[]>("GET", "/taxes" + (p ? "?" + qs(p) : "")),
  markFiled: (model: "303" | "130", year: number, q: number, filed: boolean) => isMock ? wait({ ...M.taxes.find((t) => t.model === model)!, filed }) : call<TaxModel>("POST", `/taxes/${model}/filed`, { year, q, filed }),
  model390: (year: number) => isMock ? gate(() => wait(M.model390)) : call<Model390>("GET", `/taxes/annual/390?${qs({ year })}`),
  model347: (year: number) => isMock ? gate(() => wait(M.model347)) : call<Model347>("GET", `/taxes/annual/347?${qs({ year })}`),
  /** Pro: trimestre en curso y el anterior si su plazo sigue abierto. */
  setAside: () => isMock ? gate(() => wait(mockState.setAside)) : call<SetAside>("GET", "/taxes/set-aside"),
  /** Pro: guarda lo apartado de ese trimestre (importe ≥ 0, 2 decimales). */
  saveSetAside: (b: { year: number; q: number; amount: number }) => isMock ? gate(() => {
    const q = mockState.setAside.quarters.find((x) => x.year === b.year && x.q === b.q);
    if (!q) return Promise.reject(new ApiError(400, "bad_quarter", "Ese trimestre no está abierto."));
    const amount = Math.round(b.amount * 100) / 100;
    if (!Number.isFinite(amount) || amount < 0 || amount > 1e9) return Promise.reject(new ApiError(400, "bad_amount", "El importe tiene que ser 0 o más."));
    q.setAside = amount;
    return wait(structuredClone(q), 200);
  }) : call<SetAsideQuarter>("PUT", "/taxes/set-aside", b),
  /** Pro: el plazo de presentación más cercano que sigue abierto. */
  deadlines: () => isMock ? gate(() => wait(M.deadlines)) : call<Deadlines>("GET", "/taxes/deadlines"),
  annualCsvUrl: (model: "390" | "347", year: number) => isMock ? "#" : `${API_URL}/taxes/annual/${model}?${qs({ year, format: "csv" })}`,
  exportUrl: (year: number, q: number, format: "csv" | "xlsx" | "zip" | "pdf") => isMock ? "#" : `${API_URL}/exports?${qs({ year, q, format })}`,
  /** Enlace de solo lectura para el gestor (30 días, revocable). */
  gestor: () => isMock ? wait(M.gestorLink()) : call<GestorLink>("GET", "/me/gestor"),
  gestorCreate: () => isMock ? wait(M.gestorCreate()) : call<GestorLink>("POST", "/me/gestor"),
  gestorRevoke: () => isMock ? (M.gestorRevoke(), Promise.resolve()) : call<void>("DELETE", "/me/gestor"),
  /** ZIP con los dos libros y los PDF, para enviarlo por correo. La cookie de sesión va en el enlace. */
  gestorZipUrl: (year: number, q: number) => isMock ? "#" : `${API_URL}/me/gestor/zip?${qs({ year, q })}`,
  /** Lo que ve quien abre el enlace. Sin sesión: un 401 no manda a entrar. */
  gestorPublic: (token: string, year?: number, q?: number) => isMock ? wait(M.gestorView) : call<GestorView>("GET", `/gestor/${encodeURIComponent(token)}?${qs({ year, q })}`, undefined, { public: true }),
  gestorBookUrl: (token: string, book: "emitidas" | "recibidas", year: number, q: number) => isMock ? "#" : `${API_URL}/gestor/${encodeURIComponent(token)}/libro?${qs({ book, year, q })}`,
  gestorPublicZipUrl: (token: string, year: number, q: number) => isMock ? "#" : `${API_URL}/gestor/${encodeURIComponent(token)}/zip?${qs({ year, q })}`,
  // Plan
  founderOffer: () => isMock ? wait(M.founderOffer) : call<FounderOffer>("GET", "/public/founder-offer"),
  /** Cancel at period end; 409 no_subscription */
  /** POST /billing/reactivate: deshace «Cancelar» mientras dura el periodo pagado. 409 no_subscription si ya terminó. */
  reactivateSubscription: () => isMock ? wait({ ok: true, renewsAt: new Date(Date.now() + 20 * 864e5).toISOString() as string | null }) : call<{ ok: true; renewsAt: string | null }>("POST", "/billing/reactivate"),
  cancelSubscription: () => isMock ? wait({ ok: true, endsAt: new Date(Date.now() + 20 * 864e5).toISOString() as string | null }) : call<{ ok: true; endsAt: string | null }>("POST", "/billing/cancel"),
  /** Switch the running subscription between monthly and yearly; 409 no_subscription */
  changePeriod: (p: "mes" | "año") => isMock ? wait({ ok: true }) : call<{ ok: true }>("POST", "/billing/change-plan", { period: p === "año" ? "year" : "month" }),
  billingPortal: () => isMock ? wait({ url: "#" }) : call<{ url: string }>("POST", "/billing/portal"),
  /** Pro prices for this account now (IVA incl.): founder 9/90 while plazas_restantes > 0, else 12/120. */
  precios: () => isMock ? wait<Precios>({ mes: 9, "año": 90, fundador: true, plazas_restantes: 99, normal_mes: 12, "normal_año": 120 }) : call<Precios>("GET", "/billing/precios"),
  discardPendingCheckout: () => isMock ? wait({ ok: true }) : call<{ ok: boolean }>("POST", "/billing/checkout-pendiente/descartar"),
  checkout: (plan: "pro", period: "mes" | "año") => isMock ? wait({ url: "#" }) : call<{ url: string }>("POST", "/billing/checkout", { plan, period }),
};
