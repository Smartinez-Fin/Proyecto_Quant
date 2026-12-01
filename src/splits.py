"""Ajuste de las acciones en circulación por divisiones de acciones.

Las dos fuentes del proyecto expresan las acciones en bases distintas:

- La **serie de precios** llega ya ajustada a la base vigente al final del
  periodo: NVIDIA cotiza a 94,78 el 2024-05-20 en la serie, cuando ese día
  valía unos 947 dólares.
- Los **datos contables de la SEC** declaran las acciones en la base vigente
  en cada informe, y **no se reexpresan**: 2.460 millones en mayo de 2024 y
  24.530 millones en agosto, por la división 10:1 de junio.

Multiplicar un precio de una base por un conteo de la otra da un patrimonio
diez veces menor, sin que nada falle: el panel sale completo y la cifra parece
plausible. De ahí FR-024 y FR-025, y de ahí que este módulo exista.

Son funciones puras, comprobables sin red.
"""

from __future__ import annotations

from datetime import date

import pandas as pd

from src.errores import ValorImposible

COLUMNAS_DIVISIONES = ("ticker", "fecha", "factor")


def _validar_divisiones(divisiones: pd.DataFrame) -> None:
    """Comprueba la forma y la validez de la tabla de divisiones.

    Raises:
        ValorImposible: si falta una columna, o si algún factor no es
            estrictamente positivo. Un factor de cero o negativo anularía el
            patrimonio de toda la serie anterior.
    """
    faltan = [c for c in COLUMNAS_DIVISIONES if c not in divisiones.columns]
    if faltan:
        raise ValorImposible(
            f"la tabla de divisiones no tiene las columnas {faltan}",
            cuando="validacion de divisiones",
        )
    if divisiones.empty:
        return
    if divisiones["factor"].isna().any():
        raise ValorImposible(
            "hay divisiones con factor vacio",
            cuando="validacion de divisiones",
        )
    malos = divisiones[divisiones["factor"] <= 0]
    if not malos.empty:
        raise ValorImposible(
            f"hay {len(malos)} division(es) con factor no positivo",
            empresa=", ".join(sorted(malos["ticker"].astype(str).unique())),
            cuando="validacion de divisiones",
        )


def factor_acumulado(
    divisiones: pd.DataFrame, ticker: str, desde: date | pd.Timestamp
) -> float:
    """Factor por el que hay que multiplicar un conteo de acciones de `desde`.

    Es el producto de los factores de todas las divisiones de esa empresa con
    fecha **estrictamente posterior** a `desde`.

    Args:
        divisiones: tabla con `ticker`, `fecha` y `factor`.
        ticker: empresa.
        desde: la fecha a la que se refiere el conteo de acciones, es decir el
            campo `end` del hecho contable. **No es `filed`**: el conteo está
            expresado en la base vigente en la fecha a la que dice referirse,
            no en la fecha en que se publicó (D-03).

    Returns:
        El factor acumulado, o `1.0` si no hay divisiones posteriores.

        Las divisiones inversas (una acción nueva por cada diez antiguas)
        llegan con factor menor que uno, y la misma multiplicación las corrige
        sin ningún caso especial.

    Note:
        Una empresa ausente de la tabla devuelve `1.0`, porque la tabla solo
        contiene las empresas que dividieron. **Eso es correcto únicamente si
        la tabla está completa**: un ticker mal escrito daría también `1.0` sin
        avisar. Verificar que la descarga cubrió todas las empresas es
        responsabilidad de quien llama (ver D-12), y
        :func:`saltos_sospechosos` es la red de seguridad independiente.

    Raises:
        ValorImposible: si la tabla está malformada o tiene factores no
            positivos.
    """
    _validar_divisiones(divisiones)
    if divisiones.empty:
        return 1.0

    corte = pd.Timestamp(desde)
    fechas = pd.to_datetime(divisiones["fecha"])
    posteriores = divisiones[(divisiones["ticker"] == ticker) & (fechas > corte)]
    if posteriores.empty:
        return 1.0
    return float(posteriores["factor"].prod())


def ajustar_acciones(
    acciones: pd.DataFrame, divisiones: pd.DataFrame
) -> pd.DataFrame:
    """Expresa cada conteo de acciones en la base de la serie de precios.

    Args:
        acciones: debe traer `ticker`, `end` y `valor`. Las demás columnas se
            conservan intactas, de modo que se puede pasar directamente la
            salida de :func:`src.vigencia.serie_vigente` con su columna de
            empresa añadida.
        divisiones: tabla con `ticker`, `fecha` y `factor`.

    Returns:
        Una copia de `acciones` con dos columnas añadidas:

        - `factor_split`: el factor aplicado a esa fila.
        - `acciones_ajustadas`: el conteo ya en la base de los precios.

        `factor_split` no es decorativa: deja el ajuste auditable por consulta
        en lugar de obligar a confiar en que el código lo hizo bien (FR-025).

    Raises:
        ValorImposible: si faltan columnas, si algún conteo no es positivo, o
            si la tabla de divisiones está malformada.
    """
    faltan = [c for c in ("ticker", "end", "valor") if c not in acciones.columns]
    if faltan:
        raise ValorImposible(
            f"la tabla de acciones no tiene las columnas {faltan}",
            cuando="ajuste por divisiones",
        )

    resultado = acciones.copy()
    if resultado.empty:
        resultado["factor_split"] = pd.Series(dtype="float64")
        resultado["acciones_ajustadas"] = pd.Series(dtype="float64")
        return resultado

    no_positivas = resultado[resultado["valor"] <= 0]
    if not no_positivas.empty:
        raise ValorImposible(
            f"hay {len(no_positivas)} conteo(s) de acciones no positivos",
            empresa=", ".join(sorted(no_positivas["ticker"].astype(str).unique())),
            cuando="ajuste por divisiones",
        )

    resultado["factor_split"] = [
        factor_acumulado(divisiones, fila.ticker, fila.end)
        for fila in resultado.itertuples()
    ]
    resultado["acciones_ajustadas"] = resultado["valor"] * resultado["factor_split"]
    return resultado


def saltos_sospechosos(
    acciones_ajustadas: pd.DataFrame, umbral: float = 0.5
) -> pd.DataFrame:
    """Busca cambios de conteo demasiado grandes tras el ajuste.

    Es la **red de seguridad independiente de la fuente**. Una empresa no
    cambia su número de acciones en más de la mitad de un trimestre al
    siguiente por emisiones o recompras; si ocurre tras el ajuste, lo más
    probable es que falte una división o que se haya aplicado dos veces.

    Importa que esta comprobación no dependa de la tabla de divisiones: si la
    fuente omitió una división, la tabla no lo delata, pero el salto sí
    (D-12).

    Args:
        acciones_ajustadas: salida de :func:`ajustar_acciones`, que debe traer
            `ticker`, `end` y `acciones_ajustadas`.
        umbral: variación relativa a partir de la cual se reporta. Por defecto
            0,5, es decir un 50 %.

    Returns:
        Las filas sospechosas, con la columna `variacion` añadida. Un
        DataFrame vacío significa que no se detectó ninguna anomalía.

        **Devuelve las filas en lugar de lanzar una excepción** a propósito:
        decidir si una empresa se descarta es del analista, no de esta
        función (FR-016).
    """
    faltan = [
        c
        for c in ("ticker", "end", "acciones_ajustadas")
        if c not in acciones_ajustadas.columns
    ]
    if faltan:
        raise ValorImposible(
            f"la tabla ajustada no tiene las columnas {faltan}",
            cuando="busqueda de saltos",
        )
    if acciones_ajustadas.empty:
        return acciones_ajustadas.assign(variacion=pd.Series(dtype="float64"))

    orden = acciones_ajustadas.sort_values(["ticker", "end"]).copy()
    previo = orden.groupby("ticker")["acciones_ajustadas"].shift(1)
    orden["variacion"] = (orden["acciones_ajustadas"] / previo - 1).abs()
    return orden[orden["variacion"] > umbral]
