"""dkim_google solo cree la cabecera de autenticación que añade Cloudflare (la de arriba), no las del remitente."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""
import email, os, sys, unittest
from email import policy
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core.inbound_email import dkim_google

CF_OK = "mx.cloudflare.net; dkim=pass header.d=google.com header.s=20230601; spf=pass"
CF_FAIL = "mx.cloudflare.net; dkim=fail header.d=evil.example; spf=fail"


def msg(*cabeceras):
    raw = "".join(f"{k}: {v}\n" for k, v in cabeceras) + "From: forwarding-noreply@google.com\nSubject: x\n\nhola\n"
    return email.message_from_string(raw, policy=policy.default)


class Dkim(unittest.TestCase):
    def test_cloudflare_pass(self):
        self.assertTrue(dkim_google(msg(("Authentication-Results", CF_OK))))

    def test_sender_forged_header_below_cloudflare_is_ignored(self):
        self.assertFalse(dkim_google(msg(("Authentication-Results", CF_FAIL), ("Authentication-Results", CF_OK))))

    def test_top_header_not_from_cloudflare(self):
        self.assertFalse(dkim_google(msg(("Authentication-Results", "evil.example; dkim=pass header.d=google.com"))))

    def test_without_any_auth_header_it_cannot_check_and_accepts(self):
        self.assertTrue(dkim_google(msg()))   # como en producción hasta ahora: sin cabeceras no hay nada que comprobar

    def test_pass_must_be_for_google(self):
        self.assertFalse(dkim_google(msg(("Authentication-Results", "mx.cloudflare.net; dkim=pass header.d=evil.example; x=header.d=google.com"))))
        self.assertFalse(dkim_google(msg(("Authentication-Results", "mx.cloudflare.net; dkim=pass header.d=google.com.evil.example"))))

    def test_arc_fallback(self):
        self.assertTrue(dkim_google(msg(("ARC-Authentication-Results", "i=1; " + CF_OK))))


if __name__ == "__main__":
    unittest.main()
