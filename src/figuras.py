"""Genera las figuras del README en SVG, sin dependencias nuevas.

Se escribe el SVG a mano en lugar de exportarlo desde plotly porque eso
exigiria `kaleido`, una dependencia de varios megabytes que solo haria falta
para regenerar tres imagenes. El SVG resultante es vectorial, pesa unos pocos
kilobytes y GitHub lo renderiza igual que un PNG.

Las figuras llevan fondo blanco explicito: GitHub las muestra sobre fondo claro
u oscuro segun el tema de quien mire, y un fondo transparente dejaria el texto
negro ilegible en modo oscuro.

    python -m src.figuras
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Sequence

import pandas as pd

from src import analysis, config

RUTA_FIGURAS = config.RAIZ / "docs"

ANCHO, ALTO = 860, 480
MARGEN = {"izq": 72, "der": 24, "arriba": 48, "abajo": 56}

COLOR_BASE = "#4C78A8"
COLOR_ESTRES = "#E45756"
COLOR_TEXTO = "#1F2328"
COLOR_SUAVE = "#6E7781"
COLOR_REJILLA = "#E3E6EA"
FUENTE = "system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif"


def _escala(valor: float, minimo: float, maximo: float, desde: float, hasta: float) -> float:
    """Proyecta un valor de su rango de datos al rango de pixeles."""
    if maximo == minimo:
        return (desde + hasta) / 2
    return desde + (valor - minimo) * (hasta - desde) / (maximo - minimo)


def _cabecera(titulo: str, subtitulo: str) -> list[str]:
    return [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{ANCHO}" height="{ALTO}" '
        f'viewBox="0 0 {ANCHO} {ALTO}" font-family="{FUENTE}">',
        f'<rect width="{ANCHO}" height="{ALTO}" rx="8" fill="#FFFFFF"/>',
        f'<text x="{MARGEN["izq"]}" y="26" font-size="16" font-weight="600" '
        f'fill="{COLOR_TEXTO}">{titulo}</text>',
        f'<text x="{MARGEN["izq"]}" y="44" font-size="12" fill="{COLOR_SUAVE}">'
        f"{subtitulo}</text>",
    ]


def _ejes(
    x0: float, x1: float, y0: float, y1: float,
    marcas_y: Sequence[tuple[float, str]],
    etiqueta_x: str, etiqueta_y: str,
) -> list[str]:
    partes = []
    for py, texto in marcas_y:
        partes.append(
            f'<line x1="{x0}" y1="{py:.1f}" x2="{x1}" y2="{py:.1f}" '
            f'stroke="{COLOR_REJILLA}" stroke-width="1"/>'
        )
        partes.append(
            f'<text x="{x0 - 10}" y="{py + 4:.1f}" font-size="11" '
            f'text-anchor="end" fill="{COLOR_SUAVE}">{texto}</text>'
        )
    partes.append(
        f'<text x="{(x0 + x1) / 2}" y="{ALTO - 12}" font-size="12" '
        f'text-anchor="middle" fill="{COLOR_SUAVE}">{etiqueta_x}</text>'
    )
    partes.append(
        f'<text transform="translate(18,{(y0 + y1) / 2}) rotate(-90)" '
        f'font-size="12" text-anchor="middle" fill="{COLOR_SUAVE}">'
        f"{etiqueta_y}</text>"
    )
    return partes


def figura_ordenamiento(ordenamiento: pd.DataFrame) -> str:
    """Distancia al default frente al escalon de calificacion."""
    x0, x1 = MARGEN["izq"], ANCHO - MARGEN["der"]
    y0, y1 = MARGEN["arriba"] + 18, ALTO - MARGEN["abajo"]

    datos = ordenamiento.dropna(subset=["escalon", "DD_r_mediana"])
    ex_min, ex_max = 1.0, 16.0
    dd_max = float(datos["DD_r_mediana"].max()) * 1.12
    dd_min = 0.0

    rho = datos["DD_r_mediana"].rank().corr(datos["escalon"].rank())
    partes = _cabecera(
        "El modelo ordena las empresas como las agencias",
        f"Distancia al default mediana frente al escalon de calificacion  ·  "
        f"Spearman {rho:+.3f}  ·  {len(datos)} empresas",
    )

    marcas = []
    paso = 4
    valor = 0
    while valor <= dd_max:
        marcas.append((_escala(valor, dd_min, dd_max, y1, y0), str(valor)))
        valor += paso
    partes += _ejes(
        x0, x1, y0, y1, marcas,
        "Escalon de calificacion   (1 = AAA, 16 = B-)",
        "Distancia al default",
    )

    # Frontera del grado especulativo.
    px = _escala(analysis.ESCALON_ESPECULATIVO - 0.5, ex_min, ex_max, x0, x1)
    partes.append(
        f'<line x1="{px:.1f}" y1="{y0}" x2="{px:.1f}" y2="{y1}" '
        f'stroke="{COLOR_SUAVE}" stroke-width="1" stroke-dasharray="4 3"/>'
    )
    partes.append(
        f'<text x="{px + 6:.1f}" y="{y0 + 12}" font-size="11" '
        f'fill="{COLOR_SUAVE}">grado especulativo</text>'
    )

    for marca in (1, 4, 7, 10, 13, 16):
        pxm = _escala(marca, ex_min, ex_max, x0, x1)
        partes.append(
            f'<text x="{pxm:.1f}" y="{y1 + 18}" font-size="11" '
            f'text-anchor="middle" fill="{COLOR_SUAVE}">{marca}</text>'
        )

    for fila in datos.itertuples():
        cx = _escala(float(fila.escalon), ex_min, ex_max, x0, x1)
        cy = _escala(float(fila.DD_r_mediana), dd_min, dd_max, y1, y0)
        color = COLOR_ESTRES if fila.grupo == "estres" else COLOR_BASE
        partes.append(
            f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="5" fill="{color}" '
            f'fill-opacity="0.85"/>'
        )
        partes.append(
            f'<text x="{cx:.1f}" y="{cy - 9:.1f}" font-size="9.5" '
            f'text-anchor="middle" fill="{COLOR_TEXTO}">{fila.ticker}</text>'
        )

    partes.append(
        f'<circle cx="{x1 - 150}" cy="{y0 + 6}" r="5" fill="{COLOR_BASE}"/>'
        f'<text x="{x1 - 140}" y="{y0 + 10}" font-size="11" fill="{COLOR_SUAVE}">'
        f"grupo base</text>"
        f'<circle cx="{x1 - 70}" cy="{y0 + 6}" r="5" fill="{COLOR_ESTRES}"/>'
        f'<text x="{x1 - 60}" y="{y0 + 10}" font-size="11" fill="{COLOR_SUAVE}">'
        f"estres</text>"
    )
    partes.append("</svg>")
    return "\n".join(partes)


def figura_grupos(grupos: pd.DataFrame) -> str:
    """Trayectoria de la distancia al default de cada grupo."""
    x0, x1 = MARGEN["izq"], ANCHO - MARGEN["der"]
    y0, y1 = MARGEN["arriba"] + 18, ALTO - MARGEN["abajo"]

    pivote = grupos.pivot(index="trimestre", columns="grupo", values="DD_r_mediana")
    pivote = pivote.sort_index()
    trimestres = list(pivote.index)
    maximo = float(pivote.to_numpy().max()) * 1.1

    partes = _cabecera(
        "El grupo de estres se deterioro mucho mas que el resto",
        "Distancia al default mediana de cada grupo, por trimestre",
    )

    marcas = []
    valor = 0
    while valor <= maximo:
        marcas.append((_escala(valor, 0, maximo, y1, y0), str(valor)))
        valor += 4
    partes += _ejes(x0, x1, y0, y1, marcas, "Trimestre", "Distancia al default")

    for i, t in enumerate(trimestres):
        if i % 4 == 0 or i == len(trimestres) - 1:
            px = _escala(i, 0, len(trimestres) - 1, x0, x1)
            partes.append(
                f'<text x="{px:.1f}" y="{y1 + 18}" font-size="10" '
                f'text-anchor="middle" fill="{COLOR_SUAVE}">{t}</text>'
            )

    for grupo, color in (("base", COLOR_BASE), ("estres", COLOR_ESTRES)):
        if grupo not in pivote.columns:
            continue
        puntos = []
        for i, valor_y in enumerate(pivote[grupo]):
            if pd.isna(valor_y):
                continue
            px = _escala(i, 0, len(trimestres) - 1, x0, x1)
            py = _escala(float(valor_y), 0, maximo, y1, y0)
            puntos.append(f"{px:.1f},{py:.1f}")
        partes.append(
            f'<polyline points="{" ".join(puntos)}" fill="none" '
            f'stroke="{color}" stroke-width="2.4" stroke-linejoin="round"/>'
        )
        ultimo = puntos[-1].split(",")
        partes.append(
            f'<text x="{float(ultimo[0]) - 6:.1f}" y="{float(ultimo[1]) - 10:.1f}" '
            f'font-size="12" font-weight="600" text-anchor="end" fill="{color}">'
            f"{grupo}</text>"
        )

    partes.append("</svg>")
    return "\n".join(partes)


def figura_anticipacion(serie: pd.DataFrame, eventos: pd.DataFrame, ticker: str) -> str:
    """Trayectoria de una empresa con su rebaja y la senal del modelo."""
    x0, x1 = MARGEN["izq"], ANCHO - MARGEN["der"]
    y0, y1 = MARGEN["arriba"] + 18, ALTO - MARGEN["abajo"]

    suya = serie[serie["ticker"] == ticker].sort_values("fecha")
    evento = eventos[eventos["ticker"] == ticker].iloc[0]
    fecha_evento = pd.Timestamp(evento["fecha_evento"])
    fecha_senal = pd.Timestamp(evento["senal_fecha"])

    fechas = pd.to_datetime(suya["fecha"])
    t_min, t_max = fechas.min().value, fechas.max().value
    maximo = float(suya["DD_r"].max()) * 1.12

    dias = int(evento["dias_de_anticipacion"])
    partes = _cabecera(
        f"{ticker}: la senal del modelo se deterioro {dias} dias antes de la rebaja",
        "Distancia al default diaria, con la referencia y el umbral de deterioro",
    )

    marcas = []
    valor = 0
    while valor <= maximo:
        marcas.append((_escala(valor, 0, maximo, y1, y0), str(valor)))
        valor += 2
    partes += _ejes(x0, x1, y0, y1, marcas, "", "Distancia al default")

    for anio in sorted({f.year for f in fechas}):
        marca = pd.Timestamp(year=anio, month=1, day=1)
        if not (fechas.min() <= marca <= fechas.max()):
            continue
        px = _escala(marca.value, t_min, t_max, x0, x1)
        partes.append(
            f'<text x="{px:.1f}" y="{y1 + 18}" font-size="11" '
            f'text-anchor="middle" fill="{COLOR_SUAVE}">{anio}</text>'
        )

    umbral = float(evento["umbral"])
    py_umbral = _escala(umbral, 0, maximo, y1, y0)
    partes.append(
        f'<line x1="{x0}" y1="{py_umbral:.1f}" x2="{x1}" y2="{py_umbral:.1f}" '
        f'stroke="{COLOR_SUAVE}" stroke-width="1" stroke-dasharray="5 4"/>'
    )
    partes.append(
        f'<text x="{x0 + 6}" y="{py_umbral - 6:.1f}" font-size="10.5" '
        f'fill="{COLOR_SUAVE}">umbral de deterioro</text>'
    )

    puntos = []
    for f, v in zip(fechas, suya["DD_r"]):
        px = _escala(f.value, t_min, t_max, x0, x1)
        py = _escala(float(v), 0, maximo, y1, y0)
        puntos.append(f"{px:.1f},{py:.1f}")
    partes.append(
        f'<polyline points="{" ".join(puntos)}" fill="none" '
        f'stroke="{COLOR_BASE}" stroke-width="1.6"/>'
    )

    for fecha, color, texto, arriba in (
        (fecha_senal, COLOR_BASE, "senal del modelo", True),
        (fecha_evento, COLOR_ESTRES, "rebaja de la agencia", False),
    ):
        px = _escala(fecha.value, t_min, t_max, x0, x1)
        partes.append(
            f'<line x1="{px:.1f}" y1="{y0}" x2="{px:.1f}" y2="{y1}" '
            f'stroke="{color}" stroke-width="1.6" stroke-dasharray="3 3"/>'
        )
        py_texto = y0 + 14 if arriba else y0 + 32
        ancla = "end" if px > (x0 + x1) / 2 else "start"
        dx = -6 if ancla == "end" else 6
        partes.append(
            f'<text x="{px + dx:.1f}" y="{py_texto}" font-size="11" '
            f'text-anchor="{ancla}" font-weight="600" fill="{color}">'
            f"{texto}  {fecha:%Y-%m-%d}</text>"
        )

    partes.append("</svg>")
    return "\n".join(partes)


def generar(destino: Path | None = None) -> list[Path]:
    """Escribe las tres figuras del README y devuelve sus rutas."""
    destino = destino or RUTA_FIGURAS
    destino.mkdir(parents=True, exist_ok=True)

    serie = analysis.cargar_serie()
    procesado = config.RUTA_PROCESADO
    ordenamiento = pd.read_csv(procesado / analysis.ARCHIVO_ORDENAMIENTO)
    grupos = pd.read_csv(procesado / analysis.ARCHIVO_GRUPOS)
    eventos = pd.read_csv(procesado / analysis.ARCHIVO_EVENTOS)

    # Se elige una empresa con UN SOLO evento: con dos, la figura dibujaria
    # una rebaja y el titulo hablaria de la otra, y ademas sus dos antelaciones
    # vienen del mismo episodio de deterioro. Entre las que tienen uno solo,
    # la de mayor antelacion.
    con_senal = eventos[eventos["senal_fecha"].notna()]
    unicos = con_senal.groupby("ticker").filter(lambda g: len(g) == 1)
    candidatas = unicos if not unicos.empty else con_senal
    ticker = (
        candidatas.sort_values("dias_de_anticipacion", ascending=False)
        .iloc[0]["ticker"]
        if not candidatas.empty
        else serie["ticker"].iloc[0]
    )

    escritas = []
    for nombre, contenido in (
        ("ordenamiento.svg", figura_ordenamiento(ordenamiento)),
        ("grupos.svg", figura_grupos(grupos)),
        ("anticipacion.svg", figura_anticipacion(serie, con_senal, ticker)),
    ):
        ruta = destino / nombre
        ruta.write_text(contenido, encoding="utf-8")
        escritas.append(ruta)
    return escritas


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Genera las figuras del README.")
    parser.add_argument("--destino", type=Path, help="carpeta de salida")
    args = parser.parse_args(argv)

    for ruta in generar(args.destino):
        print(f"  {ruta.relative_to(config.RAIZ)}  ({ruta.stat().st_size / 1024:.1f} KB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
