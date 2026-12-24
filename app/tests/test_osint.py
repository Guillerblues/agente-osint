"""Ejecutar desde la raíz: python -m unittest discover -s app/tests"""
import contextlib
import importlib.util
import io
import json
import math
import os
import sqlite3
import struct
import sys
import tempfile
import threading
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PIL import Image, ImageDraw, TiffImagePlugin  # noqa: E402

import examen  # noqa: E402
import expediente as ex  # noqa: E402
import imagen  # noqa: E402
import osint  # noqa: E402
import plano  # noqa: E402

R = TiffImagePlugin.IFDRational


def foto(ruta, gps=True, orientacion=1, color="navy", calidad=95):
    img = Image.new("RGB", (400, 200), "white")
    d = ImageDraw.Draw(img)
    d.rectangle((0, 0, 99, 99), fill=color)
    d.ellipse((200, 50, 380, 190), fill="orange")
    exif = Image.Exif()
    exif[0x0112] = orientacion
    exif.get_ifd(0x8769)[0x9003] = "2024:05:01 10:20:30"
    if gps:
        exif.get_ifd(0x8825).update({1: "N", 2: (R(40), R(30), R(0)), 3: "W", 4: (R(3), R(45), R(0))})
    img.save(ruta, exif=exif, quality=calidad)
    return ruta


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.tmp = Path(t.name)
        p = mock.patch.dict(os.environ, {"OSINT_EXPEDIENTES": str(self.tmp / "exp"),
                                         "OSINT_EXAMEN": str(self.tmp / "examen")})
        p.start()
        os.environ.pop("OSINT_MODELO", None)        # Se restaura al terminar
        self.addCleanup(p.stop)
        p = mock.patch.object(ex, "MANIFIESTO_S0", self.tmp / "manifiesto-s0.csv")
        p.start()
        self.addCleanup(p.stop)

    def cli(self, *args, codigo=0):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            r = osint.main([str(a) for a in args])
        self.assertEqual(r, codigo, out.getvalue() + err.getvalue())
        return out.getvalue() + err.getvalue()

    def caso(self, permiso="si", **k):
        self.cli("nuevo", "Plaza ñ", "--pregunta", "¿Dónde es?")
        self.foto = foto(self.tmp / "a.jpg", **k)
        self.cli("incorporar", "plaza", self.foto, "--origen", "propia", "--permiso-modelo", permiso)
        return ex.Expediente.abrir("plaza")

    def fuente(self, *extra):
        return self.cli("fuente", "plaza", "--url", "https://example.org/a", "--titulo", "Ficha",
                        "--dice", "Describe la plaza", *extra)

    def segunda(self, veredicto, *extra, codigo=0):
        return self.cli("segunda-revision", "plaza", "A1", "--veredicto", veredicto, "--impresion", "Una plaza",
                        "--motivo", "Comparé la torre", "--modelo", "modelo-y", *extra, codigo=codigo)

    def contraste(self):
        for t in ("La plaza", "Otra plaza"):
            self.cli("hipotesis", "plaza", t, "--distingue", "la torre")
        self.cli("descartar", "plaza", "H2", "--cita", "E1: no hay torre")

    def afirmar(self, dictamen, *extra, codigo=0):
        return self.cli("afirmar", "plaza", "--dimension", "lugar", "--texto", "Es la plaza",
                        "--dictamen", dictamen, "--cambiaria", "Otra vista", *extra, codigo=codigo)


class Material(Base):
    def test_conserva_original_y_detecta_cambios(self):
        e = self.caso()
        copia = e.ruta(e.pieza("E1"))
        self.assertEqual(copia.read_bytes(), self.foto.read_bytes())
        self.cli("verificar", "plaza")
        os.chmod(copia, 0o600)
        copia.write_bytes(b"otro")
        self.assertIn("ha cambiado", self.cli("verificar", "plaza", codigo=1))

    def test_copia_identica_no_es_otra_prueba(self):
        self.caso()
        self.assertIn("idéntico a E1", self.cli("incorporar", "plaza", self.foto, "--origen", "web",
                                                "--permiso-modelo", "no"))
        self.assertEqual(len(ex.Expediente.abrir("plaza").datos["evidencias"]), 1)

    def test_metadatos(self):
        self.caso()
        self.cli("inspeccionar", "plaza", "E1")
        r = ex.Expediente.abrir("plaza").pieza("E1")["inspeccion"]
        self.assertEqual(r["gps"], {"lat": 40.5, "lon": -3.75})
        self.assertEqual(r["fechas_declaradas"], {"DateTimeOriginal": "2024:05:01 10:20:30"})

    def test_sin_gps_no_inventa(self):
        self.caso(gps=False)
        self.cli("inspeccionar", "plaza", "E1")
        self.assertIsNone(ex.Expediente.abrir("plaza").pieza("E1")["inspeccion"]["gps"])

    def test_gps_corrupto(self):
        self.assertIsNone(imagen._grados((R(40), R(0, 0), R(0)), "N"))
        self.assertIsNone(imagen._grados(None, "N"))

    def test_formato_desconocido_se_conserva(self):
        self.caso()
        raro = self.tmp / "x.heic"
        raro.write_bytes(b"no es una imagen")
        self.cli("incorporar", "plaza", raro, "--origen", "propia", "--permiso-modelo", "si")
        self.assertIn("no admitido", self.cli("inspeccionar", "plaza", "E2", codigo=2))
        self.cli("verificar", "plaza")

    def test_recompresion_sugiere_parecido(self):
        self.caso()
        self.cli("inspeccionar", "plaza", "E1")
        b = foto(self.tmp / "b.jpg", calidad=30)
        self.cli("incorporar", "plaza", b, "--origen", "web", "--permiso-modelo", "si")
        self.assertIn("Posible parecido con E1", self.cli("inspeccionar", "plaza", "E2"))

    def test_copia_para_ver_sin_metadatos_y_orientada(self):
        self.caso(orientacion=6)
        self.cli("ver", "plaza", "E1")
        self.cli("ver", "plaza", "E1", "--recorte", "0,0,50,60")
        e = ex.Expediente.abrir("plaza")
        with Image.open(e.ruta(e.pieza("D1"))) as i:
            self.assertEqual(i.size, (200, 400))
            self.assertFalse(i.getexif())
        self.assertEqual(e.pieza("D2")["operacion"]["tamano"], [50, 60])
        self.cli("ver", "plaza", "E1", "--recorte", "180,0,50,60", codigo=2)


class Permisos(Base):
    def test_sin_permiso_no_muestra_nada(self):
        self.caso(permiso="no")
        t = self.cli("inspeccionar", "plaza", "E1") + self.cli("retomar", "plaza")
        self.assertNotIn("40.5", t)
        self.assertNotIn("2024:05:01", t)
        self.cli("ver", "plaza", "E1", codigo=2)
        self.assertEqual(ex.Expediente.abrir("plaza").datos["derivados"], [])

    def test_s0_no_admite_envio(self):
        self.cli("nuevo", "s", "--pregunta", "p")
        f = foto(self.tmp / "s0.jpg")
        m = self.tmp / "m.csv"
        m.write_text(f"ruta_relativa;bytes;sha256\nx;1;{ex.sha256(f)}\n", "utf-8-sig")
        with mock.patch.object(ex, "MANIFIESTO_S0", m):
            self.assertIn("no se envían", self.cli("incorporar", "s", f, "--origen", "o",
                                              "--permiso-modelo", "si", codigo=2))


class Dictamenes(Base):
    def test_exige_respaldo(self):
        self.caso()
        self.afirmar("baja", codigo=2)
        self.afirmar("indeterminado")
        self.afirmar("baja", "--apoya", "E1", codigo=2)
        self.afirmar("baja", "--apoya", "E9: algo", codigo=2)

    def test_confirmado_exige_origenes_independientes(self):
        self.caso()
        self.cli("ver", "plaza", "E1")
        self.fuente("--deriva-de", "E1")
        mismos = ("--apoya", "E1: rótulo", "--apoya", "D1: recorte", "--apoya", "F1: republicación")
        self.assertIn("solo hay 1", self.afirmar("confirmado", *mismos, codigo=2))
        self.fuente()
        self.contraste()
        self.afirmar("confirmado", "--apoya", "E1: rótulo", "--apoya", "F2: ficha oficial")

    def test_coordenadas_con_radio_y_tipo(self):
        self.caso()
        c = ("--apoya", "E1: rótulo", "--coordenadas=40.4,-3.7")
        self.afirmar("media", *c, codigo=2)
        self.afirmar("media", *c, "--radio", "50", codigo=2)
        self.afirmar("media", *c, "--radio", "nan", "--punto", "zona", codigo=2)
        self.afirmar("media", *c, "--radio", "50", "--punto", "zona")
        self.assertIn("radio de 50 m", self.cli("retomar", "plaza"))

    def test_el_calculo_propio_se_cita_sin_sumar_un_origen(self):
        self.caso()
        self.contraste()
        self.fuente()
        originales = ("--apoya", "E1: rótulo", "--apoya", "F1: ficha oficial")
        self.afirmar("confirmado", *originales)
        anterior = ex.Expediente.abrir("plaza").pieza("A1")["versiones"][0]

        self.fuente("--calculo-propio", "--deriva-de", "E1")
        calculo = ("--apoya", "F2: coincide el perfil calculado")
        self.assertIn("solo hay 0", self.afirmar("confirmado", *calculo, codigo=2))
        self.assertIn("solo hay 1", self.afirmar("confirmado", "--apoya", "E1: rótulo", *calculo, codigo=2))
        self.afirmar("confirmado", *originales, *calculo)
        e = ex.Expediente.abrir("plaza")
        self.assertNotIn("calculo_propio", e.pieza("F1"))
        self.assertEqual(e.pieza("A2")["versiones"][0]["origenes_independientes"], ["E1", "F1"])
        self.assertEqual(e.pieza("A1")["versiones"][0], anterior)
        self.assertIn("Cálculo propio", self.cli("retomar", "plaza"))

    def test_el_calculo_propio_puede_registrarse_sin_enlace(self):
        self.caso()
        datos = ("fuente", "plaza", "--titulo", "Perfil", "--dice", "Coincide la ladera")
        self.cli(*datos, codigo=2)
        self.cli(*datos, "--calculo-propio")
        self.afirmar("media", "--apoya", "F1: coincide la ladera")
        self.assertEqual(ex.Expediente.abrir("plaza").pieza("A1")["versiones"][0]["origenes_independientes"], [])
        self.assertIn("F1. coincide la ladera", self.cli("retomar", "plaza"))
        self.assertIn("F1", self.cli("buscar", "Perfil"))

    def test_revision_conserva_el_anterior(self):
        self.caso()
        self.afirmar("media", "--apoya", "E1: rótulo", "--coordenadas=1,2", "--radio", "9", "--punto", "camara")
        self.cli("revisar", "plaza", "A1", "--dictamen", "baja", "--motivo", "Hay otra igual",
                 "--contra", "E1: falta la torre")
        a = ex.Expediente.abrir("plaza").pieza("A1")
        self.assertEqual([v["dictamen"] for v in a["versiones"]], ["media", "baja"])
        self.assertIsNone(a["versiones"][1]["punto"])
        self.assertEqual(len(a["versiones"][1]["apoya"]), 1)


    def test_el_contexto_no_cuenta_como_prueba(self):
        self.caso()
        self.fuente()
        self.assertIn("solo hay 1", self.afirmar("confirmado", "--apoya", "E1: rótulo",
                                                 "--contexto", "F1: un mapa", codigo=2))
        self.afirmar("baja", "--contexto", "F1: un mapa", codigo=2)
        self.afirmar("media", "--apoya", "E1: rótulo", "--contexto", "F1: un mapa")
        self.assertIn("No cuenta como prueba", self.cli("retomar", "plaza"))

    def test_revisar_sustituye_las_citas_que_se_indican(self):
        self.caso()
        self.afirmar("media", "--apoya", "E1: viejo", "--contra", "E1: duda")
        r = ("revisar", "plaza", "A1", "--dictamen", "media", "--motivo", "m")
        self.cli(*r, "--apoya", "E1: nuevo")
        self.cli(*r, "--sin-contra", "--contra", "E1: otra", codigo=2)
        self.cli(*r, "--sin-contra")
        v = ex.Expediente.abrir("plaza").pieza("A1")["versiones"]
        self.assertEqual([c["detalle"] for c in v[1]["apoya"]], ["nuevo"])
        self.assertEqual([c["detalle"] for c in v[1]["contra"]], ["duda"])
        self.assertEqual((len(v[2]["apoya"]), v[2]["contra"]), (1, []))
        self.assertEqual(v[0]["apoya"][0]["detalle"], "viejo")


class Metodo(Base):
    def test_fuente_avisa_hasta_registrar_dos_lugares_sin_bloquear(self):
        e = self.caso()
        orden = f'python app/osint.py hipotesis {e.datos["id"]} "..." --distingue "..."'
        self.assertIn(orden, self.fuente())
        self.cli("hipotesis", "plaza", "La plaza", "--distingue", "la torre")
        self.assertIn(orden, self.fuente())
        self.cli("hipotesis", "plaza", "Otra plaza", "--distingue", "la entrada")
        self.assertEqual(self.fuente().strip(), "F3 registrada.")

    def test_fuente_sin_aviso_cuando_solo_consta_otra_dimension(self):
        self.cli("nuevo", "Plaza ñ", "--pregunta", "¿Cuándo se publicó?")
        self.cli("hipotesis", "plaza", "En mayo", "--dimension", "fecha", "--distingue", "la edición")
        self.assertEqual(self.fuente().strip(), "F1 registrada.")

    def test_un_lugar_con_confianza_exige_descartar_otro(self):
        self.caso()
        prueba = ("--apoya", "E1: rótulo")
        self.afirmar("media", *prueba)
        self.assertIn("dos hipótesis", self.afirmar("alta", *prueba, codigo=2))
        self.cli("hipotesis", "plaza", "La plaza", "--distingue", "la torre")
        self.cli("hipotesis", "plaza", "Otra", "--distingue", "la fuente")
        self.assertIn("H1, H2", self.afirmar("alta", *prueba, codigo=2))
        self.cli("descartar", "plaza", "H2", "--cita", "sin referencia", codigo=2)
        self.cli("descartar", "plaza", "H2", "--cita", "E1: no hay fuente")
        self.afirmar("alta", *prueba)
        self.cli("reabrir", "plaza", "H2", "--motivo", "La fuente se retiró")
        self.afirmar("alta", *prueba, codigo=2)
        self.cli("revisar", "plaza", "A2", "--dictamen", "alta", "--motivo", "m", codigo=2)

    def test_siguiente_no_da_por_vista_una_foto_sin_permiso(self):
        self.caso(permiso="no")
        t = self.cli("siguiente", "plaza")
        self.assertIn("[-] 3. Mirar la foto: ninguna tiene permiso", t)
        self.assertNotIn("osint.py ver", t)

    def test_un_texto_no_atasca_los_pasos_de_las_fotos(self):
        self.caso()
        nota = self.tmp / "nota.txt"
        nota.write_text("La plaza es la de abajo", "utf-8")
        self.cli("incorporar", "plaza", nota, "--origen", "Mensaje del autor", "--permiso-modelo", "si")
        self.assertNotIn("E2", self.cli("siguiente", "plaza"))

    def test_siguiente_guia_hasta_el_final(self):
        self.cli("nuevo", "Plaza ñ", "--pregunta", "¿Dónde es?")
        self.assertIn("Siguiente: python app/osint.py incorporar", self.cli("siguiente", "plaza"))
        self.cli("incorporar", "plaza", foto(self.tmp / "a.jpg"), "--origen", "propia", "--permiso-modelo", "si")
        self.assertIn("osint.py inspeccionar", self.cli("siguiente", "plaza"))
        self.cli("inspeccionar", "plaza", "E1")
        self.cli("ver", "plaza", "E1")
        self.assertIn("osint.py hipotesis", self.cli("siguiente", "plaza"))
        self.cli("hipotesis", "plaza", "La plaza", "--distingue", "la torre")
        self.cli("hipotesis", "plaza", "Otra", "--distingue", "la fuente")
        self.fuente()
        self.assertIn("osint.py descartar", self.cli("siguiente", "plaza"))
        self.cli("descartar", "plaza", "H2", "--cita", "F1: no hay fuente")
        self.afirmar("alta", "--apoya", "E1: rótulo", "--contra", "E1: de noche", "--modelo", "modelo-x")
        self.cli("afirmar", "plaza", "--dimension", "fecha", "--texto", "Sin datos", "--dictamen", "indeterminado",
                 "--cambiaria", "El original")
        self.assertIn("osint.py segunda-revision", self.cli("siguiente", "plaza"))
        self.segunda("con-dudas", "--cita", "E1: hay otra torre")
        self.assertIn("osint.py revisar", self.cli("siguiente", "plaza"))
        r = ("revisar", "plaza", "A1", "--motivo", "Esa torre es más baja", "--modelo", "modelo-x", "--dictamen")
        self.cli(*r, "media")
        self.segunda("con-dudas", "--cita", "E1: hay otra torre")
        self.assertIn("osint.py informe", self.cli("siguiente", "plaza"))
        self.cli(*r, "alta")
        self.cli("informe", "plaza")
        self.assertIn("osint.py resultado", self.cli("siguiente", "plaza"))
        self.cli("resultado", "plaza", "A1", "--acierto", "si", "--segun", "usuario", "--nota", "lo dice")
        self.assertIn("completo", self.cli("siguiente", "plaza"))

    def test_segunda_revision_es_de_otro_modelo_y_no_cambia_el_dictamen(self):
        self.caso()
        self.afirmar("media", "--apoya", "E1: rótulo")
        self.assertIn("No consta", self.segunda("se-sostiene", codigo=2))
        self.cli("revisar", "plaza", "A1", "--dictamen", "media", "--motivo", "m", "--modelo", "Modelo-Y")
        self.assertIn("otro modelo", self.segunda("se-sostiene", codigo=2))
        self.cli("revisar", "plaza", "A1", "--dictamen", "media", "--motivo", "m", "--modelo", "modelo-x")
        self.assertIn("exige una cita", self.segunda("no-se-sostiene", codigo=2))
        self.assertIn("se imprime", self.segunda("se-sostiene", "--motivo", "x" * 400, codigo=2))
        self.segunda("no-se-sostiene", "--cita", "E1: no hay torre", "--alternativa", "La otra")
        a = ex.Expediente.abrir("plaza").pieza("A1")
        self.assertEqual((len(a["versiones"]), a["versiones"][-1]["dictamen"], a["revisiones"][0]["version"]), (3, "media", 3))
        self.assertIn("Propone: La otra", self.cli("retomar", "plaza"))
        self.cli("resultado", "plaza", "A1", "--acierto", "no", "--segun", "usuario", "--nota", "era otra")
        self.assertIn("no-se-sostiene: 0 aciertos, 0 a medias, 1 fallos", self.cli("evaluar"))

    def test_resultado_juzga_la_version_y_mide_el_error(self):
        self.caso()
        self.assertIn("Aún no hay", self.cli("evaluar"))
        with mock.patch.dict(os.environ, {"OSINT_MODELO": "modelo-x"}):
            self.afirmar("media", "--apoya", "E1: rótulo", "--coordenadas=40,-3", "--radio", "50", "--punto", "camara")
        self.assertIn("no consta", self.cli("revisar", "plaza", "A1", "--dictamen", "baja", "--motivo", "dudas"))
        self.cli("revisar", "plaza", "A1", "--dictamen", "baja", "--motivo", "m", "--modelo", "modelo-y")
        self.assertEqual(ex.Expediente.abrir("plaza").pieza("A1")["versiones"][-1]["modelo"], "modelo-y")
        r = ("resultado", "plaza", "A1", "--acierto", "no", "--segun", "usuario", "--nota", "era otra")
        self.cli(*r, "--coordenadas=40.001,-3", codigo=2)
        self.assertIn("111", self.cli(*r, "--version", "1", "--coordenadas=40.001,-3"))
        self.cli(*r, "--version", "4", codigo=2)
        t = self.cli("evaluar")
        for x in ("media: 0 aciertos, 0 a medias, 1 fallos", "modelo-x", "margen declarado: 0 de 1", "Muestra pequeña"):
            self.assertIn(x, t)
        self.assertEqual(json.loads(self.cli("evaluar", "--json"))["filas"][0]["acierto"], "no")
        # Acertar después de saber la respuesta no borra el fallo de la primera versión.
        self.cli("resultado", "plaza", "A1", "--acierto", "si", "--segun", "usuario", "--nota", "corregido", "--version", "3")
        self.assertIn("La versión 3 de 3 acertó. corregido", self.cli("retomar", "plaza"))
        self.assertEqual(json.loads(self.cli("evaluar", "--json"))["filas"][0]["acierto"], "no")
        self.afirmar("indeterminado")
        self.cli("resultado", "plaza", "A2", "--acierto", "si", "--segun", "usuario", "--nota", "x", codigo=2)


class Examen(Base):
    def test_copias_sin_pistas_y_repartidas(self):
        self.assertIn("No hay fotos", self.cli("examen"))
        r = self.tmp / "examen"
        for i in range(4):
            img = Image.effect_noise((90, 60), 90 + i).convert("RGB")
            exif = Image.Exif()
            exif[0x0112] = 6
            exif[0x010E] = "Bajo la torre"
            exif.get_ifd(0x8825).update({1: "N", 2: (R(40), R(30), R(0)), 3: "W", 4: (R(3), R(45), R(0))})
            img.save(r / "entrada" / f"Plaza secreta {i}.jpg", exif=exif, comment=b"Plaza secreta", quality=95)
        (r / "entrada" / "Playa secreta.heic").write_bytes(b"no")
        t = self.cli("examen")
        self.assertIn("Fotos nuevas: 4", t)
        self.assertIn("Sin leer: 1 (heic)", t)
        self.assertNotIn("secreta", t)
        copias = [p for g in examen.GRUPOS for p in (r / g).iterdir()]
        self.assertEqual([len(list((r / g).iterdir())) for g in examen.GRUPOS], [2, 2])
        for p in copias:
            self.assertRegex(p.name, r"^X\d\d\.jpg$")
            datos = p.read_bytes()
            for resto in (b"Exif", b"secreta", b"torre", b"http"):
                self.assertNotIn(resto, datos)
            with Image.open(p) as i:
                self.assertEqual((i.size, dict(i.getexif())), ((60, 90), {}))
        self.assertIn("Fotos nuevas: 0 · ya preparadas: 4", self.cli("examen"))
        # Una toma casi igual va al mismo grupo que la primera.
        fila = examen._leer_clave(r / "clave" / "clave.csv")[0]
        with Image.open(r / "entrada" / fila["archivo_original"]) as i:
            i.save(r / "entrada" / "otra.jpg", exif=i.getexif(), quality=80)
        self.cli("examen")
        self.assertEqual(examen._leer_clave(r / "clave" / "clave.csv")[-1]["grupo"], fila["grupo"])


@unittest.skipUnless(importlib.util.find_spec("pymupdf"), "Falta PyMuPDF")
class Visual(Base):
    def visual(self, *extra, codigo=0):
        return self.cli("informe-visual", "plaza", "--titulo", "Una plaza ñ", *extra, codigo=codigo)

    def marcar(self, tipo, coords, *extra, codigo=0):
        return self.cli("marcar", "plaza", "E1", "--tipo", tipo, "--coords", coords, *extra, codigo=codigo)

    def test_marcas_validas(self):
        self.caso()
        self.marcar("caja", "0,0,500,20", "--titulo", "fuera", codigo=2)
        self.marcar("caja", "0,0,20", "--titulo", "corta", codigo=2)
        self.marcar("caja", "0,0,20,20", codigo=2)
        self.marcar("punto", "5,5", "--titulo", "x", "--ampliar", codigo=2)
        self.marcar("punto", "5,5", "--titulo", "x")
        self.cli("desmarcar", "plaza", "M1")
        self.cli("desmarcar", "plaza", "M1", codigo=2)

    def test_apaisada_y_vertical_con_croquis_y_texto_largo(self):
        import pymupdf as fitz
        for orientacion in (1, 6):
            with self.subTest(orientacion=orientacion):
                self.setUp()
                self.caso(orientacion=orientacion)
                self.visual(codigo=2)
                for i in range(30):
                    self.cli("pendiente", "plaza", f"Comprobar {i} " + "palabra " * 30)
                self.afirmar("media", "--apoya", "E1: rótulo", "--coordenadas=40.4,-3.7", "--radio", "50",
                             "--punto", "zona")
                self.marcar("caja", "10,10,60,60", "--titulo", "Torre", "--ampliar")
                self.marcar("linea", "0,90,150,90", "--titulo", "Horizonte")
                mapa = self.tmp / "m.json"
                mapa.write_text(json.dumps({"elements": [{"tags": {"highway": "x"}, "geometry": [
                    {"lat": 40.4, "lon": -3.701}, {"lat": 40.401, "lon": -3.7}]}]}), "utf-8")
                self.visual("--mapa", mapa, "--hito", "Iglesia: 40.402,-3.7")
                carpeta = ex.Expediente.abrir("plaza").carpeta
                with fitz.open(carpeta / "informe-visual.pdf") as d:
                    t = "".join(p.get_text() for p in d)
                    self.assertGreater(len(d), 2)
                for x in ("Una plaza ñ", "Torre", "Iglesia", "40.4", "Comprobar 29", "OpenStreetMap"):
                    self.assertIn(x, t)
                with Image.open(carpeta / "informe-redes.png") as i:
                    self.assertEqual(i.size, (1080, 1350))
                self.visual("--mapa", self.foto, codigo=2)
                self.visual("--hito", "mal", codigo=2)

    def test_camara_recupera_una_posicion_conocida(self):
        real = {"lat": 40.4, "lon": -3.7, "rumbo": 30, "cabeceo": -8, "alabeo": 1, "focal": .77,
                "ancho": 900, "alto": 1600}
        _, grados = plano.metros(40.4, -3.7)

        def columna(e, n, y):
            a, b = -900, 1800
            for _ in range(50):
                m = (a + b) / 2
                menor = plano._vuelta(plano.rumbo_pixel(real, m, y) - math.atan2(e, n)) < 0
                a, b = (m, b) if menor else (a, m)
            return a, y
        esquinas = [(2, 20), (22, 26), (12, 45), (30, 40), (30, 70)]
        puntos = [(grados(*g), [columna(*g, 200), columna(*g, 900)]) for g in esquinas]
        c = plano.calcular(900, 1600, puntos)
        self.assertLess(math.hypot(*plano.metros(40.4, -3.7)[0](c["lat"], c["lon"])), 2)
        self.assertLess(abs(c["rumbo"] - 30), 1.5)
        with self.assertRaises(ex.ErrorUso):
            plano.calcular(900, 1600, puntos[:3])
        cruzados = [(a[0], b[1]) for a, b in zip(puntos, puntos[2:] + puntos[:2])]
        with self.assertRaises(ex.ErrorUso):
            plano.calcular(900, 1600, cruzados)

    def test_plano_con_camara_y_marcas(self):
        import pymupdf as fitz
        self.caso()
        self.afirmar("media", "--apoya", "E1: rótulo", "--coordenadas=40.4,-3.7", "--radio", "20", "--punto", "camara")
        self.marcar("caja", "60,10,30,60", "--titulo", "Torre")
        _, grados = plano.metros(40.4, -3.7)
        muro = [grados(*g) for g in ((-30, 30), (30, 30), (30, 40), (-30, 40), (-30, 30))]
        nodos = "".join(f'<node id="{i}" lat="{a}" lon="{b}"/>' for i, (a, b) in enumerate(muro[:4]))
        refs = "".join(f'<nd ref="{i}"/>' for i in (0, 1, 2, 3, 0))
        mapa = self.tmp / "m.osm"
        mapa.write_text(f'<osm>{nodos}<way id="9">{refs}</way><relation id="1"><member type="way" ref="9" role="outer"/>'
                        '<tag k="building" v="yes"/></relation></osm>', "utf-8")
        self.cli("situar", "plaza", "M1", "--mapa", mapa, codigo=2)
        self.assertIn("4: ", self.cli("plano", "plaza", "--mapa", mapa, "--centro=40.4,-3.7"))
        self.cli("camara", "plaza", "E1", "--esquina", "mal", codigo=2)
        with ex.Expediente.editar("plaza") as e:
            ancho, alto = imagen.tamano(e.ruta(e.evidencia("E1")))
            e.fijar_camara("E1", {"lat": 40.4, "lon": -3.7, "rumbo": 0, "cabeceo": 0, "alabeo": 0, "focal": .75,
                                  "angulo": 60, "margen_m": 5, "margen_rumbo": 2, "ancho": ancho, "alto": alto,
                                  "esquinas": 4})
        self.assertIn("situada", self.cli("situar", "plaza", "M1", "--mapa", mapa))
        self.assertAlmostEqual(plano.metros(40.4, -3.7)[0](
            *(ex.Expediente.abrir("plaza").pieza("M1")["mapa"][k] for k in ("lat", "lon")))[1], 30, delta=.2)
        self.assertIn("informe-mapa.png", self.visual("--mapa", mapa))
        with fitz.open(ex.Expediente.abrir("plaza").carpeta / "informe-visual.pdf") as d:
            self.assertIn("El punto azul es la cámara", " ".join("".join(p.get_text() for p in d).split()))

    def test_camara_sin_edificios(self):
        import pymupdf as fitz
        self.caso()
        self.afirmar("media", "--apoya", "E1: perfil", "--coordenadas=40.4,-3.7", "--radio", "20", "--punto", "camara")
        self.cli("camara", "plaza", "E1", codigo=2)
        fija = ("camara", "plaza", "E1", "--fija=40.4,-3.7", "--angulo", "60", "--margen", "15")
        self.cli(*fija, "--rumbo", "90", codigo=2)
        self.cli(*fija, "--rumbo", "400", "--metodo", "relieve", codigo=2)
        self.cli(*fija, "--rumbo", "90", "--metodo", "Se halló con el perfil del relieve")
        cam = ex.Expediente.abrir("plaza").datos["camaras"]["E1"]
        for x, rumbo in ((0, 60), (cam["ancho"] / 2, 90), (cam["ancho"], 120)):
            self.assertAlmostEqual(math.degrees(plano.rumbo_pixel(cam, x, cam["alto"] / 2)), rumbo, delta=.1)
        mapa = self.tmp / "m.osm"
        mapa.write_text('<osm><node id="1" lat="40.4001" lon="-3.6999"/><node id="2" lat="40.3999" lon="-3.6999"/>'
                        '<way id="9"><nd ref="1"/><nd ref="2"/><tag k="natural" v="coastline"/></way></osm>', "utf-8")
        self.visual("--mapa", mapa)
        with fitz.open(ex.Expediente.abrir("plaza").carpeta / "informe-visual.pdf") as d:
            s = " ".join("".join(p.get_text() for p in d).split())
        self.assertIn("perfil del relieve", s)
        self.assertNotIn("esquinas de edificios", s)

    def test_lamina_con_foto_y_plano_juntos(self):
        import pymupdf as fitz
        for orientacion in (1, 6):
            with self.subTest(orientacion=orientacion):
                self.setUp()
                self.caso(orientacion=orientacion)
                self.afirmar("media", "--apoya", "E1: perfil", "--coordenadas=40.4,-3.7", "--radio", "20",
                             "--punto", "camara")
                self.afirmar("media", "--apoya", "E1: luz baja", "--dimension", "fecha", "--texto", "Una tarde de enero")
                self.marcar("caja", "10,10,30,30", "--titulo", "Monte", "--detalle", "Al fondo")
                self.marcar("caja", "50,50,30,30", "--titulo", "Roca")
                self.cli("situar", "plaza", "M1", "--lejos", codigo=2)
                self.cli("camara", "plaza", "E1", "--fija=40.4,-3.7", "--angulo", "60", "--margen", "15", "--rumbo", "90",
                         "--metodo", "Con el relieve")
                self.cli("situar", "plaza", "M1", "--lejos", "--coordenadas=40.4,-3.6995", codigo=2)
                self.cli("situar", "plaza", "M1", "--lejos")
                self.cli("situar", "plaza", "M2", "--coordenadas=40.4,-3.6995")
                mapa = self.tmp / "m.osm"
                mapa.write_text('<osm><node id="1" lat="40.401" lon="-3.6999"/><node id="2" lat="40.399" lon="-3.6999"/>'
                                '<way id="9"><nd ref="1"/><nd ref="2"/><tag k="highway" v="path"/></way></osm>', "utf-8")
                aerea = self.tmp / "aerea.png"
                Image.new("RGB", (400, 400), (0, 90, 0)).save(aerea)
                fondo = ("--mapa", mapa, "--aerea", aerea)
                self.visual(*fondo, codigo=2)
                corta = self.visual(*fondo, "--limites=-3.6999,40.3999,-3.6998,40.4", codigo=2)
                self.visual(*fondo, corta[corta.index("--limites="):].split()[0])     # Los límites que pide bastan
                self.assertIn("informe-lamina.png", self.visual(*fondo, "--limites=-3.71,40.39,-3.69,40.41"))
                otra = self.visual(*fondo, "--limites=-3.71,40.39,-3.69,40.41", "--credito-aerea", "Instituto X, CC BY 4.0")
                with fitz.open(ex.Expediente.abrir("plaza").carpeta / "informe-visual.pdf") as d:
                    pie = " ".join(d[0].get_text().split())
                self.assertIn("Foto aérea: Instituto X, CC BY 4.0.", otra)
                self.assertIn("Instituto X", pie)
                self.assertNotIn("PNOA", pie)
                self.visual(*fondo, "--limites=-3.71,40.39,-3.69,40.41")
                with Image.open(ex.Expediente.abrir("plaza").carpeta / "informe-mapa.png") as i:
                    verdes = sum(n for n, (r, g, b) in i.convert("RGB").getcolors(1 << 24) if g > 60 and r < 30 and b < 30)
                    self.assertGreater(verdes, i.width * i.height * .3)
                self.assertIn("informe-lamina.png", self.visual("--mapa", mapa))
                carpeta = ex.Expediente.abrir("plaza").carpeta
                ancho, alto = imagen.orientada(self.foto).size
                with fitz.open(carpeta / "informe-visual.pdf") as d:
                    p, s = d[0], d[0].get_text()
                    self.assertEqual(p.rect.width > p.rect.height, alto > ancho * 1.15)
                    self.assertEqual(len(p.get_images()), 1)
                    self.assertEqual([s.split().count(n) for n in ("1", "2")], [3, 3])  # Foto, plano y leyenda
                    self.assertIn("solo indican la dirección", " ".join(s.split()))
                    self.assertIn("Una tarde de enero.", " ".join(s.split()))

    def test_cono_llega_a_la_marca_mas_lejana(self):
        import visual
        for lejos, minimo, maximo in ((0, 40, 40), (100, 130, 130), (350, 385, 400), (1000, 1100, 1100)):
            self.assertTrue(minimo <= round(visual.alcance_cono(lejos)) <= maximo, lejos)

    def test_ver_avisa_de_la_escala(self):
        self.caso()
        self.assertNotIn("Para `marcar`", self.cli("ver", "plaza", "E1"))
        self.assertIn("x = 10 + 1·x", self.cli("ver", "plaza", "E1", "--recorte", "10,20,30,30"))
        Image.new("RGB", (3200, 1000)).save(self.tmp / "grande.png")
        self.cli("incorporar", "plaza", self.tmp / "grande.png", "--origen", "propia", "--permiso-modelo", "si")
        self.assertIn("x = 0 + 2·x", self.cli("ver", "plaza", "E2"))

    def test_fecha_sin_citas_no_deja_un_titulo_vacio(self):
        import pymupdf as fitz
        self.caso()
        self.afirmar("indeterminado")
        self.cli("afirmar", "plaza", "--dimension", "fecha", "--texto", "Sin fecha", "--dictamen", "indeterminado",
                 "--cambiaria", "Otra vista")
        self.visual()
        with fitz.open(ex.Expediente.abrir("plaza").carpeta / "informe-visual.pdf") as d:
            self.assertNotIn("Por qué esa fecha", "".join(p.get_text() for p in d))

    def test_aclara_solo_las_ampliaciones_oscuras(self):
        import visual
        oscura = Image.new("RGB", (40, 40), (20, 22, 24))
        oscura.paste((45, 45, 45), (0, 0, 20, 40))
        clara, tocada = visual.aclarar(oscura)
        self.assertTrue(tocada)
        self.assertGreater(clara.getpixel((5, 5))[0], 150)
        normal = Image.new("RGB", (40, 40), (120, 120, 120))
        self.assertEqual(visual.aclarar(normal), (normal, False))

    def test_el_pdf_cuenta_de_quien_es_la_foto(self):
        import pymupdf as fitz
        self.caso()
        self.fuente()
        self.afirmar("media", "--apoya", "E1: rótulo")
        self.cli("afirmar", "plaza", "--dimension", "autoria", "--texto", "La publicó Ana", "--dictamen", "media",
                 "--cambiaria", "Otra firma", "--apoya", "F1: consta como obra propia")
        self.visual()
        with fitz.open(ex.Expediente.abrir("plaza").carpeta / "informe-visual.pdf") as d:
            t = "".join(p.get_text() for p in d)
        for x in ("Autoría: confianza media", "La publicó Ana", "obra propia. [F1]", "[F1] Ficha"):
            self.assertIn(x, t)

    def test_el_pdf_cuenta_lo_descartado_y_cita_su_fuente(self):
        import pymupdf as fitz
        self.caso()
        self.fuente()
        for t in ("La plaza", "Otra plaza"):
            self.cli("hipotesis", "plaza", t, "--distingue", "la torre")
        self.afirmar("indeterminado")
        self.visual()
        pdf = ex.Expediente.abrir("plaza").carpeta / "informe-visual.pdf"
        with fitz.open(pdf) as d:
            self.assertNotIn("se descartaron", "".join(p.get_text() for p in d))
        self.cli("descartar", "plaza", "H2", "--cita", "F1: no hay torre")
        self.visual()
        with fitz.open(pdf) as d:
            t = "".join(p.get_text() for p in d)
        for x in ("se descartaron", "Otra plaza. No hay torre. [F1]", "[F1] Ficha"):
            self.assertIn(x, t)

    def test_foto_de_referencia_solo_con_licencia_libre(self):
        import pymupdf as fitz
        self.caso()
        self.fuente()
        self.afirmar("media", "--apoya", "E1: rótulo")
        self.marcar("caja", "0,0,100,100", "--titulo", "Torre", "--ampliar")
        self.marcar("caja", "0,0,100,100", "--titulo", "Suelo")
        ajena = foto(self.tmp / "b.jpg", color="red")

        def poner(licencia, marca="M1", codigo=0, *extra):
            return self.cli("referencia", "plaza", ajena, "--marca", marca, "--fuente", "F1", "--autor", "Ana",
                            "--licencia", licencia, *extra, codigo=codigo)
        for mala in ("CC BY-NC 4.0", "CC BY-ND 4.0", "Google", "CC BY"):
            self.assertIn("Pon solo el enlace", poner(mala, codigo=2))
        self.assertIn("no se amplía", poner("CC0", "M2", 2))
        e = ex.Expediente.abrir("plaza")
        self.assertFalse(e.datos.get("referencias"))
        self.visual()
        pdf = e.carpeta / "informe-visual.pdf"

        def leer():
            with fitz.open(pdf) as d:
                return (" ".join("".join(p.get_text() for p in d).split()).replace("\u2010", "-"), sum(len(p.get_images()) for p in d),
                        [x.get("uri") for p in d for x in p.get_links()])
        antes = leer()[1]
        poner("CC BY-SA 3.0", "M1", 0, "--recorte", "0,0,100,100")
        self.visual()
        t, imagenes, enlaces = leer()
        self.assertEqual(imagenes, antes + 1)
        self.assertIn("Ana, CC BY-SA 3.0, recortada [F1]", t)
        self.assertIn("[F1] Ficha", t)
        self.assertIn("https://creativecommons.org/licenses/by-sa/3.0/", enlaces)
        r = ex.Expediente.abrir("plaza").datos["referencias"][0]
        (e.carpeta / r["archivo"]).write_bytes(b"x")
        self.assertIn("ha cambiado", self.cli("verificar", "plaza", codigo=1))

    def test_el_pdf_cuenta_la_segunda_revision(self):
        import pymupdf as fitz
        self.caso()
        self.fuente()
        self.afirmar("media", "--apoya", "E1: rótulo", "--modelo", "modelo-x")
        pdf = ex.Expediente.abrir("plaza").carpeta / "informe-visual.pdf"

        def leer():
            self.visual()
            with fitz.open(pdf) as d:
                return " ".join("".join(p.get_text() for p in d).split())
        self.assertIn("Sin revisión independiente", leer())
        self.segunda("con-dudas", "--cita", "F1: la torre es otra", "--alternativa", "La vecina")
        t = leer()
        for x in ("Segunda revisión", "intentó desmentir este dictamen", "con dudas", "Comparé la torre. [F1]",
                  "[F1] Ficha", "Propone: La vecina", "no por una persona"):
            self.assertIn(x, t)
        self.cli("revisar", "plaza", "A1", "--dictamen", "baja", "--motivo", "Tiene razón", "--modelo", "modelo-x")
        self.assertIn("el dictamen anterior, ya corregido", leer())

    def test_la_escala_del_plano_no_tapa_la_camara(self):
        import pymupdf as fitz
        import visual
        for camara, a_la_izquierda in (((380, 190), True), ((20, 190), False), ((200, 100), False)):
            with fitz.open() as d:
                p = visual._pagina(d, 400, 200)
                visual.norte_y_escala(p, p.rect, .1, 1, [fitz.Point(camara)])
                self.assertEqual(next(w[0] for w in p.get_text("words") if w[4] == "km") < 200, a_la_izquierda)

    def test_el_pdf_define_todo_lo_que_cita_y_dice_quien_lo_ha_revisado(self):
        import pymupdf as fitz
        self.caso()
        self.fuente("--url", "https://e.org/wcs?service=WCS&request=GetCoverage")
        self.cli("incorporar", "plaza", foto(self.tmp / "anagarcia.jpg", color="red"), "--origen", "Original del autor",
                 "--permiso-modelo", "si")
        self.afirmar("media", "--apoya", "E2: es la misma toma", "--apoya", "F1: el relieve encaja",
                     "--modelo", "modelo-x")
        self.afirmar("indeterminado", "--contra", "E1: sin metadatos", "--dimension", "fecha")

        def leer():
            self.visual()
            with fitz.open(ex.Expediente.abrir("plaza").carpeta / "informe-visual.pdf") as d:
                paginas = [" ".join(p.get_text().split()) for p in d]
            return paginas[0], " ".join(paginas)
        portada, t = leer()
        self.assertIn("Sin revisión independiente", portada)
        for x in ("[E2] Archivo del expediente: Original del autor.", "el enlace descarga los datos", "Qué se sabe de la fecha",
                  "Informe del ", "400 × 200 píxeles"):
            self.assertIn(x, t)
        for x in ("Por qué esa fecha", "anagarcia"):
            self.assertNotIn(x, t)
        self.segunda("se-sostiene", "--cita", "F1: encaja")
        self.assertIn("Revisado por otro modelo, no por una persona", leer()[0])

    def test_tapar_borra_los_pixeles(self):
        import pymupdf as fitz
        self.caso()
        self.afirmar("indeterminado")
        self.marcar("tapar", "80,0,120,120")
        self.visual()
        carpeta = ex.Expediente.abrir("plaza").carpeta
        with fitz.open(carpeta / "informe-visual.pdf") as d:
            fotos = [d.extract_image(x[0])["image"] for p in d for x in p.get_images()]
        self.assertEqual(len(fotos), 1)
        import visual
        original = imagen.orientada(self.foto)
        tapada = visual.tapar(original, [{"coords": [80, 0, 120, 120]}])
        with Image.open(io.BytesIO(fotos[0])) as i:
            i = i.convert("RGB")
            for xy in ((97, 97), (102, 50)):
                for a, b in zip(i.getpixel(xy), tapada.getpixel(xy)):
                    self.assertLess(abs(a - b), 25)
        self.assertNotEqual(original.getpixel((97, 97)), tapada.getpixel((97, 97)))


@unittest.skipUnless(importlib.util.find_spec("numpy"), "Falta NumPy")
class Cumbres(Base):
    n, lado = 200, 25

    def setUp(self):
        super().setUp()
        import cumbres
        import numpy as np
        self.c, self.np = cumbres, np
        # Relieve inventado de 5 x 5 km con tres picos y un camino recto que lo cruza por el oeste.
        n, lado = self.n, self.lado
        y, x = np.mgrid[0:n, 0:n] * lado
        z = sum(h * np.exp(-((x - a) ** 2 + (y - b) ** 2) / (2 * s * s))
                for a, b, h, s in ((3600, 1500, 700, 420), (4100, 2600, 520, 300), (3700, 3500, 640, 500)))
        self.tif, self.vias = self.tmp / "r.tif", self.tmp / "vias.json"
        info = TiffImagePlugin.ImageFileDirectory_v2()
        for clave, tipo, v in ((33550, 12, (lado / 111320 / math.cos(math.radians(40)), lado / 110850, 0.)),
                               (33922, 12, (0., 0., 0., -3., 40., 0.)), (34735, 3, (1, 1, 0, 1, 1024, 0, 1, 2))):
            info[clave] = v
            info.tagtype[clave] = tipo
        Image.fromarray((z + 100).astype("float32")).save(self.tif, tiffinfo=info)
        self.rel = cumbres.Relieve(self.tif)
        este = -3 + 900 / self.rel.kx
        self.vias.write_text(json.dumps({"elements": [{"type": "way", "tags": {"highway": "path"}, "geometry": [
            {"lat": 40 - m / cumbres.KY, "lon": este} for m in (600, 4400)]}]}), "utf-8")
        self.real = (40 - 2300 / cumbres.KY, este)

    def linea(self):
        """Lo que se vería desde el punto real, en una foto de 400 x 200 que abarca 50 grados."""
        np, f = self.np, 200 / math.tan(math.radians(25))
        rumbos = 92 + np.degrees(np.arctan((np.linspace(8, 392, 24) - 200) / f))
        t, _ = self.rel.cresta(*self.real, float(self.rel.altura(*map(np.array, self.real))) + 2, rumbos,
                               self.rel.distancias(.008))
        x, y = self.c._pixeles((92, f, .12, .01), rumbos, t)
        return " ".join(f"{a + 200:.1f},{b + 100:.1f}" for a, b in zip(x, y))

    def orden(self, linea, *extra, codigo=0):
        return self.cli("cumbres", "plaza", "E1", "--relieve", self.tif, "--mapa", self.vias, "--linea", linea,
                        *extra, codigo=codigo)

    def test_ida_y_vuelta_de_la_camara(self):
        np, c = self.np, (120., 900., .2, -.05)
        x, y = np.array([-300., 0, 250]), np.array([-150., 40, 300])
        u, v = self.c._pixeles(c, *self.c._direcciones(c, x, y))
        self.assertTrue(np.allclose(u, x) and np.allclose(v, y))

    def test_encuentra_el_punto_y_no_toca_el_caso(self):
        e = self.caso()
        antes = (e.carpeta / "expediente.json").read_bytes()
        t = self.orden(self.linea())
        lat, lon = map(float, t.split("1. ")[1].split(" ")[0].split(","))
        self.assertLess(math.hypot((lat - self.real[0]) * self.c.KY, (lon - self.real[1]) * self.rel.kx), 60)
        self.assertIn("no una prueba", t)
        self.assertTrue((e.carpeta / "cumbres.png").is_file())
        self.assertEqual((e.carpeta / "expediente.json").read_bytes(), antes)

    def test_rechaza_lo_que_no_sirve(self):
        self.caso()
        buena = self.linea()
        self.assertIn("ocho puntos", self.orden("10,20 100,30 300,25", codigo=2))
        self.assertIn("se sale", self.orden(buena + " 900,10", codigo=2))
        self.assertIn("relieve de 10 m", self.orden(buena, "--camino", "10,150 90,140", codigo=2))
        self.assertIn("No hay caminos", self.orden(buena, "--zona=1,1,2,2", codigo=2))
        self.vias.write_text("nada", "utf-8")
        self.assertIn("No se puede leer el mapa", self.orden(buena, codigo=2))
        self.tif.write_bytes(b"nada")
        self.assertIn("GeoTIFF", self.orden(buena, codigo=2))

    def test_en_un_recorte_se_puede_decir_donde_estaba_el_centro(self):
        self.caso()
        pares = [tuple(map(float, q.split(","))) for q in self.linea().split()]
        corrida = " ".join(f"{x + 60},{y + 30}" for x, y in pares if x + 60 < 400)
        t = self.orden(corrida, "--centro=260,130").split("1. ")[1].split("\n")[0]
        lat, lon = map(float, t.split(" ")[0].split(","))
        self.assertLess(math.hypot((lat - self.real[0]) * self.c.KY, (lon - self.real[1]) * self.rel.kx), 60)
        # La cámara mira a 92 grados, pero el medio del recorte cae a la izquierda de su eje.
        self.assertAlmostEqual(float(t.split("mira a ")[1].split("°")[0]), 92 - math.degrees(math.atan(60 / 429)), delta=2)
        self.assertIn("demasiado lejos", self.orden(corrida, "--centro=9000,0", codigo=2))

    def test_rechaza_trazos_que_harian_caer_el_calculo(self):
        self.caso()
        self.assertIn("ocho puntos", self.orden("200,80 " * 8 + "8,0 392,0", codigo=2))
        self.assertIn("latitud,longitud", self.orden(self.linea(), "--conocido", "200,150: nan,0", codigo=2))
        self.assertIn("en píxeles", self.orden(self.linea() + " nan,20", codigo=2))

    def test_el_relieve_que_se_acaba_enseguida_se_avisa(self):
        sitio = {"lat": self.rel.norte - 50 / self.c.KY, "lon": -2.98, "rumbo": 0, "angulo": 20}
        self.assertEqual(self.c.alcance(self.rel, sitio), 0)

    def test_pixeles_en_los_lados_de_la_foto(self):
        np, c = self.np, (0., 500., .1, .02)
        a, t = np.array([40.]), np.array([.1])
        x, y = self.c._pixeles(c, a, t)
        u, v = self.c._pixeles(c, a, t + .001)
        self.assertAlmostEqual(float(np.hypot(u - x, v - y)[0] / .001 / self.c._px(c, a, t)[0]), 1, 2)

    def test_sin_permiso_no_crea_la_imagen(self):
        e = self.caso(permiso="no")
        self.assertIn("no tiene permiso", self.orden(self.linea(), codigo=2))
        self.assertFalse((e.carpeta / "cumbres.png").exists())


@unittest.skipUnless(importlib.util.find_spec("numpy"), "Falta NumPy")
class Region(Base):
    """El relieve de Cumbres, cortado en dos archivos, y una foto que mira hacia arriba."""
    F, CABECEO = 200 / math.tan(math.radians(35)), math.radians(25)

    def setUp(self):
        super().setUp()
        import cumbres
        import numpy as np
        import region
        self.c, self.np, self.g = cumbres, np, region
        self.z = self.terreno(25)
        self.dx, self.dy = 25 / 111320 / math.cos(math.radians(40)), 25 / 110850
        self.dem, self.vias = self.tmp / "dem", self.tmp / "vias"
        self.dem.mkdir()
        self.vias.mkdir()
        self.tif(self.dem / "oeste.tif", self.z[:, :90], -3.)
        self.tif(self.dem / "este.tif", self.z[:, 90:], -3 + 90 * self.dx)
        self.rel = cumbres.Relieve.de_matriz(self.z, -3., 40., self.dx, self.dy)
        este = -3 + 900 / self.rel.kx
        (self.vias / "a.json").write_text(json.dumps({"elements": [{"type": "way", "tags": {"highway": "path"}, "geometry": [
            {"lat": 40 - m / cumbres.KY, "lon": este} for m in (600, 4400)]}]}), "utf-8")
        self.real = (40 - 2300 / cumbres.KY, este)

    def terreno(self, lado):
        """Tres montes en cinco kilómetros, con celdas de ese lado."""
        np, n = self.np, 5000 // lado
        y, x = (np.mgrid[0:n, 0:n] + .5) * lado - 12.5
        return (100 + sum(h * np.exp(-((x - a) ** 2 + (y - b) ** 2) / (2 * s * s)) for a, b, h, s in
                          ((3000, 1500, 900, 420), (3300, 2600, 620, 300), (3000, 3500, 840, 500)))).astype("float32")

    def tif(self, ruta, z, oeste, norte=40., centro=False, matriz=False, modelo=2):
        info = TiffImagePlugin.ImageFileDirectory_v2()
        d = self.dx / 2 * centro, self.dy / 2 * centro
        campos = [(34735, 3, (1, 1, 0, 2, 1024, 0, 1, modelo, 1025, 0, 1, 1 + centro))]
        if matriz:
            campos.append((34264, 12, (self.dx, 0., 0., oeste + d[0], 0., -self.dy, 0., norte - d[1], *[0.] * 7, 1.)))
        else:
            campos += [(33550, 12, (self.dx, self.dy, 0.)), (33922, 12, (0., 0., 0., oeste + d[0], norte - d[1], 0.))]
        for clave, tipo, v in campos:
            info[clave] = v
            info.tagtype[clave] = tipo
        Image.fromarray(z).save(ruta, tiffinfo=info)
        return ruta

    def vista(self, ancho=400, alto=200):
        """Línea y dos postes de una foto hecha desde el punto real mirando hacia arriba."""
        np, cam = self.np, (92., self.F, self.CABECEO, .02)
        rumbos = np.linspace(92 - 34, 92 + 34, 30)
        t, _ = self.rel.cresta(*self.real, float(self.rel.altura(*map(np.array, self.real))) + 2, rumbos, self.rel.distancias(.008))
        x, y = self.c._pixeles(cam, rumbos, t)
        k = (x > -ancho / 2) & (x < ancho / 2) & (y > -alto / 2) & (y < alto / 2)
        postes = [self.c._pixeles(cam, np.array([r, r]), np.array([.1, .5])) for r in (70., 112.)]

        def a_foto(x, y):
            return " ".join(f"{u + ancho / 2:.1f},{v + alto / 2:.1f}" for u, v in zip(x, y))
        return a_foto(x[k], y[k]), [a_foto(*p) for p in postes]

    def orden(self, linea, *extra, codigo=0):
        return self.cli("region", "plaza", "E1", "--relieve", self.dem, "--mapa", self.vias, "--linea", linea,
                        "--alcance", 4, *extra, codigo=codigo)

    def lejos(self, t):
        lat, lon = map(float, t.split("\n1. ")[1].split(" ")[0].split(","))
        return math.hypot((lat - self.real[0]) * self.c.KY, (lon - self.real[1]) * self.rel.kx)

    def test_encuentra_el_punto_guarda_lo_hecho_y_no_toca_el_caso(self):
        e = self.caso()
        antes = (e.carpeta / "expediente.json").read_bytes()
        linea, postes = self.vista()
        extra = [x for p in postes for x in ("--vertical", p)]
        t = self.orden(linea, "--angulo", 70, *extra)
        self.assertLess(self.lejos(t), 90)
        self.assertIn("no una prueba", t)
        self.assertIn("Bloque 1", t)
        self.assertTrue((e.carpeta / "region.png").is_file())
        self.assertFalse((e.carpeta / "region.npy").exists())
        self.assertEqual((e.carpeta / "expediente.json").read_bytes(), antes)
        # Repetirlo aprovecha lo guardado. Con otros datos, empieza de nuevo.
        self.assertNotIn("Bloque 1", self.orden(linea, "--angulo", 70, *extra))
        self.assertIn("Bloque 1", self.orden(linea, "--angulo", 60, *extra))

    def geofabrik(self, ruta, vias, orden=1):
        """Un extracto como los de Geofabrik, con sus caminos y nada más."""
        with closing(sqlite3.connect(ruta)) as b, b:
            b.execute("CREATE TABLE gis_osm_roads_free (fclass TEXT, geom BLOB)")
            for tipo, puntos in vias:
                x, y = [p[1] for p in puntos], [p[0] for p in puntos]
                g = b"GP" + struct.pack("<BBi4dBII", 0, 3, 4326, min(x), max(x), min(y), max(y), orden, 2, len(puntos))
                b.execute("INSERT INTO gis_osm_roads_free VALUES (?, ?)", (tipo, g + b"".join(struct.pack("<2d", q, p) for p, q in puntos)))
        return ruta

    def test_lee_los_caminos_de_un_extracto_regional(self):
        cerca, lejos = ((40., -3.), (40.01, -3.01), (40.02, -3.)), ((41., -3.), (41.1, -3.))
        r = self.geofabrik(self.tmp / "a.gpkg", (("track_grade2", cerca), ("residential", lejos)))
        self.assertEqual(plano.leer(r, (-3.1, 39.9, -2.9, 40.1)),
                         [{"tags": {"highway": "track"}, "geometry": [{"lat": a, "lon": b} for a, b in cerca]}])
        self.assertEqual(len(plano.leer(r)), 2)
        (self.tmp / "roto.gpkg").write_bytes(b"no es una base de datos")
        for malo in (self.tmp / "roto.gpkg", self.geofabrik(self.tmp / "b.gpkg", (("path", cerca),), orden=0)):
            with self.assertRaisesRegex(ex.ErrorUso, "No se puede leer el mapa"):
                plano.leer(malo)

    def test_el_repaso_con_relieve_fino_acerca_al_punto(self):
        e = self.caso()
        linea, _ = self.vista()
        (self.vias / "a.json").unlink()
        self.geofabrik(self.vias / "a.gpkg", [("path", [(40 - m / self.c.KY, self.real[1]) for m in (600, 4400)])])
        self.assertIn("Antes de --repaso", self.orden(linea, "--repaso", codigo=2))
        self.assertIn("no descarta la región", self.orden(linea, "--angulo", 70))
        t = self.cli("region", "plaza", "E1", "--descargas", "--repaso")
        self.assertIn("fino_01.tif  https://servicios.idee.es", t)
        self.assertIn("Ningún sitio tiene relieve de 10 m", self.orden(linea, "--repaso", codigo=2))
        self.dem = self.tmp / "fino"
        self.dem.mkdir()
        self.dx, self.dy = self.dx * .4, self.dy * .4
        self.tif(self.dem / "a.tif", self.terreno(10), -3.)
        t = self.orden(linea, "--angulo", 70, "--repaso")
        self.assertLess(self.lejos(t), 30)
        self.assertIn("veces menos que el siguiente", t)
        self.assertNotIn("no descarta la región", t)
        self.assertTrue((e.carpeta / "region-fino.png").is_file())

    def test_el_relieve_fino_que_pide_llega_hasta_la_montana(self):
        o, s, e, n = self.g.caja({"lat": 40., "lon": -3., "rumbo": 90., "angulo": 40., "cresta_m": (2000., 3000.)})
        kx = 111320 * math.cos(math.radians(40))
        self.assertGreater((e + 3) * kx, 4000)
        self.assertTrue(700 < (-3 - o) * kx < 1000)
        self.assertTrue((n - 40) * self.c.KY > 2000 and (40 - s) * self.c.KY > 2000)

    def test_un_recorte_encaja_si_se_da_el_centro(self):
        self.caso()
        linea, postes = self.vista(ancho=560, alto=300)      # La foto guardada es la esquina superior izquierda de esta
        dentro = " ".join(q for q in linea.split() if float(q.split(",")[0]) < 400 and float(q.split(",")[1]) < 200)
        t = self.orden(dentro, "--angulo", 70, "--centro=280,150")
        self.assertLess(self.lejos(t), 90)

    def test_la_distancia_minima_quita_los_sitios_pegados_a_la_montana(self):
        linea = [tuple(map(float, q.split(","))) for q in self.vista()[0].split()]

        def error(minimo):
            b = self.g.Barrido(400, 200, linea, angulo=70, minimo=minimo)
            x = b.medir(self.g.Rayos(self.rel, b.distancias(self.rel.celda)), self.real)
            return x[0] if x else math.inf
        self.assertLess(error(0), 8)
        self.assertEqual(error(1500), error(0))
        self.assertGreater(error(2700), 3 * error(0))      # Los picos están a poco más de dos kilómetros

    def test_las_verticales_dan_la_inclinacion_aunque_un_tronco_este_torcido(self):
        _, postes = self.vista()
        v = [[tuple(map(float, q.split(","))) for q in p.split()] for p in postes]
        v += [[(200, 180), (225, 90)]]
        giro, junta = self.g.fuga(v, (200, 100))[0]
        self.assertLess(abs(math.degrees(math.atan(self.F * junta) - self.CABECEO)), 5)
        self.assertLess(abs(math.degrees(giro)), 4)

    def test_junta_los_archivos_y_marca_lo_que_falta(self):
        np, m = self.np, self.g.Mosaico([self.dem])
        r = m.trozo(-3.01, 39.97, -2.97, 39.99)
        for lat, este in ((39.98, -2.99), (39.975, -3 + 90 * self.dx), (39.985, -2.975)):
            self.assertAlmostEqual(float(r.altura(np.array(lat), np.array(este))), float(self.rel.altura(np.array(lat), np.array(este))), 1)
        self.assertLess(float(r.altura(np.array(39.98), np.array(-3.005))), -9000)
        self.assertIsNone(m.trozo(5, 5, 6, 6))

    def test_lee_relieve_con_el_punto_en_el_centro_y_con_matriz(self):
        np = self.np
        for centro in (False, True):
            for matriz in (False, True):
                r = self.c.Relieve(self.tif(self.tmp / "t.tif", self.z, -3., centro=centro, matriz=matriz))
                self.assertAlmostEqual(float(r.altura(np.array(39.98), np.array(-2.97))), float(self.rel.altura(np.array(39.98), np.array(-2.97))), 1)
                self.assertEqual([round(v, 6) for v in self.c.marco(self.tmp / "t.tif")[:4]], [round(v, 6) for v in (r.oeste, r.sur, r.este, r.norte)])
        with self.assertRaisesRegex(ex.ErrorUso, "grados"):
            self.c.marco(self.tif(self.tmp / "t.tif", self.z, -3., modelo=1))

    def test_el_sol_descarta_rumbos_imposibles(self):
        posible = self.g.Barrido._sol_posible(46., self.np.array([180., 0.]), self.np.array([40., 40.]))
        self.assertEqual(posible.tolist(), [True, False])

    def test_dos_verticales_limpias_en_una_foto_torcida(self):
        np = self.np
        for cabeceo in (-10, 10, 30):
            cam = (0., 300., math.radians(cabeceo), math.radians(10))
            v = []
            for x in (-150., 120.):
                a, t = self.c._direcciones(cam, np.array([x]), np.array([20.]))
                u, w = self.c._pixeles(cam, np.repeat(a, 2), t + np.array([-.1, .1]))
                v.append([(u[0], w[0]), (u[1], w[1])])
            self.assertTrue(any(abs(math.degrees(math.atan(300 * junta)) - cabeceo) < 3 and abs(math.degrees(giro) - 10) < 3
                                for giro, junta in self.g.fuga(v, (0, 0))))

    def test_un_hueco_no_borra_lo_que_trae_otro_archivo(self):
        hueco = self.z.copy()
        hueco[:, :150] = -9999
        self.tif(self.dem / "zz.tif", hueco, -3.)
        r = self.g.Mosaico([self.dem]).trozo(-3, 39.96, -2.95, 40)
        self.assertGreater(float(r.altura(self.np.array(39.98), self.np.array(-2.99))), 50)

    def test_lo_guardado_no_vale_para_otro_mapa_y_una_via_larga_cruza_bloques(self):
        linea = [tuple(map(float, q.split(","))) for q in self.vista()[0].split()]
        b, m = self.g.Barrido(400, 200, linea, angulo=70, alcance=4000), self.g.Mosaico([self.dem])
        lon = self.real[1]
        cruza = [[{"lat": 40.7, "lon": lon}, {"lat": 39.4, "lon": lon}]]      # Sin ningún vértice dentro del relieve
        fuera = [[{"lat": 40.7, "lon": 5.}, {"lat": 39.4, "lon": 5.}]]
        zona = (-3., 39.975, -2.98, 39.985)
        sitios, n = self.g.barrer(b, m, cruza, self.tmp, zona, avisar=lambda t: None)
        self.assertGreater(n, 5)
        self.assertLess(abs(sitios[0]["lat"] - self.real[0]) * self.c.KY, 90)
        otra = [[{"lat": 40.7, "lon": -2.955}, {"lat": 39.4, "lon": -2.955}]]
        antes = json.loads((self.tmp / "region.json").read_text("utf-8"))["clave"]
        with self.assertRaisesRegex(ex.ErrorUso, "No hay caminos"):
            self.g.barrer(b, m, fuera, self.tmp, zona, avisar=lambda t: None)
        self.g.barrer(b, m, otra, self.tmp, (-3., 39.98, -2.95, 39.981), avisar=lambda t: None)
        self.assertNotEqual(json.loads((self.tmp / "region.json").read_text("utf-8"))["clave"], antes)

    def test_el_tanteo_no_quita_un_sitio_por_mirar_con_menos_detalle(self):
        linea = [tuple(map(float, q.split(","))) for q in self.vista()[0].split()]
        b = self.g.Barrido(400, 200, linea, angulo=70, minimo=2700, sol=(200, 1), alcance=4000)
        self.assertTrue(math.isfinite(b.medir(self.g.Rayos(self.rel, b.distancias(self.rel.celda), True), self.real)[0]))
        fino = b.buscador(self.rel).fino
        self.assertLess(fino[-1], 4200)          # El ajuste exacto respeta el alcance pedido

    def test_el_ajuste_exacto_no_admite_un_sol_imposible(self):
        linea = [tuple(map(float, q.split(","))) for q in self.vista()[0].split()]
        b = self.g.Barrido(400, 200, linea, sol=(200, 100))
        alto = math.radians(40)
        self.assertTrue(b.con_sol({"lat": 46., "camara": (180., 300., alto, 0.)}))
        self.assertFalse(b.con_sol({"lat": 46., "camara": (0., 300., alto, 0.)}))

    def test_la_ventana_de_rumbos_contiene_la_linea_de_un_recorte_extremo(self):
        linea = [(x, 80.) for x in range(0, 400, 40)]
        b = self.c.Buscador(self.rel, 400, 200, linea, centro=(780, 700))
        cam = (0., 286., math.radians(30), 0.)
        a, _ = self.c._direcciones(cam, b.x, b.y)
        self.assertGreaterEqual(b.medio(cam), abs(a).max())

    def test_dice_que_descargar_y_rechaza_lo_que_no_sirve(self):
        t = self.cli("region", "plaza", "E1", "--descargas", "--zona=-15.9,27.7,-15.3,28.2")
        self.assertIn("N27_00_W016_00_DEM.tif", t)
        self.assertIn("way[highway](27.7,-15.9,28,-15.5)", t)
        self.assertIn("hace falta --zona", self.cli("region", "plaza", "E1", "--descargas", codigo=2))
        self.caso()
        linea, postes = self.vista()
        self.assertIn("dos verticales", self.orden(linea, "--vertical", postes[0], codigo=2))
        self.assertIn("No hay caminos", self.orden(linea, "--zona=1,1,2,2", codigo=2))
        self.assertIn("--zona=oeste", self.orden(linea, "--zona=2,1,1,2", codigo=2))
        self.assertIn("Hacen falta --linea", self.cli("region", "plaza", "E1", codigo=2))

    def test_sin_permiso_no_crea_la_imagen(self):
        e = self.caso(permiso="no")
        self.assertIn("no tiene permiso", self.orden(self.vista()[0], codigo=2))
        self.assertFalse((e.carpeta / "region.png").exists())


class Afinar(Cumbres):
    """El mismo relieve con celdas de 9 metros. Las pruebas heredadas ya se hacen en Cumbres."""
    n, lado = 556, 9
    test_ida_y_vuelta_de_la_camara = test_encuentra_el_punto_y_no_toca_el_caso = None
    test_rechaza_lo_que_no_sirve = test_sin_permiso_no_crea_la_imagen = None
    test_en_un_recorte_se_puede_decir_donde_estaba_el_centro = None
    test_rechaza_trazos_que_harian_caer_el_calculo = test_el_relieve_que_se_acaba_enseguida_se_avisa = None
    test_pixeles_en_los_lados_de_la_foto = None

    def afinar(self, *extra, codigo=0):
        a = self.np.radians(200)     # Se empieza a 40 metros del punto real
        desde = f"--desde={self.real[0] + math.cos(a) * 40 / self.c.KY},{self.real[1] + math.sin(a) * 40 / self.rel.kx}"
        return self.cli("afinar", "plaza", "E1", "--relieve", self.tif, "--linea", self.linea(), desde, *extra, codigo=codigo)

    def conocido(self, metros, rumbo, corrido=0):
        """Algo reconocido a esa distancia, con los píxeles que se corra a propósito."""
        a, f = math.radians(rumbo), 200 / math.tan(math.radians(25))
        x = 200 + f * math.tan(math.radians(rumbo - 92)) + corrido
        return f"{x:.1f},150: {self.real[0] + math.cos(a) * metros / self.c.KY},{self.real[1] + math.sin(a) * metros / self.rel.kx}"

    def test_se_acerca_y_el_margen_incluye_el_punto_real(self):
        e = self.caso()
        antes = (e.carpeta / "expediente.json").read_bytes()
        t = self.afinar("--radio", "70", "--conocido", self.conocido(300, 80), "--conocido", self.conocido(500, 104))
        d = json.loads((e.carpeta / "afinar.json").read_text("utf-8"))
        fallo = math.hypot((d["resultado"]["lat"] - self.real[0]) * self.c.KY,
                           (d["resultado"]["lon"] - self.real[1]) * self.rel.kx)
        self.assertLess(fallo, 25)
        self.assertLessEqual(fallo, d["margen"])
        self.assertEqual([x["prueba"] for x in d["pruebas"]],
                         ["con todas las pistas", "sin punto conocido 1", "sin punto conocido 2", "sin contar las cumbres"])
        self.assertGreaterEqual(d["margen"], max(x["alcance"] for x in d["pruebas"]))
        self.assertIn("en el peor caso" if not d["toca_el_borde"] else "llegan al borde", t)
        sola = self.afinar("--radio", "70")
        self.assertIn("añade una pista cercana con --ladera", sola)
        self.assertTrue((e.carpeta / "afinar.png").is_file())
        self.assertEqual((e.carpeta / "expediente.json").read_bytes(), antes)

    def test_el_informe_lleva_el_calculo_solo_si_es_de_ese_punto(self):
        import pymupdf as fitz
        import visual
        e = self.caso()
        self.afinar("--radio", "40", "--conocido", self.conocido(300, 80))
        self.cli("marcar", "plaza", "E1", "--tipo", "tapar", "--coords", "0,0,80,80", "--titulo", "cara")
        d = json.loads((e.carpeta / "afinar.json").read_text("utf-8"))["resultado"]

        def texto():
            with fitz.open(e.carpeta / "informe-visual.pdf") as doc:
                return " ".join(" ".join(p.get_text() for p in doc).split())
        self.afirmar("media", "--apoya", "E1: cumbres", f"--coordenadas={d['lat']},{d['lon']}", "--radio", "60",
                     "--punto", "camara")
        import afinar
        original, vistas = afinar.pintar, []
        afinar.pintar = lambda img, *x: vistas.append(img) or original(img, *x)
        try:
            self.assertNotIn("Aviso", self.cli("informe-visual", "plaza", "--titulo", "Una plaza"))
        finally:
            afinar.pintar = original
        self.assertIn("Comprobación por cálculo", texto())
        exp = ex.Expediente.abrir("plaza")
        tapada = visual.tapar(imagen.orientada(exp.ruta(exp.evidencia("E1"))),
                              [m for m in exp.datos["marcas"] if m["tipo"] == "tapar"])
        self.assertEqual(vistas[0].tobytes(), tapada.tobytes())
        self.cli("revisar", "plaza", "A1", "--dictamen", "media", "--motivo", "otro sitio",
                 f"--coordenadas={d['lat'] + .01},{d['lon']}", "--radio", "60", "--punto", "camara")
        self.assertIn("no cae dentro", self.cli("informe-visual", "plaza", "--titulo", "Una plaza"))
        self.assertNotIn("Comprobación por cálculo", texto())

    def test_con_una_sola_pista_el_margen_queda_abierto(self):
        import afinar
        linea = [tuple(float(v) * 20 for v in p.split(",")) for p in self.linea().split()]
        b = self.c.Buscador(self.rel, 8000, 4000, linea, angulo=50)     # Foto grande: las cumbres solas parecen bastar
        s = afinar.afinar(afinar.Afinador(b), *self.real, 70)
        self.assertFalse(any(self.c._separacion(self.rel, s["mejor"], r) > 65 for r in s["casos"][0]["iguales"]))
        self.assertTrue(s["borde"])

    def test_al_quitar_un_punto_se_quita_su_efecto_en_la_ladera(self):
        import afinar
        foto, linea = (400, 200), [tuple(map(float, p.split(","))) for p in self.linea().split()]
        pixel, sitio = self.conocido(900, 80, 100).split(": ")
        malo = (*map(float, pixel.split(",")), *map(float, sitio.split(",")))
        ladera = [(80, 90), (160, 95), (240, 99), (320, 105)]
        con, sin = (afinar.Afinador(self.c.Buscador(self.rel, *foto, linea, k), [ladera]) for k in ([malo], []))
        sin.orientar([self.real])
        con.guia = sin.guia
        a, b = con.punto(self.real), sin.punto(self.real)
        self.assertTrue(self.np.allclose(a["sin_punto"][0]["laderas"], b["laderas"], atol=.3))
        self.assertFalse(self.np.allclose(a["laderas"], b["laderas"], atol=.3))

    def test_no_da_por_bueno_un_sitio_sin_relieve_delante(self):
        import afinar
        pequeno = self.c.Relieve(self.tif)
        pequeno.con_borde = self.np.full((5, 5), -9999.)
        pequeno.con_borde[1:4, 1:4] = 100
        pequeno.sur, pequeno.este = pequeno.norte - 3 * pequeno.dy, pequeno.oeste + 3 * pequeno.dx
        x, y = self.c._pixeles((0, 430, -.785, 0), self.np.linspace(-22, 22, 12), self.np.full(12, -1.))
        b = self.c.Buscador(pequeno, 400, 200, [(u + 200, v + 100) for u, v in zip(x, y)])
        with self.assertRaises(ex.ErrorUso):
            afinar.afinar(afinar.Afinador(b), pequeno.norte - 1.5 * pequeno.dy, pequeno.oeste + 1.5 * pequeno.dx, 150)

    def test_avisa_de_una_pista_mal_reconocida(self):
        self.caso()
        t = self.afinar("--radio", "40", "--conocido", self.conocido(900, 80, 60), "--conocido", self.conocido(900, 104))
        self.assertIn("no encaja punto conocido 1: falla más de 12 píxeles", " ".join(t.split()))

    def test_el_tamano_de_la_foto_no_cambia_el_punto(self):
        import afinar
        self.assertEqual([afinar.admite(*x) for x in ((750, 750), (1600, 1066), (2400, 3200))], [12, 12, 24])
        sitios = []
        for k in (1, 10):       # Los mismos datos en una foto de 400 píxeles y en otra de 4000
            linea = [[k * float(v) for v in p.split(",")] for p in self.linea().split()]
            conocidos = []
            for c in (self.conocido(300, 80), self.conocido(500, 104)):
                pixel, sitio = c.split(": ")
                conocidos.append((*(k * float(v) for v in pixel.split(",")), *map(float, sitio.split(","))))
            b = self.c.Buscador(self.rel, 400 * k, 200 * k, linea, conocidos)
            sitios.append(afinar.afinar(afinar.Afinador(b), *self.real, 70)["mejor"])
        self.assertLess(self.c._separacion(self.rel, *sitios), 15)

    def test_rechaza_lo_que_no_sirve_para_afinar(self):
        self.caso()
        self.assertIn("cuatro puntos", self.afinar("--ladera", "10,20 30,40", codigo=2))
        self.assertIn("30 a 1000", self.afinar("--radio", "5", codigo=2))
        self.assertIn("hace falta --mapa", self.afinar("--camino", "10,150 90,140", codigo=2))


class Pie(unittest.TestCase):
    def test_un_titulo_no_se_queda_solo_al_pie_de_la_columna(self):
        import pymupdf as fitz
        import visual
        with fitz.open() as doc:
            f = visual.Flujo(doc, visual._pagina(doc, 842, 595), visual.M, 100, 300, 2)
            f.y = 595 - visual.M - 50
            f.titulo("Corto", "Una línea.")
            self.assertEqual(f.columna, 1)
            f.y = 595 - visual.M - 50
            f.titulo("Largo", "Cuatro líneas de texto. " * 14)
            self.assertEqual(f.columna, 2)

    def test_no_abre_una_pagina_solo_para_el_pie(self):
        import pymupdf as fitz
        import visual
        doc = fitz.open()
        f = visual.Flujo(doc, visual._pagina(doc, 842, 595), visual.M, 100, 300, 2)
        f.y = 300
        f.salta()
        f.y = 590
        f.cierre(30)
        self.assertEqual((len(doc), f.columna, f.x, f.y), (1, 1, visual.M, 300))
        f.y = 590
        f.salta()
        f.y = 590
        f.cierre(30)
        self.assertEqual(len(doc), 2)


class Continuidad(Base):
    def test_retomar_y_buscar(self):
        self.caso()
        self.afirmar("baja", "--apoya", "E1: rótulo")
        self.cli("pendiente", "plaza", "Buscar otra vista")
        t = self.cli("retomar", "plaza")
        for x in ("¿Dónde es?", "Confianza baja", "Buscar otra vista", "Integridad de los archivos: correcta"):
            self.assertIn(x, t)
        self.assertIn("P1", self.cli("buscar", "OTRA vista"))
        self.cli("resolver", "plaza", "P1", "--nota", "hecho")
        self.cli("resolver", "plaza", "P1", "--nota", "hecho", codigo=2)
        self.cli("estado", "plaza", "cerrado")
        self.assertIn("No hay", self.cli("lista"))
        self.assertIn("cerrado", self.cli("lista", "--todos"))

    def test_error_no_guarda_a_medias(self):
        self.caso()
        antes = (ex.Expediente.abrir("plaza").carpeta / "expediente.json").read_bytes()
        self.afirmar("confirmado", "--apoya", "E1: x", codigo=2)
        carpeta = ex.Expediente.abrir("plaza").carpeta
        self.assertEqual(antes, (carpeta / "expediente.json").read_bytes())
        self.assertFalse((carpeta / ".bloqueo").exists())

    def test_escrituras_simultaneas(self):
        self.caso()

        def anotar(i):
            with ex.Expediente.editar("plaza") as e:
                e.pendiente(f"p{i}")
        hilos = [threading.Thread(target=anotar, args=(i,)) for i in range(12)]
        [h.start() for h in hilos]
        [h.join() for h in hilos]
        ids = [p["id"] for p in ex.Expediente.abrir("plaza").datos["pendientes"]]
        self.assertEqual(len(set(ids)), 12)

    def test_texto_externo_no_inyecta_en_el_informe(self):
        self.caso()
        self.cli("fuente", "plaza", "--url", "https://example.org/", "--titulo", "<script>x</script>",
                 "--dice", "a\n# Falso | [b](javascript:1)")
        self.cli("informe", "plaza")
        t = (ex.Expediente.abrir("plaza").carpeta / "informe.md").read_text("utf-8")
        self.assertNotIn("<script>", t)
        self.assertNotIn("\n# Falso", t)
        self.assertNotIn(" [b](", t)
        self.cli("fuente", "plaza", "--url", "javascript:1", "--titulo", "x", "--dice", "y", codigo=2)

    def test_caso_ambiguo_o_inexistente(self):
        self.cli("nuevo", "Uno", "--pregunta", "p")
        self.cli("nuevo", "Uno", "--pregunta", "p")
        self.assertIn("varios", self.cli("retomar", "un", codigo=2))
        self.cli("retomar", "../..", codigo=2)


if __name__ == "__main__":
    unittest.main()
