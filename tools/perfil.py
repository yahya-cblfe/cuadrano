"""Perfil de las pantallas principales de la app (local, nunca producción): una cuenta con muchas facturas y No detectadas,
la API real en proceso y latencia simulada como en producción (DB_MS por sentencia SQL, como Neon desde Cloud Run, y GCS_MS
por llamada al almacenamiento). Repite las peticiones que hace cada pantalla y cuenta sentencias SQL y llamadas al
almacenamiento, que son lo que pesa de verdad (no depende de lo rápido que sea este ordenador).

  python tools/perfil.py --modo antes --json perfil_antes.json     # patrones de petición de la app antigua
  python tools/perfil.py --modo despues --json perfil_despues.json # los de la app nueva

Pantalla = sus cargas en paralelo (useLoad) y, dentro de cada una, las peticiones en serie (paginación): tiempo = el máximo
de las cadenas, como lo ve el usuario."""
import argparse, json, os, random, sqlite3, sys, tempfile, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TRAZA: list | None = None   # si es una lista, cada sentencia SQL se apunta aquí (para ver qué consulta cada petición)
sys.path.insert(0, str(ROOT))


def preparar(n_fact: int, n_nd: int, db_ms: float, gcs_ms: float):
    tmp = Path(tempfile.mkdtemp(prefix="perfil_"))
    os.environ.update({"DATABASE_URL": "", "FACTURAS_DB": str(tmp / "perfil.db"), "STORAGE": "local", "API_COOKIE_DOMAIN": "",
                       "API_PUBLIC_URL": "http://testserver/v1", "API_APP_URL": "https://app.cuadrano.com", "INBOUND_EMAIL_SECRET": "x",
                       "GOOGLE_SYNC_ENABLED": "on", "GOOGLE_SCAN": "on"})
    for k in ("RESEND_API_KEY", "STRIPE_SECRET_KEY", "FACTURAS_TESTING", "API_PROXY_SECRET"): os.environ.pop(k, None)
    import config
    config.DATOS_DIR = tmp / "datos"
    from core import storage
    from core.db import connect, init_db
    init_db(connect(os.environ["FACTURAS_DB"])).close()
    # latencia simulada: cada sentencia SQL (trace callback de sqlite3) y cada llamada al almacenamiento
    cuenta = {"sql": 0, "gcs": 0}
    import core.db as D
    real_connect = D.connect
    def connect_lento(*a, **k):
        c = real_connect(*a, **k)
        if isinstance(c, sqlite3.Connection):
            def traza(_s):
                if _s.lstrip()[:6].upper() == "PRAGMA": return   # comprobación de esquema de SQLite: en Postgres no existe (una vez por proceso)
                cuenta["sql"] += 1
                if TRAZA is not None: TRAZA.append(_s)
                if db_ms: time.sleep(db_ms / 1000)
            c.set_trace_callback(traza)
        return c
    D.connect = connect_lento
    for nombre in ("existe", "leer", "guardar", "borrar", "listar", "ruta_local", "marcar_descartado", "descartado", "subir"):
        real = getattr(storage, nombre)
        def lento(*a, _r=real, **k):
            cuenta["gcs"] += 1
            if gcs_ms: time.sleep(gcs_ms / 1000)
            return _r(*a, **k)
        setattr(storage, nombre, lento)
    from api.main import crear_app
    from starlette.testclient import TestClient
    c = TestClient(crear_app(), base_url="http://testserver")
    c.__enter__()   # arranque (esquema)
    r = c.post("/v1/auth/register", json={"name": "Perfil", "email": "perfil@example.com", "password": "Tolva-Mirlo-Quince-73",
                                           "acepta_terminos": True, "nif": "12345678Z"}, headers={"Origin": "https://app.cuadrano.com"})
    assert r.status_code == 200, r.text
    from core import auth
    u = auth.usuario_por_email("perfil@example.com", db=os.environ["FACTURAS_DB"]); cid = u["cliente_id"]
    sembrar(cid, n_fact, n_nd)
    return c, cid, cuenta


def sembrar(cid: int, n_fact: int, n_nd: int) -> None:
    from core.db import connect
    from core import storage
    random.seed(7)
    c = connect(os.environ["FACTURAS_DB"])
    c.set_trace_callback(None)
    filas = []
    for i in range(n_fact):
        y = random.choice([2024, 2025, 2026]); m = random.randint(1, 12); d = random.randint(1, 28)
        tipo = random.choices(["gasto", "ingreso", "revisar", "no_factura", "duplicada"], [60, 25, 8, 4, 3])[0]
        base = round(random.uniform(10, 3000), 2); iva = round(base * 0.21, 2)
        filas.append((f"h{i}", cid, f"drive_{i}.pdf", random.choice(["drive", "gmail", "upload", "telegram", "email"]), tipo,
                       f"{y}-{m:02d}-{d:02d}", y, (m - 1) // 3 + 1, f"Proveedor {i % 180} SL", f"B{10000000 + i % 180}",
                       "12345678Z", base, iva, round(base + iva, 2), random.random() > 0.05, random.random() > 0.7, f"F-{i}", random.uniform(0.5, 1)))
    c.executemany("""INSERT INTO facturas (hash,cliente_id,archivo,origen,tipo,fecha,anio,trimestre,emisor_nombre,emisor_nif,receptor_nif,
                     base,iva,total,cuadra,revisada,numero,confianza) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", filas)
    c.commit(); c.close()
    from core import no_detectadas as N
    from reportlab.pdfgen import canvas
    pdf = Path(tempfile.mkdtemp()) / "real.pdf"; cv = canvas.Canvas(str(pdf))
    for j, l in enumerate(["FACTURA F-ND-1", "Fecha: 10/09/2026", "Proveedor SL  CIF B12345674", "Cliente: Perfil  NIF 12345678Z",
                           "Base imponible 100,00", "IVA 21% 21,00", "TOTAL 121,00"]): cv.drawString(60, 780 - 16 * j, l)
    cv.save()
    for i in range(n_nd):
        N.registrar_descartado(cid, random.choice(["drive", "gmail", "telegram"]), f"doc_{i}.pdf", "No es una factura tuya.", "no_es_tuya",
                               drive_id=f"d{i}", data=pdf.read_bytes() if i == n_nd - 1 else b"%PDF-1.4 " + bytes(str(i), "ascii"))   # la más nueva: un PDF real


PANTALLAS_ANTES = {
    # cada lista: cargas en paralelo; cada carga: peticiones en serie (paginación)
    "Inicio": [["summary"], ["usage"], ["me"], ["invoices_all_dates"], ["invoices_confirmada_trimestre"]],
    "Facturas": [["invoices_all"], ["invoices_por_revisar"], ["me"], ["undetected"]],
    "Clientes y proveedores": [["counterparts"]],
    "No detectadas": [["undetected"], ["invoices_por_revisar"], ["me"], ["undetected"]],
    "Ajustes": [["me"], ["sources"], ["founder"], ["precios"], ["usage"]],
}
PANTALLAS_DESPUES = {
    "Inicio": [["summary"], ["usage"], ["me"], ["periods"], ["invoices_confirmada_trimestre_p1"]],
    "Facturas": [["invoices_p1"], ["invoices_por_revisar_count"], ["me"], ["undetected_count"]],
    "Clientes y proveedores": [["counterparts"]],
    "No detectadas": [["undetected_p1"], ["invoices_por_revisar_count"], ["me"], ["undetected_count"]],
    "Ajustes": [["me"], ["sources"], ["founder"], ["precios"], ["usage"]],
}


POR_URL: dict = {}   # url (sin cursor) -> [peticiones, sql, almacenamiento, ms]
CUENTA: dict = {}


def pedir(c, nombre: str) -> list:
    """Hace la(s) petición(es) de una carga; devuelve [(url, ms)]."""
    out = []
    def get(url):
        s0, g0 = CUENTA.get("sql", 0), CUENTA.get("gcs", 0)
        t0 = time.perf_counter(); r = c.get(url); ms = (time.perf_counter() - t0) * 1000
        k = url.split("cursor=")[0].rstrip("?&"); e = POR_URL.setdefault(k, [0, 0, 0, 0.0])
        e[0] += 1; e[1] += CUENTA.get("sql", 0) - s0; e[2] += CUENTA.get("gcs", 0) - g0; e[3] += ms
        assert r.status_code == 200, (url, r.status_code, r.text[:200]); out.append((url, ms)); return r.json()
    def paginar(base):
        cur = ""
        for _ in range(40):
            j = get(base + ("&" if "?" in base else "?") + (f"cursor={cur}" if cur else "")); cur = j.get("next")
            if not cur: break
    simples = {"summary": "/v1/summary", "usage": "/v1/usage", "me": "/v1/me", "sources": "/v1/sources", "founder": "/v1/public/founder-offer",
               "precios": "/v1/billing/precios", "undetected": "/v1/undetected", "counterparts": "/v1/counterparts?kind=gasto",
               "periods": "/v1/invoices/periods", "undetected_count": "/v1/undetected/count", "undetected_p1": "/v1/undetected?limit=50",
               "invoices_p1": "/v1/invoices?limit=50", "invoices_por_revisar_count": "/v1/invoices?status=por_revisar&limit=1",
               "invoices_confirmada_trimestre_p1": "/v1/invoices?status=confirmada&from=2026-07-01&to=2026-09-30&limit=50"}
    if nombre in simples: get(simples[nombre])
    elif nombre == "invoices_all_dates" or nombre == "invoices_all": paginar("/v1/invoices")
    elif nombre == "invoices_confirmada_trimestre": paginar("/v1/invoices?status=confirmada&from=2026-07-01&to=2026-09-30")
    elif nombre == "invoices_por_revisar": paginar("/v1/invoices?status=por_revisar")
    else: raise ValueError(nombre)
    return out


def medir(c, cuenta, pantallas) -> dict:
    from core.datos import invalidate
    res = {}
    for pantalla, cargas in pantallas.items():
        invalidate()   # en producción la caché de la API dura 2 s: al cambiar de pantalla, normalmente está fría
        cuenta["sql"] = cuenta["gcs"] = 0
        cadenas, peticiones = [], 0
        for carga in cargas:
            ms = 0.0
            for paso in carga:
                for _, t in pedir(c, paso): ms += t; peticiones += 1
            cadenas.append(ms)
        res[pantalla] = {"ms": round(max(cadenas)), "ms_total_servidor": round(sum(cadenas)), "peticiones": peticiones,
                         "sql": cuenta["sql"], "almacenamiento": cuenta["gcs"]}
    return res


def restaurar(c, cuenta) -> dict:
    """Restaurar una no detectada con la IA simulada (5 s por llamada, como Gemini hoy): cuánto espera el usuario."""
    from unittest import mock
    import core.llm as L
    def ia(entrada, prompt, schema=None, modelo=None):
        time.sleep(5)
        return {"numero": "F-1", "emisor_nombre": "Proveedor SL", "emisor_nif": "B12345674", "receptor_nif": "12345678Z",
                "fecha": "10/09/2026", "base": "100", "iva": "21", "irpf": "0", "total": "121", "tipo": "gasto", "motivo": "x"}
    lista = c.get("/v1/undetected").json()
    lista = lista["items"] if isinstance(lista, dict) else lista
    x = lista[0]
    cuenta["sql"] = cuenta["gcs"] = 0
    with mock.patch.object(L, "extraer", side_effect=ia):
        t0 = time.perf_counter(); r = c.post(f"/v1/undetected/{x['id']}/restore", headers={"Origin": "https://app.cuadrano.com"})
        ms = (time.perf_counter() - t0) * 1000
    return {"ms_hasta_respuesta": round(ms), "status": r.status_code, "sql": cuenta["sql"], "almacenamiento": cuenta["gcs"]}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--modo", choices=["antes", "despues"], required=True)
    ap.add_argument("--facturas", type=int, default=3000); ap.add_argument("--no-detectadas", type=int, default=400)
    ap.add_argument("--db-ms", type=float, default=10); ap.add_argument("--gcs-ms", type=float, default=40)
    ap.add_argument("--json", default=None)
    a = ap.parse_args()
    c, cid, cuenta = preparar(a.facturas, a.no_detectadas, a.db_ms, a.gcs_ms)
    global CUENTA
    CUENTA = cuenta
    res = medir(c, cuenta, PANTALLAS_ANTES if a.modo == "antes" else PANTALLAS_DESPUES)
    res["Restaurar"] = restaurar(c, cuenta)
    for k, v in res.items(): print(f"{k:24} {v}")
    print(); print("por petición (veces, sql, almacenamiento, ms):")
    for k, v in sorted(POR_URL.items(), key=lambda kv: -kv[1][3]): print(f"  {k:70} {v[0]:3} {v[1]:5} {v[2]:5} {v[3]:8.0f}")
    res["por_peticion"] = POR_URL
    if a.json: Path(a.json).write_text(json.dumps({"modo": a.modo, "facturas": a.facturas, "no_detectadas": a.no_detectadas,
                                                     "db_ms": a.db_ms, "gcs_ms": a.gcs_ms, "pantallas": res}, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
