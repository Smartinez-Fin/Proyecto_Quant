# Contrato — API pública de la fase 2

**Fase 1 del plan** | **Fecha**: 2026-12-02 | **Plan**: [../plan.md](../plan.md)

Firmas que la fase expone. Todas las funciones llevan docstring en español y
type hints (principio V). **Importar cualquiera de estos módulos no descarga, no
escribe y no imprime** (FR-022).

---

## `src/formulas.py` — matemática pura

Sin pandas, sin fechas, sin entrada/salida. Acepta escalares o arrays de numpy y
devuelve lo mismo que recibe. Es el único módulo cuyas pruebas no necesitan
construir un panel.

**Los errores de dominio de este módulo son `ValueError`, no `ValorImposible`.**
Las excepciones de `src/errores.py` se niegan a construirse sin indicar empresa y
fecha, y aquí no hay ninguna de las dos: estas funciones no conocen fechas. Una
volatilidad nula llegando hasta ellas es un error de programación, no un dato.
Quien tiene el contexto es `src/merton.py`, y además FR-012 y FR-014 piden que
esos casos se traten como **días descartados con su motivo**, no como
excepciones que se propagan. `ValorImposible` sigue apareciendo en la fase, pero
lanzado desde `merton.py` y con empresa y fecha.

```python
def patrimonio_merton(
    valor_activos: FloatArray,
    punto_default: FloatArray,
    tasa: FloatArray,
    sigma_activos: FloatArray,
    horizonte: float = config.HORIZONTE_ANIOS,
) -> FloatArray:
    """Patrimonio implicado por la ecuacion de Merton.

    E = V*N(d1) - D*exp(-r*T)*N(d2)

    No usa fechas: opera sobre magnitudes del mismo instante.
    """


def delta_merton(
    valor_activos: FloatArray,
    punto_default: FloatArray,
    tasa: FloatArray,
    sigma_activos: FloatArray,
    horizonte: float = config.HORIZONTE_ANIOS,
) -> FloatArray:
    """Derivada del patrimonio respecto del valor de activos: N(d1).

    Es la delta de Black-Scholes. Estrictamente positiva, lo que garantiza
    que la ecuacion de Merton tiene solucion unica en V.
    """


def cotas_valor_activos(
    patrimonio: FloatArray,
    punto_default: FloatArray,
    tasa: FloatArray,
    horizonte: float = config.HORIZONTE_ANIOS,
) -> tuple[FloatArray, FloatArray]:
    """Intervalo cerrado que contiene con certeza el valor de activos.

    V pertenece a [E, E + D*exp(-r*T)]: la cota inferior sale de N(d1) <= 1
    y N(d2) >= 0, y la superior de que el patrimonio es una opcion de compra
    sobre los activos. No depende de sigma, asi que vale en toda iteracion.
    """


def resolver_valor_activos(
    patrimonio: FloatArray,
    punto_default: FloatArray,
    tasa: FloatArray,
    sigma_activos: float,
    horizonte: float = config.HORIZONTE_ANIOS,
    tolerancia: float = config.TOLERANCIA_INVERSION,
    iteraciones_maximas: int = 100,
) -> tuple[FloatArray, FloatArray]:
    """Invierte la ecuacion de Merton para obtener el valor de activos.

    Newton-Raphson salvaguardado y vectorizado: prueba el paso de Newton con
    derivada N(d1) y cae a biseccion dentro de las cotas cuando el candidato
    se sale del intervalo o no reduce el residuo. Converge siempre.

    Devuelve (valores, residuos), donde residuo es el error relativo de la
    verificacion por sustitucion |E(V) - E_obs| / E_obs (FR-007).
    """


def distancia_al_default(
    valor_activos: FloatArray,
    punto_default: FloatArray,
    deriva: FloatArray,
    sigma_activos: FloatArray,
    horizonte: float = config.HORIZONTE_ANIOS,
) -> FloatArray:
    """Distancia al default: [ln(V/D) + (mu - sigma^2/2)*T] / (sigma*sqrt(T)).

    PUEDE ser negativa: significa que los activos estan por debajo del punto
    de default, que es un resultado legitimo y no un error (FR-013).

    Lanza ValueError si sigma_activos queda por debajo del umbral minimo o si
    el punto de default no es positivo (FR-012, FR-014).
    """


def probabilidad_default(distancia: FloatArray) -> FloatArray:
    """Probabilidad de default: N(-DD). Medida ORDINAL, no calibrada (FR-016)."""
```

`FloatArray` es un alias de `numpy.ndarray | float` declarado en el módulo.

---

## `src/volatilidad.py` — estadísticos móviles

Es el único módulo que conoce fechas y ventanas, y por tanto **el único donde el
principio I se puede romper**. Cada función declara en su docstring qué fecha usa
como referencia temporal, como exige el principio I.

```python
def indices_ventana(
    fechas: Sequence[date],
    fecha_fin: date,
    ventana: int = config.VENTANA_VOLATILIDAD,
) -> slice | None:
    """Rebanada de la ventana de estimacion que TERMINA en fecha_fin.

    Referencia temporal: fecha_fin. La rebanada contiene ventana + 1
    observaciones, todas con fecha <= fecha_fin, de las que salen ventana
    log-retornos. Devuelve None si no hay suficientes observaciones previas.

    PRINCIPIO I: ningun indice devuelto corresponde a una fecha posterior a
    fecha_fin. Desplazar esta ventana un dia hacia el futuro DEBE hacer
    fallar las pruebas (SC-011).
    """


def saltos_de_cotizacion(fechas: Sequence[date]) -> IntArray:
    """Dias de cotizacion que abarca cada log-retorno consecutivo.

    Vale 1 cuando los dos dias son consecutivos en el calendario observado.
    Un valor mayor indica un hueco en la serie (FR-018).
    """


def log_retornos(valores: FloatArray) -> FloatArray:
    """Log-retornos de una serie: ln(x_t / x_{t-1}). Devuelve n-1 elementos."""


def volatilidad_anualizada(
    valores: FloatArray,
    saltos: IntArray | None = None,
) -> tuple[float, int]:
    """Desviacion tipica anualizada de los log-retornos de la serie.

    Normaliza cada retorno a equivalente de un dia dividiendo por raiz de su
    salto, porque bajo lognormalidad un retorno de Delta dias tiene varianza
    Delta*sigma^2 (FR-018, D-06). Anualiza con sqrt(252).

    Devuelve (sigma_anualizada, numero de retornos con salto > 1).
    """


def deriva_anualizada(
    valores: FloatArray,
    saltos: IntArray | None = None,
) -> float:
    """Media anualizada de los log-retornos de la serie.

    Normaliza cada retorno dividiendo por su salto, porque la media de un
    retorno de Delta dias es Delta*mu. Anualiza multiplicando por 252.
    """
```

---

## `src/iteracion.py` — bucle de Vassalou & Xing

Única parte con estado. Aislarla permite forzar la no convergencia sin datos
reales.

```python
class ResultadoIteracion(NamedTuple):
    """Resultado de la iteracion sobre una ventana de estimacion."""
    sigma_v: float
    valores: FloatArray
    mu: float
    iteraciones: int
    convergio: bool
    variacion_final: float
    residuo_maximo: float
    retornos_multidia: int


def sigma_inicial(
    sigma_patrimonio: float,
    patrimonio: float,
    punto_default: float,
) -> float:
    """Punto de partida de la iteracion: sigma_E * E / (E + D).

    Fijado por la constitucion. E y D son los del dia que se estima, es decir
    el ultimo de la ventana (D-10).
    """


def iterar_vassalou_xing(
    patrimonio: FloatArray,
    punto_default: FloatArray,
    tasa: FloatArray,
    sigma_patrimonio: float,
    saltos: IntArray | None = None,
    horizonte: float = config.HORIZONTE_ANIOS,
    tolerancia: float = config.TOLERANCIA_SIGMA,
    iteraciones_maximas: int = config.ITERACIONES_MAXIMAS_SIGMA,
) -> ResultadoIteracion:
    """Iteracion de Vassalou & Xing (2004) sobre una ventana de estimacion.

    Arranca en sigma_inicial, resuelve el valor de activos dia a dia de toda
    la ventana, recalcula sigma_V con los log-retornos de esa serie, y repite
    hasta que la variacion entre iteraciones queda por debajo de tolerancia.

    Si se agota iteraciones_maximas devuelve convergio=False y sigma_v=nan.
    NO devuelve la ultima aproximacion como si fuera el resultado (FR-010).

    Referencia temporal: toda la ventana es anterior o igual a su ultimo dia;
    esta funcion no conoce fechas y confia en que quien la llama le pase una
    ventana ya construida por volatilidad.indices_ventana.
    """
```

---

## `src/escritura.py` — escritura atómica *(auxiliar nuevo, extraído de la fase 1)*

```python
def escribir_atomico(ruta: Path, escribir: Callable[[Path], None]) -> None:
    """Escribe a un temporal y lo renombra, para no dejar archivos a medias."""
```

**Por qué se extrae**: `escribir_atomico` vive hoy en `src/data.py`. Que
`src/merton.py` lo importase de allí haría que `import src.merton` arrastrase
**yfinance** y todo el orquestador de descarga, acoplando la fase 2 a una
librería que no usa y violando el espíritu de FR-022. Se mueve a un auxiliar
plano y `data.py` lo importa de ahí. Es un cambio de una línea en la fase 1 y no
requiere enmienda de la constitución.

---

## `src/merton.py` — módulo público de la fase

```python
COLUMNAS_DD: tuple[str, ...]          # esquema de dd_diario.parquet
COLUMNAS_DESCARTE: tuple[str, ...]    # esquema del nivel 1 del diagnostico
COLUMNAS_RESUMEN: tuple[str, ...]     # esquema del nivel 2 del diagnostico
MOTIVOS: frozenset[str]               # catalogo cerrado de motivos de descarte


class ResultadoMerton(NamedTuple):
    """Lo que devuelve una ejecucion completa."""
    estimaciones: pd.DataFrame
    descartes: pd.DataFrame
    resumen: pd.DataFrame
    segundos: float


def cargar_panel(ruta: Path | None = None) -> pd.DataFrame:
    """Lee el panel diario extendido y valida su esquema y sus invariantes.

    Comprueba que trae en_ventana_estudio, que filed <= fecha en toda fila, y
    que el primer dia del estudio dispone de 252 retornos previos por ticker.
    Lanza ConfiguracionInvalida si el panel no sirve, en lugar de producir una
    serie silenciosamente incompleta (principio IV).
    """


def cargar_reorganizaciones(ruta: Path | None = None) -> pd.DataFrame:
    """Lee datos_entrada/reorganizaciones.csv y valida sus fuentes (FR-026).

    Si el archivo no existe devuelve un DataFrame vacio con el esquema
    correcto: la ausencia de reorganizaciones declaradas es un estado valido,
    pero queda registrada en el diagnostico para que no se confunda con
    "ninguna empresa tiene reorganizaciones".
    """


def estimar_empresa(
    panel_ticker: pd.DataFrame,
    ticker: str,
    ventana: int = config.VENTANA_VOLATILIDAD,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Serie diaria de distancia al default de una empresa y sus descartes.

    Referencia temporal: cada fila de salida esta fechada en el ultimo dia de
    su ventana de estimacion, y toda la informacion usada es anterior o igual
    a esa fecha.

    Devuelve (estimaciones, descartes). Solo estima los dias con
    en_ventana_estudio verdadero; el resto del panel es calentamiento.
    """


def resumir(
    estimaciones: pd.DataFrame,
    descartes: pd.DataFrame,
    panel: pd.DataFrame,
    reorganizaciones: pd.DataFrame,
) -> pd.DataFrame:
    """Nivel 2 del diagnostico: una fila por empresa, tambien las que fallaron.

    Aplica la regla de aptitud de FR-023: no apta si los dias no convergidos
    superan FRACCION_MAXIMA_NO_CONVERGIDA.
    """


def ejecutar(
    solo: Sequence[str] | None = None,
    panel: Path | None = None,
    ventana: int = config.VENTANA_VOLATILIDAD,
    escribir: bool = True,
) -> ResultadoMerton:
    """Estima el universo completo o el subconjunto indicado (FR-020).

    Con escribir=False no toca el disco, lo que permite probar la
    orquestacion entera sin efectos secundarios.
    """


def main(argv: Sequence[str] | None = None) -> int:
    """Punto de entrada de `python -m src.merton`. Devuelve codigo de salida."""
```

### Interfaz de línea de comandos

```text
python -m src.merton [--solo TICKER [TICKER ...]] [--panel RUTA] [--forzar]

  --solo    Estima solo esos tickers (FR-020). Por omision, el universo entero.
  --panel   Ruta alternativa al panel de entrada. Por omision, la de config.
  --forzar  Sobrescribe las salidas aunque ya existan.
```

Código de salida `0` si todas las empresas estimadas quedan aptas, `1` si alguna
queda no apta por FR-023. El resumen se imprime por pantalla al terminar, nunca
al importar.

---

## Cambios en módulos de la fase 1

Los tres los exige FR-025 y se hacen en su propia rama, con su propio pull
request, por tratarse de una fase ya cerrada.

```python
# src/config.py  — constante nueva, sin tocar las existentes
VENTANA_INICIO_CALCULO: date = date(2020, 11, 1)

# src/panel.py  — firma ampliada
def construir_panel(
    hechos: pd.DataFrame,
    precios: pd.DataFrame,
    divisiones: pd.DataFrame,
    tasas: pd.DataFrame,
    universo: pd.DataFrame,
    inicio: date | None = None,   # NUEVO: por omision VENTANA_INICIO_CALCULO
) -> pd.DataFrame:
    """...ahora incluye la columna booleana en_ventana_estudio."""

# src/cobertura.py  — mismo contrato, denominador restringido
def calcular_cobertura(
    panel: pd.DataFrame,
    universo: pd.DataFrame,
    hechos: pd.DataFrame,
    dias_mercado: int | None = None,
) -> pd.DataFrame:
    """...mide SOLO sobre las filas con en_ventana_estudio verdadero.

    Invariante de regresion: el resultado DEBE ser identico al de la fase 1
    cerrada (30 empresas aptas, 37.590 filas de estudio).
    """
```

---

## Excepciones

Se reutiliza `src/errores.py` de la fase 1 sin cambios:

| Excepción | Cuándo la lanza la fase 2 |
|---|---|
| `ConfiguracionInvalida` | el panel no trae las columnas esperadas, o el primer día del estudio no tiene 252 retornos previos |
| `ValorImposible` | `σ_V` por debajo del umbral, punto de default cero, o patrimonio no positivo. Lleva empresa y fecha en el contexto |
| `DatoNoDisponible` | falta `E`, `D` o `r_anual` en un día que debería tenerlos |

`FuenteInaccesible` **no** aparece en esta fase: no hay fuentes externas.
