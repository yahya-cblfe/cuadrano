"use client";
import { useEffect } from "react";

/** App instalable: registra el service worker (public/sw.js) y guarda el aviso de instalación del navegador para que
 *  /instalar pueda ofrecer el botón aunque el evento llegue antes de abrir esa página. */
type Aviso = Event & { prompt: () => Promise<void>; userChoice: Promise<{ outcome: "accepted" | "dismissed" }> };
declare global { interface Window { __cuadranoInstalar?: Aviso | null } }

export function PWA() {
  useEffect(() => {
    if ("serviceWorker" in navigator && (location.protocol === "https:" || location.hostname === "localhost"))
      navigator.serviceWorker.register("/sw.js").catch(() => { /* sin SW la app funciona igual */ });
    const listo = (e: Event) => { e.preventDefault(); window.__cuadranoInstalar = e as Aviso; window.dispatchEvent(new Event("cuadrano:instalable")); };
    const hecho = () => { window.__cuadranoInstalar = null; window.dispatchEvent(new Event("cuadrano:instalada")); };
    window.addEventListener("beforeinstallprompt", listo); window.addEventListener("appinstalled", hecho);
    return () => { window.removeEventListener("beforeinstallprompt", listo); window.removeEventListener("appinstalled", hecho); };
  }, []);
  return null;
}
