"""PBKDF2 600k + rehash de hashes viejos (200k) al entrar; sobre una BD SQLite temporal (no toca facturas.db)."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""   # tests: nunca Postgres (load_env no lo rellena)
import os, sys, sqlite3, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ["DATABASE_URL"] = ""
from core import auth
from core.db import connect, init_db

DB = os.path.join(tempfile.mkdtemp(), "auth_test.db")
init_db(connect(DB)).close(); auth.init_db(DB)

def fila(email):
    c = sqlite3.connect(DB); r = c.execute("SELECT password_hash, salt, pw_iter FROM usuarios WHERE email=?", (email,)).fetchone(); c.close(); return r

def test_nuevo_usuario_600k():
    auth.register("nuevo@test.local", "secreta123", "A41022781", db=DB)
    assert fila("nuevo@test.local")[2] == auth.ITER == 600_000
    assert auth.login("nuevo@test.local", "secreta123", db=DB) is not None
    assert auth.login("nuevo@test.local", "mala12345", db=DB) is None

def test_rehash_legacy():
    auth.register("viejo@test.local", "secreta123", "B00000000", db=DB)
    salt = os.urandom(16)
    c = sqlite3.connect(DB)
    c.execute("UPDATE usuarios SET password_hash=?, salt=?, pw_iter=NULL WHERE email=?",
              (auth._hash("secreta123", salt, 200_000), salt.hex(), "viejo@test.local")); c.commit(); c.close()
    assert auth.login("viejo@test.local", "mala12345", db=DB) is None and fila("viejo@test.local")[2] is None
    assert auth.login("viejo@test.local", "secreta123", db=DB) is not None
    h, s, it = fila("viejo@test.local")
    assert it == 600_000 and s != salt.hex()
    assert auth.login("viejo@test.local", "secreta123", db=DB) is not None

def test_email_inexistente():
    assert auth.login("nadie@test.local", "secreta123", db=DB) is None

if __name__ == "__main__":
    for f in (test_nuevo_usuario_600k, test_rehash_legacy, test_email_inexistente): f()
    print("OK")
