# Contrato — Esquemas de datos de la fase 2

**Fase 1 del plan** | **Fecha**: 2026-12-02 | **Plan**: [../plan.md](../plan.md)

Formato exacto de lo que la fase lee y escribe. Las entidades conceptuales están
en [../data-model.md](../data-model.md); aquí están los tipos, las rutas y las
reglas comprobables.

---

## Decisión de formato: tres archivos, no dos

La descripción de la fase hablaba de un único `diagnostico_merton.csv` «en los
dos niveles». **Se separa en dos archivos.**

Un CSV con dos bloques de cabeceras distintas no es un CSV: no se puede abrir con
`pd.read_csv` ni con una hoja de cálculo sin tratarlo a mano, y el formato
tabular es justo lo que hace útil el diagnóstico. Cada nivel tiene su esquema y
su granularidad, así que cada uno va a su archivo.

| Archivo | Granularidad | Entidad |
|---|---|---|
| `data/procesado/dd_diario.parquet` | una fila por `(ticker, fecha)` publicada | Estimación diaria |
| `data/procesado/descartes_merton.csv` | una fila por `(ticker, fecha)` descartada | Descarte diario |
| `data/procesado/diagnostico_merton.csv` | una fila por empresa | Resumen por empresa |

Parquet para la serie porque son decenas de miles de filas numéricas que la fase
3 va a leer repetidamente. CSV para los diagnósticos porque son pocas filas y el
analista las abre a mano.

---

## Entrada: `data/procesado/panel_diario.parquet`

Producido por `python -m src.data`. La fase 2 lo valida al cargarlo y **falla de
forma ruidosa** si no cumple; no estima sobre un panel dudoso.

| Columna | dtype | Nulos | Regla |
|---|---|---|---|
| `fecha` | `datetime64[ns]` | no | |
| `ticker` | `string` | no | pertenece a `universo.csv` |
| `E` | `float64` | no | `> 0` |
| `D` | `float64` | no | `>= 0` |
| `r_anual` | `float64` | no | puede ser negativa (FR-019) |
| `cierre_ajustado` | `float64` | no | `> 0` |
| `acciones_ajustadas` | `float64` | no | `> 0` |
| `deuda_corto` | `float64` | no | `>= 0` |
| `deuda_largo` | `float64` | no | `>= 0` |
| `filed_deuda` | `datetime64[ns]` | no | `<= fecha` |
| `end_deuda` | `datetime64[ns]` | no | **NUEVO**: cierre contable del que sale la deuda, el más antiguo de los dos componentes. `fecha − end_deuda <= ANTIGUEDAD_MAXIMA_DEUDA` |
| `filed_acciones` | `datetime64[ns]` | no | `<= fecha` |
| `factor_split` | `float64` | no | `> 0` |
| `en_ventana_estudio` | `bool` | no | **NUEVO (FR-025)** |

**Por qué `end_deuda` además de `filed_deuda`**: responden a preguntas
distintas y hacen falta las dos. `filed_deuda` dice cuándo se publicó el dato,
que es lo que exige el principio I. `end_deuda` dice a qué cierre contable
corresponde, que es lo que permite medir si está **congelado**. Un balance de
2010 publicado en 2010 y usado en 2024 cumple el principio I sin problema y aun
así no describe la empresa; sin `end_deuda` eso no se puede detectar, y fue
exactamente lo que pasó con FedEx y Estée Lauder.

**Validaciones al cargar** (`merton.cargar_panel`)

| Comprobación | Si falla |
|---|---|
| Están las 14 columnas con los dtypes esperados | `ConfiguracionInvalida` |
| `fecha − end_deuda <= ANTIGUEDAD_MAXIMA_DEUDA` en el 100 % de las filas | `ConfiguracionInvalida` |
| `filed_deuda <= fecha` y `filed_acciones <= fecha` en el 100 % de las filas | `ConfiguracionInvalida` |
| Sin duplicados de `(fecha, ticker)` | `ConfiguracionInvalida` |
| Para cada ticker, el primer día con `en_ventana_estudio` tiene ≥ 252 filas anteriores | `ConfiguracionInvalida` |
| Hay al menos una fila con `en_ventana_estudio` verdadero | `ConfiguracionInvalida` |

Rango esperado tras la extensión: **2020-11-02 → 2026-11-23**, ~1.521 días por
ticker, de los cuales **1.253 con `en_ventana_estudio` verdadero** (2021-11-26 →
2026-11-23). Total ≈ 45.600 filas.

---

## Entrada: `datos_entrada/reorganizaciones.csv`

Entrada manual versionada. Principio III: fuente pública citada y fecha de
consulta.

```csv
ticker,fecha,tipo,descripcion,fuente_nivel,fuente_url,fecha_consulta
```

| Columna | dtype | Regla |
|---|---|---|
| `ticker` | `string` | pertenece a `universo.csv` |
| `fecha` | `date` (`YYYY-MM-DD`) | dentro de `[VENTANA_INICIO_CALCULO, VENTANA_FIN]` |
| `tipo` | `string` | en `{escision, fusion, adquisicion_mayor, venta_division}` |
| `descripcion` | `string` | no vacía |
| `fuente_nivel` | `string` | en `{regulador, prensa}` |
| `fuente_url` | `string` | no vacía |
| `fecha_consulta` | `date` | no posterior a hoy |

El archivo **puede estar vacío** (solo cabecera) y eso es un estado válido, pero
el resumen registra que no había ninguna declarada, para que no se confunda con
«ninguna empresa tuvo reorganizaciones».

---

## Salida: `data/procesado/dd_diario.parquet`

Una fila por `(ticker, fecha)` **publicada**. Los días descartados no generan
fila (FR-015).

| Columna | dtype | Regla |
|---|---|---|
| `fecha` | `datetime64[ns]` | `en_ventana_estudio` verdadero en el panel |
| `ticker` | `string` | |
| `V` | `float64` | `>= E` y `<= E + D*exp(-r*T)` |
| `sigma_E` | `float64` | `> 0` |
| `sigma_V` | `float64` | `>= UMBRAL_VOLATILIDAD_MINIMA` |
| `mu` | `float64` | finito; puede ser negativa |
| `DD` | `float64` | finita; **puede ser negativa** (FR-013) |
| `PD` | `float64` | `> 0` y `< 1` |
| `DD_r` | `float64` | finita; puede ser negativa |
| `PD_r` | `float64` | `> 0` y `< 1` |
| `E` | `float64` | arrastrada del panel |
| `D` | `float64` | `> 0` |
| `r_anual` | `float64` | arrastrada del panel |
| `iteraciones` | `int32` | `1 <= x <= 50` |
| `variacion_final` | `float64` | `< TOLERANCIA_SIGMA` |
| `residuo_maximo` | `float64` | `< TOLERANCIA_INVERSION` |
| `dias_ventana` | `int32` | normalmente `252` |
| `retornos_multidia` | `int32` | `>= 0` |
| `filed_deuda` | `datetime64[ns]` | `<= fecha` |
| `filed_acciones` | `datetime64[ns]` | `<= fecha` |

**Reglas sobre el conjunto**

| Regla | Criterio |
|---|---|
| Cero `inf` y cero `nan` en cualquier columna numérica | SC-007 |
| `residuo_maximo < TOLERANCIA_INVERSION` en el 100 % de las filas | SC-002 |
| Sin duplicados de `(fecha, ticker)` | integridad |
| Ordenada por `(ticker, fecha)` ascendente | determinismo, SC-005 |
| `PD` estrictamente decreciente en `DD` | D-09, FR-016 |

**Ausencia deliberada**: no hay columna `convergio`. Toda fila publicada
convergió por construcción, y una columna constante a `True` invitaría a
filtrarla creyendo que separa algo.

---

## Salida: `data/procesado/descartes_merton.csv`

```csv
ticker,fecha,motivo,iteraciones,variacion_final,detalle
```

| Columna | dtype | Regla |
|---|---|---|
| `ticker` | `string` | |
| `fecha` | `date` (`YYYY-MM-DD`) | `en_ventana_estudio` verdadero en el panel |
| `motivo` | `string` | pertenece a `MOTIVOS` |
| `iteraciones` | `int` | `0` si se rechazó antes de iterar |
| `variacion_final` | `float` o vacío | vacío si no se llegó a iterar |
| `detalle` | `string` | valor que provocó el descarte, en texto corto |

**Catálogo cerrado de `motivo`**

```text
ventana_incompleta
volatilidad_patrimonio_nula
volatilidad_activos_nula
punto_default_cero
no_convergio
dato_ausente
```

Un valor fuera del catálogo es un error de implementación, no un dato, y una
prueba lo comprueba.

---

## Salida: `data/procesado/diagnostico_merton.csv`

Una fila por empresa del universo, **también las que no produjeron ninguna
estimación** (SC-004).

```csv
ticker,dias_estudio,dias_publicados,dias_descartados,dias_no_convergidos,
fraccion_no_convergida,apta,motivo_no_apta,primera_fecha_ventana_completa,
calentamiento_con_reorganizacion,reorganizaciones_en_ventana,sigma_V_mediana,
mu_mediana,DD_mediana,iteraciones_medianas,iteraciones_maximas
```

| Columna | dtype | Regla |
|---|---|---|
| `ticker` | `string` | las 30 del universo, sin excepción |
| `dias_estudio` | `int` | filas del panel con `en_ventana_estudio` |
| `dias_publicados` | `int` | |
| `dias_descartados` | `int` | |
| `dias_no_convergidos` | `int` | solo motivo `no_convergio` |
| `fraccion_no_convergida` | `float` | `dias_no_convergidos / dias_estudio` |
| `apta` | `bool` | `fraccion_no_convergida <= 0.05` |
| `motivo_no_apta` | `string` | vacío si `apta` |
| `primera_fecha_ventana_completa` | `date` o vacío | |
| `calentamiento_con_reorganizacion` | `bool` | |
| `reorganizaciones_en_ventana` | `string` | fechas separadas por `;`, vacío si ninguna |
| `sigma_V_mediana` | `float` o vacío | vacío si no hubo estimaciones |
| `mu_mediana` | `float` o vacío | |
| `DD_mediana` | `float` o vacío | |
| `iteraciones_medianas` | `float` o vacío | |
| `iteraciones_maximas` | `int` o vacío | |

**Reglas sobre el conjunto**

| Regla | Criterio |
|---|---|
| `dias_publicados + dias_descartados == dias_estudio` para toda empresa | integridad |
| Las 30 empresas presentes | SC-004 |
| `apta` verdadero en ≥ 90 % de las empresas | SC-003 |
| `sum(dias_no_convergidos) / sum(dias_estudio) <= 0.01` | SC-010 |
| Correlación entre `DD_mediana` y `D/E` mediano negativa | SC-006 |

---

## Escritura

Las tres salidas se escriben con `escritura.escribir_atomico`: a un temporal y
renombrado al final. Una ejecución interrumpida **no deja un archivo a medias
que parezca completo**, que es el mismo riesgo que la fase 1 ya trataba.

El orden de escritura es: descartes, diagnóstico, serie. La serie se escribe
**última** a propósito: si la ejecución falla a mitad, lo que queda en disco es
el diagnóstico del fallo y no una serie parcial.

---

## Constantes de ruta en `src/config.py`

```python
ARCHIVO_DD_DIARIO: str = "dd_diario.parquet"
ARCHIVO_DESCARTES_MERTON: str = "descartes_merton.csv"
ARCHIVO_DIAGNOSTICO_MERTON: str = "diagnostico_merton.csv"
ARCHIVO_REORGANIZACIONES: str = "reorganizaciones.csv"
```

Se resuelven contra `RUTA_PROCESADO` las tres primeras y contra `RUTA_ENTRADA`
la última, con el mismo patrón que la fase 1.
