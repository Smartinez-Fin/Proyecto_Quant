"""Estadísticos móviles: la frontera temporal del modelo.

Este es **el único módulo de la fase 2 que conoce fechas**, y por tanto el único
sitio donde el principio I se puede romper. Todo lo demás —las fórmulas, la
iteración, la orquestación— recibe ventanas ya construidas y confía en que estén
bien construidas. Por eso la prueba de mutación obligatoria de SC-011 apunta
exactamente aquí: si desplazar la ventana un día hacia el futuro no hace fallar
pruebas, el proyecto no tiene ninguna defensa real contra la fuga de información.

**Referencia temporal**: la ventana de estimación del día `t` está cerrada por la
derecha e **incluye** `t`. Son `VENTANA_VOLATILIDAD + 1` observaciones de precio,
de las que salen `VENTANA_VOLATILIDAD` log-retornos, y **ninguna de sus fechas es
posterior a `t`**.
"""

from __future__ import annotations

from datetime import date
from typing import Sequence

import numpy as np

from src import config

#: Array de enteros, para los saltos de calendario.
IntArray = np.ndarray


# --------------------------------------------------------------------------
# Ventana de estimación
# --------------------------------------------------------------------------


def validar_orden_estricto(fechas: Sequence[date], empresa: str = "") -> None:
    """Comprueba que las fechas van en orden ascendente estricto.

    `indices_ventana` usa búsqueda binaria y da por supuesto este orden. Si la
    serie llegara desordenada, la búsqueda devolvería posiciones arbitrarias y
    la ventana podría incluir fechas posteriores al día estimado **sin que nada
    lo delatara**. Es una fuga de información silenciosa, así que se comprueba
    de forma explícita.

    Se llama **una vez por empresa**, no en cada ventana: la comprobación es
    lineal y dentro del bucle multiplicaría el coste por el número de días.

    Raises:
        ValueError: si hay dos fechas iguales o alguna menor que la anterior.
    """
    arreglo = np.asarray(fechas)
    if arreglo.size < 2:
        return
    if not np.all(arreglo[1:] > arreglo[:-1]):
        detalle = f" en {empresa}" if empresa else ""
        raise ValueError(
            f"la serie de fechas{detalle} no está en orden ascendente estricto"
        )


def indices_ventana(
    fechas: Sequence[date],
    fecha_fin: date,
    ventana: int = config.VENTANA_VOLATILIDAD,
) -> slice | None:
    """Rebanada de la ventana de estimación que **termina** en `fecha_fin`.

    Referencia temporal: `fecha_fin`. La rebanada contiene `ventana + 1`
    observaciones, de las que salen `ventana` log-retornos, y la última
    corresponde exactamente a `fecha_fin`.

    PRINCIPIO I: el límite superior de la rebanada es `posicion + 1`, es decir
    `fecha_fin` incluida y **nada después**. Desplazarlo a `posicion + 2` es la
    mutación de SC-011 y tiene que hacer fallar pruebas.

    Antes de devolverla se comprueba que la ventana está en orden ascendente
    estricto, de modo que una serie corrompida no pueda producir una ventana con
    fechas fuera de sitio.

    Args:
        fechas: fechas de la serie, en orden ascendente estricto. Se da por
            supuesto; se comprueba con `validar_orden_estricto`.
        fecha_fin: día que se está estimando. Debe existir en `fechas`.
        ventana: número de log-retornos que debe tener la ventana.

    Returns:
        La rebanada, o `None` si no hay suficientes observaciones anteriores.
        `None` significa «ventana incompleta», que es un motivo de descarte
        legítimo (FR-011), y se distingue a propósito del error de pedir un día
        que no cotizó.

    Raises:
        ValueError: si `fecha_fin` no está en `fechas`, o si `ventana` no es
            positiva.
    """
    if ventana < 1:
        raise ValueError(f"la ventana debe ser positiva, se recibió {ventana}")

    arreglo = np.asarray(fechas)
    posicion = int(np.searchsorted(arreglo, fecha_fin))
    if posicion >= arreglo.size or arreglo[posicion] != fecha_fin:
        raise ValueError(
            f"{fecha_fin} no está en la serie de fechas: no se puede estimar un "
            "día que no cotizó"
        )

    inicio = posicion - ventana
    if inicio < 0:
        return None

    # Se comprueba que la ventana que se va a devolver está realmente ordenada.
    # No es redundante con `validar_orden_estricto`: esta verifica exactamente
    # el tramo que se usa, de modo que una serie corrompida no puede producir
    # una ventana con fechas fuera de sitio aunque nadie haya validado la serie
    # completa. El coste es una comparación vectorizada sobre 253 elementos.
    tramo = arreglo[inicio : posicion + 1]
    if not np.all(tramo[1:] > tramo[:-1]):
        raise ValueError(
            f"la ventana que termina en {fecha_fin} no está en orden ascendente "
            "estricto: la serie está desordenada y la ventana no sería fiable"
        )

    return slice(inicio, posicion + 1)


# --------------------------------------------------------------------------
# Huecos de calendario
# --------------------------------------------------------------------------


def saltos_de_cotizacion(
    fechas: Sequence[date],
    calendario: Sequence[date] | None = None,
) -> IntArray:
    """Días de cotización que abarca cada log-retorno consecutivo.

    Vale 1 cuando los dos días son consecutivos en el calendario de mercado. Un
    valor mayor indica un **hueco** en la serie de la empresa: faltan días que
    el mercado sí tuvo, y el retorno que los salta abarca más de un día
    (FR-018).

    Args:
        fechas: fechas de la ventana, ascendentes.
        calendario: calendario de mercado de referencia, normalmente la unión de
            las fechas de todos los tickers del panel. Sin él no hay forma de
            distinguir un festivo de un dato que falta, así que si se omite se
            **supone que no hay huecos** y se devuelven todos unos.

    Returns:
        Array de `len(fechas) - 1` enteros positivos.

    Raises:
        ValueError: si alguna fecha no está en el calendario de referencia.
    """
    arreglo = np.asarray(fechas)
    if arreglo.size < 2:
        return np.ones(0, dtype=int)

    if calendario is None:
        return np.ones(arreglo.size - 1, dtype=int)

    referencia = np.asarray(calendario)
    posiciones = np.searchsorted(referencia, arreglo)
    fuera = (posiciones >= referencia.size) | (
        referencia[np.minimum(posiciones, referencia.size - 1)] != arreglo
    )
    if np.any(fuera):
        ausente = arreglo[fuera][0]
        raise ValueError(
            f"{ausente} no está en el calendario de mercado de referencia"
        )
    return np.diff(posiciones).astype(int)


# --------------------------------------------------------------------------
# Momentos
# --------------------------------------------------------------------------


def log_retornos(valores: np.ndarray) -> np.ndarray:
    """Log-retornos de una serie: `ln(x_t / x_{t−1})`.

    Devuelve `n − 1` elementos. Exige que la serie sea estrictamente positiva,
    porque el logaritmo de un precio o de un valor de activos no positivo no
    está definido.
    """
    serie = np.asarray(valores, dtype=float)
    if serie.size < 2:
        raise ValueError(
            f"hacen falta al menos dos observaciones, se recibieron {serie.size}"
        )
    if not np.all(np.isfinite(serie)):
        raise ValueError("la serie tiene valores no finitos")
    if np.any(serie <= 0.0):
        raise ValueError(
            f"la serie tiene valores no positivos: mínimo {float(np.min(serie)):.6g}"
        )
    return np.diff(np.log(serie))


def _saltos_validados(retornos: np.ndarray, saltos: IntArray | None) -> np.ndarray:
    """Normaliza el argumento de saltos y comprueba su forma."""
    if saltos is None:
        return np.ones(retornos.size, dtype=float)
    arreglo = np.asarray(saltos, dtype=float)
    if arreglo.size != retornos.size:
        raise ValueError(
            f"hay {retornos.size} retornos y {arreglo.size} saltos: no cuadran"
        )
    if np.any(arreglo < 1):
        raise ValueError("un salto de cotización no puede ser menor que un día")
    return arreglo


def volatilidad_anualizada(
    valores: np.ndarray,
    saltos: IntArray | None = None,
) -> tuple[float, int]:
    """Desviación típica anualizada de los log-retornos de la serie.

    Bajo lognormalidad, un log-retorno que abarca `Δ` días tiene varianza
    `Δ·σ²`. Cada retorno entra por tanto normalizado como `r / √Δ`, que es el
    equivalente de un día y tiene varianza `σ²` (FR-018, D-06). Con una serie
    sin huecos todos los `Δ` valen 1 y la normalización no cambia nada.

    Se usa la desviación típica **de muestra** (`ddof=1`): la media de los
    retornos se estima de los mismos datos, así que dividir por `n` subestimaría
    la varianza.

    La anualización usa `DIAS_COTIZACION_ANIO = 252` y no 365, porque la
    desviación se mide sobre días de mercado (D-05).

    Returns:
        La pareja `(sigma_anualizada, retornos_con_salto_mayor_que_uno)`. El
        segundo valor va al diagnóstico: si deja de ser cero, conviene saberlo
        por los datos y no por sorpresa.
    """
    retornos = log_retornos(valores)
    if retornos.size < 2:
        raise ValueError(
            "hacen falta al menos dos retornos para estimar una desviación típica"
        )
    pasos = _saltos_validados(retornos, saltos)
    normalizados = retornos / np.sqrt(pasos)
    diaria = float(np.std(normalizados, ddof=1))
    return diaria * np.sqrt(config.DIAS_COTIZACION_ANIO), int(np.sum(pasos > 1))


def deriva_anualizada(
    valores: np.ndarray,
    saltos: IntArray | None = None,
) -> float:
    """Media anualizada de los log-retornos de la serie.

    Se estima como `Σr / ΣΔ`, es decir el log-retorno total dividido por los
    días de cotización que realmente transcurrieron. Bajo lognormalidad es el
    estimador de máxima verosimilitud de la deriva diaria, y con una serie sin
    huecos coincide exactamente con `ln(x_final / x_inicial) / n`.

    Nótese que la normalización es `r / Δ` y no `r / √Δ` como en la
    volatilidad: son dos momentos distintos y cada uno tiene su propio factor.
    Usar el mismo en los dos es un error fácil de cometer y difícil de ver.

    La anualización multiplica por `DIAS_COTIZACION_ANIO = 252`.
    """
    retornos = log_retornos(valores)
    pasos = _saltos_validados(retornos, saltos)
    diaria = float(np.sum(retornos) / np.sum(pasos))
    return diaria * config.DIAS_COTIZACION_ANIO
