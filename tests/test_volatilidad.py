"""Pruebas de los estadísticos móviles.

Aquí vive la frontera temporal del modelo, así que estas pruebas son las que
tienen que detectar una fuga de información futura. La de mutación de SC-011 se
ejecuta a mano desplazando la ventana un día hacia el futuro: si estas pruebas
no fallan, no protegen nada.
"""

from __future__ import annotations

import math
from datetime import date, timedelta

import numpy as np
import pytest

from src import config, volatilidad


def calendario(dias: int, desde: date = date(2024, 1, 1)) -> list[date]:
    """Serie de fechas consecutivas, que para estas pruebas basta como calendario."""
    return [desde + timedelta(days=i) for i in range(dias)]


def serie_desde_retornos(retornos: np.ndarray, inicial: float = 100.0) -> np.ndarray:
    """Construye una serie de precios cuyos log-retornos son los dados."""
    return inicial * np.exp(np.concatenate([[0.0], np.cumsum(retornos)]))


# --------------------------------------------------------------------------
# Principio I: la ventana no mira al futuro
# --------------------------------------------------------------------------


def test_la_ventana_termina_en_el_dia_estimado_y_no_lo_pasa() -> None:
    """PRINCIPIO I: ninguna fecha de la ventana es posterior al día estimado."""
    fechas = calendario(400)
    for posicion in (252, 300, 399):
        fin = fechas[posicion]
        rebanada = volatilidad.indices_ventana(fechas, fin, ventana=252)
        assert rebanada is not None

        seleccionadas = fechas[rebanada]
        assert len(seleccionadas) == 253
        assert seleccionadas[-1] == fin
        assert max(seleccionadas) == fin
        assert all(f <= fin for f in seleccionadas)


def test_la_ventana_da_exactamente_los_retornos_pedidos() -> None:
    """253 observaciones producen 252 log-retornos."""
    fechas = calendario(400)
    rebanada = volatilidad.indices_ventana(fechas, fechas[300], ventana=252)
    precios = np.linspace(100.0, 200.0, 400)[rebanada]
    assert volatilidad.log_retornos(precios).size == config.VENTANA_VOLATILIDAD


def test_la_frontera_de_la_ventana_es_exacta() -> None:
    """Un día antes no hay historia suficiente; justo ahí, sí.

    Es la prueba que la mutación de SC-011 tiene que romper: desplazar el límite
    de la rebanada mueve esta frontera.
    """
    fechas = calendario(300)
    assert volatilidad.indices_ventana(fechas, fechas[251], ventana=252) is None
    assert volatilidad.indices_ventana(fechas, fechas[252], ventana=252) == slice(
        0, 253
    )


def test_ventana_incompleta_devuelve_none_y_no_una_ventana_corta() -> None:
    """FR-011: faltar historia es un motivo de descarte, no algo que se apaña."""
    fechas = calendario(100)
    assert volatilidad.indices_ventana(fechas, fechas[50], ventana=252) is None
    assert volatilidad.indices_ventana(fechas, fechas[0], ventana=252) is None


def test_un_dia_que_no_cotizo_es_un_error_distinto_de_la_ventana_incompleta() -> None:
    """Devolver None en los dos casos confundiría dos problemas distintos."""
    fechas = calendario(300)
    ausente = fechas[-1] + timedelta(days=5)
    with pytest.raises(ValueError, match="no cotizó"):
        volatilidad.indices_ventana(fechas, ausente, ventana=10)


def test_un_desorden_dentro_de_la_ventana_se_rechaza() -> None:
    """La ventana devuelta se comprueba, no solo la fecha final.

    Dos fechas intercambiadas en medio de la serie no estorban a la búsqueda del
    día estimado, así que sin esta comprobación la ventana saldría con fechas
    fuera de sitio y nadie se enteraría.
    """
    fechas = calendario(300)
    fechas[150], fechas[151] = fechas[151], fechas[150]
    with pytest.raises(ValueError, match="orden ascendente"):
        volatilidad.indices_ventana(fechas, fechas[260], ventana=252)


def test_un_desorden_que_rompe_la_busqueda_tambien_se_rechaza() -> None:
    """Si el día estimado no se localiza, se dice, en lugar de devolver otra cosa."""
    fechas = calendario(300)
    fechas[150], fechas[151] = fechas[151], fechas[150]
    with pytest.raises(ValueError):
        volatilidad.indices_ventana(fechas, fechas[151], ventana=10)


def test_un_desorden_fuera_de_la_ventana_no_la_contamina() -> None:
    """La comprobación mira el tramo que se usa, no la serie entera.

    Un desorden muy anterior a la ventana no afecta al resultado del día
    estimado, y bloquearlo sería descartar días por un problema que no les toca.
    """
    fechas = calendario(600)
    fechas[10], fechas[11] = fechas[11], fechas[10]
    rebanada = volatilidad.indices_ventana(fechas, fechas[500], ventana=252)
    assert rebanada == slice(248, 501)


def test_validar_orden_detecta_fechas_repetidas_y_descendentes() -> None:
    """El orden tiene que ser ascendente ESTRICTO: un duplicado también sobra."""
    volatilidad.validar_orden_estricto(calendario(10))

    repetidas = calendario(10)
    repetidas[5] = repetidas[4]
    with pytest.raises(ValueError, match="orden ascendente"):
        volatilidad.validar_orden_estricto(repetidas, empresa="XYZ")

    with pytest.raises(ValueError, match="orden ascendente"):
        volatilidad.validar_orden_estricto(list(reversed(calendario(10))))


def test_validar_orden_admite_series_triviales() -> None:
    """Una serie de cero o un elemento está trivialmente ordenada."""
    volatilidad.validar_orden_estricto([])
    volatilidad.validar_orden_estricto([date(2024, 1, 1)])


def test_una_ventana_negativa_o_nula_se_rechaza() -> None:
    fechas = calendario(300)
    with pytest.raises(ValueError, match="positiva"):
        volatilidad.indices_ventana(fechas, fechas[100], ventana=0)


# --------------------------------------------------------------------------
# Huecos de calendario (FR-018)
# --------------------------------------------------------------------------


def test_sin_calendario_de_referencia_se_supone_que_no_hay_huecos() -> None:
    """No se puede distinguir un festivo de un dato que falta sin referencia."""
    saltos = volatilidad.saltos_de_cotizacion(calendario(5))
    assert np.array_equal(saltos, np.ones(4, dtype=int))


def test_los_saltos_se_miden_contra_el_calendario_de_mercado() -> None:
    """Faltar dos días del calendario da un salto de tres."""
    mercado = calendario(10)
    serie = [mercado[0], mercado[1], mercado[4], mercado[5]]
    saltos = volatilidad.saltos_de_cotizacion(serie, mercado)
    assert np.array_equal(saltos, np.array([1, 3, 1]))


def test_una_fecha_fuera_del_calendario_se_rechaza() -> None:
    """Si la serie tiene un día que el mercado no tuvo, algo está mal antes."""
    mercado = calendario(10)
    posterior = mercado[-1] + timedelta(days=3)
    with pytest.raises(ValueError, match="calendario de mercado"):
        volatilidad.saltos_de_cotizacion([mercado[0], posterior], mercado)


def test_series_de_un_solo_elemento_no_tienen_saltos() -> None:
    assert volatilidad.saltos_de_cotizacion([date(2024, 1, 1)]).size == 0


# --------------------------------------------------------------------------
# Log-retornos
# --------------------------------------------------------------------------


def test_log_retornos_tiene_un_elemento_menos() -> None:
    assert volatilidad.log_retornos(np.array([100.0, 110.0, 99.0])).size == 2


def test_log_retornos_reproduce_el_cociente() -> None:
    retornos = volatilidad.log_retornos(np.array([100.0, 110.0]))
    assert retornos[0] == pytest.approx(math.log(1.10), rel=1e-15)


def test_log_retornos_rechaza_valores_no_positivos() -> None:
    """El logaritmo de un precio nulo o negativo no existe."""
    with pytest.raises(ValueError, match="no positivos"):
        volatilidad.log_retornos(np.array([100.0, 0.0, 90.0]))
    with pytest.raises(ValueError, match="no positivos"):
        volatilidad.log_retornos(np.array([100.0, -5.0]))


def test_log_retornos_necesita_al_menos_dos_observaciones() -> None:
    with pytest.raises(ValueError, match="dos observaciones"):
        volatilidad.log_retornos(np.array([100.0]))


# --------------------------------------------------------------------------
# Volatilidad
# --------------------------------------------------------------------------


def test_la_anualizacion_usa_252_dias_y_no_365() -> None:
    """D-05: la desviación se mide sobre días de mercado."""
    retornos = np.array([0.010, -0.005, 0.020, -0.011, 0.004, 0.007])
    sigma, _ = volatilidad.volatilidad_anualizada(serie_desde_retornos(retornos))

    diaria = float(np.std(retornos, ddof=1))
    assert sigma == pytest.approx(diaria * math.sqrt(252), rel=1e-12)
    assert sigma != pytest.approx(diaria * math.sqrt(365), rel=1e-6)


def test_la_volatilidad_usa_desviacion_de_muestra() -> None:
    """ddof=1: la media se estima de los mismos datos, dividir por n subestima."""
    retornos = np.array([0.01, -0.02, 0.03, -0.01])
    sigma, _ = volatilidad.volatilidad_anualizada(serie_desde_retornos(retornos))

    poblacional = float(np.std(retornos, ddof=0)) * math.sqrt(252)
    assert sigma > poblacional


def test_un_retorno_de_tres_dias_entra_dividido_por_raiz_de_tres() -> None:
    """FR-018: un retorno que abarca varios días no cuenta como de un día."""
    retornos = np.array([0.01, 0.03, 0.01, 0.02])
    saltos = np.array([1, 3, 1, 1])
    sigma, multidia = volatilidad.volatilidad_anualizada(
        serie_desde_retornos(retornos), saltos
    )

    esperado = float(np.std(retornos / np.sqrt(saltos), ddof=1)) * math.sqrt(252)
    assert sigma == pytest.approx(esperado, rel=1e-12)
    assert multidia == 1


def test_sin_huecos_la_normalizacion_no_cambia_nada() -> None:
    """Todos los saltos a uno debe dar lo mismo que no pasar saltos."""
    retornos = np.array([0.01, -0.02, 0.015, 0.004])
    serie = serie_desde_retornos(retornos)
    sin_saltos, _ = volatilidad.volatilidad_anualizada(serie)
    con_unos, multidia = volatilidad.volatilidad_anualizada(
        serie, np.ones(4, dtype=int)
    )
    assert sin_saltos == pytest.approx(con_unos, rel=1e-15)
    assert multidia == 0


def test_una_serie_que_no_se_movio_da_volatilidad_nula() -> None:
    """El caso que FR-012 descarta: una acción sin un solo movimiento."""
    sigma, _ = volatilidad.volatilidad_anualizada(np.full(10, 50.0))
    assert sigma == pytest.approx(0.0, abs=1e-15)
    assert sigma < config.UMBRAL_VOLATILIDAD_MINIMA


def test_la_volatilidad_necesita_al_menos_dos_retornos() -> None:
    with pytest.raises(ValueError, match="dos retornos"):
        volatilidad.volatilidad_anualizada(np.array([100.0, 101.0]))


def test_saltos_de_longitud_equivocada_se_rechazan() -> None:
    """Un desajuste silencioso alinearía mal retornos y saltos."""
    serie = serie_desde_retornos(np.array([0.01, 0.02, 0.03]))
    with pytest.raises(ValueError, match="no cuadran"):
        volatilidad.volatilidad_anualizada(serie, np.array([1, 1]))


def test_un_salto_menor_que_un_dia_se_rechaza() -> None:
    serie = serie_desde_retornos(np.array([0.01, 0.02]))
    with pytest.raises(ValueError, match="menor que un día"):
        volatilidad.volatilidad_anualizada(serie, np.array([1, 0]))


# --------------------------------------------------------------------------
# Deriva
# --------------------------------------------------------------------------


def test_la_deriva_es_el_retorno_total_entre_los_dias_transcurridos() -> None:
    """Sin huecos coincide con ln(final/inicial) / n."""
    serie = np.array([100.0, 101.0, 103.0, 102.0])
    mu = volatilidad.deriva_anualizada(serie)
    assert mu == pytest.approx(math.log(102.0 / 100.0) / 3 * 252, rel=1e-12)


def test_la_deriva_reparte_el_hueco_sobre_los_dias_reales() -> None:
    """La deriva normaliza por Delta, no por su raíz: son momentos distintos.

    Si alguien usara la misma normalización que la volatilidad, esta prueba lo
    delata. Es un error fácil de cometer y muy difícil de ver en los resultados.
    """
    serie = np.array([100.0, 101.0, 103.0])
    saltos = np.array([1, 4])
    mu = volatilidad.deriva_anualizada(serie, saltos)

    assert mu == pytest.approx(math.log(103.0 / 100.0) / 5 * 252, rel=1e-12)

    con_raiz = float(np.sum(volatilidad.log_retornos(serie) / np.sqrt(saltos)))
    assert mu != pytest.approx(con_raiz / 2 * 252, rel=1e-6)


def test_una_serie_plana_tiene_deriva_nula() -> None:
    assert volatilidad.deriva_anualizada(np.full(8, 77.0)) == pytest.approx(0.0)


def test_una_caida_da_deriva_negativa() -> None:
    """La empresa cuya acción se desploma: deriva muy negativa, y eso es el dato."""
    serie = np.array([100.0, 80.0, 60.0, 40.0])
    assert volatilidad.deriva_anualizada(serie) < 0.0


# --------------------------------------------------------------------------
# Determinismo
# --------------------------------------------------------------------------


def test_los_estadisticos_son_deterministas() -> None:
    """SC-005: dos llamadas sobre los mismos datos dan lo mismo bit a bit."""
    serie = serie_desde_retornos(np.array([0.01, -0.02, 0.03, 0.001, -0.004]))
    assert volatilidad.volatilidad_anualizada(serie) == (
        volatilidad.volatilidad_anualizada(serie)
    )
    assert volatilidad.deriva_anualizada(serie) == volatilidad.deriva_anualizada(
        serie
    )
