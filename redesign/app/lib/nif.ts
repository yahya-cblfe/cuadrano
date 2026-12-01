/** NIF / CIF helpers shared by registration, the NIF step and Ajustes. */
const LETRAS = "TRWAGMYFPDXBNJZSQVHLCKE";
export const NIF_ERROR = "NIF/CIF no válido";
/** Backend codes that mean the same inline field error (PATCH /me 400 invalid_nif; register 422 nif_invalid). */
export const isNifError = (e: unknown) => { const c = (e as { code?: string })?.code; return c === "invalid_nif" || c === "nif_invalid"; };
/** Uppercase, strip spaces/dashes/dots and a leading country prefix "ES". */
export const normNif = (v: string) => { const s = (v || "").toUpperCase().replace(/[\s.\-]/g, ""); return s.startsWith("ES") && s.length > 9 ? s.slice(2) : s; };
const dniOk = (num: string, letra: string) => LETRAS[Number(num) % 23] === letra;
function cifOk(s: string): boolean {
  if (!/^[ABCDEFGHJNPQRSUVW]\d{7}[0-9A-J]$/.test(s)) return false;
  const d = s.slice(1, 8);
  let sum = 0;
  for (let i = 0; i < 7; i++) {
    const n = Number(d[i]);
    if (i % 2 === 0) { const x = n * 2; sum += Math.floor(x / 10) + (x % 10); } else sum += n;   // odd positions (1st, 3rd…) doubled
  }
  const c = (10 - (sum % 10)) % 10, ctrl = s[8], letra = "JABCDEFGHI"[c];
  if ("PQRSNW".includes(s[0])) return ctrl === letra;          // always a letter
  if ("ABEH".includes(s[0])) return ctrl === String(c);        // always a digit
  return ctrl === String(c) || ctrl === letra;
}
/** DNI-NIF (8 digits + letter), NIE (X/Y/Z + 7 digits + letter) or CIF. Expects or normalises the raw input. */
export function nifValido(raw: string): boolean {
  const s = normNif(raw);
  if (/^\d{8}[A-Z]$/.test(s)) return dniOk(s.slice(0, 8), s[8]);
  if (/^[XYZ]\d{7}[A-Z]$/.test(s)) return dniOk("XYZ".indexOf(s[0]) + s.slice(1, 8), s[8]);
  return cifOk(s);
}
/** 409 nif_taken (sign-up, /nif step, PATCH /me/fiscal): inline message under the NIF field, or "" for other errors. */
export const nifTakenMsg = (e: unknown): string => {
  const x = e as { code?: string; message?: string };
  return x?.code === "nif_taken" ? (x.message || "Este NIF/CIF ya está registrado en otra cuenta.") : "";
};
