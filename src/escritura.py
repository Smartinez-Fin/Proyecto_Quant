"""Escritura atómica de tablas en disco.

Extraído de `src/data.py` para que `src/merton.py` pueda reutilizarlo sin
importar el orquestador de descarga. No es una preferencia de estilo: `data.py`
importa yfinance, de modo que `import src.merton` arrastraría toda la maquinaria
de descarga y sus dependencias de red solo para poder escribir un parquet. Eso
contradice el espíritu de FR-022, que exige que importar un módulo no tenga
efectos.
"""

from __future__ import annotations

import os
from pathlib import Path

import pandas as pd


def escribir_atomico(tabla: pd.DataFrame, ruta: Path) -> None:
    """Escribe una tabla sin dejar nunca un archivo a medias.

    Se escribe en un temporal y se renombra, que en el mismo sistema de
    archivos es una operación atómica. Si el proceso muere a mitad, el archivo
    anterior sigue intacto y no aparece uno nuevo incompleto (FR-018).

    El formato se deduce de la extensión: `.parquet` para las series y CSV en
    cualquier otro caso. En los dos se omite el índice, porque la clave del
    proyecto siempre es explícita en columnas.
    """
    ruta.parent.mkdir(parents=True, exist_ok=True)
    temporal = ruta.with_name(ruta.name + ".tmp")
    if ruta.suffix == ".parquet":
        tabla.to_parquet(temporal, index=False)
    else:
        tabla.to_csv(temporal, index=False, encoding="utf-8")
    os.replace(temporal, ruta)
