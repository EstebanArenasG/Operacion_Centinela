"""Flujo completo: de los CSV originales al archivo final de priorización.

Uso:
    python -m src.pipeline              # flujo productivo: limpieza -> tabla -> puntaje
    python -m src.pipeline --completo   # además regenera perfilado, integridad,
                                        # diagnóstico y exploración (evidencia en docs/)

Si un paso falla (por ejemplo, un control de cuadre no cumple), el flujo se
detiene y no genera un resultado a medias.
"""
import argparse
import sys
import time

from src import (
    diagnostico,
    explorar_tiempos,
    integridad,
    limpieza,
    perfilar,
    puntaje,
    tabla_analitica,
    verificar_entorno,
)

PASOS_EVIDENCIA = [
    ("Perfilado de fuentes", perfilar.main),
    ("Controles de integridad", integridad.main),
    ("Diagnóstico de hallazgos", diagnostico.main),
]
PASOS_PRODUCTIVOS = [
    ("Limpieza y fecha de corte", limpieza.main),
    ("Tabla analítica y controles de cuadre", tabla_analitica.main),
]
PASOS_EXPLORACION = [
    ("Exploración de tiempos y magnitudes", explorar_tiempos.main),
]
PASO_FINAL = [
    ("Puntaje y archivo final", puntaje.main),
]


def ejecutar(nombre: str, funcion) -> float:
    print(f"\n{'=' * 70}\n>>> {nombre}\n{'=' * 70}")
    inicio = time.perf_counter()
    funcion()
    return time.perf_counter() - inicio


def main() -> int:
    parser = argparse.ArgumentParser(description="Operación Centinela: flujo completo")
    parser.add_argument("--completo", action="store_true",
                        help="regenera también la evidencia de perfilado, integridad y diagnóstico")
    args = parser.parse_args()

    if verificar_entorno.main() != 0:
        return 1

    pasos = PASOS_PRODUCTIVOS + PASO_FINAL
    if args.completo:
        pasos = PASOS_EVIDENCIA + PASOS_PRODUCTIVOS + PASOS_EXPLORACION + PASO_FINAL

    tiempos = [(nombre, ejecutar(nombre, funcion)) for nombre, funcion in pasos]

    print(f"\n{'=' * 70}\nFlujo terminado\n{'=' * 70}")
    for nombre, segundos in tiempos:
        print(f"   {nombre:<45} {segundos:>7.1f} s")
    print(f"   {'TOTAL':<45} {sum(s for _, s in tiempos):>7.1f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
