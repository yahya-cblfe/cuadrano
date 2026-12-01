// DATOS DE EJEMPLO — todo este fichero es ficticio. Solo se usa con NEXT_PUBLIC_API_MODE=mock.
import type { Account, FounderOffer, GestorLink, GestorView, Invoice, Source, Summary, TaxModel, DeductibleHint } from "./types";
const Q = { year: 2026, q: 4 as const, deadline: "2027-01-30" };
const NOTA = "Estimación, confírmalo con tu gestor";
const ded = (level: NonNullable<DeductibleHint["level"]>, category: string, reason: string): DeductibleHint =>
  ({ level, label: level === "50" ? "50 %" : level === "no" ? "No deducible" : "Deducible", reason, category, override: false, rule: level, note: NOTA });
export const summary: Summary = { quarter: Q, today: "2026-10-22", setAside: 1284, vatDue: 862, irpfDue: 422, income: 6420, expenses: 1910, invoiceCount: 47, toReview: 3 };
export const invoices: Invoice[] = [
  { id: "i1", kind: "gasto", status: "por_revisar", issuer: "Viveros Martín S.L.", issuerNif: "B12345678", date: "2026-10-12", base: 120, vatRate: 21, vat: 25.2, irpf: 0, total: 145.2, category: "Plantas y material", source: "imap", receivedAt: "2026-10-14", reason: "No sabemos si es gasto deducible", deductible: { level: null, label: "", reason: "Sin una regla para este gasto.", category: "", override: false, rule: null, note: NOTA } },
  { id: "i2", kind: "gasto", status: "por_revisar", issuer: "Repsol Estación 4412", issuerNif: "A63852958", date: "2026-10-09", base: 40, vatRate: 21, vat: 8.4, irpf: 0, total: 48.4, category: "Combustible", source: "telegram", receivedAt: "2026-10-09", reason: "Ticket sin NIF del cliente", deductible: ded("50", "Combustible", "Uso mixto habitual: estimación al 50 %.") },
  { id: "i3", kind: "ingreso", status: "por_revisar", issuer: "Comunidad Prop. Av. del Puerto 22", issuerNif: "H98765432", date: "2026-10-03", base: 350, vatRate: 21, vat: 73.5, irpf: 52.5, total: 371, category: "Mantenimiento jardín", source: "imap", receivedAt: "2026-10-04", reason: "Posible duplicado" },
  { id: "i4", kind: "ingreso", status: "confirmada", issuer: "Hotel Las Arenas", issuerNif: "B46000001", date: "2026-10-01", base: 900, vatRate: 21, vat: 189, irpf: 0, total: 1089, category: "Mantenimiento jardín", source: "imap", receivedAt: "2026-10-01" },
  { id: "i5", kind: "gasto", status: "confirmada", issuer: "Movistar", issuerNif: "A82018474", date: "2026-10-01", base: 33.06, vatRate: 21, vat: 6.94, irpf: 0, total: 40, category: "Teléfono", source: "reenvio", receivedAt: "2026-10-02", deductible: ded("50", "Teléfono", "Línea de uso mixto: estimación al 50 %.") },
  { id: "i6", kind: "gasto", status: "confirmada", issuer: "Leroy Merlin", issuerNif: "A96493887", date: "2026-09-28", base: 210.5, vatRate: 21, vat: 44.21, irpf: 0, total: 254.71, category: "Herramientas", source: "subida", receivedAt: "2026-09-28", deductible: ded("deducible", "Material", "Material o herramienta para la actividad.") },
  { id: "i7", kind: "ingreso", status: "confirmada", issuer: "Ana Ferrer (particular)", issuerNif: "12345678Z", date: "2026-09-20", base: 180, vatRate: 21, vat: 37.8, irpf: 0, total: 217.8, category: "Poda", source: "imap", receivedAt: "2026-09-20" },
];
export const taxes: TaxModel[] = [
  { model: "303", quarter: Q, result: 862, filed: false, boxes: [
    { box: "01", label: "Base imponible 21 %", value: 5306 }, { box: "03", label: "Cuota devengada 21 %", value: 1114.26 },
    { box: "28", label: "Base IVA deducible", value: 1200 }, { box: "29", label: "Cuota deducible", value: 252.26 }, { box: "71", label: "Resultado", value: 862 } ] },
  { model: "130", quarter: Q, result: 422, filed: false, boxes: [
    { box: "01", label: "Ingresos computables", value: 6420 }, { box: "02", label: "Gastos fiscalmente deducibles", value: 1910 },
    { box: "03", label: "Rendimiento neto", value: 4510 }, { box: "04", label: "20 % del rendimiento", value: 902 }, { box: "19", label: "Resultado", value: 422 } ] },
];
export const sources: Source[] = [
  { id: "s1", type: "imap", label: "javier.soler@example.com", active: true, lastSync: "hace 2 h", detail: "Recibidos y Enviados", warning: "La misma cuenta de Gmail está en Google y en IMAP: se descarga dos veces. Los duplicados no se guardan." },
  { id: "s2", type: "reenvio", label: "Reenvío por correo", active: true, detail: "facturas+k7q2@cuadrano.com" },
  { id: "s3", type: "telegram", label: "Telegram", active: false },
  { id: "s4", type: "google", label: "javier.soler@example.com", active: true, lastSync: "hace 6 días", expiresAt: "2026-10-23", needsReconnect: true, warning: "La misma cuenta de Gmail está en Google y en IMAP: se descarga dos veces. Los duplicados no se guardan." },
];
export const account: Account = { name: "Javier Soler (ejemplo)", nif: "12345678Z", email: "javier.soler@example.com", vatRegime: "general", plan: "pro", forwardingAddress: "facturas+k7q2@cuadrano.com", founder: true, authProviders: ["password"],
  needsNif: false, fiscal: { nif: "12345678Z", nombre: "Javier Soler (ejemplo)", direccion: "Calle Mayor 12, 46001 Valencia", actividad: "Jardinería y paisajismo" },
  subscription: null, trial: { active: true, endsAt: new Date(Date.now() + 9 * 864e5).toISOString(), used: true } };
export const founderOffer: FounderOffer = { taken: 1, total: 100 };

let _gestor: GestorLink = { active: false, url: null, expires: null, created: null, revoked: false, expired: false, log: [] };
export const gestorLink = (): GestorLink => _gestor;
export function gestorCreate(): GestorLink {
  _gestor = { active: true, url: "https://app.cuadrano.com/gestor?t=demo", expires: new Date(Date.now() + 30 * 864e5).toISOString(),
    created: new Date().toISOString(), revoked: false, expired: false, log: [{ at: new Date().toISOString(), what: "Abrió el enlace", ip: "" }] };
  return _gestor;
}
export function gestorRevoke(): void { _gestor = { ..._gestor, active: false, url: null, revoked: true }; }
export const gestorView: GestorView = { business: "Javier Soler (ejemplo)", nif: "12345678Z", quarter: Q,
  models: taxes, books: { emitidas: 12, recibidas: 28 }, toReview: 3 };

/** Demo: pantalla Uso de Ajustes */
export const usageDetail: import("./types").UsageDetail = { plan: "gratis", limit: 10, used: 7, month: { total: 7, manual: 3, drive: 2, gmail: 1, telegram: 1, email: 0 }, all: { total: 52, manual: 15, drive: 14, gmail: 11, telegram: 7, email: 5 } };

/** Demo: archivos «No detectadas» (solo plan Pro; en Gratis la lista sale vacía) */
export const undetected: import("./types").Undetected[] = [
  { id: "u1", name: "Presupuesto_jardin_Av_Puerto_22.pdf", source: "gmail", date: "2026-10-21", reason: "Presupuesto", detail: "Es una oferta, aún sin facturar" },
  { id: "u2", name: "Resumen_pedido_Amazon_302-8841.pdf", source: "gmail", date: "2026-10-20", reason: "No es una factura", detail: "Confirmación de pedido, sin NIF" },
  { id: "u3", name: "IMG_20261018_091244.jpg", source: "drive", date: "2026-10-18", reason: "No es una factura", detail: "Foto de un jardín, sin texto de factura" },
  { id: "u4", name: "Factura_Movistar_oct-2026 (1).pdf", source: "gmail", date: "2026-10-16", reason: "Duplicada", detail: "Igual que «Movistar · 1 oct 2026»" },
  { id: "u5", name: "Plantilla_factura_en_blanco.pdf", source: "drive", date: "2026-10-14", reason: "Plantilla", detail: "Campos vacíos, sin importes" },
  { id: "u6", name: "Contrato_alquiler_furgoneta.pdf", source: "drive", date: "2026-10-09", reason: "No es una factura", detail: "Es un contrato" },
  { id: "u7", name: "Albaran_Viveros_Martin_4471.pdf", source: "gmail", date: "2026-10-07", reason: "No es una factura", detail: "Es un albarán, sin importes" },
  { id: "u8", name: "Scan_0034.pdf", source: "drive", date: "2026-10-02", reason: "Ilegible", detail: "No hemos podido leer el texto" },
  { id: "u9", name: "Factura_Hotel_Las_Arenas_oct.pdf", source: "drive", date: "2026-10-01", reason: "Duplicada", detail: "Igual que «Hotel Las Arenas · 1 oct 2026»" },
  { id: "u10", name: "Extracto_Visa_septiembre.pdf", source: "gmail", date: "2026-09-29", reason: "No es una factura", detail: "Extracto bancario" },
  { id: "u11", name: "Plantilla_presupuesto_2026.docx", source: "drive", date: "2026-09-22", reason: "Plantilla", detail: "Modelo para rellenar" },
  { id: "u12", name: "Newsletter_LeroyMerlin_octubre.pdf", source: "gmail", date: "2026-09-15", reason: "No es una factura", detail: "Publicidad" },
];


export const reminders: import("./types").Reminder[] = [
  { key: "jazztel", kind: "gasto", name: "Jazztel", nif: "A82009812", cadence: "mensual", period: "2026-10", expectedDate: "2026-10-03", lastDate: "2026-09-03", avgTotal: 39.9 },
  { key: "urbanizacion-los-pinos", kind: "ingreso", name: "Urbanización Los Pinos", nif: "H46123456", cadence: "mensual", period: "2026-10", expectedDate: "2026-10-18", lastDate: "2026-09-18", avgTotal: 363 },
  { key: "mapfre", kind: "gasto", name: "Seguros Mapfre (furgoneta)", nif: "A56156524", cadence: "trimestral", period: "2026-T4", expectedDate: "2026-10-04", lastDate: "2026-07-04", avgTotal: 153.12 },
];
export const model390: import("./types").Model390 = { model: "390", year: 2026, result: 1835.4, sum303: 1835.4,
  quarters: [{ q: 1, result: 612.3 }, { q: 2, result: 540.8 }, { q: 3, result: 682.3 }, { q: 4, result: 0 }],
  boxes: [{ box: "", label: "IVA devengado: base imponible al 21 %", value: 14820 }, { box: "", label: "IVA devengado: cuota al 21 %", value: 3112.2 },
    { box: "", label: "Total cuotas de IVA devengado", value: 3112.2 }, { box: "", label: "IVA deducible en operaciones interiores corrientes: base", value: 6080 },
    { box: "", label: "IVA deducible en operaciones interiores corrientes: cuota", value: 1276.8 }, { box: "", label: "Resultado del régimen general (devengado − deducible)", value: 1835.4 }] };
export const model347: import("./types").Model347 = { model: "347", year: 2026, threshold: 3005.06, sales: 4392, purchases: 3630, excludedWithholding: 2, excludedNoNif: 1,
  parties: [{ nif: "H46123456", name: "Urbanización Los Pinos", key: "B", total: 4392, quarters: [1089, 1089, 1089, 1125] },
    { nif: "B46000001", name: "Viveros Martín S.L.", key: "A", total: 3630, quarters: [0, 1210, 1210, 1210] }] };

/** Demo (hoy 22 oct 2026): el 3T ya cerró el 20 oct, así que solo queda el 4T. 400 € marcados de 1.284. */
export const setAside: import("./types").SetAside = { quarters: [
  { year: 2026, q: 4, deadline: "2027-01-30", m303: 862, m130: 422, total: 1284, setAside: 400, estimated: true, invoices: 47, toReview: 3 },
] };
/** Próximo plazo: 30 ene 2027 (4T), con 303, 130 y 390. 100 días desde el 22 oct 2026. */
export const deadlines: import("./types").Deadlines = { next: { date: "2027-01-30", year: 2026, q: 4, daysLeft: 100, models: [
  { model: "303", label: "Modelo 303 · IVA", status: "missing", amount: 862, missing: { toReview: 3, noNif: 0 } },
  { model: "130", label: "Modelo 130 · IRPF", status: "missing", amount: 422, missing: { toReview: 3, noNif: 0 } },
  { model: "390", label: "Modelo 390 · resumen anual de IVA", status: "missing", amount: 1835.4, missing: { toReview: 3, noNif: 1 } },
] } };

