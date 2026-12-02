"""Pruebas de la iteración de Vassalou & Xing.

Este módulo está aislado precisamente para que se pueda forzar la no
convergencia con datos construidos a mano, sin tener que encontrar una empresa
real que no converja.
"""

from __future__ import annotations

import math

import numpy as np
import pytest

from src import config, formulas, iteracion, volatilidad


def ventana_sintetica(
    dias: int = 60,
    sigma: float = 0.30,
    deriva: float = 0.0,
    patrimonio_inicial: float = 1000.0,
    punto_default: float = 400.0,
    tasa: float = 0.04,
    semilla: int = 7,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Ventana de patrimonio, punto de default y tasa con semilla fija.

    La semilla es fija a propósito: el proyecto exige determinismo (SC-005) y
    una prueba que dependa del azar no sirve para detectar una regresión.
    """
    generador = np.random.default_rng(semilla)
    paso = sigma / math.sqrt(config.DIAS_COTIZACION_ANIO)
    retornos = generador.normal(
        deriva / config.DIAS_COTIZACION_ANIO, paso, dias - 1
    )
    patrimonio = patrimonio_inicial * np.exp(
        np.concatenate([[0.0], np.cumsum(retornos)])
    )
    return (
        patrimonio,
        np.full(dias, punto_default),
        np.full(dias, tasa),
    )


def sigma_patrimonio_de(patrimonio: np.ndarray) -> float:
    """Volatilidad del patrimonio de la propia ventana, como hace merton.py."""
    return volatilidad.volatilidad_anualizada(patrimonio)[0]


# --------------------------------------------------------------------------
# Punto de partida
# --------------------------------------------------------------------------


def test_sigma_inicial_deshace_el_apalancamiento() -> None:
    """Con E = D la volatilidad de activos arranca en la mitad de la del patrimonio."""
    assert iteracion.sigma_inicial(0.40, 100.0, 100.0) == pytest.approx(0.20)


def test_sigma_inicial_sin_deuda_coincide_con_la_del_patrimonio() -> None:
    """Sin deuda, patrimonio y activos son la misma cosa."""
    assert iteracion.sigma_inicial(0.35, 100.0, 0.0) == pytest.approx(0.35)


def test_sigma_inicial_baja_al_subir_el_apalancamiento() -> None:
    """Más deuda con el mismo patrimonio implica activos menos volátiles."""
    poco = iteracion.sigma_inicial(0.40, 100.0, 10.0)
    mucho = iteracion.sigma_inicial(0.40, 100.0, 900.0)
    assert poco > mucho


@pytest.mark.parametrize(
    ("sigma_e", "patrimonio", "deuda", "mensaje"),
    [
        (0.0, 100.0, 50.0, "volatilidad del patrimonio"),
        (-0.1, 100.0, 50.0, "volatilidad del patrimonio"),
        (0.3, 0.0, 50.0, "patrimonio"),
        (0.3, -10.0, 50.0, "patrimonio"),
        (0.3, 100.0, -1.0, "punto de default"),
        (float("nan"), 100.0, 50.0, "volatilidad del patrimonio"),
    ],
)
def test_sigma_inicial_rechaza_entradas_imposibles(
    sigma_e: float, patrimonio: float, deuda: float, mensaje: str
) -> None:
    with pytest.raises(ValueError, match=mensaje):
        iteracion.sigma_inicial(sigma_e, patrimonio, deuda)


# --------------------------------------------------------------------------
# Convergencia
# --------------------------------------------------------------------------


def test_la_iteracion_converge_en_una_ventana_normal() -> None:
    """El camino habitual: converge y la variación final baja de la tolerancia."""
    e, d, r = ventana_sintetica()
    resultado = iteracion.iterar_vassalou_xing(e, d, r, sigma_patrimonio_de(e))

    assert resultado.convergio
    assert resultado.motivo == ""
    assert resultado.variacion_final < config.TOLERANCIA_SIGMA
    assert math.isfinite(resultado.sigma_v)
    assert resultado.sigma_v > 0.0
    assert math.isfinite(resultado.mu)
    assert 1 <= resultado.iteraciones <= config.ITERACIONES_MAXIMAS_SIGMA


def test_al_converger_el_valor_reproduce_el_patrimonio_observado() -> None:
    """FR-007 y SC-002, sobre los valores que de verdad se publican."""
    e, d, r = ventana_sintetica()
    resultado = iteracion.iterar_vassalou_xing(e, d, r, sigma_patrimonio_de(e))

    assert resultado.residuo_maximo < config.TOLERANCIA_INVERSION

    reconstruido = formulas.patrimonio_merton(
        resultado.valores, d, r, resultado.sigma_v
    )
    assert np.allclose(reconstruido, e, rtol=1e-9)


def test_el_valor_y_la_volatilidad_finales_son_consistentes() -> None:
    """La serie publicada se resuelve con el sigma final, no con el penúltimo.

    Sin el último despeje, la fila llevaría el sigma de la última iteración y
    los valores de la anterior, y el residuo informado no correspondería a lo
    publicado.
    """
    e, d, r = ventana_sintetica()
    resultado = iteracion.iterar_vassalou_xing(e, d, r, sigma_patrimonio_de(e))

    recalculada, _ = volatilidad.volatilidad_anualizada(resultado.valores)
    assert recalculada == pytest.approx(
        resultado.sigma_v, abs=config.TOLERANCIA_SIGMA
    )


def test_el_valor_de_activos_respeta_las_cotas() -> None:
    """V entre E y E + D·e^(-rT) en todos los días de la ventana."""
    e, d, r = ventana_sintetica()
    resultado = iteracion.iterar_vassalou_xing(e, d, r, sigma_patrimonio_de(e))

    inferior, superior = formulas.cotas_valor_activos(e, d, r)
    assert np.all(resultado.valores >= inferior)
    assert np.all(resultado.valores <= superior)


def test_la_volatilidad_de_activos_es_menor_que_la_del_patrimonio() -> None:
    """Propiedad económica: el patrimonio está apalancado sobre los activos."""
    e, d, r = ventana_sintetica()
    sigma_e = sigma_patrimonio_de(e)
    resultado = iteracion.iterar_vassalou_xing(e, d, r, sigma_e)

    assert resultado.convergio
    assert resultado.sigma_v < sigma_e


def test_mas_apalancamiento_implica_menos_volatilidad_de_activos() -> None:
    """Con el mismo patrimonio, más deuda reparte la misma volatilidad entre más."""
    e, _, r = ventana_sintetica()
    sigma_e = sigma_patrimonio_de(e)

    poca = iteracion.iterar_vassalou_xing(e, np.full(e.size, 50.0), r, sigma_e)
    mucha = iteracion.iterar_vassalou_xing(e, np.full(e.size, 2000.0), r, sigma_e)

    assert poca.convergio and mucha.convergio
    assert mucha.sigma_v < poca.sigma_v


def test_la_deriva_recoge_el_signo_del_periodo() -> None:
    """Una ventana en caída da deriva negativa; en subida, positiva."""
    e_baja, d, r = ventana_sintetica(deriva=-0.60, semilla=11)
    e_sube, _, _ = ventana_sintetica(deriva=0.60, semilla=11)

    baja = iteracion.iterar_vassalou_xing(e_baja, d, r, sigma_patrimonio_de(e_baja))
    sube = iteracion.iterar_vassalou_xing(e_sube, d, r, sigma_patrimonio_de(e_sube))

    assert baja.convergio and sube.convergio
    assert baja.mu < 0.0 < sube.mu


# --------------------------------------------------------------------------
# No convergencia (FR-010)
# --------------------------------------------------------------------------


def test_al_agotar_las_iteraciones_no_se_publica_un_valor() -> None:
    """FR-010: no se devuelve la última aproximación disfrazada de resultado."""
    e, d, r = ventana_sintetica()
    resultado = iteracion.iterar_vassalou_xing(
        e, d, r, sigma_patrimonio_de(e), iteraciones_maximas=1, tolerancia=1e-18
    )

    assert not resultado.convergio
    assert resultado.motivo == iteracion.MOTIVO_NO_CONVERGIO
    assert math.isnan(resultado.sigma_v)
    assert math.isnan(resultado.mu)
    assert resultado.iteraciones == 1


def test_la_no_convergencia_conserva_el_diagnostico() -> None:
    """Historia 2: hace falta saber qué pasó, no solo que falló."""
    e, d, r = ventana_sintetica()
    resultado = iteracion.iterar_vassalou_xing(
        e, d, r, sigma_patrimonio_de(e), iteraciones_maximas=2, tolerancia=1e-18
    )

    assert resultado.iteraciones == 2
    assert math.isfinite(resultado.variacion_final)
    assert math.isfinite(resultado.residuo_maximo)
    assert resultado.valores.size == e.size


def test_una_ventana_sin_movimiento_se_declara_volatilidad_nula() -> None:
    """FR-012: distinto de no converger, y el motivo tiene que distinguirlo.

    Con el patrimonio constante, el valor de activos también sale constante y su
    volatilidad colapsa a cero. No es que la iteración no encuentre el punto
    fijo: lo encuentra, y es degenerado.
    """
    dias = 40
    e = np.full(dias, 1000.0)
    d = np.full(dias, 400.0)
    r = np.full(dias, 0.04)

    resultado = iteracion.iterar_vassalou_xing(e, d, r, 0.25)

    assert not resultado.convergio
    assert resultado.motivo == iteracion.MOTIVO_VOLATILIDAD_NULA
    assert math.isnan(resultado.sigma_v)
    assert math.isnan(resultado.mu)


# --------------------------------------------------------------------------
# Determinismo y validación de entradas
# --------------------------------------------------------------------------


def test_la_iteracion_es_determinista_bit_a_bit() -> None:
    """SC-005: nada del cálculo depende del azar ni del orden."""
    e, d, r = ventana_sintetica()
    sigma_e = sigma_patrimonio_de(e)

    primera = iteracion.iterar_vassalou_xing(e, d, r, sigma_e)
    segunda = iteracion.iterar_vassalou_xing(e, d, r, sigma_e)

    assert primera.sigma_v == segunda.sigma_v
    assert primera.mu == segunda.mu
    assert primera.iteraciones == segunda.iteraciones
    assert primera.variacion_final == segunda.variacion_final
    assert np.array_equal(primera.valores, segunda.valores)


def test_una_ventana_demasiado_corta_se_rechaza() -> None:
    with pytest.raises(ValueError, match="tres días"):
        iteracion.iterar_vassalou_xing(
            np.array([100.0, 101.0]),
            np.array([50.0, 50.0]),
            np.array([0.04, 0.04]),
            0.3,
        )


def test_series_de_distinta_longitud_se_rechazan() -> None:
    """Un desajuste silencioso emparejaría el patrimonio de un día con la tasa de otro."""
    with pytest.raises(ValueError, match="longitud"):
        iteracion.iterar_vassalou_xing(
            np.full(10, 100.0), np.full(9, 50.0), np.full(10, 0.04), 0.3
        )


def test_los_huecos_se_propagan_hasta_la_volatilidad_de_activos() -> None:
    """FR-018: el diagnóstico tiene que contar los retornos de varios días."""
    e, d, r = ventana_sintetica(dias=30)
    saltos = np.ones(29, dtype=int)
    saltos[10] = 3

    resultado = iteracion.iterar_vassalou_xing(
        e, d, r, sigma_patrimonio_de(e), saltos=saltos
    )

    assert resultado.convergio
    assert resultado.retornos_multidia == 1


def test_una_tasa_negativa_no_impide_converger() -> None:
    """FR-019."""
    e, d, _ = ventana_sintetica()
    resultado = iteracion.iterar_vassalou_xing(
        e, d, np.full(e.size, -0.005), sigma_patrimonio_de(e)
    )
    assert resultado.convergio
    assert resultado.residuo_maximo < config.TOLERANCIA_INVERSION
