# Guía de validación — Fase 2: Modelo Merton/KMV

**Fase 1 del plan** | **Fecha**: 2026-12-02 | **Plan**: [plan.md](plan.md)

Escenarios ejecutables que demuestran que la fase funciona, en el orden en que
conviene correrlos. Cada uno dice qué se espera ver y qué significa si falla.

## Requisitos previos

```powershell
.\.venv\Scripts\Activate.ps1
python --version          # Python 3.12.10
pytest --version          # pytest 9.2
```

No hace falta `.env` ni conexión a internet para los escenarios 1 a 3: la fase 2
no accede a ninguna fuente externa. Los escenarios 4 y 5 necesitan el panel
corregido y extendido, que se produce en la fase 1.

---

## Escenario 1 — El caso de referencia de la constitución

**Es el primero y el que más importa.** Si falla, nada de lo demás tiene valor.

```powershell
pytest tests/test_formulas.py -v -k referencia
```

**Qué se espera**

```text
DD = 1.0157177565710487   (tolerancia 1e-9)
PD = 0.15488190493561182         (tolerancia 1e-9)
```

Y una segunda afirmación de que esos valores redondeados dan el `DD ≈ 1.0` y el
`PD ≈ 15 %` que declara la constitución.

**Si falla**: hay un error de signo o de unidades en las fórmulas. No seguir.

**Ojo con la tolerancia**: la prueba compara contra `1.0157177565710487`, no
contra `1.0`. El `1.0` de la constitución es ese valor redondeado a una cifra;
exigir que el cálculo dé `1.0 ± 0.01` sería un criterio imposible de cumplir
(ver D-01 en [research.md](research.md)).

---

## Escenario 2 — La inversión de Merton es correcta y robusta

```powershell
pytest tests/test_formulas.py -v
```

**Qué se espera**, además del caso de referencia:

| Comprobación | Qué demuestra |
|---|---|
| `patrimonio_merton` es estrictamente creciente en `V` | la raíz es única |
| `resolver_valor_activos` devuelve `V ∈ [E, E + D·e^{−rT}]` | las cotas se respetan |
| Verificación por sustitución: `\|E(V) − E_obs\|/E_obs < 1e-10` | FR-007, SC-002 |
| `distancia_al_default` con `V < D` devuelve un número **negativo** | FR-013: no es un error |
| `distancia_al_default` con `σ_V = 0` lanza `ValorImposible` | FR-012 |
| `distancia_al_default` con `D = 0` lanza `ValorImposible` | FR-014 |
| Una tasa negativa no lanza nada | FR-019 |
| `probabilidad_default` es estrictamente decreciente en `DD` y siempre `> 0` | D-09, FR-016 |

**Prueba de robustez deliberada**: una empresa con `V` muy por debajo de `D`,
donde `N(d₁)` se anula por desbordamiento. Newton puro dividiría por cero; el
salvaguardado debe devolver el valor correcto. Es el caso de NCLH o VFC, no el
de Walmart, y por eso tiene que estar probado.

---

## Escenario 3 — La ventana no mira al futuro

```powershell
pytest tests/test_volatilidad.py -v
pytest tests/test_iteracion.py -v
```

**Qué se espera**

| Comprobación | Requisito |
|---|---|
| `indices_ventana` devuelve 253 observaciones, la última es `fecha_fin` | FR-011 |
| Ninguna fecha de la ventana es posterior a `fecha_fin` | Principio I |
| Con menos de 252 retornos previos devuelve `None`, no una ventana corta | FR-011 |
| La anualización usa 252 y no 365 | D-05 |
| Un retorno que abarca 3 días entra dividido por `√3` en la volatilidad y por `3` en la media | FR-018, D-06 |
| La iteración converge y `variacion_final < 1e-4` | FR-002 |
| Una serie construida para no converger devuelve `convergio=False` y `sigma_v=nan` | FR-010 |
| Dos llamadas con los mismos datos dan resultados idénticos bit a bit | FR-008, SC-005 |

### Prueba de mutación obligatoria (SC-011)

No basta con que las pruebas pasen: hay que demostrar que **detectan** la fuga.
Se hace a mano y se documenta el resultado:

```powershell
# 1. Desplazar la ventana un dia hacia el futuro en volatilidad.indices_ventana
#    (cambiar el limite superior de la rebanada de  i+1  a  i+2 )
pytest tests/test_volatilidad.py -v
# ESPERADO: fallan pruebas. Si pasan todas, las pruebas no protegen nada.

# 2. Deshacer el cambio y confirmar que vuelve a pasar todo
pytest tests/test_volatilidad.py -v
```

Se anota en el README cuántas pruebas fallaron, igual que se hizo en la fase 1
con `vigencia.py` y `splits.py`.

---

## Escenario 4 — Una empresa de principio a fin

**Requiere el panel corregido y extendido.** Ver el escenario 0 más abajo.

```powershell
python -m src.merton --solo UAL
```

**Qué se espera**

```text
UAL   dias_estudio=1253  publicados=1253  descartados=0
      sigma_V_mediana ~ 0.30-0.45   DD_mediana ~ 2-4
```

UAL es el caso elegido a propósito: con un apalancamiento mediano de **0,97** es
la empresa más endeudada del universo y la que más cerca debería estar del
default. Si su distancia al default sale parecida a la de Walmart, algo está mal.

**Comprobación económica**

```powershell
python -m src.merton --solo UAL EL
```

`EL` tiene el apalancamiento más bajo del universo (0,018) y `UAL` el más alto
(0,97). La distancia al default de `EL` debe ser **claramente mayor** que la de
`UAL`. Es la prueba independiente de la historia 1 de la especificación.

---

## Escenario 5 — El universo completo

```powershell
Measure-Command { python -m src.merton }
```

**Qué se espera**

| Criterio | Objetivo | Referencia |
|---|---|---|
| Duración | < 5 min (lo previsto es < 1 min) | SC-009 |
| Filas en `dd_diario.parquet` | ≈ 37 500 de las 37 590 posibles | — |
| Empresas en el diagnóstico | 30 de 30 | SC-004 |
| Empresas aptas | ≥ 27 (90 %) | SC-003 |
| Días no convergidos sobre el total | ≤ 1 % | SC-010 |
| `inf` o `nan` en la salida | 0 | SC-007 |
| Correlación entre `DD_mediana` y apalancamiento | negativa | SC-006 |

**Comprobación del ordenamiento** (SC-006), que se puede hacer a ojo con el
diagnóstico ordenado por `DD_mediana`: arriba deberían quedar EL, FDX, NKE y
WMT, y abajo UAL, NCLH, WHR y BAX. El orden no tiene que coincidir exactamente
con el apalancamiento, porque la volatilidad también pesa, pero los extremos sí.

**Comprobación de auditoría** (FR-021, principio I)

```powershell
python -c "import pandas as pd; d=pd.read_parquet('data/procesado/dd_diario.parquet'); print('violaciones:', ((d.filed_deuda>d.fecha)|(d.filed_acciones>d.fecha)).sum())"
```

Debe imprimir `violaciones: 0`.

---

## Escenario 0 — Lo que hay que arreglar en la fase 1 antes del 4 y el 5

Los escenarios 1 a 3 se pueden correr hoy. Los escenarios 4 y 5 **no dan
resultados utilizables** hasta que se corrijan dos cosas de la fase 1, ambas
documentadas en [research.md](research.md) D-14 y D-12:

### 0.a — Obsolescencia de la deuda (bloqueante, D-14)

```powershell
python -m src.data --forzar
python -c "import pandas as pd; c=pd.read_csv('data/cobertura.csv'); print(c[['ticker','antiguedad_maxima_deuda','apta']].sort_values('antiguedad_maxima_deuda', ascending=False).head(10))"
```

**Qué se espera después del arreglo**: ninguna empresa con antigüedad máxima por
encima de ~430 días. Hoy, antes del arreglo, FDX llega a **5 983 días** y EL a
**5 350**.

Esta columna de cobertura **no existe todavía**: crearla es parte del arreglo, y
es la comprobación que faltaba. Sin ella, una serie de deuda de 2010 pasa por
buena porque no tiene huecos, solo está congelada.

### 0.b — Extensión del panel (bloqueante para el primer año, D-12)

```powershell
python -c "import pandas as pd; d=pd.read_parquet('data/procesado/panel_diario.parquet'); print('rango', d.fecha.min(), '->', d.fecha.max()); print('estudio', d.en_ventana_estudio.sum(), 'de', len(d))"
```

**Qué se espera**

```text
rango 2020-11-02 -> 2026-11-23
estudio 37590 de ~45600
```

**Invariante de regresión**: el número de filas de estudio y el veredicto de
aptitud deben coincidir con los de la fase 1 cerrada **en lo que respecta a la
extensión**. El arreglo de 0.a sí cambiará los valores de deuda, y ese cambio
hay que validarlo contra los 10-K, no contra el resultado anterior.

---

## Resumen del orden de ejecución

| Orden | Escenario | ¿Se puede hoy? |
|---|---|---|
| 1 | Caso de referencia | **Sí** |
| 2 | Inversión de Merton | **Sí** |
| 3 | Ventana y mutación | **Sí** |
| 4 | Arreglo 0.a: obsolescencia de la deuda | Rama de la fase 1 |
| 5 | Arreglo 0.b: extensión del panel | Rama de la fase 1 |
| 6 | Una empresa de principio a fin | Tras 4 y 5 |
| 7 | Universo completo | Tras 4 y 5 |

La matemática de la fase 2 se puede construir y validar **hoy**, sin esperar al
arreglo de datos. Lo que no se puede es creerse los números que salgan de
aplicarla al panel actual.
