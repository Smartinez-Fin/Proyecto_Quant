"""Pruebas de la orquestacion del modelo (`src/merton.py`).

El modulo no contiene matematica: lee, recorre, ensambla y escribe. Lo que hay
que probar aqui es que no publica lo que no debe, que nadie desaparece del
diagnostico, y que las columnas de auditoria llegan hasta el final.
"""

from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from src import config, merton
from src.errores import ConfiguracionInvalida

VENTANA = 20  # ventana corta, para que las pruebas sean rapidas


def panel_sintetico(
    ticker: str = "AAA",
    dias_estudio: int = 30,
    dias_previos: int = VENTANA + 2,
    sigma: float = 0.30,
    deriva: float = 0.0,
    punto_default: float = 400.0,
    tasa: float = 0.04,
    semilla: int = 3,
    inicio_estudio: date = date(2024, 6, 3),
) -> pd.DataFrame:
    """Panel de una empresa con calentamiento, con la forma de la fase 1.

    La semilla es fija: el proyecto exige determinismo y una prueba que dependa
    del azar no detecta regresiones.
    """
    generador = np.random.default_rng(semilla)
    total = dias_previos + dias_estudio
    fechas = [d.date() for d in pd.bdate_range(end=inicio_estudio, periods=dias_previos + 1)][:-1]
    fechas += [d.date() for d in pd.bdate_range(start=inicio_estudio, periods=dias_estudio)]

    paso = sigma / np.sqrt(config.DIAS_COTIZACION_ANIO)
    retornos = generador.normal(deriva / config.DIAS_COTIZACION_ANIO, paso, total - 1)
    precio = 100.0 * np.exp(np.concatenate([[0.0], np.cumsum(retornos)]))
    acciones = 10_000_000.0
    publicado = fechas[0] - timedelta(days=40)

    return pd.DataFrame(
        {
            "fecha": fechas,
            "ticker": ticker,
            "E": precio * acciones,
            "D": punto_default * acciones / 1000.0,
            "r_anual": tasa,
            "cierre_ajustado": precio,
            "acciones_ajustadas": acciones,
            "deuda_corto": punto_default * acciones / 2000.0,
            "deuda_largo": punto_default * acciones / 1000.0,
            "filed_deuda": publicado,
            "end_deuda": publicado - timedelta(days=45),
            "filed_acciones": publicado,
            "factor_split": 1.0,
            "en_ventana_estudio": [f >= inicio_estudio for f in fechas],
        }
    )


def estimar(panel: pd.DataFrame, ticker: str = "AAA"):
    return merton.estimar_empresa(
        panel[panel["ticker"] == ticker], ticker, ventana=VENTANA
    )


# ---------------------------------------------------------------------------
# Historia 1: la serie diaria
# ---------------------------------------------------------------------------


def test_publica_una_fila_por_dia_del_estudio() -> None:
    """El calentamiento alimenta la ventana pero no se publica (FR-025)."""
    panel = panel_sintetico(dias_estudio=30)
    filas, descartes = estimar(panel)

    assert len(filas) == 30
    assert descartes.empty
    assert list(filas.columns) == list(merton.COLUMNAS_DD)

    del_estudio = panel[panel["en_ventana_estudio"]]
    assert filas["fecha"].min() == del_estudio["fecha"].min()
    assert filas["fecha"].max() == del_estudio["fecha"].max()


def test_la_serie_no_lleva_columna_de_convergencia() -> None:
    """Toda fila publicada convergio por construccion (FR-010).

    Una columna constante a True invitaria a filtrarla creyendo que separa
    algo, que es justo el riesgo que se descarto al elegir el descarte en dos
    niveles.
    """
    assert "convergio" not in merton.COLUMNAS_DD


def test_arrastra_las_columnas_de_auditoria() -> None:
    """FR-021: el principio I sigue siendo comprobable sobre la salida final."""
    filas, _ = estimar(panel_sintetico())

    assert (filas["filed_deuda"] <= filas["fecha"]).all()
    assert (filas["filed_acciones"] <= filas["fecha"]).all()
    assert (filas["antiguedad_deuda"] > 0).all()


def test_una_ventana_incompleta_no_genera_fila_sino_descarte() -> None:
    """FR-011 y FR-015: faltar historia es un motivo, no algo que se apane."""
    panel = panel_sintetico(dias_estudio=10, dias_previos=5)
    filas, descartes = estimar(panel)

    assert filas.empty
    assert len(descartes) == 10
    assert set(descartes["motivo"]) == {merton.MOTIVO_VENTANA_INCOMPLETA}


def test_un_punto_de_default_cero_se_descarta() -> None:
    """FR-014: una empresa sin deuda no tiene distancia infinita."""
    panel = panel_sintetico()
    panel.loc[panel.index[-5:], "D"] = 0.0
    filas, descartes = estimar(panel)

    assert merton.MOTIVO_PUNTO_DEFAULT_CERO in set(descartes["motivo"])
    assert len(filas) + len(descartes) == 30


def test_una_accion_que_no_se_movio_se_descarta() -> None:
    """FR-012: sin volatilidad del patrimonio no hay de donde partir."""
    panel = panel_sintetico()
    panel["cierre_ajustado"] = 50.0
    panel["E"] = 50.0 * 10_000_000.0
    filas, descartes = estimar(panel)

    assert filas.empty
    assert set(descartes["motivo"]) == {merton.MOTIVO_SIGMA_E_NULA}


def test_todos_los_motivos_estan_en_el_catalogo() -> None:
    """Un motivo fuera del catalogo es un error de implementacion."""
    panel = panel_sintetico()
    panel.loc[panel.index[-3:], "D"] = 0.0
    _, descartes = estimar(panel)

    assert set(descartes["motivo"]) <= merton.MOTIVOS


def test_la_estimacion_es_determinista() -> None:
    """SC-005: dos ejecuciones sobre los mismos datos dan lo mismo."""
    panel = panel_sintetico()
    primera, _ = estimar(panel)
    segunda, _ = estimar(panel)

    pd.testing.assert_frame_equal(primera, segunda)


def test_mas_apalancamiento_acerca_al_default() -> None:
    """Prueba economica: es lo que el modelo tiene que capturar."""
    poca, _ = estimar(panel_sintetico(punto_default=50.0))
    mucha, _ = estimar(panel_sintetico(punto_default=1500.0))

    assert poca["DD"].median() > mucha["DD"].median()
    assert poca["PD"].median() < mucha["PD"].median()


# ---------------------------------------------------------------------------
# Historia 3: comparabilidad (FR-017)
# ---------------------------------------------------------------------------


def test_la_medida_comparable_no_depende_del_rendimiento_pasado() -> None:
    """Dos empresas iguales con derivas opuestas coinciden con mu = r.

    Es la razon de ser de FR-017: la deriva estimada mete el rendimiento de la
    accion dentro de una medida que se presenta como de riesgo de credito.
    """
    sube, _ = estimar(panel_sintetico(deriva=0.80, semilla=5))
    baja, _ = estimar(panel_sintetico(deriva=-0.80, semilla=5))

    separacion_con_deriva = abs(sube["DD"].median() - baja["DD"].median())
    separacion_comparable = abs(sube["DD_r"].median() - baja["DD_r"].median())

    assert separacion_comparable < separacion_con_deriva
    assert sube["mu"].median() > baja["mu"].median()


def test_la_medida_comparable_usa_la_tasa_del_dia() -> None:
    """DD_r es DD con la tasa libre de riesgo en lugar de la deriva."""
    filas, _ = estimar(panel_sintetico(deriva=0.5))
    fila = filas.iloc[0]

    from src import formulas

    esperado = formulas.distancia_al_default(
        fila["V"], fila["D"], fila["r_anual"], fila["sigma_V"]
    )
    assert fila["DD_r"] == pytest.approx(esperado, rel=1e-12)
    assert fila["DD"] != pytest.approx(fila["DD_r"], rel=1e-6)


# ---------------------------------------------------------------------------
# Historia 2: el diagnostico
# ---------------------------------------------------------------------------


def resumen_de(panel: pd.DataFrame, tickers=("AAA",)):
    filas, descartes = estimar(panel, tickers[0])
    vacio = pd.DataFrame(columns=list(merton.COLUMNAS_REORGANIZACIONES))
    return merton.resumir(filas, descartes, panel, vacio, list(tickers), VENTANA)


def test_el_diagnostico_cuadra_con_los_dias_del_estudio() -> None:
    """Publicados mas descartados tienen que sumar los dias del estudio."""
    resumen = resumen_de(panel_sintetico())
    fila = resumen.iloc[0]

    assert fila["dias_publicados"] + fila["dias_descartados"] == fila["dias_estudio"]
    assert list(resumen.columns) == list(merton.COLUMNAS_RESUMEN)


def test_una_empresa_sin_ninguna_estimacion_aparece_igual() -> None:
    """SC-004: nadie desaparece del diagnostico, ni los que fallan del todo."""
    panel = panel_sintetico(dias_estudio=10, dias_previos=3)
    resumen = resumen_de(panel)

    assert len(resumen) == 1
    fila = resumen.iloc[0]
    assert fila["dias_publicados"] == 0
    assert not fila["apta"]
    assert "ninguna estimacion" in fila["motivo_no_apta"]
    assert merton.MOTIVO_VENTANA_INCOMPLETA in fila["motivo_no_apta"]


def test_una_empresa_que_no_esta_en_el_panel_aparece_vacia() -> None:
    """El universo manda sobre el panel: una ausencia se reporta."""
    panel = panel_sintetico()
    resumen = resumen_de(panel, tickers=("AAA", "ZZZ"))

    assert set(resumen["ticker"]) == {"AAA", "ZZZ"}
    ausente = resumen[resumen["ticker"] == "ZZZ"].iloc[0]
    assert ausente["dias_estudio"] == 0
    assert not ausente["apta"]


def test_la_aptitud_mira_la_fraccion_de_dias_no_convergidos() -> None:
    """FR-023: una empresa no se pierde por un dia malo."""
    filas = pd.DataFrame(
        {
            "ticker": ["AAA"] * 96,
            "fecha": list(pd.bdate_range("2024-06-03", periods=96).date),
            "antiguedad_deuda": [100] * 96,
            "sigma_V": [0.2] * 96,
            "mu": [0.0] * 96,
            "DD": [3.0] * 96,
            "DD_r": [3.0] * 96,
            "iteraciones": [5] * 96,
        }
    )
    descartes = pd.DataFrame(
        {
            "ticker": ["AAA"] * 4,
            "fecha": list(pd.bdate_range("2024-10-14", periods=4).date),
            "motivo": [merton.MOTIVO_NO_CONVERGIO] * 4,
        }
    )
    panel = pd.DataFrame(
        {
            "ticker": ["AAA"] * 100,
            "fecha": list(pd.bdate_range("2024-06-03", periods=100).date),
            "en_ventana_estudio": [True] * 100,
        }
    )
    vacio = pd.DataFrame(columns=list(merton.COLUMNAS_REORGANIZACIONES))

    resumen = merton.resumir(filas, descartes, panel, vacio, ["AAA"], VENTANA)
    fila = resumen.iloc[0]

    assert fila["dias_no_convergidos"] == 4
    assert fila["fraccion_no_convergida"] == 0.04
    assert fila["apta"], "el 4 % entra en la tolerancia del 5 %"

    descartes_peores = pd.concat(
        [descartes] * 3, ignore_index=True
    ).assign(fecha=list(pd.bdate_range("2024-10-14", periods=12).date))
    peor = merton.resumir(
        filas, descartes_peores, panel, vacio, ["AAA"], VENTANA
    ).iloc[0]
    assert not peor["apta"], "el 12 % no entra"


def test_el_diagnostico_cuenta_los_dias_de_deuda_obsoleta() -> None:
    """FR-028: la obsolescencia es una propiedad del dia, y se declara."""
    panel = panel_sintetico()
    antiguo = panel["fecha"].iloc[0] - timedelta(days=900)
    panel.loc[panel.index[-6:], "end_deuda"] = antiguo

    resumen = resumen_de(panel)
    fila = resumen.iloc[0]

    assert fila["dias_deuda_obsoleta"] == 6
    assert fila["apta"], "declarar no es descartar"


def test_el_resumen_en_texto_dice_que_la_pd_es_ordinal() -> None:
    """FR-016: tiene que decirlo donde alguien lo va a leer."""
    texto = merton.resumen_en_texto(resumen_de(panel_sintetico()))

    assert "ORDINAL" in texto
    assert "DD_r" in texto


# ---------------------------------------------------------------------------
# Carga y validacion del panel
# ---------------------------------------------------------------------------


def guardar(panel: pd.DataFrame, tmp_path) -> "object":
    ruta = tmp_path / "panel.parquet"
    panel.to_parquet(ruta, index=False)
    return ruta


def test_un_panel_sin_la_columna_del_estudio_se_rechaza(tmp_path) -> None:
    panel = panel_sintetico().drop(columns=["en_ventana_estudio"])
    with pytest.raises(ConfiguracionInvalida, match="en_ventana_estudio"):
        merton.cargar_panel(guardar(panel, tmp_path))


def test_un_panel_con_fuga_temporal_se_rechaza(tmp_path) -> None:
    """Principio I: no se estima sobre un panel que ya mira al futuro."""
    panel = panel_sintetico()
    panel.loc[panel.index[-1], "filed_deuda"] = panel["fecha"].iloc[-1] + timedelta(
        days=5
    )
    with pytest.raises(ConfiguracionInvalida, match="fuga temporal"):
        merton.cargar_panel(guardar(panel, tmp_path))


def test_un_panel_sin_calentamiento_se_rechaza(tmp_path) -> None:
    """FR-025: sin el, la serie empezaria un anio tarde en silencio."""
    panel = panel_sintetico(dias_previos=3)
    with pytest.raises(ConfiguracionInvalida, match="calentamiento"):
        merton.cargar_panel(guardar(panel, tmp_path))


def test_un_panel_con_duplicados_se_rechaza(tmp_path) -> None:
    panel = pd.concat([panel_sintetico(), panel_sintetico().tail(1)])
    with pytest.raises(ConfiguracionInvalida, match="duplicad"):
        merton.cargar_panel(guardar(panel, tmp_path))


def test_la_orquestacion_completa_no_toca_el_disco(tmp_path, monkeypatch) -> None:
    """`escribir=False` permite probar la tuberia entera sin efectos."""
    monkeypatch.setattr(config, "VENTANA_VOLATILIDAD", VENTANA)
    panel = pd.concat(
        [panel_sintetico("AAA"), panel_sintetico("BBB", semilla=9)],
        ignore_index=True,
    )
    resultado = merton.ejecutar(
        panel=guardar(panel, tmp_path), ventana=VENTANA, escribir=False
    )

    assert set(resultado.estimaciones["ticker"]) == {"AAA", "BBB"}
    assert len(resultado.resumen) == 2
    assert resultado.segundos > 0
    assert not (tmp_path / config.ARCHIVO_DD_DIARIO).exists()


def test_solo_estima_las_empresas_pedidas(tmp_path, monkeypatch) -> None:
    """FR-020: inspeccionar un caso sin recalcular el universo."""
    monkeypatch.setattr(config, "VENTANA_VOLATILIDAD", VENTANA)
    panel = pd.concat(
        [panel_sintetico("AAA"), panel_sintetico("BBB", semilla=9)],
        ignore_index=True,
    )
    resultado = merton.ejecutar(
        solo=["bbb"], panel=guardar(panel, tmp_path), ventana=VENTANA, escribir=False
    )

    assert set(resultado.estimaciones["ticker"]) == {"BBB"}
    assert list(resultado.resumen["ticker"]) == ["BBB"]


def test_pedir_una_empresa_que_no_esta_se_rechaza(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(config, "VENTANA_VOLATILIDAD", VENTANA)
    panel = panel_sintetico()
    with pytest.raises(ConfiguracionInvalida, match="no estan en el panel"):
        merton.ejecutar(
            solo=["ZZZ"], panel=guardar(panel, tmp_path), ventana=VENTANA,
            escribir=False,
        )


# ---------------------------------------------------------------------------
# Reorganizaciones societarias (FR-026, FR-027)
# ---------------------------------------------------------------------------


def test_sin_archivo_de_reorganizaciones_la_tabla_sale_vacia(tmp_path) -> None:
    """No haber declarado ninguna es un estado valido."""
    tabla = merton.cargar_reorganizaciones(tmp_path / "no_existe.csv")
    assert tabla.empty
    assert list(tabla.columns) == list(merton.COLUMNAS_REORGANIZACIONES)


def test_una_reorganizacion_sin_fuente_se_rechaza(tmp_path) -> None:
    """Principio III: toda entrada manual cita su fuente."""
    ruta = tmp_path / "reorg.csv"
    pd.DataFrame(
        [
            {
                "ticker": "AAA",
                "fecha": "2021-08-02",
                "tipo": "escision",
                "descripcion": "x",
                "fuente_nivel": "regulador",
                "fuente_url": "",
                "fecha_consulta": "2026-12-08",
            }
        ]
    ).to_csv(ruta, index=False)

    with pytest.raises(ConfiguracionInvalida, match="sin fuente"):
        merton.cargar_reorganizaciones(ruta)


def test_las_reorganizaciones_se_declaran_en_el_diagnostico(tmp_path) -> None:
    """FR-026: quien lea la serie tiene que saber que la ventana cruza una."""
    panel = panel_sintetico()
    filas, descartes = estimar(panel)
    dentro = panel["fecha"].iloc[2]
    reorg = pd.DataFrame(
        [
            {
                "ticker": "AAA",
                "fecha": dentro,
                "tipo": "escision",
                "descripcion": "prueba",
                "fuente_nivel": "regulador",
                "fuente_url": "https://ejemplo",
                "fecha_consulta": date(2026, 12, 8),
            }
        ]
    )

    resumen = merton.resumir(filas, descartes, panel, reorg, ["AAA"], VENTANA)
    fila = resumen.iloc[0]

    assert fila["calentamiento_con_reorganizacion"]
    assert dentro.isoformat() in fila["reorganizaciones_en_ventana"]
