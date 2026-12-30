# Monitor de Probabilidad de Default — Modelo Merton / KMV

> Sistema de alerta temprana de riesgo de crédito que usa información del mercado accionario para estimar, día a día, la probabilidad de que una empresa no pueda pagar su deuda.

![Python](https://img.shields.io/badge/Python-3.11+-blue) ![Streamlit](https://img.shields.io/badge/Dashboard-Streamlit-red) ![Estado](https://img.shields.io/badge/estado-terminado-brightgreen) ![Tests](https://img.shields.io/badge/tests-357%20passed-brightgreen)

---

## Tabla de contenido

1. [Resumen](#resumen)
2. [El problema](#el-problema)
3. [Intuición del modelo](#intuición-del-modelo)
4. [Metodología](#metodología)
5. [Datos](#datos)
6. [Estructura del repositorio](#estructura-del-repositorio)
7. [Instalación y uso](#instalación-y-uso)
8. [Resultados](#resultados)
9. [Limitaciones](#limitaciones)
10. [Hoja de ruta](#hoja-de-ruta)
11. [Bitácora de desarrollo](#bitácora-de-desarrollo) — estado actual y cómo retomar
12. [Próximos pasos](#próximos-pasos)
13. [Referencias](#referencias)

---

## Resumen

Este proyecto implementa el modelo estructural de crédito de **Merton (1974)** con los ajustes prácticos de **KMV (Moody's)** para calcular la **distancia al default (DD)** y la **probabilidad de default (PD)** de 30 empresas del S&P 500 con distintas calificaciones crediticias.

**Qué hace:**

- Descarga precios diarios de mercado y datos de deuda desde la SEC.
- Estima el valor y la volatilidad de los activos de cada empresa (variables no observables).
- Calcula DD y PD diarias.
- Valida el modelo comparándolo con ratings de agencias y con eventos reales de estrés.
- Presenta los resultados en un dashboard interactivo.

**Pregunta central:** *¿Puede el mercado de acciones anticipar el deterioro crediticio de una empresa antes que las agencias de calificación?*

**Respuesta corta.** El modelo ordena las 30 empresas igual que las agencias
—correlación de rangos **−0,851**, sin solapamiento entre grado de inversión y
grado especulativo— y en las cuatro rebajas que se pueden fechar con fuente
primaria, la señal se deterioró **antes** que la agencia, con una antelación
mediana de **227 días**. Con cuatro eventos eso es indicativo y no concluyente,
y los detalles de por qué están en [Resultados](#resultados).

---

## El problema

Las instituciones que prestan dinero o invierten en deuda corporativa (bancos, fondos de crédito, gestoras de activos) necesitan detectar a tiempo qué empresas se están deteriorando. Las fuentes tradicionales tienen limitaciones:

| Fuente | Frecuencia | Problema |
|---|---|---|
| Ratings de agencias (S&P, Moody's, Fitch) | Pocas revisiones al año | Reaccionan tarde |
| Estados financieros | Trimestral | Miran hacia atrás |
| **Precio de la acción** | **Diaria** | **Incorpora expectativas del mercado en tiempo real** |

El modelo de Merton traduce la información del mercado accionario en una medida de riesgo de crédito, con lo que se obtiene una señal **diaria y prospectiva**.

---

## Intuición del modelo

La idea clave de Merton: **el patrimonio (equity) de una empresa es una opción call sobre sus activos.**

- La empresa tiene activos con valor $V$ y una deuda $D$ que vence en $T$.
- Al vencimiento:
  - Si $V > D$ → los accionistas pagan la deuda y se quedan con $V - D$.
  - Si $V < D$ → la empresa entra en **default**: los acreedores se quedan con los activos y los accionistas reciben 0.

El pago para el accionista es $\max(V_T - D,\ 0)$, idéntico al de una **opción call europea** con precio de ejercicio $D$. Por eso se puede aplicar la fórmula de **Black-Scholes** para relacionar lo que observamos (valor y volatilidad del equity) con lo que no observamos (valor y volatilidad de los activos).

---

## Metodología

### 1. Ecuaciones de Merton

Valor del equity como call sobre los activos:

$$E = V\,N(d_1) - D\,e^{-rT}\,N(d_2)$$

$$d_1 = \frac{\ln(V/D) + (r + \tfrac{1}{2}\sigma_V^2)\,T}{\sigma_V\sqrt{T}}, \qquad d_2 = d_1 - \sigma_V\sqrt{T}$$

Donde:

| Símbolo | Significado | ¿Observable? |
|---|---|---|
| $E$ | Valor de mercado del equity (precio × acciones en circulación) | ✅ |
| $\sigma_E$ | Volatilidad del equity | ✅ |
| $D$ | Punto de default (deuda) | ✅ (balance) |
| $r$ | Tasa libre de riesgo | ✅ |
| $T$ | Horizonte (1 año) | ✅ |
| $V$ | Valor de mercado de los activos | ❌ — se estima |
| $\sigma_V$ | Volatilidad de los activos | ❌ — se estima |

### 2. Ajustes KMV

- **Punto de default:** $D = \text{Deuda de corto plazo} + 0.5 \times \text{Deuda de largo plazo}$.
  En la práctica las empresas entran en default antes de que los activos caigan por debajo del total de la deuda.
- **Estimación iterativa de $\sigma_V$** (Vassalou & Xing, 2004):
  1. Valor inicial: $\sigma_V^{(0)} = \sigma_E \cdot \dfrac{E}{E + D}$.
  2. Para cada día $t$, resolver numéricamente la ecuación de Merton para obtener $V_t$ dado $E_t$ y $\sigma_V^{(k)}$.
  3. Calcular $\sigma_V^{(k+1)}$ como la desviación estándar anualizada de los retornos logarítmicos de $V_t$.
  4. Repetir hasta que $|\sigma_V^{(k+1)} - \sigma_V^{(k)}| < 10^{-4}$.
  5. El drift $\mu$ se estima como la media anualizada de los retornos logarítmicos de $V_t$.

### 3. Distancia al default y probabilidad de default

$$DD = \frac{\ln(V/D) + (\mu - \tfrac{1}{2}\sigma_V^2)\,T}{\sigma_V\sqrt{T}}$$

$$PD = N(-DD)$$

**Interpretación:** la DD mide cuántas desviaciones estándar les faltan a los activos para caer por debajo del punto de default. Una DD alta indica una empresa segura; una DD cercana a 0, una empresa en zona de peligro.

**Ejemplo:** $V = 100$, $D = 80$, $\sigma_V = 20\%$, $\mu \approx 0$ → $DD \approx 1.0$, es decir, una PD de alrededor del 15% a un año.

El valor analítico exacto de ese caso es $DD = 1.0157177565710487$ y $PD = 0.15488190493561182$; el $1.0$ y el $15\%$ de arriba son ese mismo número redondeado. Las pruebas comparan contra el valor exacto, porque exigir $1.0 \pm 0.01$ sería un criterio que ninguna implementación correcta puede cumplir.

### 4. Control de *look-ahead bias*

Los datos de deuda de cada trimestre se usan **solo a partir de su fecha de publicación en la SEC** (*filed date*), no desde la fecha de cierre del periodo. Así se replica la información que realmente estaba disponible en cada momento.

### 5. Validación

- **Ordenamiento por rating:** ¿las empresas con peor calificación tienen menor DD?
- **Estudios de evento:** evolución de la PD en los meses previos a eventos reales de estrés crediticio.
- **Señal anticipada:** ¿la PD aumentó antes de las rebajas de calificación?

### 6. Desviaciones declaradas del método

La constitución del proyecto exige que cualquier desviación respecto del método descrito arriba se documente aquí, con su justificación, **antes** de implementarse. La fase 2 introduce tres, ninguna de las cuales sustituye lo anterior.

**a) Se publica una segunda distancia al default con $\mu = r$.** Además de la $DD$ con la deriva estimada, que es la que fija la metodología y se mantiene como medida principal, se publica una segunda columna que sustituye $\mu$ por la tasa libre de riesgo del día, que es la convención de KMV.

*Por qué:* la deriva estimada mete el rendimiento histórico de la acción dentro de la distancia al default. Una empresa cuya acción cayó un 60% sale con una PD alta **por la caída, no por su apalancamiento**, y la PD de este proyecto se interpreta como medida ordinal de riesgo de crédito. La segunda medida aísla el apalancamiento, y la diferencia entre ambas es en sí misma informativa. Se publican las dos para no tener que elegir a ciegas.

**b) La volatilidad de activos se re-estima a diario, no mensualmente.** Vassalou & Xing (2004) re-estiman $\sigma_V$ cada mes usando los doce meses previos de datos diarios. Aquí se re-estima cada día sobre la ventana móvil de 252 días de cotización que termina ese día.

*Por qué:* la metodología fija el procedimiento iterativo, su punto de partida y su tolerancia, pero no la cadencia. La cadencia diaria produce la serie diaria completa que el proyecto promete, y el coste es asequible porque la inversión de la ecuación de Merton está vectorizada sobre toda la ventana. Con cadencia mensual, la serie tendría escalones y la comparación contra fechas de rebaja de calificación tendría peor resolución que el fenómeno que se quiere detectar.

**c) Los datos descargados abarcan unos 6 años en lugar de 5.** El **periodo de estudio sigue siendo de 5 años** y no se recorta: el año previo es exclusivamente calentamiento de la ventana de 252 días.

*Por qué:* sin ese año previo, el primer año del estudio quedaría sin volatilidad estimada, es decir una quinta parte del periodo. El calentamiento no puede ser solo de precios, porque la iteración resuelve el valor de los activos día a día dentro de la ventana y necesita patrimonio, punto de default y tasa en cada uno de esos días.

---

## Datos

| Dato | Fuente | Frecuencia |
|---|---|---|
| Precios de cierre | `yfinance` | Diaria |
| Acciones en circulación | SEC XBRL API (`data.sec.gov`) | Trimestral |
| Deuda de corto y largo plazo | SEC XBRL API (`data.sec.gov`) | Trimestral |
| Tasa libre de riesgo (T-Bill 1 año) | FRED | Diaria |
| Ratings crediticios | Recopilación manual de fuentes públicas | Puntual |

**Universo:** 30 empresas del S&P 500 con distintos ratings, incluidas algunas que han pasado por episodios de estrés crediticio. Se excluyen bancos y aseguradoras (ver [Limitaciones](#limitaciones)).

**Periodo:** últimos 5 años.

---

## Estructura del repositorio

```
Proyecto_Quant/
├── README.md
├── CLAUDE.md               # Instrucciones de desarrollo para Claude Code
├── requirements.txt
├── .env.example            # Plantilla de .env (SEC_USER_AGENT)
├── .specify/memory/        # Constitución del proyecto (v1.2.0)
├── specs/                  # Especificación, plan y contratos de cada fase
│   ├── 001-fase-1-datos/
│   └── 002-fase-2-modelo/
├── src/
│   ├── config.py           # Ventana fija, rutas, umbrales, etiquetas XBRL
│   ├── errores.py          # Excepciones que exigen contexto
│   ├── escritura.py        # Escritura atómica
│   │
│   ├── data.py             # ◀ Público de la fase 1: descarga y panel
│   ├── modelos.py          #   Forma de un hecho contable y lectura del JSON
│   ├── entradas.py         #   Carga y validación de datos_entrada/
│   ├── sec.py              #   Cliente XBRL con limitador y cadena de etiquetas
│   ├── precios.py          #   yfinance: dos series y divisiones
│   ├── tasas.py            #   Tasa libre de riesgo (fuente aislada)
│   ├── vigencia.py         #   Punto en el tiempo: sin look-ahead bias
│   ├── splits.py           #   Factor acumulado de divisiones
│   ├── panel.py            #   Ensamblado del panel diario
│   ├── cobertura.py        #   Cobertura, frescura de la deuda y aptitud
│   ├── investigar_ratings.py  #  Ratings desde los 10-K, con paginación
│   │
│   ├── merton.py           # ◀ Público de la fase 2: serie diaria y diagnóstico
│   ├── formulas.py         #   Matemática pura: Merton, DD, PD
│   ├── volatilidad.py      #   Ventana móvil: la frontera del principio I
│   ├── iteracion.py        #   Bucle de Vassalou & Xing
│   │
│   ├── analysis.py         # ◀ Público de la fase 3: modelo vs agencias
│   └── figuras.py          #   Figuras del README en SVG, sin dependencias
├── app/
│   └── streamlit_app.py    # Dashboard de cinco vistas (fase 4)
├── tests/                  # 357 pruebas, más 5 marcadas `red` y 7 `datos`
├── docs/                   # Figuras del README, generadas
├── datos_entrada/          # Universo, ratings, eventos y reorganizaciones
│                           #   — recopilación manual, SÍ versionada
└── data/                   # Datos descargados y derivados (no versionados)
```

Cada fase expone **un único módulo público** en `src/`, que puede apoyarse en
módulos auxiliares planos. Lo fija la constitución (v1.2.0), que también exige
una enmienda escrita para crear una carpeta de primer nivel: `docs/` la tiene.

### Lo que produce cada fase

| Comando | Salida | Duración |
|---|---|---|
| `python -m src.data` | `panel_diario.parquet` (45.660 filas), `cobertura.csv`, `manifiesto.json` | ~5 min |
| `python -m src.merton` | `dd_diario.parquet` (37.590 filas), `descartes_merton.csv`, `diagnostico_merton.csv` | ~2 min |
| `python -m src.analysis` | `ordenamiento_ratings.csv`, `comparacion_grupos.csv`, `estudios_evento.csv` | < 5 s |
| `python -m src.figuras` | las tres figuras SVG de este README | < 5 s |
| `streamlit run app/streamlit_app.py` | el dashboard | — |

---

## Instalación y uso

```bash
# 1. Clonar el repositorio
git clone https://github.com/Smartinez-Fin/Proyecto_Quant.git
cd Proyecto_Quant

# 2. Crear y activar entorno virtual
python -m venv .venv
.venv\Scripts\Activate.ps1    # Windows (PowerShell)
# source .venv/bin/activate   # Mac/Linux

# 3. Instalar dependencias
pip install -r requirements.txt

# 4. Configurar el User-Agent para la SEC (nombre y correo)
copy .env.example .env        # Windows; luego edita SEC_USER_AGENT

# 5. Reproducir el estudio entero, en orden
python -m src.data        # descarga y panel diario   (~5 min)
python -m src.merton      # distancia y probabilidad  (~2 min)
python -m src.analysis    # modelo frente a agencias  (<5 s)
python -m src.figuras     # figuras de este README    (<5 s)

# 6. Correr las pruebas
pytest                    # 357, sin red y sin datos generados
pytest -m red             # 5 de integracion: SEC, FRED, yfinance, EDGAR
pytest -m datos           # 7 del dashboard; exigen la tuberia ya corrida

# 7. Lanzar el dashboard
streamlit run app/streamlit_app.py
```

Los cuatro comandos son **idempotentes y deterministas**: dos ejecuciones sobre
los mismos datos producen archivos idénticos bit a bit. Nada en `data/` se
versiona; todo se regenera desde fuentes públicas y sin credenciales de pago.

---

## Resultados

**37.590 estimaciones diarias**, una por cada empresa y día de cotización de los
cinco años. Ninguna se descartó: todas convergieron. El universo completo se
estima en **2 minutos**.

### 1. El modelo ordena las empresas como las agencias

![Distancia al default frente al escalón de calificación](docs/ordenamiento.svg)

La correlación de rangos entre la distancia al default y el escalón de
calificación es **−0,851**. Es la validación básica: si el modelo no ordenara,
lo demás sobraría.

Y la separación es limpia, no solo correlacionada:

| | Empresas | Distancia al default (mediana) |
|---|---|---|
| Grado de inversión | 25 | **9,28** |
| Grado especulativo | 5 | **3,20** |

**No hay solapamiento.** La peor empresa con grado de inversión (Delta, 4,75)
está por encima de la mejor especulativa (Whirlpool, 3,58). Las cinco más
cercanas al default son NCLH, VF, United Airlines, Bath & Body Works y
Whirlpool; las cinco más lejanas, Coca-Cola, Procter & Gamble, Walmart, PepsiCo
y Linde. Nadie dijo al modelo cuál es cuál: solo ve precios, acciones y deuda.

Se usa la correlación de **Spearman** y no la de Pearson porque la escala de
calificaciones es *ordinal*: la distancia entre AA y AA− no es la misma que
entre BB y BB−, y tratarla como métrica sería un error de tipo.

### 2. El grupo de estrés se deterioró mucho más

![Trayectoria de cada grupo](docs/grupos.svg)

Las seis empresas del grupo de estrés se eligieron **antes de calcular nada**,
por haber sufrido rebajas de dos escalones o más durante el periodo. A lo largo
de la ventana:

| Grupo | Al principio | Al final | Variación |
|---|---|---|---|
| Base (24 empresas) | 11,03 | 7,31 | **−33,7 %** |
| Estrés (6 empresas) | 10,12 | 4,60 | **−54,6 %** |

Las dos caen —fueron cinco años de subidas de tipos—, pero el grupo que las
agencias castigaron cae **un 60 % más**.

### 3. La señal se deterioró antes que la agencia

![El caso de Intel](docs/anticipacion.svg)

De las cuatro rebajas que se pueden fechar con fuente primaria, **las cuatro**
muestran un deterioro persistente del modelo *antes* de que la agencia actuara.
La antelación mediana es de **227 días**, con un rango de 53 a 366.

| Empresa | Rebaja | Señal del modelo | Antelación |
|---|---|---|---|
| Intel | agosto 2025 | 2024-08-01 | 365 días |
| Stanley Black & Decker | 3T 2025 | 2025-04-03 | 89 días |
| Whirlpool | 2T 2025 | 2025-02-07 | 53 días |
| Whirlpool | febrero 2026 | 2025-01-31 | 366 días |

El criterio de detección tiene tres partes, y las tres hacen falta:

1. **Una referencia que excluya el año que se juzga.** La mediana y la
   desviación salen de los años −2 a −1 respecto del evento, no del año
   inmediatamente anterior, que es justamente el que se evalúa.
2. **Un umbral en desviaciones típicas de la propia empresa.** Una distancia al
   default de 3 es alarmante en Walmart y normal en una aerolínea.
3. **Persistencia de veinte días.** Sin ella, con mil días por empresa siempre
   habría algún susto que leer como anticipación.

#### Cómo leer esto sin pasarse

Con **cuatro eventos** el resultado es indicativo y no concluyente. Dos son de
la misma empresa y corresponden a un único episodio de deterioro que produjo
dos rebajas sucesivas, así que sus antelaciones no son observaciones
independientes. Las fechas salen del **primer día** del periodo que cita cada
informe anual —"agosto de 2025", "el tercer trimestre de 2025"—, de modo que la
antelación medida es un **mínimo**. Y que la señal caiga antes de una rebaja
**no demuestra causalidad**: es compatible con que el mercado anticipe y
también con que mercado y agencia reaccionen a la misma noticia.

### 4. El drift importa, y por eso se publican dos medidas

La distancia al default con la deriva estimada mete dentro de la comparación el
rendimiento bursátil de cada empresa. Pfizer cayó un **41 % desde su máximo**
con la calificación intacta en A/A2: con deriva estimada su probabilidad de
default se dispara por la caída, no por su deuda.

Por eso se publican las dos medidas, y la comparación entre empresas usa la que
sustituye la deriva por la tasa libre de riesgo. La diferencia entre ambas es
en sí misma informativa.

### Dashboard

```bash
streamlit run app/streamlit_app.py
```

Cinco vistas: el resumen con el ordenamiento, una empresa en detalle con sus
reorganizaciones societarias y su rebaja marcadas, el estudio de anticipación,
la comparación de grupos, y una vista de **calidad de los datos** con el
diagnóstico, la cobertura y las limitaciones declaradas.

El dashboard **no calcula nada**: lee lo que las tres fases dejaron en
`data/procesado/`. Así arranca en un segundo en lugar de en dos minutos, y
nadie puede obtener ahí un número que no esté también en los archivos que el
repositorio sabe regenerar.

---

## Limitaciones

- **Supuesto de lognormalidad:** el modelo supone que el valor de los activos sigue un movimiento browniano geométrico, sin saltos. Por eso tiende a **subestimar la PD de corto plazo**.
- **Estructura de deuda simplificada:** toda la deuda se resume en un único punto de default con un solo vencimiento.
- **No aplica a instituciones financieras:** en bancos y aseguradoras la deuda es parte del negocio operativo, lo que distorsiona el modelo.
- **Solo empresas cotizadas:** requiere precio de mercado del equity.
- **PD como medida ordinal:** la PD depende del supuesto sobre $\mu$; es más confiable para **ordenar** empresas por riesgo que como probabilidad absoluta.
- **Datos públicos:** la calidad de los datos XBRL varía entre empresas y periodos.

---

## Hoja de ruta

- [x] Fase 0 — estructura del proyecto, entorno virtual y git
- [x] Fase 1 — descarga de datos (30 empresas, distintos ratings)
- [x] Fase 2 — modelo Merton/KMV con tests
- [x] Fase 3 — análisis vs ratings y eventos de estrés
- [x] Fase 4 — dashboard Streamlit y README final

**Las cuatro fases están terminadas.** 357 pruebas en la batería normal, más 5
de integración que tocan la red (`red`) y 7 del dashboard que exigen los datos
ya generados (`datos`).

---

## Bitácora de desarrollo

> Registro de cómo se construyó el proyecto, en orden inverso. Se conserva
> entero a propósito: los defectos que aparecieron y cómo se encontraron dicen
> más sobre la fiabilidad del resultado que el resultado mismo.

### Sesión del 2026-12-29 (tarde) — dos arreglos al abrir el dashboard

Al levantar el dashboard por primera vez desde el final del proyecto salieron
dos cosas, cada una en su propia rama.

**`use_container_width` estaba obsoleto.** Streamlit avisaba de que lo retira
después del 31-12-2025, fecha ya pasada: el dashboard seguía dibujándose solo
por cortesía de la versión instalada. Las ocho llamadas pasan a
`width="stretch"`.

**La marca de las pruebas del dashboard era engañosa.** Iban marcadas `red`,
que en este repositorio significa «sale a internet», cuando lo que de verdad
necesitan es que la tubería haya corrido: leen `data/procesado/`, que no se
versiona. Dos motivos distintos escondidos bajo la misma etiqueta. Ahora hay
una marca `datos` aparte, y el reparto queda legible desde `pytest.ini`:

| Selección | Pruebas | Qué necesita |
|---|---|---|
| `pytest` | 357 | nada: repositorio recién clonado, sin conexión |
| `pytest -m red` | 5 | internet — SEC, FRED, yfinance, EDGAR |
| `pytest -m datos` | 7 | la tubería ya ejecutada |

Importa porque son justo las siete que en su día encontraron el fallo de la
etiqueta `None` en plotly, y quedaban fuera de la batería normal por un motivo
que la etiqueta no dejaba ver.

### Sesión del 2026-12-29 — fases 2, 3 y 4 terminadas

**El proyecto está completo.** Las cuatro fases cerradas, 357 pruebas en la
batería normal y 12 más excluidas por defecto (entonces todas bajo la marca
`red`; hoy repartidas entre `red` y `datos`).

#### Lo que se construyó

| | |
|---|---|
| Fase 2 | `src/merton.py`: 37.590 estimaciones diarias, **ninguna descartada**, 30/30 empresas aptas, 2,02 minutos |
| Fase 3 | `src/analysis.py`: ordenamiento, comparación de grupos y estudio de anticipación |
| Fase 4 | `app/streamlit_app.py` con cinco vistas, y `src/figuras.py` para las figuras del README |

Los criterios de éxito de la fase 2 se cumplen todos: residuo máximo de la
verificación por sustitución **9,998e-11** frente a la tolerancia de 1e-10 en el
100 % de las filas, **cero** infinitos y cero ausentes, **cero** violaciones del
principio I en 37.590 filas, y dos ejecuciones idénticas bit a bit.

#### La optimización que hizo falta

La primera versión tardaba **8,4 minutos**, por encima del límite de 5 de
SC-009. El camino caliente se recorre nueve millones de veces, y dos cambios lo
bajaron a 2,02, un factor de cuatro:

1. **`scipy.special.ndtr` en lugar de `scipy.stats.norm.cdf`.** Es la misma
   función sin la envoltura de la distribución congelada, que domina el coste
   con arrays pequeños. Se comprobó que coinciden **exactamente** en cien mil
   puntos, diferencia máxima 0,0.
2. **Versiones sin validar** de la ecuación de Merton y su derivada para el
   bucle de Newton, que ahora valida una vez al entrar en lugar de en cada paso.

#### Tres defectos propios, y quién los cazó

- **El relleno por periodo se aplicaba también a las acciones**, mezclando el
  conteo puntual de la portada con el promedio del periodo y produciendo saltos
  del patrimonio de hasta el 8,9 % en Intel. Lo delató el propio aviso de cambio
  de etiqueta, escrito para la deuda.
- **El candidato `LongTermDebt − LongTermDebtNoncurrent` da deuda negativa en
  McDonald's**, que etiqueta `LongTermDebt` con otro alcance. Lo paró la guardia
  del principio I de `panel.py`, antes de escribir nada. El arreglo no fue tocar
  el dato: un candidato derivado cuya identidad contable no se cumple **se
  descarta**.
- **`plotly.express` no admite una etiqueta `None`**, y el dashboard reventaba
  al abrir la vista de grupos. Lo encontró la prueba con `AppTest`, que ejecuta
  el script como lo haría un navegador. Es exactamente el fallo que habría
  aparecido en una demostración.

#### Decisiones de método tomadas en esta sesión

- **Las reorganizaciones societarias se inventariaron con una señal citable**:
  los 8-K con el ítem 2.01, que es literalmente *Completion of Acquisition or
  Disposition of Assets*. Quince casos en diez empresas, cada uno clasificado
  **leyendo el documento** y no por memoria. Se excluyeron dos candidatas: la
  conversión de acciones de JUUL de Altria, que no cambia el perímetro
  consolidado, y una enmienda de VF que repetía un hecho ya recogido. Apareció
  un caso que nadie había previsto: **Pfizer separó Upjohn el 2020-11-16**,
  dentro del calentamiento.
- **Las figuras se escriben en SVG a mano**, sin `kaleido` ni `matplotlib`, para
  no añadir una dependencia de varios megabytes que solo serviría para eso.
  Requirió enmendar la constitución a **v1.2.0** para admitir `docs/`, con su
  justificación escrita.
- **La medida de comparación entre empresas es `DD_r`**, la que sustituye la
  deriva estimada por la tasa libre de riesgo. Usar `DD` metería el rendimiento
  bursátil dentro de una medida que se presenta como de riesgo de crédito.

#### Lo que queda sin resolver, dicho claramente

- La conclusión sobre anticipación descansa en **cuatro eventos**, dos de ellos
  de la misma empresa y del mismo episodio de deterioro. Es indicativo, no
  concluyente.
- **McDonald's y Dollar General** siguen marcadas como no aptas: el 19,3 % y el
  13,6 % de sus días se apoyan en una deuda de más de 430 días de antigüedad.
  No es un artefacto del umbral; dejaron de publicar esa partida durante tramos
  largos.
- El proyecto **no valida contra precios de crédito**. Comparar la distancia al
  default con *spreads* de bonos o CDS es la validación externa que falta.

---

### Estado al 2026-12-01

### Sesión del 2026-12-02 — fase 2 especificada, planificada y arrancada

**Estado: la matemática del modelo está construida y validada. Los resultados
sobre datos reales están bloqueados por un defecto de la fase 1 que se encontró
en esta sesión.**

| | |
|---|---|
| Especificación | 27 requisitos funcionales, 11 criterios de éxito, 11 casos límite |
| Plan y diseño | `plan.md`, `research.md` con 14 decisiones, `data-model.md`, dos contratos, `quickstart.md` |
| Tareas | 56, de las que **16 completadas** |
| Código nuevo | `src/formulas.py`, `src/volatilidad.py`, `src/iteracion.py`, `src/escritura.py` |
| Tests | **284** en la suite normal, más 4 marcadas `red` |
| Dependencias nuevas | **ninguna** |

#### Defecto encontrado en los datos de la fase 1 (bloqueante)

Al calcular el apalancamiento del panel para elegir ejemplos de documentación,
FedEx salió con un `D/E` del **1,9 %** cuando tiene ~23 000 M$ de deuda a largo
plazo y ~73 000 M$ de capitalización. La causa: **el panel usaba la deuda de
2010**. Estée Lauder usaba la de **2012**.

Midiendo día a día la antigüedad del hecho contable vigente, **30 de las 60
series de deuda** se quedan congeladas en algún momento del periodo, y doce de
forma grave: FDX 5.983 días, EL 5.350, MDT 2.124, CVX 1.788, DE 1.667, MCD
1.515, DG 1.512, BBWI 1.123, KO 969, LOW 754 y EXPE 586.

Fallaron tres defensas a la vez:

1. `sec._dias_cubiertos` medía **alcance, no densidad**: un hecho en 2009 y otro
   en 2026 puntuaban la ventana completa aunque hubiera un hueco de quince años
   en medio.
2. La cobertura contaba **valores presentes, no valores frescos**.
3. **No existía ninguna medida de antigüedad**, que es la que distingue «no hay
   dato» de «el dato está congelado».

**No es una violación del principio I**: el valor de 2010 estaba publicado antes
de la fecha en que se usa, así que no hay fuga de información futura. Es un
defecto de vigencia. Sí incumple el principio IV, que prohíbe sustituir en
silencio datos incompletos por datos cacheados sin que quede registrado.

El arreglo se comprobó viable con 42 consultas a la SEC: para FDX y EL la cadena
correcta **ya estaba** en `config.ETIQUETAS` como candidata número tres, con 23
periodos y hueco máximo de 92 a 122 días. Pero KO, MDT y DE no tienen **ninguna**
etiqueta que cubra la ventana completa —KO cambió de etiqueta en 2024—, lo que
revela un problema de diseño y no de métrica: el código elige una cadena por
empresa para todo el periodo y los datos exigen elegirla **por periodo**.

#### Pruebas de mutación

Dos, las dos con dientes:

- **Invertir el signo del término de varianza** en la distancia al default, que
  es el error clásico de este modelo porque produce números plausibles pero
  equivocados: **3 pruebas fallan**, entre ellas el caso de referencia y la que
  reproduce la expresión término a término.
- **Desplazar la ventana de estimación un día hacia el futuro** en
  `volatilidad.indices_ventana`, que es la fuga de información que el principio I
  prohíbe (SC-011): **4 pruebas fallan**, entre ellas la que verifica
  directamente que ninguna fecha de la ventana es posterior al día estimado.

#### Otros hallazgos de la sesión

- El valor exacto del caso de referencia es `DD = 1.0157177565710487` y
  `PD = 0.15488190493561182`. El que se había deducido a mano para el plan era
  erróneo en los últimos dígitos, y SC-001 tal como estaba redactado —error
  menor que una centésima frente al `1.0` de la constitución— **era imposible de
  cumplir**, porque el valor exacto dista `0.0157`.
- Existe un intervalo cerrado que **siempre** contiene la solución de la
  ecuación de Merton: `V ∈ [E, E + D·e^(−rT)]`. Es lo que permite usar bisección
  como red de seguridad de Newton sin recalcular nada, porque no depende de la
  volatilidad. El arranque **no puede ser** `V₀ = E + D` como suele escribirse:
  con tasa positiva ese punto queda fuera de la cota superior.
- La comprobación de orden «de coste constante» que se escribió primero en
  `indices_ventana` era **inalcanzable**: `searchsorted` con `side='left'`
  siempre sondea la posición anterior. Se sustituyó por la verificación del
  tramo que de verdad se devuelve.
- FRED **no hace falta volver a descargarlo**: `tasa.csv` cubre 1962-2026
  completo. Los hechos de la SEC llegan hasta 2009. Solo los precios hay que
  volver a pedirlos para extender el panel.

#### Cambio en el universo: sale Deere, entra Pfizer

Deere **no publica ningún saldo consolidado de deuda a largo plazo** como hecho
XBRL simple: separa Equipment Operations de Financial Services porque John Deere
Capital Corporation es una financiera, y los totales van cualificados por
dimensión. Es el mismo motivo por el que General Motors y Ford quedaron
excluidas, así que la coherencia pedía aplicar el criterio también aquí.

La sustituta se eligió **al revés de como entró DE**: comprobando primero que
sus datos sirven y solo después documentando su calificación. De ocho candidatas
de tramo A, el filtro de datos descartó a ITW —alterna etiquetas dentro de la
ventana con saltos del 34 %, 162 % y 45 %— y a APD, y el de fuente primaria
descartó a EMR, UNP, TXN, DHR, TMO, WM y ACN, que **no publican su propia
calificación en el 10-K**. Dos aparentes aciertos eran falsos positivos: el
`AA-` de UNP es la calificación media de su cartera de pensiones y el `A-` de
GILD el mínimo exigido a sus contrapartes de derivados.

Entra **PFE**, con los datos más limpios de todas las candidatas —un solo
aviso—, un sector que el universo no tenía, y un apalancamiento de 0,209 que
ocupa casi el hueco de DE (0,247). Trae además un caso de prueba incorporado de
la medida con `μ = r`: **cayó un 41,4 % desde su máximo con la calificación
intacta en A/A2**, que es exactamente cuando la deriva estimada dispara la
probabilidad de default sin deterioro de crédito.

Su calificación está documentada en los dos extremos de la ventana: `A+/A2` en
el 10-K de 2021 y `A/A2` en el de 2026, de modo que la rebaja de un escalón de
S&P queda registrada en lugar de atribuirle una estabilidad que no tuvo.

#### Defecto de procedencia encontrado y corregido

`investigar_ratings.ultimo_informe` solo leía `filings.recent` de la API de la
SEC, que cubre el último millar de documentos, y no recorría los archivos
paginados de `filings.files`. Por eso **ocho filas del grupo de estrés citaban
el 10-K más reciente de la empresa en lugar del vigente al inicio de la
ventana**, que es el que contiene la calificación que afirman. Las
calificaciones eran correctas; la cita no sostenía lo que decía, que para el
principio III es igual de grave que un dato falso.

Al corregirlo apareció algo peor que las citas: **las fechas estaban mal**. El
10-K de VF dice «at the end of March 2021» y la fila decía `2022-03-31`, un año
de desfase; 3M y Stanley Black & Decker iban desplazadas unos diez meses. Ahora
cada fila lleva la fecha que su documento sostiene.

Whirlpool **no** estaba en ese grupo: su 10-K actual sí contiene la narración de
la que se deduce su rating previo, así que su cita apunta al documento correcto
y lo que queda es que el valor se deduce en lugar de citarse, que ya estaba
declarado.

#### Trazabilidad automática de las calificaciones

La constitución declara que las calificaciones son «el único punto donde no hay
trazabilidad automática». Ahora la hay:
`tests/test_procedencia_ratings.py` descarga cada documento citado y comprueba
que la calificación de la fila aparece en él. **84 filas comprobadas**, dos
inferencias declaradas (Whirlpool) y dos excepciones por una limitación del
extractor.

Esa limitación: **`A` a secas es una calificación válida de S&P y Fitch, y el
extractor la excluye a propósito** porque una letra `A` suelta aparece en
cualquier texto inglés como artículo. Las dos filas afectadas —la `A` de S&P de
Pfizer y la de Stanley Black & Decker— se verificaron leyendo el documento, y su
texto citado queda en la prueba para que nadie repita la lectura.

#### El panel extendido y corregido

| | |
|---|---|
| Panel | **45.660 filas**: 37.590 del estudio y 8.070 de calentamiento |
| Rango | 2020-11-02 → 2026-11-23 |
| Filas del estudio | **37.590, idénticas a la fase 1 cerrada** |
| Empresas aptas | **28 de 30** |
| Duración | 4,8 minutos |
| Tests | **314**, más 5 marcados `red` |

El efecto del arreglo, en antigüedad máxima de la deuda vigente: FedEx de
**5.983 a 241 días**, Estée Lauder de 5.350 a 419, Medtronic de 2.124 a 145,
Chevron de 1.788 a 419, Coca-Cola de 969 a 146. Y el apalancamiento de FedEx
pasa de **0,0192 a 0,1691**, un factor de nueve. Todos los apalancamientos
subieron, lo que es coherente con que los dos defectos —la congelación y la
doble resta— subestimaban la deuda.

**Dos defectos propios aparecieron al ejecutar, y los dos los cazó el código.**
El primero: el relleno por periodo se estaba aplicando también a las acciones,
mezclando el conteo puntual de la portada con el promedio del periodo y
produciendo saltos del patrimonio de hasta el 8,9 % en Intel. El segundo: el
candidato `LongTermDebt − LongTermDebtNoncurrent`, que resuelve a Bath & Body
Works, da **deuda negativa en McDonald's**, porque etiqueta `LongTermDebt` con
otro alcance; la guardia del principio I abortó la ejecución antes de escribir
nada. El arreglo no fue tocar el dato: un candidato derivado cuya identidad
contable no se cumple **se descarta**.

#### La obsolescencia se mide por días, no por su máximo

La regla inicial descartaba una empresa si su deuda llegaba a superar los 430
días de antigüedad **en cualquier momento**. Es una medida de peor caso y
trataba igual casos muy distintos: descartaba a Bath & Body Works por **5 días
de 1.253** mientras McDonald's y Dollar General, con 242 y 171 días afectados,
salían igual de descartadas.

Ahora decide el **recuento de días**, con el mismo umbral del 95 % que ya rige
la cobertura: un día cuya deuda está congelada es, a efectos prácticos, un día
sin dato utilizable. Quedan fuera McDonald's (19,3 % de sus días) y Dollar
General (13,6 %), con un motivo proporcionado, y la obsolescencia puntual se
declara en lugar de descartar.

#### Siguiente paso

Cerrar la rama `arreglo-vigencia-deuda` con su pull request, y volver a la fase
2 por `src/merton.py`, que ya tiene toda su matemática construida y validada.
Queda pendiente decidir si McDonald's y Dollar General se sustituyen o se
aceptan con su limitación declarada.

---

### Estado al cerrar la fase 1

**Fase 1 terminada: las 30 empresas descargadas, el panel construido y las 30
aptas.**

| | |
|---|---|
| Panel diario | **37.590 filas**: 30 empresas × 1.253 días de cotización |
| Empresas aptas | **30 de 30** (mínimo del 95 % de los días de mercado) |
| Violaciones del principio I | **0** en 37.590 filas |
| Tests | **197** en la suite normal, más 4 de integración marcadas `red` |
| Duración de la descarga completa | 4,4 minutos, frente al límite de 60 de SC-006 |
| Repositorio | **Público a propósito**: es un proyecto de portafolio |

**Las 30 empresas tienen su calificación documentada con fuente primaria**: el
informe anual de cada una, localizado y extraído con
`src/investigar_ratings.py`. Las 6 del grupo de estrés tienen además dos
fuentes, una en cada extremo de la ventana, con las que se mide la rebaja en
lugar de suponerla.

**El reparto final es 3 AA+ / 7 A / 11 BBB / 2 BB / 1 B− más 6 de estrés.**
Cambió dos veces respecto al diseño inicial, y las dos por evidencia: primero
porque solo seis empresas cumplen el criterio de estrés y siguen cotizando, y
después porque General Motors y Ford quedaron excluidas al descubrirse que su
deuda es cartera de crédito de sus filiales financieras.

**Dos filas de `datos_entrada/ratings.csv` merecen una segunda lectura**: la
calificación previa de Whirlpool, deducida de la narración de su 10-K sin
estar citada literalmente, y el primer tramo de la rebaja de Intel, cuya única
fuente es prensa.

Los 194 tests se verificaron **desde `main` recién sincronizada**, lo que
descarta el riesgo real de que algún fixture hubiera quedado fuera de un
commit y el repositorio no funcionara para quien lo clonara.

Nada sensible está versionado: `.env`, `data/` y `.venv` quedan fuera, y los
commits usan el correo privado `@users.noreply.github.com`.

**La tubería completa funciona.** `python -m src.data --empresas NVDA,KO,T`
descarga, ensambla y produce el panel, el informe de cobertura y el
manifiesto. Los resultados tienen sentido económico, que es la mejor
validación disponible: el apalancamiento medio sale del **28,1 % en AT&T**,
el **6,7 % en Coca-Cola** y el **0,5 % en NVIDIA**. Ese ordenamiento es
exactamente el que daría un analista de crédito, y el ordenamiento ordinal es
lo que sostiene la tesis del proyecto.

**Composición del universo, decidida el 2026-11-30**: **6 empresas de estrés y
24 de base** con reparto 3 AA+ / 7 A / 10 BBB / 3 BB / 1 B−. Bajó de 8 a 6
porque la investigación con fuentes primarias solo encontró seis empresas que
cumplen el criterio **y** siguen siendo entidades cotizadas identificables:
**VFC, WHR, MMM, SWK, EL e INTC**. Las que más se deterioraron —Walgreens,
Warner Bros. Discovery, Paramount— fueron retiradas de bolsa o dejaron de
existir como declarantes.

**Tres hallazgos de la implementación que conviene no olvidar:**

- **El ticker `PARA` ya no es Paramount Global**: hoy pertenece a Parabolic
  Technologies, una empresa de software. El proveedor de precios devolvía para
  ese ticker una serie con un 99,8 % de cobertura. Sin comprobarlo, el panel
  se habría generado completo mezclando los precios de una empresa con los
  balances de otra. De ahí FR-027 y la validación contra el registro del
  regulador.
- **yfinance falla devolviendo vacío**, no lanzando error, y se autodiagnostica
  mal. Y comprobar si el resultado global está vacío **no detecta nada**: con
  30 empresas, 29 correctas tapan a la que falla. La verosimilitud se comprueba
  empresa por empresa.
- **La capitalización de NVIDIA sale diez veces menor** si no se corrige el
  factor acumulado de divisiones, y 233.000 millones es una cifra plausible
  que nadie detectaría revisando resultados.

**Lo que queda de la fase 1**: recopilar los ratings de las 30 empresas
(T007), fijar el universo (T008) y la validación final en la máquina del
autor, incluida la prueba de integración de FRED, que no es accesible desde el
entorno asistido.

`src/investigar_ratings.py` es la herramienta que hace llevadero T007: localiza
el 10-K de cada empresa y extrae los fragmentos donde declara sus
calificaciones, con la URL del expediente como fuente primaria citable.

### Sesión del 2026-11-28

**Fase 1 especificada, aclarada y planificada. Todavía sin código.**

| | |
|---|---|
| Rama de trabajo | `fase-1-datos` |
| Constitución | **v1.1.0** (ratificada 2026-11-25, enmendada 2026-11-28) |
| Diseño de la fase 1 | `specs/001-fase-1-datos/`: 26 requisitos funcionales, 8 criterios de éxito, 10 casos límite, 9 entidades y 2 contratos |
| Tests | 9/9 (solo los de humo: aún no hay código de la fase 1) |
| En `main` | Hasta `5ef11dd`, vía PR #1, #2 y #3. El plan (`aec9328`) está en la rama, pendiente de PR |

**Decisiones de diseño de la fase 1** (detalle en `spec.md`):

- **Ventana fija** del 2021-11-25 al 2026-11-24. No se mueve con la fecha de
  ejecución; es lo que hace reproducibles los resultados.
- **Universo en dos grupos declarados**: 22 empresas por regla documentada
  (3 de AA o superior, 5 de A, 8 de BBB, 4 de BB, 2 de B o inferior) y 8 de
  estrés incluidas a propósito. El sesgo de supervivencia y el sobremuestreo
  quedan declarados en los supuestos.
- **Criterio de estrés**: rebaja de dos escalones o más, o cruce a grado
  especulativo. Los ajustes de una sola muesca se descartan por ser ruido.
- **Ratings**: calificación vigente más los cambios de la ventana, con fuente
  en orden de prioridad (agencia → prensa → regulador) y fecha de consulta
  obligatorias. Sin fuente citable, el dato no entra.
- **Precios**: serie sin ajustar por dividendos para el patrimonio y ajustada
  para la volatilidad, con `auto_adjust=False` explícito en yfinance.
- **La lista nominal de las 30 empresas NO está en la especificación**
  (FR-026): se construye al implementar, **después** de la tabla de ratings,
  porque el reparto del grupo base depende de las calificaciones.

**Hallazgos verificados contra las APIs reales** (`research.md`):

- El campo `filed` existe en cada hecho de la SEC, así que el control de
  look-ahead es exacto y no una aproximación.
- **Las acciones en circulación no se reexpresan tras una división**: NVIDIA
  pasa de 2.460 a 24.530 millones entre mayo y agosto de 2024 por su split
  10:1. Sin aplicar el factor acumulado, su patrimonio saldría **diez veces
  mal** en todo el tramo anterior. De ahí FR-024 y FR-025.
- Un 404 por etiqueta XBRL es normal, no un fallo: cada empresa etiqueta lo
  que le aplica, de ahí la cadena de respaldos con registro de la usada.
- FRED no responde desde el entorno de Claude Code pero sí desde este PC, así
  que la descarga real de la tasa hay que ejecutarla aquí. La alternativa del
  Tesoro de EE. UU. queda investigada por si hiciera falta.

**Enmienda a v1.1.0**: la estructura pasa de tres módulos fijos a un módulo
público por fase más módulos auxiliares planos en `src/`, y se añade
`datos_entrada/`. Motivo: 26 requisitos en un solo `src/data.py` darían unas
900 líneas, lo que choca con el principio V.

**Flujo de trabajo establecido**: nada se commitea en `main`; cada cambio va en
una rama y entra por pull request.

### Sesión del 2026-11-25 — entorno reconstruido tras formatear el PC

**Fase 0 completada.** Commits en `main`:

| Commit | Contenido |
|---|---|
| `c8fcc4d` | Fase 0: estructura, `requirements.txt`, `.gitignore`, `.env.example`, README, CLAUDE.md, test de humo |
| `c5db328` | Spec Kit inicializado (`.specify/`, `.claude/skills/`) |
| `f21085c` | Commit inicial creado desde GitHub |
| `01be628` | Bitácora de desarrollo y guía para retomar el proyecto |
| `10e0784` | Merge de `origin/main` |

Entorno reconstruido en Windows 11:

- Python **3.12.10** (`winget install --id Python.Python.3.12 -e`), pip 26.3,
  Git **2.56.1** (ya venía instalado).
- `.venv` recreado. Dependencias instaladas y sin conflictos (`pip check` limpio):
  pandas 3.1.1, numpy 2.5.5, scipy 1.18.1, yfinance 1.8.0, plotly 7.2.0,
  streamlit 1.67.0, pyarrow 26.0.1, pytest 9.2.0, ipykernel 7.4.0.
- **9/9 tests de humo pasan** (`pytest -v`; tarda ~50 s por los imports de
  streamlit y yfinance).
- `.env` creado a partir de `.env.example` con el `SEC_USER_AGENT` (nombre y
  correo de contacto para la SEC; el archivo está ignorado por git).
- Política de PowerShell: `RemoteSigned` en `CurrentUser`, así que
  `Activate.ps1` funciona sin errores.
- `gh` y `uv` **no se instalaron**: no hicieron falta, porque `.specify/` y
  `.claude/skills/` ya están en el repo y el clonado no pidió credenciales.
  `gh` solo será necesario para el primer `git push`.
- `src/data.py`, `src/merton.py`, `src/analysis.py` existen pero están vacíos
  (solo el docstring). **No hay código a medias.**
- Spec Kit instalado, pero **aún no se ha corrido ningún comando** `/speckit-*`
  (la constitución en `.specify/memory/constitution.md` es la plantilla, y no
  existe `.specify/specs/`).
- Repositorio en GitHub: `https://github.com/Smartinez-Fin/Proyecto_Quant`
  (remote `origin`). El clonado no pidió credenciales, así que el repo parece
  ser **público**; pendiente verificarlo en Settings → General.

### Decisiones tomadas

- **Metodología:** la de la sección [Metodología](#metodología) de este README
  (punto de default KMV = CP + 0.5·LP, iteración Vassalou-Xing con tolerancia
  1e-4, T = 1 año, PD = N(−DD)). Está resumida también en `CLAUDE.md`.
- **Tasa libre de riesgo:** serie `DGS1` de FRED vía CSV público (sin API key).
- **Universo:** 30 empresas no financieras del S&P 500, últimos 5 años.
- **Sin look-ahead bias:** balances desde su fecha `filed` en la SEC.
- **User-Agent SEC:** se lee de `SEC_USER_AGENT` en `.env` (nunca en el repo).
- **Flujo de trabajo:** Spec Kit (spec-driven development) por fase:
  constitución → specify → clarify → plan → tasks → implement.
  Antes de implementar cada fase se explica el método en español; al terminar
  se corren los tests y se propone el commit.
- **Cuenta de GitHub:** `Smartinez-Fin`. Los commits usan el correo privado
  `358480739+Smartinez-Fin@users.noreply.github.com` (no el correo personal).

### Herramientas necesarias en un computador nuevo (Windows)

| Herramienta | Para qué | Instalación |
|---|---|---|
| Python 3.11+ | Proyecto | `winget install --id Python.Python.3.12 -e` |
| Git | Control de versiones | `winget install --id Git.Git -e` |
| GitHub CLI (`gh`) | *Opcional*: login para `git push` | `winget install GitHub.cli` |
| uv | *Opcional*: solo para reinstalar Spec Kit | `winget install astral-sh.uv` |
| Spec Kit (`specify`) | *Opcional*: ya está en el repo | `uv tool install specify-cli --from git+https://github.com/github/spec-kit.git` |
| VS Code + Claude Code | Desarrollo asistido | Extensión "Claude Code" en VS Code |

### Cómo retomar el proyecto paso a paso

```powershell
# 1. Traer el código desde GitHub
git clone https://github.com/Smartinez-Fin/Proyecto_Quant.git
cd Proyecto_Quant

# 2. Identidad de git solo para este repo (correo privado de GitHub)
git config user.name "Smartinez-Fin"
git config user.email "358480739+Smartinez-Fin@users.noreply.github.com"

# 3. Permitir scripts locales, para que funcione Activate.ps1
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned

# 4. Entorno virtual e instalación
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# 5. Variables de entorno: copiar y editar con tu nombre y correo
copy .env.example .env

# 6. Verificar que todo funciona (debe dar 9 passed)
.\.venv\Scripts\python.exe -m pytest -q

# 7. En VS Code: Ctrl+Shift+P -> "Python: Select Interpreter" -> .venv
```

Notas:
- Para hacer `git push` hace falta iniciar sesión una vez:
  `gh auth login --hostname github.com --git-protocol https --web` y
  `gh auth setup-git` (requiere `winget install GitHub.cli`).
- Llamar a `.\.venv\Scripts\python.exe` directamente funciona aunque el
  entorno no esté activado; es la vía más fiable en Windows.
- El proyecto está dentro de **OneDrive**. Si aparecen errores de "archivo en
  uso" o lentitud, pausar la sincronización o mover el repo fuera de OneDrive.
- Si `specify` falla con *"failed to locate pyvenv.cfg"*, reinstalarlo con
  `uv tool install specify-cli --force --from git+https://github.com/github/spec-kit.git`.
- `specify init` necesita `--ignore-agent-tools` cuando Claude Code se usa
  como extensión de VS Code (el comando `claude` no está en el PATH). No hace
  falta volver a correrlo: `.specify/` y `.claude/skills/` ya están en el repo.
- Los comandos `/speckit-*` aparecen en Claude Code al abrir la carpeta del
  proyecto (si no aparecen, recargar la ventana de VS Code).

### Siguiente paso

El flujo de Spec Kit de la fase 1 está completo: constitución, especificación,
aclaraciones, plan, tareas e implementación. **26 de las 38 tareas hechas, y
todo el código.** Lo que queda no es programable:

1. **T007 — Recopilar los ratings.** Cada registro necesita fuente pública
   citable y fecha de consulta (FR-022), así que no se puede automatizar.
   - Las **6 empresas del grupo de estrés ya están documentadas** con dos
     fuentes primarias cada una: VFC, WHR, MMM, SWK, EL e INTC.
   - Para las 24 del grupo base, la herramienta de apoyo extrae las
     calificaciones del 10-K con la URL del expediente:
     ```powershell
     python -m src.investigar_ratings CVS KO PG JNJ --csv borrador.csv
     ```
     Deja vacías a propósito las columnas que exigen juicio humano: hay que
     leer el fragmento y decidir.
2. **T008 — Fijar el universo** en `datos_entrada/universo.csv`: 24 del grupo
   base con reparto 3/7/10/3/1 y las 6 de estrés. La validación de
   `src/entradas.py` comprueba el reparto, la identidad de cada ticker contra
   el regulador y la exclusión de financieras por su código SIC.
3. **Confirmar FRED** desde esta máquina, porque no es accesible desde el
   entorno asistido: `pytest -m red tests/test_tasas.py`.
4. **Cerrar la fase**: `python -m src.data` con el universo completo, revisar
   el informe de cobertura y validar la reproducibilidad (escenario 5 del
   quickstart).

Después, la **fase 2** ya tiene todo lo que necesita: el panel diario con `E`,
`D`, `r_anual` y la serie ajustada con la que calcular `σ_E`.

## Próximos pasos

Lo que más mejoraría el resultado, por orden:

- [ ] **Más eventos fechados.** La conclusión sobre anticipación descansa en
      cuatro rebajas, dos de ellas de la misma empresa. Las fechas exactas de
      las acciones de las agencias no están en los informes anuales con
      precisión de día; conseguirlas multiplicaría la potencia del análisis.
- [ ] **Resolver McDonald's y Dollar General.** El 19,3 % y el 13,6 % de sus
      días se apoyan en una deuda de más de 430 días de antigüedad, porque
      dejaron de publicar esa partida durante tramos largos. Hoy quedan
      marcadas como no aptas en el informe de cobertura.
- [ ] Comparar la DD con *spreads* de bonos o CDS, que es la validación
      externa que falta.
- [ ] Implementar la versión simplificada "naïve" de Bharath & Shumway (2008)
      y comparar ambas.
- [ ] Ampliar el universo a empresas *high yield*, donde el modelo estructural
      tiene más que decir.

---

## Referencias

- Merton, R. C. (1974). *On the Pricing of Corporate Debt: The Risk Structure of Interest Rates*. Journal of Finance, 29(2), 449–470.
- Crosbie, P., & Bohn, J. (2003). *Modeling Default Risk*. Moody's KMV.
- Vassalou, M., & Xing, Y. (2004). *Default Risk in Equity Returns*. Journal of Finance, 59(2), 831–868.
- Bharath, S. T., & Shumway, T. (2008). *Forecasting Default with the Merton Distance to Default Model*. Review of Financial Studies, 21(3), 1339–1369.

---

## Autor

**Santiago** — Estudiante de ciencia de datos con enfoque en finanzas cuantitativas.

[GitHub](https://github.com/Smartinez-Fin)
