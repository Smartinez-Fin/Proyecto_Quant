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
ETIQUETAS: dict[str, tuple[tuple[Componente, ...], ...]] = {
    "deuda_corto": (
        (Componente("us-gaap", "DebtCurrent"),),
        (Componente("us-gaap", "LongTermDebtCurrent"),),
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
    "deuda_largo": (
        (Componente("us-gaap", "LongTermDebtNoncurrent"),),
        (
            Componente("us-gaap", "LongTermDebt"),
            Componente("us-gaap", "LongTermDebtCurrent", signo=-1),
        ),
        (
            Componente("us-gaap", "LongTermDebtAndCapitalLeaseObligations"),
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
URL_PRESENTACIONES_SEC: str = "https://data.sec.gov/submissions/CIK{cik}.json"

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
