# Lista de verificación de calidad — Fase 2: Modelo Merton/KMV

**Propósito**: validar que la especificación está completa antes de planificar
**Creada**: 2026-12-02
**Especificación**: [spec.md](../spec.md)

## Calidad del contenido

- [x] Sin detalles de implementación (lenguajes, librerías, APIs concretas)
- [x] Centrada en el valor para el usuario y la necesidad del proyecto
- [x] Escrita de forma comprensible sin conocer el código
- [x] Todas las secciones obligatorias completadas

## Completitud de los requisitos

- [x] No quedan marcadores [NEEDS CLARIFICATION] — los tres se resolvieron en la
      sesión del 2026-12-02
- [x] Los requisitos son verificables y sin ambigüedad
- [x] Los criterios de éxito son medibles
- [x] Los criterios de éxito no dependen de una tecnología concreta
- [x] Los escenarios de aceptación están definidos para las tres historias
- [x] Los casos límite están identificados (once casos)
- [x] El alcance está acotado: el panel de la fase 1 es la única entrada y el
      entregable es la serie diaria con su diagnóstico
- [x] Supuestos y dependencias identificados

## Preparación de la fase

- [x] Cada requisito funcional tiene criterios de aceptación claros
- [x] Las historias de usuario cubren los flujos principales
- [x] La fase cumple los resultados medibles de los criterios de éxito
- [x] No se filtran detalles de implementación en la especificación

## Notas

**16 de 16 puntos cumplidos.** La especificación está lista para `/speckit-plan`.

Las tres decisiones de método que la descripción de la fase dejó abiertas se
resolvieron en la sesión del 2026-12-02:

1. **No convergencia** (FR-010, FR-023): descarte en dos niveles. El día que no
   converge no publica fila; la empresa se marca no apta si supera el 5 % de
   días no convergidos. La pregunta original daba por hecho que el descarte era
   por empresa, pero con re-estimación diaria cada empresa acumula del orden de
   mil estimaciones independientes.
2. **Ventana de la volatilidad** (FR-011, FR-025): 252 días de cotización, con
   el panel extendido hacia atrás un año. Al plantear la pregunta se describió
   el coste como una descarga extra de precios; es más que eso, porque la
   iteración necesita patrimonio, punto de default y tasa en cada día de la
   ventana. La extensión del panel pertenece a la fase 1 y es requisito previo.
3. **Rendimiento pasado** (FR-017): se publican las dos medidas, con deriva
   estimada y con la tasa libre de riesgo.

La cuarta cuestión que planteaba la descripción —los casos en que la fórmula se
indefine— **se resolvió sin consultar** porque el tratamiento es estándar, y
queda registrada en la sección de aclaraciones. Produjo FR-012, FR-013 y
FR-014, que distinguen el caso realmente problemático (volatilidad nula) del
que solo parece un error (activos por debajo del punto de default, que es un
resultado legítimo y negativo).

Al preparar la recomendación de implementación aparecieron tres requisitos que
la especificación no contemplaba y que el plan habría tenido que improvisar:
**FR-024** (la cadencia de re-estimación es diaria, no mensual como en el método
de referencia), **FR-025** (el alcance del panel de entrada) y **FR-026** (la
declaración de reorganizaciones societarias en el calentamiento, que en este
universo afecta a BBWI). Con ellos la especificación pasó de 22 a 26 requisitos
y de 9 a 11 criterios de éxito.
