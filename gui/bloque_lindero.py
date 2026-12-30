"""
Bloque «Mover lindero» de la pestaña Parcela (mejora 35; maqueta aprobada el 04/11/2026): con las dos parcelas
colindantes seleccionadas en el mapa, mueve el lindero común (paralelo al actual o girando sobre uno de sus extremos)
para que una quede con la superficie pedida, sin cambiar el contorno de las dos juntas (core/lindero.py). Muestra antes
el resultado y el lindero nuevo en el mapa, cambia las dos geometrías en la capa (Ctrl+Z lo deshace) y propone una
subsanación de discrepancias (las dos conservan su referencia).

copyright : (C) 2026 by Francisco Gómez Losada
license   : GNU GPL v2 or later
"""
from qgis.core import Qgis, QgsCoordinateTransform, QgsGeometry, QgsProject
from qgis.gui import QgsRubberBand
from qgis.PyQt import sip
from qgis.PyQt.QtCore import Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtWidgets import QComboBox, QFormLayout, QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton

from ..core import alteraciones as alt
from ..core import capa_parcelas as cp
from ..core import division as dv
from ..core import geometria as geo
from ..core import lindero as ln
from ..core.incidencias import AVISO

QUEDAR, GANA, PIERDE = 'quedar', 'gana', 'pierde'
MODOS_SUPERFICIE = ((QUEDAR, "debe quedar con"), (GANA, "gana"), (PIERDE, "pierde"))
COMO = ((ln.PARALELO, 0, "Paralelo al lindero actual"), (ln.GIRO, 0, "Girando sobre el extremo 1"),
        (ln.GIRO, 1, "Girando sobre el extremo 2"))


def _m2(valor):
    return f"{valor:,.2f}".replace(',', ' ').replace('.', ',').replace(' ', '.')


class BloqueLindero(QFrame):
    """Opciones de «Mover lindero», debajo de su botón en el paso 2 (Operación), como las de «Dividir parcela»."""
    collapsedStateChanged = pyqtSignal(bool)  # noqa: N815 (mismo nombre que en QgsCollapsibleGroupBox)

    def __init__(self, pestana, parent=None):
        super().__init__(parent)
        self.pestana = pestana
        self._plegado = False
        self.setObjectName('bloqueLindero')
        self.setStyleSheet("QFrame#bloqueLindero { border: none; border-left: 3px solid #4dabf7; }")
        self.banda_actual = None   #Lindero actual (gris, discontinuo)
        self.banda_nuevo = None    #Lindero nuevo previsto (rojo)
        self.resultado = None      #core.lindero.Resultado previsto (en el SRC de cálculo)
        self.construir()
        self.setCollapsed(True)
        self.parcelaCombo.currentIndexChanged.connect(self.previsualizar)
        self.modoSup.currentIndexChanged.connect(self.previsualizar)
        self.valor.textChanged.connect(self.previsualizar)
        self.como.currentIndexChanged.connect(self.previsualizar)
        self.moverBoton.clicked.connect(self.mover)
        self.collapsedStateChanged.connect(self.plegado)

    def isCollapsed(self):  # noqa: N802 (como en QgsCollapsibleGroupBox)
        return self._plegado

    def setCollapsed(self, plegado):  # noqa: N802
        plegado = bool(plegado)
        cambia = plegado != self._plegado
        self._plegado = plegado
        self.setVisible(not plegado)
        if cambia:
            self.collapsedStateChanged.emit(plegado)

    def construir(self):
        formulario = QFormLayout(self)
        formulario.setContentsMargins(10, 2, 0, 4)
        self.info = QLabel(self)
        self.info.setWordWrap(True)
        formulario.addRow(self.info)
        self.parcelaCombo = QComboBox(self)
        self.parcelaCombo.setToolTip("La parcela cuya superficie se fija; la otra se queda con lo que sobre")
        formulario.addRow("Parcela", self.parcelaCombo)
        fila = QHBoxLayout()
        self.modoSup = QComboBox(self)
        for clave, texto in MODOS_SUPERFICIE:
            self.modoSup.addItem(texto, clave)
        fila.addWidget(self.modoSup)
        self.valor = QLineEdit(self)
        self.valor.setPlaceholderText("m², p. ej. 654 o 40,5")
        self.valor.setToolTip("Superficie en m² (con coma o punto decimal)")
        fila.addWidget(self.valor, 1)
        fila.addWidget(QLabel("m²", self))
        formulario.addRow("Superficie", fila)
        self.como = QComboBox(self)
        for i, (_, _, texto) in enumerate(COMO):
            self.como.addItem(texto, i)
        self.como.setItemData(0, "El lindero nuevo es una recta paralela a la que une los dos extremos del actual",
                              Qt.ItemDataRole.ToolTipRole)
        self.como.setItemData(1, "El lindero nuevo sale del extremo 1 (marcado en el mapa) y gira sobre él",
                              Qt.ItemDataRole.ToolTipRole)
        self.como.setItemData(2, "El lindero nuevo sale del extremo 2 y gira sobre él", Qt.ItemDataRole.ToolTipRole)
        formulario.addRow("Cómo", self.como)
        self.vista = QLabel(self)
        self.vista.setWordWrap(True)
        formulario.addRow(self.vista)
        self.moverBoton = QPushButton("Mover lindero", self)
        self.moverBoton.setEnabled(False)
        formulario.addRow("", self.moverBoton)

    # ------------------------------------------------------------------ Parcelas elegidas

    def parcelas(self):
        """(capa, [entidad, entidad]) con las dos parcelas seleccionadas en la capa de la pestaña, o (capa, [])."""
        capa = self.pestana.capa()
        if capa is None or capa.selectedFeatureCount() != 2:
            return capa, []
        #Primero las que ya estaban en la capa y después las nuevas sin guardar (fid negativo), como en la tabla
        return capa, sorted(capa.getSelectedFeatures(), key=lambda f: (f.id() < 0, abs(f.id())))

    def nombre(self, entidad):
        campo = self.pestana.campoId.currentField()
        valor = entidad[campo] if campo and campo in entidad.fields().names() else None
        texto = str(valor).strip() if valor not in (None, '') and str(valor) != 'NULL' else ''
        if texto:
            return texto
        #Sin identificador en la capa (una parcela nueva al dividir): el que le propone la tabla (Seg_1, Div_1…)
        pestana = self.pestana
        for i, fila in enumerate(getattr(pestana, 'filas', [])):
            item = pestana.tabla.item(i, 1) if fila.fid == entidad.id() else None  #Columna «Identificador (localId)»
            if item is not None and item.text().strip():
                return item.text().strip()
        return "parcela nueva" if entidad.id() < 0 else f"parcela {entidad.id()}"

    def geometrias(self):
        """(capa, entidades, [geometría en el SRC de cálculo, …], SRC de cálculo) o con geometrías vacías."""
        capa, entidades = self.parcelas()
        if not entidades:
            return capa, [], [], None
        crs = self.pestana.division.src_calculo(capa)  #El de la capa si es proyectado; si no, el UTM del GML
        if crs is None:
            return capa, entidades, [], None
        geometrias = []
        for entidad in entidades:
            g = QgsGeometry(entidad.geometry())
            if crs != capa.crs():
                g = geo.transformar(g, capa.crs(), geo.epsg_de(crs))
            geometrias.append(g)
        return capa, entidades, geometrias, crs

    def actualizar(self, *args):
        """Al cambiar la selección o la capa: las dos parcelas en la lista, el lindero común y la previsualización."""
        if sip.isdeleted(self):
            return
        capa, entidades, geometrias, _ = self.geometrias()
        anterior = self.parcelaCombo.currentData()
        self.parcelaCombo.blockSignals(True)
        self.parcelaCombo.clear()
        for entidad, g in zip(entidades, geometrias):
            self.parcelaCombo.addItem(f"{self.nombre(entidad)} ({_m2(g.area())} m²)", entidad.id())
        indice = self.parcelaCombo.findData(anterior)
        self.parcelaCombo.setCurrentIndex(indice if indice >= 0 else 0)
        self.parcelaCombo.blockSignals(False)
        self.previsualizar()

    # ------------------------------------------------------------------ Previsualización

    def objetivo(self, area_actual):
        """Superficie que debe quedar a la parcela elegida, o None si el valor no es un número."""
        try:
            valores = dv.leer_valores(self.valor.text())
        except ValueError:
            return None
        if len(valores) != 1:
            return None
        valor, modo = valores[0], self.modoSup.currentData()
        return valor if modo == QUEDAR else area_actual + valor if modo == GANA else area_actual - valor

    def calcular(self):
        """(Resultado o None, texto del lindero común, texto del resultado o del motivo)."""
        capa, entidades, geometrias, _ = self.geometrias()
        if capa is None:
            return None, "", "Elija una capa de parcelas."
        if len(entidades) != 2:
            n = capa.selectedFeatureCount()
            return None, "", (f"Hay {n} parcela{'s' if n != 1 else ''} seleccionada{'s' if n != 1 else ''} en "
                              f"«{capa.name()}»: seleccione en el mapa las dos parcelas colindantes cuyo lindero quiere "
                              "mover.")
        if not geometrias:
            return None, "", "La capa no tiene un SRC que permita medir: revíselo."
        nombres = [self.nombre(e) for e in entidades]
        actual, incidencias = ln.lindero_comun(*geometrias)
        if actual is None:
            return None, "", incidencias[0].mensaje
        info = (f"Lindero común de <b>{nombres[0]}</b> y <b>{nombres[1]}</b> · {_m2(actual.length())} m (discontinuo en el "
                "mapa). El contorno de las dos juntas no cambia.")
        if not self.valor.text().strip():
            return None, info, "Escriba la superficie."
        i = self.parcelaCombo.currentIndex() if self.parcelaCombo.currentIndex() >= 0 else 0
        a, b = geometrias[i], geometrias[1 - i]
        objetivo = self.objetivo(a.area())
        if objetivo is None:
            return None, info, "Escriba un solo número de metros cuadrados (p. ej. 654 o 40,5)."
        modo, extremo, _ = COMO[self.como.currentIndex() if self.como.currentIndex() >= 0 else 0]
        r = ln.mover(a, b, objetivo, modo, extremo)
        if r.errores:
            return None, info, r.errores[0].mensaje
        cambio = r.a.area() - a.area()
        detalle = (f"{nombres[i]}: {_m2(a.area())} → <b>{_m2(r.a.area())} m²</b> ({'+' if cambio >= 0 else ''}"
                   f"{_m2(cambio)}) · {nombres[1 - i]}: {_m2(b.area())} → <b>{_m2(r.b.area())} m²</b>")
        if modo == ln.PARALELO:
            movimiento = (f"El lindero se desplaza {_m2(abs(r.desplazamiento))} m hacia "
                          f"{'la otra parcela' if r.desplazamiento >= 0 else nombres[i]}")
        else:
            movimiento = f"El lindero gira {abs(r.giro):.1f}° sobre el extremo {extremo + 1}"
        avisos = [x.mensaje for x in r.incidencias if x.nivel == AVISO]
        texto = (detalle + f"<br>{movimiento}; los vértices del contorno se mantienen<br><span style='color:#666'>"
                 "Propuesta: subsanación de discrepancias (las dos conservan su referencia)</span>"
                 + ''.join(f"<br><span style='color:#e67700'>⚠ {x}</span>" for x in avisos))
        return r, info, texto

    def previsualizar(self, *args):
        if sip.isdeleted(self):
            return
        self.resultado, info, texto = self.calcular()
        self.info.setText(f"<small>{info}</small>")
        self.info.setVisible(bool(info))
        self.vista.setText(f"<small>{texto}</small>")
        self.moverBoton.setEnabled(self.resultado is not None)
        self.marcar_lado()

    # ------------------------------------------------------------------ Mapa

    def lienzo(self):
        iface = getattr(self.pestana.dock, 'iface', None)
        return iface.mapCanvas() if iface is not None and hasattr(iface, 'mapCanvas') else None

    def bandas(self, lienzo):
        if self.banda_actual is None:
            self.banda_actual = QgsRubberBand(lienzo, Qgis.GeometryType.Line)
            self.banda_actual.setColor(QColor(73, 80, 87))
            self.banda_actual.setWidth(3)
            self.banda_actual.setLineStyle(Qt.PenStyle.DashLine)
        if self.banda_nuevo is None:
            self.banda_nuevo = QgsRubberBand(lienzo, Qgis.GeometryType.Line)
            self.banda_nuevo.setColor(QColor(224, 49, 49))
            self.banda_nuevo.setWidth(4)

    def marcar_lado(self, *args):
        """
        El lindero actual (discontinuo) y el nuevo (rojo) en el mapa: solo con el bloque abierto, la pestaña Parcela a
        la vista y el panel abierto (el dock vuelve a llamar aquí al cambiar de pestaña o cerrar el panel).
        """
        lienzo = self.lienzo()
        if lienzo is None:
            return
        self.bandas(lienzo)
        self.banda_actual.reset(Qgis.GeometryType.Line)
        self.banda_nuevo.reset(Qgis.GeometryType.Line)
        dock = self.pestana.dock
        if self.isCollapsed() or not self.isVisibleTo(dock) or getattr(dock, 'cerrado', False):
            return
        capa, _, geometrias, crs = self.geometrias()
        if len(geometrias) != 2:
            return
        actual, _ = ln.lindero_comun(*geometrias)
        destino = lienzo.mapSettings().destinationCrs()
        for banda, linea in ((self.banda_actual, actual),
                             (self.banda_nuevo, self.resultado.lindero if self.resultado is not None else None)):
            if linea is None or linea.isEmpty():
                continue
            linea = QgsGeometry(linea)
            if destino.isValid() and destino != crs:
                linea.transform(QgsCoordinateTransform(crs, destino, QgsProject.instance()))
            banda.setToGeometry(linea, None)

    def plegado(self, *args):
        self.updateGeometry()
        if not self.isCollapsed():
            self.pestana.activar_capa()  #La selección del mapa y Ctrl+Z van a la capa activa
        self.actualizar()

    def soltar(self):
        """Quita las marcas del mapa (al cerrar el plugin)."""
        lienzo = self.lienzo()
        for banda in (self.banda_actual, self.banda_nuevo):
            if banda is not None and lienzo is not None and not sip.isdeleted(banda):
                lienzo.scene().removeItem(banda)
        self.banda_actual = self.banda_nuevo = None

    # ------------------------------------------------------------------ Mover

    def mover(self, *args):
        """Cambia las dos geometrías en la capa y propone la subsanación de discrepancias."""
        r, _, texto = self.calcular()
        capa, entidades, _, crs = self.geometrias()
        if r is None or len(entidades) != 2:
            self.pestana.dock.warn(texto or "No se ha podido mover el lindero")
            return None
        i = self.parcelaCombo.currentIndex() if self.parcelaCombo.currentIndex() >= 0 else 0
        elegida, otra = entidades[i], entidades[1 - i]
        nuevas = {elegida.id(): QgsGeometry(r.a), otra.id(): QgsGeometry(r.b)}
        areas = {elegida.id(): r.a.area(), otra.id(): r.b.area()}
        if crs != capa.crs():  #Calculado en UTM: se vuelve al SRC de la capa
            vuelta = QgsCoordinateTransform(crs, capa.crs(), QgsProject.instance())
            for g in nuevas.values():
                g.transform(vuelta)
        self.pestana.editando = True
        try:
            ok = cp.cambiar_geometrias(capa, nuevas, "Mover lindero (Catastral GML Tools)")
        finally:
            self.pestana.editando = False
        if not ok:
            self.pestana.dock.warn("La capa no permite editar sus parcelas")
            return None
        capa.selectByIds(list(nuevas))
        self.pestana.recargar()
        self.pestana.poner_alteracion(alt.SUBSANACION, False)
        self.pestana.dock.success(f"Lindero movido: {self.nombre(elegida)} {_m2(areas[elegida.id()])} m² · "
                                  f"{self.nombre(otra)} {_m2(areas[otra.id()])} m² · propuesta: subsanación de "
                                  "discrepancias. Ctrl+Z lo deshace")
        self.valor.clear()
        return list(nuevas)
