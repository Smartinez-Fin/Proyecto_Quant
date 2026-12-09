# Especificación — Fase 2: Modelo Merton/KMV

**Rama**: `fase-2-modelo`

**Creada**: 2026-12-02

**Estado**: Lista para planificar (sin preguntas pendientes)

**Entrada**: Descripción del usuario: "Fase 2 — Modelo Merton/KMV. Estimar el
valor y la volatilidad de los activos de cada empresa, y a partir de ellos la
distancia al default y la probabilidad de default, usando el panel diario que
produjo la fase 1."

## Aclaraciones

### Sesión 2026-12-02

- P: ¿Cómo se tratan los casos en que la fórmula se indefine? → R: Resuelto
  sin consultar, porque el tratamiento es estándar. `d₁` y `d₂` solo se
  indefinen si `V ≤ 0` o `σ_V = 0`; con `V ≤ D` la fórmula es perfectamente
  válida y da una distancia negativa, que es información y no un error. Los dos
  casos problemáticos se tratan por separado en FR-012 y FR-013, con límites
  explícitos en lugar de dejar que el cálculo produzca infinitos.
- P: ¿Qué se hace cuando la iteración no converge? → R: **Descarte en dos
  niveles**. A nivel día, la estimación que no converge no publica fila y queda
  registrada en el diagnóstico. A nivel empresa, si los días no convergidos
  superan el 5 % de sus días, la empresa se marca no apta y se excluye de la
  fase 3 con el motivo registrado. La pregunta original planteaba descartar la
  empresa entera, pero con re-estimación diaria cada empresa tiene del orden de
  mil estimaciones independientes y perder la empresa por un solo día malo es
  desproporcionado. Queda en FR-010 y FR-023.
- P: ¿Qué ventana se usa para la volatilidad del patrimonio y qué se hace con el
  principio del periodo? → R: **Ventana móvil de 252 días de cotización**,
  extendiendo el panel de la fase 1 un año hacia atrás para que el primer día
  del estudio ya tenga ventana completa. El calentamiento no puede ser solo de
  precios: la iteración resuelve el valor de los activos día a día dentro de la
  ventana y para cada uno de esos días necesita patrimonio, punto de default y
  tasa. La ventana del estudio no se recorta y el informe de cobertura de la
  fase 1 sigue midiéndose solo sobre ella, de modo que su resultado no cambia.
  Queda en FR-011 y FR-025.
- P: ¿Cómo se neutraliza el efecto del rendimiento pasado? → R: Se reportan
  **las dos medidas**: la distancia al default con la deriva estimada y la que
  sustituye la deriva por la tasa libre de riesgo, que es la convención de KMV.
  La diferencia entre ambas es en sí misma informativa y evita elegir a ciegas.
  Queda en FR-017.

### Sesión 2026-12-02, tras la planificación

Cuatro decisiones tomadas al revisar el plan, con el detalle en
[research.md](research.md):

- P: ¿Se autoriza arreglar la obsolescencia de la deuda del panel? → R: **Sí**.
  El panel usa la deuda a largo plazo de 2010 para FedEx y la de 2012 para
  Estée Lauder presentándolas como vigentes; 30 de las 60 series de deuda se
  congelan en algún momento. Es un defecto de la fase 1 que invalidaría los
  resultados de esta, y su arreglo es la primera tarea (D-14).
- P: ¿Cómo se mide la tolerancia del caso de referencia? → R: contra el valor
  analítico exacto `1.0157177565710487`, no contra el `1.0` redondeado de la
  constitución. SC-001 reformulado (D-01).
- P: ¿Las reorganizaciones societarias se declaran solo en el calentamiento? →
  R: **en toda la ventana**, porque una escisión dentro del periodo de estudio
  contamina la volatilidad los 252 días siguientes exactamente igual. El caso
  concreto es MMM, que escindió Solventum en abril de 2024 y pertenece al grupo
  de estrés. FR-026 generalizado y añadido FR-027 (D-11).
- P: ¿El arreglo de la deuda y la extensión del panel van juntos? → R: **sí**,
  en una sola rama de la fase 1, porque tocan los mismos tres archivos y así la
  descarga se hace una vez (D-12, D-14).

## Escenarios de uso y pruebas *(obligatorio)*

### Historia 1 — Serie diaria de distancia al default (Prioridad: P1)

El analista ejecuta un comando y obtiene, para cada empresa del universo y cada
día del panel, el valor estimado de los activos, su volatilidad, la distancia al
default y la probabilidad de default asociada.

**Por qué esta prioridad**: es el entregable de la fase y lo que la fase 3
necesita para comparar el modelo contra las agencias. Sin esta serie no hay
proyecto.

**Prueba independiente**: ejecutar la estimación sobre dos o tres empresas con
apalancamiento muy distinto y comprobar que la distancia al default las ordena
como cabe esperar: la empresa casi sin deuda muy lejos del default, la muy
apalancada mucho más cerca.

**Escenarios de aceptación**:

1. **Dado** un panel con patrimonio, punto de default y tasa libre de riesgo,
   **cuando** se ejecuta la estimación, **entonces** se obtiene una serie diaria
   por empresa con el valor de los activos, su volatilidad, la distancia al
   default y la probabilidad de default.
2. **Dado** el caso de referencia de la constitución —activos de 100, punto de
   default de 80, volatilidad del 20 %, deriva nula y horizonte de un año—,
   **cuando** se calcula la distancia al default, **entonces** sale
   aproximadamente 1,0 y la probabilidad de default alrededor del 15 %.
3. **Dado** un patrimonio observado y una volatilidad del patrimonio, **cuando**
   se resuelve la ecuación del modelo, **entonces** el valor de los activos
   obtenido reproduce el patrimonio observado al sustituirlo de vuelta, con un
   error menor que la tolerancia exigida.
4. **Dado** que se repite la estimación sobre los mismos datos, **entonces** el
   resultado es idéntico: ninguna parte del cálculo depende del azar ni del
   orden de los datos.

---

### Historia 2 — Diagnóstico de cada estimación (Prioridad: P2)

El analista necesita saber, para cada empresa, si la estimación es de fiar:
cuántas iteraciones necesitó, si llegó a converger, qué volatilidad de activos y
qué deriva resultaron, y cuántos días quedaron sin resultado.

**Por qué esta prioridad**: el método es iterativo y **no tiene garantía de
converger**. Una distancia al default calculada sobre una estimación que no
convergió es un número con apariencia de dato. Sin este diagnóstico, el analista
no puede distinguir una serie fiable de una que no lo es.

**Prueba independiente**: forzar un caso que no converja y comprobar que el
diagnóstico lo declara, en lugar de devolver la última aproximación como si
fuera el resultado.

**Escenarios de aceptación**:

1. **Dado** una empresa cuya estimación converge, **cuando** termina, **entonces**
   el diagnóstico indica el número de iteraciones y la variación final de la
   volatilidad de activos, que debe estar por debajo de la tolerancia.
2. **Dado** una empresa cuya estimación **no** converge en el máximo de
   iteraciones, **entonces** queda declarada como no convergida y **no se
   publica su distancia al default** como si fuera válida.
3. **Dado** un panel con días sin volatilidad del patrimonio disponible,
   **entonces** el diagnóstico indica cuántos días quedaron sin resultado y por
   qué motivo.
4. **Dado** el conjunto de empresas, **cuando** se consulta el diagnóstico,
   **entonces** cada empresa del panel aparece en él, también las que fallaron.

---

### Historia 3 — Comparabilidad entre empresas (Prioridad: P3)

El analista necesita comparar el riesgo de crédito de empresas distintas sin que
la comparación quede dominada por cuánto subió o bajó cada acción en el periodo.

**Por qué esta prioridad**: la deriva estimada a partir de los retornos pasados
mete en la distancia al default el rendimiento histórico de la acción. Una
empresa cuya acción cayó mucho sale con una probabilidad de default alta **por su
caída, no por su apalancamiento**. Para el ordenamiento de riesgo, que es el uso
declarado de esta medida, eso es ruido.

**Prueba independiente**: tomar dos empresas con el mismo apalancamiento y la
misma volatilidad pero con rendimientos pasados muy distintos, y comprobar que
la medida comparable las sitúa a una distancia similar mientras la medida con
deriva estimada las separa.

**Escenarios de aceptación**:

1. **Dado** dos empresas con idéntico apalancamiento y volatilidad de activos y
   derivas muy distintas, **cuando** se comparan con la medida comparable,
   **entonces** su distancia al default es prácticamente la misma.
2. **Dado** una empresa cuya acción cayó con fuerza en el periodo, **entonces**
   queda registrado tanto el resultado con deriva estimada como el comparable, de
   modo que la diferencia entre ambos sea visible y no haya que elegir a ciegas.

---

### Casos límite

- **La iteración no converge**: la volatilidad de activos oscila sin
  estabilizarse por debajo de la tolerancia.
- **Volatilidad de activos nula o casi nula**: la distancia al default tiende a
  más o menos infinito según si los activos superan al punto de default.
- **Activos por debajo del punto de default**: la distancia sale negativa. **No
  es un error**: significa que la empresa ya está por debajo del umbral.
- **Punto de default igual a cero**: una empresa sin deuda en el balance hace que
  el cociente entre activos y deuda no esté definido.
- **Los primeros días del periodo**: la volatilidad del patrimonio necesita una
  ventana de retornos previos que al principio del periodo no existe. Se resuelve
  extendiendo el panel hacia atrás, pero una empresa cuyo histórico no llegue tan
  lejos sigue quedando sin ventana completa al principio.
- **El calentamiento abarca una reorganización societaria**: los precios previos
  corresponden a un perímetro distinto del actual, de modo que la volatilidad de
  los primeros meses mezcla dos empresas. En este universo ocurre con **BBWI**,
  que antes de agosto de 2021 era L Brands e incluía Victoria's Secret. No tiene
  arreglo con datos: se declara.
- **Volatilidad del patrimonio nula**: una acción que no se movió en toda la
  ventana de estimación.
- **Hueco en la serie de precios**: los retornos logarítmicos entre dos días no
  consecutivos abarcan más de un día y sobreestiman la volatilidad diaria.
- **Tasa libre de riesgo negativa**: el factor de descuento pasa a ser mayor que
  uno.
- **Patrimonio mucho mayor que la deuda**: la distancia al default se vuelve tan
  grande que la probabilidad de default resulta indistinguible de cero con la
  precisión de la máquina.
- **Un salto extremo de precio en un solo día** que infla la volatilidad del
  patrimonio de toda la ventana que lo contiene.

## Requisitos *(obligatorio)*

### Requisitos funcionales

- **FR-001**: El sistema DEBE estimar, para cada empresa y cada día del panel, el
  valor de los activos y su volatilidad, resolviendo la relación entre el
  patrimonio observado y los activos no observables.
- **FR-002**: La estimación DEBE partir de una aproximación inicial de la
  volatilidad de activos deducida de la volatilidad del patrimonio y del peso de
  la deuda, y refinarla iterativamente hasta que la variación entre dos
  iteraciones consecutivas sea menor que la tolerancia fijada en el método.
- **FR-003**: En cada iteración, el valor de los activos DEBE resolverse **día a
  día** a partir del patrimonio observado de ese día.
- **FR-004**: La volatilidad de activos de cada iteración DEBE recalcularse como
  la desviación típica anualizada de los retornos logarítmicos de la serie de
  valores de activos obtenida.
- **FR-005**: El sistema DEBE calcular la distancia al default como el número de
  desviaciones típicas que separan el valor de los activos del punto de default
  al horizonte fijado, y la probabilidad de default como la probabilidad de que
  una variable normal estándar quede por debajo de la distancia negativa.
- **FR-006**: El resultado DEBE reproducir el caso de referencia de la
  constitución: con activos de 100, punto de default de 80, volatilidad del 20 %,
  deriva nula y horizonte de un año, la distancia al default DEBE salir
  aproximadamente 1,0 y la probabilidad de default alrededor del 15 %.
- **FR-007**: El valor de activos obtenido DEBE verificarse por sustitución: al
  reintroducirlo en la relación con el patrimonio, la diferencia con el
  patrimonio observado DEBE quedar por debajo de la tolerancia.
- **FR-008**: La estimación DEBE ser **determinista**: dos ejecuciones sobre los
  mismos datos dan resultados idénticos.
- **FR-009**: El sistema DEBE producir un diagnóstico por empresa con el número
  de iteraciones empleadas, la variación final de la volatilidad de activos, si
  llegó a converger, la volatilidad y la deriva resultantes, y el número de días
  sin resultado con su motivo.
- **FR-010**: Cuando la estimación de un día **no converja**, el sistema NO DEBE
  publicar fila para ese día. El día DEBE quedar registrado en el diagnóstico con
  su empresa, su fecha, las iteraciones gastadas y la variación final alcanzada.
  No se publica la última aproximación ni ningún valor sustituto.
- **FR-011**: La volatilidad del patrimonio DEBE estimarse como la desviación
  típica anualizada de los retornos logarítmicos del precio ajustado por
  dividendos sobre una **ventana móvil de 252 días de cotización**, que DEBE ser
  **estrictamente anterior o igual** al día estimado. El primer día de la ventana
  del estudio DEBE disponer ya de ventana completa, lo que exige que el panel de
  entrada se extienda hacia atrás el equivalente a esa ventana (FR-025).
- **FR-012**: Cuando la volatilidad de activos sea nula o quede por debajo del
  umbral de precisión, el sistema NO DEBE producir un infinito: DEBE registrar el
  día sin resultado e indicar el motivo. Una empresa sin ninguna variación en su
  valor de activos no tiene una distancia al default infinita, tiene una
  estimación que no se sostiene.
- **FR-013**: Cuando el valor de los activos quede **por debajo** del punto de
  default, el sistema DEBE producir una distancia al default **negativa** y una
  probabilidad de default alta. No es un caso de error: es el resultado correcto
  y describe una empresa ya por debajo del umbral.
- **FR-014**: Cuando el punto de default sea cero, el sistema DEBE registrar el
  día sin resultado con su motivo, en lugar de producir un valor infinito.
- **FR-015**: El sistema NO DEBE rellenar, interpolar ni arrastrar los días sin
  resultado. Un día sin estimación no genera fila.
- **FR-016**: La probabilidad de default DEBE reportarse e interpretarse como
  **medida ordinal**, y la documentación del resultado DEBE decirlo de forma
  explícita.
- **FR-017**: Además de la distancia al default con la deriva estimada, el
  sistema DEBE reportar, en la misma fila, una segunda distancia al default y su
  probabilidad asociada calculadas **sustituyendo la deriva por la tasa libre de
  riesgo del día**, que es la convención de KMV y aísla el efecto del
  apalancamiento del efecto del rendimiento pasado. Las dos medidas DEBEN
  publicarse siempre: ninguna sustituye a la otra.
- **FR-018**: El sistema DEBE tratar los huecos de la serie de precios de modo
  que un retorno que abarca varios días no se cuente como si fuera de un día.
- **FR-019**: El sistema DEBE admitir tasas libres de riesgo negativas sin
  tratarlas como error.
- **FR-020**: El sistema DEBE admitir la ejecución sobre un subconjunto de
  empresas, para poder inspeccionar un caso concreto sin recalcular el universo.
- **FR-021**: El resultado DEBE conservar, para cada fila, las columnas de
  auditoría que trae el panel, de modo que siga siendo comprobable que ninguna
  estimación usó información posterior a su fecha.
- **FR-022**: Importar el módulo del modelo NO DEBE descargar datos, escribir
  archivos ni imprimir en pantalla.
- **FR-023**: El sistema DEBE marcar **no apta** a la empresa cuyos días no
  convergidos superen el **5 %** de sus días con datos, registrando el motivo y
  el recuento. Una empresa marcada no apta DEBE quedar excluida de la fase 3, y
  esa exclusión DEBE ser legible en el diagnóstico sin inspeccionar la serie.
- **FR-024**: La volatilidad de activos DEBE re-estimarse **cada día** sobre la
  ventana móvil que termina en ese día, no una sola vez por empresa ni por mes.
  Cada día tiene por tanto su propia volatilidad, su propia deriva y su propio
  resultado de convergencia. El método de referencia re-estima mensualmente; esta
  fase refina la cadencia para obtener una serie diaria completa, y la desviación
  respecto del método original DEBE quedar documentada en el resultado.
- **FR-025**: El panel de entrada DEBE abarcar, además de la ventana del estudio,
  el periodo previo necesario para que el primer día del estudio tenga ventana de
  estimación completa, con todas sus columnas —patrimonio, punto de default y
  tasa—, no solo el precio. Las filas previas a la ventana del estudio DEBEN ser
  distinguibles de las del estudio, y las métricas de cobertura de la fase 1
  DEBEN seguir calculándose únicamente sobre la ventana del estudio.
- **FR-026**: El diagnóstico DEBE declarar, por empresa, la primera fecha con
  ventana de estimación completa y **todas las reorganizaciones societarias
  conocidas que caigan dentro de alguna de sus ventanas de estimación**, sean del
  periodo de calentamiento o del periodo de estudio. Una reorganización hace que
  los precios previos a ella correspondan a un perímetro distinto, de modo que la
  volatilidad estimada durante los 252 días siguientes mezcla dos empresas. No es
  un caso que se pueda corregir con datos; DEBE quedar declarado para que el
  analista no lea como deterioro crediticio lo que es un cambio de perímetro.
- **FR-028**: Cada fila de la serie diaria DEBE llevar la **antigüedad del
  cierre contable del que sale su deuda**, y el diagnóstico por empresa DEBE
  contar cuántos de sus días superan el umbral admisible. Un día cuya deuda
  procede de un balance de hace dos años produce una distancia al default que
  parece tan válida como cualquier otra, y no lo es.

  No se descarta ese día ni esa empresa: **se declara**, igual que las
  reorganizaciones societarias de FR-026. El motivo es que la obsolescencia es
  una propiedad **del día** y no de la empresa: en el universo hay una empresa
  con 5 días afectados de 1.253 y otras dos con 242 y 171, y tratarlas igual
  sería tan erróneo como no decir nada. Quien lea la serie DEBE poder localizar
  los tramos afectados sin recalcular nada.
- **FR-027**: Las reorganizaciones societarias DEBEN recogerse en un archivo de
  entrada manual versionado, con su fuente pública citada y su fecha de consulta,
  con el mismo tratamiento que las calificaciones crediticias de la fase 1. Un
  archivo sin ninguna reorganización declarada es un estado válido, pero el
  diagnóstico DEBE dejar constancia de que no había ninguna, para que no se
  confunda con «ninguna empresa tuvo reorganizaciones».

### Entidades clave

- **Estimación diaria**: una fila por empresa y día con el valor de los activos,
  la volatilidad de activos empleada, la deriva, la distancia al default, la
  probabilidad de default y la medida comparable.
- **Volatilidad del patrimonio**: desviación típica anualizada de los retornos
  logarítmicos del precio ajustado, calculada sobre una ventana móvil.
- **Diagnóstico de estimación**: tiene **dos niveles**. Por día, el registro de
  cada estimación que no produjo fila, con su motivo, las iteraciones gastadas y
  la variación final alcanzada. Por empresa, el resumen: días con resultado, días
  descartados por motivo, porcentaje de no convergencia, si la empresa queda apta
  o no apta, la primera fecha con ventana completa y si el calentamiento abarca
  una reorganización societaria.
- **Caso de referencia**: conjunto de valores conocidos con su resultado
  esperado, usado para validar la implementación antes de confiar en ella.

## Criterios de éxito *(obligatorio)*

### Resultados medibles

- **SC-001**: El caso de referencia de la constitución se reproduce con un error
  menor que `1e-9` **frente a su valor analítico exacto**: distancia al default
  `1.0157177565710487` y probabilidad de default `0.15488190493561182`. La tolerancia se
  mide contra ese valor y no contra el `DD ≈ 1.0` que declara la constitución,
  que es el mismo número redondeado a una cifra significativa; exigir
  `1.0 ± 0.01` sería un criterio imposible de cumplir. La misma prueba comprueba
  además que el valor exacto, redondeado, reproduce el `1.0` y el `15 %` del
  documento.
- **SC-002**: En el 100 % de las filas publicadas, el valor de activos reproduce
  el patrimonio observado con un error relativo inferior a la tolerancia del
  método.
- **SC-003**: Al menos el 90 % de las empresas aptas del panel conserva la
  aptitud tras la estimación, es decir, no supera el 5 % de días no convergidos.
- **SC-004**: El 100 % de las empresas del panel aparece en el diagnóstico,
  también las que no convergieron o quedaron sin resultado.
- **SC-005**: Dos ejecuciones consecutivas sobre los mismos datos producen
  resultados idénticos.
- **SC-006**: La distancia al default ordena las empresas de forma coherente con
  su apalancamiento: en el conjunto de empresas aptas, la correlación entre la
  distancia al default media y el cociente entre deuda y patrimonio es negativa.
- **SC-007**: Cero infinitos y cero valores indefinidos en el resultado
  publicado.
- **SC-008**: Las pruebas automáticas cubren los once casos límite listados y
  pasan en su totalidad.
- **SC-009**: La estimación del universo completo termina en menos de **5
  minutos**. El diseño previsto queda por debajo del minuto; el margen cubre que
  la resolución numérica necesite más pasos de los esperados.
- **SC-010**: Al menos el 99 % de las estimaciones diarias del conjunto del
  universo converge, de modo que la serie publicada sea casi completa y no una
  colección de tramos.
- **SC-011**: Ninguna estimación usa información posterior a su fecha: desplazar
  la ventana de estimación un día hacia el futuro DEBE hacer fallar las pruebas.

## Supuestos

- **El panel de la fase 1 es la única entrada**: la fase 2 no descarga nada. Si
  faltara algún insumo, es un problema de la fase anterior y se resuelve allí.
- **La extensión del panel se hace en la fase 1, no en la fase 2**: FR-025 obliga
  a ampliar hacia atrás el periodo que cubre el panel. Ese cambio pertenece a la
  fase 1 y es **requisito previo** de esta fase. Hasta que esté hecho, la fase 2
  solo puede validarse sobre el caso de referencia y datos de prueba.
- **Horizonte de un año y punto de default**: fijados por la constitución y no se
  revisan en esta fase.
- **Las empresas no aptas quedan fuera**: el informe de cobertura de la fase 1 ya
  las identificó, y esta fase trabaja sobre las aptas.
- **La volatilidad se anualiza con el número de días de cotización del año**, no
  de días naturales, de forma coherente con el origen diario de los datos.
- **La precisión de la máquina es suficiente**: no se requiere aritmética de
  precisión extendida; los umbrales de los casos límite se fijan por encima del
  epsilon de la representación de coma flotante.
- **Un solo usuario y ejecución local**: sin requisitos de concurrencia.
- **Las limitaciones del modelo siguen vigentes** y se mantienen visibles: el
  supuesto de lognormalidad sin saltos subestima la probabilidad de default a
  corto plazo, la estructura de deuda está resumida en un único punto de default,
  y la probabilidad resultante es ordinal y no una probabilidad calibrada.
