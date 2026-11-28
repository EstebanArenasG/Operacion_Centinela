# Operación Centinela: priorización de revisiones antes del cierre

## 1. Problema

¿Qué operaciones de compra deberían revisarse primero antes del cierre mensual, y por qué?

_Respuesta:_ las 27.184 órdenes de octubre y noviembre quedan ordenadas en `output/resultado_priorizacion.csv`; las 1.094 de nivel ALTO son las primeras a revisar, cada una con su razón principal y una explicación con cifras.

## 2. Arquitectura

`CSV → limpieza → tabla analítica → puntaje → resultado_priorizacion.csv`, orquestado por `src/pipeline.py` (≈8 s). La evidencia que justifica cada decisión (perfilado, integridad, diagnóstico y exploración) se regenera con `--completo` (≈29 s) y queda en `docs/`. DuckDB lee los CSV en streaming y agrega en SQL, así que los 1,32 millones de registros nunca se cargan completos en pandas; las capas intermedias van en Parquet (`data/interim/`), y `data/` y `output/` no se versionan.

## 3. Granularidad y relaciones

| Fuente                         | Filas            | Llave identificada                                                       | Tipo                 |
| ------------------------------ | ---------------- | ------------------------------------------------------------------------ | -------------------- |
| ordenes_compra                 | 150.000          | `id_orden`                                                               | Cabecera             |
| posiciones_orden               | 383.775          | `(id_orden, posicion)`, única tras quitar duplicados                     | Detalle              |
| recepciones                    | 365.424          | `id_recepcion`, única tras quitar duplicados                             | Eventos por posición |
| facturas                       | 75.000           | `id_factura`                                                             | Cabecera             |
| detalle_facturas               | 130.862          | Sin llave propia                                                         | Detalle              |
| movimientos_contables          | 83.810           | `id_movimiento`                                                          | Eventos              |
| incidencias_historicas         | 123.316          | `id_orden` (una fila por orden) tras quitar duplicados                   | Eventos              |
| proveedores, usuarios, cuentas | 8.001 / 500 / 10 | `id_proveedor` (tras quitar duplicados), `id_usuario`, `cuenta_contable` | Maestros             |

_Agregar primero, unir después:_ recepciones, detalle de facturas y movimientos se agregan a nivel de posición u orden antes del JOIN, de modo que en cada unión al menos un lado tiene una fila por llave. La tabla analítica tiene una fila por orden (150.000).

_Universo:_ todas las órdenes de enero a septiembre tienen registro en `incidencias_historicas` y ninguna de octubre o noviembre. Por eso la fecha de corte es 2026-11-30, se priorizan las 27.184 órdenes de octubre y noviembre (`PRIORIZAR`) y las 122.816 anteriores (`VALIDACION`, tasa de incidencia 17,57%) sirven para medir las reglas.

## 4. Calidad de datos y tratamiento

| Hallazgo                                                                          | Evidencia                                                                                                                                        | Tratamiento                                                                                                          |
| --------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------ | -------------------------------------------------------------------------------------------------------------------- |
| Duplicados exactos: 500 incidencias, 300 recepciones, 250 posiciones, 1 proveedor | Repiten su llave; inflaban 6.601 unidades pedidas y 5.992 recibidas                                                                              | Eliminar                                                                                                             |
| 18.243 líneas idénticas en `detalle_facturas`                                     | Con todas, el 100% de las facturas cuadra con su cabecera; sin ellas se rompe el 22%                                                             | _Conservar_ (S1)                                                                                                     |
| `" OC00000445"` con espacio inicial                                               | Sin espacio cruza con sus 4 posiciones                                                                                                           | `TRIM` a todos los textos                                                                                            |
| Fecha de orden 2026-13-05                                                         | Ninguna lectura es coherente con su recepción                                                                                                    | Nula y alerta (S8)                                                                                                   |
| `tuvo_incidencia` nulo                                                            | Tipo SIN_INCIDENCIA, estado NO_APLICA                                                                                                            | Imputar 0 (S9)                                                                                                       |
| 3.392 facturas no cuadran con contabilidad                                        | Reversos sin recontabilizar: 2.017 anuladas (correcto), 1.020 pagadas y 355 pendientes sin registro; además 1.647 anuladas siguen contabilizadas | Señales de riesgo                                                                                                    |
| 40 órdenes y 23 facturas con proveedor inexistente; 1 recepción negativa          | Huérfanos y coherencia                                                                                                                           | Alerta de integridad                                                                                                 |
| Fechas hasta 2027                                                                 | Información posterior al cierre                                                                                                                  | Se elimina lo conocido después del corte: quedan 312.522 recepciones, 59.119 facturas y 59.472 movimientos (S10–S12) |

## 5. Método de priorización

_Tarjeta de puntos explicable_ (`src/puntaje.py`), elegida sobre machine learning porque cada punto se explica a negocio y los datos muestran pocas señales con efecto claro.

- _Puntos por señal = 10 × ln(lift)_, calculados solo con las órdenes de enero a junio; suma si tiene al menos 30 casos y lift ≥ 1,10. Resultado: facturado > pedido 9 puntos (lift 2,49), recepción incompleta 5 (1,69), factura sin recepción 4 (1,56), facturado > recibido 4 (1,52) y señales contables 1 a 2.
- _Recepción incompleta:_ recibido / pedido < 0,65 (umbral de la exploración por deciles), solo en posiciones con entrega vencida hace más de 30 días; la mediana de retraso es de 25 días y sin esa gracia el 44% de las órdenes recientes salía marcado por mercancía en tránsito.
- _Integridad del dato_ (proveedor inexistente, fecha inválida, recepción no positiva): siempre ALTO. _Controles internos:_ no predicen (lift 0,84); se informan sin sumar.
- _Niveles:_ ALTO ≥ 9 puntos o alerta de integridad; MEDIO 4 a 8; BAJO 1 a 3. _Materialidad:_ `puntaje_prioridad = puntos × (1 + percentil de valor en su moneda)`.

_Evaluación en julio a septiembre_ (41.310 órdenes que no se usaron para los pesos, base 17,67%):

| Nivel       | % órdenes | Tasa de incidencia | Lift |
| ----------- | --------- | ------------------ | ---- |
| ALTO        | 10%       | 28,8%              | 1,63 |
| MEDIO       | 28%       | 24,0%              | 1,36 |
| BAJO        | 5%        | 15,1%              | 0,85 |
| SIN SEÑALES | 57%       | 12,8%              | 0,73 |

El top 20% del ranking captura el 29,0% de las incidencias (1,45 veces lo esperado al azar), el 78% de las sobrefacturaciones y el 42% de las recepciones incompletas; el top 30% captura el 71% de las incidencias predecibles. El registro tardío, el tipo más frecuente, no es predecible con estos datos (S13).

_Resultado:_ ALTO 1.094, MEDIO 2.671, BAJO 280, SIN SEÑALES 23.139. Los empates se resuelven por `id_orden`, así que dos ejecuciones producen el mismo archivo.

## 6. Controles y validación

- _Antes de unir:_ 34 controles en SQL (llaves, formato, huérfanos con `NOT EXISTS`, three-way match, control interno, contexto). _Limpieza:_ filas y totales antes y después de cada paso, sumados en `DECIMAL(38,2)`. El corte excluye exactamente el mismo valor de cabeceras y de líneas de factura (3.020.067.656.810,14). Si una llave queda repetida, el flujo se detiene.
- _Tabla analítica:_ 7 cuadres exactos contra las fuentes (filas, unicidad, cantidad y valor pedidos, cantidad recibida, facturado vigente, pares factura-orden); si uno falla, el flujo se detiene.
- _Sin información futura:_ carga, extracción y recepción ≤ corte; el historial del proveedor solo usa incidencias cerradas antes de cada orden. _29 tests_ (`pytest`): lógica del puntaje con datos sintéticos, datos limpios, cuadres de la tabla y formato del resultado.

## 7. Supuestos y preguntas al dueño funcional

| #   | Supuesto                                                                                                           | Pregunta                                               |
| --- | ------------------------------------------------------------------------------------------------------------------ | ------------------------------------------------------ |
| S1  | _Descartado._ Las líneas idénticas del detalle no son duplicados: sin ellas el 22% de las facturas deja de cuadrar | ¿Por qué se repiten líneas idénticas en una factura?   |
| S2  | Una orden sin factura no es una inconsistencia por sí sola                                                         | ¿Cuál es el plazo esperado entre recepción y factura?  |
| S3  | Diferencias de hasta 1 unidad en importes son redondeo                                                             | ¿Cuál es la tolerancia aceptable?                      |
| S4  | `activo` es el estado actual del usuario, no el de la fecha de recepción                                           | ¿Existe la fecha de baja?                              |
| S5  | _Resuelto._ `admite_recepcion` no se usa: con 0 y 1 la tasa de recepción es la misma (67,6%)                       | ¿Qué representa esta marca?                            |
| S6  | Los importes no se suman entre monedas                                                                             | ¿Hay tasa de cambio oficial para el cierre?            |
| S7  | La fecha de corte es 2026-11-30                                                                                    | ¿El cierre a evaluar es noviembre de 2026?             |
| S8  | Una fecha de orden inválida no se corrige por inferencia                                                           | ¿Hay otra fuente con la fecha real?                    |
| S9  | `tuvo_incidencia` nulo con tipo SIN_INCIDENCIA equivale a 0                                                        | ¿Es correcta la imputación?                            |
| S10 | Un dato se conoce en su `fecha_extraccion`, `fecha_carga_sistema` o `fecha_cierre_incidencia`                      | ¿Esas fechas indican cuándo se conoció?                |
| S11 | Una recepción se conoce en su `fecha_recepcion`                                                                    | ¿Se registran el mismo día en que ocurren?             |
| S12 | Se excluyen 7 movimientos extraídos antes del corte de facturas cargadas después                                   | ¿Puede contabilizarse algo antes de cargar la factura? |
| S13 | Ninguna demora entre eventos cambia la tasa de registro tardío                                                     | ¿Qué lo define? ¿Existe la fecha de digitación?        |

## 8. Ejecución

```bash
python -m venv .venv
.venv\Scripts\activate             # Linux/Mac: source .venv/bin/activate
pip install -r requirements.txt
# copiar los 11 CSV entregados en data/raw/
python -m src.pipeline             # CSV -> output/resultado_priorizacion.csv
python -m src.pipeline --completo  # además regenera la evidencia de docs/
pytest
```

## 9. Uso de IA

Usé Claude como asistente de programación para proponer la estructura, las consultas SQL y los scripts; yo ejecuté cada paso, verifiqué las cifras y registré en `docs/bitacora.md` qué hace cada script y por qué se tomó cada decisión. La validación se apoyó en conteos con `COUNT(*)` directo, cruces entre scripts (6.101 reversos − 2.709 recontabilizaciones = 3.392 descuadres), cuadres exactos, validación temporal y tests con datos sintéticos de resultado conocido. Esa revisión permitió detectar y corregir fallos clave: deduplicar el detalle rompía 16.550 facturas (S1), centavos falsos por `DOUBLE`, una regla sin efecto (`admite_recepcion`), sobre-marcado de órdenes recientes y empates no deterministas.

## 10. Limitaciones y siguiente incremento

_Limitaciones_

- Detecta bien la sobrefacturación y la recepción incompleta, pero no el registro tardío; por eso el lift de ALTO es moderado (1,63).
- Las órdenes de octubre y noviembre son recientes: muchas aún no tienen facturas ni entregas vencidas, y el 85% queda SIN SEÑALES. Eso significa que todavía no hay evidencia, no que estén libres de riesgo.
- Materialidad por percentil dentro de cada moneda, sin tasa de cambio (S6); controles de segregación indicativos (S4); pesos calibrados con un solo periodo.

_Siguiente incremento_

1. Resolver con el dueño funcional S2, S3, S4, S6 y S13; la fecha de digitación de las recepciones permitiría atacar el registro tardío.
2. Ejecución mensual: cambiar `FECHA_CORTE` en `src/config.py`, programar el pipeline antes de cada cierre, guardar cada resultado con su fecha y detener el flujo si falla un cuadre.
3. Retroalimentación: registrar qué encontró el revisor en cada orden, recalibrar los pesos y, con más etiquetas, comparar un modelo (p. ej. regresión logística) con la misma validación temporal.

## 2026-11-27 - README final

--el README pasó de 6 a 3 páginas (límite de la prueba): se dejan las decisiones y las cifras clave, y el detalle queda en la bitácora y en los archivos de docs/
-se agrega la respuesta directa al problema en la sección 1 y el resultado final en la sección 5
-calidad de datos queda en una sola tabla de hallazgo, evidencia y tratamiento
-se agrega la sección 10: limitaciones (registro tardío no predecible, órdenes recientes con poca evidencia, sin tasa de cambio) y siguiente incremento (preguntas al dueño funcional, ejecución mensual cambiando FECHA_CORTE, retroalimentación de los revisores para recalibrar los pesos)
--se fijan las versiones exactas en requirements.txt (las mismas con las que se ejecutó y validó el flujo) para que otra persona obtenga exactamente el mismo resultado
