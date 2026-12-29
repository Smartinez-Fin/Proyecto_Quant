"""Modelo Merton/KMV: serie diaria de distancia al default y su diagnóstico.

Módulo público de la fase 2. No contiene matemática: lee el panel, recorre
empresa por día, delega en `formulas`, `volatilidad` e `iteracion`, y ensambla
las tres salidas.

**Referencia temporal**: cada fila publicada está fechada en el último día de su
ventana de estimación, y toda la información que la produce es anterior o igual
a esa fecha. La frontera la impone `volatilidad.indices_ventana`; aquí solo se
arrastran las columnas de auditoría que permiten comprobarlo sobre el resultado
final (FR-021).

**Nada se inventa.** Un día que no converge, o cuya ventana está incompleta, o
cuya volatilidad es degenerada, **no genera fila**: queda registrado en el
diagnóstico con su motivo (FR-010, FR-012, FR-014, FR-015).
"""

from __future__ import annotations

import argparse
import sys
import time
from datetime import date
from pathlib import Path
from typing import NamedTuple, Sequence

import numpy as np
import pandas as pd

from src import config, formulas, iteracion, volatilidad
from src.errores import ConfiguracionInvalida
from src.escritura import escribir_atomico

# --------------------------------------------------------------------------
# Esquemas
# --------------------------------------------------------------------------

#: Columnas de `dd_diario.parquet`, en el orden del contrato.
COLUMNAS_DD: tuple[str, ...] = (
    "fecha",
    "ticker",
    "V",
    "sigma_E",
    "sigma_V",
    "mu",
    "DD",
    "PD",
    "DD_r",
    "PD_r",
    "E",
    "D",
    "r_anual",
    "iteraciones",
    "variacion_final",
    "residuo_maximo",
    "dias_ventana",
    "retornos_multidia",
    "antiguedad_deuda",
    "filed_deuda",
    "filed_acciones",
)

#: Columnas del nivel 1 del diagnóstico, `descartes_merton.csv`.
COLUMNAS_DESCARTE: tuple[str, ...] = (
    "ticker",
    "fecha",
    "motivo",
    "iteraciones",
    "variacion_final",
    "detalle",
)

#: Columnas del nivel 2 del diagnóstico, `diagnostico_merton.csv`.
COLUMNAS_RESUMEN: tuple[str, ...] = (
    "ticker",
    "dias_estudio",
    "dias_publicados",
    "dias_descartados",
    "dias_no_convergidos",
    "fraccion_no_convergida",
    "dias_deuda_obsoleta",
    "apta",
    "motivo_no_apta",
    "primera_fecha_ventana_completa",
    "calentamiento_con_reorganizacion",
    "reorganizaciones_en_ventana",
    "sigma_V_mediana",
    "mu_mediana",
    "DD_mediana",
    "DD_r_mediana",
    "iteraciones_medianas",
    "iteraciones_maximas",
)

#: Catálogo cerrado de motivos de descarte. Cualquier otro valor en la salida
#: es un error de implementación, y hay una prueba que lo comprueba.
MOTIVO_VENTANA_INCOMPLETA = "ventana_incompleta"
MOTIVO_SIGMA_E_NULA = "volatilidad_patrimonio_nula"
MOTIVO_SIGMA_V_NULA = iteracion.MOTIVO_VOLATILIDAD_NULA
MOTIVO_PUNTO_DEFAULT_CERO = "punto_default_cero"
MOTIVO_NO_CONVERGIO = iteracion.MOTIVO_NO_CONVERGIO
MOTIVO_DATO_AUSENTE = "dato_ausente"

MOTIVOS: frozenset[str] = frozenset(
    {
        MOTIVO_VENTANA_INCOMPLETA,
        MOTIVO_SIGMA_E_NULA,
        MOTIVO_SIGMA_V_NULA,
        MOTIVO_PUNTO_DEFAULT_CERO,
        MOTIVO_NO_CONVERGIO,
        MOTIVO_DATO_AUSENTE,
    }
)

#: Columnas que el panel debe traer para poder estimar.
COLUMNAS_PANEL_REQUERIDAS: tuple[str, ...] = (
    "fecha",
    "ticker",
    "E",
    "D",
    "r_anual",
    "cierre_ajustado",
    "filed_deuda",
    "end_deuda",
    "filed_acciones",
    "en_ventana_estudio",
)

#: Esquema de `datos_entrada/reorganizaciones.csv` (FR-027).
COLUMNAS_REORGANIZACIONES: tuple[str, ...] = (
    "ticker",
    "fecha",
    "tipo",
    "descripcion",
    "fuente_nivel",
    "fuente_url",
    "fecha_consulta",
)

TIPOS_REORGANIZACION = frozenset(
    {"escision", "fusion", "adquisicion_mayor", "venta_division"}
)


class ResultadoMerton(NamedTuple):
    """Lo que devuelve una ejecución completa."""

    estimaciones: pd.DataFrame
    descartes: pd.DataFrame
    resumen: pd.DataFrame
    segundos: float


# --------------------------------------------------------------------------
# Entradas
# --------------------------------------------------------------------------


def cargar_panel(ruta: Path | None = None) -> pd.DataFrame:
    """Lee el panel diario extendido y valida su esquema y sus invariantes.

    Falla de forma ruidosa en lugar de producir una serie silenciosamente
    incompleta: un panel dudoso da una distancia al default que parece tan
    válida como cualquier otra (principio IV).

    Raises:
        ConfiguracionInvalida: si falta el archivo o alguna columna, si alguna
            fila usa información publicada después de su fecha, si hay
            duplicados de `(fecha, ticker)`, o si el primer día del estudio de
            algún ticker no dispone de la ventana completa.
    """
    ruta = ruta or config.RUTA_PROCESADO / "panel_diario.parquet"
    if not Path(ruta).exists():
        raise ConfiguracionInvalida(
            f"no existe el panel {ruta}; se genera con 'python -m src.data'"
        )

    panel = pd.read_parquet(ruta)

    faltan = [c for c in COLUMNAS_PANEL_REQUERIDAS if c not in panel.columns]
    if faltan:
        raise ConfiguracionInvalida(
            f"al panel le faltan las columnas {faltan}. Si viene de una version "
            "anterior a la extension, hay que volver a generarlo"
        )

    if panel.empty:
        raise ConfiguracionInvalida("el panel esta vacio")

    duplicados = int(panel.duplicated(subset=["fecha", "ticker"]).sum())
    if duplicados:
        raise ConfiguracionInvalida(
            f"el panel tiene {duplicados} fila(s) duplicadas de (fecha, ticker)"
        )

    fuga = panel[
        (panel["filed_deuda"] > panel["fecha"])
        | (panel["filed_acciones"] > panel["fecha"])
    ]
    if not fuga.empty:
        primera = fuga.iloc[0]
        raise ConfiguracionInvalida(
            f"el panel tiene {len(fuga)} fila(s) con fuga temporal; la primera "
            f"es {primera['ticker']} el {primera['fecha']}"
        )

    estudio = panel[panel["en_ventana_estudio"].astype(bool)]
    if estudio.empty:
        raise ConfiguracionInvalida(
            "ninguna fila del panel pertenece a la ventana del estudio"
        )

    _validar_calentamiento(panel)
    return panel.sort_values(["ticker", "fecha"], ignore_index=True)


def _validar_calentamiento(panel: pd.DataFrame) -> None:
    """Comprueba que cada ticker tiene calentamiento suficiente.

    Sin él, el primer año del estudio quedaría sin estimación y la serie
    empezaría en silencio un año tarde (FR-025).
    """
    cortos = []
    for ticker, bloque in panel.groupby("ticker", sort=True):
        del_estudio = bloque[bloque["en_ventana_estudio"].astype(bool)]
        if del_estudio.empty:
            continue
        previos = int((bloque["fecha"] < del_estudio["fecha"].min()).sum())
        if previos < config.VENTANA_VOLATILIDAD:
            cortos.append(f"{ticker} ({previos})")

    if cortos:
        raise ConfiguracionInvalida(
            f"estas empresas no tienen los {config.VENTANA_VOLATILIDAD} dias de "
            f"calentamiento que exige la ventana de volatilidad: "
            f"{', '.join(cortos)}. El panel debe generarse desde "
            f"VENTANA_INICIO_CALCULO"
        )


def cargar_reorganizaciones(ruta: Path | None = None) -> pd.DataFrame:
    """Lee las reorganizaciones societarias declaradas (FR-026, FR-027).

    Un archivo ausente devuelve una tabla vacía con el esquema correcto: no
    haber declarado ninguna es un estado válido, pero el diagnóstico deja
    constancia de ello para que no se confunda con "ninguna empresa tuvo".
    """
    ruta = ruta or config.RUTA_ENTRADA / config.ARCHIVO_REORGANIZACIONES
    if not Path(ruta).exists():
        return pd.DataFrame(columns=list(COLUMNAS_REORGANIZACIONES))

    tabla = pd.read_csv(ruta)
    faltan = [c for c in COLUMNAS_REORGANIZACIONES if c not in tabla.columns]
    if faltan:
        raise ConfiguracionInvalida(
            f"a {ruta.name} le faltan las columnas {faltan}"
        )
    if tabla.empty:
        return tabla

    urls = tabla["fuente_url"].astype("string").fillna("").str.strip()
    sin_fuente = tabla[urls == ""]
    if not sin_fuente.empty:
        raise ConfiguracionInvalida(
            f"{len(sin_fuente)} reorganizacion(es) sin fuente citada; el "
            "principio III la exige para toda entrada manual"
        )

    tipos = set(tabla["tipo"]) - TIPOS_REORGANIZACION
    if tipos:
        raise ConfiguracionInvalida(
            f"tipos de reorganizacion desconocidos: {sorted(tipos)}"
        )

    tabla = tabla.copy()
    tabla["fecha"] = pd.to_datetime(tabla["fecha"]).dt.date
    return tabla


# --------------------------------------------------------------------------
# Estimación
# --------------------------------------------------------------------------


def _descarte(
    ticker: str,
    fecha: date,
    motivo: str,
    detalle: str = "",
    iteraciones: int = 0,
    variacion: float = float("nan"),
) -> dict:
    """Registro de un día que no produce fila."""
    return {
        "ticker": ticker,
        "fecha": fecha,
        "motivo": motivo,
        "iteraciones": iteraciones,
        "variacion_final": variacion,
        "detalle": detalle,
    }


def estimar_empresa(
    panel_ticker: pd.DataFrame,
    ticker: str,
    calendario: Sequence[date] | None = None,
    ventana: int = config.VENTANA_VOLATILIDAD,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Serie diaria de distancia al default de una empresa y sus descartes.

    Referencia temporal: cada fila de salida está fechada en el último día de su
    ventana de estimación, y toda la información usada es anterior o igual a esa
    fecha.

    Solo se estiman los días con `en_ventana_estudio` verdadero; el resto del
    panel es calentamiento de la ventana de volatilidad y no se publica.

    Args:
        panel_ticker: filas del panel de una sola empresa.
        ticker: identificador, para los registros.
        calendario: calendario de mercado de referencia, para detectar huecos
            (FR-018). Sin él se supone que la serie no los tiene.
        ventana: número de log-retornos de la ventana de estimación.

    Returns:
        La pareja `(estimaciones, descartes)`.
    """
    datos = panel_ticker.sort_values("fecha", ignore_index=True)
    fechas = [pd.Timestamp(f).date() for f in datos["fecha"]]
    volatilidad.validar_orden_estricto(fechas, ticker)

    # Array de objetos para que `indices_ventana` no reconstruya la lista en
    # cada uno de los ~1.250 días de cada empresa.
    fechas_np = np.empty(len(fechas), dtype=object)
    fechas_np[:] = fechas

    precio = datos["cierre_ajustado"].to_numpy(dtype=float)
    patrimonio = datos["E"].to_numpy(dtype=float)
    punto = datos["D"].to_numpy(dtype=float)
    tasa = datos["r_anual"].to_numpy(dtype=float)
    en_estudio = datos["en_ventana_estudio"].to_numpy(dtype=bool)
    fin_deuda = [pd.Timestamp(f).date() for f in datos["end_deuda"]]

    filas: list[dict] = []
    descartes: list[dict] = []

    for i, fecha in enumerate(fechas):
        if not en_estudio[i]:
            continue

        rebanada = volatilidad.indices_ventana(fechas_np, fecha, ventana)
        if rebanada is None:
            descartes.append(
                _descarte(
                    ticker,
                    fecha,
                    MOTIVO_VENTANA_INCOMPLETA,
                    f"solo hay {i} dia(s) previos, hacen falta {ventana}",
                )
            )
            continue

        e_v = patrimonio[rebanada]
        d_v = punto[rebanada]
        r_v = tasa[rebanada]
        p_v = precio[rebanada]

        if not (
            np.all(np.isfinite(e_v))
            and np.all(np.isfinite(d_v))
            and np.all(np.isfinite(r_v))
            and np.all(np.isfinite(p_v))
        ):
            descartes.append(
                _descarte(
                    ticker, fecha, MOTIVO_DATO_AUSENTE, "la ventana tiene huecos"
                )
            )
            continue

        if np.any(d_v <= 0.0):
            descartes.append(
                _descarte(
                    ticker,
                    fecha,
                    MOTIVO_PUNTO_DEFAULT_CERO,
                    f"{int(np.sum(d_v <= 0.0))} dia(s) de la ventana sin deuda",
                )
            )
            continue

        if np.any(e_v <= 0.0) or np.any(p_v <= 0.0):
            descartes.append(
                _descarte(
                    ticker,
                    fecha,
                    MOTIVO_DATO_AUSENTE,
                    "patrimonio o precio no positivo en la ventana",
                )
            )
            continue

        saltos = volatilidad.saltos_de_cotizacion(fechas[rebanada], calendario)
        sigma_e, multidia = volatilidad.volatilidad_anualizada(p_v, saltos)

        if sigma_e < config.UMBRAL_VOLATILIDAD_MINIMA:
            descartes.append(
                _descarte(
                    ticker,
                    fecha,
                    MOTIVO_SIGMA_E_NULA,
                    f"sigma_E = {sigma_e:.3e}",
                )
            )
            continue

        resultado = iteracion.iterar_vassalou_xing(
            e_v, d_v, r_v, sigma_e, saltos=saltos
        )

        if not resultado.convergio:
            descartes.append(
                _descarte(
                    ticker,
                    fecha,
                    resultado.motivo,
                    f"variacion final {resultado.variacion_final:.3e}",
                    iteraciones=resultado.iteraciones,
                    variacion=resultado.variacion_final,
                )
            )
            continue

        valor = float(resultado.valores[-1])
        dd = formulas.distancia_al_default(
            valor, punto[i], resultado.mu, resultado.sigma_v
        )
        dd_r = formulas.distancia_al_default(
            valor, punto[i], tasa[i], resultado.sigma_v
        )

        filas.append(
            {
                "fecha": fecha,
                "ticker": ticker,
                "V": valor,
                "sigma_E": sigma_e,
                "sigma_V": resultado.sigma_v,
                "mu": resultado.mu,
                "DD": dd,
                "PD": formulas.probabilidad_default(dd),
                "DD_r": dd_r,
                "PD_r": formulas.probabilidad_default(dd_r),
                "E": patrimonio[i],
                "D": punto[i],
                "r_anual": tasa[i],
                "iteraciones": resultado.iteraciones,
                "variacion_final": resultado.variacion_final,
                "residuo_maximo": resultado.residuo_maximo,
                "dias_ventana": int(len(e_v) - 1),
                "retornos_multidia": resultado.retornos_multidia,
                # FR-028: la obsolescencia es una propiedad del dia, y quien lea
                # la serie tiene que poder localizar los tramos afectados sin
                # recalcular nada.
                "antiguedad_deuda": (fecha - fin_deuda[i]).days,
                "filed_deuda": pd.Timestamp(datos["filed_deuda"].iloc[i]).date(),
                "filed_acciones": pd.Timestamp(
                    datos["filed_acciones"].iloc[i]
                ).date(),
            }
        )

    estimaciones = pd.DataFrame(filas, columns=list(COLUMNAS_DD))
    tabla_descartes = pd.DataFrame(descartes, columns=list(COLUMNAS_DESCARTE))
    return estimaciones, tabla_descartes


# --------------------------------------------------------------------------
# Diagnóstico
# --------------------------------------------------------------------------


def _reorganizaciones_de(
    reorganizaciones: pd.DataFrame,
    ticker: str,
    desde: date,
    hasta: date,
) -> list[date]:
    """Reorganizaciones de una empresa dentro de un rango."""
    if reorganizaciones.empty:
        return []
    de_la_empresa = reorganizaciones[reorganizaciones["ticker"] == ticker]
    return sorted(
        f for f in de_la_empresa["fecha"] if desde <= f <= hasta
    )


def resumir(
    estimaciones: pd.DataFrame,
    descartes: pd.DataFrame,
    panel: pd.DataFrame,
    reorganizaciones: pd.DataFrame,
    tickers: Sequence[str],
    ventana: int = config.VENTANA_VOLATILIDAD,
) -> pd.DataFrame:
    """Nivel 2 del diagnóstico: una fila por empresa, también las que fallaron.

    Que aparezcan **todas** es la garantía de SC-004: una empresa que no produjo
    ni una estimación queda a la vista con su motivo, en lugar de desaparecer.

    Aplica la regla de aptitud de FR-023: no apta si los días no convergidos
    superan `FRACCION_MAXIMA_NO_CONVERGIDA`.
    """
    filas = []

    for ticker in tickers:
        del_panel = panel[panel["ticker"] == ticker]
        estudio = del_panel[del_panel["en_ventana_estudio"].astype(bool)]
        dias_estudio = len(estudio)

        suyas = estimaciones[estimaciones["ticker"] == ticker]
        sus_descartes = descartes[descartes["ticker"] == ticker]
        no_convergidos = int(
            (sus_descartes["motivo"] == MOTIVO_NO_CONVERGIO).sum()
        )
        fraccion = no_convergidos / dias_estudio if dias_estudio else 0.0
        apta = fraccion <= config.FRACCION_MAXIMA_NO_CONVERGIDA and not suyas.empty

        if suyas.empty:
            motivo = "no produjo ninguna estimacion"
            if not sus_descartes.empty:
                principal = sus_descartes["motivo"].value_counts().idxmax()
                motivo += f"; motivo dominante: {principal}"
        elif fraccion > config.FRACCION_MAXIMA_NO_CONVERGIDA:
            motivo = (
                f"{no_convergidos} de {dias_estudio} dias ({fraccion:.1%}) no "
                f"convergieron, por encima del "
                f"{config.FRACCION_MAXIMA_NO_CONVERGIDA:.0%} admitido"
            )
        else:
            motivo = ""

        if dias_estudio:
            primer_dia_estudio = estudio["fecha"].min()
            completa = (
                suyas["fecha"].min() if not suyas.empty else None
            )
            inicio_calentamiento = del_panel["fecha"].min()
        else:
            primer_dia_estudio = completa = inicio_calentamiento = None

        if completa is not None:
            primera = pd.Timestamp(completa).date()
            arranque_ventana = pd.Timestamp(inicio_calentamiento).date()
            en_calentamiento = _reorganizaciones_de(
                reorganizaciones, ticker, arranque_ventana, primera
            )
            en_ventana = _reorganizaciones_de(
                reorganizaciones,
                ticker,
                arranque_ventana,
                pd.Timestamp(suyas["fecha"].max()).date(),
            )
        else:
            primera = None
            en_calentamiento, en_ventana = [], []

        obsoletos = (
            int((suyas["antiguedad_deuda"] > config.ANTIGUEDAD_MAXIMA_DEUDA).sum())
            if not suyas.empty
            else 0
        )

        filas.append(
            {
                "ticker": ticker,
                "dias_estudio": dias_estudio,
                "dias_publicados": len(suyas),
                "dias_descartados": len(sus_descartes),
                "dias_no_convergidos": no_convergidos,
                "fraccion_no_convergida": round(fraccion, 4),
                "dias_deuda_obsoleta": obsoletos,
                "apta": apta,
                "motivo_no_apta": motivo,
                "primera_fecha_ventana_completa": primera,
                "calentamiento_con_reorganizacion": bool(en_calentamiento),
                "reorganizaciones_en_ventana": ";".join(
                    f.isoformat() for f in en_ventana
                ),
                "sigma_V_mediana": _mediana(suyas, "sigma_V"),
                "mu_mediana": _mediana(suyas, "mu"),
                "DD_mediana": _mediana(suyas, "DD"),
                "DD_r_mediana": _mediana(suyas, "DD_r"),
                "iteraciones_medianas": _mediana(suyas, "iteraciones"),
                "iteraciones_maximas": (
                    int(suyas["iteraciones"].max()) if not suyas.empty else 0
                ),
            }
        )

    return pd.DataFrame(filas, columns=list(COLUMNAS_RESUMEN))


def _mediana(tabla: pd.DataFrame, columna: str) -> float:
    """Mediana de una columna, o `nan` si la tabla está vacía."""
    if tabla.empty:
        return float("nan")
    return float(tabla[columna].median())


def resumen_en_texto(resumen_tabla: pd.DataFrame) -> str:
    """Resumen legible para imprimir al terminar la ejecución.

    FR-016: deja dicho de forma explícita que la probabilidad de default es una
    medida **ordinal**, porque es el lugar donde alguien la va a leer.
    """
    if resumen_tabla.empty:
        return "No se estimo ninguna empresa."

    aptas = int(resumen_tabla["apta"].sum())
    total = len(resumen_tabla)
    publicados = int(resumen_tabla["dias_publicados"].sum())
    descartados = int(resumen_tabla["dias_descartados"].sum())

    lineas = [
        f"Estimacion: {aptas} de {total} empresas aptas.",
        f"Dias publicados: {publicados:,}. Dias descartados: {descartados:,}.",
        "",
        "DD es la medida de referencia. La PD se interpreta como medida",
        "ORDINAL de riesgo, no como probabilidad calibrada (FR-016).",
        "DD_r sustituye la deriva estimada por la tasa libre de riesgo y aisla",
        "el apalancamiento del rendimiento pasado de la accion (FR-017).",
    ]

    no_aptas = resumen_tabla[~resumen_tabla["apta"]]
    if not no_aptas.empty:
        lineas.append("")
        lineas.append("No aptas:")
        for fila in no_aptas.itertuples():
            lineas.append(f"  - {fila.ticker}: {fila.motivo_no_apta}")

    con_obsoleta = resumen_tabla[resumen_tabla["dias_deuda_obsoleta"] > 0]
    if not con_obsoleta.empty:
        lineas.append("")
        lineas.append(
            f"Dias apoyados en una deuda de mas de "
            f"{config.ANTIGUEDAD_MAXIMA_DEUDA} dias (FR-028):"
        )
        for fila in con_obsoleta.sort_values(
            "dias_deuda_obsoleta", ascending=False
        ).itertuples():
            lineas.append(
                f"  - {fila.ticker}: {fila.dias_deuda_obsoleta} de "
                f"{fila.dias_publicados}"
            )

    con_reorg = resumen_tabla[resumen_tabla["reorganizaciones_en_ventana"] != ""]
    if not con_reorg.empty:
        lineas.append("")
        lineas.append("Reorganizaciones societarias dentro de alguna ventana:")
        for fila in con_reorg.itertuples():
            marca = (
                " (en el calentamiento)"
                if fila.calentamiento_con_reorganizacion
                else ""
            )
            lineas.append(
                f"  - {fila.ticker}: {fila.reorganizaciones_en_ventana}{marca}"
            )

    return "\n".join(lineas)


# --------------------------------------------------------------------------
# Orquestación
# --------------------------------------------------------------------------


def ejecutar(
    solo: Sequence[str] | None = None,
    panel: Path | None = None,
    ventana: int = config.VENTANA_VOLATILIDAD,
    escribir: bool = True,
) -> ResultadoMerton:
    """Estima el universo completo o el subconjunto indicado (FR-020).

    Con `escribir=False` no toca el disco, lo que permite probar la
    orquestación entera sin efectos secundarios.
    """
    comienzo = time.perf_counter()

    tabla = cargar_panel(panel)
    reorganizaciones = cargar_reorganizaciones()

    tickers = sorted(tabla["ticker"].unique())
    if solo:
        pedidos = [t.upper() for t in solo]
        desconocidos = sorted(set(pedidos) - set(tickers))
        if desconocidos:
            raise ConfiguracionInvalida(
                f"estas empresas no estan en el panel: {desconocidos}"
            )
        tickers = [t for t in tickers if t in set(pedidos)]

    # Calendario de mercado: la union de las fechas de todas las empresas del
    # panel, que es lo que permite distinguir un festivo de un dato que falta.
    calendario = sorted({pd.Timestamp(f).date() for f in tabla["fecha"]})

    estimaciones, descartes = [], []
    for ticker in tickers:
        filas, fallos = estimar_empresa(
            tabla[tabla["ticker"] == ticker], ticker, calendario, ventana
        )
        estimaciones.append(filas)
        descartes.append(fallos)

    todas = (
        pd.concat(estimaciones, ignore_index=True)
        if estimaciones
        else pd.DataFrame(columns=list(COLUMNAS_DD))
    )
    todos_descartes = (
        pd.concat(descartes, ignore_index=True)
        if descartes
        else pd.DataFrame(columns=list(COLUMNAS_DESCARTE))
    )
    todas = todas.sort_values(["ticker", "fecha"], ignore_index=True)
    todos_descartes = todos_descartes.sort_values(
        ["ticker", "fecha"], ignore_index=True
    )

    resumen_tabla = resumir(
        todas, todos_descartes, tabla, reorganizaciones, tickers, ventana
    )
    _validar_salida(todas)

    if escribir:
        # El orden importa: la serie se escribe la ULTIMA a proposito. Si la
        # ejecucion fallara a mitad, lo que queda en disco es el diagnostico del
        # fallo y no una serie parcial que parezca completa.
        escribir_atomico(
            todos_descartes,
            config.RUTA_PROCESADO / config.ARCHIVO_DESCARTES_MERTON,
        )
        escribir_atomico(
            resumen_tabla,
            config.RUTA_PROCESADO / config.ARCHIVO_DIAGNOSTICO_MERTON,
        )
        escribir_atomico(
            todas, config.RUTA_PROCESADO / config.ARCHIVO_DD_DIARIO
        )

    return ResultadoMerton(
        estimaciones=todas,
        descartes=todos_descartes,
        resumen=resumen_tabla,
        segundos=time.perf_counter() - comienzo,
    )


def _validar_salida(estimaciones: pd.DataFrame) -> None:
    """Invariantes de la serie publicada, comprobadas antes de escribirla.

    No es trabajo de las pruebas: el principio IV pide que el código se niegue a
    emitir un resultado imposible aunque un cambio futuro rompa la lógica.

    Raises:
        ConfiguracionInvalida: si hay infinitos, valores ausentes, fuga
            temporal, o un residuo por encima de la tolerancia.
    """
    if estimaciones.empty:
        return

    numericas = estimaciones.select_dtypes(include=[np.number])
    no_finitos = int((~np.isfinite(numericas.to_numpy(dtype=float))).sum())
    if no_finitos:
        raise ConfiguracionInvalida(
            f"la serie tiene {no_finitos} valor(es) no finitos; SC-007 exige cero"
        )

    peor = float(estimaciones["residuo_maximo"].max())
    if peor >= config.TOLERANCIA_INVERSION:
        raise ConfiguracionInvalida(
            f"el residuo maximo de la verificacion por sustitucion es {peor:.3e}, "
            f"por encima de la tolerancia {config.TOLERANCIA_INVERSION:.0e} "
            "(FR-007, SC-002)"
        )

    fuga = estimaciones[
        (estimaciones["filed_deuda"] > estimaciones["fecha"])
        | (estimaciones["filed_acciones"] > estimaciones["fecha"])
    ]
    if not fuga.empty:
        raise ConfiguracionInvalida(
            f"la serie tiene {len(fuga)} fila(s) con fuga temporal (principio I)"
        )

    if not (estimaciones["PD"] > 0).all():
        raise ConfiguracionInvalida(
            "hay probabilidades de default nulas; la medida dejaria de ordenar"
        )


# --------------------------------------------------------------------------
# Interfaz de línea de comandos
# --------------------------------------------------------------------------


def main(argv: Sequence[str] | None = None) -> int:
    """Punto de entrada de `python -m src.merton`."""
    parser = argparse.ArgumentParser(
        description="Estima la distancia al default del universo (fase 2)."
    )
    parser.add_argument(
        "--solo",
        nargs="+",
        metavar="TICKER",
        help="estima solo estas empresas, en lugar del universo entero",
    )
    parser.add_argument(
        "--panel", type=Path, help="ruta alternativa al panel de entrada"
    )
    parser.add_argument(
        "--forzar",
        action="store_true",
        help="sobrescribe las salidas aunque ya existan",
    )
    args = parser.parse_args(argv)

    salida = config.RUTA_PROCESADO / config.ARCHIVO_DD_DIARIO
    if salida.exists() and not args.forzar:
        print(f"{salida} ya existe. Usa --forzar para sobrescribirlo.")
        return 0

    try:
        resultado = ejecutar(solo=args.solo, panel=args.panel)
    except ConfiguracionInvalida as e:
        print(f"FALLO: {e}", file=sys.stderr)
        return 2

    print(resumen_en_texto(resultado.resumen))
    print()
    print(f"Duracion: {resultado.segundos / 60:.2f} minutos.")
    print(f"Serie en {salida}")

    return 0 if bool(resultado.resumen["apta"].all()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
