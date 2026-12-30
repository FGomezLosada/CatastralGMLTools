"""
Ortofotos históricas del IGN (petición del 30/12/2026, maqueta aprobada con barra deslizante): core/ortofotos.py y su
uso en Descargar › «Catastro a una fecha» y en Validar › «Ver cómo era antes».

Se comprueba, con los factores ya conocidos en el plugin:
  - la lista de vuelos (orden, nombres del IGN, sin repetidos), el vuelo más cercano a una fecha y la lectura de la
    tabla de «infoVuelos» (también con entidades HTML, filas desconocidas, vacía o con otra cosa);
  - la URI (SRC del proyecto si el servicio lo ofrece; si no, EPSG:3857) y la consulta en un punto (EPSG:4258 con la
    latitud primero, como pide WMS 1.3.0);
  - una sola capa para la barra: se crea la primera vez y luego solo cambia su origen (QGIS 4 lo guarda codificado);
    «Fijar» crea una copia aparte que la barra no cambia y no se repite; si el usuario borra la capa o el grupo, se
    vuelven a crear; el grupo va justo encima del mapa de fondo; con el servicio caído, error claro y nada a medias;
  - en el panel: la barra recorre los vuelos de la zona (los que tienen imagen), las flechas se desactivan en los
    extremos, el texto de un fallo va escapado, la casilla se recuerda, «Catastro a una fecha» con la casilla pone la
    ortofoto de ese año, en un proyecto vacío se pone antes el mapa de fondo, una tarea que falla no deja la barra a
    medias y cerrar el panel cancela la consulta;
  - en Validar, «Ver cómo era antes» pone también la ortofoto.
Necesita internet (WMS del IGN y del Catastro); los fallos del servicio se simulan.

Uso: tools\\probar.bat ortofotos_test.py

copyright : (C) 2026 by Francisco Gómez Losada
license   : GNU GPL v2 or later
"""
import datetime
import traceback
from urllib.parse import unquote

import qgis.utils
from qgis.core import Qgis, QgsCoordinateReferenceSystem, QgsProject, QgsSettings
from qgis.PyQt.QtCore import QDate
from qgis.PyQt.QtWidgets import QMessageBox

import catastral_gml_tools.catastral_gml_tools_dockwidget as dock_module  # noqa: E402
from catastral_gml_tools.core import catastro_fecha as cf  # noqa: E402
from catastral_gml_tools.core import ortofotos as orto  # noqa: E402
from catastral_gml_tools.core import servicios  # noqa: E402
from catastral_gml_tools.gui import fondo  # noqa: E402
from catastral_gml_tools.gui import pestana_descargar as pd  # noqa: E402

ventanas = []
_originales = {n: getattr(QMessageBox, n) for n in ('warning', 'information', 'critical', 'question')}
for _n in _originales:
    setattr(QMessageBox, _n, lambda *a, **k: ventanas.append(a))

proyecto = QgsProject.instance()
resultados, detalles = {}, {}
NERJA = (-3.876, 36.75)
#Respuesta real de «infoVuelos» en Nerja (30/12/2026), resumida: 13 vuelos, en el orden en que los da el IGN
TABLA_NERJA = "<table><tr align='center'><th>Vuelos disponibles</td><th>A&ntilde;o</td></tr>" + "".join(
    f"<tr align='center'>\n\t<td>{n}</td>\n\t<td>{a}</td>\n\t<td>0.50</td>\n</tr>" for n, a in (
        ('OLISTAT', '1997-1998'), ('Americano-Serie B', '1956-1957'), ('SIGPAC', '1997-2003'), ('Nacional', '1981-1986'),
        ('Interministerial', '1973-1986'), ('PNOA 2004', '2004'), ('PNOA 2006', '2006'), ('PNOA 2008', '2008'),
        ('PNOA 2010', '2010'), ('PNOA 2013', '2013'), ('PNOA 2016', '2016'), ('PNOA 2019', '2019'),
        ('PNOA 2022', '2022'))) + "</table>"
NERJA_VUELOS = ['AMS_1956-1957', 'Interministerial_1973-1986', 'Nacional_1981-1986', 'OLISTAT', 'SIGPAC', 'PNOA2004',
                'PNOA2006', 'PNOA2008', 'PNOA2010', 'PNOA2013', 'PNOA2016', 'PNOA2019', 'PNOA2022']
CLAVE = pd.CLAVE_ORTO_CON_FECHA
casilla_antes = QgsSettings().value(CLAVE, None)


def comprobar(nombre, condicion, detalle=''):
    resultados[nombre] = bool(condicion)
    if not condicion and detalle:
        detalles[nombre] = detalle


def mensajes(dw):
    return " | ".join(w.text() if hasattr(w, 'text') else '' for w in dw.messageBar.items())


def nombres_raiz():
    return [n.name() for n in proyecto.layerTreeRoot().children()]


dw = dock_module.CatastralGMLToolsDockWidget(qgis.utils.iface)
pes, pv = dw.pestanaDescargar, dw.pestanaValidar
pedir_original, url_original = servicios.pedir, orto.URL
try:
    # ------------------------------------------------------------------ Lista de vuelos y vuelo más cercano
    capas_v = [v[0] for v in orto.VUELOS]
    comprobar("26 vuelos, sin repetir, de más antiguo a más reciente",
              len(capas_v) == 26 and len(set(capas_v)) == 26 and [v[2] for v in orto.VUELOS] == sorted(v[2] for v in orto.VUELOS),
              capas_v)
    comprobar("nombres del IGN («Americano (Serie B, 1956-1957)», «PNOA 2005»)",
              orto.titulo('AMS_1956-1957') == 'Americano (Serie B, 1956-1957)' and orto.titulo('PNOA2005') == 'PNOA 2005')
    comprobar("vuelo más cercano a 01/06/2005 con todos: PNOA 2005", orto.cercano(datetime.date(2005, 6, 1)) == 'PNOA2005')
    comprobar("con los de Nerja, 2005 está a igual distancia de 2004 y 2006: el anterior (2004)",
              orto.cercano(2005, NERJA_VUELOS) == 'PNOA2004', orto.cercano(2005, NERJA_VUELOS))
    comprobar("1960 → Americano; 2030 → el último PNOA; sin vuelos → None",
              orto.cercano(1960) == 'AMS_1956-1957' and orto.cercano(2030) == 'PNOA2024' and orto.cercano(2005, []) is None)

    # ------------------------------------------------------------------ Tabla de «infoVuelos»
    comprobar("tabla de infoVuelos de Nerja: 13 vuelos, en orden cronológico",
              orto.leer_disponibles(TABLA_NERJA) == NERJA_VUELOS, orto.leer_disponibles(TABLA_NERJA))
    comprobar("filas desconocidas (PNOA10, LIDAR) se ignoran; vacía o sin tabla → []",
              orto.leer_disponibles("<tr><td>PNOA10 Galicia</td></tr><tr><td>PNOA 1999</td></tr>") == []
              and orto.leer_disponibles('') == [] and orto.leer_disponibles(None) == []
              and orto.leer_disponibles("<html>Service Exception</html>") == [])
    u = orto.url_disponibles(*NERJA)
    comprobar("consulta en un punto: infoVuelos, EPSG:4258 y BBOX con la latitud primero",
              'LAYERS=infoVuelos' in u and 'CRS=EPSG%3A4258' in u and 'BBOX=36.749500%2C-3.876500' in u, u)
    servicios.pedir = lambda url, **k: (b'', "sin conexión")
    comprobar("sin red: ([], motivo)", orto.disponibles(*NERJA) == ([], "sin conexión"))
    servicios.pedir = lambda url, **k: (b'<ServiceExceptionReport>mantenimiento</ServiceExceptionReport>', '')
    v, e = orto.disponibles(*NERJA)
    comprobar("el servicio responde otra cosa: [] y se dice", v == [] and 'no ha devuelto' in e, (v, e))
    servicios.pedir = lambda url, **k: (TABLA_NERJA, '')
    comprobar("respuesta en texto (no bytes) también vale", orto.disponibles(*NERJA) == (NERJA_VUELOS, ''))
    pedidas = []
    servicios.pedir = lambda url, **k: (pedidas.append(k), (TABLA_NERJA, ''))[1]
    orto.disponibles(*NERJA)
    comprobar("la tabla (HTML) se pide sin tomarla por aviso de mantenimiento", pedidas == [{'avisos': False}], pedidas)
    servicios.pedir = pedir_original
    v, e = orto.disponibles(*NERJA)
    comprobar("con internet: el IGN da en Nerja vuelos conocidos, entre ellos el Americano y PNOA",
              not e and 'AMS_1956-1957' in v and any(c.startswith('PNOA') for c in v), (v, e))

    # ------------------------------------------------------------------ URI
    comprobar("URI en el SRC del proyecto si el servicio lo ofrece (25831) y en JPEG",
              'crs=EPSG:25831' in orto.uri('PNOA2005', 'EPSG:25831') and 'format=image/jpeg' in orto.uri('PNOA2005'))
    comprobar("URI en un SRC que el servicio no ofrece (23030): EPSG:3857", 'crs=EPSG:3857' in orto.uri('PNOA2005', 'EPSG:23030'))

    # ------------------------------------------------------------------ Capas: barra, fijar, grupo
    proyecto.clear()
    proyecto.setCrs(QgsCoordinateReferenceSystem('EPSG:25830'))
    comprobar("vuelo desconocido: error, sin capa", orto.poner('PNOA1999', proyecto) == (None, "Vuelo desconocido: PNOA1999"))
    #Servicio caído: no se llega a crear la capa (crear una capa WMS con el servicio caído dejaba QGIS esperando y, con
    #un servidor inexistente, llegó a cerrarlo en esta misma prueba el 30/12/2026)
    servicios.pedir = lambda url, **k: (b'', "sin conexión")
    ok, motivo = orto.comprobar()
    capa, error = orto.poner('PNOA2005', proyecto)
    fija_caida = orto.fijar('PNOA2005', proyecto)
    comprobar("servicio caído: se apunta, y ni capa ni grupo a medias (tampoco al fijar)",
              not ok and motivo == "sin conexión" and capa is None and 'no responde' in error and 'sin conexión' in error
              and fija_caida[0] is None and not orto.capas(proyecto) and proyecto.layerTreeRoot().findGroup(orto.GRUPO) is None,
              (error, nombres_raiz()))
    comprobar("un servicio caído se vuelve a probar pasados unos minutos", not orto.hay_que_comprobar()
              and (orto.ESTADO.update(cuando=orto.ESTADO['cuando'] - orto.REINTENTO - 1) or orto.hay_que_comprobar()))
    servicios.pedir = lambda url, **k: (b'<html>Mantenimiento</html>', '')
    comprobar("responde algo que no es WMS (mantenimiento): caído", orto.comprobar()[0] is False)
    servicios.pedir = pedir_original
    comprobar("con internet: el servicio responde", orto.comprobar() == (True, ''))
    fondo_grupo = proyecto.layerTreeRoot().addGroup(orto.GRUPO_FONDO)  #Como el que pone gui/fondo.py, al final
    proyecto.layerTreeRoot().insertGroup(0, 'Mis capas')
    barra, error = orto.poner('PNOA2005', proyecto)
    comprobar("la barra crea «Ortofoto histórica · PNOA 2005», marcada como la de la barra",
              barra is not None and barra.isValid() and barra.name() == "Ortofoto histórica · PNOA 2005"
              and barra.customProperty(orto.PROPIEDAD_BARRA) == '1', (error, barra and barra.name()))
    comprobar("el grupo «Ortofotos históricas» va justo encima del mapa de fondo", nombres_raiz() == ['Mis capas', orto.GRUPO,
              orto.GRUPO_FONDO], nombres_raiz())
    comprobar("con la atribución del IGN en los metadatos", orto.ATRIBUCION in barra.metadata().rights(), barra.metadata().rights())
    id_barra = barra.id()
    barra2, _ = orto.poner('PNOA2010', proyecto)
    comprobar("otro vuelo: la misma capa con otro origen (decodificado en QGIS 4) y otro nombre, sin capas nuevas",
              barra2 is not None and barra2.id() == id_barra and 'layers=PNOA2010' in unquote(barra2.source())
              and barra2.name() == "Ortofoto histórica · PNOA 2010" and len(orto.capas(proyecto)) == 1,
              (unquote(barra2.source())[-90:], [c.name() for c in orto.capas(proyecto)]))
    fija, nueva, _ = orto.fijar('AMS_1956-1957', proyecto)
    otra, nueva2, _ = orto.fijar('AMS_1956-1957', proyecto)
    comprobar("«Fijar» crea una copia aparte y no la repite", fija is not None and nueva and otra is fija and not nueva2
              and fija.customProperty(orto.PROPIEDAD_BARRA) != '1' and len(orto.capas(proyecto)) == 2)
    orto.poner('PNOA2016', proyecto)
    comprobar("mover la barra no cambia la fijada", 'layers=AMS_1956-1957' in unquote(fija.source())
              and fija.name() == 'Americano (Serie B, 1956-1957)')
    fija10, nueva10, _ = orto.fijar('PNOA2016', proyecto)
    comprobar("se puede fijar el mismo vuelo que muestra la barra (otra capa)", nueva10 and fija10.id() != id_barra
              and len(orto.capas(proyecto)) == 3)
    proyecto.removeMapLayer(id_barra)
    barra3, _ = orto.poner('PNOA2019', proyecto)
    comprobar("si el usuario borra la capa de la barra, se vuelve a crear", barra3 is not None and barra3.id() != id_barra
              and barra3.name() == "Ortofoto histórica · PNOA 2019")
    raiz = proyecto.layerTreeRoot()
    raiz.removeChildNode(raiz.findGroup(orto.GRUPO))
    barra4, _ = orto.poner('PNOA2004', proyecto)
    comprobar("si el usuario borra el grupo, se vuelve a crear encima del fondo",
              barra4 is not None and raiz.findGroup(orto.GRUPO) is not None
              and nombres_raiz().index(orto.GRUPO) == nombres_raiz().index(orto.GRUPO_FONDO) - 1, nombres_raiz())
    proyecto.clear()
    proyecto.setCrs(QgsCoordinateReferenceSystem('EPSG:23030'))
    barra5, _ = orto.poner('PNOA2004', proyecto)
    comprobar("sin mapa de fondo, el grupo va al final; en un SRC que el IGN no ofrece, la capa va en EPSG:3857",
              barra5 is not None and nombres_raiz()[-1] == orto.GRUPO and 'crs=EPSG:3857' in unquote(barra5.source()))
    del fondo_grupo

    # ------------------------------------------------------------------ Panel
    proyecto.clear()
    pes.poner_vuelos([v[0] for v in orto.VUELOS], 'PNOA2005', consultados=False)
    comprobar("la barra recorre los 26 vuelos y dice el elegido", pes.ortoBarra.maximum() == 25
              and 'PNOA 2005' in pes.ortoActual.text(), (pes.ortoBarra.maximum(), pes.ortoActual.text()))
    pes.poner_vuelos(NERJA_VUELOS, consultados=True)
    comprobar("con los vuelos de la zona: 13 posiciones y se queda en el más cercano al que tenía (2004)",
              pes.ortoBarra.maximum() == 12 and pes.vuelo_actual() == 'PNOA2004' and '13 vuelos' in pes.ortoZona.text(),
              (pes.ortoBarra.maximum(), pes.vuelo_actual(), pes.ortoZona.text()))
    pes.poner_vuelos(NERJA_VUELOS, 'AMS_1956-1957')
    comprobar("en el primer vuelo, la flecha ◀ desactivada y ▶ activa", not pes.ortoAntes.isEnabled()
              and pes.ortoDespues.isEnabled())
    pes.poner_vuelos(NERJA_VUELOS, 'PNOA2022')
    comprobar("en el último, ▶ desactivada", not pes.ortoDespues.isEnabled() and pes.ortoAntes.isEnabled())
    pes.poner_vuelos([], consultados=True, error="<b>caído</b> & más")
    comprobar("si la consulta falla: todos los vuelos y el motivo escapado",
              pes.ortoBarra.maximum() == 25 and '&lt;b&gt;caído&lt;/b&gt; &amp; más' in pes.ortoZona.text(), pes.ortoZona.text())
    pes.vuelos_recibidos(None)
    comprobar("una tarea que termina sin resultado no rompe la barra (todos los vuelos)", pes.ortoBarra.maximum() == 25
              and pes.tarea_vuelos is None)

    #Proyecto vacío en EPSG:4326: al soltar la barra se pone antes el mapa de fondo
    proyecto.setCrs(QgsCoordinateReferenceSystem('EPSG:4326'))
    pes.poner_vuelos([v[0] for v in orto.VUELOS], 'PNOA2010', consultados=False)
    dw.messageBar.clearWidgets()
    pes.orto_soltada(pes.ortoBarra.value())
    barra = orto.capa_barra()
    comprobar("al soltar la barra en un proyecto vacío: mapa de fondo y la capa de la barra encima de él",
              barra is not None and bool(fondo.capas_fondo())
              and nombres_raiz().index(orto.GRUPO) < nombres_raiz().index(orto.GRUPO_FONDO), (nombres_raiz(), mensajes(dw)))
    pes.orto_siguiente()
    comprobar("▶ pasa al vuelo siguiente (PNOA 2011) en la misma capa", barra is not None and orto.capa_barra() is barra
              and 'layers=PNOA2011' in unquote(barra.source()), barra and unquote(barra.source())[-60:])
    pes.orto_anterior()
    pes.orto_anterior()
    comprobar("◀ dos veces: PNOA 2009", barra is not None and 'layers=PNOA2009' in unquote(barra.source()))
    pes.orto_moviendo(0)
    comprobar("al arrastrar solo cambia el texto; la capa no (se pide al soltar)", 'Americano' in pes.ortoActual.text()
              and 'layers=PNOA2009' in unquote(barra.source()))
    pes.ortoBarra.setValue(pes.ortoBarra.value())
    fijada = pes.fijar_ortofoto()
    comprobar("«Fijar esta ortofoto» deja el vuelo aparte y lo dice en la barra de mensajes",
              fijada is not None and fijada is not orto.capa_barra() and 'fijada' in mensajes(dw), mensajes(dw))

    #Sin comprobar el servicio, soltar la barra no crea la capa al momento: primero lo comprueba en segundo plano
    orto.ESTADO.update(ok=None)
    antes_n = len(orto.capas())
    pes.poner_ortofoto()
    comprobar("sin comprobar el servicio, primero se comprueba en una tarea (no se crea la capa en el momento)",
              pes.tarea_orto is not None and len(orto.capas()) == antes_n)
    tarea = pes.tarea_orto
    pes.orto_comprobado((True, ''))
    if tarea is not None:
        tarea.cancel()
    pes.orto_comprobado(None)  #Lo que llegaría después de la tarea cancelada: ya atendida, no cambia nada
    comprobar("al terminar la comprobación, se pone la ortofoto; lo que llegue tarde de esa tarea no cambia nada",
              pes.tarea_orto is None and orto.capa_barra() is not None and orto.ESTADO['ok'] is not False)
    orto.apuntar(True)

    #La casilla se recuerda
    pes.ortoConFecha.setChecked(False)
    comprobar("la casilla «poner también la ortofoto» se recuerda (desmarcada)", QgsSettings().value(CLAVE, True, type=bool) is False)
    pes.ortoConFecha.setChecked(True)
    comprobar("… y marcada", QgsSettings().value(CLAVE, False, type=bool) is True)

    #«Catastro a una fecha» con la casilla: la ortofoto del año más cercano de la zona
    pes.centro_mapa = lambda: NERJA
    servicios.pedir = lambda url, **k: (TABLA_NERJA, '')
    pes.fecha.setDate(QDate(2009, 3, 1))
    dw.messageBar.clearWidgets()
    capa_fecha = pes.anadir_fecha(segundo_plano=False)
    barra = orto.capa_barra()
    catastro_caido = capa_fecha is None and 'Catastro no responde' in mensajes(dw)  #Mantenimiento de la Sede: la ortofoto va igual
    comprobar("con la casilla, el Catastro de 01/03/2009 trae la ortofoto más cercana que hay en Nerja (PNOA 2008), "
              "también si el Catastro está en mantenimiento",
              (capa_fecha is not None or catastro_caido) and barra is not None and 'layers=PNOA2008' in unquote(barra.source())
              and pes.vuelo_actual() == 'PNOA2008', (pes.vuelo_actual(), barra and unquote(barra.source())[-60:]))
    pes.ortoConFecha.setChecked(False)
    pes.fecha.setDate(QDate(2020, 1, 1))
    pes.anadir_fecha(segundo_plano=False)
    comprobar("sin la casilla, la ortofoto no cambia", 'layers=PNOA2008' in unquote(orto.capa_barra().source()))
    pes.ortoConFecha.setChecked(True)
    servicios.pedir = lambda url, **k: (b'', "sin conexión")
    pes.fecha.setDate(QDate(2015, 6, 1))
    dw.messageBar.clearWidgets()
    pes.anadir_fecha(segundo_plano=False)
    comprobar("sin red: la barra usa todos los vuelos (PNOA 2015), lo dice, y la ortofoto no se toca (servicio caído)",
              pes.vuelo_actual() == 'PNOA2015' and 'sin conexión' in pes.ortoZona.text()
              and 'layers=PNOA2008' in unquote(orto.capa_barra().source()) and 'ortofotos históricas del IGN no responde' in mensajes(dw),
              (pes.vuelo_actual(), pes.ortoZona.text(), mensajes(dw)))
    orto.apuntar(True)
    servicios.pedir = lambda url, **k: (TABLA_NERJA, '')
    pes.centro_mapa = lambda: None
    pes.fecha.setDate(QDate(2006, 1, 1))
    pes.anadir_fecha(segundo_plano=False)
    comprobar("sin un centro de mapa en España (p. ej. vacío), también todos los vuelos: PNOA 2006",
              'layers=PNOA2006' in unquote(orto.capa_barra().source()))
    del pes.centro_mapa
    servicios.pedir = pedir_original

    #Validar › «Ver cómo era antes» con la casilla
    pes.fecha.setDate(QDate(2010, 1, 1))
    pes.poner_vuelos([v[0] for v in orto.VUELOS], consultados=False)
    dw.messageBar.clearWidgets()
    pv.ver_antes(segundo_plano=False)
    comprobar("Validar › «Ver cómo era antes» pone el Catastro (si no está en mantenimiento) y la ortofoto de ese año",
              (cf.capa_de(datetime.date(2010, 1, 1)) is not None or 'Catastro no responde' in mensajes(dw))
              and orto.capa_barra() is not None
              and abs(orto.anio(pes.vuelo_actual()) - 2010) <= 3, pes.vuelo_actual())

    #Al abrir el grupo se consulta una vez; al cerrar el panel se cancela
    llamadas = []
    pes.consultar_vuelos = lambda *a, **k: llamadas.append(1)
    pes.vuelos_consultados, pes.tarea_vuelos = False, None
    pes.grupo_fecha_abierto(False)
    pes.vuelos_consultados = True
    pes.grupo_fecha_abierto(False)
    pes.grupo_fecha_abierto(True)
    comprobar("al abrir el grupo se consultan los vuelos de la zona una sola vez", llamadas == [1], llamadas)
    del pes.consultar_vuelos
    comprobar("cerrar el panel cancela también la consulta de vuelos", 'tarea_vuelos' in pd.PestanaDescargar.cancelar_tareas.__code__.co_names
              or 'self.tarea_vuelos' in open(pd.__file__, encoding='utf-8').read().split('def cancelar_tareas')[1][:400])
except Exception:  # noqa: BLE001
    resultados["sin excepciones"] = False
    detalles["excepción"] = traceback.format_exc()[-1500:]
finally:
    servicios.pedir, orto.URL = pedir_original, url_original
    orto.ESTADO.update(ok=None, cuando=0.0, motivo='')
    if casilla_antes is None:
        QgsSettings().remove(CLAVE)
    else:
        QgsSettings().setValue(CLAVE, casilla_antes)

dw.cleanup()
dw.deleteLater()
proyecto.clear()
for _n, _f in _originales.items():
    setattr(QMessageBox, _n, _f)
resultados["ninguna ventana emergente"] = not ventanas

print("=" * 60)
print("QGIS", Qgis.version(), "· Ortofotos históricas del IGN")
for nombre, ok in resultados.items():
    print(("  OK   " if ok else "  FALLO") + "  " + nombre)
for nombre, d in detalles.items():
    print("Detalles", nombre, ":", d)
print("RESULTADO:", "TODO CORRECTO" if all(resultados.values()) else "HAY FALLOS")
print("=" * 60)
