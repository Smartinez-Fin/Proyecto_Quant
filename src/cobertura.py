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
    "etiquetas_usadas",
    "divisiones_aplicadas",
    "apta",
    "motivo_no_apta",
)

CONCEPTOS_DEUDA = ("deuda_corto", "deuda_largo")


def _dias_de_mercado(panel: pd.DataFrame, dias_mercado) -> int:
    """Cuenta los días en que el mercado cotizó.

    El denominador son los **días de mercado observados**, no los días
    laborables del calendario. Usar `bdate_range` contaría los nueve o diez
    festivos de bolsa de cada año como días perdidos, toda empresa saldría con
    un 96 % en lugar de un 100 %, y el umbral del 95 % dejaría de significar
    lo que dice.
    """
    if dias_mercado is not None:
        return len(set(dias_mercado))
    if panel.empty:
        return 0
    return int(panel["fecha"].nunique())


def _periodos_sin_deuda(hechos: pd.DataFrame, cik: str) -> str:
    """Periodos con algún dato contable pero sin deuda.

    Se define sobre los propios datos: los periodos que aparecen en algún
    concepto de la empresa pero faltan en alguno de los dos de deuda. No hace
    falta una lista externa de trimestres esperados.
    """
    de_la_empresa = hechos[hechos["cik"] == cik]
    if de_la_empresa.empty:
        return ""

    todos = set(de_la_empresa["end"])
    faltantes: set = set()
    for concepto in CONCEPTOS_DEUDA:
        presentes = set(de_la_empresa[de_la_empresa["concepto"] == concepto]["end"])
        faltantes |= todos - presentes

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

        apta = pct >= config.COBERTURA_MINIMA
        if apta:
            motivo = ""
        elif cubiertos == 0:
            motivo = "sin ningun dia en el panel: le falta algun insumo"
        else:
            motivo = (
                f"cobertura del {pct:.1%}, por debajo del "
                f"{config.COBERTURA_MINIMA:.0%} exigido"
            )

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

    return "\n".join(lineas)
