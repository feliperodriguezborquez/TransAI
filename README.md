# TransAI — Inteligencia Bursátil Chile (CMF · IPSA · IGPA)

Plataforma web de inteligencia financiera para inversionistas autónomos en la **Bolsa de Santiago (IPSA / IGPA)** y normativa **CMF Chile**, diseñada para operar con **presupuesto \$0/mes** en la nube (**Render Free + Supabase Free + GitHub Actions + Gemini API Free Tier + Gmail SMTP/IMAP**).

---

## Funcionalidades Principales

- **Mi Portafolio y Decisiones:** Organiza acciones en *En Portafolio*, *Quiero Comprar*, *Quiero Vender* y *Observando*, con precios en vivo, valorización en **CLP y UF**, rentabilidad latente, precios objetivo y alertas.
- **Descarga Real CMF Chile (`cmfchile.cl`):** Catálogo de **72 empresas del IGPA (28 IPSA + 44 IGPA)** con descarga oficial de **EE.FF.**, **Análisis Razonado**, **Hechos Esenciales** y **Transacciones de Insiders (Art. 20 Ley 18.045)**.
- **Auditoría Forense con IA (`gemini-3.5-flash-lite` Free Tier):** Semáforo ejecutivo, tabla QoQ/YoY/LTM, múltiplos reales (`P/U`, `EV/EBITDA`, `FCF Yield`), detección de maquillaje contable (*one-offs*, divergencia Utilidad vs. FCO), consistencia narrativa, señales *forward-looking* y citas clicables que abren el visor `PDF.js` en la página exacta.
- **Chat "Pregúntale al Balance" (Modo Ahorro Inteligente):** Responde preguntas sobre los estados financieros citando páginas exactas, ahorrando ~90% de tokens frente a subir PDFs completos en cada turno.
- **Gráfico de Acciones, Bolsa y Análisis Técnico:** Puntas Nivel 1 (Bid/Ask/Spread), curvas activables (`SMA 20/50/200`, `EMA 21`, `Bollinger`, **curva personalizada**), `RSI (14)`, `MACD`, y líneas de tu portafolio.
- **Análisis Fundamental y Comparador Multi-Trimestre:** Ficha completa de valorización/rentabilidad/solidez + matriz interactiva de 5+ trimestres lado a lado + exportación a **Excel (`.xlsx` de 4 hojas)**.
- **Análisis Conjunto por Rubro:** 11 rubros chilenos ponderados por **Volumen Transado** y **Capitalización Bursátil**, con descuentos/primas frente al sector y tesis IA.
- **Calendario Visual de Resultados y Dividendos:** Grilla mensual + agenda cronológica filtrable por tipo (*Resultados*, *Dividendos*, *Juntas*, *Publicados CMF*).
- **Mis Reglas de Compra / Venta:** Reglas numéricas instantáneas y pautas en texto o archivo (`.txt`/`.pdf`) evaluadas por IA.
- **Correo y Cartolas (Modo Seguro Solo Lectura):** Envío automático de reportes + PDFs adjuntos vía Gmail SMTP, y lector IMAP estrictamente restringido a dominios de corredoras chilenas autorizadas.
- **Acceso Privado en la Nube:** Control de acceso por lista blanca de correos (`ALLOWED_EMAILS`) mediante cookies firmadas `HttpOnly` (configurado solo en variables de entorno, nunca en el código).

---

## Despliegue Gratuito en la Nube (\$0/mes)

### 1. Base de Datos y Storage PDF — Supabase (Plan Free: 500 MB DB + 1 GB Storage)
1. Crea un proyecto gratuito en [Supabase](https://supabase.com).
2. En **Project Settings → Database**, copia la **URI de PostgreSQL** (`DATABASE_URL`).
3. En **Storage**, crea un bucket privado llamado `transai-pdfs`.
4. En **Project Settings → API**, copia `Project URL` (`SUPABASE_URL`) y la llave `service_role` (`SUPABASE_KEY`).

### 2. Hosting Web — Render (Plan Free)
1. En [Render](https://render.com) crea un **Blueprint** o **Web Service** conectado a este repositorio (detectará [render.yaml](render.yaml) automáticamente).
2. Configura estas variables de entorno en Render:
   - `GEMINI_API_KEY`: tu API Key gratuita de [Google AI Studio](https://aistudio.google.com/apikey) (sin tarjeta).
   - `DATABASE_URL`: URI PostgreSQL de Supabase.
   - `SUPABASE_URL` y `SUPABASE_KEY`: para que los PDFs persistan aunque Render reinicie el disco.
   - `SMTP_USER`, `SMTP_PASSWORD` (Contraseña de Aplicación Gmail de 16 letras) y `NOTIFY_EMAIL_TO`.
   - `ALLOWED_EMAILS`: correos autorizados separados por coma (ej. `usuario1@gmail.com,usuario2@gmail.com`).

### 3. Automatización Nocturna — GitHub Actions (Gratis)
En GitHub → *Settings → Secrets and variables → Actions*, agrega los mismos Secrets (`GEMINI_API_KEY`, `DATABASE_URL`, `SUPABASE_URL`, `SUPABASE_KEY`, `SMTP_USER`, `SMTP_PASSWORD`, `NOTIFY_EMAIL_TO`). El workflow [.github/workflows/daily_cmf_sync.yml](.github/workflows/daily_cmf_sync.yml) correrá automáticamente de lunes a viernes a las **20:30 hrs de Chile**.

---

## Ejecución en Local (Windows / Mac)
1. Copia `.env.example` a `.env` y completa tus claves.
2. Haz doble clic en `run_local.bat` (Windows) o ejecuta `./run_local.sh` (Mac/Linux).
3. Abre `http://127.0.0.1:8000`.
