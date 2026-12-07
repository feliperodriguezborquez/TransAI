# TransAI — Roadmap y Mejoras Futuras

Ideas y módulos planificados para próximas iteraciones de **TransAI**.

---

## 1. Agente de Noticias, Prensa Financiera y Redes Sociales (Sentimiento & Contexto)

Construir un agente dedicado a monitorear fuentes externas de información relevante sobre las empresas del **IPSA / IGPA** (y en particular las del Portafolio y lista de seguimiento `★`):

### Fuentes objetivo
- **Prensa financiera chilena y regional:** Diario Financiero (DF), Pulso (La Tercera), El Mercurio Inversiones, Bloomberg Línea Chile, Economía y Negocios, y medios sectoriales relevantes (minería, energía, retail, banca).
- **Redes sociales y referentes de mercado:** X / Twitter (listas curadas de analistas, periodistas económicos, corredoras e *influencers* financieros relevantes para la Bolsa de Santiago), newsletters financieras y reportes públicos de corredoras.

### Integraciones y casos de uso
1. **Enriquecimiento de los análisis CMF y Chat Balance:**
   - Cruzar las cifras oficiales (EE.FF., Análisis Razonado, Hechos Esenciales e Insiders Art. 20) con el contexto de prensa y mercado (ej. cambios regulatorios, licitaciones, huelgas, fusiones, cambios de clasificación de riesgo o tesis de corredoras).
   - Distinguir explícitamente entre **hechos confirmados**, **análisis de terceros** y **rumores/opinión**.
2. **Automatización de correos y alertas:**
   - Incluir un bloque de *Noticias y Pulso de Mercado* en los correos automáticos diarios/semanales.
   - Alertas rápidas por mail cuando aparezca una noticia de alto impacto o un pico inusual de menciones sobre una acción en cartera o en lista de compra/venta.
3. **Apoyo a Reglas y Análisis por Rubro:**
   - Agregar contexto macro/sectorial reciente al análisis conjunto por rubro y a la evaluación de reglas personales.

### Notas técnicas para implementación futura
- Priorizar fuentes abiertas/estables (feeds RSS, Google News RSS filtrado por empresa/rubro, newsletters recibidas en el correo en modo solo lectura o APIs oficiales) respetando *paywalls* y términos de uso.
- Usar **lista blanca de medios y cuentas confiables** para evitar ruido, *clickbait* o cuentas spam.
- Mantener procesamiento liviano en tokens (resumen previo + deduplicación de noticias repetidas entre medios).
