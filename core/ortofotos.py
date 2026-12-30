"""
Ortofotos históricas del Instituto Geográfico Nacional (servicio WMS «Ortofotos históricas de España y PNOA anual»,
CC BY 4.0), para ver cómo era el terreno en otros años junto al «Catastro a una fecha» (petición del 30/12/2026,
maqueta aprobada con la barra deslizante).

- Una sola capa, «Ortofoto histórica», que cambia de vuelo al soltar la barra o con las flechas: no se llena el
  proyecto de capas ni se piden imágenes en cada pequeño movimiento. «Fijar» deja una copia aparte de un vuelo.
- No todos los vuelos cubren toda España (el PNOA de cada año vuela unas comunidades): la capa «infoVuelos» del
  propio servicio dice qué vuelos tienen imagen en un punto, así la barra recorre solo los que hay en la zona
  (comprobado el 30/12/2026 en Nerja: 13 de los 26 vuelos).
- Las capas van en el grupo «Ortofotos históricas», encima del mapa de fondo y debajo de las capas de trabajo.

copyright : (C) 2026 by Francisco Gómez Losada
license   : GNU GPL v2 or later
"""
import datetime
import html
import re
import time
from urllib.parse import urlencode

from qgis.core import QgsProject, QgsRasterLayer

URL = 'https://www.ign.es/wms/pnoa-historico'
SERVICIO = "Ortofotos históricas de España y PNOA anual"
ATRIBUCION = f"{SERVICIO}: © Instituto Geográfico Nacional (CC BY 4.0)"
GRUPO = 'Ortofotos históricas'
PROPIEDAD = 'catastral_gml_tools/ortofoto'          #Capa del servicio (p. ej. PNOA2005) de las capas creadas aquí
PROPIEDAD_BARRA = 'catastral_gml_tools/ortofoto_barra'  #'1' en la capa que mueve la barra; las fijadas no lo llevan
NOMBRE_BARRA = 'Ortofoto histórica'
GRUPO_FONDO = 'Fondo (Catastro e IGN)'               #gui/fondo.py: las ortofotos van justo encima
SRC_WMS = ('EPSG:25828', 'EPSG:25829', 'EPSG:25830', 'EPSG:25831', 'EPSG:4258', 'EPSG:4326', 'EPSG:3857')

#(capa del servicio, título del IGN, año para ordenar y para buscar el más cercano), de más antiguo a más reciente.
#Comprobado en las capacidades del servicio el 30/12/2026 (ortofotos_test lo vuelve a comprobar con internet). Quedan
#fuera los vuelos regionales (PNOA10, Campo de Cartagena) y las ortos provisionales del LIDAR
VUELOS = (
    ('AMS_1956-1957', 'Americano (Serie B, 1956-1957)', 1956),
    ('Interministerial_1973-1986', 'Interministerial (1973-1986)', 1979),
    ('Nacional_1981-1986', 'Nacional (1981-1986)', 1983),
    ('OLISTAT', 'OLISTAT (1997-1998)', 1997),
    ('SIGPAC', 'SIGPAC (1997-2003)', 2000),
) + tuple((f'PNOA{a}', f'PNOA {a}', a) for a in range(2004, 2025))

_POR_CAPA = {v[0]: v for v in VUELOS}
#Nombre de cada vuelo en la tabla de «infoVuelos» → capa del servicio
_INFO = {'americano-serie b': 'AMS_1956-1957', 'interministerial': 'Interministerial_1973-1986',
         'nacional': 'Nacional_1981-1986', 'olistat': 'OLISTAT', 'sigpac': 'SIGPAC'}


def titulo(capa_servicio):
    return _POR_CAPA[capa_servicio][1] if capa_servicio in _POR_CAPA else capa_servicio


def anio(capa_servicio):
    return _POR_CAPA[capa_servicio][2] if capa_servicio in _POR_CAPA else 0


def cercano(fecha, disponibles=None):
    """Capa del vuelo más cercano a una fecha (date o año) entre los disponibles; a igual distancia, el anterior."""
    objetivo = fecha.year if isinstance(fecha, (datetime.date, datetime.datetime)) else int(fecha)
    lista = [v[0] for v in VUELOS if disponibles is None or v[0] in disponibles]
    if not lista:
        return None
    return min(lista, key=lambda c: (abs(anio(c) - objetivo), anio(c) > objetivo))


def uri(capa_servicio, src='EPSG:25830'):
    """URI de la capa WMS (JPEG: es una foto aérea y pesa mucho menos que en PNG)."""
    src = src if src in SRC_WMS else 'EPSG:3857'
    return (f"contextualWMSLegend=0&crs={src}&dpiMode=7&featureCount=10&format=image/jpeg&layers={capa_servicio}"
            f"&styles=&url={URL}")


# ------------------------------------------------------------------ ¿Responde el servicio?
#Crear una capa WMS pide las capacidades en el hilo principal: con el servicio caído, QGIS se quedaba esperando (y en
#la prueba con un servidor inexistente llegó a cerrarse; AU-38). Por eso se comprueba antes, en una tarea, y con el
#servicio caído no se crea ninguna capa. Un fallo se vuelve a probar pasados REINTENTO segundos.
ESTADO = {'ok': None, 'cuando': 0.0, 'motivo': ''}
REINTENTO = 120


def apuntar(ok, motivo=''):
    ESTADO.update(ok=bool(ok), cuando=time.monotonic(), motivo='' if ok else motivo)


def hay_que_comprobar():
    return ESTADO['ok'] is None or (ESTADO['ok'] is False and time.monotonic() - ESTADO['cuando'] > REINTENTO)


def comprobar():
    """(responde, motivo): pide las capacidades del servicio (en una tarea) y lo apunta."""
    from . import servicios
    contenido, error = servicios.pedir(f"{URL}?SERVICE=WMS&REQUEST=GetCapabilities")
    datos = bytes(contenido or b'') if not isinstance(contenido, str) else contenido.encode('utf-8', 'replace')
    ok = not error and b'Capabilities' in datos[:4000]
    motivo = '' if ok else (error or "responde con algo que no es un servicio WMS (puede estar en mantenimiento)")
    apuntar(ok, motivo)
    return ok, motivo


# ------------------------------------------------------------------ Vuelos con imagen en un punto

def url_disponibles(lon, lat):
    """GetFeatureInfo de «infoVuelos» en un punto (ETRS89 geográficas): la tabla de vuelos que tienen imagen allí."""
    d = 0.0005
    return URL + '?' + urlencode({
        'SERVICE': 'WMS', 'VERSION': '1.3.0', 'REQUEST': 'GetFeatureInfo', 'LAYERS': 'infoVuelos',
        'QUERY_LAYERS': 'infoVuelos', 'STYLES': '', 'CRS': 'EPSG:4258', 'FORMAT': 'image/png',
        'BBOX': f'{lat - d:.6f},{lon - d:.6f},{lat + d:.6f},{lon + d:.6f}',  #WMS 1.3.0 en EPSG:4258: latitud primero
        'WIDTH': 101, 'HEIGHT': 101, 'I': 50, 'J': 50, 'INFO_FORMAT': 'text/html', 'FEATURE_COUNT': 100})


def leer_disponibles(texto):
    """Capas de los vuelos que da la tabla HTML de «infoVuelos», en el orden de VUELOS. Lo que no se conoce se ignora."""
    capas = set()
    for nombre in re.findall(r'<tr[^>]*>\s*<td>([^<]+)</td>', texto or '', re.I):
        nombre = html.unescape(nombre).strip()
        pnoa = re.fullmatch(r'PNOA\s*(\d{4})', nombre, re.I)
        capa = f'PNOA{pnoa.group(1)}' if pnoa else _INFO.get(nombre.lower())
        if capa in _POR_CAPA:
            capas.add(capa)
    return [v[0] for v in VUELOS if v[0] in capas]


def disponibles(lon, lat):
    """
    (vuelos con imagen en el punto, error). Se llama en una tarea (servicios.pedir respeta el proxy y la cancelación).
    Si el servicio no responde: ([], motivo); quien llama usa entonces todos los vuelos.
    """
    from . import servicios  #Aquí: las pruebas sin red pueden sustituir servicios.pedir
    contenido, error = servicios.pedir(url_disponibles(lon, lat), avisos=False)  #Responde en HTML
    if error:
        apuntar(False, error)
        return [], error
    texto = bytes(contenido).decode('utf-8', 'replace') if not isinstance(contenido, str) else contenido
    if 'Vuelos' not in texto and '<td>' not in texto:
        return [], "el servicio del IGN no ha devuelto la lista de vuelos"
    apuntar(True)
    return leer_disponibles(texto), ''


# ------------------------------------------------------------------ Capas

def capas(proyecto=None):
    """
    Capas de ortofoto del proyecto que están en la lista de capas. Una que sigue en el proyecto pero ya no en la lista (p. ej.
    al quitar su grupo) se quita también del proyecto: cambiarle el origen cerraba QGIS (prueba del 30/12/2026, 3.40 y 4.2).
    """
    proyecto = proyecto or QgsProject.instance()
    raiz = proyecto.layerTreeRoot()
    nuestras = [(c.id(), c) for c in proyecto.mapLayers().values() if c.customProperty(PROPIEDAD)]
    huerfanas = [i for i, _ in nuestras if raiz.findLayer(i) is None]
    if huerfanas:
        proyecto.removeMapLayers(huerfanas)  #Se borran: luego no se puede usar ni su id
    return [c for i, c in nuestras if i not in huerfanas]


def capa_barra(proyecto=None):
    return next((c for c in capas(proyecto) if c.customProperty(PROPIEDAD_BARRA) == '1'), None)


def fijada(capa_servicio, proyecto=None):
    return next((c for c in capas(proyecto) if c.customProperty(PROPIEDAD) == capa_servicio
                 and c.customProperty(PROPIEDAD_BARRA) != '1'), None)


def _metadatos(capa, capa_servicio):
    metadatos = capa.metadata()
    metadatos.setTitle(capa.name())
    metadatos.setRights([ATRIBUCION])
    metadatos.setAbstract(f"Ortofoto del vuelo {titulo(capa_servicio)} del servicio WMS «{SERVICIO}» del IGN. Solo "
                          "imagen, para comparar con el Catastro.")
    capa.setMetadata(metadatos)


def _grupo(proyecto):
    """El grupo «Ortofotos históricas», creado justo encima del mapa de fondo (o al final si no hay fondo)."""
    raiz = proyecto.layerTreeRoot()
    grupo = raiz.findGroup(GRUPO)
    if grupo is not None:
        return grupo
    hijos = raiz.children()
    fondo = raiz.findGroup(GRUPO_FONDO)
    posicion = hijos.index(fondo) if fondo is not None and fondo in hijos else len(hijos)
    return raiz.insertGroup(posicion, GRUPO)


def _crear(capa_servicio, nombre, proyecto):
    capa = QgsRasterLayer(uri(capa_servicio, proyecto.crs().authid()), nombre, 'wms')
    if not capa.isValid():
        return None
    capa.setCustomProperty(PROPIEDAD, capa_servicio)
    _metadatos(capa, capa_servicio)
    proyecto.addMapLayer(capa, False)
    _grupo(proyecto).insertLayer(0, capa)
    return capa


ERROR_SERVICIO = "El servicio de ortofotos históricas del IGN no responde (sin conexión o en mantenimiento): pruebe más tarde"


def caido():
    """Texto del error si la última comprobación dijo que el servicio no responde, o ''."""
    if ESTADO['ok'] is False:
        return ERROR_SERVICIO + (f" ({ESTADO['motivo']})" if ESTADO['motivo'] else '')
    return ''


def poner(capa_servicio, proyecto=None):
    """
    La capa de la barra muestra ese vuelo: se crea la primera vez y después solo cambia su origen (sin crear capas).
    Devuelve (capa, error).
    """
    proyecto = proyecto or QgsProject.instance()
    if capa_servicio not in _POR_CAPA:
        return None, f"Vuelo desconocido: {capa_servicio}"
    if caido():
        return None, caido()
    nombre = f"{NOMBRE_BARRA} · {titulo(capa_servicio)}"
    capa = capa_barra(proyecto)
    if capa is None:
        capa = _crear(capa_servicio, nombre, proyecto)
        if capa is None:
            return None, ERROR_SERVICIO
        capa.setCustomProperty(PROPIEDAD_BARRA, '1')
        return capa, ''
    if capa.customProperty(PROPIEDAD) != capa_servicio:
        capa.setDataSource(uri(capa_servicio, proyecto.crs().authid()), nombre, 'wms')
        if not capa.isValid():
            return None, ERROR_SERVICIO
        capa.setCustomProperty(PROPIEDAD, capa_servicio)
        _metadatos(capa, capa_servicio)
    elif capa.name() != nombre:
        capa.setName(nombre)
    capa.triggerRepaint()
    return capa, ''


def fijar(capa_servicio, proyecto=None):
    """Copia aparte de un vuelo, que la barra ya no cambia; no se repite. Devuelve (capa, nueva, error)."""
    proyecto = proyecto or QgsProject.instance()
    if capa_servicio not in _POR_CAPA:
        return None, False, f"Vuelo desconocido: {capa_servicio}"
    if caido():
        return None, False, caido()
    ya = fijada(capa_servicio, proyecto)
    if ya is not None:
        return ya, False, ''
    capa = _crear(capa_servicio, titulo(capa_servicio), proyecto)
    if capa is None:
        return None, False, ERROR_SERVICIO
    return capa, True, ''
