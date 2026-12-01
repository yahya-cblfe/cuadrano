"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import { AuthFrame } from "@/components/Auth";

type Donde = "instalada" | "ios" | "boton" | "chrome" | "otro";

/** /instalar (sin sesión, enlazada desde cuadrano.com): instala la app desde el navegador. Chrome y Edge (Android, Windows,
 *  Mac, Linux) dan el botón «Instalar»; en iPhone/iPad se explica «Añadir a pantalla de inicio»; si ya está instalada, se dice. */
export default function Instalar() {
  const [donde, setDonde] = useState<Donde>("otro");
  const [hecho, setHecho] = useState(false);
  useEffect(() => {
    const ua = navigator.userAgent;
    const calcular = (): Donde => {
      if (matchMedia("(display-mode: standalone)").matches || (navigator as Navigator & { standalone?: boolean }).standalone) return "instalada";
      if (/iPhone|iPad|iPod/.test(ua) || (/Macintosh/.test(ua) && navigator.maxTouchPoints > 1)) return "ios";
      if (window.__cuadranoInstalar) return "boton";
      return /Chrome|Chromium|Edg\//.test(ua) ? "chrome" : "otro";
    };
    setDonde(calcular());
    const f = () => setDonde(calcular()), g = () => setHecho(true);
    window.addEventListener("cuadrano:instalable", f); window.addEventListener("cuadrano:instalada", g);
    return () => { window.removeEventListener("cuadrano:instalable", f); window.removeEventListener("cuadrano:instalada", g); };
  }, []);
  const instalar = async () => {
    const a = window.__cuadranoInstalar; if (!a) return;
    await a.prompt();
    const { outcome } = await a.userChoice;
    if (outcome === "accepted") setHecho(true);
    window.__cuadranoInstalar = null;
  };
  return (<AuthFrame title="Instala Cuadrano">
    {hecho || donde === "instalada" ? (<>
      <p>Ya tienes Cuadrano instalada. Ábrela desde tu pantalla de inicio o tu escritorio.</p>
      <Link className="btn block" href="/">Abrir Cuadrano</Link></>)
    : donde === "boton" ? (<>
      <p className="muted">Se abre como una app más, con su icono y a pantalla completa.</p>
      <button className="btn block" onClick={instalar}>Instalar la app</button></>)
    : donde === "ios" ? (<>
      <ol className="steps"><li>Abre esta página en <b>Safari</b>.</li><li>Pulsa <b>Compartir</b> (el cuadrado con la flecha).</li><li>Elige <b>Añadir a pantalla de inicio</b>.</li></ol></>)
    : donde === "chrome" ? (<>
      <p className="muted">Busca el icono de instalar en la barra de direcciones, o abre el menú ⋮ y pulsa <b>Instalar Cuadrano</b> (en el móvil: <b>Añadir a pantalla de inicio</b>).</p></>)
    : (<p className="muted">Abre esta página en <b>Chrome</b> o <b>Edge</b> para instalarla. En iPhone, en <b>Safari</b>.</p>)}
    <p className="small center"><Link href="/">Entrar</Link> · <Link href="/registro?plan=free">Crear cuenta</Link></p>
  </AuthFrame>);
}
