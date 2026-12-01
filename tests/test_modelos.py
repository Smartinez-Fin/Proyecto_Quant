"""Pruebas de la lectura de respuestas de la SEC (`src/modelos.py`)."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from src.errores import DatoNoDisponible
from src.modelos import Hecho, hechos_desde_respuesta

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def respuesta_deuda() -> dict:
    """Respuesta real de `companyconcept` para la deuda de largo plazo."""
    return json.loads(
        (FIXTURES / "sec_deuda_largo_nvda.json").read_text(encoding="utf-8")
    )


def test_lee_la_respuesta_real(respuesta_deuda: dict) -> None:
    """Sobre datos reales: 29 hechos, con etiqueta y CIK bien formados."""
    hechos = hechos_desde_respuesta(respuesta_deuda, "deuda_largo")

    assert len(hechos) == 29
    assert all(isinstance(h, Hecho) for h in hechos)
    assert {h.etiqueta for h in hechos} == {"us-gaap:LongTermDebtNoncurrent"}
    assert {h.concepto for h in hechos} == {"deuda_largo"}
    # El CIK debe quedar con ceros a la izquierda hasta 10 digitos (D-06):
    # sin ellos, las llamadas a la API fallan.
    assert {h.cik for h in hechos} == {"0001045810"}
    assert all(len(h.cik) == 10 for h in hechos)


def test_toda_fecha_de_publicacion_es_posterior_al_cierre(
    respuesta_deuda: dict,
) -> None:
    """Un balance se publica despues de cerrar el periodo, nunca antes."""
    hechos = hechos_desde_respuesta(respuesta_deuda, "deuda_largo")

    assert all(h.filed >= h.end for h in hechos)


def test_los_datos_reales_contienen_reexpresiones(respuesta_deuda: dict) -> None:
    """El mismo periodo aparece publicado varias veces, con distinto `accn`.

    Es el patron que obliga al algoritmo de vigencia a mirar `filed`: cada
    informe posterior incluye el periodo anterior como comparativo.
    """
    hechos = hechos_desde_respuesta(respuesta_deuda, "deuda_largo")

    por_periodo: dict[date, list[Hecho]] = {}
    for h in hechos:
        por_periodo.setdefault(h.end, []).append(h)

    repetidos = {e: v for e, v in por_periodo.items() if len(v) > 1}
    assert repetidos, "el fixture debe contener al menos una reexpresion"

    for periodo, lista in repetidos.items():
        fechas = {h.filed for h in lista}
        expedientes = {h.accn for h in lista}
        assert len(fechas) == len(lista), f"{periodo}: fechas filed repetidas"
        assert len(expedientes) == len(lista), f"{periodo}: expedientes repetidos"


def test_rechaza_un_hecho_sin_fecha_de_publicacion() -> None:
    """Sin `filed` no se puede saber cuando era conocido el dato."""
    respuesta = {
        "cik": 1045810,
        "taxonomy": "us-gaap",
        "tag": "DebtCurrent",
        "units": {"USD": [{"end": "2024-01-28", "val": 100, "accn": "x"}]},
    }

    with pytest.raises(DatoNoDisponible, match="sin fecha de publicacion"):
        hechos_desde_respuesta(respuesta, "deuda_corto")


def test_rechaza_un_hecho_sin_valor() -> None:
    """Un hecho sin valor no se descarta en silencio: se reporta."""
    respuesta = {
        "cik": 1045810,
        "taxonomy": "us-gaap",
        "tag": "DebtCurrent",
        "units": {
            "USD": [{"end": "2024-01-28", "filed": "2024-02-21", "val": None}]
        },
    }

    with pytest.raises(DatoNoDisponible, match="sin valor"):
        hechos_desde_respuesta(respuesta, "deuda_corto")


def test_rechaza_varias_unidades_en_la_misma_respuesta() -> None:
    """Mezclar USD con numero de acciones seria un error de lectura grave."""
    respuesta = {
        "cik": 1045810,
        "taxonomy": "us-gaap",
        "tag": "Algo",
        "units": {
            "USD": [{"end": "2024-01-28", "filed": "2024-02-21", "val": 1}],
            "shares": [{"end": "2024-01-28", "filed": "2024-02-21", "val": 2}],
        },
    }

    with pytest.raises(DatoNoDisponible, match="varias unidades"):
        hechos_desde_respuesta(respuesta, "deuda_corto")


def test_rechaza_una_respuesta_sin_unidades() -> None:
    """Una respuesta vacia es un fallo, no una empresa sin deuda."""
    respuesta = {"cik": 1045810, "taxonomy": "us-gaap", "tag": "Algo", "units": {}}

    with pytest.raises(DatoNoDisponible, match="no trae unidades"):
        hechos_desde_respuesta(respuesta, "deuda_corto")
