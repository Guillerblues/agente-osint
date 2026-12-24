"""Busca en una región entera desde dónde se ve una línea de montañas. Recorre los caminos por bloques. No usa la red."""
import hashlib
import json
import math
import os
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import cumbres as c
import numpy as np
from expediente import ErrorUso
from PIL import Image

BLOQUE = .5                  # Grados de lado. Lo hecho se guarda al acabar cada bloque
ANGULOS = (12, 100)          # Lo que puede abarcar la foto a lo ancho si no se dice nada
PASO = .5                    # Grados entre rumbos
CERCA = 4000                 # Metros hasta los que se interpola el relieve
HOLGURA = 6                  # Grados que puede fallar la inclinación supuesta de la cámara
INCLINACIONES = (-10, 0, 10, 20, 30, 40)
TORCIDA, NIVELADA = 3, 2     # Grados que suelen desviarse un tronco o un poste, y una foto.
SEPARADOS = 400              # Metros entre dos sitios distintos
POR_BLOQUE = 40
TRAMO = 6000                 # Puntos que se miran antes de guardar lo hecho
REPASO, FINALISTAS = 720, 100  # De cada tramo, los que pasan del tanteo al cálculo completo, y de ahí al ajuste exacto
VECINDARIOS = 15             # Mejores sitios de cada tramo, alrededor de los que se mira con más detalle
REPASABLES = 40              # Sitios que se vuelven a mirar con relieve fino
ALREDEDOR = 500              # Metros a la redonda que se repasan en cada uno
VERSION = 2                  # Cambiarla cuando cambie el cálculo, para no aprovechar resultados guardados por el anterior


class Mosaico:
    """Uno o varios archivos de relieve. Solo carga el trozo que se pide."""

    def __init__(self, rutas):
        self.rutas = []
        for r in map(Path, rutas):
            self.rutas += sorted(x for x in r.iterdir() if x.suffix.lower() in (".tif", ".tiff")) if r.is_dir() else [r]
        if not self.rutas:
            raise ErrorUso("No hay archivos de relieve .tif en esa carpeta.")
        self.marcos = [c.marco(r) for r in self.rutas]

    def limites(self):
        return (min(m[0] for m in self.marcos), min(m[1] for m in self.marcos),
                max(m[2] for m in self.marcos), max(m[3] for m in self.marcos))

    def tiene(self, lat, lon):
        return any(o <= lon <= e and s <= lat <= n for o, s, e, n, _, _ in self.marcos)

    def trozo(self, oeste, sur, este, norte):
        """Junta lo que haya en ese rectángulo. Lo que falte queda como hueco."""
        tocan = [(m, r) for m, r in zip(self.marcos, self.rutas) if m[0] < este and m[2] > oeste and m[1] < norte and m[3] > sur]
        if not tocan:
            return None
        dx, dy = tocan[0][0][4:]
        # La malla sigue a la del primer archivo, para no interpolar cuando todos casan entre sí.
        oeste = tocan[0][0][0] + round((oeste - tocan[0][0][0]) / dx) * dx
        norte = tocan[0][0][3] - round((tocan[0][0][3] - norte) / dy) * dy
        z = np.full((round((norte - sur) / dy), round((este - oeste) / dx)), -9999, np.float32)
        lat, lon = norte - (np.arange(z.shape[0]) + .5) * dy, oeste + (np.arange(z.shape[1]) + .5) * dx
        for (o, s, e, n, px, py), ruta in tocan:
            filas, columnas = np.flatnonzero((lat < n) & (lat > s)), np.flatnonzero((lon > o) & (lon < e))
            if len(filas) and len(columnas):
                datos = c.Relieve(ruta).con_borde[1:-1, 1:-1]
                i = np.clip(((n - lat[filas]) / py).astype(int), 0, datos.shape[0] - 1)
                j = np.clip(((lon[columnas] - o) / px).astype(int), 0, datos.shape[1] - 1)
                hueco, nuevo = z[filas[0]:filas[-1] + 1, columnas[0]:columnas[-1] + 1], datos[np.ix_(i, j)]
                np.copyto(hueco, nuevo, where=nuevo > -9000)       # Los archivos pueden solaparse y uno traer huecos
        return c.Relieve.de_matriz(z, oeste, norte, dx, dy)


def fuga(verticales, centro):
    """Hacia dónde se juntan las líneas verticales de la foto: alabeo y tangente del cabeceo por cada píxel de focal.
    Unas líneas inclinadas pueden venir de una foto torcida o de troncos torcidos. No se sabe cuál, y se devuelven las dos."""
    q = np.array(verticales, float) - np.array(centro)
    medio, va = q.mean(1), q[:, 1] - q[:, 0]
    giro, junta = np.meshgrid(np.radians(np.arange(-20, 20.1, .25)), np.linspace(-1 / 300, 1 / 300, 801), indexing="ij")
    coste = np.zeros(giro.shape)
    for (x, y), (vx, vy) in zip(medio, va):
        # Dirección que tendría una vertical en ese píxel. El punto de fuga está en (sen, -cos) / junta.
        ux, uy = np.sin(giro) - x * junta, -np.cos(giro) - y * junta
        coste += np.minimum((np.degrees(np.arctan((ux * vy - uy * vx) / (ux * vx + uy * vy + 1e-9))) / TORCIDA) ** 2, 9)
    salida = []
    for previo in (NIVELADA, 10 * NIVELADA):
        k = np.unravel_index((coste + (np.degrees(giro) / previo) ** 2).argmin(), coste.shape)
        if (x := (float(giro[k]), float(junta[k]))) not in salida:
            salida.append(x)
    return salida


def camaras(ancho, angulo=None, puntos=()):
    """Las cámaras que se prueban en cada sitio: focal, cabeceo y alabeo."""
    abarca = [angulo * k for k in (.86, .93, 1, 1.07, 1.14)] if angulo else np.geomspace(*ANGULOS, 13)
    salida = []
    for a in abarca:
        f = ancho / 2 / math.tan(math.radians(min(a, 150) / 2))
        salida += [(f, math.atan(f * j), giro) for giro, j in puntos] or [(f, math.radians(p), 0.) for p in INCLINACIONES]
    return salida


class Rayos:
    """Las casillas del relieve que cruza la vista hacia cada rumbo. Se calculan una vez y valen para todos los puntos.
    El tanteo mira la mitad de rumbos y de distancias."""

    def __init__(self, rel, d, tanteo=False):
        self.rel, self.tanteo, self.d = rel, tanteo, d[::2] if tanteo else d
        self.rumbos = np.arange(0, 360, PASO * (1 + tanteo))
        r, d = np.radians(self.rumbos)[:, None], self.d
        i, j = (v.astype(np.float32) for v in (-np.cos(r) * d / c.KY / rel.dy, np.sin(r) * d / rel.kx / rel.dx))
        self.baja, self.entre = (v.astype(np.float32) for v in (d * d / (2 * c.RADIO) * c.REFRACCION, 1 / d))
        n = int(np.searchsorted(d, CERCA))
        # De noventa en noventa rumbos cabe en la memoria rápida del procesador. Todos juntos tardan el doble.
        self.partes = [[v[k:k + 90].copy() for v in (i[:, :n], j[:, :n], i[:, n:], j[:, n:])] for k in range(0, len(r), 90)]

    def cresta(self, lat, lon, ojo):
        """Como la del relieve. De lejos toma la casilla más cercana en vez de interpolar: cambia centésimas de grado."""
        rel, tangente, cual = self.rel, [], []
        fila, columna = np.float32((rel.norte - lat) / rel.dy + .5), np.float32((lon - rel.oeste) / rel.dx + .5)
        filas, columnas = rel.con_borde.shape
        for i, j, a, b in self.partes:
            a = np.clip((a + (fila + np.float32(.5))).astype(np.int64), 0, filas - 1)
            b = np.clip((b + (columna + np.float32(.5))).astype(np.int64), 0, columnas - 1)
            t = np.concatenate([rel.casilla(i + fila, j + columna), rel.con_borde.ravel().take(a * columnas + b)], 1)
            t = (t - np.float32(ojo) - self.baja) * self.entre
            k = t.argmax(1)
            tangente.append(t[np.arange(len(t)), k])
            cual.append(k)
        return np.maximum(np.concatenate(tangente), -1), self.d[np.concatenate(cual)]


class Barrido:
    """Lo que se compara en cada punto. Se prepara una vez y se manda a cada proceso."""

    def __init__(self, ancho, alto, linea, centro=None, angulo=None, verticales=(), sol=None, alcance=20000, minimo=0):
        centro = tuple(map(float, centro or (ancho / 2, alto / 2)))
        self.foto, self.nivelada = (ancho, alto, sorted(linea), centro), bool(verticales)
        self.sol, self.alcance, self.minimo = sol, alcance, minimo
        self.fugas = fuga(verticales, centro) if verticales else ()
        self.camaras = camaras(ancho, angulo, self.fugas)
        self.focales = min(cam[0] for cam in self.camaras), max(cam[0] for cam in self.camaras)
        self.trazos = {n: self._trazo(n) for n in (round(180 / PASO), round(360 / PASO))}

    def buscador(self, rel):
        """El de la orden «cumbres», para el ajuste exacto y para dibujar."""
        ancho, alto, linea, centro = self.foto
        b = c.Buscador(rel, ancho, alto, linea, centro=centro)
        b.focales, b.fino = self.focales, self.distancias(rel.celda, .008)
        return b

    def _trazo(self, n):
        """La línea de la foto repartida en n rumbos, tal como la vería cada cámara mirando al norte.
        Compararla con el horizonte en todos los rumbos es una correlación, y con la transformada de Fourier sale de una vez."""
        ancho, alto, linea, centro = self.foto
        o, paso = np.array(linea, float), 360 / n
        x, y, libre = o[:, 0] - centro[0], o[:, 1] - centro[1], o[:, 1] <= 0
        nucleos, sumas, sueltos = [], [], []
        for cam in self.camaras:
            a, t = c._direcciones((0., *cam), x, y)
            orden = np.argsort(a)
            a, t, sale = a[orden], t[orden], libre[orden]
            i = np.round(np.linspace(a[0], a[-1], max(12, int((a[-1] - a[0]) / paso) + 1)) / paso).astype(int)
            g, e = i * paso, np.interp(i * paso, a, t)
            # Cada grado de error pesa según los píxeles que ocupa ahí. Donde la montaña se sale por arriba no hay línea.
            p, sale = (c._px((0., *cam), g, e) * (1 + e * e) * math.pi / 180) ** 2 / len(i), np.interp(g, a, sale) > .5
            e, w = np.degrees(np.arctan(e)), np.where(sale, 0., p)
            g = g - (w * g).sum() / max(w.sum(), 1e-9)
            nucleo = np.zeros((4, n))
            for fila, v in zip(nucleo, (w, w * e, w * g, ~sale / max(1, (~sale).sum()))):
                np.add.at(fila, i % n, v)
            nucleos.append(np.conj(np.fft.rfft(nucleo)))
            sumas.append([max(w.sum(), 1e-9), (w * e).sum(), (w * e * e).sum(), (w * g * e).sum(), (w * g * g).sum() + 1e-9])
            k = np.flatnonzero(sale)
            k = k[np.linspace(0, len(k) - 1, 8).astype(int)] if len(k) else np.zeros(8, int)
            sueltos.append((i[k], e[k], np.full(8, (p * sale).sum() / 8)))
        astros = None
        if self.sol:
            astros = np.array([[float(v[0]) for v in c._direcciones((0., *cam), np.array([self.sol[0] - centro[0]]),
                                                                    np.array([self.sol[1] - centro[1]]))] for cam in self.camaras])
            astros = astros[:, :1], np.degrees(np.arctan(astros[:, 1:]))
        i, e, p = (np.array(v) for v in zip(*sueltos))
        return (np.stack(nucleos, 1), [v[:, None] for v in np.array(sumas).T],
                ((np.arange(n)[:, None] + i[:, None]) % n, e[:, None], p[:, None]) if p.any() else None, astros)

    def distancias(self, celda, avance=.025):
        d = [max(60, 4 * celda)]
        while d[-1] < self.alcance:
            d.append(d[-1] + max(celda * .8, d[-1] * avance))
        return np.array(d)

    def medir(self, rayos, punto):
        """El mejor encaje de un punto: error en píxeles, sitio, altura, rumbo, focal, alabeo y cabeceo. O nada, si ninguna cámara sirve.
        El tanteo sirve para elegir a quién mirar mejor, así que lo que no cumple el Sol o la distancia mínima pasa al final,
        pero no se quita: con menos detalle podría ser un error."""
        (lat, lon), n = punto, len(rayos.rumbos)
        ojo = float(rayos.rel.altura(np.array(lat), np.array(lon))) + c.OJOS
        t, lejos = rayos.cresta(lat, lon, ojo)
        cielo = np.degrees(np.arctan(t.astype(float)))
        base = cielo.mean()
        (w, we, wg, partes), (sw, swe, swee, swge, swgg), sueltos, astros = self.trazos[n]
        f, f2 = np.fft.rfft(cielo - base), np.fft.rfft((cielo - base) ** 2)
        # Con r = horizonte menos línea, para cada cámara y rumbo: suma de r, de r por g y de r al cuadrado, con sus pesos.
        r = np.fft.irfft(f * w, n)
        r2 = np.fft.irfft(f2 * w - 2 * f * we, n) + swee + 2 * base * (r - swe) + base * base * sw
        r += base * sw - swe
        sube = np.clip(r / sw, -HOLGURA, HOLGURA)
        s = r2 - 2 * sube * r + sube * sube * sw
        if not self.nivelada:
            rg = np.fft.irfft(f * wg, n) - swge
            ladea = np.clip(rg / swgg, -.05, .05)
            s += ladea * ladea * swgg - 2 * ladea * rg
        if sueltos:         # La montaña puede asomar más de lo que cabe en la foto, pero no quedarse corta
            i, e, p = sueltos
            s += (np.minimum(cielo[i] - e - sube[..., None], 0) ** 2 * p).sum(-1)
        s = np.maximum(s, 0)
        malo = np.zeros(s.shape, bool)
        if astros:
            malo |= ~self._sol_posible(lat, rayos.rumbos + astros[0], astros[1] + sube)
        if self.minimo:         # Un punto pegado a un talud imita casi cualquier perfil
            malo |= np.fft.irfft(np.fft.rfft(lejos < self.minimo) * partes, n) > .1
        s = np.where(malo, s * 9 if rayos.tanteo else np.inf, s)
        m, k = divmod(int(s.argmin()), n)
        if not math.isfinite(s[m, k]):
            return None
        focal, cabeceo, alabeo = self.camaras[m]
        return (math.sqrt(s[m, k]), lat, lon, ojo, float(rayos.rumbos[k]), focal, alabeo, cabeceo + math.radians(float(sube[m, k])))

    def con_sol(self, r):
        """El ajuste exacto mueve la cámara, así que el Sol se vuelve a comprobar."""
        if not self.sol:
            return True
        cx, cy = self.foto[3]
        a, t = c._direcciones(r["camara"], np.array([self.sol[0] - cx]), np.array([self.sol[1] - cy]))
        return bool(self._sol_posible(r["lat"], a, np.degrees(np.arctan(t)))[0])

    @staticmethod
    def _sol_posible(lat, rumbo, altura):
        """El Sol nunca se aparta más de 23,4 grados del ecuador. Con dos y medio de holgura por la medida."""
        la, a, h = math.radians(lat), np.radians(rumbo), np.radians(altura)
        return np.abs(math.sin(la) * np.sin(h) + math.cos(la) * np.cos(h) * np.cos(a)) < math.sin(math.radians(26))


_barrido = _rayos = _buscador = None


def _preparar(barrido, ruta, datos):
    global _barrido, _rayos, _buscador
    rel = c.Relieve.__new__(c.Relieve)
    rel.__dict__.update(datos, con_borde=np.load(ruta, mmap_mode="r"))
    d = barrido.distancias(rel.celda)
    _barrido, _rayos, _buscador = barrido, (Rayos(rel, d), Rayos(rel, d, True)), barrido.buscador(rel)


def _medir(punto):
    return _barrido.medir(_rayos[0], punto)


def _tantear(punto):
    x = _barrido.medir(_rayos[1], punto)
    return (x[0], punto) if x else (math.inf, punto)


def _rematar(previo):
    *previo, cabeceo = previo
    r = _buscador.exacto(previo, cabeceo)
    if r["cresta_m"][0] < _barrido.minimo * .8 or not _barrido.con_sol(r):
        return None
    return {k: r[k] for k in ("error", "lat", "lon", "ojo", "camara", "rumbo", "angulo", "cresta_m")}


def bloques(limites):
    o, s, e, n = limites
    return [(i * BLOQUE, j * BLOQUE) for j in range(math.floor(s / BLOQUE), math.ceil(n / BLOQUE))
            for i in range(math.floor(o / BLOQUE), math.ceil(e / BLOQUE))]


def separar(sitios, cuantos):
    """Los mejores, sin repetir vecinos."""
    salida = []
    for x in sorted(sitios, key=lambda r: r["error"]):
        if all(math.hypot((x["lat"] - y["lat"]) * c.KY, (x["lon"] - y["lon"]) * 111320 * math.cos(math.radians(x["lat"]))) > SEPARADOS
               for y in salida):
            salida.append(x)
            if len(salida) == cuantos:
                break
    return salida


def _junto_a(sitios, puntos, kx, radio):
    """Los puntos que quedan a menos de ese radio de alguno de los sitios."""
    if not sitios or not len(puntos):
        return []
    s = np.array([(r["lat"], r["lon"]) for r in sitios])
    d = np.hypot((puntos[:, :1] - s[:, 0]) * c.KY, (puntos[:, 1:] - s[:, 1]) * kx)
    return puntos[(d < radio).any(1)]


def barrer(barrido, mosaico, vias, carpeta, zona=None, paso=120, altitud=(-50, 9000), avisar=lambda t: print(t, flush=True)):
    """Recorre los bloques con caminos y devuelve los sitios de cada uno. Si se corta, sigue donde estaba."""
    limites = zona or mosaico.limites()
    mapa = hashlib.sha256()
    for v in vias:
        mapa.update(repr([(p["lat"], p["lon"]) for p in v]).encode())
    archivos = [(str(r), r.stat().st_size, r.stat().st_mtime_ns) for r in mosaico.rutas]
    clave = hashlib.sha256(repr((VERSION, limites, paso, altitud, barrido.alcance, barrido.minimo, barrido.sol, barrido.nivelada,
                                 archivos, mapa.hexdigest(), barrido.foto, barrido.camaras)).encode()).hexdigest()
    archivo, matriz = carpeta / "region.json", carpeta / "region.npy"
    try:
        hecho = json.loads(archivo.read_text("utf-8"))
    except (OSError, ValueError):
        hecho = {}
    if hecho.get("clave") != clave:
        hecho = {"clave": clave, "bloques": {}}

    def guardar():
        provisional = archivo.with_suffix(".tmp")       # Si se corta al escribir, queda entero lo anterior
        provisional.write_text(json.dumps(hecho), "utf-8")
        os.replace(provisional, archivo)

    # Cada vía se apunta en los bloques que cruza, para no repasarlas todas en cada uno. Un tramo recto puede atravesar uno
    # sin tener ningún vértice dentro.
    reparto = {}
    for v in vias:
        tocados = set()
        for p, q in zip(v, v[1:]):
            x, y = (sorted(math.floor(u[k] / BLOQUE) for u in (p, q)) for k in ("lon", "lat"))
            tocados |= {(i, j) for i in range(x[0], x[1] + 1) for j in range(y[0], y[1] + 1)}
        for q in tocados:
            reparto.setdefault(q, []).append(v)
    margen_lat = barrido.alcance / c.KY
    pendientes = [b for b in bloques(limites) if (round(b[0] / BLOQUE), round(b[1] / BLOQUE)) in reparto]
    if not pendientes:
        raise ErrorUso("No hay caminos del mapa en esa zona. Revisa que el mapa y el relieve sean del mismo sitio.")
    nucleos = min(8, max(1, (os.cpu_count() or 2) // 2))
    for n, (o, s) in enumerate(pendientes, 1):
        b = hecho["bloques"].setdefault(f"{s:g},{o:g}", {"puntos": 0, "faltan": True, "sitios": []})
        if not b["faltan"]:
            continue
        margen_lon = margen_lat / math.cos(math.radians(min(80, abs(s) + BLOQUE)))
        dentro = (max(o, limites[0]), max(s, limites[1]), min(o + BLOQUE, limites[2]), min(s + BLOQUE, limites[3]))
        rel = mosaico.trozo(dentro[0] - margen_lon, dentro[1] - margen_lat, dentro[2] + margen_lon, dentro[3] + margen_lat)
        p, densa = (np.array(c._repartir(reparto[round(o / BLOQUE), round(s / BLOQUE)], rel, k, dentro) if rel else []).reshape(-1, 2)
                    for k in (paso, paso / 2))
        if len(p):
            p, densa = (x[(h > altitud[0]) & (h < altitud[1])] for x in (p, densa) for h in [rel.altura(x[:, 0], x[:, 1])])
        if len(p):
            kx = rel.kx
            np.save(matriz, rel.con_borde)
            datos = {k: v for k, v in rel.__dict__.items() if k != "con_borde"}
            del rel
            with ProcessPoolExecutor(nucleos, initializer=_preparar, initargs=(barrido, str(matriz), datos)) as proceso:
                for k in range(b["puntos"], len(p), TRAMO):
                    previos = sorted(proceso.map(_tantear, map(tuple, p[k:k + TRAMO]), chunksize=40))[:REPASO]
                    nuevos, lista = [], [q for _, q in previos]
                    for _ in range(2):          # La segunda vez, los puntos que se había saltado junto a los mejores
                        medidos = sorted(x for x in proceso.map(_medir, lista, chunksize=10) if x)[:FINALISTAS]
                        nuevos += [r for r in proceso.map(_rematar, medidos, chunksize=4) if r]
                        lista = list(map(tuple, _junto_a(separar(nuevos, VECINDARIOS), densa, kx, paso)))
                    b.update(puntos=min(k + TRAMO, len(p)), sitios=separar(nuevos + b["sitios"], POR_BLOQUE))
                    guardar()
                    avisar(f"Bloque {n} de {len(pendientes)}: {b['puntos']} de {len(p)} puntos"
                           + (f", mejor encaje {b['sitios'][0]['error']:.1f} px" if b["sitios"] else ""))
        b["faltan"] = False
        guardar()
    matriz.unlink(missing_ok=True)
    usados = [hecho["bloques"][f"{s:g},{o:g}"] for o, s in pendientes]
    return [r for b in usados for r in b["sitios"]], sum(b["puntos"] for b in usados)


def caja(sitio):
    """Oeste, sur, este y norte del terreno que hace falta para repasar un sitio: lo de alrededor y lo que se ve hacia la montaña."""
    kx = 111320 * math.cos(math.radians(sitio["lat"]))
    lejos, medio = min(12000, sitio["cresta_m"][1] * 1.4 + ALREDEDOR), sitio["angulo"] / 2 + 15
    e, n = [-ALREDEDOR - 300, ALREDEDOR + 300], [-ALREDEDOR - 300, ALREDEDOR + 300]
    for a in np.radians(np.linspace(sitio["rumbo"] - medio, sitio["rumbo"] + medio, 9)):
        e.append(lejos * math.sin(a))
        n.append(lejos * math.cos(a))
    return (round(sitio["lon"] + min(e) / kx, 4), round(sitio["lat"] + min(n) / c.KY, 4),
            round(sitio["lon"] + max(e) / kx, 4), round(sitio["lat"] + max(n) / c.KY, 4))


def _repasar(encargo):
    barrido, rutas, vias, sitio = encargo
    limites = caja(sitio)
    rel = Mosaico(rutas).trozo(*limites)
    if not rel or rel.celda > c.FINO:
        return None
    x, y = sitio["lon"], sitio["lat"]
    rayos, buscador, hechos, cerca = Rayos(rel, barrido.distancias(rel.celda)), barrido.buscador(rel), [], [(sitio, ALREDEDOR)]
    for paso in (40, 10):
        zona = [f(r[k] + s * m / u for r, m in cerca) for f, s, k, u in
                ((min, -1, "lon", rel.kx), (min, -1, "lat", c.KY), (max, 1, "lon", rel.kx), (max, 1, "lat", c.KY))]
        p = [q for q in c._repartir(vias, rel, paso, zona) if rel.altura(*map(np.array, q)) > -50 and any(
            math.hypot((q[0] - r["lat"]) * c.KY, (q[1] - r["lon"]) * rel.kx) < m for r, m in cerca)]
        for previo in sorted(m for m in (barrido.medir(rayos, q) for q in p) if m)[:20]:
            *previo, cabeceo = previo
            r = buscador.exacto(previo, cabeceo)
            if r["cresta_m"][0] >= barrido.minimo * .8 and barrido.con_sol(r):
                hechos.append(r)
        hechos.sort(key=lambda r: r["error"])
        cerca = [(r, 45) for r in hechos[:3]]
    return hechos[0] if hechos else None


def repasar(barrido, mosaico, vias, sitios):
    """Vuelve a mirar alrededor de cada sitio con relieve fino. Devuelve lo mejor de cada uno, o nada si ahí no hay relieve fino."""
    encargos = []
    o, s, e, n = np.array([[f(p[k] for p in v) for f, k in ((min, "lon"), (min, "lat"), (max, "lon"), (max, "lat"))] for v in vias]).T
    for r in sitios:
        lado = ALREDEDOR / c.KY / math.cos(math.radians(r["lat"]))
        cerca = np.flatnonzero((o < r["lon"] + lado) & (e > r["lon"] - lado) & (s < r["lat"] + lado) & (n > r["lat"] - lado))
        encargos.append((barrido, mosaico.rutas, [vias[k] for k in cerca], r))
    with ProcessPoolExecutor(min(8, max(1, (os.cpu_count() or 2) // 2))) as proceso:
        return list(proceso.map(_repasar, encargos))


def descargas(limites):
    """Direcciones del relieve mundial y de los caminos que cubren una zona, con el nombre con el que guardarlos."""
    o, s, e, n = limites
    margen = .2
    relieve, mapas = [], []
    for la in range(math.floor(s - margen), math.ceil(n + margen)):
        for lo in range(math.floor(o - margen), math.ceil(e + margen)):
            t = f"Copernicus_DSM_COG_10_{'NS'[la < 0]}{abs(la):02d}_00_{'EW'[lo < 0]}{abs(lo):03d}_00_DEM"
            relieve.append(f"https://copernicus-dem-30m.s3.eu-central-1.amazonaws.com/{t}/{t}.tif")
    for lo, la in bloques(limites):
        caja = f"{max(la, s):g},{max(lo, o):g},{min(la + BLOQUE, n):g},{min(lo + BLOQUE, e):g}"
        mapas.append((f"vias_{la:g}_{lo:g}.json", f"[out:json][timeout:90];way[highway]({caja});out tags geom qt;"))
    return relieve, mapas
