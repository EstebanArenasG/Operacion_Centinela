"""Paso 2b: diagnóstico de los hallazgos de integridad.

Responde preguntas concretas que dejaron los controles, antes de decidir
la limpieza. Trabaja sobre las mismas tablas sin duplicados de integridad.py.

Uso:
    python -m src.diagnostico
"""
import duckdb
import pandas as pd

from src.config import ruta_fuente
from src.integridad import cargar_sin_duplicados

DIAGNOSTICOS = {
    # A. ¿El id_orden raro tiene espacios? ¿Las 4 posiciones huérfanas son de esa orden?
    "A1. id_orden fuera de patrón: largo con y sin espacios":
        "SELECT '[' || id_orden || ']' AS id_entre_corchetes, length(id_orden) AS largo, "
        "length(trim(id_orden)) AS largo_sin_espacios FROM ordenes_compra "
        "WHERE NOT regexp_full_match(id_orden, 'OC[0-9]{8}')",
    "A2. posiciones huérfanas: ¿cruzan si se quitan espacios?":
        "SELECT p.id_orden, p.posicion, "
        "EXISTS (SELECT 1 FROM ordenes_compra o WHERE trim(o.id_orden) = p.id_orden) AS cruza_con_trim "
        "FROM posiciones_orden p WHERE NOT EXISTS "
        "(SELECT 1 FROM ordenes_compra o WHERE o.id_orden = p.id_orden)",

    # B. La fecha inválida: ¿día y mes invertidos? Se compara con sus eventos posteriores.
    "B. orden con fecha inválida y sus fechas relacionadas":
        "SELECT o.id_orden, o.fecha_orden, "
        "(SELECT MIN(fecha_entrega_prevista) FROM posiciones_orden p WHERE p.id_orden = o.id_orden) AS primera_entrega_prevista, "
        "(SELECT MIN(fecha_recepcion) FROM recepciones r WHERE r.id_orden = o.id_orden) AS primera_recepcion "
        "FROM ordenes_compra o WHERE try_strptime(o.fecha_orden, '%Y-%m-%d') IS NULL",

    # C. 22% de facturas no cuadra con su detalle: ¿lo causa quitar duplicados?
    "C1. descuadre factura vs detalle: con y sin quitar duplicados":
        "WITH crudo AS (SELECT id_factura, SUM(valor_linea) AS s FROM detalle_crudo GROUP BY ALL), "
        "limpio AS (SELECT id_factura, SUM(valor_linea) AS s FROM detalle_facturas GROUP BY ALL) "
        "SELECT "
        "SUM((abs(f.valor_factura - c.s) > 1)::INT) AS descuadres_detalle_crudo, "
        "SUM((abs(f.valor_factura - l.s) > 1)::INT) AS descuadres_detalle_sin_duplicados "
        "FROM facturas f JOIN crudo c USING (id_factura) JOIN limpio l USING (id_factura)",
    "C2. descuadre factura vs detalle: razón valor_factura / suma_detalle (más frecuentes)":
        "SELECT round(f.valor_factura / d.s, 3) AS razon, COUNT(*) AS facturas "
        "FROM facturas f JOIN (SELECT id_factura, SUM(valor_linea) AS s FROM detalle_facturas GROUP BY ALL) d "
        "USING (id_factura) WHERE abs(f.valor_factura - d.s) > 1 "
        "GROUP BY ALL ORDER BY facturas DESC LIMIT 10",
    "C3. descuadre factura vs detalle por estado de factura":
        "SELECT f.estado_factura, COUNT(*) AS facturas, "
        "SUM((abs(f.valor_factura - d.s) > 1)::INT) AS con_descuadre "
        "FROM facturas f JOIN (SELECT id_factura, SUM(valor_linea) AS s FROM detalle_facturas GROUP BY ALL) d "
        "USING (id_factura) GROUP BY ALL ORDER BY 1",

    # D. 3.392 facturas no cuadran con contabilidad = 6.101 reversos - 2.709 recontabilizaciones.
    #    ¿Son facturas reversadas sin volver a contabilizar? ¿Coinciden con las anuladas?
    "D. descuadre contable según estado y tipo de movimientos":
        "WITH m AS (SELECT id_factura, SUM(importe) AS neto, "
        "SUM((tipo_movimiento = 'REVERSO')::INT) AS reversos, "
        "SUM((tipo_movimiento = 'RECONTABILIZACION')::INT) AS recontab "
        "FROM movimientos_contables GROUP BY ALL) "
        "SELECT f.estado_factura, (abs(f.valor_factura - m.neto) > 1) AS descuadre, "
        "(abs(m.neto) < 1) AS neto_cero, m.reversos, m.recontab, COUNT(*) AS facturas "
        "FROM facturas f JOIN m USING (id_factura) GROUP BY ALL ORDER BY ALL",

    # E. ¿Las 27.184 órdenes sin historial son las más recientes? (define el universo a priorizar)
    #    incidencias tiene una fila por orden (control de llave = 0), así que el LEFT JOIN no duplica.
    "E. órdenes por mes: total y sin registro de incidencias":
        "SELECT strftime(try_strptime(o.fecha_orden, '%Y-%m-%d'), '%Y-%m') AS mes, "
        "COUNT(*) AS ordenes, COUNT(*) FILTER (WHERE i.id_orden IS NULL) AS sin_historial "
        "FROM ordenes_compra o LEFT JOIN incidencias_historicas i ON i.id_orden = trim(o.id_orden) "
        "GROUP BY ALL ORDER BY 1",

    # F. Fila de incidencias con tuvo_incidencia nulo
    "F. incidencias con tuvo_incidencia nulo":
        "SELECT * FROM incidencias_historicas WHERE tuvo_incidencia IS NULL",
}


def main() -> None:
    con = duckdb.connect()
    print("Cargando fuentes sin duplicados exactos...")
    cargar_sin_duplicados(con)
    # Copia del detalle CON duplicados, solo para el diagnóstico C1
    con.execute(
        "CREATE OR REPLACE VIEW detalle_crudo AS SELECT * FROM "
        f"read_csv_auto('{ruta_fuente('detalle_facturas').as_posix()}', sample_size=-1)"
    )

    pd.set_option("display.width", 220)
    for titulo, sql in DIAGNOSTICOS.items():
        print(f"\n=== {titulo} ===")
        print(con.execute(sql).df().to_string(index=False))


if __name__ == "__main__":
    main()
