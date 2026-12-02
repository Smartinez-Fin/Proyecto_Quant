"""Carga y validación de las entradas recopiladas a mano.

Las tres tablas de `datos_entrada/` son el único punto del proyecto sin
trazabilidad automática: las escribe una persona. Por eso este módulo valida
con dureza y **falla en lugar de avisar**: un universo mal formado o un rating
sin fuente contamina el reparto del grupo base y los estudios de evento, y el
error no se vería en ningún gráfico.

Dos comprobaciones no se apoyan en lo que diga el archivo, sino en el
regulador:

- **La identidad del ticker** (FR-027). Un ticker puede haber cambiado de
  dueño: `PARA` fue Paramount Global y hoy es otra empresa.
- **La exclusión de financieras**. Que alguien escriba "Tecnología" en la
  columna de sector no prueba nada; el código SIC que asigna la SEC sí.
"""

from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path
from typing import NamedTuple

import pandas as pd

from src import config
from src.errores import ConfiguracionInvalida
from src.sec import ClienteSEC

#: Códigos SIC de finanzas, seguros e inmobiliario. El modelo estructural
#: pierde sentido en esas empresas, porque su deuda es parte del negocio
#: operativo.
SIC_FINANCIERO = range(6000, 6800)

#: Escalón a partir del cual una calificación es de grado especulativo.
#: Con 1 = AAA y 10 = BBB−, el grado de inversión es `escalon <= 10`.
ESCALON_ESPECULATIVO = 11

COLUMNAS_UNIVERSO = (
    "ticker",
    "cik",
    "nombre",
    "sector",
    "grupo",
    "categoria_rating",
    "motivo",
)
COLUMNAS_RATINGS = (
    "ticker",
    "agencia",
    "calificacion",
    "escalon",
    "fecha",
    "tipo",
    "fuente_nivel",
    "fuente_url",
    "fecha_consulta",
)
COLUMNAS_EVENTOS = ("ticker", "fecha", "descripcion", "fuente_url", "fecha_consulta")

NO_ALFANUMERICO = re.compile(r"[^A-Z0-9]")

#: Escala de cada agencia. Moody's usa `Baa2`; S&P y Fitch usan `BBB`. Son
#: notaciones incompatibles, así que una calificación en la escala equivocada
#: delata un error de transcripción.
ESCALAS = {
    "Moody's": re.compile(
        r"^(Aaa|Aa[123]|A[123]|Baa[123]|Ba[123]|B[123]|Caa[123]|Ca|C)$"
    ),
    "S&P": re.compile(
        r"^(AAA|AA[+-]?|A[+-]?|BBB[+-]?|BB[+-]?|B[+-]?|CCC[+-]?|CC|C|D)$"
    ),
}
ESCALAS["Fitch"] = ESCALAS["S&P"]


class Entradas(NamedTuple):
    """Las tres tablas ya cargadas y validadas."""

    universo: pd.DataFrame
    ratings: pd.DataFrame
    eventos: pd.DataFrame


# --------------------------------------------------------------------------
# Carga
# --------------------------------------------------------------------------


def _leer(ruta: Path, columnas: tuple[str, ...], nombre: str) -> pd.DataFrame:
    """Lee un CSV de entrada comprobando sus columnas.

    Todo se lee como **texto**. Es imprescindible para `cik`: leído como
    entero, `0000320193` se convierte en `320193` y todas las llamadas a la
    API de la SEC fallan.
    """
    if not ruta.exists():
        raise ConfiguracionInvalida(f"no existe {nombre}: {ruta}")

    tabla = pd.read_csv(ruta, dtype=str, keep_default_na=False)
    faltan = [c for c in columnas if c not in tabla.columns]
    if faltan:
        raise ConfiguracionInvalida(
            f"a {nombre} le faltan las columnas {faltan}"
        )
    return tabla


def cargar_universo(ruta: Path | None = None) -> pd.DataFrame:
    """Carga `datos_entrada/universo.csv` sin validarlo todavía."""
    return _leer(
        ruta or config.RUTA_ENTRADA / "universo.csv",
        COLUMNAS_UNIVERSO,
        "universo.csv",
    )


def cargar_ratings(ruta: Path | None = None) -> pd.DataFrame:
    """Carga `datos_entrada/ratings.csv` sin validarlo todavía."""
    return _leer(
        ruta or config.RUTA_ENTRADA / "ratings.csv",
        COLUMNAS_RATINGS,
        "ratings.csv",
    )


def cargar_eventos(ruta: Path | None = None) -> pd.DataFrame:
    """Carga `datos_entrada/eventos_estres.csv` sin validarlo todavía."""
    return _leer(
        ruta or config.RUTA_ENTRADA / "eventos_estres.csv",
        COLUMNAS_EVENTOS,
        "eventos_estres.csv",
    )


# --------------------------------------------------------------------------
# Validación del universo
# --------------------------------------------------------------------------


def validar_universo(universo: pd.DataFrame) -> None:
    """Comprueba la composición del universo contra FR-021.

    Raises:
        ConfiguracionInvalida: ante cualquier incumplimiento, con el detalle
            de lo que sobra o falta. No se avisa y se continúa: un reparto mal
            hecho invalida la validación ordinal de la fase 3.
    """
    if len(universo) != config.TAMANO_UNIVERSO:
        raise ConfiguracionInvalida(
            f"el universo tiene {len(universo)} empresas y debe tener "
            f"{config.TAMANO_UNIVERSO}"
        )

    duplicados = universo["ticker"][universo["ticker"].duplicated()].tolist()
    if duplicados:
        raise ConfiguracionInvalida(f"tickers repetidos: {duplicados}")

    malos_cik = universo[
        ~universo["cik"].str.fullmatch(r"\d{10}", na=False)
    ]["ticker"].tolist()
    if malos_cik:
        raise ConfiguracionInvalida(
            f"estos CIK no tienen 10 digitos: {malos_cik}. Suele ser el CSV "
            "leido como numero, que se come los ceros de la izquierda"
        )

    grupos = set(universo["grupo"])
    if not grupos <= {"base", "estres"}:
        raise ConfiguracionInvalida(
            f"grupos desconocidos: {sorted(grupos - {'base', 'estres'})}"
        )

    estres = universo[universo["grupo"] == "estres"]
    if len(estres) != config.TAMANO_GRUPO_ESTRES:
        raise ConfiguracionInvalida(
            f"el grupo de estres tiene {len(estres)} empresas y debe tener "
            f"{config.TAMANO_GRUPO_ESTRES}"
        )
    sin_motivo = estres[estres["motivo"].str.strip() == ""]["ticker"].tolist()
    if sin_motivo:
        raise ConfiguracionInvalida(
            f"estas empresas de estres no explican su inclusion: {sin_motivo}. "
            "Un grupo sobremuestreado a proposito tiene que decir por que"
        )

    base = universo[universo["grupo"] == "base"]
    conteo = base["categoria_rating"].value_counts().to_dict()
    esperado = config.REPARTO_GRUPO_BASE
    if conteo != esperado:
        raise ConfiguracionInvalida(
            f"el reparto del grupo base es {conteo} y debe ser {esperado}"
        )


def validar_contra_regulador(universo: pd.DataFrame, cliente: ClienteSEC) -> None:
    """Comprueba identidad y sector contra el registro de la SEC.

    Hace dos cosas que ningún archivo puede garantizar por sí mismo:

    1. **Identidad del ticker** (FR-027). El ticker se usa para los precios y
       el CIK para los balances. Si el ticker cambió de dueño, se mezclarían
       los precios de una empresa con los balances de otra y el panel saldría
       completo y falso.
    2. **Exclusión de financieras**. Se usa el código SIC asignado por la SEC
       y no la columna de sector del archivo, que es texto libre.

    Raises:
        ConfiguracionInvalida: si un ticker resuelve a otra empresa, si el CIK
            del archivo no coincide con el del ticker, o si alguna empresa es
            financiera según el regulador.
    """
    problemas: list[str] = []

    for empresa in universo.itertuples():
        ticker = str(empresa.ticker)
        try:
            cik_real = cliente.resolver_cik(ticker)
        except Exception as e:  # noqa: BLE001
            problemas.append(f"{ticker}: no se pudo resolver ({e})")
            continue

        if cik_real != str(empresa.cik):
            problemas.append(
                f"{ticker}: el archivo dice CIK {empresa.cik} pero hoy el "
                f"ticker pertenece al CIK {cik_real}"
            )
            continue

        codigo, cuerpo = cliente.obtener(
            config.URL_PRESENTACIONES_SEC.format(cik=cik_real)
        )
        if codigo != 200:
            problemas.append(
                f"{ticker}: no se pudo leer su registro (codigo {codigo})"
            )
            continue
        datos = json.loads(cuerpo)

        if not _nombres_compatibles(str(empresa.nombre), str(datos.get("name", ""))):
            problemas.append(
                f"{ticker}: el archivo dice {empresa.nombre!r} y el regulador "
                f"dice {datos.get('name')!r}. Un ticker puede haber cambiado "
                "de dueno"
            )

        sic = datos.get("sic")
        if sic and str(sic).isdigit() and int(sic) in SIC_FINANCIERO:
            problemas.append(
                f"{ticker}: el regulador la clasifica como "
                f"{datos.get('sicDescription')!r} (SIC {sic}), que es del "
                "sector financiero y queda excluido"
            )

    if problemas:
        raise ConfiguracionInvalida(
            "el universo no cuadra con el registro del regulador:\n  - "
            + "\n  - ".join(problemas)
        )


def _nombres_compatibles(declarado: str, registrado: str) -> bool:
    """Compara dos nombres de empresa tolerando el formato.

    El regulador escribe `V F CORP` donde una persona escribiría
    `VF Corporation`. Se normaliza quitando todo lo que no sea alfanumérico y
    se exige que el más corto esté contenido en el más largo.

    Es una **comprobación de cordura, no una prueba de identidad**: detecta
    que `Paramount Global` no es `Parabolic Technologies`, que es el caso real
    que motivó FR-027, pero no sustituye a que una persona revise el universo.
    """
    a = NO_ALFANUMERICO.sub("", declarado.upper())
    b = NO_ALFANUMERICO.sub("", registrado.upper())
    if not a or not b:
        return False
    corto, largo = sorted((a, b), key=len)
    if len(corto) < 3:
        return False
    return corto in largo


# --------------------------------------------------------------------------
# Validación de ratings y eventos
# --------------------------------------------------------------------------


def _sin_fuente(tabla: pd.DataFrame) -> list[str]:
    """Filas sin URL o sin fecha de consulta."""
    faltan = tabla[
        (tabla["fuente_url"].str.strip() == "")
        | (tabla["fecha_consulta"].str.strip() == "")
    ]
    return [
        f"{fila.ticker} ({getattr(fila, 'fecha', '')})"
        for fila in faltan.itertuples()
    ]


def validar_ratings(ratings: pd.DataFrame, universo: pd.DataFrame) -> None:
    """Comprueba la tabla de calificaciones contra FR-020 y FR-022.

    Raises:
        ConfiguracionInvalida: si falta alguna empresa, si algún registro no
            cita su fuente, o si una empresa no distingue "sin cambios" de
            "no consultado".
    """
    if ratings.empty:
        raise ConfiguracionInvalida("la tabla de ratings esta vacia")

    sin_fuente = _sin_fuente(ratings)
    if sin_fuente:
        raise ConfiguracionInvalida(
            f"{len(sin_fuente)} registro(s) de rating sin fuente citable o "
            f"sin fecha de consulta: {sin_fuente[:10]}. Un dato sin fuente no "
            "entra en la tabla"
        )

    niveles = set(ratings["fuente_nivel"]) - {"agencia", "prensa", "regulador"}
    if niveles:
        raise ConfiguracionInvalida(
            f"niveles de fuente desconocidos: {sorted(niveles)}"
        )

    tipos = set(ratings["tipo"]) - {"vigente", "rebaja", "mejora", "sin_cambios"}
    if tipos:
        raise ConfiguracionInvalida(f"tipos desconocidos: {sorted(tipos)}")

    agencias = set(ratings["agencia"]) - set(ESCALAS)
    if agencias:
        raise ConfiguracionInvalida(
            f"agencias desconocidas: {sorted(agencias)}"
        )

    # Cada agencia tiene su notación: Moody's escribe `Baa2` donde S&P escribe
    # `BBB`. Una calificación en la escala equivocada delata un error de
    # transcripción, y sin esta comprobación pasa inadvertido: el escalón
    # numérico sale bien y la validación del criterio de estrés tampoco se
    # entera.
    descuadradas = [
        f"{fila.ticker}: {fila.agencia} no usa la notacion "
        f"{fila.calificacion!r}"
        for fila in ratings.itertuples()
        if not ESCALAS[fila.agencia].match(str(fila.calificacion).strip())
    ]
    if descuadradas:
        raise ConfiguracionInvalida(
            f"{len(descuadradas)} calificacion(es) en la escala de otra "
            f"agencia: {descuadradas[:10]}"
        )

    del_universo = set(universo["ticker"])
    intrusos = sorted(set(ratings["ticker"]) - del_universo)
    if intrusos:
        raise ConfiguracionInvalida(
            f"hay ratings de empresas que no estan en el universo: {intrusos}"
        )

    con_vigente = set(ratings[ratings["tipo"] == "vigente"]["ticker"])
    sin_vigente = sorted(del_universo - con_vigente)
    if sin_vigente:
        raise ConfiguracionInvalida(
            f"estas empresas no tienen calificacion vigente: {sin_vigente}"
        )

    # Una empresa sin cambios en la ventana tiene que decirlo de forma
    # explicita, para distinguir "no los tuvo" de "no se consulto" (FR-022).
    con_movimiento = set(
        ratings[ratings["tipo"].isin({"rebaja", "mejora", "sin_cambios"})]["ticker"]
    )
    mudas = sorted(del_universo - con_movimiento)
    if mudas:
        raise ConfiguracionInvalida(
            f"estas empresas no declaran si tuvieron cambios en la ventana: "
            f"{mudas}. Hace falta una fila 'sin_cambios' para distinguirlo de "
            "no haberlas consultado"
        )


def validar_criterio_estres(ratings: pd.DataFrame, universo: pd.DataFrame) -> None:
    """Comprueba que cada empresa de estrés cumple de verdad el criterio.

    No se confía en que la fila diga `tipo = rebaja`: **se calculan los
    escalones**. Una empresa entra en el grupo si, dentro de la ventana y para
    alguna agencia, cayó dos escalones o más, o cruzó desde grado de inversión
    a grado especulativo (FR-021).

    Raises:
        ConfiguracionInvalida: si alguna empresa del grupo no lo cumple.
    """
    estres = universo[universo["grupo"] == "estres"]["ticker"]
    tabla = ratings.copy()
    tabla["escalon_num"] = pd.to_numeric(tabla["escalon"], errors="coerce")

    incumplen: list[str] = []
    for ticker in estres:
        de_la_empresa = tabla[
            (tabla["ticker"] == ticker) & tabla["escalon_num"].notna()
        ]
        if de_la_empresa.empty:
            incumplen.append(f"{ticker}: sin escalones registrados")
            continue

        cumple = False
        for _, por_agencia in de_la_empresa.groupby("agencia"):
            ordenada = por_agencia.sort_values("fecha")
            escalones = ordenada["escalon_num"].tolist()
            caida = max(escalones) - min(escalones)
            cruce = (
                min(escalones) < ESCALON_ESPECULATIVO
                and max(escalones) >= ESCALON_ESPECULATIVO
            )
            if caida >= 2 or cruce:
                cumple = True
                break

        if not cumple:
            incumplen.append(
                f"{ticker}: ninguna agencia registra una caida de dos "
                "escalones ni un cruce a grado especulativo"
            )

    if incumplen:
        raise ConfiguracionInvalida(
            "el grupo de estres no cumple su criterio:\n  - "
            + "\n  - ".join(incumplen)
        )


def validar_eventos(eventos: pd.DataFrame, universo: pd.DataFrame) -> None:
    """Comprueba la tabla de eventos de estrés contra FR-019.

    Raises:
        ConfiguracionInvalida: si falta alguna fuente, si hay eventos de
            empresas ajenas al universo, o si alguna fecha cae fuera de la
            ventana.
    """
    if eventos.empty:
        return  # una tabla vacia es valida hasta que se complete la fase 5

    sin_fuente = _sin_fuente(eventos)
    if sin_fuente:
        raise ConfiguracionInvalida(
            f"{len(sin_fuente)} evento(s) sin fuente citable o sin fecha de "
            f"consulta: {sin_fuente[:10]}"
        )

    intrusos = sorted(set(eventos["ticker"]) - set(universo["ticker"]))
    if intrusos:
        raise ConfiguracionInvalida(
            f"hay eventos de empresas que no estan en el universo: {intrusos}"
        )

    fuera: list[str] = []
    for fila in eventos.itertuples():
        try:
            cuando = date.fromisoformat(str(fila.fecha).strip())
        except ValueError:
            fuera.append(f"{fila.ticker}: fecha ilegible {fila.fecha!r}")
            continue
        if not config.VENTANA_INICIO <= cuando <= config.VENTANA_FIN:
            fuera.append(f"{fila.ticker}: {cuando} esta fuera de la ventana")
    if fuera:
        raise ConfiguracionInvalida("eventos con fechas invalidas: " + "; ".join(fuera))


# --------------------------------------------------------------------------
# Entrada única
# --------------------------------------------------------------------------


def cargar_y_validar(
    cliente: ClienteSEC | None = None, carpeta: Path | None = None
) -> Entradas:
    """Carga las tres tablas y las valida por completo.

    Args:
        cliente: si se indica, se ejecutan además las comprobaciones contra el
            registro del regulador (FR-027). Requiere red, así que se omite en
            las pruebas y en las ejecuciones sin conexión.
        carpeta: de dónde leer. Por defecto `datos_entrada/`.

    Raises:
        ConfiguracionInvalida: ante el primer incumplimiento.
    """
    base = carpeta or config.RUTA_ENTRADA
    universo = cargar_universo(base / "universo.csv")
    ratings = cargar_ratings(base / "ratings.csv")
    eventos = cargar_eventos(base / "eventos_estres.csv")

    validar_universo(universo)
    validar_ratings(ratings, universo)
    validar_criterio_estres(ratings, universo)
    validar_eventos(eventos, universo)
    if cliente is not None:
        validar_contra_regulador(universo, cliente)

    return Entradas(universo=universo, ratings=ratings, eventos=eventos)
