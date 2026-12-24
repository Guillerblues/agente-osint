"""Desde qué camino se ve una línea de cumbres. Usa relieve y mapa ya descargados. No usa la red. Necesita NumPy."""
import math
import os
from concurrent.futures import ProcessPoolExecutor

from PIL import Image, ImageDraw, ImageOps

from expediente import ErrorUso

try:
    import numpy as np
except ImportError:
    raise ErrorUso("Buscar por la línea de cumbres necesita NumPy, que no está instalado.")

KY, RADIO, REFRACCION = 110850, 6371000, .87
OJOS = 2                     # Altura de la cámara sobre el suelo, en metros
FINO = 12                    # Celda máxima, en metros, para comparar caminos y afinar. El relieve italiano de 10 m tiene 10,7
ANGULOS = (12, 80)           # Lo que puede abarcar la foto a lo ancho, en grados
PUNTOS_MAXIMOS = 9000
VECINDARIOS = 250            # Mejores puntos de la primera pasada, alrededor de los que se mira con más detalle
FINALISTAS = 240             # Puntos que pasan del cálculo rápido al exacto
TRAZO = 4                    # Píxeles de error al seguir la línea a ojo
MAPA = 8                     # Metros de error de lo que se sitúa con el mapa
CASI_IGUAL = 1.35            # Un punto con este error respecto al mejor no se puede descartar
CARRETERAS = {"motorway", "trunk", "primary", "secondary", "tertiary", "unclassified", "residential", "living_street",
              "motorway_link", "trunk_link", "primary_link", "secondary_link", "tertiary_link", "road"}
SENDEROS = {"path", "track", "footway", "steps", "bridleway", "pedestrian", "cycleway", "service"}


def _georreferencia(img):
    """Esquina noroeste y tamaño de celda, en grados, y si las coordenadas son grados."""
    tags, claves = img.tag_v2, img.tag_v2.get(34735, ())
    geo = {claves[i]: claves[i + 3] for i in range(4, len(claves) - 3, 4)}
    if 33550 in tags and 33922 in tags:
        (dx, dy), origen = tags[33550][:2], tags[33922]
        oeste, norte = origen[3] - origen[0] * dx, origen[4] + origen[1] * dy
    else:
        # Otros archivos, como los de Italia, lo cuentan con una matriz.
        m = tags[34264]
        if len(m) != 16 or not all(map(math.isfinite, m)) or m[1] or m[4] or m[0] <= 0 or m[5] >= 0:
            raise ValueError
        dx, dy, oeste, norte = m[0], -m[5], m[3], m[7]
    if geo.get(1025, 1) == 2:       # Las coordenadas son del centro de la celda y no de su esquina, como en Copernicus
        oeste, norte = oeste - dx / 2, norte + dy / 2
    return oeste, norte, dx, dy, geo.get(1024, 2) == 2


ILEGIBLE = (OSError, KeyError, IndexError, TypeError, ValueError, AttributeError, Image.DecompressionBombError)
NO_SE_LEE = "No se puede leer el relieve. Debe ser un GeoTIFF, como el que descarga el IGN."
EN_METROS = "El relieve debe venir en grados de latitud y longitud, no en metros."


def marco(ruta):
    """Límites oeste, sur, este y norte de un relieve y tamaño de celda, sin cargarlo entero."""
    try:
        with Image.open(ruta) as img:
            oeste, norte, dx, dy, grados = _georreferencia(img)
            ancho, alto = img.size
    except ILEGIBLE:
        raise ErrorUso(NO_SE_LEE)
    if not grados:
        raise ErrorUso(EN_METROS)
    return oeste, norte - alto * dy, oeste + ancho * dx, norte, dx, dy


class Relieve:
    """Modelo del terreno en GeoTIFF con coordenadas en grados, como los del IGN."""

    def __init__(self, ruta):
        try:
            with Image.open(ruta) as img:
                img.load()
                *sitio, grados = _georreferencia(img)
                z = np.asarray(img, dtype=np.float32)
        except ILEGIBLE:
            raise ErrorUso(NO_SE_LEE)
        if not grados or z.ndim != 2 or min(z.shape) < 3:
            raise ErrorUso(EN_METROS)
        self._colocar(z, *sitio)

    @classmethod
    def de_matriz(cls, z, oeste, norte, dx, dy):
        r = cls.__new__(cls)
        r._colocar(z, oeste, norte, dx, dy)
        return r

    def _colocar(self, z, oeste, norte, dx, dy):
        # El mar cuenta como hueco: una costa baja se recorta contra él aunque quede por debajo del horizonte.
        z = np.where((z <= 0) | (z > 9000) | ~np.isfinite(z), -9999, z)
        self.con_borde = np.pad(z, 1, constant_values=-9999)
        self.dx, self.dy, self.oeste, self.norte = dx, dy, oeste, norte
        self.sur, self.este = self.norte - z.shape[0] * self.dy, self.oeste + z.shape[1] * self.dx
        self.kx = 111320 * math.cos(math.radians((self.norte + self.sur) / 2))
        self.celda = max(self.dx * self.kx, self.dy * KY)

    def limites(self):
        return self.oeste, self.sur, self.este, self.norte

    def dentro(self, lat, lon):
        return self.sur < lat < self.norte and self.oeste < lon < self.este

    def altura(self, lat, lon):
        """Interpola. Fuera del archivo devuelve una sima, para que no parezca una montaña."""
        return self.casilla((self.norte - lat) / self.dy + .5, (lon - self.oeste) / self.dx + .5)

    def casilla(self, i, j):
        """La altura en una fila y una columna, que pueden llevar decimales."""
        # Una fila y una columna de sima rodean el terreno, así que basta con no pasarse de ellas.
        i = np.clip(i, 0, self.con_borde.shape[0] - 1.001).astype(np.float32)
        j = np.clip(j, 0, self.con_borde.shape[1] - 1.001).astype(np.float32)
        a, b = np.floor(i), np.floor(j)         # Restar enteros pasaría todo a 64 bits, que tarda el doble
        u, v, n, z = i - a, j - b, a.astype(np.int64) * self.con_borde.shape[1] + b.astype(np.int64), self.con_borde.ravel()
        arriba, abajo = z.take(n), z.take(n + self.con_borde.shape[1])
        arriba = arriba + (z.take(n + 1) - arriba) * v
        abajo = abajo + (z.take(n + self.con_borde.shape[1] + 1) - abajo) * v
        return arriba + (abajo - arriba) * u

    def pendientes(self, lat, lon, ojo, rumbos, d):
        """Tangente del ángulo de elevación de cada punto del terreno, por rumbo y distancia."""
        r = np.radians(rumbos)[:, None]
        t = (self.altura(lat + np.cos(r) * d / KY, lon + np.sin(r) * d / self.kx)
             - ojo - d * d / (2 * RADIO) * REFRACCION) / d
        return np.maximum(t, -1)

    def cresta(self, lat, lon, ojo, rumbos, d):
        """Lo más alto que se ve hacia cada rumbo, y a qué distancia."""
        t = self.pendientes(lat, lon, ojo, rumbos, d)
        k = t.argmax(1)
        return t[np.arange(len(rumbos)), k], d[k]

    def distancias(self, avance):
        """De cerca a lejos, con pasos cada vez mayores. Se salta lo inmediato, que tapan árboles y taludes."""
        fin = min(30000, math.hypot((self.este - self.oeste) * self.kx, (self.norte - self.sur) * KY))
        d = [max(60, 8 * self.celda)]
        while d[-1] < fin:
            d.append(d[-1] + max(self.celda * .8, d[-1] * avance))
        return np.array(d, dtype=np.float64)


def _direcciones(c, x, y):
    """Rumbo (grados) y tangente de elevación de unos píxeles. c = rumbo, focal, cabeceo y alabeo."""
    rumbo, f, p, r = c
    xr, v = x * math.cos(r) + y * math.sin(r), x * math.sin(r) - y * math.cos(r)
    frente, arriba = f * math.cos(p) - v * math.sin(p), f * math.sin(p) + v * math.cos(p)
    return rumbo + np.degrees(np.arctan2(xr, frente)), arriba / np.hypot(xr, frente)


def _pixeles(c, rumbos, t):
    """Lo contrario de _direcciones. Lo que queda detrás de la cámara sale como nan."""
    rumbo, f, p, r = c
    a = np.radians(rumbos - rumbo)
    z = np.cos(a) * math.cos(p) + t * math.sin(p)
    z = np.where(z > .05, z, np.nan)
    xr, yr = f * np.sin(a) / z, f * (np.cos(a) * math.sin(p) - t * math.cos(p)) / z
    return xr * math.cos(r) - yr * math.sin(r), xr * math.sin(r) + yr * math.cos(r)


def _px(c, a, t):
    """Píxeles que se mueve un punto de la foto por cada unidad de tangente de elevación. Crece hacia los lados."""
    a, p = np.radians(a - c[0]), c[2]
    z = np.maximum(np.cos(a) * math.cos(p) + t * math.sin(p), .2)
    return c[1] * np.hypot(np.cos(a), np.sin(a) * math.sin(p)) / z ** 2


def _px_giro(x, f):
    """Píxeles por radián de giro. En los lados de la foto son más que en el centro."""
    return f * (1 + (x / f) ** 2)


class Buscador:
    """Compara la línea dibujada en la foto con la que se vería desde cada punto."""

    def __init__(self, relieve, ancho, alto, linea, conocidos=(), angulo=None, camino=(), elementos=(), centro=None):
        self.rel, self.ancho, self.alto = relieve, ancho, alto
        self.cx, self.cy = centro or (ancho / 2, alto / 2)      # En un recorte, el eje de la cámara no pasa por el medio
        o = np.array(sorted(linea), float)
        self.x, self.y = o[:, 0] - self.cx, o[:, 1] - self.cy
        self.libre = o[:, 1] <= 0        # La montaña se sale por arriba: solo se sabe que llega al borde
        self.w = np.where(self.libre, 0., 1.)
        self.conocidos = [(x - self.cx, y - self.cy, lat, lon) for x, y, lat, lon in conocidos]
        self.camino = np.array(camino, float).reshape(-1, 2) - (self.cx, self.cy)
        self.vias = _puntos_de_vias(elementos, relieve) if relieve.celda <= FINO else np.empty((0, 3))
        a, b = (angulo * .9, angulo * 1.1) if angulo else ANGULOS
        self.focales = tuple(ancho / 2 / math.tan(math.radians(v / 2)) for v in (b, a))
        self.rumbos, self.d = np.arange(0, 360, .5), relieve.distancias(.035)
        self.fino = relieve.distancias(.008)
        n = 4 if angulo else 12
        self.tabla = []
        for f in np.geomspace(*self.focales, n):
            rel = np.degrees(np.arctan(self.x / f))
            i = (np.arange(720)[:, None] + np.round(rel / .5).astype(int)) % 720
            self.tabla.append((f, i, f / np.cos(np.radians(rel))))

    def medio(self, camara):
        """Grados desde el eje de la cámara hasta el borde más alejado de la foto o de la línea. Si mira hacia arriba, abarca más."""
        a, _ = _direcciones((0., *camara[1:]), self.x, self.y)
        return max(math.degrees(math.atan(max(self.cx, self.ancho - self.cx) / camara[1])), float(np.abs(a).max()))

    def mira(self, camara):
        """Rumbo del centro de la foto, que en un recorte no es el del eje de la cámara."""
        a, _ = _direcciones(camara, np.array([self.ancho / 2 - self.cx]), np.array([self.alto / 2 - self.cy]))
        return round(float(a[0]) % 360, 1) % 360

    def _hacia(self, lat, lon):
        return [math.degrees(math.atan2((b - lon) * self.rel.kx, (a - lat) * KY)) for _, _, a, b in self.conocidos]

    def _pesos(self, lat, lon, f):
        """Cuanto más cerca está lo reconocido, más píxeles supone el error del mapa y menos cuenta."""
        return [TRAZO / math.hypot(TRAZO, _px_giro(x, f) * MAPA / max(1, math.hypot((b - lon) * self.rel.kx, (a - lat) * KY)))
                for x, _, a, b in self.conocidos]

    def camino_visible(self, r):
        """Píxeles, desde el centro de la foto, y distancia de los caminos del mapa que se verían desde un sitio."""
        rel, lat, lon, ojo = self.rel, r["lat"], r["lon"], r["ojo"]
        e, n = (self.vias[:, 1] - lon) * rel.kx, (self.vias[:, 0] - lat) * KY
        d = np.hypot(e, n)
        x, y = _pixeles(r["camara"], np.degrees(np.arctan2(e, n)), (self.vias[:, 2] - ojo) / np.maximum(d, 1))
        k = np.flatnonzero((d > 6) & (d < 400) & (np.abs(x + self.cx - self.ancho / 2) < self.ancho * .6)
                           & (np.abs(y + self.cy - self.alto / 2) < self.alto * .6))
        if not len(k):
            return x[k], y[k], d[k]
        parte = np.linspace(.15, .9, 16)
        entre = rel.altura(lat + np.outer(n[k], parte) / KY, lon + np.outer(e[k], parte) / rel.kx) - ojo
        tapa = (entre / (d[k][:, None] * parte)).max(1)
        k = k[tapa <= (self.vias[k, 2] - ojo) / d[k] + 1.5 / d[k] + .01]
        return x[k], y[k], d[k]

    def _fallo_camino(self, r):
        """Lo que se aparta el camino dibujado en la foto del que tendría delante. 1 es lo normal y 5, el tope."""
        x, y, d = self.camino_visible(r)
        if not len(x):
            return 5.
        # El mapa puede desplazar el camino unos metros a los lados, pero apenas cambia su altura en la foto.
        f = r["camara"][1] / np.maximum(d, 40)
        lejos = np.hypot((self.camino[:, :1] - x) / np.hypot(10, 4 * f), (self.camino[:, 1:] - y) / np.hypot(10, f))
        return float(np.sqrt((np.minimum(lejos.min(1), 5) ** 2).mean()))

    def rapido(self, punto):
        """Prueba todos los rumbos y varios objetivos. Aproximado: sirve para elegir a quién mirar mejor."""
        lat, lon = punto
        ojo = float(self.rel.altura(np.array(lat), np.array(lon))) + OJOS
        t, _ = self.rel.cresta(lat, lon, ojo, self.rumbos, self.d)
        hacia, mejor = self._hacia(lat, lon), (math.inf,)
        xs = self.x - (self.x * self.w).sum() / self.w.sum()
        for f, i, k in self.tabla:
            r = -t[i] * k - self.y
            r -= (r * self.w).sum(1, keepdims=True) / self.w.sum()
            giro = np.clip(-(r * xs * self.w).sum(1) / (xs ** 2 * self.w).sum(), -.05, .05)
            r += giro[:, None] * xs
            s = (np.where(self.libre, np.maximum(r, 0), r) ** 2).sum(1)
            for (x, _, _, _), a, w in zip(self.conocidos, hacia, self._pesos(lat, lon, f)):
                s += (w * _px_giro(x, f) * np.radians((a - self.rumbos - math.degrees(math.atan(x / f)) + 180) % 360 - 180)) ** 2
            m = int(s.argmin())
            if s[m] < mejor[0]:
                mejor = (float(s[m]), lat, lon, ojo, float(self.rumbos[m]), f, float(giro[m]))
        return mejor

    def exacto(self, previo, cabeceo=0.):
        """Ajusta rumbo, objetivo, cabeceo y alabeo con la geometría completa de la foto."""
        _, lat, lon, ojo, rumbo, f0, giro = previo
        medio = min(180, self.medio((rumbo, f0, cabeceo, giro)) + 8)
        rumbos = np.arange(rumbo - medio, rumbo + medio, .05)
        t, d = self.rel.cresta(lat, lon, ojo, rumbos, self.fino)
        hacia, pesos = self._hacia(lat, lon), np.array(self._pesos(lat, lon, f0))

        def residuos(c):
            a, e = _direcciones(c, self.x, self.y)
            r = (np.interp(a, rumbos, t) - e) * _px(c, a, e)
            r = np.where(self.libre, np.minimum(r, 0), r)      # Puede asomar más arriba, pero no quedarse corta
            if hacia:
                q = np.array([[x, y] for x, y, _, _ in self.conocidos])
                b, _ = _direcciones(c, q[:, 0], q[:, 1])
                r = np.append(r, np.radians((np.array(hacia) - b + 180) % 360 - 180) * _px_giro(q[:, 0], c[1]) * pesos)
            return np.append(r, math.degrees(c[3]) * 1.5)      # Las fotos suelen estar casi niveladas

        # Tres arranques, porque un objetivo mal supuesto puede dejar el ajuste atascado.
        pruebas = [self._ajustar(residuos, rumbo, f, giro, rumbos, t) for f in (f0, f0 / 1.2, f0 * 1.2)]
        c, r = min(pruebas, key=lambda x: x[1] @ x[1])
        a, _ = _direcciones(c, self.x, self.y)
        lejos = np.interp(a[~self.libre], rumbos, d)
        s = {"error": float(np.sqrt((r[:-1] ** 2).mean())), "lat": lat, "lon": lon, "ojo": ojo,
             "camara": tuple(float(v) for v in c), "rumbo": self.mira(c),
             "angulo": round(2 * math.degrees(math.atan(self.ancho / 2 / c[1])), 1),
             "cresta_m": (float(np.percentile(lejos, 10)), float(np.percentile(lejos, 90)))}
        s["cumbres"], s["camino"] = s["error"], None
        if len(self.camino):
            s["camino"] = self._fallo_camino(s)
            s["error"] = math.hypot(s["error"], TRAZO * s["camino"])
        return s

    def _ajustar(self, residuos, rumbo, f0, giro, rumbos, t):
        f0 = float(np.clip(f0, *self.focales))
        centro = np.interp(rumbo + np.degrees(np.arctan(self.x / f0)), rumbos, t)
        p0 = math.atan(float((centro + self.y / f0)[~self.libre].mean()))
        c, paso = np.array([rumbo, f0, p0, giro]), np.array([.05, f0 * .002, 5e-4, 5e-4])
        r, freno = residuos(c), 1e-3
        for _ in range(25):
            j = np.stack([(residuos(c + np.eye(4)[n] * paso[n]) - r) / paso[n] * [1, f0, 1, 1][n] for n in range(4)], 1)
            h = j.T @ j
            delta = np.linalg.solve(h + freno * np.diag(np.diag(h) + 1e-9), -j.T @ r)
            nueva = c + delta * [1, f0, 1, 1]
            nueva[1] = np.clip(nueva[1], *self.focales)
            nueva[2:] = np.clip(nueva[2:], -.7, .7)
            s = residuos(nueva)
            if s @ s < r @ r:
                quieto = r @ r - s @ s < 1e-4 * (r @ r)
                c, r, freno = nueva, s, freno / 4
                if quieto:
                    break
            else:
                freno *= 6
                if freno > 1e6:
                    break
        return c, r


def _puntos_de_vias(elementos, rel):
    """Latitud, longitud y altura cada dos metros de los caminos que caen dentro del relieve."""
    salida = []
    for e in elementos:
        if e["tags"].get("highway") in SENDEROS | CARRETERAS:
            for a, b in zip(e["geometry"], e["geometry"][1:]):
                if rel.dentro(a["lat"], a["lon"]) and rel.dentro(b["lat"], b["lon"]):
                    largo = math.hypot((b["lat"] - a["lat"]) * KY, (b["lon"] - a["lon"]) * rel.kx)
                    s = np.linspace(0, 1, max(2, int(largo / 2)))
                    salida.append(np.stack([a["lat"] + (b["lat"] - a["lat"]) * s, a["lon"] + (b["lon"] - a["lon"]) * s], 1))
    if not salida:
        return np.empty((0, 3))
    p = np.concatenate(salida)
    return np.column_stack([p, rel.altura(p[:, 0], p[:, 1])])


_actual = None


def _preparar(b):
    global _actual
    _actual = b


def _rapido(p):
    return _actual.rapido(p)


def _exacto(p):
    return _actual.exacto(p)


def _repartir(vias, relieve, cada, zona=None):
    malla, salida = set(), []
    for g in vias:
        resto = 0.
        for a, b in zip(g, g[1:]):
            largo = math.hypot((b["lat"] - a["lat"]) * KY, (b["lon"] - a["lon"]) * relieve.kx)
            while resto < largo:
                s = resto / largo
                lat, lon = a["lat"] + (b["lat"] - a["lat"]) * s, a["lon"] + (b["lon"] - a["lon"]) * s
                casilla = round(lat * KY / cada), round(lon * relieve.kx / cada)
                if casilla not in malla and relieve.dentro(lat, lon) and (
                        not zona or zona[0] <= lon <= zona[2] and zona[1] <= lat <= zona[3]):
                    malla.add(casilla)
                    salida.append((lat, lon))
                resto += cada
            resto -= largo
    return salida


def puntos(elementos, relieve, solo=None, zona=None):
    """Puntos a lo largo de las vías: una lista espaciada, otra densa y lo que separa a los de cada una."""
    tipos = {"senderos": SENDEROS, "carreteras": CARRETERAS}.get(solo, SENDEROS | CARRETERAS)
    vias = [e["geometry"] for e in elementos if e["tags"].get("highway") in tipos]
    cada = 40
    lista = _repartir(vias, relieve, cada, zona)
    while len(lista) > PUNTOS_MAXIMOS:
        cada *= max(1.1, math.sqrt(len(lista) / PUNTOS_MAXIMOS))
        lista = _repartir(vias, relieve, cada, zona)
    if not lista:
        raise ErrorUso("No hay caminos del mapa dentro del relieve. Revisa que los dos archivos sean de la misma zona.")
    fino = max(cada / 4, 10)
    return lista, _repartir(vias, relieve, fino, zona), round(cada), round(fino)


def buscar(buscador, lista, densa, cada):
    """Primero todos los puntos, después los vecinos de los mejores y al final el ajuste exacto."""
    kx = buscador.rel.kx

    def en_orden(grupo):
        previos = sorted(grupo(_rapido, lista, 60))[:VECINDARIOS]
        casillas = {}
        for p in densa:
            casillas.setdefault((int(p[0] * KY // cada), int(p[1] * kx // cada)), []).append(p)
        vecinos = {p for r in previos for i in (-1, 0, 1) for j in (-1, 0, 1)
                   for p in casillas.get((int(r[1] * KY // cada) + i, int(r[2] * kx // cada) + j), [])
                   if math.hypot((p[0] - r[1]) * KY, (p[1] - r[2]) * kx) <= cada * .8}
        cerca = sorted(grupo(_rapido, sorted(vecinos), 40)) if vecinos else []
        elegidos = {r[1:3]: r for r in previos[:FINALISTAS // 3] + cerca[:FINALISTAS]}
        return sorted(grupo(_exacto, list(elegidos.values()), 8), key=lambda r: r["error"])

    nucleos = min(8, (os.cpu_count() or 2) // 2)
    if len(lista) < 400 or nucleos < 2:
        _preparar(buscador)
        return en_orden(lambda f, x, _: list(map(f, x)))
    with ProcessPoolExecutor(nucleos, initializer=_preparar, initargs=(buscador,)) as proceso:
        return en_orden(lambda f, x, n: list(proceso.map(f, x, chunksize=n)))


def _separacion(rel, a, b):
    return math.hypot((a["lat"] - b["lat"]) * KY, (a["lon"] - b["lon"]) * rel.kx)


def agrupar(rel, finos, minimo, cuantos=6):
    """Sitios distintos: de cada grupo de vecinos queda el mejor."""
    sitios = []
    for r in finos:
        if all(_separacion(rel, r, s) > minimo for s in sitios):
            sitios.append(r)
            if len(sitios) == cuantos:
                break
    return sitios


def duda(rel, finos):
    """Los que encajan casi igual que el mejor y lo lejos que llega el más apartado. Solo mira a los finalistas."""
    tope = finos[0]["error"] * CASI_IGUAL + 1
    iguales = [r for r in finos if r["error"] <= tope]
    return iguales, max(_separacion(rel, finos[0], r) for r in iguales)


def alcance(rel, r):
    """Metros de relieve que hay delante de la cámara antes de salirse del archivo."""
    d = np.arange(200, 60000, 200)
    menor = math.inf
    for a in (r["rumbo"] - r["angulo"] / 2, r["rumbo"], r["rumbo"] + r["angulo"] / 2):
        lat, lon = r["lat"] + math.cos(math.radians(a)) * d / KY, r["lon"] + math.sin(math.radians(a)) * d / rel.kx
        dentro = (rel.sur < lat) & (lat < rel.norte) & (rel.oeste < lon) & (lon < rel.este)
        borde = int(dentro.argmin()) if not dentro.all() else len(d) - 1
        if not borde:
            return 0.
        # Si el archivo termina en el mar no falta ninguna montaña cercana.
        if rel.altura(lat[borde - 1:borde], lon[borde - 1:borde])[0] > 5:
            menor = min(menor, float(d[borde - 1]))
    return menor


def comprobar(ruta_foto, destino, pares):
    """Dibuja sobre la foto, para cada sitio, la cresta calculada y los caminos del mapa que tendría delante."""
    with Image.open(ruta_foto) as img:
        foto = ImageOps.exif_transpose(img).convert("RGB")
    escala = min(760 / foto.width, 1000 / foto.height)
    base = foto.resize((round(foto.width * escala), round(foto.height * escala)))
    hoja = Image.new("RGB", (len(pares) * (base.width + 12) - 12, base.height + 34), "white")
    for n, (buscador, r) in enumerate(pares):
        panel, c = base.copy(), r["camara"]
        lapiz = ImageDraw.Draw(panel)

        def a_panel(rumbos, t):
            x, y = _pixeles(c, rumbos, t)
            return [(u, v) for u, v in zip((x + buscador.cx) * escala, (y + buscador.cy) * escala)
                    if math.isfinite(u) and abs(u) < 5000 and abs(v) < 5000]

        medio = buscador.medio(c) + 2
        rumbos = np.arange(c[0] - medio, c[0] + medio, .05)
        lapiz.line(a_panel(rumbos, buscador.rel.cresta(r["lat"], r["lon"], r["ojo"], rumbos, buscador.fino)[0]),
                   fill=(255, 40, 40), width=2)
        for x, y, _ in zip(*buscador.camino_visible(r)):
            u, v = (x + buscador.cx) * escala, (y + buscador.cy) * escala
            lapiz.ellipse((u - 2.5, v - 2.5, u + 2.5, v + 2.5), fill=(255, 220, 0), outline=(60, 50, 0))
        for x, y, _, _ in buscador.conocidos:
            u, v = (x + buscador.cx) * escala, (y + buscador.cy) * escala
            lapiz.ellipse((u - 6, v - 6, u + 6, v + 6), outline=(0, 230, 255), width=2)
        hoja.paste(panel, (n * (base.width + 12), 34))
        ImageDraw.Draw(hoja).text((n * (base.width + 12) + 4, 6),
                                  f"{n + 1} · {r['lat']:.5f},{r['lon']:.5f} · error {r['error']:.0f} px",
                                  fill="black", font_size=20)
    hoja.save(destino)
