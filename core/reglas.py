"""Aprender de las correcciones del usuario (por cuenta, nunca compartido entre cuentas).

Cuando el usuario corrige una factura (ingreso/gasto, nombre de la otra parte) o la mueve a No detectadas o la restaura,
se guarda una regla con la clave de la otra parte: su NIF o, sin NIF, su nombre normalizado. En el próximo documento de esa
parte se aplica: antes de la IA (si el texto ya dice que es de una parte que el usuario mandó a No detectadas, ni se lee) y
después (tipo y nombre limpio, sin la suposición de la IA), y la factura queda marcada «según tus correcciones».
La regla del NIF del titular manda siempre: una regla nunca hace pasar un documento que no lleva tu NIF.

tipo: 'ingreso' | 'gasto' | 'no_detectada'."""
import hashlib, re, time, unicodedata

TIPOS = ("ingreso", "gasto", "no_detectada")
MOTIVO = "según tus correcciones"


def _norm_nombre(s) -> str:
    t = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().upper()
    t = re.sub(r"\b(S\.?L\.?U?|S\.?A\.?U?|S\.?L\.?L|S\.?C\.?P?|SOCIEDAD LIMITADA|LIMITED|LTD|INC|GMBH|SAS|SRL)\b\.?", " ", t)
    return re.sub(r"[^A-Z0-9]+", " ", t).strip()


def clave(nif=None, nombre=None) -> str | None:
    """«N:B12345674» o «M:SUPER MONTSERRAT» (sin NIF); None si no hay ni NIF ni un nombre de verdad."""
    from core.motor import limpia, nombre_valido
    n = limpia(nif)
    if n and n != "SINNIF" and len(n) >= 8: return "N:" + n
    if nombre and nombre_valido(nombre):
        m = _norm_nombre(nombre)
        if len(m) >= 3: return "M:" + m
    return None


def _id(cid: int, k: str) -> str:
    return hashlib.sha256(f"{int(cid)}|{k}".encode()).hexdigest()[:12]


def otra_parte(tipo: str, d: dict) -> tuple[str, str]:
    """(nif, nombre) de la otra parte: el cliente en un ingreso, el proveedor en un gasto."""
    return ((d.get("receptor_nif") or "", d.get("receptor_nombre") or "") if tipo == "ingreso"
            else (d.get("emisor_nif") or "", d.get("emisor_nombre") or ""))


def guardar(c, cid: int, nif, nombre, tipo: str, categoria: str | None = None) -> str | None:
    """Crea o actualiza la regla de esa parte. Devuelve su id o None (sin clave o tipo no válido). No hace commit."""
    if tipo not in TIPOS: return None
    k = clave(nif, nombre)
    if not k: return None
    from core.motor import limpia, nombre_valido
    nom = (nombre or "").strip()[:200] if nombre_valido(nombre) else None
    n = limpia(nif) if k.startswith("N:") else None
    rid = _id(cid, k)
    fila = c.execute("SELECT nombre FROM reglas_aprendidas WHERE cliente_id=? AND clave=?", (int(cid), k)).fetchone()
    if fila:
        c.execute("UPDATE reglas_aprendidas SET tipo=?, nombre=?, categoria=COALESCE(?, categoria), nif=COALESCE(?, nif), ts=? "
                  "WHERE cliente_id=? AND clave=?", (tipo, nom or fila[0], categoria, n, time.time(), int(cid), k))
    else:
        c.execute("INSERT INTO reglas_aprendidas (cliente_id, clave, id, nif, nombre, tipo, categoria, ts, usos) VALUES (?,?,?,?,?,?,?,?,0)",
                  (int(cid), k, rid, n, nom, tipo, categoria, time.time()))
    return rid


def quitar_no_detectada(c, cid: int, nif, nombre) -> None:
    """Al restaurar desde No detectadas: esa parte ya no se manda allí. No hace commit."""
    k = clave(nif, nombre)
    if k: c.execute("DELETE FROM reglas_aprendidas WHERE cliente_id=? AND clave=? AND tipo='no_detectada'", (int(cid), k))


def buscar(c, cid: int, nif=None, nombre=None) -> dict | None:
    """La regla de esa parte (primero por NIF, luego por nombre) o None."""
    for k in {clave(nif, None), clave(None, nombre)} - {None}:
        r = c.execute("SELECT id, tipo, nombre, categoria FROM reglas_aprendidas WHERE cliente_id=? AND clave=?", (int(cid), k)).fetchone()
        if r: return {"id": r[0], "tipo": r[1], "nombre": r[2], "categoria": r[3], "clave": k}
    return None


def no_detectada_por_texto(c, cid: int, nifs) -> dict | None:
    """Antes de la IA: si un NIF del texto es de una parte que el usuario mandó a No detectadas, su regla."""
    for n in nifs:
        r = buscar(c, cid, n)
        if r and r["tipo"] == "no_detectada": return r
    return None


def aplicar(c, cid: int, d: dict, tipo: str, mi_nif: str, mi_nombre: str = "") -> str:
    """Después de la IA: con una regla para la otra parte, su tipo y su nombre limpio (no los que supuso la IA). Busca la
    otra parte por los dos lados (la IA pudo darle la vuelta). Tu NIF solo se pone si sale en el documento (sin_mi_nif).
    Devuelve el tipo (o 'no_detectada')."""
    from core.motor import limpia
    yo = limpia(mi_nif)
    mio = "" if d.get("sin_mi_nif") else yo
    for lado_nif, lado_nom in (("receptor_nif", "receptor_nombre"), ("emisor_nif", "emisor_nombre")):
        nif = d.get(lado_nif) or ""
        if yo and limpia(nif) == yo: continue
        r = buscar(c, cid, nif, d.get(lado_nom))
        if not r: continue
        _usado(c, cid, r["clave"])
        if r["tipo"] == "no_detectada": return "no_detectada"
        nombre = r["nombre"] or d.get(lado_nom) or ""
        if r["tipo"] == "ingreso":   # yo emito, la otra parte recibe
            d.update(emisor_nif=mio, emisor_nombre=mi_nombre or d.get("emisor_nombre") or "", receptor_nif=nif, receptor_nombre=nombre)
        else:                        # la otra parte emite, yo recibo
            d.update(emisor_nif=nif, emisor_nombre=nombre, receptor_nif=mio, receptor_nombre=mi_nombre or d.get("receptor_nombre") or "")
        d["por_regla"] = 1
        d["motivo"] = ((d.get("motivo") or "") + "; " + MOTIVO).lstrip("; ")
        return r["tipo"]
    return tipo


def por_historial(c, cid: int, d: dict, tipo: str, mi_nif: str, mi_nombre: str = "") -> str:
    """Sin regla explícita: lo que ya confirmaste de esa otra parte (por su NIF). Si todas tus facturas confirmadas con ella
    son del mismo tipo, se usa ese tipo y su nombre; si hay de los dos tipos, no se decide nada. Mismo trato que una regla
    (tu NIF solo si sale en el documento)."""
    from core.motor import limpia, nombre_valido
    yo = limpia(mi_nif)
    for lado in ("receptor_nif", "emisor_nif"):
        nif = limpia(d.get(lado))
        if not nif or nif == yo or nif == "SINNIF" or len(nif) < 8: continue
        filas = c.execute("SELECT tipo, emisor_nif, emisor_nombre, receptor_nif, receptor_nombre FROM facturas WHERE cliente_id=? AND revisada=1 "
                          "AND tipo IN ('ingreso','gasto') AND (emisor_nif=? OR receptor_nif=?) ORDER BY rowid DESC LIMIT 20",
                          (int(cid), nif, nif)).fetchall()
        tipos = {f[0] for f in filas}
        if len(tipos) != 1: continue
        t = tipos.pop()
        nombre = next((n for f in filas for n in ([f[4]] if t == "ingreso" else [f[2]]) if nombre_valido(n)), "")
        mio = "" if d.get("sin_mi_nif") else yo
        if t == "ingreso": d.update(emisor_nif=mio, emisor_nombre=mi_nombre or d.get("emisor_nombre") or "", receptor_nif=nif, receptor_nombre=nombre or d.get("receptor_nombre") or "")
        else: d.update(emisor_nif=nif, emisor_nombre=nombre or d.get("emisor_nombre") or "", receptor_nif=mio, receptor_nombre=mi_nombre or d.get("receptor_nombre") or "")
        if t != tipo: d["motivo"] = ((d.get("motivo") or "") + "; " + MOTIVO).lstrip("; "); d["por_regla"] = 2
        return t
    return tipo


def _usado(c, cid, k) -> None:
    try: c.execute("UPDATE reglas_aprendidas SET usos=COALESCE(usos,0)+1 WHERE cliente_id=? AND clave=?", (int(cid), k))
    except Exception: pass  # noqa: BLE001  (solo un contador)


def lista(c, cid: int) -> list[dict]:
    rows = c.execute("SELECT id, nif, nombre, tipo, categoria, ts, usos FROM reglas_aprendidas WHERE cliente_id=? ORDER BY ts DESC",
                     (int(cid),)).fetchall()
    return [{"id": r[0], "nif": r[1] or "", "name": r[2] or "", "kind": r[3], "category": r[4] or "", "updatedAt": r[5], "uses": int(r[6] or 0)}
            for r in rows]


def borrar(c, cid: int, rid: str) -> bool:
    n = c.execute("DELETE FROM reglas_aprendidas WHERE cliente_id=? AND id=?", (int(cid), str(rid))).rowcount
    return bool(n)
