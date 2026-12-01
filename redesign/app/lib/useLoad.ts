"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { guardarPantalla, pantallas } from "./cache";

/** Carga de una pantalla. Si ya la habías visto, enseña al momento lo último que vio (lib/cache) y la refresca por detrás:
 *  al volver a una pantalla no hay esperas. Se recarga sola cuando algo cambia (evento cuadrano:refresh: subida, escaneo…). */
export function useLoad<T>(fn: () => Promise<T>, deps: unknown[] = []) {
  let clave = "";
  try { clave = fn.toString() + "|" + JSON.stringify(deps); } catch { clave = ""; }
  const visto = clave && pantallas.has(clave) ? (pantallas.get(clave) as T) : null;
  const [data, setDataRaw] = useState<T | null>(visto);
  const [error, setError] = useState<string | null>(null);
  const [code, setCode] = useState<string | null>(null);   // ApiError.code (p. ej. plan_required)
  const [loading, setLoading] = useState(visto === null);
  const seq = useRef(0);   // ignora respuestas de cargas anteriores (p. ej. al cambiar rápido de trimestre)
  const claveRef = useRef(clave); claveRef.current = clave;
  const setData: typeof setDataRaw = useCallback((v) => {
    setDataRaw((prev) => { const n = typeof v === "function" ? (v as (p: T | null) => T | null)(prev) : v; if (claveRef.current && n !== null) guardarPantalla(claveRef.current, n); return n; });
  }, []);
  const load = useCallback(() => {
    const my = ++seq.current;
    setLoading(true); setError(null); setCode(null);
    if (claveRef.current && pantallas.has(claveRef.current)) setDataRaw(pantallas.get(claveRef.current) as T);   // otro filtro ya visto: al momento
    fn().then((v) => { if (my === seq.current) { setDataRaw(v); if (claveRef.current) guardarPantalla(claveRef.current, v); } })
      .catch((e: Error & { code?: string }) => { if (my === seq.current) { setError(e.message); setCode(e.code ?? null); } })
      .finally(() => { if (my === seq.current) setLoading(false); });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
  useEffect(() => { load(); }, [load]);
  useEffect(() => { window.addEventListener("cuadrano:refresh", load); return () => window.removeEventListener("cuadrano:refresh", load); }, [load]);
  return { data, error, code, loading, reload: load, setData };
}
