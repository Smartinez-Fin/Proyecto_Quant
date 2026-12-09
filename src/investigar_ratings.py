"""Extractor de calificaciones crediticias declaradas en los informes de la SEC.

**Es una herramienta de apoyo para la tarea manual T007, no parte de la tubería
del panel.** `src/data.py` no lo usa.

Muchas empresas declaran sus calificaciones en la sección de liquidez de su
10-K. Eso convierte el informe anual en una **fuente primaria citable**: el
tercer nivel de prioridad de FR-022, y el más verificable de los tres, porque
basta abrir el enlace y leer la frase. Las páginas de las agencias suelen
exigir registro, y la prensa cita pero no es la fuente.

Lo que hace este módulo:

1. Localiza el último informe anual de cada empresa.
2. Descarga su documento principal.
3. Extrae los fragmentos donde se mencionan calificaciones.
4. Imprime cada fragmento con la URL del expediente para citarla.

Lo que **no** hace: decidir cuál es la calificación vigente. Eso lo lee una
persona, porque un informe puede mencionar varias agencias, ratings antiguos o
condiciones hipotéticas de un contrato de crédito. Aquí no se adivina.

Uso:
    python -m src.investigar_ratings INTC VFC AAP LVS PARA
    python -m src.investigar_ratings --csv borrador.csv INTC VFC
"""

from __future__ import annotations

import argparse
import csv
import html
import json
import os
import re
import sys
from typing import Iterator, NamedTuple

from src import config
from src.errores import DatoNoDisponible, ErrorDeDatos
from src.sec import ClienteSEC, crear_cliente

# --------------------------------------------------------------------------
# Reconocimiento de calificaciones
# --------------------------------------------------------------------------

#: Escala de S&P y Fitch. **Se excluyen las letras sueltas `A`, `B` y `C`** a
#: propósito: aparecen por todas partes en un informe y producirían cientos de
#: falsos positivos. Se pierde así la calificación `A` simple, que habrá que
#: leer en el contexto del fragmento.
ESCALA_LETRAS = (
    r"AAA|AA\+|AA-|AA|A\+|A-|BBB\+|BBB-|BBB|BB\+|BB-|BB|B\+|B-"
    r"|CCC\+|CCC-|CCC|CC"
)

#: Escala de Moody's. Aquí sí son específicas, así que se incluyen todas.
ESCALA_MOODYS = (
    r"Aaa|Aa1|Aa2|Aa3|A1|A2|A3|Baa1|Baa2|Baa3|Ba1|Ba2|Ba3"
    r"|B1|B2|B3|Caa1|Caa2|Caa3|Ca"
)

#: Los límites se expresan con comprobaciones de contexto y **no con `\b`**.
#: Con `\b` al final, `BBB-` no casaba nunca: entre el guion y el espacio no
#: hay frontera de palabra, así que el patrón retrocedía y detectaba `BBB`.
#: Confundir `BBB-` con `BBB` es confundir el último escalón del grado de
#: inversión con el siguiente, que es exactamente la distinción que decide el
#: criterio de dos escalones del grupo de estrés.
CALIFICACION = re.compile(
    rf"(?<![A-Za-z0-9])({ESCALA_LETRAS}|{ESCALA_MOODYS})(?![A-Za-z0-9])"
)

#: Una mención solo cuenta si además aparece una agencia o la propia expresión
#: "credit rating". El apóstrofo tipográfico es obligatorio contemplarlo: los
#: documentos de EDGAR usan `Moody’s` más a menudo que `Moody's`.
CONTEXTO = re.compile(
    r"Moody[’']s|S&P|Standard\s*&\s*Poor|Fitch|credit\s+rating", re.IGNORECASE
)

ETIQUETAS_HTML = re.compile(r"<[^>]+>")
BLOQUES_IGNORADOS = re.compile(
    r"<(script|style)\b.*?</\1>", re.IGNORECASE | re.DOTALL
)
ESPACIOS = re.compile(r"\s+")


class Mencion(NamedTuple):
    """Un fragmento del informe donde se habla de calificaciones."""

    texto: str
    calificaciones: tuple[str, ...]


class Hallazgo(NamedTuple):
    """Lo encontrado para una empresa."""

    ticker: str
    cik: str
    formulario: str
    fecha: str
    url: str
    menciones: tuple[Mencion, ...]
    error: str = ""


def limpiar_html(bruto: str) -> str:
    """Convierte el HTML de un informe en texto corrido.

    Se usa una limpieza por expresiones regulares en lugar de un analizador
    de HTML: los informes de EDGAR pesan megabytes y aquí solo hace falta
    texto para buscar frases, no una estructura fiable.
    """
    sin_bloques = BLOQUES_IGNORADOS.sub(" ", bruto)
    sin_etiquetas = ETIQUETAS_HTML.sub(" ", sin_bloques)
    return ESPACIOS.sub(" ", html.unescape(sin_etiquetas)).strip()


def extraer_menciones(
    texto: str, ventana: int = 400, maximo: int = 8
) -> list[Mencion]:
    """Busca los fragmentos que hablan de calificaciones crediticias.

    Un fragmento cuenta solo si contiene **a la vez** una calificación de
    alguna escala y una referencia a una agencia o a la expresión "credit
    rating". Exigir las dos cosas es lo que evita que `BB` dentro de una
    palabra o `A3` de una nota al pie generen ruido.

    Args:
        texto: el informe ya convertido a texto corrido.
        ventana: caracteres de contexto alrededor de cada coincidencia.
        maximo: número máximo de fragmentos a devolver.

    Returns:
        Fragmentos sin solapamiento, en el orden en que aparecen.
    """
    menciones: list[Mencion] = []
    fin_anterior = 0

    for coincidencia in CALIFICACION.finditer(texto):
        if coincidencia.start() < fin_anterior:
            continue  # ya cubierto por el fragmento anterior
        inicio = max(0, coincidencia.start() - ventana // 2)
        fin = min(len(texto), coincidencia.end() + ventana // 2)
        fragmento = texto[inicio:fin].strip()

        if not CONTEXTO.search(fragmento):
            continue

        encontradas = tuple(
            sorted({m.group(1) for m in CALIFICACION.finditer(fragmento)})
        )
        menciones.append(Mencion(texto=fragmento, calificaciones=encontradas))
        fin_anterior = fin
        if len(menciones) >= maximo:
            break

    return menciones


# --------------------------------------------------------------------------
# Localización del informe
# --------------------------------------------------------------------------


def ultimo_informe(
    cliente: ClienteSEC,
    cik: str,
    formularios: tuple[str, ...] = ("10-K",),
    antes_de: str | None = None,
) -> tuple[str, str, str]:
    """Localiza el informe más reciente de una empresa.

    Args:
        cliente: cliente de la SEC, que aporta el limitador.
        cik: identificador de 10 dígitos.
        formularios: tipos de presentación admitidos.
        antes_de: fecha ISO. Si se indica, se devuelve el informe más reciente
            **anterior** a esa fecha, en lugar del último.

            Sirve para medir una rebaja: la calificación al inicio de la
            ventana sale del informe de entonces, y la actual del último. Dos
            fuentes primarias, una en cada extremo, es lo que permite
            demostrar un movimiento de dos escalones en lugar de suponerlo.

    Returns:
        Una terna con el formulario, la fecha de presentación y la URL del
        documento principal.

    Raises:
        DatoNoDisponible: si la empresa no tiene ninguna presentación de los
            formularios pedidos en el rango indicado.
    """
    codigo, cuerpo = cliente.obtener(
        config.URL_PRESENTACIONES_SEC.format(cik=cik)
    )
    if codigo != 200:
        raise DatoNoDisponible(
            f"no se pudo leer el historial de presentaciones (codigo {codigo})",
            empresa=cik,
        )

    datos = json.loads(cuerpo)

    for bloque in _bloques_de_presentaciones(cliente, datos, antes_de):
        formas = bloque.get("form") or []
        fechas = bloque.get("filingDate") or []
        expedientes = bloque.get("accessionNumber") or []
        documentos = bloque.get("primaryDocument") or []

        for i, forma in enumerate(formas):
            if forma not in formularios:
                continue
            if antes_de and fechas[i] >= antes_de:
                continue
            # El CIK va sin ceros a la izquierda y el expediente sin guiones, al
            # contrario que en el resto de las rutas de la SEC.
            url = config.URL_DOCUMENTO_EDGAR.format(
                cik=str(int(cik)),
                expediente=expedientes[i].replace("-", ""),
                documento=documentos[i],
            )
            return forma, fechas[i], url

    limite = f" anterior a {antes_de}" if antes_de else ""
    raise DatoNoDisponible(
        f"no hay ninguna presentacion de tipo {formularios}{limite}",
        empresa=cik,
    )


def _bloques_de_presentaciones(
    cliente: ClienteSEC,
    datos: dict,
    antes_de: str | None,
) -> Iterator[dict]:
    """Bloques de presentaciones, del más reciente al más antiguo.

    La API de la SEC parte el historial: `filings.recent` trae el último millar
    de documentos y el resto queda en archivos paginados que la propia respuesta
    lista en `filings.files`. Leer solo el bloque reciente hacía **imposible
    localizar un informe de hace cinco años**, que es justamente el que
    documenta la calificación al inicio de la ventana del estudio.

    Es un **generador perezoso a propósito**: quien lo recorre para y las
    páginas antiguas no se piden. Así el caso normal —el último informe— sigue
    costando una sola petición para las treinta empresas, y solo se pagina
    cuando el bloque reciente no tiene lo que se busca.

    Las páginas se recorren de la más reciente a la más antigua, y con
    `antes_de` se salta la que no puede contener nada anterior a esa fecha,
    porque empieza después de ella.
    """
    yield datos.get("filings", {}).get("recent", {})

    paginas = datos.get("filings", {}).get("files") or []
    for pagina in sorted(
        paginas, key=lambda p: str(p.get("filingTo", "")), reverse=True
    ):
        nombre = pagina.get("name")
        if not nombre:
            continue
        if antes_de and str(pagina.get("filingFrom", "")) >= antes_de:
            continue
        codigo, cuerpo = cliente.obtener(
            config.URL_PAGINA_PRESENTACIONES_SEC.format(archivo=nombre)
        )
        if codigo != 200:
            # Una página que no responde no invalida la búsqueda: puede que lo
            # buscado esté en otra. Si no aparece en ninguna, el fallo final lo
            # dice con claridad.
            continue
        yield json.loads(cuerpo)


def investigar(
    tickers: list[str],
    cliente: ClienteSEC,
    formularios: tuple[str, ...] = ("10-K",),
    antes_de: str | None = None,
) -> list[Hallazgo]:
    """Investiga las calificaciones declaradas por varias empresas.

    Un fallo en una empresa **no interrumpe** a las demás: queda anotado en su
    `Hallazgo.error`. Es una herramienta de investigación, y abortar a la
    tercera empresa de treinta sería inútil.
    """
    hallazgos: list[Hallazgo] = []

    for ticker in tickers:
        try:
            cik = cliente.resolver_cik(ticker)
            formulario, fecha, url = ultimo_informe(
                cliente, cik, formularios, antes_de
            )
            codigo, cuerpo = cliente.obtener(url)
            if codigo != 200:
                raise DatoNoDisponible(
                    f"el documento devolvio el codigo {codigo}",
                    empresa=ticker,
                    cuando=url,
                )
            texto = limpiar_html(cuerpo.decode("utf-8", errors="replace"))
            hallazgos.append(
                Hallazgo(
                    ticker=ticker,
                    cik=cik,
                    formulario=formulario,
                    fecha=fecha,
                    url=url,
                    menciones=tuple(extraer_menciones(texto)),
                )
            )
        except (ErrorDeDatos, OSError, ValueError) as e:
            hallazgos.append(
                Hallazgo(
                    ticker=ticker,
                    cik="",
                    formulario="",
                    fecha="",
                    url="",
                    menciones=(),
                    error=f"{type(e).__name__}: {e}",
                )
            )

    return hallazgos


# --------------------------------------------------------------------------
# Salida
# --------------------------------------------------------------------------


def imprimir(hallazgos: list[Hallazgo]) -> None:
    """Informe legible, pensado para leerlo y verificarlo a mano."""
    for h in hallazgos:
        print("=" * 78)
        if h.error:
            print(f"{h.ticker}: FALLO -> {h.error}")
            continue
        print(f"{h.ticker}  (CIK {h.cik})  {h.formulario} del {h.fecha}")
        print(f"fuente: {h.url}")
        if not h.menciones:
            print(
                "  Sin menciones de calificaciones en el informe. Hay que "
                "buscar la fuente en la agencia o en la prensa."
            )
            continue
        for i, m in enumerate(h.menciones, 1):
            print(f"\n  [{i}] calificaciones detectadas: {', '.join(m.calificaciones)}")
            print(f"      ...{m.texto}...")


def escribir_csv(hallazgos: list[Hallazgo], ruta: str) -> int:
    """Escribe un borrador con las columnas de `datos_entrada/ratings.csv`.

    Las columnas que exigen juicio humano quedan **vacías a propósito**:
    `agencia`, `calificacion`, `escalon`, `fecha` y `tipo`. Rellenarlas
    automáticamente sería adivinar, y un rating mal copiado contamina el
    reparto del grupo base y los estudios de evento.

    Lo que sí se rellena es lo verificable: el ticker, la URL de la fuente y
    el nivel de fuente.
    """
    with open(ruta, "w", encoding="utf-8", newline="") as fh:
        escritor = csv.writer(fh)
        escritor.writerow(
            [
                "ticker",
                "agencia",
                "calificacion",
                "escalon",
                "fecha",
                "tipo",
                "fuente_nivel",
                "fuente_url",
                "fecha_consulta",
                "_calificaciones_detectadas",
                "_fragmento",
            ]
        )
        filas = 0
        for h in hallazgos:
            if h.error or not h.menciones:
                continue
            for m in h.menciones:
                escritor.writerow(
                    [
                        h.ticker,
                        "",
                        "",
                        "",
                        "",
                        "",
                        "regulador",
                        h.url,
                        "",
                        "|".join(m.calificaciones),
                        m.texto,
                    ]
                )
                filas += 1
    return filas


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tickers", nargs="+", help="empresas a investigar")
    parser.add_argument(
        "--csv", help="escribe un borrador de ratings.csv en esta ruta"
    )
    parser.add_argument(
        "--formularios",
        default="10-K",
        help="formularios a buscar, separados por comas (por defecto 10-K)",
    )
    parser.add_argument(
        "--antes-de",
        dest="antes_de",
        help=(
            "fecha ISO: usa el informe mas reciente ANTERIOR a esa fecha. "
            "Sirve para leer la calificacion al inicio de la ventana y poder "
            "medir la rebaja contra la actual"
        ),
    )
    args = parser.parse_args(argv)

    from dotenv import load_dotenv

    load_dotenv(config.RAIZ / ".env")
    user_agent = os.getenv("SEC_USER_AGENT")
    if not user_agent:
        print(
            "Falta SEC_USER_AGENT en .env; la SEC bloquea a los clientes no "
            "identificados.",
            file=sys.stderr,
        )
        return 2

    cliente = crear_cliente(user_agent)
    hallazgos = investigar(
        [t.upper() for t in args.tickers],
        cliente,
        formularios=tuple(args.formularios.split(",")),
        antes_de=args.antes_de,
    )
    imprimir(hallazgos)

    if args.csv:
        filas = escribir_csv(hallazgos, args.csv)
        print(f"\nBorrador escrito en {args.csv}: {filas} fila(s) por verificar.")

    fallos = sum(1 for h in hallazgos if h.error)
    sin_menciones = sum(1 for h in hallazgos if not h.error and not h.menciones)
    print(
        f"\n{len(hallazgos)} empresa(s): {fallos} con fallo, "
        f"{sin_menciones} sin menciones en el informe."
    )
    return 1 if fallos else 0


if __name__ == "__main__":
    sys.exit(main())
