"""Jerarquía de excepciones de la fase 1.

El principio IV de la constitución exige que un fallo de datos sea **visible**:
nunca se sustituye un dato ausente por uno sintético en silencio. Un mensaje de
error sin contexto es apenas mejor que el silencio, así que las excepciones de
datos **rechazan construirse sin indicar a qué empresa y a qué fecha o periodo
se refieren**. No depende de recordarlo en cada `raise`.
"""

from __future__ import annotations


class ErrorDeDatos(Exception):
    """Base de todos los errores de datos de la fase 1.

    Args:
        mensaje: descripción del problema, en español.
        empresa: ticker o CIK afectado.
        cuando: fecha, periodo o rango afectado, en texto.

    Raises:
        ValueError: si la subclase exige contexto y no se indicó ni `empresa`
            ni `cuando`.
    """

    #: Si es True, no se puede lanzar sin indicar empresa o momento afectado.
    requiere_contexto: bool = True

    def __init__(
        self,
        mensaje: str,
        *,
        empresa: str | None = None,
        cuando: str | None = None,
    ) -> None:
        if self.requiere_contexto and not empresa and not cuando:
            raise ValueError(
                f"{type(self).__name__} necesita 'empresa' o 'cuando': "
                "un error de datos sin contexto no es accionable "
                f"(mensaje original: {mensaje!r})"
            )
        self.mensaje = mensaje
        self.empresa = empresa
        self.cuando = cuando
        super().__init__(self._componer())

    def _componer(self) -> str:
        """Arma el texto final con el contexto disponible."""
        partes = [self.mensaje]
        if self.empresa:
            partes.append(f"empresa={self.empresa}")
        if self.cuando:
            partes.append(f"cuando={self.cuando}")
        return " | ".join(partes)


class FuenteInaccesible(ErrorDeDatos):
    """La fuente no respondió, o se agotaron los reintentos.

    Se lanza tras consumir `config.REINTENTOS_MAXIMOS` ante errores 429 o 503,
    y también cuando la fuente de la tasa libre de riesgo no responde. **Nunca
    se devuelve un valor por defecto en su lugar** (FR-011).
    """


class DatoNoDisponible(ErrorDeDatos):
    """Ninguna etiqueta de la cadena devolvió datos para un concepto.

    Importa que sea una excepción y no una lista vacía: un vacío se confunde
    con "la empresa no tiene deuda", que es una afirmación muy distinta de "no
    se pudo averiguar su deuda" (FR-011).
    """


class ValorImposible(ErrorDeDatos):
    """Un valor viola una restricción del dominio.

    Deuda negativa, acciones en circulación menores o iguales a cero, o precio
    menor o igual a cero (FR-013).
    """


class ConfiguracionInvalida(ErrorDeDatos):
    """Falta configuración, o las entradas manuales no cumplen sus reglas.

    Cubre la ausencia de `SEC_USER_AGENT` y los incumplimientos de las tablas
    de `datos_entrada/`: número de empresas, reparto por categoría de rating,
    o registros sin fuente citada (FR-020).

    Es la única que admite lanzarse sin empresa ni fecha, porque un error de
    configuración puede no referirse a ninguna empresa concreta.
    """

    requiere_contexto = False
