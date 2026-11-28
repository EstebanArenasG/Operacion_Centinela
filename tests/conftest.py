"""Utilidades compartidas por los tests.

Los tests de datos necesitan que el flujo se haya ejecutado antes
(python -m src.pipeline). Si faltan los archivos, se omiten con un aviso
en lugar de fallar, para que el repositorio sin datos siga pasando pytest.
"""
from pathlib import Path

import pandas as pd
import pytest

from src.config import ARCHIVO_RESULTADO, DATA_INTERIM, DOCS


def requiere(ruta: Path) -> Path:
    if not ruta.exists():
        pytest.skip(f"Falta {ruta.name}: ejecuta primero python -m src.pipeline")
    return ruta


@pytest.fixture(scope="session")
def resultado() -> pd.DataFrame:
    return pd.read_csv(requiere(ARCHIVO_RESULTADO), encoding="utf-8-sig")


@pytest.fixture(scope="session")
def tabla() -> pd.DataFrame:
    return pd.read_parquet(requiere(DATA_INTERIM / "tabla_analitica.parquet"))


@pytest.fixture(scope="session")
def interim():
    def leer(nombre: str) -> pd.DataFrame:
        return pd.read_parquet(requiere(DATA_INTERIM / f"{nombre}.parquet"))
    return leer


@pytest.fixture(scope="session")
def controles_tabla() -> pd.DataFrame:
    return pd.read_csv(requiere(DOCS / "controles_tabla_analitica.csv"))
