"""
Bloque de firma del informe de superficies y coordenadas (petición del 30/12/2026, maqueta aprobada): apartado «Firma»
al final, con la frase de las coordenadas, el lugar y la fecha, y el espacio para firmar.

Se comprueba: sin la casilla no hay apartado; con ella sale numerado como los demás y en el índice; la fecha en letra
(todos los meses); sin lugar, «A 30 de diciembre…»; sin autor, la línea para firmar en blanco; el texto del usuario va
escapado (< & " y comillas); solo el nombre del GML, no su ruta; el HTML sigue bien formado; y en la utilidad 7, la casilla
activa los campos, los tres se recuerdan y el informe escrito lleva la firma. Sin internet.

Uso: tools\\probar.bat firma_test.py

copyright : (C) 2026 by Francisco Gómez Losada
license   : GNU GPL v2 or later
"""
import datetime
import os
import tempfile
import traceback
from html.parser import HTMLParser

import qgis.utils
from qgis.core import Qgis, QgsGeometry, QgsSettings
from qgis.PyQt.QtWidgets import QMessageBox

import catastral_gml_tools.catastral_gml_tools_dockwidget as dock_module  # noqa: E402
from catastral_gml_tools.core import gml_lector as gl  # noqa: E402
from catastral_gml_tools.core import gml_parcela as gp  # noqa: E402
from catastral_gml_tools.core import superficies as su  # noqa: E402
from catastral_gml_tools.gui import pestana_utilidades as pu  # noqa: E402

ventanas = []
_originales = {n: getattr(QMessageBox, n) for n in ('warning', 'information', 'critical', 'question')}
for _n in _originales:
    setattr(QMessageBox, _n, lambda *a, **k: ventanas.append(a))

resultados, detalles = {}, {}
carpeta = tempfile.mkdtemp(prefix='cgt firma ñ_')
X0, Y0 = 421500.0, 4070500.0
AHORA = datetime.datetime(2026, 12, 30, 10, 15)
CLAVES = (pu.CLAVE_AUTOR, pu.CLAVE_FIRMA, pu.CLAVE_TITULACION, pu.CLAVE_LUGAR)
guardado = {c: QgsSettings().value(c, None) for c in CLAVES}


def comprobar(nombre, condicion, detalle=''):
    resultados[nombre] = bool(condicion)
    if not condicion and detalle:
        detalles[nombre] = detalle


class Comprobador(HTMLParser):
    """Etiquetas abiertas y cerradas en orden (las vacías de HTML no cuentan)."""
    VACIAS = {'br', 'meta', 'img', 'input', 'hr', 'link', 'path', 'circle', 'rect', 'line', 'polyline', 'polygon', 'text',
              'image', 'stop'}

    def __init__(self):
        super().__init__()
        self.pila, self.errores = [], []

    def handle_starttag(self, tag, attrs):
        if tag not in self.VACIAS:
            self.pila.append(tag)

    def handle_startendtag(self, tag, attrs):
        pass

    def handle_endtag(self, tag):
        if tag in self.VACIAS:
            return
        if not self.pila or self.pila[-1] != tag:
            self.errores.append((tag, self.pila[-3:]))
        else:
            self.pila.pop()


def bien_formado(texto):
    c = Comprobador()
    c.feed(texto)
    return not c.errores and not c.pila, (c.errores[:3], c.pila[-3:])


def rect(x, y, w, h):
    return QgsGeometry.fromWkt(f"POLYGON(({x} {y}, {x} {y + h}, {x + w} {y + h}, {x + w} {y}, {x} {y}))")


try:
    ruta = os.path.join(carpeta, 'segregación con espacios.gml')
    gp.escribir(ruta, [gp.ParcelaGML('Seg_1', gp.LOCAL, rect(X0, Y0, 20, 30)),
                       gp.ParcelaGML('Seg_2', gp.LOCAL, rect(X0 + 20, Y0, 15, 30))], 25830)
    lectura = gl.leer(ruta)
    lista = su.fichas(lectura)

    sin = su.html(lectura, ruta, lista, autor='Ana Pérez', ahora=AHORA)
    comprobar("sin la casilla no hay apartado «Firma»", 'Firma</h2>' not in sin and 'class="firma"' not in sin)

    con = su.html(lectura, ruta, lista, autor='Ana Pérez', ahora=AHORA,
                  firma={'titulacion': 'Geógrafa · Colegiada nº 123', 'lugar': 'Nerja'})
    comprobar("con la casilla: apartado numerado «Firma» al final y en el índice",
              '<span class="num">' in con and 'Firma</h2>' in con and con.rfind('Firma</h2>') > con.rfind('Parcelas</h2>')
              and '. Firma</a>' in con, con[con.find('<nav'):con.find('</nav>')][:400])
    comprobar("lugar y fecha en letra: «En Nerja, a 30 de diciembre de 2026»", 'En Nerja, a 30 de diciembre de 2026' in con)
    comprobar("«Fdo.:» con el autor y la titulación debajo", 'Fdo.: Ana Pérez' in con and 'Geógrafa · Colegiada nº 123' in con)
    comprobar("la frase cita el SRC y solo el nombre del GML, no la ruta",
              'EPSG:25830' in con and '<code>segregación con espacios.gml</code>' in con and carpeta not in con)
    comprobar("aviso de documento no oficial en la firma", 'no sustituye al informe de validación gráfica' in con)
    comprobar("el HTML con firma sigue bien formado", *bien_formado(con))

    sin_lugar = su.html(lectura, ruta, lista, autor='', ahora=AHORA, firma={'titulacion': '', 'lugar': '  '})
    comprobar("sin lugar: «A 30 de diciembre de 2026»; sin autor: línea en blanco; sin titulación, nada debajo",
              '<div>A 30 de diciembre de 2026</div>' in sin_lugar and 'Fdo.: &nbsp;' in sin_lugar
              and '<br><span class="meta">' not in sin_lugar.split('class="firma"')[1])
    raro = su.html(lectura, ruta, lista, autor='<b>Ana</b> & "Cía"', ahora=AHORA,
                   firma={'titulacion': "Ing. <i>T</i> 'x'", 'lugar': '<script>alert(1)</script>'})
    comprobar("el texto del usuario va escapado (sin etiquetas ni scripts)",
              '<script>' not in raro and '&lt;script&gt;' in raro and '&lt;b&gt;Ana&lt;/b&gt; &amp; &quot;Cía&quot;' in raro
              and '&lt;i&gt;T&lt;/i&gt;' in raro and bien_formado(raro)[0], raro[raro.find('class="firma"'):][:400])
    meses = [su.fecha_larga(datetime.date(2026, m, 1)) for m in range(1, 13)]
    comprobar("los doce meses en castellano", meses[0] == '1 de enero de 2026' and meses[8] == '1 de septiembre de 2026'
              and meses[11] == '1 de diciembre de 2026', meses)

    #Utilidad 7 del panel
    for c in CLAVES:
        QgsSettings().remove(c)
    dw = dock_module.CatastralGMLToolsDockWidget(qgis.utils.iface)
    ut = dw.pestanaUtilidades
    comprobar("panel: la casilla empieza desmarcada y los campos desactivados", not ut.firma.isChecked()
              and not ut.titulacion.isEnabled() and not ut.lugar.isEnabled() and ut.datos_firma() is None)
    ut.firma.setChecked(True)
    comprobar("al marcarla se activan Titulación y Lugar", ut.titulacion.isEnabled() and ut.lugar.isEnabled())
    ut.autor.setText('Ana Pérez')
    ut.titulacion.setText('Geógrafa')
    ut.lugar.setText('Nerja')
    ut.origenSup.setFilePath(ruta)
    ut.colindantes.setChecked(False)
    ut.ortofoto.setChecked(False)
    ut.crear_informe(segundo_plano=False)
    destino = su.ruta_por_defecto(ruta)
    texto = open(destino, encoding='utf-8').read() if os.path.isfile(destino) else ''
    comprobar("el informe escrito desde el panel lleva la firma con lo escrito",
              'Firma</h2>' in texto and 'En Nerja, a ' in texto and 'Fdo.: Ana Pérez' in texto, destino)
    comprobar("la casilla, la titulación y el lugar se recuerdan", QgsSettings().value(pu.CLAVE_FIRMA, False, type=bool) is True
              and QgsSettings().value(pu.CLAVE_TITULACION, '') == 'Geógrafa' and QgsSettings().value(pu.CLAVE_LUGAR, '') == 'Nerja')
    dw.cleanup()
    dw.deleteLater()
    dw2 = dock_module.CatastralGMLToolsDockWidget(qgis.utils.iface)
    ut2 = dw2.pestanaUtilidades
    comprobar("al abrir otra vez el panel, vuelven con lo recordado", ut2.firma.isChecked() and ut2.titulacion.text() == 'Geógrafa'
              and ut2.lugar.text() == 'Nerja' and ut2.titulacion.isEnabled())
    ut2.firma.setChecked(False)
    comprobar("desmarcada: sin datos de firma aunque los campos tengan texto", ut2.datos_firma() is None)
    dw2.cleanup()
    dw2.deleteLater()
except Exception:  # noqa: BLE001
    resultados["sin excepciones"] = False
    detalles["excepción"] = traceback.format_exc()[-1500:]
finally:
    for c, v in guardado.items():
        if v is None:
            QgsSettings().remove(c)
        else:
            QgsSettings().setValue(c, v)

for _n, _f in _originales.items():
    setattr(QMessageBox, _n, _f)
resultados["ninguna ventana emergente"] = not ventanas

print("=" * 60)
print("QGIS", Qgis.version(), "· Bloque de firma del informe de superficies")
for nombre, ok in resultados.items():
    print(("  OK   " if ok else "  FALLO") + "  " + nombre)
for nombre, d in detalles.items():
    print("Detalles", nombre, ":", d)
print("RESULTADO:", "TODO CORRECTO" if all(resultados.values()) else "HAY FALLOS")
print("=" * 60)
