"""
«Mover lindero» entre dos parcelas colindantes sin cambiar el contorno de las dos juntas (mejora 35; maqueta aprobada
el 04/11/2026): lo típico de una subsanación de discrepancias, «mi parcela tiene que quedar con 654 m² y la vecina con
lo que sobre».

  paralelo  el lindero nuevo es una recta paralela a la que une los dos extremos del lindero actual, desplazada hasta
            que la parcela elegida tiene la superficie pedida
  giro      el lindero nuevo sale de uno de los dos extremos (donde el lindero toca el contorno) y gira sobre él

El lindero nuevo es siempre recto (si el actual tiene quiebros, se avisa). Las dos parcelas conservan su referencia:
la operación es una subsanación. Se busca por bisección hasta menos de 1 cm² de la superficie pedida; las coordenadas
van al centímetro al escribir el GML (y los vértices sobre el contorno se ajustan a él, AU-61).

Sin interfaz.

copyright : (C) 2026 by Francisco Gómez Losada
license   : GNU GPL v2 or later
"""
import math
from dataclasses import dataclass, field

from qgis.core import Qgis, QgsGeometry, QgsPointXY

from . import division as dv
from .incidencias import AVISO, ERROR, Incidencia

PARALELO = 'paralelo'
GIRO = 'giro'
MINIMO_LINDERO = 0.05     #m: dos parcelas que comparten menos no lindan (se tocan en un punto o casi)
SOLAPE_MAXIMO = 0.01      #m²: más solape que esto entre las dos y no se puede mover el lindero
SUPERFICIE_MINIMA = 1.0   #m²: ninguna de las dos puede quedar con menos


@dataclass
class Resultado:
    a: QgsGeometry = None           #Parcela elegida, con la superficie pedida
    b: QgsGeometry = None           #La otra, con lo que sobra
    lindero: QgsGeometry = None     #Lindero nuevo (recta entre sus dos extremos sobre el contorno)
    actual: QgsGeometry = None      #Lindero actual
    desplazamiento: float = 0.0     #m (paralelo): cuánto se mueve el lindero, + hacia la otra parcela
    giro: float = 0.0               #grados (giro): cuánto gira, + antihorario
    incidencias: list = field(default_factory=list)

    @property
    def errores(self):
        return [i for i in self.incidencias if i.nivel == ERROR]


def _m2(valor):
    """Como en el resto del plugin: punto de miles y coma decimal (1.475,00)."""
    return f"{valor:,.2f}".replace(',', ' ').replace('.', ',').replace(' ', '.')


def _error(codigo, texto):
    return Resultado(incidencias=[Incidencia(ERROR, codigo, texto)])


def _lineas(geometria):
    """Las partes lineales de una geometría (la intersección de dos polígonos puede traer puntos sueltos)."""
    if geometria is None or geometria.isEmpty():
        return []
    partes = geometria.asGeometryCollection() or [geometria]  #También para una geometría simple (da [ella misma])
    return [p for p in partes if p.type() == Qgis.GeometryType.Line and p.length() > 0]


def lindero_comun(a, b):
    """(lindero común como QgsGeometry de una línea, incidencias). Error si no lindan, se solapan o lindan a trozos."""
    if a.intersection(b).area() > SOLAPE_MAXIMO:
        return None, [Incidencia(ERROR, 'LIN-SOLAPE', "Las dos parcelas se solapan: corrija antes el dibujo")]
    lineas = _lineas(a.intersection(b))
    if not lineas or sum(g.length() for g in lineas) < MINIMO_LINDERO:
        return None, [Incidencia(ERROR, 'LIN-NO-LINDAN', "Las dos parcelas seleccionadas no lindan (no comparten un lindero)")]
    unida = QgsGeometry.unaryUnion(lineas).mergeLines()
    if unida.isMultipart() and len(unida.asMultiPolyline()) > 1:
        return None, [Incidencia(ERROR, 'LIN-VARIOS', "Las dos parcelas lindan por varios tramos separados: así no se puede "
                                                      "mover el lindero de una vez")]
    puntos = unida.asMultiPolyline()[0] if unida.isMultipart() else unida.asPolyline()
    if len(puntos) < 2 or puntos[0] == puntos[-1]:
        return None, [Incidencia(ERROR, 'LIN-ENCLAVE', "Una parcela está dentro de la otra (el lindero es cerrado): no "
                                                       "tiene extremos sobre el contorno")]
    return QgsGeometry.fromPolylineXY(puntos), []


def _punto_dentro(g):
    p = g.pointOnSurface()
    return p.asPoint() if not p.isEmpty() else g.centroid().asPoint()


def _indice_vertice(geometria, punto):
    """Índice del vértice del contorno exterior (como en division.lados) que coincide con el punto, o None."""
    for i, (inicio, _, _, _) in enumerate(dv.lados(geometria)):
        if math.hypot(inicio.x() - punto.x(), inicio.y() - punto.y()) < 0.005:
            return i
    return None


def _limpiar(piezas, union):
    piezas = dv._absorber_astillas(piezas)  # noqa: SLF001 (mismas reglas que al dividir)
    return dv._unir_vertices_cercanos(piezas, union)  # noqa: SLF001


def _lindero_nuevo(a, b):
    """El lindero resultante (para dibujarlo en el mapa)."""
    lineas = _lineas(a.intersection(b))
    return QgsGeometry.unaryUnion(lineas).mergeLines() if lineas else QgsGeometry()


def mover(a, b, objetivo, modo=PARALELO, extremo=0):
    """
    Mueve el lindero entre a y b (polígonos en un SRC proyectado) para que a quede con «objetivo» m², sin cambiar el
    contorno de las dos juntas. modo: PARALELO o GIRO; extremo (con GIRO): 0 o 1, el extremo del lindero sobre el que
    gira. Devuelve un Resultado (con errores en incidencias si no se puede).
    """
    a, b = QgsGeometry(a), QgsGeometry(b)
    if a.isMultipart() and len(a.asMultiPolygon()) > 1 or b.isMultipart() and len(b.asMultiPolygon()) > 1:
        return _error('LIN-MULTIPARTE', "Una de las dos parcelas tiene varios recintos: la Sede solo admite uno por parcela")
    actual, incidencias = lindero_comun(a, b)
    if actual is None:
        return Resultado(incidencias=incidencias)
    union = QgsGeometry.unaryUnion([a, b])
    if union.isMultipart() and len(union.asMultiPolygon()) > 1:
        return _error('LIN-NO-LINDAN', "Las dos parcelas no forman una sola pieza")
    total = union.area()
    if not objetivo or objetivo < SUPERFICIE_MINIMA or objetivo > total - SUPERFICIE_MINIMA:
        return _error('LIN-SUPERFICIE', f"La superficie pedida debe estar entre {SUPERFICIE_MINIMA:.0f} y "
                                        f"{_m2(total - SUPERFICIE_MINIMA)} m² (las dos juntas suman {_m2(total)} m²)")
    puntos = actual.asPolyline()
    p, q = puntos[0], puntos[-1]
    largo = math.hypot(q.x() - p.x(), q.y() - p.y())
    if largo < MINIMO_LINDERO:
        return _error('LIN-NO-LINDAN', "El lindero común es demasiado corto")
    tramos = len(puntos) - 1
    if tramos > 1:
        flecha = max(abs((v.x() - p.x()) * (q.y() - p.y()) - (v.y() - p.y()) * (q.x() - p.x())) / largo for v in puntos)
        if flecha > 0.05:  #Quiebros de más de 5 cm: el lindero nuevo no los conserva
            incidencias.append(Incidencia(AVISO, 'LIN-RECTO', f"El lindero actual tiene {tramos} tramos (se separa hasta "
                                                              f"{_m2(flecha)} m de la recta): el nuevo será recto"))
    ref_b = _punto_dentro(b.difference(a))

    if modo == PARALELO:
        u = ((q.x() - p.x()) / largo, (q.y() - p.y()) / largo)
        n = (-u[1], u[0])
        if (ref_b.x() - p.x()) * n[0] + (ref_b.y() - p.y()) * n[1] < 0:
            n = (-n[0], -n[1])  #La normal apunta hacia la otra parcela: t > 0 agranda la elegida
        caja = union.boundingBox()
        alcance = 10 * max(caja.width(), caja.height(), 1.0)
        proyecciones = [(v.x() - p.x()) * n[0] + (v.y() - p.y()) * n[1] for v in union.vertices()]
        bajo, alto = min(proyecciones), max(proyecciones)

        def lado_a(t):
            return union.intersection(dv._semiplano(p, u, n, t, alcance))  # noqa: SLF001

        t = 0.0
        for _ in range(200):
            t = (bajo + alto) / 2
            diferencia = lado_a(t).area() - objetivo
            if abs(diferencia) < dv.PRECISION_AREA:
                break
            bajo, alto = (t, alto) if diferencia < 0 else (bajo, t)
        nueva_a = lado_a(t)
        nueva_b = union.difference(dv._semiplano(p, u, n, t, alcance))  # noqa: SLF001
        media = sum((v.x() - p.x()) * n[0] + (v.y() - p.y()) * n[1] for v in puntos) / len(puntos)
        resultado = Resultado(desplazamiento=t - media)
    elif modo == GIRO:
        pivote = p if extremo == 0 else q
        indice = _indice_vertice(union, pivote)
        if indice is None:
            return _error('LIN-PIVOTE', "El extremo del lindero no es un vértice del contorno: no se puede girar sobre él")
        ref_a = _punto_dentro(a.difference(b))
        elegida = None
        for invertir in (False, True):
            piezas, inc = dv.dividir_pivote(union, [objetivo, total - objetivo], indice, invertir)
            if piezas and not any(i.nivel == ERROR for i in inc) \
                    and piezas[0].contains(QgsGeometry.fromPointXY(QgsPointXY(ref_a))):
                elegida = piezas
                break
        if elegida is None:
            #La pieza de la elegida, según con cuál de las dos comparte más
            for invertir in (False, True):
                piezas, inc = dv.dividir_pivote(union, [objetivo, total - objetivo], indice, invertir)
                if piezas and not any(i.nivel == ERROR for i in inc) \
                        and piezas[0].intersection(a).area() >= piezas[0].intersection(b).area():
                    elegida = piezas
                    break
        if elegida is None:
            return _error('LIN-GIRO', f"Girando sobre el extremo {extremo + 1} no se llega a esa superficie (parte de las "
                                      "parcelas no se ve desde él): pruebe con el otro extremo o en paralelo")
        nueva_a, nueva_b = elegida
        otro = q if extremo == 0 else p
        resultado = Resultado()
        lindero_tmp = _lindero_nuevo(nueva_a, nueva_b)
        if not lindero_tmp.isEmpty():
            fin = max(lindero_tmp.vertices(), key=lambda v: math.hypot(v.x() - pivote.x(), v.y() - pivote.y()))
            antes = math.atan2(otro.y() - pivote.y(), otro.x() - pivote.x())
            despues = math.atan2(fin.y() - pivote.y(), fin.x() - pivote.x())
            resultado.giro = math.degrees((despues - antes + math.pi) % (2 * math.pi) - math.pi)
    else:
        return _error('LIN-MODO', f"Modo desconocido: {modo}")

    nueva_a, nueva_b = _limpiar([nueva_a, nueva_b], union)
    for nombre, pieza in (("elegida", nueva_a), ("otra", nueva_b)):
        if pieza.isEmpty() or pieza.isMultipart() and len(pieza.asMultiPolygon()) > 1:
            return _error('LIN-TROZOS', f"Así la parcela {nombre} quedaría en varios trozos (el contorno tiene entrantes): "
                                        "pruebe girando sobre un extremo o con otra superficie")
    if abs(nueva_a.area() + nueva_b.area() - total) > 0.01 or \
            QgsGeometry.unaryUnion([nueva_a, nueva_b]).symDifference(union).area() > 0.01:
        return _error('LIN-CONTORNO', "El contorno de las dos juntas cambiaría: no se mueve el lindero")
    resultado.a, resultado.b, resultado.actual = nueva_a, nueva_b, actual
    resultado.lindero = _lindero_nuevo(nueva_a, nueva_b)
    resultado.incidencias = incidencias
    return resultado
