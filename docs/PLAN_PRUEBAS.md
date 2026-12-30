# Plan de pruebas por casos

Objetivo: que los usuarios no encuentren errores ni cosas que no entiendan. Cada herramienta del plugin tiene una
**batería de casos** (`tests/<herramienta>_casos_test.py`) con los problemas que se pueden dar, no solo el caso
normal. La batería busca los fallos de hoy y deja escritos los de mañana: si un cambio futuro rompe algo, la prueba
lo dice antes que el usuario.

## 1. Reglas

1. **Una herramienta no está terminada sin su batería**, y la batería pasa en QGIS 3.40 y 4.2 (`tools\probar.bat`).
   Vale para las nuevas y para las que ya existen (sección 4).
2. **Cada fallo que se encuentre a mano se convierte en un caso** de la batería antes de corregirlo (así no vuelve).
3. **Ningún caso puede romper la herramienta**: una excepción es un fallo aunque el caso sea absurdo. Lo absurdo debe
   dar un mensaje claro en el panel, no un error de Python ni una ventana.
4. **Los mensajes también se prueban**: que digan qué pasa y qué hacer, en castellano y sin cortarse.
5. Las pruebas no usan internet: los servicios del Catastro y del IGN están simulados (`tests/simulador_catastro.py`),
   también caídos, en mantenimiento, lentos o devolviendo algo inesperado.

## 2. Qué se prueba en cada herramienta (lista común)

Cada batería recorre las categorías que le apliquen:

| Categoría | Casos |
|---|---|
| Ficheros de entrada | esquema 3.0 / 4.0 / genérico de QGIS / BU; otro huso, geográficas (lat-lon y lon-lat), sin srsName; con Z; 2, 3 o 9 decimales; ISO-8859-1 y UTF-8 con BOM; vacío, mal formado, que no existe, que no es GML, enorme; ruta con espacios, acentos o en una carpeta de solo lectura |
| Geometría | inválida (pajarita), anillo abierto, vértices repetidos, orientación al revés, huecos, varios recintos, minúscula (< 1 m²), enorme, curvas (gml:Arc), coordenadas ilegibles (coma decimal) |
| Datos | identificadores vacíos, repetidos, con espacios o símbolos; RC con letras de control mal; namespace raro; superficie declarada que no cuadra |
| Capas de QGIS | capa vacía, sin selección, en otro SRC, geográfica, con campos que faltan, editándose, borrada a mitad, de otro proveedor (shape, GeoPackage, memoria) |
| Red | sin internet, mantenimiento de la Sede, respuesta lenta (cancelar), respuesta inesperada (HTML, XML de error), parcela que no existe |
| Interacción | doble clic, cancelar, cerrar el panel o el plugin a mitad, cambiar de pestaña, Ctrl+Z, arrastrar y soltar (sobre las casillas), proyecto nuevo, mapa en otro SRC |
| Resultado | fichero que la Sede aceptaría (validador del plugin y XSD), no sobrescribe el original, informe legible, mensajes claros |

## 3. Estado por herramienta

| Herramienta | Batería | Estado |
|---|---|---|
| Utilidades «5. Comparar dos GML» | `comparar_casos_test.py` (29 casos) | ✅ 19/10/2026 |
| Validar: lectura del GML y comprobaciones | `validar_casos_test.py` (38 ficheros + «Reparar» + pestaña) | ✅ 19/10/2026: faltaba avisar de vértices repetidos seguidos (ANILLO-REPETIDO, ahora reparable) |
| Validar: comparación con el Catastro | `comparacion_casos_test.py` (44 casos) | ✅ 19/10/2026: una RC inexistente en un GML de edificio decía «no se ha podido comparar»; si la red caía a mitad, una referencia se daba por inexistente; con geometría inválida, GEOS fallaba por dentro |
| Parcela: crear GML desde una capa y asistente de alteraciones | `parcela_casos_test.py` (25 capas + interacción) | ✅ 19/10/2026: quitar la capa en uso pasaba a otra sin avisar; mensajes de astilla y de elemento sin geometría que no se entendían; más de 30 parcelas sin aviso al crear |
| Parcela: dividir y unir seleccionadas | `division_casos_test.py` (9 formas × modos × valores × lados y vértices de pivote: 2106 divisiones; unión con rendijas, huecos y patios) | ✅ 03/11/2026 |
| Parcela y Edificio por pasos (U-01/U-02/U-04/U-08): pasos, opciones avanzadas, «Unir parcelas» y «Dividir parcela ▸», solo las seleccionadas, capa temporal, vista del GML y cambios sin guardar | `parcela_pasos_test.py` (11 casos) | ✅ 29/10/2026 |
| Edificio: GML de construcciones (ICUC) | `edificio_casos_test.py` (20 capas + sin referencia) | ✅ 19/10/2026 |
| Gráficos SVG de los informes: reparto, cabida inscrita, vértices frente a ±1 cm, perfil de la identidad gráfica | `graficos_test.py` | ✅ 20/11/2026 |
| Descargar: Catastro a una fecha (WMS con TIME), transparencia, sin repetir fechas; Validar: «Ver cómo era antes» | `catastro_fecha_test.py` (necesita internet) | ✅ 19/11/2026 |
| Edificio: varios cuerpos de un mismo edificio (multirrecinto): «Mismo edificio», «Separar», aviso del resumen y de Validar, copia editable | `edificio_multirrecinto_test.py` (29 comprobaciones) | ✅ 19/11/2026 |
| Descargar: por referencia y en el mapa | `descargar_casos_test.py` (22 casos + pestaña) | ✅ 19/10/2026: una RC inexistente decía «…no se ha encontrado la parcela X para el huso 25830» (el huso confundía) |
| Utilidades «1. Unir ficheros GML» | `unir_casos_test.py` | ✅ |
| Utilidades «2. Convertir a 4.0 o reparar» | `conversor_casos_test.py` | ✅ |
| Utilidades «3. Informe de superficies» | `superficies_casos_test.py` | ✅ |
| Utilidades «2. Doble GML» (ajustar a la cartografía catastral) | `ajuste_casos_test.py` | ✅ |
| Panel: avisos, pestañas, cerrar y recargar | `panel_casos_test.py` | ✅ |
| Ficheros rotos a mano (cualquier carácter quitado, de más o cortado) | `xml_roto_casos_test.py` | ✅ |
| Utilidades «6. Parcela desde coordenadas» (AU-57) | `coordenadas_casos_test.py` | ✅ |
| Utilidades «7. Puntos de apoyo para el editor de la Sede» (mejora 33) | `apoyo_casos_test.py` (7 casos) | ✅ 04/11/2026 |
| Utilidades «8. Leer informe de la Sede (IVG o ICUC)» (AU-56) | `informe_sede_casos_test.py` (8 casos, informes sintéticos; ningún dato personal) | ✅ 04/11/2026 |
| Validar: simulación de identidad gráfica en la comparación con el Catastro (AU-58) | `identidad_casos_test.py` | ✅ |

Las pruebas que ya hay (`*_test.py`) cubren el uso normal y los fallos encontrados hasta ahora; las baterías añaden
los casos de la sección 2 que falten.

- Caso real (23/11/2026, ficheros no guardados en el repositorio): segregación con `gml:id` distinto y 6 decimales que la Sede validó en positivo: GMLID y DECIMALES solo como información (`validador_test.py`).
- Ortofotos históricas (`ortofotos_test.py`): lista y vuelo más cercano, tabla de infoVuelos (entidades, filas desconocidas, vacía), servicio caído o en mantenimiento (no se crea nada), una sola capa para la barra, Fijar sin repetir, capa o grupo borrados por el usuario, SRC que el IGN no ofrece, proyecto vacío (mapa de fondo antes), flechas en los extremos, error escapado, casilla recordada, con el Catastro a una fecha (también con el Catastro caído y sin red), Validar › Ver cómo era antes, tarea tardía o cancelada.
- Mover lindero (`lindero_test.py`): batería de 7 formas (rectángulos, girados, trapecio, lindero quebrado, con patio, de 1 km, estrecha de 2 × 200 m) × 5 superficies × paralelo y girando sobre cada extremo, con la superficie pedida, el contorno y sus vértices intactos y las dos válidas de un recinto; desplazamiento y sentido del giro; errores (no lindan, esquina, solape, enclave, dos tramos, superficie fuera de rango, varios recintos, modo, U con trozos); panel: botón que pliega «Dividir», lista con superficies, «debe quedar con», «gana» y «pierde», valores raros, 1 o 3 seleccionadas, lindero en el mapa y fuera al plegar o cerrar, mover con un solo Ctrl+Z, datos y subsanación, GML creado después, capa en EPSG:4326 y sin capa.
- Bloque de firma (`firma_test.py`): sin y con casilla, numerado y en el índice, fecha en letra, sin lugar ni autor ni titulación, texto escapado, solo el nombre del GML, HTML bien formado, campos del panel activados y recordados.

## 4. Orden

Primero lo que recibe ficheros o capas de cualquier origen (es donde más cosas raras entran), después lo que depende de
la red y al final lo que trabaja sobre lo ya comprobado:

1. Validar (lectura y comprobaciones) y su comparación con el Catastro.
2. Parcela (crear GML, alteraciones, dividir, unir) y Edificio.
3. Descargar.
4. Utilidades 1 a 4 y el panel.

Las herramientas nuevas (lector del IVG, parcela desde coordenadas…) se hacen ya con su batería.

## 5. Campaña final a mano

Lo que no se puede automatizar es si se **entiende**: textos, orden de los pasos, aspecto en otra pantalla. Antes de
publicar:

- recorrido completo de cada flujo real (segregación, división, agregación, ICUC, cartografía desplazada) con ficheros
  reales, hasta la validación en la Sede;
- prueba con **personas que no hayan visto el plugin** (usuarios o compañeros), con una tarea y sin explicaciones, apuntando
  dónde dudan: cada duda es un texto o un paso que cambiar;
- pantallas pequeñas, segundo monitor, tema oscuro de QGIS, QGIS en inglés.

## 6. Cómo se ejecutan

`tools\probar.bat` (las dos versiones) o `tools\probar.bat validar_casos_test.py` (una). Cada batería imprime un caso
por línea (OK / FALLO); si algo lanza una excepción, se imprime la traza del caso.

Antes de publicar una versión: recorrido a mano con el ZIP instalado y subida a la Sede, en [PRUEBA_FINAL.md](PRUEBA_FINAL.md).
