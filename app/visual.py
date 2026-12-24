"""Informe visual de un expediente: PDF y una imagen para redes. No usa la red ni publica nada."""
import io
import json
import math
from datetime import date
from pathlib import Path

from PIL import Image, ImageOps, ImageStat

import imagen
import plano
from expediente import ErrorUso, distancia_m
from informe import ETIQUETA, PUNTO, VEREDICTO

try:
    import pymupdf as fitz
except ImportError:
    raise ErrorUso("El informe visual necesita PyMuPDF, que no está instalado. El informe en texto sí funciona.")

INK, GRIS, LINEA, MAR, TIERRA, ACENTO, BLANCO, AZUL, EDIFICIO, BORDE, ARENA = (
    tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
    for h in ("16242E", "56656F", "D3DBDF", "7FA9BC", "F4F1EA", "F28C00", "FFFFFF", "0B5C86", "DDD6C8", "B4AA97",
              "E9DDBB"))
ARCHIVOS = {"r": ("segoeui.ttf", "helv"), "b": ("segoeuib.ttf", "hebo"),
            "s": ("seguisb.ttf", "hebo"), "m": ("consola.ttf", "cour")}
FUENTES = {k: (str(p), None) if (p := Path("C:/Windows/Fonts") / a).is_file() else (None, base)
           for k, (a, base) in ARCHIVOS.items()}
MEDIDA = {k: fitz.Font(fontfile=a) if a else fitz.Font(b) for k, (a, b) in FUENTES.items()}
CREDITO = "Datos de © colaboradores de OpenStreetMap, ODbL."
CREDITO_AEREA = "Foto aérea: PNOA, CC BY 4.0 scne.es."
MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre",
         "diciembre")
A4, M = (595, 842), 36
UTIL, HUECO = A4[0] - 2 * M, 28


def _pagina(doc, ancho, alto):
    """Página con las letras ya registradas. Si se añaden después de incrustar un plano, salen ilegibles."""
    p = doc.new_page(width=ancho, height=alto)
    for f, (archivo, base) in FUENTES.items():
        p.insert_font(fontname=base or "F" + f, fontfile=archivo)
    return p


def lineas(s, ancho, t, f):
    salida, actual = [], ""
    for palabra in str(s).split():
        while MEDIDA[f].text_length(palabra, t) > ancho and len(palabra) > 1:  # Palabras sin espacios
            n = len(palabra)
            while n > 1 and MEDIDA[f].text_length(palabra[:n], t) > ancho:
                n -= 1
            salida += [actual] if actual else []
            salida, actual, palabra = salida + [palabra[:n]], "", palabra[n:]
        junta = f"{actual} {palabra}".strip()
        if actual and MEDIDA[f].text_length(junta, t) > ancho:
            salida.append(actual)
            actual = palabra
        else:
            actual = junta
    return salida + ([actual] if actual else [])


def texto(p, x, y, s, ancho, t=9, f="r", c=INK, alto=1.36, uri=None):
    """Escribe desde la parte superior y devuelve la altura siguiente."""
    y0, (archivo, base) = y, FUENTES[f]
    for linea in lineas(s, ancho, t, f):
        p.insert_text((x, y + t * 1.02), linea, fontname=base or "F" + f, fontfile=archivo, fontsize=t, color=c)
        y += t * alto
    if uri and y > y0:
        p.insert_link({"kind": fitz.LINK_URI, "from": fitz.Rect(x, y0, x + ancho, y), "uri": uri})
    return y


def numero(p, x, y, n, r, hueco=False):
    p.draw_circle((x, y), r, color=ACENTO if hueco else BLANCO, fill=BLANCO if hueco else ACENTO,
                  width=r * (.24 if hueco else .16))
    archivo, base = FUENTES["b"]
    t = r * 1.25
    p.insert_text((x - MEDIDA["b"].text_length(str(n), t) / 2, y + t * .36), str(n),
                  fontname=base or "Fb", fontfile=archivo, fontsize=t, color=INK)


def tapar(img, marcas):
    """Pixela las zonas ocultas. Se hace sobre los píxeles, no con un adorno que se pueda quitar."""
    img = img.copy()
    for m in marcas:
        x, y, w, h = m["coords"]
        zona = img.crop((x, y, x + w, y + h))
        lado = max(1, max(w, h) // 6)
        zona = zona.resize((max(1, w // lado), max(1, h // lado)), Image.Resampling.BOX)
        img.paste(zona.resize((w, h), Image.Resampling.NEAREST), (x, y))
    return img


def _jpeg(img):
    img = img.copy()
    img.thumbnail((2400, 2400))
    b = io.BytesIO()
    img.save(b, "JPEG", quality=93)
    return b.getvalue()


def aclarar(img):
    """La ampliación con más luz si es tan oscura que no se distingue nada, y si se ha tocado."""
    if ImageStat.Stat(img.convert("L")).mean[0] >= 60:
        return img, False
    clara = ImageOps.autocontrast(img.convert("L"), cutoff=1)  # En gris: aclarar en color inventa tonos
    return clara.point([round(255 * (v / 255) ** .7) for v in range(256)]).convert("RGB"), True


def foto(p, R, img, marcas, r):
    p.insert_image(R, stream=_jpeg(img))
    k = R.width / img.width

    def q(x, y):
        return fitz.Point(R.x0 + x * k, R.y0 + y * k)
    centros = []
    for n, m in marcas:
        c = m["coords"]
        if m["tipo"] == "linea":
            p.draw_line(q(*c[:2]), q(*c[2:]), color=INK, width=.28 * r)
            p.draw_line(q(*c[:2]), q(*c[2:]), color=ACENTO, width=.16 * r, dashes="[5 3] 0")
            centro = q((c[0] + c[2]) / 2, (c[1] + c[3]) / 2)
        elif m["tipo"] == "caja":
            caja = fitz.Rect(q(c[0], c[1]), q(c[0] + c[2], c[1] + c[3]))
            for color, w in ((INK, .3), (ACENTO, .16)):
                p.draw_rect(caja, color=color, width=w * r)
            centro = caja.tl
        else:
            centro = q(*c)
        # Dentro de la foto y sin pisar otro número.
        margen = r + 2
        x = min(max(centro.x, R.x0 + margen), R.x1 - margen)
        y = min(max(centro.y, R.y0 + margen), R.y1 - margen)
        while any(math.hypot(x - a, y - b) < 2.1 * r for a, b in centros) and x + 2.2 * r < R.x1 - margen:
            x += 2.2 * r
        centros.append((x, y))
        numero(p, x, y, n, r)


def norte_y_escala(c, R, k, z=1, ocupado=()):
    c.draw_rect((R.x0 + 6 * z, R.y0 + 6 * z, R.x0 + 26 * z, R.y0 + 48 * z), color=None, fill=BLANCO, fill_opacity=.8)
    n = fitz.Point(R.x0 + 16 * z, R.y0 + 32 * z)
    c.draw_line(n, n - (0, 17 * z), color=INK, width=1.1 * z)
    c.draw_polyline([n - (3.5 * z, 12 * z), n - (0, 19 * z), n - (-3.5 * z, 12 * z)], color=INK, width=1.1 * z)
    texto(c, n.x - 3 * z, n.y + 1 * z, "N", 12 * z, 8 * z, "b")
    metros = 10 ** math.floor(math.log10(R.width / k / 3))
    metros *= max(f for f in (1, 2, 5) if metros * f * k <= R.width / 3)
    # A la derecha, salvo que ahí tape la cámara o más marcas que a la izquierda.
    lados, y = (R.x1 - metros * k - 10 * z, R.x0 + 10 * z), R.y1 - 9 * z
    tapa = [sum(x - 13 * z < o.x < x + metros * k + 13 * z and o.y > y - 23 * z for o in ocupado) for x in lados]
    a = fitz.Point(lados[tapa[1] < tapa[0]], y)
    c.draw_rect((a.x - 5 * z, a.y - 15 * z, a.x + metros * k + 5 * z, a.y + 4 * z), color=None, fill=BLANCO, fill_opacity=.8)
    c.draw_line(a, a + (metros * k, 0), color=INK, width=1.4 * z)
    texto(c, a.x, a.y - 13 * z, f"{metros / 1000:g} km" if metros >= 1000 else f"{metros:g} m", 60 * z, 7.5 * z)


def leer_aerea(ruta, limites, credito=None):
    """Imagen vista desde arriba, con el norte arriba, sus límites en grados y a quién hay que citar."""
    try:
        o, s, e, n = (float(v) for v in (limites or "").split(","))
        if not (-180 <= o < e <= 180 and -90 <= s < n <= 90):
            raise ValueError
        with Image.open(ruta or "") as i:
            return i.convert("RGB"), (o, s, e, n), f"Foto aérea: {credito.strip().rstrip('.')}." if credito else CREDITO_AEREA
    except (OSError, ValueError):
        raise ErrorUso("No se puede usar la foto aérea. Hacen falta --aerea con la imagen y "
                       "--limites=oeste,sur,este,norte.")


def _poner_aerea(c, aerea, q, R):
    """Coloca la foto aérea en su sitio, recortada a lo que se ve."""
    img, (o, s, e, n), _ = aerea
    T = fitz.Rect(q(n, o), q(s, e))
    V = T & R
    if V.is_empty or V.get_area() < .98 * R.get_area():
        gx, gy = (e - o) / T.width, (n - s) / T.height  # Grados por punto del plano
        x, y = o + ((R.x0 + R.x1) / 2 - T.x0) * gx, n - ((R.y0 + R.y1) / 2 - T.y0) * gy
        lado = .75 * max(R.width, R.height)  # Un cuadrado holgado: el informe lleva planos apaisados y verticales
        pide = (x - lado * gx, y - lado * gy, x + lado * gx, y + lado * gy)
        raise ErrorUso("La foto aérea no cubre todo el plano. Descárgala con --limites=" + ",".join(f"{v:.5f}" for v in pide))
    kx, ky = img.width / T.width, img.height / T.height
    corte = (math.floor((V.x0 - T.x0) * kx), math.floor((V.y0 - T.y0) * ky),
             math.ceil((V.x1 - T.x0) * kx), math.ceil((V.y1 - T.y0) * ky))
    donde = fitz.Rect(T.x0 + corte[0] / kx, T.y0 + corte[1] / ky, T.x0 + corte[2] / kx, T.y0 + corte[3] / ky)
    c.insert_image(donde, stream=_jpeg(img.crop(corte)), keep_proportion=False)


def _base(c, elementos, q, R, k, z=1, aerea=False):
    """Calles y edificios. `q` pasa de latitud y longitud a puntos de la página."""
    formas = [(e, [q(a["lat"], a["lon"]) for a in e["geometry"]]) for e in elementos]
    formas = [(e, g) for e, g in formas if len(g) > 1 and fitz.Rect(
        min(a.x for a in g), min(a.y for a in g), max(a.x for a in g) + .1, max(a.y for a in g) + .1).intersects(R)]
    if aerea:  # La foto ya enseña el terreno: solo hacen falta los nombres de las calles.
        return [(e, g) for e, g in formas if e["tags"].get("highway")]
    for e, g in formas:
        if e["tags"].get("natural") == "beach":
            c.draw_polyline(g, color=BORDE, fill=ARENA, width=.6 * z, closePath=True)
    for e, g in formas:
        if e["tags"].get("natural") == "coastline":
            c.draw_polyline(g, color=MAR, width=2.2 * z)
    calles = [(e, g) for e, g in formas if e["tags"].get("highway")]
    for color, extra in ((LINEA, 1.5 * z), (BLANCO, 0)):
        for e, g in calles:
            ancha = e["tags"]["highway"] not in ("footway", "steps", "path", "cycleway", "service", "corridor")
            c.draw_polyline(g, color=color, width=(6 if ancha else 1.5) * k + extra, lineJoin=1, lineCap=1)
    for e, g in formas:
        if plano.edificio(e):
            c.draw_polyline(g, color=BORDE, fill=EDIFICIO, width=.6 * z, closePath=True)
    return calles


def _rotulos(c, calles, R, t, aerea=False):
    """Nombre de cada calle sobre su tramo visible más largo."""
    tramos = {}
    dentro = R + (t, t, -t, -t)
    for e, g in calles:
        nombre = e["tags"].get("name")
        for a, b in zip(g, g[1:]):
            vistos = [a + (b - a) * (i / 40) for i in range(41)]
            vistos = [v for v in vistos if dentro.contains(v)]
            if nombre and len(vistos) > 1:
                largo = abs(vistos[-1] - vistos[0])
                if largo > tramos.get(nombre, (0,))[0]:
                    tramos[nombre] = (largo, vistos[0], vistos[-1])
    archivo, base = FUENTES["s"]
    for nombre, (largo, a, b) in tramos.items():
        ancho = MEDIDA["s"].text_length(nombre, t)
        if ancho > largo * .95:
            continue
        if a.x > b.x:
            a, b = b, a
        # Hacia el extremo de arriba, para no tapar la zona de la cámara y las marcas.
        medio = a + (b - a) * (ancho / 2 / largo + .02 if a.y < b.y else 1 - ancho / 2 / largo - .02)
        giro = fitz.Matrix(-math.degrees(math.atan2(b.y - a.y, b.x - a.x)))
        # Sobre la foto aérea, letras blancas con borde oscuro.
        borde = [{"render_mode": 1, "color": INK, "border_width": .22}] if aerea else []
        estilos = [*borde, {"color": BLANCO if aerea else GRIS}]
        for estilo in estilos:
            c.insert_text(medio + (-ancho / 2, t * .35), nombre, fontname=base or "Fs", fontfile=archivo, fontsize=t,
                          morph=(medio, giro), **estilo)


def _modo(marca):
    return (marca.get("mapa") or {}).get("modo")


def alcance_cono(lejos):
    """Metros que se dibuja el cono. Pasa siempre de la marca situada más lejana, también si es una montaña."""
    return max(min(lejos * 1.3, 400), lejos * 1.1, 40)


def plano_camara(p, R, cam, elementos, marcas, hitos, z=1, aerea=None):
    """Plano con el punto de la cámara, su cono de visión y las marcas de la foto."""
    m, _ = plano.metros(cam["lat"], cam["lon"])
    situadas = [(n, m(x["mapa"]["lat"], x["mapa"]["lon"])) for n, x in marcas if _modo(x) not in (None, "lejos")]
    lejanas = [(n, plano.rumbo_pixel(cam, *plano.centro(x))) for n, x in marcas if _modo(x) == "lejos"]
    lejos = max([math.hypot(*a) for _, a in situadas] or [40])
    alcance = alcance_cono(lejos)
    izq, der = (plano.rumbo_pixel(cam, x, cam["alto"] / 2) for x in (0, cam["ancho"]))
    der = izq + (der - izq) % (2 * math.pi)
    abanico = [izq + (der - izq) * i / 90 for i in range(91)]
    borde = [(alcance * math.sin(t), alcance * math.cos(t)) for t in abanico]
    puntos = [(0, 0), *borde] + [a for _, a in situadas] + [m(*h[1:]) for h in hitos]
    puntos += [(s * cam["margen_m"], s * cam["margen_m"]) for s in (-.8, .8)]
    puntos += [(1.12 * alcance * math.sin(t), 1.12 * alcance * math.cos(t)) for _, t in lejanas]
    x0, x1 = min(a[0] for a in puntos), max(a[0] for a in puntos)
    y0, y1 = min(a[1] for a in puntos), max(a[1] for a in puntos)
    k = min(R.width / (x1 - x0 + 24), R.height / (y1 - y0 + 24),  # 12 m por lado, y nunca menos que un punto entero
            (R.width - 20 * z) / (x1 - x0), (R.height - 20 * z) / (y1 - y0))
    cx, cy, ox, oy = (x0 + x1) / 2, (y0 + y1) / 2, (R.x0 + R.x1) / 2, (R.y0 + R.y1) / 2

    def q(a):
        return fitz.Point(ox + (a[0] - cx) * k, oy - (a[1] - cy) * k)
    d = fitz.open()
    c = _pagina(d, p.rect.width, p.rect.height)
    c.draw_rect(R, color=None, fill=TIERRA)
    if aerea:
        _poner_aerea(c, aerea, lambda lat, lon: q(m(lat, lon)), R)
    calles = _base(c, elementos, lambda lat, lon: q(m(lat, lon)), R, k, z, bool(aerea))
    O = q((0, 0))
    c.draw_polyline([O, *map(q, borde)], color=ACENTO, fill=ACENTO, fill_opacity=.1, closePath=True,
                    width=(1.5 if aerea else .8) * z, dashes=f"[{3 * z} {2 * z}] 0")
    muros = plano.paredes(cam, elementos, alcance)
    fino = [izq + (der - izq) * i / 360 for i in range(361)]
    visto = [(t, plano.rayo(muros, t, alcance) or alcance) for t in fino]
    c.draw_polyline([O] + [q((r * math.sin(t), r * math.cos(t))) for t, r in visto], color=None, fill=ACENTO,
                    fill_opacity=.2 if aerea else .38, closePath=True)
    _rotulos(c, calles, R, 8.5 * z, bool(aerea))
    if aerea:
        c.draw_circle(O, cam["margen_m"] * k, color=BLANCO, width=2.6 * z, stroke_opacity=.75)
    c.draw_circle(O, cam["margen_m"] * k, color=AZUL, width=1 * z, dashes=f"[{2 * z} {2 * z}] 0")
    for nombre, lat, lon in hitos:
        B = q(m(lat, lon))
        c.draw_circle(B, 2.8 * z, color=BLANCO, fill=INK, width=.7 * z)
        ancho = min(110 * z, MEDIDA["b"].text_length(nombre, 8 * z) + 1)
        texto(c, B.x + 6 * z if B.x + 6 * z + ancho < R.x1 else B.x - 6 * z - ancho, B.y - 5 * z, nombre, 110 * z,
              8 * z, "b", alto=1.15)
    for n, a in situadas:
        B = q(a)
        numero(c, B.x, B.y, n, 7.5 * z)
    puestas = [q(a) for _, a in situadas]
    for n, t in lejanas:  # En el borde del cono, con una flecha hacia fuera. Si otra lo tapa, algo más adentro
        B, u = q((alcance * math.sin(t), alcance * math.cos(t))), fitz.Point(math.sin(t), -math.cos(t)) * z
        for _ in range(8):
            if all(abs(B - otra) > 16 * z for otra in puestas):
                break
            B = B - u * 6
        puestas.append(B)
        v = fitz.Point(-u.y, u.x)
        c.draw_polyline([B + u * 8 + v * 5, B + u * 16, B + u * 8 - v * 5], color=None, fill=ACENTO, closePath=True)
        numero(c, B.x, B.y, n, 7.5 * z, True)
    c.draw_circle(O, 6 * z, color=BLANCO, fill=AZUL, width=1.6 * z)
    norte_y_escala(c, R, k, z, [O, *puestas])
    p.show_pdf_page(R, d, 0, clip=R)
    p.draw_rect(R, color=LINEA, width=.7 * z)


def plano_esquinas(destino, elementos, centro, radio, puntos):
    """Dibujo de trabajo: edificios de la zona con sus esquinas numeradas."""
    doc = fitz.open()
    p = _pagina(doc, 1500, 1500)
    m, _ = plano.metros(*centro)
    k = 720 / radio

    def q(lat, lon):
        e, n = m(lat, lon)
        return fitz.Point(750 + e * k, 750 - n * k)
    p.draw_rect(p.rect, color=None, fill=TIERRA)
    _rotulos(p, _base(p, elementos, q, p.rect, k), p.rect, 18)
    for n, a in enumerate(puntos, 1):
        p.draw_circle(q(*a), 2.5, color=None, fill=ACENTO)
        texto(p, q(*a).x + 3, q(*a).y - 7, n, 40, 12, "b")
    norte_y_escala(p, p.rect, k, 2)
    p.get_pixmap(alpha=False).save(destino)


CARDINALES = ("norte", "nornoreste", "noreste", "estenoreste", "este", "estesureste", "sureste", "sursureste", "sur",
              "sursuroeste", "suroeste", "oestesuroeste", "oeste", "oestenoroeste", "noroeste", "nornoroeste")


def _explica(cam, marcas):
    hacia = CARDINALES[round(cam["rumbo"] / 22.5) % 16]
    s = (f"El punto azul es la cámara y el círculo, su margen de unos {cam['margen_m']:g} m. Mira al {hacia} "
         f"({cam['rumbo']:.0f}°) y abarca unos {cam['angulo']:.0f}°. ")
    if cam.get("metodo"):
        s += f"{_frase(cam['metodo'])} El cono no tiene en cuenta el relieve."
    else:
        s += (f"Lo naranja intenso es la parte del cono que los edificios dejan ver. Se ha calculado con "
              f"{cam['esquinas']} esquinas de edificios.")
    if any(_modo(x) == "lejos" for _, x in marcas):
        s += " Los números blancos con flecha solo indican la dirección: están más lejos."
    fuera = [str(n) for n, x in marcas if not x.get("mapa")]
    if fuera:
        s += f" Sin situar en el plano: {', '.join(fuera)}."
    return s


def croquis(p, R, punto, elementos, hitos):
    kx, ky = 111320 * math.cos(math.radians(punto["lat"])), 110850

    def m(lat, lon):
        return (lon - punto["lon"]) * kx, (lat - punto["lat"]) * ky
    puntos = [(0, 0)] + [m(*h[1:]) for h in hitos]
    radio = punto["radio_m"] * 1.25
    x0, x1 = min(-radio, *(a[0] for a in puntos)), max(radio, *(a[0] for a in puntos))
    y0, y1 = min(-radio, *(a[1] for a in puntos)), max(radio, *(a[1] for a in puntos))
    k = min(R.width / (x1 - x0), R.height / (y1 - y0)) * (.86 if hitos else 1)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    ox, oy = (R.x0 + R.x1) / 2, (R.y0 + R.y1) / 2

    def q(a):
        return fitz.Point(ox + (a[0] - cx) * k, oy - (a[1] - cy) * k)
    # En una página propia para que el dibujo quede recortado al marco.
    d = fitz.open()
    c = _pagina(d, A4[0], A4[1])
    c.draw_rect(R, color=None, fill=TIERRA)
    for e in elementos:
        etiquetas = e.get("tags", {})
        g = [q(m(a["lat"], a["lon"])) for a in e.get("geometry") or [] if a]
        if len(g) < 2:
            continue
        if etiquetas.get("natural") == "coastline":
            c.draw_polyline(g, color=MAR, width=2.2)
        elif etiquetas.get("highway"):
            c.draw_polyline(g, color=LINEA, width=2.6)
            c.draw_polyline(g, color=BLANCO, width=1.6)
    A = q((0, 0))
    c.draw_circle(A, punto["radio_m"] * k, color=ACENTO, fill=ACENTO, fill_opacity=.2, width=1.2)
    c.draw_circle(A, 2.4, color=BLANCO, fill=INK, width=.7)
    for (nombre, _, _), a in zip(hitos, puntos[1:]):
        B = q(a)
        c.draw_circle(B, 2.8, color=BLANCO, fill=INK, width=.7)
        ancho = min(90, MEDIDA["b"].text_length(nombre, 8) + 1)
        x = B.x + 6 if B.x + 6 + ancho < R.x1 else B.x - 6 - ancho
        texto(c, x, B.y - 5, nombre, 90, 8, "b", alto=1.15)
    norte_y_escala(c, R, k)
    p.show_pdf_page(R, d, 0, clip=R)
    p.draw_rect(R, color=LINEA, width=.7)


class Flujo:
    """Columna de texto que abre una página nueva cuando no cabe lo siguiente."""

    def __init__(self, doc, p, x, y, ancho, columnas=1):
        self.doc, self.p, self.x, self.y, self.ancho = doc, p, x, y, ancho
        self.columnas, self.columna, self.arriba = columnas, 1, y
        self.libre = y

    def cabe(self, alto):
        if self.y + alto <= self.p.rect.height - (66 if self.columnas == 1 else M):
            return
        if self.columna < self.columnas:
            return self.salta()
        self.p = _pagina(self.doc, self.p.rect.width, self.p.rect.height)
        self.columna, self.x, self.y, self.arriba = 1, M, M, M
        self.ancho = (self.p.rect.width - 2 * M - HUECO * (self.columnas - 1)) / self.columnas

    def salta(self):
        """Pasa a la segunda columna, si la hay y aún no se ha llegado."""
        if self.columna < self.columnas:
            self.libre = self.y
            self.columna, self.x, self.y = self.columna + 1, self.x + self.ancho + HUECO, self.arriba

    def cierre(self, alto):
        """Sitio para el pie: aquí, o bajo la primera columna antes que abrir una página solo para él."""
        fondo = self.p.rect.height - M
        if self.columna > 1 and self.y + alto > fondo >= self.libre + alto:
            self.columna, self.x, self.y = 1, self.x - self.ancho - HUECO, self.libre
        self.cabe(alto)

    def titulo(self, s, sigue=""):
        """Un título no se queda solo al pie de la columna: pasa a la siguiente con el párrafo que lo sigue."""
        self.cabe(max(44, 20 + len(lineas(sigue, self.ancho, 8.7, "r")) * 8.7 * 1.38))
        self.y = texto(self.p, self.x, self.y, s, self.ancho, 11, "b") + 2

    def parrafo(self, s, t=8.7, f="r", c=INK, uri=None, tras=5):
        self.cabe(len(lineas(s, self.ancho, t, f)) * t * 1.38)
        self.y = texto(self.p, self.x, self.y, s, self.ancho, t, f, c, 1.38, uri) + tras


def _grados(v):
    """Hasta cinco decimales, que equivalen a un metro."""
    return f"{round(v, 5):.10g}"


def _autoria(r):
    return f"{r['autor']}, {r['licencia']}{', recortada' if r['recorte'] else ''} [{r['fuente']}]"


def _vigente(exp, dimension):
    v = [a["versiones"][-1] for a in exp.datos["afirmaciones"] if a["dimension"] == dimension]
    return v[-1] if v else None


def comprobacion(exp, ref):
    """El cálculo de «afinar», si corresponde a esta foto y al punto que se declara. Si no, por qué se deja fuera."""
    ruta, punto = exp.carpeta / "afinar.json", (_vigente(exp, "lugar") or {}).get("punto")
    if not ruta.is_file():
        return None, None
    d = json.loads(ruta.read_text("utf-8"))
    if d.get("foto") != ref:
        return None, "se hizo con otra foto"
    if "trazos" not in d:
        return None, "es de una versión anterior: repite «afinar»"
    r = d["resultado"]
    if not punto or distancia_m(punto["lat"], punto["lon"], r["lat"], r["lon"]) > punto["radio_m"]:
        return None, "su punto no cae dentro del lugar declarado"
    return d, None


def _hitos(crudos):
    salida = []
    for h in crudos or []:
        nombre, _, c = h.rpartition(":")
        try:
            lat, lon = (float(x) for x in c.split(","))
        except ValueError:
            nombre = ""
        if not nombre.strip() or not (-90 <= lat <= 90 and -180 <= lon <= 180):
            raise ErrorUso(f"Hito no válido «{h}». Usa «Nombre: lat,lon».")
        salida.append((nombre.strip(), lat, lon))
    return salida


def _frase(s):
    s = " ".join(s.split())
    return s[:1].upper() + s[1:] + ("" if s.endswith((".", "?", "!")) else ".")


def _dia(d):
    return f"{d.day} de {MESES[d.month - 1]} de {d.year}"


def _creditos(aerea):
    return f"{aerea[2]} {CREDITO}" if aerea else CREDITO


def _lamina(doc, hoja, img, marcas, cam, elementos, hitos, titulo, subtitulo, lugar, fecha, nota, aerea):
    """Foto y plano en la misma hoja, con los mismos números. Lado a lado o, si la foto es apaisada, una sobre otro."""
    p, (W, H), m = _pagina(doc, *hoja), hoja, 28
    u, apaisada = W - 2 * m, W > H
    p.draw_rect(p.rect, color=None, fill=BLANCO)
    # Cabecera: título a la izquierda y datos a la derecha.
    dx, dw = W - m - 178, 178
    y = texto(p, m, 24, titulo, u - dw - 20, 21, "b", alto=1.2) + 2
    y = texto(p, m, y, subtitulo, u - dw - 20, 11, "r", GRIS)
    z = texto(p, dx, 25, f"Lugar: {ETIQUETA[lugar['dictamen']].lower()}", dw, 10.5, "s", alto=1.25)
    if lugar["punto"]:
        c = lugar["punto"]
        z = texto(p, dx, z, f"{_grados(c['lat'])}, {_grados(c['lon'])}", dw, 10.5, "m", alto=1.25)
        z = texto(p, dx, z, f"{PUNTO[c['tipo']].capitalize()}, radio de {c['radio_m']:g} m", dw, 8, "r", GRIS)
    if fecha:
        z = texto(p, dx, z, f"Fecha: {ETIQUETA[fecha['dictamen']].lower()}", dw, 8, "r", GRIS)
        cual = _frase(fecha["texto"])
        if fecha["dictamen"] != "indeterminado" and len(lineas(cual, dw, 8, "r")) < 4:  # Si es largo, solo en la página 2
            z = texto(p, dx, z, cual, dw, 8, "r", GRIS)
    y = max(y, z) + 9
    # Leyenda y pie se miden antes para dar a las imágenes todo lo que quede.
    n_col = max(3, min(5, len(marcas) if len(marcas) < 6 else (len(marcas) + 1) // 2)) if apaisada else 3
    cw = (u - 12 * (n_col - 1)) / n_col
    filas = [marcas[i:i + n_col] for i in range(0, len(marcas), n_col)]
    altos = [max(len(lineas(x["titulo"], cw - 18, 8.8, "s")) * 10.6 + len(lineas(x["detalle"], cw - 18, 7.6, "r")) * 9.8
                 for _, x in f) + 5 for f in filas]
    pie = f"{_explica(cam, marcas)} {_creditos(aerea)} {nota}"
    alto = H - 20 - len(lineas(pie, u, 7.2, "r")) * 9.4 - 4 - sum(altos) - 10 - y
    if alto < 240:
        raise ErrorUso("Los textos no dejan sitio a las imágenes. Acorta el título, el subtítulo o los detalles.")
    razon = img.width / img.height
    if apaisada:
        ancho = min(alto * razon, u * .5)
        F = fitz.Rect(m, y, m + ancho, y + ancho / razon)
        P = fitz.Rect(F.x1 + 10, y, W - m, F.y1)
        fin = F.y1
    else:
        ancho = min(u, alto * .55 * razon)
        F = fitz.Rect((W - ancho) / 2, y, (W + ancho) / 2, y + ancho / razon)
        P = fitz.Rect(m, F.y1 + 9, W - m, y + alto)
        fin = P.y1
    foto(p, F, img, marcas, 8)
    plano_camara(p, P, cam, elementos, marcas, hitos, 1, aerea)
    y = fin + 10
    for fila, a in zip(filas, altos):
        for i, (n, x) in enumerate(fila):
            cx = m + i * (cw + 12)
            numero(p, cx + 6.5, y + 6.5, n, 6.5, _modo(x) == "lejos")
            b = texto(p, cx + 18, y, x["titulo"], cw - 18, 8.8, "s", alto=1.2)
            texto(p, cx + 18, b, x["detalle"], cw - 18, 7.6, "r", GRIS, 1.28)
        y += a
    texto(p, m, y + 4, pie, u, 7.2, "r", GRIS, 1.3)
    return p


def _portada(doc, img, vertical, marcas, titulo, subtitulo, lugar, fecha, nota):
    """Primera página cuando no hay cámara calculada: foto con marcas y conclusiones."""
    punto = lugar["punto"]
    p = _pagina(doc, A4[0], A4[1])
    y = texto(p, M, 30, titulo, UTIL, 21, "b", alto=1.2) + 3
    y = texto(p, M, y, subtitulo, UTIL, 11, "r", GRIS) + 12
    if vertical:
        ancho = min(387, (786 - y) * img.width / img.height)
        R = fitz.Rect(M, y, M + ancho, y + ancho * img.height / img.width)
        x, w = R.x1 + 16, A4[0] - M - R.x1 - 16
    else:
        ancho = min(UTIL, 400 * img.width / img.height)
        R = fitz.Rect(M, y, M + ancho, y + ancho * img.height / img.width)
        x, y, w = M, R.y1 + 14, 150
    foto(p, R, img, marcas, 8.5)

    def campo(y, nombre, valor, notas, f="s"):
        y = texto(p, x, y, nombre, w, 8, "r", GRIS)
        for v in valor:
            y = texto(p, x, y, v, w, 10.5, f, alto=1.25)
        return texto(p, x, y + 1, notas, w, 7.6, "r", GRIS, 1.3) + 8
    inicio = y
    y = campo(y, "Lugar", [ETIQUETA[lugar["dictamen"]]], _frase(lugar["texto"]))
    if punto:
        y = campo(y, "Coordenadas", [_grados(punto["lat"]), _grados(punto["lon"])],
                  f"Señalan: {PUNTO[punto['tipo']]}. Radio de {punto['radio_m']:g} m.", "m")
    if fecha:
        y = campo(y, "Fecha", [ETIQUETA[fecha["dictamen"]]], _frase(fecha["texto"]))
    if vertical:
        p.draw_line((x, y), (x + w, y), color=LINEA, width=.8)
        y += 9
        columnas = [(x, y, w, marcas)]
    else:
        mitad, cw = (len(marcas) + 1) // 2, (UTIL - 150 - 40) / 2
        columnas = [(M + 170, inicio, cw, marcas[:mitad]), (M + 190 + cw, inicio, cw, marcas[mitad:])]
    fondo = y
    for cx, cy, cw, grupo in columnas:
        for n, m in grupo:
            numero(p, cx + 6.5, cy + 6.5, n, 6.5)
            cy = texto(p, cx + 18, cy, m["titulo"], cw - 18, 8.6, "s", alto=1.2)
            cy = texto(p, cx + 18, cy, m["detalle"], cw - 18, 7.6, "r", GRIS, 1.28) + 6
        fondo = max(fondo, cy)
    if fondo > 806:
        raise ErrorUso("Los textos no caben en la primera página. Acorta el dictamen o los detalles de las marcas.")
    texto(p, M, max(R.y1 + 6, 812) if fondo > 790 else 800, nota, UTIL, 7.6, "r", GRIS)

def generar(exp, ref, titulo, subtitulo="", mapa=None, hitos=None, aerea=None):
    d, pieza = exp.datos, exp.evidencia(ref)
    if not ref.startswith("E"):
        raise ErrorUso("El informe visual parte de un original (E1).")
    if exp.verificar():
        raise ErrorUso("Hay archivos que no coinciden con su huella. Ejecuta «verificar» antes.")
    lugar, fecha = _vigente(exp, "lugar"), _vigente(exp, "fecha")
    if not lugar:
        raise ErrorUso("Falta el dictamen de lugar. Puede ser «indeterminado».")
    hitos, elementos, punto = _hitos(hitos), [], lugar["punto"]
    if mapa:
        elementos = plano.leer(mapa)
    cam = d.get("camaras", {}).get(ref) if elementos else None
    if aerea and not cam:
        raise ErrorUso("La foto aérea necesita --mapa y la cámara calculada.")
    if (mapa or hitos) and not punto:
        raise ErrorUso("El croquis necesita un lugar con coordenadas y radio.")

    propias = [m for m in d.get("marcas", []) if m["evidencia"] == ref and not m["retirada"]]
    marcas = list(enumerate((m for m in propias if m["tipo"] != "tapar"), 1))
    if len(marcas) > 9:
        raise ErrorUso("Hay más de nueve marcas y no se leerían. Retira alguna con «desmarcar».")
    ocultas = [m for m in propias if m["tipo"] == "tapar"]
    img = tapar(imagen.orientada(exp.ruta(pieza)), ocultas)
    vertical = img.height > img.width * 1.15
    revision = next((r for a in reversed(d["afirmaciones"]) if a["versiones"][-1] is lugar
                     for r in reversed(a.get("revisiones", []))), None)
    aviso = "Elaborado con ayuda de IA. " + ("Revisado por otro modelo, no por una persona." if revision
                                             else "Sin revisión independiente.")
    nota = ("Las marcas son observaciones hechas al mirar la foto, no mediciones."
            + (" Las zonas pixeladas protegen la identidad de las personas." if ocultas else "") + f" {aviso}")

    calculo = comprobacion(exp, ref)[0]
    if calculo:
        import afinar  # Necesita NumPy, igual que la orden que hizo el cálculo.
        calculo["imagen"] = afinar.pintar(img, calculo["trazos"], calculo["margen"])

    def montar(tope):
        """El PDF completo, con las ampliaciones de la página 2 a esa altura como mucho."""
        # Página 1: con cámara calculada, foto y plano juntos.
        doc = fitz.open()
        subtitulo_pdf, hoja = subtitulo or d["pregunta"], A4
        if cam:
            hoja = A4[::-1] if vertical else A4
            _lamina(doc, hoja, img, marcas, cam, elementos, hitos, titulo, subtitulo_pdf, lugar, fecha, nota, aerea)
        else:
            _portada(doc, img, vertical, marcas, titulo, subtitulo_pdf, lugar, fecha, nota)

        # Página 2 en adelante: ampliaciones, croquis, razones y fuentes.
        p, util = _pagina(doc, *hoja), hoja[0] - 2 * M
        y = texto(p, M, 30, "Cómo encajan las pistas", util, 18, "b") + 6
        amplias = [(n, m) for n, m in marcas if m["ampliar"]][:3]
        ajenas = {r["marca"]: r for r in d.get("referencias", []) if r["marca"] in {m["id"] for _, m in amplias}}
        if amplias:
            filas, claras = [], []  # Cada ampliación y, a su lado, la foto ajena con la que se compara
            for n, m in amplias:
                a, b, w, h = m["coords"]
                t, tocada = aclarar(img.crop((a, b, a + w, b + h)))
                claras += [str(n)] * tocada
                filas.append([(n, t, False)])
                if m["id"] in ajenas:
                    filas[-1].append((n, imagen.orientada(exp.carpeta / ajenas[m["id"]]["archivo"]), True))

            def altura(tiras):
                return min(tope, (util - 12 * (len(tiras) - 1)) / sum(t.width / t.height for _, t, _ in tiras))
            if altura(sum(filas, [])) >= 48:
                filas = [sum(filas, [])]
            else:  # Tan apaisadas que en una sola fila no se verían: una fila por señal
                tope = min(tope, 90)
            for tiras in filas:
                alto, cx = altura(tiras), M
                for n, t, ajena in tiras:
                    R = fitz.Rect(cx, y, cx + alto * t.width / t.height, y + alto)
                    p.insert_image(R, stream=_jpeg(t))
                    numero(p, R.x0 + 10, R.y0 + 10, n, 7.5, ajena)
                    cx = R.x1 + 12
                y += alto + 8
            pie = "Ampliaciones: " + ", ".join(f"{m['titulo']} ({n})" for n, m in amplias) + "."
            if claras:
                pie += f" Aclaradas y en gris para que se distingan: {', '.join(claras)}."
            if ajenas:
                pie += (" El mismo número en blanco señala la foto ajena con la que se compara: "
                        + "; ".join(dict.fromkeys(_autoria(ajenas[m["id"]]) for _, m in amplias if m["id"] in ajenas)) + ".")
            y = texto(p, M, y - 3, pie, util, 8, "r", GRIS) + 10
        dos = hoja[0] > hoja[1]
        f = Flujo(doc, p, M, y, (util - HUECO) / 2 if dos else util, 2 if dos else 1)
        fin_croquis = y
        if cam:
            for nombre, v in (("Lugar", lugar), ("Fecha", fecha)):
                if v:
                    f.titulo(f"{nombre}: {ETIQUETA[v['dictamen']].lower()}")
                    f.parrafo(_frase(v["texto"]), tras=10)
        elif punto and (elementos or hitos):
            C = fitz.Rect(M, y, M + 262, y + 236)
            croquis(p, C, punto, elementos, hitos)
            pie = f"Croquis. El círculo marca los {punto['radio_m']:g} m de radio."
            if elementos:
                pie += " " + CREDITO
            fin_croquis = texto(p, M, C.y1 + 4, pie, 262, 7.6, "r", GRIS) + 10
            f.x, f.y, f.ancho = C.x1 + 20, y - 2, UTIL - 262 - 20

        if calculo:
            t = calculo["imagen"]
            alto = min(300, f.ancho * t.height / t.width)
            f.cabe(alto + 80)
            f.titulo("Comprobación por cálculo")
            f.p.insert_image(fitz.Rect(f.x, f.y + 3, f.x + alto * t.width / t.height, f.y + 3 + alto), stream=_jpeg(t))
            f.y += alto + 8
            hechos = calculo["trazos"]
            f.parrafo("En rojo, el perfil de montañas que se vería desde el punto calculado según el relieve."
                      + (" En amarillo, dónde deberían caer las demás pistas; en azul, dónde están en la foto."
                         if hechos["laderas"] or hechos["conocidos"] else "")
                      + " A la derecha, con el norte arriba, los puntos desde los que se vería lo mismo: en naranja con todas"
                        " las pistas, más claro si una fallara. En gris, los probados que no encajan. El círculo es el margen: "
                      + (f"más de {calculo['margen']} m." if calculo["toca_el_borde"] else f"{calculo['margen']} m.")
                      + (f" Es solo el de este cálculo: el radio de {punto['radio_m']:g} m que se declara cuenta también con"
                         " las demás pruebas." if round(punto["radio_m"]) != round(calculo["margen"]) else ""),
                      8, c=GRIS, tras=10)

        for encabezado, grupo in (("Qué apoya el lugar", "apoya"), ("Contexto, no es prueba", "contexto"),
                                  ("Objeciones", "contra")):
            if lugar.get(grupo):
                razones = [f"{_frase(c['detalle'])} [{c['ref']}]" for c in lugar[grupo]]
                f.titulo(encabezado, razones[0])
                for s in razones:
                    f.parrafo(s)
                f.y += 5
        descartes = [h for h in d.get("hipotesis", []) if h["dimension"] == "lugar" and h["estado"] == "descartada"]
        if descartes:
            sitios = [" ".join([_frase(h["texto"])] + [f"{_frase(c['detalle'])} [{c['ref']}]"
                                                       for c in h["descarte"]["citas"]]) for h in descartes]
            f.titulo("Qué otros sitios se descartaron", sitios[0])
            for s in sitios:
                f.parrafo(s)
            f.y += 5
        if revision:
            actual = next(len(a["versiones"]) for a in d["afirmaciones"] if a["versiones"][-1] is lugar)
            cual = "este dictamen" if revision["version"] == actual else "el dictamen anterior, ya corregido"
            s = (f"Otro modelo, {revision['modelo']}, intentó desmentir {cual}. Su conclusión: "
                 f"{VEREDICTO[revision['veredicto']]}. {_frase(revision['motivo'])}"
                 + "".join(f" [{x}]" for x in sorted({c["ref"] for c in revision["citas"]})))
            f.titulo("Segunda revisión", s)
            f.parrafo(s)
            if revision["alternativa"]:
                f.parrafo(f"Propone: {_frase(revision['alternativa'])}")
            f.y += 5
        if not cam:
            if f.p is p:
                f.y = max(f.y, fin_croquis)
            f.x, f.ancho = M, UTIL
        elif f.p is p:
            f.salta()
        if fecha and any(fecha.get(g) for g in ("apoya", "contexto", "contra")):
            f.titulo("Qué se sabe de la fecha" if fecha["dictamen"] == "indeterminado" else "Por qué esa fecha")
            for grupo, antes in (("apoya", ""), ("contexto", "Contexto: "), ("contra", "Objeción: ")):
                for c in fecha.get(grupo, []):
                    f.parrafo(f"{antes}{_frase(c['detalle'])} [{c['ref']}]", tras=3)
            f.y += 7
        otros = [(n, v) for n, v in (("Origen de la imagen", _vigente(exp, "origen")), ("Autoría", _vigente(exp, "autoria"))) if v]
        for nombre, v in otros:
            f.titulo(f"{nombre}: {ETIQUETA[v['dictamen']].lower()}", _frase(v["texto"]))
            f.parrafo(_frase(v["texto"]), tras=3)
            for grupo, antes in (("apoya", ""), ("contexto", "Contexto: "), ("contra", "Objeción: ")):
                for c in v.get(grupo, []):
                    f.parrafo(f"{antes}{_frase(c['detalle'])} [{c['ref']}]", tras=3)
            f.y += 7
        abiertos = [x for x in d["pendientes"] if not x["resuelto"]]
        f.titulo("Qué lo cambiaría")
        f.parrafo(_frase(lugar["cambiaria"]), tras=3)
        for x in abiertos:
            f.parrafo("Pendiente: " + _frase(x["texto"]), tras=3)
        f.y += 7
        citadas = {c["ref"] for v in (lugar, fecha, *(v for _, v in otros)) if v
                   for g in ("apoya", "contexto", "contra") for c in v.get(g, [])}
        citadas |= {c["ref"] for h in descartes for c in h["descarte"]["citas"]}
        citadas |= {c["ref"] for c in revision["citas"]} if revision else set()
        citadas |= {r["fuente"] for r in ajenas.values()}
        fuentes = [x for x in d["fuentes"] if x["id"] in citadas]
        piezas = [x for x in d["evidencias"] if x["id"] in citadas and x["id"] != ref]
        if fuentes or piezas:
            f.titulo("Fuentes")
            for x in fuentes:
                f.parrafo(f"[{x['id']}] {x['titulo']}" + (f", {x['publicada']}" if x["publicada"] else "")
                          + (" (cálculo propio)" if x.get("calculo_propio") else "")
                          + (" (el enlace descarga los datos)" if "request=get" in (x["url"] or "").lower() else ""),
                          f="s", c=AZUL if x["url"] else INK, uri=x["url"], tras=3)
            for x in piezas:  # Sin el nombre del archivo, que puede llevar datos personales
                f.parrafo(f"[{x['id']}] Archivo del expediente: {_frase(x['origen'])}", f="s", tras=3)
        f.y += 6
        f.cierre(30)
        f.p.draw_line((f.x, f.y), (f.x + f.ancho, f.y), color=LINEA, width=.8)
        f.y += 6
        f.parrafo(f"[{ref}] Foto recibida, de {img.width} × {img.height} píxeles, SHA-256 {pieza['sha256']}", 7.2, c=GRIS,
                  tras=0)
        for r in {_autoria(r): r for r in ajenas.values()}.values():
            f.parrafo(f"Foto de comparación: {_autoria(r)}", 7.2, c=GRIS, uri=r["url_licencia"] or None, tras=0)
        f.parrafo(f"Informe del {_dia(date.today())}. {aviso}", 7.2, c=GRIS)
        return doc

    doc = montar(170)
    if len(doc) > 2:  # Ampliaciones algo menores antes que otra página casi vacía
        menor = montar(120)
        doc = menor if len(menor) < len(doc) else doc
    doc.set_metadata({"title": titulo})
    doc.subset_fonts()
    pdf, png = exp.carpeta / "informe-visual.pdf", exp.carpeta / "informe-redes.png"
    doc.save(pdf, garbage=4, deflate=True)
    _redes(png, img, vertical, marcas, titulo, subtitulo, lugar, fecha)
    if not cam:
        return pdf, png
    otra, junta = exp.carpeta / "informe-mapa.png", exp.carpeta / "informe-lamina.png"
    _mapa_redes(otra, cam, elementos, marcas, hitos, titulo, aerea)
    with fitz.open(pdf) as listo:
        listo[0].get_pixmap(dpi=220, alpha=False).save(junta)
    return pdf, junta, png, otra


def _mapa_redes(destino, cam, elementos, marcas, hitos, titulo, aerea):
    """Segunda imagen de 1080x1350: desde dónde se hizo la foto y qué hay delante."""
    doc = fitz.open()
    p = _pagina(doc, 1080, 1350)
    p.draw_rect(p.rect, color=None, fill=BLANCO)
    y = texto(p, 44, 34, titulo, 992, 32, "b", alto=1.14) + 4
    y = texto(p, 44, y, f"Cámara: {_grados(cam['lat'])}, {_grados(cam['lon'])}, margen de {cam['margen_m']:g} m",
              992, 20, "m") + 12
    situadas = [(n, m) for n, m in marcas if m.get("mapa")]  # También las que solo indican dirección
    filas = (len(situadas) + 1) // 2
    R = fitz.Rect(0, y, 1080, 1350 - 118 - 40 * filas)
    y = R.y1 + 18
    for i, (n, m) in enumerate(situadas):
        x, fila = 44 + 500 * (i // filas), y + 40 * (i % filas)
        numero(p, x + 15, fila + 13, n, 14, _modo(m) == "lejos")
        texto(p, x + 40, fila + 1, lineas(m["titulo"], 440, 18, "s")[0], 460, 18, "s")
    pie = f"{_explica(cam, marcas)} {_creditos(aerea)} Elaborado con ayuda de IA."
    texto(p, 44, 1350 - 82, pie, 992, 14, "r", GRIS, 1.3)
    plano_camara(p, R, cam, elementos, marcas, hitos, 2, aerea)
    p.get_pixmap(alpha=False).save(destino)


def _redes(destino, img, vertical, marcas, titulo, subtitulo, lugar, fecha):
    """Imagen de 1080x1350 a partir de los mismos datos."""
    doc = fitz.open()
    p = _pagina(doc, 1080, 1350)
    p.draw_rect(p.rect, color=None, fill=BLANCO)
    if vertical:
        ancho = min(760, 1350 * img.width / img.height)
        R = fitz.Rect(0, 0, ancho, ancho * img.height / img.width)
        x, y, w = ancho + 28, 44, 1080 - ancho - 56
    else:
        alto = min(720, 1080 * img.height / img.width)
        ancho = alto * img.width / img.height
        R = fitz.Rect((1080 - ancho) / 2, 0, (1080 + ancho) / 2, alto)
        x, y, w = 44, alto + 28, 992
    foto(p, R, img, marcas, 18)
    y = texto(p, x, y, titulo, w, 32, "b", alto=1.14) + 8
    if subtitulo:
        y = texto(p, x, y, subtitulo, w, 18, "r", GRIS, 1.25) + 18
    y = texto(p, x, y, f"Lugar: {ETIQUETA[lugar['dictamen']].lower()}", w, 20, "s", alto=1.25) + 2
    if lugar["punto"]:
        c = lugar["punto"]
        y = texto(p, x, y, f"{_grados(c['lat'])}, {_grados(c['lon'])}", w, 20, "m", alto=1.3)
        y = texto(p, x, y, f"Radio de {c['radio_m']:g} m", w, 17, "r", GRIS, 1.3) + 8
    if fecha:
        y = texto(p, x, y, f"Fecha: {ETIQUETA[fecha['dictamen']].lower()}", w, 20, "s", alto=1.25) + 2
        y = texto(p, x, y, _frase(fecha["texto"]), w, 16, "r", GRIS, 1.28) + 8
    p.draw_line((x, y + 6), (x + w, y + 6), color=LINEA, width=2)
    y += 24
    columnas = 1 if vertical else 3
    cw, base = w / columnas, y
    alturas = [base] * columnas
    for i, (n, m) in enumerate(marcas):
        j = i % columnas
        cx, cy = x + j * cw, alturas[j]
        numero(p, cx + 16, cy + 14, n, 15)
        alturas[j] = max(texto(p, cx + 42, cy + 1, m["titulo"], cw - 50, 18, "s", alto=1.2), cy + 32) + 14
    if max(alturas) > 1290:
        raise ErrorUso("Los textos no caben en la imagen para redes. Acorta el título, el subtítulo o la fecha.")
    texto(p, x, 1304, "Elaborado con ayuda de IA.", w, 14, "r", GRIS)
    p.get_pixmap(alpha=False).save(destino)
