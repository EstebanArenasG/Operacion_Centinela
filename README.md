# Operación Centinela: priorización de revisiones antes del cierre

> En construcción. Cada sección se completa a medida que avanza la solución.

## 1. Problema

¿Qué operaciones de compra deberían revisarse primero antes del cierre mensual, y por qué?

## 2. Arquitectura

Flujo previsto:
`CSV originales → perfilado → limpieza → tabla analítica → reglas y puntaje → resultado_priorizacion.csv`

Se usa _DuckDB_ para leer los CSV en streaming y hacer agregaciones con SQL sin cargar los 1,32 millones de registros en memoria con pandas.

| Carpeta         | Contenido                                           |
| --------------- | --------------------------------------------------- |
| `data/raw/`     | CSV originales (no se versionan)                    |
| `data/interim/` | Datos intermedios (no se versionan)                 |
| `src/`          | Código del flujo                                    |
| `tests/`        | Controles automáticos                               |
| `docs/`         | Bitácora de decisiones; los perfilados se regeneran |
| `output/`       | Resultado final (se regenera, no se versiona)       |

## 3. Granularidad y relaciones

Volumen total: _1.320.698 registros_ en 10 fuentes.

| Fuente | Filas | Llave identificada | Tipo |
| --- | --- | --- | --- |
| ordenes_compra | 150.000 | `id_orden` | Cabecera |
| posiciones_orden | 383.775 | `(id_orden, posición)`, por validar | Detalle |
| recepciones | 365.424 | Sin llave propia | Eventos por posición |
| facturas | 75.000 | `id_factura` | Cabecera |
| detalle_facturas | 130.862 | Sin llave propia | Detalle |
| movimientos_contables | 83.810 | `id_movimiento` | Eventos |
| incidencias_historicas | 123.316 | Sin llave propia | Eventos |
| proveedores | 8.001 | `id_proveedor`, por validar tras quitar duplicados | Maestro |
| usuarios_areas | 500 | `id_usuario` | Maestro |
| catalogo_cuentas | 10 | `cuenta_contable` | Maestro |

Implicación: las fuentes de eventos se _agregan a nivel de posición antes de unirlas_, para que el cruce no multiplique filas.

## 4. Calidad de datos y tratamiento

| Fuente | Hallazgo | Filas | Tratamiento previsto |
| --- | --- | --- | --- |
| detalle_facturas | Duplicados exactos | 18.243 (14%) | Eliminar y registrar el conteo; ver supuesto S1 |
| incidencias_historicas | Duplicados exactos | 500 | Eliminar |
| recepciones | Duplicados exactos | 300 | Eliminar antes de agregar cantidades |
| posiciones_orden | Duplicados exactos | 250 | Eliminar antes de agregar |
| proveedores | Duplicado exacto | 1 | Eliminar y validar que `id_proveedor` quede único |

Volúmenes por analizar: 50% de las órdenes no tiene factura, y hay más movimientos contables (83.810) que facturas (75.000).

## 5. Método de priorización

_Pendiente._

## 6. Controles y validación

_Pendiente._

## 7. Supuestos y preguntas al dueño funcional

| # | Supuesto | Pregunta |
| --- | --- | --- |
| S1 | Las líneas idénticas en `detalle_facturas` son duplicados de carga | ¿Puede una factura tener dos líneas legítimamente idénticas? |
| S2 | Una orden sin factura no es una inconsistencia por sí sola | ¿Cuál es el plazo esperado entre recepción y factura? |

## 8. Ejecución

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
# copiar los 11 CSV entregados en data/raw/
python -m src.verificar_entorno
python -m src.perfilar            # genera docs/perfilado_*.csv
pytest
```

## 9. Uso de IA

| Dónde | Para qué | Cómo se validó |
| --- | --- | --- |
| Estructura del proyecto, `src/config.py`, `src/verificar_entorno.py` | Propuesta de estructura de carpetas y script de verificación | Ejecución local: detecta archivos faltantes y librerías; `pytest` en verde |
| `src/perfilar.py` | Script de perfilado con DuckDB | Ejecutado sobre los 10 CSV; total de 1.320.698 filas, conteos contrastados con `COUNT(*)` manual |
| Interpretación del perfilado | Lectura de duplicados y llaves | Revisión propia de cada hallazgo; decisiones registradas en `docs/bitacora.md` |

## 10. Limitaciones y siguiente incremento

_Pendiente._
