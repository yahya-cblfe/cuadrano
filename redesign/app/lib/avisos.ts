// Preferencia «Avisos de facturas recurrentes». Solo en este navegador (localStorage) hasta que el backend tenga un campo propio. Por defecto: activado.
const K = "cuadrano-avisos-recurrentes";
export const avisosActivos = (): boolean => { try { return localStorage.getItem(K) !== "off"; } catch { return true; } };
export const setAvisosActivos = (on: boolean) => { try { localStorage.setItem(K, on ? "on" : "off"); } catch { /* sin almacenamiento: se ignora */ } };
