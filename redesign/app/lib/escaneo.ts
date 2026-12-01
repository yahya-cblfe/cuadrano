"use client";
import { useEffect, useSyncExternalStore } from "react";
import { api, ApiError } from "@/lib/api";
import type { ScanJob, Source } from "@/lib/types";

/** «Buscar ahora» compartido: un solo estado para toda la app (Inicio, el botón «+» y su aviso). Un escaneo mira Gmail,
 *  Drive y el correo IMAP de la cuenta (core.pipeline.sincronizar). Si ya había uno en curso (lanzado en otra pestaña o
 *  en Ajustes), se sigue. Al terminar, las pantallas se refrescan solas (evento cuadrano:refresh). */
export type Escaneo = { fuentes: Source[] | null; fuente: Source | null; busy: boolean; msg: string | null; error: boolean };
let st: Escaneo = { fuentes: null, fuente: null, busy: false, msg: null, error: false };
const subs = new Set<() => void>();
const set = (p: Partial<Escaneo>) => { st = { ...st, ...p }; subs.forEach((f) => f()); };
let cargando = false;

/** La fuente que se escanea: Google (Pro, sin reconectar) o, si no, el buzón IMAP activo. */
const elegir = (l: Source[]) => l.find((s) => s.type === "google" && !s.locked && !s.needsReconnect) || l.find((s) => s.type === "imap" && s.active) || null;

async function seguir(estado: () => Promise<ScanJob>) {
  set({ busy: true, msg: null, error: false });
  try {
    for (let i = 0; i < 400; i++) {   // ~10 min; después sigue en el servidor
      const j = await estado();
      if (j.state === "done" || j.state === "cancelled") {
        window.dispatchEvent(new Event("cuadrano:refresh"));
        if (!j.found) set({ msg: j.state === "cancelled" ? "Búsqueda cancelada." : "No hay facturas nuevas." });
        return;
      }
      if (j.state === "error") { window.dispatchEvent(new Event("cuadrano:refresh")); set({ msg: "La búsqueda no ha terminado bien. Lo ya leído se conserva.", error: true }); return; }
      if (j.state === "idle") return;
      await new Promise((r) => setTimeout(r, 1500));
    }
  } catch (e) {
    const x = e instanceof ApiError ? e : null;
    set({ msg: x && x.status >= 400 && x.status < 500 && x.message ? x.message : "No hemos podido buscar. Inténtalo en unos minutos.", error: true });
  } finally { set({ busy: false }); }
}

export function cargarFuentes(forzar = false) {
  if (cargando || (st.fuentes && !forzar)) return;
  cargando = true;
  api.sources().then((l) => {
    const f = elegir(l); set({ fuentes: l, fuente: f });
    if (f?.type === "google" && !st.busy) api.googleScan().then((j) => { if (j.state === "running" || j.state === "queued") seguir(() => api.googleScan()); }).catch(() => {});
  }).catch(() => set({ fuentes: [] })).finally(() => { cargando = false; });
}

export function buscarAhora() {
  const f = st.fuente;
  if (!f || st.busy) return;
  set({ busy: true, msg: null, error: false });
  api.syncSource(f.id).then(({ jobId }) => seguir(() => api.scanStatus(jobId)))
    .catch((e) => set({ busy: false, msg: e instanceof ApiError && e.message ? e.message : "No hemos podido buscar.", error: true }));
}

export const cerrarAviso = () => set({ msg: null, error: false });

/** ¿Llegan solas? Google sin bloquear, IMAP o Telegram activos, o el reenvío ya usado. */
export const automatico = (l: Source[]) => l.some((s) => (s.type === "google" && !s.locked) || ((s.type === "imap" || s.type === "telegram") && s.active));

export function useEscaneo(): Escaneo {
  useEffect(() => { cargarFuentes(); }, []);
  return useSyncExternalStore((f) => { subs.add(f); return () => { subs.delete(f); }; }, () => st, () => st);
}
