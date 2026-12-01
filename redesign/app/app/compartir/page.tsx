"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import { Shell } from "@/components/Shell";

/** «Compartir con Cuadrano» (Android, app instalada): el service worker guarda los archivos compartidos y aquí se suben con
 *  la sesión del usuario, por el camino de siempre (SoltarArchivos: aviso y refresco). */
export default function Compartir() {
  const [msg, setMsg] = useState("Preparando lo que has compartido…");
  useEffect(() => {
    (async () => {
      try {
        const c = await caches.open("cuadrano-compartido");
        const files: File[] = [];
        for (const req of await c.keys()) {
          const r = await c.match(req); if (!r) continue;
          const nombre = decodeURIComponent(r.headers.get("X-Nombre") || "archivo");
          files.push(new File([await r.blob()], nombre, { type: r.headers.get("Content-Type") || "" }));
          await c.delete(req);
        }
        if (!files.length) { setMsg("No ha llegado ningún archivo. Prueba a compartirlo otra vez."); return; }
        setTimeout(() => window.dispatchEvent(new CustomEvent("cuadrano:subir", { detail: files })), 50);   // ya escucha SoltarArchivos
        setMsg(files.length === 1 ? "Subiendo la factura…" : `Subiendo ${files.length} archivos…`);
      } catch { setMsg("No hemos podido leer lo compartido. Súbelo con «+»."); }
    })();
  }, []);
  return <Shell><h1 className="h1">Compartido</h1><p className="muted" role="status">{msg}</p><p><Link className="btn ghost" href="/facturas">Ver mis facturas</Link></p></Shell>;
}
