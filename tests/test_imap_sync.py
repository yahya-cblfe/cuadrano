"""Correo por IMAP contra un servidor IMAP de mentira (hilo local, protocolo real con imaplib): errores de inicio de sesión,
carpeta de Enviados, escaneo incremental por UID, solo lectura (nunca STORE/EXPUNGE/COPY/MOVE ni SELECT con escritura),
aislamiento por cuenta, 3 fallos -> desconectado y la contraseña nunca en logs ni en la UI."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""   # tests: nunca Postgres (load_env no lo rellena)
import contextlib, imaplib, io, logging, os, re, socket, socketserver, sys, tempfile, threading, unittest
from datetime import date
from email.message import EmailMessage
from pathlib import Path
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from cryptography.fernet import Fernet
import config
import core.imap_sync as I
import core.pipeline as P
from core import storage
from core.db import connect, init_db

CLAVE = "abcdwxyzefghqrst"   # contraseña de aplicación de prueba
PERMITIDAS = {"CAPABILITY", "LOGIN", "LIST", "EXAMINE", "UID SEARCH", "UID FETCH", "LOGOUT"}


def correo(asunto, adjuntos=(), texto="Hola"):
    m = EmailMessage(); m["From"], m["To"], m["Subject"] = "prov@example.com", "ana@gmail.com", asunto
    m.set_content(texto)
    for nombre, datos, tipo in adjuntos: m.add_attachment(datos, maintype=tipo[0], subtype=tipo[1], filename=nombre)
    return m.as_bytes()


PDF = ("factura_123.pdf", b"%PDF-1.4 factura 123", ("application", "pdf"))
XML = ("factura.xml", b"<Facturae/>", ("application", "xml"))
EXE = ("virus.exe", b"MZ", ("application", "octet-stream"))


class Servidor(socketserver.ThreadingTCPServer):
    """IMAP4rev1 mínimo: LOGIN, LIST, SELECT/EXAMINE, UID SEARCH (rango n:*), UID FETCH (cabeceras o BODY.PEEK[]), LOGOUT.
    Registra cada orden recibida (sin la contraseña) para comprobar qué ha enviado Cuadrano."""
    allow_reuse_address, daemon_threads = True, True

    def __init__(self):
        super().__init__(("127.0.0.1", 0), Manejador)
        self.usuario, self.clave, self.rechazo = "ana@gmail.com", CLAVE, None
        self.lista = [rb'(\HasNoChildren) "/" "INBOX"', rb'(\HasChildren \Noselect) "/" "[Gmail]"',
                      rb'(\HasNoChildren \Sent) "/" "[Gmail]/Enviados"', rb'(\HasNoChildren \Trash) "/" "[Gmail]/Papelera"']
        self.buzones = {"INBOX": {"uv": 7, "msgs": {}}, "[Gmail]/Enviados": {"uv": 9, "msgs": {}}}
        self.ordenes, self.busquedas, self.descargas = [], [], []
        threading.Thread(target=self.serve_forever, daemon=True).start()

    def conexion(self, host=None, puerto=None):
        return imaplib.IMAP4("127.0.0.1", self.server_address[1], timeout=5)   # en claro solo aquí: el servidor de mentira


def _tokens(s):
    return [t[1:-1].replace('\\"', '"').replace("\\\\", "\\") if t.startswith('"') else t for t in re.findall(r'"(?:[^"\\]|\\.)*"|\S+', s)]


class Manejador(socketserver.StreamRequestHandler):
    def w(self, b): self.wfile.write(b if isinstance(b, bytes) else b.encode())

    def handle(self):
        s, actual = self.server, None
        self.w("* OK [CAPABILITY IMAP4rev1] listo\r\n")
        while (linea := self.rfile.readline()):
            tag, _, resto = linea.decode().rstrip("\r\n").partition(" ")
            orden, _, args = resto.partition(" ")
            orden = orden.upper()
            if orden == "UID":
                sub, _, args = args.partition(" "); orden = "UID " + sub.upper()
            s.ordenes.append(orden if orden == "LOGIN" else f"{orden} {args}".strip())
            if orden == "CAPABILITY":
                self.w(f"* CAPABILITY IMAP4rev1\r\n{tag} OK listo\r\n")
            elif orden == "LOGIN":
                u, c = _tokens(args)[:2]
                if s.rechazo: self.w(f"{tag} NO {s.rechazo}\r\n")
                elif (u, c) == (s.usuario, s.clave): self.w(f"{tag} OK LOGIN completed\r\n")
                else: self.w(f"{tag} NO [AUTHENTICATIONFAILED] Invalid credentials (Failure)\r\n")
            elif orden == "LIST":
                for l in s.lista: self.w(b"* LIST " + l + b"\r\n")
                self.w(f"{tag} OK LIST completed\r\n")
            elif orden in ("EXAMINE", "SELECT"):
                actual = _tokens(args)[0]
                b = s.buzones.get(actual)
                if not b: self.w(f"{tag} NO no existe\r\n"); actual = None; continue
                self.w(f"* FLAGS (\\Seen)\r\n* {len(b['msgs'])} EXISTS\r\n* OK [UIDVALIDITY {b['uv']}] UIDs valid\r\n")
                self.w(f"{tag} OK [{'READ-ONLY' if orden == 'EXAMINE' else 'READ-WRITE'}] listo\r\n")
            elif orden == "UID SEARCH":
                uids = sorted(s.buzones[actual]["msgs"])
                desde = int(re.search(r"UID (\d+):\*", args).group(1))
                r = [u for u in uids if u >= desde] or uids[-1:]   # como un servidor real: «n:*» incluye siempre el último
                s.busquedas.append((actual, args))
                self.w(f"* SEARCH {' '.join(map(str, r))}\r\n{tag} OK listo\r\n")
            elif orden == "UID FETCH":
                conj, _, items = args.partition(" ")
                msgs = s.buzones[actual]["msgs"]
                for uid in [int(x) for x in conj.split(",")]:
                    if uid not in msgs: continue
                    raw, n = msgs[uid], sorted(msgs).index(uid) + 1
                    if "HEADER.FIELDS" in items:
                        ct = re.search(rb"(?im)^Content-Type:.*(?:\r?\n[ \t].*)*", raw)
                        h = (ct.group(0) if ct else b"") + b"\r\n\r\n"
                        self.w(b"* %d FETCH (UID %d RFC822.SIZE %d BODY[HEADER.FIELDS (CONTENT-TYPE)] {%d}\r\n" % (n, uid, len(raw), len(h)) + h + b")\r\n")
                    else:
                        s.descargas.append((actual, uid))
                        self.w(b"* %d FETCH (UID %d BODY[] {%d}\r\n" % (n, uid, len(raw)) + raw + b")\r\n")
                self.w(f"{tag} OK listo\r\n")
            elif orden == "LOGOUT":
                self.w(f"* BYE\r\n{tag} OK listo\r\n"); return
            else:
                self.w(f"{tag} BAD no permitido aquí\r\n")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.path = str(self.tmp / "i.db"); self.con = init_db(connect(self.path))
        self.cid = self.con.execute("INSERT INTO clientes (nombre, nif) VALUES ('Ana', '12345678Z')").lastrowid
        self.demo = self.con.execute("INSERT INTO clientes (nombre, nif) VALUES ('Demo', ?)", (P.DEMO_NIF,)).lastrowid; self.con.commit()
        self.srv = Servidor()
        self.p = [mock.patch.dict(os.environ, {"TOKEN_ENC_KEY": Fernet.generate_key().decode(), "STORAGE": "local"}),
                  mock.patch.object(config, "DATOS_DIR", self.tmp / "datos"),
                  mock.patch.object(P, "db", lambda: init_db(connect(self.path))),
                  mock.patch.object(P, "sincronizar_ahora", return_value={"estado": "iniciada"}),
                  mock.patch.object(I, "_abrir", side_effect=self.srv.conexion)]
        for p in self.p: p.start()
        self.srv.buzones["INBOX"]["msgs"] = {3: correo("Factura 123", [PDF]), 5: correo("Hola, qué tal"), 8: correo("XML", [XML, EXE])}
        self.srv.buzones["[Gmail]/Enviados"]["msgs"] = {2: correo("Tu factura", [("emitida_7.pdf", b"%PDF-1.4 emitida 7", ("application", "pdf"))])}

    def tearDown(self):
        for p in reversed(self.p): p.stop()
        self.srv.shutdown(); self.srv.server_close(); self.con.close()

    def conectar(self, **k):
        return I.conectar(self.cid, k.get("correo", "ana@gmail.com"), k.get("clave", CLAVE), k.get("host"), k.get("puerto", 993))

    def ficheros(self):
        return sorted(k.rsplit("/", 1)[-1].split("_", 2)[-1] for k in storage.listar(f"sync/{self.cid}"))

    def sync(self):
        return I.sincronizar_cliente(self.con, self.cid, log=lambda *a, **k: None)


class Servidores(unittest.TestCase):
    def test_server_from_domain(self):
        for c, h in (("ana@gmail.com", "imap.gmail.com"), ("ana@googlemail.com", "imap.gmail.com"), ("ana@outlook.es", "outlook.office365.com"),
                     ("ana@hotmail.com", "outlook.office365.com"), ("ana@live.com", "outlook.office365.com"), ("ana@yahoo.es", "imap.mail.yahoo.com"),
                     ("ana@miempresa.es", None), ("no-es-un-correo", None)):
            self.assertEqual(I.servidor(c), h, c)

    def test_backfill_window(self):
        self.assertEqual(I.inicio_backfill(date(2026, 10, 22)), date(2026, 1, 1))   # el trimestre anterior (julio) ya está en el año
        self.assertEqual(I.inicio_backfill(date(2027, 2, 3)), date(2026, 10, 1))    # enero-marzo: también el 4T del año pasado
        self.assertEqual(I.inicio_backfill(date(2026, 4, 1)), date(2026, 1, 1))

    def test_only_ssl_993_and_public_hosts(self):
        for host, puerto, cod in (("imap.gmail.com", 143, "puerto"), ("imap.gmail.com", 465, "puerto"), ("127.0.0.1", 993, "host"),
                                  ("imap gmail com", 993, "host"), ("", 993, "host")):
            with self.assertRaises(I.ErrorIMAP) as e: I._abrir(host, puerto)
            self.assertEqual(e.exception.codigo, cod, host)
        for ip in ("127.0.0.1", "10.1.2.3", "169.254.169.254", "192.168.1.5", "::1"):   # nombre público que apunta a la red interna
            fam = socket.AF_INET6 if ":" in ip else socket.AF_INET
            with mock.patch.object(socket, "getaddrinfo", return_value=[(fam, socket.SOCK_STREAM, 6, "", (ip, 993))]), \
                 mock.patch.object(I, "_IMAPSSL") as ssl_, self.assertRaises(I.ErrorIMAP) as e:
                I._abrir("imap.example.com", 993)
            self.assertEqual(e.exception.codigo, "host"); ssl_.assert_not_called()
        with mock.patch.object(socket, "getaddrinfo", return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("142.250.1.108", 993))]), \
             mock.patch.object(I, "_IMAPSSL") as ssl_:
            I._abrir("IMAP.Gmail.com.", 993)
        ssl_.assert_called_once_with("imap.gmail.com", "142.250.1.108")   # conecta a la IP comprobada; el certificado, del nombre
        self.assertTrue(issubclass(I._IMAPSSL, imaplib.IMAP4_SSL))
        ctx = I._contexto()
        self.assertTrue(ctx.check_hostname); self.assertEqual(ctx.verify_mode, __import__("ssl").CERT_REQUIRED)
        src = Path(I.__file__).read_text(encoding="utf-8")
        self.assertNotRegex(src, r"IMAP4\((?!_SSL)|IMAP4_stream|starttls")   # nunca una conexión en claro

    def test_login_error_messages(self):
        casos = (("[AUTHENTICATIONFAILED] Invalid credentials (Failure)", "credenciales"),
                 ("Application-specific password required: https://support.google.com/accounts/answer/185833 (Failure)", "doble_factor"),
                 ("[ALERT] Please log in via your web browser: https://support.google.com/mail/accounts/answer/78754 (Failure)", "doble_factor"),
                 ("[ALERT] Your account is not enabled for IMAP use. Please visit your Gmail settings page and enable your account for IMAP access. (Failure)", "imap"),
                 ("LOGIN failed.", "credenciales"), ("[AUTHENTICATIONFAILED] LOGIN Invalid credentials", "credenciales"))
        for txt, cod in casos:
            self.assertEqual(I.clasificar(imaplib.IMAP4.error(txt.encode())), cod, txt)
        self.assertIn("contraseña de aplicación", I.ErrorIMAP("credenciales", "imap.gmail.com").mensaje())
        self.assertIn("account.microsoft.com", I.ErrorIMAP("credenciales", "outlook.office365.com").mensaje())   # su contraseña de aplicación
        self.assertIn("puerto 993", I.ErrorIMAP("puerto").mensaje())


class Conectar(Base):
    def row(self): return self.con.execute("SELECT correo, host, clave_enc, estado, fallos, desde FROM imap_cuentas WHERE cliente_id=?", (self.cid,)).fetchone()

    def test_login_errors_are_clear_and_nothing_is_saved(self):
        r = self.conectar(clave="mala")
        self.assertFalse(r["ok"]); self.assertIn("no son correctos", r["error"]); self.assertIn("contraseña de aplicación", r["error"])
        self.srv.rechazo = "Application-specific password required: https://support.google.com/accounts/answer/185833 (Failure)"
        r = self.conectar(); self.assertIn("verificación en dos pasos", r["error"])
        self.srv.rechazo = "[ALERT] Your account is not enabled for IMAP use. (Failure)"
        r = self.conectar(); self.assertIn("IMAP activado", r["error"])
        self.assertIsNone(self.row())
        with mock.patch.object(I, "_abrir", side_effect=I.ErrorIMAP("red", "imap.gmail.com")):
            self.assertIn("No hemos podido conectar con imap.gmail.com", self.conectar()["error"])
        self.assertIn("Avanzado", I.conectar(self.cid, "ana@miempresa.es", CLAVE)["error"])   # dominio propio sin servidor
        self.assertIn("puerto 993", self.conectar(host="imap.miempresa.es", puerto=143)["error"])
        self.assertIn("demo", I.conectar(self.demo, "ana@gmail.com", CLAVE)["error"])
        self.assertIsNone(self.row())

    def test_saved_encrypted_never_shown_and_disconnect_deletes_it(self):
        self.assertEqual(self.conectar(clave="abcd wxyz efgh qrst"), {"ok": True})   # Gmail la enseña en grupos de 4
        correo_, host, enc, est, fallos, desde = self.row()
        self.assertEqual((correo_, host, est, fallos), ("ana@gmail.com", "imap.gmail.com", "conectado", 0))
        self.assertNotIn(CLAVE, enc)
        from core.google_oauth import descifrar
        self.assertEqual(descifrar(enc), CLAVE)
        self.assertEqual(desde, I.inicio_backfill(date.today()).isoformat())
        e = I.estado(self.cid)
        self.assertEqual(set(e), {"correo", "host", "tipo", "estado", "error", "ultima"}); self.assertEqual(e["tipo"], "imap")
        self.assertNotIn(CLAVE, repr(e)); self.assertNotIn(enc, repr(e))
        P.sincronizar_ahora.assert_called_with(self.cid, forzar=True)   # primera búsqueda nada más conectar
        self.assertTrue(I.desconectar(self.cid))
        self.assertIsNone(self.row()); self.assertIsNone(I.estado(self.cid))
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM imap_carpetas WHERE cliente_id=?", (self.cid,)).fetchone()[0], 0)
        self.assertFalse(I.desconectar(self.cid))

    def test_custom_server(self):
        self.srv.usuario = "ana@miempresa.es"
        self.assertTrue(I.conectar(self.cid, "Ana@MiEmpresa.es", CLAVE, "IMAP.MiEmpresa.es", 993)["ok"])
        self.assertEqual(self.row()[:2], ("ana@miempresa.es", "imap.miempresa.es"))


class Carpetas(unittest.TestCase):
    def lista(self, *lineas):
        m = mock.MagicMock(); m.list.return_value = ("OK", list(lineas)); return I.carpetas(m)

    def test_sent_by_special_use_flag(self):
        self.assertEqual(self.lista(rb'(\HasNoChildren) "/" "INBOX"', rb'(\HasNoChildren \Sent) "/" "[Gmail]/Enviados"'), ["INBOX", "[Gmail]/Enviados"])
        self.assertEqual(self.lista(rb'(\HasNoChildren) "/" INBOX', rb'(\Sent \HasNoChildren) "/" "Sent Items"', rb'(\Drafts) "/" Drafts'),
                         ["INBOX", "Sent Items"])   # Outlook
        self.assertEqual(self.lista(rb'(\HasNoChildren) "." INBOX', (rb'(\HasNoChildren \Sent) "." {16}', b"INBOX.Enviad\"os")),
                         ["INBOX", 'INBOX.Enviad"os'])   # nombre como literal

    def test_sent_by_name_without_flags(self):
        self.assertEqual(self.lista(rb'() "/" "INBOX"', rb'(\Noselect) "/" "[Gmail]"', rb'() "/" "[Gmail]/Sent Mail"'), ["INBOX", "[Gmail]/Sent Mail"])
        self.assertEqual(self.lista(rb'() "/" "INBOX"', rb'() "/" "[Gmail]/Enviados"'), ["INBOX", "[Gmail]/Enviados"])
        self.assertEqual(self.lista(rb'() "/" "INBOX"', rb'() "/" "Archivo"'), ["INBOX"])   # sin Enviados: solo Recibidos


class Escaneo(Base):
    def test_backfill_then_only_new_mail(self):
        self.assertTrue(self.conectar()["ok"])
        r = self.sync()
        self.assertEqual((r["estado"], r["nuevos"]), ("ok", 3))
        self.assertEqual(self.ficheros(), ["emitida_7.pdf", "factura.xml", "factura_123.pdf"])   # el .exe y el correo sin adjuntos, no
        self.assertEqual(sorted(self.srv.descargas), [("INBOX", 3), ("INBOX", 8), ("[Gmail]/Enviados", 2)])   # solo con adjuntos
        since = I._fecha(I.inicio_backfill(date.today()))
        self.assertEqual(self.srv.busquedas[0], ("INBOX", f'UID 1:* SINCE {since} X-GM-RAW "has:attachment"'))
        self.assertEqual(dict(self.con.execute("SELECT carpeta, ultimo_uid FROM imap_carpetas WHERE cliente_id=?", (self.cid,)).fetchall()),
                         {"INBOX": 8, "[Gmail]/Enviados": 2})
        self.assertIsNotNone(self.con.execute("SELECT last_sync_imap FROM clientes WHERE id=?", (self.cid,)).fetchone()[0])
        self.srv.descargas.clear()
        self.assertEqual(self.sync()["nuevos"], 0)   # nada nuevo: el servidor devuelve el UID 8 para «9:*» y se ignora
        self.assertEqual(self.srv.descargas, [])
        self.assertIn(("INBOX", f'UID 9:* SINCE {since} X-GM-RAW "has:attachment"'), self.srv.busquedas)
        self.srv.buzones["INBOX"]["msgs"][12] = correo("Factura 124", [("factura_124.pdf", b"%PDF-1.4 factura 124", ("application", "pdf"))])
        self.assertEqual(self.sync()["nuevos"], 1)
        self.assertEqual(self.srv.descargas, [("INBOX", 12)])
        self.assertIn("factura_124.pdf", self.ficheros())

    def test_new_uidvalidity_rescans_without_duplicates(self):
        self.assertTrue(self.conectar()["ok"]); self.sync()
        self.srv.buzones["INBOX"]["uv"] = 99; self.srv.descargas.clear()
        self.assertEqual(self.sync()["nuevos"], 0)   # vuelve a mirar desde el principio, pero los mismos ficheros no se repiten
        self.assertEqual(sorted(u for f, u in self.srv.descargas if f == "INBOX"), [3, 8])
        self.assertEqual(self.con.execute("SELECT uidvalidity FROM imap_carpetas WHERE carpeta='INBOX'").fetchone()[0], 99)

    def test_read_only_on_the_wire(self):
        self.assertTrue(self.conectar()["ok"]); self.sync()
        self.srv.buzones["INBOX"]["msgs"][20] = correo("Otra", [PDF]); self.sync()
        enviadas = {" ".join(o.split(" ")[:2]) if o.startswith("UID ") else o.split(" ")[0] for o in self.srv.ordenes}
        self.assertLessEqual(enviadas, PERMITIDAS, enviadas)
        self.assertFalse([o for o in self.srv.ordenes if re.search(r"\b(STORE|EXPUNGE|COPY|MOVE|DELETE|APPEND|CLOSE|SELECT)\b", o)])
        fetch = [o for o in self.srv.ordenes if o.startswith("UID FETCH")]
        self.assertTrue(fetch and all("BODY.PEEK[" in o and "BODY[" not in o for o in fetch), fetch)   # nunca marca como leído
        g = I._SoloLectura(mock.MagicMock())
        for orden, args in (("STORE", ("1", "+FLAGS", "(\\Deleted)")), ("COPY", ("1", "Trash")), ("MOVE", ("1", "Trash")),
                            ("EXPUNGE", ()), ("FETCH", ("1", "(BODY[])")), ("FETCH", ("1", "(RFC822)"))):
            with self.assertRaises(PermissionError): g.uid(orden, *args)
        g._m.uid.assert_not_called()
        self.assertFalse(hasattr(g, "store") or hasattr(g, "expunge") or hasattr(g, "copy") or hasattr(g, "delete"))
        g.select('"INBOX"'); g._m.select.assert_called_once_with('"INBOX"', readonly=True)

    def test_three_auth_failures_mark_it_disconnected(self):
        self.assertTrue(self.conectar()["ok"])
        self.srv.clave = "otra"   # el usuario borró la contraseña de aplicación
        estados = [self.sync()["estado"] for _ in range(3)]
        self.assertEqual(estados, ["auth", "auth", "desconectado"])
        self.assertEqual(I.estado(self.cid)["estado"], "desconectado")
        self.assertEqual(I.cuentas(self.con), [])
        self.srv.ordenes.clear()
        self.assertEqual(self.sync()["estado"], "sin_cuenta"); self.assertEqual(self.srv.ordenes, [])   # ya no se intenta
        self.srv.clave = CLAVE
        self.assertTrue(self.conectar()["ok"]); self.assertEqual(I.estado(self.cid)["estado"], "conectado")

    def test_success_resets_the_failure_count(self):
        self.assertTrue(self.conectar()["ok"])
        self.srv.clave = "otra"; self.sync(); self.sync()
        self.srv.clave = CLAVE; self.assertEqual(self.sync()["estado"], "ok")
        self.srv.clave = "otra"; self.sync(); self.sync()
        self.assertEqual(I.estado(self.cid)["estado"], "conectado")   # 2 + 2, nunca 3 seguidos

    def test_timeouts_and_broken_servers_do_not_raise(self):
        self.assertTrue(self.conectar()["ok"])
        with mock.patch.object(I, "_abrir", side_effect=socket.timeout("timed out")):
            r = self.sync()
        self.assertEqual((r["estado"], r["error"]), ("error", "TimeoutError"))
        self.assertEqual(I.estado(self.cid)["estado"], "conectado")   # un timeout no cuenta como contraseña mala
        with mock.patch.object(I, "_abrir", side_effect=I.ErrorIMAP("red", "imap.gmail.com")):
            self.assertEqual(self.sync()["error"], "red")


class Trabajo(Base):
    """El trabajo de cada hora (sincronizar) y «Sincronizar ahora» con el escaneo de Google apagado."""
    def setUp(self):
        super().setUp()
        os.environ.pop("GOOGLE_SCAN", None)
        self.otro = self.con.execute("INSERT INTO clientes (nombre, nif) VALUES ('Bea', '87654321X')").lastrowid; self.con.commit()

    def test_one_broken_account_does_not_stop_the_job(self):
        self.assertTrue(self.conectar()["ok"])
        self.srv.usuario = "bea@gmail.com"
        self.assertTrue(I.conectar(self.otro, "bea@gmail.com", CLAVE)["ok"])
        abrir = mock.Mock(side_effect=[socket.timeout("timed out"), self.srv.conexion()])   # la 1ª cuenta no responde
        with mock.patch.object(I, "_abrir", abrir), mock.patch.object(P, "procesar", return_value="gasto") as proc:
            res = P.sincronizar(self.con, log=lambda *a, **k: None)
        self.assertEqual((res[self.cid]["imap"], res[self.otro]["imap"]), ("error", "ok"))
        self.assertEqual(res[self.otro]["procesados"], 3)
        self.assertTrue(all("/imap_" in str(c.args[0]).replace("\\", "/") for c in proc.call_args_list))

    def test_imap_runs_with_google_scan_off(self):
        self.assertEqual(P.sincronizar(self.con, log=lambda *a, **k: None), {})   # nadie con IMAP: como antes
        self.assertTrue(self.conectar()["ok"])
        self.p[3].stop()   # el «Sincronizar ahora» de verdad
        try:
            self.assertEqual(P.sincronizar_ahora(self.otro)["estado"], "pausado")   # sin IMAP y sin Google: nada que hacer
            hecho = threading.Event()
            with mock.patch.object(P, "sincronizar", side_effect=lambda *a, **k: hecho.set()) as job:
                self.assertEqual(P.sincronizar_ahora(self.cid)["estado"], "iniciada")
                self.assertTrue(hecho.wait(5))
            self.assertEqual(job.call_args.kwargs["solo"], self.cid)
        finally:
            self.p[3].start()


class SinFugas(Base):
    def test_password_never_in_logs(self):
        buf, registros = io.StringIO(), []
        h = logging.StreamHandler(buf); h.setLevel(logging.DEBUG)
        raiz = logging.getLogger(); nivel = raiz.level; raiz.addHandler(h); raiz.setLevel(logging.DEBUG)
        anota = lambda *a, **k: registros.append(" ".join(map(str, a)))
        try:
            with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
                self.conectar(clave=CLAVE + "x")                       # rechazada
                self.conectar()                                        # aceptada
                I.sincronizar_cliente(self.con, self.cid, log=anota)   # bien
                self.srv.clave = "otra"
                for _ in range(3): I.sincronizar_cliente(self.con, self.cid, log=anota)   # rechazada hasta desconectar
                with mock.patch.object(I, "_abrir", side_effect=socket.timeout("timed out")):
                    self.conectar(); I.sincronizar_cliente(self.con, self.cid, log=anota)
        finally:
            raiz.removeHandler(h); raiz.setLevel(nivel)
        todo = buf.getvalue() + out.getvalue() + err.getvalue() + "\n".join(registros)
        self.assertTrue(todo)   # hubo registros
        for secreto in (CLAVE, CLAVE + "x", CLAVE[:8]):
            self.assertNotIn(secreto, todo)
        filas = self.con.execute("SELECT * FROM imap_cuentas").fetchall() + self.con.execute("SELECT * FROM imap_carpetas").fetchall()
        self.assertNotIn(CLAVE, repr(filas))   # en la BD solo cifrada


if __name__ == "__main__":
    unittest.main()
