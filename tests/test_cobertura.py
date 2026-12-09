"""Pruebas del informe de cobertura (`src/cobertura.py`).

La garantia que defienden casi todas: **ninguna empresa desaparece en
silencio** (FR-016). Una empresa que falla tiene que quedar a la vista con su
motivo, no ausentarse del informe.
"""

from __future__ import annotations

from datetime import date, timedelta

import pandas as pd
import pytest

from src import config
from src.cobertura import COLUMNAS_COBERTURA, calcular_cobertura, resumen
from src.errores import ConfiguracionInvalida

UNIVERSO = pd.DataFrame(
    {
        "ticker": ["AAA", "BBB"],
        "cik": ["0000000001", "0000000002"],
        "grupo": ["base", "estres"],
    }
)

SIN_HECHOS = pd.DataFrame(columns=["cik", "concepto", "end", "etiqueta"])


def panel_de(
    ticker: str,
    fechas: list[date],
    factor: float = 1.0,
    end_deuda: list[date] | date | None = None,
):
    """Panel minimo con las columnas que el informe necesita.

    `end_deuda` es el cierre contable del que sale la deuda de cada dia. Si no
    se indica, se supone fresco: el mismo dia, que es el mejor caso posible.
    """
    if end_deuda is None:
        end_deuda = list(fechas)
    elif isinstance(end_deuda, date):
        end_deuda = [end_deuda] * len(fechas)
    return pd.DataFrame(
        {
            "fecha": fechas,
            "ticker": ticker,
            "factor_split": factor,
            "end_deuda": end_deuda,
        }
    )


def dias(n: int, desde: str = "2024-01-02") -> list[date]:
    return [d.date() for d in pd.bdate_range(desde, periods=n)]


# ---------------------------------------------------------------------------
# Nadie desaparece
# ---------------------------------------------------------------------------


def test_el_calentamiento_no_cambia_la_cobertura_medida() -> None:
    """**Invariante de regresion de la extension (FR-025).**

    Anadir un anio de calentamiento al panel no debe mover ni un decimal del
    informe de cobertura. Si lo moviera, el umbral del 95 % dejaria de
    significar lo que dice: con cinco anios de estudio y uno de calentamiento,
    toda empresa saldria al 83 % y las treinta serian no aptas.
    """
    del_estudio = dias(20, desde="2024-06-03")
    previos = dias(15, desde="2024-05-01")

    sin_extender = panel_de("AAA", del_estudio)
    sin_extender["en_ventana_estudio"] = True

    extendido = pd.concat(
        [panel_de("AAA", previos), panel_de("AAA", del_estudio)],
        ignore_index=True,
    )
    extendido["en_ventana_estudio"] = [False] * len(previos) + [True] * len(
        del_estudio
    )

    antes = calcular_cobertura(sin_extender, UNIVERSO, SIN_HECHOS).iloc[0]
    despues = calcular_cobertura(extendido, UNIVERSO, SIN_HECHOS).iloc[0]

    assert despues["dias_cubiertos"] == antes["dias_cubiertos"] == 20
    assert despues["dias_habiles"] == antes["dias_habiles"] == 20
    assert despues["pct_cobertura"] == antes["pct_cobertura"] == 1.0
    assert despues["primer_dia"] == antes["primer_dia"] == min(del_estudio)
    assert despues["apta"] == antes["apta"]


def test_los_dias_de_mercado_se_recortan_al_estudio(monkeypatch) -> None:
    """El calendario llega de la tabla de precios, que trae el calentamiento.

    Sin recortarlo, el denominador incluiria los dias previos y la cobertura
    saldria por debajo del umbral aunque no falte ni un dia del estudio.
    """
    del_estudio = dias(20, desde="2024-06-03")
    previos = dias(15, desde="2024-05-01")
    monkeypatch.setattr(config, "VENTANA_INICIO", min(del_estudio))

    panel = panel_de("AAA", del_estudio)
    panel["en_ventana_estudio"] = True

    fila = calcular_cobertura(
        panel, UNIVERSO, SIN_HECHOS, dias_mercado=previos + del_estudio
    ).iloc[0]

    assert fila["dias_habiles"] == 20, "los 15 dias previos no cuentan"
    assert fila["pct_cobertura"] == 1.0
    assert fila["apta"]


def test_una_deuda_congelada_hace_no_apta_a_la_empresa() -> None:
    """**El caso de FedEx y Estee Lauder.**

    Cobertura del 100 %, ni un dia que falte, y la deuda que usa cada dia es la
    de un balance de 2010. La comprobacion anterior daba esta empresa por buena
    porque contaba valores presentes y no valores frescos.
    """
    fechas = dias(20)
    panel = panel_de("AAA", fechas, end_deuda=date(2010, 2, 28))

    informe = calcular_cobertura(panel, UNIVERSO, SIN_HECHOS)
    fila = informe[informe["ticker"] == "AAA"].iloc[0]

    assert fila["pct_cobertura"] == 1.0, "la cobertura por dias sigue siendo total"
    assert not fila["apta"], "y aun asi no puede ser apta"
    assert fila["antiguedad_maxima_deuda"] > 5000
    assert fila["dias_deuda_obsoleta"] == 20, "los 20 dias estan congelados"
    assert fila["pct_deuda_obsoleta"] == 1.0
    assert "congelado" in fila["motivo_no_apta"]
    assert fila["fecha_peor_antiguedad"] == max(fechas)


def test_un_tropiezo_puntual_de_antiguedad_se_tolera() -> None:
    """**El caso de Bath & Body Works: 5 dias obsoletos de 1.253.**

    La regla anterior usaba el maximo, que es una medida de peor caso, y la
    descartaba igual que a McDonald's con 242 dias obsoletos. Contar los dias
    distingue un tropiezo de una serie que no sirve, y reutiliza el umbral de
    cobertura que ya existe en lugar de inventar una politica nueva.
    """
    fechas = dias(100)
    # Cinco dias apoyados en un cierre antiquisimo, el resto fresquisimos.
    ends = [date(2010, 1, 1)] * 5 + list(fechas[5:])
    panel = panel_de("AAA", fechas, end_deuda=ends)

    fila = calcular_cobertura(panel, UNIVERSO, SIN_HECHOS).iloc[0]

    assert fila["dias_deuda_obsoleta"] == 5
    assert fila["pct_deuda_obsoleta"] == 0.05
    assert fila["antiguedad_maxima_deuda"] > 5000, "el maximo sigue siendo enorme"
    assert fila["apta"], "y aun asi es apta: el 5 % entra en la tolerancia"


def test_una_obsolescencia_extendida_no_se_tolera() -> None:
    """Pasar del 5 % de dias congelados si descarta a la empresa."""
    fechas = dias(100)
    ends = [date(2010, 1, 1)] * 20 + list(fechas[20:])
    panel = panel_de("AAA", fechas, end_deuda=ends)

    fila = calcular_cobertura(panel, UNIVERSO, SIN_HECHOS).iloc[0]

    assert fila["dias_deuda_obsoleta"] == 20
    assert fila["pct_deuda_obsoleta"] == 0.20
    assert not fila["apta"]
    assert "20 de 100 dias" in fila["motivo_no_apta"]


def test_una_deuda_fresca_no_estorba() -> None:
    """El patron trimestral sano, de 130 a 150 dias, pasa sin problema."""
    fechas = dias(20)
    panel = panel_de("AAA", fechas, end_deuda=fechas[0] - timedelta(days=140))

    fila = calcular_cobertura(panel, UNIVERSO, SIN_HECHOS).iloc[0]

    assert fila["apta"]
    assert fila["motivo_no_apta"] == ""
    assert 140 <= fila["antiguedad_maxima_deuda"] <= 170


def test_el_caso_anual_legitimo_sigue_siendo_apto() -> None:
    """Las empresas que solo publican la deuda en el 10-K llegan a ~420 dias.

    El umbral se fijo en 430 justo para no castigarlas. Si esta prueba empieza a
    fallar, el umbral se ha apretado demasiado.
    """
    fechas = dias(5)
    panel = panel_de("AAA", fechas, end_deuda=fechas[0] - timedelta(days=420))

    fila = calcular_cobertura(panel, UNIVERSO, SIN_HECHOS).iloc[0]

    assert fila["antiguedad_maxima_deuda"] < config.ANTIGUEDAD_MAXIMA_DEUDA
    assert fila["apta"]


def test_el_resumen_nombra_las_series_rancias() -> None:
    """FR-015: el analista tiene que verlo en pantalla, no solo en el archivo."""
    panel = panel_de("AAA", dias(20), end_deuda=date(2010, 2, 28))

    texto = resumen(calcular_cobertura(panel, UNIVERSO, SIN_HECHOS))

    assert "Antiguedad de la deuda vigente" in texto
    assert "20 dia(s) por encima del limite" in texto
    assert "AAA" in texto


def test_un_panel_sin_la_columna_de_antiguedad_no_revienta() -> None:
    """Compatibilidad: un panel viejo se reporta con antiguedad cero."""
    panel = pd.DataFrame(
        {"fecha": dias(10), "ticker": "AAA", "factor_split": 1.0}
    )

    fila = calcular_cobertura(panel, UNIVERSO, SIN_HECHOS).iloc[0]

    assert fila["antiguedad_maxima_deuda"] == 0
    assert fila["fecha_peor_antiguedad"] is None
    assert fila["apta"]


def test_siempre_hay_una_fila_por_empresa_del_universo() -> None:
    """Dos empresas en el universo, dos filas, aunque una no tenga datos."""
    panel = panel_de("AAA", dias(10))

    informe = calcular_cobertura(panel, UNIVERSO, SIN_HECHOS)

    assert len(informe) == 2
    assert set(informe["ticker"]) == {"AAA", "BBB"}
    assert list(informe.columns) == list(COLUMNAS_COBERTURA)


def test_una_empresa_sin_ningun_dia_sale_con_su_motivo() -> None:
    """Es la garantia de FR-016, dicha con todas las letras."""
    panel = panel_de("AAA", dias(10))

    informe = calcular_cobertura(panel, UNIVERSO, SIN_HECHOS).set_index("ticker")

    assert informe.loc["BBB", "dias_cubiertos"] == 0
    assert bool(informe.loc["BBB", "apta"]) is False
    assert "sin ningun dia" in informe.loc["BBB", "motivo_no_apta"]
    assert informe.loc["BBB", "primer_dia"] is None


def test_un_panel_vacio_sigue_reportando_todas_las_empresas() -> None:
    """Si todo falla, el informe lo dice; no se queda vacio."""
    vacio = pd.DataFrame(columns=["fecha", "ticker", "factor_split"])

    informe = calcular_cobertura(vacio, UNIVERSO, SIN_HECHOS)

    assert len(informe) == 2
    assert not informe["apta"].any()


# ---------------------------------------------------------------------------
# El denominador
# ---------------------------------------------------------------------------


def test_el_denominador_son_los_dias_de_mercado_observados() -> None:
    """No los dias laborables del calendario.

    Si el denominador fuera `bdate_range`, los nueve o diez festivos de bolsa
    de cada ano contarian como dias perdidos y ninguna empresa llegaria al
    100 %, de modo que el umbral del 95 % dejaria de significar lo que dice.
    """
    fechas = dias(10)
    panel = panel_de("AAA", fechas)

    informe = calcular_cobertura(panel, UNIVERSO, SIN_HECHOS).set_index("ticker")

    assert informe.loc["AAA", "dias_habiles"] == 10
    assert informe.loc["AAA", "pct_cobertura"] == 1.0
    assert bool(informe.loc["AAA", "apta"]) is True


def test_el_calendario_se_puede_pasar_desde_los_precios() -> None:
    """Conviene pasarlo: incluye los dias de las empresas que se quedaron sin
    filas, que el panel ya no tiene."""
    fechas = dias(20)
    panel = panel_de("AAA", fechas[:10])

    informe = calcular_cobertura(
        panel, UNIVERSO, SIN_HECHOS, dias_mercado=fechas
    ).set_index("ticker")

    assert informe.loc["AAA", "dias_habiles"] == 20
    assert informe.loc["AAA", "pct_cobertura"] == 0.5
    assert bool(informe.loc["AAA", "apta"]) is False


def test_la_aptitud_sale_del_umbral_de_la_configuracion() -> None:
    """Justo por encima y justo por debajo del 95 %."""
    fechas = dias(100)
    apenas = panel_de("AAA", fechas[:95])
    insuficiente = panel_de("AAA", fechas[:94])

    assert config.COBERTURA_MINIMA == 0.95

    arriba = calcular_cobertura(apenas, UNIVERSO, SIN_HECHOS, dias_mercado=fechas)
    abajo = calcular_cobertura(
        insuficiente, UNIVERSO, SIN_HECHOS, dias_mercado=fechas
    )

    assert bool(arriba.set_index("ticker").loc["AAA", "apta"]) is True
    assert bool(abajo.set_index("ticker").loc["AAA", "apta"]) is False


def test_una_empresa_con_poca_historia_queda_no_apta_con_su_porcentaje() -> None:
    """Caso limite 2: salio a bolsa dentro de la ventana.

    No es un fallo de la fuente —eso lo detecta `precios.py`— sino una
    empresa que no cubre el periodo, y el analista decide que hacer con ella.
    """
    fechas = dias(100)
    panel = panel_de("AAA", fechas[60:])  # solo los ultimos 40 dias

    informe = calcular_cobertura(
        panel, UNIVERSO, SIN_HECHOS, dias_mercado=fechas
    ).set_index("ticker")

    assert informe.loc["AAA", "dias_cubiertos"] == 40
    assert bool(informe.loc["AAA", "apta"]) is False
    assert "40.0%" in informe.loc["AAA", "motivo_no_apta"]
    assert informe.loc["AAA", "primer_dia"] == fechas[60]


# ---------------------------------------------------------------------------
# Trazabilidad
# ---------------------------------------------------------------------------


def test_reporta_un_periodo_al_que_le_falta_un_componente_de_la_deuda() -> None:
    """Un trimestre con deuda corta pero sin deuda larga sale listado.

    Es la comparacion correcta: los dos conceptos de deuda entre si. Un
    periodo donde falta uno de los dos no permite calcular el punto de
    default, y por eso hay que reportarlo.
    """
    hechos = pd.DataFrame(
        {
            "cik": ["0000000001"] * 3,
            "concepto": ["deuda_corto", "deuda_largo", "deuda_corto"],
            "end": [date(2024, 3, 31), date(2024, 3, 31), date(2024, 6, 30)],
            "etiqueta": ["us-gaap:DebtCurrent", "us-gaap:LTD", "us-gaap:DebtCurrent"],
        }
    )

    informe = calcular_cobertura(
        panel_de("AAA", dias(10)), UNIVERSO, hechos
    ).set_index("ticker")

    assert informe.loc["AAA", "periodos_sin_deuda"] == "2024-06-30"


def test_las_fechas_de_portada_no_cuentan_como_periodos_sin_deuda() -> None:
    """**Bug encontrado al ejecutar la descarga de verdad.**

    El `end` de las acciones en circulacion es la fecha de PORTADA del
    informe, y el de la deuda es el cierre del periodo CONTABLE. Son fechas de
    naturaleza distinta que no coinciden nunca. Compararlas hacia que todas
    las fechas de portada salieran listadas como periodos sin deuda, y el
    informe se volvia ilegible y falso.
    """
    hechos = pd.DataFrame(
        {
            "cik": ["0000000001"] * 3,
            "concepto": ["acciones", "deuda_corto", "deuda_largo"],
            # La fecha de portada no casa con el cierre de periodo: es normal.
            "end": [date(2024, 5, 24), date(2024, 4, 28), date(2024, 4, 28)],
            "etiqueta": ["dei:X", "us-gaap:DebtCurrent", "us-gaap:LTD"],
        }
    )

    informe = calcular_cobertura(
        panel_de("AAA", dias(10)), UNIVERSO, hechos
    ).set_index("ticker")

    assert informe.loc["AAA", "periodos_sin_deuda"] == ""


def test_los_periodos_anteriores_a_la_ventana_no_se_reportan() -> None:
    """La SEC devuelve hechos desde 2009; no dicen nada de un estudio de 2021."""
    hechos = pd.DataFrame(
        {
            "cik": ["0000000001"] * 2,
            "concepto": ["deuda_corto", "deuda_largo"],
            "end": [date(2010, 3, 31), date(2024, 4, 28)],
            "etiqueta": ["us-gaap:DebtCurrent", "us-gaap:LTD"],
        }
    )

    informe = calcular_cobertura(
        panel_de("AAA", dias(10)), UNIVERSO, hechos
    ).set_index("ticker")

    # Solo el periodo de 2024 entra en la comparacion, y le falta la deuda
    # de corto plazo.
    assert informe.loc["AAA", "periodos_sin_deuda"] == "2024-04-28"


def test_reporta_que_etiqueta_alimento_cada_concepto() -> None:
    """La cadena de respaldos de D-02 tiene que quedar auditable."""
    hechos = pd.DataFrame(
        {
            "cik": ["0000000001", "0000000001"],
            "concepto": ["deuda_corto", "deuda_largo"],
            "end": [date(2024, 3, 31), date(2024, 3, 31)],
            "etiqueta": [
                "us-gaap:LongTermDebtCurrent",
                "us-gaap:LongTermDebtNoncurrent",
            ],
        }
    )

    informe = calcular_cobertura(
        panel_de("AAA", dias(10)), UNIVERSO, hechos
    ).set_index("ticker")

    usadas = informe.loc["AAA", "etiquetas_usadas"]
    assert "deuda_corto=us-gaap:LongTermDebtCurrent" in usadas
    assert "deuda_largo=us-gaap:LongTermDebtNoncurrent" in usadas


def test_cuenta_las_divisiones_aplicadas() -> None:
    """Un factor distinto de uno significa que hubo ajuste por division."""
    panel = panel_de("AAA", dias(10), factor=10.0)

    informe = calcular_cobertura(panel, UNIVERSO, SIN_HECHOS).set_index("ticker")

    assert informe.loc["AAA", "divisiones_aplicadas"] == 1


def test_sin_divisiones_el_recuento_es_cero() -> None:
    """Factor uno en todas las filas: no hubo nada que corregir."""
    informe = calcular_cobertura(
        panel_de("AAA", dias(10)), UNIVERSO, SIN_HECHOS
    ).set_index("ticker")

    assert informe.loc["AAA", "divisiones_aplicadas"] == 0


def test_arrastra_el_grupo_del_universo() -> None:
    """Los analisis de los dos grupos se calculan por separado (FR-021)."""
    informe = calcular_cobertura(
        panel_de("AAA", dias(10)), UNIVERSO, SIN_HECHOS
    ).set_index("ticker")

    assert informe.loc["AAA", "grupo"] == "base"
    assert informe.loc["BBB", "grupo"] == "estres"


def test_rechaza_un_universo_sin_las_columnas_necesarias() -> None:
    """Sin ticker y cik no se puede construir el informe."""
    with pytest.raises(ConfiguracionInvalida, match="universo"):
        calcular_cobertura(
            panel_de("AAA", dias(10)),
            pd.DataFrame({"empresa": ["AAA"]}),
            SIN_HECHOS,
        )


# ---------------------------------------------------------------------------
# El resumen para el analista
# ---------------------------------------------------------------------------


def test_el_resumen_nombra_las_empresas_no_aptas() -> None:
    """FR-015 exige que el resumen se le muestre al analista, no solo que se
    guarde en un archivo."""
    informe = calcular_cobertura(
        panel_de("AAA", dias(10)), UNIVERSO, SIN_HECHOS
    )

    texto = resumen(informe)

    assert "1 de 2 empresas aptas" in texto
    assert "BBB" in texto
    assert "estres" in texto


def test_el_resumen_de_un_informe_vacio_no_revienta() -> None:
    """Un caso degenerado no debe producir una excepcion en el ultimo paso."""
    vacio = pd.DataFrame(columns=list(COLUMNAS_COBERTURA))

    assert "ninguna empresa" in resumen(vacio)
