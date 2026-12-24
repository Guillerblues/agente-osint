"""Expediente persistente: una carpeta con expediente.json, originales y derivados.

Los dictámenes no se sobrescriben. Cada revisión añade una versión y su motivo.
"""
import contextlib
import csv
import hashlib
import json
import math
import os
import re
import shutil
import stat
import time
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

RAIZ_PROYECTO = Path(__file__).resolve().parent.parent
# Lista opcional de huellas que nunca se enseñan a un modelo. Sin el archivo, no hay ninguna vetada.
MANIFIESTO_S0 = RAIZ_PROYECTO / "artefactos" / "S0" / "MANIFIESTO-SHA256.csv"

DIMENSIONES = ("origen", "lugar", "fecha", "autoria", "contexto")
DICTAMENES = ("confirmado", "alta", "media", "baja", "indeterminado")
EXIGEN_CONTRASTE = ("confirmado", "alta")  # Para un lugar: otra hipótesis descartada con pruebas.
ACIERTOS = ("si", "parcial", "no")
SEGUN = ("usuario", "fuente")
VEREDICTOS = ("se-sostiene", "con-dudas", "no-se-sostiene")
# Permiten recortar y publicar citando al autor. Quedan fuera las que llevan NC o ND.
LICENCIA_LIBRE = re.compile(r"CC0(?: 1\.0)?|(CC BY(?:-SA)?) (\d\.\d)|Dominio público|Propia", re.I)
MOTIVO_MAXIMO = 350
ESTADOS = ("abierto", "pausado", "cerrado")
TIPOS_PUNTO = ("camara", "objeto", "zona")
TIPOS_MARCA = {"caja": 4, "linea": 4, "punto": 2, "tapar": 4}


class ErrorUso(Exception):
    """Petición que no se puede aceptar. El mensaje se muestra tal cual."""


def ahora():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def raiz_expedientes():
    ruta = os.environ.get("OSINT_EXPEDIENTES")
    return Path(ruta) if ruta else RAIZ_PROYECTO / "expedientes"


def sha256(ruta):
    with open(ruta, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _slug(texto):
    plano = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", plano.lower()).strip("-")[:40].strip("-") or "caso"


def _texto(valor, campo):
    valor = (valor or "").strip()
    if not valor:
        raise ErrorUso(f"Falta {campo}.")
    return valor


def _es_de_s0(huella):
    if not MANIFIESTO_S0.exists():
        return False
    with open(MANIFIESTO_S0, encoding="utf-8-sig", newline="") as f:
        return any(fila["sha256"] == huella for fila in csv.DictReader(f, delimiter=";"))


class Expediente:
    modelo = None  # Qué modelo dictamina. Permite comparar resultados después.

    def __init__(self, carpeta):
        self.carpeta = Path(carpeta)
        self.datos = json.loads((self.carpeta / "expediente.json").read_text("utf-8"))

    # --- Crear, localizar y guardar -------------------------------------

    @classmethod
    def crear(cls, titulo, pregunta):
        titulo, pregunta = _texto(titulo, "el título"), _texto(pregunta, "la pregunta")
        base = f"{datetime.now():%Y-%m-%d}-{_slug(titulo)}"
        raiz = raiz_expedientes()
        raiz.mkdir(parents=True, exist_ok=True)
        n = 1
        while True:
            ident = base if n == 1 else f"{base}-{n}"
            try:
                (raiz / ident).mkdir()
                break
            except FileExistsError:
                n += 1
        carpeta = raiz / ident
        (carpeta / "originales").mkdir()
        (carpeta / "derivados").mkdir()
        datos = {
            "formato": 1, "id": ident, "titulo": titulo, "pregunta": pregunta,
            "estado": "abierto", "creado": ahora(), "evidencias": [], "derivados": [],
            "fuentes": [], "afirmaciones": [], "pendientes": [], "historial": [],
        }
        cls._escribir(carpeta, datos)
        with cls.editar(ident) as exp:
            exp.anotar("crear", ident)
        return cls(carpeta)

    @classmethod
    def buscar_id(cls, ident):
        """Acepta el identificador completo o un fragmento que solo coincida con uno."""
        ids = [c.name for c in carpetas()]
        if ident in ids:
            return ident
        parecidos = [i for i in ids if ident and ident in i]
        if len(parecidos) == 1:
            return parecidos[0]
        if parecidos:
            raise ErrorUso("Hay varios expedientes posibles: " + ", ".join(parecidos))
        raise ErrorUso(f"No existe el expediente «{ident}».")

    @classmethod
    def abrir(cls, ident):
        return cls(raiz_expedientes() / cls.buscar_id(ident))

    @classmethod
    @contextlib.contextmanager
    def editar(cls, ident, espera=10):
        """Lee, modifica y guarda con bloqueo. Si algo falla no se guarda nada."""
        carpeta = raiz_expedientes() / cls.buscar_id(ident)
        bloqueo = carpeta / ".bloqueo"
        limite = time.monotonic() + espera
        while True:
            try:
                os.close(os.open(bloqueo, os.O_CREAT | os.O_EXCL))
                break
            except (FileExistsError, PermissionError):
                if time.monotonic() > limite:
                    raise ErrorUso(
                        f"El expediente está en uso. Si no hay otro proceso, borra {bloqueo}.")
                time.sleep(0.05)
        try:
            exp = cls(carpeta)
            yield exp
            cls._escribir(carpeta, exp.datos)
        finally:
            bloqueo.unlink(missing_ok=True)

    @staticmethod
    def _escribir(carpeta, datos):
        temporal = carpeta / "expediente.json.tmp"
        with open(temporal, "w", encoding="utf-8", newline="\n") as f:
            json.dump(datos, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temporal, carpeta / "expediente.json")

    def anotar(self, accion, ref, **detalle):
        self.datos["historial"].append({"fecha": ahora(), "accion": accion, "ref": ref, **detalle})

    def _nuevo_id(self, letra, lista):
        return f"{letra}{len(self.datos.get(lista, [])) + 1}"

    def pieza(self, ref):
        for lista in ("evidencias", "derivados", "fuentes", "afirmaciones", "pendientes", "marcas", "hipotesis"):
            for x in self.datos.get(lista, []):
                if x["id"] == ref:
                    return x
        raise ErrorUso(f"No existe {ref} en este expediente.")

    def evidencia(self, ref):
        x = self.pieza(ref)
        if ref[0] not in "ED":
            raise ErrorUso(f"{ref} no es un archivo del expediente.")
        return x

    def ruta(self, pieza):
        return self.carpeta / pieza["archivo"]

    def permite_modelo(self, pieza):
        if pieza["id"].startswith("D"):
            return self.permite_modelo(self.pieza(pieza["padre"]))
        return pieza["permiso_modelo"]

    def grupo(self, ref):
        """Origen común, si lo hay. Un cálculo propio no aporta un testimonio."""
        x = self.pieza(ref)
        if x.get("calculo_propio"):
            return None
        if ref.startswith("D"):
            return self.grupo(x["padre"])
        return self.grupo(x["deriva_de"]) if x.get("deriva_de") else ref

    # --- Material --------------------------------------------------------

    def incorporar(self, archivo, origen, permiso_modelo, deriva_de=None):
        archivo, origen = Path(archivo), _texto(origen, "el origen del archivo")
        if not archivo.is_file():
            raise ErrorUso(f"No encuentro el archivo {archivo}.")
        if deriva_de:
            self._ref_origen(deriva_de)
        huella = sha256(archivo)
        if permiso_modelo and _es_de_s0(huella):
            raise ErrorUso("El archivo está en la lista de los que no se envían a modelos remotos.")
        for e in self.datos["evidencias"]:
            if e["sha256"] == huella:
                e["otros_origenes"].append({"origen": origen, "nombre": archivo.name, "fecha": ahora()})
                self.anotar("reincorporar", e["id"], origen=origen)
                return e, False
        ident = self._nuevo_id("E", "evidencias")
        ext = archivo.suffix.lower() if re.fullmatch(r"\.\w{1,8}", archivo.suffix) else ""
        destino = self.carpeta / "originales" / f"{ident}-{huella[:12]}{ext}"
        shutil.copyfile(archivo, destino)
        if sha256(destino) != huella:
            destino.unlink()
            raise ErrorUso("La copia no coincide con el original. No se ha incorporado.")
        os.chmod(destino, stat.S_IREAD)
        e = {
            "id": ident, "archivo": destino.relative_to(self.carpeta).as_posix(),
            "nombre": archivo.name, "sha256": huella, "bytes": destino.stat().st_size,
            "origen": origen, "recibido": ahora(), "permiso_modelo": bool(permiso_modelo),
            "deriva_de": deriva_de, "otros_origenes": [], "inspeccion": None,
        }
        self.datos["evidencias"].append(e)
        self.anotar("incorporar", ident, permiso_modelo=bool(permiso_modelo))
        return e, True

    def registrar_derivado(self, padre, ruta, operacion):
        d = {
            "id": self._nuevo_id("D", "derivados"), "padre": padre,
            "archivo": Path(ruta).relative_to(self.carpeta).as_posix(),
            "sha256": sha256(ruta), "operacion": operacion, "creado": ahora(),
        }
        self.datos["derivados"].append(d)
        self.anotar("derivar", d["id"], padre=padre)
        return d

    def _ref_origen(self, ref):
        if not re.fullmatch(r"[EF]\d+", ref):
            raise ErrorUso("El origen común debe ser una evidencia (E1) o una fuente (F1).")
        self.pieza(ref)

    def fuente(self, url, titulo, dice, publicada=None, deriva_de=None, *, calculo_propio=False):
        if url is not None or not calculo_propio:
            url = _texto(url, "la dirección")
        if url is not None and not re.match(r"https?://\S+$", url):
            raise ErrorUso("La dirección debe empezar por http:// o https://.")
        if deriva_de:
            self._ref_origen(deriva_de)
        f = {
            "id": self._nuevo_id("F", "fuentes"), "url": url, "titulo": _texto(titulo, "el título"),
            "dice": _texto(dice, "lo que aporta la fuente"), "publicada": publicada,
            "consultada": ahora(), "deriva_de": deriva_de,
        }
        if calculo_propio:
            f["calculo_propio"] = True
        self.datos["fuentes"].append(f)
        self.anotar("fuente", f["id"])
        return f

    # --- Hipótesis -------------------------------------------------------

    def hipotesis_de(self, dimension):
        return [h for h in self.datos.get("hipotesis", []) if h["dimension"] == dimension]

    def hipotesis(self, texto, distingue, dimension="lugar"):
        """Una respuesta posible y el rasgo que permitiría separarla de las demás."""
        if dimension not in DIMENSIONES:
            raise ErrorUso("Dimensión no válida. Opciones: " + ", ".join(DIMENSIONES))
        h = {"id": self._nuevo_id("H", "hipotesis"), "dimension": dimension,
             "texto": _texto(texto, "la hipótesis"), "distingue": _texto(distingue, "qué la distingue"),
             "creada": ahora(), "estado": "abierta", "descarte": None}
        self.datos.setdefault("hipotesis", []).append(h)
        self.anotar("hipotesis", h["id"])
        return h

    def descartar(self, ref, citas):
        h = self.pieza(ref)
        if not ref.startswith("H") or h["estado"] != "abierta":
            raise ErrorUso(f"{ref} no es una hipótesis abierta.")
        citas = self._citas(citas)
        if not citas:
            raise ErrorUso("Descartar exige una cita que la desmienta: «F1: qué se ve allí».")
        h["estado"], h["descarte"] = "descartada", {"fecha": ahora(), "citas": citas}
        self.anotar("descartar", ref)

    def reabrir(self, ref, motivo):
        h = self.pieza(ref)
        if not ref.startswith("H") or h["estado"] != "descartada":
            raise ErrorUso(f"{ref} no es una hipótesis descartada.")
        self.anotar("reabrir", ref, motivo=_texto(motivo, "el motivo"), descarte=h["descarte"])
        h["estado"], h["descarte"] = "abierta", None

    def _exigir_contraste(self, dictamen):
        lugares = self.hipotesis_de("lugar")
        abiertas = [h["id"] for h in lugares if h["estado"] == "abierta"]
        if len(lugares) < 2 or len(abiertas) != 1:
            raise ErrorUso(
                f"Un lugar con dictamen «{dictamen}» exige al menos dos hipótesis y que solo quede una abierta. "
                f"Hay {len(lugares)}, abiertas: {', '.join(abiertas) or 'ninguna'}. "
                "Usa «hipotesis» y «descartar», o baja a «media».")

    # --- Dictámenes ------------------------------------------------------

    def _citas(self, textos):
        citas = []
        for t in textos or []:
            ref, _, detalle = t.partition(":")
            ref, detalle = ref.strip(), detalle.strip()
            if not re.fullmatch(r"[EDF]\d+", ref) or not detalle:
                raise ErrorUso(f"Cita no válida «{t}». Usa «E1: qué se observa y dónde».")
            self.pieza(ref)
            citas.append({"ref": ref, "detalle": detalle})
        return citas

    def _version(self, dimension, texto, dictamen, apoya, contra, cambiaria, punto, motivo, contexto=None):
        if dictamen not in DICTAMENES:
            raise ErrorUso("Dictamen no válido. Opciones: " + ", ".join(DICTAMENES))
        apoya, contra, contexto = self._citas(apoya), self._citas(contra), self._citas(contexto)
        if dictamen != "indeterminado" and not apoya:
            raise ErrorUso("Sin una cita que lo respalde, el dictamen solo puede ser indeterminado.")
        origenes = sorted({self.grupo(c["ref"]) for c in apoya} - {None})
        if dictamen == "confirmado" and len(origenes) < 2:
            raise ErrorUso("«Confirmado» exige al menos dos orígenes independientes. "
                           f"Aquí solo hay {len(origenes)}: {', '.join(origenes)}.")
        if dimension == "lugar" and dictamen in EXIGEN_CONTRASTE:
            self._exigir_contraste(dictamen)
        if punto:
            if dimension != "lugar" or dictamen == "indeterminado":
                raise ErrorUso("Las coordenadas solo acompañan a un lugar con dictamen.")
            punto = validar_punto(**punto)
        return {
            "fecha": ahora(), "texto": _texto(texto, "la afirmación"), "dictamen": dictamen,
            "apoya": apoya, "contra": contra, "contexto": contexto, "origenes_independientes": origenes,
            "cambiaria": _texto(cambiaria, "qué dato cambiaría la conclusión"),
            "punto": punto, "motivo": motivo,
            "modelo": (self.modelo or os.environ.get("OSINT_MODELO") or "").strip() or None,
        }

    def afirmar(self, dimension, texto, dictamen, apoya=None, contra=None, cambiaria="", punto=None,
                contexto=None):
        """`apoya` prueba la afirmación y cuenta como origen. `contexto` solo la enmarca y no cuenta."""
        if dimension not in DIMENSIONES:
            raise ErrorUso("Dimensión no válida. Opciones: " + ", ".join(DIMENSIONES))
        v = self._version(dimension, texto, dictamen, apoya, contra, cambiaria, punto, "Primer dictamen",
                          contexto)
        a = {"id": self._nuevo_id("A", "afirmaciones"), "dimension": dimension, "versiones": [v]}
        self.datos["afirmaciones"].append(a)
        self.anotar("afirmar", a["id"], dictamen=dictamen)
        return a

    def revisar(self, ref, motivo, dictamen, texto=None, apoya=None, contra=None,
                cambiaria=None, punto=None, contexto=None):
        """Nueva versión. Cada grupo de citas que se indique sustituye al anterior y el que se omita se
        conserva. Una lista vacía lo deja sin citas. El punto no se hereda."""
        a = self.pieza(ref)
        if not ref.startswith("A"):
            raise ErrorUso(f"{ref} no es una afirmación.")
        previa = a["versiones"][-1]

        def vigentes(grupo, nuevas):
            return [f"{c['ref']}: {c['detalle']}" for c in previa.get(grupo, [])] if nuevas is None else nuevas
        v = self._version(a["dimension"], texto or previa["texto"], dictamen,
                          vigentes("apoya", apoya), vigentes("contra", contra),
                          cambiaria or previa["cambiaria"], punto, _texto(motivo, "el motivo"),
                          vigentes("contexto", contexto))
        a["versiones"].append(v)
        self.anotar("revisar", ref, dictamen=dictamen, motivo=v["motivo"])
        return a

    def segunda_revision(self, ref, veredicto, impresion, motivo, citas=None, alternativa=None):
        """Otro modelo intenta tumbar la última versión. Se guarda aparte y no cambia el dictamen."""
        a = self.pieza(ref)
        if not ref.startswith("A"):
            raise ErrorUso(f"{ref} no es una afirmación.")
        if veredicto not in VEREDICTOS:
            raise ErrorUso("Veredicto no válido. Opciones: " + ", ".join(VEREDICTOS))
        autor = a["versiones"][-1].get("modelo")
        revisor = _texto(self.modelo or os.environ.get("OSINT_MODELO"), "--modelo, el nombre de quien revisa")
        if not autor:
            raise ErrorUso(f"No consta qué modelo dictaminó {ref}. Anótalo antes con «revisar --modelo».")
        if autor.casefold() == revisor.casefold():
            raise ErrorUso(f"{revisor} hizo este dictamen. La segunda revisión es de otro modelo.")
        citas = self._citas(citas)
        if veredicto != "se-sostiene" and not citas:
            raise ErrorUso("Poner en duda un dictamen exige una cita: «E1: qué no encaja».")
        if len(_texto(motivo, "el motivo")) > MOTIVO_MAXIMO:
            raise ErrorUso(f"El motivo se imprime en el informe. Máximo {MOTIVO_MAXIMO} caracteres; hay {len(motivo)}.")
        r = {"fecha": ahora(), "version": len(a["versiones"]), "modelo": revisor, "veredicto": veredicto,
             "impresion": _texto(impresion, "la primera impresión, antes de leer el dictamen"),
             "motivo": _texto(motivo, "el motivo"), "citas": citas, "alternativa": (alternativa or "").strip() or None}
        a.setdefault("revisiones", []).append(r)
        self.anotar("segunda-revision", ref, veredicto=veredicto, version=r["version"])
        return r

    def resultado(self, ref, acierto, segun, nota, version=None, real=None):
        """Lo que resultó ser cierto. Juzga una versión concreta y no cambia el dictamen."""
        a = self.pieza(ref)
        if not ref.startswith("A"):
            raise ErrorUso(f"{ref} no es una afirmación.")
        if acierto not in ACIERTOS or segun not in SEGUN:
            raise ErrorUso("Usa acierto si, parcial o no, según usuario o fuente.")
        version = len(a["versiones"]) if version is None else version
        if not 1 <= version <= len(a["versiones"]):
            raise ErrorUso(f"{ref} tiene {len(a['versiones'])} versiones.")
        v = a["versiones"][version - 1]
        if v["dictamen"] == "indeterminado":
            raise ErrorUso("Un dictamen indeterminado no afirma nada, así que no acierta ni falla.")
        error = None
        if real:
            if not (-90 <= real[0] <= 90 and -180 <= real[1] <= 180):
                raise ErrorUso("Coordenadas fuera de rango.")
            if not v["punto"]:
                raise ErrorUso("Esa versión no tenía coordenadas con las que comparar.")
            error = round(distancia_m(v["punto"]["lat"], v["punto"]["lon"], *real), 1)
        r = {"fecha": ahora(), "version": version, "acierto": acierto, "segun": segun,
             "nota": _texto(nota, "cómo se sabe"), "real": list(real) if real else None, "error_m": error}
        a.setdefault("resultados", []).append(r)
        self.anotar("resultado", ref, acierto=acierto, version=version)
        return r

    # --- Marcas para el informe visual ----------------------------------

    def marcar(self, ref, tipo, coords, titulo="", detalle="", ampliar=False):
        """Señal sobre la imagen ya orientada, en píxeles. «tapar» oculta una zona al publicar."""
        self.evidencia(ref)
        if not ref.startswith("E"):
            raise ErrorUso("Las marcas se ponen sobre un original (E1).")
        if tipo not in TIPOS_MARCA or len(coords) != TIPOS_MARCA[tipo] or min(coords) < 0:
            raise ErrorUso("Usa caja x,y,ancho,alto · linea x1,y1,x2,y2 · punto x,y · tapar x,y,ancho,alto.")
        if tipo in ("caja", "tapar") and min(coords[2:]) < 1:
            raise ErrorUso("El ancho y el alto de la marca deben ser mayores que cero.")
        if ampliar and tipo != "caja":
            raise ErrorUso("Solo se puede ampliar una caja.")
        m = {"id": self._nuevo_id("M", "marcas"), "evidencia": ref, "tipo": tipo, "coords": list(coords),
             "titulo": "" if tipo == "tapar" else _texto(titulo, "el título de la marca"),
             "detalle": detalle or "", "ampliar": bool(ampliar), "retirada": False}
        self.datos.setdefault("marcas", []).append(m)
        self.anotar("marcar", m["id"], evidencia=ref)
        return m

    def referencia(self, marca, fuente, archivo, autor, licencia, url_licencia, recorte):
        """Foto ajena que se imprime junto a la ampliación de una marca. Una por marca: la nueva sustituye."""
        m, f = self.marca_visible(marca), self.pieza(fuente)
        if not m["ampliar"]:
            raise ErrorUso(f"{marca} no se amplía en el informe. Márcala con --ampliar.")
        if not fuente.startswith("F"):
            raise ErrorUso("La referencia necesita la fuente de la que sale (F1).")
        r = {"id": self._nuevo_id("R", "referencias"), "marca": marca, "fuente": f["id"],
             "archivo": Path(archivo).relative_to(self.carpeta).as_posix(), "sha256": sha256(archivo),
             "autor": _texto(autor, "el autor de la foto"), "licencia": licencia, "url_licencia": url_licencia,
             "recorte": recorte, "creada": ahora()}
        self.datos.setdefault("referencias", []).append(r)
        self.anotar("referencia", r["id"], marca=marca, fuente=fuente)
        return r

    def desmarcar(self, ref):
        m = self.pieza(ref)
        if not ref.startswith("M") or m["retirada"]:
            raise ErrorUso(f"{ref} no es una marca visible.")
        m["retirada"] = True
        self.anotar("desmarcar", ref)

    def marca_visible(self, ref):
        m = self.pieza(ref)
        if not ref.startswith("M") or m["retirada"] or m["tipo"] == "tapar":
            raise ErrorUso(f"{ref} no es una marca visible.")
        return m

    def situar(self, ref, lat, lon, modo):
        """Coloca una marca en el plano: calculada con la cámara, a mano o «lejos», que solo señala la dirección."""
        m = self.marca_visible(ref)
        if modo == "lejos":
            m["mapa"] = {"modo": modo}
        elif not (-90 <= lat <= 90 and -180 <= lon <= 180):
            raise ErrorUso("Coordenadas fuera de rango.")
        else:
            m["mapa"] = {"lat": lat, "lon": lon, "modo": modo}
        self.anotar("situar", ref, modo=modo)

    def fijar_camara(self, ref, camara):
        """Guarda la cámara calculada. Las marcas situadas con la anterior dejan de valer."""
        self.evidencia(ref)
        self.datos.setdefault("camaras", {})[ref] = camara
        for m in self.datos.get("marcas", []):
            if m["evidencia"] == ref and m.get("mapa", {}).get("modo") == "camara":
                del m["mapa"]
        self.anotar("camara", ref, esquinas=camara["esquinas"], margen_m=camara["margen_m"])

    # --- Pendientes y estado --------------------------------------------

    def pendiente(self, texto):
        p = {"id": self._nuevo_id("P", "pendientes"), "texto": _texto(texto, "el pendiente"),
             "creado": ahora(), "resuelto": None, "nota": None}
        self.datos["pendientes"].append(p)
        self.anotar("pendiente", p["id"])
        return p

    def resolver(self, ref, nota):
        p = self.pieza(ref)
        if not ref.startswith("P") or p["resuelto"]:
            raise ErrorUso(f"{ref} no es un pendiente abierto.")
        p["resuelto"], p["nota"] = ahora(), _texto(nota, "cómo se resolvió")
        self.anotar("resolver", ref)
        return p

    def cambiar_estado(self, estado):
        if estado not in ESTADOS:
            raise ErrorUso("Estado no válido. Opciones: " + ", ".join(ESTADOS))
        self.datos["estado"] = estado
        self.anotar("estado", self.datos["id"], estado=estado)

    def verificar(self):
        """Devuelve los archivos ausentes o modificados respecto a su huella."""
        fallos = []
        for x in self.datos["evidencias"] + self.datos["derivados"] + self.datos.get("referencias", []):
            ruta = self.ruta(x)
            if not ruta.is_file():
                fallos.append(f"{x['id']}: falta el archivo {x['archivo']}")
            elif sha256(ruta) != x["sha256"]:
                fallos.append(f"{x['id']}: el archivo {x['archivo']} ha cambiado")
        return fallos


def distancia_m(lat1, lon1, lat2, lon2):
    a, b = math.radians(lat1), math.radians(lat2)
    h = math.sin((b - a) / 2) ** 2 + math.cos(a) * math.cos(b) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 2 * 6_371_000 * math.asin(min(1, math.sqrt(h)))


def validar_punto(lat, lon, radio, tipo):
    if tipo not in TIPOS_PUNTO:
        raise ErrorUso("Indica qué señala el punto: " + ", ".join(TIPOS_PUNTO))
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ErrorUso("Coordenadas fuera de rango. El orden es latitud,longitud.")
    if not (radio and 0 < radio < 20_000_000):
        raise ErrorUso("Las coordenadas exigen un radio de incertidumbre en metros.")
    return {"lat": lat, "lon": lon, "radio_m": radio, "tipo": tipo}


def licencia_libre(texto):
    """Devuelve la dirección de la licencia, o «» si no la tiene. Rechaza las que no dejan recortar y publicar."""
    m = LICENCIA_LIBRE.fullmatch(" ".join((texto or "").split()))
    if not m:
        raise ErrorUso(f"«{texto}» no está entre las licencias que permiten recortar y publicar: CC0, CC BY 4.0, "
                       "CC BY-SA 4.0, Dominio público o Propia. Pon solo el enlace, con «fuente».")
    if m[1]:
        return f"https://creativecommons.org/licenses/{m[1][3:].lower()}/{m[2]}/"
    return "https://creativecommons.org/publicdomain/zero/1.0/" if m[0].upper().startswith("CC0") else ""


def carpetas():
    raiz = raiz_expedientes()
    if not raiz.is_dir():
        return []
    return sorted(c for c in raiz.iterdir() if (c / "expediente.json").is_file())
