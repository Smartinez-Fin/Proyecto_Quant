# Monitor de Probabilidad de Default — Merton/KMV

Proyecto de portafolio orientado a roles de crédito y riesgo (bancos y fondos).
Estima la distancia al default (DD) y la probabilidad de default (PD) de empresas
del S&P 500 con el modelo estructural de Merton/KMV, y la compara con ratings
crediticios y eventos de estrés.

Pregunta central: ¿puede el mercado accionario anticipar el deterioro crediticio
antes que las agencias de calificación? La especificación completa del método
está en README.md (fuente de verdad metodológica).

**Al iniciar una sesión, leer la sección "Bitácora de desarrollo" del README:**
tiene el estado actual, las decisiones tomadas y el siguiente paso. Actualizarla
al cerrar cada sesión de trabajo. El usuario prefiere que se le explique cada
comando antes de correrlo. Cuenta de GitHub: `Smartinez-Fin`.

## Decisiones metodológicas
- Horizonte T = 1 año; tasa libre de riesgo = T-Bill 1 año de FRED (serie `DGS1`,
  CSV público sin API key).
- Punto de default KMV: D = deuda de corto plazo + 0.5 × deuda de largo plazo.
- E = precio de cierre × acciones en circulación (acciones desde SEC XBRL).
- σ_V y V por iteración de Vassalou & Xing (2004): σ_V⁰ = σ_E·E/(E+D), resolver
  Merton día a día, recalcular σ_V con log-retornos de V, tolerancia 1e-4.
- μ = media anualizada de log-retornos de V. DD con μ; PD = N(−DD).
- Universo: 30 empresas no financieras del S&P 500 (sin bancos ni aseguradoras),
  ratings variados, algunas con episodios de estrés. Periodo: últimos 5 años.
- La PD se interpreta sobre todo como medida ordinal (ranking de riesgo).

## Stack
- Python 3.11+ (entorno local: `.venv`)
- pandas, numpy, scipy
- yfinance (precios de cierre diarios), FRED (tasa libre de riesgo)
- API XBRL de la SEC (`data.sec.gov`) para balances (deuda, pasivos)
- plotly (gráficos), Streamlit (dashboard)
- pytest (tests)

## Estructura
```
src/
  data.py       # descarga y limpieza: precios (yfinance) y balances (SEC XBRL)
  merton.py     # modelo Merton/KMV: valor y volatilidad de activos, DD, PD
  analysis.py   # comparación vs ratings, eventos de estrés, métricas
  <auxiliares>  # módulos de una sola responsabilidad, planos (sin subpaquetes)
notebooks/      # exploración y validación
app/            # dashboard Streamlit
tests/          # pytest
docs/           # figuras del README, generadas con `python -m src.figuras`
datos_entrada/  # universo, ratings, eventos y reorganizaciones — manual, versionado
data/           # datos crudos y procesados — NO se sube a git
```

Cada fase expone un único módulo público (`data.py`, `merton.py`, `analysis.py`)
que puede apoyarse en módulos auxiliares dentro de `src/`. Añadir un auxiliar no
requiere enmendar la constitución; crear un subpaquete anidado o una carpeta de
primer nivel, sí (constitución v1.2.0, que ya admite `docs/`).

## Reglas
- **Sin look-ahead bias**: un balance solo se usa a partir de su fecha de
  publicación (`filed` en la SEC), nunca desde la fecha de cierre del periodo.
- Funciones pequeñas, con docstrings y type hints.
- Las peticiones a la SEC llevan un `User-Agent` con nombre y correo
  (leído de variable de entorno `SEC_USER_AGENT`, nunca hardcodeado en el repo)
  y respetan el límite de 10 peticiones/segundo.
- Antes de implementar cada fase, explicar en español el método.
- Al terminar cada fase: correr los tests, resumir resultados y proponer el commit.
- **Nunca commitear ni hacer push a `main`**: todo cambio va en una rama nueva
  (`git switch -c <rama>`) y se sube con `git push -u origin <rama>`. `main` solo
  se actualiza mediante pull request en GitHub. Los nombres de rama van sin
  espacios ni acentos (git no los admite), en minúsculas y con guiones.

## Fases — **todas terminadas (2026-12-29)**
0. ✅ Estructura del proyecto, entorno virtual y git.
1. ✅ Descarga de datos de 30 empresas del S&P 500 con distintos ratings.
2. ✅ Modelo Merton/KMV con tests.
3. ✅ Análisis vs ratings y eventos de estrés.
4. ✅ Dashboard Streamlit y README final.

El proyecto está completo: 357 pruebas en la batería normal, 5 de integración
marcadas `red` y 7 del dashboard marcadas `datos`. Lo que queda abierto está en «Próximos pasos» del README.

## Comandos
- Activar entorno: `.\.venv\Scripts\Activate.ps1`
- Instalar dependencias: `pip install -r requirements.txt`
- Tests: `pytest` (357) · `pytest -m red` (5, tocan la red) · `pytest -m datos`
  (7, el dashboard; exigen la tubería ya corrida)
- Tubería completa, en orden:
  - `python -m src.data` — descarga y panel diario (~5 min)
  - `python -m src.merton` — distancia y probabilidad de default (~2 min)
  - `python -m src.analysis` — modelo frente a agencias (<5 s)
  - `python -m src.figuras` — figuras del README (<5 s)
- Dashboard: `streamlit run app/streamlit_app.py`

## Decisiones que conviene no deshacer sin leer antes
- `formulas.py` usa `scipy.special.ndtr` y **no** `scipy.stats.norm.cdf`: son
  idénticas, y la segunda cuadruplica el tiempo de la tubería.
- `config.CONCEPTOS_CON_RELLENO` limita a la deuda el relleno de etiquetas por
  periodo. En las acciones mezclaría un conteo puntual con un promedio.
- `config.CONCEPTOS_NO_NEGATIVOS` descarta un candidato derivado cuya identidad
  contable no se cumple, en lugar de dejar pasar el valor imposible.
- La aptitud por obsolescencia se mide **contando días**, no con el máximo: el
  máximo es una medida de peor caso y descartaba una empresa por 5 días de
  1.253.
