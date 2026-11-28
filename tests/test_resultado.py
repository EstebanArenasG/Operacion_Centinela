"""Controles sobre output/resultado_priorizacion.csv."""
import pandas as pd

from src.config import PLANTILLA_RESULTADOS, ruta_fuente

NIVELES = ["ALTO", "MEDIO", "BAJO", "SIN SEÑALES"]


def test_columnas_de_la_plantilla(resultado):
    plantilla = pd.read_csv(ruta_fuente(PLANTILLA_RESULTADOS), nrows=0).columns
    faltantes = set(plantilla) - set(resultado.columns)
    assert not faltantes, f"Faltan columnas de la plantilla: {faltantes}"


def test_incluye_todas_las_ordenes_a_priorizar(resultado, tabla):
    esperadas = set(tabla.loc[tabla.grupo == "PRIORIZAR", "id_orden"])
    assert resultado.id_orden.is_unique
    assert set(resultado.id_orden) == esperadas


def test_valores_validos(resultado):
    assert resultado.nivel_prioridad.isin(NIVELES).all()
    assert (resultado.puntaje_prioridad >= 0).all()
    assert resultado.razon_principal.notna().all()
    assert resultado.explicacion_para_negocio.str.len().gt(0).all()


def test_ranking_respeta_niveles(resultado):
    r = resultado.sort_values("ranking")
    assert r.ranking.tolist() == list(range(1, len(r) + 1))
    orden_nivel = r.nivel_prioridad.map({n: i for i, n in enumerate(NIVELES)})
    assert orden_nivel.is_monotonic_increasing


def test_integridad_siempre_alto(resultado, tabla):
    sin_proveedor = tabla.loc[(tabla.grupo == "PRIORIZAR") & tabla.proveedor_inexistente, "id_orden"]
    niveles = resultado.set_index("id_orden").loc[sin_proveedor, "nivel_prioridad"]
    assert (niveles == "ALTO").all()


def test_sin_senales_tiene_puntaje_cero(resultado):
    assert (resultado.loc[resultado.nivel_prioridad == "SIN SEÑALES", "puntaje_riesgo"] == 0).all()
