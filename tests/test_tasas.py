"""Pruebas de la tasa libre de riesgo (`src/tasas.py`).

El fixture real contiene los dos casos que importan: Accion de Gracias, cuando
cierran los dos mercados, y Columbus Day y Veterans Day, cuando la bolsa abre y
el mercado de bonos cierra. Esos son los que obligan al arrastre (D-11).
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from src import config
from src.errores import FuenteInaccesible, ValorImposible
from src.tasas import descargar_tasa_libre_riesgo

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def csv_real() -> bytes:
    """Fixture real recortado: 75 filas con 5 dias sin tasa."""
    return (FIXTURES / "tasa_dgs1.csv").read_bytes()


def transporte(cuerpo: bytes, codigo: int = 200):
    """Transporte falso que devuelve siempre el mismo cuerpo."""
    return lambda url: (codigo, cuerpo)


def csv(filas: str) -> bytes:
    """Construye un CSV con la cabecera real verificada en D-11."""
    return ("observation_date,DGS1\n" + filas).encode("utf-8")


# ---------------------------------------------------------------------------
# Lectura y unidades
# ---------------------------------------------------------------------------


def test_la_tasa_sale_en_forma_decimal() -> None:
    """`4.61` significa 4,61 %, es decir 0,0461.

    Un error de factor 100 aqui no daria ningun fallo: la formula de Merton
    aceptaria una tasa del 461 % sin quejarse.
    """
    cuerpo = csv("2024-01-02,4.61\n2024-01-03,4.58\n")

    serie = descargar_tasa_libre_riesgo(
        date(2024, 1, 2), date(2024, 1, 3), descargar=transporte(cuerpo)
    )

    assert serie["r_anual"].iloc[0] == pytest.approx(0.0461)
    assert serie["r_anual"].iloc[1] == pytest.approx(0.0458)


def test_lee_la_columna_por_su_nombre_real() -> None:
    """La cabecera es `observation_date`, no `DATE` (D-11)."""
    cuerpo = csv("2024-01-02,4.61\n")

    serie = descargar_tasa_libre_riesgo(
        date(2024, 1, 2), date(2024, 1, 2), descargar=transporte(cuerpo)
    )

    assert list(serie.columns) == ["fecha", "r_anual", "arrastrada"]
    assert serie["fecha"].iloc[0] == date(2024, 1, 2)


def test_admite_una_tasa_negativa() -> None:
    """Ha ocurrido en otros mercados: no es un error de datos."""
    cuerpo = csv("2024-01-02,-0.25\n")

    serie = descargar_tasa_libre_riesgo(
        date(2024, 1, 2), date(2024, 1, 2), descargar=transporte(cuerpo)
    )

    assert serie["r_anual"].iloc[0] == pytest.approx(-0.0025)


def test_un_valor_ilegible_falla_en_lugar_de_volverse_un_hueco() -> None:
    """Si la fuente cambiara de formato, hay que enterarse.

    Con conversion numerica automatica, un valor corrupto se volveria un hueco
    silencioso y el arrastre lo taparia.
    """
    cuerpo = csv("2024-01-02,4.61\n2024-01-03,cuatro coma cinco\n")

    with pytest.raises(ValorImposible, match="ilegible"):
        descargar_tasa_libre_riesgo(
            date(2024, 1, 2), date(2024, 1, 3), descargar=transporte(cuerpo)
        )


# ---------------------------------------------------------------------------
# El arrastre
# ---------------------------------------------------------------------------


def test_arrastra_la_ultima_tasa_publicada_y_lo_marca() -> None:
    """Un dia sin publicacion toma el valor anterior, marcado como arrastrado.

    La marca importa: sin ella, un valor arrastrado se confundiria con una
    observacion real (FR-012).
    """
    cuerpo = csv("2024-01-02,4.61\n2024-01-03,\n2024-01-04,4.55\n")

    serie = descargar_tasa_libre_riesgo(
        date(2024, 1, 2), date(2024, 1, 4), descargar=transporte(cuerpo)
    )

    assert len(serie) == 3
    assert serie["r_anual"].iloc[1] == pytest.approx(0.0461)
    assert list(serie["arrastrada"]) == [False, True, False]


def test_el_margen_previo_cubre_el_primer_dia_de_la_ventana() -> None:
    """El 2021-11-25 fue Accion de Gracias: el primer dia no tiene tasa.

    Sin leer un margen anterior al inicio de la ventana, ese dia se perderia.
    """
    cuerpo = csv("2021-11-24,0.24\n2021-11-25,\n2021-11-26,0.25\n")

    serie = descargar_tasa_libre_riesgo(
        date(2021, 11, 25), date(2021, 11, 26), descargar=transporte(cuerpo)
    )

    assert len(serie) == 2
    assert serie["fecha"].iloc[0] == date(2021, 11, 25)
    assert serie["r_anual"].iloc[0] == pytest.approx(0.0024)
    assert bool(serie["arrastrada"].iloc[0]) is True


def test_un_dia_sin_nada_anterior_no_genera_fila() -> None:
    """Si no hay valor previo, no se inventa: la fila no existe."""
    cuerpo = csv("2024-01-02,\n2024-01-03,4.58\n")

    serie = descargar_tasa_libre_riesgo(
        date(2024, 1, 2), date(2024, 1, 3), descargar=transporte(cuerpo)
    )

    assert len(serie) == 1
    assert serie["fecha"].iloc[0] == date(2024, 1, 3)


# ---------------------------------------------------------------------------
# Sobre el fixture real
# ---------------------------------------------------------------------------


def test_sobre_datos_reales_el_arrastre_cubre_los_festivos_de_bonos(
    csv_real: bytes,
) -> None:
    """Columbus Day y Veterans Day: la bolsa abre y los bonos cierran.

    Son los dias en que hay precio y no hay tasa, y por tanto los que de
    verdad justifican el arrastre.
    """
    serie = descargar_tasa_libre_riesgo(
        date(2025, 10, 1), date(2025, 11, 28), descargar=transporte(csv_real)
    )

    por_fecha = serie.set_index("fecha")

    for dia, nombre in [
        (date(2025, 10, 13), "Columbus Day"),
        (date(2025, 11, 11), "Veterans Day"),
    ]:
        assert dia in por_fecha.index, f"{nombre} deberia tener fila"
        assert bool(por_fecha.loc[dia, "arrastrada"]) is True, (
            f"{nombre} deberia estar marcado como arrastrado"
        )
        assert por_fecha.loc[dia, "r_anual"] > 0


def test_sobre_datos_reales_las_tasas_son_plausibles(csv_real: bytes) -> None:
    """Comprobacion de magnitud: la tasa a un ano en 2025 rondaba el 4 %."""
    serie = descargar_tasa_libre_riesgo(
        date(2025, 10, 1), date(2025, 11, 28), descargar=transporte(csv_real)
    )

    assert (serie["r_anual"] > 0.02).all()
    assert (serie["r_anual"] < 0.08).all()


def test_sobre_datos_reales_el_primer_dia_de_la_ventana_se_resuelve(
    csv_real: bytes,
) -> None:
    """El caso real completo: 2021-11-25 arrastra el 0,24 % del dia anterior."""
    serie = descargar_tasa_libre_riesgo(
        date(2021, 11, 25), date(2021, 12, 31), descargar=transporte(csv_real)
    )

    primera = serie.iloc[0]
    assert primera["fecha"] == date(2021, 11, 25)
    assert primera["r_anual"] == pytest.approx(0.0024)
    assert bool(primera["arrastrada"]) is True


# ---------------------------------------------------------------------------
# Fallos de la fuente
# ---------------------------------------------------------------------------


def test_un_codigo_de_error_aborta_sin_valor_por_defecto() -> None:
    """No hay tasa de reserva: una tasa inventada daria una DD falsa."""
    with pytest.raises(FuenteInaccesible, match="codigo 503"):
        descargar_tasa_libre_riesgo(
            date(2024, 1, 2), date(2024, 1, 3), descargar=transporte(b"", 503)
        )


def test_un_cuerpo_vacio_aborta() -> None:
    """Un cuerpo vacio es un fallo, no una serie sin observaciones."""
    with pytest.raises(FuenteInaccesible, match="cuerpo vacio"):
        descargar_tasa_libre_riesgo(
            date(2024, 1, 2), date(2024, 1, 3), descargar=transporte(b"   ")
        )


def test_una_ventana_fuera_del_rango_de_la_fuente_aborta() -> None:
    """Pedir 2030 a una serie que acaba en 2024 es un error, no un vacio."""
    cuerpo = csv("2024-01-02,4.61\n")

    with pytest.raises(FuenteInaccesible, match="no cubre la ventana"):
        descargar_tasa_libre_riesgo(
            date(2030, 1, 1), date(2030, 12, 31), descargar=transporte(cuerpo)
        )


def test_una_cobertura_anomala_aborta() -> None:
    """La leccion de D-12: pocas filas no es un calendario con festivos.

    Se piden dos meses y la fuente devuelve tres dias. Eso es un fallo.
    """
    cuerpo = csv("2024-01-02,4.61\n2024-01-03,4.60\n2024-01-04,4.59\n")

    with pytest.raises(FuenteInaccesible, match="dias laborables"):
        descargar_tasa_libre_riesgo(
            date(2024, 1, 1), date(2024, 2, 29), descargar=transporte(cuerpo)
        )


def test_la_comprobacion_de_cobertura_no_se_aplica_a_ventanas_cortas() -> None:
    """Una ventana de pocos dias no admite una comprobacion por proporcion.

    Con dos dias, un solo festivo seria el 50 % y la comprobacion abortaria
    algo perfectamente legitimo. El umbral solo tiene sentido con ventanas
    grandes, que son las de produccion.
    """
    cuerpo = csv("2024-01-02,\n2024-01-03,4.58\n")

    serie = descargar_tasa_libre_riesgo(
        date(2024, 1, 2), date(2024, 1, 3), descargar=transporte(cuerpo)
    )

    assert len(serie) == 1


def test_un_csv_de_una_sola_columna_aborta() -> None:
    """Un cambio de formato de la fuente debe doler, no adivinarse."""
    cuerpo = b"observation_date\n2024-01-02\n"

    with pytest.raises(FuenteInaccesible, match="dos columnas"):
        descargar_tasa_libre_riesgo(
            date(2024, 1, 2), date(2024, 1, 2), descargar=transporte(cuerpo)
        )


# ---------------------------------------------------------------------------
# Integracion real
# ---------------------------------------------------------------------------


@pytest.mark.red
def test_integracion_contra_la_fuente_real() -> None:
    """Descarga de verdad la serie completa y comprueba la ventana.

    **FRED no es accesible desde el entorno de desarrollo asistido** (D-08),
    asi que esta prueba la ejecuta el autor en su maquina:
        pytest -m red tests/test_tasas.py
    """
    serie = descargar_tasa_libre_riesgo()

    assert len(serie) > 1200, "la ventana de cinco anios deberia tener ~1.250 dias"
    assert serie["fecha"].iloc[0] >= config.VENTANA_INICIO
    assert serie["fecha"].iloc[-1] <= config.VENTANA_FIN
    assert (serie["r_anual"] > -0.01).all()
    assert (serie["r_anual"] < 0.15).all()
    assert serie["arrastrada"].sum() > 0, "deberia haber dias arrastrados"
