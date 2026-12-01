"""Lo que nunca debe acabar en Cloud Build ni en la imagen: secretos, BD, worktrees de .claude/ y el frontend redesign/."""
import os, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent


class Ignores(unittest.TestCase):
    def lineas(self, f):
        return {l.strip() for l in (ROOT / f).read_text(encoding="utf-8").splitlines() if l.strip() and not l.startswith("#")}

    def test_docker_and_gcloud_ignore(self):
        for f in (".dockerignore", ".gcloudignore"):
            l = self.lineas(f)
            for x in (".env", "*.db", "credentials.json", "token*.json", ".streamlit/secrets.toml", ".claude/", "redesign/"):
                self.assertIn(x, l, f"{x} falta en {f}")


if __name__ == "__main__":
    unittest.main()
