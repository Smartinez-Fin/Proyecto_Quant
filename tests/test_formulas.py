"""Pruebas de la matemática del modelo de Merton.

La primera prueba es la que importa: el caso de referencia de la constitución.
Es el único punto del proyecto donde el modelo se puede comprobar contra un
valor conocido de antemano, y si falla no tiene sentido mirar nada más.
"""

from __future__ import annotations

import math
import subprocess
import sys

import numpy as np
import pytest

from src import config, formulas

# --------------------------------------------------------------------------
# Caso de referencia de la constitución
# --------------------------------------------------------------------------

#: Entradas fijadas por la constitución.
REF_V, REF_D, REF_SIGMA, REF_MU, REF_T = 100.0, 80.0, 0.20, 0.0, 1.0

#: Valor analítico exacto, no el redondeado del documento. La constitución dice
#: «DD ≈ 1.0» y «PD ≈ 15 %», que son este mismo número redondeado a una cifra.
#: Exigir 1.0 ± 0.01 sería imposible de cumplir: el valor exacto dista 0.0157.
REF_DD = 1.0157177565710487
REF_PD = 0.15488190493561182


def test_caso_de_referencia_de_la_constitucion() -> None:
    """V=100, D=80, sigma=20 %, mu=0, T=1 -> DD y PD exactos."""
    dd = formulas.distancia_al_default(
        REF_V, REF_D, REF_MU, REF_SIGMA, horizonte=REF_T
    )
    pd_ = formulas.probabilidad_default(dd)

    assert dd == pytest.approx(REF_DD, abs=1e-9)
    assert pd_ == pytest.approx(REF_PD, abs=1e-9)


def test_caso_de_referencia_coincide_con_el_redondeo_del_documento() -> None:
    """El valor exacto, redondeado, reproduce el «DD ~ 1.0, PD ~ 15 %»."""
    dd = formulas.distancia_al_default(
        REF_V, REF_D, REF_MU, REF_SIGMA, horizonte=REF_T
    )
    pd_ = formulas.probabilidad_default(dd)

    assert round(dd, 1) == 1.0
    assert round(pd_, 2) == 0.15


def test_la_distancia_se_deduce_a_mano() -> None:
    """La fórmula coincide con el cálculo escrito término a término.

    No es redundante con la prueba anterior: esta detecta que alguien haya
    cambiado el signo del término de varianza, porque reproduce la expresión
    desde cero en lugar de comparar con una constante.
    """
    esperado = (
        math.log(REF_V / REF_D) + (REF_MU - 0.5 * REF_SIGMA**2) * REF_T
    ) / (REF_SIGMA * math.sqrt(REF_T))
    obtenido = formulas.distancia_al_default(
        REF_V, REF_D, REF_MU, REF_SIGMA, horizonte=REF_T
    )
    assert obtenido == pytest.approx(esperado, rel=1e-15)


# --------------------------------------------------------------------------
# Propiedades de la ecuación de Merton
# --------------------------------------------------------------------------


def test_patrimonio_es_estrictamente_creciente_en_el_valor_de_activos() -> None:
    """Garantiza que la inversión tiene solución única."""
    valores = np.linspace(85.0, 300.0, 200)
    patrimonios = formulas.patrimonio_merton(valores, 80.0, 0.04, 0.25)
    assert np.all(np.diff(patrimonios) > 0.0)


def test_la_delta_es_la_derivada_del_patrimonio() -> None:
    """N(d1) coincide con la derivada numérica, con holgura de redondeo."""
    v, d, r, s = 150.0, 80.0, 0.04, 0.25
    paso = 1e-6
    numerica = (
        formulas.patrimonio_merton(v + paso, d, r, s)
        - formulas.patrimonio_merton(v - paso, d, r, s)
    ) / (2 * paso)
    analitica = formulas.delta_merton(v, d, r, s)
    assert analitica == pytest.approx(numerica, rel=1e-6)


def test_la_delta_esta_entre_cero_y_uno() -> None:
    """Es una probabilidad acumulada: no puede salirse del intervalo."""
    valores = np.linspace(10.0, 5000.0, 300)
    deltas = formulas.delta_merton(valores, 80.0, 0.03, 0.4)
    assert np.all(deltas > 0.0)
    assert np.all(deltas <= 1.0)


def test_las_cotas_contienen_la_solucion() -> None:
    """V pertenece a [E, E + D·e^(-rT)] para una rejilla amplia de casos."""
    patrimonios = np.array([1.0, 10.0, 100.0, 1e4, 1e9])
    deudas = np.array([0.5, 50.0, 80.0, 1e4, 1e10])
    tasas = np.array([-0.01, 0.0, 0.02, 0.05, 0.10])

    for sigma in (0.05, 0.25, 0.80, 2.0):
        valores, _ = formulas.resolver_valor_activos(
            patrimonios, deudas, tasas, sigma
        )
        inferior, superior = formulas.cotas_valor_activos(
            patrimonios, deudas, tasas
        )
        assert np.all(valores >= inferior)
        assert np.all(valores <= superior)


def test_las_cotas_no_dependen_de_la_volatilidad() -> None:
    """Por eso la bisección sigue siendo válida en todas las iteraciones."""
    primera = formulas.cotas_valor_activos(100.0, 80.0, 0.04)
    segunda = formulas.cotas_valor_activos(100.0, 80.0, 0.04)
    assert primera == segunda


# --------------------------------------------------------------------------
# Verificación por sustitución (FR-007, SC-002)
# --------------------------------------------------------------------------


def test_la_inversion_reproduce_el_patrimonio_observado() -> None:
    """Sustituir el V obtenido devuelve el E de partida (FR-007)."""
    patrimonios = np.array([5.0, 100.0, 2500.0, 1e6, 7.3e10])
    deudas = np.array([95.0, 80.0, 400.0, 1e5, 2.1e10])
    tasas = np.full(5, 0.0425)
    sigma = 0.31

    valores, residuos = formulas.resolver_valor_activos(
        patrimonios, deudas, tasas, sigma
    )
    assert np.all(residuos < config.TOLERANCIA_INVERSION)

    reconstruido = formulas.patrimonio_merton(valores, deudas, tasas, sigma)
    assert np.allclose(reconstruido, patrimonios, rtol=1e-9)


def test_la_inversion_es_determinista() -> None:
    """Dos ejecuciones sobre los mismos datos dan resultados idénticos (SC-005)."""
    datos = (np.array([10.0, 200.0, 3000.0]), np.array([90.0, 150.0, 50.0]),
             np.array([0.01, 0.03, 0.05]))
    primera, res_1 = formulas.resolver_valor_activos(*datos, 0.42)
    segunda, res_2 = formulas.resolver_valor_activos(*datos, 0.42)
    assert np.array_equal(primera, segunda)
    assert np.array_equal(res_1, res_2)


def test_la_inversion_aguanta_un_patrimonio_minusculo_frente_a_la_deuda() -> None:
    """El caso de una empresa en estrés, donde N(d1) se anula por desbordamiento.

    Newton puro dividiría por cero justo aquí, es decir en NCLH o VFC y no en
    Walmart. Es la razón de que el solucionador sea salvaguardado, así que esta
    prueba es la que justifica esa complejidad.
    """
    patrimonio = np.array([1e-6, 1e-3, 1.0])
    deuda = np.array([1e6, 1e6, 1e6])
    tasa = np.full(3, 0.04)

    valores, residuos = formulas.resolver_valor_activos(
        patrimonio, deuda, tasa, 0.6
    )
    assert np.all(np.isfinite(valores))
    assert np.all(residuos < config.TOLERANCIA_INVERSION)
    assert np.all(valores >= patrimonio)


# --------------------------------------------------------------------------
# Casos límite
# --------------------------------------------------------------------------


def test_activos_por_debajo_del_punto_de_default_da_distancia_negativa() -> None:
    """FR-013: no es un error, es el resultado correcto.

    Si alguien "arregla" este caso truncando la distancia en cero, destruye
    justamente la señal que el proyecto quiere medir.
    """
    dd = formulas.distancia_al_default(60.0, 80.0, 0.0, 0.25)
    assert dd < 0.0
    assert math.isfinite(dd)

    pd_ = formulas.probabilidad_default(dd)
    assert 0.5 < pd_ < 1.0


def test_volatilidad_nula_se_rechaza_en_lugar_de_dar_infinito() -> None:
    """FR-012: una distancia infinita no es información."""
    with pytest.raises(ValueError, match="volatilidad"):
        formulas.distancia_al_default(100.0, 80.0, 0.0, 0.0)


def test_volatilidad_por_debajo_del_umbral_se_rechaza() -> None:
    """El umbral no es cero: 1e-6 anualizado ya es un infinito disfrazado."""
    with pytest.raises(ValueError, match="umbral"):
        formulas.distancia_al_default(
            100.0, 80.0, 0.0, config.UMBRAL_VOLATILIDAD_MINIMA / 10
        )


def test_volatilidad_justo_en_el_umbral_se_acepta() -> None:
    """La frontera es inclusiva, igual que la regla de publicación."""
    dd = formulas.distancia_al_default(
        100.0, 80.0, 0.0, config.UMBRAL_VOLATILIDAD_MINIMA
    )
    assert math.isfinite(dd)


def test_punto_de_default_cero_se_rechaza() -> None:
    """FR-014: una empresa sin deuda no tiene distancia infinita."""
    with pytest.raises(ValueError, match="punto de default"):
        formulas.distancia_al_default(100.0, 0.0, 0.0, 0.25)


def test_valor_de_activos_no_positivo_se_rechaza() -> None:
    """El logaritmo de un valor no positivo no está definido."""
    with pytest.raises(ValueError, match="valor de activos"):
        formulas.distancia_al_default(0.0, 80.0, 0.0, 0.25)


def test_tasa_negativa_no_es_un_error() -> None:
    """FR-019: el factor de descuento pasa a ser mayor que uno, y ya está."""
    patrimonio = formulas.patrimonio_merton(100.0, 80.0, -0.005, 0.25)
    assert math.isfinite(patrimonio)
    assert patrimonio > 0.0

    valores, residuos = formulas.resolver_valor_activos(
        np.array([100.0]), np.array([80.0]), np.array([-0.005]), 0.25
    )
    assert residuos[0] < config.TOLERANCIA_INVERSION

    _, superior = formulas.cotas_valor_activos(100.0, 80.0, -0.005)
    assert superior > 100.0 + 80.0  # e^(-rT) > 1 con r negativa


def test_probabilidad_decreciente_y_siempre_positiva() -> None:
    """D-09: la PD ordena, y no se desborda a cero en el rango del universo."""
    distancias = np.linspace(-3.0, 20.0, 500)
    probabilidades = formulas.probabilidad_default(distancias)
    assert np.all(np.diff(probabilidades) < 0.0)
    assert np.all(probabilidades > 0.0)
    assert np.all(probabilidades < 1.0)


def test_distancia_mayor_para_la_empresa_menos_apalancada() -> None:
    """Prueba económica: a igualdad de todo lo demás, menos deuda está más lejos."""
    poco = formulas.distancia_al_default(1000.0, 20.0, 0.0, 0.30)
    mucho = formulas.distancia_al_default(1000.0, 900.0, 0.0, 0.30)
    assert poco > mucho


def test_la_deriva_de_la_tasa_aisla_el_apalancamiento() -> None:
    """FR-017: dos empresas iguales con derivas opuestas coinciden con mu = r."""
    tasa = 0.04
    con_caida = formulas.distancia_al_default(1000.0, 400.0, -0.50, 0.30)
    con_subida = formulas.distancia_al_default(1000.0, 400.0, 0.50, 0.30)
    assert con_subida - con_caida == pytest.approx(1.0 / 0.30 * 2 * 0.50, rel=1e-9)

    comparable_1 = formulas.distancia_al_default(1000.0, 400.0, tasa, 0.30)
    comparable_2 = formulas.distancia_al_default(1000.0, 400.0, tasa, 0.30)
    assert comparable_1 == comparable_2


# --------------------------------------------------------------------------
# Forma de las entradas y salidas
# --------------------------------------------------------------------------


def test_escalares_devuelven_escalares_y_arrays_devuelven_arrays() -> None:
    """Quien pasa un número recibe un número, no un array de cero dimensiones."""
    assert isinstance(formulas.distancia_al_default(100.0, 80.0, 0.0, 0.2), float)
    resultado = formulas.distancia_al_default(
        np.array([100.0, 120.0]), 80.0, 0.0, 0.2
    )
    assert isinstance(resultado, np.ndarray)
    assert resultado.shape == (2,)


def test_la_volatilidad_escalar_se_difunde_sobre_la_ventana() -> None:
    """sigma es común a toda la ventana; E y D cambian cada día."""
    patrimonios = np.array([100.0, 110.0, 95.0])
    valores, residuos = formulas.resolver_valor_activos(
        patrimonios, np.array([80.0, 80.0, 81.0]), np.full(3, 0.04), 0.25
    )
    assert valores.shape == (3,)
    assert residuos.shape == (3,)


# --------------------------------------------------------------------------
# FR-022: importar no tiene efectos secundarios
# --------------------------------------------------------------------------

#: Se amplía con `src.volatilidad` y `src.iteracion` cuando existan (T011, T014).
MODULOS_SIN_EFECTOS = ("src.formulas", "src.escritura")


@pytest.mark.parametrize("modulo", MODULOS_SIN_EFECTOS)
def test_importar_no_imprime_ni_descarga(modulo: str) -> None:
    """FR-022: todo efecto se dispara desde una llamada explícita."""
    completado = subprocess.run(
        [sys.executable, "-c", f"import {modulo}"],
        capture_output=True,
        text=True,
        check=False,
        cwd=str(config.RAIZ),
    )
    assert completado.returncode == 0, completado.stderr
    assert completado.stdout == ""


def test_importar_formulas_no_arrastra_yfinance() -> None:
    """Si lo arrastrara, importar el modelo cargaría el orquestador de descarga."""
    guion = (
        "import sys; import src.formulas; "
        "print('yfinance' in sys.modules)"
    )
    completado = subprocess.run(
        [sys.executable, "-c", guion],
        capture_output=True,
        text=True,
        check=False,
        cwd=str(config.RAIZ),
    )
    assert completado.returncode == 0, completado.stderr
    assert completado.stdout.strip() == "False"
