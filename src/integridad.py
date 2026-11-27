"""Paso 2: integridad referencial y coherencia básica entre fuentes.

Trabaja sobre los datos SIN duplicados exactos, excepto detalle_facturas,
cuyas filas idénticas son legítimas (ver NO_DEDUPLICAR y supuesto S1 del README).
Cada control cuenta los casos que lo incumplen frente al universo de su tabla.

Uso:
    python -m src.integridad
Salida:
    docs/integridad.csv  (una fila por control)
    consola: controles + muestras de valores problemáticos + distribuciones
"""
import duckdb
import pandas as pd

from src.config import DOCS, FUENTES, ruta_fuente

# Fecha de orden convertida de forma segura: NULL si el texto no es una fecha válida
FECHA_ORDEN = "try_strptime(o.fecha_orden, '%Y-%m-%d')::DATE"

# (categoría, control, tabla del universo, SQL que devuelve el número de casos)
CONTROLES = [
    # --- Llaves (después de quitar duplicados exactos) ---
    ("Llave", "proveedores: id_proveedor repetido", "proveedores",
     "SELECT COUNT(*) - COUNT(DISTINCT id_proveedor) FROM proveedores"),
     ("Llave", "posiciones_orden: (id_orden, posicion) repetido", "posiciones_orden",
     ("SELECT COUNT(*) FROM (SELECT id_orden, posicion FROM posiciones_orden "
      "GROUP BY ALL HAVING COUNT(*) > 1)")),
    ("Llave", "recepciones: id_recepcion repetido", "recepciones",
     "SELECT COUNT(*) - COUNT(DISTINCT id_recepcion) FROM recepciones"),
    ("Llave", "incidencias_historicas: id_orden repetido", "incidencias_historicas",
     "SELECT COUNT(*) - COUNT(DISTINCT id_orden) FROM incidencias_historicas"),

    # --- Formato ---
    ("Formato", "ordenes_compra: id_orden fuera del patrón OC + 8 dígitos", "ordenes_compra",
     "SELECT COUNT(*) FROM ordenes_compra WHERE NOT regexp_full_match(id_orden, 'OC[0-9]{8}')"),
    ("Formato", "ordenes_compra: fecha_orden no es fecha válida AAAA-MM-DD", "ordenes_compra",
     f"SELECT COUNT(*) FROM ordenes_compra o WHERE {FECHA_ORDEN} IS NULL"),

    # --- Huérfanos / integridad referencial ---
    ("Huérfano", "posiciones sin orden en ordenes_compra", "posiciones_orden",
     ("SELECT COUNT(*) FROM posiciones_orden p WHERE NOT EXISTS "
      "(SELECT 1 FROM ordenes_compra o WHERE o.id_orden = p.id_orden)")),
    ("Huérfano", "órdenes sin posiciones", "ordenes_compra",
     ("SELECT COUNT(*) FROM ordenes_compra o WHERE NOT EXISTS "
      "(SELECT 1 FROM posiciones_orden p WHERE p.id_orden = o.id_orden)")),
    ("Huérfano", "órdenes con proveedor inexistente en el maestro", "ordenes_compra",
     ("SELECT COUNT(*) FROM ordenes_compra o WHERE NOT EXISTS "
      "(SELECT 1 FROM proveedores v WHERE v.id_proveedor = o.id_proveedor)")),
    ("Huérfano", "facturas con proveedor inexistente en el maestro", "facturas",
     ("SELECT COUNT(*) FROM facturas f WHERE NOT EXISTS "
      "(SELECT 1 FROM proveedores v WHERE v.id_proveedor = f.id_proveedor)")),
    ("Huérfano", "órdenes con solicitante inexistente", "ordenes_compra",
     ("SELECT COUNT(*) FROM ordenes_compra o WHERE NOT EXISTS "
      "(SELECT 1 FROM usuarios_areas u WHERE u.id_usuario = o.id_usuario_solicitante)")),
    ("Huérfano", "recepciones sin posición de orden", "recepciones",
     ("SELECT COUNT(*) FROM recepciones r WHERE NOT EXISTS "
      "(SELECT 1 FROM posiciones_orden p WHERE p.id_orden = r.id_orden AND p.posicion = r.posicion)")),
    ("Huérfano", "detalle_facturas sin orden (id_orden nulo)", "detalle_facturas",
     "SELECT COUNT(*) FROM detalle_facturas WHERE id_orden IS NULL"),
    ("Huérfano", "detalle_facturas con posición inexistente", "detalle_facturas",
     ("SELECT COUNT(*) FROM detalle_facturas d WHERE d.id_orden IS NOT NULL AND NOT EXISTS "
      "(SELECT 1 FROM posiciones_orden p WHERE p.id_orden = d.id_orden "
      "AND p.posicion = d.posicion::BIGINT)")),
    ("Huérfano", "detalle_facturas sin cabecera de factura", "detalle_facturas",
     ("SELECT COUNT(*) FROM detalle_facturas d WHERE NOT EXISTS "
      "(SELECT 1 FROM facturas f WHERE f.id_factura = d.id_factura)")),
    ("Huérfano", "movimientos sin factura", "movimientos_contables",
     ("SELECT COUNT(*) FROM movimientos_contables m WHERE NOT EXISTS "
      "(SELECT 1 FROM facturas f WHERE f.id_factura = m.id_factura)")),
    ("Huérfano", "posiciones con cuenta fuera del catálogo", "posiciones_orden",
     ("SELECT COUNT(*) FROM posiciones_orden p WHERE NOT EXISTS "
      "(SELECT 1 FROM catalogo_cuentas c WHERE c.cuenta_contable = p.cuenta_contable)")),
    ("Huérfano", "movimientos con cuenta fuera del catálogo", "movimientos_contables",
     ("SELECT COUNT(*) FROM movimientos_contables m WHERE NOT EXISTS "
      "(SELECT 1 FROM catalogo_cuentas c WHERE c.cuenta_contable = m.cuenta_contable)")),

# --- Coherencia de negocio ---
    ("Coherencia", "posiciones: valor_posicion ≠ cantidad * valor_unitario (dif > 1)", "posiciones_orden",
     ("SELECT COUNT(*) FROM posiciones_orden "
      "WHERE abs(valor_posicion - cantidad_pedida * valor_unitario) > 1")),
    ("Coherencia", "recepciones con cantidad <= 0", "recepciones",
     "SELECT COUNT(*) FROM recepciones WHERE cantidad_recibida <= 0"),
    ("Coherencia", "posiciones con recibido acumulado > pedido", "posiciones_orden",
     ("SELECT COUNT(*) FROM (SELECT id_orden, posicion, SUM(cantidad_recibida) AS rec "
      "FROM recepciones GROUP BY ALL) r JOIN posiciones_orden p USING (id_orden, posicion) "
      "WHERE r.rec > p.cantidad_pedida")),
    ("Coherencia", "recepción anterior a la fecha de la orden", "recepciones",
     (f"SELECT COUNT(*) FROM recepciones r JOIN ordenes_compra o USING (id_orden) "
      f"WHERE r.fecha_recepcion < {FECHA_ORDEN}")),
    ("Coherencia", "facturas ANULADAS", "facturas",
     "SELECT COUNT(*) FROM facturas WHERE estado_factura = 'ANULADA'"),
    ("Coherencia", "facturas con fecha_registro < fecha_documento", "facturas",
     "SELECT COUNT(*) FROM facturas WHERE fecha_registro < fecha_documento"),
    ("Coherencia", "facturas: valor_factura ≠ suma de su detalle (dif > 1)", "facturas",
     ("SELECT COUNT(*) FROM facturas f JOIN (SELECT id_factura, SUM(valor_linea) AS s "
      "FROM detalle_facturas GROUP BY ALL) d USING (id_factura) "
      "WHERE abs(f.valor_factura - d.s) > 1")),
    ("Coherencia", "facturas: valor_factura ≠ neto contable (dif > 1)", "facturas",
     ("SELECT COUNT(*) FROM facturas f JOIN (SELECT id_factura, SUM(importe) AS s "
      "FROM movimientos_contables GROUP BY ALL) m USING (id_factura) "
      "WHERE abs(f.valor_factura - m.s) > 1")),
    ("Coherencia", "facturas con moneda distinta a la de su orden", "facturas",
     ("SELECT COUNT(DISTINCT d.id_factura) FROM detalle_facturas d "
      "JOIN facturas f USING (id_factura) JOIN ordenes_compra o USING (id_orden) "
      "WHERE f.moneda <> o.moneda")),
    ("Coherencia", "facturas con proveedor distinto al de su orden", "facturas",
     ("SELECT COUNT(DISTINCT d.id_factura) FROM detalle_facturas d "
      "JOIN facturas f USING (id_factura) JOIN ordenes_compra o USING (id_orden) "
      "WHERE f.id_proveedor <> o.id_proveedor")),
    ("Coherencia", "proveedores: mismo nombre con distinto id", "proveedores",
     ("SELECT COUNT(*) FROM (SELECT nombre_proveedor FROM proveedores "
      "GROUP BY ALL HAVING COUNT(DISTINCT id_proveedor) > 1)")),

    # --- Control interno ---
    ("Control", "recepción registrada por el mismo usuario que solicitó la orden", "recepciones",
     ("SELECT COUNT(*) FROM recepciones r JOIN ordenes_compra o USING (id_orden) "
      "WHERE r.usuario_recepcion = o.id_usuario_solicitante")),
    ("Control", "recepción registrada por usuario inactivo", "recepciones",
     ("SELECT COUNT(*) FROM recepciones r JOIN usuarios_areas u "
      "ON u.id_usuario = r.usuario_recepcion WHERE u.activo = 0")),

    # --- Contexto (no son errores, ayudan a entender el caso) ---
    ("Contexto", "órdenes sin registro en incidencias_historicas", "ordenes_compra",
     ("SELECT COUNT(*) FROM ordenes_compra o WHERE NOT EXISTS "
      "(SELECT 1 FROM incidencias_historicas i WHERE i.id_orden = o.id_orden)")),
    ("Contexto", "incidencias con tuvo_incidencia = 1", "incidencias_historicas",
     "SELECT COUNT(*) FROM incidencias_historicas WHERE tuvo_incidencia = 1"),
]

# Consultas exploratorias para entender los hallazgos de formato y fechas
MUESTRAS = {
    "id_orden fuera de patrón (muestra)":
        "SELECT id_orden, length(id_orden) AS largo FROM ordenes_compra "
        "WHERE NOT regexp_full_match(id_orden, 'OC[0-9]{8}') LIMIT 10",
    "fecha_orden inválida (valores más frecuentes)":
        "SELECT fecha_orden, COUNT(*) AS n FROM ordenes_compra "
        "WHERE try_strptime(fecha_orden, '%Y-%m-%d') IS NULL GROUP BY ALL ORDER BY n DESC LIMIT 10",
    "monedas en órdenes y facturas":
        "SELECT 'orden' AS fuente, moneda, COUNT(*) AS n FROM ordenes_compra GROUP BY ALL "
        "UNION ALL SELECT 'factura', moneda, COUNT(*) FROM facturas GROUP BY ALL ORDER BY 1, 2",
    "tipos de movimiento contable":
        "SELECT tipo_movimiento, COUNT(*) AS n, SUM(importe < 0)::INT AS negativos, "
        "COUNT(referencia_movimiento) AS con_referencia FROM movimientos_contables GROUP BY ALL",
    "catálogo de cuentas":
        "SELECT * FROM catalogo_cuentas ORDER BY cuenta_contable",
    "incidencias por tipo y estado":
        "SELECT tuvo_incidencia, tipo_incidencia, estado_gestion, COUNT(*) AS n "
        "FROM incidencias_historicas GROUP BY ALL ORDER BY 1, 2, 3",
    "rango de fechas por fuente (para definir la fecha de corte)":
        "SELECT 'ordenes.fecha_orden' AS campo, MIN(try_strptime(fecha_orden, '%Y-%m-%d'))::DATE AS min, "
        "MAX(try_strptime(fecha_orden, '%Y-%m-%d'))::DATE AS max FROM ordenes_compra "
        "UNION ALL SELECT 'recepciones.fecha_recepcion', MIN(fecha_recepcion), MAX(fecha_recepcion) FROM recepciones "
        "UNION ALL SELECT 'facturas.fecha_documento', MIN(fecha_documento), MAX(fecha_documento) FROM facturas "
        "UNION ALL SELECT 'facturas.fecha_carga_sistema', MIN(fecha_carga_sistema), MAX(fecha_carga_sistema) FROM facturas "
        "UNION ALL SELECT 'movimientos.fecha_contabilizacion', MIN(fecha_contabilizacion), MAX(fecha_contabilizacion) FROM movimientos_contables "
        "UNION ALL SELECT 'movimientos.fecha_extraccion', MIN(fecha_extraccion), MAX(fecha_extraccion) FROM movimientos_contables "
        "UNION ALL SELECT 'incidencias.fecha_cierre', MIN(fecha_cierre_incidencia), MAX(fecha_cierre_incidencia) FROM incidencias_historicas",
}

# Fuentes cuyas filas idénticas son legítimas y NO se deduplican.
# detalle_facturas no tiene llave de línea, y el diagnóstico C1 demostró que con
# todas sus filas el 100% de las facturas cuadra con su cabecera; al quitar las
# filas idénticas, 16.550 facturas (22%) dejan de cuadrar. Ver docs/bitacora.md.
NO_DEDUPLICAR = {"detalle_facturas"}


def cargar_sin_duplicados(con: duckdb.DuckDBPyConnection) -> None:
    """Carga cada CSV como tabla en memoria quitando duplicados exactos,
    salvo las fuentes de NO_DEDUPLICAR.
    En las demás fuentes el duplicado está probado: repite su llave
    (id_recepcion, id_proveedor, (id_orden, posicion), id_orden).
    fecha_orden se deja como texto a propósito, porque trae valores inválidos."""
    for f in FUENTES:
        distinct = "" if f in NO_DEDUPLICAR else "DISTINCT"
        con.execute(
            f"CREATE OR REPLACE TABLE {f} AS SELECT {distinct} * FROM "
            f"read_csv_auto('{ruta_fuente(f).as_posix()}', sample_size=-1)"
        )


def main() -> None:
    DOCS.mkdir(exist_ok=True)
    con = duckdb.connect()
    print("Cargando fuentes...")
    cargar_sin_duplicados(con)

    filas = []
    for categoria, control, tabla, sql in CONTROLES:
        casos = con.execute(sql).fetchone()[0]
        universo = con.execute(f"SELECT COUNT(*) FROM {tabla}").fetchone()[0]
        filas.append({
            "categoria": categoria,
            "control": control,
            "casos": casos,
            "universo": universo,
            "pct": round(100 * casos / universo, 2) if universo else 0,
        })
    resultado = pd.DataFrame(filas)
    resultado.to_csv(DOCS / "integridad.csv", index=False)

    pd.set_option("display.width", 220)
    pd.set_option("display.max_colwidth", 75)
    print("\n=== CONTROLES DE INTEGRIDAD ===")
    print(resultado.to_string(index=False))

    for titulo, sql in MUESTRAS.items():
        print(f"\n=== {titulo.upper()} ===")
        print(con.execute(sql).df().to_string(index=False))

    print(f"\nControles guardados en {DOCS / 'integridad.csv'}")


if __name__ == "__main__":
    main()
