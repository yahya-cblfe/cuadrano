// «Mejorar a Pro» (components/MejorarPro): la API lo lanza cuando una acción del usuario choca con el plan o un límite.
export interface Mejorar { code: string; message: string }
export const EV_MEJORAR = "cuadrano:mejorar";
export const CODIGOS_MEJORAR = new Set(["plan_required", "upload_limit", "scan_limit", "reread_limit"]);
export const pedirMejorar = (code: string, message: string) => {
  if (typeof window !== "undefined" && CODIGOS_MEJORAR.has(code)) window.dispatchEvent(new CustomEvent<Mejorar>(EV_MEJORAR, { detail: { code, message } }));
};
