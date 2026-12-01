"use client";
import { SoltarArchivos } from "@/components/SoltarArchivos";
import { AvisosBarra } from "@/components/AvisosBarra";
import { NuevasFacturas } from "@/components/NuevasFacturas";
import { MejorarPro } from "@/components/MejorarPro";
import { BotonAnadir, HojaAnadir } from "@/components/Anadir";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";
import { Mark } from "./Logo";
import { api, isMock } from "@/lib/api";
import { cerrarAviso, useEscaneo } from "@/lib/escaneo";

/** Cuatro secciones. Añadir facturas (foto, archivo o buscar en el correo) está siempre a mano: el «+» del centro abajo en
 *  el móvil y «+ Añadir» arriba en el ordenador. El tema se elige en Ajustes → Preferencias. */
const NAV: { href: string; label: string; icon: string }[] = [
  { href: "/", label: "Inicio", icon: "M3 11 12 4l9 7v9h-6v-6H9v6H3z" },
  { href: "/facturas", label: "Facturas", icon: "M6 3h9l4 4v14H6zM9 11h7M9 15h7" },
  { href: "/impuestos", label: "Impuestos", icon: "M4 20V10M10 20V4M16 20v-7M22 20H2" },
  { href: "/ajustes", label: "Ajustes", icon: "M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8zM4 12h2M18 12h2M12 4v2M12 18v2" },
];
const Ico = ({ d, s = 22 }: { d: string; s?: number }) => <svg viewBox="0 0 24 24" width={s} height={s} fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true"><path d={d} /></svg>;

export function Shell({ children }: { children: ReactNode }) {
  const p = usePathname() || "/";
  const [toReview, setToReview] = useState(0);
  const esc = useEscaneo();
  useEffect(() => { api.me().then((m) => { if (m && (m.needsNif ?? !m.nif)) location.replace("/nif" + location.search); }).catch(() => {}); }, []);   // NIF required before using the app
  useEffect(() => {   // contador de Facturas: al navegar y cuando una pantalla confirma/descarta (evento cuadrano:refresh)
    const load = () => api.summary().then((s) => setToReview(s.toReview)).catch(() => {});
    load(); window.addEventListener("cuadrano:refresh", load); return () => window.removeEventListener("cuadrano:refresh", load);
  }, [p]);
  useEffect(() => {   // atajo de la app instalada («Hacer foto»): /?anadir=1 abre la hoja del «+»
    const u = new URL(location.href); if (!u.searchParams.has("anadir")) return;
    u.searchParams.delete("anadir"); history.replaceState(null, "", u.pathname + u.search); setTimeout(() => window.dispatchEvent(new Event("cuadrano:anadir")), 300);
  }, []);
  useEffect(() => { if (!esc.msg) return; const t = setTimeout(cerrarAviso, 6000); return () => clearTimeout(t); }, [esc.msg]);
  const active = (h: string) => (h === "/" ? p === "/" : p.startsWith(h));
  const cuenta = (h: string) => h === "/facturas" && toReview > 0 && <span className="count" aria-label={`${toReview} por revisar`}>{toReview}</span>;
  return (
    <>
      {isMock && <div className="demo">Datos de ejemplo · modo demostración</div>}
      <header className="top"><div className="wrap row">
        <Link href="/" className="brand"><Mark />Cuadrano</Link>
        <nav className="tabs" aria-label="Secciones">
          {NAV.map((n) => (<Link key={n.href} href={n.href} className={active(n.href) ? "on" : ""}>{n.label}{cuenta(n.href)}</Link>))}
        </nav>
        <BotonAnadir />
      </div></header>
      <div className="layout">
        <aside className="side" aria-label="Secciones">{NAV.map((n) => (<Link key={n.href} href={n.href} className={active(n.href) ? "on" : ""}><Ico d={n.icon} s={18} />{n.label}{cuenta(n.href)}</Link>))}</aside>
        <main className="main fadein"><AvisosBarra />{children}</main><NuevasFacturas /><MejorarPro />
      </div>
      <nav className="bottom" aria-label="Secciones">
        {NAV.slice(0, 2).map((n) => (<Link key={n.href} href={n.href} className={active(n.href) ? "on" : ""}><Ico d={n.icon} />{n.label}</Link>))}
        <BotonAnadir fab />
        {NAV.slice(2).map((n) => (<Link key={n.href} href={n.href} className={active(n.href) ? "on" : ""}><Ico d={n.icon} />{n.label}</Link>))}
      </nav>
      <HojaAnadir />
      <SoltarArchivos />
      {esc.msg && <div className="toast" role="status">{esc.msg}{esc.error && <Link href="/ajustes#fuentes" onClick={cerrarAviso}>Ver fuentes</Link>}<button onClick={cerrarAviso}>Cerrar</button></div>}
    </>
  );
}
