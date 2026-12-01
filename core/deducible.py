"""Si un gasto parece deducible: reglas por categoría (tabla deducible_reglas), no la IA.

La tabla se siembra una vez y no se pisa: se puede editar en la BD (o con PUT /admin/deducible)
sin desplegar. El usuario puede marcar una factura; eso no cambia el 303 ni el 130.
"""
import re
import unicodedata

AVISO = "Estimación, confírmalo con tu gestor"
NIVELES = ("deducible", "50", "no")
ETIQUETA = {"deducible": "Deducible", "50": "50 %", "no": "No deducible"}
_TOK = re.compile(r"[a-z0-9]+")

# (categoria, nivel, motivo, palabras separadas por coma, orden). La primera que encaja gana.
SEMILLA = (
    ("Combustible", "50", "Uso mixto habitual: estimación al 50 %.",
     "repsol,cepsa,galp,shell,bp,petronor,ballenoil,petroprix,gasolina,gasolinera,combustible,diesel,gasoleo", 10),
    ("Restauración", "no", "Comida o bebida: en general no es un gasto de la actividad.",
     "restaurante,cafeteria,bar,glovo,just eat,uber eats,mcdonalds,burger,telepizza", 20),
    ("Supermercado", "no", "Compra de consumo personal.",
     "mercadona,carrefour,lidl,alcampo,supermercado,consum", 30),
    ("Teléfono", "50", "Línea de uso mixto: estimación al 50 %.",
     "movistar,vodafone,orange,jazztel,masmovil,mas movil,digi,pepephone,telefonica,yoigo,simyo,lowi", 40),
    ("Seguros", "deducible", "Seguro ligado a la actividad.",
     "mapfre,allianz,axa,mutua,seguro,seguros", 50),
    ("Suministros", "deducible", "Suministro del local o de la actividad.",
     "iberdrola,endesa,naturgy,electricidad", 60),
    ("Alquiler", "deducible", "Alquiler del local de la actividad.",
     "alquiler,arrendamiento", 70),
    ("Formación", "deducible", "Formación relacionada con la actividad.",
     "formacion,academia,curso", 80),
    ("Material", "deducible", "Material o herramienta para la actividad.",
     "leroy merlin,leroy,bricodepot,bricomart,ferreteria,bauhaus,obramat", 90),
)


def _norm(s) -> str:
    s = unicodedata.normalize("NFKD", str(s or "")).lower()
    return "".join(c for c in s if not unicodedata.combining(c))


def _plano(s) -> str:
    return " ".join(_TOK.findall(_norm(s)))


def _nivel(v) -> str | None:
    try:
        if v is None or v != v: return None   # None o NaN
    except TypeError:
        pass
    s = str(v).strip()
    return s if s in NIVELES else None


def sembrar(c) -> None:
    """Inserta las reglas que falten. No actualiza las que ya están (una edición en la tabla se queda)."""
    for cat, nivel, motivo, palabras, orden in SEMILLA:
        c.execute("""INSERT INTO deducible_reglas (categoria, nivel, motivo, palabras, orden, activa)
                     SELECT ?,?,?,?,?,1 WHERE NOT EXISTS (SELECT 1 FROM deducible_reglas WHERE categoria=?)""",
                  (cat, nivel, motivo, palabras, orden, cat))


def cargar(c) -> list[dict]:
    rows = c.execute("""SELECT categoria, nivel, motivo, palabras FROM deducible_reglas
                        WHERE activa=1 AND nivel IN ('deducible','50','no') ORDER BY orden, id""").fetchall()
    return [{"categoria": r[0], "nivel": r[1], "motivo": r[2] or "", "palabras": r[3] or ""} for r in rows]


def guardar(c, categoria: str, nivel: str, motivo: str, palabras: str, orden: int = 0, activa: int = 1) -> dict:
    """Crea o actualiza una regla por su categoría. Lo llama el admin; no hace falta un despliegue."""
    r = c.execute("SELECT id FROM deducible_reglas WHERE categoria=?", (categoria,)).fetchone()
    if r:
        c.execute("UPDATE deducible_reglas SET nivel=?, motivo=?, palabras=?, orden=?, activa=? WHERE id=?",
                  (nivel, motivo, palabras, int(orden), int(activa), r[0]))
    else:
        c.execute("INSERT INTO deducible_reglas (categoria, nivel, motivo, palabras, orden, activa) VALUES (?,?,?,?,?,?)",
                  (categoria, nivel, motivo, palabras, int(orden), int(activa)))
    c.commit()
    return {"categoria": categoria, "nivel": nivel, "motivo": motivo, "palabras": palabras, "orden": int(orden), "activa": int(activa)}


def _coincide(palabras: str, texto: str) -> bool:
    toks = set(_TOK.findall(texto))
    for p in palabras.split(","):
        p = _plano(p)
        if not p: continue
        if " " in p:
            if p in texto: return True
        elif p in toks: return True
    return False


def coincidir(reglas: list[dict], texto: str, categoria: str = "") -> dict | None:
    cat = _plano(categoria)
    if cat and cat not in ("gasto", "ingreso"):
        for r in reglas:
            if _plano(r["categoria"]) == cat: return r
    for r in reglas:
        if _coincide(r["palabras"], texto): return r
    return None


def pista(r, reglas: list[dict]) -> dict | None:
    """None si no es un gasto. Si lo es, el nivel efectivo, el de la regla y el aviso fijo."""
    if str(getattr(r, "tipo", "") or "") != "gasto": return None
    override = _nivel(getattr(r, "deducible", None))
    nombre = getattr(r, "emisor_nombre", "") or ""
    categoria = getattr(r, "categoria", "") or ""
    if str(categoria).lower() == "nan": categoria = ""
    regla = coincidir(reglas, _plano(nombre), str(categoria))
    nivel = override or (regla["nivel"] if regla else None)
    if override: motivo = "Lo has marcado tú."
    elif regla: motivo = regla["motivo"]
    else: motivo = "Sin una regla para este gasto."
    return {"level": nivel, "label": ETIQUETA.get(nivel or "", ""), "reason": motivo,
            "category": regla["categoria"] if regla else "", "override": bool(override),
            "rule": regla["nivel"] if regla else None, "note": AVISO}
