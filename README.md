# Operación Centinela: priorización de revisiones antes del cierre

> En construcción. Cada sección se completa a medida que avanza la solución.

## 1. Problema

¿Qué operaciones de compra deberían revisarse primero antes del cierre mensual, y por qué?

## 2. Arquitectura

Flujo previsto:
`CSV originales → perfilado → integridad → diagnóstico → limpieza → tabla analítica → reglas y puntaje → resultado_priorizacion.csv`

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

| Fuente                 | Filas   | Llave identificada                                     | Tipo                 |
| ---------------------- | ------- | ------------------------------------------------------ | -------------------- |
| ordenes_compra         | 150.000 | `id_orden`                                             | Cabecera             |
| posiciones_orden       | 383.775 | `(id_orden, posicion)`, única tras quitar duplicados   | Detalle              |
| recepciones            | 365.424 | `id_recepcion`, única tras quitar duplicados           | Eventos por posición |
| facturas               | 75.000  | `id_factura`                                           | Cabecera             |
| detalle_facturas       | 130.862 | Sin llave propia                                       | Detalle              |
| movimientos_contables  | 83.810  | `id_movimiento`                                        | Eventos              |
| incidencias_historicas | 123.316 | `id_orden` (una fila por orden) tras quitar duplicados | Eventos              |
| proveedores            | 8.001   | `id_proveedor`, única tras quitar duplicados           | Maestro              |
| usuarios_areas         | 500     | `id_usuario`                                           | Maestro              |
| catalogo_cuentas       | 10      | `cuenta_contable`                                      | Maestro              |

Implicación: las fuentes de eventos se _agregan a nivel de posición antes de unirlas_, para que el cruce no multiplique filas.

_Universo y fecha de corte._ Todas las órdenes de enero a septiembre de 2026 tienen registro en `incidencias_historicas` y ninguna de octubre o noviembre. Por eso:

- Fecha de corte: _2026-11-30_ (cierre de noviembre).
- Órdenes a priorizar: _27.184_ de octubre y noviembre.
- Órdenes de enero a septiembre (122.816): sirven para validar las reglas contra su incidencia real (tasa base 17,57%).

_Tabla analítica_ (`src/tabla_analitica.py`): una fila por orden (150.000). Cada fuente se agrega a nivel de posición u orden antes de unirse, de modo que ningún JOIN multiplica filas. Grupo `PRIORIZAR` (27.184 órdenes sin historial) y `VALIDACION` (122.816 con resultado conocido).

## 4. Calidad de datos y tratamiento

| Fuente                 | Hallazgo           | Filas        | Tratamiento previsto                              |
| ---------------------- | ------------------ | ------------ | ------------------------------------------------- |
| detalle_facturas       | Filas idénticas    | 18.243 (14%) | _No se eliminan_: son líneas legítimas (ver S1)   |
| incidencias_historicas | Duplicados exactos | 500          | Eliminar                                          |
| recepciones            | Duplicados exactos | 300          | Eliminar antes de agregar cantidades              |
| posiciones_orden       | Duplicados exactos | 250          | Eliminar antes de agregar                         |
| proveedores            | Duplicado exacto   | 1            | Eliminar y validar que `id_proveedor` quede único |

Volúmenes por analizar: 50% de las órdenes no tiene factura, y hay más movimientos contables (83.810) que facturas (75.000).

_Resultados de integridad_ (34 controles, detalle en `docs/integridad.csv`). Solo se listan los controles con casos:

| Control                                       | Casos         | Lectura                                    |
| --------------------------------------------- | ------------- | ------------------------------------------ |
| id_orden fuera del patrón OC + 8 dígitos      | 1             | Formato a corregir                         |
| fecha_orden inválida                          | 1             | Fecha a tratar                             |
| Posiciones sin orden / órdenes sin posiciones | 4 / 1         | Posiblemente el mismo id con formato raro  |
| Órdenes / facturas con proveedor inexistente  | 40 / 23       | Señal de riesgo                            |
| Líneas de detalle sin orden de compra         | 2.094 (1,60%) | Señal de riesgo                            |
| Facturas anuladas                             | 3.664 (4,89%) | Tratar aparte                              |
| Factura ≠ suma de su detalle                  | 0             | Cuadra al no deduplicar el detalle (S1)    |
| Factura ≠ neto contable                       | 3.392 (4,52%) | Coincide con reversos sin recontabilizar   |
| Recepción con cantidad negativa               | 1             | Señal de riesgo                            |
| Proveedores con mismo nombre y distinto id    | 1             | Señal de riesgo                            |
| Mismo usuario solicita y recibe               | 715           | Señal de riesgo (segregación de funciones) |
| Recepción por usuario inactivo                | 8.022 (2,2%)  | Señal condicionada (S4)                    |

Las 4 llaves quedan únicas tras quitar duplicados y no hay huérfanos en cuentas, movimientos ni recepciones.

_Diagnóstico_ (`src/diagnostico.py`):

| Hallazgo                            | Evidencia                                                           | Decisión                       |
| ----------------------------------- | ------------------------------------------------------------------- | ------------------------------ |
| `" OC00000445"` con espacio inicial | Sin espacio cruza con sus 4 posiciones                              | `TRIM()` a los ids             |
| Fecha 2026-13-05 (OC00000334)       | Ninguna interpretación es coherente con su historial y su recepción | Fecha nula y señal de revisión |
| `tuvo_incidencia` nulo (OC00000067) | Tipo SIN_INCIDENCIA y estado NO_APLICA                              | Imputar 0                      |
| Descuadre factura vs detalle        | 0 con todas las filas, 16.550 sin duplicados                        | Ver S1                         |
| Descuadre contable (3.392)          | Reversos sin recontabilizar                                         | Desglose abajo                 |

| Situación contable                    | Facturas | Lectura               |
| ------------------------------------- | -------- | --------------------- |
| Anulada y reversada                   | 2.017    | Correcto              |
| Anulada pero vuelta a contabilizar    | 1.647    | Riesgo                |
| Pagada sin registro contable          | 1.020    | Riesgo alto           |
| Registrada sin registro contable      | 355      | Riesgo                |
| Reversada y recontabilizada (vigente) | 1.062    | Reproceso, señal leve |

_Limpieza_ (`src/limpieza.py`, detalle en `docs/log_limpieza.csv`):

| Paso           | Qué hace                                                                                                  | Impacto                                                                     |
| -------------- | --------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------- |
| Trim           | Quita espacios en todos los textos                                                                        | 1 valor (`" OC00000445"`)                                                   |
| Duplicados     | `DISTINCT` excepto en `detalle_facturas`                                                                  | −500 incidencias, −300 recepciones, −250 posiciones, −1 proveedor           |
| Llaves         | Detiene el flujo si alguna llave queda repetida                                                           | Todas únicas                                                                |
| Campos         | Fecha inválida nula y marcada; imputación de `tuvo_incidencia`; marcas de anulada y de `cerrada_al_corte` | 1 fecha, 1 imputación, 2.849 anuladas, 19.364 incidencias cerradas al corte |
| Fecha de corte | Elimina lo conocido después del 2026-11-30                                                                | Ver tabla siguiente                                                         |

| Fuente                 | Original | Limpio al corte |
| ---------------------- | -------- | --------------- |
| ordenes_compra         | 150.000  | 150.000         |
| posiciones_orden       | 383.775  | 383.525         |
| recepciones            | 365.424  | 312.522         |
| facturas               | 75.000   | 59.119          |
| detalle_facturas       | 130.862  | 103.119         |
| movimientos_contables  | 83.810   | 59.472          |
| incidencias_historicas | 123.316  | 122.816         |
| proveedores            | 8.001    | 8.000           |

_Ajustes de reglas:_ no se usa `admite_recepcion` (S5). La recepción incompleta (recibido / pedido < 0,65, umbral tomado de la exploración) solo se evalúa en posiciones cuya entrega venció hace más de 30 días, porque la mediana de retraso de la primera recepción es de unos 25 días; sin esa gracia, el 44% de las órdenes recientes salía marcado por mercancía todavía en tránsito.

## 5. Método de priorización

_Tarjeta de puntos explicable_ (`src/puntaje.py`). Se eligió sobre machine learning porque cada punto se puede explicar a negocio y los datos muestran pocas señales con efecto claro.

- _Puntos por señal = 10 × ln(lift)_, calculados solo con órdenes de enero a junio. Una señal suma si tiene al menos 30 casos y un lift de 1,10 o más.
- _Integridad del dato_ (proveedor inexistente, fecha inválida, recepción no positiva): siempre nivel ALTO.
- _Controles internos_ (mismo solicitante, usuario inactivo): no predicen incidencias (lift 0,84); se informan sin sumar puntos.
- _Niveles:_ ALTO ≥ 9 puntos o alerta de integridad; MEDIO 4 a 8; BAJO 1 a 3; SIN SEÑALES.
- _Materialidad:_ `puntaje_prioridad = puntos × (1 + percentil de valor en su moneda)`.

| Señal                        | Lift (ene-jun) | Puntos |
| ---------------------------- | -------------- | ------ |
| Facturado supera lo pedido   | 2,49           | 9      |
| Recepción incompleta vencida | 1,69           | 5      |
| Factura sin recepción        | 1,56           | 4      |
| Facturado supera lo recibido | 1,52           | 4      |
| Señales contables            | 1,11 a 1,23    | 1 a 2  |

_Evaluación en julio a septiembre_ (órdenes no usadas para los pesos, base 17,67%):

| Nivel       | % órdenes | Tasa de incidencia | Lift |
| ----------- | --------- | ------------------ | ---- |
| ALTO        | 10%       | 28,8%              | 1,63 |
| MEDIO       | 28%       | 24,0%              | 1,36 |
| BAJO        | 5%        | 15,1%              | 0,85 |
| SIN SEÑALES | 57%       | 12,8%              | 0,73 |

El top 10% captura el 73% de las sobrefacturaciones; el top 30%, el 70% de las recepciones incompletas. Sobre las incidencias predecibles, el top 30% captura el 71%. El registro tardío no es predecible con estos datos (S13).

## 6. Controles y validación

`src/integridad.py` ejecuta 34 controles en SQL antes de cualquier cruce, en 6 categorías: llaves, formato, huérfanos, coherencia (three-way match), control interno y contexto. Cada control reporta casos, universo y porcentaje. Las relaciones se verifican con `NOT EXISTS` para no perder ni multiplicar filas.

`src/limpieza.py` registra en cada paso las filas y los totales de cantidades e importes antes y después. Los totales se suman en `DECIMAL(38,2)`, porque con `DOUBLE` la suma depende del orden de las filas y aparecían diferencias falsas de centavos. Control de cuadre: el total de facturas es idéntico al de su detalle en la carga, y el corte excluye exactamente el mismo valor de cabeceras y de líneas (3.020.067.656.810,14). Si alguna llave queda repetida después de limpiar, el flujo se detiene.

La tabla analítica se valida con 7 controles de cuadre contra las fuentes (filas, unicidad, cantidad y valor pedidos, cantidad recibida, valor facturado vigente y pares factura-orden). Todos cuadran exactamente; si alguno falla, el flujo se detiene.

## 7. Supuestos y preguntas al dueño funcional

| #   | Supuesto                                                                                                                                                                                                                                              | Pregunta                                                                           |
| --- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------- |
| S1  | _Descartado._ Se supuso que las líneas idénticas en `detalle_facturas` eran duplicados de carga, pero con todas las filas el 100% de las facturas cuadra con su cabecera y al deduplicar 16.550 (22%) dejan de cuadrar. Se conservan todas las líneas | ¿Por qué se repiten líneas idénticas en una factura?                               |
| S2  | Una orden sin factura no es una inconsistencia por sí sola                                                                                                                                                                                            | ¿Cuál es el plazo esperado entre recepción y factura?                              |
| S3  | Diferencias de hasta 1 unidad en importes se deben a redondeo                                                                                                                                                                                         | ¿Cuál es la tolerancia aceptable en los cuadres?                                   |
| S4  | El campo `activo` refleja el estado actual del usuario, no el de la fecha de recepción                                                                                                                                                                | ¿Existe la fecha de baja de los usuarios?                                          |
| S5  | _Resuelto._ `admite_recepcion` no se usa en las reglas: las posiciones con 0 y con 1 tienen el mismo porcentaje de recepción (67,6%)                                                                                                                  | ¿Qué representa realmente esta marca?                                              |
| S6  | Los importes no se suman entre monedas                                                                                                                                                                                                                | ¿Hay una tasa de cambio oficial para el cierre?                                    |
| S7  | La fecha de corte es 2026-11-30                                                                                                                                                                                                                       | ¿El cierre a evaluar es el de noviembre de 2026?                                   |
| S8  | Una fecha de orden inválida no se corrige por inferencia                                                                                                                                                                                              | ¿Hay otra fuente con la fecha real de la orden?                                    |
| S9  | `tuvo_incidencia` nulo con tipo SIN_INCIDENCIA equivale a 0                                                                                                                                                                                           | ¿Es correcta esta imputación?                                                      |
| S10 | Solo se usa información conocida a la fecha de corte (`fecha_extraccion`, `fecha_cierre_incidencia`)                                                                                                                                                  | ¿Esas fechas representan cuándo se conoció el dato?                                |
| S11 | Una recepción se conoce en su `fecha_recepcion` (no hay fecha de carga para recepciones)                                                                                                                                                              | ¿Las recepciones se registran el mismo día en que ocurren?                         |
| S12 | Se excluyen 7 movimientos extraídos antes del corte de facturas cargadas después                                                                                                                                                                      | ¿Puede existir un movimiento contable antes de la carga de su factura?             |
| S13 | El registro tardío no se puede anticipar con las variables disponibles: ninguna demora entre eventos cambia su tasa                                                                                                                                   | ¿Qué define un registro tardío? ¿Existe la fecha de digitación de las recepciones? |

## 8. Ejecución

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
# copiar los 11 CSV entregados en data/raw/
python -m src.verificar_entorno
python -m src.perfilar            # genera docs/perfilado_*.csv
python -m src.integridad          # genera docs/integridad.csv
python -m src.diagnostico         # evidencia de las decisiones de limpieza
python -m src.limpieza            # genera data/interim/*.parquet y docs/log_limpieza.csv
python -m src.tabla_analitica     # genera data/interim/tabla_analitica.parquet y docs/senales_validacion.csv
python -m src.puntaje             # genera output/resultado_priorizacion.csv
pytest
```

## 9. Uso de IA

| Dónde                                                                | Para qué                                                     | Cómo se validó                                                                                                                                                                                                     |
| -------------------------------------------------------------------- | ------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| Estructura del proyecto, `src/config.py`, `src/verificar_entorno.py` | Propuesta de estructura de carpetas y script de verificación | Ejecución local: detecta archivos faltantes y librerías; `pytest` en verde                                                                                                                                         |
| `src/perfilar.py`                                                    | Script de perfilado con DuckDB                               | Ejecutado sobre los 10 CSV; total de 1.320.698 filas, conteos contrastados con `COUNT(*)` manual                                                                                                                   |
| Interpretación del perfilado                                         | Lectura de duplicados y llaves                               | Revisión propia de cada hallazgo; decisiones registradas en `docs/bitacora.md`                                                                                                                                     |
| `src/integridad.py`                                                  | Diseño de los 34 controles en SQL                            | Ejecución sobre los datos; universos contrastados con el perfilado (p. ej. 383.775 - 250 duplicados = 383.525); hallazgos revisados uno a uno                                                                      |
| `src/diagnostico.py`                                                 | Consultas para explicar los hallazgos de integridad          | Resultados revisados uno a uno; p. ej. 6.101 reversos - 2.709 recontabilizaciones = 3.392 descuadres contables                                                                                                     |
| `src/limpieza.py`                                                    | Script de limpieza con log de antes y después                | Cifras contrastadas con integridad (−500, −300, −250, −1); la primera ejecución mostró diferencias de centavos sin filas eliminadas, se identificó como error de punto flotante y se corrigió sumando en `DECIMAL` |
| `src/tabla_analitica.py`                                             | Diseño de la tabla por orden y medición de señales           | 7 controles de cuadre exactos contra las fuentes; señales evaluadas con lift sobre órdenes con resultado conocido, descartando las de pocos casos                                                                  |
| `src/explorar_tiempos.py`                                            | Exploración por deciles de demoras y magnitudes              | Umbrales elegidos sobre las tablas de deciles; el umbral de 0,65 coincide con el corte observado (0% por encima de 0,642)                                                                                          |
| `src/puntaje.py`                                                     | Tarjeta de puntos, evaluación y explicaciones                | Pesos calculados con ene-jun y evaluados con jul-sep; lógica probada con datos sintéticos antes de ejecutarla; explicaciones revisadas en el top 5 y una frase confusa corregida                                   |

## 10. Limitaciones y siguiente incremento

_Pendiente._
