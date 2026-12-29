"""Pruebas del analisis frente a las agencias (`src/analysis.py`).

Lo que hay que probar aqui no es aritmetica: es que el criterio de deteccion no
se dispara con ruido, que no mira al futuro, y que el ordenamiento usa rangos y
no distancias, porque la escala de calificaciones es ordinal.
"""

from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd
import pytest

from src import analysis
from src.errores import ConfiguracionInvalida


def construir_serie(ticker: str, valores) -> pd.DataFrame:
    """Serie diaria minima con las columnas que el analisis necesita."""
    fechas = pd.bdate_range("2020-01-01", periods=len(valores))
    return pd.DataFrame(
        {
            "fecha": fechas,
            "ticker": ticker,
            "DD": valores,
            "DD_r": valores,
            "PD": 0.01,
            "PD_r": 0.01,
            "E": 1000.0,
            "D": 200.0,
        }
    )


# ---------------------------------------------------------------------------
# Deteccion del deterioro
# ---------------------------------------------------------------------------


def test_una_caida_persistente_se_detecta() -> None:
    """El caso que el analisis busca: la senal baja y se queda abajo."""
    base = list(np.full(600, 5.0) + np.random.default_rng(1).normal(0, 0.05, 600))
    caida = list(np.full(200, 2.0))
    serie = construir_serie("AAA", base + caida)
    evento = serie["fecha"].iloc[-1]

    r = analysis.detectar_deterioro(serie, evento)

    assert r["senal_fecha"] is not None
    assert r["dias_de_anticipacion"] > 0
    assert r["senal_fecha"] < evento


def test_el_ruido_no_se_confunde_con_deterioro() -> None:
    """Sin persistencia, con mil dias siempre habria algun susto.

    Es la condicion que separa una senal de una casualidad: una serie que solo
    oscila no debe producir ninguna.
    """
    ruido = np.random.default_rng(7).normal(5.0, 0.3, 800)
    serie = construir_serie("AAA", list(ruido))
    evento = serie["fecha"].iloc[-1]

    r = analysis.detectar_deterioro(serie, evento)

    assert r["senal_fecha"] is None


def test_un_bache_de_un_dia_no_cuenta() -> None:
    """Un solo dia por debajo del umbral no es deterioro."""
    valores = list(np.full(800, 5.0))
    valores[700] = 0.5
    serie = construir_serie("AAA", valores)

    r = analysis.detectar_deterioro(serie, serie["fecha"].iloc[-1])

    assert r["senal_fecha"] is None


def test_la_deteccion_no_mira_al_futuro() -> None:
    """Lo que pasa despues del evento no puede cambiar la senal.

    Es el principio I aplicado al analisis: si anadir datos posteriores moviera
    la fecha de deteccion, la antelacion medida seria un artefacto.
    """
    ruido = np.random.default_rng(11).normal(0, 0.05, 600)
    valores = list(np.full(600, 5.0) + ruido) + list(np.full(200, 2.0))
    serie = construir_serie("AAA", valores)
    evento = serie["fecha"].iloc[-1]

    corta = analysis.detectar_deterioro(serie, evento)
    larga = analysis.detectar_deterioro(
        construir_serie("AAA", valores + list(np.full(300, 0.1))), evento
    )

    assert corta["senal_fecha"] == larga["senal_fecha"]
    assert corta["umbral"] == pytest.approx(larga["umbral"])


def test_la_referencia_excluye_el_anio_que_se_juzga() -> None:
    """Si el anio previo entrara en la referencia, el deterioro se autoanularia."""
    ruido = np.random.default_rng(13).normal(0, 0.05, 600)
    valores = list(np.full(600, 10.0) + ruido) + list(np.full(252, 3.0))
    serie = construir_serie("AAA", valores)

    r = analysis.detectar_deterioro(serie, serie["fecha"].iloc[-1])

    assert r["referencia_mediana"] == pytest.approx(10.0, abs=0.05)
    assert r["senal_fecha"] is not None


def test_una_serie_corta_no_produce_senal_inventada() -> None:
    """Sin historia suficiente se dice, en lugar de estimar con lo que haya."""
    serie = construir_serie("AAA", list(np.full(100, 5.0)))

    r = analysis.detectar_deterioro(serie, serie["fecha"].iloc[-1])

    assert r["senal_fecha"] is None
    assert "dias antes del evento" in r["motivo"]


def test_una_referencia_plana_no_produce_senal() -> None:
    """Sin variacion no hay desviacion tipica con la que fijar un umbral."""
    serie = construir_serie("AAA", list(np.full(800, 5.0)))

    r = analysis.detectar_deterioro(serie, serie["fecha"].iloc[-1])

    assert r["senal_fecha"] is None
    assert "variacion" in r["motivo"]


def test_el_umbral_es_relativo_a_cada_empresa() -> None:
    """Una DD de 3 es alarmante en Walmart y normal en una aerolinea."""
    tranquila = construir_serie(
        "AAA", list(np.random.default_rng(2).normal(15.0, 0.4, 800))
    )
    volatil = construir_serie(
        "BBB", list(np.random.default_rng(2).normal(3.0, 0.4, 800))
    )

    a = analysis.detectar_deterioro(tranquila, tranquila["fecha"].iloc[-1])
    b = analysis.detectar_deterioro(volatil, volatil["fecha"].iloc[-1])

    assert a["umbral"] > b["umbral"]


# ---------------------------------------------------------------------------
# Ordenamiento
# ---------------------------------------------------------------------------


def universo_y_ratings():
    universo = pd.DataFrame(
        {
            "ticker": ["AAA", "BBB", "CCC"],
            "grupo": ["base", "base", "estres"],
            "categoria_rating": ["AA+", "BBB", ""],
        }
    )
    ratings = pd.DataFrame(
        {
            "ticker": ["AAA", "BBB", "CCC"],
            "agencia": ["S&P"] * 3,
            "calificacion": ["AA", "BBB", "BB"],
            "escalon": ["3", "9", "12"],
            "tipo": ["vigente"] * 3,
        }
    )
    return universo, ratings


def test_el_ordenamiento_usa_rangos_y_no_distancias() -> None:
    """La escala de calificaciones es ORDINAL.

    La distancia entre AA y AA- no es la misma que entre BB y BB-, asi que
    tratarla como metrica seria un error de tipo. Una transformacion monotona
    de la distancia al default no puede cambiar la correlacion.
    """
    universo, ratings = universo_y_ratings()
    serie = pd.concat(
        [
            construir_serie("AAA", list(np.full(50, 12.0))),
            construir_serie("BBB", list(np.full(50, 6.0))),
            construir_serie("CCC", list(np.full(50, 2.0))),
        ],
        ignore_index=True,
    )

    _, c = analysis.ordenar_por_rating(serie, universo, ratings)

    deformada = serie.copy()
    deformada["DD_r"] = np.log1p(deformada["DD_r"])
    _, c2 = analysis.ordenar_por_rating(deformada, universo, ratings)

    assert c["spearman_DD_r_vs_escalon"] == pytest.approx(-1.0)
    assert c2["spearman_DD_r_vs_escalon"] == pytest.approx(
        c["spearman_DD_r_vs_escalon"]
    )


def test_el_ordenamiento_separa_grado_de_inversion_y_especulativo() -> None:
    universo, ratings = universo_y_ratings()
    serie = pd.concat(
        [
            construir_serie("AAA", list(np.full(50, 12.0))),
            construir_serie("BBB", list(np.full(50, 6.0))),
            construir_serie("CCC", list(np.full(50, 2.0))),
        ],
        ignore_index=True,
    )

    tabla, c = analysis.ordenar_por_rating(serie, universo, ratings)

    assert list(tabla["grado"]) == ["inversion", "inversion", "especulativo"]
    assert c["separacion_entre_grados"] > 0


def test_un_escalon_no_numerico_se_rechaza() -> None:
    """Un rating mal copiado contaminaria todo el ordenamiento."""
    _, ratings = universo_y_ratings()
    ratings.loc[0, "escalon"] = "AA"

    with pytest.raises(ConfiguracionInvalida, match="escalon"):
        analysis.escalon_vigente(ratings)


# ---------------------------------------------------------------------------
# Grupos y orquestacion
# ---------------------------------------------------------------------------


def test_la_comparacion_de_grupos_usa_la_mediana() -> None:
    """Con seis empresas, una sola caida enorme arrastraria el promedio."""
    universo, _ = universo_y_ratings()
    serie = pd.concat(
        [
            construir_serie("AAA", list(np.full(60, 10.0))),
            construir_serie("BBB", list(np.full(60, 10.0))),
            construir_serie("CCC", list(np.full(60, 1.0))),
        ],
        ignore_index=True,
    )

    tabla = analysis.comparar_grupos(serie, universo)
    base = tabla[tabla["grupo"] == "base"]["DD_r_mediana"]

    assert (base == 10.0).all(), "una empresa de otro grupo no debe arrastrar"
    assert set(tabla["grupo"]) == {"base", "estres"}


def test_sin_eventos_el_estudio_sale_vacio_pero_con_esquema() -> None:
    """Una tabla vacia es un estado valido, no un fallo."""
    serie = construir_serie("AAA", list(np.full(800, 5.0)))
    vacio = pd.DataFrame(columns=["ticker", "fecha", "descripcion"])

    tabla = analysis.estudiar_eventos(serie, vacio)

    assert tabla.empty
    assert "dias_de_anticipacion" in tabla.columns


def test_un_evento_de_una_empresa_ausente_se_reporta() -> None:
    """No desaparece: queda con su motivo."""
    serie = construir_serie("AAA", list(np.full(800, 5.0)))
    eventos = pd.DataFrame(
        [{"ticker": "ZZZ", "fecha": "2022-01-03", "descripcion": "x"}]
    )

    tabla = analysis.estudiar_eventos(serie, eventos)

    assert len(tabla) == 1
    assert "no esta en la serie" in tabla.iloc[0]["motivo"]


def test_una_serie_inexistente_se_rechaza(tmp_path) -> None:
    with pytest.raises(ConfiguracionInvalida, match="no existe"):
        analysis.cargar_serie(tmp_path / "no_hay.parquet")
