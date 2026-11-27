"""Configuración central: rutas y nombres de las fuentes.

Todas las rutas se calculan desde la raíz del proyecto, así el flujo
funciona igual sin importar desde qué carpeta se ejecute.
"""
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
DATA_RAW = RAIZ / "data" / "raw"
DATA_INTERIM = RAIZ / "data" / "interim"
OUTPUT = RAIZ / "output"
DOCS = RAIZ / "docs"

FUENTES = [
    "catalogo_cuentas",
    "detalle_facturas",
    "facturas",
    "incidencias_historicas",
    "movimientos_contables",
    "ordenes_compra",
    "posiciones_orden",
    "proveedores",
    "recepciones",
    "usuarios_areas",
]

# Fecha de corte del cierre (supuesto S7). Solo se usa lo conocido hasta esta fecha.
FECHA_CORTE = "2026-11-30"

PLANTILLA_RESULTADOS = "plantilla_resultados"
ARCHIVO_RESULTADO = OUTPUT / "resultado_priorizacion.csv"


def ruta_fuente(nombre: str) -> Path:
    """Devuelve la ruta del CSV original de una fuente."""
    return DATA_RAW / f"{nombre}.csv"


def fuentes_faltantes() -> list[str]:
    """Lista las fuentes que todavía no están en data/raw."""
    return [f for f in FUENTES + [PLANTILLA_RESULTADOS] if not ruta_fuente(f).exists()]
