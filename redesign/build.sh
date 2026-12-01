#!/usr/bin/env bash
# Full local build. Legal pages are regenerated from core/sitio.py (the legal source in this repo).
set -euo pipefail
cd "$(dirname "$0")"
# Legales: NO se regeneran por ahora (las publicadas llevan cambios a mano; ver tools/build_legal.py). Con todo pasado a
# core/sitio.py: python3 tools/build_legal.py ../core/sitio.py --force
python3 tools/stamp_css.py
(cd app && npm run "build:${API_MODE:-mock}")
