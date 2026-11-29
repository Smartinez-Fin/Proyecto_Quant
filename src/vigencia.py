"""Vigencia temporal de los datos contables: qué se sabía en cada fecha.

Este módulo sostiene el **principio I de la constitución** (sin look-ahead
bias). La tesis del proyecto es que el mercado accionario anticipa el deterioro
crediticio antes que las agencias; una sola fuga de información futura produce
exactamente esa apariencia de anticipación sin que sea real.

Son funciones puras: entran listas y fechas, salen datos. Sin red, sin disco y
sin consultar el reloj, de modo que se pueden probar de forma exhaustiva.
"""

from __future__ import annotations

from datetime import date
from typing import Iterable, Sequence

import pandas as pd

from src.modelos import Hecho


def valor_vigente(hechos: Sequence[Hecho], fecha: date) -> Hecho | None:
    """Devuelve el hecho que estaba vigente en `fecha`, o `None`.

    El algoritmo, en tres pasos:

    1. Se descarta todo hecho con `filed` posterior a `fecha`. Sin excepciones.
    2. De cada periodo (`end`) se conserva el de `filed` más reciente: así, si
       un periodo se republicó corregido, se usa la versión que existía en
       `fecha` y no la posterior (FR-006).
    3. De los que quedan se devuelve el de `end` más reciente, que es el
       balance más fresco ya publicado (FR-005).

    Args:
        hechos: hechos de un mismo concepto y una misma empresa.
        fecha: día para el que se quiere saber qué dato era conocido.

    Returns:
        El hecho vigente, o `None` si en esa fecha no se había publicado
        ninguno. **No extrapola hacia atrás** (FR-011): que un dato no
        existiera aún es información, no un hueco que rellenar.
    """
    publicados = [h for h in hechos if h.filed <= fecha]
    if not publicados:
        return None

    # Paso 2: por periodo, la publicación más reciente conocida en `fecha`.
    # El desempate por `accn` hace el resultado determinista cuando dos
    # publicaciones comparten fecha; sin él, el resultado dependeria del orden
    # en que llegaran los datos y los tests serian inestables.
    mejor_por_periodo: dict[date, Hecho] = {}
    for h in publicados:
        previo = mejor_por_periodo.get(h.end)
        if previo is None or (h.filed, h.accn) > (previo.filed, previo.accn):
            mejor_por_periodo[h.end] = h

    # Paso 3: el periodo más reciente de entre los disponibles.
    return max(mejor_por_periodo.values(), key=lambda h: (h.end, h.filed, h.accn))


def serie_vigente(hechos: Sequence[Hecho], fechas: Iterable[date]) -> pd.DataFrame:
    """Construye la serie diaria de un concepto a lo largo de varias fechas.

    Args:
        hechos: hechos de un mismo concepto y una misma empresa.
        fechas: días para los que se quiere el valor vigente, en cualquier
            orden; el resultado sale ordenado por fecha.

    Returns:
        Un DataFrame con una fila por fecha **que tenga dato**, y las columnas
        `fecha`, `valor`, `end`, `filed`, `accn` y `etiqueta`.

        Las fechas sin dato **no generan fila**: no se rellenan con ceros ni se
        interpolan (FR-012). Una fila ausente significa "aquí no había dato",
        que es distinto de "aquí el dato era cero".

        Las columnas `end`, `filed` y `accn` no son decorativas: permiten
        comprobar por consulta que ninguna fila usa información futura, en
        lugar de confiar en que el código lo hizo bien (SC-003).
    """
    filas = []
    for fecha in sorted(fechas):
        vigente = valor_vigente(hechos, fecha)
        if vigente is None:
            continue
        filas.append(
            {
                "fecha": fecha,
                "valor": vigente.valor,
                "end": vigente.end,
                "filed": vigente.filed,
                "accn": vigente.accn,
                "etiqueta": vigente.etiqueta,
            }
        )

    if not filas:
        return pd.DataFrame(
            columns=["fecha", "valor", "end", "filed", "accn", "etiqueta"]
        )
    return pd.DataFrame(filas)
