"""Correo de confirmación de reenvío de Gmail: código y/o enlace, en inglés o español, texto o HTML, y solo si Google lo firma."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""   # tests: nunca Postgres (load_env no lo rellena)
import os, sys, tempfile, unittest
from email import message_from_bytes, policy
from email.message import EmailMessage
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import inbound_email as E
from core.db import connect, init_db

LINK = "https://mail-settings.google.com/mail/vf-%5BANGjdJ8x%5D-abc_DEF?x=1"


def mail(subject, body, ctype="text/plain", auth="mx.cloudflare.net; dkim=pass header.d=google.com header.s=20230601; spf=pass"):
    hdr = f"Authentication-Results: {auth}\n" if auth else ""
    return (f"From: Gmail Team <forwarding-noreply@google.com>\nTo: facturas+abc123@cuadrano.com\n{hdr}Subject: {subject}\n"
            f"Content-Type: {ctype}; charset=UTF-8\n\n{body}\n").encode()


class Parse(unittest.TestCase):
    def p(self, raw): return E.confirmacion_de(message_from_bytes(raw, policy=policy.default))

    def test_code_in_subject_english(self):
        self.assertEqual(self.p(mail("(#123456789) Gmail Forwarding Confirmation - Receive Mail from ana@gmail.com", f"Confirm: {LINK}")),
                         ("123456789", LINK))

    def test_spanish_code_in_body(self):
        self.assertEqual(self.p(mail("Confirmación de reenvío de Gmail - Recibir correo de ana@gmail.com",
                                     "Código de confirmación: 987 654 321")), ("987654321", None))

    def test_html_link_only(self):
        body = f'<p>Para confirmar haz clic en <a href="{LINK.replace("&", "&amp;")}">este enlace</a>.</p>'
        self.assertEqual(self.p(mail("Confirmación de reenvío de Gmail", body, "text/html")), (None, LINK))

    def test_address_digits_are_not_a_code(self):
        self.assertEqual(self.p(mail("Gmail Forwarding Confirmation", "forward to facturas+00852253da@cuadrano.com")), (None, None))


class Store(unittest.TestCase):
    def setUp(self):
        self.path = os.path.join(tempfile.mkdtemp(), "t.db"); self.con = init_db(connect(self.path))
        self.cid = self.con.execute("INSERT INTO clientes (nombre, nif) VALUES ('T', '12345678Z')").lastrowid; self.con.commit()
        self.dest = f"facturas+{E.codigo_buzon(self.con, self.cid)}@cuadrano.com"

    def row(self): return self.con.execute("SELECT confirmacion, confirmacion_url FROM email_buzones WHERE cliente_id=?", (self.cid,)).fetchone()

    def test_saves_code_and_link(self):
        r = E.procesar_email(mail("(#123456789) Gmail Forwarding Confirmation", f"Link: {LINK}"), self.dest, self.con)
        self.assertEqual(r["estado"], "confirmacion"); self.assertEqual(self.row(), ("123456789", LINK))
        with mock.patch("core.pipeline.db", lambda: connect(self.path)):
            self.assertEqual(E.enlace_confirmacion(self.cid), LINK)

    def test_spoofed_sender_without_google_dkim_is_ignored(self):
        r = E.procesar_email(mail("(#111111111) Gmail Forwarding Confirmation", "https://mail.google.com/mail/x",
                                  auth="mx.cloudflare.net; dkim=fail header.d=evil.example; spf=fail"), self.dest, self.con)
        self.assertEqual(r["estado"], "descartado"); self.assertEqual(self.row(), (None, None))

    def test_confirmation_with_attachment_is_never_an_invoice(self):
        m = EmailMessage()
        m["From"], m["To"], m["Subject"] = "Gmail Team <forwarding-noreply@google.com>", self.dest, "(#123456789) Gmail Forwarding Confirmation"
        m["Authentication-Results"] = "mx.cloudflare.net; dkim=pass header.d=google.com; spf=pass"
        m.set_content(f"Factura adjunta. Link: {LINK}")
        m.add_attachment(b"%PDF-1.4 factura", maintype="application", subtype="pdf", filename="factura.pdf")
        with mock.patch("core.pipeline.ingest_file") as ing, mock.patch("core.pipeline.marcar_sync") as ms:
            r = E.procesar_email(m.as_bytes(), self.dest, self.con)
        self.assertEqual(r["estado"], "confirmacion"); ing.assert_not_called(); ms.assert_not_called()
        self.assertEqual(self.row(), ("123456789", LINK))
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM facturas").fetchone()[0], 0)

    def test_code_is_stored_only_for_the_addressed_account(self):
        otro = self.con.execute("INSERT INTO clientes (nombre, nif) VALUES ('O', '87654321X')").lastrowid; self.con.commit()
        dest_otro = f"facturas+{E.codigo_buzon(self.con, otro)}@cuadrano.com"
        E.procesar_email(mail("(#123456789) Gmail Forwarding Confirmation", f"Link: {LINK}"), self.dest, self.con)
        self.assertEqual(self.row(), ("123456789", LINK))
        self.assertEqual(self.con.execute("SELECT confirmacion, confirmacion_url FROM email_buzones WHERE cliente_id=?",
                                          (otro,)).fetchone(), (None, None))
        with mock.patch("core.pipeline.db", lambda: connect(self.path)):
            self.assertEqual(E.confirmacion_gmail(self.cid), "123456789")
            self.assertIsNone(E.confirmacion_gmail(otro)); self.assertIsNone(E.enlace_confirmacion(otro))
        self.assertNotEqual(dest_otro, self.dest)


if __name__ == "__main__":
    unittest.main()
