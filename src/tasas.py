"""Descarga de la tasa libre de riesgo a un año.

**Este es el único módulo que conoce la fuente de la tasa.** Es deliberado: la
constitución nombra FRED en sus principios II y III, y si algún día hubiera que
cambiar de fuente, el cambio se limitaría a este archivo y a su prueba. La
alternativa del Tesoro de EE. UU. está ya investigada en D-08.

El formato real de la respuesta está verificado en D-11 sobre el archivo
descargado: cabecera `observation_date,DGS1`, fechas ISO, valores en porcentaje
y los días sin publicación como **cadena vacía**, no como el marcador `.` ni
como fila omitida.
"""

from __future__ import annotations

import io
from datetime import date
from typing import Callable

import pandas as pd

from src import config
from src.errores import FuenteInaccesible, ValorImposible

#: Transporte: recibe la URL y devuelve código y cuerpo.
Descargador = Callable[[str], "tuple[int, bytes]"]

#: Cobertura mínima de días laborables para considerar la respuesta creíble.
#: En cinco años hay ~1.304 días de lunes a viernes y ~1.257 de cotización,
#: es decir un 96 %. Por debajo del 85 % no es un mercado con festivos: es un
#: fallo de la fuente.
COBERTURA_MINIMA_FUENTE = 0.85

#: La comprobación de cobertura solo se aplica a ventanas con al menos estos
#: días laborables. Por debajo, una proporción no significa nada: en una
#: ventana de dos días un solo festivo ya supondría el 50 %. Las ventanas
#: cortas solo aparecen en pruebas y en depuración; la de producción tiene
#: ~1.304 días laborables.
VENTANA_MINIMA_PARA_COBERTURA = 20

#: Lo que la fuente usa para decir "este día no se publicó". Se admite también
#: el marcador `.` por si la fuente volviera al formato antiguo.
AUSENTES = ("", ".", "NA", "nan")


def descargador_requests(url: str) -> tuple[int, bytes]:
    """Transporte real. Se usa cuando no se inyecta otro.

    El User-Agent es genérico a propósito: a diferencia de la SEC, esta fuente
    no exige identificación, y no hay razón para enviarle datos de contacto.
    """
    import requests

    respuesta = requests.get(
        url, headers={"User-Agent": "Mozilla/5.0"}, timeout=30
    )
    return respuesta.status_code, respuesta.content


def _leer_csv(cuerpo: bytes) -> pd.DataFrame:
    """Lee el CSV a texto y convierte los valores de forma explícita.

    No se usa conversión numérica con descarte automático: eso convertiría un
    valor corrupto en un hueco sin avisar, y el principio IV lo prohíbe. Aquí
    una cadena vacía significa "no publicado" y **cualquier otra cosa que no
    sea un número hace fallar**.

    Raises:
        FuenteInaccesible: si faltan las columnas esperadas.
        ValorImposible: si algún valor no es ni un número ni un ausente
            conocido.
    """
    crudo = pd.read_csv(io.BytesIO(cuerpo), dtype=str, keep_default_na=False)

    columnas = list(crudo.columns)
    if len(columnas) < 2:
        raise FuenteInaccesible(
            f"el CSV de la tasa no tiene dos columnas, sino {columnas}",
            cuando="descarga de la tasa",
        )
    col_fecha, col_valor = columnas[0], columnas[1]

    fechas: list[date] = []
    valores: list[float | None] = []
    for texto_fecha, texto_valor in zip(crudo[col_fecha], crudo[col_valor]):
        bruto = (texto_valor or "").strip()
        if bruto in AUSENTES:
            valor = None
        else:
            try:
                valor = float(bruto)
            except ValueError as e:
                raise ValorImposible(
                    f"valor de tasa ilegible: {bruto!r}. No se convierte en "
                    "hueco en silencio porque podria ser un cambio de formato "
                    "de la fuente",
                    cuando=str(texto_fecha),
                ) from e
        fechas.append(date.fromisoformat(str(texto_fecha).strip()))
        valores.append(valor)

    return pd.DataFrame({"fecha": fechas, "porcentaje": valores})


def descargar_tasa_libre_riesgo(
    inicio: date | None = None,
    fin: date | None = None,
    descargar: Descargador | None = None,
    url: str = config.URL_TASA,
) -> pd.DataFrame:
    """Devuelve la tasa diaria a un año de la ventana, en forma decimal.

    El arrastre se aplica **antes** de recortar a la ventana, para lo cual se
    lee un margen previo de `config.MARGEN_PREVIO`. Hace falta: el primer día
    de la ventana, 2021-11-25, fue Acción de Gracias y no tiene tasa publicada
    (D-11). Sin el margen, ese día no tendría de dónde arrastrar.

    Args:
        inicio: primer día de la ventana.
        fin: último día de la ventana.
        descargar: transporte inyectable. Si es `None`, usa `requests`.
        url: fuente. Parámetro para poder probar sin tocar la constante.

    Returns:
        Un DataFrame con `fecha`, `r_anual` y `arrastrada`:

        - `r_anual` va en **forma decimal** (`0.0461`), nunca en porcentaje.
          Un error de factor 100 aquí no daría ningún fallo: la fórmula de
          Merton aceptaría una tasa del 461 % sin quejarse.
        - `arrastrada` marca los días en que se arrastró el último valor
          publicado, de modo que no se confundan con datos observados
          (FR-012). Son unos diez en la ventana: Columbus Day y Veterans Day,
          cuando la bolsa abre y el mercado de bonos cierra.

        Los días sin valor y sin nada anterior que arrastrar **no generan
        fila**: no se rellenan con ceros.

    Raises:
        FuenteInaccesible: si la fuente no responde, si devuelve un cuerpo
            vacío, o si la cobertura de días laborables es anómalamente baja.
            **No hay valor por defecto ni tasa constante de reserva**: una tasa
            inventada produciría una DD plausible y falsa (FR-011).
        ValorImposible: si algún valor del CSV es ilegible.
    """
    # La ventana se resuelve aqui y no en el valor por defecto de la firma:
    # los valores por defecto se evalúan al importar el modulo, asi que
    # congelarian la configuracion y no habria forma de ajustarla.
    # Desde el inicio de CÁLCULO, por el mismo motivo que los precios: la
    # iteración de la fase 2 necesita la tasa en cada día de su ventana de
    # estimación, también en los del calentamiento (FR-025).
    inicio = inicio or config.VENTANA_INICIO_CALCULO
    fin = fin or config.VENTANA_FIN

    transporte = descargar or descargador_requests
    codigo, cuerpo = transporte(url)

    if codigo != 200:
        raise FuenteInaccesible(
            f"la fuente de la tasa devolvio el codigo {codigo}", cuando=url
        )
    if not cuerpo.strip():
        raise FuenteInaccesible(
            "la fuente de la tasa devolvio un cuerpo vacio", cuando=url
        )

    serie = _leer_csv(cuerpo)
    if serie.empty:
        raise FuenteInaccesible(
            "el CSV de la tasa no trae ninguna observacion", cuando=url
        )

    # Se lee con margen para que el arrastre pueda cubrir el primer dia.
    desde = inicio - config.MARGEN_PREVIO
    con_margen = serie[(serie["fecha"] >= desde) & (serie["fecha"] <= fin)].copy()
    if con_margen.empty:
        raise FuenteInaccesible(
            f"la fuente no cubre la ventana {inicio} - {fin}; su rango es "
            f"{serie['fecha'].min()} - {serie['fecha'].max()}",
            cuando=url,
        )

    con_margen = con_margen.sort_values("fecha", ignore_index=True)
    con_margen["arrastrada"] = con_margen["porcentaje"].isna()
    con_margen["porcentaje"] = con_margen["porcentaje"].ffill()

    ventana = con_margen[
        (con_margen["fecha"] >= inicio) & (con_margen["fecha"] <= fin)
    ].copy()
    # Un dia sin valor y sin nada anterior que arrastrar no genera fila.
    ventana = ventana[ventana["porcentaje"].notna()]

    _comprobar_cobertura(ventana, inicio, fin, url)

    ventana["r_anual"] = ventana["porcentaje"] / 100.0
    return ventana[["fecha", "r_anual", "arrastrada"]].reset_index(drop=True)


def _comprobar_cobertura(
    ventana: pd.DataFrame, inicio: date, fin: date, url: str
) -> None:
    """Comprueba que la respuesta es creíble, no solo no vacía.

    Es la lección de D-12 aplicada aquí: una respuesta con pocas filas no es
    un mercado con muchos festivos, es un fallo de la fuente.

    Solo se aplica a ventanas de al menos `VENTANA_MINIMA_PARA_COBERTURA` días
    laborables. En una ventana corta la proporción no dice nada, y exigirla
    impediría el comportamiento legítimo de no generar fila cuando no hay
    valor anterior que arrastrar.

    Raises:
        FuenteInaccesible: si la cobertura está por debajo del umbral.
    """
    laborables = len(pd.bdate_range(inicio, fin))

    if laborables < VENTANA_MINIMA_PARA_COBERTURA:
        return
    cobertura = len(ventana) / laborables
    if cobertura < COBERTURA_MINIMA_FUENTE:
        raise FuenteInaccesible(
            f"la tasa cubre {len(ventana)} de {laborables} dias laborables "
            f"({cobertura:.0%}, minimo {COBERTURA_MINIMA_FUENTE:.0%}); "
            "es un fallo de la fuente, no un calendario con festivos",
            cuando=url,
        )
