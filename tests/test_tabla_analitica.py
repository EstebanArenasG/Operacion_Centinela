"""Controles sobre la tabla analítica (una fila por orden)."""


def test_controles_de_cuadre(controles_tabla):
    fallidos = controles_tabla.loc[~controles_tabla.cuadra, "control"].tolist()
    assert not fallidos, f"Controles que no cuadran: {fallidos}"


def test_una_fila_por_orden(tabla, interim):
    assert tabla.id_orden.is_unique
    assert len(tabla) == len(interim("ordenes_compra"))


def test_grupos(tabla):
    assert set(tabla.grupo) == {"PRIORIZAR", "VALIDACION"}
    # Las órdenes a priorizar no tienen resultado conocido.
    assert tabla.loc[tabla.grupo == "PRIORIZAR", "tuvo_incidencia"].isna().all()
    assert tabla.loc[tabla.grupo == "VALIDACION", "tuvo_incidencia"].notna().all()
