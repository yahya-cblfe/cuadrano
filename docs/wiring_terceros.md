# Qué tiene que enchufar Backend Dev

Las rutas y las tablas ya están. No hace falta tocar `core/proveedores.py`,
`core/recurrentes.py`, `core/no_detectadas.py` ni `api/terceros.py`,
`api/reminders.py`, `api/undetected.py`. Cada ruta exige sesión y filtra por
`usuario(request)["cliente_id"]`. Borrar una no detectada solo borra la copia
de Cuadrano (fila + bytes en `sync/<cliente>/.nd/`); no llama a Gmail ni a Drive.

## 1. Registrar las rutas — [api/main.py](api/main.py)

Línea 16, en el import que ya existe:

```python
from api import cuenta, facturas, fuentes, pagos, terceros, reminders, undetected
```

Dentro de `RUTAS` (a continuación de las de facturas, sobre la línea 69):

```python
Route("/counterparts", terceros.lista, methods=["GET"]),
Route("/reminders", reminders.lista, methods=["GET"]),
Route("/reminders/{key}/dismiss", reminders.descartar, methods=["POST"]),
Route("/undetected", undetected.lista, methods=["GET"]),
Route("/undetected/{id}/restore", undetected.restaurar, methods=["POST"]),
Route("/undetected/{id}", undetected.borrar, methods=["DELETE"]),
```

## 2. Crear las tablas al arrancar — [core/esquema.py](core/esquema.py)

Justo después de `escaneo.tabla(c)` (línea 31), dentro del mismo `try`:

```python
from core import no_detectadas, recurrentes
no_detectadas.tabla(c); recurrentes.tabla(c)
```

Si no se añade, la primera petición las crea igual (`CREATE TABLE IF NOT EXISTS`).
En Postgres es mejor hacerlas aquí, con el `pg_advisory_lock` del arranque, y no
en mitad de una petición.

`recordatorios_descartados` (cliente_id, key, period, action, created_at) y
`no_detectadas` (id, cliente_id, source, name, reason, reason_code, drive_id,
gmail_message_id, attachment_id, created_at, expires_at, restored_at).
`expires_at` es `created_at` + 30 días. `purgar()` borra las caducadas y sus
bytes; `GET /v1/undetected` purga las de esa cuenta al listar. Un cron puede
llamar `no_detectadas.purgar()` sin cliente.

## 3. `registrar_descartado` en cada descarte

Firma:

```python
from core.no_detectadas import registrar_descartado, fuente_de_nombre, ids_de_fichero

registrar_descartado(cliente_id, source, name, reason, reason_code,
                     drive_id=None, gmail_message_id=None, attachment_id=None, data=None)
```

`source` solo `drive`, `gmail` o `telegram` (`fuente_de_nombre` devuelve None
para `upload_`, `imap_`, `outlook_` y `email_`: esos no van a esta bandeja).
`gmail_message_id` es el id **completo** del mensaje (`m["id"]`), no los 8
caracteres de `gmail_{id[:8]}_` en [integrations/google_sync.py](integrations/google_sync.py) línea 257.
`data` son los bytes si el fichero se llegó a bajar; sin bytes la fila sale igual
(`hasFile: false`) y restaurar responde que no hay copia.
Llamar **antes** de `unlink` / `storage.borrar`. No llama a las APIs de Google.

Para que un descarte posterior del pipeline pueda recuperar el id completo de
Gmail, al aceptar el adjunto (junto a `recordar_drive`, sobre la línea 267):

```python
storage.guardar(f"sync/{int(cid)}/.gmail/{ruta.name}", m["id"].encode()); storage.soltar(f"sync/{int(cid)}/.gmail/{ruta.name}")
```

`ids_de_fichero(cid, nombre)` lee ese mapa y el de `.drive/<archivo>` que ya escribe `recordar_drive`.

### [integrations/google_sync.py](integrations/google_sync.py) `sync_drive`

Línea 173, demasiado grande (aún no hay bytes):

```python
registrar_descartado(cid, "drive", ruta.name, "Pesa demasiado para ser una factura.", "demasiado_grande", drive_id=f["id"])
storage.marcar_descartado(k); continue
```

Línea 182, hoja de cálculo que es toda plantilla (leer bytes antes del unlink):

```python
registrar_descartado(cid, "drive", ruta.name, "Es una plantilla sin rellenar.", "plantilla", drive_id=f["id"], data=ruta.read_bytes())
ruta.unlink(); storage.marcar_descartado(k); continue
```

Línea 186, `terminada()` es falso. Un PDF de más de 10 páginas también cae aquí
(`terminada`, línea 69, devuelve False si `len(pdf.pages) > MAX_PAGINAS`):

```python
_pag = ruta.suffix.lower() == ".pdf" and __import__("pdfplumber").open(ruta).pages.__len__() > 10
registrar_descartado(cid, "drive", ruta.name, "Tiene más de 10 páginas." if _pag else "No parece una factura.", "mas_de_10_paginas" if _pag else "no_parece_factura", drive_id=f["id"], data=ruta.read_bytes())
ruta.unlink(); storage.marcar_descartado(k)
```

(El `open` de una línea es para no perder el motivo; si se prefiere, un helper
de 4 líneas junto a `terminada`. Cerrar el PDF después de contar.)

### [integrations/google_sync.py](integrations/google_sync.py) `sync_gmail`

Línea 261, adjunto demasiado grande (no se baja; el id sí está):

```python
registrar_descartado(cid, "gmail", nombre, "Pesa demasiado para ser una factura.", "demasiado_grande", gmail_message_id=m["id"], attachment_id=p["body"]["attachmentId"])
storage.marcar_descartado(k); continue
```

Línea 268, no parece factura (o PDF de más de 10 páginas, igual que arriba):

```python
registrar_descartado(cid, "gmail", nombre, "No parece una factura.", "no_parece_factura", gmail_message_id=m["id"], attachment_id=p["body"]["attachmentId"], data=ruta.read_bytes())
ruta.unlink(); storage.marcar_descartado(k)
```

`m["id"]` es el id completo. No usar `m["id"][:8]`.

### [core/pipeline.py](core/pipeline.py) `_procesar`

El fichero sigue en `ruta`. `source` sale del nombre; los ids, de los mapas
(el de Gmail solo si se guardó el sidecar de arriba). Una línea de import al
principio de la función y, **en lugar del `return`**, estas dos:

Líneas 167-168, mismo hash (`repetida`):

```python
src = fuente_de_nombre(ruta.name)
if src: drive_id, gmail_id = ids_de_fichero(cid, ruta.name); registrar_descartado(cid, src, ruta.name, "Ya estaba en Cuadrano (el mismo archivo).", "repetida", drive_id=drive_id, gmail_message_id=gmail_id, data=ruta.read_bytes())
return "repetida"
```

Líneas 172-173, PDF de más de 10 páginas:

```python
src = fuente_de_nombre(ruta.name)
if src: drive_id, gmail_id = ids_de_fichero(cid, ruta.name); registrar_descartado(cid, src, ruta.name, "Tiene más de 10 páginas.", "mas_de_10_paginas", drive_id=drive_id, gmail_message_id=gmail_id, data=ruta.read_bytes())
return "descartada"
```

Línea 176, xlsx/xls que es solo plantilla:

```python
src = fuente_de_nombre(ruta.name)
if src: drive_id, gmail_id = ids_de_fichero(cid, ruta.name); registrar_descartado(cid, src, ruta.name, "Es una plantilla sin rellenar.", "plantilla", drive_id=drive_id, gmail_message_id=gmail_id, data=ruta.read_bytes())
return "descartada"
```

Línea 177, imagen con demasiadas páginas (mismo código `mas_de_10_paginas`):

```python
src = fuente_de_nombre(ruta.name)
if src: drive_id, gmail_id = ids_de_fichero(cid, ruta.name); registrar_descartado(cid, src, ruta.name, "Tiene más de 10 páginas.", "mas_de_10_paginas", drive_id=drive_id, gmail_message_id=gmail_id, data=ruta.read_bytes())
return "descartada"
```

Línea 185, no es tuya:

```python
src = fuente_de_nombre(ruta.name)
if src: drive_id, gmail_id = ids_de_fichero(cid, ruta.name); registrar_descartado(cid, src, ruta.name, "No es una factura tuya.", "no_es_tuya", drive_id=drive_id, gmail_message_id=gmail_id, data=ruta.read_bytes())
return "no es tuya"
```

Línea 212, antigua:

```python
src = fuente_de_nombre(ruta.name)
if src: drive_id, gmail_id = ids_de_fichero(cid, ruta.name); registrar_descartado(cid, src, ruta.name, "Es anterior al periodo que revisamos.", "antigua", drive_id=drive_id, gmail_message_id=gmail_id, data=ruta.read_bytes())
return "antigua"
```

Líneas 227-229, duplicada (mismo emisor, número y total, otro fichero):

```python
src = fuente_de_nombre(ruta.name)
if src: drive_id, gmail_id = ids_de_fichero(cid, ruta.name); registrar_descartado(cid, src, ruta.name, "Es un duplicado de otra factura.", "duplicada", drive_id=drive_id, gmail_message_id=gmail_id, data=ruta.read_bytes())
return "duplicada"
```

No repetir la llamada en `sincronizar` (líneas 471-472): ahí el fichero se borra
después de `_procesar`. Si `_procesar` ya registró, esa rama solo debe seguir
con `storage.marcar_descartado(k); storage.borrar(k)`. Hoy `repetida` **no**
entra en ese `if` (`DESCARTES` no la incluye) y el escaneo la volvería a mirar:
conviene añadirla para que, una vez anotada, no se reintente.

```python
if t in DESCARTES or t in ("duplicada", "repetida"):
    storage.marcar_descartado(k); storage.borrar(k)
```

### [core/pipeline.py](core/pipeline.py) `ingest_file` líneas 373-374

Sale antes de `_procesar` cuando el SHA-256 ya está. `origen` aquí es el
argumento (`telegram` en el bot). Solo si es drive, gmail o telegram:

```python
if origen in ("drive", "gmail", "telegram"):
    registrar_descartado(cliente_id, origen, path.name, "Ya estaba en Cuadrano (el mismo archivo).", "repetida", data=path.read_bytes())
return res("duplicado", m="mismo fichero (SHA-256)")
```

### [integrations/telegram_bot.py](integrations/telegram_bot.py)

Lo que `ingest_file` descarta ya queda anotado si se parchea `_procesar` y el
`if` del hash de arriba (el fichero pasa por ahí con `origen="telegram"`).
El formato no soportado ni siquiera se descarga (líneas 83-85); no hay bytes
que guardar. No hace falta una segunda llamada tras la línea 89: duplicaría
la fila (telegram no tiene id externo con el que deduplicar).

## Contrato que ya responde la API

- `GET /v1/counterparts?kind=ingreso|gasto&from&to&q` → `[{key,name,nif,count,total,lastDate,nifValid}]` por total descendente. Contraparte: receptor en ingresos, emisor en gastos. Solo confirmadas (cuadran o están revisadas, confianza ≥ 0.85 salvo revisión), ni descartadas ni duplicadas.
- `GET /v1/reminders` → `[{key,name,nif,cadence,period,expectedDate,lastDate,avgTotal}]`. `cadence` es `mensual`, `trimestral` o `anual`. `period` es `agosto 2026`, `1T 2026` o `2026`.
- `POST /v1/reminders/{key}/dismiss` cuerpo `{period, action:"have_it"|"ignore"}`.
- `GET /v1/undetected?source=drive|gmail|telegram` → lista (vacía si no hay nada: el vacío lo pinta la interfaz). Cada ítem trae `reason` en español.
- `POST /v1/undetected/{id}/restore` y `DELETE /v1/undetected/{id}`.

Restaurar necesita el parámetro `forzar` del pipeline. Mientras no esté, la
ruta responde 409 y no borra la copia. El parche exacto está en
[no_detectadas_wiring.md](no_detectadas_wiring.md).
