"""Formas de datos compartidas y lectura de las respuestas de la SEC.

Se separa de `sec.py` a propósito: `vigencia.py` necesita conocer la forma de
un hecho contable, pero no debe arrastrar el código de red. Así la lógica
temporal queda como función pura y comprobable sin conexión (D-10).
"""

from __future__ import annotations

from datetime import date
from typing import Any, NamedTuple

from src.errores import DatoNoDisponible

#: Unidad que cada concepto exige. Determina qué unidad elegir cuando una
#: respuesta trae varias, cosa normal en empresas con deuda en divisas.
UNIDAD_ESPERADA = {
    "deuda_corto": "USD",
    "deuda_largo": "USD",
    "acciones": "shares",
}


class Hecho(NamedTuple):
    """Un dato contable tal como lo publicó la SEC, sin transformar.

    El orden de los campos pone primero los tres imprescindibles para que los
    tests puedan construir un hecho sin ruido. Corresponde a la entidad
    "Observación contable" de `data-model.md`.

    Attributes:
        end: fecha a la que se refiere el dato (cierre de periodo, o fecha de
            portada en el caso de las acciones en circulación).
        filed: fecha de publicación ante la SEC. **Es la que gobierna la
            vigencia**: ningún cálculo fechado antes de `filed` puede usar
            este dato (principio I).
        valor: importe en USD, o número de acciones.
        accn: número de expediente. Distingue reexpresiones del mismo periodo
            y sirve de desempate determinista.
        etiqueta: etiqueta XBRL de la que salió, como `us-gaap:DebtCurrent`.
            Se conserva para que la cadena de respaldos sea auditable (FR-011).
        form: `10-K` o `10-Q`.
        cik: identificador de la empresa ante la SEC.
        concepto: `deuda_corto`, `deuda_largo` o `acciones`.
    """

    end: date
    filed: date
    valor: float
    accn: str = ""
    etiqueta: str = ""
    form: str = ""
    cik: str = ""
    concepto: str = ""


def hechos_desde_respuesta(respuesta: dict[str, Any], concepto: str) -> list[Hecho]:
    """Convierte una respuesta de `companyconcept` en una lista de hechos.

    Es una función pura: no toca la red ni el disco, así que se puede probar
    con los fixtures recortados de respuestas reales.

    Args:
        respuesta: el JSON devuelto por el endpoint `companyconcept`.
        concepto: nombre interno del concepto, para arrastrarlo en cada hecho.

    Returns:
        Los hechos de la respuesta, sin ordenar.

    Raises:
        DatoNoDisponible: si la respuesta no trae unidades, si trae más de una
            (mezclar USD con número de acciones sería un error de lectura), o
            si algún hecho carece de `filed` o de valor. **No se descarta en
            silencio ningún hecho malformado**: el principio IV exige que un
            dato que no se puede usar sea visible, no invisible.
    """
    taxonomia = respuesta.get("taxonomy", "")
    etiqueta_corta = respuesta.get("tag", "")
    etiqueta = f"{taxonomia}:{etiqueta_corta}" if taxonomia else etiqueta_corta
    cik = str(respuesta.get("cik", "")).zfill(10)
    contexto = {"empresa": cik or None, "cuando": concepto}

    unidades = respuesta.get("units") or {}
    if not unidades:
        raise DatoNoDisponible(
            f"la respuesta de {etiqueta!r} no trae unidades", **contexto
        )
    # Varias unidades es normal y no un error: una empresa con deuda emitida
    # en euros o dólares canadienses reporta la misma etiqueta en cada divisa.
    # PepsiCo declara `LongTermDebtCurrent` en CAD, EUR y USD. Lo que sí sería
    # un error de lectura es mezclarlas, así que se elige **la unidad que el
    # concepto exige**: dólares para los importes de deuda y número de
    # acciones para el conteo. Elegir siempre el dólar daría importes donde se
    # espera un número de títulos.
    if len(unidades) > 1:
        esperada = UNIDAD_ESPERADA.get(concepto)
        if esperada in unidades:
            unidades = {esperada: unidades[esperada]}
        else:
            raise DatoNoDisponible(
                f"la respuesta de {etiqueta!r} trae varias unidades "
                f"({sorted(unidades)}) y ninguna es {esperada!r}, que es la "
                f"que exige el concepto {concepto!r}",
                **contexto,
            )

    hechos: list[Hecho] = []
    for lista in unidades.values():
        for crudo in lista:
            if not crudo.get("filed"):
                raise DatoNoDisponible(
                    f"hecho de {etiqueta!r} sin fecha de publicacion; "
                    "sin `filed` no se puede saber cuando era conocido",
                    empresa=cik or None,
                    cuando=str(crudo.get("end", concepto)),
                )
            if crudo.get("val") is None:
                raise DatoNoDisponible(
                    f"hecho de {etiqueta!r} sin valor",
                    empresa=cik or None,
                    cuando=str(crudo.get("end", concepto)),
                )
            hechos.append(
                Hecho(
                    end=date.fromisoformat(crudo["end"]),
                    filed=date.fromisoformat(crudo["filed"]),
                    valor=float(crudo["val"]),
                    accn=str(crudo.get("accn", "")),
                    etiqueta=etiqueta,
                    form=str(crudo.get("form", "")),
                    cik=cik,
                    concepto=concepto,
                )
            )
    return hechos
