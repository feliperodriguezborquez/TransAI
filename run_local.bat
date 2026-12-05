@echo off
setlocal
cd /d "%~dp0"

echo ==================================================
echo   TransAI - Copiloto Forense CMF / IPSA (Local)
echo ==================================================

REM 1. Actualizar mejoras desde GitHub si existe git
where git >nul 2>nul
if %errorlevel%==0 (
    echo [1/4] Buscando actualizaciones en GitHub...
    git pull --ff-only 2>nul
)

REM 2. Crear entorno virtual si no existe
if not exist ".venv\Scripts\python.exe" (
    echo [2/4] Creando entorno virtual Python...
    python -m venv .venv
)

echo [3/4] Verificando dependencias...
.venv\Scripts\pip.exe install -q -r requirements.txt

REM 3. Crear .env si no existe
if not exist ".env" (
    copy ".env.example" ".env" >nul
    echo [AVISO] Se creo .env desde .env.example. Editalo para agregar tu GEMINI_API_KEY gratuita.
)

REM 4. Abrir navegador y levantar servidor FastAPI
echo [4/4] Iniciando TransAI en http://localhost:8000 ...
start "" http://localhost:8000
.venv\Scripts\uvicorn.exe backend.main:app --host 127.0.0.1 --port 8000

pause
