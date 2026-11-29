"""Pruebas de la descarga de precios (`src/precios.py`).

La prueba mas importante de este archivo es la de una sola empresa vacia entre
varias correctas: es el fallo que la comprobacion global NO detecta, y se
descubrio al generar los fixtures (D-12).
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from src.errores import ConfiguracionInvalida, FuenteInaccesible, ValorImposible
from src.precios import descargar_precios, saltos_sin_division

FIXTURES = Path(__file__).parent / "fixtures"


# ---------------------------------------------------------------------------
# Utilidades: construir respuestas con la forma real de yfinance
# ---------------------------------------------------------------------------


def respuesta_cruda(datos: dict[str, dict[str, list]], fechas: list[date]):
    """Arma una tabla con el indice de dos niveles que devuelve yfinance.

    Args:
        datos: por ticker, un diccionario de columna -> valores.
        fechas: indice de fechas.
    """
    columnas = []
    series = []
    for ticker, cols in datos.items():
        for nombre, valores in cols.items():
            columnas.append((nombre, ticker))
            series.append(pd.Series(valores, index=pd.DatetimeIndex(fechas)))
    marco = pd.concat(series, axis=1)
    marco.columns = pd.MultiIndex.from_tuples(columnas)
    return marco


def columnas_completas(
    cierre: list, ajustado: list | None = None, divisiones: list | None = None
) -> dict[str, list]:
    """Las cuatro columnas necesarias, con valores por defecto sensatos."""
    n = len(cierre)
    return {
        "Close": cierre,
        "Adj Close": ajustado if ajustado is not None else cierre,
        "Volume": [1_000_000] * n,
        "Stock Splits": divisiones if divisiones is not None else [0.0] * n,
    }


def fechas_laborables(inicio: str, n: int) -> list[date]:
    """`n` dias laborables consecutivos desde `inicio`."""
    return [d.date() for d in pd.bdate_range(inicio, periods=n)]


def transporte(marco: pd.DataFrame):
    """Transporte falso que devuelve siempre la misma tabla."""
    return lambda tickers, inicio, fin: marco


# ---------------------------------------------------------------------------
# Las dos series de precios
# ---------------------------------------------------------------------------


def test_devuelve_las_dos_series_separadas() -> None:
    """`cierre` sin ajustar por dividendos y `cierre_ajustado` ajustado."""
    fechas = fechas_laborables("2024-01-02", 3)
    marco = respuesta_cruda(
        {"KO": columnas_completas([62.5, 62.8, 63.0], [58.3, 58.6, 58.8])}, fechas
    )

    resultado = descargar_precios(
        ["KO"], fechas[0], fechas[-1], descargar=transporte(marco)
    )

    assert list(resultado.precios.columns) == [
        "fecha",
        "ticker",
        "cierre",
        "cierre_ajustado",
        "volumen",
    ]
    assert resultado.precios["cierre"].iloc[0] == 62.5
    assert resultado.precios["cierre_ajustado"].iloc[0] == 58.3


def test_extrae_las_divisiones_de_la_misma_respuesta() -> None:
    """Las divisiones vienen con `actions=True`, no de otro endpoint (D-12)."""
    fechas = fechas_laborables("2024-06-06", 3)
    marco = respuesta_cruda(
        {"NVDA": columnas_completas([120.0, 121.0, 122.0], divisiones=[0.0, 10.0, 0.0])},
        fechas,
    )

    resultado = descargar_precios(
        ["NVDA"], fechas[0], fechas[-1], descargar=transporte(marco)
    )

    assert len(resultado.divisiones) == 1
    assert resultado.divisiones["factor"].iloc[0] == 10.0
    assert resultado.divisiones["fecha"].iloc[0] == fechas[1]
    assert "division" not in resultado.precios.columns


def test_no_rellena_los_dias_sin_cotizacion() -> None:
    """Un dia sin precio no genera fila (FR-012)."""
    fechas = fechas_laborables("2024-01-02", 3)
    marco = respuesta_cruda(
        {"KO": columnas_completas([62.5, None, 63.0])}, fechas
    )

    resultado = descargar_precios(
        ["KO"], fechas[0], fechas[-1], descargar=transporte(marco)
    )

    assert len(resultado.precios) == 2


def test_elimina_duplicados_y_lo_avisa() -> None:
    """Caso limite 9: la misma empresa y fecha dos veces."""
    fechas = fechas_laborables("2024-01-02", 2)
    marco = respuesta_cruda({"KO": columnas_completas([62.5, 62.8])}, fechas)
    # Se duplica la tabla para forzar dos observaciones por fecha.
    duplicado = pd.concat([marco, marco])

    resultado = descargar_precios(
        ["KO"], fechas[0], fechas[-1], descargar=transporte(duplicado)
    )

    assert len(resultado.precios) == 2
    assert any("duplicada" in aviso for aviso in resultado.avisos)


# ---------------------------------------------------------------------------
# El modo de fallo de D-12
# ---------------------------------------------------------------------------


def test_una_tabla_vacia_es_un_fallo_y_no_una_ausencia_de_datos() -> None:
    """yfinance devuelve vacio en lugar de lanzar: aqui eso duele."""
    with pytest.raises(FuenteInaccesible, match="tabla vacia"):
        descargar_precios(
            ["KO"],
            date(2024, 1, 2),
            date(2024, 1, 3),
            descargar=transporte(pd.DataFrame()),
        )


def test_una_sola_empresa_vacia_entre_varias_correctas_tambien_falla() -> None:
    """**La prueba clave.** Es el fallo que la comprobacion global no ve.

    Con dos empresas, una devuelve datos y la otra nada: `DataFrame.empty` da
    False porque la primera basta para que la tabla no este vacia. Con 30
    empresas, 29 correctas taparian a la que falla, el panel se generaria
    completo y la DD de esa empresa seria basura sin que nada avisara.
    """
    fechas = fechas_laborables("2024-01-02", 25)
    marco = respuesta_cruda(
        {
            "KO": columnas_completas([60.0 + i * 0.1 for i in range(25)]),
            "NVDA": columnas_completas([None] * 25),
        },
        fechas,
    )

    assert not marco.empty, "la tabla global no esta vacia: ahi esta la trampa"

    with pytest.raises(FuenteInaccesible, match="ni un solo precio") as error:
        descargar_precios(
            ["KO", "NVDA"], fechas[0], fechas[-1], descargar=transporte(marco)
        )

    assert "NVDA" in str(error.value), "el mensaje debe nombrar a la empresa"


def test_una_cobertura_anomala_por_empresa_falla() -> None:
    """Pocas filas no es poca historia: es un fallo de la fuente."""
    fechas = fechas_laborables("2024-01-02", 40)
    cierres = [60.0] * 10 + [None] * 30
    marco = respuesta_cruda({"KO": columnas_completas(cierres)}, fechas)

    with pytest.raises(FuenteInaccesible, match="dias laborables"):
        descargar_precios(
            ["KO"], fechas[0], fechas[-1], descargar=transporte(marco)
        )


def test_faltar_una_columna_es_un_fallo() -> None:
    """Sin `Stock Splits` no se pueden corregir las divisiones."""
    fechas = fechas_laborables("2024-01-02", 3)
    marco = respuesta_cruda(
        {"KO": {"Close": [62.5, 62.8, 63.0], "Adj Close": [58.3, 58.6, 58.8]}},
        fechas,
    )

    with pytest.raises(FuenteInaccesible, match="columnas"):
        descargar_precios(
            ["KO"], fechas[0], fechas[-1], descargar=transporte(marco)
        )


def test_un_precio_no_positivo_es_imposible() -> None:
    """Un precio de cero no es un dato de mercado (FR-013)."""
    fechas = fechas_laborables("2024-01-02", 3)
    marco = respuesta_cruda({"KO": columnas_completas([62.5, 0.0, 63.0])}, fechas)

    with pytest.raises(ValorImposible, match="no positivos"):
        descargar_precios(
            ["KO"], fechas[0], fechas[-1], descargar=transporte(marco)
        )


def test_sin_empresas_es_error_de_configuracion() -> None:
    """Pedir cero empresas es un bug de quien llama."""
    with pytest.raises(ConfiguracionInvalida):
        descargar_precios([], date(2024, 1, 2), date(2024, 1, 3))


# ---------------------------------------------------------------------------
# Sobre el fixture real
# ---------------------------------------------------------------------------


def test_el_fixture_real_tiene_las_dos_series_distintas() -> None:
    """KO paga dividendos, asi que las dos series deben separarse."""
    precios = pd.read_csv(FIXTURES / "precios.csv", parse_dates=["fecha"])

    ko = precios[precios["ticker"] == "KO"]
    assert len(ko) == 27
    assert (ko["cierre"] > ko["cierre_ajustado"]).all(), (
        "con dividendos, el cierre sin ajustar queda por encima del ajustado"
    )
    diferencia = (ko["cierre"] / ko["cierre_ajustado"] - 1).mean()
    assert 0.03 < diferencia < 0.12, f"diferencia inesperada: {diferencia:.2%}"


def test_el_fixture_real_de_divisiones_trae_el_split_de_nvidia() -> None:
    """El 10:1 del 2024-06-10, con su factor exacto."""
    divisiones = pd.read_csv(FIXTURES / "divisiones.csv", parse_dates=["fecha"])

    assert len(divisiones) == 1
    assert divisiones["ticker"].iloc[0] == "NVDA"
    assert divisiones["factor"].iloc[0] == 10.0
    assert divisiones["fecha"].iloc[0].date() == date(2024, 6, 10)


# ---------------------------------------------------------------------------
# La alarma de saltos
# ---------------------------------------------------------------------------


def test_detecta_un_salto_grande_de_precio() -> None:
    """Una caida del 50 % entre dos dias se reporta para revision."""
    precios = pd.DataFrame(
        {
            "fecha": fechas_laborables("2024-01-02", 3),
            "ticker": "X",
            "cierre": [100.0, 101.0, 50.0],
        }
    )

    sospechosos = saltos_sin_division(precios, pd.DataFrame())

    assert len(sospechosos) == 1
    assert sospechosos["variacion"].iloc[0] == pytest.approx(0.505, rel=0.01)
    assert bool(sospechosos["division_en_la_fecha"].iloc[0]) is False


def test_senala_si_el_salto_coincide_con_una_division() -> None:
    """Un salto en la fecha de una division sugiere que no se ajusto la serie.

    La serie llega ya ajustada por divisiones, asi que una division bien
    tratada **no** produce salto. Si lo produce, el problema es el ajuste.
    """
    fechas = fechas_laborables("2024-01-02", 3)
    precios = pd.DataFrame(
        {"fecha": fechas, "ticker": "X", "cierre": [1000.0, 1010.0, 101.0]}
    )
    divisiones = pd.DataFrame(
        {"ticker": ["X"], "fecha": [fechas[2]], "factor": [10.0]}
    )

    sospechosos = saltos_sin_division(precios, divisiones)

    assert len(sospechosos) == 1
    assert bool(sospechosos["division_en_la_fecha"].iloc[0]) is True


def test_no_se_alarma_por_movimientos_normales() -> None:
    """Un 3 % diario es un dia normal de bolsa, no una anomalia."""
    precios = pd.DataFrame(
        {
            "fecha": fechas_laborables("2024-01-02", 4),
            "ticker": "X",
            "cierre": [100.0, 103.0, 99.0, 101.0],
        }
    )

    assert saltos_sin_division(precios, pd.DataFrame()).empty


def test_la_serie_real_no_dispara_la_alarma() -> None:
    """Sobre los precios reales descargados no hay ningun salto anomalo."""
    precios = pd.read_csv(FIXTURES / "precios.csv", parse_dates=["fecha"])
    divisiones = pd.read_csv(FIXTURES / "divisiones.csv", parse_dates=["fecha"])

    assert saltos_sin_division(precios, divisiones).empty


# ---------------------------------------------------------------------------
# Integracion real
# ---------------------------------------------------------------------------


@pytest.mark.red
def test_integracion_contra_la_fuente_real() -> None:
    """Descarga de verdad dos empresas y comprueba la forma del resultado."""
    resultado = descargar_precios(
        ["NVDA", "KO"], date(2024, 5, 20), date(2024, 6, 28)
    )

    assert len(resultado.precios) > 40
    por_empresa = resultado.precios.groupby("ticker").size()
    assert set(por_empresa.index) == {"NVDA", "KO"}
    assert (por_empresa > 20).all()

    # El split 10:1 de NVIDIA del 2024-06-10 debe aparecer.
    nvda = resultado.divisiones[resultado.divisiones["ticker"] == "NVDA"]
    assert len(nvda) == 1
    assert nvda["factor"].iloc[0] == pytest.approx(10.0)
