# Investigación — Fase 2: Modelo Merton/KMV

**Fase 0 del plan** | **Fecha**: 2026-12-02 | **Plan**: [plan.md](plan.md)

Decisiones técnicas tomadas antes de escribir código. Cada una registra qué se
decidió, por qué, y qué alternativas se descartaron.

---

## D-01 — El valor numérico exacto del caso de referencia

**Decisión**: el caso de referencia se comprueba contra el valor **analítico
exacto**, no contra la forma redondeada que aparece en la constitución:

| Magnitud | Valor exacto | Forma en la constitución |
|---|---|---|
| `ln(V/D)` | `0.223143551314210` | — |
| `μ − ½σ_V²` | `−0.02` | — |
| `DD` | `1.0157177565710487` | «`DD ≈ 1.0`» |
| `PD = N(−DD)` | `0.15488190493561182` | «`PD ≈ 15 %`» |

**Por qué importa**: SC-001 pide reproducir el caso de referencia «con un error
menor que una centésima en la distancia al default». Leído contra el `1.0` de la
constitución, **el criterio sería imposible de cumplir**: la distancia exacta es
`1.0157`, que dista `0.0157` de `1.0`. El `1.0` de la constitución es el valor
exacto redondeado a una cifra significativa, no un objetivo numérico.

La prueba se escribe entonces contra `1.0157177565710487` con tolerancia `1e-9`,
y se añade una segunda afirmación de que ese valor redondeado da el `1.0` y el
`15 %` que la constitución declara. Así la prueba es estricta y sigue
demostrando la coherencia con el documento.

**Pendiente de decisión del usuario**: conviene reformular SC-001 en la
especificación para que diga «contra el valor analítico exacto» en lugar de
dejar la ambigüedad. No se ha cambiado sin consultar.

**Alternativas descartadas**: aflojar la tolerancia a `0.02` para que `1.0`
pase. Se descarta porque convertiría la prueba más importante del proyecto en
una que no distingue una implementación correcta de una con un error del 1,5 %.

---

## D-02 — Cómo invertir la ecuación de Merton

**Decisión**: **Newton-Raphson salvaguardado y vectorizado** sobre todos los
días de la ventana a la vez, con tres propiedades que lo hacen seguro:

1. **Monotonía**: `∂E/∂V = N(d₁) > 0`, así que `E(V)` es estrictamente creciente
   y la raíz es única.
2. **Derivada conocida en forma cerrada**: `N(d₁)` es exactamente la delta de
   Black-Scholes, así que Newton no necesita derivada numérica.
3. **Intervalo cerrado garantizado**: como `N(d₁) ≤ 1` y `N(d₂) ≥ 0`, resulta
   `E ≤ V`; y como el patrimonio es una opción de compra sobre los activos,
   `E ≥ V − D·e^{−rT}`. Por tanto

   ```
   V ∈ [ E , E + D·e^{−rT} ]
   ```

   un intervalo de anchura `D·e^{−rT}` que **siempre** contiene la solución.

El algoritmo mantiene ese intervalo y lo va estrechando: en cada paso prueba
Newton, y si el candidato se sale del intervalo o no reduce el residuo, aplica un
paso de bisección en su lugar. Converge siempre y en la práctica en ~5 pasos.

**Por qué no Newton puro**: `N(d₁)` se anula por desbordamiento cuando `V` queda
muy por debajo de la deuda, y Newton puro dividiría por cero **justo en las
empresas en estrés**, que son las que el proyecto quiere medir. El fallo
aparecería en NCLH o VFC y no en Walmart.

**Por qué no solo bisección**: necesita ~50 pasos por elemento para precisión de
máquina frente a los ~5 de Newton. Con 9,4 millones de inversiones, la diferencia
decide SC-009.

**Por qué no `scipy.optimize.brentq`**: es escalar. Son 9,4 millones de
llamadas, a ~50 µs cada una, del orden de **8 minutos solo en el buscador de
raíces**, sin contar la iteración exterior. Incumple SC-009.

**Tolerancia**: `1e-10` relativa sobre el residuo `|E(V) − E_obs| / E_obs`,
deliberadamente dos órdenes más estricta que el `1e-4` de la iteración exterior,
para que la verificación por sustitución de FR-007 mida el modelo y no el
solucionador.

---

## D-03 — Cadencia de re-estimación y su coste

**Decisión**: re-estimar `σ_V` **cada día** sobre la ventana móvil que termina
ese día (FR-024).

**Coste medido sobre el diseño**: 30 empresas × 1.253 días de estudio = 37.590
ejecuciones de la iteración de Vassalou-Xing. Cada una son ~8 iteraciones
exteriores × ~5 pasos de Newton × ~8 operaciones de numpy sobre vectores de 252
elementos ≈ 320 operaciones vectoriales. Total ≈ 12 millones de operaciones de
numpy sobre vectores pequeños, del orden de **20-40 segundos**. Holgado frente
a los 5 minutos de SC-009.

**Alternativa descartada — cadencia mensual**, que es lo que hace Vassalou &
Xing (2004). Reduce el coste 21 veces, pero la serie de `σ_V` pasaría a tener
escalones mensuales y la fase 3 compararía contra fechas de rating con una
resolución peor que la del fenómeno que quiere detectar.

**Alternativa descartada — arranque en caliente** (usar el `σ_V` del día
anterior como semilla, aprovechando que dos ventanas consecutivas comparten 251
de 252 días). Reduciría las iteraciones exteriores de ~8 a ~2. **Se descarta por
el principio II**: la constitución fija el punto de partida de la iteración,
`σ_V⁰ = σ_E · E/(E+D)`, y cambiarlo sería improvisar sobre el método. El coste
medido no justifica la desviación.

---

## D-04 — Ventana de estimación y extensión del panel

**Decisión**: ventana de **252 días de cotización**, cerrada por la derecha e
**incluyendo** el día estimado: `[t−251, t]` en días de cotización, lo que da 252
observaciones de precio y **251 log-retornos**... y aquí hay una elección que
conviene dejar explícita.

Para tener **252 log-retornos** terminados en `t` hacen falta **253 precios**.
Se adopta esa convención: la ventana son 252 retornos, el último de los cuales
es `ln(P_t / P_{t−1})`. Es la lectura natural de «un año de retornos diarios» y
la que hace que `σ_E` tenga exactamente 252 observaciones.

**Extensión necesaria**: el primer día del estudio es **2021-11-26** (el 25 fue
Acción de Gracias y el mercado estuvo cerrado). Hacen falta 252 días de
cotización anteriores a esa fecha.

**Decisión**: `VENTANA_INICIO_CALCULO = date(2020, 11, 1)`. Entre 2020-11-02 y
2021-11-25 hay ~268 días de cotización, es decir **~16 días de margen** sobre
los 252 exigidos. El margen es deliberado: cubre discrepancias de calendario
entre tickers sin tener que contar días hábiles en el código.

**Salvaguarda obligatoria**: en lugar de confiar en el margen, el módulo
**verifica** que el primer día del estudio dispone de 252 retornos previos y
falla de forma ruidosa si no. Es el mismo patrón que la fase 1 usó para la
cobertura: no suponer, comprobar.

**Qué hay que volver a descargar** (corrección respecto de lo supuesto al cerrar
la especificación):

| Fuente | ¿Hay que descargar? | Evidencia |
|---|---|---|
| FRED `DGS1` | **No** | `data/crudo/tasas/tasa.csv` cubre 1962-01-02 → 2026-11-25. Solo cambia por dónde se recorta |
| SEC XBRL | **No** | `data/procesado/hechos_contables.parquet` tiene `filed` desde 2009-05-07 |
| Precios (yfinance) | **Sí** | `data/procesado/precios.parquet` solo cubre 2021-11-26 → 2026-11-23 |

Esto elimina el bloqueo que se había atribuido a FRED. La extensión se ejecuta
sin intervención del usuario.

---

## D-05 — Anualización

**Decisión**: `DIAS_COTIZACION_ANIO = 252`. La volatilidad diaria se anualiza
multiplicando por `√252` y la media diaria de log-retornos por `252`.

Es coherente con el tamaño de la ventana (252 retornos = un año) y con el
supuesto declarado en la especificación de anualizar con días de cotización y no
con días naturales. Usar 365 mezclaría una desviación típica medida sobre días de
mercado con un calendario que incluye días en que el precio no se mueve porque no
cotiza, y sobreestimaría la volatilidad en un ~20 %.

---

## D-06 — Huecos en la serie de precios (FR-018)

**Hallazgo**: el panel actual tiene **1.253 días por ticker para los 30
tickers**, exactamente el mismo número, lo que significa que **todos comparten el
mismo calendario y no hay ningún hueco interno**. FR-018 es, hoy, una red de
seguridad y no un camino de ejecución habitual.

**Decisión**: tratarlo igualmente, porque la extensión hacia 2020 podría
introducir diferencias de calendario, y hacerlo con el propio supuesto del
modelo en lugar de con una regla ad hoc. Bajo lognormalidad, un log-retorno que
abarca `Δ` días de cotización tiene varianza `Δσ²` y media `Δμ`. Por tanto:

- para la **volatilidad**, cada retorno entra normalizado como `r / √Δ`;
- para la **media**, normalizado como `r / Δ`.

Son dos normalizaciones distintas porque son dos momentos distintos, y cada una
es el estimador correcto del suyo. El diagnóstico registra cuántos retornos con
`Δ > 1` contenía cada ventana, de modo que si algún día deja de ser una red de
seguridad se vea en los datos y no por sorpresa.

**Alternativa descartada**: excluir los retornos con `Δ > 1`. Se descarta porque
tira información y porque, en una serie con muchos huecos, el estimador
resultante tendría menos observaciones de las que declara.

---

## D-07 — Criterio de convergencia y tope de iteraciones

**Decisión**:

- Criterio: `|σ_V^(k+1) − σ_V^(k)| < 1e-4` en términos **absolutos**, tal como
  fija la constitución. `σ_V` es un número del orden de 0,2 a 1,0, así que
  `1e-4` absoluto equivale a ~0,05 % relativo: suficientemente fino.
- Tope: **50 iteraciones**. Con una tolerancia de `1e-4` y convergencia típica en
  ~8 iteraciones, 50 da un factor 6 de margen sin que una empresa patológica
  bloquee la ejecución.
- Al agotarse el tope, el día **no publica fila** y se registra con las
  iteraciones gastadas y la variación final alcanzada (FR-010). No se publica la
  última aproximación.

---

## D-08 — Volatilidad de activos nula o degenerada (FR-012)

**Decisión**: `UMBRAL_VOLATILIDAD_MINIMA = 1e-6` anualizado. Por debajo de ese
valor el día no publica fila y se registra con motivo
`volatilidad_activos_nula`.

**Razón del valor**: una volatilidad anualizada de `1e-6` describe unos activos
que se mueven una millonésima al año. No es una empresa estable, es una
estimación que no se sostiene: con `σ_V = 1e-6` la distancia al default sale del
orden de `2·10⁵` desviaciones típicas, un número sin contenido económico. El
umbral está muy por encima del epsilon de la coma flotante (`2.2e-16`), como pide
el supuesto de precisión de la especificación.

**Caso relacionado**: si `σ_E` es nula —una acción que no se movió en toda la
ventana— entonces `σ_V⁰ = 0` y la iteración arranca degenerada. Se rechaza antes
de iterar, con motivo `volatilidad_patrimonio_nula`, para no gastar 50
iteraciones en un caso imposible.

---

## D-09 — La probabilidad de default y su precisión

**Hallazgo**: `N(−DD)` en coma flotante de doble precisión no se desborda a cero
hasta `DD ≈ 38`. Para el rango de apalancamientos medido sobre el panel —desde
**EL** con `D/E` mediano de `0.018` hasta **UAL** con `0.968`— la distancia al
default se queda en el orden de 2 a 20, de modo que la probabilidad resultante,
aunque sea del orden de `1e-60`, **sigue siendo representable y estrictamente
positiva**. El ordenamiento se conserva.

Apalancamiento mediano `D/E` de los extremos, medido sobre el panel actual
(advertencia: afectado por el defecto de D-14 en EL, FDX, DG y MCD):

| Menor apalancamiento | | Mayor apalancamiento | |
|---|---|---|---|
| EL | 0.018 | UAL | 0.968 |
| FDX | 0.019 | NCLH | 0.869 |
| NKE | 0.034 | WHR | 0.654 |
| WMT | 0.041 | BAX | 0.393 |

**Decisión**: `DD` es la medida ordinal de referencia y `PD` se publica como
derivada. **No se añade** una columna con el logaritmo de la probabilidad.

**Por qué no**: se consideró publicar `log(PD)` mediante `norm.logcdf(−DD)`, que
nunca se satura. Se descarta porque el problema que resolvería no se da en este
universo, y la constitución es explícita: «a igualdad de resultado, se prefiere
la solución más simple». En su lugar, una prueba afirma que `PD > 0` y que es
estrictamente decreciente en `DD` en todo el rango observado. Si alguna vez
apareciera un cero, la prueba lo detecta y entonces la columna tendrá
justificación.

---

## D-10 — Punto de partida de la iteración

**Decisión**: `σ_V⁰ = σ_E(t) · E(t) / (E(t) + D(t))`, con `E` y `D` tomados
**del día que se está estimando**, que es el último de la ventana.

La constitución fija la fórmula pero no de qué día salen `E` y `D`. Se elige el
día estimado porque es el que define el apalancamiento vigente en `t`, que es lo
que la aproximación pretende capturar. La alternativa —promediar `E/(E+D)` sobre
la ventana— daría un arranque algo más estable pero mezclaría el apalancamiento
de hace un año con el actual, que es precisamente la variación que el proyecto
quiere medir.

Al ser solo el punto de partida de un proceso que converge a un punto fijo, la
elección afecta al número de iteraciones y no al resultado, dentro de la
tolerancia.

---

## D-11 — Reorganizaciones societarias (FR-026)

**Decisión**: archivo `datos_entrada/reorganizaciones.csv`, versionado, con el
mismo tratamiento de fuentes que `ratings.csv` del principio III: columnas
`ticker, fecha, tipo, descripcion, fuente_nivel, fuente_url, fecha_consulta`.

**Caso conocido en el calentamiento**: **BBWI**. L Brands se escindió en agosto
de 2021 en Bath & Body Works y Victoria's Secret, conservando el BBWI el
registro original. Los precios anteriores a esa fecha corresponden al perímetro
que incluía Victoria's Secret, de modo que la ventana del primer día del estudio
mezcla dos empresas distintas. No tiene arreglo con datos: se declara.

**Hallazgo que FR-026 no cubre y conviene corregir**: una escisión **dentro** de
la ventana del estudio contamina la volatilidad móvil durante los 252 días
siguientes, exactamente igual que una en el calentamiento. El caso claro de este
universo es **MMM**, que escindió Solventum en abril de 2024, en plena ventana. Y
en MMM importa el doble, porque es una de las seis empresas del grupo de estrés:
su serie de distancia al default durante el año posterior a la escisión mezcla
la volatilidad de dos perímetros, y es justo el periodo en que se quiere leer su
deterioro crediticio.

**Propuesta al usuario (no implementada sin consulta)**: generalizar FR-026 para
que el diagnóstico marque **cualquier día cuya ventana contenga una
reorganización declarada**, sea del calentamiento o del estudio, en lugar de
solo las del calentamiento. El coste es nulo —el mismo archivo y una
comparación de fechas— y evita leer como señal de crédito lo que es un cambio de
perímetro.

El inventario completo de reorganizaciones de las 30 empresas entre 2020-11 y
2026-11 queda como tarea con verificación contra la SEC, no como suposición.

---

## D-12 — Extensión del panel sin romper la fase 1

**Decisión**: tres cambios mínimos y una invariante.

1. `src/config.py`: nueva constante `VENTANA_INICIO_CALCULO = date(2020, 11, 1)`.
   `VENTANA_INICIO` y `VENTANA_FIN` **no se tocan**: siguen definiendo la ventana
   del estudio.
2. `src/panel.py`: el panel se construye desde `VENTANA_INICIO_CALCULO` y gana
   una columna booleana `en_ventana_estudio`, verdadera cuando
   `fecha >= VENTANA_INICIO`.
3. `src/cobertura.py`: la cobertura se calcula **solo** sobre las filas con
   `en_ventana_estudio` verdadero.

**Invariante que lo hace seguro**: el informe de cobertura y el veredicto de
aptitud de las 30 empresas **deben salir idénticos** a los de la fase 1 cerrada.
Es una prueba de regresión concreta y comprobable, no una esperanza: si cambia un
solo número, el cambio ha tocado algo que no debía.

La invariante del principio I que `panel.py` ya valida internamente
(`filed <= fecha` en toda fila) sigue aplicándose a las filas de calentamiento,
que por ser anteriores son las más expuestas a quedarse sin hecho vigente.

`data/manifiesto.json` registra además `VENTANA_INICIO_CALCULO`, para que quede
trazable con qué alcance se generó cada panel.

---

## D-13 — Estrategia de recorrido y memoria

**Decisión**: bucle en Python sobre `(empresa, día)` con todo el trabajo interior
vectorizado sobre la ventana.

Por empresa se construyen una vez los vectores de `E`, `D`, `r` y
`cierre_ajustado` de longitud ~1.521 (1.253 del estudio más ~268 de
calentamiento) y se recorren los 1.253 días del estudio tomando rebanadas de
252. Son 37.590 iteraciones de Python, un número modesto; lo caro vive dentro y
está vectorizado.

**Alternativa descartada**: vectorizar también sobre la rejilla completa
`(día × desplazamiento en la ventana)` de 1.253 × 252 elementos. Son ~76 MB por
array y varios arrays simultáneos, y el código resultante es considerablemente
más difícil de leer y de probar. Se descarta porque el bucle simple ya cumple
SC-009 con un orden de magnitud de margen, y el principio V pide legibilidad.

**Memoria**: irrelevante a esta escala. El panel extendido ocupa ~0,9 MB en
parquet y la salida unas 45.000 filas.

---

## D-14 — Defecto bloqueante encontrado en los datos de la fase 1

**Este hallazgo no es una decisión de diseño de la fase 2: es un defecto de la
fase 1 que invalidaría sus resultados.** Se documenta aquí porque se encontró al
preparar este plan y porque condiciona el orden de trabajo.

### Qué se encontró

Al calcular el apalancamiento mediano por empresa para elegir los ejemplos de
D-09, dos valores resultaron implausibles: **FDX con `D/E` de 0,019** y **EL con
0,018**. FedEx tiene ~23 000 M$ de deuda a largo plazo y ~73 000 M$ de
capitalización: su apalancamiento no puede ser del 1,9 %.

La causa: el panel usaba, durante casi todo el periodo, **el hecho contable de
2010** para la deuda a largo plazo de FedEx, y el **de 2012** para la de Estée
Lauder. No era un valor ausente, era un valor **congelado**.

Midiendo día a día la antigüedad del hecho vigente (`fecha − end`) sobre las 30
empresas y los dos conceptos de deuda, **30 de 60 series** superan los 200 días
en algún momento del periodo. Doce lo hacen de forma grave:

| Empresa | Concepto | Antigüedad máxima |
|---|---|---|
| FDX | `deuda_largo` | **5 983 días** |
| EL | `deuda_largo` | **5 350 días** |
| FDX | `deuda_corto` | 2 330 días |
| MDT | `deuda_largo` | 2 124 días |
| CVX | `deuda_largo` | 1 788 días |
| DE | `deuda_largo` | 1 667 días |
| MCD | `deuda_corto` | 1 515 días |
| DG | `deuda_largo` y `deuda_corto` | 1 512 días |
| BBWI | `deuda_corto` | 1 123 días |
| KO | `deuda_largo` y `deuda_corto` | 969 días |
| LOW | `deuda_corto` | 754 días |
| EXPE | `deuda_corto` | 586 días |

El grupo de ~400-430 días es **normal**: son empresas que solo publican ese dato
en el 10-K anual. El de ~130-150 días es el patrón trimestral sano.

### Por qué no lo detectó nada

Tres defensas fallaron a la vez, y conviene nombrarlas porque cada una enseña
algo distinto:

1. **La métrica de selección de cadena mide alcance, no densidad.**
   `sec._dias_cubiertos` calcula
   `min(VENTANA_FIN, max(end) + 400d) − max(VENTANA_INICIO, min(filed))`. Con un
   hecho en 2009 y otro en 2026, puntúa la ventana entera **aunque haya un hueco
   de quince años en medio**. FedEx tenía exactamente esa forma.
2. **La cobertura cuenta valores presentes, no valores frescos.**
   `valor_vigente` siempre devuelve algo si existe algún hecho anterior, así que
   la cobertura salía del 100 % con un dato de 2010.
3. **No existía ninguna medida de antigüedad.** Es la comprobación que faltaba:
   la que distingue «no hay dato» de «el dato está congelado».

**Precisión importante**: esto **no es una violación del principio I**. El valor
de 2010 estaba publicado antes de la fecha en que se usa, así que no hay fuga de
información futura. Es un defecto de **vigencia**, no de look-ahead. Confundir
los dos llevaría a buscar el error en el sitio equivocado.

Sí toca el **principio IV**, que prohíbe que una fuente que «devuelve datos
incompletos» se sustituya «en silencio por datos sintéticos, parciales o
cacheados sin que quede registrado». Una cifra de hace dieciséis años presentada
como vigente es exactamente eso.

### Que el arreglo es viable: comprobado contra la SEC

Se consultaron 42 combinaciones de empresa y etiqueta en `data.sec.gov` para las
seis empresas más afectadas:

| Empresa | Etiqueta alternativa | Periodos en ventana | Hueco máximo |
|---|---|---|---|
| FDX | `LongTermDebtAndCapitalLeaseObligations` | 23 | 122 d |
| EL | `LongTermDebtAndCapitalLeaseObligations` | 23 | 92 d |
| CVX | `ShortTermBorrowings` (corto) | 23 | 92 d |
| CVX | `LongTermDebtAndCapitalLeaseObligations` (largo) | 5 | 366 d (anual) |
| DE | `DebtCurrent` (corto) | 23 | 98 d |

**Para FDX y EL la cadena correcta ya está en `config.ETIQUETAS`** como
candidata número 3. No falta ninguna etiqueta: falla la métrica que elige entre
las que hay. Eso es tranquilizador, porque significa que el arreglo es pequeño
donde más duele.

### Pero hay un caso que la métrica sola no resuelve

Tres empresas no tienen **ninguna** etiqueta que cubra la ventana completa:

- **KO** usa `LongTermDebtNoncurrent` desde 2021-04 hasta 2024-03 y luego deja
  de usarla; `LongTermDebtAndCapitalLeaseObligations` solo arranca en 2023-12.
  Cambió de etiqueta a mitad del periodo.
- **MDT** y **DE** devuelven cero periodos en todas las etiquetas probadas para
  la deuda a largo plazo, lo que significa que reportan bajo etiquetas que la
  cadena actual no contempla.

**Diagnóstico de diseño**: el código elige **una cadena por empresa para todo el
periodo**. Los datos exigen elegirla **por periodo**. Ningún ajuste de la métrica
arregla a KO, porque no existe la cadena única que la métrica debería encontrar.

Esto explica, retrospectivamente, por qué la métrica necesitó tres intentos
durante la fase 1: estaba intentando resolver un problema que una cadena de
respaldo por periodo disuelve.

### Arreglo propuesto (cuatro partes, no implementado sin autorización)

1. **Respaldo por periodo**: para cada `end`, usar la primera cadena de la lista
   de prioridad que tenga un hecho para ese periodo, en lugar de fijar una cadena
   para toda la empresa.
2. **Medida de antigüedad en la cobertura**: columna nueva
   `antiguedad_maxima_deuda` por empresa, y umbral de aptitud. Es la defensa que
   faltaba.
3. **Aviso de cambio de etiqueta con salto**: cuando dos periodos consecutivos
   usan etiquetas distintas **y** el valor salta más de un umbral, registrarlo.
   Mezclar `LongTermDebtNoncurrent` con
   `LongTermDebtAndCapitalLeaseObligations` introduce los arrendamientos
   financieros, y ese salto parecería un evento de deuda sin serlo. Es el mismo
   patrón que `splits.saltos_sospechosos` ya aplica a las acciones.
4. **Enumerar las etiquetas reales de MDT y DE** con `companyfacts` y ampliar
   `config.ETIQUETAS` con lo que de verdad usan.

### Consecuencia para el orden de trabajo

La matemática de la fase 2 —`formulas.py`, `volatilidad.py`, `iteracion.py`— se
puede construir y validar **hoy**, porque su validación es el caso de referencia
de la constitución y no depende del panel. Lo que no se puede es creerse los
números de aplicarla al panel actual.

El arreglo de datos es trabajo de la fase 1, va en su propia rama y con su propio
pull request, y la constitución exige confirmación explícita para tocar una fase
ya cerrada.

---

## Resumen de constantes nuevas en `src/config.py`

| Constante | Valor | Requisito |
|---|---|---|
| `VENTANA_INICIO_CALCULO` | `date(2020, 11, 1)` | FR-025 |
| `HORIZONTE_ANIOS` | `1.0` | Constitución (T = 1) |
| `DIAS_COTIZACION_ANIO` | `252` | D-05 |
| `VENTANA_VOLATILIDAD` | `252` | FR-011 |
| `TOLERANCIA_SIGMA` | `1e-4` | Constitución |
| `TOLERANCIA_INVERSION` | `1e-10` | D-02 |
| `ITERACIONES_MAXIMAS_SIGMA` | `50` | D-07 |
| `UMBRAL_VOLATILIDAD_MINIMA` | `1e-6` | D-08, FR-012 |
| `FRACCION_MAXIMA_NO_CONVERGIDA` | `0.05` | FR-023 |
| `ARCHIVO_DD_DIARIO` | `"dd_diario.parquet"` | Contrato de datos |
| `ARCHIVO_DESCARTES_MERTON` | `"descartes_merton.csv"` | Contrato de datos |
| `ARCHIVO_DIAGNOSTICO_MERTON` | `"diagnostico_merton.csv"` | Contrato de datos |
| `ARCHIVO_REORGANIZACIONES` | `"reorganizaciones.csv"` | FR-026 |

## Cuestiones abiertas para el usuario

La primera es bloqueante. Las otras tres no impiden empezar, pero cambian el
resultado y no se resuelven sin consulta.

1. **BLOQUEANTE — Autorizar el arreglo de la obsolescencia de la deuda** (D-14).
   Modifica `src/sec.py`, `src/cobertura.py` y `src/config.py`, que son de una
   fase ya cerrada, y la constitución exige confirmación explícita para tocarla.
   Sin este arreglo, los números de la fase 2 sobre datos reales no son
   creíbles.
2. **Reformular SC-001** para que la tolerancia se mida contra el valor analítico
   exacto `1.0157177565710487` y no contra el `1.0` redondeado (D-01). Tal como
   está redactado, el criterio no se puede cumplir.
3. **Generalizar FR-026** a las reorganizaciones de toda la ventana, no solo del
   calentamiento, por el caso MMM/Solventum de abril de 2024 (D-11).
4. **Confirmar que el arreglo y la extensión** van juntos en una sola rama de la
   fase 1, por tocar los mismos archivos y obligar a una sola re-descarga.
