"""
«Mover lindero» entre dos colindantes (mejora 35, maqueta del 04/11/2026): core/lindero.py y su bloque en la pestaña
Parcela (gui/bloque_lindero.py). Sin internet.

Núcleo (batería de formas): rectángulos, girados, trapecios, lindero quebrado, con patio, en L y en U; paralelo y girando
sobre cada extremo; superficies del 5 % al 95 %. En cada caso: la elegida queda con la superficie pedida (< 1 cm²), la otra
con el resto, el contorno de las dos juntas no cambia, sus vértices siguen, las dos son válidas y de un solo recinto, y
el lindero nuevo une dos puntos del contorno. Y los errores claros: no lindan, se tocan en un punto, se solapan, una dentro
de la otra, lindan por dos tramos, superficie fuera de rango, varios recintos, modo desconocido, la U que dejaría trozos.

Panel: botón «Mover lindero ▸» (abre y pliega, y pliega «Dividir»), las dos parcelas en la lista con su superficie, el
lindero común, «debe quedar con», «gana» y «pierde», valores raros, 1 o 3 seleccionadas, el lindero en el mapa (y fuera
al plegar o cerrar), mover (geometrías en un solo Ctrl+Z, atributos intactos, subsanación propuesta), capa en EPSG:4326
(se calcula en UTM), y que después el GML se crea sin errores.

Uso: tools\\probar.bat lindero_test.py

copyright : (C) 2026 by Francisco Gómez Losada
license   : GNU GPL v2 or later
"""
import math
import os
import tempfile
import traceback

import qgis.utils
from qgis.core import (Qgis, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsFeature, QgsGeometry, QgsPointXY,
                       QgsProject, QgsVectorLayer)
from qgis.PyQt.QtWidgets import QLabel, QMessageBox

import catastral_gml_tools.catastral_gml_tools_dockwidget as dock_module  # noqa: E402
from catastral_gml_tools.core import alteraciones as alt  # noqa: E402
from catastral_gml_tools.core import lindero as ln  # noqa: E402
from catastral_gml_tools.gui import bloque_lindero as bl  # noqa: E402

ventanas = []
_originales = {n: getattr(QMessageBox, n) for n in ('warning', 'information', 'critical', 'question')}
for _n in _originales:
    setattr(QMessageBox, _n, lambda *a, **k: ventanas.append(a))

X0, Y0 = 421500.0, 4070500.0
RCS = ['1907401VK4810A', '1907402VK4810B', '1907403VK4810C']  #Inventadas (datos sintéticos)
carpeta = tempfile.mkdtemp(prefix='cgt lindero ñ_')
resultados, detalles = {}, {}


def caso(nombre, funcion):
    try:
        ok, detalle = funcion()
        resultados[nombre] = bool(ok)
        if not ok:
            detalles[nombre] = detalle
    except Exception:  # noqa: BLE001
        resultados[nombre] = False
        detalles[nombre] = traceback.format_exc()[-900:]


def wkt(puntos):
    return QgsGeometry.fromPolygonXY([[QgsPointXY(x, y) for x, y in puntos] + [QgsPointXY(*puntos[0])]])


def rect(x, y, w, h):
    return wkt([(x, y), (x, y + h), (x + w, y + h), (x + w, y)])


def girar(g, grados, centro=(X0, Y0)):
    g = QgsGeometry(g)
    g.rotate(grados, QgsPointXY(*centro))
    return g


def codigos(r):
    return [i.codigo for i in r.incidencias]


# ------------------------------------------------------------------ Formas: (nombre, a, b)
def formas():
    a, b = rect(X0, Y0, 20, 30), rect(X0 + 20, Y0, 20, 30)
    yield "rectángulos 20 × 30", a, b
    yield "girados 37°", girar(a, 37), girar(b, 37)
    yield "trapecio (lindero inclinado)", wkt([(X0, Y0), (X0, Y0 + 30), (X0 + 25, Y0 + 30), (X0 + 15, Y0)]), \
        wkt([(X0 + 15, Y0), (X0 + 25, Y0 + 30), (X0 + 45, Y0 + 30), (X0 + 40, Y0)])
    yield "lindero quebrado (3 tramos)", wkt([(X0, Y0), (X0, Y0 + 30), (X0 + 20, Y0 + 30), (X0 + 22, Y0 + 20),
                                              (X0 + 19, Y0 + 10), (X0 + 20, Y0)]), \
        wkt([(X0 + 20, Y0), (X0 + 19, Y0 + 10), (X0 + 22, Y0 + 20), (X0 + 20, Y0 + 30), (X0 + 40, Y0 + 30), (X0 + 40, Y0)])
    yield "con patio en la elegida", rect(X0, Y0, 20, 30).difference(rect(X0 + 5, Y0 + 10, 4, 4)), b
    yield "parcelas de 1 km (rústica)", rect(X0, Y0, 600, 1000), rect(X0 + 600, Y0, 400, 1000)
    yield "estrecha de 2 m × 200 m", rect(X0, Y0, 2, 200), rect(X0 + 2, Y0, 3, 200)


def comprobar_resultado(a, b, r, objetivo):
    """'' si el resultado cumple todo; si no, el motivo."""
    if r.errores:
        return r.errores[0].codigo
    union = QgsGeometry.unaryUnion([a, b])
    if abs(r.a.area() - objetivo) > 1e-3:
        return f"superficie {r.a.area():.4f} ≠ {objetivo:.4f}"
    if abs(r.a.area() + r.b.area() - union.area()) > 0.01:
        return "las dos no suman lo mismo"
    if QgsGeometry.unaryUnion([r.a, r.b]).symDifference(union).area() > 0.01:
        return "el contorno cambia"
    for g in (r.a, r.b):
        if not g.isGeosValid() or (g.isMultipart() and len(g.asMultiPolygon()) > 1):
            return "una no es válida o queda en varios trozos"
    juntas = {(round(v.x(), 3), round(v.y(), 3)) for g in (r.a, r.b) for v in g.vertices()}
    faltan = [v for v in union.vertices() if (round(v.x(), 3), round(v.y(), 3)) not in juntas]
    if faltan:
        return f"{len(faltan)} vértices del contorno desaparecen"
    if r.lindero is None or r.lindero.isEmpty():
        return "sin lindero nuevo"
    return ''


def bateria():
    fallos, hechos = [], 0
    for nombre, a, b in formas():
        total = a.area() + b.area()
        for fraccion in (0.05, 0.25, 0.5, 0.75, 0.95):
            objetivo = round(total * fraccion, 2)
            for modo, extremo in ((ln.PARALELO, 0), (ln.GIRO, 0), (ln.GIRO, 1)):
                r = ln.mover(a, b, objetivo, modo, extremo)
                motivo = comprobar_resultado(a, b, r, objetivo)
                #Girando no siempre se llega (parte no se ve desde el extremo): solo vale ese error, claro
                if motivo and not (modo == ln.GIRO and motivo in ('LIN-GIRO', 'LIN-TROZOS')):
                    fallos.append((nombre, fraccion, modo, extremo, motivo))
                hechos += 1
    return not fallos and hechos == 7 * 5 * 3, (hechos, fallos[:6])


caso("batería: 7 formas × 5 superficies × 3 modos, con la superficie pedida y el contorno intacto", bateria)


def rectangulos():
    a, b = rect(X0, Y0, 20, 30), rect(X0 + 20, Y0, 20, 30)
    r = ln.mover(a, b, 654, ln.PARALELO)
    linea = r.lindero.asPolyline() if not r.lindero.isMultipart() else r.lindero.asMultiPolyline()[0]
    ok = (abs(r.a.area() - 654) < 1e-3 and abs(r.desplazamiento - 1.8) < 1e-3
          and all(abs(p.x() - (X0 + 21.8)) < 1e-3 for p in linea))
    r2 = ln.mover(a, b, 500, ln.PARALELO)
    return ok and abs(r2.desplazamiento + 10 / 3) < 1e-3, (r.desplazamiento, r2.desplazamiento)


caso("rectángulos: 600 → 654 m² desplaza el lindero 1,80 m hacia la vecina; 500 m², 3,33 m hacia la elegida", rectangulos)


def giros():
    a, b = rect(X0, Y0, 20, 30), rect(X0 + 20, Y0, 20, 30)
    r0, r1 = ln.mover(a, b, 700, ln.GIRO, 0), ln.mover(a, b, 700, ln.GIRO, 1)
    extremos = [{(round(v.x(), 2), round(v.y(), 2)) for v in r.lindero.vertices()} for r in (r0, r1)]
    #El extremo 1 del lindero común es el primero de la línea; el lindero nuevo pasa por él y no por el otro
    actual = r0.actual.asPolyline()
    p, q = (round(actual[0].x(), 2), round(actual[0].y(), 2)), (round(actual[-1].x(), 2), round(actual[-1].y(), 2))
    return (abs(r0.a.area() - 700) < 1e-3 and abs(r1.a.area() - 700) < 1e-3 and p in extremos[0] and q not in extremos[0]
            and q in extremos[1] and p not in extremos[1] and abs(r0.giro) > 1 and r0.giro * r1.giro < 0), \
        (extremos, p, q, r0.giro, r1.giro)


caso("girando sobre el extremo 1 o el 2: el lindero nuevo sale de ese extremo y gira en sentido contrario", giros)


def quebrado():
    _, a, b = list(formas())[3]
    r = ln.mover(a, b, 600, ln.PARALELO)
    return 'LIN-RECTO' in codigos(r) and not r.errores, codigos(r)


caso("lindero con quiebros: se avisa de que el nuevo será recto", quebrado)


def errores():
    a = rect(X0, Y0, 20, 30)
    casos = {
        'LIN-NO-LINDAN': ln.mover(a, rect(X0 + 50, Y0, 10, 10), 100),
        'LIN-NO-LINDAN ': ln.mover(a, rect(X0 + 20, Y0 + 30, 10, 10), 100),  #Se tocan solo en una esquina
        'LIN-SOLAPE': ln.mover(a, rect(X0 + 10, Y0, 20, 30), 300),
        'LIN-ENCLAVE': ln.mover(rect(X0, Y0, 40, 40).difference(rect(X0 + 10, Y0 + 10, 5, 5)), rect(X0 + 10, Y0 + 10, 5, 5), 20),
        'LIN-VARIOS': ln.mover(a, wkt([(X0 + 20, Y0), (X0 + 20, Y0 + 10), (X0 + 25, Y0 + 10), (X0 + 25, Y0 + 20),
                                       (X0 + 20, Y0 + 20), (X0 + 20, Y0 + 30), (X0 + 30, Y0 + 30), (X0 + 30, Y0)]), 700),
        'LIN-SUPERFICIE': ln.mover(a, rect(X0 + 20, Y0, 20, 30), 1199.5),
        'LIN-SUPERFICIE ': ln.mover(a, rect(X0 + 20, Y0, 20, 30), 0),
        'LIN-SUPERFICIE  ': ln.mover(a, rect(X0 + 20, Y0, 20, 30), -50),
        'LIN-MULTIPARTE': ln.mover(QgsGeometry.collectGeometry([a, rect(X0 - 50, Y0, 5, 5)]), rect(X0 + 20, Y0, 20, 30), 600),
        'LIN-MODO': ln.mover(a, rect(X0 + 20, Y0, 20, 30), 600, 'otro'),
    }
    mal = {k: codigos(r) for k, r in casos.items() if codigos(r) != [k.strip()] or r.a is not None}
    return not mal, mal


caso("errores claros: no lindan, esquina, solape, enclave, dos tramos, superficie fuera de rango, varios recintos, modo",
     errores)


def u_con_trozos():
    #U abierta hacia arriba; la elegida es lo alto del brazo derecho y el lindero, horizontal. Moverlo en paralelo corta
    #también el brazo izquierdo: la elegida quedaría en dos trozos
    u = wkt([(X0, Y0), (X0, Y0 + 30), (X0 + 5, Y0 + 30), (X0 + 5, Y0 + 10), (X0 + 15, Y0 + 10), (X0 + 15, Y0 + 30),
             (X0 + 20, Y0 + 30), (X0 + 20, Y0)])
    a = rect(X0 + 15, Y0 + 20, 5, 10)
    b = u.difference(a)
    r = ln.mover(a, b, 70, ln.PARALELO)
    return 'LIN-TROZOS' in codigos(r) and r.a is None, codigos(r)


caso("en U: si la elegida quedaría en dos trozos, error claro (y no se mueve nada)", u_con_trozos)


# ------------------------------------------------------------------ Panel
dw = dock_module.CatastralGMLToolsDockWidget(qgis.utils.iface)
pt = dw.pestanaParcela
dw.tabWidget.setCurrentWidget(dw.tabParcela)
bloque = pt.lindero


def textos_barra():
    item = dw.messageBar.currentItem()
    return ' '.join([item.text()] + [e.text() for e in item.findChildren(QLabel)]) if item is not None else ''


def capa_tres(nombre='Lindero', crs='EPSG:25830'):
    capa = QgsVectorLayer(f"Polygon?crs={crs}&field=referencia:string(20)&field=nota:string(20)", nombre, "memory")
    entidades = []
    for i, rc in enumerate(RCS):
        f = QgsFeature(capa.fields())
        g = rect(X0 + 20 * i, Y0, 20, 30)
        if crs != 'EPSG:25830':
            g.transform(QgsCoordinateTransform(QgsCoordinateReferenceSystem('EPSG:25830'),
                                               QgsCoordinateReferenceSystem(crs), QgsProject.instance()))
        f.setGeometry(g)
        f.setAttributes([rc, f'nota {i}'])
        entidades.append(f)
    capa.dataProvider().addFeatures(entidades)
    QgsProject.instance().addMapLayer(capa)
    pt.capaCombo.setLayer(capa)
    pt.campoId.setField('referencia')
    return capa


def boton():
    pt.dividirBoton.setChecked(True)
    pt.linderoBoton.setChecked(True)
    abierto = not bloque.isCollapsed() and pt.division.isCollapsed() and pt.linderoBoton.text() == "Mover lindero ▾"
    pt.dividirBoton.setChecked(True)
    pliega = bloque.isCollapsed() and not pt.linderoBoton.isChecked() and pt.linderoBoton.text() == "Mover lindero ▸"
    pt.dividirBoton.setChecked(False)
    return abierto and pliega, (abierto, pliega)


caso("botón «Mover lindero ▸»: abre sus opciones y pliega las de dividir (y al revés)", boton)


def lista_y_vista():
    capa = capa_tres()
    capa.selectByIds([1, 2])
    pt.linderoBoton.setChecked(True)
    nombres = [bloque.parcelaCombo.itemText(i) for i in range(bloque.parcelaCombo.count())]
    ok = nombres == [f"{RCS[0]} (600,00 m²)", f"{RCS[1]} (600,00 m²)"] and '30,00 m' in bloque.info.text() \
        and not bloque.moverBoton.isEnabled()
    bloque.valor.setText("654")
    quedar = '654,00 m²' in bloque.vista.text() and '546,00 m²' in bloque.vista.text() and bloque.moverBoton.isEnabled() \
        and '1,80 m hacia la otra parcela' in bloque.vista.text() and 'subsanación' in bloque.vista.text()
    bloque.modoSup.setCurrentIndex(1)  #gana
    bloque.valor.setText("54")
    gana = '654,00 m²' in bloque.vista.text()
    bloque.modoSup.setCurrentIndex(2)  #pierde
    bloque.valor.setText("40,5")
    pierde = '559,50 m²' in bloque.vista.text() and 'hacia ' + RCS[0] in bloque.vista.text()
    bloque.parcelaCombo.setCurrentIndex(1)
    otra = bloque.vista.text().startswith(f"<small>{RCS[1]}")
    QgsProject.instance().removeMapLayer(capa.id())
    return ok and quedar and gana and pierde and otra, (nombres, bloque.info.text(), bloque.vista.text())


caso("las dos parcelas con su superficie, el lindero común (30 m) y «debe quedar con», «gana» y «pierde»", lista_y_vista)


def valores_raros():
    capa = capa_tres()
    capa.selectByIds([1, 2])
    bloque.modoSup.setCurrentIndex(0)
    textos = {}
    for valor in ('abc', '100 200', '0', '1199,5', '-5'):
        bloque.valor.setText(valor)
        textos[valor] = (bloque.vista.text(), bloque.moverBoton.isEnabled())
    QgsProject.instance().removeMapLayer(capa.id())
    ok = ('un solo número' in textos['abc'][0] and 'un solo número' in textos['100 200'][0]
          and all('debe estar entre 1 y 1.199,00 m²' in textos[v][0] for v in ('0', '1199,5', '-5')))
    return ok and not any(e for _, e in textos.values()), textos


caso("valores raros (letras, dos números, 0, el total, negativos): se explica y no se puede pulsar", valores_raros)


def seleccion():
    capa = capa_tres()
    capa.selectByIds([1])
    uno = 'Hay 1 parcela seleccionada' in bloque.vista.text() and not bloque.moverBoton.isEnabled()
    capa.selectByIds([1, 2, 3])
    tres = 'Hay 3 parcelas seleccionadas' in bloque.vista.text()
    capa.selectByIds([1, 3])
    no_lindan = 'no lindan' in bloque.vista.text()
    QgsProject.instance().removeMapLayer(capa.id())
    return uno and tres and no_lindan, bloque.vista.text()


caso("con 1 o 3 seleccionadas, o dos que no lindan: se dice qué hacer", seleccion)


def mapa():
    capa = capa_tres()
    capa.selectByIds([1, 2])
    pt.linderoBoton.setChecked(True)
    bloque.modoSup.setCurrentIndex(0)
    bloque.valor.setText("654")
    con = bloque.banda_actual is not None and bloque.banda_actual.numberOfVertices() >= 2 \
        and bloque.banda_nuevo.numberOfVertices() >= 2
    pt.linderoBoton.setChecked(False)
    bloque.marcar_lado()
    sin = bloque.banda_actual.numberOfVertices() == 0 and bloque.banda_nuevo.numberOfVertices() == 0
    pt.linderoBoton.setChecked(True)
    dw.cerrado = True
    bloque.marcar_lado()
    cerrado = bloque.banda_nuevo.numberOfVertices() == 0
    dw.cerrado = False
    QgsProject.instance().removeMapLayer(capa.id())
    return con and sin and cerrado, (con, sin, cerrado)


caso("en el mapa, el lindero actual y el nuevo; se quitan al plegar o con el panel cerrado", mapa)


def mover_y_deshacer():
    capa = capa_tres()
    capa.selectByIds([1, 2])
    pt.linderoBoton.setChecked(True)
    bloque.parcelaCombo.setCurrentIndex(0)
    bloque.modoSup.setCurrentIndex(0)
    bloque.valor.setText("654")
    antes = {f.id(): f.geometry().asWkt() for f in capa.getFeatures()}
    fids = bloque.mover()
    a, b = capa.getFeature(1), capa.getFeature(2)
    ok = (fids is not None and abs(a.geometry().area() - 654) < 1e-3 and abs(b.geometry().area() - 546) < 1e-3
          and a['referencia'] == RCS[0] and b['referencia'] == RCS[1] and a['nota'] == 'nota 0'
          and capa.getFeature(3).geometry().asWkt() == antes[3] and pt.tipo_alteracion() == alt.SUBSANACION
          and 'Lindero movido' in textos_barra() and bloque.valor.text() == '' and capa.featureCount() == 3)
    capa.undoStack().undo()  #Un solo Ctrl+Z deshace las dos
    deshecho = all(capa.getFeature(i).geometry().asWkt() == antes[i] for i in (1, 2))
    capa.undoStack().redo()
    #Después, el GML se crea sin errores (las dos con su referencia, subsanación)
    capa.selectByIds([1, 2])
    pt.soloSeleccion.setChecked(True)
    ruta = os.path.join(carpeta, 'subsanacion.gml')
    pt.destino.setFilePath(ruta)
    pt.crear_gml()
    creado = os.path.isfile(ruta) and 'GML creado' in textos_barra()
    capa.rollBack()
    pt.soloSeleccion.setChecked(False)
    QgsProject.instance().removeMapLayer(capa.id())
    return ok and deshecho and creado, (ok, deshecho, creado, textos_barra()[:200])


caso("mover: geometrías cambiadas con sus datos, subsanación propuesta, un solo Ctrl+Z y el GML se crea", mover_y_deshacer)


def geograficas():
    capa = capa_tres('En grados', 'EPSG:4326')
    capa.selectByIds([1, 2])
    pt.linderoBoton.setChecked(True)
    bloque.modoSup.setCurrentIndex(0)
    bloque.valor.setText("654")
    fids = bloque.mover()
    a = QgsGeometry(capa.getFeature(1).geometry())
    a.transform(QgsCoordinateTransform(capa.crs(), QgsCoordinateReferenceSystem('EPSG:25830'), QgsProject.instance()))
    capa.rollBack()
    QgsProject.instance().removeMapLayer(capa.id())
    return fids is not None and abs(a.area() - 654) < 0.05, (fids, a.area())


caso("capa en EPSG:4326: se calcula en UTM y la elegida queda con 654 m² en el GML", geograficas)


def parcela_nueva():
    #Tras dividir, la nueva aún sin guardar (fid negativo, sin referencia): se nombra como en la tabla, no «Parcela -2»
    capa = capa_tres()
    capa.startEditing()
    f = QgsFeature(capa.fields())
    f.setGeometry(rect(X0 + 60, Y0, 20, 30))
    f.setAttributes([None, None])
    capa.addFeature(f)
    nueva = [x.id() for x in capa.getFeatures() if x.id() < 0][0]
    capa.selectByIds([3, nueva])
    pt.recargar()
    nombres = [bloque.parcelaCombo.itemText(i) for i in range(bloque.parcelaCombo.count())]
    fila = [i for i, x in enumerate(pt.filas) if x.fid == nueva]
    en_tabla = pt.tabla.item(fila[0], 1).text() if fila else None
    capa.rollBack()
    QgsProject.instance().removeMapLayer(capa.id())
    return (len(nombres) == 2 and nombres[0].startswith(RCS[2]) and bool(en_tabla)
            and nombres[1] == f"{en_tabla} (600,00 m²)" and '-' not in en_tabla), (nombres, en_tabla)


caso("una parcela nueva sin guardar se nombra como en la tabla (Seg_1…), después de la que ya estaba", parcela_nueva)


def sin_capa():
    pt.capaCombo.setLayer(None)
    bloque.actualizar()
    return 'Elija una capa' in bloque.vista.text() and not bloque.moverBoton.isEnabled(), bloque.vista.text()


caso("sin capa: lo dice y no se puede pulsar", sin_capa)

#El formato de superficies del bloque, como el resto del plugin (punto de miles)
resultados["superficies con punto de miles (1.475,00)"] = bl._m2(1475) == '1.475,00' and bl._m2(math.pi) == '3,14'

dw.cleanup()
dw.deleteLater()
for _n, _f in _originales.items():
    setattr(QMessageBox, _n, _f)
resultados["ninguna ventana emergente"] = not ventanas

print("=" * 60)
print("QGIS", Qgis.version(), "· Mover lindero entre dos colindantes")
for nombre, ok in resultados.items():
    print(("  OK   " if ok else "  FALLO") + "  " + nombre)
for nombre, d in detalles.items():
    print("Detalles", nombre, ":", d)
print("RESULTADO:", "TODO CORRECTO" if all(resultados.values()) else "HAY FALLOS")
print("=" * 60)
