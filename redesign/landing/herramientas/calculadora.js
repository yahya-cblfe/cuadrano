/* Calculadora del modelo 303 y del 130. Solo el navegador: nada de lo que se escribe se envía.
   Casilla 13 (art. 110.3.c del Reglamento del IRPF), instrucciones de la AEAT del modelo 130:
   https://sede.agenciatributaria.gob.es/Sede/impuestos-tasas/impuesto-sobre-renta-personas-fisicas/modelo-130-irpf-autonomos-profesionales-estimacion-directa-fraccionado_/instrucciones.html
   Igual o inferior a 9.000 € → 100; de 9.000,01 a 10.000 → 75; de 10.000,01 a 11.000 → 50;
   de 11.000,01 a 12.000 → 25; por encima → 0. Sin actividad el año anterior, el rendimiento es 0 € (100 €).
   Plazos: misma regla que ui.data.plazo (día 20, el 4T el 30 de enero; sábado o domingo → lunes).
   Los festivos nacionales no se mueven. */

export function redondear(n) {
  if (typeof n === "string") n = n.trim().replace(/\s/g, "").replace(",", ".");
  const v = Number(n);
  if (!Number.isFinite(v)) return 0;
  return Math.round(v * 100 + (v >= 0 ? 1e-8 : -1e-8)) / 100;
}

export function casilla13(neto) {
  if (neto === null || neto === undefined || neto === "") return 100;
  const c = Math.round(redondear(neto) * 100);
  if (c <= 900000) return 100;
  if (c <= 1000000) return 75;
  if (c <= 1100000) return 50;
  if (c <= 1200000) return 25;
  return 0;
}

function diaUTC(y, m, d) {
  return new Date(Date.UTC(y, m - 1, d));
}

function desdeUTC(dt) {
  return { y: dt.getUTCFullYear(), m: dt.getUTCMonth() + 1, d: dt.getUTCDate() };
}

export function iso(f) {
  const p = (n) => String(n).padStart(2, "0");
  return `${f.y}-${p(f.m)}-${p(f.d)}`;
}

export function cmpFecha(a, b) {
  return a.y - b.y || a.m - b.m || a.d - b.d;
}

/** Último día del plazo del trimestre q de y. Sábado (6) o domingo (0) → lunes. */
export function plazo(y, q) {
  const nominal = q === 4 ? { y: y + 1, m: 1, d: 30 } : { y, m: 3 * q + 1, d: 20 };
  const wd = diaUTC(nominal.y, nominal.m, nominal.d).getUTCDay();
  if (wd !== 0 && wd !== 6) return nominal;
  const dt = diaUTC(nominal.y, nominal.m, nominal.d);
  dt.setUTCDate(dt.getUTCDate() + (wd === 6 ? 2 : 1));
  return desdeUTC(dt);
}

export function hoyMadrid(ahora = new Date()) {
  const [y, m, d] = new Intl.DateTimeFormat("en-CA", {
    timeZone: "Europe/Madrid", year: "numeric", month: "2-digit", day: "2-digit",
  }).format(ahora).split("-").map(Number);
  return { y, m, d };
}

export function trimestreEnCurso(hoy) {
  return { y: hoy.y, q: Math.floor((hoy.m - 1) / 3) + 1 };
}

/** Próximo plazo del 303/130 que todavía no ha pasado (el mismo día cuenta). */
export function siguientePlazo(hoy) {
  let y = hoy.y;
  let q = Math.floor((hoy.m - 1) / 3);
  if (q === 0) { y -= 1; q = 4; }
  let fecha = plazo(y, q);
  if (cmpFecha(fecha, hoy) < 0) {
    if (q < 4) q += 1;
    else { y += 1; q = 1; }
    fecha = plazo(y, q);
  }
  return { y, q, fecha };
}

export function retencion({ base21 = 0, base10 = 0, base4 = 0, tipo = 0, manual = null } = {}) {
  if (manual !== null && manual !== undefined && manual !== "") return redondear(manual);
  const base = redondear(base21) + redondear(base10) + redondear(base4);
  return redondear(base * (Number(tipo) || 0) / 100);
}

function linea(id, texto, importe) {
  return { id, texto, importe: redondear(importe) };
}

export function calcular303({
  q = 1, base21 = 0, base10 = 0, base4 = 0, base0 = 0, ivaSoportado = 0, compensar = 0,
} = {}) {
  const b21 = redondear(base21), b10 = redondear(base10), b4 = redondear(base4), b0 = redondear(base0);
  const c21 = redondear(b21 * 0.21), c10 = redondear(b10 * 0.10), c4 = redondear(b4 * 0.04);
  const devengado = redondear(c21 + c10 + c4);
  const soportado = redondear(ivaSoportado);
  const aCompensar = redondear(compensar);
  const regimen = redondear(devengado - soportado);
  const resultado = redondear(regimen - aCompensar);
  const trimestre = Number(q);
  let situacion = "cero";
  if (resultado > 0) situacion = "ingresar";
  else if (resultado < 0) situacion = trimestre === 4 ? "elegir" : "compensar";
  return {
    q: trimestre,
    lineas: [
      linea("01", "Base al 4 %", b4),
      linea("03", "Cuota al 4 %", c4),
      linea("04", "Base al 10 %", b10),
      linea("06", "Cuota al 10 %", c10),
      linea("07", "Base al 21 %", b21),
      linea("09", "Cuota al 21 %", c21),
      linea(null, "Base al 0 % (sin cuota en el régimen general)", b0),
      linea("27", "Total cuota devengada", devengado),
      linea("29", "Cuota soportada deducible", soportado),
      linea("45", "Total a deducir", soportado),
      linea("46", "Resultado del régimen general", regimen),
      linea("78", "A compensar de periodos anteriores", aCompensar),
      linea("71", "Resultado de la liquidación", resultado),
    ],
    devengado, soportado, aCompensar, resultado, situacion,
  };
}

export function calcular130({
  q = 1, base21 = 0, base10 = 0, base4 = 0, base0 = 0, gastos = 0, retencion: retTrim = 0,
  ytdIngresos = 0, ytdGastos = 0, ytdRetenciones = 0, ytdPagado = 0, netoAnterior = 0, profesional70 = false,
} = {}) {
  const trimestre = Number(q);
  const ingTrim = redondear(redondear(base21) + redondear(base10) + redondear(base4) + redondear(base0));
  const gasTrim = redondear(gastos);
  const retT = redondear(retTrim);
  const primero = trimestre === 1;
  const ingresos = redondear(ingTrim + (primero ? 0 : redondear(ytdIngresos)));
  const gastosYtd = redondear(gasTrim + (primero ? 0 : redondear(ytdGastos)));
  const retenciones = redondear(retT + (primero ? 0 : redondear(ytdRetenciones)));
  const pagado = primero ? 0 : redondear(ytdPagado);
  const neto = redondear(ingresos - gastosYtd);
  const veinte = neto > 0 ? redondear(neto * 0.2) : 0;
  const previo = redondear(veinte - pagado - retenciones);
  const c13 = netoAnterior === null || netoAnterior === "" ? 0 : casilla13(netoAnterior);   // sin dato, sin minoración (no se regala)
  const liquidacion = redondear(previo - c13);
  const aIngresar = liquidacion > 0 ? liquidacion : 0;
  return {
    q: trimestre,
    lineas: [
      linea("01", "Ingresos computables", ingresos),
      linea("02", "Gastos deducibles", gastosYtd),
      linea("03", "Rendimiento neto", neto),
      linea("04", "20 % del rendimiento neto (mínimo 0)", veinte),
      linea("05", "Pagos fraccionados de trimestres anteriores", pagado),
      linea("06", "Retenciones e ingresos a cuenta", retenciones),
      linea("07", "Pago fraccionado previo", previo),
      linea("13", "Minoración por rendimientos del año anterior", c13),
      linea("19", "Resultado a ingresar", aIngresar),
    ],
    ingresos, gastos: gastosYtd, neto, veinte, pagado, retenciones, previo, casilla13: c13, liquidacion, aIngresar,
    aviso70: !!profesional70,
  };
}

const MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"];

export function fechaLarga(f) {
  return `${f.d} de ${MESES[f.m - 1]} de ${f.y}`;
}

function euros(n) {
  return redondear(n).toLocaleString("es-ES", { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + " €";
}

function leer(form, name) {
  const el = form.elements[name];
  return el ? el.value : "";
}

export function init(doc) {
  const form = doc.getElementById("calc");
  if (!form || form.dataset.listo) return;
  form.dataset.listo = "1";
  const hoy = hoyMadrid();
  const curso = trimestreEnCurso(hoy);
  form.elements.q.value = String(curso.q);
  form.elements.anio.value = String(curso.y);
  const ponerAnio = () => { for (const o of form.elements.q.options) o.textContent = `${o.value}T ${form.elements.anio.value || curso.y}`; };
  ponerAnio(); form.elements.anio.addEventListener("input", ponerAnio);
  const sig = siguientePlazo(hoy);
  const plazoEl = doc.getElementById("proximo-plazo");
  if (plazoEl) {
    plazoEl.textContent = `Próximo plazo: ${fechaLarga(sig.fecha)} (${sig.q}T ${sig.y}).`;
  }

  const pintar = () => {
    const q = Number(leer(form, "q")) || 1;
    const anio = Number(leer(form, "anio")) || hoy.y;
    const bases = {
      base21: leer(form, "base21"), base10: leer(form, "base10"), base4: leer(form, "base4"), base0: leer(form, "base0"),
    };
    const modo = leer(form, "retmodo") || "15";
    const ret = retencion({
      ...bases,
      tipo: modo === "manual" ? 0 : Number(modo),
      manual: modo === "manual" ? leer(form, "retmanual") : null,
    });
    const ytd = doc.getElementById("ytd");
    if (ytd) ytd.hidden = q === 1;
    const manual = doc.getElementById("ret-manual-wrap");
    if (manual) manual.hidden = modo !== "manual";
    const m303 = calcular303({ q, ...bases, ivaSoportado: leer(form, "iva"), compensar: leer(form, "compensar") });
    const m130 = calcular130({
      q, ...bases, gastos: leer(form, "gastos"), retencion: ret,
      ytdIngresos: leer(form, "ytdIng"), ytdGastos: leer(form, "ytdGas"),
      ytdRetenciones: leer(form, "ytdRet"), ytdPagado: leer(form, "ytd130"),
      netoAnterior: leer(form, "netoAnterior").trim() === "" ? null : leer(form, "netoAnterior"), profesional70: leer(form, "prof") === "si",
    });
    const elegir = doc.querySelector("input[name=cuatro]:checked");
    const devolver = m303.situacion === "elegir" && elegir && elegir.value === "devolver";
    pintarModelo(doc.getElementById("res-303"), "IVA · modelo 303", texto303(m303, devolver), m303.lineas);
    const eleccion = doc.getElementById("cuatro");
    if (eleccion) eleccion.hidden = m303.situacion !== "elegir";
    pintarModelo(doc.getElementById("res-130"), "IRPF · modelo 130", texto130(m130), m130.lineas);
    const aviso = doc.getElementById("aviso-70");
    if (aviso) aviso.hidden = !m130.aviso70;
    const delTrim = doc.getElementById("plazo-trimestre");
    const fin = plazo(anio, q);
    if (delTrim) delTrim.textContent = `Se presentan hasta el ${fechaLarga(fin)}.`;
    if (plazoEl) plazoEl.hidden = iso(fin) === iso(sig.fecha);   // el próximo plazo solo si es otro
  };

  form.addEventListener("input", pintar);
  form.addEventListener("change", pintar);
  pintar();

  const aviso = doc.getElementById("aviso");
  if (aviso) aviso.addEventListener("submit", (ev) => enviarAviso(ev, doc));
}

function texto303(m, devolver) {
  const n = euros(Math.abs(m.resultado));
  if (m.situacion === "ingresar") return `${n}<small>a pagar</small>`;
  if (m.situacion === "compensar") return `${n}<small>a tu favor (a compensar)</small>`;
  if (m.situacion === "elegir") return `${n}<small>${devolver ? "a devolver" : "a tu favor (a compensar)"}</small>`;
  return `${euros(0)}<small>nada que pagar</small>`;
}

function texto130(m) {
  return m.aIngresar > 0 ? `${euros(m.aIngresar)}<small>a pagar</small>` : `${euros(0)}<small>nada que pagar</small>`;
}

function pintarModelo(raiz, titulo, gran, lineas) {
  if (!raiz) return;
  const ul = lineas.map((l) => {
    const id = l.id ? `[${l.id}] ` : "";
    return `<li><span>${id}${l.texto}</span><b>${euros(l.importe)}</b></li>`;
  }).join("");
  const abierto = raiz.querySelector("details")?.open ? " open" : "";   // «Ver casillas» sigue abierto al recalcular
  raiz.innerHTML = `<h2>${titulo}</h2><p class="resbig">${gran}</p><details${abierto}><summary>Ver casillas</summary><ul class="casillas">${ul}</ul></details>`;
}

async function enviarAviso(ev, doc) {
  ev.preventDefault();
  const form = ev.currentTarget;
  const estado = doc.getElementById("aviso-estado");
  const email = (form.elements.email.value || "").trim();
  const ok = form.elements.consentimiento.checked;
  if (!ok) {
    if (estado) estado.textContent = "Marca la casilla para poder avisarte.";
    return;
  }
  if (estado) estado.textContent = "Enviando…";
  try {
    const r = await fetch("https://api.cuadrano.com/v1/recordatorio-plazo", {
      method: "POST",
      headers: { "Content-Type": "application/json", "Accept": "application/json" },
      body: JSON.stringify({ email, consentimiento: true }),
    });
    const data = await r.json().catch(() => ({}));
    if (!r.ok) {
      if (estado) estado.textContent = (data.error && data.error.message_es) || "No se ha podido apuntar el aviso.";
      return;
    }
    if (estado) {
      estado.textContent = data.estado === "ya_confirmado"
        ? "Ese correo ya está confirmado. Te avisaremos 7 días antes de cada plazo."
        : "Te hemos enviado un correo para confirmar. Hasta que no pulses el enlace, no te escribiremos.";
    }
    form.reset();
  } catch {
    if (estado) estado.textContent = "No se ha podido conectar. Inténtalo de nuevo en unos minutos.";
  }
}

if (typeof document !== "undefined") init(document);
