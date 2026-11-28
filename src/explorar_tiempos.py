"""Paso 4b: exploración de tiempos y magnitudes antes de definir el puntaje.

Ninguna señal de la tabla analítica captura REGISTRO_TARDIO (8,7% de las
órdenes de validación). Este script mide demoras entre eventos del proceso y
magnitudes (facturado / pedido, recibido / pedido) y muestra, por decil, la
tasa de cada tipo de incidencia. Así los umbrales se eligen con evidencia.

Uso:
    python -m src.explorar_tiempos
Salida:
    docs/exploracion_tiempos.csv
"""
import duckdb
import pandas as pd

from src.config import DATA_INTERIM, DOCS, FUENTES

VARIABLES = [
    "max_dias_retraso_primera_recepcion",    # primera recepción vs entrega prevista
    "max_dias_retraso_ultima_recepcion",     # última recepción vs entrega prevista
    "dias_orden_a_primera_recepcion",
    "dias_ultima_recepcion_a_factura",
    "max_dias_documento_a_registro",         # factura: emisión -> registro
    "max_dias_registro_a_carga",             # factura: registro -> carga al sistema
    "max_dias_carga_a_contabilizacion",      # factura cargada -> movimiento REGISTRO
    "max_dias_documento_a_contabilizacion",
    "razon_facturado_pedido",
    "razon_recibido_pedido",
]

LAGS = """
WITH rec AS (
    SELECT id_orden, posicion, MIN(fecha_recepcion) AS primera, MAX(fecha_recepcion) AS ultima
    FROM recepciones GROUP BY id_orden, posicion
),
pos AS (
    SELECT p.id_orden,
           MAX(date_diff('day', p.fecha_entrega_prevista, r.primera)) AS max_dias_retraso_primera_recepcion,
           MAX(date_diff('day', p.fecha_entrega_prevista, r.ultima)) AS max_dias_retraso_ultima_recepcion,
           MAX(r.ultima) AS ultima_recepcion
    FROM posiciones_orden p
    LEFT JOIN rec r ON r.id_orden = p.id_orden AND r.posicion = p.posicion
    GROUP BY p.id_orden
),
reg AS (
    SELECT id_factura, MIN(fecha_contabilizacion) AS fecha_contab
    FROM movimientos_contables WHERE tipo_movimiento = 'REGISTRO' GROUP BY id_factura
),
pares AS (
    SELECT DISTINCT id_factura, id_orden FROM detalle_facturas WHERE id_orden IS NOT NULL
),
fac AS (
    SELECT x.id_orden,
           MAX(date_diff('day', f.fecha_documento, f.fecha_registro)) AS max_dias_documento_a_registro,
           MAX(date_diff('day', f.fecha_registro, f.fecha_carga_sistema)) AS max_dias_registro_a_carga,
           MAX(date_diff('day', f.fecha_carga_sistema, g.fecha_contab)) AS max_dias_carga_a_contabilizacion,
           MAX(date_diff('day', f.fecha_documento, g.fecha_contab)) AS max_dias_documento_a_contabilizacion,
           MIN(f.fecha_documento) AS primera_factura
    FROM pares x
    JOIN facturas f ON f.id_factura = x.id_factura
    LEFT JOIN reg g ON g.id_factura = x.id_factura
    GROUP BY x.id_orden
)
SELECT t.id_orden, t.grupo, t.tuvo_incidencia, t.tipo_incidencia,
       pos.max_dias_retraso_primera_recepcion,
       pos.max_dias_retraso_ultima_recepcion,
       date_diff('day', t.fecha_orden, t.primera_recepcion) AS dias_orden_a_primera_recepcion,
       date_diff('day', pos.ultima_recepcion, fac.primera_factura) AS dias_ultima_recepcion_a_factura,
       fac.max_dias_documento_a_registro,
       fac.max_dias_registro_a_carga,
       fac.max_dias_carga_a_contabilizacion,
       fac.max_dias_documento_a_contabilizacion,
       t.valor_facturado::DOUBLE / NULLIF(t.valor_orden, 0)::DOUBLE AS razon_facturado_pedido,
       t.cantidad_recibida::DOUBLE / NULLIF(t.cantidad_pedida, 0)::DOUBLE AS razon_recibido_pedido
FROM tabla_analitica t
LEFT JOIN pos ON pos.id_orden = t.id_orden
LEFT JOIN fac ON fac.id_orden = t.id_orden
"""


def main() -> None:
    con = duckdb.connect()
    for t in FUENTES + ["tabla_analitica"]:
        con.execute(
            f"CREATE OR REPLACE VIEW {t} AS SELECT * FROM "
            f"read_parquet('{(DATA_INTERIM / f'{t}.parquet').as_posix()}')"
        )
    con.execute(f"CREATE OR REPLACE TABLE lags AS {LAGS}")

    pd.set_option("display.width", 220)
    print("Tasas base en VALIDACION:")
    print(con.execute(
        "SELECT ROUND(AVG(tuvo_incidencia), 3) AS cualquier_incidencia, "
        "ROUND(AVG((tipo_incidencia = 'REGISTRO_TARDIO')::INT), 3) AS registro_tardio, "
        "ROUND(AVG((tipo_incidencia = 'RECEPCION_INCOMPLETA')::INT), 3) AS recepcion_incompleta, "
        "ROUND(AVG((tipo_incidencia = 'SOBREFACTURACION')::INT), 3) AS sobrefacturacion "
        "FROM lags WHERE grupo = 'VALIDACION'"
    ).df().to_string(index=False))

    resultados = []
    for var in VARIABLES:
        df = con.execute(f"""
            WITH b AS (
                SELECT {var} AS x, id_orden, tuvo_incidencia, tipo_incidencia
                FROM lags WHERE grupo = 'VALIDACION' AND {var} IS NOT NULL
            ),
            d AS (SELECT *, ntile(10) OVER (ORDER BY x, id_orden) AS decil FROM b)  -- id_orden desempata
            SELECT decil,
                   ROUND(MIN(x), 3) AS desde, ROUND(MAX(x), 3) AS hasta, COUNT(*) AS ordenes,
                   ROUND(AVG(tuvo_incidencia), 3) AS tasa_incidencia,
                   ROUND(AVG((tipo_incidencia = 'REGISTRO_TARDIO')::INT), 3) AS registro_tardio,
                   ROUND(AVG((tipo_incidencia = 'RECEPCION_INCOMPLETA')::INT), 3) AS recepcion_incompleta,
                   ROUND(AVG((tipo_incidencia = 'SOBREFACTURACION')::INT), 3) AS sobrefacturacion
            FROM d GROUP BY decil ORDER BY decil
        """).df()
        cobertura = con.execute(
            f"SELECT COUNT({var}), COUNT(*) FROM lags WHERE grupo = 'VALIDACION'"
        ).fetchone()
        print(f"\n=== {var} (con dato: {cobertura[0]:,} de {cobertura[1]:,} órdenes) ===")
        print(df.to_string(index=False))
        df.insert(0, "variable", var)
        resultados.append(df)

    pd.concat(resultados).to_csv(DOCS / "exploracion_tiempos.csv", index=False)
    print(f"\nGuardado en {DOCS / 'exploracion_tiempos.csv'}")


if __name__ == "__main__":
    main()