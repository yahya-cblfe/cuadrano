#!/usr/bin/env bash
# Preparación de una sesión de Claude Code en la nube (claude.ai/code › Environments › Setup script):
#   bash scripts/cloud-setup.sh
# Instala lo necesario para las pruebas de Python y para compilar la app (redesign/app). Sin secretos: la nube no
# despliega ni toca producción; las pruebas usan BD temporales (DATABASE_URL vacío).
set -euo pipefail
cd "$(dirname "$0")/.."

python3 -m venv .venv
. .venv/bin/activate
python -m pip install --quiet --upgrade pip
python -m pip install --quiet -r requirements.txt

if command -v npm >/dev/null 2>&1; then
  (cd redesign/app && npm ci --no-audit --no-fund --loglevel=error)
else
  echo "aviso: npm no está; la app (redesign/app) no se podrá compilar en esta sesión" >&2
fi

echo "listo: pruebas con  PYTHONUTF8=1 DATABASE_URL= .venv/bin/python -m unittest discover tests"
