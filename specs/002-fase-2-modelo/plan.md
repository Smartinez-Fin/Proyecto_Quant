# Plan de implementación — Fase 2: Modelo Merton/KMV

**Rama**: `fase-2-modelo` | **Fecha**: 2026-12-02 | **Especificación**: [spec.md](spec.md)

**Entrada**: especificación de la fase en `specs/002-fase-2-modelo/spec.md`, con
las tres decisiones de método ya cerradas (FR-010/FR-023, FR-011/FR-025 y
FR-017).

## Resumen

La fase convierte el panel diario de la fase 1 en una serie diaria de distancia
al default y probabilidad de default por empresa, con su diagnóstico.

El núcleo es un problema de inversión: el patrimonio `E` se observa, el valor de
los activos `V` no. La ecuación de Merton los relaciona, y la iteración de
Vassalou & Xing cierra el círculo porque la volatilidad de activos `σ_V` que
hace falta para resolver `V` solo se conoce **después** de tener la serie de `V`.

El plan resuelve eso así:

1. **Inversión de Merton con Newton salvaguardado y vectorizado.** `E` es
   estrictamente creciente en `V`, su derivada es exactamente `N(d₁)`, y existe
   un intervalo cerrado garantizado: `V ∈ [E, E + D·e^{−rT}]`. Con esas tres
   propiedades se resuelven los 252 días de una ventana **de golpe** con numpy,
   usando Newton y cayendo a bisección solo en los elementos que se salgan del
   intervalo. Resolver día a día con un buscador escalar serían del orden de
   9,4 millones de búsquedas de raíz y no cumpliría SC-009.
2. **Re-estimación diaria** (FR-024) sobre ventana móvil estrictamente
   retrospectiva de 252 días de cotización.
3. **Extensión del panel de la fase 1** un año hacia atrás (FR-025), que es
   requisito previo y se hace en su propia rama.
4. **Nada se inventa**: el día que no converge no publica fila y queda
   registrado; la empresa se marca no apta solo si supera el 5 % de días no
   convergidos (FR-010, FR-023).

**Hallazgo que condiciona todo lo anterior**: al preparar este plan se encontró
que el panel de la fase 1 arrastra un defecto grave de **obsolescencia de la
deuda** —usa la deuda a largo plazo de 2010 para FedEx y de 2012 para Estée
Lauder, presentándolas como vigentes—, que afecta a 30 de las 60 series de deuda
y de forma grave a doce. El detalle y el arreglo están en
[research.md](research.md) D-14. La matemática de esta fase se puede construir y
validar ya; sus resultados sobre datos reales no son creíbles hasta que ese
defecto se corrija.

## Contexto técnico

**Lenguaje/versión**: Python 3.12.10 (entorno local `.venv`)

**Dependencias principales**: numpy 2.5.5, pandas 3.1.1, scipy 1.18.1 (solo
`scipy.stats.norm`), pyarrow para parquet. **Ninguna dependencia nueva**: todas
están ya en `requirements.txt` desde la fase 1.

**Almacenamiento**: archivos locales bajo `data/procesado/` (parquet para la
serie, CSV para los diagnósticos). `data/` no se versiona.

**Pruebas**: pytest 9.2, más pruebas de mutación ejecutadas a mano y
documentadas, como en la fase 1.

**Plataforma objetivo**: Windows 11, ejecución local de un solo usuario.

**Tipo de proyecto**: biblioteca con interfaz de línea de comandos
(`python -m src.merton`).

**Objetivos de rendimiento**: universo completo por debajo de **5 minutos**
(SC-009). El diseño previsto queda por debajo del minuto; el margen cubre que la
resolución numérica necesite más pasos de los esperados.

**Restricciones**:

- Sin look-ahead: toda ventana móvil usa solo observaciones con fecha `≤ t`.
- Determinismo exacto entre ejecuciones (SC-005).
- Cero infinitos y cero indefinidos en la salida (SC-007).
- Tolerancia de convergencia de `σ_V`: `1e-4` absoluta, fijada por la
  constitución.
- Tolerancia de la inversión numérica: `1e-10` relativa, deliberadamente dos
  órdenes más estricta que la anterior para que la verificación por sustitución
  de FR-007 no quede limitada por el solucionador.

**Escala/alcance**: 30 empresas × ~1.255 días de estudio × ventana de 252 días
≈ **9,4 millones de inversiones de Merton**, agrupadas en ~37.500 ejecuciones de
la iteración de Vassalou-Xing.

## Verificación de la constitución

*PUERTA: debe pasar antes de la fase 0 de investigación. Se vuelve a comprobar
tras el diseño de la fase 1.*

### I. Sin look-ahead bias (NO NEGOCIABLE) — PASA con prueba obligatoria

La constitución exige que «las medias, volatilidades y cualquier estadístico
móvil DEBEN calcularse solo con observaciones anteriores o iguales a `t`». Esta
fase es íntegramente estadística móvil, así que es donde el principio más se
puede romper sin que se note.

Medidas: la ventana se define cerrada por la derecha e incluye el día estimado
(`[t−251, t]` en días de cotización); cada función con ventana declara en su
docstring qué fecha usa como referencia; y SC-011 impone una **prueba de
mutación obligatoria**: desplazar la ventana un día hacia el futuro tiene que
hacer fallar pruebas. Si no falla, la prueba no sirve.

El panel ya trae `filed_deuda` y `filed_acciones`, y FR-021 obliga a arrastrarlas
hasta la salida, de modo que la ausencia de fuga siga siendo comprobable sobre el
resultado final y no solo sobre el panel.

### II. Fidelidad metodológica — PUERTA ABIERTA: requiere actualizar el README antes de implementar

La constitución dice que «`README.md` es la fuente de verdad metodológica» y que
«cualquier desviación DEBE documentarse allí **antes** de implementarse, con su
justificación». La fase introduce **tres desviaciones** respecto de lo que el
README describe hoy:

| Desviación | Requisito | Justificación |
|---|---|---|
| Se publica una segunda distancia al default con `μ = r` además de la que usa `μ` estimada | FR-017 | El README fija `DD` con `μ` estimada y así se mantiene. La segunda medida **no la sustituye**, se añade: aísla el apalancamiento del rendimiento pasado, que es lo que hace comparable el ordenamiento entre empresas (FR-016) |
| La volatilidad de activos se re-estima **a diario**, no mensualmente como en Vassalou & Xing (2004) | FR-024 | La constitución fija el método iterativo y la tolerancia, pero no la cadencia. El paper re-estima mensualmente; la cadencia diaria da la serie diaria completa que el proyecto promete y es asequible (ver D-02) |
| Los datos descargados abarcan ~6 años en lugar de 5 | FR-025 | El **periodo de estudio sigue siendo de 5 años** y no se recorta. El año previo es exclusivamente calentamiento de la ventana de 252 días, sin el cual el primer año del estudio quedaría vacío |

**Consecuencia para el orden de trabajo**: la actualización del README es la
primera tarea de la fase y bloquea el resto. No es papeleo: es la puerta que la
propia constitución impone.

Lo que **no** se desvía y queda verificado por prueba: `T = 1` año, punto de
default KMV, `E = precio × acciones`, `σ_V⁰ = σ_E·E/(E+D)`, tolerancia `1e-4`,
`μ` como media anualizada de log-retornos de `V`, `PD = N(−DD)` y la lectura
ordinal de la `PD`.

### III. Reproducibilidad con datos públicos — PASA

- **Ninguna dependencia nueva**, así que `requirements.txt` no cambia.
- Todo lo derivado se regenera con `python -m src.data` y `python -m src.merton`.
- FR-026 obliga a declarar las reorganizaciones societarias que caen dentro del
  calentamiento. Eso es una **entrada manual**, y el principio III exige que las
  entradas manuales se versionen con su fuente pública citada y su fecha de
  consulta. Va en `datos_entrada/reorganizaciones.csv`, con el mismo formato de
  fuente que `ratings.csv`. Añadir un archivo a `datos_entrada/` no crea carpeta
  nueva ni subpaquete, así que no requiere enmienda.

### IV. Secretos fuera del repo y respeto a las fuentes — PUERTA CERRADA: defecto bloqueante en los datos de entrada

La fase 2 en sí no accede a ninguna fuente externa: su única entrada es el panel.
No hay User-Agent, ni límite de peticiones, ni posibilidad de fallo silencioso de
descarga.

**Pero el panel que tiene que consumir no pasa el principio IV.** Al preparar
este plan se encontró que **30 de las 60 series de deuda** del panel se quedan
congeladas en algún momento del periodo, y doce de forma grave: el panel usa la
deuda a largo plazo **de 2010** para FedEx y **de 2012** para Estée Lauder,
presentándolas como vigentes en 2024. El detalle completo, con la medición y la
comprobación de que el arreglo es viable, está en
[research.md](research.md) D-14.

El principio IV prohíbe que datos «incompletos» se sustituyan «en silencio por
datos sintéticos, parciales o cacheados **sin que quede registrado**». Una cifra
de hace dieciséis años presentada como vigente es exactamente eso, y no quedó
registrada en ninguna parte.

**No es una violación del principio I**: el valor de 2010 estaba publicado antes
de la fecha en que se usa, así que no hay fuga de información futura. Es un
defecto de vigencia, no de look-ahead.

**Consecuencia**: la distancia al default de FedEx calculada sobre este panel
sería ficción, y FedEx está en el grupo base BBB. El arreglo es trabajo de la
fase 1 y es la **primera** tarea de esta fase.

Lo que sí mejora respecto de lo supuesto al cerrar la especificación: la
re-ejecución de la fase 1 necesita **menos descargas** de lo previsto.

- **FRED: no hace falta descargar nada.** `data/crudo/tasas/tasa.csv` contiene la
  serie completa `DGS1` desde 1962-01-02 hasta 2026-11-25. Extender el panel solo
  cambia por dónde se recorta ese archivo ya presente.
- **SEC: sí, pero solo para la deuda.** `hechos_contables.parquet` guarda hechos
  con `filed` desde 2009-05-07, de sobra para la extensión; el arreglo de D-14
  obliga a volver a consultar las etiquetas de deuda, no las acciones.
- **Precios: sí**, con yfinance desde 2020-11-01, y funciona sin intervención del
  usuario.

### V. Código verificado y legible — PASA

Funciones pequeñas con docstring en español y type hints. El caso de referencia
obligatorio de la constitución (`V=100`, `D=80`, `σ_V=0.20`, `μ=0`, `T=1` →
`DD≈1.0`, `PD≈15 %`) vive en `tests/test_formulas.py` y es la primera prueba que
debe pasar. Los casos límite que la constitución nombra explícitamente —`σ_V→0`,
`V ≤ D`, series con huecos, trimestres sin deuda— están cubiertos por FR-012 a
FR-014 y FR-018. Importar cualquiera de los cuatro módulos no descarga, no
escribe y no imprime (FR-022), verificado por prueba.

### Resultado de la puerta

**No pasa limpiamente. Dos condiciones bloqueantes, en este orden:**

1. **Arreglar la obsolescencia de la deuda del panel** (principio IV, D-14).
   Bloquea cualquier resultado sobre datos reales. Trabajo de la fase 1, en su
   propia rama y con su propio pull request, y la constitución exige
   confirmación explícita del usuario para tocar una fase ya cerrada.
2. **Actualizar `README.md`** con las tres desviaciones del principio II.
   Bloquea escribir código de cálculo.

**Lo que no está bloqueado**: la matemática de la fase 2 —`formulas.py`,
`volatilidad.py`, `iteracion.py`— se puede construir y validar de inmediato,
porque su criterio de validación es el caso de referencia de la constitución y no
depende del panel. Solo la orquestación sobre datos reales espera al arreglo.

### Orden de trabajo que impone la puerta

| # | Trabajo | Rama | Bloqueado por |
|---|---|---|---|
| 1 | Actualizar `README.md` con las tres desviaciones | `fase-2-modelo` | — |
| 2 | `formulas.py` + pruebas, caso de referencia primero | `fase-2-modelo` | 1 |
| 3 | `volatilidad.py`, `iteracion.py` + pruebas + mutación | `fase-2-modelo` | 2 |
| 4 | Arreglo de la obsolescencia de la deuda (D-14) | fase 1, rama nueva | autorización |
| 5 | Extensión del panel (FR-025, D-12) | fase 1, misma rama que 4 | 4 |
| 6 | `merton.py`, orquestación y CLI | `fase-2-modelo` | 3, 5 |
| 7 | Ejecución del universo y validación de SC-001..SC-011 | `fase-2-modelo` | 6 |

Agrupar 4 y 5 en una sola rama es deliberado: las dos tocan `src/config.py`,
`src/panel.py` y `src/cobertura.py`, y las dos obligan a volver a correr
`python -m src.data`. Separarlas significaría correr la descarga dos veces y
resolver conflictos entre ramas sobre los mismos archivos.

## Estructura del proyecto

### Documentación de esta fase

```text
specs/002-fase-2-modelo/
├── spec.md                      # Especificación (hecha)
├── plan.md                      # Este archivo
├── research.md                  # Fase 0: decisiones técnicas D-01..D-13
├── data-model.md                # Fase 1: entidades y esquemas
├── quickstart.md                # Fase 1: guía de validación ejecutable
├── contracts/
│   ├── api_publica.md           # Firmas públicas de los cuatro módulos
│   └── esquemas_datos.md        # Esquemas de las salidas y de la entrada
├── checklists/
│   └── requirements.md          # Verificación de calidad (16/16)
└── tasks.md                     # Lo produce /speckit-tasks, no este comando
```

### Código fuente (raíz del repositorio)

```text
src/
├── config.py            # MODIFICADO: constantes de la fase 2 y de la extensión
├── errores.py           # Se reutiliza tal cual
├── panel.py             # MODIFICADO: columna en_ventana_estudio
├── cobertura.py         # MODIFICADO: mide solo sobre la ventana del estudio
├── precios.py           # Se reutiliza; cambia solo la fecha que recibe
├── data.py              # MODIFICADO: pasa la fecha de inicio de cálculo
├── escritura.py         # NUEVO: escribir_atomico, extraído de data.py
├── formulas.py          # NUEVO: matemática pura, sin pandas y sin I/O
├── volatilidad.py       # NUEVO: sigma_E móvil anualizada, estrictamente previa
├── iteracion.py         # NUEVO: bucle de Vassalou-Xing sobre una ventana
└── merton.py            # NUEVO contenido: orquestador público + CLI

tests/
├── test_formulas.py     # NUEVO: caso de referencia, monotonía, casos límite
├── test_volatilidad.py  # NUEVO: ventana, huecos, anualización, no look-ahead
├── test_iteracion.py    # NUEVO: convergencia, no convergencia, determinismo
├── test_merton.py       # NUEVO: orquestación, diagnóstico en dos niveles, CLI
├── test_panel.py        # MODIFICADO: en_ventana_estudio
├── test_cobertura.py    # MODIFICADO: denominador restringido al estudio
└── fixtures/            # Se amplía con una ventana real de una empresa

datos_entrada/
└── reorganizaciones.csv # NUEVO: entrada manual con fuente citada (FR-026)
```

**Decisión de estructura**: cuatro módulos planos dentro de `src/`, sin
subpaquetes y sin carpetas nuevas de primer nivel, de modo que **no se requiere
enmienda de la constitución** (v1.1.0 lo permite explícitamente). `src/merton.py`
es el único módulo público de la fase; los otros tres son auxiliares de una sola
responsabilidad.

El reparto no es decorativo, responde a qué se puede probar en cada nivel:

- `formulas.py` no conoce pandas ni fechas, así que sus pruebas son escalares y
  el caso de referencia de la constitución se comprueba sin montar un panel.
- `volatilidad.py` es el único sitio donde vive una ventana temporal, así que es
  el único sitio donde el principio I se puede romper, y por tanto el único
  objetivo de la prueba de mutación de SC-011.
- `iteracion.py` es la única parte con estado (un bucle que converge o no), y
  aislarla permite forzar la no convergencia sin datos reales.
- `merton.py` no contiene matemática: lee, recorre, ensambla y escribe.

## Seguimiento de complejidad

| Elemento | Por qué hace falta | Alternativa más simple y por qué se descarta |
|---|---|---|
| Tres módulos auxiliares en lugar de uno solo | Cada uno aísla un tipo distinto de error: de fórmula, de ventana temporal y de convergencia | Un único `merton.py` de ~500 líneas. Se descarta porque el caso de referencia de la constitución tendría que probarse a través de un panel completo, y la prueba de mutación del principio I no tendría una frontera clara que atacar |
| Newton salvaguardado con bisección de respaldo, en lugar de solo bisección | Bisección sola necesita ~50 pasos por elemento para precisión de máquina; Newton converge en ~5 | Solo bisección, que es más corta de escribir. Se descarta por SC-009: son 9,4 millones de inversiones |
| Newton salvaguardado, en lugar de Newton puro | `N(d₁)` se anula por desbordamiento cuando `V` queda muy por debajo de la deuda, y Newton puro dividiría por cero justo en las empresas en estrés, que son las que interesan | Newton puro. Se descarta porque falla precisamente en el caso que el proyecto quiere medir |
| Volver a correr la fase 1 para extender el panel | FR-025: sin calentamiento, el primer año del estudio queda vacío | Aceptar perder el primer año del estudio. Se descarta porque son ~252 de los 1.253 días, e incluyen el ciclo de subidas de tipos de 2022 |
| Extraer `escribir_atomico` de `data.py` a `escritura.py` | Si `merton.py` lo importara de `data.py`, `import src.merton` arrastraría **yfinance** y todo el orquestador de descarga | Importarlo de `data.py`. Se descarta porque acopla la fase 2 a una librería que no usa y contradice el espíritu de FR-022 |
| Tres archivos de salida en lugar de dos | Un CSV con dos cabeceras distintas no se puede leer como tabla, y el formato tabular es lo que hace útil el diagnóstico | Un único `diagnostico_merton.csv` con dos bloques, como decía la descripción de la fase. Se descarta por ilegible con `pd.read_csv` |
