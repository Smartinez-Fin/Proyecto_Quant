"""Informe de cobertura: qué tiene y qué le falta a cada empresa.

Su razón de ser es FR-016: **ninguna empresa desaparece en silencio**. El
informe tiene una fila por cada empresa del universo, incluidas las que no
aportaron ni un solo día al panel, y en esas dice por qué.

Decidir si una empresa no apta se descarta o se investiga es del analista, no
de este módulo. Por eso marca y explica, pero no excluye.
"""

from __future__ import annotations

import pandas as pd

from src import config
from src.errores import ConfiguracionInvalida

#: Columnas del informe, en el orden del contrato de esquemas.
COLUMNAS_COBERTURA = (
    "ticker",
    "grupo",
    "dias_cubiertos",
    "dias_habiles",
    "pct_cobertura",
    "primer_dia",
    "ultimo_dia",
    "periodos_sin_deuda",
    "antiguedad_maxima_deuda",
    "fecha_peor_antiguedad",
    "dias_deuda_obsoleta",
    "pct_deuda_obsoleta",
    "etiquetas_usadas",
    "divisiones_aplicadas",
    "apta",
    "motivo_no_apta",
)

CONCEPTOS_DEUDA = ("deuda_corto", "deuda_largo")


def _antiguedad_de_la_deuda(del_ticker: pd.DataFrame):
    """Antigüedad del cierre contable de la deuda usada cada día.

    Mide, para cada día del panel, cuántos días habían pasado desde el cierre
    del balance del que sale su deuda. **Es la comprobación que faltaba**: la
    cobertura contaba valores presentes y no valores frescos, de modo que una
    serie congelada en 2010 salía al 100 % porque `vigencia.valor_vigente`
    siempre devuelve algo si existe algún hecho anterior.

    No es una comprobación del principio I. Un dato de 2010 publicado en 2010 y
    usado en 2024 no tiene ninguna fuga de información futura: el problema es
    que no describe la empresa. Son dos defectos distintos y hacen falta las dos
    comprobaciones.

    **Se devuelven dos medidas y la que decide es la segunda.** El máximo es una
    medida de peor caso: con él, Bath & Body Works quedaba no apta por **5 días
    de 1.253**, mientras McDonald's y Dollar General, con 242 y 171 días
    obsoletos, salían igual de descartadas. El recuento de días distingue un
    tropiezo puntual de una serie que no sirve, y además permite reutilizar el
    umbral de cobertura que ya existe en lugar de inventar una política nueva.

    Returns:
        La terna `(dias_maximos, fecha_del_peor_caso, dias_obsoletos)`, o
        `(0, None, 0)` si no hay datos.
    """
    if del_ticker.empty or "end_deuda" not in del_ticker.columns:
        return 0, None, 0

    dias = (
        pd.to_datetime(del_ticker["fecha"]) - pd.to_datetime(del_ticker["end_deuda"])
    ).dt.days
    if dias.empty or dias.isna().all():
        return 0, None, 0

    posicion = dias.idxmax()
    obsoletos = int((dias > config.ANTIGUEDAD_MAXIMA_DEUDA).sum())
    return int(dias.loc[posicion]), del_ticker.loc[posicion, "fecha"], obsoletos


def solo_del_estudio(panel: pd.DataFrame) -> pd.DataFrame:
    """Deja únicamente las filas de la ventana del estudio.

    El panel abarca un año más que el estudio, porque la fase 2 necesita
    calentamiento para su ventana de volatilidad (FR-025). La cobertura mide
    **solo el estudio**: incluir el calentamiento cambiaría el denominador y el
    umbral del 95 % dejaría de significar lo que dice.

    Un panel sin la columna se devuelve tal cual, para que un panel antiguo
    siga leyéndose.
    """
    if panel.empty or "en_ventana_estudio" not in panel.columns:
        return panel
    return panel[panel["en_ventana_estudio"].astype(bool)]


def _dias_de_mercado(panel: pd.DataFrame, dias_mercado) -> int:
    """Cuenta los días en que el mercado cotizó **dentro del estudio**.

    El denominador son los **días de mercado observados**, no los días
    laborables del calendario. Usar `bdate_range` contaría los nueve o diez
    festivos de bolsa de cada año como días perdidos, toda empresa saldría con
    un 96 % en lugar de un 100 %, y el umbral del 95 % dejaría de significar
    lo que dice.

    Las fechas que llegan en `dias_mercado` vienen de la tabla de precios, que
    ahora incluye el año de calentamiento, así que se recortan al estudio. Sin
    ese recorte toda empresa saldría con un 82 % y las treinta serían no aptas.
    """
    if dias_mercado is not None:
        fechas = pd.Series(list(dias_mercado)).drop_duplicates()
        if fechas.empty:
            return 0
        del_estudio = fechas[
            pd.to_datetime(fechas) >= pd.Timestamp(config.VENTANA_INICIO)
        ]
        return int(len(del_estudio))
    if panel.empty:
        return 0
    return int(panel["fecha"].nunique())


def _periodos_sin_deuda(hechos: pd.DataFrame, cik: str) -> str:
    """Periodos en que falta uno de los dos componentes de la deuda.

    Se comparan **solo los dos conceptos de deuda entre sí**, y solo dentro de
    la ventana. Las dos restricciones vienen de ejecutar la descarga de verdad:

    - Incluir las acciones en circulación en la comparación producía un
      disparate. Su campo `end` es la **fecha de portada** del informe,
      mientras que el de la deuda es el **cierre del periodo contable**: son
      fechas de naturaleza distinta que no coinciden nunca, así que todas
      aparecían como periodos sin deuda.
    - La SEC devuelve hechos desde 2009, que no dicen nada sobre un estudio
      que empieza en 2021.
    """
    de_la_empresa = hechos[hechos["cik"] == cik]
    if de_la_empresa.empty:
        return ""

    en_ventana = de_la_empresa[
        (de_la_empresa["end"] >= config.VENTANA_INICIO)
        & (de_la_empresa["end"] <= config.VENTANA_FIN)
    ]
    conjuntos = {
        concepto: set(en_ventana[en_ventana["concepto"] == concepto]["end"])
        for concepto in CONCEPTOS_DEUDA
    }
    if not any(conjuntos.values()):
        return ""

    union = set().union(*conjuntos.values())
    faltantes = set()
    for presentes in conjuntos.values():
        faltantes |= union - presentes

    return "; ".join(str(p) for p in sorted(faltantes))


def _etiquetas_usadas(hechos: pd.DataFrame, cik: str) -> str:
    """Qué etiqueta XBRL alimentó cada concepto, para auditar la cadena."""
    de_la_empresa = hechos[hechos["cik"] == cik]
    if de_la_empresa.empty or "etiqueta" not in de_la_empresa.columns:
        return ""

    partes = []
    for concepto, grupo in de_la_empresa.groupby("concepto"):
        etiquetas = sorted({e for e in grupo["etiqueta"] if e})
        if etiquetas:
            partes.append(f"{concepto}={'|'.join(etiquetas)}")
    return "; ".join(partes)


def calcular_cobertura(
    panel: pd.DataFrame,
    universo: pd.DataFrame,
    hechos: pd.DataFrame,
    dias_mercado=None,
) -> pd.DataFrame:
    """Construye el informe de cobertura por empresa.

    Args:
        panel: el panel diario ya construido.
        universo: empresas a reportar, con `ticker` y `cik`. Si trae `grupo`,
            se arrastra al informe.
        hechos: observaciones contables, para poder decir qué periodos
            carecían de deuda y qué etiquetas se usaron.
        dias_mercado: fechas en que el mercado cotizó. Si no se indica, se
            deducen del panel; conviene pasarlas desde la tabla de precios,
            porque incluye también los días de las empresas que luego se
            quedaron sin filas.

    Returns:
        Un DataFrame con las columnas de `COLUMNAS_COBERTURA` y **una fila por
        empresa del universo**, incluidas las que no aportaron ningún día. Esa
        es la garantía de FR-016: una empresa que falla queda a la vista, con
        su motivo, en lugar de desaparecer del informe.

    Raises:
        ConfiguracionInvalida: si al universo le faltan `ticker` o `cik`.
    """
    faltan = [c for c in ("ticker", "cik") if c not in universo.columns]
    if faltan:
        raise ConfiguracionInvalida(
            f"el universo no tiene las columnas {faltan}"
        )

    # El calentamiento se descarta antes de medir cualquier cosa: la cobertura,
    # la antigüedad de la deuda y las divisiones son del estudio.
    panel = solo_del_estudio(panel)

    habiles = _dias_de_mercado(panel, dias_mercado)
    filas = []

    for empresa in universo.itertuples():
        ticker = str(empresa.ticker)
        cik = str(empresa.cik)
        grupo = str(getattr(empresa, "grupo", "") or "")

        del_ticker = (
            panel[panel["ticker"] == ticker] if not panel.empty else panel
        )
        cubiertos = len(del_ticker)
        pct = cubiertos / habiles if habiles else 0.0

        if cubiertos:
            primer_dia = del_ticker["fecha"].min()
            ultimo_dia = del_ticker["fecha"].max()
            factores = {
                float(f)
                for f in del_ticker["factor_split"].unique()
                if float(f) != 1.0
            }
        else:
            primer_dia = None
            ultimo_dia = None
            factores = set()

        antiguedad, fecha_peor, obsoletos = _antiguedad_de_la_deuda(del_ticker)
        pct_obsoleto = obsoletos / cubiertos if cubiertos else 0.0

        # Dos condiciones independientes: tener suficientes días, y que la deuda
        # de esos días no esté congelada. La segunda no existía, y por eso un
        # panel con la deuda de FedEx de 2010 pasó por bueno.
        #
        # Las dos se miden con el **mismo** umbral, que es lo que evita inventar
        # una política nueva: un día cuya deuda está congelada es, a efectos
        # prácticos, un día sin dato utilizable, así que se admite la misma
        # proporción de ellos que de días ausentes.
        suficiente = pct >= config.COBERTURA_MINIMA
        fresca = pct_obsoleto <= 1 - config.COBERTURA_MINIMA
        apta = suficiente and fresca

        motivos = []
        if cubiertos == 0:
            motivos.append("sin ningun dia en el panel: le falta algun insumo")
        elif not suficiente:
            motivos.append(
                f"cobertura del {pct:.1%}, por debajo del "
                f"{config.COBERTURA_MINIMA:.0%} exigido"
            )
        if not fresca:
            motivos.append(
                f"{obsoletos} de {cubiertos} dias ({pct_obsoleto:.1%}) usan una "
                f"deuda de mas de {config.ANTIGUEDAD_MAXIMA_DEUDA} dias de "
                f"antiguedad, hasta {antiguedad} el {fecha_peor}: el dato esta "
                f"congelado, no ausente"
            )
        motivo = "; ".join(motivos)

        filas.append(
            {
                "ticker": ticker,
                "grupo": grupo,
                "dias_cubiertos": cubiertos,
                "dias_habiles": habiles,
                "pct_cobertura": round(pct, 4),
                "primer_dia": primer_dia,
                "ultimo_dia": ultimo_dia,
                "periodos_sin_deuda": _periodos_sin_deuda(hechos, cik),
                "antiguedad_maxima_deuda": antiguedad,
                "fecha_peor_antiguedad": fecha_peor,
                "dias_deuda_obsoleta": obsoletos,
                "pct_deuda_obsoleta": round(pct_obsoleto, 4),
                "etiquetas_usadas": _etiquetas_usadas(hechos, cik),
                # Cuenta los factores acumulados distintos de uno observados
                # en la ventana, es decir los "regimenes" de division por los
                # que paso la empresa.
                "divisiones_aplicadas": len(factores),
                "apta": apta,
                "motivo_no_apta": motivo,
            }
        )

    return pd.DataFrame(filas, columns=list(COLUMNAS_COBERTURA))


def resumen(cobertura: pd.DataFrame) -> str:
    """Texto de una sola pieza para imprimir al final de la descarga.

    Existe porque FR-015 exige que el resumen se le muestre al analista, no
    solo que quede en un archivo.
    """
    if cobertura.empty:
        return "No hay ninguna empresa en el informe de cobertura."

    aptas = int(cobertura["apta"].sum())
    total = len(cobertura)
    lineas = [
        f"Cobertura: {aptas} de {total} empresas aptas "
        f"(minimo {config.COBERTURA_MINIMA:.0%} de los dias de mercado).",
    ]

    no_aptas = cobertura[~cobertura["apta"]]
    if not no_aptas.empty:
        lineas.append("No aptas:")
        for fila in no_aptas.itertuples():
            lineas.append(
                f"  - {fila.ticker} ({fila.grupo or 'sin grupo'}): "
                f"{fila.motivo_no_apta}"
            )

    sin_deuda = cobertura[cobertura["periodos_sin_deuda"] != ""]
    if not sin_deuda.empty:
        lineas.append("Periodos sin dato de deuda:")
        for fila in sin_deuda.itertuples():
            lineas.append(f"  - {fila.ticker}: {fila.periodos_sin_deuda}")

    if "antiguedad_maxima_deuda" in cobertura.columns:
        # Se avisa por encima de 200 días aunque no haga no apta a la empresa:
        # el patrón trimestral sano se queda en 130-150, así que pasar de 200
        # significa que esa empresa solo publica la deuda una vez al año y
        # conviene saberlo al leer su serie.
        rancias = cobertura[cobertura["antiguedad_maxima_deuda"] > 200]
        if not rancias.empty:
            lineas.append("Antiguedad de la deuda vigente:")
            for fila in rancias.sort_values(
                "antiguedad_maxima_deuda", ascending=False
            ).itertuples():
                obsoletos = int(getattr(fila, "dias_deuda_obsoleta", 0) or 0)
                detalle = (
                    f", {obsoletos} dia(s) por encima del limite"
                    if obsoletos
                    else ", ningun dia por encima del limite"
                )
                lineas.append(
                    f"  - {fila.ticker}: hasta {fila.antiguedad_maxima_deuda} "
                    f"dias el {fila.fecha_peor_antiguedad}{detalle}"
                )

    return "\n".join(lineas)
