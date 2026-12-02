# Modelo de datos — Fase 2: Modelo Merton/KMV

**Fase 1 del plan** | **Fecha**: 2026-12-02 | **Plan**: [plan.md](plan.md)

Entidades de la fase, con sus campos, tipos y reglas de validación. Las reglas
no son documentación: cada una corresponde a un requisito y a una prueba.

---

## 1. Panel diario extendido *(entrada, producido por la fase 1)*

`data/procesado/panel_diario.parquet`. Es la **única entrada de cálculo** de la
fase 2 (supuesto de la especificación).

| Campo | Tipo | Origen | Notas |
|---|---|---|---|
| `fecha` | `date` | calendario de mercado | clave junto con `ticker` |
| `ticker` | `str` | universo | |
| `E` | `float` | `cierre_ajustado × acciones_ajustadas` | patrimonio de mercado, USD |
| `D` | `float` | `deuda_corto + 0.5 × deuda_largo` | punto de default KMV, USD |
| `r_anual` | `float` | FRED `DGS1` | tasa libre de riesgo anual, decimal |
| `cierre_ajustado` | `float` | yfinance | base de `σ_E` |
| `acciones_ajustadas` | `float` | SEC XBRL × factor de split | |
| `deuda_corto` | `float` | SEC XBRL | componente de `D` |
| `deuda_largo` | `float` | SEC XBRL | componente de `D` |
| `filed_deuda` | `date` | SEC | **auditoría**: fecha de publicación del dato de deuda |
| `end_deuda` | `date` | SEC | **auditoría**: cierre contable del que sale la deuda, el más antiguo de sus dos componentes. Permite detectar un dato congelado, que `filed_deuda` no detecta |
| `filed_acciones` | `date` | SEC | **auditoría**: fecha de publicación del dato de acciones |
| `factor_split` | `float` | yfinance | **auditoría** |
| `en_ventana_estudio` | `bool` | **NUEVO (FR-025)** | verdadero si `fecha >= VENTANA_INICIO` |

**Reglas de validación (se heredan de la fase 1 y siguen vigentes)**

| Regla | Requisito |
|---|---|
| `filed_deuda <= fecha` y `filed_acciones <= fecha` en **toda** fila, también en las de calentamiento | Principio I |
| `E > 0` | definición |
| `D >= 0` | definición |
| Sin duplicados de `(fecha, ticker)` | integridad |

**Regla nueva**

| Regla | Requisito |
|---|---|
| Para el primer día con `en_ventana_estudio` verdadero, cada ticker DEBE disponer de al menos `VENTANA_VOLATILIDAD` retornos anteriores dentro del panel | FR-011, D-04 |

**Invariante de regresión de la extensión**: el número de filas con
`en_ventana_estudio` verdadero DEBE seguir siendo **37.590**, y el recuento de
días por ticker no debe cambiar. Si difiere, la extensión ha tocado algo que no
debía (D-12).

**Lo que sí va a cambiar, y no es un fallo**: el arreglo de la obsolescencia de
la deuda (D-14) **modificará los valores de `D`** en al menos 19 empresas, y con
ellos el veredicto de aptitud podría cambiar. Ese cambio se valida **contra los
10-K de las empresas**, no contra el resultado anterior: el resultado anterior es
precisamente el que está mal. Las dos invariantes son distintas y hay que
comprobarlas por separado.

---

## 2. Ventana de estimación *(concepto interno, no se persiste)*

Rebanada de 253 observaciones consecutivas de un mismo ticker que termina en el
día estimado `t`, de la que salen 252 log-retornos.

| Campo | Tipo | Notas |
|---|---|---|
| `ticker` | `str` | |
| `fecha_fin` | `date` | el día `t` que se estima |
| `fechas` | `np.ndarray[date]` | 253 fechas, todas `<= t` |
| `patrimonio` | `np.ndarray[float]` | `E` de cada día de la ventana |
| `punto_default` | `np.ndarray[float]` | `D` de cada día |
| `tasa` | `np.ndarray[float]` | `r_anual` de cada día |
| `cierre` | `np.ndarray[float]` | `cierre_ajustado` de cada día |

**Reglas**

| Regla | Requisito |
|---|---|
| `max(fechas) == fecha_fin` y **ninguna** fecha posterior a `t` | Principio I, SC-011 |
| Longitud exacta de `VENTANA_VOLATILIDAD + 1` | FR-011 |
| Las fechas van en orden ascendente estricto | determinismo |

Esta entidad es la **frontera del principio I**. La prueba de mutación de SC-011
consiste en desplazar `fechas` un día hacia el futuro: si las pruebas no fallan,
no protegen nada.

---

## 3. Resultado de iteración *(concepto interno)*

Lo que devuelve el bucle de Vassalou-Xing para una ventana.

| Campo | Tipo | Notas |
|---|---|---|
| `sigma_v` | `float` | volatilidad de activos anualizada, o `nan` si no convergió |
| `valores` | `np.ndarray[float]` | serie de `V` de la ventana, en la última iteración |
| `mu` | `float` | media anualizada de los log-retornos de `V` |
| `iteraciones` | `int` | iteraciones exteriores consumidas |
| `convergio` | `bool` | `True` si la variación final quedó por debajo de `TOLERANCIA_SIGMA` |
| `variacion_final` | `float` | `abs(σ_V^(k+1) − σ_V^(k))` del último paso |
| `residuo_maximo` | `float` | `max(abs(E(V) − E_obs) / E_obs)` de la ventana |
| `retornos_multidia` | `int` | retornos de la ventana con `Δ > 1` día de cotización (D-06) |
| `motivo` | `str` | cadena vacía si convergió; si no, el motivo de descarte que `merton.py` debe registrar |

**Sobre `motivo`**: no estaba en el diseño inicial y se añadió al implementar. La
iteración puede terminar mal de **dos formas distintas** —agotar las iteraciones,
o converger a una volatilidad degenerada por debajo del umbral— y quien llama no
puede distinguirlas mirando el resto de los campos: en los dos casos `sigma_v`
es `nan` y `convergio` es falso. Devolver el motivo desde donde se conoce evita
que `merton.py` tenga que deducirlo.

**Reglas**

| Regla | Requisito |
|---|---|
| Si `convergio`, entonces `variacion_final < TOLERANCIA_SIGMA` | FR-002 |
| Si `convergio`, entonces `residuo_maximo < TOLERANCIA_INVERSION` | FR-007, SC-002 |
| Si no `convergio`, entonces `sigma_v` es `nan` y no se publica fila | FR-010 |
| `iteraciones <= ITERACIONES_MAXIMAS_SIGMA` | D-07 |
| `valores >= patrimonio` en todo elemento (`V >= E`) | D-02, cota inferior del intervalo |
| `valores <= patrimonio + punto_default * exp(-r*T)` | D-02, cota superior |

Las dos últimas reglas son la forma más barata de detectar un error de signo o
de unidades en la inversión: si el valor de los activos sale por debajo del
patrimonio, el solucionador está mal.

---

## 4. Estimación diaria *(salida principal)*

`data/procesado/dd_diario.parquet`. Una fila por `(ticker, fecha)` **con
resultado**. Los días sin resultado no generan fila (FR-015).

| Campo | Tipo | Requisito | Notas |
|---|---|---|---|
| `fecha` | `date` | | |
| `ticker` | `str` | | |
| `V` | `float` | FR-001 | valor de activos del día `t`, USD |
| `sigma_E` | `float` | FR-011 | volatilidad del patrimonio anualizada |
| `sigma_V` | `float` | FR-001, FR-004 | volatilidad de activos anualizada |
| `mu` | `float` | FR-005 | deriva anualizada de los log-retornos de `V` |
| `DD` | `float` | FR-005 | distancia al default con `mu` |
| `PD` | `float` | FR-005 | `N(−DD)` |
| `DD_r` | `float` | FR-017 | distancia al default con `mu = r_anual` |
| `PD_r` | `float` | FR-017 | `N(−DD_r)` |
| `E` | `float` | FR-021 | patrimonio del día, arrastrado del panel |
| `D` | `float` | FR-021 | punto de default del día |
| `r_anual` | `float` | FR-021 | tasa del día |
| `iteraciones` | `int` | FR-009 | iteraciones exteriores consumidas |
| `variacion_final` | `float` | FR-009 | variación de `σ_V` en el último paso |
| `residuo_maximo` | `float` | SC-002 | error relativo de la verificación por sustitución |
| `dias_ventana` | `int` | FR-009 | retornos efectivos usados (normalmente 252) |
| `retornos_multidia` | `int` | FR-018 | retornos con `Δ > 1` en la ventana |
| `filed_deuda` | `date` | FR-021 | **auditoría** |
| `filed_acciones` | `date` | FR-021 | **auditoría** |

**Nota sobre `convergio`**: la columna **no existe**. Toda fila publicada
convergió por construcción, porque las que no convergen no se publican
(FR-010). Una columna booleana constante a `True` invitaría a que alguien la
filtrase creyendo que separa algo, y eso fue justamente el riesgo que se
descartó al elegir el descarte en dos niveles.

**Reglas de validación**

| Regla | Requisito |
|---|---|
| `filed_deuda <= fecha` y `filed_acciones <= fecha` en toda fila | Principio I, FR-021 |
| Ningún `inf` ni `nan` en ninguna columna numérica | SC-007 |
| `sigma_V >= UMBRAL_VOLATILIDAD_MINIMA` | FR-012 |
| `D > 0` | FR-014 |
| `V >= E` | D-02 |
| `residuo_maximo < TOLERANCIA_INVERSION` en el 100 % de las filas | SC-002 |
| `PD > 0` y estrictamente decreciente en `DD` | D-09, FR-016 |
| `DD` puede ser **negativa**; no es un error | FR-013 |
| Toda `fecha` cumple `en_ventana_estudio` en el panel: **no se publica el calentamiento** | FR-025 |
| Sin duplicados de `(fecha, ticker)` | integridad |

---

## 5. Descarte diario *(diagnóstico, nivel 1)*

`data/procesado/descartes_merton.csv`. Una fila por `(ticker, fecha)`
descartada. Va en archivo propio y no en el del resumen: son dos granularidades
distintas y un CSV con dos cabeceras no se puede leer como tabla (ver
[contracts/esquemas_datos.md](contracts/esquemas_datos.md)).

| Campo | Tipo | Notas |
|---|---|---|
| `ticker` | `str` | |
| `fecha` | `date` | |
| `motivo` | `str` | valor del catálogo de abajo |
| `iteraciones` | `int` | 0 si se rechazó antes de iterar |
| `variacion_final` | `float` | `nan` si no se llegó a iterar |
| `detalle` | `str` | texto corto con el valor que provocó el descarte |

**Catálogo de motivos** (cerrado; cualquier otro valor es un error de
implementación)

| Motivo | Cuándo | Requisito |
|---|---|---|
| `ventana_incompleta` | menos de 252 retornos previos disponibles | FR-011 |
| `volatilidad_patrimonio_nula` | `σ_E` por debajo del umbral: la acción no se movió | FR-012, D-08 |
| `volatilidad_activos_nula` | `σ_V` convergió por debajo del umbral | FR-012 |
| `punto_default_cero` | `D == 0`: empresa sin deuda en el balance vigente | FR-014 |
| `no_convergio` | se agotaron las 50 iteraciones | FR-010, D-07 |
| `dato_ausente` | falta `E`, `D` o `r_anual` en el día | FR-015 |

---

## 6. Resumen por empresa *(diagnóstico, nivel 2)*

`data/procesado/diagnostico_merton.csv`. Una fila por empresa, **también las que
fallaron por completo** (SC-004).

| Campo | Tipo | Requisito | Notas |
|---|---|---|---|
| `ticker` | `str` | | |
| `dias_estudio` | `int` | | días del estudio con datos en el panel |
| `dias_publicados` | `int` | FR-009 | filas en la salida |
| `dias_descartados` | `int` | FR-009 | suma del nivel 1 |
| `dias_no_convergidos` | `int` | FR-023 | solo motivo `no_convergio` |
| `fraccion_no_convergida` | `float` | FR-023 | `dias_no_convergidos / dias_estudio` |
| `apta` | `bool` | FR-023 | `fraccion_no_convergida <= 0.05` |
| `motivo_no_apta` | `str` | FR-023 | vacío si es apta |
| `primera_fecha_ventana_completa` | `date` | FR-026 | primer día con 252 retornos previos |
| `calentamiento_con_reorganizacion` | `bool` | FR-026 | ver entidad 7 |
| `reorganizaciones_en_ventana` | `str` | FR-026 | fechas declaradas que caen en alguna ventana de la empresa |
| `sigma_V_mediana` | `float` | FR-009 | resumen descriptivo |
| `mu_mediana` | `float` | FR-009 | |
| `DD_mediana` | `float` | SC-006 | base de la comprobación de ordenamiento |
| `iteraciones_medianas` | `float` | FR-009 | |
| `iteraciones_maximas` | `int` | FR-009 | |

**Reglas**

| Regla | Requisito |
|---|---|
| Las 30 empresas del universo aparecen, con resultado o sin él | SC-004 |
| `dias_publicados + dias_descartados == dias_estudio` | integridad |
| Al menos el 90 % de las empresas tiene `apta` verdadero | SC-003 |
| La suma de `dias_no_convergidos` sobre el total de días es `<= 1 %` | SC-010 |

---

## 7. Reorganización societaria *(entrada manual, versionada)*

`datos_entrada/reorganizaciones.csv`. Entrada manual, así que el principio III
exige fuente pública citada y fecha de consulta, igual que `ratings.csv`.

| Campo | Tipo | Notas |
|---|---|---|
| `ticker` | `str` | debe existir en `universo.csv` |
| `fecha` | `date` | fecha efectiva del cambio de perímetro |
| `tipo` | `str` | `escision`, `fusion`, `adquisicion_mayor`, `venta_division` |
| `descripcion` | `str` | una línea en español |
| `fuente_nivel` | `str` | `regulador` o `prensa`, como en `ratings.csv` |
| `fuente_url` | `str` | enlace citable |
| `fecha_consulta` | `date` | |

**Reglas**

| Regla | Requisito |
|---|---|
| `ticker` pertenece al universo | integridad |
| `fuente_url` no vacía | Principio III |
| `fuente_nivel` en el catálogo cerrado | Principio III |

**Contenido conocido al redactar el plan** (se verifica contra la SEC durante la
implementación, no se da por supuesto):

| Ticker | Fecha | Tipo | Efecto |
|---|---|---|---|
| `BBWI` | 2021-08 | `escision` | L Brands se divide; el calentamiento del primer día del estudio corresponde al perímetro con Victoria's Secret |
| `MMM` | 2024-04 | `escision` | Solventum. Cae **dentro** del estudio y contamina la ventana durante los 252 días siguientes (D-11, pendiente de ampliar FR-026) |

---

## 8. Caso de referencia *(entidad de prueba)*

Valores fijados por la constitución, con el resultado analítico exacto calculado
en D-01.

| Entrada | Valor |
|---|---|
| `V` | `100.0` |
| `D` | `80.0` |
| `sigma_V` | `0.20` |
| `mu` | `0.0` |
| `T` | `1.0` |

| Salida esperada | Valor exacto | Tolerancia de la prueba |
|---|---|---|
| `DD` | `1.0157177565710487` | `1e-9` |
| `PD` | `0.15488190493561182` | `1e-9` |

Segunda afirmación de la misma prueba: el valor redondeado reproduce el
`DD ≈ 1.0` y el `PD ≈ 15 %` que declara la constitución. La prueba es estricta
contra el valor exacto **y** demuestra la coherencia con el documento.

---

## Relaciones entre entidades

```text
panel_diario.parquet  ──┐
  (entidad 1)           │  rebanadas de 253 días
                        ▼
               Ventana de estimación (2)
                        │  iteración de Vassalou-Xing
                        ▼
              Resultado de iteración (3)
                        │
         ┌──────────────┴──────────────┐
    convergió                    no convergió
         │                             │
         ▼                             ▼
 Estimación diaria (4)         Descarte diario (5)
 dd_diario.parquet             descartes_merton.csv
         │                             │
         └──────────────┬──────────────┘
                        ▼
              Resumen por empresa (6)
              diagnostico_merton.csv
                        ▲
                        │ fechas declaradas
              Reorganizaciones (7)
              datos_entrada/reorganizaciones.csv
```

`Caso de referencia (8)` no participa en el flujo: valida la entidad 3 y las
fórmulas antes de que ninguna de las demás exista.
