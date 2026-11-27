# Operación Centinela: priorización de revisiones antes del cierre

> En construcción. Cada sección se completa a medida que avanza la solución.

## 1. Problema

¿Qué operaciones de compra deberían revisarse primero antes del cierre mensual, y por qué?

## 2. Arquitectura

Flujo previsto:
`CSV originales → perfilado → integridad → limpieza → tabla analítica → reglas y puntaje → resultado_priorizacion.csv`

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

| Fuente                 | Filas   | Llave identificada                                 | Tipo                 |
| ---------------------- | ------- | -------------------------------------------------- | -------------------- |
| ordenes_compra         | 150.000 | `id_orden`                                         | Cabecera             |
| posiciones_orden       | 383.775 | `(id_orden, posición)`, por validar                | Detalle              |
| recepciones            | 365.424 | Sin llave propia                                   | Eventos por posición |
| facturas               | 75.000  | `id_factura`                                       | Cabecera             |
| detalle_facturas       | 130.862 | Sin llave propia                                   | Detalle              |
| movimientos_contables  | 83.810  | `id_movimiento`                                    | Eventos              |
| incidencias_historicas | 123.316 | Sin llave propia                                   | Eventos              |
| proveedores            | 8.001   | `id_proveedor`, por validar tras quitar duplicados | Maestro              |
| usuarios_areas         | 500     | `id_usuario`                                       | Maestro              |
| catalogo_cuentas       | 10      | `cuenta_contable`                                  | Maestro              |

Implicación: las fuentes de eventos se _agregan a nivel de posición antes de unirlas_, para que el cruce no multiplique filas.

## 4. Calidad de datos y tratamiento

| Fuente                 | Hallazgo           | Filas        | Tratamiento previsto                              |
| ---------------------- | ------------------ | ------------ | ------------------------------------------------- |
| detalle_facturas       | Duplicados exactos | 18.243 (14%) | Eliminar y registrar el conteo; ver supuesto S1   |
| incidencias_historicas | Duplicados exactos | 500          | Eliminar                                          |
| recepciones            | Duplicados exactos | 300          | Eliminar antes de agregar cantidades              |
| posiciones_orden       | Duplicados exactos | 250          | Eliminar antes de agregar                         |
| proveedores            | Duplicado exacto   | 1            | Eliminar y validar que `id_proveedor` quede único |

Volúmenes por analizar: 50% de las órdenes no tiene factura, y hay más movimientos contables (83.810) que facturas (75.000).

_Resultados de integridad_ (34 controles, detalle en `docs/integridad.csv`). Solo se listan los controles con casos:

| Control                                       | Casos           | Lectura                                    |
| --------------------------------------------- | --------------- | ------------------------------------------ |
| id_orden fuera del patrón OC + 8 dígitos      | 1               | Formato a corregir                         |
| fecha_orden inválida                          | 1               | Fecha a tratar                             |
| Posiciones sin orden / órdenes sin posiciones | 4 / 1           | Posiblemente el mismo id con formato raro  |
| Órdenes / facturas con proveedor inexistente  | 40 / 23         | Señal de riesgo                            |
| Líneas de detalle sin orden de compra         | 2.087 (1,85%)   | Señal de riesgo                            |
| Facturas anuladas                             | 3.664 (4,89%)   | Tratar aparte                              |
| Factura ≠ suma de su detalle                  | 16.550 (22,07%) | En diagnóstico (S1)                        |
| Factura ≠ neto contable                       | 3.392 (4,52%)   | Coincide con reversos sin recontabilizar   |
| Recepción con cantidad negativa               | 1               | Señal de riesgo                            |
| Proveedores con mismo nombre y distinto id    | 1               | Señal de riesgo                            |
| Mismo usuario solicita y recibe               | 715             | Señal de riesgo (segregación de funciones) |
| Recepción por usuario inactivo                | 8.022 (2,2%)    | Señal condicionada (S4)                    |

Las 4 llaves quedan únicas tras quitar duplicados y no hay huérfanos en cuentas, movimientos ni recepciones.

## 5. Método de priorización

_Pendiente._

## 6. Controles y validación

`src/integridad.py` ejecuta 34 controles en SQL antes de cualquier cruce, en 6 categorías: llaves, formato, huérfanos, coherencia (three-way match), control interno y contexto. Cada control reporta casos, universo y porcentaje. Las relaciones se verifican con `NOT EXISTS` para no perder ni multiplicar filas.

## 7. Supuestos y preguntas al dueño funcional

| #   | Supuesto                                                                               | Pregunta                                                     |
| --- | -------------------------------------------------------------------------------------- | ------------------------------------------------------------ |
| S1  | Las líneas idénticas en `detalle_facturas` son duplicados de carga                     | ¿Puede una factura tener dos líneas legítimamente idénticas? |
| S2  | Una orden sin factura no es una inconsistencia por sí sola                             | ¿Cuál es el plazo esperado entre recepción y factura?        |
| S3  | Diferencias de hasta 1 unidad en importes se deben a redondeo                          | ¿Cuál es la tolerancia aceptable en los cuadres?             |
| S4  | El campo `activo` refleja el estado actual del usuario, no el de la fecha de recepción | ¿Existe la fecha de baja de los usuarios?                    |
| S5  | `admite_recepcion` se usa tal como viene, aunque los bienes tengan 0 y los servicios 1 | ¿Es correcta esta marca o está invertida?                    |
| S6  | Los importes no se suman entre monedas                                                 | ¿Hay una tasa de cambio oficial para el cierre?              |

## 8. Ejecución

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
# copiar los 11 CSV entregados en data/raw/
python -m src.verificar_entorno
python -m src.perfilar            # genera docs/perfilado_*.csv
python -m src.integridad          # genera docs/integridad.csv
pytest
```

## 9. Uso de IA

| Dónde                                                                | Para qué                                                     | Cómo se validó                                                                                   |
| -------------------------------------------------------------------- | ------------------------------------------------------------ | ------------------------------------------------------------------------------------------------ |
| Estructura del proyecto, `src/config.py`, `src/verificar_entorno.py` | Propuesta de estructura de carpetas y script de verificación | Ejecución local: detecta archivos faltantes y librerías; `pytest` en verde                       |
| `src/perfilar.py`                                                    | Script de perfilado con DuckDB                               | Ejecutado sobre los 10 CSV; total de 1.320.698 filas, conteos contrastados con `COUNT(*)` manual |
| Interpretación del perfilado                                         | Lectura de duplicados y llaves                               | Revisión propia de cada hallazgo; decisiones registradas en `docs/bitacora.md`                   |

## 10. Limitaciones y siguiente incremento

_Pendiente._
