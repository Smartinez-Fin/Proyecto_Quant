"""Pruebas del orquestador y la linea de comandos (`src/data.py`).

Ninguna toca la red ni escribe en el `data/` del proyecto: las rutas se
redirigen a una carpeta temporal.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from src import config, data
from src.errores import FuenteInaccesible
from src.sec import crear_cliente

FIXTURES = Path(__file__).parent / "fixtures"
TICKER = "NVDA"
CIK = "0001045810"


# ---------------------------------------------------------------------------
# Entorno de prueba
# ---------------------------------------------------------------------------


@pytest.fixture
def rutas(tmp_path, monkeypatch):
    """Redirige las rutas de datos y acorta la ventana a la de los fixtures.

    La ventana se acorta al tramo que cubren los fixtures reales
    (2024-05-20 a 2024-06-27). Con la ventana de cinco anios, la comprobacion
    de verosimilitud de `precios.py` abortaria con razon: 27 dias de 1.304 es
    un 2 %, que efectivamente parece un fallo de la fuente.

    El inicio de CALCULO se iguala al del estudio por el mismo motivo: los
    fixtures cubren exactamente los 27 dias del estudio y no hay sitio para el
    anio de calentamiento, que con la configuracion real empieza en 2020-11.
    La extension se prueba donde se pueden construir los datos a medida, en
    `test_panel.py` y `test_cobertura.py`.
    """
    monkeypatch.setattr(config, "RUTA_DATOS", tmp_path / "data")
    monkeypatch.setattr(config, "RUTA_CRUDO", tmp_path / "data" / "crudo")
    monkeypatch.setattr(config, "RUTA_PROCESADO", tmp_path / "data" / "procesado")
    monkeypatch.setattr(config, "VENTANA_INICIO", date(2024, 5, 20))
    monkeypatch.setattr(config, "VENTANA_FIN", date(2024, 6, 27))
    monkeypatch.setattr(config, "VENTANA_INICIO_CALCULO", date(2024, 5, 20))
    return tmp_path


def cliente_falso():
    """Cliente de la SEC que responde con los fixtures reales de NVIDIA."""
    mapa = json.dumps(
        {"0": {"cik_str": 1045810, "ticker": TICKER, "title": "NVIDIA CORP"}}
    ).encode()
    respuestas = {
        "DebtCurrent": (FIXTURES / "sec_deuda_corto_nvda.json").read_bytes(),
        "LongTermDebtNoncurrent": (
            FIXTURES / "sec_deuda_largo_nvda.json"
        ).read_bytes(),
        "EntityCommonStockSharesOutstanding": (
            FIXTURES / "sec_acciones_nvda.json"
        ).read_bytes(),
    }

    def descargar(url: str, user_agent: str) -> tuple[int, bytes]:
        if "company_tickers" in url:
            return 200, mapa
        for fragmento, cuerpo in respuestas.items():
            if fragmento in url:
                return 200, cuerpo
        return 404, b""

    return crear_cliente(
        "Pruebas pruebas@ejemplo.com",
        descargar=descargar,
        esperar=lambda _: None,
    )


def precios_falsos(tickers, inicio, fin):
    """Devuelve la tabla cruda con la forma de yfinance, con datos reales."""
    reales = pd.read_csv(FIXTURES / "precios.csv")
    reales["fecha"] = pd.to_datetime(reales["fecha"])
    del_ticker = reales[reales["ticker"] == TICKER]

    columnas, series = [], []
    for nombre, origen in [
        ("Close", "cierre"),
        ("Adj Close", "cierre_ajustado"),
        ("Volume", "volumen"),
    ]:
        columnas.append((nombre, TICKER))
        series.append(
            pd.Series(del_ticker[origen].to_numpy(), index=del_ticker["fecha"])
        )
    columnas.append(("Stock Splits", TICKER))
    divisiones = pd.read_csv(FIXTURES / "divisiones.csv")
    factores = [
        10.0 if str(f.date()) in set(divisiones["fecha"]) else 0.0
        for f in del_ticker["fecha"]
    ]
    series.append(pd.Series(factores, index=del_ticker["fecha"]))

    marco = pd.concat(series, axis=1)
    marco.columns = pd.MultiIndex.from_tuples(columnas)
    return marco


def tasa_falsa(url: str) -> tuple[int, bytes]:
    return 200, (FIXTURES / "tasa_dgs1.csv").read_bytes()


def ejecutar_con_falsos(**kwargs) -> int:
    """Ejecuta la tuberia completa con las tres fuentes simuladas."""
    base = dict(
        empresas=[TICKER],
        cliente=cliente_falso(),
        descargar_precios_fn=precios_falsos,
        descargar_tasa_fn=tasa_falsa,
    )
    base.update(kwargs)
    return data.ejecutar(**base)


# ---------------------------------------------------------------------------
# Escritura atomica
# ---------------------------------------------------------------------------


def test_la_escritura_no_deja_archivos_temporales(tmp_path) -> None:
    """Tras escribir no debe quedar ningun `.tmp` suelto."""
    destino = tmp_path / "sub" / "tabla.csv"

    data.escribir_atomico(pd.DataFrame({"a": [1, 2]}), destino)

    assert destino.exists()
    assert list(tmp_path.rglob("*.tmp")) == []


def test_la_escritura_reemplaza_por_completo(tmp_path) -> None:
    """No se mezcla con el contenido anterior.

    Importa porque una ejecucion nueva con menos filas no debe dejar las filas
    viejas pegadas al final.
    """
    destino = tmp_path / "tabla.csv"
    data.escribir_atomico(pd.DataFrame({"a": [1, 2, 3]}), destino)
    data.escribir_atomico(pd.DataFrame({"a": [9]}), destino)

    assert pd.read_csv(destino)["a"].tolist() == [9]


def test_escribe_parquet_segun_la_extension(tmp_path) -> None:
    destino = tmp_path / "tabla.parquet"

    data.escribir_atomico(pd.DataFrame({"a": [1]}), destino)

    assert pd.read_parquet(destino)["a"].tolist() == [1]


# ---------------------------------------------------------------------------
# La tuberia completa
# ---------------------------------------------------------------------------


def test_la_tuberia_completa_termina_bien_y_escribe_todo(rutas) -> None:
    """De punta a punta con datos reales y las tres fuentes simuladas."""
    assert ejecutar_con_falsos() == 0

    for nombre in (
        "hechos_contables.parquet",
        "precios.parquet",
        "divisiones.parquet",
        "tasa_libre_riesgo.parquet",
        "panel_diario.parquet",
    ):
        assert (config.RUTA_PROCESADO / nombre).exists(), f"falta {nombre}"
    assert (config.RUTA_DATOS / "cobertura.csv").exists()
    assert (config.RUTA_DATOS / "manifiesto.json").exists()
    assert list(rutas.rglob("*.tmp")) == []


def test_el_panel_resultante_es_el_esperado(rutas) -> None:
    """El patrimonio tiene que ser la capitalizacion real de NVIDIA."""
    ejecutar_con_falsos()

    panel = pd.read_parquet(config.RUTA_PROCESADO / "panel_diario.parquet")

    assert len(panel) == 27
    assert 2.0e12 < panel["E"].min() < 2.6e12
    assert (panel["filed_deuda"] <= panel["fecha"]).all()


def test_el_manifiesto_registra_ventana_versiones_y_resultado(rutas) -> None:
    """Sin esto, "es reproducible" seria una declaracion de intenciones."""
    ejecutar_con_falsos()

    manifiesto = json.loads(
        (config.RUTA_DATOS / "manifiesto.json").read_text(encoding="utf-8")
    )

    assert manifiesto["ventana_inicio"] == config.VENTANA_INICIO.isoformat()
    assert manifiesto["ventana_fin"] == config.VENTANA_FIN.isoformat()
    assert manifiesto["fuente_tasa"] == config.FUENTE_TASA
    assert manifiesto["filas_por_archivo"]["panel_diario"] == 27
    assert "pandas" in manifiesto["versiones"]
    assert manifiesto["empresas_aptas"] + manifiesto["empresas_no_aptas"] == 1


def test_el_informe_de_cobertura_tiene_una_fila_por_empresa(rutas) -> None:
    ejecutar_con_falsos()

    informe = pd.read_csv(config.RUTA_DATOS / "cobertura.csv")

    assert len(informe) == 1
    assert informe["ticker"].iloc[0] == TICKER
    assert informe["divisiones_aplicadas"].iloc[0] == 1


# ---------------------------------------------------------------------------
# Etapas y codigos de salida
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "etapa,esperados",
    [
        ("sec", ["hechos_contables.parquet"]),
        ("precios", ["hechos_contables.parquet", "precios.parquet"]),
        ("tasas", ["tasa_libre_riesgo.parquet"]),
    ],
)
def test_solo_ejecuta_hasta_la_etapa_pedida(
    rutas, etapa: str, esperados: list[str]
) -> None:
    """`--solo` sirve para depurar una etapa sin rehacer las siguientes."""
    assert ejecutar_con_falsos(solo=etapa) == 0

    for nombre in esperados:
        assert (config.RUTA_PROCESADO / nombre).exists()
    assert not (config.RUTA_PROCESADO / "panel_diario.parquet").exists()


def test_un_fallo_de_fuente_devuelve_codigo_distinto_de_cero(rutas) -> None:
    """FR-011: un fallo se ve, no se disimula."""

    def tasa_caida(url: str) -> tuple[int, bytes]:
        return 503, b""

    with pytest.raises(FuenteInaccesible):
        ejecutar_con_falsos(descargar_tasa_fn=tasa_caida)

    # Y por la CLI, el fallo se convierte en codigo de salida.
    assert not (config.RUTA_PROCESADO / "panel_diario.parquet").exists()


def test_la_cli_convierte_un_fallo_en_codigo_de_salida(rutas, monkeypatch) -> None:
    """`main` no debe propagar la excepcion: debe devolver un codigo."""

    def explotar(**kwargs):
        raise FuenteInaccesible("fuente caida", cuando="prueba")

    monkeypatch.setattr(data, "ejecutar", explotar)

    assert data.main(["--empresas", TICKER]) == 1


def test_sin_user_agent_la_ejecucion_para_antes_de_descargar(
    rutas, monkeypatch
) -> None:
    """Mejor parar aqui que recibir un bloqueo a mitad de la descarga."""
    monkeypatch.delenv("SEC_USER_AGENT", raising=False)
    monkeypatch.setattr(
        "src.data.load_dotenv" if hasattr(data, "load_dotenv") else "builtins.id",
        lambda *a, **k: None,
        raising=False,
    )
    monkeypatch.setattr("dotenv.load_dotenv", lambda *a, **k: None)

    assert data.ejecutar(empresas=[TICKER]) == 2


# ---------------------------------------------------------------------------
# Reutilizacion del crudo
# ---------------------------------------------------------------------------


def test_la_tasa_se_reutiliza_del_crudo_en_disco(rutas) -> None:
    """Es lo que permite reprocesar sin acceso a la fuente (D-08)."""
    crudo = config.RUTA_CRUDO / "tasas" / config.ARCHIVO_TASA_CRUDO
    crudo.parent.mkdir(parents=True, exist_ok=True)
    crudo.write_bytes((FIXTURES / "tasa_dgs1.csv").read_bytes())

    def nunca(url: str):
        raise AssertionError("no deberia descargarse: el crudo esta en disco")

    assert ejecutar_con_falsos(descargar_tasa_fn=nunca) == 0


def test_forzar_vuelve_a_descargar_aunque_exista_el_crudo(rutas) -> None:
    """`--forzar` existe para rehacer una descarga sospechosa."""
    crudo = config.RUTA_CRUDO / "tasas" / config.ARCHIVO_TASA_CRUDO
    crudo.parent.mkdir(parents=True, exist_ok=True)
    crudo.write_bytes(b"observation_date,DGS1\n")

    llamadas: list[str] = []

    def contar(url: str) -> tuple[int, bytes]:
        llamadas.append(url)
        return tasa_falsa(url)

    assert ejecutar_con_falsos(forzar=True, descargar_tasa_fn=contar) == 0
    assert llamadas, "con --forzar tiene que volver a pedirlo"


# ---------------------------------------------------------------------------
# Universo provisional
# ---------------------------------------------------------------------------


def test_el_universo_provisional_resuelve_los_cik() -> None:
    """Permite ejecutar la tuberia antes de tener el universo definitivo."""
    universo = data.universo_provisional([TICKER], cliente_falso())

    assert universo["cik"].iloc[0] == CIK
    assert universo["grupo"].iloc[0] == "provisional"


def test_el_universo_provisional_queda_avisado(rutas, capsys) -> None:
    """No debe confundirse con el universo del estudio."""
    ejecutar_con_falsos()

    manifiesto = json.loads(
        (config.RUTA_DATOS / "manifiesto.json").read_text(encoding="utf-8")
    )

    assert any("provisional" in a for a in manifiesto["avisos"])
