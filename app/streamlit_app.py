"""Dashboard del monitor de probabilidad de default.

Presenta los resultados de las tres fases anteriores. **No calcula nada**: lee
lo que `src.data`, `src.merton` y `src.analysis` dejaron en `data/procesado/`.
Separarlo asi importa por dos razones: el dashboard arranca en un segundo en
lugar de en dos minutos, y nadie puede obtener aqui un numero que no este
tambien en los archivos que el repositorio genera y versiona su procedencia.

Se ejecuta con:

    streamlit run app/streamlit_app.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

RAIZ = Path(__file__).resolve().parent.parent
if str(RAIZ) not in sys.path:
    sys.path.insert(0, str(RAIZ))

from src import analysis, config  # noqa: E402

st.set_page_config(
    page_title="Monitor de probabilidad de default",
    page_icon="📉",
    layout="wide",
)

#: Paleta sobria y legible en claro y oscuro, con un acento para el riesgo.
COLOR_BASE = "#4C78A8"
COLOR_ESTRES = "#E45756"
COLOR_SUAVE = "#B8C4D9"
COLOR_UMBRAL = "#8C8C8C"


# --------------------------------------------------------------------------
# Carga
# --------------------------------------------------------------------------


@st.cache_data(show_spinner=False)
def cargar() -> dict:
    """Lee todas las salidas. Cacheado: el dashboard no recalcula nada."""
    procesado = config.RUTA_PROCESADO
    datos: dict = {}

    serie = pd.read_parquet(procesado / config.ARCHIVO_DD_DIARIO)
    serie["fecha"] = pd.to_datetime(serie["fecha"])
    datos["serie"] = serie

    datos["universo"] = pd.read_csv(
        config.RUTA_ENTRADA / "universo.csv", dtype={"cik": str}
    )
    datos["ratings"] = pd.read_csv(config.RUTA_ENTRADA / "ratings.csv")

    for clave, archivo in [
        ("ordenamiento", analysis.ARCHIVO_ORDENAMIENTO),
        ("grupos", analysis.ARCHIVO_GRUPOS),
        ("eventos", analysis.ARCHIVO_EVENTOS),
    ]:
        ruta = procesado / archivo
        datos[clave] = pd.read_csv(ruta) if ruta.exists() else pd.DataFrame()

    ruta_diag = procesado / config.ARCHIVO_DIAGNOSTICO_MERTON
    datos["diagnostico"] = (
        pd.read_csv(ruta_diag) if ruta_diag.exists() else pd.DataFrame()
    )

    ruta_reorg = config.RUTA_ENTRADA / config.ARCHIVO_REORGANIZACIONES
    reorg = pd.read_csv(ruta_reorg) if ruta_reorg.exists() else pd.DataFrame()
    if not reorg.empty:
        reorg["fecha"] = pd.to_datetime(reorg["fecha"])
    datos["reorganizaciones"] = reorg

    ruta_cob = config.RUTA_DATOS / "cobertura.csv"
    datos["cobertura"] = (
        pd.read_csv(ruta_cob) if ruta_cob.exists() else pd.DataFrame()
    )
    return datos


def faltan_datos() -> bool:
    """¿Se ha ejecutado ya la tubería?"""
    return not (config.RUTA_PROCESADO / config.ARCHIVO_DD_DIARIO).exists()


# --------------------------------------------------------------------------
# Páginas
# --------------------------------------------------------------------------


def pagina_resumen(d: dict) -> None:
    st.header("¿Anticipa el mercado a las agencias?")
    st.caption(
        "Distancia al default y probabilidad de default de 30 empresas no "
        "financieras del S&P 500, estimadas con el modelo estructural de "
        "Merton/KMV y comparadas con sus calificaciones crediticias."
    )

    serie, orden = d["serie"], d["ordenamiento"]
    col = st.columns(4)
    col[0].metric("Empresas", serie["ticker"].nunique())
    col[1].metric("Días estimados", f"{len(serie):,}")
    col[2].metric(
        "Periodo",
        f"{serie['fecha'].min():%Y} – {serie['fecha'].max():%Y}",
    )
    if not orden.empty:
        inv = orden[orden["grado"] == "inversion"]["DD_r_mediana"].median()
        esp = orden[orden["grado"] == "especulativo"]["DD_r_mediana"].median()
        col[3].metric(
            "Separación inversión / especulativo",
            f"{inv - esp:.1f} σ",
            help=(
                "Diferencia entre la distancia al default mediana de las "
                "empresas con grado de inversión y la de las especulativas."
            ),
        )

    st.divider()
    st.subheader("El modelo ordena a las empresas como las agencias")

    if orden.empty:
        st.info("Ejecuta `python -m src.analysis` para generar esta tabla.")
        return

    figura = px.scatter(
        orden,
        x="escalon",
        y="DD_r_mediana",
        color="grupo",
        text="ticker",
        color_discrete_map={"base": COLOR_BASE, "estres": COLOR_ESTRES},
        labels={
            "escalon": "Escalón de calificación  (1 = AAA, 16 = B−)",
            "DD_r_mediana": "Distancia al default (mediana)",
            "grupo": "Grupo",
        },
        height=520,
    )
    figura.update_traces(textposition="top center", marker=dict(size=11))
    figura.add_vline(
        x=analysis.ESCALON_ESPECULATIVO - 0.5,
        line_dash="dash",
        line_color=COLOR_UMBRAL,
        annotation_text="grado especulativo →",
        annotation_position="top right",
    )
    st.plotly_chart(figura, use_container_width=True)

    rho = orden["DD_r_mediana"].rank().corr(orden["escalon"].rank())
    st.markdown(
        f"**Correlación de Spearman: {rho:+.3f}.** Se usa la correlación de "
        "rangos y no la de Pearson porque la escala de calificaciones es "
        "*ordinal*: la distancia entre AA y AA− no es la misma que entre BB y "
        "BB−, y tratarla como métrica sería un error de tipo."
    )


def pagina_empresa(d: dict) -> None:
    st.header("Una empresa en detalle")

    serie = d["serie"]
    tickers = sorted(serie["ticker"].unique())
    universo = d["universo"].set_index("ticker")

    izq, der = st.columns([1, 3])
    ticker = izq.selectbox("Empresa", tickers, index=tickers.index("INTC") if "INTC" in tickers else 0)
    medida = izq.radio(
        "Medida",
        ["DD_r", "DD"],
        help=(
            "DD_r sustituye la deriva estimada por la tasa libre de riesgo y "
            "aísla el apalancamiento del rendimiento pasado de la acción. Es "
            "la medida con la que se comparan empresas entre sí."
        ),
    )

    suya = serie[serie["ticker"] == ticker].sort_values("fecha")
    if ticker in universo.index:
        fila = universo.loc[ticker]
        der.markdown(
            f"### {fila['nombre']}\n"
            f"{fila['sector']} · grupo **{fila['grupo']}**"
            + (f" · categoría {fila['categoria_rating']}" if fila["categoria_rating"] else "")
        )
        if str(fila.get("motivo", "")).strip():
            der.caption(fila["motivo"])

    figura = go.Figure()
    figura.add_trace(
        go.Scatter(
            x=suya["fecha"],
            y=suya[medida],
            mode="lines",
            name=medida,
            line=dict(color=COLOR_BASE, width=1.8),
        )
    )

    # Las reorganizaciones societarias se marcan porque cambian el perimetro de
    # la empresa: un salto de la serie en esas fechas puede no ser credito.
    reorg = d["reorganizaciones"]
    if not reorg.empty:
        for fila_r in reorg[reorg["ticker"] == ticker].itertuples():
            figura.add_vline(
                x=fila_r.fecha,
                line_dash="dot",
                line_color=COLOR_ESTRES,
                annotation_text=fila_r.tipo,
                annotation_position="top left",
            )

    eventos = d["eventos"]
    if not eventos.empty and "fecha_evento" in eventos.columns:
        suyos = eventos[eventos["ticker"] == ticker]
        for e in suyos.itertuples():
            figura.add_vline(
                x=pd.Timestamp(e.fecha_evento),
                line_color=COLOR_UMBRAL,
                annotation_text="rebaja",
                annotation_position="bottom right",
            )
            if pd.notna(e.senal_fecha):
                figura.add_vline(
                    x=pd.Timestamp(e.senal_fecha),
                    line_dash="dash",
                    line_color=COLOR_BASE,
                    annotation_text="señal",
                    annotation_position="bottom left",
                )

    figura.update_layout(
        height=460,
        yaxis_title="Distancia al default (desviaciones típicas)",
        xaxis_title=None,
        showlegend=False,
        margin=dict(t=30),
    )
    st.plotly_chart(figura, use_container_width=True)

    cols = st.columns(4)
    cols[0].metric(f"{medida} mediana", f"{suya[medida].median():.2f}")
    cols[1].metric(f"{medida} mínima", f"{suya[medida].min():.2f}")
    cols[2].metric("Apalancamiento mediano", f"{(suya['D'] / suya['E']).median():.1%}")
    cols[3].metric("σ de activos mediana", f"{suya['sigma_V'].median():.1%}")

    diag = d["diagnostico"]
    if not diag.empty:
        suyo = diag[diag["ticker"] == ticker]
        if not suyo.empty:
            fila_d = suyo.iloc[0]
            obsoletos = int(fila_d.get("dias_deuda_obsoleta", 0) or 0)
            if obsoletos:
                st.warning(
                    f"{obsoletos} de {int(fila_d['dias_publicados'])} días usan "
                    f"una deuda de más de {config.ANTIGUEDAD_MAXIMA_DEUDA} días "
                    "de antigüedad. El dato está congelado, no ausente: la "
                    "empresa dejó de publicar esa partida durante un tramo."
                )
            if fila_d.get("calentamiento_con_reorganizacion"):
                st.warning(
                    "El calentamiento de la ventana de volatilidad abarca una "
                    "reorganización societaria: los primeros meses mezclan dos "
                    "perímetros distintos."
                )

    with st.expander("Ver los datos"):
        st.dataframe(suya, use_container_width=True, hide_index=True)


def pagina_eventos(d: dict) -> None:
    st.header("¿Se deterioró la señal antes de la rebaja?")

    eventos = d["eventos"]
    if eventos.empty:
        st.info("No hay eventos de estrés fechados en `datos_entrada/`.")
        return

    con_senal = eventos[eventos["senal_fecha"].notna()]
    cols = st.columns(3)
    cols[0].metric("Rebajas analizadas", len(eventos))
    cols[1].metric("Con deterioro previo", len(con_senal))
    if not con_senal.empty:
        cols[2].metric(
            "Antelación mediana",
            f"{con_senal['dias_de_anticipacion'].median():.0f} días",
        )

    st.dataframe(
        eventos[
            [
                "ticker",
                "fecha_evento",
                "senal_fecha",
                "dias_de_anticipacion",
                "DD_r_un_anio_antes",
                "DD_r_en_el_evento",
                "descripcion",
            ]
        ],
        use_container_width=True,
        hide_index=True,
    )

    st.warning(
        "**Cómo leer esto.** Con cuatro eventos el resultado es indicativo y no "
        "concluyente, y dos son de la misma empresa: un único episodio de "
        "deterioro que produjo dos rebajas sucesivas, así que sus antelaciones "
        "no son observaciones independientes. Las fechas salen del primer día "
        "del periodo que cita cada informe anual, de modo que la antelación "
        "medida es un **mínimo**. Y que la señal caiga antes de una rebaja no "
        "demuestra causalidad: es compatible con que el mercado anticipe y con "
        "que ambos reaccionen a la misma noticia."
    )


def pagina_grupos(d: dict) -> None:
    st.header("Grupo de estrés frente a grupo base")

    grupos = d["grupos"]
    if grupos.empty:
        st.info("Ejecuta `python -m src.analysis` para generar esta tabla.")
        return

    figura = px.line(
        grupos,
        x="trimestre",
        y="DD_r_mediana",
        color="grupo",
        markers=True,
        color_discrete_map={"base": COLOR_BASE, "estres": COLOR_ESTRES},
        labels={
            "trimestre": "Trimestre",
            "DD_r_mediana": "Distancia al default (mediana del grupo)",
            "grupo": "Grupo",
        },
        height=480,
    )
    st.plotly_chart(figura, use_container_width=True)

    pivote = grupos.pivot(index="trimestre", columns="grupo", values="DD_r_mediana")
    cols = st.columns(2)
    for i, grupo in enumerate(pivote.columns):
        s = pivote[grupo].dropna()
        if s.empty:
            continue
        cols[i].metric(
            f"Grupo {grupo}",
            f"{s.iloc[-1]:.2f}",
            f"{s.iloc[-1] / s.iloc[0] - 1:+.1%} desde el inicio",
            delta_color="normal",
        )

    st.markdown(
        "El grupo de estrés se eligió **antes** de calcular nada, por haber "
        "sufrido rebajas de dos escalones o más durante el periodo. Que su "
        "distancia al default se separe de la del grupo base es lo que el "
        "modelo debería captar si mide lo que dice medir."
    )


def pagina_calidad(d: dict) -> None:
    st.header("Qué hay detrás de cada número")

    st.markdown(
        "El proyecto trata la procedencia de los datos como parte del "
        "resultado. Estas tablas son las que permiten no creerse la serie a "
        "ciegas."
    )

    diag = d["diagnostico"]
    if not diag.empty:
        st.subheader("Diagnóstico por empresa")
        st.dataframe(diag, use_container_width=True, hide_index=True)

    cobertura = d["cobertura"]
    if not cobertura.empty:
        st.subheader("Cobertura y frescura de los datos contables")
        st.dataframe(
            cobertura[
                [
                    c
                    for c in (
                        "ticker",
                        "pct_cobertura",
                        "antiguedad_maxima_deuda",
                        "dias_deuda_obsoleta",
                        "apta",
                        "motivo_no_apta",
                    )
                    if c in cobertura.columns
                ]
            ],
            use_container_width=True,
            hide_index=True,
        )

    reorg = d["reorganizaciones"]
    if not reorg.empty:
        st.subheader("Reorganizaciones societarias declaradas")
        st.caption(
            "Una escisión o una adquisición grande cambia el perímetro de la "
            "empresa, de modo que la volatilidad de los 252 días siguientes "
            "mezcla dos negocios distintos. No tiene arreglo con datos: se "
            "declara. Todas salen de un 8-K con el ítem 2.01."
        )
        st.dataframe(reorg, use_container_width=True, hide_index=True)

    st.subheader("Limitaciones del modelo")
    st.markdown(
        "- **Lognormalidad sin saltos.** El modelo supone que el valor de los "
        "activos evoluciona de forma continua, lo que subestima la "
        "probabilidad de default a corto plazo.\n"
        "- **Una sola barrera.** Toda la estructura de vencimientos se resume "
        "en un único punto de default.\n"
        "- **Solo empresas cotizadas**, y sin financieras: en un banco la deuda "
        "es parte del negocio operativo y el modelo pierde sentido.\n"
        "- **La probabilidad es ordinal.** Sirve para ordenar empresas por "
        "riesgo, no para afirmar que una tiene un 3 % de probabilidad de "
        "impagar."
    )


# --------------------------------------------------------------------------
# Navegación
# --------------------------------------------------------------------------


def main() -> None:
    st.sidebar.title("Monitor de default")
    st.sidebar.caption("Modelo estructural de Merton/KMV")

    if faltan_datos():
        st.error(
            "No hay resultados que mostrar. Genera los datos con:\n\n"
            "```\npython -m src.data\npython -m src.merton\n"
            "python -m src.analysis\n```"
        )
        return

    datos = cargar()
    paginas = {
        "Resumen": pagina_resumen,
        "Una empresa": pagina_empresa,
        "Anticipación": pagina_eventos,
        "Grupos": pagina_grupos,
        "Calidad de los datos": pagina_calidad,
    }
    eleccion = st.sidebar.radio("Vista", list(paginas))
    paginas[eleccion](datos)

    st.sidebar.divider()
    st.sidebar.caption(
        f"Periodo del estudio: {config.VENTANA_INICIO:%Y-%m-%d} a "
        f"{config.VENTANA_FIN:%Y-%m-%d}.\n\n"
        "El dashboard solo lee; no calcula nada."
    )


if __name__ == "__main__":
    main()
