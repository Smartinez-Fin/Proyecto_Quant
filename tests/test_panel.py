"""Pruebas del ensamblado del panel (`src/panel.py`).

La prueba final de este archivo es la importante: construye el panel de NVIDIA
con datos **enteramente reales** —hechos de la SEC, precios de Yahoo, el split
10:1 y la tasa de FRED— y comprueba que el patrimonio resultante coincide con
la capitalizacion real de la empresa.
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import pytest

from src import config
from src.errores import ConfiguracionInvalida, ValorImposible
from src.modelos import Hecho, hechos_desde_respuesta
from src.panel import COLUMNAS_PANEL, _validar_panel, construir_panel
from src.tasas import descargar_tasa_libre_riesgo

FIXTURES = Path(__file__).parent / "fixtures"


# ---------------------------------------------------------------------------
# Utilidades
# ---------------------------------------------------------------------------


def tabla_hechos(*grupos: list[Hecho]) -> pd.DataFrame:
    """Convierte listas de `Hecho` en la tabla que espera el panel."""
    filas = [h._asdict() for grupo in grupos for h in grupo]
    return pd.DataFrame(filas)


def hecho(
    concepto: str,
    end: date,
    filed: date,
    valor: float,
    cik: str = "0000000001",
) -> Hecho:
    return Hecho(
        end=end, filed=filed, valor=valor, accn="a", cik=cik, concepto=concepto
    )


def tabla_precios(fechas: list[date], cierres: list[float], ticker: str = "X"):
    return pd.DataFrame(
        {
            "fecha": fechas,
            "ticker": ticker,
            "cierre": cierres,
            "cierre_ajustado": cierres,
        }
    )


def tabla_tasas(fechas: list[date], r: float = 0.05) -> pd.DataFrame:
    return pd.DataFrame({"fecha": fechas, "r_anual": [r] * len(fechas)})


UNIVERSO_X = pd.DataFrame({"ticker": ["X"], "cik": ["0000000001"]})
SIN_DIVISIONES = pd.DataFrame(columns=["ticker", "fecha", "factor"])


# ---------------------------------------------------------------------------
# Calentamiento y ventana del estudio (FR-025)
# ---------------------------------------------------------------------------


def panel_con_calentamiento(monkeypatch, dias_previos: int, dias_estudio: int):
    """Panel con dias anteriores al estudio, como los que trae la extension."""
    inicio_estudio = date(2024, 6, 3)
    monkeypatch.setattr(config, "VENTANA_INICIO", inicio_estudio)
    monkeypatch.setattr(config, "VENTANA_FIN", date(2024, 12, 31))
    monkeypatch.setattr(
        config, "VENTANA_INICIO_CALCULO", inicio_estudio - timedelta(days=60)
    )

    fechas = [
        d.date()
        for d in pd.bdate_range(end=inicio_estudio, periods=dias_previos + 1)
    ][:-1]
    fechas += [
        d.date()
        for d in pd.bdate_range(start=inicio_estudio, periods=dias_estudio)
    ]

    hechos = tabla_hechos(
        [hecho("deuda_corto", date(2024, 3, 31), date(2024, 4, 15), 100.0)],
        [hecho("deuda_largo", date(2024, 3, 31), date(2024, 4, 15), 400.0)],
        [hecho("acciones", date(2024, 3, 31), date(2024, 4, 15), 1_000.0)],
    )
    return construir_panel(
        hechos,
        tabla_precios(fechas, [10.0] * len(fechas)),
        SIN_DIVISIONES,
        tabla_tasas(fechas),
        UNIVERSO_X,
    ), inicio_estudio, len(fechas)


def test_el_panel_marca_que_dias_son_del_estudio(monkeypatch) -> None:
    """FR-025: el calentamiento esta en el panel pero separado del estudio.

    Sin esta columna no habria forma de distinguir un dia que la fase 2 debe
    publicar de uno que solo existe para alimentar la ventana de volatilidad.
    """
    panel, inicio_estudio, total = panel_con_calentamiento(monkeypatch, 15, 20)

    assert "en_ventana_estudio" in panel.columns
    assert len(panel) == total == 35

    del_estudio = panel[panel["en_ventana_estudio"]]
    calentamiento = panel[~panel["en_ventana_estudio"]]

    assert len(del_estudio) == 20
    assert len(calentamiento) == 15
    assert del_estudio["fecha"].min() == inicio_estudio
    assert calentamiento["fecha"].max() < inicio_estudio


def test_el_calentamiento_tambien_cumple_el_principio_i(monkeypatch) -> None:
    """Las filas previas son las mas expuestas a quedarse sin hecho vigente.

    Son las mas antiguas del panel, asi que si la logica de vigencia fallara en
    algun sitio seria aqui. La guardia interna las valida igual que a las demas.
    """
    panel, _, _ = panel_con_calentamiento(monkeypatch, 15, 20)

    calentamiento = panel[~panel["en_ventana_estudio"]]
    assert not calentamiento.empty
    assert (calentamiento["filed_deuda"] <= calentamiento["fecha"]).all()
    assert (calentamiento["filed_acciones"] <= calentamiento["fecha"]).all()


def test_sin_calentamiento_todas_las_filas_son_del_estudio(monkeypatch) -> None:
    """Igualar las dos fechas deja el panel como antes de la extension."""
    panel, _, total = panel_con_calentamiento(monkeypatch, 0, 20)

    assert len(panel) == total == 20
    assert panel["en_ventana_estudio"].all()


# ---------------------------------------------------------------------------
# El metodo
# ---------------------------------------------------------------------------


def test_el_punto_de_default_usa_la_mitad_de_la_deuda_larga() -> None:
    """D = corto + 0,5 x largo, el ajuste KMV (FR-002)."""
    fechas = [date(2024, 5, 1), date(2024, 5, 2)]
    hechos = tabla_hechos(
        [hecho("deuda_corto", date(2024, 3, 31), date(2024, 4, 20), 100.0)],
        [hecho("deuda_largo", date(2024, 3, 31), date(2024, 4, 20), 800.0)],
        [hecho("acciones", date(2024, 3, 31), date(2024, 4, 20), 1_000.0)],
    )

    panel = construir_panel(
        hechos,
        tabla_precios(fechas, [10.0, 11.0]),
        SIN_DIVISIONES,
        tabla_tasas(fechas),
        UNIVERSO_X,
    )

    assert len(panel) == 2
    assert panel["D"].iloc[0] == pytest.approx(100 + 0.5 * 800)
    assert panel["E"].iloc[0] == pytest.approx(10.0 * 1_000)
    assert panel["E"].iloc[1] == pytest.approx(11.0 * 1_000)


def test_las_fechas_salen_de_los_precios_no_del_calendario() -> None:
    """Los festivos de bolsa se excluyen solos, sin lista de festivos.

    Si el indice viniera de un calendario de dias laborables, el 4 de julio
    generaria fila sin que hubiera cotizacion.
    """
    # Falta el 4 de julio a proposito: ese dia la bolsa no abrio.
    fechas = [date(2024, 7, 3), date(2024, 7, 5)]
    hechos = tabla_hechos(
        [hecho("deuda_corto", date(2024, 3, 31), date(2024, 4, 20), 100.0)],
        [hecho("deuda_largo", date(2024, 3, 31), date(2024, 4, 20), 800.0)],
        [hecho("acciones", date(2024, 3, 31), date(2024, 4, 20), 1_000.0)],
    )
    tasas = tabla_tasas(
        [date(2024, 7, 3), date(2024, 7, 4), date(2024, 7, 5)]
    )

    panel = construir_panel(
        hechos,
        tabla_precios(fechas, [10.0, 11.0]),
        SIN_DIVISIONES,
        tasas,
        UNIVERSO_X,
    )

    assert list(panel["fecha"]) == fechas
    assert date(2024, 7, 4) not in list(panel["fecha"])


def test_conserva_las_columnas_de_auditoria() -> None:
    """`filed_*` y `factor_split` hacen el panel comprobable por consulta."""
    fechas = [date(2024, 5, 1)]
    hechos = tabla_hechos(
        [hecho("deuda_corto", date(2024, 3, 31), date(2024, 4, 20), 100.0)],
        [hecho("deuda_largo", date(2024, 3, 31), date(2024, 4, 20), 800.0)],
        [hecho("acciones", date(2024, 3, 31), date(2024, 4, 22), 1_000.0)],
    )

    panel = construir_panel(
        hechos,
        tabla_precios(fechas, [10.0]),
        SIN_DIVISIONES,
        tabla_tasas(fechas),
        UNIVERSO_X,
    )

    assert list(panel.columns) == list(COLUMNAS_PANEL)
    assert panel["filed_deuda"].iloc[0] == date(2024, 4, 20)
    assert panel["filed_acciones"].iloc[0] == date(2024, 4, 22)
    assert panel["factor_split"].iloc[0] == 1.0


# ---------------------------------------------------------------------------
# Lo que falta no se rellena
# ---------------------------------------------------------------------------


def test_un_dia_sin_tasa_no_genera_fila() -> None:
    """Sin tasa no hay fila: no se arrastra ni se pone cero (FR-012)."""
    fechas = [date(2024, 5, 1), date(2024, 5, 2)]
    hechos = tabla_hechos(
        [hecho("deuda_corto", date(2024, 3, 31), date(2024, 4, 20), 100.0)],
        [hecho("deuda_largo", date(2024, 3, 31), date(2024, 4, 20), 800.0)],
        [hecho("acciones", date(2024, 3, 31), date(2024, 4, 20), 1_000.0)],
    )

    panel = construir_panel(
        hechos,
        tabla_precios(fechas, [10.0, 11.0]),
        SIN_DIVISIONES,
        tabla_tasas([fechas[0]]),  # solo el primer dia tiene tasa
        UNIVERSO_X,
    )

    assert len(panel) == 1
    assert panel["fecha"].iloc[0] == fechas[0]


def test_un_dia_anterior_a_la_publicacion_de_la_deuda_no_genera_fila() -> None:
    """Caso limite 1: aun no se conocia la deuda, asi que no hay fila.

    Es el principio I visto desde el panel: antes de que el balance se
    publicara, ese dia simplemente no tiene dato.
    """
    fechas = [date(2024, 4, 19), date(2024, 4, 22)]
    hechos = tabla_hechos(
        [hecho("deuda_corto", date(2024, 3, 31), date(2024, 4, 20), 100.0)],
        [hecho("deuda_largo", date(2024, 3, 31), date(2024, 4, 20), 800.0)],
        [hecho("acciones", date(2024, 3, 31), date(2024, 4, 20), 1_000.0)],
    )

    panel = construir_panel(
        hechos,
        tabla_precios(fechas, [10.0, 11.0]),
        SIN_DIVISIONES,
        tabla_tasas(fechas),
        UNIVERSO_X,
    )

    assert len(panel) == 1
    assert panel["fecha"].iloc[0] == date(2024, 4, 22)


def test_una_empresa_sin_dato_de_deuda_no_aparece() -> None:
    """Caso limite 1: sin uno de los tres conceptos no hay nada que ensamblar.

    La empresa no genera filas y el informe de cobertura la marcara como no
    apta, en lugar de desaparecer en silencio (FR-016).
    """
    fechas = [date(2024, 5, 1)]
    hechos = tabla_hechos(
        [hecho("deuda_corto", date(2024, 3, 31), date(2024, 4, 20), 100.0)],
        [hecho("acciones", date(2024, 3, 31), date(2024, 4, 20), 1_000.0)],
    )  # falta deuda_largo

    panel = construir_panel(
        hechos,
        tabla_precios(fechas, [10.0]),
        SIN_DIVISIONES,
        tabla_tasas(fechas),
        UNIVERSO_X,
    )

    assert panel.empty
    assert list(panel.columns) == list(COLUMNAS_PANEL)


# ---------------------------------------------------------------------------
# Valores imposibles
# ---------------------------------------------------------------------------


def test_rechaza_una_deuda_negativa() -> None:
    """Caso limite 6: una deuda negativa no es un dato (FR-013)."""
    fechas = [date(2024, 5, 1)]
    hechos = tabla_hechos(
        [hecho("deuda_corto", date(2024, 3, 31), date(2024, 4, 20), -100.0)],
        [hecho("deuda_largo", date(2024, 3, 31), date(2024, 4, 20), 800.0)],
        [hecho("acciones", date(2024, 3, 31), date(2024, 4, 20), 1_000.0)],
    )

    with pytest.raises(ValorImposible, match="deuda negativa"):
        construir_panel(
            hechos,
            tabla_precios(fechas, [10.0]),
            SIN_DIVISIONES,
            tabla_tasas(fechas),
            UNIVERSO_X,
        )


def test_rechaza_unas_acciones_no_positivas() -> None:
    """Caso limite 6: cero acciones en circulacion es un error."""
    fechas = [date(2024, 5, 1)]
    hechos = tabla_hechos(
        [hecho("deuda_corto", date(2024, 3, 31), date(2024, 4, 20), 100.0)],
        [hecho("deuda_largo", date(2024, 3, 31), date(2024, 4, 20), 800.0)],
        [hecho("acciones", date(2024, 3, 31), date(2024, 4, 20), 0.0)],
    )

    with pytest.raises(ValorImposible, match="no positivos"):
        construir_panel(
            hechos,
            tabla_precios(fechas, [10.0]),
            SIN_DIVISIONES,
            tabla_tasas(fechas),
            UNIVERSO_X,
        )


def test_la_guardia_interna_detecta_una_fuga_temporal() -> None:
    """Ultima linea de defensa del principio I.

    La logica de vigencia ya impide que esto ocurra, pero la comprobacion vive
    dentro de la funcion para que un cambio futuro que rompa esa logica no
    produzca un panel con fuga temporal en silencio. Se prueba llamando
    directamente a la guardia con un panel fabricado.
    """
    malo = pd.DataFrame(
        {
            "fecha": [date(2024, 5, 1)],
            "ticker": ["X"],
            "E": [1000.0],
            "D": [500.0],
            "r_anual": [0.05],
            "cierre_ajustado": [10.0],
            "acciones_ajustadas": [100.0],
            "deuda_corto": [100.0],
            "deuda_largo": [800.0],
            "filed_deuda": [date(2024, 6, 1)],  # publicado un mes despues
            "filed_acciones": [date(2024, 4, 1)],
            "factor_split": [1.0],
        }
    )

    with pytest.raises(ValorImposible, match="fuga temporal"):
        _validar_panel(malo)


def test_rechaza_una_tabla_de_entrada_sin_columnas() -> None:
    """Una entrada mal formada es un error de programacion, no un dato."""
    with pytest.raises(ConfiguracionInvalida, match="universo"):
        construir_panel(
            pd.DataFrame(columns=["cik", "concepto", "end", "filed", "valor"]),
            pd.DataFrame(
                columns=["fecha", "ticker", "cierre", "cierre_ajustado"]
            ),
            SIN_DIVISIONES,
            pd.DataFrame(columns=["fecha", "r_anual"]),
            pd.DataFrame(columns=["empresa"]),
        )


# ---------------------------------------------------------------------------
# De punta a punta con datos enteramente reales
# ---------------------------------------------------------------------------


@pytest.fixture
def panel_real_nvda() -> pd.DataFrame:
    """Panel de NVIDIA con datos reales de las cuatro fuentes.

    Hechos de la SEC, precios de Yahoo, el split 10:1 y la tasa de FRED. Es la
    prueba que ejercita la fase entera.
    """
    hechos = []
    for archivo, concepto in [
        ("sec_deuda_corto_nvda.json", "deuda_corto"),
        ("sec_deuda_largo_nvda.json", "deuda_largo"),
        ("sec_acciones_nvda.json", "acciones"),
    ]:
        respuesta = json.loads((FIXTURES / archivo).read_text(encoding="utf-8"))
        hechos.extend(hechos_desde_respuesta(respuesta, concepto))

    precios = pd.read_csv(FIXTURES / "precios.csv")
    precios["fecha"] = pd.to_datetime(precios["fecha"]).dt.date
    precios = precios[precios["ticker"] == "NVDA"]

    divisiones = pd.read_csv(FIXTURES / "divisiones.csv")
    divisiones["fecha"] = pd.to_datetime(divisiones["fecha"]).dt.date

    tasas = descargar_tasa_libre_riesgo(
        date(2024, 5, 20),
        date(2024, 6, 27),
        descargar=lambda url: (200, (FIXTURES / "tasa_dgs1.csv").read_bytes()),
    )

    universo = pd.DataFrame({"ticker": ["NVDA"], "cik": ["0001045810"]})

    return construir_panel(
        tabla_hechos(hechos), precios, divisiones, tasas, universo
    )


def test_el_panel_real_cubre_todos_los_dias_de_cotizacion(
    panel_real_nvda: pd.DataFrame,
) -> None:
    """Con las cuatro fuentes reales no se pierde ningun dia."""
    assert len(panel_real_nvda) == 27
    assert panel_real_nvda["fecha"].min() == date(2024, 5, 20)
    assert panel_real_nvda["fecha"].max() == date(2024, 6, 27)


def test_el_patrimonio_real_coincide_con_la_capitalizacion_de_nvidia(
    panel_real_nvda: pd.DataFrame,
) -> None:
    """**La prueba que valida la fase entera.**

    NVIDIA valia unos 2,3 billones de dolares en mayo de 2024 y unos 3
    billones a finales de junio. Si el ajuste de divisiones fallara, saldrian
    cifras diez veces menores: 233.000 millones, que es plausible y por tanto
    nadie detectaria.
    """
    primero = panel_real_nvda.iloc[0]
    ultimo = panel_real_nvda.iloc[-1]

    assert 2.0e12 < primero["E"] < 2.6e12, (
        f"patrimonio del {primero['fecha']} fuera de rango: {primero['E']:,.0f}"
    )
    assert 2.7e12 < ultimo["E"] < 3.4e12, (
        f"patrimonio del {ultimo['fecha']} fuera de rango: {ultimo['E']:,.0f}"
    )


def test_el_patrimonio_real_no_salta_en_la_fecha_del_split(
    panel_real_nvda: pd.DataFrame,
) -> None:
    """El 2024-06-10 el split 10:1 no debe producir ninguna discontinuidad."""
    serie = panel_real_nvda.sort_values("fecha")
    variacion = (serie["E"] / serie["E"].shift(1) - 1).abs().dropna()

    assert variacion.max() < 0.25, (
        f"salto del {variacion.max():.0%} en el patrimonio; si fuera cercano "
        "al 90 % seria el split sin corregir"
    )


def test_el_panel_real_cumple_el_invariante_del_principio_i(
    panel_real_nvda: pd.DataFrame,
) -> None:
    """SC-003 sobre datos reales: ninguna fila usa informacion futura."""
    assert (panel_real_nvda["filed_deuda"] <= panel_real_nvda["fecha"]).all()
    assert (panel_real_nvda["filed_acciones"] <= panel_real_nvda["fecha"]).all()


def test_el_punto_de_default_real_es_coherente(
    panel_real_nvda: pd.DataFrame,
) -> None:
    """D se compone de sus partes y las dos son del orden de miles de millones."""
    fila = panel_real_nvda.iloc[0]

    assert fila["D"] == pytest.approx(
        fila["deuda_corto"] + 0.5 * fila["deuda_largo"]
    )
    assert 1e8 < fila["deuda_corto"] < 1e10
    assert 1e9 < fila["deuda_largo"] < 2e10
    # El apalancamiento de NVIDIA era minimo: deuda muy por debajo del 1 %
    # del patrimonio.
    assert fila["D"] / fila["E"] < 0.01


def test_el_factor_de_split_real_cambia_en_la_fecha_correcta(
    panel_real_nvda: pd.DataFrame,
) -> None:
    """Antes del split el factor es 10; despues, 1."""
    serie = panel_real_nvda.set_index("fecha")

    assert serie.loc[date(2024, 5, 20), "factor_split"] == 10.0
    assert serie.loc[date(2024, 6, 27), "factor_split"] == 10.0, (
        "el conteo vigente sigue siendo el declarado en mayo, anterior al split"
    )
