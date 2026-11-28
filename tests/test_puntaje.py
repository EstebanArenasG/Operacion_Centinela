"""Pruebas unitarias de la lógica del puntaje con datos sintéticos.
No necesitan los datos reales: siempre se ejecutan."""
import math

import pandas as pd
import pytest

from src import puntaje as P


def tabla_sintetica() -> pd.DataFrame:
    """100 órdenes de calibración con tasa base 20%. La señal fuerte
    (facturado > pedido) tiene 40 casos con 50% de incidencias (lift 2,5)."""
    n = 100
    df = pd.DataFrame({s: False for s in P.SENALES}, index=range(n))
    df["tuvo_incidencia"] = 0.0
    df.loc[:39, "facturado_mayor_pedido_orden"] = True
    df.loc[:19, "tuvo_incidencia"] = 1.0                      # 20 de 40 marcadas
    df.loc[:9, "proveedor_inexistente"] = True               # 10 casos de integridad
    df.loc[:4, "factura_sin_recepcion"] = True               # solo 5 casos
    df.loc[:49, "mismo_solicitante_recibe"] = True           # control
    return df


@pytest.fixture
def pesos():
    df = tabla_sintetica()
    return P.calcular_pesos(df, pd.Series(True, index=df.index)).set_index("senal")


def test_puntos_segun_lift(pesos):
    lift = 0.5 / 0.2
    assert pesos.loc["facturado_mayor_pedido_orden", "puntos"] == round(10 * math.log(lift))


def test_integridad_tiene_puntos_fijos(pesos):
    assert pesos.loc["proveedor_inexistente", "puntos"] == P.PUNTOS_INTEGRIDAD


def test_pocos_casos_no_suman(pesos):
    assert pesos.loc["factura_sin_recepcion", "puntos"] == 0


def test_controles_no_suman(pesos):
    assert pesos.loc["mismo_solicitante_recibe", "puntos"] == 0


def test_integridad_lleva_a_alto(pesos):
    df = tabla_sintetica()
    df["percentil_valor_en_moneda"] = 0.5
    df = P.puntuar(df, pesos.reset_index())
    assert (df.loc[df.proveedor_inexistente, "nivel_prioridad"] == "ALTO").all()
    assert (df.loc[df.puntaje_riesgo == 0, "nivel_prioridad"] == "SIN SEÑALES").all()


def test_formato_miles():
    assert P.miles(1234567.8) == "1.234.568"
