"""Pruebas del dashboard (`app/streamlit_app.py`).

Un dashboard que revienta al abrirlo es peor que no tenerlo: el error aparece
delante de quien venia a ver los resultados. `AppTest` ejecuta el script como lo
haria un navegador, de modo que una excepcion en cualquier vista se detecta
aqui y no en la demostracion.

Van marcadas `datos`, no `red`: no salen a internet, pero necesitan que la
tuberia haya corrido antes. La bateria normal debe pasar en un repositorio
recien clonado, donde `data/` no existe.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from src import config

RUTA_APP = str(config.RAIZ / "app" / "streamlit_app.py")

VISTAS = ["Resumen", "Una empresa", "Anticipación", "Grupos", "Calidad de los datos"]


def hay_datos() -> bool:
    return (config.RUTA_PROCESADO / config.ARCHIVO_DD_DIARIO).exists()


def test_el_modulo_del_dashboard_se_importa_sin_ejecutar_nada() -> None:
    """Importarlo no debe leer datos ni dibujar: solo definir.

    Es el mismo requisito que el principio V impone a `src/`, y aqui ademas
    hace que la prueba de abajo pueda saltarse sin efectos.
    """
    import importlib.util

    spec = importlib.util.spec_from_file_location("app_dashboard", RUTA_APP)
    modulo = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(modulo)

    assert hasattr(modulo, "main")
    assert hasattr(modulo, "cargar")


@pytest.mark.datos
@pytest.mark.parametrize("vista", VISTAS)
def test_cada_vista_se_dibuja_sin_errores(vista: str) -> None:
    """Ninguna vista puede lanzar una excepcion al abrirla."""
    if not hay_datos():
        pytest.skip("faltan los datos; ejecuta la tuberia primero")

    from streamlit.testing.v1 import AppTest

    app = AppTest.from_file(RUTA_APP, default_timeout=120)
    app.run()
    assert not app.exception, f"el dashboard fallo al arrancar: {app.exception}"

    app.sidebar.radio[0].set_value(vista).run()
    assert not app.exception, f"la vista {vista!r} fallo: {app.exception}"


@pytest.mark.datos
def test_el_resumen_muestra_las_treinta_empresas() -> None:
    """La cifra de portada tiene que salir de los datos, no estar escrita."""
    if not hay_datos():
        pytest.skip("faltan los datos; ejecuta la tuberia primero")

    from streamlit.testing.v1 import AppTest

    app = AppTest.from_file(RUTA_APP, default_timeout=120)
    app.run()

    assert not app.exception
    valores = [m.value for m in app.metric]
    assert "30" in valores, f"metricas encontradas: {valores}"


@pytest.mark.datos
def test_se_puede_cambiar_de_empresa() -> None:
    """La vista de detalle responde al selector."""
    if not hay_datos():
        pytest.skip("faltan los datos; ejecuta la tuberia primero")

    from streamlit.testing.v1 import AppTest

    app = AppTest.from_file(RUTA_APP, default_timeout=120)
    app.run()
    app.sidebar.radio[0].set_value("Una empresa").run()
    assert not app.exception

    app.selectbox[0].set_value("UAL").run()
    assert not app.exception
    assert app.selectbox[0].value == "UAL"
