import assert from "node:assert/strict";
import test from "node:test";
import {
  calcular130, calcular303, casilla13, iso, plazo, retencion, siguientePlazo,
} from "./calculadora.js";

function euros(m, id) {
  const l = m.lineas.find((x) => x.id === id);
  assert.ok(l, id);
  return l.importe;
}

test("303: un tipo, mezcla, compensación y negativo en 3T frente a 4T", () => {
  const solo21 = calcular303({ q: 1, base21: 1000 });
  assert.equal(euros(solo21, "07"), 1000);
  assert.equal(euros(solo21, "09"), 210);
  assert.equal(solo21.devengado, 210);
  assert.equal(solo21.resultado, 210);
  assert.equal(solo21.situacion, "ingresar");

  const solo10 = calcular303({ q: 2, base10: 1000 });
  assert.equal(euros(solo10, "04"), 1000);
  assert.equal(euros(solo10, "06"), 100);
  assert.equal(solo10.resultado, 100);

  const solo4 = calcular303({ q: 2, base4: 1000 });
  assert.equal(euros(solo4, "01"), 1000);
  assert.equal(euros(solo4, "03"), 40);
  assert.equal(solo4.resultado, 40);

  const mix = calcular303({ q: 1, base21: 1000, base10: 500, base4: 250, base0: 100 });
  assert.equal(mix.devengado, 270);
  assert.equal(mix.lineas.find((l) => l.id === null).importe, 100);
  assert.equal(mix.resultado, 270);
  assert.equal(mix.situacion, "ingresar");

  const lleva = calcular303({ q: 2, base21: 1000, ivaSoportado: 50, compensar: 30 });
  assert.equal(euros(lleva, "27"), 210);
  assert.equal(euros(lleva, "45"), 50);
  assert.equal(euros(lleva, "46"), 160);
  assert.equal(euros(lleva, "78"), 30);
  assert.equal(lleva.resultado, 130);
  assert.equal(lleva.situacion, "ingresar");

  const neg3 = calcular303({ q: 3, base21: 100, ivaSoportado: 250 });
  assert.equal(neg3.resultado, -229);
  assert.equal(neg3.situacion, "compensar");

  const neg4 = calcular303({ q: 4, base21: 100, ivaSoportado: 250 });
  assert.equal(neg4.resultado, -229);
  assert.equal(neg4.situacion, "elegir");

  assert.equal(calcular303({ q: 1 }).situacion, "cero");
  assert.equal(calcular303({ q: 1, base21: 10.1 }).devengado, 2.12);
});

test("130: 1T, acumulado del 3T, retenciones por encima del 20 % y casilla 13", () => {
  const t1 = calcular130({
    q: 1, base21: 10000, gastos: 4000, netoAnterior: 0,
    ytdIngresos: 99999, ytdGastos: 99999, ytdRetenciones: 99999, ytdPagado: 99999,
  });
  assert.equal(euros(t1, "01"), 10000);
  assert.equal(euros(t1, "02"), 4000);
  assert.equal(euros(t1, "04"), 1200);
  assert.equal(euros(t1, "05"), 0);
  assert.equal(t1.casilla13, 100);
  assert.equal(t1.aIngresar, 1100);

  const t3 = calcular130({
    q: 3, base21: 8000, base10: 2000, gastos: 2000,
    ytdIngresos: 20000, ytdGastos: 8000, ytdRetenciones: 500, ytdPagado: 1500, netoAnterior: 9500,
  });
  assert.equal(t3.ingresos, 30000);
  assert.equal(t3.gastos, 10000);
  assert.equal(t3.veinte, 4000);
  assert.equal(t3.casilla13, 75);
  assert.equal(t3.aIngresar, 1925);

  const cero = calcular130({ q: 2, base21: 1000, retencion: 500, netoAnterior: 20000 });
  assert.equal(cero.veinte, 200);
  assert.equal(cero.liquidacion, -300);
  assert.equal(cero.aIngresar, 0);

  assert.equal(casilla13(0), 100);
  assert.equal(casilla13(9000), 100);
  assert.equal(casilla13(9000.01), 75);
  assert.equal(casilla13(10000), 75);
  assert.equal(casilla13(10000.01), 50);
  assert.equal(casilla13(11000), 50);
  assert.equal(casilla13(11000.01), 25);
  assert.equal(casilla13(12000), 25);
  assert.equal(casilla13(12000.01), 0);
  assert.equal(casilla13(50000), 0);
  assert.equal(casilla13(""), 100);

  for (const [neto, minoracion] of [[9000, 100], [9000.01, 75], [12000, 25], [12000.01, 0]]) {
    const r = calcular130({ q: 2, base21: 10000, gastos: 0, netoAnterior: neto });
    assert.equal(r.casilla13, minoracion);
    assert.equal(r.aIngresar, Math.max(0, 2000 - minoracion));
  }
});

test("retención: 15 %, 7 % y 0 % sobre las bases del 21/10/4, o un importe a mano", () => {
  assert.equal(retencion({ base21: 1000, base10: 100, base4: 50, base0: 999, tipo: 15 }), 172.5);
  assert.equal(retencion({ base21: 1000, tipo: 7 }), 70);
  assert.equal(retencion({ base21: 1000, tipo: 0 }), 0);
  assert.equal(retencion({ base21: 1000, tipo: 15, manual: 40 }), 40);
});

test("el aviso del 70 % no cambia la cifra", () => {
  const sinDato = calcular130({ q: 1, base21: 10000, gastos: 4000, netoAnterior: null });
  assert.equal(sinDato.lineas.find((l) => l.id === "13").importe, 0);   // sin el rendimiento del año pasado, sin minoración
  const no = calcular130({ q: 1, base21: 5000, gastos: 1000, netoAnterior: 8000 });
  const si = calcular130({ q: 1, base21: 5000, gastos: 1000, netoAnterior: 8000, profesional70: true });
  assert.equal(si.aIngresar, no.aIngresar);
  assert.equal(si.aviso70, true);
  assert.equal(no.aviso70, false);
});

test("plazos: cada trimestre, sábado y domingo al lunes, 4T el 30 de enero", () => {
  assert.equal(iso(plazo(2026, 1)), "2026-04-20");
  assert.equal(iso(plazo(2026, 2)), "2026-07-20");
  assert.equal(iso(plazo(2026, 3)), "2026-10-20");
  assert.equal(iso(plazo(2025, 4)), "2026-01-30");
  assert.equal(iso(plazo(2024, 1)), "2024-04-22");
  assert.equal(iso(plazo(2025, 1)), "2025-04-21");
  assert.equal(iso(plazo(2026, 4)), "2027-02-01");

  const abierto = siguientePlazo({ y: 2026, m: 4, d: 10 });
  assert.equal(abierto.q, 1);
  assert.equal(iso(abierto.fecha), "2026-04-20");
  const elDia = siguientePlazo({ y: 2026, m: 4, d: 20 });
  assert.equal(iso(elDia.fecha), "2026-04-20");
  const pasado = siguientePlazo({ y: 2026, m: 10, d: 28 });
  assert.equal(pasado.y, 2026);
  assert.equal(pasado.q, 4);
  assert.equal(iso(pasado.fecha), "2027-02-01");
  const enero = siguientePlazo({ y: 2027, m: 1, d: 15 });
  assert.equal(enero.q, 4);
  assert.equal(enero.y, 2026);
  assert.equal(iso(enero.fecha), "2027-02-01");
});
