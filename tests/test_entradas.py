"""Pruebas de la carga y validacion de las entradas manuales.

Las tres tablas de `datos_entrada/` son el unico punto del proyecto sin
trazabilidad automatica. Estas pruebas defienden que un error ahi FALLE, en
lugar de colarse hasta la fase 3 sin que nada avise.
"""

from __future__ import annotations

import json

import pandas as pd
import pytest

from src import config
from src.entradas import (
    _nombres_compatibles,
    cargar_y_validar,
    validar_contra_regulador,
    validar_criterio_estres,
    validar_eventos,
    validar_ratings,
    validar_universo,
)
from src.errores import ConfiguracionInvalida
from src.sec import crear_cliente

# ---------------------------------------------------------------------------
# Construccion de entradas validas
# ---------------------------------------------------------------------------

ESTRES = ["VFC", "WHR", "MMM", "SWK", "EL", "INTC"]


def universo_valido() -> pd.DataFrame:
    """30 empresas: 24 de base con el reparto exacto y 6 de estres."""
    filas = []
    n = 0
    for categoria, cuantas in config.REPARTO_GRUPO_BASE.items():
        for i in range(cuantas):
            n += 1
            filas.append(
                {
                    "ticker": f"BASE{n}",
                    "cik": str(n).zfill(10),
                    "nombre": f"Empresa Base {n}",
                    "sector": "Industria",
                    "grupo": "base",
                    "categoria_rating": categoria,
                    "motivo": "",
                }
            )
    for i, ticker in enumerate(ESTRES, start=100):
        filas.append(
            {
                "ticker": ticker,
                "cik": str(i).zfill(10),
                "nombre": f"Empresa Estres {ticker}",
                "sector": "Industria",
                "grupo": "estres",
                "categoria_rating": "BBB",
                "motivo": "rebaja de dos escalones en la ventana",
            }
        )
    return pd.DataFrame(filas)


def ratings_validos(universo: pd.DataFrame) -> pd.DataFrame:
    """Un vigente por empresa, y para las de estres una rebaja de 2 escalones."""
    filas = []
    for empresa in universo.itertuples():
        filas.append(
            {
                "ticker": empresa.ticker,
                "agencia": "S&P",
                "calificacion": "BBB",
                "escalon": "9",
                "fecha": "2026-01-15",
                "tipo": "vigente",
                "fuente_nivel": "regulador",
                "fuente_url": "https://www.sec.gov/ejemplo",
                "fecha_consulta": "2026-11-30",
            }
        )
        if empresa.grupo == "estres":
            # Dos observaciones de la misma agencia con dos escalones de caida.
            filas.append(
                {
                    "ticker": empresa.ticker,
                    "agencia": "S&P",
                    "calificacion": "A-",
                    "escalon": "7",
                    "fecha": "2022-03-31",
                    "tipo": "sin_cambios",
                    "fuente_nivel": "regulador",
                    "fuente_url": "https://www.sec.gov/ejemplo-2022",
                    "fecha_consulta": "2026-11-30",
                }
            )
            filas.append(
                {
                    "ticker": empresa.ticker,
                    "agencia": "S&P",
                    "calificacion": "BBB",
                    "escalon": "9",
                    "fecha": "2025-08-01",
                    "tipo": "rebaja",
                    "fuente_nivel": "regulador",
                    "fuente_url": "https://www.sec.gov/ejemplo-2026",
                    "fecha_consulta": "2026-11-30",
                }
            )
        else:
            filas.append(
                {
                    "ticker": empresa.ticker,
                    "agencia": "S&P",
                    "calificacion": "BBB",
                    "escalon": "9",
                    "fecha": "2026-01-15",
                    "tipo": "sin_cambios",
                    "fuente_nivel": "regulador",
                    "fuente_url": "https://www.sec.gov/ejemplo",
                    "fecha_consulta": "2026-11-30",
                }
            )
    return pd.DataFrame(filas)


@pytest.fixture
def universo() -> pd.DataFrame:
    return universo_valido()


@pytest.fixture
def ratings(universo: pd.DataFrame) -> pd.DataFrame:
    return ratings_validos(universo)


# ---------------------------------------------------------------------------
# El universo
# ---------------------------------------------------------------------------


def test_un_universo_bien_formado_pasa(universo: pd.DataFrame) -> None:
    """La referencia: 30 empresas, 6 de estres, reparto 3/7/10/3/1."""
    validar_universo(universo)

    assert len(universo) == 30
    assert (universo["grupo"] == "estres").sum() == 6


def test_rechaza_un_numero_de_empresas_distinto(universo: pd.DataFrame) -> None:
    with pytest.raises(ConfiguracionInvalida, match="29 empresas"):
        validar_universo(universo.iloc[:29])


def test_rechaza_tickers_repetidos(universo: pd.DataFrame) -> None:
    repetido = universo.copy()
    repetido.loc[repetido.index[0], "ticker"] = repetido["ticker"].iloc[1]

    with pytest.raises(ConfiguracionInvalida, match="repetidos"):
        validar_universo(repetido)


def test_rechaza_un_cik_sin_los_diez_digitos(universo: pd.DataFrame) -> None:
    """El error clasico: el CSV leido como numero se come los ceros.

    Con `320193` en lugar de `0000320193`, todas las llamadas a la SEC de esa
    empresa fallan, y el mensaje de error de la API no dice por que.
    """
    roto = universo.copy()
    roto.loc[roto.index[0], "cik"] = "320193"

    with pytest.raises(ConfiguracionInvalida, match="ceros de la izquierda"):
        validar_universo(roto)


def test_rechaza_un_grupo_de_estres_del_tamano_equivocado(
    universo: pd.DataFrame,
) -> None:
    movida = universo.copy()
    movida.loc[movida["ticker"] == "VFC", "grupo"] = "base"

    with pytest.raises(ConfiguracionInvalida):
        validar_universo(movida)


def test_rechaza_una_empresa_de_estres_sin_motivo(universo: pd.DataFrame) -> None:
    """Un grupo sobremuestreado a proposito tiene que decir por que."""
    sin_motivo = universo.copy()
    sin_motivo.loc[sin_motivo["ticker"] == "VFC", "motivo"] = ""

    with pytest.raises(ConfiguracionInvalida, match="no explican su inclusion"):
        validar_universo(sin_motivo)


def test_rechaza_un_reparto_del_grupo_base_incorrecto(
    universo: pd.DataFrame,
) -> None:
    """Un reparto mal hecho invalida la validacion ordinal de la fase 3."""
    desviado = universo.copy()
    primera_bbb = desviado[
        (desviado["grupo"] == "base") & (desviado["categoria_rating"] == "BBB")
    ].index[0]
    desviado.loc[primera_bbb, "categoria_rating"] = "A"

    with pytest.raises(ConfiguracionInvalida, match="reparto del grupo base"):
        validar_universo(desviado)


def test_rechaza_un_grupo_desconocido(universo: pd.DataFrame) -> None:
    raro = universo.copy()
    raro.loc[raro.index[0], "grupo"] = "control"

    with pytest.raises(ConfiguracionInvalida, match="grupos desconocidos"):
        validar_universo(raro)


# ---------------------------------------------------------------------------
# Identidad contra el regulador (FR-027)
# ---------------------------------------------------------------------------


def cliente_falso(mapa: dict, registros: dict):
    """Cliente de la SEC con transporte falso.

    Args:
        mapa: ticker -> CIK de 10 digitos.
        registros: CIK -> cuerpo del registro de presentaciones.
    """
    cuerpo_mapa = json.dumps(
        {
            str(i): {"cik_str": int(cik), "ticker": t, "title": t}
            for i, (t, cik) in enumerate(mapa.items())
        }
    ).encode()

    def descargar(url: str, user_agent: str) -> tuple[int, bytes]:
        if "company_tickers" in url:
            return 200, cuerpo_mapa
        for cik, registro in registros.items():
            if cik in url:
                return 200, json.dumps(registro).encode()
        return 404, b""

    return crear_cliente(
        "Pruebas pruebas@ejemplo.com",
        descargar=descargar,
        esperar=lambda _: None,
    )


def test_detecta_que_un_ticker_cambio_de_dueno() -> None:
    """**El caso real que motivo FR-027.**

    `PARA` fue Paramount Global durante la ventana y hoy pertenece a Parabolic
    Technologies. El proveedor de precios devolvia una serie con un 99,8 % de
    cobertura, asi que sin esta comprobacion el panel se habria generado
    completo mezclando dos empresas, sin que nada fallara.
    """
    universo = pd.DataFrame(
        [
            {
                "ticker": "PARA",
                "cik": "0001826011",
                "nombre": "Paramount Global",
                "sector": "Medios",
                "grupo": "estres",
                "categoria_rating": "BB",
                "motivo": "rebaja a grado especulativo",
            }
        ]
    )
    cliente = cliente_falso(
        {"PARA": "0001826011"},
        {
            "0001826011": {
                "name": "Parabolic Technologies, Inc.",
                "sic": "7372",
                "sicDescription": "Services-Prepackaged Software",
            }
        },
    )

    with pytest.raises(ConfiguracionInvalida) as error:
        validar_contra_regulador(universo, cliente)

    assert "Parabolic" in str(error.value)
    assert "cambiado de dueno" in str(error.value)


def test_detecta_un_cik_que_no_corresponde_al_ticker() -> None:
    """Si el archivo trae otro CIK, los balances serian de otra empresa."""
    universo = pd.DataFrame(
        [
            {
                "ticker": "INTC",
                "cik": "0000999999",
                "nombre": "Intel",
                "sector": "Semiconductores",
                "grupo": "base",
                "categoria_rating": "BBB",
                "motivo": "",
            }
        ]
    )
    cliente = cliente_falso(
        {"INTC": "0000050863"},
        {"0000050863": {"name": "INTEL CORP", "sic": "3674"}},
    )

    with pytest.raises(ConfiguracionInvalida, match="pertenece al CIK"):
        validar_contra_regulador(universo, cliente)


def test_excluye_a_las_financieras_por_su_codigo_sic() -> None:
    """Se usa el codigo del regulador, no la columna de sector del archivo.

    Que alguien escriba 'Tecnologia' en el CSV no prueba nada.
    """
    universo = pd.DataFrame(
        [
            {
                "ticker": "BNK",
                "cik": "0000000001",
                "nombre": "Banco Ejemplo",
                "sector": "Tecnologia",  # mal etiquetado a proposito
                "grupo": "base",
                "categoria_rating": "A",
                "motivo": "",
            }
        ]
    )
    cliente = cliente_falso(
        {"BNK": "0000000001"},
        {
            "0000000001": {
                "name": "Banco Ejemplo",
                "sic": "6022",
                "sicDescription": "State Commercial Banks",
            }
        },
    )

    with pytest.raises(ConfiguracionInvalida, match="sector financiero"):
        validar_contra_regulador(universo, cliente)


def test_un_universo_coherente_pasa_la_comprobacion() -> None:
    """Con nombres en formatos distintos pero compatibles."""
    universo = pd.DataFrame(
        [
            {
                "ticker": "VFC",
                "cik": "0000103379",
                "nombre": "VF Corporation",
                "sector": "Consumo",
                "grupo": "estres",
                "categoria_rating": "BB",
                "motivo": "cruce a grado especulativo",
            }
        ]
    )
    cliente = cliente_falso(
        {"VFC": "0000103379"},
        {"0000103379": {"name": "V F CORP", "sic": "2320"}},
    )

    validar_contra_regulador(universo, cliente)  # no debe lanzar


@pytest.mark.parametrize(
    "declarado,registrado,compatible",
    [
        ("VF Corporation", "V F CORP", True),
        ("Intel", "INTEL CORP", True),
        ("3M Company", "3M CO", True),
        ("Estee Lauder Companies", "ESTEE LAUDER COMPANIES INC", True),
        ("Paramount Global", "Parabolic Technologies, Inc.", False),
        ("Boeing", "LOCKHEED MARTIN CORP", False),
        ("", "INTEL CORP", False),
    ],
)
def test_comparacion_de_nombres(
    declarado: str, registrado: str, compatible: bool
) -> None:
    """La regla tolera el formato pero no confunde empresas distintas."""
    assert _nombres_compatibles(declarado, registrado) is compatible


# ---------------------------------------------------------------------------
# Ratings
# ---------------------------------------------------------------------------


def test_unos_ratings_bien_formados_pasan(
    ratings: pd.DataFrame, universo: pd.DataFrame
) -> None:
    validar_ratings(ratings, universo)


def test_rechaza_un_rating_sin_fuente(
    ratings: pd.DataFrame, universo: pd.DataFrame
) -> None:
    """Un dato sin fuente citable no entra en la tabla (FR-022)."""
    sin_url = ratings.copy()
    sin_url.loc[sin_url.index[0], "fuente_url"] = ""

    with pytest.raises(ConfiguracionInvalida, match="sin fuente citable"):
        validar_ratings(sin_url, universo)


def test_rechaza_un_rating_sin_fecha_de_consulta(
    ratings: pd.DataFrame, universo: pd.DataFrame
) -> None:
    sin_fecha = ratings.copy()
    sin_fecha.loc[sin_fecha.index[0], "fecha_consulta"] = ""

    with pytest.raises(ConfiguracionInvalida, match="fecha de consulta"):
        validar_ratings(sin_fecha, universo)


def test_rechaza_una_empresa_sin_calificacion_vigente(
    ratings: pd.DataFrame, universo: pd.DataFrame
) -> None:
    sin_vigente = ratings[
        ~((ratings["ticker"] == "VFC") & (ratings["tipo"] == "vigente"))
    ]

    with pytest.raises(ConfiguracionInvalida, match="no tienen calificacion vigente"):
        validar_ratings(sin_vigente, universo)


def test_rechaza_una_empresa_que_no_declara_si_tuvo_cambios(
    ratings: pd.DataFrame, universo: pd.DataFrame
) -> None:
    """Distinguir 'no tuvo cambios' de 'no se consulto' (FR-022)."""
    muda = ratings[
        ~((ratings["ticker"] == "BASE1") & (ratings["tipo"] == "sin_cambios"))
    ]

    with pytest.raises(ConfiguracionInvalida, match="no declaran si tuvieron"):
        validar_ratings(muda, universo)


def test_rechaza_un_nivel_de_fuente_desconocido(
    ratings: pd.DataFrame, universo: pd.DataFrame
) -> None:
    raro = ratings.copy()
    raro.loc[raro.index[0], "fuente_nivel"] = "blog"

    with pytest.raises(ConfiguracionInvalida, match="niveles de fuente"):
        validar_ratings(raro, universo)


def test_rechaza_una_calificacion_en_la_escala_de_otra_agencia(
    ratings: pd.DataFrame, universo: pd.DataFrame
) -> None:
    """**Error real cometido al generar la tabla.**

    Moody's escribe `Baa2` donde S&P escribe `BBB`: son notaciones
    incompatibles. Atribuir a S&P una calificacion de Moody's pasaba
    inadvertido, porque el escalon numerico sale bien y el criterio de estres
    tampoco se entera.
    """
    mal = ratings.copy()
    mal.loc[mal.index[0], "agencia"] = "S&P"
    mal.loc[mal.index[0], "calificacion"] = "Baa2"

    with pytest.raises(ConfiguracionInvalida, match="escala de otra"):
        validar_ratings(mal, universo)


def test_rechaza_una_calificacion_de_sp_atribuida_a_moodys(
    ratings: pd.DataFrame, universo: pd.DataFrame
) -> None:
    """Y al contrario: `BBB+` no es notacion de Moody's."""
    mal = ratings.copy()
    mal.loc[mal.index[0], "agencia"] = "Moody's"
    mal.loc[mal.index[0], "calificacion"] = "BBB+"

    with pytest.raises(ConfiguracionInvalida, match="escala de otra"):
        validar_ratings(mal, universo)


def test_rechaza_una_agencia_desconocida(
    ratings: pd.DataFrame, universo: pd.DataFrame
) -> None:
    """Sin escala conocida no se puede comprobar la notacion."""
    mal = ratings.copy()
    mal.loc[mal.index[0], "agencia"] = "Una Agencia Cualquiera"

    with pytest.raises(ConfiguracionInvalida, match="agencias desconocidas"):
        validar_ratings(mal, universo)


def test_rechaza_ratings_de_empresas_ajenas_al_universo(
    ratings: pd.DataFrame, universo: pd.DataFrame
) -> None:
    intruso = pd.concat(
        [ratings, ratings.head(1).assign(ticker="AJENA")], ignore_index=True
    )

    with pytest.raises(ConfiguracionInvalida, match="no estan en el universo"):
        validar_ratings(intruso, universo)


# ---------------------------------------------------------------------------
# El criterio del grupo de estres
# ---------------------------------------------------------------------------


def test_el_criterio_de_estres_se_cumple_con_dos_escalones(
    ratings: pd.DataFrame, universo: pd.DataFrame
) -> None:
    """Las seis empresas del grupo tienen una caida de 7 a 9."""
    validar_criterio_estres(ratings, universo)


def test_rechaza_una_empresa_de_estres_con_una_sola_muesca(
    ratings: pd.DataFrame, universo: pd.DataFrame
) -> None:
    """**No se confia en que la fila diga 'rebaja': se cuentan escalones.**

    Es el caso de Boeing y de CVS: hubo rebaja, pero de un solo escalon, y el
    criterio elegido las descarta.
    """
    floja = ratings.copy()
    floja.loc[
        (floja["ticker"] == "VFC") & (floja["fecha"] == "2022-03-31"), "escalon"
    ] = "8"

    with pytest.raises(ConfiguracionInvalida, match="VFC"):
        validar_criterio_estres(floja, universo)


def test_el_cruce_a_grado_especulativo_basta_aunque_sea_un_escalon(
    ratings: pd.DataFrame, universo: pd.DataFrame
) -> None:
    """BBB- a BB+ es un escalon, pero cruza la frontera y cuenta."""
    cruce = ratings.copy()
    filtro = cruce["ticker"] == "WHR"
    cruce.loc[filtro & (cruce["fecha"] == "2022-03-31"), "escalon"] = "10"
    cruce.loc[filtro & (cruce["fecha"] == "2025-08-01"), "escalon"] = "11"
    cruce.loc[filtro & (cruce["tipo"] == "vigente"), "escalon"] = "11"

    validar_criterio_estres(cruce, universo)


# ---------------------------------------------------------------------------
# Eventos
# ---------------------------------------------------------------------------


def eventos_validos() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "ticker": "VFC",
                "fecha": "2024-03-15",
                "descripcion": "rebaja a grado especulativo",
                "fuente_url": "https://ejemplo/nota",
                "fecha_consulta": "2026-11-30",
            }
        ]
    )


def test_unos_eventos_bien_formados_pasan(universo: pd.DataFrame) -> None:
    validar_eventos(eventos_validos(), universo)


def test_una_tabla_de_eventos_vacia_es_valida(universo: pd.DataFrame) -> None:
    """La fase 5 la completa despues; no puede bloquear a la fase 3."""
    vacia = pd.DataFrame(columns=list(eventos_validos().columns))

    validar_eventos(vacia, universo)


def test_rechaza_un_evento_sin_fuente(universo: pd.DataFrame) -> None:
    sin_fuente = eventos_validos()
    sin_fuente.loc[0, "fuente_url"] = ""

    with pytest.raises(ConfiguracionInvalida, match="sin fuente citable"):
        validar_eventos(sin_fuente, universo)


def test_rechaza_un_evento_fuera_de_la_ventana(universo: pd.DataFrame) -> None:
    """Un evento de 2019 no se puede estudiar con datos de 2021 en adelante."""
    antiguo = eventos_validos()
    antiguo.loc[0, "fecha"] = "2019-05-01"

    with pytest.raises(ConfiguracionInvalida, match="fuera de la ventana"):
        validar_eventos(antiguo, universo)


# ---------------------------------------------------------------------------
# Carga completa
# ---------------------------------------------------------------------------


def test_la_carga_completa_lee_valida_y_devuelve_las_tres_tablas(tmp_path) -> None:
    """De punta a punta sobre archivos reales en disco."""
    universo = universo_valido()
    universo.to_csv(tmp_path / "universo.csv", index=False)
    ratings_validos(universo).to_csv(tmp_path / "ratings.csv", index=False)
    eventos_validos().to_csv(tmp_path / "eventos_estres.csv", index=False)

    entradas = cargar_y_validar(carpeta=tmp_path)

    assert len(entradas.universo) == 30
    assert len(entradas.eventos) == 1
    # El CIK tiene que seguir siendo texto de 10 digitos tras ir y volver del
    # disco: es donde se pierde si se lee como numero.
    assert entradas.universo["cik"].str.len().eq(10).all()


def test_la_carga_falla_si_falta_un_archivo(tmp_path) -> None:
    """Mejor un mensaje claro que un KeyError tres funciones mas adelante."""
    with pytest.raises(ConfiguracionInvalida, match="no existe"):
        cargar_y_validar(carpeta=tmp_path)
