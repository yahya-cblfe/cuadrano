"use client";
import { useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import { deSubida, mostrarNuevas } from "@/lib/nuevas";

/** Arrastrar facturas a cualquier pantalla: al entrar con archivos se ve «Suelta para subir…»; al soltar se suben (como
 *  «+ Subir factura») y un aviso dice cuántas entraron y por qué no las demás. Las pantallas se refrescan solas
 *  (evento cuadrano:refresh). Solo reacciona a archivos, no a texto o enlaces arrastrados dentro de la página. */
export function SoltarArchivos() {
  const [encima, setEncima] = useState<number | null>(null);   // nº de archivos que se arrastran (null = nada)
  const [aviso, setAviso] = useState<{ t: string; list?: string[] } | null>(null);
  const capas = useRef(0);   // dragenter/dragleave llegan por cada elemento hijo: se cuentan para saber cuándo sale de verdad
  useEffect(() => {
    const conArchivos = (e: DragEvent) => !!e.dataTransfer && Array.from(e.dataTransfer.types).includes("Files");
    const entra = (e: DragEvent) => { if (!conArchivos(e)) return; e.preventDefault(); capas.current += 1; setEncima(e.dataTransfer!.items?.length || 1); };
    const sobre = (e: DragEvent) => { if (conArchivos(e)) { e.preventDefault(); e.dataTransfer!.dropEffect = "copy"; } };
    const sale = (e: DragEvent) => { if (!conArchivos(e)) return; capas.current = Math.max(0, capas.current - 1); if (!capas.current) setEncima(null); };
    const suelta = async (e: DragEvent) => {
      if (!conArchivos(e)) return;
      e.preventDefault(); capas.current = 0; setEncima(null);
      await sube(Array.from(e.dataTransfer!.files || []));
    };
    /** También «+ Subir» de la cabecera (evento cuadrano:subir con los archivos elegidos). */
    const elegidos = (e: Event) => { sube((e as CustomEvent<File[]>).detail ?? []); };
    const sube = async (files: File[]) => {
      if (!files.length) return;
      setAviso({ t: `Subiendo ${files.length} ${files.length === 1 ? "archivo" : "archivos"}…` });
      try {
        const r = await api.upload(files);
        const fuera = r.skipped ?? [], ok = files.length - fuera.length, nuevas = deSubida(r.items);
        if (nuevas) mostrarNuevas(nuevas);
        if (fuera.length) setAviso({ t: ok > 0 ? `Subidas ${ok} de ${files.length}. Estas no:` : `No hemos guardado ${fuera.length === 1 ? "el archivo" : "los archivos"}:`,
          list: fuera.map((x) => `${x.name}: ${x.reason}`) });
        else setAviso(nuevas ? null : { t: `Subidas ${ok} de ${files.length}. Las procesamos ahora mismo.` });
        window.dispatchEvent(new Event("cuadrano:refresh"));
      } catch (err) { setAviso({ t: (err as Error).message || "No se han podido subir." }); }
    };
    window.addEventListener("dragenter", entra); window.addEventListener("dragover", sobre);
    window.addEventListener("dragleave", sale); window.addEventListener("drop", suelta); window.addEventListener("cuadrano:subir", elegidos);
    return () => { window.removeEventListener("dragenter", entra); window.removeEventListener("dragover", sobre);
      window.removeEventListener("dragleave", sale); window.removeEventListener("drop", suelta); window.removeEventListener("cuadrano:subir", elegidos); };
  }, []);
  useEffect(() => { if (!aviso || aviso.t.startsWith("Subiendo") || aviso.list?.length) return; const t = setTimeout(() => setAviso(null), 5000); return () => clearTimeout(t); }, [aviso]);
  return (<>
    {encima !== null && (<div className="soltar" role="presentation"><div className="soltar-caja">
      <svg width="40" height="40" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true"><path d="M12 16V4M7 9l5-5 5 5M4 16v4h16v-4" /></svg>
      <strong>Suelta para subir {encima === 1 ? "la factura" : `${encima} archivos`}</strong>
      <span className="muted small">PDF, fotos, hojas de cálculo o XML. Las leemos y clasificamos por ti.</span></div></div>)}
    {aviso && (<div className="toast" role="status">{aviso.t}
      {aviso.list?.length ? <ul className="small" style={{ margin: "4px 0 0", paddingLeft: 18 }}>{aviso.list.map((x) => <li key={x}>{x}</li>)}</ul> : null}
      {!aviso.t.startsWith("Subiendo") && <button onClick={() => setAviso(null)}>Cerrar</button>}</div>)}
  </>);
}
