"""Cliente de la API XBRL de la SEC, con limitador de peticiones.

Respeta el principio IV de la constitución: identificación obligatoria ante la
fuente, límite de peticiones respetado, y fallos que se propagan en lugar de
convertirse en datos ausentes silenciosos.

El transporte HTTP se inyecta como función, de modo que las pruebas no tocan la
red (D-10). El cliente **no escribe en disco**: persistir las respuestas crudas
es trabajo del orquestador.
"""

from __future__ import annotations

import json
import time
from typing import Callable

from src import config
from src.config import Componente
from src.errores import (
    ConfiguracionInvalida,
    DatoNoDisponible,
    FuenteInaccesible,
)
from src.modelos import Hecho, hechos_desde_respuesta

#: Un transporte recibe la URL y el User-Agent, y devuelve código y cuerpo.
#: Modelarlo así, y no con objetos de `requests`, permite que una prueba pase
#: una función de una línea.
Descargador = Callable[[str, str], "tuple[int, bytes]"]

#: Códigos que significan "vuelve a intentarlo", no "esto no existe".
CODIGOS_REINTENTABLES = (429, 500, 502, 503, 504)


def descargador_requests(url: str, user_agent: str) -> tuple[int, bytes]:
    """Transporte real, con `requests`. Se usa cuando no se inyecta otro."""
    import requests

    respuesta = requests.get(url, headers={"User-Agent": user_agent}, timeout=30)
    return respuesta.status_code, respuesta.content


class Limitador:
    """Garantiza un intervalo mínimo entre peticiones consecutivas.

    El reloj y la espera se inyectan para que las pruebas puedan comprobar
    cuánto se esperaría **sin esperar de verdad**: con `time.sleep` real, cada
    prueba del limitador tardaría segundos y la suite se volvería lenta.
    """

    def __init__(
        self,
        peticiones_por_segundo: float = config.PETICIONES_POR_SEGUNDO,
        reloj: Callable[[], float] = time.monotonic,
        esperar: Callable[[float], None] = time.sleep,
    ) -> None:
        if peticiones_por_segundo <= 0:
            raise ConfiguracionInvalida(
                f"peticiones_por_segundo debe ser positivo, no {peticiones_por_segundo}"
            )
        self.intervalo = 1.0 / peticiones_por_segundo
        self._reloj = reloj
        self._esperar = esperar
        self._ultima: float | None = None

    def esperar_turno(self) -> float:
        """Espera lo necesario y devuelve los segundos esperados."""
        ahora = self._reloj()
        if self._ultima is None:
            self._ultima = ahora
            return 0.0

        transcurrido = ahora - self._ultima
        pendiente = self.intervalo - transcurrido
        if pendiente > 0:
            self._esperar(pendiente)
            self._ultima = self._reloj()
            return pendiente

        self._ultima = ahora
        return 0.0


class ClienteSEC:
    """Acceso a `companyconcept` y al mapa de identificadores de la SEC."""

    def __init__(
        self,
        user_agent: str,
        limitador: Limitador,
        descargar: Descargador,
        reintentos: int = config.REINTENTOS_MAXIMOS,
        esperar: Callable[[float], None] = time.sleep,
    ) -> None:
        self.user_agent = user_agent
        self._limitador = limitador
        self._descargar = descargar
        self._reintentos = reintentos
        self._esperar = esperar
        self._mapa_cik: dict[str, str] | None = None
        #: Anomalías encontradas que no justifican abortar, pero que el informe
        #: de cobertura debe reportar. Nunca se descarta nada en silencio.
        self.avisos: list[str] = []

    # -- Acceso HTTP -------------------------------------------------------

    def _pedir(self, url: str) -> tuple[int, bytes]:
        """Hace una petición respetando el límite, con reintentos.

        Returns:
            El código y el cuerpo. Un 404 se devuelve tal cual: significa que
            la empresa no reporta esa etiqueta, que es normal (D-02).

        Raises:
            FuenteInaccesible: si se agotan los reintentos ante un código
                reintentable, o ante cualquier otro código inesperado.
        """
        espera = 1.0
        for intento in range(1, self._reintentos + 1):
            self._limitador.esperar_turno()
            codigo, cuerpo = self._descargar(url, self.user_agent)

            if codigo == 200 or codigo == 404:
                return codigo, cuerpo

            if codigo in CODIGOS_REINTENTABLES:
                if intento == self._reintentos:
                    raise FuenteInaccesible(
                        f"la SEC devolvio {codigo} tras {self._reintentos} "
                        f"intentos",
                        cuando=url,
                    )
                self._esperar(espera)
                espera *= 2
                continue

            raise FuenteInaccesible(
                f"la SEC devolvio un codigo inesperado {codigo}", cuando=url
            )

        raise FuenteInaccesible(  # pragma: no cover - inalcanzable
            "se agotaron los reintentos", cuando=url
        )

    def obtener(self, url: str) -> tuple[int, bytes]:
        """Pide cualquier URL de la SEC respetando el límite y los reintentos.

        Existe para que otros módulos que consulten la SEC —como el extractor
        de calificaciones— pasen por **el mismo limitador** en lugar de abrir
        su propio canal. Si cada módulo pidiera por su cuenta, el límite de 10
        peticiones por segundo se incumpliría sin que nadie lo notara
        (FR-010).
        """
        return self._pedir(url)

    # -- Identificadores ---------------------------------------------------

    def resolver_cik(self, ticker: str) -> str:
        """Devuelve el CIK de 10 dígitos de un ticker.

        Raises:
            DatoNoDisponible: si el ticker no está en el mapa de la SEC. **No
                se devuelve un valor vacío**: un ticker desconocido suele ser
                una errata, y silenciarla arruinaría los datos de esa empresa.
            FuenteInaccesible: si el mapa no se puede descargar.
        """
        if self._mapa_cik is None:
            codigo, cuerpo = self._pedir(config.URL_MAPA_CIK)
            if codigo != 200:
                raise FuenteInaccesible(
                    f"no se pudo descargar el mapa de identificadores "
                    f"(codigo {codigo})",
                    cuando=config.URL_MAPA_CIK,
                )
            crudo = json.loads(cuerpo)
            self._mapa_cik = {
                str(fila["ticker"]).upper(): str(fila["cik_str"]).zfill(10)
                for fila in crudo.values()
            }

        cik = self._mapa_cik.get(ticker.upper())
        if cik is None:
            raise DatoNoDisponible(
                "el ticker no aparece en el mapa de identificadores de la SEC",
                empresa=ticker,
            )
        return cik

    # -- Hechos contables --------------------------------------------------

    def _pedir_etiqueta(
        self, cik: str, componente: Componente, concepto: str
    ) -> list[Hecho] | None:
        """Pide una etiqueta. Devuelve `None` si la empresa no la reporta."""
        url = config.URL_CONCEPTO_SEC.format(
            cik=cik, taxonomia=componente.taxonomia, etiqueta=componente.etiqueta
        )
        codigo, cuerpo = self._pedir(url)
        if codigo == 404:
            return None
        return hechos_desde_respuesta(json.loads(cuerpo), concepto)

    def obtener_hechos(self, cik: str, concepto: str) -> list[Hecho]:
        """Devuelve los hechos de un concepto, recorriendo la cadena de D-02.

        Prueba los candidatos de `config.ETIQUETAS[concepto]` en orden y usa el
        primero cuyas etiquetas estén **todas** disponibles. Cada hecho lleva
        anotada la etiqueta de la que salió, para que la cadena sea auditable
        (FR-011).

        Un 404 no es un error: significa que la empresa no reporta esa
        etiqueta, lo que es normal y esperable (verificado en D-02:
        `ShortTermBorrowings` devuelve 404 en NVIDIA).

        Raises:
            ConfiguracionInvalida: si el concepto no está en la configuración.
            DatoNoDisponible: si **ningún** candidato de la cadena devolvió
                datos. Importa que sea una excepción y no una lista vacía: un
                vacío se confunde con "la empresa no tiene deuda", que es una
                afirmación muy distinta de "no se pudo averiguar su deuda".
            FuenteInaccesible: si la fuente falla de forma reintentable.
        """
        candidatos = config.ETIQUETAS.get(concepto)
        if not candidatos:
            raise ConfiguracionInvalida(
                f"el concepto {concepto!r} no esta en config.ETIQUETAS"
            )

        intentados: list[str] = []
        for candidato in candidatos:
            partes: list[tuple[Componente, list[Hecho]]] = []
            completo = True
            for componente in candidato:
                hechos = self._pedir_etiqueta(cik, componente, concepto)
                if hechos is None:
                    completo = False
                    intentados.append(f"{componente.nombre} (404)")
                    break
                partes.append((componente, hechos))
            if not completo:
                continue

            combinados = self._combinar(partes, cik, concepto)
            if combinados:
                return combinados
            intentados.append(
                " y ".join(c.nombre for c, _ in partes) + " (sin periodos comunes)"
            )

        raise DatoNoDisponible(
            f"ninguna etiqueta de la cadena de {concepto!r} devolvio datos; "
            f"se intento: {', '.join(intentados)}",
            empresa=cik,
            cuando=concepto,
        )

    def _combinar(
        self,
        partes: list[tuple[Componente, list[Hecho]]],
        cik: str,
        concepto: str,
    ) -> list[Hecho]:
        """Combina los componentes de un candidato aplicando sus signos.

        Los componentes se alinean por `(end, accn)`, es decir **mismo periodo
        y mismo informe**. Alinear solo por periodo podría sumar cifras
        procedentes de informes distintos, lo que daría un total que nunca
        existió en ningún balance.

        Los periodos presentes en unos componentes y no en otros no se pueden
        combinar. No se descartan en silencio: se cuentan en `self.avisos`
        para que el informe de cobertura los reporte (FR-011, FR-015).
        """
        if len(partes) == 1:
            componente, hechos = partes[0]
            if componente.signo == 1:
                return hechos
            return [h._replace(valor=h.valor * componente.signo) for h in hechos]

        indices = [
            {(h.end, h.accn): h for h in hechos} for _, hechos in partes
        ]
        comunes = set(indices[0])
        for indice in indices[1:]:
            comunes &= set(indice)

        descartados = sum(len(set(i) - comunes) for i in indices)
        if descartados:
            self.avisos.append(
                f"{cik}/{concepto}: {descartados} periodo(s) sin pareja al "
                f"combinar {' y '.join(c.nombre for c, _ in partes)}"
            )

        etiqueta = " ".join(
            ("+ " if c.signo > 0 else "- ") + c.nombre for c, _ in partes
        ).lstrip("+ ")

        combinados: list[Hecho] = []
        for clave in sorted(comunes):
            total = sum(
                indice[clave].valor * componente.signo
                for (componente, _), indice in zip(partes, indices)
            )
            base = indices[0][clave]
            combinados.append(base._replace(valor=float(total), etiqueta=etiqueta))
        return combinados


def crear_cliente(
    user_agent: str,
    peticiones_por_segundo: float = config.PETICIONES_POR_SEGUNDO,
    descargar: Descargador | None = None,
    esperar: Callable[[float], None] = time.sleep,
) -> ClienteSEC:
    """Construye un cliente de la SEC.

    Args:
        user_agent: nombre y correo de contacto. **Obligatorio y primero**: la
            firma hace imposible construir el cliente sin él, de modo que
            incumplir FR-009 por descuido no es posible.
        peticiones_por_segundo: objetivo de ritmo. El límite de la SEC es 10 y
            la configuración usa 8 para dejar margen.
        descargar: transporte inyectable. Si es `None`, usa `requests`.
        esperar: función de espera, inyectable para las pruebas.

    Raises:
        ConfiguracionInvalida: si el User-Agent está vacío. La SEC bloquea a
            los clientes no identificados, así que es mejor fallar aquí que
            recibir un bloqueo a mitad de la descarga.
    """
    if not user_agent or not user_agent.strip():
        raise ConfiguracionInvalida(
            "el User-Agent de la SEC esta vacio; se lee de SEC_USER_AGENT "
            "en .env y la SEC bloquea a los clientes no identificados"
        )
    return ClienteSEC(
        user_agent=user_agent,
        limitador=Limitador(
            peticiones_por_segundo=peticiones_por_segundo, esperar=esperar
        ),
        descargar=descargar or descargador_requests,
        esperar=esperar,
    )
