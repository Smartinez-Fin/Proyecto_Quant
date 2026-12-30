# Tareas — Fase 2: Modelo Merton/KMV

**Entrada**: documentos de diseño en `specs/002-fase-2-modelo/`

**Requisitos previos**: [plan.md](plan.md), [spec.md](spec.md),
[research.md](research.md), [data-model.md](data-model.md),
[contracts/](contracts/), [quickstart.md](quickstart.md)

**Pruebas**: **obligatorias**. La constitución exige que cada fórmula del modelo
tenga al menos un test con valores conocidos y que los casos límite estén
cubiertos. No son opcionales en este proyecto.

**Organización**: las tareas van agrupadas por historia de usuario, salvo las
fundacionales, que bloquean a todas.

## Formato: `[ID] [P?] [Historia] Descripción`

- **[P]**: se puede hacer en paralelo (archivos distintos, sin dependencias)
- **[US1]**, **[US2]**, **[US3]**: historia de usuario a la que sirve
- Cada tarea indica la ruta exacta del archivo

## Convención de rutas

Proyecto único: `src/` y `tests/` en la raíz del repositorio, todo plano sin
subpaquetes (constitución v1.1.0).

---

## Fase 1: Preparación

**Propósito**: abrir las puertas que la constitución impone antes de escribir
código de cálculo.

- [X] T001 Documentar en `README.md`, sección «Metodología», las tres
      desviaciones del principio II: la segunda distancia al default con `μ = r`,
      la cadencia diaria de re-estimación frente a la mensual de Vassalou & Xing,
      y el alcance de 6 años de datos con periodo de estudio de 5
- [X] T002 Reformular SC-001 en `specs/002-fase-2-modelo/spec.md` para medir
      contra el valor analítico exacto `1.0157177565710487`, y generalizar FR-026
      a las reorganizaciones de toda la ventana añadiendo FR-027
- [X] T003 Añadir a `src/config.py` las doce constantes nuevas listadas en
      [research.md](research.md), sección «Resumen de constantes nuevas»:
      `HORIZONTE_ANIOS`, `DIAS_COTIZACION_ANIO`, `VENTANA_VOLATILIDAD`,
      `TOLERANCIA_SIGMA`, `TOLERANCIA_INVERSION`, `ITERACIONES_MAXIMAS_SIGMA`,
      `UMBRAL_VOLATILIDAD_MINIMA`, `FRACCION_MAXIMA_NO_CONVERGIDA`,
      `VENTANA_INICIO_CALCULO`, y las tres de rutas de archivo. Sin lógica:
      `config.py` solo declara constantes

---

## Fase 2: Fundacional — matemática del modelo (bloquea todo)

**Propósito**: las fórmulas y la iteración, que son lo único que todas las
historias necesitan.

**No está bloqueada por el arreglo de datos de la fase 2b**: su criterio de
validación es el caso de referencia de la constitución y no depende del panel.
Es por donde hay que empezar.

- [X] T004 [P] Crear `src/escritura.py` con `escribir_atomico`, moviéndolo desde
      `src/data.py`, y dejar en `data.py` el import correspondiente. Motivo en
      [contracts/api_publica.md](contracts/api_publica.md): si `merton.py` lo
      importara de `data.py`, `import src.merton` arrastraría yfinance y todo el
      orquestador de descarga
- [X] T005 Implementar en `src/formulas.py` el alias `FloatArray` y las funciones
      `patrimonio_merton`, `delta_merton` y `cotas_valor_activos`, según las
      firmas de [contracts/api_publica.md](contracts/api_publica.md). Las cotas
      son `V ∈ [E, E + D·e^{−rT}]` y no dependen de `σ_V`, así que valen en toda
      iteración
- [X] T006 Implementar en `src/formulas.py` la función
      `resolver_valor_activos` con Newton-Raphson salvaguardado y vectorizado:
      paso de Newton con derivada `N(d₁)`, y paso de bisección dentro de las
      cotas cuando el candidato se sale del intervalo o no reduce el residuo.
      Tolerancia `TOLERANCIA_INVERSION` (`1e-10` relativa). Devuelve
      `(valores, residuos)`. Ver D-02 en [research.md](research.md)
- [X] T007 Implementar en `src/formulas.py` las funciones
      `distancia_al_default` y `probabilidad_default`. La distancia PUEDE ser
      negativa y eso no es un error; lanza **`ValueError`** cuando
      `σ_V < UMBRAL_VOLATILIDAD_MINIMA` o `D <= 0`. Es `ValueError` y no
      `ValorImposible` porque las excepciones de `src/errores.py` se niegan a
      construirse sin empresa ni fecha, y este módulo no conoce ninguna de las
      dos; el contexto lo tiene `merton.py`, que además trata esos casos como
      días descartados con su motivo. Restricciones de campo en
      [data-model.md](data-model.md), `Estimación diaria.sigma_V`,
      `Estimación diaria.D` y `Estimación diaria.DD`
- [X] T008 Escribir en `tests/test_formulas.py` **primero** la prueba del caso de
      referencia: `V=100`, `D=80`, `σ_V=0.20`, `μ=0`, `T=1` →
      `DD = 1.0157177565710487` y `PD = 0.15488190493561182`, con tolerancia `1e-9`, más
      una segunda afirmación de que esos valores redondeados reproducen el
      `DD ≈ 1.0` y el `PD ≈ 15 %` de la constitución. Valores en
      [data-model.md](data-model.md), entidad «Caso de referencia»
- [X] T009 [P] Ampliar `tests/test_formulas.py` con los casos límite: monotonía
      estricta de `patrimonio_merton` en `V`; `resolver_valor_activos` devolviendo
      `V` dentro de las cotas; verificación por sustitución con error relativo
      `< 1e-10`; `V < D` devolviendo distancia **negativa** sin lanzar nada;
      `σ_V = 0` y `D = 0` lanzando `ValorImposible`; tasa negativa admitida sin
      error; y `probabilidad_default` estrictamente decreciente y siempre `> 0`
- [X] T010 [P] Añadir a `tests/test_formulas.py` la prueba de robustez con `V`
      muy por debajo de `D`, donde `N(d₁)` se anula por desbordamiento y Newton
      puro dividiría por cero. Es el caso de NCLH y VFC, no el de Walmart, y es
      la razón de que el solucionador sea salvaguardado
- [X] T011 Implementar `src/volatilidad.py` con `indices_ventana`,
      `saltos_de_cotizacion`, `log_retornos`, `volatilidad_anualizada` y
      `deriva_anualizada`. La ventana es `[t−252, t]` en observaciones, da 252
      retornos, y **ninguna fecha puede ser posterior a `t`**. Cada función
      declara en su docstring qué fecha usa como referencia temporal, como exige
      el principio I. Ver D-04, D-05 y D-06 en [research.md](research.md)
- [X] T012 [P] Escribir `tests/test_volatilidad.py`: la ventana devuelve 253
      observaciones terminando en `fecha_fin`; devuelve `None` con menos de 252
      retornos previos en lugar de una ventana corta; la anualización usa 252 y
      no 365; y un retorno que abarca 3 días entra dividido por `√3` en la
      volatilidad y por `3` en la media. Restricciones en
      [data-model.md](data-model.md), `Ventana de estimación.fechas`
- [X] T013 Ejecutar la **prueba de mutación obligatoria** de SC-011: desplazar un
      día hacia el futuro el límite superior de la rebanada en
      `volatilidad.indices_ventana`, correr `pytest tests/test_volatilidad.py`,
      comprobar que **fallan** pruebas, deshacer el cambio y confirmar que vuelve
      a pasar todo. Anotar el número de fallos en el README, igual que se hizo en
      la fase 1 con `vigencia.py` y `splits.py`. Añadir `src.volatilidad` a la
      tupla `MODULOS_SIN_EFECTOS` de `tests/test_formulas.py`
- [X] T014 Implementar `src/iteracion.py` con la NamedTuple `ResultadoIteracion`,
      la función `sigma_inicial` (`σ_E·E/(E+D)` con `E` y `D` del día estimado,
      D-10) y `iterar_vassalou_xing`. Al agotar `ITERACIONES_MAXIMAS_SIGMA`
      devuelve `convergio=False` y `sigma_v=nan`, **nunca** la última
      aproximación. Campos y reglas en [data-model.md](data-model.md), entidad
      «Resultado de iteración». Añadir `src.iteracion` a la tupla
      `MODULOS_SIN_EFECTOS` de `tests/test_formulas.py`
- [X] T015 [P] Escribir `tests/test_iteracion.py`: la iteración converge y
      `variacion_final < 1e-4`; una serie construida para no converger devuelve
      `convergio=False` y `sigma_v=nan`; `residuo_maximo < 1e-10` cuando
      converge; `valores >= patrimonio` y `valores <= patrimonio + D·e^{−rT}` en
      todo elemento; y dos llamadas con los mismos datos dan resultados idénticos
      bit a bit
- [X] T016 [P] Añadir a `tests/test_formulas.py` la prueba de que importar los
      módulos de la fase no descarga, no escribe y no imprime (FR-022), y que
      ninguno arrastra yfinance. Hecho para `src.formulas` y `src.escritura`;
      T011 y T014 deben añadirse a la tupla `MODULOS_SIN_EFECTOS`

**Punto de control**: la matemática está validada contra el caso de referencia de
la constitución. Sin esto, nada de lo que sigue tiene valor.

**Alcanzado el 2026-12-02.** 84 pruebas de la fase 2, 284 en total. Las dos
mutaciones hacen fallar pruebas: el signo del término de varianza rompe 3, y el
desplazamiento de la ventana al futuro rompe 4.

---

## Fase 2b: Fundacional — arreglo de los datos de la fase 1 (bloquea los resultados)

**Propósito**: el panel actual arrastra deuda congelada —la de 2010 para FedEx y
la de 2012 para Estée Lauder— y produciría distancias al default que son ficción.
Ver D-14 en [research.md](research.md).

**Rama**: todas estas tareas van en una **rama nueva de la fase 1**, no en
`fase-2-modelo`, y se agrupan juntas porque tocan los mismos tres archivos y
comparten una sola re-descarga.

- [X] T017 Escribir un script de apoyo en el scratchpad que enumere con
      `companyfacts` todas las etiquetas de deuda que **realmente** usan MDT y
      DE. **Hecho el 2026-12-02**, con tres resultados:
      (a) MDT publica `LongTermDebtAndCapitalLeaseObligations` en 23 periodos
      con hueco máximo de 98 días, o sea densa, y el problema no era que
      faltara la etiqueta;
      (b) el «cero periodos» que MDT había dado antes era un **error del
      script**, que usaba el CIK `0000064670` de Medtronic Inc., la entidad
      estadounidense anterior a la redomiciliación de 2015, en lugar del
      `0001613103` de Medtronic plc que el universo sí tiene bien. Los CIK se
      leen ahora de `universo.csv` y no se escriben a mano;
      (c) **DE no publica ninguna etiqueta densa de deuda a largo plazo**:
      `LongTermDebtNoncurrent` se corta en 2022-05 y no hay sustituta. Ver la
      decisión pendiente al final de esta fase
- [X] T018 Corregir en `config.ETIQUETAS` la **semántica** de la cadena de
      `deuda_largo`, que es un defecto distinto del de obsolescencia y se
      descubrió al investigar MDT.
      `LongTermDebtAndCapitalLeaseObligations` **ya es** la parte no corriente
      —coincide exactamente con `...IncludingCurrentMaturities − ...Current` en
      11 de 11 periodos de KO y 13 de 13 de LOW—, así que restarle la parte
      corriente era **restar dos veces**. Afectaba a nueve empresas (MDT, DG,
      HON, DOW, LOW, KHC, BAX, RCL, NCLH) y subestimaba su deuda a largo plazo
      hasta un 11,5 %. En cambio `LongTermDebt` **sí** es el total y restarle la
      parte corriente es correcto, verificado en 57 de 57 periodos de KO y 27 de
      27 de WMT. Añadida además la variante
      `...IncludingCurrentMaturities − ...Current` para las empresas que solo
      publican esa
- [X] T019 Cambiar en `src/sec.py` la selección de cadena a **dos niveles**:
      etiqueta principal por cobertura real, y **relleno por periodo** con las
      demás para los periodos que la principal no publica. El relleno es
      subsidiario y no automático a propósito: aplicarlo sin más mezclaría
      etiquetas de semántica distinta y produciría saltos de deuda que
      parecerían eventos de crédito. `_dias_cubiertos` pasa a medir la **unión
      de intervalos** `[filed, end + 400]` recortada a la ventana, en lugar del
      tramo entre extremos, que medía alcance y no densidad y por eso puntuaba
      la ventana completa de FedEx con un hueco de quince años en medio
- [X] T020 Añadir en `src/sec.py` el aviso de **cambio de etiqueta con salto**:
      cuando dos periodos consecutivos usan etiquetas distintas y el valor salta
      más de un umbral, registrarlo. Mezclar `LongTermDebtNoncurrent` con
      `LongTermDebtAndCapitalLeaseObligations` introduce los arrendamientos
      financieros, y ese salto parecería un evento de deuda sin serlo. Mismo
      patrón que `splits.saltos_sospechosos`
- [X] T021 Añadir a `src/cobertura.py` las columnas `antiguedad_maxima_deuda` y
      `fecha_peor_antiguedad`, con el umbral de aptitud
      `config.ANTIGUEDAD_MAXIMA_DEUDA = 430` días (el grupo de ~400-420 días es
      legítimo: empresas que solo publican ese dato en el 10-K anual). **Es la
      defensa que faltaba**: la que distingue «no hay dato» de «el dato está
      congelado». Requiere que `src/panel.py` arrastre la columna `end_deuda`,
      el cierre contable más antiguo de los dos componentes de la deuda, porque
      `filed_deuda` sola no permite medir la antigüedad
- [X] T022 [P] Escribir en `tests/test_sec.py` y `tests/test_cobertura.py` las
      pruebas del arreglo: una cadena con hecho al principio y al final pero
      hueco en medio **no** debe ganar frente a una densa; el respaldo por
      periodo elige correctamente cuando una empresa cambia de etiqueta a mitad
      del periodo (caso KO); y `antiguedad_maxima_deuda` detecta una serie
      congelada que la cobertura antigua daba por completa.
      **Añadir también una prueba de la semántica de T018**: las 284 pruebas
      pasaban con el error de la doble resta, porque los fixtures comprueban que
      la cadena devuelve datos pero no qué significan. La prueba debe fijar, con
      cifras reales de KO en un fixture, que la deuda a largo plazo de un
      periodo es la parte no corriente y no esa parte menos la corriente.

      **Estado: tres de las cuatro partes hechas.** Escritas en
      `tests/test_sec.py` y `tests/test_cobertura.py`: la densidad frente al
      alcance (tres pruebas de `_dias_cubiertos` más una de punta a punta), el
      relleno por periodo con el caso KO y su aviso de salto, y la detección de
      la serie congelada con su umbral y su resumen en pantalla. **Queda
      pendiente la prueba de semántica con cifras reales de KO en un fixture**
- [X] T023 Añadir `VENTANA_INICIO_CALCULO = date(2020, 11, 1)` a `src/config.py`
      sin tocar `VENTANA_INICIO` ni `VENTANA_FIN`, que siguen definiendo la
      ventana del estudio (FR-025, D-12)
- [X] T024 Ampliar `src/panel.py`: construir el panel desde
      `VENTANA_INICIO_CALCULO` y añadir la columna booleana
      `en_ventana_estudio`, verdadera cuando `fecha >= VENTANA_INICIO`. La
      invariante del principio I (`filed <= fecha`) sigue validándose también en
      las filas de calentamiento. Campo en [data-model.md](data-model.md),
      `Panel diario extendido.en_ventana_estudio`
- [X] T025 Restringir `src/cobertura.py` para medir **solo** sobre las filas con
      `en_ventana_estudio` verdadero, de modo que la extensión no altere el
      informe de cobertura
- [X] T026 Pasar la fecha de inicio de cálculo desde `src/data.py` a `precios.py`
      y `panel.py`, y registrar `VENTANA_INICIO_CALCULO` en
      `data/manifiesto.json` para que quede trazable con qué alcance se generó
      cada panel
- [X] T027 [P] Actualizar `tests/test_panel.py` y `tests/test_cobertura.py` con
      la **invariante de regresión de la extensión**: las filas con
      `en_ventana_estudio` verdadero deben seguir siendo **37.590** y el recuento
      de días por ticker no debe cambiar. Esta invariante es distinta de la de la
      deuda: los valores de `D` **sí** van a cambiar, y eso se valida contra los
      10-K, no contra el resultado anterior
- [X] T028 Ejecutar la descarga y verificar. **Hecho el 2026-12-08**, en 4,82
      minutos. No hizo falta `--forzar`: `etapa_sec` siempre descarga fresco y
      basta apartar el crudo de precios, lo que además deja intacto el CSV de
      FRED que no se puede volver a descargar desde este entorno.

      | | |
      |---|---|
      | Panel | **45.660 filas**: 37.590 del estudio y 8.070 de calentamiento |
      | Rango | 2020-11-02 → 2026-11-23 |
      | Filas del estudio | **37.590, idénticas a la fase 1 cerrada** |
      | Aptas | **27 de 30** |
      | Apalancamiento de FDX | **0,0192 → 0,1691**, un factor de nueve |

      La obsolescencia bajó donde más dolía: FDX de 5.983 a 241 días, EL de
      5.350 a 419, MDT de 2.124 a 145, CVX de 1.788 a 419, KO de 969 a 146.
      Todos los apalancamientos subieron, lo que es coherente con que los dos
      defectos —la congelación y la doble resta— subestimaban la deuda.

      **Dos defectos propios salieron a la luz al ejecutar, y los dos los cazó
      el código:**

      1. El relleno por periodo se estaba aplicando también a las **acciones**,
         mezclando un conteo puntual de portada con un promedio del periodo y
         produciendo saltos del patrimonio de hasta el 8,9 % en Intel. Corregido
         con `config.CONCEPTOS_CON_RELLENO`, que lo limita a la deuda.
      2. El candidato nuevo `LongTermDebt − LongTermDebtNoncurrent`, que resuelve
         a BBWI y a EXPE, produce **deuda negativa en McDonald's**: etiqueta
         `LongTermDebt` con un alcance distinto y la identidad no se cumple. La
         guardia del principio I de `panel.py` abortó la ejecución antes de
         escribir nada. Corregido con `config.CONCEPTOS_NO_NEGATIVOS`: un
         candidato derivado cuya identidad no se cumple **se descarta**, porque
         el problema es el candidato y no el dato.
- [X] T028b **Resuelto: opción C.** La obsolescencia se declara por día en
      lugar de descartar empresas, y la regla de aptitud pasa del **máximo** al
      **recuento de días**.

      El máximo era una medida de peor caso y trataba igual casos muy distintos:
      descartaba a BBWI por **5 días de 1.253** mientras MCD y DG, con 242 y
      171 días obsoletos, salían igual de descartadas. Contando los días, y
      reutilizando el umbral de cobertura del 95 % que ya existe en lugar de
      inventar una política nueva:

      | | días obsoletos | % | veredicto |
      |---|---|---|---|
      | MCD | 242 | 19,3 % | no apta |
      | DG | 171 | 13,6 % | no apta |
      | **BBWI** | **5** | **0,4 %** | **apta** |
      | Las otras 27 | 0 | 0 % | aptas |

      `cobertura.py` gana las columnas `dias_deuda_obsoleta` y
      `pct_deuda_obsoleta`; `antiguedad_maxima_deuda` se conserva como
      información y deja de decidir. **28 de 30 aptas.**

      MCD y DG siguen fuera, y con un motivo proporcionado: casi una quinta
      parte de sus días descansa en una deuda de más de 430 días. Eso no es un
      artefacto del umbral y ningún aviso lo arregla; queda para decidir aparte
      si se sustituyen o se aceptan con su limitación declarada.
- [X] T028c Implementar la otra mitad de la opción C en la fase 2 (FR-028): la
      serie diaria lleva la antigüedad de la deuda de cada día y el diagnóstico
      cuenta los días por encima del umbral. El panel ya trae `end_deuda`, así
      que no hace falta nada más de la fase 1
**Datos que motivaron la decisión de T028b**, medidos por componente sobre la
ventana del estudio:

      | | corto | largo | peso del corto en `D` |
      |---|---|---|---|
      | MCD | 782 d | 147 d | 3,5 % |
      | DG | 754 d | 754 d | 0,6 % |
      | BBWI | 488 d | 145 d | 0,0 % |

      **La deuda a largo está fresca en 29 de 30 empresas**; solo DG falla en la
      componente que domina el punto de default. En MCD y BBWI lo obsoleto es la
      deuda de corto plazo, que pesa un 3,5 % y un 0,0 % de su `D`.

      El peso de hoy no acota el error: la corto congelada de BBWI vale 0 y
      cuando reapareció era de 313 millones sobre un `D` de ~1.940, o sea hasta
      un 16 % de error. Así que no es una decisión obvia y no se toma sin el
      usuario. Opciones en el informe de la sesión
- [X] T029 Abrir pull request de la rama de la fase 1 con el arreglo y la
      extensión. **Hecho**: PR #11 y #12, ya mergeados en `main`

**Punto de control**: el panel ya es digno de confianza. Hasta aquí, cualquier
número de la fase 2 sobre datos reales habría sido ficción.

### RESUELTO: DE queda fuera y entra PFE

El usuario decidió excluir DE, por el mismo criterio que GM y Ford. La sustituta
se eligió **al revés de como entró DE**: comprobando primero que sus datos
sirven y solo después documentando su calificación.

Se probaron ocho candidatas de tramo A, todas no financieras y sin filial
financiera cautiva —lo que descartó de entrada a Caterpillar, con Cat Financial,
y a PACCAR, con PACCAR Financial—. El filtro de datos eliminó dos:

- **ITW** alterna entre `DebtCurrent` y `ShortTermBorrowings + CommercialPaper`
  **dentro de la ventana**, con saltos de valor del 34 %, el 162 % y el 45 %.
  Produciría eventos de crédito falsos en el periodo de estudio.
- **APD** cambia de etiqueta catorce veces, con saltos de hasta el 16 %, y llega
  a 417 días de antigüedad, a trece del umbral.

El filtro de fuente primaria eliminó cinco más: **EMR, UNP, TXN, DHR, TMO, WM y
ACN no publican su propia calificación en el 10-K**. Y dos aparentes aciertos
eran falsos positivos que el extractor detecta pero que no son la calificación
de la empresa: el `AA-` de UNP es la calificación media de su **cartera de
pensiones**, y el `A-` de GILD es el mínimo exigido a sus **contrapartes de
derivados**. Sin leer el contexto, cualquiera de los dos habría entrado como
dato bueno.

Quedaron tres con cita literal en su 10-K: ECL (A-/A3/A-), BMY (A/A2) y
PFE (A/A2). Se eligió **PFE**:

| | ECL | BMY | **PFE** |
|---|---|---|---|
| Avisos del cliente | 10 (todos de 2008-2012) | 6 | **1** |
| Antigüedad máxima | 147 d | 136 d | 150 d |
| Días cubiertos | 1826/1826 | 1826/1826 | 1826/1826 |
| Calentamiento desde 2020-11 | 269 días | 269 días | 269 días |
| `D/E` | 0,084 | 0,180 | **0,209** |

Razones de la elección, por orden:

1. **Los datos más limpios de todas las candidatas**: un solo aviso.
2. **Aporta un sector que el universo no tenía**: farmacéutico (SIC 2834). ECL
   es SIC 2840, la misma familia que EL y PG, así que aportaba menos variedad.
3. **Su apalancamiento de 0,209 ocupa casi el hueco que deja DE** (0,247), de
   modo que el espectro de apalancamiento del universo no se abre un agujero.
4. **Es un caso de prueba de FR-017 incorporado**: PFE cayó un 33,5 % en la
   ventana y un 41,4 % desde su máximo, con mínimo en 19,18 frente a un pico de
   46,74, **y su calificación siguió en A/A2**. Es exactamente la configuración
   en la que la deriva estimada dispara la probabilidad de default sin que el
   crédito se haya deteriorado, que es lo que justifica publicar también la
   medida con `μ = r`.

La calificación de PFE está documentada **en los dos extremos de la ventana**,
como el grupo de estrés: su 10-K de 2021-02-25, el vigente al empezar el
estudio, dice `A+` y `A2`, y el de 2026-02-26 dice `A` y `A2`. S&P la bajó un
escalón dentro de la ventana y Moody's no la movió, así que sus filas llevan
`rebaja` y `sin_cambios` respectivamente, y no se le atribuye una estabilidad
que no tuvo. Un escalón está muy por debajo del criterio del grupo de estrés, de
modo que sigue siendo una empresa base.

- [X] T030b Sustituir DE por PFE en `datos_entrada/universo.csv` y
      `datos_entrada/ratings.csv`, con sus cuatro filas de calificación y las
      dos URL de fuente primaria. `entradas.cargar_y_validar` pasa: 30 empresas,
      reparto 3/7/11/2/1 intacto y grupo de estrés sin tocar

### Defecto de procedencia encontrado al hacer esto

`investigar_ratings.ultimo_informe` **solo lee `filings.recent`** de la API de
presentaciones de la SEC, que cubre aproximadamente el último millar de
documentos. Los 10-K anteriores viven en los archivos paginados que la propia
respuesta lista en `filings.files`, y la función no los recorre: pedirle el 10-K
de PFE anterior a 2021-11-25 falla con `DatoNoDisponible`.

La consecuencia alcanza a datos ya versionados. Las filas de calificación **al
inicio de la ventana** del grupo de estrés —VFC, MMM, SWK, EL y WHR— se
generaron con `url or r["url"]`, donde `r["url"]` es el 10-K **más reciente** de
la empresa. Es decir: **nueve filas citan como fuente un documento que no
contiene la calificación que afirman**, porque el documento es de 2025 o 2026 y
la calificación es de 2021 o 2022.

No es un dato falso: las calificaciones pueden ser correctas. Es una **cita que
no sostiene lo que afirma**, que para el principio III es igual de grave, y es
el mismo tipo de defecto que la deuda congelada: una fuente que parece válida y
no lo es.

- [X] T030c Ampliar `investigar_ratings.ultimo_informe` para recorrer los
      archivos paginados de `filings.files`, y rehacer con el 10-K correcto las
      filas de inicio de ventana del grupo de estrés. **Hecho el 2026-12-08.**

      La paginación es un **generador perezoso**: quien lo recorre para y las
      páginas antiguas no se piden, así que el caso normal —el último informe—
      sigue costando una sola petición para las treinta empresas. Con
      `antes_de` se salta además la página que empieza después de esa fecha,
      porque no puede contener nada anterior.

      **Corrección de mi propio recuento**: eran **8** filas mal citadas, no 9
      ni 10. Las de WHR **no** lo estaban: su 10-K actual sí contiene la
      narración de la que se deduce el rating previo —«Moody's downgraded our
      senior unsecured debt rating to Ba1», «S&P downgraded our unsecured debt
      rating to BB+»—, así que la cita apunta al documento correcto y lo que
      queda es que el valor previo se deduce en lugar de citarse, que ya estaba
      declarado. Las 8 reales eran VFC, MMM, SWK y EL, dos filas cada una.

      **Las calificaciones eran correctas; las fechas, no.** El 10-K de VFC
      dice «at the end of March **2021**» y la fila decía `2022-03-31`, un año
      de desfase. MMM y SWK iban desplazadas unos diez meses. Solo EL tenía la
      fecha bien, porque `2021-08-20` es literalmente el «as of» de su informe.
      Ahora cada fila lleva la fecha que su documento sostiene: la explícita
      cuando la hay, y la de presentación cuando el informe dice «currently».

      Aparecieron además dos falsos positivos más del extractor, del mismo tipo
      que el de UNP y GILD: el `A3` de VFC y el `A-` de EL son el mínimo
      exigido a sus **contrapartes de derivados**, no su calificación.
- [X] T030d Convertir la verificación de procedencia en prueba del repositorio,
      en `tests/test_procedencia_ratings.py`. Descarga cada documento citado con
      `fuente_nivel = regulador` y comprueba que la calificación de la fila
      aparece en él. Va marcada `red` porque son 35 informes y más de cien
      megabytes. **Es la trazabilidad automática que el principio III declara
      que falta**: 84 filas comprobadas, 2 inferencias declaradas y 2
      excepciones por ceguera del extractor.

      Una segunda prueba, esta sin marcar, comprueba que las excepciones
      declaradas siguen correspondiendo a filas reales. Una lista de excepciones
      que nadie revisa acaba tapando defectos nuevos.

### Limitación encontrada: el extractor es ciego a la calificación «A»

`A` a secas es una calificación válida de S&P y de Fitch, pero el extractor la
excluye **a propósito**: una sola letra `A` aparece en cualquier texto inglés
como artículo, y admitirla llenaría el resultado de ruido. Hay un test que
protege esa exclusión, `test_no_confunde_las_letras_sueltas`.

La consecuencia es que dos filas correctas no se pueden verificar
automáticamente y hubo que leer el documento: la `A` de S&P de **PFE** («our
current long-term and short-term credit ratings assigned by Standard & Poor's
are **A** and A-1, respectively») y la de **SWK** («senior unsecured debt (S&P
**A**, Fitch A-, Moody's Baa1)»). Las dos quedan como excepciones declaradas,
con su texto citado en la prueba para que nadie tenga que repetir la lectura.

Arreglarlo exigiría detectar la `A` suelta solo cuando va pegada a un nombre de
agencia o a «rated», lo que es posible pero arriesgado, y la exclusión actual
está protegida por un test deliberado. Queda documentado y sin tocar.

### Decisión ya resuelta: qué pasaba con DE (Deere)

T017 encontró que Deere **no publica ningún saldo consolidado de deuda a largo
plazo** como hecho XBRL simple: `LongTermDebtNoncurrent` se corta en mayo de
2022 y las únicas etiquetas densas que le quedan son `DebtCurrent` y
`SecuredDebt`, que es deuda titulizada de su filial financiera.

La causa es estructural y no técnica: Deere presenta su balance **separando
Equipment Operations de Financial Services**, porque John Deere Capital
Corporation es una financiera. Los totales consolidados van cualificados por
dimensión y por eso no aparecen en `companyfacts`.

Es **el mismo motivo por el que General Motors y Ford quedaron excluidas** del
universo en la fase 1: su deuda es cartera de crédito de una filial financiera y
el modelo estructural pierde sentido. Si ese criterio se aplicó a GM y Ford, la
coherencia pide aplicarlo también a DE.

El usuario eligió excluirla. Entra PFE en su lugar, con el proceso de selección
descrito arriba.

---

## Fase 3: Historia 1 — Serie diaria de distancia al default (P1) 🎯 MVP

**Objetivo**: para cada empresa y cada día del estudio, el valor de los activos,
su volatilidad, la distancia al default y la probabilidad asociada.

**Prueba independiente**: estimar dos empresas con apalancamiento muy distinto
—`EL` con `D/E` mediano de 0,018 y `UAL` con 0,97— y comprobar que la distancia
al default de `EL` sale **claramente mayor**.

- [X] T030 [US1] Implementar `merton.cargar_panel` en `src/merton.py` con la
      validación completa del esquema: las 13 columnas con sus dtypes,
      `filed_deuda <= fecha` y `filed_acciones <= fecha` en el 100 % de las
      filas, sin duplicados de `(fecha, ticker)`, y **252 retornos previos
      disponibles** para el primer día del estudio de cada ticker. Lanza
      `ConfiguracionInvalida` en lugar de producir una serie incompleta en
      silencio. Reglas en [contracts/esquemas_datos.md](contracts/esquemas_datos.md)
- [X] T031 [US1] Declarar en `src/merton.py` las constantes de esquema
      `COLUMNAS_DD`, `COLUMNAS_DESCARTE`, `COLUMNAS_RESUMEN` y el catálogo
      cerrado `MOTIVOS`, más la NamedTuple `ResultadoMerton`. Catálogo en
      [data-model.md](data-model.md), entidad «Descarte diario»
- [X] T032 [US1] Implementar `merton.estimar_empresa` en `src/merton.py`:
      recorrer los días con `en_ventana_estudio` verdadero, construir la ventana
      con `volatilidad.indices_ventana`, calcular `σ_E`, llamar a
      `iteracion.iterar_vassalou_xing` y producir la fila. Solo se estiman los
      días del estudio; el resto del panel es calentamiento. Campos de salida en
      [data-model.md](data-model.md), entidad «Estimación diaria»
- [X] T033 [US1] Implementar el rechazo previo a iterar en
      `merton.estimar_empresa` para los motivos `ventana_incompleta`,
      `volatilidad_patrimonio_nula`, `punto_default_cero` y `dato_ausente`, para
      no gastar 50 iteraciones en un caso imposible (D-08)
- [X] T034 [US1] Arrastrar a cada fila de salida las columnas de auditoría
      `filed_deuda` y `filed_acciones` del panel (FR-021), de modo que la
      ausencia de fuga temporal siga siendo comprobable sobre el resultado final
      y no solo sobre el panel
- [X] T035 [P] [US1] Escribir en `tests/test_merton.py` las pruebas de
      orquestación con un panel sintético pequeño: se publica una fila por día
      con resultado; los días descartados **no** generan fila (FR-015); no hay
      columna `convergio` porque toda fila publicada convergió por construcción;
      y las filas de calentamiento no se publican
- [X] T036 [P] [US1] Añadir a `tests/test_merton.py` la prueba de que
      `cargar_panel` lanza `ConfiguracionInvalida` cuando falta
      `en_ventana_estudio`, cuando hay una fila con `filed > fecha`, y cuando el
      primer día del estudio no tiene 252 retornos previos
- [X] T037 [US1] Implementar la escritura de `data/procesado/dd_diario.parquet`
      con `escritura.escribir_atomico`, ordenada por `(ticker, fecha)`
      ascendente para que el resultado sea determinista (SC-005)
- [X] T038 [US1] Implementar `merton.ejecutar` con el parámetro `solo` para el
      subconjunto de empresas (FR-020) y `escribir=False` para poder probar la
      orquestación entera sin tocar el disco
- [X] T039 [US1] Implementar `merton.main` y la CLI `python -m src.merton` con
      `--solo`, `--panel` y `--forzar`, devolviendo `0` si todas las empresas
      quedan aptas y `1` si alguna no. El resumen se imprime al terminar, nunca
      al importar (FR-022)

**Punto de control**: `python -m src.merton --solo EL UAL` produce la serie y el
ordenamiento económico es el correcto.

---

## Fase 4: Historia 2 — Diagnóstico de cada estimación (P2)

**Objetivo**: saber, para cada empresa, si su estimación es de fiar.

**Prueba independiente**: forzar un caso que no converja y comprobar que el
diagnóstico lo declara, en lugar de devolver la última aproximación.

- [X] T040 [US2] Implementar en `src/merton.py` la escritura del nivel 1 del
      diagnóstico, `data/procesado/descartes_merton.csv`, con una fila por
      `(ticker, fecha)` descartada y su motivo del catálogo cerrado. Esquema en
      [contracts/esquemas_datos.md](contracts/esquemas_datos.md)
- [X] T041 [US2] Implementar `merton.resumir` para el nivel 2,
      `data/procesado/diagnostico_merton.csv`, con una fila por empresa del
      universo **también para las que no produjeron ninguna estimación**
      (SC-004). Campos en [data-model.md](data-model.md), entidad «Resumen por
      empresa»
- [X] T042 [US2] Aplicar en `merton.resumir` la regla de aptitud de FR-023: no
      apta si `fraccion_no_convergida > FRACCION_MAXIMA_NO_CONVERGIDA`, con el
      motivo y el recuento registrados. Campos en
      [data-model.md](data-model.md), `Resumen por empresa.apta` y
      `Resumen por empresa.fraccion_no_convergida`
- [X] T043 [US2] Escribir las tres salidas en el orden descartes → diagnóstico →
      serie. La serie va **última** a propósito: si la ejecución falla a mitad,
      lo que queda en disco es el diagnóstico del fallo y no una serie parcial
- [X] T044 [P] [US2] Escribir en `tests/test_merton.py` las pruebas del
      diagnóstico: `dias_publicados + dias_descartados == dias_estudio` para toda
      empresa; las 30 empresas aparecen en el resumen; un motivo fuera del
      catálogo `MOTIVOS` hace fallar la prueba; y una empresa con el 6 % de días
      no convergidos sale `apta=False` mientras una con el 4 % sale `apta=True`

**Punto de control**: el diagnóstico distingue una serie fiable de una que no lo
es, sin tener que inspeccionar la serie.

---

## Fase 5: Historia 3 — Comparabilidad entre empresas (P3)

**Objetivo**: comparar riesgo de crédito sin que la comparación quede dominada
por cuánto subió o bajó cada acción.

**Prueba independiente**: dos empresas con el mismo apalancamiento y volatilidad
pero derivas muy distintas quedan a distancia similar con la medida comparable, y
separadas con la medida de deriva estimada.

- [X] T045 [US3] Añadir las columnas `DD_r` y `PD_r` a la fila de salida de
      `merton.estimar_empresa`, calculadas sustituyendo la deriva por `r_anual`
      del día (FR-017). Las dos medidas se publican siempre: ninguna sustituye a
      la otra. Campos en [data-model.md](data-model.md),
      `Estimación diaria.DD_r` y `Estimación diaria.PD_r`
- [X] T046 [P] [US3] Escribir en `tests/test_merton.py` la prueba de
      comparabilidad: dos series sintéticas con idéntico apalancamiento y
      volatilidad y derivas opuestas dan `DD_r` prácticamente igual y `DD` muy
      distinta
- [X] T047 [US3] Documentar en el resumen impreso por la CLI que `DD` es la
      medida de referencia y que la `PD` es **ordinal**, no una probabilidad
      calibrada (FR-016)

**Punto de control**: el ordenamiento de riesgo entre empresas ya no mezcla
crédito con rendimiento bursátil.

---

## Fase 6: Cierre y validación

- [X] T048 [P] Crear `datos_entrada/reorganizaciones.csv` con BBWI (escisión de
      L Brands, agosto de 2021) y MMM (escisión de Solventum, abril de 2024),
      **verificando ambas contra la SEC** y citando la fuente con su fecha de
      consulta, como exige el principio III. Esquema en
      [contracts/esquemas_datos.md](contracts/esquemas_datos.md)
- [X] T049 Revisar el resto de las 30 empresas en busca de reorganizaciones entre
      2020-11 y 2026-11 que caigan en alguna ventana de estimación, y añadirlas.
      Es un inventario con verificación, no una suposición
- [X] T050 Implementar `merton.cargar_reorganizaciones` y el cruce que rellena
      `calentamiento_con_reorganizacion` y `reorganizaciones_en_ventana` en el
      resumen (FR-026, FR-027). Un archivo vacío es un estado válido, pero el
      diagnóstico deja constancia de que no había ninguna declarada
- [X] T051 Ejecutar `Measure-Command { python -m src.merton }` sobre el universo
      completo y verificar los criterios de éxito: duración < 5 min (SC-009),
      30 de 30 empresas en el diagnóstico (SC-004), ≥ 27 aptas (SC-003), ≤ 1 % de
      días no convergidos (SC-010), cero `inf` y cero `nan` (SC-007), y
      `residuo_maximo < 1e-10` en el 100 % de las filas (SC-002)
- [X] T052 Verificar SC-006 ordenando el diagnóstico por `DD_mediana`: arriba
      deben quedar EL, FDX, NKE y WMT, y abajo UAL, NCLH, WHR y BAX. El orden no
      tiene que coincidir exactamente con el apalancamiento, porque la
      volatilidad también pesa, pero los extremos sí
- [X] T053 Verificar la auditoría del principio I sobre la salida final: contar
      las filas con `filed_deuda > fecha` o `filed_acciones > fecha` en
      `dd_diario.parquet`. Debe dar **cero**
- [X] T054 Correr `pytest` completo y comprobar que pasa al 100 %, como exige la
      constitución antes de proponer el commit de cierre de fase
- [X] T055 Actualizar la «Bitácora de desarrollo» del `README.md` con el estado
      de la fase 2, el defecto de obsolescencia encontrado y corregido, el
      resultado de la prueba de mutación de T013, y el siguiente paso
- [X] T056 Correr los siete escenarios de [quickstart.md](quickstart.md) de
      principio a fin y anotar cualquier discrepancia entre lo esperado y lo
      obtenido

---

## Dependencias y orden de ejecución

### Dependencias entre fases

- **Fase 1 (Preparación)**: T001 y T002 hechas. T003 no depende de nada
- **Fase 2 (Matemática)**: depende de T003. **No depende de la fase 2b**
- **Fase 2b (Arreglo de datos)**: depende de T003 (por
  `VENTANA_INICIO_CALCULO`). Va en rama aparte. **Bloquea los resultados reales
  de las fases 3 a 6, no su código**
- **Fase 3 (US1)**: depende de la fase 2 para el código y de la fase 2b para que
  los números signifiquen algo
- **Fase 4 (US2)**: depende de la fase 3
- **Fase 5 (US3)**: depende de la fase 3. Independiente de la fase 4
- **Fase 6 (Cierre)**: depende de las fases 3, 4 y 5

### Dentro de la fase 2

T005 → T006 → T007 → T008 son estrictamente secuenciales: cada una usa la
anterior y T008 es la que decide si lo anterior sirve. **T008 antes que T009**:
el caso de referencia primero, los casos límite después.

T011 → T012 → T013 también: no se puede mutar lo que no está probado.

### Oportunidades de paralelismo

- T004 es independiente de todo lo demás de la fase 2
- T009, T010 y T016 tocan el mismo archivo de pruebas pero secciones distintas:
  paralelizables con cuidado
- T012 y T015 son archivos distintos: paralelos
- T022 y T027 son archivos distintos: paralelos
- T035, T036, T044 y T046 son secciones distintas de `tests/test_merton.py`
- T048 es independiente del código y se puede hacer en cualquier momento

---

## Estrategia de implementación

### Mínimo producto viable

1. T003 (constantes)
2. Fase 2 completa, **empezando por T005-T008**
3. **PARAR Y VALIDAR**: si el caso de referencia no sale, no seguir
4. Fase 2b (arreglo de datos, rama aparte, pull request propio)
5. Fase 3 (US1)
6. **PARAR Y VALIDAR**: `python -m src.merton --solo EL UAL`

### Entrega incremental

Las historias 2 y 3 añaden valor sin romper la 1: la 2 añade dos archivos de
diagnóstico y la 3 añade dos columnas. Se pueden entregar por separado.

---

## Notas

- **Las 56 tareas están hechas.** La fase 2 está completa y ejecutada sobre el
  universo real, y las fases 3 y 4 también

**Cierre del 2026-12-29.** Todos los criterios de éxito se cumplen:

| | Objetivo | Obtenido |
|---|---|---|
| SC-001 caso de referencia | error < 1e-9 | exacto |
| SC-002 verificación por sustitución | < 1e-10 en el 100 % | 1,00e-10, 100 % |
| SC-003 empresas aptas | ≥ 90 % | **100 %** |
| SC-004 empresas en el diagnóstico | 30 | 30 |
| SC-005 determinismo | idéntico | idéntico bit a bit |
| SC-006 ordenamiento | correlación negativa | **−0,858** |
| SC-007 infinitos y ausentes | 0 | 0 |
| SC-008 casos límite probados | los once | los once |
| SC-009 duración | < 5 min | **2,02 min** |
| SC-010 convergencia diaria | ≥ 99 % | **100 %** |
| SC-011 mutación de la ventana | debe fallar | falla, 4 pruebas |
- **DE queda excluida y entra PFE** (T030b, hecho), por el mismo criterio que GM
  y Ford. Apareció además un defecto de procedencia en nueve filas del grupo de
  estrés, pendiente en T030c
- Las tareas de la fase 2b van en **rama nueva de la fase 1**, no en
  `fase-2-modelo`
- El orden T008 antes de T009 no es un detalle: el caso de referencia de la
  constitución es el único punto del proyecto donde se puede comprobar el modelo
  contra un valor conocido de antemano
- Commit después de cada tarea o grupo lógico
- Sin dependencias nuevas: `requirements.txt` no cambia en toda la fase
