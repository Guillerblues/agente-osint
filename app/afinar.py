"""Afina el punto de la cámara alrededor de un sitio ya identificado y mide cuánto puede bailar. No usa la red."""
import math
import os
from concurrent.futures import ProcessPoolExecutor

import cumbres as c
import numpy as np
from expediente import ErrorUso
from imagen import LADO_COPIA
from PIL import Image, ImageDraw, ImageFont

CELDAS = 12          # Pasos de la malla desde el centro hasta el borde
TOPE_LADERA = 40     # Píxeles a partir de los que da igual cuánto falle un borde
SUELO = 2.5          # Metros de error del relieve y de la altura de la cámara. De cerca son muchos píxeles


def fiable(f, d):
    """Cuánto cuenta un píxel de fallo según lo lejos que esté lo que se mira."""
    return c.TRAZO / np.hypot(c.TRAZO, f * SUELO / np.maximum(d, 1))


def admite(ancho, alto):
    """Píxeles que puede fallar una pista bien reconocida. En una foto grande son más: se traza sobre la copia reducida."""
    return 3 * c.TRAZO * max(1, max(ancho, alto) / LADO_COPIA)


class Afinador:
    """Junta las pistas en cada punto de una malla. Cada pista tiene nombre para poder quitarla y ver qué pasa."""

    def __init__(self, buscador, laderas=()):
        self.b, self.rel = buscador, buscador.rel
        centro = buscador.cx, buscador.cy
        self.laderas = [np.array(x, float) - centro for x in laderas]
        n = len(buscador.conocidos)
        self.pistas = ([f"punto conocido {i + 1}" for i in range(n)] + [f"ladera {i + 1}" for i in range(len(laderas))]
                       + (["camino"] if len(buscador.camino) else []))
        d = [10.]
        while d[-1] < 6000:
            d.append(d[-1] + max(self.rel.celda * .4, d[-1] * .006))
        self.cerca = np.array(d)
        self.guia = None

    def ojo(self, lat, lon):
        """Altura de la cámara. En una roca de la orilla el relieve dice mar: vale si hay tierra a 15 metros."""
        if (h := float(self.rel.altura(np.array(lat), np.array(lon)))) > -1:
            return h + c.OJOS
        a = np.radians(np.arange(0, 360, 45))
        alrededor = self.rel.altura(lat + np.cos(a) * 15 / c.KY, lon + np.sin(a) * 15 / self.rel.kx)
        return float(c.OJOS) if (alrededor > 0).any() else None

    def orientar(self, sitios):
        """Primera estimación de hacia dónde mira la cámara, desde los puntos que se le den."""
        previos = sorted(self.b.rapido(p) for p in sitios if self.ojo(*p) is not None)[:4]
        if not previos:
            raise ErrorUso("El punto de partida cae en el mar o fuera del relieve.")
        r = min((self.b.exacto(p) for p in previos), key=lambda r: r["error"])
        self.guia = r["lat"], r["lon"], r["camara"], (r["cresta_m"][0] + r["cresta_m"][1]) / 2
        return r

    def bordes(self, lat, lon, ojo, camara, ladera):
        """Píxeles que separan un borde dibujado del perfil visible más próximo, y a qué distancia está."""
        a, e = c._direcciones(camara, ladera[:, 0], ladera[:, 1])
        d, px = self.cerca, c._px(camara, a, e)
        t = self.rel.pendientes(lat, lon, ojo, a, d)
        tope = np.maximum.accumulate(t, 1)
        falla, lejos = np.empty(len(a)), np.empty(len(a))
        for i in range(len(a)):
            k = np.flatnonzero(np.r_[True, t[i, 1:] > tope[i, :-1]])      # Lo que se ve, de cerca a lejos
            salto = np.r_[d[k[1:]] > d[k[:-1]] * 1.1 + 15, True]          # Detrás hay un hueco: es un borde
            f = (t[i, k[salto]] - e[i]) * px[i]
            j = np.abs(f).argmin()
            falla[i], lejos[i] = f[j], d[k[salto]][j]
        return falla, lejos

    def punto(self, sitio):
        """Lo que falla cada pista en un sitio, en píxeles, y lo que fallan las demás al quitar cada punto conocido."""
        lat, lon = sitio
        if (ojo := self.ojo(lat, lon)) is None:
            return None
        b, (la0, lo0, guia, lejos) = self.b, self.guia
        # Al moverse, la cámara gira lo justo para seguir viendo la misma montaña.
        r0 = math.radians(guia[0])
        e, n = lejos * math.sin(r0) + (lo0 - lon) * self.rel.kx, lejos * math.cos(r0) + (la0 - lat) * c.KY
        rumbo = guia[0] + (math.degrees(math.atan2(e, n)) - guia[0] + 180) % 360 - 180
        medio = min(180, b.medio(guia) + 10)
        rumbos = np.arange(rumbo - medio, rumbo + medio, max(.05, medio / 300))
        t, _ = self.rel.cresta(lat, lon, ojo, rumbos, b.fino)
        hacia = np.array(b._hacia(lat, lon))
        pesos = np.array(b._pesos(lat, lon, guia[1]))
        q = np.array([[x, y] for x, y, _, _ in b.conocidos]).reshape(-1, 2)

        def ajuste(sin=None):
            usados = np.array([i != sin for i in range(len(q))], float)

            def residuos(k):
                a, e = c._direcciones(k, b.x, b.y)
                r = (np.interp(a, rumbos, t) - e) * c._px(k, a, e)
                r = np.where(b.libre, np.minimum(r, 0), r)
                if len(q):
                    a, _ = c._direcciones(k, q[:, 0], q[:, 1])
                    r = np.append(r, np.radians((hacia - a + 180) % 360 - 180) * c._px_giro(q[:, 0], k[1]) * pesos * usados)
                return np.append(r, math.degrees(k[3]) * 1.5)
            k, r = b._ajustar(residuos, rumbo, guia[1], guia[3], rumbos, t)
            m, camara = len(b.x), tuple(float(v) for v in k)
            # Las demás pistas se miran con la cámara de este ajuste: si no, conservarían el efecto del punto quitado.
            bordes = [self.bordes(lat, lon, ojo, camara, x) for x in self.laderas]
            r = {"lat": lat, "lon": lon, "ojo": ojo, "camara": camara, "cumbres": float(np.sqrt((r[:m] ** 2).mean())),
                 "puntos": [float(v) for v in np.abs(r[m:-1])], "laderas": [np.abs(f) for f, _ in bordes],
                 "lejos": [float(np.median(d)) for _, d in bordes]}
            r["camino"] = [c.TRAZO * b._fallo_camino(r)] if len(b.camino) else []
            return r

        r = ajuste()
        rumbo_foto = c._direcciones(r["camara"], b.x[~b.libre], b.y[~b.libre])[0]
        if (np.interp(rumbo_foto, rumbos, t) <= -.99).mean() > 1 / 3:
            return None         # Donde la foto enseña montaña, desde aquí no hay relieve
        r["rumbo"] = b.mira(r["camara"])
        r["angulo"] = round(2 * math.degrees(math.atan(b.ancho / 2 / r["camara"][1])), 1)
        r["sin_punto"] = [ajuste(i) for i in range(len(q))]
        return r

    def puntuar(self, todos):
        """Error con todas las pistas y sin cada una. El peso de cada ladera es el mismo en todos los puntos: si
        dependiera del punto, ganaría uno pegado a un talud, donde nada cuenta."""
        def resto(r):
            return [float(np.sqrt((np.minimum(f * w, TOPE_LADERA) ** 2).mean())) for f, w in zip(r["laderas"], pesos)] + r["camino"]

        pesos = [1.] * len(self.laderas)
        for _ in range(3):
            for r in todos:
                otras = resto(r)
                r["partes"] = [r["cumbres"], *r["puntos"], *otras]
                r["error"] = math.hypot(*r["partes"])
                r["sin"] = [math.hypot(v["cumbres"], *v["puntos"], *resto(v)) for v in r["sin_punto"]]
                r["sin"] += [math.hypot(r["cumbres"], *r["puntos"], *otras[:i], *otras[i + 1:]) for i in range(len(otras))]
            m = min(todos, key=lambda r: r["error"])
            pesos = [float(fiable(m["camara"][1], d)) for d in m["lejos"]]
        return m


_actual = None


def _preparar(a):
    global _actual
    _actual = a


def _punto(p):
    return _actual.punto(p)


def malla(rel, lat, lon, radio, paso):
    n = int(radio // paso)
    return [(lat + i * paso / c.KY, lon + j * paso / rel.kx) for i in range(-n, n + 1) for j in range(-n, n + 1)
            if math.hypot(i, j) * paso <= radio]


def _iguales(puntos, valor):
    tope = min(map(valor, puntos)) * c.CASI_IGUAL + 1
    return [r for r in puntos if valor(r) <= tope]


def afinar(a, lat, lon, radio):
    """El mejor punto, y lo que se mueve al quitar cada pista. El margen es el peor caso."""
    rel, paso = a.rel, max(radio / CELDAS, rel_minimo(a.rel))
    a.orientar(malla(rel, lat, lon, radio, radio / 2))
    pruebas = [("con todas las pistas", lambda r: r["error"])]
    pruebas += [(f"sin {p}", lambda r, i=i: r["sin"][i]) for i, p in enumerate(a.pistas)]
    # Las cumbres orientan la cámara y no se pueden quitar del todo: se deja de contar lo que fallan. Si no hay más
    # pistas, encaja cualquier punto y el margen queda abierto.
    pruebas += [("sin contar las cumbres", lambda r: math.hypot(*r["partes"][1:]))]
    nucleos = min(8, (os.cpu_count() or 2) // 2)
    with ProcessPoolExecutor(max(1, nucleos), initializer=_preparar, initargs=(a,)) as proceso:
        def medir(sitios):
            return [r for r in proceso.map(_punto, sitios, chunksize=8) if r and math.isfinite(r["cumbres"])]
        todos = medir(malla(rel, lat, lon, radio, paso))
        if not todos:
            raise ErrorUso("Ningún punto de esa zona sirve. Revisa las coordenadas y que el relieve llegue hasta las montañas.")
        a.puntuar(todos)
        # Más detalle alrededor del mejor de cada prueba, no solo del mejor con todas las pistas.
        hechos = {(r["lat"], r["lon"]) for r in todos}
        cerca = [(r["lat"], r["lon"]) for r in (min(todos, key=v) for _, v in pruebas)]
        todos += medir(sorted({p for q in cerca for p in malla(rel, *q, paso, paso / 3)} - hechos))
    mejor = a.puntuar(todos)
    casos = []
    for nombre, valor in pruebas:
        g, otro = _iguales(todos, valor), min(todos, key=valor)
        casos.append({"prueba": nombre, "lat": otro["lat"], "lon": otro["lon"], "iguales": g,
                      "se_mueve": c._separacion(rel, mejor, otro), "alcance": max(c._separacion(rel, mejor, r) for r in g)})
    margen = max(paso, *(x["alcance"] for x in casos))
    centro = {"lat": lat, "lon": lon}
    # Si algún punto válido toca el borde de la malla o del relieve, puede haber más fuera.
    v, w = 1.5 * paso / c.KY, 1.5 * paso / rel.kx
    borde = any(c._separacion(rel, centro, r) > radio - 1.5 * paso or not (
        rel.dentro(r["lat"] - v, r["lon"] - w) and rel.dentro(r["lat"] + v, r["lon"] + w)) for x in casos for r in x["iguales"])
    return {"mejor": mejor, "margen": math.ceil(margen / 5) * 5, "borde": borde, "casos": casos, "paso": paso, "todos": todos}


def rel_minimo(rel):
    return max(4, rel.celda * .8)


def trazos(a, s):
    """Lo que se dibuja, en píxeles del original y en metros desde el punto. Así el informe lo repite sin el relieve."""
    b, rel, r = a.b, a.rel, s["mejor"]
    w, h = b.cx, b.cy
    medio = b.medio(r["camara"]) + 2
    rumbos = np.arange(r["camara"][0] - medio, r["camara"][0] + medio, .05)
    x, y = c._pixeles(r["camara"], rumbos, rel.cresta(r["lat"], r["lon"], r["ojo"], rumbos, b.fino)[0])
    cresta = [[round(float(u) + w, 1), round(float(v) + h, 1)] for u, v in zip(x, y) if math.isfinite(u) and abs(v) < 5000]
    laderas = []
    for ladera in a.laderas:
        fallos = a.bordes(r["lat"], r["lon"], r["ojo"], r["camara"], ladera)[0]
        laderas.append([[round(float(u) + w, 1), round(float(v) + h, 1), round(float(v - np.clip(f, -200, 200)) + h, 1)]
                        for (u, v), f in zip(ladera, fallos)])
    conocidos = []
    for (u, v, _, _), g in zip(b.conocidos, b._hacia(r["lat"], r["lon"])):
        g = float(c._pixeles(r["camara"], np.array([g]), c._direcciones(r["camara"], np.array([u]), np.array([v]))[1])[0][0])
        conocidos.append([round(u + w, 1), round(v + h, 1), round(g + w, 1) if math.isfinite(g) else None])
    firmes = {id(p) for p in s["casos"][0]["iguales"]}
    posibles = {id(p) for x in s["casos"] for p in x["iguales"]}
    puntos = [[round((p["lon"] - r["lon"]) * rel.kx, 1), round((p["lat"] - r["lat"]) * c.KY, 1),
               2 if id(p) in firmes else 1 if id(p) in posibles else 0] for p in s["todos"]]
    return {"cresta": cresta, "laderas": laderas, "conocidos": conocidos, "puntos": puntos, "paso": s["paso"]}


def pintar(foto, t, margen):
    """La foto con lo calculado encima y, al lado, el plano de los puntos que siguen siendo posibles."""
    z = min(1100 / foto.width, 900 / foto.height)
    base = foto.convert("RGB").resize((round(foto.width * z), round(foto.height * z)))
    hoja = Image.new("RGB", (base.width + 500, max(base.height, 500)), "white")
    lapiz = ImageDraw.Draw(base)
    lapiz.line([(x * z, y * z) for x, y in t["cresta"]], fill=(255, 40, 40), width=3)
    for ladera in t["laderas"]:
        lapiz.line([(x * z, y * z) for x, y, _ in ladera], fill=(0, 230, 255), width=2)
        for x, _, y in ladera:
            x, y = x * z, y * z
            lapiz.ellipse((x - 4, y - 4, x + 4, y + 4), fill=(255, 220, 0), outline=(60, 50, 0))
    for x, y, g in t["conocidos"]:
        x, y = x * z, y * z
        lapiz.ellipse((x - 7, y - 7, x + 7, y + 7), outline=(0, 230, 255), width=3)
        if g is not None:
            lapiz.line((g * z, y - 15, g * z, y + 15), fill=(255, 220, 0), width=3)
    hoja.paste(base, (0, (hoja.height - base.height) // 2))
    lapiz, ox, oy = ImageDraw.Draw(hoja), base.width + 255, hoja.height / 2
    k = 235 / max([margen, *(math.hypot(x, y) for x, y, _ in t["puntos"])])
    lado = k * t["paso"] / 2
    for x, y, nivel in sorted(t["puntos"], key=lambda p: p[2]):
        u, v = ox + x * k, oy - y * k
        lapiz.rectangle((u - lado, v - lado, u + lado, v + lado),
                        fill=((228, 232, 235), (250, 214, 150), (242, 140, 0))[nivel])
    g = margen * k
    lapiz.ellipse((ox - g, oy - g, ox + g, oy + g), outline=(11, 92, 134), width=3)
    lapiz.ellipse((ox - 6, oy - 6, ox + 6, oy + 6), fill=(11, 92, 134))
    tinta, letra = (22, 36, 46), ImageFont.load_default(22)
    metros = 10 ** math.floor(math.log10(150 / k))
    metros *= max(f for f in (1, 2, 5) if metros * f * k <= 150)
    x, y = ox - 235, oy + 236
    lapiz.line((x, y, x + metros * k, y), fill=tinta, width=3)
    lapiz.text((x, y - 30), f"{metros:g} m", fill=tinta, font=letra)
    x, y = ox + 226, oy - 240
    lapiz.line((x, y + 4, x, y + 26), fill=tinta, width=3)
    lapiz.polygon((x - 6, y + 10, x, y, x + 6, y + 10), fill=tinta)
    lapiz.text((x - 8, y + 27), "N", fill=tinta, font=letra)
    return hoja
