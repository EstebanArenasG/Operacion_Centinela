"""Paso 0: verifica que el entorno y los datos están listos.

Uso:
    python -m src.verificar_entorno
"""
import sys

from src.config import DATA_RAW, FUENTES, fuentes_faltantes, ruta_fuente


def main() -> int:
    print(f"Python {sys.version.split()[0]}")

    try:
        import duckdb
        import pandas
        print(f"duckdb {duckdb.__version__} | pandas {pandas.__version__}")
    except ImportError as e:
        print(f"[ERROR] Falta una librería: {e}. Ejecuta: pip install -r requirements.txt")
        return 1

    faltantes = fuentes_faltantes()
    if faltantes:
        print(f"[ERROR] Faltan archivos en {DATA_RAW}:")
        for f in faltantes:
            print(f"   - {f}.csv")
        return 1

    print("\nArchivos encontrados:")
    total_mb = 0.0
    for f in FUENTES:
        mb = ruta_fuente(f).stat().st_size / 1_048_576
        total_mb += mb
        print(f"   {f:<25} {mb:>8.1f} MB")
    print(f"   {'TOTAL':<25} {total_mb:>8.1f} MB")
    print("\nEntorno listo. Siguiente paso: python -m src.perfilar")
    return 0


if __name__ == "__main__":
    sys.exit(main())
