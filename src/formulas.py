"""Matemática del modelo de Merton: valor de activos, distancia y probabilidad.

Módulo deliberadamente pobre: no conoce pandas, ni fechas, ni archivos. Acepta
escalares o arrays de numpy y devuelve lo mismo que recibe. Eso es lo que
permite comprobar el caso de referencia de la constitución sin construir un
panel, que es la única validación del proyecto contra un valor conocido de
antemano.

**Referencia temporal**: ninguna función de este módulo conoce fechas. Todas
operan sobre magnitudes del mismo instante, y es quien las llama el responsable
de que la ventana de la que salen sea anterior o igual al día estimado
(principio I). La frontera temporal vive en `src/volatilidad.py`.

**Por qué los errores son `ValueError` y no `ValorImposible`**: las excepciones
de `src/errores.py` se niegan a construirse sin indicar empresa y fecha, y aquí
no hay ninguna de las dos. Una volatilidad nula llegando hasta estas funciones
es un error de programación, no un dato: quien tiene el contexto es
`src/merton.py`, que además trata esos casos como días descartados con su motivo
(FR-012, FR-014) en lugar de dejar que una excepción se propague.
"""

from __future__ import annotations

import numpy as np
from scipy.special import ndtr

from src import config

#: Escalar o array de numpy. Las funciones públicas devuelven un `float` si
#: todas sus entradas eran escalares, y un array en cualquier otro caso.
FloatArray = np.ndarray | float


# --------------------------------------------------------------------------
# Validación de dominio
# --------------------------------------------------------------------------


def _validar_sigma(sigma_activos: np.ndarray) -> None:
    """Rechaza una volatilidad que haría indefinida la fórmula.

    El umbral no es cero sino `UMBRAL_VOLATILIDAD_MINIMA`: con una volatilidad
    anualizada de 1e-6 la distancia al default sale del orden de 2e5
    desviaciones típicas, que es un infinito disfrazado de número.
    """
    if not np.all(np.isfinite(sigma_activos)):
        raise ValueError("la volatilidad de activos tiene valores no finitos")
    if np.any(sigma_activos < config.UMBRAL_VOLATILIDAD_MINIMA):
        minimo = float(np.min(sigma_activos))
        raise ValueError(
            f"volatilidad de activos por debajo del umbral mínimo: "
            f"{minimo:.3e} < {config.UMBRAL_VOLATILIDAD_MINIMA:.3e}"
        )


def _validar_punto_default(punto_default: np.ndarray) -> None:
    """Rechaza un punto de default nulo o negativo.

    Con `D = 0` el cociente entre activos y deuda no está definido. Una empresa
    sin deuda en el balance no tiene una distancia al default infinita: tiene
    una distancia que este modelo no sabe calcular (FR-014).
    """
    if not np.all(np.isfinite(punto_default)):
        raise ValueError("el punto de default tiene valores no finitos")
    if np.any(punto_default <= 0.0):
        raise ValueError(
            f"punto de default no positivo: mínimo {float(np.min(punto_default)):.6g}"
        )


def _validar_positivo(valores: np.ndarray, nombre: str) -> None:
    """Rechaza valores nulos o negativos en una magnitud que debe ser positiva."""
    if not np.all(np.isfinite(valores)):
        raise ValueError(f"{nombre} tiene valores no finitos")
    if np.any(valores <= 0.0):
        raise ValueError(
            f"{nombre} no positivo: mínimo {float(np.min(valores)):.6g}"
        )


def _como_entrada(resultado: np.ndarray, *entradas: FloatArray) -> FloatArray:
    """Devuelve un `float` si todas las entradas eran escalares, si no un array."""
    if all(np.ndim(entrada) == 0 for entrada in entradas):
        return float(resultado)
    return resultado


# --------------------------------------------------------------------------
# Ecuación de Merton
# --------------------------------------------------------------------------


def _d1_d2_crudo(
    valor_activos: np.ndarray,
    punto_default: np.ndarray,
    tasa: np.ndarray,
    sigma_activos: np.ndarray,
    horizonte: float,
) -> tuple[np.ndarray, np.ndarray]:
    """`_d1_d2` sin validar las entradas, para el bucle de inversion.

    `resolver_valor_activos` valida una vez al entrar y despues itera. Volver a
    comprobar la finitud y el signo de los arrays en cada paso de Newton
    multiplicaba por tres el coste del camino caliente, que se recorre nueve
    millones de veces en una ejecucion completa.
    """
    desviacion = sigma_activos * np.sqrt(horizonte)
    d1 = (
        np.log(valor_activos / punto_default)
        + (tasa + 0.5 * sigma_activos**2) * horizonte
    ) / desviacion
    return d1, d1 - desviacion


def _patrimonio_crudo(
    valor_activos: np.ndarray,
    punto_default: np.ndarray,
    tasa: np.ndarray,
    sigma_activos: np.ndarray,
    horizonte: float,
) -> np.ndarray:
    """Patrimonio de Merton sin validar. Ver `patrimonio_merton`."""
    d1, d2 = _d1_d2_crudo(valor_activos, punto_default, tasa, sigma_activos, horizonte)
    return valor_activos * ndtr(d1) - punto_default * np.exp(
        -tasa * horizonte
    ) * ndtr(d2)


def _delta_crudo(
    valor_activos: np.ndarray,
    punto_default: np.ndarray,
    tasa: np.ndarray,
    sigma_activos: np.ndarray,
    horizonte: float,
) -> np.ndarray:
    """Derivada del patrimonio sin validar. Ver `delta_merton`."""
    d1, _ = _d1_d2_crudo(valor_activos, punto_default, tasa, sigma_activos, horizonte)
    return ndtr(d1)


def _d1_d2(
    valor_activos: np.ndarray,
    punto_default: np.ndarray,
    tasa: np.ndarray,
    sigma_activos: np.ndarray,
    horizonte: float,
) -> tuple[np.ndarray, np.ndarray]:
    """Términos `d1` y `d2` de la valoración de Merton.

    **Ojo con el signo de la varianza.** Aquí el término `σ²/2` va **sumando**
    en `d1`, porque esta es la fórmula de valoración y la deriva es la tasa
    libre de riesgo. En la distancia al default va **restando** y con `μ` en
    lugar de `r`. Confundir las dos es el error clásico de este modelo, y
    produce resultados plausibles pero equivocados.
    """
    desviacion = sigma_activos * np.sqrt(horizonte)
    d1 = (
        np.log(valor_activos / punto_default)
        + (tasa + 0.5 * sigma_activos**2) * horizonte
    ) / desviacion
    return d1, d1 - desviacion


def patrimonio_merton(
    valor_activos: FloatArray,
    punto_default: FloatArray,
    tasa: FloatArray,
    sigma_activos: FloatArray,
    horizonte: float = config.HORIZONTE_ANIOS,
) -> FloatArray:
    """Patrimonio implicado por la ecuación de Merton.

    `E = V·N(d1) − D·e^(−rT)·N(d2)`

    El patrimonio se interpreta como una opción de compra sobre los activos de
    la empresa, con precio de ejercicio igual al punto de default.

    Args:
        valor_activos: valor de mercado de los activos, `V`.
        punto_default: umbral de default KMV, `D`. Debe ser positivo.
        tasa: tasa libre de riesgo anual, `r`. Puede ser negativa (FR-019).
        sigma_activos: volatilidad anualizada de los activos, `σ_V`.
        horizonte: horizonte en años, `T`.

    Returns:
        El patrimonio implicado, con la misma forma que las entradas.

    Raises:
        ValueError: si el punto de default no es positivo, si el valor de
            activos no es positivo, o si la volatilidad queda por debajo del
            umbral mínimo.
    """
    v, d, r, s = _arrays(valor_activos, punto_default, tasa, sigma_activos)
    _validar_positivo(v, "el valor de activos")
    _validar_punto_default(d)
    _validar_sigma(s)

    d1, d2 = _d1_d2(v, d, r, s, horizonte)
    resultado = v * ndtr(d1) - d * np.exp(-r * horizonte) * ndtr(d2)
    return _como_entrada(
        resultado, valor_activos, punto_default, tasa, sigma_activos
    )


def delta_merton(
    valor_activos: FloatArray,
    punto_default: FloatArray,
    tasa: FloatArray,
    sigma_activos: FloatArray,
    horizonte: float = config.HORIZONTE_ANIOS,
) -> FloatArray:
    """Derivada del patrimonio respecto del valor de activos: `N(d1)`.

    Es la delta de Black-Scholes. Al ser estrictamente positiva, garantiza que
    el patrimonio es estrictamente creciente en el valor de activos y por tanto
    que la ecuación de Merton tiene **solución única** en `V`. Es también la
    derivada que usa `resolver_valor_activos`, que así no necesita aproximarla
    numéricamente.
    """
    v, d, r, s = _arrays(valor_activos, punto_default, tasa, sigma_activos)
    _validar_positivo(v, "el valor de activos")
    _validar_punto_default(d)
    _validar_sigma(s)

    d1, _ = _d1_d2(v, d, r, s, horizonte)
    return _como_entrada(
        ndtr(d1), valor_activos, punto_default, tasa, sigma_activos
    )


def cotas_valor_activos(
    patrimonio: FloatArray,
    punto_default: FloatArray,
    tasa: FloatArray,
    horizonte: float = config.HORIZONTE_ANIOS,
) -> tuple[FloatArray, FloatArray]:
    """Intervalo cerrado que contiene con certeza el valor de activos.

    `V ∈ [E, E + D·e^(−rT)]`

    La cota inferior sale de que `N(d1) ≤ 1` y `N(d2) ≥ 0`, de donde `E ≤ V`.
    La superior, de que el patrimonio es una opción de compra y por tanto vale
    al menos su valor intrínseco: `E ≥ V − D·e^(−rT)`.

    Las dos cotas **no dependen de la volatilidad**, así que siguen siendo
    válidas en todas las iteraciones de Vassalou-Xing aunque `σ_V` cambie. Eso
    es lo que permite usar bisección como red de seguridad sin recalcular nada.

    Returns:
        La pareja `(inferior, superior)`.
    """
    e, d, r = _arrays(patrimonio, punto_default, tasa)
    _validar_positivo(e, "el patrimonio")
    if np.any(d < 0.0):
        raise ValueError("el punto de default no puede ser negativo")

    inferior = e
    superior = e + d * np.exp(-r * horizonte)
    return (
        _como_entrada(inferior, patrimonio, punto_default, tasa),
        _como_entrada(superior, patrimonio, punto_default, tasa),
    )


def resolver_valor_activos(
    patrimonio: FloatArray,
    punto_default: FloatArray,
    tasa: FloatArray,
    sigma_activos: float,
    horizonte: float = config.HORIZONTE_ANIOS,
    tolerancia: float = config.TOLERANCIA_INVERSION,
    iteraciones_maximas: int = 100,
) -> tuple[np.ndarray, np.ndarray]:
    """Invierte la ecuación de Merton para despejar el valor de activos.

    Newton-Raphson **salvaguardado y vectorizado**: resuelve todos los días de
    una ventana a la vez. En cada paso prueba el salto de Newton con la derivada
    exacta `N(d1)` y, si el candidato se sale del intervalo garantizado por
    `cotas_valor_activos` o no reduce el residuo, aplica un paso de bisección en
    su lugar.

    El salvaguardado no es un lujo: `N(d1)` se anula por desbordamiento cuando
    el valor de activos queda muy por debajo del punto de default, y Newton puro
    dividiría por cero **justo en las empresas en estrés**, que son las que este
    proyecto quiere medir.

    Como la bisección reduce el intervalo a la mitad en cada paso, el método
    converge siempre; Newton solo hace que converja en ~5 pasos en lugar de ~50.

    Args:
        patrimonio: patrimonio observado de cada día, `E`.
        punto_default: umbral de default de cada día, `D`.
        tasa: tasa libre de riesgo de cada día, `r`.
        sigma_activos: volatilidad de activos, común a toda la ventana.
        horizonte: horizonte en años.
        tolerancia: error relativo máximo admitido en la verificación por
            sustitución, `|E(V) − E_obs| / E_obs`.
        iteraciones_maximas: tope de pasos del solucionador.

    Returns:
        La pareja `(valores, residuos)`, donde `residuos` es el error relativo
        de la verificación por sustitución que exige FR-007. Siempre arrays,
        aunque las entradas sean escalares, porque quien llama necesita el
        residuo elemento a elemento.
    """
    e, d, r = (np.array(x, dtype=float) for x in _arrays(patrimonio, punto_default, tasa))
    s = np.asarray(sigma_activos, dtype=float)
    _validar_positivo(e, "el patrimonio")
    _validar_punto_default(d)
    _validar_sigma(s)

    bajo, superior = cotas_valor_activos(e, d, r, horizonte)
    bajo = np.array(np.broadcast_to(bajo, e.shape), dtype=float)
    alto = np.array(np.broadcast_to(superior, e.shape), dtype=float)

    # Se arranca en el punto medio del intervalo. No se usa `E + D` porque con
    # tasa positiva ese punto queda FUERA de la cota superior `E + D·e^(−rT)`.
    valor = 0.5 * (bajo + alto)

    for _ in range(iteraciones_maximas):
        modelo = _patrimonio_crudo(valor, d, r, s, horizonte)
        residuo = modelo - e
        relativo = np.abs(residuo) / e
        if np.all(relativo < tolerancia):
            return valor, relativo

        # El signo del residuo dice de qué lado está la raíz: si el patrimonio
        # modelado sale por encima del observado, el valor de activos probado
        # era demasiado alto.
        alto = np.where(residuo > 0.0, valor, alto)
        bajo = np.where(residuo <= 0.0, valor, bajo)

        derivada = _delta_crudo(valor, d, r, s, horizonte)
        with np.errstate(divide="ignore", invalid="ignore"):
            candidato = np.where(derivada > 0.0, valor - residuo / derivada, np.nan)

        usable = np.isfinite(candidato) & (candidato > bajo) & (candidato < alto)
        valor = np.where(usable, candidato, 0.5 * (bajo + alto))

    modelo = _patrimonio_crudo(valor, d, r, s, horizonte)
    relativo = np.abs(modelo - e) / e
    return valor, relativo


# --------------------------------------------------------------------------
# Distancia al default y probabilidad
# --------------------------------------------------------------------------


def distancia_al_default(
    valor_activos: FloatArray,
    punto_default: FloatArray,
    deriva: FloatArray,
    sigma_activos: FloatArray,
    horizonte: float = config.HORIZONTE_ANIOS,
) -> FloatArray:
    """Distancia al default, en desviaciones típicas.

    `DD = [ln(V/D) + (μ − σ_V²/2)·T] / (σ_V·√T)`

    Mide cuántas desviaciones típicas le faltan a los activos para caer por
    debajo del punto de default al horizonte dado.

    **PUEDE ser negativa, y eso no es un error**: significa que los activos ya
    están por debajo del punto de default, que es el resultado correcto y
    justamente la información que interesa de una empresa en dificultades
    (FR-013). Cualquier intento de truncarla en cero destruiría esa señal.

    Nótese que la fórmula es `d2` de la valoración con `μ` en el lugar de `r`.
    El término de varianza va **restando**, al contrario que en `_d1_d2`.

    Args:
        valor_activos: valor de mercado de los activos, `V`.
        punto_default: umbral de default KMV, `D`.
        deriva: deriva anualizada, `μ`. Con `μ = r` se obtiene la convención de
            KMV, que aísla el apalancamiento del rendimiento pasado (FR-017).
        sigma_activos: volatilidad anualizada de los activos.
        horizonte: horizonte en años.

    Raises:
        ValueError: si la volatilidad queda por debajo del umbral mínimo
            (FR-012), si el punto de default no es positivo (FR-014), o si el
            valor de activos no es positivo.
    """
    v, d, mu, s = _arrays(valor_activos, punto_default, deriva, sigma_activos)
    _validar_positivo(v, "el valor de activos")
    _validar_punto_default(d)
    _validar_sigma(s)

    resultado = (np.log(v / d) + (mu - 0.5 * s**2) * horizonte) / (
        s * np.sqrt(horizonte)
    )
    return _como_entrada(
        resultado, valor_activos, punto_default, deriva, sigma_activos
    )


def probabilidad_default(distancia: FloatArray) -> FloatArray:
    """Probabilidad de default: `PD = N(−DD)`.

    **Medida ordinal**, no una probabilidad calibrada. Sirve para ordenar
    empresas por riesgo, no para afirmar que una empresa tiene un 3 % de
    probabilidad de impagar (FR-016, y limitación declarada en el README).

    En doble precisión `N(−DD)` no se desborda a cero hasta `DD ≈ 38`, muy por
    encima del rango que alcanza este universo, así que el resultado es siempre
    estrictamente positivo y el ordenamiento se conserva.
    """
    dd = np.asarray(distancia, dtype=float)
    if not np.all(np.isfinite(dd)):
        raise ValueError("la distancia al default tiene valores no finitos")
    return _como_entrada(ndtr(-dd), distancia)


# --------------------------------------------------------------------------
# Auxiliar de difusión
# --------------------------------------------------------------------------


def _arrays(*entradas: FloatArray) -> tuple[np.ndarray, ...]:
    """Difunde las entradas a una forma común y las devuelve como arrays.

    Permite mezclar escalares con arrays —la volatilidad es común a toda la
    ventana mientras el patrimonio cambia cada día— sin que quien llama tenga
    que repetir el escalar.
    """
    return tuple(
        np.asarray(x, dtype=float)
        for x in np.broadcast_arrays(*(np.asarray(e, dtype=float) for e in entradas))
    )
