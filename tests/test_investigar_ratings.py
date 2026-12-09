"""Pruebas del extractor de calificaciones (`src/investigar_ratings.py`).

Se prueban las funciones puras: la limpieza del HTML y la deteccion de
menciones. La localizacion del informe toca la red y va marcada `red`.
"""

from __future__ import annotations

import json

import pytest

from src.errores import DatoNoDisponible
from src.investigar_ratings import (
    extraer_menciones,
    limpiar_html,
    ultimo_informe,
)
from src.sec import crear_cliente


# ---------------------------------------------------------------------------
# Limpieza del HTML
# ---------------------------------------------------------------------------


def test_quita_etiquetas_y_descodifica_entidades() -> None:
    """Los informes de EDGAR usan entidades por todas partes."""
    bruto = "<p>Standard &amp; Poor&#8217;s nos califica <b>BBB+</b></p>"

    assert limpiar_html(bruto) == "Standard & Poor’s nos califica BBB+"


def test_descarta_el_contenido_de_script_y_style() -> None:
    """Sin esto, el CSS y el JavaScript meterian ruido en los fragmentos."""
    bruto = (
        "<style>.bb { color: red }</style>"
        "<p>Moody&#8217;s nos asigna Baa2</p>"
        "<script>var aa1 = 1;</script>"
    )

    limpio = limpiar_html(bruto)

    assert "color" not in limpio
    assert "var" not in limpio
    assert "Baa2" in limpio


def test_colapsa_los_espacios() -> None:
    """El HTML de EDGAR viene lleno de saltos de linea y tabuladores."""
    bruto = "<td>BBB-</td>\n\n\t  <td>Fitch</td>"

    assert limpiar_html(bruto) == "BBB- Fitch"


# ---------------------------------------------------------------------------
# Deteccion de menciones
# ---------------------------------------------------------------------------


def test_detecta_una_mencion_con_agencia_y_calificacion() -> None:
    """El caso normal: una frase de la seccion de liquidez."""
    texto = (
        "Our long-term debt is rated BBB- by S&P Global Ratings and Baa3 by "
        "Moody’s Investors Service as of the date of this report."
    )

    menciones = extraer_menciones(texto)

    assert len(menciones) == 1
    assert "BBB-" in menciones[0].calificaciones
    assert "Baa3" in menciones[0].calificaciones


def test_exige_contexto_de_agencia() -> None:
    """Una calificacion sin agencia cerca es casi siempre un falso positivo.

    `BB` y `A3` aparecen en notas al pie, referencias cruzadas y codigos de
    todo tipo dentro de un informe de cientos de paginas.
    """
    texto = "See Note BB and schedule A3 of the accompanying statements."

    assert extraer_menciones(texto) == []


def test_exige_una_calificacion_y_no_solo_la_agencia() -> None:
    """Hablar de una agencia sin dar la nota no sirve de fuente."""
    texto = (
        "We monitor our relationships with Moody’s and S&P on an ongoing "
        "basis as part of our treasury operations."
    )

    assert extraer_menciones(texto) == []


def test_la_expresion_credit_rating_tambien_vale_como_contexto() -> None:
    """Algunos informes dan la nota sin nombrar a la agencia en la frase."""
    texto = (
        "A downgrade of our credit rating below BBB- would increase the "
        "interest margin under our revolving facility."
    )

    menciones = extraer_menciones(texto)

    assert len(menciones) == 1
    assert "BBB-" in menciones[0].calificaciones


def test_no_confunde_las_letras_sueltas() -> None:
    """Se excluyen `A`, `B` y `C` sueltas a proposito.

    Se pierde la calificacion `A` simple, que habra que leer en el contexto
    del fragmento; a cambio se evitan cientos de falsos positivos.
    """
    texto = "Moody’s rates our commercial paper P-2 and our notes A."

    menciones = extraer_menciones(texto)

    assert menciones == [] or all(
        "A" not in m.calificaciones for m in menciones
    )


def test_los_fragmentos_no_se_solapan() -> None:
    """Dos calificaciones juntas dan un fragmento, no dos casi identicos."""
    texto = (
        "Our ratings are BBB+ from S&P, Baa1 from Moody’s and BBB+ from "
        "Fitch, all with stable outlook."
    )

    menciones = extraer_menciones(texto)

    assert len(menciones) == 1
    assert set(menciones[0].calificaciones) == {"BBB+", "Baa1"}


def test_respeta_el_maximo_de_fragmentos() -> None:
    """Un informe largo no debe producir un volcado inmanejable."""
    trozo = "S&P rates this series BBB-. " + "x" * 500
    texto = trozo * 20

    menciones = extraer_menciones(texto, maximo=3)

    assert len(menciones) == 3


def test_un_texto_sin_calificaciones_no_devuelve_nada() -> None:
    """La mayoria del informe no habla de esto."""
    texto = "Revenue increased 12% driven by higher unit volumes."

    assert extraer_menciones(texto) == []


# ---------------------------------------------------------------------------
# Paginacion del historial de presentaciones
# ---------------------------------------------------------------------------


def presentaciones(
    formas: list[str], fechas: list[str], paginas: list[dict] | None = None
) -> dict:
    """Respuesta de `submissions` con la forma real de la API."""
    return {
        "cik": 1045810,
        "name": "PRUEBA",
        "filings": {
            "recent": _bloque(formas, fechas),
            "files": paginas or [],
        },
    }


def _bloque(formas: list[str], fechas: list[str]) -> dict:
    """Arrays paralelos, como los devuelve la SEC."""
    return {
        "form": formas,
        "filingDate": fechas,
        "accessionNumber": [f"0000000000-00-{i:06d}" for i in range(len(formas))],
        "primaryDocument": [f"doc-{i}.htm" for i in range(len(formas))],
    }


def cliente_falso(respuestas: dict[str, bytes], registro: list[str]):
    """Cliente de la SEC con transporte falso, sin tocar la red."""

    def descargar(url: str, user_agent: str) -> tuple[int, bytes]:
        registro.append(url)
        for fragmento, cuerpo in respuestas.items():
            if fragmento in url:
                return 200, cuerpo
        return 404, b""

    return crear_cliente(
        "Pruebas pruebas@ejemplo.com",
        descargar=descargar,
        esperar=lambda _: None,
    )


def test_el_ultimo_informe_no_pide_paginas_antiguas() -> None:
    """La ruta normal cuesta UNA peticion, como antes de la paginacion.

    Importa porque `investigar` recorre treinta empresas: pedir las paginas
    antiguas de todas multiplicaria las peticiones a la SEC sin necesidad.
    """
    principal = presentaciones(
        ["10-K", "10-Q"],
        ["2026-02-26", "2025-11-01"],
        paginas=[
            {"name": "CIK0001045810-submissions-001.json",
             "filingFrom": "2010-01-01", "filingTo": "2019-12-31"},
        ],
    )
    registro: list[str] = []
    cliente = cliente_falso(
        {"CIK0001045810.json": json.dumps(principal).encode()}, registro
    )

    formulario, fecha, url = ultimo_informe(cliente, "0001045810")

    assert (formulario, fecha) == ("10-K", "2026-02-26")
    assert len(registro) == 1, "no debe pedirse ninguna pagina antigua"


def test_encuentra_un_informe_que_solo_esta_en_una_pagina_antigua() -> None:
    """**El defecto que dejo nueve filas de ratings.csv mal citadas.**

    El 10-K vigente al inicio de la ventana es de 2021 y no esta en el bloque
    reciente, asi que pedirlo fallaba con DatoNoDisponible y las filas de
    calificacion acabaron citando el informe mas reciente, que no contiene la
    calificacion que afirman.
    """
    principal = presentaciones(
        ["10-K"],
        ["2026-02-26"],
        paginas=[
            {"name": "CIK0001045810-submissions-001.json",
             "filingFrom": "2019-01-01", "filingTo": "2023-12-31"},
        ],
    )
    antigua = _bloque(["10-Q", "10-K", "10-K"],
                      ["2021-05-01", "2021-02-25", "2020-02-27"])
    registro: list[str] = []
    cliente = cliente_falso(
        {
            "CIK0001045810.json": json.dumps(principal).encode(),
            "submissions-001.json": json.dumps(antigua).encode(),
        },
        registro,
    )

    formulario, fecha, url = ultimo_informe(
        cliente, "0001045810", antes_de="2021-11-25"
    )

    assert (formulario, fecha) == ("10-K", "2021-02-25")
    assert "doc-1.htm" in url
    assert len(registro) == 2, "se pide la principal y una pagina antigua"


def test_salta_las_paginas_que_no_pueden_contener_lo_buscado() -> None:
    """Una pagina que empieza despues de la fecha limite no se pide."""
    principal = presentaciones(
        ["10-K"],
        ["2026-02-26"],
        paginas=[
            {"name": "pagina-nueva.json",
             "filingFrom": "2024-01-01", "filingTo": "2025-12-31"},
            {"name": "pagina-vieja.json",
             "filingFrom": "2015-01-01", "filingTo": "2023-12-31"},
        ],
    )
    vieja = _bloque(["10-K"], ["2021-02-25"])
    registro: list[str] = []
    cliente = cliente_falso(
        {
            "CIK0001045810.json": json.dumps(principal).encode(),
            "pagina-vieja.json": json.dumps(vieja).encode(),
        },
        registro,
    )

    _, fecha, _ = ultimo_informe(cliente, "0001045810", antes_de="2021-11-25")

    assert fecha == "2021-02-25"
    assert not any("pagina-nueva" in u for u in registro), (
        "la pagina que empieza en 2024 no puede tener nada anterior a 2021"
    )


def test_una_pagina_que_falla_no_aborta_la_busqueda() -> None:
    """Si una pagina no responde, se sigue con las demas."""
    principal = presentaciones(
        ["10-K"],
        ["2026-02-26"],
        paginas=[
            {"name": "pagina-caida.json",
             "filingFrom": "2019-01-01", "filingTo": "2023-12-31"},
            {"name": "pagina-buena.json",
             "filingFrom": "2010-01-01", "filingTo": "2018-12-31"},
        ],
    )
    buena = _bloque(["10-K"], ["2018-02-20"])
    registro: list[str] = []
    cliente = cliente_falso(
        {
            "CIK0001045810.json": json.dumps(principal).encode(),
            "pagina-buena.json": json.dumps(buena).encode(),
        },
        registro,
    )

    _, fecha, _ = ultimo_informe(cliente, "0001045810", antes_de="2021-11-25")

    assert fecha == "2018-02-20"


def test_si_no_hay_informe_en_ninguna_pagina_se_dice() -> None:
    """FR-011: la ausencia se propaga, no se devuelve algo parecido."""
    principal = presentaciones(["10-K"], ["2026-02-26"], paginas=[])
    registro: list[str] = []
    cliente = cliente_falso(
        {"CIK0001045810.json": json.dumps(principal).encode()}, registro
    )

    with pytest.raises(DatoNoDisponible, match="anterior a 2021-11-25"):
        ultimo_informe(cliente, "0001045810", antes_de="2021-11-25")


# ---------------------------------------------------------------------------
# Integracion real
# ---------------------------------------------------------------------------


@pytest.mark.red
def test_integracion_localiza_un_informe_real() -> None:
    """Comprueba que las rutas del archivo de EDGAR estan bien construidas.

    El CIK va sin ceros a la izquierda y el expediente sin guiones, al
    contrario que en el resto de las rutas de la SEC: es facil equivocarse y
    solo una llamada real lo descarta.
    """
    import os

    from dotenv import load_dotenv

    from src import config
    from src.investigar_ratings import ultimo_informe
    from src.sec import crear_cliente

    load_dotenv(config.RAIZ / ".env")
    ua = os.getenv("SEC_USER_AGENT")
    if not ua:
        pytest.skip("falta SEC_USER_AGENT en .env")

    cliente = crear_cliente(ua)
    formulario, fecha, url = ultimo_informe(cliente, "0001045810")

    assert formulario == "10-K"
    assert fecha >= "2024-01-01"
    assert url.startswith("https://www.sec.gov/Archives/edgar/data/1045810/")

    codigo, cuerpo = cliente.obtener(url)
    assert codigo == 200
    assert len(cuerpo) > 100_000, "un 10-K pesa cientos de kilobytes"
