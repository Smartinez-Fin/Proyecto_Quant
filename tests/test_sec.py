"""Pruebas del cliente de la SEC (`src/sec.py`).

Ninguna toca la red: el transporte se inyecta como funcion y el reloj del
limitador tambien, de modo que la suite es rapida y determinista (D-10).
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

import pytest

from src import config
from src.errores import (
    ConfiguracionInvalida,
    DatoNoDisponible,
    FuenteInaccesible,
)
from src.modelos import Hecho
from src.sec import ClienteSEC, Limitador, _dias_cubiertos, crear_cliente

FIXTURES = Path(__file__).parent / "fixtures"
UA = "Pruebas pruebas@ejemplo.com"


# ---------------------------------------------------------------------------
# Utilidades de prueba
# ---------------------------------------------------------------------------


def respuesta_sec(
    tag: str, hechos: list[dict], taxonomia: str = "us-gaap", unidad: str = "USD"
) -> bytes:
    """Construye una respuesta de `companyconcept` con la forma real."""
    return json.dumps(
        {
            "cik": 1045810,
            "taxonomy": taxonomia,
            "tag": tag,
            "label": tag,
            "units": {unidad: hechos},
        }
    ).encode("utf-8")


def transporte(respuestas: dict[str, tuple[int, bytes]], registro: list[str]):
    """Transporte falso: casa por fragmento de URL y registra las llamadas.

    Lo que no este en el diccionario devuelve 404, que es justo lo que hace la
    SEC con una etiqueta que la empresa no reporta.
    """

    def descargar(url: str, user_agent: str) -> tuple[int, bytes]:
        registro.append(url)
        for fragmento, respuesta in respuestas.items():
            if fragmento in url:
                return respuesta
        return 404, b""

    return descargar


def cliente(respuestas: dict, registro: list[str], **kwargs) -> ClienteSEC:
    """Cliente con transporte falso y sin esperas reales."""
    return crear_cliente(
        UA,
        descargar=transporte(respuestas, registro),
        esperar=lambda _: None,
        **kwargs,
    )


def hechos_trimestrales(
    desde: date, hasta: date, valor: float = 1000.0
) -> list[dict]:
    """Serie trimestral densa, publicada dos meses despues de cada cierre."""
    salida: list[dict] = []
    fin, indice = desde, 0
    while fin <= hasta:
        salida.append(
            {
                "end": fin.isoformat(),
                "filed": (fin + timedelta(days=60)).isoformat(),
                "val": valor + indice,
                "accn": f"acc-{indice}",
            }
        )
        fin, indice = fin + timedelta(days=91), indice + 1
    return salida


# ---------------------------------------------------------------------------
# El limitador
# ---------------------------------------------------------------------------


def test_el_limitador_espera_entre_peticiones_consecutivas() -> None:
    """Con 8 peticiones por segundo, el intervalo minimo es 0,125 s."""
    esperas: list[float] = []
    limitador = Limitador(
        peticiones_por_segundo=8.0,
        reloj=lambda: 100.0,  # reloj detenido: nunca pasa el tiempo
        esperar=esperas.append,
    )

    primera = limitador.esperar_turno()
    segunda = limitador.esperar_turno()

    assert primera == 0.0, "la primera peticion no tiene que esperar"
    assert segunda == pytest.approx(0.125)
    assert esperas == [pytest.approx(0.125)]


def test_el_limitador_no_espera_si_ya_paso_el_intervalo() -> None:
    """Si el trabajo entre peticiones ya consumio el intervalo, no se espera."""
    tiempos = iter([100.0, 100.5, 101.0])
    esperas: list[float] = []
    limitador = Limitador(
        peticiones_por_segundo=8.0,
        reloj=lambda: next(tiempos),
        esperar=esperas.append,
    )

    limitador.esperar_turno()
    assert limitador.esperar_turno() == 0.0
    assert esperas == []


def test_el_limitador_rechaza_un_ritmo_no_positivo() -> None:
    """Un ritmo de cero dividiria por cero al calcular el intervalo."""
    with pytest.raises(ConfiguracionInvalida):
        Limitador(peticiones_por_segundo=0.0)


def test_el_cliente_respeta_el_limite_en_cada_peticion() -> None:
    """El limitador se aplica a todas las peticiones, no solo a la primera."""
    cuerpo = respuesta_sec(
        "DebtCurrent",
        [{"end": "2024-01-28", "filed": "2024-02-21", "val": 1, "accn": "a"}],
    )
    esperas: list[float] = []
    registro: list[str] = []
    cli = crear_cliente(
        UA,
        peticiones_por_segundo=8.0,
        descargar=transporte({"DebtCurrent": (200, cuerpo)}, registro),
        esperar=esperas.append,
    )
    # El reloj real avanza microsegundos entre llamadas, asi que el limitador
    # tendra que esperar en la segunda.
    cli.obtener_hechos("0001045810", "deuda_corto")
    peticiones_primera_vez = len(registro)
    cli.obtener_hechos("0001045810", "deuda_corto")

    assert len(registro) == 2 * peticiones_primera_vez
    assert len(esperas) >= peticiones_primera_vez, (
        "cada peticion consecutiva inmediata debe haber esperado su turno"
    )


# ---------------------------------------------------------------------------
# Identificadores
# ---------------------------------------------------------------------------


def test_resolver_cik_rellena_con_ceros() -> None:
    """La API exige 10 digitos; sin los ceros, todas las llamadas fallan."""
    mapa = json.dumps(
        {"0": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."}}
    ).encode()
    registro: list[str] = []
    cli = cliente({"company_tickers": (200, mapa)}, registro)

    assert cli.resolver_cik("AAPL") == "0000320193"
    assert len(cli.resolver_cik("aapl")) == 10


def test_el_mapa_de_identificadores_se_descarga_una_sola_vez() -> None:
    """Descargarlo por empresa serian 30 peticiones en lugar de una."""
    mapa = json.dumps(
        {"0": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple"}}
    ).encode()
    registro: list[str] = []
    cli = cliente({"company_tickers": (200, mapa)}, registro)

    cli.resolver_cik("AAPL")
    cli.resolver_cik("AAPL")

    assert len(registro) == 1


def test_un_ticker_desconocido_se_reporta() -> None:
    """Caso limite 3: una empresa que cambio de ticker, o una errata.

    Devolver un CIK vacio arruinaria los datos de esa empresa sin avisar.
    """
    mapa = json.dumps(
        {"0": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple"}}
    ).encode()
    registro: list[str] = []
    cli = cliente({"company_tickers": (200, mapa)}, registro)

    with pytest.raises(DatoNoDisponible, match="no aparece en el mapa"):
        cli.resolver_cik("FBOOK")


# ---------------------------------------------------------------------------
# La cadena de etiquetas
# ---------------------------------------------------------------------------


def test_prefiere_la_etiqueta_principal_a_igualdad_de_cobertura() -> None:
    """Con la misma cobertura gana la etiqueta preferida de la cadena.

    Se consultan todos los candidatos a proposito, porque quedarse con el
    primero que devuelva algo es la trampa que describe el test de FedEx. El
    coste son mas peticiones; la ganancia, no elegir una etiqueta inservible.
    """
    cuerpo = respuesta_sec(
        "DebtCurrent",
        [{"end": "2024-01-28", "filed": "2024-02-21", "val": 999, "accn": "a"}],
    )
    registro: list[str] = []
    cli = cliente({"DebtCurrent": (200, cuerpo)}, registro)

    hechos = cli.obtener_hechos("0001045810", "deuda_corto")

    assert len(hechos) == 1
    assert hechos[0].valor == 999.0
    assert hechos[0].etiqueta == "us-gaap:DebtCurrent"
    assert len(registro) > 1, "la cadena completa se consulta"


def test_elige_la_etiqueta_con_mas_periodos_en_la_ventana() -> None:
    """**El caso real de FedEx.**

    FedEx declara dos hechos en `LongTermDebtCurrent` y cuarenta y dos en
    `LongTermDebtAndCapitalLeaseObligationsCurrent`. Quedarse con el primer
    candidato que devuelva algo daba una cobertura del 1,5 % y la empresa
    quedaba fuera del estudio sin que la etiqueta buena se llegara a probar.
    """
    pobre = respuesta_sec(
        "LongTermDebtCurrent",
        [
            {"end": "2026-05-31", "filed": "2026-07-20", "val": 1676, "accn": "a"},
            {"end": "2026-09-30", "filed": "2026-10-20", "val": 1700, "accn": "b"},
        ],
    )
    rica = respuesta_sec(
        "LongTermDebtAndCapitalLeaseObligationsCurrent",
        [
            {
                "end": f"202{a}-{m:02d}-28",
                "filed": f"202{a}-{m + 1:02d}-20",
                "val": 1000 + m,
                "accn": f"x{a}{m}",
            }
            for a in (2, 3, 4, 5)
            for m in (2, 5, 8, 11)
        ],
    )
    registro: list[str] = []
    cli = cliente(
        {
            "LongTermDebtCurrent": (200, pobre),
            "LongTermDebtAndCapitalLeaseObligationsCurrent": (200, rica),
        },
        registro,
    )

    hechos = cli.obtener_hechos("0001045810", "deuda_corto")

    por_etiqueta: dict[str, int] = {}
    for hecho in hechos:
        por_etiqueta[hecho.etiqueta] = por_etiqueta.get(hecho.etiqueta, 0) + 1

    assert por_etiqueta["us-gaap:LongTermDebtAndCapitalLeaseObligationsCurrent"] == 16, (
        "la etiqueta con mas cobertura debe ser la principal"
    )
    # Los dos periodos de 2026 que la principal no publica se rellenan con el
    # otro candidato, en lugar de quedar sin dato. Antes se descartaban.
    assert por_etiqueta["us-gaap:LongTermDebtCurrent"] == 2
    assert len(hechos) == 18

    assert any("como etiqueta principal" in a for a in cli.avisos), (
        "usar un respaldo por cobertura tiene que quedar avisado"
    )
    assert any("periodo(s) rellenados" in a for a in cli.avisos), (
        "rellenar con otra etiqueta tiene que quedar avisado"
    )
    assert any("cambio de etiqueta entre" in a for a in cli.avisos), (
        "el salto de valor del cambio de etiqueta tiene que quedar medido"
    )


def test_dias_cubiertos_mide_densidad_y_no_alcance() -> None:
    """**El defecto que congelo la deuda de FedEx hasta 2026.**

    La medida anterior iba de la primera publicacion al ultimo periodo mas el
    margen, de modo que un hecho de 2010 y otro de 2026 puntuaban la ventana
    entera aunque entre medias hubiera quince anios sin dato. La union de
    intervalos no se deja enganiar: un hueco en los datos es un hueco en la
    union.
    """
    antiguo = Hecho(end=date(2010, 2, 28), filed=date(2010, 3, 19), valor=1668.0)
    reciente = Hecho(end=date(2026, 5, 31), filed=date(2026, 7, 20), valor=23293.0)

    ventana = (config.VENTANA_FIN - config.VENTANA_INICIO).days
    cubiertos = _dias_cubiertos([antiguo, reciente])

    assert cubiertos < 200, "dos hechos a quince anios de distancia no cubren nada"
    assert cubiertos < ventana / 4


def test_dias_cubiertos_descarta_el_hecho_obsoleto() -> None:
    """Un dato de 2010 no describe la empresa de 2024, por mucho que exista."""
    assert (
        _dias_cubiertos(
            [Hecho(end=date(2010, 2, 28), filed=date(2010, 3, 19), valor=1.0)]
        )
        == 0
    )


def test_dias_cubiertos_respeta_el_principio_i() -> None:
    """Un hecho no cubre los dias anteriores a su publicacion."""
    hecho = Hecho(end=date(2024, 6, 30), filed=date(2024, 8, 1), valor=1.0)
    cubiertos = _dias_cubiertos([hecho])
    assert cubiertos == (
        min(config.VENTANA_FIN, date(2024, 6, 30) + timedelta(days=400))
        - date(2024, 8, 1)
    ).days + 1


def test_una_serie_densa_gana_a_una_con_hueco_en_medio() -> None:
    """**El caso de FedEx y Estee Lauder, de punta a punta.**

    `LongTermDebtNoncurrent` es la etiqueta preferida de la cadena, pero si solo
    tiene datos de 2010 y de 2026 no puede ser la principal: entre medias el
    panel usaria la cifra de 2010 como si estuviera vigente.
    """
    hueco = respuesta_sec(
        "LongTermDebtNoncurrent",
        [
            {"end": "2010-02-28", "filed": "2010-03-19", "val": 1668, "accn": "a"},
            {"end": "2026-05-31", "filed": "2026-07-20", "val": 23293, "accn": "b"},
        ],
    )
    densa = respuesta_sec(
        "LongTermDebtAndCapitalLeaseObligations",
        hechos_trimestrales(date(2021, 11, 30), date(2026, 9, 30), 20000.0),
    )
    registro: list[str] = []
    cli = cliente(
        {
            "LongTermDebtNoncurrent.json": (200, hueco),
            "LongTermDebtAndCapitalLeaseObligations.json": (200, densa),
        },
        registro,
    )

    hechos = cli.obtener_hechos("0001048911", "deuda_largo")

    principales = [
        h
        for h in hechos
        if h.etiqueta == "us-gaap:LongTermDebtAndCapitalLeaseObligations"
    ]
    assert len(principales) >= 19, "la densa debe ser la principal"
    assert any("como etiqueta principal" in a for a in cli.avisos)

    # El hecho de 2010 no se usa para ningun periodo que la densa cubra, y el
    # de 2026 tampoco, porque la densa llega hasta septiembre de 2026.
    assert not any(h.end == date(2010, 2, 28) for h in principales)


def test_rellena_los_periodos_que_la_principal_no_publica() -> None:
    """**El caso de Coca-Cola: ninguna etiqueta cubre la ventana completa.**

    KO usa `LongTermDebtNoncurrent` hasta marzo de 2024 y despues deja de
    usarla; `LongTermDebtAndCapitalLeaseObligations` solo arranca a finales de
    2023. Con una sola etiqueta por empresa, su deuda quedaba congelada en 2024.
    """
    primera = respuesta_sec(
        "LongTermDebtNoncurrent",
        hechos_trimestrales(date(2021, 4, 2), date(2024, 3, 29), 35000.0),
    )
    segunda = respuesta_sec(
        "LongTermDebtAndCapitalLeaseObligations",
        hechos_trimestrales(date(2023, 12, 31), date(2026, 10, 2), 42000.0),
    )
    registro: list[str] = []
    cli = cliente(
        {
            "LongTermDebtNoncurrent.json": (200, primera),
            "LongTermDebtAndCapitalLeaseObligations.json": (200, segunda),
        },
        registro,
    )

    hechos = cli.obtener_hechos("0000021344", "deuda_largo")
    etiquetas = {h.etiqueta for h in hechos}

    assert etiquetas == {
        "us-gaap:LongTermDebtNoncurrent",
        "us-gaap:LongTermDebtAndCapitalLeaseObligations",
    }, "las dos etiquetas tienen que aparecer: ninguna cubre la ventana sola"

    ultimo = max(h.end for h in hechos)
    assert ultimo >= date(2026, 1, 1), "la serie ya no se congela en 2024"

    assert any("periodo(s) rellenados" in a for a in cli.avisos)
    assert any(
        "cambio de etiqueta entre" in a and "salto de valor" in a
        for a in cli.avisos
    ), "mezclar etiquetas tiene que avisar del salto, no aplicarse en silencio"


def test_descarta_el_candidato_cuya_resta_da_un_valor_imposible() -> None:
    """**El caso de McDonald's.**

    `LongTermDebt - LongTermDebtNoncurrent` deberia dar la parte corriente, y lo
    hace en Coca-Cola, Walmart y Altria. En McDonald's da valores negativos,
    porque etiqueta `LongTermDebt` con un alcance distinto.

    Una deuda negativa no es un dato que haya que arreglar: es la prueba de que
    esa identidad no vale para esa empresa. El candidato se descarta y se pasa
    al siguiente, en lugar de dejar que el panel aborte mas adelante.
    """
    total = respuesta_sec(
        "LongTermDebt",
        [{"end": "2024-12-31", "filed": "2025-02-20", "val": 30_000, "accn": "m"}],
    )
    no_corriente = respuesta_sec(
        "LongTermDebtNoncurrent",
        [{"end": "2024-12-31", "filed": "2025-02-20", "val": 38_000, "accn": "m"}],
    )
    respaldo = respuesta_sec(
        "LongTermDebtAndCapitalLeaseObligationsCurrent",
        [{"end": "2024-12-31", "filed": "2025-02-20", "val": 1_200, "accn": "m"}],
    )
    registro: list[str] = []
    cli = cliente(
        {
            "LongTermDebt.json": (200, total),
            "LongTermDebtNoncurrent.json": (200, no_corriente),
            "LongTermDebtAndCapitalLeaseObligationsCurrent.json": (200, respaldo),
        },
        registro,
    )

    hechos = cli.obtener_hechos("0000063908", "deuda_corto")

    assert all(h.valor >= 0 for h in hechos), "no se publica una deuda negativa"
    assert hechos[0].valor == 1_200.0, "debe usarse el candidato siguiente"
    assert any("valor(es) negativo(s)" in a for a in cli.avisos), (
        "descartar un candidato tiene que quedar avisado"
    )


def test_las_acciones_no_se_rellenan_con_otra_etiqueta() -> None:
    """Su cadena es un respaldo por CALIDAD, no por disponibilidad temporal.

    `EntityCommonStockSharesOutstanding` es un conteo puntual de la portada y
    `WeightedAverageNumberOfSharesOutstandingBasic` es un promedio del periodo.
    Mezclarlos dentro de una serie hace saltar el patrimonio por razones
    contables y no economicas: en Intel producia saltos de hasta el 8,9 %
    alternando entre etiquetas cada trimestre.
    """
    puntual = respuesta_sec(
        "EntityCommonStockSharesOutstanding",
        hechos_trimestrales(date(2022, 3, 31), date(2026, 9, 30), 1_000_000.0),
        taxonomia="dei",
        unidad="shares",
    )
    promedio = respuesta_sec(
        "WeightedAverageNumberOfSharesOutstandingBasic",
        hechos_trimestrales(date(2021, 3, 31), date(2026, 9, 30), 900_000.0),
        unidad="shares",
    )
    registro: list[str] = []
    cli = cliente(
        {
            "EntityCommonStockSharesOutstanding.json": (200, puntual),
            "WeightedAverageNumberOfSharesOutstandingBasic.json": (200, promedio),
        },
        registro,
    )

    hechos = cli.obtener_hechos("0000050863", "acciones")

    etiquetas = {h.etiqueta for h in hechos}
    assert len(etiquetas) == 1, (
        f"la serie de acciones debe usar una sola etiqueta, usa {etiquetas}"
    )
    assert not any("rellenados" in a for a in cli.avisos)


def test_la_deuda_si_se_rellena() -> None:
    """La contrapartida: en la deuda el relleno es lo que resuelve a KO."""
    assert "deuda_corto" in config.CONCEPTOS_CON_RELLENO
    assert "deuda_largo" in config.CONCEPTOS_CON_RELLENO
    assert "acciones" not in config.CONCEPTOS_CON_RELLENO


def test_el_relleno_conserva_las_reexpresiones() -> None:
    """Un periodo con dos publicaciones las mantiene las dos.

    Elegir entre reexpresiones es trabajo de `src/vigencia.py`, que conoce la
    fecha de referencia. Si el cliente se quedara con una sola, el principio I
    dejaria de poder aplicarse.
    """
    cuerpo = respuesta_sec(
        "DebtCurrent",
        [
            {"end": "2024-03-31", "filed": "2024-05-01", "val": 100, "accn": "a"},
            {"end": "2024-03-31", "filed": "2024-08-01", "val": 110, "accn": "b"},
        ],
    )
    registro: list[str] = []
    cli = cliente({"DebtCurrent.json": (200, cuerpo)}, registro)

    hechos = cli.obtener_hechos("0001045810", "deuda_corto")

    assert len(hechos) == 2
    assert {h.valor for h in hechos} == {100.0, 110.0}


# ---------------------------------------------------------------------------
# Semantica de la cadena de deuda a largo plazo
# ---------------------------------------------------------------------------

#: Cifras reales de Coca-Cola, en dolares, verificadas contra `companyconcept`
#: de la SEC. Al cierre de 2026-10-02 publica las tres etiquetas a la vez, y
#: cumplen `no_corriente == incluye_corriente - corriente` en 11 de 11 periodos
#: comunes (13 de 13 en Lowe's). Eso demuestra que
#: `LongTermDebtAndCapitalLeaseObligations` **ya es** la parte no corriente.
KO_NO_CORRIENTE = 36_623_000_000.0
KO_INCLUYE_CORRIENTE = 41_546_000_000.0
KO_CORRIENTE = 4_923_000_000.0

#: Las mismas cifras para la otra pareja de la cadena, al cierre de 2024-03-29.
#: Aqui `LongTermDebt` SI es el total, y restarle la parte corriente da la no
#: corriente: 57 de 57 periodos en Coca-Cola y 27 de 27 en Walmart.
KO_LARGO_TOTAL = 36_496_000_000.0
KO_LARGO_CORRIENTE = 1_392_000_000.0
KO_LARGO_NO_CORRIENTE = 35_104_000_000.0


def test_la_deuda_a_largo_no_resta_dos_veces_la_parte_corriente() -> None:
    """**El defecto que subestimaba la deuda de nueve empresas.**

    La cadena restaba la parte corriente a
    `LongTermDebtAndCapitalLeaseObligations`, que ya la excluye. En Coca-Cola
    eso daba 31.700 millones en lugar de 36.623, un 11,5 % menos.

    Las 284 pruebas de entonces pasaban con el error, porque comprobaban que la
    cadena devolvia datos y no que significaran lo que se creia. Esta lo fija.
    """
    cuerpo = respuesta_sec(
        "LongTermDebtAndCapitalLeaseObligations",
        [
            {
                "end": "2026-10-02",
                "filed": "2026-10-28",
                "val": KO_NO_CORRIENTE,
                "accn": "ko-q3",
            }
        ],
    )
    corriente = respuesta_sec(
        "LongTermDebtAndCapitalLeaseObligationsCurrent",
        [
            {
                "end": "2026-10-02",
                "filed": "2026-10-28",
                "val": KO_CORRIENTE,
                "accn": "ko-q3",
            }
        ],
    )
    registro: list[str] = []
    cli = cliente(
        {
            "LongTermDebtAndCapitalLeaseObligations.json": (200, cuerpo),
            "LongTermDebtAndCapitalLeaseObligationsCurrent.json": (200, corriente),
        },
        registro,
    )

    hechos = cli.obtener_hechos("0000021344", "deuda_largo")

    assert len(hechos) == 1
    assert hechos[0].valor == KO_NO_CORRIENTE
    assert hechos[0].valor != KO_NO_CORRIENTE - KO_CORRIENTE, (
        "restar la parte corriente a una etiqueta que ya la excluye es "
        "restarla dos veces"
    )


def test_las_dos_rutas_de_la_cadena_dan_la_misma_deuda_a_largo() -> None:
    """Describen la misma linea del balance, asi que deben coincidir.

    Es la forma mas fuerte de fijar la semantica: una empresa que solo publica
    `...IncludingCurrentMaturities` necesita la resta, y otra que publica
    `LongTermDebtAndCapitalLeaseObligations` no la necesita, y las dos tienen
    que llegar al mismo numero. Si alguien vuelve a poner la resta donde no va,
    las dos rutas dejan de coincidir.
    """
    incluye = respuesta_sec(
        "LongTermDebtAndCapitalLeaseObligationsIncludingCurrentMaturities",
        [
            {
                "end": "2026-10-02",
                "filed": "2026-10-28",
                "val": KO_INCLUYE_CORRIENTE,
                "accn": "ko-q3",
            }
        ],
    )
    corriente = respuesta_sec(
        "LongTermDebtAndCapitalLeaseObligationsCurrent",
        [
            {
                "end": "2026-10-02",
                "filed": "2026-10-28",
                "val": KO_CORRIENTE,
                "accn": "ko-q3",
            }
        ],
    )
    registro: list[str] = []
    cli = cliente(
        {
            "LongTermDebtAndCapitalLeaseObligationsIncludingCurrentMaturities.json": (
                200,
                incluye,
            ),
            "LongTermDebtAndCapitalLeaseObligationsCurrent.json": (200, corriente),
        },
        registro,
    )

    hechos = cli.obtener_hechos("0000021344", "deuda_largo")

    assert len(hechos) == 1
    assert hechos[0].valor == pytest.approx(KO_NO_CORRIENTE)


def test_a_long_term_debt_si_hay_que_restarle_la_parte_corriente() -> None:
    """`LongTermDebt` es el total, al contrario que la etiqueta de arrendamientos.

    Verificado en 57 de 57 periodos de Coca-Cola y 27 de 27 de Walmart: la
    resta reproduce exactamente `LongTermDebtNoncurrent`. Quitarla aqui
    sobreestimaria la deuda a largo plazo.
    """
    total = respuesta_sec(
        "LongTermDebt",
        [
            {
                "end": "2024-03-29",
                "filed": "2024-04-30",
                "val": KO_LARGO_TOTAL,
                "accn": "ko-2024q1",
            }
        ],
    )
    corriente = respuesta_sec(
        "LongTermDebtCurrent",
        [
            {
                "end": "2024-03-29",
                "filed": "2024-04-30",
                "val": KO_LARGO_CORRIENTE,
                "accn": "ko-2024q1",
            }
        ],
    )
    registro: list[str] = []
    cli = cliente(
        {
            "LongTermDebt.json": (200, total),
            "LongTermDebtCurrent.json": (200, corriente),
        },
        registro,
    )

    hechos = cli.obtener_hechos("0000021344", "deuda_largo")

    assert len(hechos) == 1
    assert hechos[0].valor == pytest.approx(KO_LARGO_NO_CORRIENTE)
    assert hechos[0].valor != KO_LARGO_TOTAL, "sin la resta se cuenta de mas"


def test_un_404_pasa_al_siguiente_candidato() -> None:
    """Un 404 por etiqueta es normal, no un fallo (verificado en D-02).

    NVIDIA devuelve 404 en `ShortTermBorrowings` porque no la reporta.
    """
    cuerpo = respuesta_sec(
        "LongTermDebtCurrent",
        [{"end": "2024-01-28", "filed": "2024-02-21", "val": 1000, "accn": "a"}],
    )
    registro: list[str] = []
    cli = cliente({"LongTermDebtCurrent": (200, cuerpo)}, registro)

    hechos = cli.obtener_hechos("0001045810", "deuda_corto")

    assert hechos[0].etiqueta == "us-gaap:LongTermDebtCurrent"
    assert any("DebtCurrent.json" in u for u in registro), "debio intentar la primera"


def test_agotar_la_cadena_lanza_una_excepcion_y_no_una_lista_vacia() -> None:
    """Un vacio se confunde con 'la empresa no tiene deuda' (FR-011).

    Son dos afirmaciones muy distintas: 'no tiene deuda' y 'no se pudo
    averiguar su deuda'. La segunda tiene que doler.
    """
    registro: list[str] = []
    cli = cliente({}, registro)  # todo devuelve 404

    with pytest.raises(DatoNoDisponible, match="ninguna etiqueta"):
        cli.obtener_hechos("0001045810", "deuda_corto")


def test_el_mensaje_dice_que_etiquetas_se_intentaron() -> None:
    """Para depurar hace falta saber que se probo, no solo que fallo."""
    registro: list[str] = []
    cli = cliente({}, registro)

    with pytest.raises(DatoNoDisponible) as error:
        cli.obtener_hechos("0001045810", "deuda_largo")

    assert "LongTermDebtNoncurrent" in str(error.value)
    assert "0001045810" in str(error.value)


def test_un_concepto_desconocido_es_error_de_configuracion() -> None:
    """Pedir un concepto que no esta en la configuracion es un bug, no un dato."""
    registro: list[str] = []
    cli = cliente({}, registro)

    with pytest.raises(ConfiguracionInvalida, match="no esta en config"):
        cli.obtener_hechos("0001045810", "patrimonio_neto")


def test_combina_dos_etiquetas_con_sus_signos() -> None:
    """El respaldo de D-02: deuda larga = total menos la parte corriente.

    Es el candidato que no habria cabido en un mecanismo que solo sumara.
    """
    total = respuesta_sec(
        "LongTermDebt",
        [{"end": "2024-01-28", "filed": "2024-02-21", "val": 8468, "accn": "a1"}],
    )
    corriente = respuesta_sec(
        "LongTermDebtCurrent",
        [{"end": "2024-01-28", "filed": "2024-02-21", "val": 999, "accn": "a1"}],
    )
    registro: list[str] = []
    # LongTermDebtNoncurrent no esta, asi que cae al segundo candidato.
    cli = cliente(
        {"LongTermDebt.json": (200, total), "LongTermDebtCurrent": (200, corriente)},
        registro,
    )

    hechos = cli.obtener_hechos("0001045810", "deuda_largo")

    assert len(hechos) == 1
    assert hechos[0].valor == pytest.approx(8468 - 999)
    assert "LongTermDebt" in hechos[0].etiqueta
    assert "- us-gaap:LongTermDebtCurrent" in hechos[0].etiqueta


def test_la_combinacion_exige_el_mismo_informe() -> None:
    """Se alinea por `(end, accn)`: mismo periodo y mismo informe.

    Combinar cifras de informes distintos daria un total que nunca existio en
    ningun balance. Los periodos sin pareja se cuentan en `avisos`, no se
    descartan en silencio.
    """
    total = respuesta_sec(
        "LongTermDebt",
        [
            {"end": "2024-01-28", "filed": "2024-02-21", "val": 8468, "accn": "a1"},
            {"end": "2024-04-28", "filed": "2024-05-29", "val": 8470, "accn": "a2"},
        ],
    )
    corriente = respuesta_sec(
        "LongTermDebtCurrent",
        # Solo el primer periodo, y publicado en otro informe distinto.
        [{"end": "2024-04-28", "filed": "2024-05-29", "val": 1000, "accn": "OTRO"}],
    )
    registro: list[str] = []
    cli = cliente(
        {"LongTermDebt.json": (200, total), "LongTermDebtCurrent": (200, corriente)},
        registro,
    )

    with pytest.raises(DatoNoDisponible, match="sin periodos comunes"):
        cli.obtener_hechos("0001045810", "deuda_largo")

    assert any("sin pareja" in aviso for aviso in cli.avisos)


# ---------------------------------------------------------------------------
# Fallos de la fuente
# ---------------------------------------------------------------------------


def test_reintenta_ante_un_429_y_acaba_fallando() -> None:
    """Caso limite 8: la fuente limita el acceso.

    Se reintenta con espera creciente y, al agotarlos, se aborta. Nunca se
    devuelven datos parciales como si fueran completos.
    """
    registro: list[str] = []
    esperas: list[float] = []
    cli = crear_cliente(
        UA,
        descargar=transporte({"DebtCurrent": (429, b"")}, registro),
        esperar=esperas.append,
    )

    with pytest.raises(FuenteInaccesible, match="429"):
        cli.obtener_hechos("0001045810", "deuda_corto")

    assert len(registro) == config.REINTENTOS_MAXIMOS
    # La espera crece: 1, 2, 4... para no castigar a la fuente.
    crecientes = [e for e in esperas if e >= 1.0]
    assert crecientes == sorted(crecientes)


def test_un_codigo_inesperado_aborta_sin_reintentar() -> None:
    """Un 403 no se arregla reintentando: suele ser el User-Agent."""
    registro: list[str] = []
    cli = cliente({"DebtCurrent": (403, b"")}, registro)

    with pytest.raises(FuenteInaccesible, match="inesperado 403"):
        cli.obtener_hechos("0001045810", "deuda_corto")

    assert len(registro) == 1


def test_el_user_agent_vacio_falla_al_crear_el_cliente() -> None:
    """Mejor fallar aqui que recibir un bloqueo a mitad de la descarga."""
    with pytest.raises(ConfiguracionInvalida, match="User-Agent"):
        crear_cliente("   ")


# ---------------------------------------------------------------------------
# Sobre la respuesta real
# ---------------------------------------------------------------------------


def test_lee_la_respuesta_real_de_la_sec() -> None:
    """De punta a punta con el fixture real: 29 hechos de deuda de NVIDIA."""
    cuerpo = (FIXTURES / "sec_deuda_largo_nvda.json").read_bytes()
    registro: list[str] = []
    cli = cliente({"LongTermDebtNoncurrent": (200, cuerpo)}, registro)

    hechos = cli.obtener_hechos("0001045810", "deuda_largo")

    assert len(hechos) == 29
    assert all(h.filed >= h.end for h in hechos)
    assert all(h.cik == "0001045810" for h in hechos)
    assert min(h.end for h in hechos) >= date(2023, 1, 1)


# ---------------------------------------------------------------------------
# Integracion contra la SEC de verdad
# ---------------------------------------------------------------------------


@pytest.mark.red
def test_integracion_contra_la_api_real() -> None:
    """Comprueba que las URL y el User-Agent funcionan de verdad.

    Las pruebas con transporte falso podrian pasar todas con la URL mal
    construida: solo esta lo descarta. Esta marcada `red` y queda excluida de
    la ejecucion normal, para que `pytest` siga pasando sin conexion.

    Hace 2 peticiones, muy por debajo del limite de la SEC.
    """
    import os

    from dotenv import load_dotenv

    load_dotenv(config.RAIZ / ".env")
    ua = os.getenv("SEC_USER_AGENT")
    if not ua:
        pytest.skip("falta SEC_USER_AGENT en .env")

    cli = crear_cliente(ua)

    cik = cli.resolver_cik("NVDA")
    assert cik == "0001045810"

    hechos = cli.obtener_hechos(cik, "deuda_largo")
    assert len(hechos) > 20
    assert all(h.filed >= h.end for h in hechos)
    assert all(h.valor >= 0 for h in hechos)
