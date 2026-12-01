// Memoria de la app (solo en este navegador, mientras la pestaña esté abierta):
//  - peticiones GET: una sola a la vez por ruta y la respuesta vale unos segundos (Inicio pedía /me tres veces);
//  - lo último que vio cada pantalla (useLoad): al volver se enseña al momento y se refresca por detrás.
// Cualquier escritura, una subida o un escaneo terminado (evento cuadrano:refresh) la vacía; entrar o salir también.
const TTL = 15_000;
const MAX = 200;
const peticiones = new Map<string, { t: number; v: Promise<unknown> }>();
export const pantallas = new Map<string, unknown>();

/** Rutas que se consultan en bucle (progreso del escaneo, estado de «Restaurar»): nunca de memoria. */
const SIEMPRE_NUEVA = /^\/(jobs\/|sources\/google\/scan|undetected\/[^/?]+(\?|$))/;

const recorta = (m: Map<string, unknown>) => { while (m.size > MAX) m.delete(m.keys().next().value as string); };

export function deMemoria<T>(clave: string, ruta: string, pedir: () => Promise<T>): Promise<T> {
  if (SIEMPRE_NUEVA.test(ruta)) return pedir();
  const hit = peticiones.get(clave);
  if (hit && Date.now() - hit.t < TTL) return hit.v.then((v) => structuredClone(v)) as Promise<T>;
  const v = pedir();
  peticiones.set(clave, { t: Date.now(), v });
  v.catch(() => peticiones.delete(clave));
  recorta(peticiones as Map<string, unknown>);
  return v.then((x) => structuredClone(x));
}

/** Tras escribir algo: lo que había en memoria ya no vale. */
export function olvidarPeticiones() { peticiones.clear(); }

/** Al entrar o salir de la cuenta: nada de la sesión anterior. */
export function olvidarTodo() { peticiones.clear(); pantallas.clear(); }

export function guardarPantalla(clave: string, v: unknown) { pantallas.set(clave, v); recorta(pantallas); }

if (typeof window !== "undefined") window.addEventListener("cuadrano:refresh", olvidarPeticiones);
