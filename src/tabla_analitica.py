"""Paso 4: tabla analítica a nivel de orden (una fila por id_orden).

Une las fuentes limpias sin multiplicar filas: cada fuente se AGREGA primero
a la granularidad de la unión (posición u orden) y solo después se une.
Calcula las señales de riesgo de cada orden y mide, con las órdenes de
enero a septiembre, qué tanto se asocia cada señal a incidencias reales.

Uso:
    python -m src.tabla_analitica
Salida:
    data/interim/tabla_analitica.parquet
    docs/controles_tabla_analitica.csv   (cuadres antes y después de unir)
    docs/senales_validacion.csv          (frecuencia y tasa de incidencia por señal)
"""
from datetime import date, timedelta

import duckdb
import pandas as pd

from src.config import DATA_INTERIM, DOCS, FECHA_CORTE, FUENTES

CORTE = f"DATE '{FECHA_CORTE}'"

# Gracia para exigir la recepción: una posición solo se evalúa si su entrega
# prevista venció hace más de estos días. La mediana de retraso de la primera
# recepción frente a la entrega prevista es ~25 días (explorar_tiempos.py); sin
# gracia, el 44% de las órdenes recientes salía marcado por mercancía aún en tránsito.
GRACIA_RECEPCION_DIAS = 30
LIMITE_ENTREGA = f"DATE '{date.fromisoformat(FECHA_CORTE) - timedelta(days=GRACIA_RECEPCION_DIAS)}'"

# Tolerancias (supuesto S3): diferencias menores se consideran redondeo.
TOL_CANTIDAD = 0.01   # unidades
TOL_VALOR = 0.01      # 1% sobre el valor de la posición
TOL_IMPORTE = 1       # unidades de moneda en cuadres contables

# Recepción incompleta: recibido / pedido por debajo de este umbral, solo en
# posiciones cuya entrega prevista ya venció. Elegido con explorar_tiempos.py:
# con razón < 0,642 la tasa de RECEPCION_INCOMPLETA es 19-28%; por encima, 0%.
UMBRAL_RECEPCION = 0.65

# admite_recepcion NO se usa en las reglas (S5): las posiciones con 0 y con 1
# tienen el mismo porcentaje de recepción (67,6%), la marca no refleja el proceso.

# Cada paso crea una tabla intermedia. Los importes se suman en DECIMAL
# para que los controles de cuadre sean exactos.
PASOS = [
    # --- Nivel posición ---------------------------------------------------
    ("pos", """
        SELECT p.id_orden, p.posicion, p.cuenta_contable, p.cantidad_pedida,
               p.valor_unitario, p.valor_posicion::DECIMAL(38, 2) AS valor_posicion,
               p.fecha_entrega_prevista, c.admite_recepcion, c.naturaleza
        FROM posiciones_orden p
        LEFT JOIN catalogo_cuentas c ON c.cuenta_contable = p.cuenta_contable
    """),
    ("rec_pos", """
        SELECT id_orden, posicion,
               SUM(cantidad_recibida::DECIMAL(38, 2)) AS cantidad_recibida,
               COUNT(*) AS n_recepciones,
               MIN(fecha_recepcion) AS primera_recepcion,
               COUNT(*) FILTER (WHERE cantidad_recibida <= 0) AS n_recepciones_no_positivas
        FROM recepciones
        GROUP BY id_orden, posicion
    """),
    # Solo facturas vigentes: una anulada no representa un cobro.
    ("fac_pos", """
        SELECT d.id_orden, d.posicion::BIGINT AS posicion,
               SUM(d.cantidad_facturada::DECIMAL(38, 2)) AS cantidad_facturada,
               SUM(d.valor_linea::DECIMAL(38, 2)) AS valor_facturado
        FROM detalle_facturas d
        JOIN facturas f ON f.id_factura = d.id_factura
        WHERE d.id_orden IS NOT NULL AND NOT f.es_anulada
        GROUP BY d.id_orden, d.posicion::BIGINT
    """),
    # Una fila por posición: las tres fuentes ya están a esa granularidad.
    ("posiciones_enriquecidas", """
        SELECT p.*,
               COALESCE(r.cantidad_recibida, 0) AS cantidad_recibida,
               COALESCE(r.n_recepciones, 0) AS n_recepciones,
               r.primera_recepcion,
               COALESCE(r.n_recepciones_no_positivas, 0) AS n_recepciones_no_positivas,
               COALESCE(f.cantidad_facturada, 0) AS cantidad_facturada,
               COALESCE(f.valor_facturado, 0) AS valor_facturado
        FROM pos p
        LEFT JOIN rec_pos r ON r.id_orden = p.id_orden AND r.posicion = p.posicion
        LEFT JOIN fac_pos f ON f.id_orden = p.id_orden AND f.posicion = p.posicion
    """),
    # --- Nivel orden: three-way match --------------------------------------
    ("ord_pos", f"""
        SELECT id_orden,
               COUNT(*) AS n_posiciones,
               SUM(cantidad_pedida) AS cantidad_pedida,
               SUM(valor_posicion) AS valor_orden,
               SUM(cantidad_recibida) AS cantidad_recibida,
               SUM(n_recepciones) AS n_recepciones,
               SUM(cantidad_facturada) AS cantidad_facturada,
               SUM(valor_facturado) AS valor_facturado,
               MIN(primera_recepcion) AS primera_recepcion,
               SUM(n_recepciones_no_positivas) AS n_recepciones_no_positivas,
               SUM(cantidad_pedida) FILTER (WHERE fecha_entrega_prevista < {LIMITE_ENTREGA}) AS cantidad_pedida_vencida,
               SUM(cantidad_recibida) FILTER (WHERE fecha_entrega_prevista < {LIMITE_ENTREGA}) AS cantidad_recibida_vencida,
               COUNT(*) FILTER (WHERE fecha_entrega_prevista < {LIMITE_ENTREGA}
                                AND cantidad_recibida < cantidad_pedida * {UMBRAL_RECEPCION}) AS pos_recepcion_incompleta,
               COUNT(*) FILTER (WHERE cantidad_facturada > 0
                                AND cantidad_recibida <= 0) AS pos_factura_sin_recepcion,
               COUNT(*) FILTER (WHERE cantidad_facturada > cantidad_recibida + {TOL_CANTIDAD}) AS pos_facturado_mayor_recibido,
               COUNT(*) FILTER (WHERE valor_facturado > valor_posicion * (1 + {TOL_VALOR})) AS pos_facturado_mayor_pedido,
               MAX(CASE WHEN cantidad_facturada > 0 AND valor_unitario > 0
                        THEN abs((valor_facturado / cantidad_facturada)::DOUBLE / valor_unitario - 1) END) AS max_desviacion_precio,
               COUNT(*) FILTER (WHERE cantidad_recibida < cantidad_pedida
                                AND fecha_entrega_prevista < {LIMITE_ENTREGA}) AS pos_recepcion_vencida,
               COUNT(*) FILTER (WHERE cantidad_recibida > cantidad_pedida + {TOL_CANTIDAD}) AS pos_sobre_recepcion
        FROM posiciones_enriquecidas
        GROUP BY id_orden
    """),
    # Segregación de funciones: ordenes_compra y usuarios_areas tienen llave única,
    # así que estos JOIN no multiplican recepciones.
    ("ord_rec_usuarios", """
        SELECT r.id_orden,
               COUNT(*) FILTER (WHERE r.usuario_recepcion = o.id_usuario_solicitante) AS n_rec_mismo_solicitante,
               COUNT(*) FILTER (WHERE u.activo = 0) AS n_rec_usuario_inactivo
        FROM recepciones r
        JOIN ordenes_compra o ON o.id_orden = r.id_orden
        LEFT JOIN usuarios_areas u ON u.id_usuario = r.usuario_recepcion
        GROUP BY r.id_orden
    """),
    # --- Nivel factura: situación contable al corte ------------------------
    ("fac_contable", """
        SELECT f.id_factura, f.id_proveedor, f.estado_factura, f.es_anulada,
               f.valor_factura, f.fecha_documento,
               date_diff('day', f.fecha_documento, f.fecha_carga_sistema) AS dias_documento_a_carga,
               COALESCE(m.neto, 0) AS neto_contable,
               COALESCE(m.reversos, 0) AS reversos,
               COALESCE(m.recontab, 0) AS recontab,
               NOT EXISTS (SELECT 1 FROM proveedores v WHERE v.id_proveedor = f.id_proveedor) AS proveedor_inexistente
        FROM facturas f
        LEFT JOIN (
            SELECT id_factura, SUM(importe) AS neto,
                   COUNT(*) FILTER (WHERE tipo_movimiento = 'REVERSO') AS reversos,
                   COUNT(*) FILTER (WHERE tipo_movimiento = 'RECONTABILIZACION') AS recontab
            FROM movimientos_contables GROUP BY id_factura
        ) m ON m.id_factura = f.id_factura
    """),
    # Pares únicos factura-orden: una factura puede cubrir varias órdenes
    # (cuenta en cada una), pero nunca se cuenta dos veces en la misma orden.
    ("ord_fac", f"""
        WITH pares AS (
            SELECT DISTINCT id_factura, id_orden FROM detalle_facturas WHERE id_orden IS NOT NULL
        )
        SELECT p.id_orden,
               COUNT(*) AS n_facturas,
               COUNT(*) FILTER (WHERE f.es_anulada) AS n_facturas_anuladas,
               COUNT(*) FILTER (WHERE f.estado_factura = 'PAGADA'
                                AND abs(f.neto_contable) < {TOL_IMPORTE}) AS n_pagadas_sin_contabilizar,
               COUNT(*) FILTER (WHERE NOT f.es_anulada AND f.estado_factura <> 'PAGADA'
                                AND abs(f.neto_contable) < {TOL_IMPORTE}) AS n_vigentes_sin_contabilizar,
               COUNT(*) FILTER (WHERE f.es_anulada
                                AND abs(f.neto_contable) >= {TOL_IMPORTE}) AS n_anuladas_contabilizadas,
               COUNT(*) FILTER (WHERE NOT f.es_anulada AND abs(f.neto_contable) >= {TOL_IMPORTE}
                                AND abs(f.valor_factura - f.neto_contable) > {TOL_IMPORTE}) AS n_descuadre_contable,
               COUNT(*) FILTER (WHERE NOT f.es_anulada AND f.reversos > 0 AND f.recontab > 0) AS n_reprocesos,
               COUNT(*) FILTER (WHERE f.proveedor_inexistente) AS n_facturas_proveedor_inexistente,
               MAX(f.dias_documento_a_carga) AS max_dias_documento_a_carga,
               MIN(f.fecha_documento) AS primera_factura
        FROM pares p
        JOIN fac_contable f ON f.id_factura = p.id_factura
        GROUP BY p.id_orden
    """),
    # --- Historial del proveedor sin información futura --------------------
    # Solo incidencias cerradas ANTES de la fecha de la orden (y antes del corte).
    # La incidencia de la propia orden nunca entra: no puede cerrarse antes de crearla.
    ("ord_hist_proveedor", f"""
        WITH inc AS (
            SELECT o.id_proveedor, i.fecha_cierre_incidencia
            FROM incidencias_historicas i
            JOIN ordenes_compra o ON o.id_orden = i.id_orden
            WHERE i.tuvo_incidencia = 1 AND i.cerrada_al_corte
        )
        SELECT o.id_orden, COUNT(inc.fecha_cierre_incidencia) AS n_incidencias_previas_proveedor
        FROM ordenes_compra o
        LEFT JOIN inc ON inc.id_proveedor = o.id_proveedor
                     AND inc.fecha_cierre_incidencia < COALESCE(o.fecha_orden, {CORTE})
        GROUP BY o.id_orden
    """),
    # --- Tabla final: una fila por orden -----------------------------------
    # Todas las tablas que se unen tienen una fila por id_orden o por llave única.
    ("tabla_analitica", """
        WITH prov AS (
            SELECT *, COUNT(*) OVER (PARTITION BY nombre_proveedor) > 1 AS nombre_duplicado
            FROM proveedores
        )
        SELECT o.id_orden, o.fecha_orden, o.fecha_orden_invalida, o.id_proveedor,
               o.id_usuario_solicitante, o.moneda, o.estado_orden, o.sociedad,
               CASE WHEN i.id_orden IS NULL THEN 'PRIORIZAR' ELSE 'VALIDACION' END AS grupo,
               i.tuvo_incidencia, i.tipo_incidencia,
               v.id_proveedor IS NULL AS proveedor_inexistente,
               COALESCE(v.estado = 'BLOQUEADO', FALSE) AS proveedor_bloqueado,
               v.riesgo_maestro AS riesgo_maestro_proveedor,
               COALESCE(v.nombre_duplicado, FALSE) AS proveedor_nombre_duplicado,
               date_diff('day', v.fecha_alta, o.fecha_orden) AS dias_antiguedad_proveedor,
               u.area_nombre AS area_solicitante,
               u.nivel_experiencia AS experiencia_solicitante,
               p.* EXCLUDE (id_orden),
               p.cantidad_recibida_vencida::DOUBLE / NULLIF(p.cantidad_pedida_vencida, 0) AS razon_recibido_vencido,
               percent_rank() OVER (PARTITION BY o.moneda ORDER BY p.valor_orden) AS percentil_valor_en_moneda,
               COALESCE(ru.n_rec_mismo_solicitante, 0) AS n_rec_mismo_solicitante,
               COALESCE(ru.n_rec_usuario_inactivo, 0) AS n_rec_usuario_inactivo,
               f.* EXCLUDE (id_orden),
               COALESCE(f.primera_factura < o.fecha_orden, FALSE) AS factura_antes_de_orden,
               COALESCE(p.primera_recepcion < o.fecha_orden, FALSE) AS recepcion_antes_de_orden,
               h.n_incidencias_previas_proveedor
        FROM ordenes_compra o
        LEFT JOIN incidencias_historicas i ON i.id_orden = o.id_orden
        LEFT JOIN prov v ON v.id_proveedor = o.id_proveedor
        LEFT JOIN usuarios_areas u ON u.id_usuario = o.id_usuario_solicitante
        LEFT JOIN ord_pos p ON p.id_orden = o.id_orden
        LEFT JOIN ord_rec_usuarios ru ON ru.id_orden = o.id_orden
        LEFT JOIN ord_fac f ON f.id_orden = o.id_orden
        LEFT JOIN ord_hist_proveedor h ON h.id_orden = o.id_orden
    """),
]

# Cuadres: lo que entra a la tabla analítica debe ser exactamente lo que hay en las fuentes.
CONTROLES = [
    ("filas = órdenes limpias",
     "SELECT COUNT(*) FROM tabla_analitica",
     "SELECT COUNT(*) FROM ordenes_compra"),
    ("id_orden único",
     "SELECT COUNT(DISTINCT id_orden) FROM tabla_analitica",
     "SELECT COUNT(*) FROM tabla_analitica"),
    ("cantidad pedida",
     "SELECT SUM(cantidad_pedida) FROM tabla_analitica",
     "SELECT SUM(cantidad_pedida) FROM posiciones_orden"),
    ("valor pedido",
     "SELECT SUM(valor_orden) FROM tabla_analitica",
     "SELECT SUM(valor_posicion::DECIMAL(38, 2)) FROM posiciones_orden"),
    ("cantidad recibida",
     "SELECT SUM(cantidad_recibida) FROM tabla_analitica",
     "SELECT SUM(cantidad_recibida::DECIMAL(38, 2)) FROM recepciones"),
    ("valor facturado vigente con orden",
     "SELECT SUM(valor_facturado) FROM tabla_analitica",
     ("SELECT SUM(d.valor_linea::DECIMAL(38, 2)) FROM detalle_facturas d "
      "JOIN facturas f ON f.id_factura = d.id_factura WHERE d.id_orden IS NOT NULL AND NOT f.es_anulada")),
    ("pares factura-orden",
     "SELECT SUM(n_facturas) FROM tabla_analitica",
     "SELECT COUNT(*) FROM (SELECT DISTINCT id_factura, id_orden FROM detalle_facturas WHERE id_orden IS NOT NULL)"),
]

# Señales candidatas (expresión booleana sobre tabla_analitica).
# Aquí solo se miden; el puntaje se define en el siguiente paso.
SENALES = {
    "proveedor_inexistente": "proveedor_inexistente",
    "proveedor_bloqueado": "proveedor_bloqueado",
    "proveedor_nombre_duplicado": "proveedor_nombre_duplicado",
    "proveedor_riesgo_alto": "riesgo_maestro_proveedor = 'ALTO'",
    "proveedor_nuevo_90d": "dias_antiguedad_proveedor < 90",
    "historial_incidencias_proveedor": "n_incidencias_previas_proveedor > 0",
    "fecha_orden_invalida": "fecha_orden_invalida",
    "recepcion_incompleta_orden": f"razon_recibido_vencido < {UMBRAL_RECEPCION}",
    "recepcion_incompleta_posicion": "pos_recepcion_incompleta > 0",
    "facturado_mayor_pedido_orden": f"valor_facturado > valor_orden * (1 + {TOL_VALOR})",
    "factura_sin_recepcion": "pos_factura_sin_recepcion > 0",
    "facturado_mayor_recibido": "pos_facturado_mayor_recibido > 0",
    "facturado_mayor_pedido": "pos_facturado_mayor_pedido > 0",
    "desviacion_precio_5pct": "max_desviacion_precio > 0.05",
    "recepcion_vencida": "pos_recepcion_vencida > 0",
    "sobre_recepcion": "pos_sobre_recepcion > 0",
    "recepcion_no_positiva": "n_recepciones_no_positivas > 0",
    "mismo_solicitante_recibe": "n_rec_mismo_solicitante > 0",
    "recepcion_usuario_inactivo": "n_rec_usuario_inactivo > 0",
    "pagada_sin_contabilizar": "n_pagadas_sin_contabilizar > 0",
    "vigente_sin_contabilizar": "n_vigentes_sin_contabilizar > 0",
    "anulada_contabilizada": "n_anuladas_contabilizadas > 0",
    "descuadre_contable": "n_descuadre_contable > 0",
    "reproceso_contable": "n_reprocesos > 0",
    "factura_proveedor_inexistente": "n_facturas_proveedor_inexistente > 0",
    "carga_tardia_factura_30d": "max_dias_documento_a_carga > 30",
    "factura_antes_de_orden": "factura_antes_de_orden",
    "recepcion_antes_de_orden": "recepcion_antes_de_orden",
    "valor_alto_p90": "percentil_valor_en_moneda >= 0.9",
    "solicitante_nuevo": "experiencia_solicitante = 'NUEVO'",
}


def cargar_interim(con) -> None:
    for t in FUENTES:
        con.execute(
            f"CREATE OR REPLACE VIEW {t} AS SELECT * FROM "
            f"read_parquet('{(DATA_INTERIM / f'{t}.parquet').as_posix()}')"
        )


def ejecutar_controles(con) -> pd.DataFrame:
    filas = []
    for nombre, sql_tabla, sql_fuente in CONTROLES:
        tabla = con.execute(sql_tabla).fetchone()[0]
        fuente = con.execute(sql_fuente).fetchone()[0]
        filas.append({"control": nombre, "tabla_analitica": tabla, "fuente": fuente,
                      "cuadra": tabla == fuente})
    return pd.DataFrame(filas)


def medir_senales(con) -> pd.DataFrame:
    """Para cada señal: cuántas órdenes la tienen en cada grupo y, en VALIDACION,
    qué tasa de incidencia tienen (lift = tasa con señal / tasa base)."""
    base = con.execute(
        "SELECT AVG(tuvo_incidencia) FROM tabla_analitica WHERE grupo = 'VALIDACION'"
    ).fetchone()[0]
    filas = []
    for nombre, expr in SENALES.items():
        r = con.execute(f"""
            SELECT
              COUNT(*) FILTER (WHERE grupo = 'PRIORIZAR' AND ({expr})),
              COUNT(*) FILTER (WHERE grupo = 'VALIDACION' AND ({expr})),
              AVG(tuvo_incidencia) FILTER (WHERE grupo = 'VALIDACION' AND ({expr})),
              AVG((tipo_incidencia = 'SOBREFACTURACION')::INT) FILTER (WHERE grupo = 'VALIDACION' AND ({expr})),
              AVG((tipo_incidencia = 'RECEPCION_INCOMPLETA')::INT) FILTER (WHERE grupo = 'VALIDACION' AND ({expr})),
              AVG((tipo_incidencia = 'REGISTRO_TARDIO')::INT) FILTER (WHERE grupo = 'VALIDACION' AND ({expr}))
            FROM tabla_analitica
        """).fetchone()
        tasa = r[2]
        filas.append({
            "senal": nombre,
            "ordenes_priorizar": r[0],
            "ordenes_validacion": r[1],
            "tasa_incidencia": round(tasa, 3) if tasa is not None else None,
            "lift": round(tasa / base, 2) if tasa is not None else None,
            "pct_sobrefacturacion": round(r[3], 3) if r[3] is not None else None,
            "pct_recepcion_incompleta": round(r[4], 3) if r[4] is not None else None,
            "pct_registro_tardio": round(r[5], 3) if r[5] is not None else None,
        })
    print(f"\nTasa base de incidencia en VALIDACION: {base:.3%}")
    return pd.DataFrame(filas).sort_values("lift", ascending=False, na_position="last")


def main() -> None:
    con = duckdb.connect()
    print("Cargando tablas limpias de data/interim/...")
    cargar_interim(con)

    for nombre, sql in PASOS:
        print(f"Construyendo {nombre}...")
        con.execute(f"CREATE OR REPLACE TABLE {nombre} AS {sql}")

    controles = ejecutar_controles(con)
    controles.to_csv(DOCS / "controles_tabla_analitica.csv", index=False)
    pd.set_option("display.width", 220)
    print("\n=== CONTROLES DE CUADRE ===")
    print(controles.to_string(index=False))
    if not controles.cuadra.all():
        raise ValueError("La tabla analítica no cuadra con las fuentes. Revisa los controles.")

    destino = (DATA_INTERIM / "tabla_analitica.parquet").as_posix()
    con.execute(f"COPY tabla_analitica TO '{destino}' (FORMAT PARQUET)")

    print("\n=== GRUPOS ===")
    print(con.execute(
        "SELECT grupo, COUNT(*) AS ordenes, ROUND(AVG(tuvo_incidencia), 4) AS tasa_incidencia "
        "FROM tabla_analitica GROUP BY grupo ORDER BY grupo"
    ).df().to_string(index=False))

    print("\n=== EVIDENCIA PARA S5: ¿QUÉ CUENTAS TIENEN RECEPCIONES? ===")
    print(con.execute(
        "SELECT admite_recepcion, naturaleza, COUNT(*) AS posiciones, "
        "ROUND(AVG((n_recepciones > 0)::INT), 3) AS pct_con_recepcion, "
        "ROUND(AVG((cantidad_facturada > 0)::INT), 3) AS pct_con_factura "
        "FROM posiciones_enriquecidas GROUP BY ALL ORDER BY ALL"
    ).df().to_string(index=False))

    senales = medir_senales(con)
    senales.to_csv(DOCS / "senales_validacion.csv", index=False)
    print("\n=== SEÑALES: FRECUENCIA Y ASOCIACIÓN CON INCIDENCIAS (ordenadas por lift) ===")
    print(senales.to_string(index=False))

    print(f"\nTabla analítica guardada en {destino}")


if __name__ == "__main__":
    main()