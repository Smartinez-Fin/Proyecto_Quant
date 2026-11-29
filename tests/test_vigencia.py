"""Pruebas de la vigencia temporal (`src/vigencia.py`).

Es el modulo que sostiene el principio I de la constitucion. Cada prueba de
aqui defiende una forma concreta de fuga de informacion futura.
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

import pytest

from src.modelos import Hecho, hechos_desde_respuesta
from src.vigencia import serie_vigente, valor_vigente

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def hechos_reales() -> list[Hecho]:
    """Deuda de largo plazo real de NVIDIA: 29 hechos con reexpresiones."""
    respuesta = json.loads(
        (FIXTURES / "sec_deuda_largo_nvda.json").read_text(encoding="utf-8")
    )
    return hechos_desde_respuesta(respuesta, "deuda_largo")


# ---------------------------------------------------------------------------
# Casos construidos a mano: una sola regla por prueba
# ---------------------------------------------------------------------------


def test_ignora_un_hecho_publicado_despues_de_la_fecha() -> None:
    """Un dato publicado el dia 20 no existe para quien calcula el dia 19."""
    hechos = [Hecho(end=date(2024, 3, 31), filed=date(2024, 4, 20), valor=100.0)]

    assert valor_vigente(hechos, date(2024, 4, 19)) is None
    assert valor_vigente(hechos, date(2024, 4, 20)) is not None


def test_devuelve_none_antes_de_la_primera_publicacion() -> None:
    """Que un dato no existiera aun es informacion, no un hueco a rellenar."""
    hechos = [
        Hecho(end=date(2024, 3, 31), filed=date(2024, 4, 20), valor=100.0),
        Hecho(end=date(2024, 6, 30), filed=date(2024, 7, 20), valor=110.0),
    ]

    assert valor_vigente(hechos, date(2024, 1, 1)) is None


def test_arrastra_el_ultimo_dato_publicado() -> None:
    """Entre dos publicaciones sigue vigente la anterior (FR-005)."""
    hechos = [
        Hecho(end=date(2024, 3, 31), filed=date(2024, 4, 20), valor=100.0),
        Hecho(end=date(2024, 6, 30), filed=date(2024, 7, 20), valor=110.0),
    ]

    vigente = valor_vigente(hechos, date(2024, 7, 19))
    assert vigente is not None
    assert vigente.valor == 100.0
    assert vigente.end == date(2024, 3, 31)

    vigente = valor_vigente(hechos, date(2024, 7, 20))
    assert vigente is not None
    assert vigente.valor == 110.0


def test_una_reexpresion_no_contamina_el_pasado() -> None:
    """El caso de FR-006: el mismo periodo republicado con otro valor.

    **Fixture derivado**: los datos reales de NVIDIA republican el mismo
    periodo con el valor *identico*, asi que no sirven para este caso. Aqui se
    toman las fechas y la estructura reales y se altera el valor de la segunda
    publicacion a proposito, para que la diferencia sea observable.
    """
    original = Hecho(
        end=date(2024, 1, 28),
        filed=date(2024, 2, 21),
        valor=8_459_000_000.0,
        accn="0001045810-24-000029",
    )
    corregido = original._replace(
        filed=date(2025, 2, 26),
        valor=8_900_000_000.0,  # valor alterado a proposito
        accn="0001045810-25-000023",
    )
    hechos = [original, corregido]

    # Antes de la correccion, el mercado solo conocia el valor original.
    antes = valor_vigente(hechos, date(2024, 6, 30))
    assert antes is not None
    assert antes.valor == 8_459_000_000.0

    # Despues, el valor corregido pasa a ser el vigente.
    despues = valor_vigente(hechos, date(2025, 3, 1))
    assert despues is not None
    assert despues.valor == 8_900_000_000.0


def test_prefiere_el_periodo_mas_reciente_sobre_la_publicacion_mas_reciente() -> None:
    """Un comparativo antiguo republicado hoy no desplaza al periodo nuevo.

    Es el error que cometeria un algoritmo que solo mirara `filed`: el informe
    del segundo trimestre incluye el primero como comparativo, y ambos quedan
    publicados el mismo dia.
    """
    hechos = [
        Hecho(end=date(2024, 3, 31), filed=date(2024, 7, 20), valor=100.0),
        Hecho(end=date(2024, 6, 30), filed=date(2024, 7, 20), valor=110.0),
    ]

    vigente = valor_vigente(hechos, date(2024, 8, 1))
    assert vigente is not None
    assert vigente.end == date(2024, 6, 30)
    assert vigente.valor == 110.0


def test_el_desempate_es_determinista() -> None:
    """Dos publicaciones del mismo periodo y el mismo dia: resultado estable.

    Sin un desempate explicito, el resultado dependeria del orden en que
    llegaran los datos y los tests serian inestables.
    """
    a = Hecho(
        end=date(2024, 3, 31), filed=date(2024, 4, 20), valor=100.0, accn="aaa"
    )
    b = Hecho(
        end=date(2024, 3, 31), filed=date(2024, 4, 20), valor=200.0, accn="bbb"
    )

    primero = valor_vigente([a, b], date(2024, 5, 1))
    segundo = valor_vigente([b, a], date(2024, 5, 1))

    assert primero == segundo
    assert primero is not None
    assert primero.accn == "bbb"


def test_sin_hechos_devuelve_none() -> None:
    """Una lista vacia no puede producir un valor."""
    assert valor_vigente([], date(2024, 5, 1)) is None


# ---------------------------------------------------------------------------
# Sobre los datos reales de NVIDIA
# ---------------------------------------------------------------------------


def test_invariante_del_principio_i_sobre_datos_reales(
    hechos_reales: list[Hecho],
) -> None:
    """**La prueba central**: barrido diario de cuatro anios sobre datos reales.

    Ninguna fecha puede devolver un hecho publicado despues de esa fecha. Es el
    invariante que sostiene SC-003 y toda la tesis del proyecto.
    """
    dia = date(2023, 1, 1)
    fin = date(2026, 11, 24)
    comprobadas = 0

    while dia <= fin:
        vigente = valor_vigente(hechos_reales, dia)
        if vigente is not None:
            assert vigente.filed <= dia, (
                f"fuga temporal el {dia}: se uso un dato publicado el "
                f"{vigente.filed}"
            )
            comprobadas += 1
        dia += timedelta(days=1)

    assert comprobadas > 1300, "el barrido deberia cubrir casi toda la ventana"


def test_el_primer_dato_real_aparece_en_su_fecha_de_publicacion(
    hechos_reales: list[Hecho],
) -> None:
    """La deuda de NVIDIA del cierre de enero de 2023 se publico el 2023-02-24."""
    assert valor_vigente(hechos_reales, date(2023, 2, 23)) is None

    vigente = valor_vigente(hechos_reales, date(2023, 2, 24))
    assert vigente is not None
    assert vigente.end == date(2023, 1, 29)
    assert vigente.filed == date(2023, 2, 24)
    assert vigente.valor == 9_703_000_000.0


def test_valor_real_despues_del_informe_anual_de_2024(
    hechos_reales: list[Hecho],
) -> None:
    """Tras el 10-K del 2024-02-21 queda vigente el cierre del 2024-01-28."""
    vigente = valor_vigente(hechos_reales, date(2024, 3, 15))
    assert vigente is not None
    assert vigente.end == date(2024, 1, 28)
    assert vigente.valor == 8_459_000_000.0


# ---------------------------------------------------------------------------
# Serie diaria
# ---------------------------------------------------------------------------


def test_la_serie_no_crea_filas_sin_dato() -> None:
    """Las fechas sin dato no generan fila: no se rellenan ni se interpolan."""
    hechos = [Hecho(end=date(2024, 3, 31), filed=date(2024, 4, 20), valor=100.0)]
    fechas = [date(2024, 4, 18), date(2024, 4, 19), date(2024, 4, 22)]

    serie = serie_vigente(hechos, fechas)

    assert len(serie) == 1
    assert serie.iloc[0]["fecha"] == date(2024, 4, 22)


def test_la_serie_sale_ordenada_y_con_las_columnas_de_auditoria() -> None:
    """Las columnas `end`, `filed` y `accn` permiten auditar por consulta."""
    hechos = [
        Hecho(
            end=date(2024, 3, 31),
            filed=date(2024, 4, 20),
            valor=100.0,
            accn="a1",
            etiqueta="us-gaap:DebtCurrent",
        )
    ]
    fechas = [date(2024, 5, 3), date(2024, 5, 1), date(2024, 5, 2)]

    serie = serie_vigente(hechos, fechas)

    assert list(serie.columns) == [
        "fecha",
        "valor",
        "end",
        "filed",
        "accn",
        "etiqueta",
    ]
    assert list(serie["fecha"]) == sorted(fechas)
    assert (serie["filed"] <= serie["fecha"]).all()


def test_la_serie_vacia_conserva_las_columnas() -> None:
    """Un resultado vacio debe poder concatenarse sin romper el esquema."""
    serie = serie_vigente([], [date(2024, 5, 1)])

    assert serie.empty
    assert "filed" in serie.columns
