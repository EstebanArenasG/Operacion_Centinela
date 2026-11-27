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
