export type Kind = "ingreso" | "gasto";
export type InvoiceStatus = "confirmada" | "por_revisar" | "descartada";
export type SourceType = "imap" | "reenvio" | "telegram" | "subida" | "google";
export interface Invoice {
  id: string; kind: Kind; status: InvoiceStatus; issuer: string; issuerNif: string;
  date: string; base: number; vatRate: number; vat: number; irpf: number; total: number;
  category: string; source: SourceType; receivedAt: string; reason?: string; fileUrl?: string; /** tipo y nombre puestos por tus correcciones */ autoRule?: boolean;
  /** Número de la factura (puede faltar en backends antiguos) */ number?: string;
  /** Solo en gastos: estimación de si es deducible. No cambia el 303 ni el 130. */ deductible?: DeductibleHint | null;
  /** Solo en GET /invoices/{id}: lo que se ve al abrirla (los NIF no salen en la lista) */ detail?: InvoiceDetail;
}
export interface InvoiceDetail { number: string; issuerName: string; issuerNif: string; recipientName: string; recipientNif: string;
  fileName: string; origin: string; addedAt: string | null; reviewed: boolean; confidence: number | null;
  vatLines: { rate: number; base: number; vat: number }[]; rectifies: string | null;
  /** Texto del propio documento (capa de texto del PDF o transcripción de la foto), el que usa la búsqueda */ text: string | null; textSource: string | null; }
/** Pista de si un gasto parece deducible. La pone una regla por categoría, no la IA. level null = sin regla. */
export interface DeductibleHint { level: "deducible" | "50" | "no" | null; label: string; reason: string; category: string; override: boolean; rule: "deducible" | "50" | "no" | null; note: string; }
export interface Quarter { year: number; q: 1 | 2 | 3 | 4; deadline: string; }
export interface Summary { quarter: Quarter; today: string; setAside: number; vatDue: number; irpfDue: number; income: number; expenses: number; invoiceCount: number; toReview: number; }
export interface TaxBox { box: string; label: string; value: number; }
export interface TaxModel { model: "303" | "130"; quarter: Quarter; result: number; boxes: TaxBox[]; filed: boolean; }
export interface Model390 { model: "390"; year: number; result: number; boxes: TaxBox[]; quarters: { q: number; result: number }[]; sum303: number; }
export interface Party347 { nif: string; name: string; key: "A" | "B"; total: number; quarters: number[]; }
export interface Model347 { model: "347"; year: number; threshold: number; parties: Party347[]; sales: number; purchases: number; excludedWithholding: number; excludedNoNif: number; }
export interface Source { id: string; type: SourceType; label: string; active: boolean; lastSync?: string; detail?: string;
  /** Google beta only: ISO date when the 7-day Google grant expires; needsReconnect when expired or < 24 h left */
  expiresAt?: string; needsReconnect?: boolean;
  /** Google (Pro): daily scan on/off and its hour (0-23, Europe/Madrid) */
  scanEnabled?: boolean; scanHour?: number; scanMinute?: number; /** varias horas al día, «HH:MM» (como mucho 4) */ scanTimes?: string[];
  /** Google: scanning switched off server-side (config.escaneo_google); sync answers 409 google_scan_off */
  scanPaused?: boolean; /** Plan Gratis: la fuente existe pero está bloqueada (Gmail/Drive/Telegram solo Pro) */ locked?: boolean;
  /** Misma cuenta en Google y en IMAP */ warning?: string; }
export interface Account { name: string; nif: string; email: string; vatRegime: "general" | "exento"; plan: "gratis" | "pro";
  /** Plan stored for the account before the trial (gratis/pro); lets a manually assigned Pro be told apart from a trial. Optional: older backends omit it */
  basePlan?: "gratis" | "pro";
  /** Gmail, Drive y Telegram: true para Pro (incluida la prueba y el Pro manual), false para Gratis. Opcional: si falta, se usa plan === "pro" */
  canUseSources?: boolean;
  forwardingAddress: string; founder: boolean; checkout_pendiente?: CheckoutPendiente | null;
  /** GET /me: true while the account has no NIF (the app asks for it before anything else) */
  needsNif?: boolean;
  fiscal?: Fiscal;
  /** Pro trial (one per NIF); while active, plan is "pro" without a subscription */
  trial?: { active: boolean; endsAt: string | null; used: boolean };
  /** NIF y nombre bloqueados hasta esta fecha (uno cada 30 días); null si se pueden cambiar */ fiscalLockedUntil?: string | null;
  /** Stripe subscription, null without one; missing on older backends */
  subscription?: Subscription | null; authProviders: ("password" | "google")[]; }
export interface Subscription { status: string; renewsAt?: string | null; cancelAtPeriodEnd?: boolean; endsAt?: string | null;
  /** Céntimos con IVA del próximo cobro (prueba o renovación). Ausente en backends antiguos. */ amountCents?: number | null; }
export interface Fiscal { nif: string; nombre: string; direccion: string; actividad: string; }
/** GET /jobs/{id} y GET /sources/google/scan (el escaneo actual o el último; idle si no hay): state, found, processed, total (puede ser null), started_at (ISO UTC), error. Los campos de progreso pueden faltar. */
/** Recuento de un escaneo (en vivo y el último): motivos de No detectadas con cuántos costaron IA. */
export interface ScanCounters { escaneados: number; facturas: number; no_detectadas: number; duplicadas: number; ya_procesadas: number; errores: number;
  motivos: Record<string, { motivo: string; n: number; con_ia: number }>; ia_llamadas: number; ia_coste: number; }
export interface ScanJob { counters?: ScanCounters | null; /** Fase del escaneo: buscando archivos (listing, downloading) o procesándolos (processing); ausente en backends antiguos. `found` = facturas nuevas guardadas, `files_found` = archivos encontrados hasta ahora */ phase?: "listing" | "downloading" | "processing" | null; files_found?: number | null; jobId?: string; finished_at?: string | null; state: "idle" | "queued" | "running" | "done" | "error" | "cancelled"; cancelled?: boolean; found?: number; processed?: number | null; total?: number | null; started_at?: string | null; error?: string | null; }
/** Facturas válidas y confirmadas por origen. */
export interface UsageCounts { total: number; manual: number; drive: number; gmail: number; telegram: number; email: number; }
/** GET /usage normalizado. Hoy el backend solo envía {usadas, limite, pct} (este mes, sin desglose); month/all/limits.mes son la propuesta. */
export interface UsageDetail { plan?: string; limit: number | null; used: number | null; month: UsageCounts | null; all: UsageCounts | null;
  /** «Volver a leer» hoy (Pro): tope diario propio, no cuenta en las facturas del mes */ rereads?: { today: number; limit: number } | null; }
export interface Usage { used: number; limit: number; }
export interface CheckoutPendiente { plan: "pro" | "founder"; period: "mes" | "año"; }
export interface Precios { mes: number; "año": number; fundador: boolean; plazas_restantes: number; normal_mes?: number; "normal_año"?: number; }
export interface FounderOffer { taken: number; total: number; }
export interface ApiErrorBody { error: { code: string; message_es: string } }
/** Archivo que el escaneo de Gmail/Drive descartó (GET /undetected). Todo salvo id y name es opcional: el backend puede omitirlo. */
export interface Undetected { id: string; name: string; source: string; date: string; reason: string; detail?: string;
  /** Código del motivo (sin_nif_titular, nif_distinto, plantilla…), para filtrar */ reasonCode?: string;
  /** false = no guardamos copia: no se puede restaurar */ hasFile?: boolean;
  /** Restaurar va en segundo plano: restoring mientras se lee; failed con restoreMessage si no se pudo */ restoreState?: "restoring" | "failed"; restoreMessage?: string; }
/** GET /undetected?limit: una página y los recuentos para filtros y pestañas. */
export interface UndetectedPage { items: Undetected[]; total: number; next?: string; bySource: Record<string, number>; byReason: { code: string; reason: string; n: number }[]; }
/** GET /invoices: una página (filtros, búsqueda y orden en el servidor) y cuántas cumplen los filtros. */
export interface InvoicePage { items: Invoice[]; next?: string; total?: number; }
/** GET /invoices/periods: trimestres con facturas. */
export interface Period { year: number; q: 1 | 2 | 3 | 4; n: number; }
export type InvoiceSort = "date_desc" | "date_asc" | "amount_desc" | "amount_asc" | "number_asc" | "number_desc";
/** Estado de «Restaurar» (GET /undetected/{id}). */
export interface RestoreStatus { state: "restoring" | "done" | "failed" | "none"; message_es?: string; invoiceId?: string | null; }
/** GET /reminders: factura recurrente que suele llegar y aún no está. kind es opcional (si falta, no se muestra la etiqueta). */
export interface Reminder { key: string; kind?: "ingreso" | "gasto"; name: string; nif: string; cadence: "mensual" | "trimestral" | "anual"; period: string; expectedDate: string; lastDate: string; avgTotal: number; }

export interface LearnedRule { id: string; nif: string; name: string; kind: "ingreso" | "gasto" | "no_detectada"; category: string; updatedAt: number; uses: number }
/** GET/POST /me/gestor: enlace de solo lectura para el gestor. url solo si sigue vivo. */
export interface GestorLink { active: boolean; url: string | null; expires: string | null; created: string | null; revoked?: boolean; expired?: boolean;
  log: { at: string; what: string; ip: string }[]; }
/** GET /gestor/{token}: lo que ve el gestor, sin cuenta. */
export interface GestorView { business: string; nif: string; quarter: Quarter; models: Pick<TaxModel, "model" | "result" | "filed" | "boxes">[];
  books: { emitidas: number; recibidas: number }; toReview: number; }

/** Aviso para el usuario (p. ej. tras un escaneo con facturas nuevas): se ve en la app hasta que lo cierra. */
export interface Notice { id: string; createdAt: number; kind: string; title: string; text: string; link: string; counts?: { ingreso: number; gasto: number; revisar: number } | null }

/** GET /taxes/set-aside: un trimestre a apartar (IVA 303 + IRPF 130). */
export interface SetAsideQuarter {
  year: number; q: 1 | 2 | 3 | 4; deadline: string;
  m303: number; m130: number; total: number; setAside: number;
  estimated: boolean; invoices: number; toReview: number;
}
export interface SetAside { quarters: SetAsideQuarter[] }
/** Un modelo dentro del próximo plazo (GET /taxes/deadlines). */
export interface DeadlineModel {
  model: "303" | "130" | "390" | "347"; label: string; status: "ready" | "missing"; amount: number;
  missing: { toReview: number; noNif: number };
}
/** q es null cuando el próximo plazo es solo el 347. */
export interface Deadline { date: string; year: number; q: 1 | 2 | 3 | 4 | null; daysLeft: number; models: DeadlineModel[] }
export interface Deadlines { next: Deadline | null }

