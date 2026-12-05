#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"

echo "=================================================="
echo "  TransAI - Copiloto Forense CMF / IPSA (Local)"
echo "=================================================="

if command -v git >/dev/null 2>&1; then
  echo "[1/4] Buscando actualizaciones en GitHub..."
  git pull --ff-only || true
fi

if [ ! -d ".venv" ]; then
  echo "[2/4] Creando entorno virtual Python..."
  python3 -m venv .venv
fi

echo "[3/4] Verificando dependencias..."
.venv/bin/pip install -q -r requirements.txt

if [ ! -f ".env" ]; then
  cp .env.example .env
  echo "[AVISO] Se creo .env desde .env.example. Editalo para agregar tu GEMINI_API_KEY gratuita."
fi

echo "[4/4] Iniciando TransAI en http://localhost:8000 ..."
if command -v open >/dev/null 2>&1; then
  (sleep 2 && open http://localhost:8000) &
elif command -v xdg-open >/dev/null 2>&1; then
  (sleep 2 && xdg-open http://localhost:8000) &
fi

.venv/bin/uvicorn backend.main:app --host 127.0.0.1 --port 8000
