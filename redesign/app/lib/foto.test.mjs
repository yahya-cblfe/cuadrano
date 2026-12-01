// node --test redesign/app/lib/foto.test.mjs  (Node 23+: importa el .ts directamente)
import { test } from "node:test";
import assert from "node:assert/strict";
import { extension, medidas, nombreFoto, prepararFoto } from "./foto.ts";

test("extension: del nombre si es de imagen; si no, del tipo", () => {
  assert.equal(extension({ name: "image.JPEG", type: "image/jpeg" }), "jpg");
  assert.equal(extension({ name: "IMG_0001.HEIC", type: "" }), "heic");
  assert.equal(extension({ name: "captura", type: "image/png" }), "png");          // sin punto
  assert.equal(extension({ name: "foto.v2", type: "image/webp" }), "webp");        // punto raro
  assert.equal(extension({ name: "blob", type: "" }), "jpg");
});

test("medidas: 2400 px por el lado largo, misma proporción, nunca agranda", () => {
  assert.deepEqual(medidas(4000, 3000), [2400, 1800]);
  assert.deepEqual(medidas(3024, 4032), [1800, 2400]);   // vertical (iPhone)
  assert.deepEqual(medidas(1200, 900), [1200, 900]);
  assert.deepEqual(medidas(2400, 2400), [2400, 2400]);
});

test("nombreFoto: foto-AAAAMMDD-HHMMSS con ceros", () => {
  assert.equal(nombreFoto(new Date(2026, 0, 5, 9, 3, 7)), "foto-20260105-090307.jpg");
  assert.equal(nombreFoto(new Date(2026, 10, 25, 18, 30, 0), "heic"), "foto-20261125-183000.heic");
});

test("prepararFoto: lo pequeño o no reducible se sube tal cual (solo con nombre nuevo)", async () => {
  const peque = new File([new Uint8Array(1000)], "image.jpg", { type: "image/jpeg" });
  const a = await prepararFoto(peque);
  assert.equal(a.size, 1000); assert.match(a.name, /^foto-\d{8}-\d{6}\.jpg$/);
  const heic = new File([new Uint8Array(3_000_000)], "IMG_0001.HEIC", { type: "image/heic" });
  const b = await prepararFoto(heic);
  assert.equal(b.size, 3_000_000); assert.match(b.name, /\.heic$/); assert.equal(b.type, "image/heic");
});
