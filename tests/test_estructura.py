"""Controles de la estructura del proyecto. Se irán agregando controles
de datos (cuadre de importes, unicidad, fechas) en los siguientes pasos."""
from src.config import FUENTES, RAIZ


def test_estructura_basica():
    for carpeta in ["data/raw", "data/interim", "output", "src", "tests"]:
        assert (RAIZ / carpeta).is_dir(), f"Falta la carpeta {carpeta}"


def test_lista_de_fuentes_completa():
    assert len(FUENTES) == 10
    assert len(set(FUENTES)) == len(FUENTES)
