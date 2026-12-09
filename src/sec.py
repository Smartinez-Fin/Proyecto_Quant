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
from datetime import date, timedelta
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
        """Devuelve los hechos de un concepto combinando la cadena de D-02.

        La selección tiene **dos niveles**, y no uno:

        1. **Etiqueta primaria.** Se prueban todos los candidatos de
           `config.ETIQUETAS[concepto]` y se elige el que cubre más días de la
           ventana según `_dias_cubiertos`, con el orden de la cadena como
           desempate. Así gana la etiqueta que de verdad describe la empresa a
           lo largo del periodo, y no la primera que devuelva algo.
        2. **Relleno por periodo.** Los periodos que la primaria no tiene se
           toman de los demás candidatos, en orden de prioridad de la cadena.

        El segundo nivel hace falta porque **hay empresas que cambian de
        etiqueta a mitad del periodo**: Coca-Cola usa `LongTermDebtNoncurrent`
        hasta marzo de 2024 y después deja de usarla, y ninguna etiqueta suya
        cubre la ventana completa. Con una sola etiqueta por empresa, su deuda
        se quedaba congelada en 2024.

        El relleno es deliberadamente **subsidiario y no automático**: mezclar
        etiquetas con semántica distinta —`LongTermDebtNoncurrent` no incluye
        los arrendamientos financieros y `LongTermDebtAndCapitalLeaseObligations`
        sí— produce un salto de deuda que parecería un evento de crédito sin
        serlo. Por eso cada cambio de etiqueta queda registrado en `self.avisos`
        con su salto medido, en lugar de aplicarse en silencio.

        Cada hecho lleva anotada la etiqueta de la que salió, de modo que la
        mezcla es auditable fila a fila (FR-011).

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
        #: (prioridad en la cadena, nombre, hechos, días cubiertos)
        disponibles: list[tuple[int, str, list[Hecho], int]] = []

        for prioridad, candidato in enumerate(candidatos):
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

            nombre = " y ".join(c.nombre for c, _ in partes)
            combinados = self._combinar(partes, cik, concepto)
            if not combinados:
                intentados.append(f"{nombre} (sin periodos comunes)")
                continue

            negativos = self._negativos(combinados, concepto)
            if negativos:
                # El candidato se descarta, no el dato. Una resta que da un
                # valor imposible demuestra que la identidad contable en la que
                # se apoya no se cumple en esta empresa.
                intentados.append(f"{nombre} ({negativos} valores negativos)")
                self.avisos.append(
                    f"{cik}/{concepto}: se descarto {nombre} porque produce "
                    f"{negativos} valor(es) negativo(s); la identidad contable "
                    f"que supone no se cumple en esta empresa"
                )
                continue

            dias = _dias_cubiertos(combinados)
            intentados.append(f"{nombre} ({dias} dias)")
            disponibles.append((prioridad, nombre, combinados, dias))

        if not disponibles:
            raise DatoNoDisponible(
                f"ninguna etiqueta de la cadena de {concepto!r} devolvio datos; "
                f"se intento: {', '.join(intentados)}",
                empresa=cik,
                cuando=concepto,
            )

        # Nivel 1: la primaria es la de mayor cobertura; a igualdad, la
        # preferida por el orden de la cadena.
        primaria = max(disponibles, key=lambda c: (c[3], -c[0]))
        if primaria[0] != 0:
            self.avisos.append(
                f"{cik}/{concepto}: se uso {primaria[1]} como etiqueta "
                f"principal, con {primaria[3]} dias de ventana cubiertos, por "
                f"delante de las preferidas. Candidatos: {', '.join(intentados)}"
            )

        # Nivel 2: el resto rellena solo los periodos que a la primaria le
        # faltan, en orden de prioridad de la cadena. Solo para los conceptos
        # cuyos candidatos miden lo mismo (`config.CONCEPTOS_CON_RELLENO`): en
        # las acciones, rellenar mezclaría un conteo puntual con un promedio del
        # periodo y haría saltar el patrimonio sin motivo económico.
        if concepto in config.CONCEPTOS_CON_RELLENO:
            resto = sorted(
                (c for c in disponibles if c is not primaria), key=lambda c: c[0]
            )
        else:
            resto = []

        seleccion: dict[date, list[Hecho]] = {}
        origen: dict[date, str] = {}
        for _, nombre, hechos, _ in [primaria, *resto]:
            for fin, grupo in _agrupar_por_periodo(hechos).items():
                if fin not in seleccion:
                    seleccion[fin] = grupo
                    origen[fin] = nombre

        rellenados = [f for f, n in origen.items() if n != primaria[1]]
        if rellenados:
            self._avisar_cambios_de_etiqueta(
                cik, concepto, seleccion, origen, primaria[1], rellenados
            )

        return sorted(
            (h for grupo in seleccion.values() for h in grupo),
            key=lambda h: (h.end, h.filed, h.accn),
        )

    def _avisar_cambios_de_etiqueta(
        self,
        cik: str,
        concepto: str,
        seleccion: dict[date, list[Hecho]],
        origen: dict[date, str],
        primaria: str,
        rellenados: list[date],
    ) -> None:
        """Registra los periodos rellenados y el salto de valor en cada cambio.

        Un cambio de etiqueta entre dos periodos consecutivos mueve el valor por
        una razón contable y no económica. Si no se registra, ese movimiento se
        lee como una emisión o una amortización de deuda que nunca ocurrió. Es
        el mismo peligro que `splits.saltos_sospechosos` vigila en las acciones.
        """
        self.avisos.append(
            f"{cik}/{concepto}: {len(rellenados)} periodo(s) rellenados con "
            f"etiquetas distintas de la principal ({primaria}) porque esta no "
            f"los publica: {', '.join(sorted(f.isoformat() for f in rellenados))}"
        )

        periodos = sorted(seleccion)
        for anterior, siguiente in zip(periodos, periodos[1:]):
            if origen[anterior] == origen[siguiente]:
                continue
            valor_anterior = max(
                seleccion[anterior], key=lambda h: (h.filed, h.accn)
            ).valor
            valor_siguiente = max(
                seleccion[siguiente], key=lambda h: (h.filed, h.accn)
            ).valor
            if valor_anterior:
                salto = abs(valor_siguiente - valor_anterior) / abs(valor_anterior)
                medida = f"{salto:.1%}"
            else:
                medida = "sin referencia (el valor anterior era cero)"
            self.avisos.append(
                f"{cik}/{concepto}: cambio de etiqueta entre {anterior} y "
                f"{siguiente} ({origen[anterior]} -> {origen[siguiente]}), "
                f"con un salto de valor de {medida}. Revisar que no se lea "
                f"como un evento de credito"
            )

    @staticmethod
    def _negativos(hechos: list[Hecho], concepto: str) -> int:
        """Cuántos valores de un concepto que no admite negativos lo son.

        Devuelve cero para los conceptos que sí pueden ser negativos, de modo
        que la comprobación no se aplique donde no corresponde.
        """
        if concepto not in config.CONCEPTOS_NO_NEGATIVOS:
            return 0
        return sum(1 for h in hechos if h.valor < 0)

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


#: Antigüedad máxima admisible de un balance para considerarlo vigente. Un
#: dato de hace más de un año y pico no describe la empresa de hoy.
ANTIGUEDAD_MAXIMA = timedelta(days=400)


def _dias_cubiertos(hechos: list[Hecho]) -> int:
    """Días de la ventana con un hecho **vigente y no obsoleto**.

    Cada hecho cubre los días que van desde su publicación hasta su periodo de
    cierre más el margen de antigüedad: antes de `filed` no existía todavía
    (principio I) y pasado `end + ANTIGUEDAD_MAXIMA` ya no describe la empresa.
    La medida es la **unión** de esos intervalos recortada a la ventana.

    Las tres versiones anteriores de esta medida fallaron, y cada una enseñó
    algo:

    - **Contar hechos** premia a la etiqueta más republicada, porque cada
      informe repite los periodos anteriores como comparativos.
    - **Contar periodos distintos** premia a la etiqueta con cobertura reciente
      densa frente a la que empieza antes. Coca-Cola perdía así su etiqueta
      buena, que arranca en 2021, a manos de otra que arranca en 2023.
    - **Medir el tramo** entre la primera publicación y el último periodo medía
      **alcance y no densidad**: con un hecho en 2009 y otro en 2026 puntuaba la
      ventana entera aunque hubiera un hueco de quince años en medio. Así es
      como la deuda de FedEx de 2010 pasó por vigente hasta 2026.

    La unión de intervalos es inmune a las tres, porque un hueco en los datos
    produce un hueco en la unión.
    """
    intervalos: list[tuple[date, date]] = []
    for hecho in hechos:
        inicio = max(config.VENTANA_INICIO, hecho.filed)
        fin = min(config.VENTANA_FIN, hecho.end + ANTIGUEDAD_MAXIMA)
        if fin >= inicio:
            intervalos.append((inicio, fin))
    if not intervalos:
        return 0

    intervalos.sort()
    total = 0
    actual_inicio, actual_fin = intervalos[0]
    for inicio, fin in intervalos[1:]:
        if inicio <= actual_fin + timedelta(days=1):
            actual_fin = max(actual_fin, fin)
        else:
            total += (actual_fin - actual_inicio).days + 1
            actual_inicio, actual_fin = inicio, fin
    return total + (actual_fin - actual_inicio).days + 1


def _agrupar_por_periodo(hechos: list[Hecho]) -> dict[date, list[Hecho]]:
    """Agrupa los hechos por periodo de cierre.

    Se conservan **todas** las publicaciones de cada periodo, incluidas las
    reexpresiones: elegir entre ellas según la fecha es trabajo de
    `src/vigencia.py`, que es quien conoce la fecha de referencia.
    """
    grupos: dict[date, list[Hecho]] = {}
    for hecho in hechos:
        grupos.setdefault(hecho.end, []).append(hecho)
    return grupos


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
