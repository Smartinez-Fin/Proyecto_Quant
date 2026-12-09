"""Ensamblado del panel diario de insumos del modelo Merton/KMV.

Es el entregable de la fase 1 y la entrada de la fase 2. Para cada empresa y
cada día de cotización reúne:

- `E`: patrimonio de mercado, igual al cierre **sin ajustar por dividendos**
  multiplicado por las acciones en circulación ya expresadas en la base de la
  serie de precios.
- `D`: punto de default KMV, igual a la deuda de corto plazo más la mitad de la
  de largo plazo.
- `r_anual`: tasa libre de riesgo de ese día.

El índice de fechas sale de la **serie de precios**, no de un calendario: así
los festivos de bolsa quedan excluidos sin mantener una lista de festivos, que
es justo lo que dice el supuesto de "días hábiles" de la especificación. Y como
los precios se descargan desde `VENTANA_INICIO_CALCULO`, el panel abarca un año
más que el estudio; la columna `en_ventana_estudio` separa las dos cosas.

Las columnas `filed_deuda`, `end_deuda`, `filed_acciones` y `factor_split` se
conservan a propósito: convierten el cumplimiento del principio I y del ajuste
de divisiones en algo **comprobable por consulta** en lugar de algo en lo que
hay que confiar.

`end_deuda` responde a una pregunta distinta de `filed_deuda`, y hace falta
porque las dos juntas son las que delatan un dato **congelado**. `filed_deuda`
dice cuándo se publicó el balance que se está usando, lo que basta para el
principio I. `end_deuda` dice a qué cierre contable corresponde, que es lo que
permite medir su antigüedad. Un dato de 2010 publicado en 2010 cumple el
principio I sin problema y sigue siendo inservible en 2024: eso es exactamente
lo que pasó con la deuda de FedEx y de Estée Lauder. Es el **más antiguo de los
dos componentes** de la deuda, porque la antigüedad de `D` la marca el peor.
"""

from __future__ import annotations

import pandas as pd

from src import config
from src.errores import ConfiguracionInvalida, ValorImposible
from src.modelos import Hecho
from src.splits import ajustar_acciones
from src.vigencia import serie_vigente

#: Columnas del panel, en el orden del contrato de esquemas.
COLUMNAS_PANEL = (
    "fecha",
    "ticker",
    "E",
    "D",
    "r_anual",
    "cierre_ajustado",
    "acciones_ajustadas",
    "deuda_corto",
    "deuda_largo",
    "filed_deuda",
    "end_deuda",
    "filed_acciones",
    "factor_split",
    "en_ventana_estudio",
)

#: Conceptos contables que el panel necesita de cada empresa.
CONCEPTOS = ("deuda_corto", "deuda_largo", "acciones")


def _hechos_de(hechos: pd.DataFrame, cik: str, concepto: str) -> list[Hecho]:
    """Extrae los hechos de una empresa y un concepto como lista de `Hecho`."""
    filtrados = hechos[(hechos["cik"] == cik) & (hechos["concepto"] == concepto)]
    return [
        Hecho(
            end=fila.end,
            filed=fila.filed,
            valor=float(fila.valor),
            accn=str(getattr(fila, "accn", "")),
            etiqueta=str(getattr(fila, "etiqueta", "")),
            cik=cik,
            concepto=concepto,
        )
        for fila in filtrados.itertuples()
    ]


def _validar_entradas(
    hechos: pd.DataFrame,
    precios: pd.DataFrame,
    tasas: pd.DataFrame,
    universo: pd.DataFrame,
) -> None:
    """Comprueba que cada tabla trae las columnas que el panel necesita."""
    requeridas = {
        "hechos": (hechos, ("cik", "concepto", "end", "filed", "valor")),
        "precios": (precios, ("fecha", "ticker", "cierre", "cierre_ajustado")),
        "tasas": (tasas, ("fecha", "r_anual")),
        "universo": (universo, ("ticker", "cik")),
    }
    for nombre, (tabla, columnas) in requeridas.items():
        faltan = [c for c in columnas if c not in tabla.columns]
        if faltan:
            raise ConfiguracionInvalida(
                f"la tabla {nombre!r} no tiene las columnas {faltan}"
            )


def _serie_de_concepto(
    hechos: pd.DataFrame,
    cik: str,
    concepto: str,
    fechas: list,
    ticker: str,
) -> pd.DataFrame:
    """Serie diaria vigente de un concepto, o vacía si no hay hechos."""
    lista = _hechos_de(hechos, cik, concepto)
    if not lista:
        return pd.DataFrame(columns=["fecha", "valor", "end", "filed"])
    serie = serie_vigente(lista, fechas)
    serie["ticker"] = ticker
    return serie


def construir_panel(
    hechos: pd.DataFrame,
    precios: pd.DataFrame,
    divisiones: pd.DataFrame,
    tasas: pd.DataFrame,
    universo: pd.DataFrame,
) -> pd.DataFrame:
    """Construye el panel diario a partir de las cuatro fuentes.

    Args:
        hechos: observaciones contables con `cik`, `concepto`, `end`, `filed`
            y `valor`, tal como salen de la SEC y sin transformar.
        precios: precios en formato largo con las dos series.
        divisiones: divisiones de acciones con `ticker`, `fecha` y `factor`.
        tasas: tasa libre de riesgo diaria con `fecha` y `r_anual`.
        universo: empresas a procesar, con `ticker` y `cik`.

    Returns:
        El panel con las columnas de `COLUMNAS_PANEL`, ordenado por fecha y
        empresa.

        **Una fecha a la que le falte cualquier insumo no genera fila.** No se
        rellena con ceros ni se interpola (FR-012): una fila ausente dice "aquí
        no había dato", que es distinto de "aquí el dato era cero".

    Raises:
        ConfiguracionInvalida: si a alguna tabla de entrada le faltan columnas.
        ValorImposible: si algún valor del resultado es imposible —deuda
            negativa, patrimonio no positivo— o si alguna fila usara
            información publicada después de su propia fecha.

            Esta última comprobación se hace **dentro de la función** y no solo
            en las pruebas: es el principio I, y conviene que el código se
            niegue a emitir una fila con fuga temporal aunque un cambio futuro
            rompa la lógica de vigencia.
    """
    _validar_entradas(hechos, precios, tasas, universo)

    tasas_por_fecha = tasas.set_index("fecha")["r_anual"]
    bloques: list[pd.DataFrame] = []

    for empresa in universo.itertuples():
        ticker = str(empresa.ticker)
        cik = str(empresa.cik)

        del_ticker = precios[precios["ticker"] == ticker]
        if del_ticker.empty:
            continue
        fechas = sorted(del_ticker["fecha"].unique())

        series = {
            concepto: _serie_de_concepto(hechos, cik, concepto, fechas, ticker)
            for concepto in CONCEPTOS
        }
        if any(serie.empty for serie in series.values()):
            # Sin uno de los tres conceptos no hay nada que ensamblar para
            # esta empresa. El informe de cobertura lo reportara (FR-016).
            continue

        acciones = ajustar_acciones(
            series["acciones"].rename(columns={"valor": "valor"}), divisiones
        )

        bloque = (
            del_ticker[["fecha", "ticker", "cierre", "cierre_ajustado"]]
            .merge(
                series["deuda_corto"][["fecha", "valor", "filed", "end"]].rename(
                    columns={
                        "valor": "deuda_corto",
                        "filed": "filed_deuda",
                        "end": "end_corto",
                    }
                ),
                on="fecha",
                how="inner",
            )
            .merge(
                series["deuda_largo"][["fecha", "valor", "end"]].rename(
                    columns={"valor": "deuda_largo", "end": "end_largo"}
                ),
                on="fecha",
                how="inner",
            )
            .merge(
                acciones[["fecha", "acciones_ajustadas", "factor_split", "filed"]]
                .rename(columns={"filed": "filed_acciones"}),
                on="fecha",
                how="inner",
            )
        )
        bloque["r_anual"] = bloque["fecha"].map(tasas_por_fecha)
        bloque = bloque[bloque["r_anual"].notna()]
        if bloque.empty:
            continue

        # El más antiguo de los dos componentes: la antigüedad de D la marca el
        # peor de los dos, no su promedio.
        bloque["end_deuda"] = bloque["end_corto"].where(
            bloque["end_corto"] <= bloque["end_largo"], bloque["end_largo"]
        )

        # El panel abarca más que el estudio: el año previo es calentamiento de
        # la ventana de volatilidad de la fase 2 (FR-025). Esta columna separa
        # las dos cosas, de modo que la cobertura siga midiéndose sobre el
        # estudio y la fase 2 sepa qué días debe publicar.
        bloque["en_ventana_estudio"] = bloque["fecha"] >= config.VENTANA_INICIO

        bloque["E"] = bloque["cierre"] * bloque["acciones_ajustadas"]
        bloque["D"] = (
            bloque["deuda_corto"]
            + config.COEFICIENTE_DEUDA_LARGO * bloque["deuda_largo"]
        )
        bloques.append(bloque[list(COLUMNAS_PANEL)])

    if not bloques:
        return pd.DataFrame(columns=list(COLUMNAS_PANEL))

    panel = pd.concat(bloques, ignore_index=True)
    panel = panel.drop_duplicates(subset=["fecha", "ticker"], keep="first")
    panel = panel.sort_values(["fecha", "ticker"], ignore_index=True)

    _validar_panel(panel)
    return panel


def _validar_panel(panel: pd.DataFrame) -> None:
    """Comprueba las invariantes del panel antes de devolverlo.

    Raises:
        ValorImposible: ante una fuga temporal, una deuda negativa o un
            patrimonio no positivo.
    """
    if panel.empty:
        return

    fuga = panel[
        (panel["filed_deuda"] > panel["fecha"])
        | (panel["filed_acciones"] > panel["fecha"])
    ]
    if not fuga.empty:
        primera = fuga.iloc[0]
        raise ValorImposible(
            f"fuga temporal: {len(fuga)} fila(s) usan datos publicados "
            f"despues de su fecha. La primera usa deuda publicada el "
            f"{primera['filed_deuda']} y acciones del "
            f"{primera['filed_acciones']}",
            empresa=str(primera["ticker"]),
            cuando=str(primera["fecha"]),
        )

    negativas = panel[(panel["deuda_corto"] < 0) | (panel["deuda_largo"] < 0)]
    if not negativas.empty:
        raise ValorImposible(
            f"hay {len(negativas)} fila(s) con deuda negativa",
            empresa=", ".join(sorted(negativas["ticker"].unique())),
            cuando=str(negativas["fecha"].min()),
        )

    no_positivo = panel[panel["E"] <= 0]
    if not no_positivo.empty:
        raise ValorImposible(
            f"hay {len(no_positivo)} fila(s) con patrimonio no positivo",
            empresa=", ".join(sorted(no_positivo["ticker"].unique())),
            cuando=str(no_positivo["fecha"].min()),
        )
