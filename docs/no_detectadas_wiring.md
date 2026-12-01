# Restaurar una no detectada: falta `forzar` en el pipeline

`POST /v1/undetected/{id}/restore` lee los bytes de `sync/<cliente>/.nd/<id>` y
tiene que volver a ingestarlos **saltándose** los filtros que metieron el
fichero en la bandeja: repetida (mismo SHA-256), plantilla, más de 10 páginas,
«no es tuya», antigua y duplicada (mismo emisor / número / total).

Eso hoy no se puede hacer sin tocar `core/pipeline.py`.

- `ingest_file` ([core/pipeline.py](../core/pipeline.py) línea 363) no acepta
  `forzar`. Con el hash ya visto devuelve `duplicado` en las líneas 373-374,
  antes de leer.
- `procesar` (líneas 86-87) y `_procesar` (líneas 154-155) tampoco. Los cortes
  están escritos a fuego:
  - 167-168 `repetida`
  - 169-173 PDF de más de 10 páginas → `descartada`
  - 176 xlsx/xls solo plantilla → `descartada`
  - 177 imagen con demasiadas páginas → `descartada`
  - 184-185 `no es tuya`
  - 212 `antigua`
  - 227-229 `duplicada`
- `sincronizar_ahora(..., forzar=True)` (línea 498) solo salta la espera de 5
  minutos. No tiene nada que ver con estos filtros.

`core.no_detectadas.ingerir_pipeline` ya llama
`ingest_file(cliente_id, path, origen=source, forzar=True)` **cuando ese
parámetro existe**. Hasta entonces no invoca el pipeline (un reintento sin
salto volvería a descartar el fichero) y la ruta responde 409 en español
conservando la copia.

## Parámetro que hay que añadir

En las tres firmas, con default `False` para no cambiar a nadie:

```python
def ingest_file(cliente_id: int, path, origen: str = "upload", con=None, forzar: bool = False) -> dict:
def procesar(ruta, con, cid, nif=None, negocio=None, nombre=None, origen=None, contar: bool = True, forzar: bool = False) -> str:
def _procesar(ruta, con, cid, nif=None, negocio=None, nombre=None, origen=None, forzar: bool = False) -> str:
```

`procesar` debe pasar `forzar` a `_procesar`. En `ingest_file`, el atajo del
hash y la llamada quedan así (recuperar no gasta el cupo mensual):

```python
if not forzar and con.execute("SELECT 1 FROM facturas WHERE cliente_id=? AND (file_hash=? OR hash=?)", (cliente_id, h, h)).fetchone():
    return res("duplicado", m="mismo fichero (SHA-256)")
...
r = procesar(Path(local), con, cliente_id, origen=origen, contar=not forzar, forzar=forzar)
```

Dentro de `_procesar`, cada `return` de la lista de arriba va precedido de
`if not forzar`. El de las páginas y el de «no es tuya», que no son un return
suelto:

```python
if not forzar and con.execute("SELECT 1 FROM facturas WHERE cliente_id=? AND (hash=? OR file_hash=?)", (cid, h, h)).fetchone():
    return "repetida"
if not forzar and str(ruta).lower().endswith(".pdf"):
    import pdfplumber
    with pdfplumber.open(ruta) as _p:
        if len(_p.pages) > 10:
            return "descartada"
...
if not forzar and e in (".xlsx", ".xls") and formatos.solo_plantillas(ruta):
    return "descartada"
if not forzar and e in formatos.IMG_CONV and formatos.n_paginas(ruta) > formatos.MAX_PAGINAS:
    return "descartada"
...
if nif not in visto.upper().replace("-", "").replace(" ", ""):
    if not forzar and not ticket_sin_receptor(text, d):
        return "no es tuya"
    if ticket_sin_receptor(text, d):
        ticket = True
...
if not forzar and anio and anio < config.scan_desde().year:
    return "antigua"
...
if not forzar and tipo != "no_factura" and ya_registrada(con, cid, d.get("emisor_nif", ""), d.get("receptor_nif", ""), numero,
                 fecha.strftime("%Y-%m-%d") if pd.notna(fecha) else None, d["total"]):
    return "duplicada"
```

Con `forzar=True` el resto de `_procesar` sigue igual: lee, clasifica e inserta
la fila. Un PDF enorme puede comerse la memoria igual que hoy al leerlo; el
salto solo quita el rechazo, no añade un tope nuevo.

No hace falta cambiar `api/undetected.py` ni `core/no_detectadas.py`: en cuanto
la firma de `ingest_file` tenga `forzar`, restaurar lo usará.
