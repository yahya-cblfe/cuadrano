"use client";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { Shell } from "@/components/Shell";
import { api, ApiError, isMock } from "@/lib/api";
import { goCheckout, normalPrice, type Period } from "@/lib/checkout";
import { useLoad } from "@/lib/useLoad";
import { ErrorBox, Loading } from "@/components/State";
import { fuente, fecha } from "@/components/fmt";
import { Confirm, Switch } from "@/components/ui";
import { Drawer } from "@/components/Drawer";
import { avisosActivos, setAvisosActivos } from "@/lib/avisos";
import { SharedLoadNote } from "@/components/SharedLoadNote";
import { HoraMinutos } from "@/components/HoraMinutos";
import { TuGestor } from "@/components/TuGestor";
import { isNifError, NIF_ERROR, nifTakenMsg, nifValido, normNif } from "@/lib/nif";
import type { Account, ScanCounters, ScanJob, Source, UsageCounts } from "@/lib/types";
/** Ajustes en 5 pestañas: se ve una cada vez. Los enlaces de antes (#datos, #uso, #apariencia…) abren su pestaña. */
const TABS: [string, string, string][] = [["fuentes", "Fuentes", "De dónde llegan tus facturas."], ["negocio", "Tu negocio", "Tus datos fiscales, el enlace para tu gestor y lo que hemos aprendido de tus cambios."],
  ["plan", "Plan y uso", "Tu plan y cuántas facturas llevas."], ["preferencias", "Preferencias", "Avisos y apariencia."], ["cuenta", "Cuenta", "Sesión, tus datos y borrar la cuenta."]];
const DE_HASH: Record<string, string> = { fuentes: "fuentes", negocio: "negocio", datos: "negocio", correcciones: "negocio", gestor: "negocio", plan: "plan", uso: "plan",
  preferencias: "preferencias", avisos: "preferencias", apariencia: "preferencias", cuenta: "cuenta" };
/** Recuento del escaneo: en vivo junto a la barra y como resumen al acabar (y el del último escaneo al volver). */
const TIPO_REGLA: Record<string, string> = { ingreso: "Ingreso", gasto: "Gasto", no_detectada: "A Descartadas" };
/** Lo aprendido de tus correcciones (por NIF o nombre de la otra parte), con «Quitar». Solo de esta cuenta. */
function Correcciones() {
  const r = useLoad(() => api.rules());
  const [err, setErr] = useState("");
  const quitar = async (id: string) => { setErr(""); try { await api.deleteRule(id); r.setData((d) => d ? { items: d.items.filter((x) => x.id !== id) } : d); } catch (e) { setErr((e as Error).message || "No se ha podido quitar."); } };
  if (r.loading) return <Loading rows={2} />;
  if (r.error) return <ErrorBox message={r.error} onRetry={r.reload} />;
  const items = r.data?.items ?? [];
  return (<>{!items.length ? <p className="muted small">Aún no hay correcciones. Lo que corrijas se aplicará a las siguientes facturas de esa empresa.</p>
    : <ul className="list">{items.map((x) => (<li key={x.id}><div><div>{x.name || x.nif}</div><div className="muted small">{TIPO_REGLA[x.kind] ?? x.kind}{x.nif && x.name ? ` · ${x.nif}` : ""}{x.uses ? ` · usada ${x.uses} ${x.uses === 1 ? "vez" : "veces"}` : ""}</div></div>
      <button className="btn sm ghost" onClick={() => quitar(x.id)}>Quitar</button></li>))}</ul>}
    {err && <p className="err small" role="alert">{err}</p>}</>);
}

/** Resultado de un escaneo: barra con el reparto, cifras grandes y los motivos de lo que no entró (sin costes ni detalles de IA). */
function ScanCountersView({ c, final }: { c: ScanCounters; final?: boolean }) {
  const mot = Object.values(c.motivos ?? {}).sort((a, b) => b.n - a.n);
  const ya = (c.ya_procesadas || 0) + (c.duplicadas || 0);
  const partes: [string, number, string][] = [["sc-f", c.facturas, "Facturas nuevas"], ["sc-n", c.no_detectadas, c.no_detectadas === 1 ? "No era tuya o no era factura" : "No eran tuyas o no eran facturas"],
    ["sc-y", ya, "Ya las tenías"], ["sc-e", c.errores, "Con error"]];
  const total = Math.max(1, partes.reduce((a, [, n]) => a + (n || 0), 0));
  return (<div className="scan" aria-live={final ? undefined : "polite"}>
    <div className="scanbar" aria-hidden="true">{partes.filter(([, n]) => n > 0).map(([k, n]) => <span key={k} className={k} style={{ width: `${(100 * n) / total}%` }} />)}</div>
    <div className="scantiles">{partes.filter(([k, n]) => n > 0 || k === "sc-f").map(([k, n, l]) => (
      <div key={k} className={"scantile " + k}><b>{nEs(n || 0)}</b><span>{l}</span></div>))}</div>
    <p className="muted tiny" style={{ margin: "6px 0 0" }}>{nEs(c.escaneados)} {c.escaneados === 1 ? "archivo revisado" : "archivos revisados"}</p>
    {final && mot.length > 0 && <div className="chips" aria-label="Motivos">{mot.map((m) => <span key={m.motivo} className="chip">{m.motivo.replace(/\.$/, "")} · {nEs(m.n)}</span>)}</div>}
  </div>);
}
/** Siguiente hora libre al añadir otra: 12 h después de la última (o la primera libre de 3 en 3 h). */
const otraHora = (horas: string[]) => { for (let d = 12; d < 24; d += 3) { const h = (parseInt(horas[horas.length - 1] || "07", 10) + d) % 24, t = `${String(h).padStart(2, "0")}:00`; if (!horas.includes(t)) return t; } return "12:00"; };
const PRESETS = {
  gmail: { label: "Gmail", host: "imap.gmail.com", steps: [] as string[] },
  yahoo: { label: "Yahoo", host: "imap.mail.yahoo.com", steps: ["En Yahoo: Información de la cuenta → Seguridad de la cuenta → Generar contraseña de aplicación.", "Nombre de la aplicación: Cuadrano. Copia la contraseña.", "Pégala aquí y pulsa Conectar. La probamos antes de guardarla."] },
  otro: { label: "Otro", host: "", steps: ["Pide a tu proveedor el servidor IMAP (suele ser imap.tudominio.com, puerto 993 con SSL).", "Usa tu correo y una contraseña de aplicación si tu proveedor la ofrece.", "Pulsa Conectar. La probamos antes de guardarla."] },
} as const;
type Prov = keyof typeof PRESETS;
type ScanProgressData = { processed: number | null; total: number | null; startedAt: number; at: number; phase?: ScanJob["phase"]; filesFound?: number | null; counters?: ScanCounters | null };
/** started_at (ISO UTC) del trabajo; si falta, no es válido o queda en el futuro (reloj distinto), cuenta desde que pulsó el botón. */
function serverStart(iso: ScanJob["started_at"], fallback: number): number {
  if (!iso) return fallback;
  const t = Date.parse(/(Z|[+-]\d\d:?\d\d)$/.test(iso) ? iso : iso + "Z");
  return Number.isFinite(t) && t <= Date.now() && Date.now() - t < 36e5 ? t : fallback;
}
/** Barra del escaneo: «N de M archivos», porcentaje y tiempo restante (con >= 2 archivos procesados); indeterminada sin total. */
function ScanProgress({ job, cancelling, onCancel }: { job: ScanProgressData | null; cancelling: boolean; onCancel: () => void }) {
  const p = job?.processed ?? 0, total = job?.total ?? null, known = total !== null && total > 0;
  const pct = known ? Math.min(100, Math.round((100 * p) / total!)) : 0;
  let txt = "Calculando…";
  const searching = !known && (job?.phase === "listing" || job?.phase === "downloading"), ff = job?.filesFound;   // total sigue null hasta acabar de listar; files_found va subiendo
  if ((job?.phase as string | undefined) === "queued") txt = "En cola: hay otros escaneos en marcha, empieza en un momento.";
  else if (searching) txt = ff && ff > 0 ? `Buscando archivos… (${ff} ${ff === 1 ? "encontrado" : "encontrados"})` : "Buscando archivos…";
  else if (p >= 2) {
    if (!known) txt = `${p} archivos procesados`;
    else {
      const left = Math.max(0, total! - p), secs = left * (((job!.at - job!.startedAt) / 1000) / p);
      txt = `${p} de ${total} archivos · ${pct} %${left === 0 ? " · Terminando…" : secs < 60 ? ` · Quedan unos ${Math.max(1, Math.round(secs))} s` : ` · Quedan unos ${Math.ceil(secs / 60)} min`}`;
    }
  }
  return (<div style={{ marginTop: 8, display: "flex", gap: 12, alignItems: "flex-start" }}>
    <div style={{ flex: 1, minWidth: 0 }}>
      <div className={"prog" + (known ? "" : " ind")} role="progressbar" aria-label="Progreso del escaneo" aria-valuemin={0} aria-valuemax={100} aria-valuenow={known ? pct : undefined}><i style={known ? { width: pct + "%" } : undefined} /></div>
      <p className="muted small" role="status" style={{ margin: "6px 0 0" }}>{cancelling ? "Cancelando…" : txt}</p>
      {job?.counters && job.counters.escaneados > 0 && <ScanCountersView c={job.counters} />}
    </div>
    <button className="btn sm ghost" style={{ marginTop: -8 }} disabled={cancelling} onClick={onCancel}>{cancelling ? "Cancelando…" : "Cancelar escaneo"}</button>
  </div>);
}
const USO_FUENTES: [keyof UsageCounts, string][] = [["manual", "Subida manual"], ["drive", "Drive"], ["gmail", "Gmail"], ["telegram", "Telegram"], ["email", "Correo (reenvío e IMAP)"]];
const nEs = (n: number) => n.toLocaleString("es-ES");
/** «23 oct, 14:13» (hora de Madrid) a partir de un ISO del servidor; si no se entiende, tal cual. */
const fechaHora = (iso: string) => { const d = new Date(iso); return isNaN(d.getTime()) ? iso : d.toLocaleString("es-ES", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", timeZone: "Europe/Madrid" }); };
const ESCRIBENOS = "Escríbenos y te añadimos.";
/** Mensaje para ?error= de la vuelta de Google (Gmail/Drive). El backend envía plan_required (se trata como oferta de Pro), not_founder, no_slot, access_denied, scan_off, state_expired o google (genérico). */
function googleErrMsg(code: string, detail?: string | null): { title: string; text: string } {
  if (code === "access_denied" || code === "google_access_denied" || code === "unverified" || code === "not_test_user" || code === "org_internal")
    return { title: "Google no ha permitido la conexión.", text: "Mientras la app está en pruebas, solo pueden conectarse las cuentas autorizadas. " + ESCRIBENOS };
  if (code === "plan_required") return { title: "Gmail y Drive son del plan Pro.", text: "Mejora a Pro para conectar Google." };
  if (code === "not_founder") return { title: "No se ha podido conectar con Google.", text: "Tu cuenta todavía no puede conectar Google. Escríbenos y te damos acceso." };
  if (code === "scan_off") return { title: "No se ha podido conectar con Google.", text: "El escaneo de Google está desactivado. Actívalo y vuelve a conectar." };
  if (code === "state_expired") return { title: "No se ha podido conectar con Google.", text: "La conexión ha caducado. Vuelve a intentarlo." };
  if (code === "no_slot") return { title: "No se ha podido conectar con Google.", text: "Ahora mismo no quedan plazas para conectar Google. Escríbenos y te avisamos." };
  if (code === "google" || code.startsWith("google"))
    return { title: "No se ha podido conectar con Google.", text: "Vuelve a intentarlo." };
  return { title: "No hemos podido completar la conexión.", text: detail || "Vuelve a intentarlo en unos minutos. Si sigue fallando, escríbenos." };
}
const canUseOf = (a?: Account | null) => (a ? (a.canUseSources ?? a.plan === "pro") : true);   // /me.canUseSources; sin él (backend antiguo) vale el plan; la prueba Pro cuenta como Pro
const isPlanReq = (e: unknown) => e instanceof ApiError && e.code === "plan_required";   // 402/403 {error:{code:"plan_required"}}
const LockIcon = () => <svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true"><rect x="5" y="11" width="14" height="9" rx="2" /><path d="M8 11V8a4 4 0 0 1 8 0v3" /></svg>;
const ICONOS: Record<string, React.ReactNode> = {
  google: <path d="M20.5 12.2c0-.6-.1-1.2-.2-1.7H12v3.3h4.8a4.1 4.1 0 0 1-1.8 2.7v2.2h2.9c1.7-1.6 2.6-3.9 2.6-6.5zM12 21c2.4 0 4.5-.8 5.9-2.2L15 16.5c-.8.5-1.8.9-3 .9-2.3 0-4.3-1.6-5-3.7H4v2.3A9 9 0 0 0 12 21zM7 13.7a5.4 5.4 0 0 1 0-3.4V8H4a9 9 0 0 0 0 8l3-2.3zM12 6.6c1.3 0 2.5.5 3.4 1.3l2.6-2.6A9 9 0 0 0 4 8l3 2.3c.7-2.1 2.7-3.7 5-3.7z" />,
  mail: <><rect x="3" y="5" width="18" height="14" rx="2" /><path d="m3.5 6.5 8.5 7 8.5-7" /></>,
  fwd: <><path d="M14 5l6 6-6 6" /><path d="M20 11H9a5 5 0 0 0-5 5v3" /></>,
  tg: <path d="M21 4 3 11l6 2 2 6 3-4 5 4 2-15zM9 13l9-6" />,
  up: <><path d="M12 16V4M7 9l5-5 5 5" /><path d="M4 16v3a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-3" /></>,
};
function SrcHead({ icon, title, desc, on, st, pro }: { icon: string; title: string; desc: string; on: boolean; st?: string; pro?: boolean }) {
  return (<div className="sh">
    <span className="sico" aria-hidden="true"><svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">{ICONOS[icon]}</svg></span>
    <div className="stt"><h3>{title}{pro && <span className="tag">Pro</span>}</h3><p className="d1">{desc}</p></div>
    <span className={"pill" + (on ? " ok" : st ? " warn" : "")}><i aria-hidden="true" />{st ?? (on ? "Conectado" : "No conectado")}</span>
  </div>);
}
export default function Ajustes() {
  const me = useLoad(() => api.me());
  const src = useLoad(() => api.sources());
  const offer = useLoad(() => api.founderOffer());
  const precios = useLoad(() => api.precios());
  const uso = useLoad(() => api.usageDetail().catch((e) => { if (e instanceof ApiError && (e.status === 404 || e.status === 405)) return "na" as const; throw e; }));
  const pr = precios.data; const fund = !!pr && pr.fundador && pr.plazas_restantes > 0;
  const priceTxt = (p: Period) => pr ? <>{fund && <s className="muted">{normalPrice(pr, p)} €</s>} {pr[p]} €/{p}</> : <>{normalPrice(pr, p)} €/{p}</>;
  const [theme, setTheme] = useState("auto");
  const [period, setPeriod] = useState<Period>("mes");
  const [pay, setPay] = useState<"" | "busy" | "error">("");
  const [planErr, setPlanErr] = useState({ google: false, telegram: false });   // el backend ha respondido plan_required
  const [tgErr, setTgErr] = useState("");
  const upgrade = () => { setPay("busy"); goCheckout(period).then((went) => { if (!went) setPay(""); }).catch(() => setPay("error")); };
  const [prov, setProv] = useState<Prov>("gmail");
  const [scanId, setScanId] = useState("google");   // fuente del escaneo en curso (uno a la vez por cuenta)
  const [drawer, setDrawer] = useState("");   // «Cómo conectar» abierto: google | imap | reenvio | telegram | subida
  const [disc, setDisc] = useState<{ id: string; type: string; label: string } | null>(null);   // confirmar «Desconectar»
  const [discBusy, setDiscBusy] = useState(false);
  const [discErr, setDiscErr] = useState("");
  const [imapOk, setImapOk] = useState(false);   // casilla «Entiendo que esta contraseña…»
  const [msDomain, setMsDomain] = useState(false);   // Outlook/Hotmail/Live: mejor reenvío
  const [imap, setImap] = useState({ user: "", host: "imap.gmail.com", password: "" });
  const [test, setTest] = useState<{ state: "idle" | "busy" | "ok" | "err"; msg?: string }>({ state: "idle" });
  const [copied, setCopied] = useState(false);
  const [gScan, setGScan] = useState<{ busy: boolean; msg: string; err: boolean }>({ busy: false, msg: "", err: false });
  const alive = useRef(true);   // el sondeo del escaneo se para al salir de la página
  useEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);
  const [gJob, setGJob] = useState<ScanProgressData | null>(null);
  const [ultimo, setUltimo] = useState<{ c: ScanCounters; at: string | null } | null>(null);   // resumen del último escaneo (queda guardado en el servidor)
  const guardaUltimo = (j: ScanJob) => { if (j.counters) setUltimo({ c: j.counters, at: j.finished_at ?? null }); };
  const refreshSrc = () => api.sources().then((l) => src.setData(l)).catch(() => {});   // refresco silencioso: sin esqueleto de carga
  const refrescar = () => { refreshSrc(); window.dispatchEvent(new Event("cuadrano:refresh")); };   // fuentes + contadores/facturas (Shell y pantallas escuchan el evento)
  const guardadas = (n: number) => (n === 1 ? "Se guardó 1 factura" : `Se guardaron ${n} facturas`);   // n = facturas nuevas insertadas (job.found)
  const msgCancelado = (j: ScanJob) => (typeof j.found !== "number" ? "Escaneo cancelado." : j.found > 0 ? `Escaneo cancelado. ${guardadas(j.found)}.` : "Escaneo cancelado. No se guardó ninguna factura.");
  // resume = false: POST /sources/google/sync y luego GET /jobs/{id}; resume = true (página recargada con un escaneo en curso): GET /sources/google/scan. Sondeo cada 1,5 s (~4 min)
  const runScan = async (resume: boolean, id = "google") => {   // id: "google" o "imap" (POST /sources/{id}/sync; Gratis: 429 scan_limit)
    setScanId(id); setGScan({ busy: true, msg: "", err: false }); setGJob(null);
    const quien = id === "google" ? "Google" : "tu correo";
    const t0 = Date.now();
    try {
      let lost = false;
      let getStatus: () => Promise<ScanJob | null> = resume ? () => api.googleScan() : await api.syncSource(id).then(({ jobId }) => () => api.scanStatus(jobId));
      for (let i = 0; i < 160; i++) {
        if (!alive.current) return;
        let j;
        try { j = await getStatus(); }
        catch (e) {
          if (e instanceof ApiError && e.status === 404 && !resume && !lost) {   // /jobs/{id} 404: el trabajo ya no existe (despliegue o caducado). Se comprueba el estado de la cuenta; sin barra obsoleta
            lost = true;
            const g = await api.googleScan().catch(() => null);
            if (g && (g.state === "running" || g.state === "queued")) { getStatus = () => api.googleScan(); continue; }
            if (!alive.current) return;
            setGJob(null); setGScan({ busy: false, msg: "No encontramos el escaneo (el servidor se ha reiniciado). Si no ves tus facturas, lánzalo de nuevo.", err: false }); refreshSrc(); return;
          }
          if (e instanceof ApiError && e.status === 404) break;
          throw e;
        }
        if (!alive.current) return;
        if (!j || j.state === "idle") { setGJob(null); setGScan({ busy: false, msg: "", err: false }); return; }   // nada en curso: sin barra ni mensaje
        if (j.state === "cancelled" || (j.state === "done" && j.cancelled)) { setGJob(null); guardaUltimo(j); setGScan({ busy: false, msg: msgCancelado(j), err: false }); refrescar(); return; }
        if (j.state === "done") { setGJob(null); guardaUltimo(j); setGScan({ busy: false, msg: typeof j.found === "number" ? (j.found ? `Escaneo terminado: ${j.found} ${j.found === 1 ? "factura nueva" : "facturas nuevas"}.` : "Escaneo terminado: no hay facturas nuevas.") : "Escaneo terminado.", err: false }); refrescar(); return; }
        if (j.state === "error") {   // error: timeout | interrupted | stalled | nombre de la excepción
          setGJob(null); guardaUltimo(j); refrescar();
          const extra = typeof j.found === "number" && j.found > 0 ? ` ${guardadas(j.found)}.` : "";   // solo si ya se guardó algo
          setGScan({ busy: false, err: true, msg: (j.error === "timeout" ? "El escaneo ha tardado demasiado y se ha parado. Lo ya leído se conserva; vuelve a lanzarlo." : j.error === "interrupted" || j.error === "stalled" ? "El escaneo se ha interrumpido. Lo ya leído se conserva; vuelve a lanzarlo." : `No hemos podido escanear ${quien}. Inténtalo de nuevo en unos minutos.`) + extra });
          return;
        }
        setGJob({ processed: typeof j.processed === "number" ? j.processed : null, total: typeof j.total === "number" ? j.total : null, startedAt: serverStart(j.started_at, t0), at: Date.now(), phase: j.phase ?? null, filesFound: typeof j.files_found === "number" ? j.files_found : null, counters: j.counters ?? null });
        await new Promise((r) => setTimeout(r, 1500));
      }
      setGJob(null); setGScan({ busy: false, msg: "Sigue escaneando en segundo plano. Las facturas aparecerán en tu bandeja.", err: false }); refrescar();
    } catch (e) {
      if (!alive.current) return;
      setGJob(null);
      if (isPlanReq(e)) { setPlanErr((p) => ({ ...p, google: true })); setGScan({ busy: false, msg: "", err: false }); return; }
      const x = e instanceof ApiError ? e : null;
      setGScan({ busy: false, err: true, msg: x?.code === "nif_required" ? "Añade tu NIF en Ajustes para escanear."
        : x?.code === "google_scan_off" ? "Activa el escaneo de Google para escanear."
        : x && x.status >= 400 && x.status < 500 && x.message ? x.message : `No hemos podido escanear ${quien}. Inténtalo de nuevo en unos minutos.` });
    }
  };
  const scanGoogle = () => runScan(false, "google");
  const [gCancel, setGCancel] = useState(false);
  useEffect(() => { if (!gScan.busy) setGCancel(false); }, [gScan.busy]);
  const cancelScan = async () => {   // POST /scan/cancel; el sondeo avisa de «cancelled» (o «done» con cancelled) y entonces se muestra «Escaneo cancelado»
    setGCancel(true);
    try { const r = await api.cancelScan(); if (r?.state === "idle") setGCancel(false); }   // idle: el escaneo ya había terminado; no es un error, el sondeo mostrará el resultado
    catch (e) {
      setGCancel(false);
      const x = e instanceof ApiError ? e : null;
      setGScan((g) => ({ ...g, err: true, msg: x && (x.status === 404 || x.status === 405) ? "Cancelar el escaneo todavía no está disponible." : "No hemos podido cancelar el escaneo. Inténtalo de nuevo." }));
    }
  };
  useEffect(() => { api.googleScan().then((j) => {
    if (!alive.current) return;
    if (j.state === "running" || j.state === "queued") { runScan(true); return; }
    guardaUltimo(j);   // el resumen del último escaneo, aunque fuera hace días
    // Recarga justo después de cancelar: el estado final sigue en el servidor. Solo se muestra si terminó hace poco (no dejar un aviso antiguo para siempre).
    const fin = j.finished_at ? new Date(j.finished_at).getTime() : NaN;
    if ((j.state === "cancelled" || (j.state === "done" && j.cancelled)) && Number.isFinite(fin) && Date.now() - fin < 10 * 60e3) { setGScan({ busy: false, msg: msgCancelado(j), err: false }); refrescar(); }
  }).catch(() => {}); }, []);   // eslint-disable-line react-hooks/exhaustive-deps
  // Datos fiscales (editable)
  const [fis, setFis] = useState({ name: "", nif: "", address: "", activity: "" });
  const [fisState, setFis2] = useState<{ busy: boolean; ok: boolean; err: string; nifErr: boolean; taken?: string }>({ busy: false, ok: false, err: "", nifErr: false });
  useEffect(() => { if (me.data) setFis({ name: me.data.fiscal?.nombre || me.data.name, nif: me.data.fiscal?.nif || me.data.nif, address: me.data.fiscal?.direccion ?? "", activity: me.data.fiscal?.actividad ?? "" }); }, [me.data]);
  const fisNifBad = fis.nif.trim() !== "" && !nifValido(fis.nif);
  // NIF y nombre de una cuenta que ya tiene NIF: no se editan por descuido. «Cambiar NIF o nombre» → código al correo → confirmar.
  const tieneNif = !!me.data?.nif;
  const [idEdit, setIdEdit] = useState(false);   // editando NIF/nombre
  const [cod, setCod] = useState<{ sent?: { to: string; affects: number; stub?: boolean }; code: string; busy: boolean; err: string; done?: string }>({ code: "", busy: false, err: "" });
  const bloqueoHasta = me.data?.fiscalLockedUntil ? new Date(me.data.fiscalLockedUntil) : null;
  const idCambio = () => { const a = me.data; if (!a) return {}; const o: { nif?: string; nombre?: string } = {};
    if (normNif(fis.nif) !== normNif(a.fiscal?.nif || a.nif)) o.nif = normNif(fis.nif);
    if (fis.name.trim() !== (a.fiscal?.nombre || a.name).trim()) o.nombre = fis.name.trim(); return o; };
  const errFiscal = (e: unknown) => { const t = nifTakenMsg(e); setFis2((x) => ({ ...x, busy: false, ok: false, nifErr: isNifError(e), taken: t, err: "" })); return isNifError(e) || t ? "" : (e as Error).message; };
  const pedirCodigo = async () => {
    const c = idCambio();
    if (!c.nif && !c.nombre) return setCod((x) => ({ ...x, err: "No has cambiado el NIF ni el nombre." }));
    if (c.nombre !== undefined && !c.nombre) return setCod((x) => ({ ...x, err: "El nombre no puede estar vacío." }));
    if (c.nif && !nifValido(fis.nif)) return setFis2((x) => ({ ...x, nifErr: true }));
    setCod({ code: "", busy: true, err: "" });
    try { const r = await api.requestFiscalCode(c); setCod({ code: "", busy: false, err: "", sent: { to: r.to, affects: r.affects, stub: r.stub } }); }
    catch (e) { setCod({ code: "", busy: false, err: errFiscal(e) }); }
  };
  const confirmarCambio = async () => {
    if (!/^\d{6}$/.test(cod.code.trim())) return setCod((x) => ({ ...x, err: "Escribe los 6 dígitos del código." }));
    setCod((x) => ({ ...x, busy: true, err: "" }));
    try {
      const a = await api.updateFiscal({ ...idCambio(), code: cod.code.trim() });
      me.setData((m) => (m ? { ...m, ...a } : a)); me.reload(); setIdEdit(false);
      const n = (a as { reclassified?: number }).reclassified ?? 0;
      setCod({ code: "", busy: false, err: "", done: n > 0 ? `Datos cambiados. Hemos reclasificado ${n} ${n === 1 ? "factura" : "facturas"} con el NIF nuevo: revisa las que han quedado por revisar.` : "Datos cambiados." });
    } catch (e) { const code = (e as { code?: string }).code; setCod((x) => ({ ...x, busy: false, code: code === "code_invalid" ? "" : x.code, err: errFiscal(e) })); }
  };
  const cancelarId = () => { setIdEdit(false); setCod({ code: "", busy: false, err: "" }); setFis2((x) => ({ ...x, nifErr: false, taken: "" }));
    if (me.data) setFis((f) => ({ ...f, name: me.data!.fiscal?.nombre || me.data!.name, nif: me.data!.fiscal?.nif || me.data!.nif })); };
  const guardarFis = async () => {   // sin NIF todavía (alta): NIF y nombre libres; con NIF: solo dirección y actividad
    if (!tieneNif) {
      if (!fis.name.trim()) return setFis2((x) => ({ ...x, err: "El nombre no puede estar vacío.", ok: false }));
      if (!nifValido(fis.nif)) return setFis2((x) => ({ ...x, nifErr: true, ok: false }));
    }
    setFis2({ busy: true, ok: false, err: "", nifErr: false });
    try { const a = await api.updateFiscal(tieneNif ? { direccion: fis.address.trim(), actividad: fis.activity.trim() } : { nombre: fis.name.trim(), nif: normNif(fis.nif), direccion: fis.address.trim(), actividad: fis.activity.trim() });
      me.setData((m) => (m ? { ...m, ...a } : a)); setFis2({ busy: false, ok: true, err: "", nifErr: false });
      if (!tieneNif) me.reload();   // a first NIF starts the Pro trial: refetch /me so it shows
    }
    catch (e) { const t = nifTakenMsg(e); setFis2({ busy: false, ok: false, nifErr: isNifError(e), taken: t, err: isNifError(e) || t ? "" : (e as Error).message }); }
  };
  // Suscripción
  const [subBusy, setSubBusy] = useState<"" | "portal" | "cancel" | "reactivar">(""); const [reactivada, setReactivada] = useState(false); const [subErr, setSubErr] = useState(""); const [askCancel, setAskCancel] = useState(false);
  const portal = async () => { setSubBusy("portal"); setSubErr(""); try { const { url } = await api.billingPortal(); if (url && url !== "#") location.href = url; else setSubBusy(""); } catch (e) { setSubErr((e as Error).message); setSubBusy(""); } };
  const [endsAt, setEndsAt] = useState<string | null | undefined>(undefined);   // set after cancelling (Pro until then)
  const reactivar = async () => {   // deshace «Cancelar» mientras dura lo pagado: Pro sigue y se renueva
    setSubBusy("reactivar"); setSubErr("");
    try { await api.reactivateSubscription(); setEndsAt(undefined); setReactivada(true); me.reload(); }
    catch (e) { setSubErr((e as Error).message); } finally { setSubBusy(""); }
  };
  const cancelar = async () => { setSubBusy("cancel"); setSubErr(""); try { const r = await api.cancelSubscription(); setEndsAt(r.endsAt); setAskCancel(false); } catch (e) { setSubErr((e as Error).message); setAskCancel(false); } finally { setSubBusy(""); } };
  const [chg, setChg] = useState<"" | "busy" | "ok">("");
  const cambiarPeriodo = async (p: Period) => { setChg("busy"); setSubErr(""); try { await api.changePeriod(p); setChg("ok"); } catch (e) { setSubErr((e as Error).message); setChg(""); } };
  const [gSave, setGSave] = useState<{ busy: boolean; on?: boolean; hour?: number; minute?: number; err: string }>({ busy: false, err: "" });
  const saveGoogle = async (b: { active?: boolean; scanHour?: number; scanMinute?: number; scanTimes?: string[] }) => {   // optimista: el cambio se ve al instante; si falla, vuelve atrás con un aviso
    if (gSave.busy) return;
    setGSave({ busy: true, on: b.active, hour: b.scanHour, minute: b.scanMinute, err: "" });
    try { const r = await api.updateSource("google", b); src.setData((l) => l?.map((x) => (x.type === "google" ? r : x)) ?? null); setGSave({ busy: false, err: "" }); }
    catch (e) { if (isPlanReq(e)) { setPlanErr((p) => ({ ...p, google: true })); setGSave({ busy: false, err: "" }); return; }
      setGSave({ busy: false, err: "No hemos podido guardar el cambio, se ha deshecho. " + ((e as Error).message || "Inténtalo de nuevo.") }); }
  };
  const [gErr, setGErr] = useState<{ title: string; text: string } | null>(null);   // Google connect refused / failed
  useEffect(() => {   // vuelta de /sources/google/callback con ?error=… : mostrarlo una vez y limpiar la URL
    const q = new URLSearchParams(location.search), e = q.get("error");
    if (!e) return;
    if (e === "plan_required") setPlanErr((p) => ({ ...p, google: true })); else setGErr(googleErrMsg(e, q.get("error_description") || q.get("message")));
    q.delete("error"); q.delete("error_description"); q.delete("message");
    const rest = q.toString();
    history.replaceState(null, "", location.pathname + (rest ? "?" + rest : "") + (location.hash || "#fuentes"));
    document.getElementById("fuentes")?.scrollIntoView();
  }, []);
  const connectGoogle = (ev: { preventDefault: () => void }) => {   // GET /sources/google/connect answers 403 not_founder as JSON: avoid that dead end
    setGErr(null);
    if (isMock) { ev.preventDefault(); setGErr({ title: "No disponible en el modo demostración.", text: "Conecta Google desde tu cuenta real." }); return; }
    if (!canUseOf(me.data)) { ev.preventDefault(); setPlanErr((p) => ({ ...p, google: true })); }   // no salir hacia el backend: respondería 402/403 en JSON
  };
  const [avisos, setAvisos] = useState(true);   // preferencia local (localStorage); se lee tras montar
  const [correoEscaneo, setCorreoEscaneo] = useState<boolean | null>(null);   // correo tras cada escaneo automático (servidor)
  useEffect(() => { api.notifications().then((r) => setCorreoEscaneo(r.prefs.email)).catch(() => setCorreoEscaneo(null)); }, []);
  const cambiarCorreo = async (v: boolean) => { const antes = correoEscaneo; setCorreoEscaneo(v); try { await api.setNotifyEmail(v); } catch { setCorreoEscaneo(antes); } };
  useEffect(() => { setAvisos(avisosActivos()); }, []);
  const [tab, setTab] = useState("fuentes");
  useEffect(() => {   // #pestaña o #sección (enlaces de antes): abre su pestaña y, si era una sección concreta, baja hasta ella
    const leer = () => {
      const h = location.hash.slice(1), t = DE_HASH[h]; if (!t) return;
      setTab(t);
      if (h !== t) setTimeout(() => document.getElementById(h)?.scrollIntoView({ block: "start" }), 60);
    };
    leer(); window.addEventListener("hashchange", leer); return () => window.removeEventListener("hashchange", leer);
  }, []);
  const ir = (t: string) => { setTab(t); history.replaceState(null, "", location.pathname + location.search + "#" + t); window.scrollTo({ top: 0 }); };
  const [editFis, setEditFis] = useState(false);   // Tu negocio: resumen; «Editar» abre el formulario
  useEffect(() => { if (fisState.ok || cod.done) { setEditFis(false); setIdEdit(false); } }, [fisState.ok, cod.done]);   // guardado: vuelve al resumen
  const [del, setDel] = useState({ open: false, password: "", code: "", busy: false, err: "" });   // borrar la cuenta
  const borrar = async () => {
    setDel((d) => ({ ...d, busy: true, err: "" }));
    try { await api.deleteMe({ password: del.password || undefined, code: del.code.trim() || undefined }); location.href = "https://cuadrano.com/"; }
    catch (e) { setDel((d) => ({ ...d, busy: false, err: (e as Error).message })); }
  };
  useEffect(() => { setTheme(localStorage.getItem("cuadrano-theme") || "auto"); }, []);
  useEffect(() => { if (prov !== "otro") setImap((s) => ({ ...s, host: PRESETS[prov].host })); setTest({ state: "idle" }); }, [prov]);
  const setCorreo = (user: string) => {   // el servidor se rellena según el dominio; uno desconocido pasa a «Otro» con imap.dominio
    const dom = (user.split("@")[1] || "").trim().toLowerCase();
    setImap((s) => ({ ...s, user })); setMsDomain(false);
    if (!dom || !dom.includes(".")) return;
    if (/^(gmail|googlemail)\./.test(dom)) setProv("gmail");
    else if (/^(yahoo|ymail)\./.test(dom)) setProv("yahoo");
    else if (/^(outlook|hotmail|live|msn)\./.test(dom)) setMsDomain(true);
    else { setProv("otro"); setImap((s) => ({ ...s, host: "imap." + dom })); }
  };
  const desconectar = async () => {
    if (!disc) return;
    setDiscBusy(true); setDiscErr("");
    try { await api.deleteSource(disc.id); setDisc(null); refreshSrc(); }
    catch (e) { setDiscErr((e as Error).message || "No se ha podido desconectar. Inténtalo de nuevo."); }
    finally { setDiscBusy(false); }
  };
  const abrirTelegram = async (grupo = false) => {
    setTgErr("");
    try {
      const l = await api.telegramLink();
      const url = grupo ? (l.groupUrl || (l.url.includes("?start=") ? l.url.replace("?start=", "?startgroup=") : "")) : l.url;
      if (url && url !== "https://t.me/") window.open(url, "_blank", "noopener");
    } catch (e) { if (isPlanReq(e)) setPlanErr((p) => ({ ...p, telegram: true })); else setTgErr("No hemos podido abrir Telegram. Inténtalo de nuevo."); }
  };
  const pick = (t: string) => { setTheme(t); const r = document.documentElement; if (t === "auto") { localStorage.removeItem("cuadrano-theme"); r.removeAttribute("data-theme"); } else { localStorage.setItem("cuadrano-theme", t); r.setAttribute("data-theme", t); } };
  const conectar = async () => {   // primero prueba la conexión; si entra, la guarda
    const datos = { ...imap, user: imap.user.trim(), host: imap.host.trim(), password: imap.password.replace(/\s+/g, "") };
    if (!datos.user || !datos.host || !datos.password) return setTest({ state: "err", msg: "Completa correo, servidor y contraseña de aplicación." });
    setTest({ state: "busy" });
    try {
      const r = await api.imapTest({ ...datos, port: 993 });
      if (!r.ok) return setTest({ state: "err", msg: "No hemos podido entrar. Revisa el correo y la contraseña de aplicación." });
      await api.imapConnect({ ...datos, port: 993, folders: ["INBOX", "Sent"] });
      setImap((s) => ({ ...s, password: "" })); setImapOk(false);
      setTest({ state: "ok", msg: `Conectado. Hemos encontrado ${r.found} facturas en Recibidos y Enviados.` }); refreshSrc();
    } catch (e) { setTest({ state: "err", msg: (e as Error).message }); }
  };
  const google = src.data?.find((s) => s.type === "google");
  // Known before scanning: no NIF (POST /sources/*/sync answers 409 nif_required) or Google scanning paused server-side
  // (config.escaneo_google off: GET /sources sets scanPaused; older backends only the detail text "Escaneo en pausa").
  const gBlock = me.data && !me.data.nif ? "Añade tu NIF en Ajustes para escanear." : (google?.scanPaused ?? google?.detail === "Escaneo en pausa") ? "Activa el escaneo de Google para escanear." : "";
  const telegram = src.data?.find((s) => s.type === "telegram");
  const imaps = src.data?.filter((s) => s.type === "imap") ?? [];
  const imapLast = imaps.map((s) => s.lastSync).filter(Boolean).sort().pop() ?? null;
  const reenvio = src.data?.find((s) => s.type === "reenvio");
  const fwd = (reenvio?.active && reenvio.detail?.includes("@") ? reenvio.detail : "") || me.data?.forwardingAddress || "";
  const m = me.data;
  // Trial and upgrade only for Free accounts. /me reports plan "pro" while a Free account is on its trial (no subscription),
  // so the trial counts only when the stored plan is Free (basePlan) — or, on backends without basePlan, when there is no subscription.
  const onTrial = !!m?.trial?.active && !m.subscription && (m.basePlan ? m.basePlan === "gratis" : m.plan !== "gratis");
  const trial = onTrial ? m!.trial! : null;
  const isFree = !!m && (m.plan === "gratis" || onTrial);
  const manualPro = !!m && m.plan === "pro" && !onTrial && m.subscription === null;   // Pro sin Stripe: asignado a mano
  const trialDays = trial?.endsAt ? Math.max(0, Math.ceil((new Date(trial.endsAt).getTime() - Date.now()) / 864e5)) : null;
  const sub = m?.subscription;   // undefined = older backend without the field
  const paying = sub !== undefined ? !!sub : !!m && m.plan !== "gratis" && !trial && !manualPro;   // has a Stripe subscription
  const fechaLarga = (d: string) => new Date(d).toLocaleDateString("es-ES", { day: "numeric", month: "long", year: "numeric", timeZone: "Europe/Madrid" });
  const ddmm = (d: string) => { const dt = new Date(d); return Number.isNaN(dt.getTime()) ? "" : new Intl.DateTimeFormat("es-ES", { timeZone: "Europe/Madrid", day: "2-digit", month: "2-digit" }).format(dt); };
  const eurosDe = (cents?: number | null) => { if (cents == null) return ""; const e = cents / 100; return Number.isInteger(e) ? `${e} €` : `${e.toFixed(2).replace(".", ",")} €`; };
  const cancelEnd = reactivada ? undefined : endsAt !== undefined ? endsAt : sub?.cancelAtPeriodEnd ? (sub.endsAt ?? null) : undefined;   // undefined = not cancelled
  const pruebaStripe = !!sub && sub.status === "trialing" && cancelEnd === undefined;
  const cobraEl = pruebaStripe ? `Prueba de Pro · se cobra el ${sub?.renewsAt ? ddmm(sub.renewsAt) : "día 15"}${sub?.amountCents != null ? ` (${eurosDe(sub.amountCents)})` : ""}` : "";
  const canUpgrade = isFree;
  const locked = !!m && !canUseOf(m), lockG = locked || !!google?.locked, lockT = locked || !!telegram?.locked;   // /me.canUseSources o source.locked   // Gmail, Drive y Telegram: solo Pro (incluye prueba y Pro manual)
  const payBtn = (<><button className="btn" disabled={isMock || pay === "busy"} onClick={upgrade}>{pay === "busy" ? "Redirigiendo al pago…" : "Mejorar a Pro"}</button>
    {isMock && <p className="muted tiny">No disponible en el modo demostración.</p>}
    {pay === "error" && <div className="errorbox" role="alert" style={{ marginTop: 10 }}><strong>No hemos podido abrir el pago.</strong><p>Inténtalo de nuevo en unos segundos.</p><button className="btn sm" onClick={upgrade}>Reintentar</button></div>}</>);
  const lockBox = (<div style={{ display: "grid", gap: 10, justifyItems: "start" }}><p className="small" style={{ margin: 0, display: "flex", gap: 6, alignItems: "center" }}><LockIcon /> Disponible en el plan Pro</p>{payBtn}</div>);
  const needPro = (<div style={{ display: "grid", gap: 10, justifyItems: "start" }} role="alert"><p className="err small" style={{ margin: 0 }}>Esta función es del plan Pro.</p>{payBtn}</div>);
  const hour = google?.scanHour ?? 7, minute = google?.scanMinute ?? 0;
  const horas = google?.scanTimes?.length ? google.scanTimes : [`${String(gSave.hour ?? hour).padStart(2, "0")}:${String(gSave.minute ?? minute).padStart(2, "0")}`];
  const hhmm = `${String(gSave.hour ?? hour).padStart(2, "0")}:${String(gSave.minute ?? minute).padStart(2, "0")}`;
  const actual = TABS.find(([id]) => id === tab) ?? TABS[0];
  const autoOn = gSave.on ?? google?.scanEnabled !== false;
  const imapOn = imaps.some((s) => s.active);
  const destino = google && !google.needsReconnect ? "google" : imapOn ? "imap" : null;   // «Escanear ahora»: un escaneo de Google ya incluye IMAP
  return (<Shell>
    <h1 className="h1">Ajustes</h1>
    <div className="settings">
    <nav className="snav stabs" aria-label="Secciones de ajustes">{TABS.map(([id, l]) => <a key={id} href={"#" + id} className={tab === id ? "on" : ""} aria-current={tab === id ? "page" : undefined}
      onClick={(e) => { e.preventDefault(); ir(id); }}>{l}</a>)}</nav>
    <div>
    <div className="tabhead"><h2 className="h2">{actual[1]}</h2><p className="muted">{actual[2]}</p></div>

    {tab === "fuentes" && (<section className="block" id="fuentes">
      {src.loading ? <Loading rows={3} /> : src.error ? <ErrorBox message={src.error} onRetry={src.reload} /> : (<>
      {(google || imaps.length > 0) && !(lockG || planErr.google) && (<div className="card fauto">
        <div className="between wrapflex" style={{ gap: 10 }}>
          <div><strong>Escaneo automático</strong>
            <div className="muted small">{google && !google.needsReconnect ? (autoOn ? <>Gmail y Drive cada día a las {horas.join(" y ")}</> : "Gmail y Drive: desactivado") : google?.needsReconnect ? "Gmail y Drive: reconecta Google" : null}
              {google && imaps.length > 0 ? " · " : ""}{imaps.length > 0 ? (imapOn ? `IMAP ${isFree && !trial ? "una vez por semana" : "cada hora"}` : "IMAP en pausa") : ""}</div>
            <div className="muted small">{gScan.busy ? "Escaneando…" : ultimo ? <>Último escaneo {ultimo.at ? fechaHora(ultimo.at) : ""} · <b>{nEs(ultimo.c.facturas)}</b> {ultimo.c.facturas === 1 ? "factura nueva" : "facturas nuevas"}</> : google?.lastSync ? <>Última revisión {fechaHora(google.lastSync)}</> : imapLast ? `Última revisión ${fechaHora(imapLast)}` : "Aún no has escaneado."}</div></div>
          <div className="actions" style={{ margin: 0 }}>
            {google && !google.needsReconnect && <Switch checked={autoOn} disabled={gSave.busy} label="Escaneo automático diario" onChange={(v) => saveGoogle({ active: v })} />}
            {google && !google.needsReconnect && <button className="btn sm ghost" onClick={() => setDrawer("google")}>Horas</button>}
            <button className="btn sm" disabled={gScan.busy || !destino || (destino === "google" && !!gBlock)} onClick={() => destino === "google" ? scanGoogle() : runScan(false, "imap")}>{gScan.busy ? <><span className="spin" aria-hidden="true" />Escaneando…</> : "Escanear ahora"}</button>
          </div>
        </div>
        {google && gBlock && <p className="muted small" style={{ margin: 0 }}>{gBlock}</p>}
        {gSave.err && <p className="err small" role="alert" style={{ margin: 0 }}>{gSave.err}</p>}
        {gScan.busy && <><ScanProgress job={gJob} cancelling={gCancel} onCancel={cancelScan} />{scanId === "google" && <SharedLoadNote />}</>}
        {gScan.msg && <p className={"small " + (gScan.err ? "err" : "muted")} role={gScan.err ? "alert" : "status"} style={{ margin: 0 }}>{gScan.msg}</p>}
      </div>)}
      {[...new Set([google?.warning, ...imaps.map((s) => s.warning)].filter(Boolean) as string[])].map((w) => <p key={w} className="small fwarn" role="status">{w}</p>)}
      {gErr && <div className="errorbox" role="alert"><strong>{gErr.title}</strong><p>{gErr.text}</p></div>}
      <ul className="flist">
        <li className={google?.needsReconnect ? "warn" : ""}>
          <SrcHead icon="google" title="Google (Gmail y Drive)" pro on={!!google && !google.needsReconnect} st={google?.needsReconnect ? "Reconectar" : undefined}
            desc={google && !google.needsReconnect ? google.label : google?.needsReconnect ? `Google pide renovar el permiso cada 7 días durante la beta${google.expiresAt ? ` (caduca el ${new Date(google.expiresAt + "T12:00:00").toLocaleDateString("es-ES", { day: "numeric", month: "long" })})` : ""}.` : "Solo lectura, sin contraseña · Beta: 100 plazas"} />
          <div className="acts">{lockG || planErr.google ? (planErr.google ? needPro : payBtn)
            : !google ? <a className="btn sm" href={api.googleBetaConnectUrl()} onClick={connectGoogle}>Conectar</a>
            : google.needsReconnect ? <a className="btn sm" href={api.googleBetaConnectUrl()} onClick={connectGoogle}>Reconectar</a> : null}
            <button className="linkbtn small" onClick={() => setDrawer("google")}>{google ? "Gestionar" : "Cómo conectar"}</button></div>
        </li>
        <li>
          <SrcHead icon="mail" title="Correo IMAP" on={imapOn} st={!imapOn && imaps.length ? "En pausa" : undefined} desc={imaps.length ? imaps.map((s) => s.label).join(", ") : "Tu buzón con una contraseña de aplicación"} />
          <div className="acts">{!imaps.length && <button className="btn sm" onClick={() => setDrawer("imap")}>Conectar</button>}
            <button className="linkbtn small" onClick={() => setDrawer("imap")}>{imaps.length ? "Gestionar" : "Cómo conectar"}</button></div>
        </li>
        <li>
          <SrcHead icon="fwd" title="Reenvío automático" on={!!reenvio?.active && !!reenvio.lastSync} st={reenvio?.active && !reenvio.lastSync ? "Sin usar aún" : undefined} desc={fwd ?? reenvio?.detail ?? "Añade tu NIF/CIF en Ajustes para activarla"} />
          <div className="acts">{fwd && <button className="btn sm" onClick={() => { navigator.clipboard?.writeText(fwd).then(() => { setCopied(true); setTimeout(() => setCopied(false), 1500); }).catch(() => {}); }}>{copied ? "Copiada" : "Copiar dirección"}</button>}
            <button className="linkbtn small" onClick={() => setDrawer("reenvio")}>{reenvio?.active ? "Gestionar" : "Cómo conectar"}</button></div>
        </li>
        <li>
          <SrcHead icon="tg" title="Telegram" pro on={!!telegram?.active} desc="PDFs o fotos al bot, solo o en un grupo" />
          <div className="acts">{lockT || planErr.telegram ? (planErr.telegram ? needPro : payBtn) : !telegram?.active && <button className="btn sm" onClick={() => abrirTelegram(false)}>Abrir Telegram</button>}
            <button className="linkbtn small" onClick={() => setDrawer("telegram")}>{telegram?.active ? "Gestionar" : "Cómo conectar"}</button></div>
          {tgErr && <p className="err small" role="alert">{tgErr}</p>}
        </li>
        <li>
          <SrcHead icon="up" title="Subida manual" on st="Siempre activa" desc="Arrastra archivos a cualquier pantalla o usa «+ Subir»" />
          <div className="acts"><button className="linkbtn small" onClick={() => setDrawer("subida")}>Cómo funciona</button></div>
        </li>
      </ul></>)}

      <Drawer open={drawer === "google"} title="Conectar con Google" sub="Un minuto. Solo lectura." onClose={() => setDrawer("")}>
        <div className="sec"><b>Seguridad.</b> Con Google no hay contraseñas: das permiso de solo lectura a Gmail y a las carpetas de Drive que elijas, y puedes quitarlo cuando quieras. Nunca te pediremos tu contraseña de Google.</div>
        <ol className="steps"><li>Pulsa <b>Conectar Google</b> y elige tu cuenta. Google puede pedirte que confirmes que eres tú.</li>
          <li>Estamos en beta: Google avisará de que la app no está verificada. Es normal: pulsa <b>Configuración avanzada</b> → <b>Ir a Cuadrano</b>.</li>
          <li>Acepta el permiso de solo lectura. Escaneamos cada día a la hora que elijas.</li></ol>
        <p className="muted small">Acceso anticipado · Beta: solo 100 plazas. Mientras, puedes usar IMAP, el reenvío o Telegram.</p>
        {google && !google.needsReconnect && !(lockG || planErr.google) && (<div className="dsec"><h3 className="small">Escaneo automático</h3>
          <Switch checked={autoOn} disabled={gSave.busy} label="Escaneo automático diario" onChange={(v) => saveGoogle({ active: v })} />
          <div className="horas"><span className="small">{horas.length > 1 ? "Horas (Madrid)" : "Hora (Madrid)"}</span>
            {horas.map((t, i) => { const [h, mm] = t.split(":").map(Number); return (<div key={t + i} className="horafila">
              <HoraMinutos label={`Hora ${i + 1} del escaneo`} hora={h} minuto={mm} disabled={!autoOn || gSave.busy}
                onSave={(nh, nm) => saveGoogle({ scanTimes: horas.map((x, j) => (j === i ? `${String(nh).padStart(2, "0")}:${String(nm).padStart(2, "0")}` : x)) })} />
              {horas.length > 1 && <button className="iconbtn" aria-label={`Quitar las ${t}`} disabled={gSave.busy} onClick={() => saveGoogle({ scanTimes: horas.filter((_, j) => j !== i) })}>✕</button>}
            </div>); })}
            {horas.length < 4 && <button className="linkbtn small" disabled={!autoOn || gSave.busy} onClick={() => saveGoogle({ scanTimes: [...horas, otraHora(horas)] })}>+ Añadir otra hora</button>}</div>
          <span className="muted tiny">Minutos de 15 en 15. Si el servidor está ocupado puede empezar unos minutos después.</span>
          {!gScan.busy && ultimo && <><strong className="small" style={{ marginTop: 6 }}>Detalle del último escaneo</strong><ScanCountersView c={ultimo.c} final /></>}</div>)}
        {google && <div className="dzone"><button className="dlink" onClick={() => { setDrawer(""); setDisc({ id: google!.id, type: "google", label: google!.label }); }}>Desconectar Google</button></div>}
      </Drawer>

      <Drawer open={drawer === "imap"} title="Conectar un buzón por IMAP" sub="Unos 3 minutos. Solo lectura." onClose={() => setDrawer("")}>
        <div className="seg small">{(Object.keys(PRESETS) as Prov[]).map((k) => <button key={k} className={prov === k ? "on" : ""} onClick={() => setProv(k)}>{PRESETS[k].label}</button>)}</div>
        <div className="sec"><b>Seguridad.</b> Una contraseña de aplicación permite acceder a tu correo. Cuadrano solo lee Recibidos y Enviados y baja los adjuntos que parecen facturas. La guardamos cifrada y puedes revocarla cuando quieras. Nunca te pediremos tu contraseña de Google.</div>
        {prov === "gmail" ? (<ol className="steps"><li>Activa la verificación en dos pasos en tu cuenta de Google, si aún no la tienes.</li>
          <li>Abre la <a className="off" href="https://myaccount.google.com/apppasswords" target="_blank" rel="noopener noreferrer">Página oficial de Google <span>myaccount.google.com</span></a><br /><span className="small muted">Google puede pedirte que confirmes que eres tú.</span></li>
          <li>Nombre de la aplicación: <b>Cuadrano</b> → <b>Crear</b>.</li><li>Copia la contraseña de 16 letras (los espacios dan igual).</li><li>Pégala aquí y pulsa <b>Conectar</b>. La probamos antes de guardarla.</li></ol>)
          : <ol className="steps">{PRESETS[prov].steps.map((x) => <li key={x}>{x}</li>)}</ol>}
        <label className="f">Correo<input className="input" type="email" autoComplete="off" placeholder="tu@correo.com" value={imap.user} onChange={(e) => setCorreo(e.target.value)} /></label>
        {msDomain && <p className="small err" role="alert">Outlook, Hotmail y Live no permiten contraseñas de aplicación por IMAP. Usa el reenvío automático.</p>}
        <label className="f">Servidor IMAP {prov !== "otro" && <span className="muted" style={{ fontWeight: 400 }}>· se rellena según tu correo</span>}<input className="input" value={imap.host} readOnly={prov !== "otro"} onChange={(e) => setImap({ ...imap, host: e.target.value })} /></label>
        <label className="f">Contraseña de aplicación<input className="input" type="password" autoComplete="off" placeholder="xxxx xxxx xxxx xxxx" value={imap.password} onChange={(e) => setImap({ ...imap, password: e.target.value.replace(/\s+/g, "") })} /></label>
        <label className="chk"><input type="checkbox" checked={imapOk} onChange={(e) => setImapOk(e.target.checked)} /><span>Entiendo que esta contraseña da acceso a mi correo y que Cuadrano solo lo leerá.</span></label>
        <button className="btn" disabled={!imapOk || msDomain || test.state === "busy"} onClick={conectar}>{test.state === "busy" ? "Probando…" : "Conectar"}</button>
        {test.msg && <p className={"small " + (test.state === "err" ? "err" : "")} role="status">{test.state === "ok" ? "✓ " : ""}{test.msg}</p>}
        {imaps.length > 0 && <p className="muted small">Un buzón IMAP por cuenta. Para más, reenvíalos a tu dirección de Cuadrano.</p>}
        <p className="small muted" style={{ marginTop: 16 }}><b style={{ color: "var(--fg)" }}>¿No te aparece la opción?</b> Puede que no tengas la verificación en dos pasos, que tu empresa o colegio lo bloquee o que uses Protección avanzada. Usa Google o el reenvío.</p>
        {imaps.length > 0 && <div className="dzone">{imaps.map((x) => <button key={x.id} className="dlink" onClick={() => { setDrawer(""); setDisc({ id: x.id, type: "imap", label: x.label }); }}>Desconectar {x.label}</button>)}</div>}
      </Drawer>

      <Drawer open={drawer === "reenvio"} title="Reenvío automático" sub="Solo vemos los correos que tú reenvíes." onClose={() => setDrawer("")}>
        {fwd && <p className="small">Tu dirección: <code className="code">{fwd}</code></p>}
        <ol className="steps"><li>En Gmail: <b>Configuración</b> → <b>Ver todos los ajustes</b> → <b>Filtros y direcciones bloqueadas</b> → <b>Crear un filtro</b>.</li>
          <li>Marca «Contiene archivos adjuntos» y escribe <code>factura OR invoice OR recibo</code>.</li>
          <li>Elige <b>Reenviar a</b> tu dirección de Cuadrano. Gmail pedirá confirmarla primero en «Reenvío y correo POP/IMAP».</li></ol>
        <p className="small">Puedes reenviar desde todos tus buzones a la misma dirección.</p>
        <div className="sec"><b>Consejo.</b> Para tus facturas emitidas, pon tu dirección de Cuadrano en CCO al enviarlas.</div>
        {reenvio?.active && <div className="dzone"><button className="dlink" onClick={() => { setDrawer(""); setDisc({ id: "reenvio", type: "reenvio", label: fwd }); }}>Desconectar el reenvío</button></div>}
      </Drawer>

      <Drawer open={drawer === "telegram"} title="Telegram" sub="Un toque y listo." onClose={() => setDrawer("")}>
        <p className="small">Para ti: pulsa <b>Abrir Telegram</b> y luego <b>Iniciar</b>.</p>
        <p className="small">Para un grupo: pulsa <b>Añadir a un grupo</b> y elige el grupo. El bot solo responde a fotos, PDFs, /start y cuando lo mencionáis. Si no entra una factura, mencionadlo al enviarla o hacedlo administrador.</p>
        <div className="uses"><div className="note"><h4>Personal</h4>PDFs, fotos o capturas de tickets y facturas.</div><div className="note"><h4>Grupo del negocio</h4>Añade el bot y que tu equipo o socio envíe ahí las facturas.</div><div className="note"><h4>Con tu gestor o un cliente</h4>Lo que se envíe al grupo se guarda solo.</div></div>
        <p className="muted small">El bot responde «Recibida, en cola» y después te dice el resultado.</p>
        {telegram?.active && <div className="dzone"><button className="dlink" onClick={() => { setDrawer(""); setDisc({ id: telegram!.id, type: "telegram", label: "Telegram" }); }}>Desconectar Telegram</button></div>}
      </Drawer>

      <Drawer open={drawer === "subida"} title="Subida manual" onClose={() => setDrawer("")}>
        <p className="small">Arrastra tus facturas a cualquier pantalla de Cuadrano o pulsa «+ Subir». Valen PDF, fotos, hojas de cálculo y XML.</p>
      </Drawer>

      <Confirm open={!!disc} title={disc ? `¿Desconectar ${disc.type === "google" ? "Google" : disc.type === "imap" ? disc.label : disc.type === "reenvio" ? "el reenvío" : "Telegram"}?` : ""} confirmLabel="Desconectar" busy={discBusy}
        onConfirm={desconectar} onClose={() => { setDisc(null); setDiscErr(""); }}>
        {disc?.type === "google" ? <>Borramos el acceso a tu Gmail y tu Drive y dejamos de leerlos al momento. Tus facturas ya guardadas se quedan en Cuadrano. Si quieres, quita también el permiso en la <a className="off" href="https://myaccount.google.com/permissions" target="_blank" rel="noopener noreferrer">Página oficial de Google <span>myaccount.google.com</span></a>.</>
          : disc?.type === "imap" ? <>Borramos la contraseña de aplicación guardada y dejamos de leer este buzón al momento. Tus facturas ya guardadas se quedan en Cuadrano. Puedes revocar la contraseña también en tu proveedor.</>
          : disc?.type === "reenvio" ? <>Tu dirección de reenvío dejará de funcionar y lo que llegue a ella no se guardará. Si vuelves a activarlo, tendrás una dirección nueva. Tus facturas ya guardadas se quedan en Cuadrano.</>
          : <>Desvinculamos tus chats y grupos de Telegram. El bot dejará de guardar lo que le enviéis. Tus facturas ya guardadas se quedan en Cuadrano.</>}
        {discErr && <> <span className="err">{discErr}</span></>}
      </Confirm>
    </section>)}

    {tab === "negocio" && (<>
    <section className="block" id="datos"><h3 className="h3">Datos fiscales</h3>
      {me.loading ? <Loading rows={3} /> : me.error ? <ErrorBox message={me.error} onRetry={me.reload} /> : tieneNif && !editFis ? (
        <div className="card resumen">
          <dl className="fields">
            <dt>Nombre o razón social</dt><dd>{fis.name || <span className="muted">Sin añadir</span>}</dd>
            <dt>NIF / CIF</dt><dd>{fis.nif}</dd>
            <dt>Dirección fiscal</dt><dd>{fis.address || <span className="muted">Sin añadir</span>}</dd>
            <dt>Actividad</dt><dd>{fis.activity || <span className="muted">Sin añadir</span>}</dd>
            <dt>IVA</dt><dd>{m!.vatRegime === "general" ? "Régimen general" : "Exento"}</dd>
            <dt>Correo</dt><dd>{m!.email}</dd>
          </dl>
          <div className="actions"><button className="btn sm" onClick={() => setEditFis(true)}>Editar</button>{(fisState.ok || cod.done) && <span className="saved" role="status">{cod.done || "Guardado ✓"}</span>}</div>
        </div>) : (<>
        <div className="fgrid">
          <label>Nombre o razón social<input className="input" autoComplete="organization" readOnly={tieneNif && !idEdit} value={fis.name} onChange={(e) => { setFis({ ...fis, name: e.target.value }); setFis2((x) => ({ ...x, ok: false })); setCod((x) => ({ ...x, sent: undefined, err: "" })); }} /></label>
          <label>NIF / CIF<input className="input" autoComplete="off" autoCapitalize="characters" readOnly={tieneNif && !idEdit} aria-invalid={fisState.nifErr || fisNifBad} aria-describedby="fniferr" value={fis.nif} onChange={(e) => { setFis({ ...fis, nif: e.target.value }); setFis2((x) => ({ ...x, ok: false, nifErr: false, taken: "" })); setCod((x) => ({ ...x, sent: undefined, err: "" })); }} />
            {(fisState.nifErr || (fisNifBad && fis.nif.length >= 9)) ? <span id="fniferr" className="err small" role="alert">{NIF_ERROR}</span> : fisState.taken && <span id="fniferr" className="err small" role="alert">{fisState.taken}</span>}</label>
          <label className="wide">Dirección fiscal<input className="input" autoComplete="street-address" placeholder="Calle, número, código postal y ciudad" value={fis.address} onChange={(e) => { setFis({ ...fis, address: e.target.value }); setFis2((x) => ({ ...x, ok: false })); }} /></label>
          <label className="wide">Actividad<input className="input" placeholder="Por ejemplo: diseño gráfico, fontanería…" value={fis.activity} onChange={(e) => { setFis({ ...fis, activity: e.target.value }); setFis2((x) => ({ ...x, ok: false })); }} /></label>
        </div>
        <p className="muted small">IVA: {m!.vatRegime === "general" ? "régimen general" : "exento"} · Correo: {m!.email}</p>
        {tieneNif && !idEdit && (<div className="actions" style={{ marginTop: 0 }}>
          {bloqueoHasta ? <p className="muted small" style={{ margin: 0 }}>Has cambiado el NIF o el nombre hace poco. Podrás volver a hacerlo a partir del {bloqueoHasta.toLocaleDateString("es-ES", { day: "numeric", month: "long", year: "numeric" })}.</p>
            : <button className="btn sm ghost" onClick={() => { setIdEdit(true); setCod({ code: "", busy: false, err: "" }); }}>Cambiar NIF o nombre</button>}</div>)}
        {tieneNif && idEdit && (<div className="card" role="group" aria-label="Cambiar NIF o nombre" style={{ marginTop: 8 }}>
          <p className="small" style={{ marginTop: 0 }}><strong>Cambiar el NIF o el nombre fiscal</strong></p>
          <p className="small muted">Por seguridad te enviamos un código a tu correo. Solo puedes cambiarlos una vez cada 30 días. Al cambiar el NIF volvemos a clasificar tus facturas: las emitidas con el NIF nuevo serán ingresos, las recibidas, gastos, y el resto quedará por revisar.</p>
          {!cod.sent ? (<div className="actions"><button className="btn sm" disabled={cod.busy || fisNifBad || !!fisState.taken} onClick={pedirCodigo}>{cod.busy ? "Enviando…" : "Enviar código"}</button><button className="btn sm ghost" onClick={cancelarId}>Cancelar</button></div>)
            : (<><p className="small" role="status">Te hemos enviado un código a <strong>{cod.sent.to}</strong>. Caduca en 15 minutos.{cod.sent.stub ? " (Entorno de pruebas: el código está en el registro del servidor.)" : ""}</p>
              {cod.sent.affects > 0 && <p className="small" role="note"><strong>Ojo:</strong> con el NIF nuevo cambiarán de tipo {cod.sent.affects} {cod.sent.affects === 1 ? "factura" : "facturas"} (ingreso, gasto o por revisar).</p>}
              <label>Código<input className="input narrow" inputMode="numeric" autoComplete="one-time-code" maxLength={6} value={cod.code} onChange={(e) => setCod((x) => ({ ...x, code: e.target.value.replace(/\D/g, ""), err: "" }))} /></label>
              <div className="actions"><button className="btn sm" disabled={cod.busy || cod.code.length !== 6} onClick={confirmarCambio}>{cod.busy ? "Guardando…" : "Confirmar cambio"}</button><button className="btn sm ghost" disabled={cod.busy} onClick={pedirCodigo}>Reenviar código</button><button className="btn sm ghost" disabled={cod.busy} onClick={cancelarId}>Cancelar</button></div></>)}
          {cod.err && <p className="err small" role="alert">{cod.err}</p>}
        </div>)}
        {cod.done && <p className="saved small" role="status">{cod.done}</p>}
        {fisState.err && <p className="err small" role="alert">{fisState.err}</p>}
        <div className="actions"><button className="btn" disabled={fisState.busy || (!tieneNif && (fisNifBad || !fis.nif.trim() || !!fisState.taken))} onClick={guardarFis}>{fisState.busy ? "Guardando…" : tieneNif ? "Guardar dirección y actividad" : "Guardar"}</button>{fisState.ok && <span className="saved" role="status">Guardado ✓</span>}</div>
        {tieneNif && <div className="actions" style={{ marginTop: 0 }}><button className="btn ghost sm" onClick={() => { setEditFis(false); cancelarId(); }}>Cancelar</button></div>}</>)}
    </section>
    <section className="block" id="correcciones"><h3 className="h3">Correcciones</h3><p className="muted small">Lo que hemos aprendido de tus cambios. Se aplica a las próximas facturas de cada empresa.</p><Correcciones /></section>
    <TuGestor />
    </>)}

    {tab === "plan" && (<>
    <section className="block" id="plan"><h3 className="h3">Tu plan</h3>
      {m && (<div className="card callout"><div><strong>{pruebaStripe ? cobraEl : `Tu plan: ${isFree && !trial ? "Gratis" : manualPro ? "Pro (asignado manualmente)" : trial ? "Prueba de Pro" : "Pro"}${m.founder && !isFree && !manualPro && !pruebaStripe ? " · fundador" : ""}`}</strong>
        {!manualPro && <div className="muted small">{pruebaStripe ? "La tarjeta ya está guardada. Si cancelas antes de ese día, no se cobra." : trial && trialDays !== null ? `Quedan ${trialDays} ${trialDays === 1 ? "día" : "días"}. Esta prueba ya estaba en marcha y sigue hasta el final, sin cobro. Cada NIF solo tiene una.` : cancelEnd !== undefined ? `Cancelada · Pro activo hasta ${cancelEnd ? fechaLarga(cancelEnd) : "el final del periodo pagado"}` : sub?.renewsAt ? `Se renueva el ${fechaLarga(sub.renewsAt)}` : isFree ? "Sin coste." : "Suscripción activa."}</div>}</div>
        {paying && !manualPro && (<div className="actions" style={{ margin: 0 }}><button className="btn ghost sm" disabled={!!subBusy || isMock} onClick={portal}>{subBusy === "portal" ? "Abriendo…" : "Gestionar suscripción"}</button>{cancelEnd === undefined ? <button className="btn ghost sm danger" disabled={!!subBusy} onClick={() => setAskCancel(true)}>Cancelar</button>
          : <button className="btn sm" disabled={!!subBusy || isMock} onClick={reactivar}>{subBusy === "reactivar" ? "Reactivando…" : "Reactivar mi suscripción"}</button>}{reactivada && <span className="saved" role="status">Reactivada ✓</span>}</div>)}</div>)}
      {paying && !manualPro && cancelEnd === undefined && (<div className="actions"><span className="small muted">Cambiar el pago a</span>{(["mes", "año"] as Period[]).map((p) => <button key={p} className="btn sm ghost" disabled={chg === "busy"} onClick={() => cambiarPeriodo(p)}>{p === "mes" ? "Mensual" : "Anual"} · {priceTxt(p)}</button>)}{chg === "ok" && <span className="saved" role="status">Cambiado ✓</span>}</div>)}
      {subErr && <p className="err small" role="alert">{subErr}</p>}
      {isFree && <div className="plans">
        <div className="card"><div className="between"><strong>Gratis</strong>{isFree && !trial && <span className="tag">tu plan</span>}</div><div className="model-num">0 €<small>/mes</small></div><p className="muted small">Subida manual de facturas · 10 facturas/mes · sin modelos</p></div>
        <div className="card strong"><div className="between"><strong>Pro</strong>{m?.plan === "pro" && !trial && <span className="tag">tu plan</span>}</div><div className="model-num">{fund && <s className="muted">{normalPrice(pr, "mes")} €</s>} {pr ? pr.mes : normalPrice(pr, "mes")} €<small>/mes</small></div><p className="muted small">o {fund && <s>{normalPrice(pr, "año")} €</s>} {pr ? pr["año"] : normalPrice(pr, "año")} €/año · recogida automática diaria, 303 y 130, CSV</p>
          {fund && <p className="small"><strong>Precio de fundador de por vida</strong> mientras queden plazas ({pr!.plazas_restantes} libres). Después, {normalPrice(pr, "mes")} €/mes o {normalPrice(pr, "año")} €/año.</p>}
          <ul className="feat small"><li>Hasta 1.000 facturas/mes</li><li>Recogida automática desde Gmail, Drive y Telegram</li></ul>
          {offer.data && <p className="muted small">Oferta fundadores: <strong>{offer.data.taken}/{offer.data.total}</strong> plazas ocupadas.</p>}
          {canUpgrade && (<div className="upgrade">{trial && <p className="small">Para seguir con Pro cuando acabe la prueba:</p>}
            {!trial && m?.trial && !m.trial.used && <p className="small">14 días gratis. Pones tu tarjeta y no se cobra nada hasta el día 15. Cancela cuando quieras.</p>}
            <div className="seg small" role="group" aria-label="Periodo de pago">{(["mes", "año"] as Period[]).map((p) => <button key={p} className={period === p ? "on" : ""} aria-pressed={period === p} onClick={() => setPeriod(p)}>{p === "mes" ? "Mensual" : "Anual"} · {priceTxt(p)}</button>)}</div>
            <button className="btn block" disabled={isMock || pay === "busy"} onClick={upgrade}>{pay === "busy" ? "Redirigiendo al pago…" : "Pasar a Pro"}</button>
            {isMock && <p className="muted tiny">No disponible en el modo demostración.</p>}
            {pay === "error" && <div className="errorbox" role="alert"><strong>No hemos podido abrir el pago.</strong><p>Inténtalo de nuevo en unos segundos.</p><button className="btn sm" onClick={upgrade}>Reintentar</button></div>}
          </div>)}</div>
      </div>}{(isFree || paying) && <p className="muted small">Precios con IVA incluido. Pagos gestionados por Stripe.</p>}
      <Confirm open={askCancel} title={pruebaStripe ? "¿Cancelar la prueba de Pro?" : "¿Cancelar la suscripción a Pro?"} confirmLabel="Sí, cancelar" busy={subBusy === "cancel"} onConfirm={cancelar} onClose={() => subBusy !== "cancel" && setAskCancel(false)}>{pruebaStripe ? "Si cancelas, no se cobra nada. La prueba sigue hasta el final y después pasas al plan Gratis. Tus facturas no se borran." : "Seguirás con Pro hasta el final del periodo pagado y después pasarás al plan Gratis. Tus facturas no se borran."}</Confirm>
    </section>
    <section className="block" id="uso"><h3 className="h3">Uso</h3>
      {uso.loading ? <Loading rows={3} /> : uso.error ? <ErrorBox message={uso.error} onRetry={uso.reload} /> : uso.data === "na" || !uso.data ? <p className="muted">Todavía no disponible.</p> : (() => {
        const u = uso.data, lim = u.limit, used = u.used, pct = lim && used !== null ? Math.min(100, (100 * used) / lim) : 0, full = lim !== null && used !== null && used >= lim, near = !full && pct >= 80;
        return (<>
          {lim === null ? <div className="card callout"><div><strong>Sin límite</strong><div className="muted small">{used !== null ? `Este mes llevas ${nEs(used)} ${used === 1 ? "factura" : "facturas"}.` : "Tu plan no limita las facturas del mes."}</div></div></div>
            : used !== null && (<div className={"card callout" + (full || near ? " usage" : "")} role="status"><div><strong>{nEs(used)} de {nEs(lim)} facturas este mes</strong>{(full || near) && <div className="small">{full ? "Has llegado al límite de este mes. Escríbenos y lo ampliamos." : "Te estás acercando al límite de este mes."}</div>}</div><div className="meter" aria-hidden="true"><i style={{ width: pct + "%" }} /></div></div>)}
          {u.month && u.all ? (<table className="uso"><thead><tr><th scope="col">Fuente</th><th scope="col" className="amt">Este mes</th><th scope="col" className="amt">Total</th></tr></thead>
            <tbody>{USO_FUENTES.map(([k, l]) => <tr key={k}><td>{l}</td><td className="amt">{nEs(u.month![k])}</td><td className="amt">{nEs(u.all![k])}</td></tr>)}</tbody>
            <tfoot><tr><th scope="row">Total</th><td className="amt"><strong>{nEs(u.month.total)}</strong></td><td className="amt"><strong>{nEs(u.all.total)}</strong></td></tr></tfoot></table>)
            : <p className="muted small">El desglose por fuente todavía no está disponible.</p>}
          {!isFree && u.rereads && (<div className="card callout" role="status"><div><strong>Volver a leer: {nEs(u.rereads.today)} de {nEs(u.rereads.limit)} hoy</strong>
            <div className="muted small">Relecturas de hoy. No cuentan en el límite mensual.</div></div>
            <div className="meter" aria-hidden="true"><i style={{ width: Math.min(100, (100 * u.rereads.today) / Math.max(1, u.rereads.limit)) + "%" }} /></div></div>)}
          <p className="muted small">Solo cuentan facturas válidas, no las descartadas ni duplicadas.</p>
        </>);
      })()}
    </section>
    </>)}

    {tab === "preferencias" && (<>
    <section className="block" id="correo"><h3 className="h3">Correo tras cada escaneo</h3>
      <p className="muted small">Te escribimos cuando el escaneo automático encuentra facturas nuevas.</p>
      {correoEscaneo !== null && <Switch checked={correoEscaneo} label="Avisarme por correo" onChange={cambiarCorreo} />}
    </section>
    <section className="block" id="avisos"><h3 className="h3">Avisos de facturas recurrentes</h3>
      <p className="muted small">Te avisamos en Inicio si falta una factura habitual, como la del móvil.</p>
      <Switch checked={avisos} label="Avisos de facturas recurrentes" onChange={(v) => { setAvisos(v); setAvisosActivos(v); }} />
      <p className="muted tiny">Este ajuste se guarda solo en este navegador.</p>
    </section>
    <section className="block" id="apariencia"><h3 className="h3">Apariencia</h3><div className="seg small">{[["auto", "Automático"], ["light", "Claro"], ["dark", "Oscuro"]].map(([v, l]) => <button key={v} className={theme === v ? "on" : ""} onClick={() => pick(v)}>{l}</button>)}</div></section>
    <section className="block" id="app"><h3 className="h3">App</h3><p className="muted small">Instálala en el móvil o el ordenador: icono propio y la cámara a un toque.</p><Link className="btn sm ghost" href="/instalar">Instalar la app</Link></section>
    </>)}

    {tab === "cuenta" && (<>
    <section className="block" id="cuenta"><div className="actions"><button className="btn ghost" onClick={async () => { await api.logout().catch(() => {}); location.href = "/entrar"; }}>Cerrar sesión</button><a className="btn ghost" href={api.exportMyData()}>Descargar mis datos</a><button className="btn ghost danger" onClick={() => setDel((d) => ({ ...d, open: !d.open, err: "" }))}>Borrar mi cuenta y mis datos</button></div>
      {del.open && (<div className="card" style={{ marginTop: 14 }}>
        <p className="small">Borramos al momento tus facturas, los documentos, el buzón de reenvío, Telegram y tus conexiones de correo. No se puede deshacer: descarga antes tus datos si los quieres.</p>
        {me.data?.authProviders.includes("password") && <label>Tu contraseña<input className="input" type="password" autoComplete="current-password" value={del.password} onChange={(e) => setDel((d) => ({ ...d, password: e.target.value }))} /></label>}
        <label>Código de verificación en dos pasos <span className="muted">(solo si la tienes activada)</span><input className="input" inputMode="numeric" autoComplete="one-time-code" value={del.code} onChange={(e) => setDel((d) => ({ ...d, code: e.target.value }))} /></label>
        {del.err && <p className="err small" role="alert">{del.err}</p>}
        <div className="actions"><button className="btn danger" disabled={del.busy || (me.data?.authProviders.includes("password") && !del.password)} onClick={borrar}>{del.busy ? "Borrando…" : "Borrar definitivamente"}</button><button className="btn ghost" onClick={() => setDel((d) => ({ ...d, open: false }))}>Cancelar</button></div>
      </div>)}</section>
    </>)}
    </div></div>
  </Shell>);
}
