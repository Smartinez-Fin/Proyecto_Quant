"""Comprueba que cada cita de `ratings.csv` sostiene lo que afirma.

El principio III de la constitución dice que las calificaciones son «el único
punto donde no hay trazabilidad automática», porque son una recopilación manual.
Esta prueba la crea: descarga cada documento citado y comprueba que la
calificación de la fila aparece en él, en un contexto de agencia.

Hace falta porque el problema no es hipotético. Ocho filas citaban el 10-K
**más reciente** de su empresa en lugar del vigente al inicio de la ventana del
estudio, de modo que afirmaban una calificación de 2021 apoyándose en un
documento de 2026 que no la menciona. Las calificaciones eran correctas; las
citas no sostenían nada, y para el principio III eso es igual de grave que un
dato falso.

Va marcada `red` porque descarga del orden de 35 informes anuales y pesa más de
cien megabytes. No es una prueba de cada ejecución: es la que se corre al tocar
`datos_entrada/ratings.csv`.
"""

from __future__ import annotations

import os
from collections import defaultdict

import pandas as pd
import pytest
from dotenv import load_dotenv

from src import config
from src.investigar_ratings import extraer_menciones, limpiar_html
from src.sec import crear_cliente

#: Filas cuya calificación se **deduce** de una narración en lugar de citarse.
#: No es un fallo de cita: el documento contiene el texto del que se deduce,
#: pero no la calificación previa en sí.
#:
#: Whirlpool narra en su 10-K que Moody's «downgraded our senior unsecured debt
#: rating to Ba1» y que S&P «downgraded our unsecured debt rating to BB+». De
#: ahí se deduce que antes eran Baa3 y BBB-, suponiendo un movimiento de un solo
#: escalón. Es una inferencia razonable y queda declarada como tal.
INFERIDAS = {("WHR", "BBB-"), ("WHR", "Baa3")}

#: Filas correctas que el extractor **no puede** detectar.
#:
#: `A` a secas es una calificación válida de S&P y de Fitch, pero el extractor
#: la excluye a propósito: una sola letra `A` aparece en cualquier texto inglés
#: como artículo, y admitirla llenaría el resultado de ruido. Hay un test que
#: protege esa exclusión (`test_no_confunde_las_letras_sueltas`).
#:
#: La consecuencia es que estas dos filas hay que verificarlas leyendo el
#: documento. Se hizo, y el texto citado queda aquí para que la próxima persona
#: no tenga que repetirlo:
#:
#: - PFE: «Our current long-term and short-term credit ratings assigned by
#:   Standard & Poor's are **A** and A-1, respectively».
#: - SWK: «strong investment grade credit ratings from the major U.S. rating
#:   agencies on its senior unsecured debt (S&P **A**, Fitch A-, Moody's Baa1)».
CIEGAS_AL_EXTRACTOR = {("PFE", "S&P", "A"), ("SWK", "S&P", "A")}


@pytest.mark.red
def test_cada_cita_contiene_la_calificacion_que_afirma() -> None:
    """Ninguna fila de nivel regulador cita un documento que no la sostenga."""
    load_dotenv(config.RAIZ / ".env")
    user_agent = os.getenv("SEC_USER_AGENT")
    if not user_agent:
        pytest.skip("falta SEC_USER_AGENT en .env")

    cliente = crear_cliente(user_agent)
    ratings = pd.read_csv(config.RUTA_ENTRADA / "ratings.csv")
    del_regulador = ratings[ratings["fuente_nivel"] == "regulador"]
    assert not del_regulador.empty, "deberia haber filas de nivel regulador"

    por_url: dict[str, list] = defaultdict(list)
    for fila in del_regulador.itertuples():
        por_url[fila.fuente_url].append(fila)

    fallos: list[str] = []
    comprobadas = 0

    for url, filas in sorted(por_url.items()):
        codigo, cuerpo = cliente.obtener(url)
        if codigo != 200:
            fallos.append(
                f"{sorted({f.ticker for f in filas})}: el documento citado "
                f"devolvio HTTP {codigo} -> {url}"
            )
            continue

        detectadas: set[str] = set()
        for mencion in extraer_menciones(
            limpiar_html(cuerpo.decode("utf-8", errors="replace"))
        ):
            detectadas.update(mencion.calificaciones)

        for fila in filas:
            if fila.calificacion in detectadas:
                comprobadas += 1
            elif (fila.ticker, fila.calificacion) in INFERIDAS:
                continue
            elif (fila.ticker, fila.agencia, fila.calificacion) in CIEGAS_AL_EXTRACTOR:
                continue
            else:
                fallos.append(
                    f"{fila.ticker} {fila.agencia} {fila.calificacion} "
                    f"({fila.tipo}, {fila.fecha}): la calificacion no aparece "
                    f"en el documento citado -> {url}"
                )

    assert not fallos, "citas que no sostienen lo que afirman:\n  - " + "\n  - ".join(
        fallos
    )
    assert comprobadas >= 80, (
        f"solo se comprobaron {comprobadas} filas; se esperaban al menos 80"
    )


def test_las_excepciones_declaradas_siguen_siendo_necesarias() -> None:
    """Si una excepción deja de hacer falta, hay que quitarla.

    No va marcada `red`: solo lee `ratings.csv`, así que corre siempre y avisa
    en cuanto una excepción se queda huérfana.

    Una lista de excepciones que nadie revisa acaba tapando defectos nuevos. Si
    el extractor aprende a detectar la `A` de una sola letra, estas dos filas
    pasarán la comprobación normal y la excepción sobrará.
    """
    ratings = pd.read_csv(config.RUTA_ENTRADA / "ratings.csv")
    claves = {
        (fila.ticker, fila.agencia, fila.calificacion)
        for fila in ratings.itertuples()
    }
    sobrantes = CIEGAS_AL_EXTRACTOR - claves
    assert not sobrantes, (
        f"estas excepciones ya no corresponden a ninguna fila: {sobrantes}"
    )

    claves_inferidas = {
        (fila.ticker, fila.calificacion) for fila in ratings.itertuples()
    }
    sobrantes = INFERIDAS - claves_inferidas
    assert not sobrantes, (
        f"estas inferencias ya no corresponden a ninguna fila: {sobrantes}"
    )
