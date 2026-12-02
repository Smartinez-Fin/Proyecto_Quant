"""Iteración de Vassalou & Xing (2004) sobre una ventana de estimación.

El problema que resuelve: para despejar el valor de los activos `V` de la
ecuación de Merton hace falta conocer su volatilidad `σ_V`, pero `σ_V` solo se
puede calcular **después** de tener la serie de `V`. La iteración cierra ese
círculo: arranca de una aproximación, resuelve la ventana entera, recalcula
`σ_V` con los log-retornos obtenidos, y repite hasta que `σ_V` deja de moverse.

Es la única parte con estado de la fase, y está aislada precisamente por eso:
permite forzar la no convergencia con datos construidos a mano, sin tener que
encontrar una empresa real que no converja.

**Referencia temporal**: ninguna. Esta función no conoce fechas. Confía en que
la ventana que recibe haya sido construida por `volatilidad.indices_ventana`, que
es quien garantiza que no incluye información posterior al día estimado.
"""

from __future__ import annotations

from typing import NamedTuple

import numpy as np

from src import config, formulas, volatilidad

#: Motivos que esta iteración puede devolver. El catálogo completo de motivos de
#: descarte vive en `src/merton.py`; aquí solo están los que nacen del bucle.
MOTIVO_NO_CONVERGIO = "no_convergio"
MOTIVO_VOLATILIDAD_NULA = "volatilidad_activos_nula"


class ResultadoIteracion(NamedTuple):
    """Resultado de la iteración sobre una ventana de estimación.

    Attributes:
        sigma_v: volatilidad de activos anualizada, o `nan` si no se obtuvo una
            estimación utilizable.
        valores: serie de valores de activos de la ventana, resuelta con el
            `sigma_v` final para que las dos cosas sean mutuamente consistentes.
        mu: deriva anualizada de los log-retornos de `valores`, o `nan`.
        iteraciones: iteraciones exteriores consumidas.
        convergio: `True` solo si la variación final bajó de la tolerancia **y**
            la volatilidad resultante es utilizable.
        variacion_final: `|σ_V^(k+1) − σ_V^(k)|` del último paso.
        residuo_maximo: mayor error relativo de la verificación por sustitución
            en la ventana, `max |E(V) − E_obs| / E_obs` (FR-007).
        retornos_multidia: retornos de la ventana que abarcaban más de un día.
        motivo: cadena vacía si convergió; si no, el motivo de descarte que
            `merton.py` debe registrar. Se devuelve desde aquí para que quien
            llama no tenga que deducirlo del estado.
    """

    sigma_v: float
    valores: np.ndarray
    mu: float
    iteraciones: int
    convergio: bool
    variacion_final: float
    residuo_maximo: float
    retornos_multidia: int
    motivo: str = ""


def sigma_inicial(
    sigma_patrimonio: float,
    patrimonio: float,
    punto_default: float,
) -> float:
    """Punto de partida de la iteración: `σ_E · E / (E + D)`.

    Fijado por la constitución, que no admite improvisar aquí. La intuición: el
    patrimonio es la parte apalancada de los activos, así que su volatilidad es
    mayor que la de los activos en proporción al apalancamiento; deshacer esa
    proporción da una primera aproximación de `σ_V`.

    `E` y `D` son los **del día que se está estimando**, es decir el último de la
    ventana, porque es el que define el apalancamiento vigente en `t` (D-10).
    Al ser solo una semilla de un proceso que converge a un punto fijo, la
    elección afecta al número de iteraciones y no al resultado.

    Raises:
        ValueError: si el patrimonio no es positivo, si el punto de default es
            negativo, o si la volatilidad del patrimonio no es positiva.
    """
    if not np.isfinite(sigma_patrimonio) or sigma_patrimonio <= 0.0:
        raise ValueError(
            f"la volatilidad del patrimonio debe ser positiva, se recibió "
            f"{sigma_patrimonio!r}"
        )
    if not np.isfinite(patrimonio) or patrimonio <= 0.0:
        raise ValueError(
            f"el patrimonio debe ser positivo, se recibió {patrimonio!r}"
        )
    if not np.isfinite(punto_default) or punto_default < 0.0:
        raise ValueError(
            f"el punto de default no puede ser negativo, se recibió "
            f"{punto_default!r}"
        )
    return sigma_patrimonio * patrimonio / (patrimonio + punto_default)


def iterar_vassalou_xing(
    patrimonio: np.ndarray,
    punto_default: np.ndarray,
    tasa: np.ndarray,
    sigma_patrimonio: float,
    saltos: np.ndarray | None = None,
    horizonte: float = config.HORIZONTE_ANIOS,
    tolerancia: float = config.TOLERANCIA_SIGMA,
    iteraciones_maximas: int = config.ITERACIONES_MAXIMAS_SIGMA,
) -> ResultadoIteracion:
    """Itera hasta que la volatilidad de activos se estabiliza.

    En cada paso resuelve la ecuación de Merton **día a día de toda la ventana a
    la vez** y recalcula `σ_V` con los log-retornos de la serie obtenida.
    Termina cuando la variación entre dos iteraciones consecutivas baja de la
    tolerancia que fija la constitución.

    Al converger se vuelve a resolver la ventana con el `σ_V` final, de modo que
    el valor de activos publicado y su volatilidad sean consistentes entre sí y
    el residuo informado corresponda a los valores que de verdad se publican.
    Sin ese paso, la serie llevaría el `σ_V` de la última iteración y los `V` de
    la penúltima.

    **No devuelve la última aproximación como si fuera el resultado.** Si se
    agotan las iteraciones, `sigma_v` y `mu` salen `nan` y `motivo` dice por qué
    (FR-010).

    Args:
        patrimonio: patrimonio observado de cada día de la ventana, `E`.
        punto_default: umbral de default de cada día, `D`.
        tasa: tasa libre de riesgo de cada día, `r`.
        sigma_patrimonio: volatilidad anualizada del patrimonio, `σ_E`, estimada
            sobre la misma ventana.
        saltos: días de cotización que abarca cada retorno (FR-018). `None`
            supone que no hay huecos.
        horizonte: horizonte en años.
        tolerancia: variación máxima de `σ_V` para declarar convergencia.
        iteraciones_maximas: tope de iteraciones exteriores.

    Raises:
        ValueError: si la ventana está vacía, si las tres series no tienen la
            misma longitud, o si `sigma_patrimonio` no es positiva. Son errores
            de quien llama, no estados de los datos: `merton.py` comprueba esas
            condiciones antes y las registra como días descartados.
    """
    e = np.asarray(patrimonio, dtype=float)
    d = np.asarray(punto_default, dtype=float)
    r = np.asarray(tasa, dtype=float)
    if e.ndim != 1 or e.size < 3:
        raise ValueError(
            f"la ventana necesita al menos tres días, se recibieron {e.size}"
        )
    if not (e.shape == d.shape == r.shape):
        raise ValueError(
            f"las series de la ventana no coinciden en longitud: "
            f"E={e.shape}, D={d.shape}, r={r.shape}"
        )

    sigma = sigma_inicial(sigma_patrimonio, float(e[-1]), float(d[-1]))

    valores = np.array(e, dtype=float)
    residuos = np.zeros_like(e)
    variacion = float("inf")
    multidia = 0

    for iteracion in range(1, iteraciones_maximas + 1):
        if sigma < config.UMBRAL_VOLATILIDAD_MINIMA:
            # La iteración colapsó hacia una volatilidad que no se sostiene. No
            # es lo mismo que no converger, y el motivo tiene que distinguirlo.
            return ResultadoIteracion(
                sigma_v=float("nan"),
                valores=valores,
                mu=float("nan"),
                iteraciones=iteracion - 1,
                convergio=False,
                variacion_final=variacion,
                residuo_maximo=float(np.max(residuos)),
                retornos_multidia=multidia,
                motivo=MOTIVO_VOLATILIDAD_NULA,
            )

        valores, residuos = formulas.resolver_valor_activos(
            e, d, r, sigma, horizonte=horizonte
        )
        nueva, multidia = volatilidad.volatilidad_anualizada(valores, saltos)
        variacion = abs(nueva - sigma)
        sigma = nueva

        if variacion < tolerancia:
            if sigma < config.UMBRAL_VOLATILIDAD_MINIMA:
                return ResultadoIteracion(
                    sigma_v=float("nan"),
                    valores=valores,
                    mu=float("nan"),
                    iteraciones=iteracion,
                    convergio=False,
                    variacion_final=variacion,
                    residuo_maximo=float(np.max(residuos)),
                    retornos_multidia=multidia,
                    motivo=MOTIVO_VOLATILIDAD_NULA,
                )

            # Último despeje con el sigma final, para que V y sigma_V sean
            # consistentes y el residuo corresponda a lo que se publica.
            valores, residuos = formulas.resolver_valor_activos(
                e, d, r, sigma, horizonte=horizonte
            )
            return ResultadoIteracion(
                sigma_v=sigma,
                valores=valores,
                mu=volatilidad.deriva_anualizada(valores, saltos),
                iteraciones=iteracion,
                convergio=True,
                variacion_final=variacion,
                residuo_maximo=float(np.max(residuos)),
                retornos_multidia=multidia,
                motivo="",
            )

    return ResultadoIteracion(
        sigma_v=float("nan"),
        valores=valores,
        mu=float("nan"),
        iteraciones=iteraciones_maximas,
        convergio=False,
        variacion_final=variacion,
        residuo_maximo=float(np.max(residuos)),
        retornos_multidia=multidia,
        motivo=MOTIVO_NO_CONVERGIO,
    )
