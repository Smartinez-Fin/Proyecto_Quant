"""Configuración de la fase 1: ventana, rutas, umbrales y etiquetas XBRL.

Este módulo solo contiene constantes. **La ventana nunca se deriva de la fecha
de ejecución**: cambiarla es editar este archivo, lo que deja constancia en el
historial de versiones. Es lo que hace reproducible el estudio (SC-002).
"""

from datetime import date, timedelta
from pathlib import Path
from typing import NamedTuple

# --------------------------------------------------------------------------
# Ventana temporal
# --------------------------------------------------------------------------

#: Primer día de la ventana de estudio. Fijo, nunca calculado.
VENTANA_INICIO: date = date(2021, 11, 25)

#: Último día de la ventana de estudio. Fijo, nunca calculado.
VENTANA_FIN: date = date(2026, 11, 24)

#: Margen que se descarga antes del inicio de la ventana para que el arrastre de
#: la tasa libre de riesgo tenga un valor anterior del que partir. Hace falta
#: porque el 2021-11-25 fue Acción de Gracias y no tiene tasa publicada
#: (D-11 de research.md).
MARGEN_PREVIO: timedelta = timedelta(days=7)

# --------------------------------------------------------------------------
# Rutas
# --------------------------------------------------------------------------

#: Raíz del repositorio, deducida de la ubicación de este archivo.
RAIZ: Path = Path(__file__).resolve().parent.parent

#: Entradas recopiladas a mano; **sí** se versionan.
RUTA_ENTRADA: Path = RAIZ / "datos_entrada"

#: Datos descargados y derivados; **no** se versionan y se regeneran.
RUTA_DATOS: Path = RAIZ / "data"
RUTA_CRUDO: Path = RUTA_DATOS / "crudo"
RUTA_PROCESADO: Path = RUTA_DATOS / "procesado"

# --------------------------------------------------------------------------
# Umbrales
# --------------------------------------------------------------------------

#: Cobertura mínima para considerar una empresa apta para el modelo (FR-016).
COBERTURA_MINIMA: float = 0.95

#: Antigüedad máxima admisible, en días, del cierre contable del que sale la
#: deuda vigente de un día del panel. Por encima de este umbral la empresa se
#: marca no apta.
#:
#: Es la defensa que faltaba, y su ausencia dejó pasar un panel que usaba la
#: deuda de FedEx de 2010 y la de Estée Lauder de 2012 como si estuvieran
#: vigentes en 2024. La cobertura no lo detectaba porque contaba **valores
#: presentes, no valores frescos**: `vigencia.valor_vigente` siempre devuelve
#: algo si existe algún hecho anterior, así que una serie congelada salía al
#: 100 %.
#:
#: El valor sale de los datos y no de una intuición: las empresas que solo
#: publican la deuda en el 10-K anual llegan legítimamente a 400-423 días de
#: antigüedad al final de su ciclo, y el patrón trimestral sano se queda en
#: 130-150. 430 deja margen sobre el caso anual legítimo y descarta el resto.
ANTIGUEDAD_MAXIMA_DEUDA: int = 430

#: Objetivo de peticiones por segundo contra data.sec.gov. El límite de la SEC
#: es 10; se usa 8 para dejar margen (FR-010, D-07).
PETICIONES_POR_SEGUNDO: float = 8.0

#: Reintentos ante 429 o 503 antes de abortar con FuenteInaccesible.
REINTENTOS_MAXIMOS: int = 4

# --------------------------------------------------------------------------
# Método
# --------------------------------------------------------------------------

# --------------------------------------------------------------------------
# Composición del universo (FR-021)
# --------------------------------------------------------------------------

#: Número total de empresas del estudio.
TAMANO_UNIVERSO: int = 30

#: Empresas incluidas a propósito por haber atravesado deterioro crediticio.
TAMANO_GRUPO_ESTRES: int = 6

#: Reparto exacto del grupo base por categoría de calificación. Carga en los
#: tramos de grado de inversión porque eso es lo que el S&P 500 contiene:
#: exigir más empresas especulativas obligaría a forzar una cuota que el índice
#: no tiene. Suma 24, que con las 6 de estrés completa las 30.
REPARTO_GRUPO_BASE: dict[str, int] = {
    "AA+": 3,
    "A": 7,
    "BBB": 11,
    "BB": 2,
    "B-": 1,
}

#: Coeficiente de la deuda de largo plazo en el punto de default KMV:
#: D = deuda_corto + COEFICIENTE_DEUDA_LARGO × deuda_largo (FR-002).
COEFICIENTE_DEUDA_LARGO: float = 0.5

# --------------------------------------------------------------------------
# Etiquetas XBRL
# --------------------------------------------------------------------------


class Componente(NamedTuple):
    """Una etiqueta XBRL con su signo dentro de una combinación.

    El signo permite expresar con un solo mecanismo tanto las sumas (varias
    etiquetas que se agregan) como las restas (un total menos su parte
    corriente), que es uno de los respaldos de D-02.
    """

    taxonomia: str
    etiqueta: str
    signo: int = 1

    @property
    def nombre(self) -> str:
        """Nombre completo de la etiqueta, como `us-gaap:DebtCurrent`."""
        return f"{self.taxonomia}:{self.etiqueta}"


#: Cadena de candidatos por concepto, **en orden de prioridad**.
#:
#: Cada concepto tiene una tupla de candidatos; cada candidato es una tupla de
#: componentes que se combinan con su signo. Se usa el primer candidato cuyas
#: etiquetas estén todas disponibles, y queda registrado cuál se usó (FR-011).
#:
#: Un 404 en una etiqueta no es un fallo: significa que la empresa no la
#: reporta, y se pasa al candidato siguiente. Verificado en D-02: NVIDIA
#: devuelve 404 en `ShortTermBorrowings`.
#: La cadena se amplió tras ejecutar la descarga sobre las 30 empresas: nueve
#: fallaron porque solo se había validado contra una. El patrón dominante es
#: `LongTermDebtAndCapitalLeaseObligations`, que usan las empresas que
#: presentan la deuda junto con los arrendamientos financieros.
#: Conceptos cuya serie PUEDE completarse por periodo con varias etiquetas.
#:
#: Solo la deuda. Sus candidatos miden lo mismo con variantes contables —con o
#: sin arrendamientos financieros— y hay empresas que cambian de etiqueta a
#: mitad del periodo, como Coca-Cola en 2024, de modo que sin el relleno su
#: deuda se queda congelada.
#:
#: Las **acciones quedan fuera a propósito**. Su cadena es un respaldo *por
#: calidad* y no por disponibilidad: `EntityCommonStockSharesOutstanding` es un
#: conteo puntual de la portada, `CommonStockSharesOutstanding` es el del
#: balance y `WeightedAverageNumberOfSharesOutstandingBasic` es un **promedio
#: del periodo**, que no es un conteo. Mezclarlos dentro de una misma serie hace
#: saltar el patrimonio por razones contables y no económicas: en Intel producía
#: saltos de hasta el 8,9 % alternando entre las tres cada trimestre.
CONCEPTOS_CON_RELLENO: tuple[str, ...] = ("deuda_corto", "deuda_largo")

#: Conceptos cuyos valores no pueden ser negativos por definición.
#:
#: Sirve para descartar un candidato **derivado** cuya identidad contable no se
#: cumple en esa empresa. `LongTermDebt − LongTermDebtNoncurrent` debería dar la
#: parte corriente, y lo hace en Coca-Cola, Walmart y Altria; en McDonald's da
#: valores negativos, porque etiqueta `LongTermDebt` con un alcance distinto.
#: Una deuda negativa no es un dato que haya que arreglar: es la prueba de que
#: esa resta no vale para esa empresa, y el candidato se descarta.
CONCEPTOS_NO_NEGATIVOS: tuple[str, ...] = (
    "deuda_corto",
    "deuda_largo",
    "acciones",
)

ETIQUETAS: dict[str, tuple[tuple[Componente, ...], ...]] = {
    "deuda_corto": (
        (Componente("us-gaap", "DebtCurrent"),),
        (Componente("us-gaap", "LongTermDebtCurrent"),),
        # La misma magnitud deducida por identidad contable: el total de deuda
        # a largo plazo menos su parte no corriente **es** su parte corriente.
        # La identidad se verificó en el sentido inverso —`LongTermDebtNoncurrent
        # == LongTermDebt − LongTermDebtCurrent` en 57 de 57 periodos de KO y 27
        # de 27 de WMT—, así que despejar el otro término es legítimo.
        #
        # Hace falta porque hay empresas que publican el total y la parte no
        # corriente cada trimestre pero la corriente solo de año en año: BBWI
        # declara las dos primeras en 24 periodos y `DebtCurrent` con huecos de
        # 728 días. Sin esta pareja su deuda de corto plazo queda congelada.
        (
            Componente("us-gaap", "LongTermDebt"),
            Componente("us-gaap", "LongTermDebtNoncurrent", signo=-1),
        ),
        # Deuda con arrendamientos: la parte corriente, más los préstamos de
        # corto plazo cuando la empresa los declara por separado.
        (
            Componente("us-gaap", "LongTermDebtAndCapitalLeaseObligationsCurrent"),
            Componente("us-gaap", "ShortTermBorrowings"),
        ),
        (
            Componente("us-gaap", "LongTermDebtAndCapitalLeaseObligationsCurrent"),
            Componente("us-gaap", "ShortTermBankLoansAndNotesPayable"),
        ),
        (Componente("us-gaap", "LongTermDebtAndCapitalLeaseObligationsCurrent"),),
        # Último recurso: deja fuera los vencimientos corrientes de la deuda
        # de largo plazo, así que subestima el punto de default.
        (
            Componente("us-gaap", "ShortTermBorrowings"),
            Componente("us-gaap", "CommercialPaper"),
        ),
    ),
    # OJO con las restas. `LongTermDebt` es el total **incluida** la parte
    # corriente, así que restársela es correcto y da la parte no corriente;
    # verificado en 57 de 57 periodos de KO y 27 de 27 de WMT.
    # `LongTermDebtAndCapitalLeaseObligations`, en cambio, **ya es** la parte no
    # corriente: coincide exactamente con
    # `...IncludingCurrentMaturities − ...Current` en 11 de 11 periodos de KO y
    # 13 de 13 de LOW. Restarle la parte corriente era restar dos veces, y
    # subestimaba la deuda a largo plazo de nueve empresas del universo —hasta
    # un 11,5 % en KO—. Por eso ahora se usa sola.
    "deuda_largo": (
        (Componente("us-gaap", "LongTermDebtNoncurrent"),),
        (
            Componente("us-gaap", "LongTermDebt"),
            Componente("us-gaap", "LongTermDebtCurrent", signo=-1),
        ),
        (Componente("us-gaap", "LongTermDebtAndCapitalLeaseObligations"),),
        # Para las empresas que solo publican la variante con vencimientos
        # corrientes incluidos, aquí la resta sí hace falta.
        (
            Componente(
                "us-gaap",
                "LongTermDebtAndCapitalLeaseObligationsIncludingCurrentMaturities",
            ),
            Componente(
                "us-gaap",
                "LongTermDebtAndCapitalLeaseObligationsCurrent",
                signo=-1,
            ),
        ),
    ),
    "acciones": (
        (Componente("dei", "EntityCommonStockSharesOutstanding"),),
        (Componente("us-gaap", "CommonStockSharesOutstanding"),),
        # Aproximación de último recurso: es el promedio ponderado del
        # periodo, no un conteo puntual. Para el patrimonio introduce un error
        # pequeño, porque el número de acciones se mueve despacio dentro de un
        # trimestre, pero **no es el mismo dato** y conviene saberlo. Lo usa
        # al menos una empresa del universo que no publica el conteo puntual.
        (Componente("us-gaap", "WeightedAverageNumberOfSharesOutstandingBasic"),),
    ),
}

# --------------------------------------------------------------------------
# Fuentes externas
# --------------------------------------------------------------------------

#: Mapa de identificadores de la SEC. `cik_str` llega como entero y hay que
#: rellenarlo con ceros hasta 10 dígitos (D-06).
URL_MAPA_CIK: str = "https://www.sec.gov/files/company_tickers.json"

#: Plantilla del endpoint `companyconcept`. Se prefiere a `companyfacts` porque
#: cada respuesta pesa kilobytes en lugar de decenas de megabytes, y el
#: proyecto reside en OneDrive (D-02).
URL_CONCEPTO_SEC: str = (
    "https://data.sec.gov/api/xbrl/companyconcept/CIK{cik}/{taxonomia}/{etiqueta}.json"
)

#: Historial de presentaciones de una empresa. Lo usa el extractor de
#: calificaciones para localizar su último informe anual.
#:
#: **Solo trae las presentaciones recientes**, del orden del último millar de
#: documentos. Las anteriores viven en archivos paginados que esta misma
#: respuesta lista en `filings.files`, y hay que pedirlos aparte con
#: `URL_PAGINA_PRESENTACIONES_SEC`. Pasarlo por alto hacía imposible localizar
#: el informe anual vigente al inicio de la ventana del estudio.
URL_PRESENTACIONES_SEC: str = "https://data.sec.gov/submissions/CIK{cik}.json"

#: Página antigua del historial de presentaciones. El nombre del archivo sale
#: de `filings.files[].name` de la respuesta principal, y su contenido trae los
#: mismos arrays pero en la raíz, no bajo `filings.recent`.
URL_PAGINA_PRESENTACIONES_SEC: str = "https://data.sec.gov/submissions/{archivo}"

#: Plantilla del documento principal de una presentación en el archivo de
#: EDGAR. El CIK va **sin** ceros a la izquierda y el número de expediente
#: **sin** guiones, al contrario que en las demás rutas de la SEC.
URL_DOCUMENTO_EDGAR: str = (
    "https://www.sec.gov/Archives/edgar/data/{cik}/{expediente}/{documento}"
)

#: Serie de la tasa libre de riesgo a un año. Formato real verificado en D-11:
#: cabecera `observation_date,DGS1`, fechas ISO, valores en porcentaje y días
#: sin publicación como **cadena vacía**.
URL_TASA: str = "https://fred.stlouisfed.org/graph/fredgraph.csv?id=DGS1"

#: Nombre con el que se guarda la respuesta cruda de la tasa. Deliberadamente
#: agnóstico de la fuente: si la fuente cambiara, el nombre no quedaría
#: mintiendo. La fuente efectiva se registra en el manifiesto.
ARCHIVO_TASA_CRUDO: str = "tasa.csv"

#: Etiqueta de la fuente de la tasa, para el manifiesto de ejecución.
FUENTE_TASA: str = "FRED DGS1"

# --------------------------------------------------------------------------
# Fase 2: modelo Merton/KMV
# --------------------------------------------------------------------------

#: Primer día que se descarga para poder **calcular**, que es anterior al
#: primer día del estudio. El año previo es calentamiento de la ventana de
#: volatilidad: sin él, el primer año del estudio quedaría sin estimación
#: (FR-025, D-04 de la fase 2). No es parte del periodo publicado;
#: `VENTANA_INICIO` sigue marcando dónde empieza el estudio.
VENTANA_INICIO_CALCULO: date = date(2020, 11, 1)

#: Horizonte del modelo, en años. Fijado por la constitución.
HORIZONTE_ANIOS: float = 1.0

#: Días de cotización de un año, para anualizar. Se usa 252 y no 365 porque la
#: desviación típica se mide sobre días de mercado; con 365 se sobreestimaría
#: la volatilidad en torno a un 20 % (D-05 de la fase 2).
DIAS_COTIZACION_ANIO: int = 252

#: Retornos que entran en la ventana móvil de estimación. Coincide con
#: DIAS_COTIZACION_ANIO: la ventana es un año de retornos diarios.
VENTANA_VOLATILIDAD: int = 252

#: Tolerancia de convergencia de la volatilidad de activos, en términos
#: absolutos. Fijada por la constitución. Sobre una sigma del orden de 0,2 a
#: 1,0 equivale a unas cinco centésimas de punto porcentual.
TOLERANCIA_SIGMA: float = 1e-4

#: Tolerancia relativa de la inversión numérica de la ecuación de Merton.
#: Deliberadamente dos órdenes más estricta que TOLERANCIA_SIGMA para que la
#: verificación por sustitución mida el modelo y no el solucionador (FR-007).
TOLERANCIA_INVERSION: float = 1e-10

#: Tope de iteraciones de Vassalou-Xing antes de declarar no convergencia. La
#: convergencia típica llega en torno a ocho iteraciones, así que 50 deja un
#: factor seis de margen sin que una empresa patológica bloquee la ejecución.
ITERACIONES_MAXIMAS_SIGMA: int = 50

#: Volatilidad anualizada por debajo de la cual la estimación no se sostiene y
#: el día se descarta en lugar de producir una distancia al default enorme. Con
#: 1e-6 la distancia saldría del orden de 2e5 desviaciones típicas, un número
#: sin contenido económico. Está muy por encima del epsilon de la coma
#: flotante, que es 2.2e-16 (FR-012, D-08 de la fase 2).
UMBRAL_VOLATILIDAD_MINIMA: float = 1e-6

#: Fracción de días no convergidos a partir de la cual una empresa se marca no
#: apta y queda fuera de la fase 3 (FR-023).
FRACCION_MAXIMA_NO_CONVERGIDA: float = 0.05

#: Serie diaria de distancia al default y probabilidad de default.
ARCHIVO_DD_DIARIO: str = "dd_diario.parquet"

#: Nivel 1 del diagnóstico: un registro por día descartado y su motivo.
ARCHIVO_DESCARTES_MERTON: str = "descartes_merton.csv"

#: Nivel 2 del diagnóstico: un resumen por empresa, también las que fallaron.
ARCHIVO_DIAGNOSTICO_MERTON: str = "diagnostico_merton.csv"

#: Reorganizaciones societarias declaradas a mano. Un cambio de perímetro hace
#: que los precios previos correspondan a otra empresa, y la volatilidad de los
#: 252 días siguientes mezcle las dos (FR-026, FR-027).
ARCHIVO_REORGANIZACIONES: str = "reorganizaciones.csv"
