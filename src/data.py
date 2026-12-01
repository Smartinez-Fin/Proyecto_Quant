"""Orquestador y línea de comandos de la fase 1.

Es el **único punto de entrada público** de la fase, tal como fija la
constitución. Encadena las etapas, persiste los resultados y produce el
informe de cobertura y el manifiesto de ejecución.

Uso:
    python -m src.data                        # universo completo
    python -m src.data --empresas NVDA,KO     # solo esas empresas
    python -m src.data --solo tasas           # una sola etapa
    python -m src.data --forzar               # vuelve a descargar el crudo

Dos garantías que se ven en el código:

- **Escritura atómica**: cada archivo procesado se escribe en un temporal y se
  renombra al terminar. Una ejecución interrumpida no deja un panel que
  parezca completo (FR-018).
- **Reutilización del crudo**: lo ya descargado no se vuelve a pedir salvo con
  `--forzar`. Así se puede reprocesar sin castigar a las fuentes, y se puede
  trabajar sin acceso a una de ellas si su crudo ya está en disco.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import date, datetime
from pathlib import Path

import pandas as pd

from src import config
from src.cobertura import calcular_cobertura, resumen
from src.entradas import cargar_y_validar
from src.errores import ConfiguracionInvalida, ErrorDeDatos
from src.modelos import Hecho, hechos_desde_respuesta
from src.panel import construir_panel
from src.precios import descargar_precios, saltos_sin_division
from src.sec import ClienteSEC, crear_cliente
from src.splits import saltos_sospechosos
from src.tasas import descargar_tasa_libre_riesgo

ETAPAS = ("entradas", "sec", "precios", "tasas", "panel", "cobertura")


# --------------------------------------------------------------------------
# Persistencia
# --------------------------------------------------------------------------


def escribir_atomico(tabla: pd.DataFrame, ruta: Path) -> None:
    """Escribe una tabla sin dejar nunca un archivo a medias.

    Se escribe en un temporal y se renombra, que en el mismo sistema de
    archivos es una operación atómica. Si el proceso muere a mitad, el archivo
    anterior sigue intacto y no aparece uno nuevo incompleto (FR-018).
    """
    ruta.parent.mkdir(parents=True, exist_ok=True)
    temporal = ruta.with_name(ruta.name + ".tmp")
    if ruta.suffix == ".parquet":
        tabla.to_parquet(temporal, index=False)
    else:
        tabla.to_csv(temporal, index=False, encoding="utf-8")
    os.replace(temporal, ruta)


def _guardar_crudo(contenido: bytes, ruta: Path) -> None:
    """Guarda una respuesta tal como llegó, también de forma atómica."""
    ruta.parent.mkdir(parents=True, exist_ok=True)
    temporal = ruta.with_name(ruta.name + ".tmp")
    temporal.write_bytes(contenido)
    os.replace(temporal, ruta)


# --------------------------------------------------------------------------
# Etapas
# --------------------------------------------------------------------------


def universo_provisional(tickers: list[str], cliente: ClienteSEC) -> pd.DataFrame:
    """Universo mínimo para depurar, resolviendo los CIK contra la SEC.

    Es una **vía de depuración**, no el universo del estudio: no comprueba el
    reparto por rating ni la identidad declarada, así que no sirve para
    producir el panel definitivo. Existe para poder ejecutar la tubería de
    punta a punta antes de que `datos_entrada/universo.csv` esté completo.
    """
    filas = [
        {
            "ticker": t,
            "cik": cliente.resolver_cik(t),
            "nombre": "(provisional)",
            "sector": "",
            "grupo": "provisional",
            "categoria_rating": "",
            "motivo": "",
        }
        for t in tickers
    ]
    return pd.DataFrame(filas)


def etapa_sec(
    universo: pd.DataFrame, cliente: ClienteSEC, forzar: bool
) -> tuple[pd.DataFrame, list[str]]:
    """Descarga los hechos contables de cada empresa y concepto."""
    hechos: list[Hecho] = []
    avisos: list[str] = []

    for empresa in universo.itertuples():
        for concepto in ("deuda_corto", "deuda_largo", "acciones"):
            try:
                lista = cliente.obtener_hechos(str(empresa.cik), concepto)
            except ErrorDeDatos as e:
                avisos.append(f"{empresa.ticker}/{concepto}: {e}")
                continue
            hechos.extend(lista)

    avisos.extend(cliente.avisos)
    if not hechos:
        raise ConfiguracionInvalida(
            "no se obtuvo ningun hecho contable de ninguna empresa"
        )
    return pd.DataFrame([h._asdict() for h in hechos]), avisos


def etapa_precios(
    universo: pd.DataFrame, forzar: bool, descargar=None
) -> tuple[pd.DataFrame, pd.DataFrame, list[str]]:
    """Descarga precios y divisiones, reutilizando el crudo si existe."""
    crudo_precios = config.RUTA_CRUDO / "precios" / "precios.parquet"
    crudo_divisiones = config.RUTA_CRUDO / "precios" / "divisiones.parquet"

    if not forzar and crudo_precios.exists() and crudo_divisiones.exists():
        precios = pd.read_parquet(crudo_precios)
        divisiones = pd.read_parquet(crudo_divisiones)
        del_universo = set(universo["ticker"])
        if del_universo <= set(precios["ticker"]):
            return (
                precios[precios["ticker"].isin(del_universo)],
                divisiones[divisiones["ticker"].isin(del_universo)],
                ["precios reutilizados del crudo en disco"],
            )

    resultado = descargar_precios(
        list(universo["ticker"]), descargar=descargar
    )
    escribir_atomico(resultado.precios, crudo_precios)
    escribir_atomico(resultado.divisiones, crudo_divisiones)
    return resultado.precios, resultado.divisiones, list(resultado.avisos)


def etapa_tasas(forzar: bool, descargar=None) -> tuple[pd.DataFrame, list[str]]:
    """Obtiene la tasa libre de riesgo, reutilizando el crudo si existe.

    Reutilizar importa aquí más que en ninguna otra etapa: la fuente no es
    accesible desde todos los entornos (D-08), así que tener su crudo en disco
    permite reprocesar sin ella.
    """
    crudo = config.RUTA_CRUDO / "tasas" / config.ARCHIVO_TASA_CRUDO

    if not forzar and crudo.exists():
        contenido = crudo.read_bytes()
        tasas = descargar_tasa_libre_riesgo(
            descargar=lambda url: (200, contenido)
        )
        return tasas, ["tasa reutilizada del crudo en disco"]

    if descargar is None:
        from src.tasas import descargador_requests

        def descargar_y_guardar(url: str) -> tuple[int, bytes]:
            codigo, cuerpo = descargador_requests(url)
            if codigo == 200:
                _guardar_crudo(cuerpo, crudo)
            return codigo, cuerpo

        descargar = descargar_y_guardar

    return descargar_tasa_libre_riesgo(descargar=descargar), []


# --------------------------------------------------------------------------
# Manifiesto
# --------------------------------------------------------------------------


def escribir_manifiesto(
    filas: dict[str, int], aptas: int, no_aptas: int, avisos: list[str]
) -> Path:
    """Registra la ventana, las versiones y el resultado de la ejecución.

    Es lo que convierte SC-002 en verificable: sin registrar con qué ventana y
    con qué versiones se generó un conjunto de datos, "es reproducible" es una
    declaración de intenciones.
    """
    import numpy
    import yfinance

    ruta = config.RUTA_DATOS / "manifiesto.json"
    ruta.parent.mkdir(parents=True, exist_ok=True)
    contenido = {
        "ventana_inicio": config.VENTANA_INICIO.isoformat(),
        "ventana_fin": config.VENTANA_FIN.isoformat(),
        "fecha_ejecucion": datetime.now().isoformat(timespec="seconds"),
        "versiones": {
            "python": sys.version.split()[0],
            "pandas": pd.__version__,
            "numpy": numpy.__version__,
            "yfinance": yfinance.__version__,
        },
        "fuente_tasa": config.FUENTE_TASA,
        "filas_por_archivo": filas,
        "empresas_aptas": aptas,
        "empresas_no_aptas": no_aptas,
        "avisos": avisos,
    }
    temporal = ruta.with_name(ruta.name + ".tmp")
    temporal.write_text(
        json.dumps(contenido, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    os.replace(temporal, ruta)
    return ruta


# --------------------------------------------------------------------------
# Ejecución
# --------------------------------------------------------------------------


def ejecutar(
    empresas: list[str] | None = None,
    solo: str | None = None,
    forzar: bool = False,
    cliente: ClienteSEC | None = None,
    descargar_precios_fn=None,
    descargar_tasa_fn=None,
    validar_regulador: bool = True,
) -> int:
    """Ejecuta la tubería y devuelve el código de salida.

    Returns:
        `0` solo si todas las etapas terminaron y el panel se escribió
        completo. Cualquier fallo de fuente, dato imposible o configuración
        inválida devuelve un código distinto de cero (FR-011).
    """
    avisos: list[str] = []

    if cliente is None:
        from dotenv import load_dotenv

        load_dotenv(config.RAIZ / ".env")
        user_agent = os.getenv("SEC_USER_AGENT")
        if not user_agent:
            print(
                "Falta SEC_USER_AGENT en .env. La SEC bloquea a los clientes "
                "no identificados, asi que es mejor parar aqui que recibir un "
                "bloqueo a mitad de la descarga.",
                file=sys.stderr,
            )
            return 2
        cliente = crear_cliente(user_agent)

    # --- Universo ---
    if empresas:
        universo = universo_provisional(empresas, cliente)
        avisos.append(
            f"universo provisional de {len(empresas)} empresa(s): no se "
            "comprobo el reparto por rating ni la identidad declarada"
        )
    else:
        entradas = cargar_y_validar(cliente if validar_regulador else None)
        universo = entradas.universo
    print(f"Universo: {len(universo)} empresa(s).")
    if solo == "entradas":
        return 0

    # --- Hechos contables ---
    hechos, avisos_sec = etapa_sec(universo, cliente, forzar)
    avisos.extend(avisos_sec)
    escribir_atomico(hechos, config.RUTA_PROCESADO / "hechos_contables.parquet")
    print(f"Hechos contables: {len(hechos)} filas.")
    if solo == "sec":
        return 0

    # --- Precios y divisiones ---
    precios, divisiones, avisos_precios = etapa_precios(
        universo, forzar, descargar_precios_fn
    )
    avisos.extend(avisos_precios)
    escribir_atomico(precios, config.RUTA_PROCESADO / "precios.parquet")
    escribir_atomico(divisiones, config.RUTA_PROCESADO / "divisiones.parquet")
    print(f"Precios: {len(precios)} filas. Divisiones: {len(divisiones)}.")
    if solo == "precios":
        return 0

    # --- Tasa libre de riesgo ---
    tasas, avisos_tasas = etapa_tasas(forzar, descargar_tasa_fn)
    avisos.extend(avisos_tasas)
    escribir_atomico(tasas, config.RUTA_PROCESADO / "tasa_libre_riesgo.parquet")
    print(f"Tasa libre de riesgo: {len(tasas)} dias.")
    if solo == "tasas":
        return 0

    # --- Panel ---
    panel = construir_panel(hechos, precios, divisiones, tasas, universo)
    if panel.empty:
        print(
            "El panel salio vacio: ninguna empresa reunio los tres insumos.",
            file=sys.stderr,
        )
        return 1
    escribir_atomico(panel, config.RUTA_PROCESADO / "panel_diario.parquet")
    print(f"Panel diario: {len(panel)} filas.")

    # --- Alarmas de calidad, que informan pero no abortan ---
    sospechosos = saltos_sin_division(precios, divisiones)
    if not sospechosos.empty:
        avisos.append(
            f"{len(sospechosos)} salto(s) de precio superiores al 40 % para revisar"
        )
    acciones = panel.rename(columns={"acciones_ajustadas": "acciones_ajustadas"})[
        ["ticker", "fecha", "acciones_ajustadas"]
    ].rename(columns={"fecha": "end"})
    saltos_acciones = saltos_sospechosos(acciones)
    if not saltos_acciones.empty:
        avisos.append(
            f"{len(saltos_acciones)} salto(s) en el conteo de acciones: "
            "podria faltar una division o haberse aplicado dos veces"
        )
    if solo == "panel":
        return 0

    # --- Cobertura y manifiesto ---
    informe = calcular_cobertura(
        panel, universo, hechos, dias_mercado=precios["fecha"].unique()
    )
    escribir_atomico(informe, config.RUTA_DATOS / "cobertura.csv")
    print("\n" + resumen(informe))

    ruta = escribir_manifiesto(
        filas={
            "hechos_contables": len(hechos),
            "precios": len(precios),
            "divisiones": len(divisiones),
            "tasa_libre_riesgo": len(tasas),
            "panel_diario": len(panel),
        },
        aptas=int(informe["apta"].sum()),
        no_aptas=int((~informe["apta"]).sum()),
        avisos=avisos,
    )

    if avisos:
        print("\nAvisos:")
        for aviso in avisos:
            print(f"  - {aviso}")
    print(f"\nManifiesto en {ruta}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Descarga de datos de la fase 1")
    parser.add_argument(
        "--empresas",
        help=(
            "lista de tickers separados por comas. Usa un universo provisional "
            "con los CIK resueltos contra la SEC; es una via de depuracion y "
            "no produce el panel definitivo"
        ),
    )
    parser.add_argument(
        "--solo", choices=ETAPAS, help="ejecuta solo hasta esta etapa"
    )
    parser.add_argument(
        "--forzar",
        action="store_true",
        help="vuelve a descargar aunque el crudo exista en disco",
    )
    args = parser.parse_args(argv)

    empresas = (
        [t.strip().upper() for t in args.empresas.split(",") if t.strip()]
        if args.empresas
        else None
    )

    try:
        return ejecutar(empresas=empresas, solo=args.solo, forzar=args.forzar)
    except ErrorDeDatos as e:
        print(f"\nFALLO: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
