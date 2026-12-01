"""Pruebas del ajuste por divisiones de acciones (`src/splits.py`).

El caso real de NVIDIA es el centro de este archivo: su division 10:1 de junio
de 2024 es la que demuestra que el ajuste no es una precaucion teorica.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from src.errores import ValorImposible
from src.modelos import hechos_desde_respuesta
from src.splits import ajustar_acciones, factor_acumulado, saltos_sospechosos

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def divisiones_reales() -> pd.DataFrame:
    """Divisiones reales descargadas: el 10:1 de NVIDIA del 2024-06-10."""
    return pd.read_csv(FIXTURES / "divisiones.csv", parse_dates=["fecha"])


@pytest.fixture
def acciones_reales_nvda() -> pd.DataFrame:
    """Acciones en circulacion reales de NVIDIA, con sus fechas."""
    respuesta = json.loads(
        (FIXTURES / "sec_acciones_nvda.json").read_text(encoding="utf-8")
    )
    hechos = hechos_desde_respuesta(respuesta, "acciones")
    return pd.DataFrame(
        {
            "ticker": "NVDA",
            "end": [h.end for h in hechos],
            "filed": [h.filed for h in hechos],
            "valor": [h.valor for h in hechos],
        }
    ).sort_values("end", ignore_index=True)


# ---------------------------------------------------------------------------
# El factor acumulado
# ---------------------------------------------------------------------------


def test_sin_divisiones_posteriores_el_factor_es_uno(
    divisiones_reales: pd.DataFrame,
) -> None:
    """Un conteo posterior a la division ya esta en la base correcta."""
    assert factor_acumulado(divisiones_reales, "NVDA", date(2024, 8, 23)) == 1.0


def test_una_division_posterior_aplica_su_factor(
    divisiones_reales: pd.DataFrame,
) -> None:
    """El caso real: un conteo de mayo de 2024 necesita el factor 10."""
    assert factor_acumulado(divisiones_reales, "NVDA", date(2024, 5, 24)) == 10.0


def test_una_empresa_sin_divisiones_devuelve_uno(
    divisiones_reales: pd.DataFrame,
) -> None:
    """KO no dividio en el periodo, asi que su factor es uno.

    Ojo: una empresa ausente de la tabla tambien da uno, de modo que esto solo
    es correcto si la tabla esta completa. Verificarlo es de quien llama, y
    `saltos_sospechosos` es la red independiente (D-12).
    """
    assert factor_acumulado(divisiones_reales, "KO", date(2022, 1, 1)) == 1.0


def test_la_tabla_vacia_devuelve_uno() -> None:
    """Una tabla sin filas es valida: puede que ninguna empresa dividiera."""
    vacia = pd.DataFrame(columns=["ticker", "fecha", "factor"])
    assert factor_acumulado(vacia, "NVDA", date(2024, 5, 24)) == 1.0


def test_varias_divisiones_multiplican_sus_factores() -> None:
    """Dos divisiones posteriores se acumulan: 2 x 3 = 6."""
    divisiones = pd.DataFrame(
        {
            "ticker": ["X", "X"],
            "fecha": [pd.Timestamp("2023-01-10"), pd.Timestamp("2024-01-10")],
            "factor": [2.0, 3.0],
        }
    )

    assert factor_acumulado(divisiones, "X", date(2022, 1, 1)) == 6.0
    assert factor_acumulado(divisiones, "X", date(2023, 6, 1)) == 3.0
    assert factor_acumulado(divisiones, "X", date(2024, 6, 1)) == 1.0


def test_una_division_inversa_se_corrige_igual() -> None:
    """Una agrupacion 1:10 llega con factor 0,1 y la misma formula sirve."""
    divisiones = pd.DataFrame(
        {
            "ticker": ["X"],
            "fecha": [pd.Timestamp("2024-01-10")],
            "factor": [0.1],
        }
    )

    assert factor_acumulado(divisiones, "X", date(2023, 1, 1)) == pytest.approx(0.1)


def test_una_division_en_la_misma_fecha_no_se_aplica() -> None:
    """Convencion explicita: solo cuentan las divisiones **posteriores**.

    El limite tiene que estar decidido y probado; si no, el resultado del dia
    exacto de la division dependeria de un detalle de implementacion.
    """
    divisiones = pd.DataFrame(
        {
            "ticker": ["X"],
            "fecha": [pd.Timestamp("2024-01-10")],
            "factor": [10.0],
        }
    )

    assert factor_acumulado(divisiones, "X", date(2024, 1, 10)) == 1.0
    assert factor_acumulado(divisiones, "X", date(2024, 1, 9)) == 10.0


def test_rechaza_un_factor_no_positivo() -> None:
    """Un factor de cero anularia el patrimonio de toda la serie anterior."""
    divisiones = pd.DataFrame(
        {"ticker": ["X"], "fecha": [pd.Timestamp("2024-01-10")], "factor": [0.0]}
    )

    with pytest.raises(ValorImposible, match="no positivo"):
        factor_acumulado(divisiones, "X", date(2023, 1, 1))


def test_rechaza_una_tabla_sin_las_columnas_esperadas() -> None:
    """Una tabla mal formada se reporta, no se interpreta."""
    mala = pd.DataFrame({"empresa": ["X"], "dia": [1]})

    with pytest.raises(ValorImposible, match="columnas"):
        factor_acumulado(mala, "X", date(2023, 1, 1))


# ---------------------------------------------------------------------------
# El caso real de NVIDIA, de punta a punta
# ---------------------------------------------------------------------------


def test_el_ajuste_vuelve_continua_la_serie_real_de_nvidia(
    acciones_reales_nvda: pd.DataFrame, divisiones_reales: pd.DataFrame
) -> None:
    """**La prueba central**: el salto de 10x desaparece tras el ajuste.

    Sin ajustar, las acciones declaradas pasan de 2.460 millones en mayo de
    2024 a 24.530 millones en agosto. Tras el ajuste, las dos cifras deben
    quedar a menos de un 5 % una de otra, porque la diferencia real entre
    mayo y agosto es solo emision y recompra de acciones.
    """
    sin_ajustar = acciones_reales_nvda
    mayo = sin_ajustar.loc[sin_ajustar["end"] == date(2024, 5, 24), "valor"].iloc[0]
    agosto = sin_ajustar.loc[sin_ajustar["end"] == date(2024, 8, 23), "valor"].iloc[0]
    assert agosto / mayo == pytest.approx(10.0, rel=0.05), (
        "el fixture debe contener el salto por la division"
    )

    ajustadas = ajustar_acciones(sin_ajustar, divisiones_reales)
    mayo_aj = ajustadas.loc[ajustadas["end"] == date(2024, 5, 24), "acciones_ajustadas"].iloc[0]
    agosto_aj = ajustadas.loc[
        ajustadas["end"] == date(2024, 8, 23), "acciones_ajustadas"
    ].iloc[0]

    assert mayo_aj == pytest.approx(24_600_000_000.0)
    assert abs(agosto_aj / mayo_aj - 1) < 0.05, (
        f"tras el ajuste la serie sigue discontinua: {mayo_aj:,.0f} -> {agosto_aj:,.0f}"
    )


def test_el_ajuste_no_toca_los_datos_posteriores_a_la_division(
    acciones_reales_nvda: pd.DataFrame, divisiones_reales: pd.DataFrame
) -> None:
    """Los conteos ya expresados en la base nueva quedan intactos."""
    ajustadas = ajustar_acciones(acciones_reales_nvda, divisiones_reales)
    posteriores = ajustadas[ajustadas["end"] > date(2024, 6, 10)]

    assert (posteriores["factor_split"] == 1.0).all()
    assert (posteriores["acciones_ajustadas"] == posteriores["valor"]).all()


def test_la_fecha_de_corte_es_end_y_no_filed(
    divisiones_reales: pd.DataFrame,
) -> None:
    """Un informe publicado tras la division, pero referido a antes de ella.

    Caso construido: el conteo se refiere al 2024-05-24 y se publica el
    2024-06-20, ya pasada la division. Si el corte usara `filed`, el factor
    saldria 1 y el conteo quedaria diez veces corto.
    """
    acciones = pd.DataFrame(
        {
            "ticker": ["NVDA"],
            "end": [date(2024, 5, 24)],
            "filed": [date(2024, 6, 20)],
            "valor": [2_460_000_000.0],
        }
    )

    ajustadas = ajustar_acciones(acciones, divisiones_reales)

    assert ajustadas["factor_split"].iloc[0] == 10.0
    assert ajustadas["acciones_ajustadas"].iloc[0] == 24_600_000_000.0


def test_el_patrimonio_real_sale_del_orden_correcto(
    divisiones_reales: pd.DataFrame,
) -> None:
    """Comprobacion de magnitud: la capitalizacion debe ser creible.

    NVIDIA valia unos 2,3 billones de dolares en mayo de 2024. Sin el ajuste
    saldrian 233.000 millones, que es una cifra plausible y por tanto
    peligrosa: no la detectaria nadie mirando el resultado.
    """
    precio_20_mayo = 94.78  # de tests/fixtures/precios.csv, ya ajustado por split
    acciones = pd.DataFrame(
        {"ticker": ["NVDA"], "end": [date(2024, 5, 24)], "valor": [2_460_000_000.0]}
    )

    ajustadas = ajustar_acciones(acciones, divisiones_reales)
    patrimonio = precio_20_mayo * ajustadas["acciones_ajustadas"].iloc[0]

    assert 2.0e12 < patrimonio < 2.6e12, f"patrimonio fuera de rango: {patrimonio:,.0f}"

    sin_ajustar = precio_20_mayo * acciones["valor"].iloc[0]
    assert sin_ajustar == pytest.approx(patrimonio / 10, rel=1e-6)


# ---------------------------------------------------------------------------
# Validaciones del ajuste
# ---------------------------------------------------------------------------


def test_rechaza_un_conteo_de_acciones_no_positivo(
    divisiones_reales: pd.DataFrame,
) -> None:
    """Cero acciones en circulacion no es un dato, es un error (FR-013)."""
    acciones = pd.DataFrame(
        {"ticker": ["X"], "end": [date(2024, 1, 1)], "valor": [0.0]}
    )

    with pytest.raises(ValorImposible, match="no positivos"):
        ajustar_acciones(acciones, divisiones_reales)


def test_el_ajuste_conserva_las_demas_columnas(
    divisiones_reales: pd.DataFrame,
) -> None:
    """Se debe poder encadenar con la salida de `serie_vigente`."""
    acciones = pd.DataFrame(
        {
            "ticker": ["NVDA"],
            "end": [date(2024, 5, 24)],
            "valor": [2_460_000_000.0],
            "filed": [date(2024, 5, 29)],
            "accn": ["0001045810-24-000124"],
        }
    )

    ajustadas = ajustar_acciones(acciones, divisiones_reales)

    assert "accn" in ajustadas.columns
    assert ajustadas["accn"].iloc[0] == "0001045810-24-000124"
    assert "factor_split" in ajustadas.columns


# ---------------------------------------------------------------------------
# La red de seguridad
# ---------------------------------------------------------------------------


def test_detecta_una_division_no_aplicada() -> None:
    """Si la fuente omitiera una division, el salto la delata.

    Es la comprobacion que no depende de que la tabla de divisiones sea
    correcta, y la unica defensa real contra el modo de fallo de D-12.
    """
    serie = pd.DataFrame(
        {
            "ticker": ["X", "X", "X"],
            "end": [date(2024, 1, 1), date(2024, 4, 1), date(2024, 7, 1)],
            "acciones_ajustadas": [1.0e9, 1.01e9, 1.0e10],
        }
    )

    sospechosas = saltos_sospechosos(serie)

    assert len(sospechosas) == 1
    assert sospechosas["end"].iloc[0] == date(2024, 7, 1)
    assert sospechosas["variacion"].iloc[0] == pytest.approx(8.9, rel=0.01)


def test_no_se_alarma_por_emisiones_normales() -> None:
    """Las recompras y emisiones habituales no deben generar ruido."""
    serie = pd.DataFrame(
        {
            "ticker": ["X", "X", "X"],
            "end": [date(2024, 1, 1), date(2024, 4, 1), date(2024, 7, 1)],
            "acciones_ajustadas": [1.0e9, 0.98e9, 0.97e9],
        }
    )

    assert saltos_sospechosos(serie).empty


def test_la_serie_real_ajustada_no_tiene_saltos(
    acciones_reales_nvda: pd.DataFrame, divisiones_reales: pd.DataFrame
) -> None:
    """Sobre datos reales: tras el ajuste no queda ninguna anomalia."""
    ajustadas = ajustar_acciones(acciones_reales_nvda, divisiones_reales)

    assert saltos_sospechosos(ajustadas).empty


def test_la_serie_real_sin_ajustar_si_tiene_saltos(
    acciones_reales_nvda: pd.DataFrame,
) -> None:
    """Y sin ajustar, la red de seguridad detecta el problema."""
    sin_divisiones = pd.DataFrame(columns=["ticker", "fecha", "factor"])
    sin_ajustar = ajustar_acciones(acciones_reales_nvda, sin_divisiones)

    sospechosas = saltos_sospechosos(sin_ajustar)

    assert len(sospechosas) == 1
    assert sospechosas["end"].iloc[0] == date(2024, 8, 23)
