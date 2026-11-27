# Operación Centinela: priorización de revisiones antes del cierre

> En construcción. Cada sección se completa a medida que avanza la solución.

## 1. Problema

¿Qué operaciones de compra deberían revisarse primero antes del cierre mensual, y por qué?

## 2. Arquitectura

Flujo previsto:
`CSV originales → perfilado → limpieza → tabla analítica → reglas y puntaje → resultado_priorizacion.csv`

| Carpeta         | Contenido                                     |
| --------------- | --------------------------------------------- |
| `data/raw/`     | CSV originales (no se versionan)              |
| `data/interim/` | Datos intermedios (no se versionan)           |
| `src/`          | Código del flujo                              |
| `tests/`        | Controles automáticos                         |
| `output/`       | Resultado final (se regenera, no se versiona) |

## 3. Granularidad y relaciones

_Pendiente._

## 4. Calidad de datos y tratamiento

_Pendiente._

## 5. Método de priorización

_Pendiente._

## 6. Controles y validación

_Pendiente._

## 7. Supuestos y preguntas al dueño funcional

_Pendiente._

## 8. Ejecución

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

python -m src.verificar_entorno
pytest
```

## 9. Uso de IA

Estructura del proyecto, `src/config.py`, `src/verificar_entorno.py` | Propuesta de estructura de carpetas y script de verificación | Ejecución local: detecta archivos faltantes y librerías; `pytest` en verde |

## 10. Limitaciones y siguiente incremento

_Pendiente._
