"""Plano de OpenStreetMap ya descargado y geometría de la cámara. No usa la red."""
import json
import math
import random
import sqlite3
import struct
import xml.etree.ElementTree as ET
from contextlib import closing
from pathlib import Path

from expediente import ErrorUso

ERROR_PLANO, ERROR_FOTO = .8, 3 / 1600  # Metros del plano y fracción del lado largo de la foto
FOCAL, HORIZONTE = .751, 15 / 1600      # Cámara principal de un móvil (26 mm) y precisión del horizonte


def leer(ruta, zona=None):
    """Lee .osm, el JSON de Overpass o un extracto .gpkg de Geofabrik. Devuelve [{"tags", "geometry"}], también de las relaciones.
    La zona (oeste, sur, este, norte) solo recorta los extractos, que son de una región entera."""
    try:
        if Path(ruta).suffix.lower() == ".gpkg":
            return _geofabrik(ruta, zona or (-180, -90, 180, 90))
        crudo = Path(ruta).read_text("utf-8")
        if crudo.lstrip().startswith("<"):
            return _xml(ET.fromstring(crudo))
        salida = []
        for e in json.loads(crudo)["elements"]:
            partes = [m.get("geometry") for m in e.get("members", []) if m.get("role") != "inner"]
            for g in [e.get("geometry")] + partes:
                if g:
                    salida.append({"tags": e.get("tags", {}), "geometry": [p for p in g if p]})
        return salida
    except (OSError, ValueError, KeyError, TypeError, AttributeError, ET.ParseError, sqlite3.Error, struct.error):
        raise ErrorUso("No se puede leer el mapa. Debe ser un archivo .osm o JSON de OpenStreetMap con geometría, o un .gpkg de Geofabrik.")


def _geofabrik(ruta, zona):
    """Los caminos de un GeoPackage, que por dentro es SQLite. Cada geometría trae su rectángulo, y con él se descarta lo de fuera."""
    salida = []
    with closing(sqlite3.connect(f"{Path(ruta).resolve().as_uri()}?mode=ro", uri=True)) as base:
        for tipo, g in base.execute("SELECT fclass, geom FROM gis_osm_roads_free"):
            if g[:2] != b"GP" or g[3] != 3 or g[40:45] != b"\1\2\0\0\0":      # Solo líneas, con rectángulo y en este orden de bytes
                raise ValueError
            oeste, este, sur, norte = struct.unpack_from("<4d", g, 8)
            if oeste < zona[2] and este > zona[0] and sur < zona[3] and norte > zona[1]:
                v = struct.unpack_from(f"<{2 * struct.unpack_from('<I', g, 45)[0]}d", g, 49)
                salida.append({"tags": {"highway": tipo.split("_grade")[0]}, "geometry": [{"lat": y, "lon": x} for x, y in zip(v[::2], v[1::2])]})
    return salida


def _xml(raiz):
    nodos = {n.get("id"): {"lat": float(n.get("lat")), "lon": float(n.get("lon"))} for n in raiz.iter("node")
             if n.get("lat")}
    vias = {v.get("id"): [nodos[x.get("ref")] for x in v.iter("nd") if x.get("ref") in nodos]
            for v in raiz.iter("way")}
    salida = []
    for e in raiz:
        tags = {t.get("k"): t.get("v") for t in e.iter("tag")}
        if e.tag == "way":
            salida.append({"tags": tags, "geometry": vias[e.get("id")]})
        elif e.tag == "relation":
            salida += [{"tags": tags, "geometry": vias[m.get("ref")]} for m in e.iter("member")
                       if m.get("role") == "outer" and vias.get(m.get("ref"))]
    return salida


def metros(lat0, lon0):
    """Funciones para pasar de grados a metros (este, norte) alrededor de un punto, y al revés."""
    kx, ky = 111320 * math.cos(math.radians(lat0)), 110850
    return (lambda lat, lon: ((lon - lon0) * kx, (lat - lat0) * ky),
            lambda e, n: (lat0 + n / ky, lon0 + e / kx))


def edificio(e):
    t, g = e["tags"], e["geometry"]
    cerrado = len(g) > 3 and g[0] == g[-1]
    return cerrado and ("building" in t or "building:levels" in t) and t.get("building") != "no"


def esquinas(elementos, lat, lon, radio):
    """Esquinas de edificios cercanas, numeradas de más cerca a más lejos."""
    m, _ = metros(lat, lon)
    vistas = {(round(p["lat"], 7), round(p["lon"], 7)) for e in elementos if edificio(e) for p in e["geometry"]}
    lejos = sorted((math.hypot(*m(*p)), p) for p in vistas)
    return [p for d, p in lejos if d <= radio]


def _vuelta(a):
    return (a + math.pi) % (2 * math.pi) - math.pi


def _rumbo(c, x, y):
    """Rumbo del píxel, con x e y medidos desde el centro y divididos por el lado largo."""
    _, _, yaw, cab, ala, f = c
    x, y = math.cos(ala) * x + math.sin(ala) * y, math.sin(ala) * x - math.cos(ala) * y
    return yaw + math.atan2(x, f * math.cos(cab) - y * math.sin(cab))


def _residuos(c, datos, horizonte):
    r = []
    for (e, n), pts in datos:
        de, dn = e - c[0], n - c[1]
        sigma = math.hypot(ERROR_FOTO / FOCAL, ERROR_PLANO / max(math.hypot(de, dn), 1))
        r += [_vuelta(_rumbo(c, *p) - math.atan2(de, dn)) / sigma for p in pts]
    r += [(c[5] - FOCAL) / .1, c[3] / .35, c[4] / .1]
    if horizonte is not None:
        r.append((c[5] * math.tan(c[3]) - horizonte) / HORIZONTE)
    return r


def _sistema(A, b):
    n = len(b)
    A = [f[:] + [v] for f, v in zip(A, b)]
    for i in range(n):
        k = max(range(i, n), key=lambda j: abs(A[j][i]))
        A[i], A[k] = A[k], A[i]
        if abs(A[i][i]) < 1e-15:
            return None
        for j in range(n):
            if j != i:
                q = A[j][i] / A[i][i]
                A[j] = [u - q * v for u, v in zip(A[j], A[i])]
    return [A[i][n] / A[i][i] for i in range(n)]


def _ajustar(c, datos, horizonte, vueltas=60):
    paso, lam = (1e-3, 1e-3, 1e-6, 1e-6, 1e-6, 1e-6), 1e-2
    r = _residuos(c, datos, horizonte)
    coste = sum(v * v for v in r)
    for _ in range(vueltas):
        J = []
        for i, h in enumerate(paso):
            d = list(c)
            d[i] += h
            J.append([(a - b) / h for a, b in zip(_residuos(d, datos, horizonte), r)])
        A = [[sum(a * b for a, b in zip(u, v)) for v in J] for u in J]
        for i in range(6):
            A[i][i] *= 1 + lam
        s = _sistema(A, [-sum(a * b for a, b in zip(u, r)) for u in J])
        nuevo = [a + b for a, b in zip(c, s)] if s else c
        rn = _residuos(nuevo, datos, horizonte)
        cn = sum(v * v for v in rn)
        if s and cn < coste and abs(nuevo[3]) < 1.4 and nuevo[5] > .2:
            listo = coste - cn < 1e-7
            c, r, coste, lam = nuevo, rn, cn, lam / 4
            if listo:
                break
        else:
            lam *= 5
            if lam > 1e9:
                break
    return c, coste


def calcular(ancho, alto, puntos, horizonte=None):
    """Posición y orientación de la cámara a partir de esquinas verticales.

    `puntos`: [((lat, lon), [(x, y), (x, y)])], dos píxeles de cada esquina, uno alto y otro bajo.
    `horizonte`: altura en píxeles de la línea del horizonte en el centro de la foto, si se conoce."""
    if len(puntos) < 4:
        raise ErrorUso("Hacen falta al menos cuatro esquinas reconocibles en la foto y en el plano.")
    lado = max(ancho, alto)
    lat0 = sum(p[0][0] for p in puntos) / len(puntos)
    lon0 = sum(p[0][1] for p in puntos) / len(puntos)
    a_metros, a_grados = metros(lat0, lon0)
    datos = [(a_metros(*g), [((x - ancho / 2) / lado, (y - alto / 2) / lado) for x, y in pts]) for g, pts in puntos]
    if max(math.hypot(*g) for g, _ in datos) > 2000:
        raise ErrorUso("Las esquinas están demasiado separadas. Revisa sus coordenadas.")
    h = None if horizonte is None else (horizonte - alto / 2) / lado
    extension = max(math.hypot(*g) for g, _ in datos)
    mejor = None
    for d in (.8, 1.6, 3):
        for i in range(16):
            t = i * math.pi / 8
            c = [d * extension * math.sin(t), d * extension * math.cos(t), t + math.pi, -.1, 0, FOCAL]
            sol = _ajustar(c, datos, h, 25)
            mejor = min(mejor or sol, sol, key=lambda s: s[1])
    c, coste = _ajustar(mejor[0], datos, h)
    if coste > 4 * len(datos):
        raise ErrorUso("Las esquinas no encajan entre sí. Revisa que cada una sea la misma en la foto y en el plano.")
    azar, desvios = random.Random(1), []
    for _ in range(80):
        ruido = [((e + azar.gauss(0, ERROR_PLANO), n + azar.gauss(0, ERROR_PLANO)),
                  [(x + dx, y) for x, y in pts]) for (e, n), pts in datos
                 for dx in (azar.gauss(0, ERROR_FOTO),)]
        q, _ = _ajustar(c, ruido, None if h is None else h + azar.gauss(0, HORIZONTE), 25)
        desvios.append((math.hypot(q[0] - c[0], q[1] - c[1]), abs(_vuelta(q[2] - c[2]))))
    lat, lon = a_grados(c[0], c[1])
    p90 = [sorted(v)[int(.9 * len(v))] for v in zip(*desvios)]
    return {"lat": round(lat, 6), "lon": round(lon, 6), "rumbo": round(math.degrees(c[2]) % 360, 1),
            "cabeceo": round(math.degrees(c[3]), 1), "alabeo": round(math.degrees(c[4]), 1),
            "focal": round(c[5], 4), "angulo": round(2 * math.degrees(math.atan(ancho / 2 / lado / c[5])), 1),
            "margen_m": 5 * math.ceil(p90[0] / 5), "margen_rumbo": math.ceil(math.degrees(p90[1])),
            "ancho": ancho, "alto": alto, "esquinas": len(puntos)}


def fijar(ancho, alto, lat, lon, rumbo, angulo, margen, metodo):
    """Cámara obtenida por otro método, como el perfil del relieve. Se supone nivelada."""
    if not (0 <= rumbo < 360 and 5 <= angulo <= 120 and 1 <= margen <= 1000):
        raise ErrorUso("Valores fuera de rango: rumbo de 0 a 360, ángulo de 5 a 120 y margen de 1 a 1000 m.")
    return {"lat": lat, "lon": lon, "rumbo": rumbo, "cabeceo": 0, "alabeo": 0,
            "focal": round(ancho / 2 / max(ancho, alto) / math.tan(math.radians(angulo / 2)), 4), "angulo": angulo,
            "margen_m": margen, "margen_rumbo": None, "ancho": ancho, "alto": alto, "esquinas": 0, "metodo": metodo}


def centro(marca):
    """Píxel central de una marca."""
    c = marca["coords"]
    return {"caja": lambda: (c[0] + c[2] / 2, c[1] + c[3] / 2), "punto": lambda: tuple(c),
            "linea": lambda: ((c[0] + c[2]) / 2, (c[1] + c[3]) / 2)}[marca["tipo"]]()


def rumbo_pixel(cam, x, y):
    """Rumbo en radianes hacia el que queda un píxel."""
    lado = max(cam["ancho"], cam["alto"])
    c = (0, 0, *(math.radians(cam[k]) for k in ("rumbo", "cabeceo", "alabeo")), cam["focal"])
    return _rumbo(c, (x - cam["ancho"] / 2) / lado, (y - cam["alto"] / 2) / lado)


def paredes(cam, elementos, alcance):
    """Muros cercanos en metros desde la cámara."""
    m, _ = metros(cam["lat"], cam["lon"])
    salida = []
    for e in elementos:
        if edificio(e):
            g = [m(p["lat"], p["lon"]) for p in e["geometry"]]
            salida += [(a, b) for a, b in zip(g, g[1:]) if min(math.hypot(*a), math.hypot(*b)) < alcance * 2]
    return salida


def rayo(muros, rumbo, alcance):
    """Distancia al primer muro en ese rumbo, o None si no hay ninguno al alcance."""
    dx, dy, cerca = math.sin(rumbo), math.cos(rumbo), None
    for (ax, ay), (bx, by) in muros:
        ex, ey = bx - ax, by - ay
        det = ex * dy - ey * dx
        if abs(det) < 1e-9:
            continue
        t, u = (ex * ay - ey * ax) / det, (dx * ay - dy * ax) / det
        if 0 <= u <= 1 and .3 < t <= alcance and (cerca is None or t < cerca):
            cerca = t
    return cerca


def situar(cam, elementos, x, y, alcance=150):
    """Coordenadas de la primera fachada que hay detrás de un píxel."""
    t = rumbo_pixel(cam, x, y)
    d = rayo(paredes(cam, elementos, alcance), t, alcance)
    if d is None:
        raise ErrorUso("En esa dirección no hay ningún edificio cercano en el plano. Indica las coordenadas a mano.")
    lat, lon = metros(cam["lat"], cam["lon"])[1](d * math.sin(t), d * math.cos(t))
    return round(lat, 6), round(lon, 6), round(d)
