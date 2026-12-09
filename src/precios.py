"""Descarga de precios diarios y divisiones de acciones.

Dos series, cada una para lo suyo (FR-023, D-05):

- `cierre` **sin ajustar por dividendos** alimenta el patrimonio de mercado,
  porque el patrimonio debe ser la capitalización real de ese día.
- `cierre_ajustado` alimenta la volatilidad del patrimonio, porque la
  volatilidad debe medir el retorno total.

Las dos llegan en la misma petición, así que tenerlas no cuesta nada.

El modo de fallo de esta fuente está documentado en D-12 y condiciona todo el
módulo: **yfinance devuelve un DataFrame vacío en lugar de lanzar una
excepción**, y se autodiagnostica mal diciendo que el ticker podría estar
excluido de cotización. Por eso aquí un vacío es un fallo, y por eso la
verosimilitud se comprueba **empresa por empresa**.
"""

from __future__ import annotations

from datetime import date
from functools import partial
from typing import Callable, NamedTuple

import pandas as pd

from src import config
from src.errores import ConfiguracionInvalida, FuenteInaccesible, ValorImposible

#: Transporte: recibe los tickers y el rango, y devuelve la tabla cruda con la
#: forma que entrega yfinance (columnas en índice de dos niveles).
Descargador = Callable[["list[str]", date, date], pd.DataFrame]

#: Columnas de primer nivel que la respuesta debe traer.
COLUMNAS_NECESARIAS = ("Close", "Adj Close", "Volume", "Stock Splits")

#: Cobertura mínima por empresa frente a los días laborables del rango.
COBERTURA_MINIMA_FUENTE = 0.85

#: Por debajo de estos días laborables no se comprueba la proporción: en una
#: ventana corta unos pocos festivos ya la harían fallar.
VENTANA_MINIMA_PARA_COBERTURA = 20

#: Variación relativa de precio a partir de la cual se pide revisión.
UMBRAL_SALTO = 0.4


class ResultadoPrecios(NamedTuple):
    """Lo que devuelve :func:`descargar_precios`.

    Se devuelven también los avisos en lugar de registrarlos en un estado
    global: así el orquestador puede incluirlos en el informe de cobertura y
    nada queda descartado en silencio (FR-015).
    """

    precios: pd.DataFrame
    divisiones: pd.DataFrame
    avisos: list[str]


def descargador_yfinance(
    tickers: list[str], inicio: date, fin: date, sesion=None
) -> pd.DataFrame:
    """Transporte real.

    Dos detalles verificados que no se pueden dejar implícitos:

    - **`auto_adjust=False` explícito**: el valor por defecto cambió entre
      versiones de yfinance y con él el significado de la columna `Close`
      (D-05). Dejarlo implícito haría que una actualización de la librería
      cambiara los resultados en silencio.
    - **Sesión de `requests`**: el transporte propio de yfinance 1.8
      (`curl_cffi`) agota el tiempo de espera en algunos entornos aunque la
      fuente responda con normalidad, y falla devolviendo vacío (D-12).
    """
    import requests
    import yfinance as yf

    if sesion is None:
        sesion = requests.Session()
        sesion.headers.update({"User-Agent": "Mozilla/5.0"})

    return yf.download(
        tickers,
        start=inicio.isoformat(),
        end=fin.isoformat(),
        auto_adjust=False,
        actions=True,
        progress=False,
        session=sesion,
    )


def _columnas_de(datos: pd.DataFrame, ticker: str) -> pd.DataFrame:
    """Extrae las columnas de una empresa.

    yfinance devuelve un índice de dos niveles **incluso con un solo ticker**
    (verificado en D-12), pero se contempla también el caso plano para no
    depender de ese detalle.
    """
    if isinstance(datos.columns, pd.MultiIndex):
        return datos.xs(ticker, axis=1, level=1)
    return datos


def descargar_precios(
    tickers: list[str],
    inicio: date | None = None,
    fin: date | None = None,
    sesion=None,
    descargar: Descargador | None = None,
) -> ResultadoPrecios:
    """Descarga precios y divisiones, y valida empresa por empresa.

    Args:
        tickers: empresas a descargar. Se piden **todas en una sola llamada**,
            no una por empresa, para reducir la probabilidad de que la fuente
            limite el acceso.
        inicio: primer día del rango.
        fin: último día del rango.
        sesion: sesión HTTP para el transporte real.
        descargar: transporte inyectable. Si es `None`, usa yfinance.

    Returns:
        Un :class:`ResultadoPrecios` con la tabla de precios en formato largo,
        la de divisiones y la lista de avisos.

    Raises:
        ConfiguracionInvalida: si no se pide ninguna empresa.
        FuenteInaccesible: si la respuesta viene vacía, si le faltan columnas,
            o si **alguna** empresa tiene una cobertura anómalamente baja.

            La comprobación por empresa es el punto importante: con 30
            empresas en una petición, 29 correctas bastan para que la tabla no
            esté vacía aunque una vuelva sin un solo dato. Se descubrió al
            generar los fixtures, cuando una empresa devolvió datos y la otra
            nada y la comprobación global no se activó (D-12).
        ValorImposible: si algún precio no es positivo (FR-013).
    """
    if not tickers:
        raise ConfiguracionInvalida("no se pidio ninguna empresa")

    # La ventana se resuelve aqui y no en el valor por defecto de la firma:
    # los valores por defecto se evalúan al importar el modulo, asi que
    # congelarian la configuracion y no habria forma de ajustarla.
    # Por omisión se descarga desde el inicio de CÁLCULO y no desde el del
    # estudio: la fase 2 estima la volatilidad sobre una ventana móvil de 252
    # días, así que sin el año previo el primer año del estudio quedaría sin
    # estimación (FR-025). El periodo publicado sigue siendo el del estudio.
    inicio = inicio or config.VENTANA_INICIO_CALCULO
    fin = fin or config.VENTANA_FIN

    # La sesión se ata al transporte real, de modo que todo descargador
    # cumple la misma firma de tres argumentos y los tests pasan una función
    # sencilla.
    transporte: Descargador = descargar or partial(
        descargador_yfinance, sesion=sesion
    )
    crudo = transporte(tickers, inicio, fin)

    if crudo is None or crudo.empty:
        raise FuenteInaccesible(
            "la fuente de precios devolvio una tabla vacia. No significa que "
            "no haya datos: significa que no se pudieron obtener (D-12)",
            cuando=f"{inicio} - {fin}",
        )

    nivel0 = {
        c[0] if isinstance(c, tuple) else c for c in crudo.columns
    }
    faltan = [c for c in COLUMNAS_NECESARIAS if c not in nivel0]
    if faltan:
        raise FuenteInaccesible(
            f"la respuesta no trae las columnas {faltan} pese a "
            "auto_adjust=False y actions=True",
            cuando=f"{inicio} - {fin}",
        )

    laborables = len(pd.bdate_range(inicio, fin))
    avisos: list[str] = []
    tablas: list[pd.DataFrame] = []

    for ticker in tickers:
        sub = _columnas_de(crudo, ticker)
        con_precio = int(sub["Close"].notna().sum())

        if con_precio == 0:
            raise FuenteInaccesible(
                "la fuente no devolvio ni un solo precio para esta empresa; "
                "con varias empresas a la vez el vacio global no se activa, "
                "asi que hay que comprobar empresa por empresa (D-12)",
                empresa=ticker,
                cuando=f"{inicio} - {fin}",
            )
        if (
            laborables >= VENTANA_MINIMA_PARA_COBERTURA
            and con_precio / laborables < COBERTURA_MINIMA_FUENTE
        ):
            raise FuenteInaccesible(
                f"la fuente devolvio {con_precio} de {laborables} dias "
                f"laborables ({con_precio / laborables:.0%}, minimo "
                f"{COBERTURA_MINIMA_FUENTE:.0%}); es un fallo de la fuente, "
                "no una empresa con poca historia",
                empresa=ticker,
                cuando=f"{inicio} - {fin}",
            )

        tabla = pd.DataFrame(
            {
                "fecha": [d.date() if hasattr(d, "date") else d for d in sub.index],
                "ticker": ticker,
                "cierre": sub["Close"].to_numpy(),
                "cierre_ajustado": sub["Adj Close"].to_numpy(),
                "volumen": sub["Volume"].to_numpy(),
                "division": sub["Stock Splits"].to_numpy(),
            }
        ).dropna(subset=["cierre", "cierre_ajustado"])
        tablas.append(tabla)

    largo = pd.concat(tablas, ignore_index=True)

    no_positivos = largo[(largo["cierre"] <= 0) | (largo["cierre_ajustado"] <= 0)]
    if not no_positivos.empty:
        raise ValorImposible(
            f"hay {len(no_positivos)} precio(s) no positivos",
            empresa=", ".join(sorted(no_positivos["ticker"].unique())),
            cuando=f"{inicio} - {fin}",
        )

    antes = len(largo)
    largo = largo.drop_duplicates(subset=["fecha", "ticker"], keep="first")
    duplicados = antes - len(largo)
    if duplicados:
        avisos.append(
            f"se eliminaron {duplicados} observacion(es) duplicadas de "
            "(fecha, ticker)"
        )

    largo = largo.sort_values(["fecha", "ticker"], ignore_index=True)

    divisiones = (
        largo.loc[largo["division"].fillna(0) != 0, ["ticker", "fecha", "division"]]
        .rename(columns={"division": "factor"})
        .sort_values(["ticker", "fecha"], ignore_index=True)
    )

    precios = largo.drop(columns=["division"])
    return ResultadoPrecios(precios=precios, divisiones=divisiones, avisos=avisos)


def saltos_sin_division(
    precios: pd.DataFrame, divisiones: pd.DataFrame, umbral: float = UMBRAL_SALTO
) -> pd.DataFrame:
    """Busca variaciones de precio grandes y señala si coinciden con una división.

    Sirve de alarma de calidad de datos. Conviene ser preciso sobre qué
    detecta y qué no, para no confiar en ella más de lo que merece:

    - La serie de precios llega **ya ajustada por divisiones**, así que una
      división correctamente tratada **no** produce ningún salto. Un salto que
      coincide con una división sugiere que la serie no se ajustó.
    - Un salto sin división puede ser real (una caída del 40 % en un día
      ocurre) o un dato corrupto. Por eso se reporta para revisión y no se
      aborta.
    - **La defensa real contra una división omitida está en
      :func:`src.splits.saltos_sospechosos`**, que mira el conteo de acciones.
      Si la fuente omitiera una división y ajustara los precios, aquí no se
      vería nada.

    Args:
        precios: tabla en formato largo con `fecha`, `ticker` y `cierre`.
        divisiones: tabla con `ticker` y `fecha`.
        umbral: variación relativa a partir de la cual se reporta.

    Returns:
        Las filas sospechosas, con `variacion` y `division_en_la_fecha`.
    """
    faltan = [c for c in ("fecha", "ticker", "cierre") if c not in precios.columns]
    if faltan:
        raise ValorImposible(
            f"la tabla de precios no tiene las columnas {faltan}",
            cuando="busqueda de saltos",
        )
    if precios.empty:
        return precios.assign(
            variacion=pd.Series(dtype="float64"),
            division_en_la_fecha=pd.Series(dtype="bool"),
        )

    orden = precios.sort_values(["ticker", "fecha"]).copy()
    previo = orden.groupby("ticker")["cierre"].shift(1)
    orden["variacion"] = (orden["cierre"] / previo - 1).abs()

    if divisiones is None or divisiones.empty:
        claves: set[tuple] = set()
    else:
        claves = set(zip(divisiones["ticker"], divisiones["fecha"]))
    orden["division_en_la_fecha"] = [
        (t, f) in claves for t, f in zip(orden["ticker"], orden["fecha"])
    ]

    return orden[orden["variacion"] > umbral]
