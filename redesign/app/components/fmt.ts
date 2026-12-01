export const eur = (n: number) => n.toLocaleString("es-ES", { minimumFractionDigits: 2, maximumFractionDigits: 2, useGrouping: "always" } as Intl.NumberFormatOptions) + " €";
export const eur0 = (n: number) => n.toLocaleString("es-ES", { maximumFractionDigits: 0, useGrouping: "always" } as Intl.NumberFormatOptions) + " €";
export const fecha = (d?: string | null) => { const x = d ? new Date(d.slice(0, 10) + "T12:00:00") : null; return x && !isNaN(x.getTime()) ? x.toLocaleDateString("es-ES", { day: "numeric", month: "short" }) : "sin fecha"; };
export const fechaLarga = (d?: string | null) => { const x = d ? new Date(d.slice(0, 10) + "T12:00:00") : null; return x && !isNaN(x.getTime()) ? x.toLocaleDateString("es-ES", { day: "numeric", month: "long", year: "numeric" }) : "sin fecha"; };
export const fuente: Record<string, string> = { imap: "Correo", reenvio: "Reenvío", telegram: "Telegram", subida: "Subida", google: "Gmail/Drive (beta)" };
