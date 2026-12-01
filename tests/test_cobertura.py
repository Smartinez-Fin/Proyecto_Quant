"""Pruebas del informe de cobertura (`src/cobertura.py`).

La garantia que defienden casi todas: **ninguna empresa desaparece en
silencio** (FR-016). Una empresa que falla tiene que quedar a la vista con su
motivo, no ausentarse del informe.
"""

from __future__ import annotations

from datetime import date

import pandas as pd
import pytest

from src import config
from src.cobertura import COLUMNAS_COBERTURA, calcular_cobertura, resumen
from src.errores import ConfiguracionInvalida

UNIVERSO = pd.DataFrame(
    {
        "ticker": ["AAA", "BBB"],
        "cik": ["0000000001", "0000000002"],
        "grupo": ["base", "estres"],
    }
)

SIN_HECHOS = pd.DataFrame(columns=["cik", "concepto", "end", "etiqueta"])


def panel_de(ticker: str, fechas: list[date], factor: float = 1.0):
    """Panel minimo con las columnas que el informe necesita."""
    return pd.DataFrame(
        {
            "fecha": fechas,
            "ticker": ticker,
            "factor_split": factor,
        }
    )


def dias(n: int, desde: str = "2024-01-02") -> list[date]:
    return [d.date() for d in pd.bdate_range(desde, periods=n)]


# ---------------------------------------------------------------------------
# Nadie desaparece
# ---------------------------------------------------------------------------


def test_siempre_hay_una_fila_por_empresa_del_universo() -> None:
    """Dos empresas en el universo, dos filas, aunque una no tenga datos."""
    panel = panel_de("AAA", dias(10))

    informe = calcular_cobertura(panel, UNIVERSO, SIN_HECHOS)

    assert len(informe) == 2
    assert set(informe["ticker"]) == {"AAA", "BBB"}
    assert list(informe.columns) == list(COLUMNAS_COBERTURA)


def test_una_empresa_sin_ningun_dia_sale_con_su_motivo() -> None:
    """Es la garantia de FR-016, dicha con todas las letras."""
    panel = panel_de("AAA", dias(10))

    informe = calcular_cobertura(panel, UNIVERSO, SIN_HECHOS).set_index("ticker")

    assert informe.loc["BBB", "dias_cubiertos"] == 0
    assert bool(informe.loc["BBB", "apta"]) is False
    assert "sin ningun dia" in informe.loc["BBB", "motivo_no_apta"]
    assert informe.loc["BBB", "primer_dia"] is None


def test_un_panel_vacio_sigue_reportando_todas_las_empresas() -> None:
    """Si todo falla, el informe lo dice; no se queda vacio."""
    vacio = pd.DataFrame(columns=["fecha", "ticker", "factor_split"])

    informe = calcular_cobertura(vacio, UNIVERSO, SIN_HECHOS)

    assert len(informe) == 2
    assert not informe["apta"].any()


# ---------------------------------------------------------------------------
# El denominador
# ---------------------------------------------------------------------------


def test_el_denominador_son_los_dias_de_mercado_observados() -> None:
    """No los dias laborables del calendario.

    Si el denominador fuera `bdate_range`, los nueve o diez festivos de bolsa
    de cada ano contarian como dias perdidos y ninguna empresa llegaria al
    100 %, de modo que el umbral del 95 % dejaria de significar lo que dice.
    """
    fechas = dias(10)
    panel = panel_de("AAA", fechas)

    informe = calcular_cobertura(panel, UNIVERSO, SIN_HECHOS).set_index("ticker")

    assert informe.loc["AAA", "dias_habiles"] == 10
    assert informe.loc["AAA", "pct_cobertura"] == 1.0
    assert bool(informe.loc["AAA", "apta"]) is True


def test_el_calendario_se_puede_pasar_desde_los_precios() -> None:
    """Conviene pasarlo: incluye los dias de las empresas que se quedaron sin
    filas, que el panel ya no tiene."""
    fechas = dias(20)
    panel = panel_de("AAA", fechas[:10])

    informe = calcular_cobertura(
        panel, UNIVERSO, SIN_HECHOS, dias_mercado=fechas
    ).set_index("ticker")

    assert informe.loc["AAA", "dias_habiles"] == 20
    assert informe.loc["AAA", "pct_cobertura"] == 0.5
    assert bool(informe.loc["AAA", "apta"]) is False


def test_la_aptitud_sale_del_umbral_de_la_configuracion() -> None:
    """Justo por encima y justo por debajo del 95 %."""
    fechas = dias(100)
    apenas = panel_de("AAA", fechas[:95])
    insuficiente = panel_de("AAA", fechas[:94])

    assert config.COBERTURA_MINIMA == 0.95

    arriba = calcular_cobertura(apenas, UNIVERSO, SIN_HECHOS, dias_mercado=fechas)
    abajo = calcular_cobertura(
        insuficiente, UNIVERSO, SIN_HECHOS, dias_mercado=fechas
    )

    assert bool(arriba.set_index("ticker").loc["AAA", "apta"]) is True
    assert bool(abajo.set_index("ticker").loc["AAA", "apta"]) is False


def test_una_empresa_con_poca_historia_queda_no_apta_con_su_porcentaje() -> None:
    """Caso limite 2: salio a bolsa dentro de la ventana.

    No es un fallo de la fuente —eso lo detecta `precios.py`— sino una
    empresa que no cubre el periodo, y el analista decide que hacer con ella.
    """
    fechas = dias(100)
    panel = panel_de("AAA", fechas[60:])  # solo los ultimos 40 dias

    informe = calcular_cobertura(
        panel, UNIVERSO, SIN_HECHOS, dias_mercado=fechas
    ).set_index("ticker")

    assert informe.loc["AAA", "dias_cubiertos"] == 40
    assert bool(informe.loc["AAA", "apta"]) is False
    assert "40.0%" in informe.loc["AAA", "motivo_no_apta"]
    assert informe.loc["AAA", "primer_dia"] == fechas[60]


# ---------------------------------------------------------------------------
# Trazabilidad
# ---------------------------------------------------------------------------


def test_reporta_los_periodos_sin_dato_de_deuda() -> None:
    """Un trimestre con acciones pero sin deuda tiene que salir listado."""
    hechos = pd.DataFrame(
        {
            "cik": ["0000000001"] * 3,
            "concepto": ["acciones", "deuda_corto", "deuda_largo"],
            "end": [date(2024, 3, 31), date(2024, 3, 31), date(2024, 3, 31)],
            "etiqueta": ["dei:X", "us-gaap:DebtCurrent", "us-gaap:LTD"],
        }
    )
    # Un periodo mas, solo con acciones.
    hechos = pd.concat(
        [
            hechos,
            pd.DataFrame(
                {
                    "cik": ["0000000001"],
                    "concepto": ["acciones"],
                    "end": [date(2024, 6, 30)],
                    "etiqueta": ["dei:X"],
                }
            ),
        ],
        ignore_index=True,
    )

    informe = calcular_cobertura(
        panel_de("AAA", dias(10)), UNIVERSO, hechos
    ).set_index("ticker")

    assert "2024-06-30" in informe.loc["AAA", "periodos_sin_deuda"]
    assert "2024-03-31" not in informe.loc["AAA", "periodos_sin_deuda"]


def test_reporta_que_etiqueta_alimento_cada_concepto() -> None:
    """La cadena de respaldos de D-02 tiene que quedar auditable."""
    hechos = pd.DataFrame(
        {
            "cik": ["0000000001", "0000000001"],
            "concepto": ["deuda_corto", "deuda_largo"],
            "end": [date(2024, 3, 31), date(2024, 3, 31)],
            "etiqueta": [
                "us-gaap:LongTermDebtCurrent",
                "us-gaap:LongTermDebtNoncurrent",
            ],
        }
    )

    informe = calcular_cobertura(
        panel_de("AAA", dias(10)), UNIVERSO, hechos
    ).set_index("ticker")

    usadas = informe.loc["AAA", "etiquetas_usadas"]
    assert "deuda_corto=us-gaap:LongTermDebtCurrent" in usadas
    assert "deuda_largo=us-gaap:LongTermDebtNoncurrent" in usadas


def test_cuenta_las_divisiones_aplicadas() -> None:
    """Un factor distinto de uno significa que hubo ajuste por division."""
    panel = panel_de("AAA", dias(10), factor=10.0)

    informe = calcular_cobertura(panel, UNIVERSO, SIN_HECHOS).set_index("ticker")

    assert informe.loc["AAA", "divisiones_aplicadas"] == 1


def test_sin_divisiones_el_recuento_es_cero() -> None:
    """Factor uno en todas las filas: no hubo nada que corregir."""
    informe = calcular_cobertura(
        panel_de("AAA", dias(10)), UNIVERSO, SIN_HECHOS
    ).set_index("ticker")

    assert informe.loc["AAA", "divisiones_aplicadas"] == 0


def test_arrastra_el_grupo_del_universo() -> None:
    """Los analisis de los dos grupos se calculan por separado (FR-021)."""
    informe = calcular_cobertura(
        panel_de("AAA", dias(10)), UNIVERSO, SIN_HECHOS
    ).set_index("ticker")

    assert informe.loc["AAA", "grupo"] == "base"
    assert informe.loc["BBB", "grupo"] == "estres"


def test_rechaza_un_universo_sin_las_columnas_necesarias() -> None:
    """Sin ticker y cik no se puede construir el informe."""
    with pytest.raises(ConfiguracionInvalida, match="universo"):
        calcular_cobertura(
            panel_de("AAA", dias(10)),
            pd.DataFrame({"empresa": ["AAA"]}),
            SIN_HECHOS,
        )


# ---------------------------------------------------------------------------
# El resumen para el analista
# ---------------------------------------------------------------------------


def test_el_resumen_nombra_las_empresas_no_aptas() -> None:
    """FR-015 exige que el resumen se le muestre al analista, no solo que se
    guarde en un archivo."""
    informe = calcular_cobertura(
        panel_de("AAA", dias(10)), UNIVERSO, SIN_HECHOS
    )

    texto = resumen(informe)

    assert "1 de 2 empresas aptas" in texto
    assert "BBB" in texto
    assert "estres" in texto


def test_el_resumen_de_un_informe_vacio_no_revienta() -> None:
    """Un caso degenerado no debe producir una excepcion en el ultimo paso."""
    vacio = pd.DataFrame(columns=list(COLUMNAS_COBERTURA))

    assert "ninguna empresa" in resumen(vacio)
