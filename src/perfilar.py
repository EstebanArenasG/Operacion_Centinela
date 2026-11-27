"""Paso 1: perfilado de las fuentes originales con DuckDB.

DuckDB lee los CSV en streaming, sin cargarlos completos en memoria,
lo que importa con más de 1,3 millones de registros.

Para cada fuente genera:
  - número de filas y columnas
  - tipo inferido, % de nulos, valores distintos, mínimo y máximo por columna
  - candidatas a llave (columnas con tantos distintos como filas)
  - filas duplicadas completas

Uso:
    python -m src.perfilar
Salida:
    docs/perfilado_resumen.csv   (una fila por fuente)
    docs/perfilado_columnas.csv  (una fila por columna)
"""
import duckdb
import pandas as pd

from src.config import DOCS, FUENTES, PLANTILLA_RESULTADOS, ruta_fuente


def registrar_vistas(con: duckdb.DuckDBPyConnection) -> None:
    """Crea una vista por CSV. all_varchar=False deja que DuckDB infiera tipos;
    sample_size=-1 revisa todo el archivo para que la inferencia no falle en
    filas raras al final."""
    for f in FUENTES + [PLANTILLA_RESULTADOS]:
        con.execute(
            f"CREATE OR REPLACE VIEW {f} AS "
            f"SELECT * FROM read_csv_auto('{ruta_fuente(f).as_posix()}', sample_size=-1)"
        )


def perfilar_tabla(con: duckdb.DuckDBPyConnection, tabla: str) -> tuple[dict, pd.DataFrame]:
    n_filas = con.execute(f"SELECT COUNT(*) FROM {tabla}").fetchone()[0]

    cols = con.execute(f"DESCRIBE {tabla}").df()[["column_name", "column_type"]]
    filas = []
    for col, tipo in cols.itertuples(index=False):
        c = f'"{col}"'
        nulos, distintos, minimo, maximo = con.execute(
            f"SELECT COUNT(*) - COUNT({c}), COUNT(DISTINCT {c}), "
            f"MIN({c})::VARCHAR, MAX({c})::VARCHAR FROM {tabla}"
        ).fetchone()
        filas.append({
            "tabla": tabla,
            "columna": col,
            "tipo": tipo,
            "pct_nulos": round(100 * nulos / n_filas, 2) if n_filas else 0,
            "distintos": distintos,
            "candidata_llave": distintos == n_filas and nulos == 0,
            "min": minimo,
            "max": maximo,
        })
    detalle = pd.DataFrame(filas)

    distintas = con.execute(f"SELECT COUNT(*) FROM (SELECT DISTINCT * FROM {tabla})").fetchone()[0]
    resumen = {
        "tabla": tabla,
        "filas": n_filas,
        "columnas": len(cols),
        "filas_duplicadas_exactas": n_filas - distintas,
        "candidatas_llave": ", ".join(detalle.loc[detalle.candidata_llave, "columna"]) or "(ninguna simple)",
    }
    return resumen, detalle


def main() -> None:
    DOCS.mkdir(exist_ok=True)
    con = duckdb.connect()
    registrar_vistas(con)

    resumenes, detalles = [], []
    for tabla in FUENTES:
        print(f"Perfilando {tabla}...")
        r, d = perfilar_tabla(con, tabla)
        resumenes.append(r)
        detalles.append(d)

    resumen = pd.DataFrame(resumenes)
    detalle = pd.concat(detalles, ignore_index=True)
    resumen.to_csv(DOCS / "perfilado_resumen.csv", index=False)
    detalle.to_csv(DOCS / "perfilado_columnas.csv", index=False)

    pd.set_option("display.width", 200)
    pd.set_option("display.max_columns", 20)
    pd.set_option("display.max_colwidth", 40)
    print("\n=== RESUMEN POR FUENTE ===")
    print(resumen.to_string(index=False))
    print(f"\nTotal de registros: {resumen.filas.sum():,}")
    print("\n=== COLUMNAS DE LA PLANTILLA DE RESULTADOS ===")
    print(con.execute(f"DESCRIBE {PLANTILLA_RESULTADOS}").df()[["column_name", "column_type"]].to_string(index=False))
    print(f"\nDetalle por columna guardado en {DOCS / 'perfilado_columnas.csv'}")


if __name__ == "__main__":
    main()
