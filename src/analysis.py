"""Fase 3: el modelo frente a las agencias de calificación.

Responde a la pregunta central del proyecto —si el mercado accionario anticipa
el deterioro crediticio antes que las agencias— con tres análisis que se
sostienen por separado:

1. **Ordenamiento.** ¿Las empresas peor calificadas están más cerca del
   default? Es la validación básica: si el modelo no ordena, lo demás sobra.
2. **Grupos.** ¿La distancia al default del grupo de estrés se deterioró más
   que la del grupo base a lo largo de la ventana?
3. **Anticipación.** Para cada rebaja fechada, ¿cuándo se deterioró la señal
   del modelo por primera vez, y con cuánta antelación respecto de la agencia?

**La medida de referencia es `DD_r`**, la que sustituye la deriva estimada por
la tasa libre de riesgo. Usar `DD` para comparar empresas metería dentro de la
comparación el rendimiento bursátil de cada una, que es justamente lo que no se
quiere medir (FR-017). `DD` se reporta al lado para que la diferencia se vea.

**Lo que este módulo NO hace**: afirmar causalidad. Que la distancia al default
caiga antes de una rebaja es compatible con que el mercado anticipe y también
con que ambos reaccionen a la misma noticia. El resultado se presenta como lo
que es, una medida de antelación, y las limitaciones quedan en el README.
"""

from __future__ import annotations

import argparse
import sys
from datetime import date, timedelta
from pathlib import Path
from typing import NamedTuple, Sequence

import numpy as np
import pandas as pd

from src import config
from src.entradas import cargar_y_validar
from src.errores import ConfiguracionInvalida
from src.escritura import escribir_atomico

# --------------------------------------------------------------------------
# Parámetros del análisis
# --------------------------------------------------------------------------

#: Días de cotización de la ventana de referencia con la que se compara el
#: deterioro. Son los dos años anteriores al evento, descartando el último: el
#: año inmediatamente previo es justamente el que se quiere juzgar, así que
#: incluirlo en la referencia contaminaría la comparación.
VENTANA_REFERENCIA = (504, 252)

#: Desviaciones típicas por debajo de la mediana de referencia que marcan el
#: deterioro. Una sola: el objetivo es detectar pronto, y la persistencia es la
#: que descarta el ruido.
UMBRAL_DESVIACIONES = 1.0

#: Días de cotización que la señal debe mantenerse por debajo del umbral para
#: contar. Sin esta condición, cualquier susto de un día se leería como
#: anticipación.
DIAS_DE_PERSISTENCIA = 20

#: Días de cotización que se miran antes del evento para buscar la señal.
VENTANA_BUSQUEDA = 252

#: Umbral de grado especulativo en la escala de escalones de `ratings.csv`.
ESCALON_ESPECULATIVO = 11

ARCHIVO_ORDENAMIENTO = "ordenamiento_ratings.csv"
ARCHIVO_EVENTOS = "estudios_evento.csv"
ARCHIVO_GRUPOS = "comparacion_grupos.csv"


class ResultadoAnalisis(NamedTuple):
    """Las tres tablas del análisis y sus conclusiones numéricas."""

    ordenamiento: pd.DataFrame
    eventos: pd.DataFrame
    grupos: pd.DataFrame
    correlaciones: dict[str, float]


# --------------------------------------------------------------------------
# Entradas
# --------------------------------------------------------------------------


def cargar_serie(ruta: Path | None = None) -> pd.DataFrame:
    """Lee la serie diaria de la fase 2 y comprueba que sirve.

    Raises:
        ConfiguracionInvalida: si falta el archivo o alguna columna.
    """
    ruta = ruta or config.RUTA_PROCESADO / config.ARCHIVO_DD_DIARIO
    if not Path(ruta).exists():
        raise ConfiguracionInvalida(
            f"no existe la serie {ruta}; se genera con 'python -m src.merton'"
        )
    serie = pd.read_parquet(ruta)
    faltan = [
        c for c in ("fecha", "ticker", "DD", "DD_r", "PD", "PD_r", "E", "D")
        if c not in serie.columns
    ]
    if faltan:
        raise ConfiguracionInvalida(f"a la serie le faltan las columnas {faltan}")
    if serie.empty:
        raise ConfiguracionInvalida("la serie diaria esta vacia")
    serie = serie.copy()
    serie["fecha"] = pd.to_datetime(serie["fecha"])
    return serie.sort_values(["ticker", "fecha"], ignore_index=True)


def escalon_vigente(ratings: pd.DataFrame) -> pd.DataFrame:
    """Escalón de calificación vigente de cada empresa.

    Cuando hay dos agencias se promedia, porque discrepan en un escalón con
    frecuencia y quedarse con una sería una elección arbitraria que además
    cambiaría el ordenamiento.
    """
    vigentes = ratings[ratings["tipo"] == "vigente"].copy()
    if vigentes.empty:
        raise ConfiguracionInvalida("no hay calificaciones vigentes en ratings.csv")

    # `entradas` lee las tablas manuales como texto, para no perder los ceros a
    # la izquierda de los CIK. El escalon es lo unico que aqui se usa como
    # numero, asi que se convierte en este punto y no en el lector.
    vigentes["escalon"] = pd.to_numeric(vigentes["escalon"], errors="coerce")
    if vigentes["escalon"].isna().any():
        raise ConfiguracionInvalida(
            "hay calificaciones vigentes con un escalon no numerico"
        )

    agrupado = vigentes.groupby("ticker").agg(
        escalon=("escalon", "mean"),
        agencias=("agencia", lambda s: "/".join(sorted(set(s)))),
        calificaciones=("calificacion", lambda s: "/".join(sorted(set(s)))),
    )
    return agrupado.reset_index()


# --------------------------------------------------------------------------
# 1. Ordenamiento frente a la calificación
# --------------------------------------------------------------------------


def ordenar_por_rating(
    serie: pd.DataFrame, universo: pd.DataFrame, ratings: pd.DataFrame
) -> tuple[pd.DataFrame, dict[str, float]]:
    """Compara la distancia al default de cada empresa con su calificación.

    Es la validación básica del modelo. Si las empresas peor calificadas no
    salen más cerca del default, no hay nada más que analizar.

    Returns:
        La tabla por empresa y un diccionario de correlaciones. Se usa la
        **correlación de Spearman** y no la de Pearson porque la escala de
        calificaciones es ordinal: la distancia entre AA y AA- no es la misma
        que entre BB y BB-, y tratarla como métrica sería un error de tipo.
    """
    resumen = (
        serie.groupby("ticker")
        .agg(
            dias=("fecha", "size"),
            DD_mediana=("DD", "median"),
            DD_r_mediana=("DD_r", "median"),
            PD_r_mediana=("PD_r", "median"),
            DD_r_minima=("DD_r", "min"),
        )
        .reset_index()
    )

    apalancamiento = (
        serie.assign(apal=serie["D"] / serie["E"])
        .groupby("ticker")["apal"]
        .median()
        .rename("apalancamiento_mediano")
        .reset_index()
    )

    tabla = (
        universo[["ticker", "grupo", "categoria_rating"]]
        .merge(escalon_vigente(ratings), on="ticker", how="left")
        .merge(resumen, on="ticker", how="left")
        .merge(apalancamiento, on="ticker", how="left")
    )
    tabla["grado"] = np.where(
        tabla["escalon"] >= ESCALON_ESPECULATIVO, "especulativo", "inversion"
    )
    tabla = tabla.sort_values("escalon", ignore_index=True)

    con_datos = tabla.dropna(subset=["escalon", "DD_r_mediana"])
    correlaciones = {
        "spearman_DD_r_vs_escalon": _spearman(
            con_datos["DD_r_mediana"], con_datos["escalon"]
        ),
        "spearman_DD_vs_escalon": _spearman(
            con_datos["DD_mediana"], con_datos["escalon"]
        ),
        "spearman_DD_r_vs_apalancamiento": _spearman(
            con_datos["DD_r_mediana"], con_datos["apalancamiento_mediano"]
        ),
        "empresas": float(len(con_datos)),
    }

    inversion = con_datos[con_datos["grado"] == "inversion"]["DD_r_mediana"]
    especulativo = con_datos[con_datos["grado"] == "especulativo"]["DD_r_mediana"]
    if len(inversion) and len(especulativo):
        correlaciones["DD_r_mediana_grado_inversion"] = float(inversion.median())
        correlaciones["DD_r_mediana_grado_especulativo"] = float(
            especulativo.median()
        )
        correlaciones["separacion_entre_grados"] = float(
            inversion.median() - especulativo.median()
        )
        correlaciones["solapamiento"] = float(
            (especulativo.max() > inversion.min()) if len(especulativo) else np.nan
        )

    return tabla, correlaciones


def _spearman(a: pd.Series, b: pd.Series) -> float:
    """Correlación de rangos, sin traerse scipy.stats a este módulo."""
    if len(a) < 3:
        return float("nan")
    return float(a.rank().corr(b.rank()))


# --------------------------------------------------------------------------
# 2. Grupos: estrés frente a base
# --------------------------------------------------------------------------


def comparar_grupos(serie: pd.DataFrame, universo: pd.DataFrame) -> pd.DataFrame:
    """Trayectoria de la distancia al default de cada grupo, trimestre a trimestre.

    El grupo de estrés se eligió por haber sufrido rebajas de dos escalones o
    más; si el modelo capta algo, su distancia al default debería separarse de
    la del grupo base a lo largo de la ventana.

    La mediana, y no la media, porque con seis empresas una sola con una caída
    enorme arrastraría el promedio y haría parecer general lo que es individual.
    """
    con_grupo = serie.merge(universo[["ticker", "grupo"]], on="ticker", how="left")
    con_grupo["trimestre"] = con_grupo["fecha"].dt.to_period("Q").astype(str)

    tabla = (
        con_grupo.groupby(["trimestre", "grupo"])
        .agg(
            DD_r_mediana=("DD_r", "median"),
            PD_r_mediana=("PD_r", "median"),
            empresas=("ticker", "nunique"),
            dias=("fecha", "size"),
        )
        .reset_index()
        .sort_values(["trimestre", "grupo"], ignore_index=True)
    )
    return tabla


# --------------------------------------------------------------------------
# 3. Anticipación
# --------------------------------------------------------------------------


def detectar_deterioro(
    serie_empresa: pd.DataFrame,
    fecha_evento: pd.Timestamp,
    desviaciones: float = UMBRAL_DESVIACIONES,
    persistencia: int = DIAS_DE_PERSISTENCIA,
) -> dict:
    """Primer día en que la señal del modelo se deteriora antes de un evento.

    El criterio tiene tres partes, y las tres hacen falta:

    1. **Una referencia que no incluya lo que se quiere juzgar.** La mediana y
       la desviación se calculan sobre los años −2 a −1 respecto del evento, no
       sobre el año inmediatamente anterior, que es el que se está evaluando.
    2. **Un umbral en desviaciones típicas de la propia empresa**, y no un valor
       absoluto: una distancia al default de 3 es alarmante en Walmart y normal
       en una aerolínea.
    3. **Persistencia.** La señal debe mantenerse por debajo del umbral durante
       `persistencia` días de cotización. Sin esto, cualquier susto de un día se
       leería como anticipación, y con mil días por empresa alguno habría
       siempre.

    Returns:
        Un diccionario con la referencia, el umbral, la fecha de la señal y los
        días de anticipación, o con `senal_fecha = None` si no hubo deterioro
        persistente antes del evento.
    """
    datos = serie_empresa.sort_values("fecha", ignore_index=True)
    anteriores = datos[datos["fecha"] < fecha_evento]
    if len(anteriores) < VENTANA_REFERENCIA[0]:
        return {
            "senal_fecha": None,
            "motivo": (
                f"solo hay {len(anteriores)} dias antes del evento; la referencia "
                f"necesita {VENTANA_REFERENCIA[0]}"
            ),
        }

    referencia = anteriores.iloc[-VENTANA_REFERENCIA[0] : -VENTANA_REFERENCIA[1]]
    mediana = float(referencia["DD_r"].median())
    desviacion = float(referencia["DD_r"].std(ddof=1))
    if not np.isfinite(desviacion) or desviacion <= 0:
        return {"senal_fecha": None, "motivo": "la referencia no tiene variacion"}

    umbral = mediana - desviaciones * desviacion
    busqueda = anteriores.iloc[-VENTANA_BUSQUEDA:].reset_index(drop=True)
    por_debajo = (busqueda["DD_r"] < umbral).to_numpy()

    senal = None
    posicion = None
    for i in range(len(por_debajo) - persistencia + 1):
        if por_debajo[i : i + persistencia].all():
            senal, posicion = busqueda["fecha"].iloc[i], i
            break

    resultado = {
        "referencia_mediana": mediana,
        "referencia_desviacion": desviacion,
        "umbral": umbral,
        "DD_r_en_el_evento": float(anteriores["DD_r"].iloc[-1]),
        "DD_r_un_anio_antes": float(anteriores["DD_r"].iloc[-VENTANA_BUSQUEDA]),
        "senal_fecha": senal,
        "motivo": "" if senal is not None else "sin deterioro persistente",
    }
    if senal is not None:
        resultado["dias_de_anticipacion"] = int((fecha_evento - senal).days)
        # Si la senal aparece en el primer dia de la ventana de busqueda, el
        # deterioro ya venia de antes y la ventana lo esta recortando. La
        # antelacion no es ese numero: es ESE NUMERO O MAS.
        resultado["senal_en_el_borde"] = bool(posicion == 0)
    else:
        resultado["senal_en_el_borde"] = False
    return resultado


def estudiar_eventos(serie: pd.DataFrame, eventos: pd.DataFrame) -> pd.DataFrame:
    """Aplica el estudio de evento a cada rebaja fechada.

    Las fechas de los eventos se tomaron del **primer día** del periodo que cita
    cada informe anual —"agosto de 2025", "el tercer trimestre de 2025"—, que es
    la elección conservadora: la rebaja real ocurrió en esa fecha o después, así
    que la antelación medida es un **mínimo** y nunca está inflada.
    """
    if eventos.empty:
        return pd.DataFrame(
            columns=[
                "ticker",
                "fecha_evento",
                "descripcion",
                "referencia_mediana",
                "umbral",
                "DD_r_un_anio_antes",
                "DD_r_en_el_evento",
                "caida_relativa",
                "senal_fecha",
                "dias_de_anticipacion",
                "senal_en_el_borde",
                "motivo",
            ]
        )

    filas = []
    for evento in eventos.itertuples():
        fecha = pd.Timestamp(evento.fecha)
        de_la_empresa = serie[serie["ticker"] == evento.ticker]
        if de_la_empresa.empty:
            filas.append(
                {
                    "ticker": evento.ticker,
                    "fecha_evento": fecha,
                    "descripcion": evento.descripcion,
                    "motivo": "la empresa no esta en la serie",
                }
            )
            continue

        deteccion = detectar_deterioro(de_la_empresa, fecha)
        fila = {
            "ticker": evento.ticker,
            "fecha_evento": fecha,
            "descripcion": evento.descripcion,
            **deteccion,
        }
        if "DD_r_un_anio_antes" in deteccion and deteccion["DD_r_un_anio_antes"]:
            fila["caida_relativa"] = (
                deteccion["DD_r_en_el_evento"] / deteccion["DD_r_un_anio_antes"] - 1
            )
        filas.append(fila)

    return pd.DataFrame(filas).sort_values(
        ["ticker", "fecha_evento"], ignore_index=True
    )


# --------------------------------------------------------------------------
# Informe
# --------------------------------------------------------------------------


def informe(resultado: ResultadoAnalisis) -> str:
    """Resumen legible de los tres análisis, para imprimirlo al terminar."""
    c = resultado.correlaciones
    lineas = [
        "=" * 70,
        "FASE 3 - EL MODELO FRENTE A LAS AGENCIAS",
        "=" * 70,
        "",
        "1. ORDENAMIENTO",
        f"   Empresas analizadas: {int(c.get('empresas', 0))}",
        f"   Spearman DD_r vs escalon de rating : "
        f"{c.get('spearman_DD_r_vs_escalon', float('nan')):+.3f}",
        f"   Spearman DD   vs escalon de rating : "
        f"{c.get('spearman_DD_vs_escalon', float('nan')):+.3f}",
        f"   Spearman DD_r vs apalancamiento    : "
        f"{c.get('spearman_DD_r_vs_apalancamiento', float('nan')):+.3f}",
        "",
        "   Un valor negativo es el esperado: a peor calificacion (escalon mas",
        "   alto) corresponde una distancia al default menor.",
    ]

    if "separacion_entre_grados" in c:
        lineas += [
            "",
            f"   DD_r mediana en grado de inversion    : "
            f"{c['DD_r_mediana_grado_inversion']:.2f}",
            f"   DD_r mediana en grado especulativo    : "
            f"{c['DD_r_mediana_grado_especulativo']:.2f}",
            f"   Separacion                            : "
            f"{c['separacion_entre_grados']:.2f}",
        ]

    lineas += ["", "2. GRUPOS", ""]
    grupos = resultado.grupos
    if not grupos.empty:
        pivote = grupos.pivot(
            index="trimestre", columns="grupo", values="DD_r_mediana"
        )
        for grupo in pivote.columns:
            serie_grupo = pivote[grupo].dropna()
            if serie_grupo.empty:
                continue
            lineas.append(
                f"   {grupo:8s} DD_r mediana: {serie_grupo.iloc[0]:.2f} al "
                f"principio -> {serie_grupo.iloc[-1]:.2f} al final "
                f"({serie_grupo.iloc[-1] / serie_grupo.iloc[0] - 1:+.1%})"
            )

    lineas += ["", "3. ANTICIPACION", ""]
    eventos = resultado.eventos
    if eventos.empty:
        lineas.append("   No hay eventos de estres fechados que analizar.")
    else:
        con_senal = eventos[eventos["senal_fecha"].notna()]
        lineas.append(
            f"   Eventos analizados: {len(eventos)}. Con deterioro detectado "
            f"antes de la rebaja: {len(con_senal)}."
        )
        lineas.append("")
        for e in eventos.itertuples():
            fecha = pd.Timestamp(e.fecha_evento).date()
            if pd.isna(e.senal_fecha):
                lineas.append(
                    f"   {e.ticker} {fecha}: sin senal previa "
                    f"({getattr(e, 'motivo', '')})"
                )
                continue
            senal = pd.Timestamp(e.senal_fecha).date()
            borde = " o mas (recortado por la ventana)" if e.senal_en_el_borde else ""
            lineas.append(
                f"   {e.ticker} {fecha}: senal el {senal}, "
                f"{int(e.dias_de_anticipacion)} dias antes{borde} "
                f"(DD_r {e.DD_r_un_anio_antes:.2f} -> {e.DD_r_en_el_evento:.2f})"
            )
        if not con_senal.empty:
            lineas += [
                "",
                f"   Antelacion mediana: "
                f"{con_senal['dias_de_anticipacion'].median():.0f} dias.",
                "",
                "   Las fechas de los eventos son el PRIMER dia del periodo que",
                "   cita cada 10-K, asi que la antelacion medida es un minimo.",
                "   Los casos marcados 'o mas' tenian la senal ya activa al",
                "   principio de la ventana de busqueda: su deterioro empezo",
                "   antes y la ventana lo recorta.",
                "",
                "   CUIDADO al leer la mediana. Con cuatro eventos el resultado es",
                "   indicativo y no concluyente, y dos de ellos son de la misma",
                "   empresa: un unico episodio de deterioro que produjo dos",
                "   rebajas sucesivas, asi que sus dos antelaciones no son",
                "   observaciones independientes.",
            ]

    lineas += [
        "",
        "-" * 70,
        "La PD es una medida ORDINAL de riesgo, no una probabilidad calibrada.",
        "Que la senal caiga antes de una rebaja NO demuestra causalidad: es",
        "compatible con que el mercado anticipe y con que ambos reaccionen a la",
        "misma noticia.",
    ]
    return "\n".join(lineas)


# --------------------------------------------------------------------------
# Orquestación
# --------------------------------------------------------------------------


def ejecutar(
    serie: Path | None = None, escribir: bool = True
) -> ResultadoAnalisis:
    """Ejecuta los tres análisis y, si se pide, escribe sus tablas."""
    datos = cargar_serie(serie)
    universo, ratings, eventos = cargar_y_validar()

    ordenamiento, correlaciones = ordenar_por_rating(datos, universo, ratings)
    grupos = comparar_grupos(datos, universo)
    estudios = estudiar_eventos(datos, eventos)

    if escribir:
        escribir_atomico(ordenamiento, config.RUTA_PROCESADO / ARCHIVO_ORDENAMIENTO)
        escribir_atomico(grupos, config.RUTA_PROCESADO / ARCHIVO_GRUPOS)
        escribir_atomico(estudios, config.RUTA_PROCESADO / ARCHIVO_EVENTOS)

    return ResultadoAnalisis(ordenamiento, estudios, grupos, correlaciones)


def main(argv: Sequence[str] | None = None) -> int:
    """Punto de entrada de `python -m src.analysis`."""
    parser = argparse.ArgumentParser(
        description="Compara el modelo con las calificaciones (fase 3)."
    )
    parser.add_argument("--serie", type=Path, help="ruta alternativa a la serie")
    args = parser.parse_args(argv)

    try:
        resultado = ejecutar(serie=args.serie)
    except ConfiguracionInvalida as e:
        print(f"FALLO: {e}", file=sys.stderr)
        return 2

    print(informe(resultado))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
