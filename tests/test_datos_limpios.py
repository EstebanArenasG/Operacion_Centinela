"""Controles sobre los datos limpios de data/interim/."""
import pandas as pd
import pytest

from src.config import FECHA_CORTE

CORTE = pd.Timestamp(FECHA_CORTE)


@pytest.mark.parametrize("tabla, llave", [
    ("ordenes_compra", ["id_orden"]),
    ("posiciones_orden", ["id_orden", "posicion"]),
    ("recepciones", ["id_recepcion"]),
    ("facturas", ["id_factura"]),
    ("proveedores", ["id_proveedor"]),
    ("incidencias_historicas", ["id_orden"]),
])
def test_llaves_unicas(interim, tabla, llave):
    df = interim(tabla)
    assert not df.duplicated(llave).any(), f"{tabla}: llave {llave} repetida"


def test_ids_sin_espacios(interim):
    ordenes = interim("ordenes_compra")
    assert (ordenes.id_orden == ordenes.id_orden.str.strip()).all()


@pytest.mark.parametrize("tabla, columna", [
    ("recepciones", "fecha_recepcion"),
    ("facturas", "fecha_carga_sistema"),
    ("movimientos_contables", "fecha_extraccion"),
])
def test_sin_informacion_futura(interim, tabla, columna):
    fechas = pd.to_datetime(interim(tabla)[columna])
    assert (fechas <= CORTE).all(), f"{tabla}.{columna} tiene fechas posteriores al corte"


def test_facturas_cuadran_con_su_detalle(interim):
    """detalle_facturas no se deduplica: cada factura debe cuadrar con sus líneas."""
    facturas = interim("facturas").set_index("id_factura").valor_factura
    detalle = interim("detalle_facturas").groupby("id_factura").valor_linea.sum()
    diferencia = (facturas - detalle.reindex(facturas.index).fillna(0)).abs()
    assert (diferencia <= 1).all(), f"{(diferencia > 1).sum()} facturas no cuadran con su detalle"


def test_incidencias_sin_nulos(interim):
    assert interim("incidencias_historicas").tuvo_incidencia.notna().all()
