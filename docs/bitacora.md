## 2026-11-26 - Estructura del proyecto

-se crea la estructura del proyecto, las diferentes carpetas a utilizar, los primeros scripts:
--config se crea el script de configuracion para todo el tema de rutas, para que funcione independientemente de donde se ejecute el programa y tambien para que todo este ordenado dentro del repositorio.
--test de la estructura del proyecto para verificar que la estructura se creo correctamente y todas las carpetas y archivos se encuentran ordenados donde corresponden.
--verificar entorno para comprobar que el entorno de python funciona correctamente y para comprobar que se instalaron todas las librerias correctamente del archivo requirements.txt dentro del entorno creado.
--se agrega el archivo bitacora.md para ir tomando apuntes de lo que voy haciendo a nivel muy general para posteriormente resumir la informacion para el README

## 2026-11-26 - Perfilado de fuentes

--se agrega el script de perfilar, usamos DuckDB para procesar los 1,3 millones de registros sin sobrecargar la memoria de nuestro computador, con este script puedo darme cuenta de toda la informacion de los archivos CSV, esta es la informacion:
(número de filas y columnas, tipo inferido, % de nulos, valores distintos, mínimo y máximo por columna, candidatas a llave (columnas con tantos distintos como filas), filas duplicadas completas), creando 2 archivos .csv al final para poder hacer las validaciones respectivas y comprobar que están los datos correctos.
--resultados del perfilado:
-total de 1.320.698 registros en 10 fuentes
-duplicados exactos: detalle_facturas 18.243 (14%), incidencias_historicas 500, recepciones 300, posiciones_orden 250 y proveedores 1; las cifras redondas indican errores sembrados a propósito
-llaves simples confirmadas: id_orden, id_factura, id_movimiento, id_usuario y cuenta_contable; proveedores y posiciones_orden (llave compuesta id_orden + posicion) quedan por validar después de quitar duplicados; recepciones, detalle_facturas e incidencias no tienen llave propia porque son eventos y se deben agregar antes de unir
-volúmenes: 150.000 órdenes contra 75.000 facturas (la mitad de las órdenes no tiene factura) y 83.810 movimientos contables para 75.000 facturas
--validación: los conteos del perfilado se verificaron con COUNT(\*) directo sobre los 10 CSV y coinciden
--pregunta al dueño funcional: ¿puede una factura tener dos líneas legítimamente idénticas? (supuesto S1)
--Actualizo el README con estos nuevos avances.

## 2026-11-26 - Integridad referencial

--script integridad (src/integridad.py) se crea este script para medir antes de unir las tablas si se puede confiar en ellas sin corregir nada, solo detectando y cuantificando problemas para decidir el tratamiento en limpieza; carga cada CSV una sola vez como tabla en DuckDB quitando duplicados exactos (SELECT DISTINCT) para no releer el archivo en cada consulta, ejecuta 34 controles dentro de una lista comparando cada incumplimiento con el total de su tabla (porcentaje) para saber si es puntual o estructural y guarda el resultado en docs/integridad.csv, además de extraer en una sección aparte de los controles unas muestras (ejemplos de IDs y fechas inválidas, monedas, tipos de movimiento, catálogo, incidencias por tipo y rango de fechas por fuente como base para definir la fecha de corte), creándose las 6 categorías:
-las llaves para confirmar que las llaves sean únicas y que los cruces no dupliquen importes
-el formato detecta IDs de orden fuera del patrón OC + 8 dígitos y fechas de orden inválidas, leyendo la fecha en formato AAAA-MM-DD (try_strptime devuelve NULL en vez de fallar)
-huerfano verifica que toda referencia apunte a un registro existente (proveedores, posiciones, facturas, cuentas) usando NOT EXISTS para no duplicar ni eliminar filas, a diferencia de un INNER JOIN que las perdería en silencio
-coherencia aplica el "three-way match" revisando aritmética, fechas, monedas, proveedores y estados entre orden, recepción, factura y contabilidad, con tolerancia de 1 por redondeo de decimales (supuesto a validar con negocio)
-control interno evalúa la segregación de funciones entre personas detectando cuando el mismo usuario solicita y recibe o cuando un usuario inactivo registra recepciones
-por ultimo el contexto no son errores sino apoyo para entender el caso, con 2 controles que cuentan las órdenes sin registro en incidencias_historicas y la frecuencia de incidencias

--resultados integridad (primera ejecución, con todas las fuentes deduplicadas):
-llaves: las 4 llaves dan 0 repetidos después de quitar duplicados exactos; los universos cuadran (posiciones 383.775 - 250 = 383.525, recepciones 365.424 - 300 = 365.124, detalle 130.862 - 18.243 = 112.619)
-formato: 1 id_orden fuera del patrón (OC00000445 con largo 11 en vez de 10) y 1 fecha de orden inválida (2026-13-05)
-huérfanos: 4 posiciones sin orden y 1 orden sin posiciones (posiblemente el mismo id raro), 40 órdenes y 23 facturas con proveedor inexistente en el maestro (P9999999), 2.087 líneas de detalle sin orden de compra (1,85%); no hay huérfanos en cuentas, movimientos ni recepciones
-coherencia: 3.664 facturas anuladas (4,89%), 16.550 facturas no cuadran con su detalle (22,07%), 3.392 no cuadran con el neto contable (4,52%), cifra que coincide con 6.101 reversos - 2.709 recontabilizaciones, 1 recepción con cantidad negativa (-2) y 1 proveedor con el mismo nombre y distinto id; 0 facturas con moneda o proveedor distinto al de su orden
-control interno: 715 recepciones registradas por el mismo usuario que solicitó la orden y 8.022 por usuarios inactivos (ojo: activo es el estado actual del usuario y no hay fecha de baja)
-contexto: 27.184 órdenes sin registro en incidencias_historicas (18,12%) y tasa de incidencia de 17,57% en las órdenes que sí tienen registro
-muestras: hay 3 monedas (COP, USD, EUR) sin tasa de cambio; la cuenta 240800 (cuentas por pagar) sí está en el catálogo; los bienes (inventarios, equipos) tienen admite_recepcion = 0 y los servicios 1, contrario a lo esperado; las órdenes llegan hasta 2026-11-30 y las demás fuentes hasta 2027
-pendiente por diagnosticar: el 22% de descuadre entre factura y detalle es demasiado alto para ser un error sembrado; revisar si lo causa quitar los duplicados del detalle (supuesto S1)

## 2026-11-26 - Diagnóstico de hallazgos

--script diagnostico (src/diagnostico.py) se crea para responder las preguntas concretas que dejaron los controles de integridad antes de decidir la limpieza; no corrige nada, usa las mismas tablas sin duplicados y revisa 6 puntos:
-A id_orden: el id raro es " OC00000445" con un espacio al inicio; sin el espacio mide 10 y sus 4 posiciones huérfanas cruzan, así que es la misma orden que no cruzaba consigo misma; decisión: TRIM a los ids en limpieza
-B fecha inválida: la orden OC00000334 tiene fecha 2026-13-05, entrega prevista 2026-07-24 y recepción 2026-07-23; invertir día y mes daría mayo, pero la orden no tiene historial (todas las de enero a septiembre sí lo tienen), y si fuera de octubre o noviembre la recepción sería anterior a la orden; decisión: no adivinar, dejar la fecha nula y marcarla como señal para revisión
-C detalle de facturas: con todas las filas 0 facturas descuadran, al quitar duplicados descuadran 16.550; las razones más frecuentes son 2,0 y 3,0 (líneas repetidas 2 y 3 veces); conclusión: las filas idénticas del detalle son líneas legítimas y el supuesto S1 es falso
-D contabilidad: los 3.392 descuadres son facturas reversadas sin recontabilizar; 2.017 son anuladas (correcto), 1.020 pagadas sin registro contable (riesgo alto) y 355 registradas sin registro contable (riesgo); además 1.647 anuladas fueron reversadas y vueltas a contabilizar (riesgo: anuladas pero contabilizadas) y 1.062 pagadas o registradas tuvieron reproceso (señal leve)
-E universo: todas las órdenes de enero a septiembre tienen historial y ninguna de octubre ni noviembre (27.183 + 1 con fecha inválida = 27.184); decisión: fecha de corte 2026-11-30, priorizar las órdenes de octubre y noviembre y usar las de enero a septiembre para validar las reglas
-F incidencia nula: la orden OC00000067 tiene tuvo_incidencia nulo, pero tipo SIN_INCIDENCIA y estado NO_APLICA; decisión: imputar 0
-información futura: los movimientos y las incidencias tienen fechas hasta 2027; solo se usará lo conocido a la fecha de corte (fecha_extraccion y fecha_cierre_incidencia <= 2026-11-30)

## 2026-11-26 - Fix: detalle_facturas no se deduplica

--fix detalle_facturas: se descarta el supuesto S1; un duplicado se declara con evidencia y no por apariencia. En recepciones, posiciones, proveedores e incidencias la fila repetida repite su llave, por lo que es una carga doble y se elimina. En detalle_facturas no hay llave de línea y la cabecera de la factura funciona como total de control: con todas las filas el 100% de las facturas cuadra, sin ellas se rompe el 22%. Si se hubiera deduplicado a ciegas, se habría subestimado el facturado y se habrían marcado 16.550 facturas como falsos descuadres
-cambio en integridad.py: se agrega NO_DEDUPLICAR = {"detalle_facturas"}, de modo que el detalle se carga completo
-cambio en diagnostico.py: se compara el detalle completo con una versión sin filas idénticas (detalle_dedup) para conservar la evidencia del diagnóstico C
-resultado al volver a ejecutar integridad: universo del detalle 130.862, factura ≠ suma de su detalle 0, líneas de detalle sin orden 2.094 (1,60%); las 7 líneas adicionales frente a la primera ejecución (2.087) son líneas sin orden repetidas que antes se perdían al deduplicar
-resultado al volver a ejecutar diagnóstico: idéntico a la primera ejecución; C1 sigue mostrando 0 descuadres con todas las filas contra 16.550 sin duplicados, así que la evidencia es reproducible

## 2026-11-27 - Limpieza

--script limpieza (src/limpieza.py) se crea para aplicar las decisiones tomadas en integridad y diagnóstico y dejar una foto de los datos tal como se conocían a la fecha de corte; a diferencia de integridad y diagnóstico este script sí modifica los datos, y cada paso guarda en docs/log_limpieza.csv las filas y los totales de cantidades e importes antes y después para demostrar que ninguna cifra cambia sin motivo; la fecha de corte se define en config.py (FECHA_CORTE = 2026-11-30) para cambiarla en un solo lugar en una ejecución recurrente; tiene 7 pasos:
-1 carga: lee los CSV tal cual vienen
-2 trim: quita espacios al inicio y final de todos los textos; va antes de deduplicar porque dos filas que solo difieren en un espacio son la misma
-3 duplicados: SELECT DISTINCT en todas las tablas excepto detalle_facturas (S1 descartado)
-4 llaves: si alguna llave queda repetida el flujo se detiene con un error, para garantizar que los cruces no dupliquen importes
-5 campos: la fecha de orden inválida queda nula y marcada (se conserva el texto original en fecha_orden_texto), se imputa tuvo_incidencia = 0 en el caso nulo, se marcan las facturas anuladas y se marca si cada incidencia estaba cerrada al corte
-6 fecha de corte: se eliminan las recepciones posteriores al corte, las facturas cargadas al sistema después del corte con sus líneas, y los movimientos extraídos después del corte o de facturas excluidas; las incidencias no se filtran sino que se marcan con cerrada_al_corte, porque las de enero a septiembre sirven como resultado real para validar las reglas
-7 guardar: cada tabla limpia se escribe en data/interim en formato Parquet (columnar, comprimido y con tipos)

--decisión técnica: los totales de control se suman en DECIMAL(38,2) y no en DOUBLE; en la primera ejecución con DOUBLE aparecieron cambios de -0,30 en facturas y -0,13 en movimientos en el paso de duplicados sin que se eliminara ninguna fila; no era un error de datos sino de punto flotante: la suma de DOUBLE depende del orden de las filas y el DISTINCT las reordena; con DECIMAL la suma es exacta y esas diferencias falsas desaparecen

--resultados limpieza:
-trim: 1 solo valor con espacios (" OC00000445"), no había otros
-duplicados: incidencias -500, posiciones -250, proveedores -1, recepciones -300; los duplicados sí inflaban cifras: las 250 posiciones sumaban 6.601 unidades y 48.559 millones, las 300 recepciones 5.992,14 unidades
-llaves: todas únicas, el flujo no se detuvo
-fecha de corte: recepciones 365.124 -> 312.522 (-52.602), facturas 75.000 -> 59.119 (-15.881), detalle 130.862 -> 103.119 (-27.743), movimientos 83.810 -> 59.472 (-24.338); órdenes siguen en 150.000 (ninguna posterior al corte, la de fecha inválida se conserva)
-control de cuadre: en la carga el total de facturas (14.303.237.672.637,70) es idéntico al de su detalle, y el corte excluyó exactamente el mismo valor de cabeceras y de líneas (3.020.067.656.810,14), así que el 100% de las facturas que quedan sigue cuadrando
-marcas: 1 orden con fecha inválida, 1 incidencia imputada, 2.849 facturas anuladas al corte (eran 3.664; las otras 815 se cargaron después del corte), 19.364 incidencias cerradas al corte de 21.574 (las 2.210 restantes no se pueden usar en el historial del proveedor)
-hallazgo: 7 movimientos se extrajeron antes del corte pero pertenecen a facturas cargadas después; al quitarlos el importe sube 783.712.660,55, así que eran reversos; son pocos pero es raro que la contabilidad registre algo de una factura que todavía no estaba en el sistema (pregunta S12)

## 2026-11-27 - Tabla analítica

--script tabla_analitica (src/tabla_analitica.py) construye una fila por orden uniendo todas las fuentes limpias sin multiplicar filas: cada fuente se agrega primero a la granularidad de la unión (posición u orden) y solo después se une; en cada JOIN al menos un lado tiene una fila por llave
-nivel posición: posiciones + recepciones agregadas + facturas vigentes agregadas, las tres a nivel id_orden + posicion
-nivel orden: three-way match (pedido vs recibido vs facturado), usuarios de recepción, situación contable de las facturas (pares únicos factura-orden), historial de incidencias del proveedor y datos del proveedor y del solicitante
-solo las facturas vigentes cuentan como facturado; una anulada que sigue contabilizada es una señal
-historial del proveedor sin información futura: solo incidencias cerradas antes de la fecha de cada orden y antes del corte
-grupo: PRIORIZAR si la orden no tiene registro de incidencia (27.184), VALIDACION si lo tiene (122.816, tasa 17,57%)
-7 controles de cuadre contra las fuentes, todos exactos: filas 150.000, id_orden único, cantidad pedida 9.784.193, valor pedido 79.377.684.968.083,43, cantidad recibida 6.543.978,81, valor facturado vigente 10.713.352.704.765,34, pares factura-orden 58.177; si alguno no cuadra el script se detiene
--S5 resuelto: las posiciones con admite_recepcion 0 y 1 tienen el mismo porcentaje de recepción (67,6%) y de factura (17,2%); la marca no refleja el proceso, así que las reglas no se condicionarán a ella
--medición de 27 señales con las órdenes de validación (lift = tasa de incidencia con señal / tasa base):
-útiles: facturado_mayor_pedido (19,6% de sobrefacturación contra 1,5% de base, 13 veces), factura_sin_recepcion y recepcion_vencida (recepción incompleta 2,3 y 2,1 veces), facturado_mayor_recibido, proveedor_inexistente (registro tardío 38,7% contra 8,7%, pocos casos) y señales contables con asociación leve (1,2)
-no útiles (lift cercano a 1 o menor): riesgo del maestro, proveedor bloqueado, historial del proveedor, proveedor nuevo, valor alto, solicitante nuevo, usuario inactivo y mismo solicitante que recibe; la segregación de funciones se mantiene como control, no como predictor
-sin casos: desviación de precio (la sobrefacturación es por cantidad, no por precio), carga tardía mayor a 30 días (umbral mal elegido), factura o recepción antes de la orden y sobre-recepción
-señales con muy pocos casos no son evidencia (recepcion_no_positiva: lift 5,69 con 1 orden)
-pendiente: ninguna señal captura bien el registro tardío (8,7%, el tipo más frecuente); se explorarán demoras entre eventos

## 2026-11-27 - Exploración de tiempos y magnitudes

--script explorar_tiempos (src/explorar_tiempos.py) mide 10 variables de demora y magnitud por orden y muestra, por decil, la tasa de cada tipo de incidencia en las órdenes de validación, para elegir umbrales con evidencia
-recepción incompleta: con recibido/pedido menor a 0,642 la tasa es 19-28% (base 7,4%) y por encima es 0%; se define el umbral 0,65, aplicado solo a posiciones con entrega prevista vencida, para no marcar órdenes recientes que todavía no debían recibirse
-sobrefacturación: en el decil más alto de facturado/pedido (0,75 a 4,75) la tasa es 13,5% contra 1,5% de base
-registro tardío: ninguna de las 8 demoras probadas lo explica (tasa plana de 7,5% a 10% en todos los deciles); solo aparece en órdenes recibidas completas; se documenta como limitación y pregunta (S13)

## 2026-11-27 - Ajuste de la tabla analítica

--se quita admite_recepcion de las reglas (S5 resuelto): las señales de recepción aplican a todas las posiciones; factura_sin_recepcion pasó de 11.063 a 13.383 órdenes y facturado_mayor_recibido de 15.663 a 18.772, con el mismo lift (cerca de 1,5)
--nuevas señales: facturado_mayor_pedido_orden (lift 2,45; 40,6% de sobrefacturación contra 1,5% de base, la mejor señal) y recepcion_incompleta_orden (recibido/pedido < 0,65 en posiciones vencidas; lift 1,61; 24,2% de recepción incompleta contra 7,4%); la versión por posición (lift 1,28) aporta menos y no se usa
--gracia de 30 días: recepcion_incompleta_orden marcaba el 44% de las órdenes a priorizar contra el 30% en validación, porque la primera recepción llega en mediana unos 25 días después de la entrega prevista; ahora una posición solo se evalúa si su entrega venció hace más de 30 días (GRACIA_RECEPCION_DIAS)
--los 7 controles de cuadre siguen exactos

## 2026-11-27 - Puntaje de prioridad

--script puntaje (src/puntaje.py): tarjeta de puntos explicable; los puntos de cada señal salen de los datos (10 x ln(lift)) calculados solo con las órdenes de enero a junio y probados con las de julio a septiembre, que el cálculo no vio (validación temporal)
-señales de riesgo: suman si tienen al menos 30 casos y lift de 1,10 o más; puntos: facturado > pedido 9, recepción incompleta 5, facturado > recibido 4, factura sin recepción 4, pagada sin contabilizar 2, anulada contabilizada 2, reproceso 2, pendiente sin contabilizar 1
-señales de integridad (proveedor inexistente, factura de proveedor inexistente, fecha inválida, recepción no positiva): nivel ALTO siempre, sin importar el lift
-controles internos (mismo solicitante, usuario inactivo): lift de 0,84, no suman puntos pero aparecen en la explicación
-niveles: ALTO (9 puntos o más, o alerta de integridad), MEDIO (4 a 8), BAJO (1 a 3), SIN SEÑALES; puntaje_prioridad = puntos x (1 + percentil de valor en su moneda), así que a igual riesgo va primero la orden de mayor valor
--evaluación en julio a septiembre (41.310 órdenes, base 17,67%):
-ALTO 10% de las órdenes con 28,8% de incidencias (1,63 veces); MEDIO 28% con 24,0%; BAJO 5% con 15,1%; SIN SEÑALES 57% con 12,8%; la tasa baja en orden de un nivel al siguiente
-captura de sobrefacturación: 73% en el top 10% y 78% en el top 20%; recepción incompleta: 42% en el top 20% y 70% en el top 30%; registro tardío: 10% en el top 20% (no predecible, S13)
-sobre las incidencias predecibles (sobrefacturación y recepción incompleta), el top 20% captura el 48% y el top 30% el 71%
-pesos estables: el lift en calibración es casi igual al del periodo completo (2,49 contra 2,45 en la señal principal)
-BAJO queda por debajo de la base: las señales contables solas no anticipan incidencias de compras, pero se mantienen porque son ajustes del cierre
--resultado (27.184 órdenes de octubre y noviembre): ALTO 1.094, MEDIO 2.671, BAJO 280, SIN SEÑALES 23.139; la razón principal más frecuente es recepción incompleta vencida (2.815); hay menos señales que en validación porque las órdenes son recientes y muchas aún no tienen facturas ni recepciones vencidas

## 2026-11-27 - Flujo completo y tests

--src/pipeline.py ejecuta el flujo desde los CSV hasta el archivo final con un solo comando; el modo normal corre verificación, limpieza, tabla analítica y puntaje; --completo regenera además la evidencia (perfilado, integridad, diagnóstico y exploración); si un paso falla el flujo se detiene y muestra el tiempo de cada paso
--tests en 4 niveles: lógica del puntaje con datos sintéticos (siempre corre), datos limpios (llaves, sin espacios, sin información futura, cada factura cuadra con su detalle), tabla analítica (controles de cuadre, una fila por orden, grupos) y resultado (columnas de la plantilla, las 27.184 órdenes sin repetir, niveles válidos, ranking, integridad siempre ALTO); si faltan los datos, los tests de datos se omiten en lugar de fallar
--pytest.ini en la raíz le indica a pytest dónde están los tests y que la carpeta del proyecto es la raíz, para que funcione `from src...` (sin él salía "No module named 'src'")
--resultado: 29 tests en verde en menos de 1 segundo; el flujo productivo tarda unos 8 segundos y el completo con evidencia unos 29
--determinismo: con empates de puntaje (y de valor en los deciles de la exploración) los resultados variaban en el tercer decimal entre ejecuciones; se agrega id_orden como desempate en el puntaje y en la exploración, y dos ejecuciones dan exactamente el mismo resultado; cifras finales de evaluación: top 20% captura el 29,0% de las incidencias y el 41,8% de las recepciones incompletas
--se fijan las versiones exactas en requirements.txt (las mismas con las que se ejecutó y validó el flujo) para que otra persona obtenga exactamente el mismo resultado

## 2026-11-28 - Presentación y entrega

--presentación de 5 diapositivas pensada como exposición a superiores: una idea por diapositiva, título con la conclusión y una cifra protagonista; el ejemplo es la orden número 1 real del ranking (OC00149552, proveedor inexistente)
--entrega: zip generado desde el mismo commit etiquetado v1.0 en GitHub, más el resultado y la evidencia de docs/, que no se versionan
