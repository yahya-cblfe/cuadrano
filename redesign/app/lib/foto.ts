/** Fotos de facturas hechas con el móvil: suelen pesar 4-12 MB y se suben por datos móviles. Antes de subirlas se
 *  reducen a 2400 px por el lado largo en JPEG (de sobra para que la IA lea importes y NIF) y se nombran con la fecha
 *  (foto-AAAAMMDD-HHMMSS.jpg; iPhone llama «image.jpg» a todas). Si algo falla (HEIC en un navegador que no lo abre, poca
 *  memoria…), se sube la original tal cual: reducir nunca impide subir. */
const LADO = 2400, CALIDAD = 0.85, MINIMO = 1_500_000;
const REDUCIBLES = ["image/jpeg", "image/png", "image/webp"];

export function nombreFoto(d = new Date(), ext = "jpg"): string {
  const p = (n: number) => String(n).padStart(2, "0");
  return `foto-${d.getFullYear()}${p(d.getMonth() + 1)}${p(d.getDate())}-${p(d.getHours())}${p(d.getMinutes())}${p(d.getSeconds())}.${ext}`;
}

/** Extensión de la foto: la del nombre si es una de imagen; si no (nombre sin punto o raro), la del tipo MIME. */
export function extension(f: { name: string; type: string }): string {
  const n = f.name.includes(".") ? f.name.split(".").pop()!.toLowerCase() : "";
  const porTipo: Record<string, string> = { "image/jpeg": "jpg", "image/png": "png", "image/webp": "webp", "image/heic": "heic", "image/heif": "heic", "image/tiff": "tif" };
  const e = ["jpg", "jpeg", "png", "webp", "heic", "tif", "tiff"].includes(n) ? n : porTipo[f.type] || "jpg";
  return e === "jpeg" ? "jpg" : e;
}

/** Medidas finales manteniendo la proporción (sin agrandar nunca). */
export function medidas(w: number, h: number, lado = LADO): [number, number] {
  const k = Math.min(1, lado / Math.max(w, h));
  return [Math.round(w * k), Math.round(h * k)];
}

export async function prepararFoto(f: File): Promise<File> {
  const ext = extension(f);
  const original = new File([f], nombreFoto(new Date(), ext), { type: f.type, lastModified: f.lastModified });
  if (!REDUCIBLES.includes(f.type) || f.size < MINIMO || typeof createImageBitmap !== "function") return original;
  try {
    const bmp = await createImageBitmap(f, { imageOrientation: "from-image" });   // respeta el giro de la foto (EXIF)
    const [w, h] = medidas(bmp.width, bmp.height);
    const lienzo = document.createElement("canvas");
    lienzo.width = w; lienzo.height = h;
    const ctx = lienzo.getContext("2d");
    if (!ctx) { bmp.close(); return original; }
    ctx.fillStyle = "#fff"; ctx.fillRect(0, 0, w, h);   // un PNG con transparencia no sale negro
    ctx.drawImage(bmp, 0, 0, w, h); bmp.close();
    const blob = await new Promise<Blob | null>((ok) => lienzo.toBlob(ok, "image/jpeg", CALIDAD));
    if (!blob || blob.size >= f.size) return original;
    return new File([blob], nombreFoto(), { type: "image/jpeg", lastModified: Date.now() });
  } catch {
    return original;
  }
}
