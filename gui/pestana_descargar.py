"""
Pestaña «Descargar»: descarga una parcela concreta por su referencia catastral (o eligiéndola en el mapa), con sus
colindantes y sus construcciones, de los servicios públicos de la Dirección General del Catastro (core/servicios.py).
Las capas se añaden en un grupo «Catastro <RC>» con la fuente y la fecha en sus metadatos.

No es una herramienta de descarga masiva: una parcela cada vez.

copyright : (C) 2026 by Francisco Gómez Losada
license   : GNU GPL v2 or later
"""
import contextlib
import html

from qgis.core import (
    Qgis,
    QgsApplication,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsFeedback,
    QgsProject,
    QgsSettings,
    QgsTask,
)
from qgis.gui import QgsCollapsibleGroupBox, QgsMapToolEmitPoint
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QDate, QObject, Qt
from qgis.PyQt.QtWidgets import (
    QCheckBox,
    QDateEdit,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSlider,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..core import catastro_fecha as cf
from ..core import ortofotos as orto
from ..core import gml_lector as gl
from ..core import refcat, servicios
from ..core.incidencias import AVISO, ERROR, INFO
from ..core.info import FUENTE_DGC, FUENTE_NAVARRA, FUENTES_VASCAS, provincia
from . import estilos, fondo

PROPIEDAD_FUENTE = 'catastral_gml_tools/fuente'  #Cita de la fuente guardada en cada capa descargada
PROPIEDAD_TERRITORIO = 'catastral_gml_tools/territorio'  #'Navarra' en las capas de Navarra (el GML de la DGC no sirve)
CLAVE_ORTO_CON_FECHA = 'catastral_gml_tools/ortofoto_con_fecha'  #Casilla «poner también la ortofoto de ese año»
PROPIEDAD_EDITADA = 'catastral_gml_tools/editada'  #La pone el vigía cuando el usuario empieza a editar una capa descargada


class _Vigia(QObject):
    """Marca las capas descargadas que el usuario edita, para no borrarlas al volver a descargar (AU-10)."""

    def editada(self):
        capa = self.sender()
        if capa is not None and not sip.isdeleted(capa):
            capa.setCustomProperty(PROPIEDAD_EDITADA, True)


VIGIA = _Vigia()


def con_cambios(capa):
    """True si la capa se está editando, tiene cambios sin guardar o se ha editado alguna vez."""
    return capa.isEditable() or capa.isModified() or bool(capa.customProperty(PROPIEDAD_EDITADA))


COLORES_NIVEL = {refcat.CORRECTA: '#2b8a3e', refcat.AVISO: '#e67700', refcat.ERROR: '#c92a2a'}


class PestanaDescargar(QWidget):
    def __init__(self, dock, parent=None):
        super().__init__(parent)
        self.dock = dock
        self.tarea = None          #Tarea en curso (referencia guardada para que Python no la borre)
        self.tarea_fondo = None    #Comprobación de los servicios del mapa de fondo (AU-38)
        self.tarea_vuelos = None   #Consulta de los vuelos con ortofoto en la zona (ortofotos históricas)
        self.tarea_orto = None     #Comprobación del servicio de ortofotos antes de crear una capa
        self.orto_siguiente_paso = None
        self.vuelos = [v[0] for v in orto.VUELOS]  #Vuelos que recorre la barra: todos, o los que tienen imagen en la zona
        self.vuelos_consultados = False
        self.orto_pendiente = None  #Fecha cuya ortofoto se pondrá al llegar los vuelos de la zona
        self.herramienta = None    #Herramienta de mapa para elegir la parcela con un clic
        self.anterior = None       #Herramienta de mapa que había antes, para devolverla
        self.capas = {}            #Capas de la última descarga
        self.descarga = None
        self.construir()
        self.rc.textChanged.connect(self.rc_cambiada)
        self.rc.returnPressed.connect(self.descargar)
        self.descargarBoton.clicked.connect(self.descargar)
        self.mapaBoton.toggled.connect(self.elegir_en_mapa)
        self.fondo.toggled.connect(self.mostrar_estado_fondo)
        self.fechaBoton.clicked.connect(self.anadir_fecha)
        self.transparencia.valueChanged.connect(self.transparencia_cambiada)
        self.ortoBarra.valueChanged.connect(self.orto_soltada)
        self.ortoBarra.sliderMoved.connect(self.orto_moviendo)
        self.ortoAntes.clicked.connect(self.orto_anterior)
        self.ortoDespues.clicked.connect(self.orto_siguiente)
        self.ortoFijar.clicked.connect(self.fijar_pulsado)
        self.ortoZona.linkActivated.connect(self.consultar_vuelos)
        self.ortoConFecha.toggled.connect(self.recordar_con_fecha)
        self.grupoFecha.collapsedStateChanged.connect(self.grupo_fecha_abierto)
        self.rc_cambiada(self.rc.text())

    def construir(self):
        principal = QVBoxLayout(self)
        principal.setContentsMargins(0, 0, 0, 0)
        #Los formatos de Navarra y del País Vasco, en la explicación de la casilla (al pasar el ratón): aquí repetían lo mismo
        #y alargaban la pestaña (prueba a mano del 27/10/2026)
        ayuda = QLabel("Escriba la referencia catastral y pulse <b>Descargar</b>, o pulse <b>Elegir en el mapa</b> y haga "
                       "clic sobre la parcela.", self)
        ayuda.setWordWrap(True)
        principal.addWidget(ayuda)

        fila = QHBoxLayout()
        self.rc = QLineEdit(self)
        self.rc.setPlaceholderText("p. ej. 9872023VH5797S o, en Navarra, 201-7-184")
        self.rc.setClearButtonEnabled(True)
        self.rc.setToolTip("Referencia de la parcela (14 caracteres), urbana o rústica, o de un inmueble (18 o 20: se\n"
                           "descarga su parcela). En Navarra: municipio, polígono y parcela (201-7-184) o sus 9 dígitos.\n"
                           "En el País Vasco: el identificador de su diputación (Bizkaia 48.020.1619.01003, Gipuzkoa\n"
                           "069-8296630-28223, o con el namespace: ES.AFA.CP.59600921); más fácil con «Elegir en el mapa»")
        fila.addWidget(self.rc, 1)
        self.descargarBoton = QPushButton(QgsApplication.getThemeIcon('/mActionAddWfsLayer.svg'), "Descargar", self)
        self.descargarBoton.setDefault(True)
        fila.addWidget(self.descargarBoton)
        principal.addLayout(fila)

        self.comprobacion = QLabel(self)
        self.comprobacion.setWordWrap(True)
        principal.addWidget(self.comprobacion)

        opciones = QHBoxLayout()
        self.colindantes = QCheckBox("Colindantes", self)
        self.colindantes.setChecked(True)
        self.colindantes.setToolTip("Descargar también las parcelas colindantes")
        self.construcciones = QCheckBox("Construcciones", self)
        self.construcciones.setChecked(True)
        self.construcciones.setToolTip("Edificios y otras construcciones (piscinas, etc.) de la parcela")
        self.fondo = QCheckBox("Mapa de fondo", self)
        self.fondo.setChecked(True)
        self.fondo.setToolTip("Si aún no está, añade al final de la lista de capas la cartografía catastral y la ortofoto "
                              "PNOA\n(servicios WMS públicos de la DGC, del Gobierno de Navarra y del IGN)")
        for casilla in (self.colindantes, self.construcciones, self.fondo):
            opciones.addWidget(casilla)
        opciones.addStretch(1)
        principal.addLayout(opciones)
        #Qué capa del fondo falta y por qué (siempre a la vista: si no, quien empieza buscaría la capa a mano)
        self.estadoFondo = QLabel(self)
        self.estadoFondo.setWordWrap(True)
        self.estadoFondo.setTextFormat(Qt.TextFormat.RichText)
        self.estadoFondo.linkActivated.connect(self.reintentar_fondo)
        self.estadoFondo.hide()
        principal.addWidget(self.estadoFondo)

        fila_mapa = QHBoxLayout()
        self.mapaBoton = QToolButton(self)
        self.mapaBoton.setIcon(QgsApplication.getThemeIcon('/mActionIdentify.svg'))
        self.mapaBoton.setText("Elegir en el mapa")
        self.mapaBoton.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.mapaBoton.setCheckable(True)
        self.mapaBoton.setToolTip("Haga clic en el mapa sobre una parcela: se busca su referencia y se descarga.\n"
                                  "Si el proyecto está vacío, se añade el mapa de fondo y se muestra España")
        fila_mapa.addWidget(self.mapaBoton)
        fila_mapa.addStretch(1)
        principal.addLayout(fila_mapa)

        self.resumen = QLabel(self)
        self.resumen.setWordWrap(True)
        principal.addWidget(self.resumen)

        #Catastro a una fecha (WMS con TIME; petición del 19/11/2026, maqueta F aprobada sin «Comparar con hoy»)
        self.grupoFecha = QgsCollapsibleGroupBox(cf.GRUPO, self)
        caja = QVBoxLayout(self.grupoFecha)
        explicacion = QLabel("<small>El parcelario del Catastro tal como estaba en una fecha (desde 2002). Es una imagen del "
                             "servicio WMS del Catastro: solo para ver, no se descarga en vector.</small>", self.grupoFecha)
        explicacion.setWordWrap(True)
        caja.addWidget(explicacion)
        fila_fecha = QHBoxLayout()
        fila_fecha.addWidget(QLabel("Fecha", self.grupoFecha))
        self.fecha = QDateEdit(self.grupoFecha)
        self.fecha.setCalendarPopup(True)
        self.fecha.setDisplayFormat('dd/MM/yyyy')
        self.fecha.setMinimumDate(QDate(cf.PRIMERA.year, cf.PRIMERA.month, cf.PRIMERA.day))
        self.fecha.setMaximumDate(QDate.currentDate())
        self.fecha.setDate(QDate(cf.ATAJOS[0], 1, 1))
        self.fecha.setToolTip("Fecha del parcelario que se quiere ver (desde el 01/01/2002 hasta hoy)")
        fila_fecha.addWidget(self.fecha)
        fila_fecha.addStretch(1)
        caja.addLayout(fila_fecha)
        fila_fecha = QHBoxLayout()  #Los años, en su fila: con la fecha no cabía en un panel estrecho (panel_casos_test)
        self.atajos = []
        for anio in cf.ATAJOS:
            atajo = QToolButton(self.grupoFecha)
            atajo.setText(str(anio))
            atajo.setToolTip(f"01/01/{anio}")
            atajo.clicked.connect(lambda _=False, a=anio: self.fecha.setDate(QDate(a, 1, 1)))
            fila_fecha.addWidget(atajo)
            self.atajos.append(atajo)
        fila_fecha.addStretch(1)
        caja.addLayout(fila_fecha)
        fila_anadir = QHBoxLayout()
        self.fechaBoton = QPushButton(QgsApplication.getThemeIcon('/mActionAddWmsLayer.svg'), "Añadir capa", self.grupoFecha)
        self.fechaBoton.setToolTip("Añade el Catastro de esa fecha arriba de la lista de capas, en el grupo «Catastro a una "
                                   "fecha».\nLa fecha sale en rojo en el propio mapa. Una fecha que ya está no se repite")
        fila_anadir.addWidget(self.fechaBoton)
        fila_anadir.addStretch(1)
        caja.addLayout(fila_anadir)
        fila_transparencia = QHBoxLayout()
        fila_transparencia.addWidget(QLabel("Transparencia", self.grupoFecha))
        self.transparencia = QSlider(Qt.Orientation.Horizontal, self.grupoFecha)
        self.transparencia.setRange(0, 90)
        self.transparencia.setValue(30)
        self.transparencia.setToolTip("Transparencia de las capas de fechas, para ver debajo el Catastro actual o la ortofoto")
        fila_transparencia.addWidget(self.transparencia, 1)
        self.transparenciaTexto = QLabel("30 %", self.grupoFecha)
        fila_transparencia.addWidget(self.transparenciaTexto)
        caja.addLayout(fila_transparencia)
        #Ortofotos históricas del IGN (petición del 30/12/2026, maqueta aprobada con barra deslizante y flechas)
        self.ortoTitulo = QLabel(f"<b>{orto.GRUPO}</b> <small>(IGN)</small>", self.grupoFecha)
        caja.addWidget(self.ortoTitulo)
        fila_barra = QHBoxLayout()
        self.ortoAntes = QToolButton(self.grupoFecha)
        self.ortoAntes.setArrowType(Qt.ArrowType.LeftArrow)
        self.ortoAntes.setToolTip("Vuelo anterior")
        fila_barra.addWidget(self.ortoAntes)
        self.ortoBarra = QSlider(Qt.Orientation.Horizontal, self.grupoFecha)
        self.ortoBarra.setTracking(False)  #La capa cambia al soltar la barra: no se pide una imagen en cada movimiento
        self.ortoBarra.setPageStep(1)
        self.ortoBarra.setToolTip("Arrastre para recorrer los vuelos del IGN: la capa «Ortofoto histórica» cambia al soltar")
        fila_barra.addWidget(self.ortoBarra, 1)
        self.ortoDespues = QToolButton(self.grupoFecha)
        self.ortoDespues.setArrowType(Qt.ArrowType.RightArrow)
        self.ortoDespues.setToolTip("Vuelo siguiente")
        fila_barra.addWidget(self.ortoDespues)
        caja.addLayout(fila_barra)
        self.ortoActual = QLabel(self.grupoFecha)
        self.ortoActual.setWordWrap(True)
        caja.addWidget(self.ortoActual)
        self.ortoZona = QLabel(self.grupoFecha)
        self.ortoZona.setWordWrap(True)
        caja.addWidget(self.ortoZona)
        fila_fijar = QHBoxLayout()
        self.ortoFijar = QPushButton(QgsApplication.getThemeIcon('/mActionAddWmsLayer.svg'), "Fijar esta ortofoto",
                                     self.grupoFecha)
        self.ortoFijar.setToolTip("Deja este vuelo como capa aparte, que la barra ya no cambia, para compararlo con otro")
        fila_fijar.addWidget(self.ortoFijar)
        fila_fijar.addStretch(1)
        caja.addLayout(fila_fijar)
        self.ortoConFecha = QCheckBox("Al añadir el Catastro de una fecha, poner también la ortofoto de ese año",
                                      self.grupoFecha)
        self.ortoConFecha.setChecked(QgsSettings().value(CLAVE_ORTO_CON_FECHA, True, type=bool))
        caja.addWidget(self.ortoConFecha)
        nota_orto = QLabel(f"<small>Cada vuelo cubre solo una parte de España: la barra recorre los que tienen imagen en el "
                           f"centro del mapa. {orto.ATRIBUCION}.</small>", self.grupoFecha)
        nota_orto.setToolTip("Vuelos del IGN: PNOA anual 2004–2024, SIGPAC 1997–2003, OLISTAT 1997–1998, Nacional "
                             "1981–1986, Interministerial 1973–1986 y Americano (Serie B) 1956–1957")
        nota_orto.setWordWrap(True)
        caja.addWidget(nota_orto)
        self.poner_vuelos(self.vuelos, orto.cercano(self.fecha.date().toPyDate()), consultados=False)
        #Plegado al empezar: abierto, la pestaña no cabía en una pantalla baja (panel_casos_test, 3.40)
        self.grupoFecha.setCollapsed(True)
        principal.addWidget(self.grupoFecha)
        nota = QLabel(f"<small>Datos públicos de la {FUENTE_DGC}, sin titulares ni valores, en el huso UTM de la parcela. "
                      "En Navarra y el País Vasco, de sus catastros forales y solo para ver: el GML de la DGC no sirve "
                      "allí.</small>", self)
        nota.setWordWrap(True)
        principal.addWidget(nota)
        principal.addStretch(1)

    # ------------------------------------------------------------------ Catastro a una fecha

    def transparencia_cambiada(self, valor):
        self.transparenciaTexto.setText(f"{valor} %")
        cf.fijar_transparencia(valor)

    def anadir_fecha(self, *args, extension=None, segundo_plano=True):
        """
        Añade el Catastro de la fecha elegida. extension (QgsRectangle en el SRC del lienzo): acerca el mapa a ella (lo
        usa «Ver cómo era antes» de Validar). En un proyecto vacío, antes el mapa de fondo (como «Elegir en el mapa»).
        """
        iface = getattr(self.dock, 'iface', None)
        proyecto = QgsProject.instance()
        if not proyecto.mapLayers():
            fondo.asegurar(iface)
        fecha = self.fecha.date().toPyDate()
        capa, nueva, error = cf.anadir(fecha, proyecto, self.transparencia.value())
        if capa is None:
            self.dock.warn(error)
            if self.ortoConFecha.isChecked():  #La ortofoto no depende del Catastro (en mantenimiento el 30/12/2026)
                self.ortofoto_de_fecha(fecha, segundo_plano=segundo_plano)
            return None
        nodo = proyecto.layerTreeRoot().findLayer(capa.id())
        if nodo is not None:
            nodo.setItemVisibilityChecked(True)
            if nodo.parent() is not None:
                nodo.parent().setItemVisibilityChecked(True)
        if iface is not None and hasattr(iface, 'mapCanvas'):
            lienzo = iface.mapCanvas()
            if extension is not None and not extension.isEmpty():
                lienzo.setExtent(extension)
            lienzo.refresh()
        self.dock.notify(f"{cf.nombre_capa(fecha)}{'' if nueva else ' (ya estaba)'}: la fecha sale en rojo arriba en el "
                         "mapa. Es una imagen del Catastro de entonces, solo para ver", Qgis.MessageLevel.Info, 8)
        if self.ortoConFecha.isChecked():
            self.ortofoto_de_fecha(fecha, segundo_plano=segundo_plano)
        return capa

    # ------------------------------------------------------------------ Ortofotos históricas

    def poner_vuelos(self, vuelos, elegido=None, consultados=True, error=''):
        """La barra recorre esos vuelos y queda en el elegido (o en el más cercano al que tenía); no pide imágenes."""
        actual = self.vuelo_actual()
        self.vuelos = list(vuelos) or [v[0] for v in orto.VUELOS]
        self.vuelos_consultados = consultados and bool(vuelos)
        elegido = elegido if elegido in self.vuelos else orto.cercano(orto.anio(elegido) or orto.anio(actual) or 2005,
                                                                       self.vuelos)
        self.ortoBarra.blockSignals(True)
        self.ortoBarra.setRange(0, len(self.vuelos) - 1)
        self.ortoBarra.setValue(self.vuelos.index(elegido))
        self.ortoBarra.blockSignals(False)
        if self.vuelos_consultados:
            zona = f"{len(self.vuelos)} vuelos con imagen en el centro del mapa"
        elif error:
            zona = f"Todos los vuelos: no se ha podido consultar cuáles tienen imagen aquí ({html.escape(error)})"
        else:
            zona = "Todos los vuelos (algunos pueden salir vacíos en esta zona)"
        self.ortoZona.setText(f"<small>{zona} · <a href='zona'>Vuelos de esta zona</a></small>")
        self.mostrar_vuelo(self.ortoBarra.value())

    def vuelo_actual(self):
        i = self.ortoBarra.value()
        return self.vuelos[i] if 0 <= i < len(self.vuelos) else None

    def mostrar_vuelo(self, indice):
        vuelo = self.vuelos[indice] if 0 <= indice < len(self.vuelos) else None
        self.ortoActual.setText(f"<b>{html.escape(orto.titulo(vuelo))}</b> · la capa «{orto.NOMBRE_BARRA}» cambia al "
                                "soltar la barra" if vuelo else '')
        self.ortoAntes.setEnabled(indice > 0)
        self.ortoDespues.setEnabled(indice < len(self.vuelos) - 1)

    def orto_moviendo(self, indice):
        """Mientras se arrastra: solo el nombre del vuelo (la imagen se pide al soltar)."""
        self.mostrar_vuelo(indice)

    def orto_soltada(self, indice):
        self.mostrar_vuelo(indice)
        self.poner_ortofoto()

    def fijar_pulsado(self, *args):
        self.fijar_ortofoto()

    def orto_anterior(self, *args):
        self.ortoBarra.setValue(self.ortoBarra.value() - 1)

    def orto_siguiente(self, *args):
        self.ortoBarra.setValue(self.ortoBarra.value() + 1)

    def servicio_orto(self, siguiente, segundo_plano=True):
        """
        Antes de crear una capa del IGN se comprueba en segundo plano que responde (con el servicio caído, crear la capa
        dejaba QGIS esperando). Luego se llama a siguiente (método de esta pestaña). Devuelve True si ya se puede seguir.
        """
        if not orto.hay_que_comprobar():
            return True
        if not segundo_plano:
            orto.comprobar()
            return True
        if self.tarea_orto is None:
            self.tarea_orto = TareaCatastro("Catastral GML Tools: comprobando el servicio de ortofotos del IGN",
                                            orto.comprobar, (), {}, self, 'orto_comprobado')
            self.orto_siguiente_paso = siguiente
            QgsApplication.taskManager().addTask(self.tarea_orto)
        return False

    def orto_comprobado(self, resultado):
        if sip.isdeleted(self) or self.tarea_orto is None:  #Ya atendida (o cancelada al cerrar el panel)
            return None
        self.tarea_orto = None
        if resultado is None:  #La tarea falló o se canceló: se apunta como caído para no crear la capa
            orto.apuntar(False, self.motivo("sin respuesta"))
        siguiente, self.orto_siguiente_paso = self.orto_siguiente_paso, None
        return getattr(self, siguiente)(segundo_plano=False) if siguiente else None

    def poner_ortofoto(self, segundo_plano=True):
        """La capa «Ortofoto histórica» con el vuelo de la barra (en un proyecto vacío, antes el mapa de fondo)."""
        vuelo = self.vuelo_actual()
        if vuelo is None or not self.servicio_orto('poner_ortofoto', segundo_plano):
            return None
        iface = getattr(self.dock, 'iface', None)
        proyecto = QgsProject.instance()
        if not proyecto.mapLayers():
            fondo.asegurar(iface)
        capa, error = orto.poner(vuelo, proyecto)
        if capa is None:
            self.dock.warn(error)
            return None
        self.hacer_visible(capa)
        return capa

    def fijar_ortofoto(self, *args, segundo_plano=True):
        vuelo = self.vuelo_actual()
        if vuelo is None or not self.servicio_orto('fijar_ortofoto', segundo_plano):
            return None
        capa, nueva, error = orto.fijar(vuelo, QgsProject.instance())
        if capa is None:
            self.dock.warn(error)
            return None
        self.hacer_visible(capa)
        self.dock.notify(f"{orto.titulo(vuelo)}{' fijada' if nueva else ' ya estaba fijada'} en el grupo «{orto.GRUPO}»: "
                         "la barra ya no la cambia", Qgis.MessageLevel.Info, 6)
        return capa

    def hacer_visible(self, capa):
        nodo = QgsProject.instance().layerTreeRoot().findLayer(capa.id())
        if nodo is not None:
            nodo.setItemVisibilityChecked(True)
            if nodo.parent() is not None:
                nodo.parent().setItemVisibilityChecked(True)
        iface = getattr(self.dock, 'iface', None)
        if iface is not None and hasattr(iface, 'mapCanvas'):
            iface.mapCanvas().refresh()

    def recordar_con_fecha(self, marcada):
        QgsSettings().setValue(CLAVE_ORTO_CON_FECHA, bool(marcada))

    def grupo_fecha_abierto(self, plegado):
        """Al abrir el grupo por primera vez, se consultan los vuelos con imagen en el centro del mapa."""
        if not plegado and not self.vuelos_consultados and self.tarea_vuelos is None:
            self.consultar_vuelos()

    def centro_mapa(self):
        """(lon, lat) en ETRS89 del centro del mapa, o None si no hay mapa o está fuera de España."""
        iface = getattr(self.dock, 'iface', None)
        if iface is None or not hasattr(iface, 'mapCanvas') or not QgsProject.instance().mapLayers():
            return None
        lienzo = iface.mapCanvas()
        try:
            transformacion = QgsCoordinateTransform(lienzo.mapSettings().destinationCrs(),
                                                    QgsCoordinateReferenceSystem('EPSG:4258'), QgsProject.instance())
            punto = transformacion.transform(lienzo.center())
        except Exception:  # noqa: BLE001 (QgsCsException: el centro no tiene sentido en geográficas)
            return None
        if not (-18.5 <= punto.x() <= 4.6 and 27.5 <= punto.y() <= 44.0):  #España, con Canarias
            return None
        return punto.x(), punto.y()

    def consultar_vuelos(self, *args, segundo_plano=True):
        """Pregunta al IGN qué vuelos tienen imagen en el centro del mapa (en segundo plano)."""
        centro = self.centro_mapa()
        if centro is None:
            self.poner_vuelos([], consultados=False)
            return self.aplicar_pendiente(segundo_plano)
        if not segundo_plano:
            return self.vuelos_recibidos(orto.disponibles(*centro), segundo_plano=False)
        if self.tarea_vuelos is not None:
            return None  #Ya hay una en curso: al terminar aplica también la fecha pendiente
        self.ortoZona.setText("<small>Consultando los vuelos con imagen en esta zona…</small>")
        self.tarea_vuelos = TareaCatastro("Catastral GML Tools: vuelos de ortofoto de la zona", orto.disponibles, centro,
                                          {}, self, 'vuelos_recibidos')
        QgsApplication.taskManager().addTask(self.tarea_vuelos)
        return None

    def vuelos_recibidos(self, resultado, segundo_plano=True):
        if sip.isdeleted(self):
            return None
        self.tarea_vuelos = None
        vuelos, error = resultado if resultado else ([], self.motivo("sin respuesta"))
        self.poner_vuelos(vuelos, consultados=bool(vuelos), error=error)
        return self.aplicar_pendiente(segundo_plano)

    def ortofoto_de_fecha(self, fecha, segundo_plano=True):
        """Con la casilla marcada: la ortofoto del año más cercano a esa fecha, de los que hay en la zona."""
        self.orto_pendiente = fecha
        return self.consultar_vuelos(segundo_plano=segundo_plano)  #Siempre: el mapa puede estar ya en otra zona

    def aplicar_pendiente(self, segundo_plano=True):
        fecha, self.orto_pendiente = self.orto_pendiente, None
        if fecha is None:
            return None
        vuelo = orto.cercano(fecha, self.vuelos)
        if vuelo is None:
            return None
        self.ortoBarra.blockSignals(True)
        self.ortoBarra.setValue(self.vuelos.index(vuelo))
        self.ortoBarra.blockSignals(False)
        self.mostrar_vuelo(self.ortoBarra.value())
        return self.poner_ortofoto(segundo_plano=segundo_plano)

    # ------------------------------------------------------------------ Referencia

    @staticmethod
    def explicar(r):
        """Texto para el usuario sobre una referencia comprobada (refcat.ResultadoRC): qué es y qué se va a descargar."""
        if not r.valida or r.foral or not r.tipo:
            return r.mensaje
        if r.tipo == 'rústica':
            p = r.parcela
            nombre = provincia(r.provincia)
            texto = (f"Parcela rústica de {nombre or 'provincia ' + r.provincia} · municipio {p[2:5]}, polígono "
                     f"{int(p[6:9])}, parcela {int(p[9:14])}")
        else:
            texto = "Parcela urbana"
        if len(r.rc) > 14:
            texto += f" · inmueble {r.rc[14:18]}: se descarga su parcela {r.parcela}"
            if len(r.rc) == 18:
                texto += f" (caracteres de control: {refcat.caracteres_control(r.rc)})"
        return texto + ". Pulse Descargar."

    def rc_cambiada(self, texto):
        """Comprueba la referencia mientras se escribe y solo deja descargar si es válida y no foral."""
        if not texto.strip():
            self.comprobacion.setText("<small><i>Referencia de 14 caracteres (urbana o rústica), o de 18 o 20 de un "
                                      "inmueble.</i></small>")
            self.descargarBoton.setEnabled(False)
            return
        r = refcat.comprobar(texto)
        navarra = refcat.navarra(texto) if not r.valida else ''
        vasca = servicios.vasco(texto)  #Antes que la referencia: «48.020.1619.01003» parece una rústica de la DGC
        if vasca:
            self.comprobacion.setText(f"<small><span style='color:{COLORES_NIVEL[refcat.CORRECTA]}'>✔ Parcela {vasca[1]} de "
                                      f"{vasca[0]}. Se descarga del catastro de la Diputación Foral, solo para ver (el GML "
                                      "de la DGC no sirve allí). Pulse Descargar.</span></small>")
            self.descargarBoton.setEnabled(self.tarea is None)
            return
        if navarra:
            municipio, poligono, numero = refcat.navarra_partes(navarra)
            self.comprobacion.setText(f"<small><span style='color:{COLORES_NIVEL[refcat.CORRECTA]}'>✔ Parcela de Navarra: "
                                      f"municipio {municipio:03d}, polígono {poligono}, parcela {numero}. Se descarga del "
                                      "Registro de la Riqueza Territorial (Gobierno de Navarra). Pulse Descargar.</span></small>")
            self.descargarBoton.setEnabled(self.tarea is None)
            return
        nivel = refcat.ERROR if r.foral else r.nivel
        simbolo = {refcat.CORRECTA: '✔', refcat.AVISO: '⚠', refcat.ERROR: '✖'}[nivel]
        self.comprobacion.setText(f"<small><span style='color:{COLORES_NIVEL[nivel]}'>{simbolo} {self.explicar(r)}"
                                  "</span></small>")
        self.descargarBoton.setEnabled(r.valida and not r.foral and self.tarea is None)

    # ------------------------------------------------------------------ Descarga

    def descargar(self, *args, segundo_plano=True):
        """Descarga la parcela escrita (en segundo plano: QGIS no se queda esperando al servicio)."""
        if self.tarea is not None or not self.descargarBoton.isEnabled():
            return None
        self.dock.messageBar.clearWidgets()
        rc = self.rc.text()
        opciones = {'colindantes': self.colindantes.isChecked(), 'construcciones': self.construcciones.isChecked()}
        vasca = servicios.vasco(rc)
        self.resumen.setText(f"<i>Descargando {vasca[1] if vasca else refcat.comprobar(rc).parcela or refcat.navarra(rc)}"
                             "…</i>")
        if not segundo_plano:
            return self.descargada(servicios.descargar(rc, **opciones), segundo_plano=False)
        self.descargarBoton.setEnabled(False)
        self.tarea = TareaCatastro("Catastral GML Tools: descargando la parcela", servicios.descargar, (rc,), opciones,
                                   self, 'descargada')
        QgsApplication.taskManager().addTask(self.tarea)
        return None

    def poner_fondo(self, segundo_plano=True, aviso=False):
        """
        Añade el mapa de fondo si la casilla está marcada. Los servicios aún no comprobados se prueban antes en segundo
        plano (TareaFondo): si alguno está caído, QGIS no se bloquea (AU-38). Devuelve las capas añadidas ya.
        """
        if not self.fondo.isChecked():
            self.mostrar_estado_fondo()
            return []
        if not segundo_plano or not fondo.pendientes():
            nuevas = fondo.asegurar(self.dock.iface)
            self.avisar_src()
            self.mostrar_estado_fondo()
            return nuevas
        if self.tarea_fondo is None:
            self.tarea_fondo = TareaFondo(self, aviso)
            QgsApplication.taskManager().addTask(self.tarea_fondo)
        return []

    def avisar_src(self):
        """Si el fondo ha puesto el proyecto vacío en EPSG:25830, se dice (antes no se avisaba)."""
        if fondo.SRC_CAMBIADO:
            antes, nuevo = fondo.SRC_CAMBIADO
            self.dock.notify(f"El proyecto estaba vacío y en {antes}: se ha puesto en {nuevo}, el habitual del Catastro "
                             "(puede cambiarlo; cada parcela se descarga en el huso que le corresponde)",
                             Qgis.MessageLevel.Info, 10)

    def fondo_comprobado(self, aviso=False):
        """Fin de la comprobación de los servicios del fondo: se añaden los que responden."""
        self.tarea_fondo = None
        if not self.fondo.isChecked():
            return
        vacio = not QgsProject.instance().mapLayers()
        nuevas = fondo.asegurar(self.dock.iface)
        self.avisar_src()
        #Lo que falta y por qué se dice solo en la línea fija bajo las casillas (también en la barra de avisos, el mismo
        #texto salía dos veces y se repetía en cada descarga: prueba a mano del 14/10). La casilla sigue marcada: en la
        #próxima descarga se vuelve a probar y la capa se añade cuando responda
        faltan = self.mostrar_estado_fondo()
        if not faltan and aviso and nuevas and vacio:
            self.dock.notify("Acérquese a la zona (rueda del ratón) y haga clic sobre la parcela que quiere descargar",
                             Qgis.MessageLevel.Info, 10)

    def texto_fondo(self, faltan, enlace=True):
        varias = len(faltan) > 1
        partes = "; ".join(f"«{n}», que {m}" for n, m in faltan)
        s, n = ('s', 'n') if varias else ('', '')
        texto = (f"Mapa de fondo: no se ha añadido {partes}. Se añadirá{n} sola{s} cuando vuelva{n} a responder (se "
                 f"prueba otra vez en cada descarga): no hace falta buscarla{s} ni añadirla{s} a mano.")
        return texto + (" <a href='reintentar'>Reintentar ahora</a>" if enlace else '')

    def mostrar_estado_fondo(self):
        """Línea fija bajo las casillas con las capas del fondo que faltan y por qué. Devuelve [(nombre, motivo)]."""
        presentes = {c.name() for c in fondo.capas_fondo()}
        faltan = [(n, m) for n, m in fondo.caidos() if n not in presentes] if self.fondo.isChecked() else []
        if faltan:
            texto = html.escape(self.texto_fondo(faltan, enlace=False))
            self.estadoFondo.setText(f"<small><span style='color:#e67700'>⚠</span> {texto} "
                                     "<a href='reintentar'>Reintentar ahora</a></small>")
        self.estadoFondo.setVisible(bool(faltan))
        return faltan

    def reintentar_fondo(self, *args):
        """Enlace «Reintentar ahora»: vuelve a probar los servicios del fondo que no respondían."""
        fondo.olvidar_caidos()
        self.estadoFondo.setText("<small>Comprobando el mapa de fondo…</small>")
        self.poner_fondo(aviso=False)

    def motivo(self, texto):
        """Texto del fallo con el motivo que dejó la tarea (excepción o cancelación), si lo hay."""
        error, self.error_tarea = getattr(self, 'error_tarea', ''), ''
        return f"{texto}: {error}" if error else texto

    def cancelar_tareas(self):
        """Al cerrar o recargar el plugin: las consultas en curso se cortan."""
        for tarea in (self.tarea, self.tarea_fondo, self.tarea_vuelos, self.tarea_orto):
            if tarea is not None and not sip.isdeleted(tarea):
                with contextlib.suppress(RuntimeError):
                    tarea.cancel()

    def descargada(self, descarga, segundo_plano=True):
        """Llega de la tarea (en el hilo principal): añade las capas o explica por qué no se ha podido."""
        if sip.isdeleted(self):
            return None
        self.tarea = None
        self.rc_cambiada(self.rc.text())
        self.descarga = descarga
        if descarga is None or not descarga.correcta:
            errores = [i.mensaje for i in (descarga.incidencias if descarga else []) if i.nivel == ERROR]
            self.resumen.setText("<span style='color:#c92a2a'>✖ No se ha descargado la parcela</span>")
            self.dock.warn("\n".join(errores) or self.motivo("No se ha podido descargar la parcela"))
            return None
        self.poner_fondo(segundo_plano)  #Antes que la parcela: si el proyecto está vacío, fija su SRC
        self.capas = cargar_descarga(descarga, self.dock.iface)
        if self.dock.iface is not None and hasattr(self.dock.iface, 'setActiveLayer'):
            self.dock.iface.setActiveLayer(self.capas['parcela'])
        foral = bool(descarga.territorio)
        if not foral:  #El GML de la Sede de la DGC no sirve en Navarra ni en el País Vasco: no se pasa a Parcela
            self.dock.parcela_descargada(self.capas['parcela'])  #La pestaña Parcela pasa a trabajar con ella
            self.dock.construcciones_descargadas(descarga.rc, self.capas.get('construcciones'))  #Y la pestaña Edificio
        info = [i.mensaje for i in descarga.incidencias if i.codigo == 'DESCARGA']
        avisos = [i.mensaje for i in descarga.incidencias if i.nivel == AVISO]
        notas = [i.mensaje for i in descarga.incidencias if i.nivel == INFO and i.codigo != 'DESCARGA']
        self.resumen.setText(f"<span style='color:#2b8a3e'>✔ {info[0] if info else descarga.rc}</span><br>"
                             + ''.join(f"<small>ℹ {n}</small><br>" for n in notas)
                             + f"<small>{descarga.atribucion()}</small>")
        if foral:
            self.dock.success(f"Descargada la parcela {descarga.rc} de {descarga.territorio}", [("Acercar", self.acercar)],
                              detalles=avisos)
        else:
            self.dock.success(f"Descargada la parcela {descarga.rc}",
                              [("Acercar", self.acercar), ("Ir a Parcela", self.ir_a_parcela),
                               ("Ir a Edificio", self.ir_a_edificio)], detalles=avisos)
        self.acercar()
        return self.capas

    def ir_a_parcela(self, *args):
        self.dock.tabWidget.setCurrentWidget(self.dock.tabParcela)

    def ir_a_edificio(self, *args):
        self.dock.tabWidget.setCurrentWidget(self.dock.tabEdificio)

    def acercar(self, *args):
        capa = self.capas.get('parcela')
        if capa is not None and not sip.isdeleted(capa):
            acercar_a(capa, self.dock.iface)

    # ------------------------------------------------------------------ Elegir en el mapa

    def lienzo(self):
        iface = self.dock.iface
        return iface.mapCanvas() if iface is not None and hasattr(iface, 'mapCanvas') else None

    def elegir_en_mapa(self, activar):
        """Activa una herramienta de mapa: al hacer clic se consulta qué parcela hay ahí y se descarga."""
        lienzo = self.lienzo()
        if lienzo is None:
            return
        if activar:
            if self.herramienta is None:
                self.herramienta = QgsMapToolEmitPoint(lienzo)
                self.herramienta.canvasClicked.connect(self.punto_elegido)
                self.herramienta.deactivated.connect(self.herramienta_desactivada)
            if lienzo.mapTool() is not self.herramienta:
                self.anterior = lienzo.mapTool()
            nuevo_fondo = self.poner_fondo(aviso=True)
            lienzo.setMapTool(self.herramienta)
            self.dock.notify("Acérquese a la zona (rueda del ratón) y haga clic sobre la parcela que quiere descargar"
                             if nuevo_fondo else "Haga clic en el mapa sobre la parcela que quiere descargar",
                             Qgis.MessageLevel.Info, 10)
        else:
            self.soltar_herramienta()

    def soltar_herramienta(self):
        """Devuelve al mapa la herramienta que había antes."""
        lienzo = self.lienzo()
        if lienzo is None or self.herramienta is None or sip.isdeleted(self.herramienta):
            return
        if lienzo.mapTool() is self.herramienta:
            if self.anterior is not None and not sip.isdeleted(self.anterior):
                lienzo.setMapTool(self.anterior)
            else:
                lienzo.unsetMapTool(self.herramienta)
        self.anterior = None

    def herramienta_desactivada(self):
        """Otra herramienta ha sustituido a la nuestra: se desmarca el botón sin volver a tocar el mapa."""
        if sip.isdeleted(self):
            return
        self.mapaBoton.blockSignals(True)
        self.mapaBoton.setChecked(False)
        self.mapaBoton.blockSignals(False)

    def punto_elegido(self, punto, boton=None, segundo_plano=True):
        """Clic en el mapa: se pasa el punto a ETRS89 y se pregunta al Catastro qué parcela hay."""
        lienzo = self.lienzo()
        origen = lienzo.mapSettings().destinationCrs() if lienzo is not None else QgsCoordinateReferenceSystem('EPSG:4326')
        destino = QgsCoordinateReferenceSystem(f'EPSG:{servicios.EPSG_PUNTO}')
        if origen != destino:
            punto = QgsCoordinateTransform(origen, destino, QgsProject.instance()).transform(punto)
        self.soltar_herramienta()
        self.herramienta_desactivada()
        if self.tarea is not None:
            return None
        self.resumen.setText("<i>Consultando la parcela del punto…</i>")
        if not segundo_plano:
            return self.rc_encontrada(servicios.rc_en_punto(punto.x(), punto.y()), segundo_plano=False)
        self.tarea = TareaCatastro("Catastral GML Tools: consultando la parcela del punto", servicios.rc_en_punto,
                                   (punto.x(), punto.y()), {}, self, 'rc_encontrada')
        QgsApplication.taskManager().addTask(self.tarea)
        return None

    def rc_encontrada(self, resultado, segundo_plano=True):
        """Llega la referencia del punto: se escribe en la casilla y se descarga la parcela."""
        if sip.isdeleted(self):
            return None
        self.tarea = None
        if resultado is None or not resultado.rc or any(i.nivel == ERROR for i in resultado.incidencias):
            self.resumen.clear()
            self.dock.warn("\n".join(i.mensaje for i in (resultado.incidencias if resultado else []))
                           or self.motivo("No se ha encontrado ninguna parcela en ese punto"))
            self.rc_cambiada(self.rc.text())
            return None
        self.rc.setText(resultado.rc)
        self.rc_cambiada(resultado.rc)  #Por si ya estaba escrita la misma (entonces no hay señal textChanged)
        if resultado.direccion:
            self.rc.setToolTip(resultado.direccion)
        return self.descargar(segundo_plano=segundo_plano)


class TareaFondo(QgsTask):
    """Comprueba en segundo plano que responden los servicios WMS del mapa de fondo (AU-38)."""

    def __init__(self, pestana, aviso=False):
        super().__init__("Catastral GML Tools: comprobando el mapa de fondo", QgsTask.Flag.CanCancel)
        self.pestana = pestana
        self.aviso = aviso
        self.feedback = QgsFeedback()

    def cancel(self):
        self.feedback.cancel()
        super().cancel()

    def run(self):
        with contextlib.suppress(Exception):  #Nunca debe cerrar QGIS: el fondo es opcional
            fondo.comprobar_servicios(self.feedback)
        return not self.isCanceled()

    def finished(self, correcto):
        if correcto and self.pestana is not None and not sip.isdeleted(self.pestana):
            self.pestana.fondo_comprobado(self.aviso)


class TareaCatastro(QgsTask):
    """Consulta a los servicios del Catastro en segundo plano. Al terminar llama al método indicado de la pestaña."""

    def __init__(self, descripcion, funcion, argumentos, opciones, pestana, metodo):
        super().__init__(descripcion, QgsTask.Flag.CanCancel)
        self.funcion = funcion
        self.argumentos = argumentos
        self.opciones = opciones
        self.pestana = pestana
        self.metodo = metodo
        self.resultado = None
        self.error = ''
        self.feedback = QgsFeedback()  #Cancelar en el gestor de tareas corta la petición en curso (AU-38)

    def cancel(self):
        self.feedback.cancel()
        super().cancel()

    def run(self):
        try:
            with servicios.en_tarea(self.feedback):
                self.resultado = self.funcion(*self.argumentos, **self.opciones)
        except Exception as e:  #Nunca debe cerrar QGIS: se explica en el panel con el motivo (B14)
            self.resultado, self.error = None, str(e) or type(e).__name__
        return True

    def finished(self, correcto):
        if self.pestana is not None and not sip.isdeleted(self.pestana):
            self.pestana.error_tarea = "cancelada" if self.isCanceled() else self.error
            getattr(self.pestana, self.metodo)(self.resultado)


# ------------------------------------------------------------------ Capas

def _con_fuente(capa, descarga, que):
    """Cita de la fuente y fecha en los metadatos de la capa (se ven en Propiedades > Metadatos)."""
    vasca = FUENTES_VASCAS.get(descarga.territorio)
    origen = (f"del servicio INSPIRE del {FUENTE_NAVARRA}" if descarga.territorio == 'Navarra'
              else f"del servicio INSPIRE de la {vasca['cita']}, licencia {vasca['licencia']}" if vasca
              else f"de los servicios INSPIRE de la {FUENTE_DGC}")
    metadatos = capa.metadata()
    metadatos.setTitle(capa.name())
    metadatos.setAbstract(f"{que.capitalize()} de la parcela {descarga.rc} descargada {origen}. Copia para trabajo: no es "
                          "cartografía oficial. Descargada con Catastral GML Tools (herramienta no oficial)."
                          + (" Servicio proporcionado por el Gobierno de Navarra." if descarga.territorio == 'Navarra' else ''))
    metadatos.setRights([descarga.atribucion()])
    capa.setMetadata(metadatos)
    capa.setCustomProperty(PROPIEDAD_FUENTE, descarga.atribucion())
    if descarga.territorio:
        capa.setCustomProperty(PROPIEDAD_TERRITORIO, descarga.territorio)
    return capa


#Todas las descargas, juntas (USABILIDAD U-06); «temporales»: son capas en memoria para ver y dibujar, no el GML que se
#sube a la Sede (U-04)
GRUPO_DESCARGAS = "Descargas del Catastro (temporales)"
GRUPO_DESCARGAS_ANTIGUO = "Descargas del Catastro"  #Nombre hasta el 29/10/2026: en un proyecto guardado se renombra


def cargar_descarga(descarga, iface=None):
    """
    Añade la descarga al proyecto en un grupo «Catastro <RC>» (si ya existía, lo sustituye, salvo que alguna de sus capas
    se haya editado: entonces la nueva va en «Catastro <RC> (2)»): construcciones, parcela y colindantes, con estilo y
    la fuente en los metadatos. Todas las descargas van dentro de «Descargas del Catastro», la última arriba y abierta y
    las anteriores plegadas: antes se acumulaban sueltas en el proyecto (USABILIDAD U-06). Devuelve {'parcela': capa,
    'colindantes': …, …}.
    """
    proyecto = QgsProject.instance()
    raiz = proyecto.layerTreeRoot()
    contenedor = raiz.findGroup(GRUPO_DESCARGAS) or raiz.findGroup(GRUPO_DESCARGAS_ANTIGUO)
    if contenedor is None:
        contenedor = raiz.insertGroup(0, GRUPO_DESCARGAS)
    contenedor.setName(GRUPO_DESCARGAS)
    contenedor.setCustomProperty('catastral_gml_tools/temporal', True)
    nombre = f"Catastro {descarga.rc}"
    viejo = raiz.findGroup(nombre)
    if viejo is not None:
        capas_viejas = [proyecto.mapLayer(i) for i in viejo.findLayerIds()]
        if any(c is not None and con_cambios(c) for c in capas_viejas):
            #El usuario ha editado alguna capa de la descarga anterior: no se borra; la nueva va en otro grupo (AU-10)
            n = 2
            while raiz.findGroup(f"{nombre} ({n})") is not None:
                n += 1
            nombre = f"{nombre} ({n})"
        else:
            proyecto.removeMapLayers(viejo.findLayerIds())
            (viejo.parent() or raiz).removeChildNode(viejo)
    for anterior in contenedor.children():  #Las anteriores, plegadas: se ve la última
        anterior.setExpanded(False)
    grupo = contenedor.insertGroup(0, nombre)
    grupo.setExpanded(True)
    contenedor.setExpanded(True)
    capas = {}
    if descarga.construcciones is not None and descarga.construcciones.elementos:
        #Sin etiquetas: llevan la misma referencia que la parcela y tapaban su etiqueta
        capas['construcciones'] = estilos.aplicar(gl.capa(descarga.construcciones, "Construcciones"), campo_etiqueta=None)
        _con_fuente(capas['construcciones'], descarga, "construcciones")
    capas['parcela'] = _con_fuente(estilos.aplicar(gl.capa(descarga.parcela, f"Parcela {descarga.rc}")), descarga, "parcela")
    if descarga.colindantes is not None and descarga.colindantes.elementos:
        capas['colindantes'] = estilos.aplicar(gl.capa(descarga.colindantes, "Colindantes"),
                                               {gl.PARCELA: estilos.COLOR_COLINDANTES}, campo_etiqueta='label')
        _con_fuente(capas['colindantes'], descarga, "parcelas colindantes")
    if descarga.entorno is not None and descarga.entorno.elementos:
        capas['entorno'] = estilos.aplicar(gl.capa(descarga.entorno, "Entorno"), {gl.PARCELA: estilos.COLOR_ENTORNO},
                                           campo_etiqueta='label')
        _con_fuente(capas['entorno'], descarga, f"parcelas a menos de {servicios.MARGEN_ENTORNO:.0f} m (no colindantes)")
    for capa in capas.values():  #En este orden: construcciones encima y entorno debajo
        proyecto.addMapLayer(capa, False)
        grupo.addLayer(capa)
        capa.editingStarted.connect(VIGIA.editada)
    return capas


def acercar_a(capa, iface=None):
    if iface is None or not hasattr(iface, 'mapCanvas'):
        return
    try:
        lienzo = iface.mapCanvas()
        extension = lienzo.mapSettings().layerExtentToOutputExtent(capa, capa.extent())
        extension.scale(1.6)
        lienzo.setExtent(extension)
        lienzo.refresh()
    except (AttributeError, TypeError):
        pass
