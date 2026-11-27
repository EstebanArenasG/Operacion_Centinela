"""Paso 3: limpieza. Aplica las decisiones tomadas en integridad y diagnóstico
y deja una foto de los datos tal como se conocían a la fecha de corte.

Cada paso registra en un log cuántas filas cambia y cómo se mueven los totales
de cantidades e importes, para demostrar que ninguna cifra cambia sin motivo.

Uso:
    python -m src.limpieza
Salida:
    data/interim/<fuente>.parquet   (una tabla limpia por fuente)
    docs/log_limpieza.csv           (antes / después de cada paso)
"""
import duckdb
import pandas as pd

from src.config import DATA_INTERIM, DOCS, FECHA_CORTE, FUENTES, ruta_fuente

CORTE = f"DATE '{FECHA_CORTE}'"

# detalle_facturas no tiene llave de línea y sus filas idénticas son legítimas
# (con todas las filas el 100% de las facturas cuadra con su cabecera).
NO_DEDUPLICAR = {"detalle_facturas"}

# Llave de cada fuente: después de limpiar debe ser única, si no el flujo se detiene.
LLAVES = {
    "ordenes_compra": ["id_orden"],
    "posiciones_orden": ["id_orden", "posicion"],
    "recepciones": ["id_recepcion"],
    "facturas": ["id_factura"],
    "movimientos_contables": ["id_movimiento"],
    "incidencias_historicas": ["id_orden"],
    "proveedores": ["id_proveedor"],
    "usuarios_areas": ["id_usuario"],
    "catalogo_cuentas": ["cuenta_contable"],
}

# Totales de control por fuente. Se suman sin distinguir moneda: no son cifras
# de negocio, solo sirven para comprobar que un paso no altera los importes.
METRICAS = {
    "posiciones_orden": ["cantidad_pedida", "valor_posicion"],
    "recepciones": ["cantidad_recibida"],
    "facturas": ["valor_factura"],
    "detalle_facturas": ["cantidad_facturada", "valor_linea"],
    "movimientos_contables": ["importe"],
}


class Log:
    """Guarda, para cada paso, filas y totales antes y después."""

    def __init__(self, con: duckdb.DuckDBPyConnection):
        self.con = con
        self.filas = []

    def foto(self, tabla: str) -> dict:
        # Se suma en DECIMAL y no en DOUBLE: con DOUBLE el resultado depende del
        # orden de las filas (un DISTINCT las reordena) y aparecen diferencias
        # falsas de centavos. En DECIMAL la suma es exacta.
        metricas = METRICAS.get(tabla, [])
        sumas = "".join(f", SUM({m}::DECIMAL(38, 2))" for m in metricas)
        valores = self.con.execute(f"SELECT COUNT(*){sumas} FROM {tabla}").fetchone()
        return dict(zip(["filas"] + metricas, valores))

    def registrar(self, tabla: str, paso: str, motivo: str, antes: dict, despues: dict) -> None:
        for medida, valor_antes in antes.items():
            self.filas.append({
                "tabla": tabla,
                "paso": paso,
                "motivo": motivo,
                "medida": medida,
                "antes": valor_antes,
                "despues": despues[medida],
                "diferencia": round((despues[medida] or 0) - (valor_antes or 0), 2),
            })

    def aplicar(self, tabla: str, paso: str, motivo: str, *sentencias: str) -> None:
        """Toma la foto, ejecuta las sentencias SQL y registra el cambio."""
        antes = self.foto(tabla)
        for sql in sentencias:
            self.con.execute(sql)
        self.registrar(tabla, paso, motivo, antes, self.foto(tabla))


def columnas_texto(con: duckdb.DuckDBPyConnection, tabla: str) -> list[str]:
    tipos = con.execute(f"DESCRIBE {tabla}").df()
    return tipos.loc[tipos.column_type == "VARCHAR", "column_name"].tolist()


def cargar(con, log: Log) -> None:
    """1. Carga cada CSV tal cual viene."""
    for t in FUENTES:
        con.execute(
            f"CREATE OR REPLACE TABLE {t} AS SELECT * FROM "
            f"read_csv_auto('{ruta_fuente(t).as_posix()}', sample_size=-1)"
        )
        foto = log.foto(t)
        log.registrar(t, "1_carga", "CSV original", foto, foto)


def quitar_espacios(con, log: Log) -> None:
    """2. TRIM a todas las columnas de texto (caso ' OC00000445').
    Va antes de deduplicar: dos filas que solo difieren en un espacio son la misma."""
    for t in FUENTES:
        cols = columnas_texto(con, t)
        if not cols:
            continue
        conteo = " + ".join(f'COALESCE(SUM(("{c}" <> trim("{c}"))::INT), 0)' for c in cols)
        con_espacios = con.execute(f"SELECT {conteo} FROM {t}").fetchone()[0]
        reemplazos = ", ".join(f'trim("{c}") AS "{c}"' for c in cols)
        con.execute(f"CREATE OR REPLACE TABLE {t} AS SELECT * REPLACE ({reemplazos}) FROM {t}")
        restantes = con.execute(f"SELECT {conteo} FROM {t}").fetchone()[0]
        log.registrar(t, "2_trim", "Espacios al inicio o final de textos",
                      {"valores_con_espacios": con_espacios}, {"valores_con_espacios": restantes})


def quitar_duplicados(con, log: Log) -> None:
    """3. Elimina filas idénticas, excepto en NO_DEDUPLICAR."""
    for t in FUENTES:
        if t in NO_DEDUPLICAR:
            continue
        log.aplicar(t, "3_duplicados", "Fila idéntica que repite su llave (carga doble)",
                    f"CREATE OR REPLACE TABLE {t} AS SELECT DISTINCT * FROM {t}")


def validar_llaves(con) -> None:
    """4. Detiene el flujo si alguna llave no quedó única."""
    for t, llave in LLAVES.items():
        cols = ", ".join(llave)
        repetidas = con.execute(
            f"SELECT COUNT(*) FROM (SELECT {cols} FROM {t} GROUP BY ALL HAVING COUNT(*) > 1)"
        ).fetchone()[0]
        if repetidas:
            raise ValueError(f"{t}: {repetidas} llaves ({cols}) repetidas después de limpiar")


def corregir_campos(con, log: Log) -> None:
    """5. Correcciones puntuales decididas en el diagnóstico. No cambian filas."""
    # Fecha de orden: se convierte a DATE; si es inválida queda NULL y se marca.
    # Se conserva el texto original para trazabilidad.
    log.aplicar(
        "ordenes_compra", "5_fecha_orden", "Fecha inválida queda nula y marcada (S8)",
        "CREATE OR REPLACE TABLE ordenes_compra AS SELECT * EXCLUDE (fecha_orden), "
        "fecha_orden::VARCHAR AS fecha_orden_texto, "
        "try_strptime(fecha_orden::VARCHAR, '%Y-%m-%d')::DATE AS fecha_orden, "
        "try_strptime(fecha_orden::VARCHAR, '%Y-%m-%d') IS NULL AS fecha_orden_invalida "
        "FROM ordenes_compra",
    )
    # Incidencia nula con tipo SIN_INCIDENCIA se imputa como 0 y se marca.
    # cerrada_al_corte indica si la incidencia ya se conocía a la fecha de corte (S10).
    log.aplicar(
        "incidencias_historicas", "5_incidencias", "Imputación de tuvo_incidencia nulo (S9)",
        "CREATE OR REPLACE TABLE incidencias_historicas AS SELECT * EXCLUDE (tuvo_incidencia), "
        "(tuvo_incidencia IS NULL AND tipo_incidencia = 'SIN_INCIDENCIA') AS tuvo_incidencia_imputada, "
        "CASE WHEN tuvo_incidencia IS NULL AND tipo_incidencia = 'SIN_INCIDENCIA' THEN 0 "
        "ELSE tuvo_incidencia END::INTEGER AS tuvo_incidencia, "
        f"COALESCE(fecha_cierre_incidencia <= {CORTE}, FALSE) AS cerrada_al_corte "
        "FROM incidencias_historicas",
    )
    # Facturas anuladas: se conservan, solo se marcan para tratarlas aparte.
    log.aplicar(
        "facturas", "5_anuladas", "Marca de factura anulada",
        "CREATE OR REPLACE TABLE facturas AS SELECT *, "
        "estado_factura = 'ANULADA' AS es_anulada FROM facturas",
    )


def aplicar_fecha_corte(con, log: Log) -> None:
    """6. Deja solo lo que se conocía a la fecha de corte (sin información futura).
    Las incidencias no se filtran: se marcan con cerrada_al_corte, porque las de
    enero a septiembre sirven como resultado real para validar las reglas."""
    log.aplicar("ordenes_compra", "6_corte", f"Orden posterior al corte {FECHA_CORTE}",
                f"DELETE FROM ordenes_compra WHERE fecha_orden > {CORTE}")
    log.aplicar("recepciones", "6_corte", f"Recepción posterior al corte {FECHA_CORTE}",
                f"DELETE FROM recepciones WHERE fecha_recepcion > {CORTE}")
    log.aplicar("facturas", "6_corte", f"Factura cargada al sistema después del corte {FECHA_CORTE}",
                f"DELETE FROM facturas WHERE fecha_carga_sistema > {CORTE}")
    log.aplicar("detalle_facturas", "6_corte", "Línea de una factura excluida por el corte",
                "DELETE FROM detalle_facturas d WHERE NOT EXISTS "
                "(SELECT 1 FROM facturas f WHERE f.id_factura = d.id_factura)")
    log.aplicar("movimientos_contables", "6_corte", f"Movimiento extraído después del corte {FECHA_CORTE}",
                f"DELETE FROM movimientos_contables WHERE fecha_extraccion > {CORTE}")
    log.aplicar("movimientos_contables", "6_corte", "Movimiento de una factura excluida por el corte",
                "DELETE FROM movimientos_contables m WHERE NOT EXISTS "
                "(SELECT 1 FROM facturas f WHERE f.id_factura = m.id_factura)")


def guardar(con) -> None:
    """7. Escribe cada tabla limpia en Parquet (columnar, comprimido y con tipos)."""
    DATA_INTERIM.mkdir(parents=True, exist_ok=True)
    for t in FUENTES:
        destino = (DATA_INTERIM / f"{t}.parquet").as_posix()
        con.execute(f"COPY {t} TO '{destino}' (FORMAT PARQUET)")


def main() -> None:
    DOCS.mkdir(exist_ok=True)
    con = duckdb.connect()
    log = Log(con)

    print("1. Cargando CSV originales...")
    cargar(con, log)
    print("2. Quitando espacios en textos...")
    quitar_espacios(con, log)
    print("3. Quitando duplicados exactos (excepto detalle_facturas)...")
    quitar_duplicados(con, log)
    print("4. Validando llaves...")
    validar_llaves(con)
    print("5. Corrigiendo campos puntuales...")
    corregir_campos(con, log)
    print(f"6. Aplicando fecha de corte {FECHA_CORTE}...")
    aplicar_fecha_corte(con, log)
    print("7. Guardando Parquet en data/interim/...")
    guardar(con)

    resultado = pd.DataFrame(log.filas)
    resultado.to_csv(DOCS / "log_limpieza.csv", index=False)

    pd.set_option("display.width", 220)
    pd.set_option("display.max_colwidth", 60)
    cambios = resultado[(resultado.diferencia != 0) | (resultado.paso == "1_carga")]
    print("\n=== PASOS QUE CAMBIARON ALGO (y carga inicial) ===")
    print(cambios[["tabla", "paso", "medida", "antes", "despues", "diferencia", "motivo"]].to_string(index=False))

    print("\n=== FILAS: ORIGINAL -> LIMPIO ===")
    for t in FUENTES:
        original = resultado[(resultado.tabla == t) & (resultado.paso == "1_carga") & (resultado.medida == "filas")].antes.iloc[0]
        final = con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
        print(f"   {t:<25} {original:>9,} -> {final:>9,}")

    print("\n=== MARCAS AGREGADAS ===")
    print(con.execute(
        "SELECT 'ordenes con fecha inválida' AS marca, COUNT(*) FILTER (WHERE fecha_orden_invalida) AS n FROM ordenes_compra "
        "UNION ALL SELECT 'incidencias imputadas', COUNT(*) FILTER (WHERE tuvo_incidencia_imputada) FROM incidencias_historicas "
        "UNION ALL SELECT 'incidencias cerradas al corte', COUNT(*) FILTER (WHERE cerrada_al_corte) FROM incidencias_historicas "
        "UNION ALL SELECT 'facturas anuladas', COUNT(*) FILTER (WHERE es_anulada) FROM facturas"
    ).df().to_string(index=False))

    print(f"\nLog guardado en {DOCS / 'log_limpieza.csv'}")


if __name__ == "__main__":
    main()