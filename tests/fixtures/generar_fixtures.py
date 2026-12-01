"""Genera los fixtures de prueba a partir de respuestas reales de las fuentes.

Los fixtures DEBEN salir de datos reales y no inventados (D-10 de research.md):
un fixture fabricado a mano solo prueba que el código coincide con lo que quien
lo escribió imaginó, no con lo que la fuente devuelve de verdad.

Cada fixture se genera de forma independiente, así que el script se puede
ejecutar desde entornos con distinto acceso a la red y completar lo que falte:

- Los de la SEC y la tasa se obtienen con normalidad desde cualquier entorno.
- Los de precios y divisiones necesitan acceso a Yahoo, que puede limitar las
  peticiones (D-12). Si fallan, hay que ejecutar este script desde una máquina
  con acceso.

Uso:
    python tests/fixtures/generar_fixtures.py            # genera lo que falte
    python tests/fixtures/generar_fixtures.py --forzar   # regenera todo

Devuelve código de salida distinto de cero si algún fixture queda sin generar,
para que la ausencia sea visible y no se descubra al correr los tests.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import requests
from dotenv import load_dotenv

AQUI = Path(__file__).resolve().parent
RAIZ = AQUI.parent.parent

#: NVIDIA: dividió 10:1 en junio de 2024, así que sirve para el caso de las
#: divisiones y para el salto en las acciones en circulación (D-03).
CIK_NVDA = "0001045810"
TICKER_SPLIT = "NVDA"

#: Coca-Cola: paga dividendos altos, así que las dos series de precios se
#: separan de forma visible y el test puede comprobar que son distintas.
TICKER_DIVIDENDOS = "KO"


def _user_agent() -> str:
    """Lee el User-Agent de la SEC desde `.env`, como exige el principio IV."""
    import os

    load_dotenv(RAIZ / ".env")
    ua = os.getenv("SEC_USER_AGENT")
    if not ua:
        raise RuntimeError(
            "Falta SEC_USER_AGENT en .env; la SEC bloquea a los clientes "
            "no identificados"
        )
    return ua


def fixture_sec(destino: Path, concepto: tuple[str, str], desde: str) -> int:
    """Descarga un concepto XBRL de NVIDIA y recorta los hechos recientes.

    Args:
        destino: archivo JSON a escribir.
        concepto: par (taxonomía, etiqueta), por ejemplo ("dei", "Entity...").
        desde: fecha ISO mínima de `end` que se conserva.

    Returns:
        Número de hechos escritos.

    Raises:
        RuntimeError: si la respuesta no trae hechos utilizables.
    """
    taxonomia, etiqueta = concepto
    url = (
        f"https://data.sec.gov/api/xbrl/companyconcept/"
        f"CIK{CIK_NVDA}/{taxonomia}/{etiqueta}.json"
    )
    r = requests.get(url, headers={"User-Agent": _user_agent()}, timeout=30)
    r.raise_for_status()
    datos = r.json()

    unidades = datos.get("units", {})
    if not unidades:
        raise RuntimeError(f"{taxonomia}:{etiqueta} no devolvió unidades")

    recortado = {
        "cik": datos.get("cik"),
        "taxonomy": datos.get("taxonomy"),
        "tag": datos.get("tag"),
        "label": datos.get("label"),
        "units": {},
    }
    total = 0
    for unidad, hechos in unidades.items():
        conservados = [h for h in hechos if h.get("end", "") >= desde]
        recortado["units"][unidad] = conservados
        total += len(conservados)

    if total == 0:
        raise RuntimeError(
            f"{taxonomia}:{etiqueta} no tiene hechos desde {desde}; "
            "un fixture vacío no prueba nada"
        )

    destino.write_text(
        json.dumps(recortado, indent=1, ensure_ascii=False), encoding="utf-8"
    )
    return total


def fixture_tasa(destino: Path, origen: Path) -> int:
    """Recorta la serie de la tasa conservando los días sin publicación.

    Conserva un tramo que incluye Acción de Gracias (ambos mercados cerrados),
    Columbus Day y Veterans Day (bolsa abierta y bonos cerrados), que son los
    casos que obligan al arrastre (D-11).

    Raises:
        RuntimeError: si el tramo no contiene ningún día sin tasa.
    """
    if not origen.exists():
        raise RuntimeError(
            f"No existe {origen}. Descarga el CSV de la serie DGS1 y cópialo "
            "ahí antes de generar este fixture"
        )
    lineas = origen.read_text(encoding="utf-8").splitlines()
    cabecera, filas = lineas[0], lineas[1:]

    # Tres tramos: el arranque de la ventana (Accion de Gracias), el periodo
    # del split de NVIDIA (para la prueba del panel de punta a punta) y un
    # tramo con Columbus Day y Veterans Day.
    tramos = [
        ("2021-11-18", "2021-12-31"),
        ("2024-05-15", "2024-07-05"),
        ("2025-10-01", "2025-11-30"),
    ]
    conservadas = [
        f
        for f in filas
        if any(ini <= f[:10] <= fin for ini, fin in tramos)
    ]
    vacias = [f for f in conservadas if f.rstrip().endswith(",")]
    if not vacias:
        raise RuntimeError(
            "El tramo recortado no contiene días sin tasa; el fixture no "
            "podría probar el arrastre"
        )

    destino.write_text(
        "\n".join([cabecera, *conservadas]) + "\n", encoding="utf-8"
    )
    return len(conservadas)


def fixture_precios(destino_precios: Path, destino_divisiones: Path) -> int:
    """Descarga precios y divisiones reales por el endpoint de precios.

    Usa `auto_adjust=False` para obtener las dos series y `actions=True` para
    que las divisiones vengan en la misma petición (D-05, D-12). Escribe en
    formato largo, igual al esquema del proyecto, para que el fixture sea
    directamente comparable con el contrato.

    **Valida empresa por empresa antes de escribir nada.** Con varias empresas
    en una sola petición, comprobar si el resultado global está vacío no sirve:
    una empresa puede volver vacía mientras las demás llegan bien, y el vacío
    global nunca se activa (D-12).

    Raises:
        RuntimeError: si alguna empresa vuelve sin datos, o si falta la
            división conocida. Un vacío significa "no pude obtenerlo", no
            "no existe".
    """
    import pandas as pd
    import yfinance as yf

    # yfinance 1.8 usa `curl_cffi` por defecto, cuyo transporte agota el tiempo
    # de espera en algunos entornos aunque Yahoo responda con normalidad a
    # `requests`. Pasar una sesión de requests lo resuelve (D-12).
    sesion = requests.Session()
    sesion.headers.update({"User-Agent": "Mozilla/5.0"})

    tickers = [TICKER_SPLIT, TICKER_DIVIDENDOS]
    datos = yf.download(
        tickers,
        start="2024-05-20",
        end="2024-06-28",
        auto_adjust=False,
        actions=True,
        progress=False,
        session=sesion,
    )

    if datos.empty:
        raise RuntimeError(
            "yfinance devolvió una tabla vacía. No significa que no haya "
            "datos: significa que no se pudieron obtener (D-12). Vuelve a "
            "intentarlo más tarde o ejecútalo desde otra máquina"
        )

    nivel0 = {c[0] if isinstance(c, tuple) else c for c in datos.columns}
    for requerida in ("Close", "Adj Close", "Stock Splits", "Volume"):
        if requerida not in nivel0:
            raise RuntimeError(
                f"La respuesta no trae la columna {requerida!r} pese a "
                "auto_adjust=False y actions=True"
            )

    # --- Validación por empresa, antes de escribir ---
    minimo_esperado = 20  # el tramo pedido tiene ~27 días de cotización
    tablas: list[pd.DataFrame] = []
    for t in tickers:
        sub = datos.xs(t, axis=1, level=1)
        filas = sub["Close"].notna().sum()
        if filas < minimo_esperado:
            raise RuntimeError(
                f"{t} devolvió {filas} filas con precio y se esperaban al "
                f"menos {minimo_esperado}. Con varias empresas a la vez, el "
                "vacío global no se activa aunque una empresa falle: hay que "
                "comprobar empresa por empresa (D-12)"
            )
        tablas.append(
            pd.DataFrame(
                {
                    "fecha": sub.index.date,
                    "ticker": t,
                    "cierre": sub["Close"].to_numpy(),
                    "cierre_ajustado": sub["Adj Close"].to_numpy(),
                    "volumen": sub["Volume"].to_numpy(),
                    "division": sub["Stock Splits"].to_numpy(),
                }
            ).dropna(subset=["cierre"])
        )

    largo = pd.concat(tablas, ignore_index=True).sort_values(["fecha", "ticker"])
    divisiones = largo.loc[largo["division"] != 0, ["ticker", "fecha", "division"]]
    divisiones = divisiones.rename(columns={"division": "factor"})

    if divisiones.empty:
        raise RuntimeError(
            "No se encontró ninguna división en el tramo descargado, pero "
            f"{TICKER_SPLIT} dividió 10:1 el 2024-06-10. Una serie de "
            "divisiones vacía nunca debe aceptarse como 'no hubo divisiones' "
            "(D-12)"
        )

    # --- Solo ahora se escribe ---
    largo.drop(columns=["division"]).to_csv(
        destino_precios, index=False, encoding="utf-8"
    )
    divisiones.to_csv(destino_divisiones, index=False, encoding="utf-8")
    return len(largo)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--forzar", action="store_true", help="regenera los fixtures existentes"
    )
    args = parser.parse_args()

    trabajos: list[tuple[str, list[Path], object]] = [
        (
            "acciones en circulación de NVIDIA (incluye el salto por el split)",
            [AQUI / "sec_acciones_nvda.json"],
            lambda: fixture_sec(
                AQUI / "sec_acciones_nvda.json",
                ("dei", "EntityCommonStockSharesOutstanding"),
                "2023-01-01",
            ),
        ),
        (
            "deuda de largo plazo de NVIDIA (incluye reexpresiones)",
            [AQUI / "sec_deuda_largo_nvda.json"],
            lambda: fixture_sec(
                AQUI / "sec_deuda_largo_nvda.json",
                ("us-gaap", "LongTermDebtNoncurrent"),
                "2023-01-01",
            ),
        ),
        (
            "deuda de corto plazo de NVIDIA",
            [AQUI / "sec_deuda_corto_nvda.json"],
            lambda: fixture_sec(
                AQUI / "sec_deuda_corto_nvda.json",
                ("us-gaap", "DebtCurrent"),
                "2023-01-01",
            ),
        ),
        (
            "tasa libre de riesgo con días sin publicación",
            [AQUI / "tasa_dgs1.csv"],
            lambda: fixture_tasa(
                AQUI / "tasa_dgs1.csv",
                RAIZ / "data" / "crudo" / "tasas" / "tasa.csv",
            ),
        ),
        (
            "precios (dos series) y divisiones de acciones",
            [AQUI / "precios.csv", AQUI / "divisiones.csv"],
            lambda: fixture_precios(AQUI / "precios.csv", AQUI / "divisiones.csv"),
        ),
    ]

    fallos = 0
    for descripcion, destinos, generar in trabajos:
        if all(d.exists() for d in destinos) and not args.forzar:
            print(f"[ya existe] {descripcion}")
            continue
        try:
            n = generar()  # type: ignore[operator]
            nombres = ", ".join(d.name for d in destinos)
            print(f"[OK]        {descripcion}: {n} registros -> {nombres}")
        except Exception as e:  # noqa: BLE001
            fallos += 1
            print(f"[FALLO]     {descripcion}\n            {type(e).__name__}: {e}")
        time.sleep(0.2)

    print()
    if fallos:
        print(
            f"{fallos} fixture(s) sin generar. Vuelve a ejecutar este script "
            "desde una máquina con acceso a la fuente que falló."
        )
        return 1
    print("Todos los fixtures están generados.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
