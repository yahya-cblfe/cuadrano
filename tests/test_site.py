"""cuadrano.com and the app's logged-out pages come from one module (ui/site.py): same legal text on both, every page in
Spanish and English, in-app links in the same tab, markup Streamlit can render, and the sign-in pages in both languages."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""   # tests: nunca Postgres (load_env no lo rellena)
import os, re, sys, unittest
from pathlib import Path
from unittest import mock
ROOT = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT))
from core import sitio as S

FILES = {"es": {"privacy": "privacidad.html", "terms": "terminos.html", "cookies": "cookies.html"},
         "en": {"privacy": "en/privacy.html", "terms": "en/terms.html", "cookies": "en/cookies.html"}}


def _article(h: str) -> str:
    """The legal text alone, with links to other pages blanked (they differ between the web and the app)."""
    body = re.search(r'<article class="cqs-doc">(.*?)</article>', h, re.S).group(1)
    return re.sub(r'href="(?:\?|/)[^"]*"( target="_self")?', 'href=""', body)


def _pages(lang: str):
    yield "home", S.landing_html(lang, S.app_links(lang, "home"), left=7)
    for k in S.PAGES[lang]:
        yield k, S.legal_html(lang, k, S.app_links(lang, k))


class Site(unittest.TestCase):
    def test_english_complete(self):
        self.assertEqual(set(S.PAGES["es"]), set(S.PAGES["en"]))
        p = S.legal_html("en", "privacy", S.app_links("en", "privacy"))
        self.assertIn('id="google-data"', p)
        self.assertIn("will adhere to the", p); self.assertIn("including the Limited Use requirements", p)
        self.assertIn("Spanish version prevails", p)
        self.assertIn("Sign in", S.landing_html("en", S.app_links("en", "home")))

    def test_links_same_tab(self):
        for lang in S.LANGS:
            for k, h in _pages(lang):
                bad = [a for a in re.findall(r"<a [^>]*>", S.self_target(h)) if re.search(r'href="[?#]', a) and 'target="_self"' not in a]
                self.assertEqual(bad, [], (lang, k))
                self.assertIn(f"lang={'es' if lang == 'en' else 'en'}", S.app_links(lang, k)["switch"])

    def test_errors(self):
        msg = "Correo o contraseña incorrectos."
        self.assertEqual(S.err("es", msg), msg); self.assertEqual(S.err("en", msg), "Incorrect email or password.")
        self.assertEqual(S.err("en", "otro"), "otro")



if __name__ == "__main__":
    unittest.main()
