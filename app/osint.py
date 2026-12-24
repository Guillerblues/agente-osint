"""Herramientas del Agente OSINT. Uso: python app/osint.py --help"""
import argparse
import json
import math
import sys
from pathlib import Path

import examen
import expediente as ex
import imagen
import informe
import metodo
import plano
from expediente import ErrorUso, Expediente

PARECIDO = 10  # Bits de diferencia sobre 64. Solo genera candidatos para revisar.


def _lat_lon(s):
    try:
        lat, lon = (float(x) for x in s.split(","))
        if not (math.isfinite(lat) and math.isfinite(lon)):
            raise ValueError
    except ValueError:
        raise ErrorUso("Escribe las coordenadas como latitud,longitud. Ejemplo: --coordenadas=40.4,-3.7")
    return lat, lon


def _punto(a):
    if not a.coordenadas:
        if a.radio or a.punto:
            raise ErrorUso("El radio y el tipo de punto necesitan --coordenadas.")
        return None
    lat, lon = _lat_lon(a.coordenadas)
    return {"lat": lat, "lon": lon, "radio": a.radio, "tipo": a.punto}


def nuevo(a):
    e = Expediente.crear(a.titulo, a.pregunta)
    print(f"Expediente creado: {e.datos['id']}\nCarpeta: {e.carpeta}")


def lista(a):
    filas = 0
    for c in ex.carpetas():
        d = Expediente(c).datos
        if d["estado"] == "cerrado" and not a.todos:
            continue
        abiertos = sum(not p["resuelto"] for p in d["pendientes"])
        print(f"{d['id']} · {d['estado']} · {len(d['afirmaciones'])} dictámenes · {abiertos} pendientes · {d['titulo']}")
        filas += 1
    if not filas:
        print("No hay expedientes que mostrar.")


def incorporar(a):
    with Expediente.editar(a.caso) as e:
        pieza, nueva = e.incorporar(a.archivo, a.origen, a.permiso_modelo == "si", a.deriva_de)
    if nueva:
        print(f"{pieza['id']} incorporada · SHA-256 {pieza['sha256']}\nCopia: {e.ruta(pieza)}")
    else:
        print(f"Archivo idéntico a {pieza['id']}. Se anota el nuevo origen y no cuenta como otra prueba.")
        if (a.permiso_modelo == "si") != pieza["permiso_modelo"]:
            print("Se mantiene el permiso de envío que ya tenía.")


def inspeccionar(a):
    with Expediente.editar(a.caso) as e:
        p = e.evidencia(a.ref)
        if not a.ref.startswith("E"):
            raise ErrorUso("Se inspeccionan los originales (E1), no las copias derivadas.")
        p["inspeccion"] = r = imagen.inspeccionar(e.ruta(p))
        e.anotar("inspeccionar", a.ref, herramienta=r["herramienta"])
        parecidas = [(o["id"], imagen.distancia(r["huella_perceptual"], o["inspeccion"]["huella_perceptual"]))
                     for o in e.datos["evidencias"] if o["id"] != a.ref and o["inspeccion"]]
    if not p["permiso_modelo"]:
        print(f"{a.ref} inspeccionada. Los datos quedan en expediente.json y no se muestran, "
              "porque el archivo no tiene permiso de envío al modelo.")
        return
    print(json.dumps(r, ensure_ascii=False, indent=2))
    for ref, dist in parecidas:
        if dist <= PARECIDO:
            print(f"Posible parecido con {ref} (diferencia {dist}/64). Revísalo a la vista.")


def ver(a):
    with Expediente.editar(a.caso) as e:
        p = e.evidencia(a.ref)
        if not a.ref.startswith("E"):
            raise ErrorUso("Las copias se crean a partir de un original (E1).")
        if not e.permite_modelo(p):
            raise ErrorUso(f"{a.ref} no tiene permiso de envío al modelo. No se crea ninguna copia para verla.")
        caja = None
        if a.recorte:
            try:
                caja = tuple(int(x) for x in a.recorte.split(","))
                _, _, _, _ = caja
            except ValueError:
                raise ErrorUso("Escribe el recorte como x,y,ancho,alto en píxeles.")
        destino = e.carpeta / "derivados" / f"D{len(e.datos['derivados']) + 1}-{a.ref}.png"
        d = e.registrar_derivado(a.ref, destino, imagen.derivar(e.ruta(p), destino, caja))
    print(f"{d['id']} · {d['operacion']['tipo']} de {a.ref} · {d['operacion']['tamano']}\nCopia: {e.ruta(d)}")
    escala, (x, y) = d["operacion"]["escala"], caja[:2] if caja else (0, 0)
    if escala != 1 or x or y:
        print(f"Para `marcar` y `camara`, que usan píxeles del original: x = {x} + {escala:g}·x de la copia, "
              f"y = {y} + {escala:g}·y. Ancho y alto, por {escala:g}.")


def fuente(a):
    with Expediente.editar(a.caso) as e:
        f = e.fuente(a.url, a.titulo, a.dice, a.publicada, a.deriva_de, calculo_propio=a.calculo_propio)
        caso = e.datos["id"]
        lugares = e.hipotesis_de("lugar")
        dimensiones = {x["dimension"] for x in e.datos.get("hipotesis", []) + e.datos["afirmaciones"]}
    print(f"{f['id']} registrada.")
    if len(lugares) < 2 and (not dimensiones or "lugar" in dimensiones):
        print(f"Aviso: plantea dos lugares posibles con "
              f'`python app/osint.py hipotesis {caso} "..." --distingue "..."` antes de seguir contrastando.',
              file=sys.stderr)


def hipotesis(a):
    with Expediente.editar(a.caso) as e:
        h = e.hipotesis(a.texto, a.distingue, a.dimension)
    print(f"{h['id']} · {h['dimension']} · {h['texto']}")


def descartar(a):
    with Expediente.editar(a.caso) as e:
        e.descartar(a.ref, a.cita)
    print(f"{a.ref} descartada.")


def reabrir(a):
    with Expediente.editar(a.caso) as e:
        e.reabrir(a.ref, a.motivo)
    print(f"{a.ref} vuelve a estar abierta.")


def siguiente(a):
    lista_pasos = metodo.pasos(Expediente.abrir(a.caso))
    for n, (hecho, que, _) in enumerate(lista_pasos, 1):
        print(f"[{'-' if hecho is None else 'x' if hecho else ' '}] {n}. {que}")
    falta = next((orden for hecho, _, orden in lista_pasos if hecho is False), None)
    print(f"\nSiguiente: python app/osint.py {falta}" if falta else "\nEl método está completo.")


def resultado(a):
    with Expediente.editar(a.caso) as e:
        r = e.resultado(a.ref, a.acierto, a.segun, a.nota, a.version,
                        _lat_lon(a.coordenadas) if a.coordenadas else None)
    print(f"{a.ref} · versión {r['version']} · acierto: {r['acierto']}"
          + (f" · a {r['error_m']:g} m del punto real" if r["error_m"] is not None else ""))


def evaluar(a):
    datos = metodo.evaluar()
    print(json.dumps(datos, ensure_ascii=False, indent=2) if a.json else metodo.resumen(datos))


def preparar_examen(a):
    r = examen.preparar()
    print(f"Carpeta: {r['carpeta']}\nFotos nuevas: {r['nuevas']} · ya preparadas: {r['repetidas']}")
    print("Total: " + " · ".join(f"{g} {n}" for g, n in r["total"].items()))
    if r["fallidas"]:
        print(f"Sin leer: {r['fallidas']} ({', '.join(r['tipos'])}). El usuario puede ver cuáles en clave/no-leidas.csv. "
              "Las HEIC hay que exportarlas a JPEG.")
    if r["originales"]:
        print("Falta que el usuario saque los originales de «entrada»: llevan el GPS dentro.")
    else:
        print("No hay fotos en «entrada».")


def _mostrar(a):
    v = a["versiones"][-1]
    print(f"{a['id']} · {a['dimension']} · {v['dictamen']} · orígenes independientes: "
          f"{len(v['origenes_independientes'])} · versión {len(a['versiones'])}")
    if not v["modelo"]:
        print("Aviso: no consta qué modelo dictamina. Añade --modelo la próxima vez.")


def afirmar(a):
    with Expediente.editar(a.caso) as e:
        e.modelo = a.modelo
        r = e.afirmar(a.dimension, a.texto, a.dictamen, a.apoya, a.contra, a.cambiaria, _punto(a), a.contexto)
    _mostrar(r)


def marcar(a):
    try:
        coords = [int(x) for x in a.coords.split(",")]
    except ValueError:
        raise ErrorUso("Escribe las coordenadas de la marca como números separados por comas.")
    with Expediente.editar(a.caso) as e:
        p = e.evidencia(a.ref)
        ancho, alto = imagen.tamano(e.ruta(p))
        x = coords[0::2] if a.tipo in ("linea", "punto") else [coords[0], sum(coords[0:4:2])]
        y = coords[1::2] if a.tipo in ("linea", "punto") else [coords[1], sum(coords[1:4:2])]
        if max(x) > ancho or max(y) > alto:
            raise ErrorUso(f"La marca se sale de la imagen, que mide {ancho}x{alto}.")
        m = e.marcar(a.ref, a.tipo, coords, a.titulo, a.detalle, a.ampliar)
    print(f"{m['id']} · {m['tipo']} · {m['titulo'] or 'zona oculta'}")


def referencia(a):
    url = ex.licencia_libre(a.licencia)
    caja = None
    if a.recorte:
        try:
            caja = tuple(int(x) for x in a.recorte.split(","))
            _, _, _, _ = caja
        except ValueError:
            raise ErrorUso("Escribe el recorte como x,y,ancho,alto en píxeles.")
    with Expediente.editar(a.caso) as e:
        carpeta = e.carpeta / "referencias"
        carpeta.mkdir(exist_ok=True)
        destino = carpeta / f"R{len(e.datos.get('referencias', [])) + 1}-{a.fuente}.png"
        imagen.derivar(a.archivo, destino, caja)
        r = e.referencia(a.marca, a.fuente, destino, a.autor, " ".join(a.licencia.split()), url, bool(caja))
    print(f"{r['id']} · junto a {a.marca} · {r['autor']}, {r['licencia']}")


def desmarcar(a):
    with Expediente.editar(a.caso) as e:
        e.desmarcar(a.ref)
    print(f"{a.ref} retirada.")


def hacer_plano(a):
    import visual
    e, centro = Expediente.abrir(a.caso), _lat_lon(a.centro)
    elementos = plano.leer(a.mapa)
    puntos = plano.esquinas(elementos, *centro, a.radio)[:150]
    if not puntos:
        raise ErrorUso("No hay edificios en ese radio.")
    ruta = e.carpeta / "plano.png"
    visual.plano_esquinas(ruta, elementos, centro, a.radio, puntos)
    print(f"Creado: {ruta}")
    for n, (lat, lon) in enumerate(puntos, 1):
        print(f"{n}: {lat},{lon}")


def _camara_fija(a):
    if a.esquina or a.horizonte is not None or None in (a.rumbo, a.angulo, a.margen) or not (a.metodo or "").strip():
        raise ErrorUso("Con --fija hacen falta --rumbo, --angulo, --margen y --metodo, sin esquinas ni horizonte.")
    with Expediente.editar(a.caso) as e:
        if not a.ref.startswith("E"):
            raise ErrorUso("La cámara se calcula sobre un original (E1).")
        c = plano.fijar(*imagen.tamano(e.ruta(e.evidencia(a.ref))), *_lat_lon(a.fija), a.rumbo, a.angulo, a.margen,
                        a.metodo.strip())
        e.fijar_camara(a.ref, c)
    print(f"Cámara de {a.ref} anotada: {c['lat']},{c['lon']} · margen {c['margen_m']:g} m · {c['metodo']}")


def camara(a):
    if a.fija:
        return _camara_fija(a)
    if not a.esquina:
        raise ErrorUso("Indica las esquinas, o bien --fija si la posición sale de otro método.")
    puntos = []
    for s in a.esquina:
        try:
            pixeles, _, sitio = s.rpartition(":")
            pares = [tuple(float(v) for v in p.split(",")) for p in pixeles.split()]
            if len(pares) != 2 or any(len(p) != 2 for p in pares):
                raise ValueError
        except ValueError:
            raise ErrorUso(f"Esquina no válida «{s}». Usa «x1,y1 x2,y2: lat,lon».")
        puntos.append((_lat_lon(sitio), pares))
    with Expediente.editar(a.caso) as e:
        if not a.ref.startswith("E"):
            raise ErrorUso("La cámara se calcula sobre un original (E1).")
        c = plano.calcular(*imagen.tamano(e.ruta(e.evidencia(a.ref))), puntos, a.horizonte)
        e.fijar_camara(a.ref, c)
    print(f"Cámara de {a.ref}: {c['lat']},{c['lon']} · margen {c['margen_m']} m\n"
          f"Mira a {c['rumbo']:g}° (±{c['margen_rumbo']}°) · ángulo {c['angulo']:g}° · {c['esquinas']} esquinas")


def _pares(textos, error):
    try:
        pares = [tuple(float(v) for v in p.split(",")) for p in textos]
        if any(len(p) != 2 or not all(map(math.isfinite, p)) for p in pares):
            raise ValueError
        return pares
    except ValueError:
        raise ErrorUso(error)


TRAZO_CAMINO = ("encaja", "encaja", "dudoso", "no encaja", "no encaja")


def _foto_y_linea(a):
    """Comprueba el permiso y lee lo que comparten las dos órdenes que comparan montañas."""
    e = Expediente.abrir(a.caso)
    p = e.evidencia(a.ref)
    if not a.ref.startswith("E"):
        raise ErrorUso("La línea se mide sobre un original (E1).")
    if not e.permite_modelo(p):
        raise ErrorUso(f"{a.ref} no tiene permiso de envío al modelo. No se crea ninguna imagen con ella.")
    ancho, alto = imagen.tamano(e.ruta(p))
    linea = _pares(a.linea.split(), "Escribe la línea como «x,y x,y x,y…», en píxeles del original.")
    if any(not (0 <= x <= ancho and 0 <= y <= alto) for x, y in linea):
        raise ErrorUso(f"La línea se sale de la foto, que mide {ancho}x{alto}.")
    utiles = {x for x, y in linea if y > 0}     # Los que se salen por arriba no dicen a qué altura está la montaña
    if len(utiles) < 8 or max(utiles) - min(utiles) < ancho / 3:
        raise ErrorUso("Hacen falta al menos ocho puntos de la línea, repartidos por un tercio del ancho o más.")
    if a.angulo is not None and not 5 <= a.angulo <= 100:
        raise ErrorUso("El ángulo va de 5 a 100 grados.")
    conocidos = []
    for s in a.conocido or []:
        pixel, _, sitio = s.partition(":")
        conocidos.append((*_pares([pixel], f"Punto no válido «{s}». Usa «x,y: lat,lon».")[0], *_lat_lon(sitio)))
    camino = _pares((a.camino or "").split(), "Escribe el camino como «x,y x,y x,y…», en píxeles del original.")
    return e, p, (ancho, alto), linea, conocidos, camino


def _centro(a, ancho, alto):
    if not a.centro:
        return None
    x, y = _pares([a.centro], "Escribe el centro como --centro=x,y, en píxeles.")[0]
    if not (-3 * ancho < x < 4 * ancho and -3 * alto < y < 4 * alto):
        raise ErrorUso("Ese centro queda demasiado lejos de la foto.")
    return x, y


def _zona(texto):
    if not texto:
        return None
    try:
        o, s, e, n = (float(v) for v in texto.split(","))
        if not (-180 <= o < e <= 180 and -84 <= s < n <= 84):
            raise ValueError
    except ValueError:
        raise ErrorUso("Escribe la zona como --zona=oeste,sur,este,norte.")
    return o, s, e, n


def _hallados(a):
    """Los sitios que propuso la última búsqueda en ese caso."""
    import region
    try:
        hecho = json.loads((Expediente.abrir(a.caso).carpeta / "region.json").read_text("utf-8"))["bloques"]
    except (OSError, ValueError, KeyError):
        hecho = {}
    sitios = region.separar([r for b in hecho.values() for r in b["sitios"]], region.REPASABLES)
    if not sitios:
        raise ErrorUso("Antes de --repaso hay que hacer la búsqueda en la región.")
    return sitios


def _metros(r):
    """Lo que se desvía la montaña calculada, en metros sobre el terreno."""
    return r["error"] / r["camara"][1] * sum(r["cresta_m"]) / 2


def buscar_region(a):
    import cumbres
    import region
    zona = _zona(a.zona)
    if a.descargas and a.repaso:
        sitios = _hallados(a)
        print("Relieve de 10 m o mejor para repasar cada sitio, todo en una carpeta nueva y en grados. De cuatro en cuatro como mucho.")
        for n, r in enumerate(sitios, 1):
            o, s, e, u = region.caja(r)
            espana = -18.3 < o < -13.3 and 27.5 < s < 29.5 or -9.4 < o < 4.4 and 35.9 < s < 43.9
            print(f"fino_{n:02d}.tif  " + (
                "https://servicios.idee.es/wcs-inspire/mdt?service=WCS&version=2.0.1&request=GetCoverage&coverageId=Elevacion4258_5"
                f"&subset=Lat({s},{u})&subset=Long({o},{e})&format=image/tiff" if espana else f"oeste,sur,este,norte = {o},{s},{e},{u}"))
        return
    if a.descargas:
        if not zona:
            raise ErrorUso("Con --descargas hace falta --zona.")
        relieve, mapas = region.descargas(zona)
        print("Relieve, todo en la misma carpeta. Si alguno no existe, es mar:")
        print("\n".join(relieve))
        print("\nCaminos, en otra carpeta. Lo más rápido es el extracto de esa región o país, de un solo archivo: busca su «gpkg» en\n"
              "https://download.geofabrik.de/index-v1-nogeom.json y descomprímelo. Si no lo hay, pide estos trozos uno a uno,\n"
              "comprimidos (curl --compressed), en https://overpass-api.de/api/interpreter con data=")
        print("\n".join(f"{n}  {q}" for n, q in mapas))
        return
    if not (a.linea and a.relieve and a.mapa):
        raise ErrorUso("Hacen falta --linea, --relieve y --mapa. Con --descargas y --zona se ve qué bajar.")
    e, p, (ancho, alto), linea, _, _ = _foto_y_linea(a)
    centro, verticales = _centro(a, ancho, alto), []
    for v in a.vertical or []:
        q = _pares(v.split(), "Escribe cada vertical como «x1,y1 x2,y2», en píxeles del original.")
        if len(q) != 2 or math.dist(*q) < 20:
            raise ErrorUso("Cada vertical son dos puntos separados al menos 20 píxeles.")
        verticales.append(q)
    if len(verticales) == 1:
        raise ErrorUso("Hacen falta dos verticales o más, en lados distintos de la foto.")
    sol = _pares([a.sol], "Escribe el Sol como --sol=x,y, en píxeles.")[0] if a.sol else None
    altitud = _pares([a.altitud], "Escribe la altitud como --altitud=mínima,máxima.")[0] if a.altitud else (-50, 9000)
    if not 20 <= a.cada <= 500 or not 2 <= a.alcance <= 60:
        raise ErrorUso("--cada va de 20 a 500 metros y --alcance, de 2 a 60 kilómetros.")
    if not 0 <= a.minimo < a.alcance * 500:
        raise ErrorUso("--minimo va en metros y no puede pasar de la mitad de --alcance.")
    mapas = [x for r in map(Path, a.mapa) for x in (sorted(q for t in ("json", "osm", "gpkg") for q in r.glob(f"*.{t}")) if r.is_dir() else [r])]
    tipos = {"senderos": cumbres.SENDEROS, "carreteras": cumbres.CARRETERAS}.get(a.solo, cumbres.SENDEROS | cumbres.CARRETERAS)
    vias, mosaico = {}, region.Mosaico(a.relieve)
    for m in mapas:
        for v in plano.leer(m, zona or mosaico.limites()):
            if v["tags"].get("highway") in tipos and len(v["geometry"]) > 1:
                g = v["geometry"]
                vias[g[0]["lat"], g[0]["lon"], g[-1]["lat"], g[-1]["lon"], len(g)] = g      # Una vía puede venir en dos archivos
    barrido = region.Barrido(ancho, alto, linea, centro, a.angulo, verticales, sol, a.alcance * 1000, a.minimo)
    if verticales:
        f = math.sqrt(math.prod(barrido.focales))
        giros, cabeceos = zip(*((math.degrees(g), math.degrees(math.atan(f * j))) for g, j in barrido.fugas))
        print("Según las verticales, la cámara mira " + " o ".join(
            f"{abs(x):.0f}° hacia {'arriba' if x >= 0 else 'abajo'}, ladeada {abs(g):.0f}°" for g, x in zip(giros, cabeceos)) + ".")
        if max(cabeceos) - min(cabeceos) > 5 or max(map(abs, giros)) > 8:
            print("Aviso: las verticales no se ponen de acuerdo. Si son troncos, pueden estar torcidos: repite también sin ellas.")
    if a.repaso:
        antes = _hallados(a)
        finos = region.repasar(barrido, mosaico, list(vias.values()), antes)
        print(f"Repasados {sum(r is not None for r in finos)} de {len(antes)} sitios con relieve fino.")
        todos = [r for r in finos if r]
        if not todos:
            raise ErrorUso("Ningún sitio tiene relieve de 10 m o mejor en esa carpeta. Con --descargas --repaso se ve qué bajar.")
    else:
        todos, probados = region.barrer(barrido, mosaico, list(vias.values()), e.carpeta, zona, a.cada, altitud)
        print(f"Probados {probados} puntos, uno cada {a.cada} m y cada {a.cada / 2:g} m junto a los mejores, con {len(barrido.camaras)} cámaras.")
    sitios = region.separar(todos, 12)
    if not sitios:
        raise ErrorUso("Ningún punto encaja con lo que se ha indicado.")
    for n, r in enumerate(sitios, 1):
        print(f"{n}. {r['lat']:.5f},{r['lon']:.5f} · error {r['error']:.1f} px, unos {_metros(r):.0f} m · mira a {r['rumbo']:g}° · "
              f"abarca {r['angulo']:g}° · cumbres a {r['cresta_m'][0] / 1000:.1f}-{r['cresta_m'][1] / 1000:.1f} km")
    parecidos = [r for r in sitios if r["error"] <= sitios[0]["error"] * cumbres.CASI_IGUAL]
    print(f"{len(parecidos)} de estos sitios encajan casi igual. El orden solo dice por cuál empezar a mirar.")
    if not a.repaso:
        print("Esta lista no descarta la región, aunque ninguno encaje bien: con relieve grueso, el sitio cierto también se desvía varios "
              "metros.\nSiguiente paso, antes de probar otra región: repasarlos con relieve fino. Con --descargas --repaso se ve qué bajar.")
    elif len(sitios) > 1:
        print(f"El primero se desvía {sitios[1]['error'] / max(sitios[0]['error'], .1):.1f} veces menos que el siguiente."
              + ("" if len(parecidos) == 1 else " No basta para elegir."))
    pares = []
    for r in sitios[:4]:
        g = a.alcance * 1000 / cumbres.KY
        k = g / math.cos(math.radians(r["lat"]))
        rel = mosaico.trozo(r["lon"] - k, r["lat"] - g, r["lon"] + k, r["lat"] + g)
        pares.append((barrido.buscador(rel), r))
    destino = e.carpeta / ("region-fino.png" if a.repaso else "region.png")
    cumbres.comprobar(e.ruta(p), destino, pares)
    print(f"Creado: {destino}\nEs una propuesta, no una prueba. Descarta los que no cuadren con la foto y sigue con «cumbres» o "
          "«afinar» y mejor relieve en los que queden.")


def buscar_cumbres(a):
    import cumbres  # Necesita NumPy. El resto del programa funciona sin él.
    e, p, (ancho, alto), linea, conocidos, camino = _foto_y_linea(a)
    zona = _zona(a.zona)
    relieve = cumbres.Relieve(a.relieve)
    elementos = plano.leer(a.mapa, zona or relieve.limites())
    lista, densa, cada, fino = cumbres.puntos(elementos, relieve, a.solo, zona)
    if camino and relieve.celda > cumbres.FINO:
        raise ErrorUso("Para comparar el camino hace falta relieve de 10 m o mejor. Búscalo primero sin --camino.")
    b = cumbres.Buscador(relieve, ancho, alto, linea, conocidos, a.angulo, camino, elementos, _centro(a, ancho, alto))
    finos = cumbres.buscar(b, lista, densa, cada)
    sitios = cumbres.agrupar(relieve, finos, max(60, 2.5 * fino))
    iguales, lejos = cumbres.duda(relieve, finos)
    print(f"Probados {len(lista)} puntos, uno cada {cada} m y cada {fino} m junto a los mejores, con relieve de {relieve.celda:.0f} m.")
    for n, r in enumerate(sitios, 1):
        print(f"{n}. {r['lat']:.5f},{r['lon']:.5f} · error {r['error']:.0f} px"
              + (f" (cumbres {r['cumbres']:.0f}, camino {TRAZO_CAMINO[min(4, int(r['camino']))]})" if camino else "")
              + f" · mira a {r['rumbo']:g}° · "
              f"abarca {r['angulo']:g}° · cumbres a {r['cresta_m'][0] / 1000:.1f}-{r['cresta_m'][1] / 1000:.1f} km")
    print(f"Encajan casi igual que el primero {len(iguales)} puntos de los {len(finos)} mirados a fondo. "
          f"El más apartado está a {lejos:.0f} m.")
    if len(iguales) > len(finos) / 2:
        print("Son tantos que puede haber otros iguales, y más lejos, entre los que no se miraron a fondo.")
    if lejos > 1000:
        print("La línea de cumbres no basta para elegir: comprueba todos los sitios con rocas, casas o caminos de la foto.")
    else:
        print(f"El margen no puede ser menor de {max(lejos, fino):.0f} m mientras no los separes con otra pista.")
    _avisar_alcance(cumbres.alcance(relieve, sitios[0]))
    destino = e.carpeta / "cumbres.png"
    cumbres.comprobar(e.ruta(p), destino, [(b, r) for r in sitios[:4]])
    print(f"Creado: {destino}\nEs una propuesta, no una prueba: abre la imagen y compara la línea roja"
          + (" y los caminos amarillos con los de la foto." if relieve.celda <= cumbres.FINO else
             ". Repite con relieve de 5 m y una zona pequeña para afinar y ver los caminos."))


def _avisar_alcance(metros):
    if metros < 15000:
        print(f"Aviso: en esa dirección el relieve se acaba a {metros / 1000:.1f} km. Si hay montañas detrás, "
              "descarga una zona mayor.")


def afinar_punto(a):
    import afinar
    import cumbres
    e, p, (ancho, alto), linea, conocidos, camino = _foto_y_linea(a)
    laderas = [_pares(x.split(), "Escribe la ladera como «x,y x,y x,y…», en píxeles del original.") for x in a.ladera or []]
    if any(len(x) < 4 for x in laderas):
        raise ErrorUso("Cada ladera necesita al menos cuatro puntos.")
    if not 30 <= a.radio <= 1000:
        raise ErrorUso("El radio va de 30 a 1000 metros.")
    if camino and not a.mapa:
        raise ErrorUso("Para comparar el camino hace falta --mapa.")
    relieve, (lat, lon) = cumbres.Relieve(a.relieve), _lat_lon(a.desde)
    if relieve.celda > cumbres.FINO:
        raise ErrorUso("Para afinar hace falta relieve de 10 m o mejor.")
    if not relieve.dentro(lat, lon):
        raise ErrorUso("El punto de partida cae fuera del relieve.")
    b = cumbres.Buscador(relieve, ancho, alto, linea, conocidos, a.angulo, camino, plano.leer(a.mapa, relieve.limites()) if a.mapa else (),
                         _centro(a, ancho, alto))
    d = afinar.Afinador(b, laderas)
    s = afinar.afinar(d, lat, lon, a.radio)
    m = s["mejor"]
    print(f"Mejor punto: {m['lat']:.5f},{m['lon']:.5f} · mira a {m['rumbo']:g}° · abarca {m['angulo']:g}°")
    print("Lo que falla cada pista, en píxeles: " + ", ".join(
        f"{n} {v:.0f}" for n, v in zip(["cumbres", *d.pistas], m["partes"])) + ".")
    for x in s["casos"]:
        print(f"- {x['prueba']}: el mejor se mueve {x['se_mueve']:.0f} m y hay puntos posibles hasta a {x['alcance']:.0f} m")
    tope = afinar.admite(ancho, alto)
    malas = [n for n, v in zip(["cumbres", *d.pistas], m["partes"]) if v > tope]
    if malas:
        print(f"Aviso: no encaja {', '.join(malas)}: falla más de {tope:.0f} píxeles, el triple de lo normal al trazar a ojo. "
              "Revisa si está mal reconocido o mal trazado.")
    _avisar_alcance(cumbres.alcance(relieve, m))
    if s["borde"] and not d.pistas:
        print(f"Margen: más de {s['margen']} m. Con la línea de cumbres sola no se puede cerrar, aunque subas --radio: "
              "añade una pista cercana con --ladera, --conocido o --camino.")
    elif s["borde"]:
        print(f"Margen: más de {s['margen']} m. Los puntos posibles llegan al borde: añade una pista cercana, o repite con más --radio o más relieve.")
    else:
        print(f"Margen: {s['margen']} m, en el peor caso. No declares menos.")
    datos = {"foto": a.ref, "relieve": ex.sha256(a.relieve), "mapa": ex.sha256(a.mapa) if a.mapa else None, "linea": linea, "conocidos": conocidos,
             "laderas": laderas, "centro": _centro(a, ancho, alto),
             "camino": camino, "angulo": a.angulo, "desde": [lat, lon], "radio": a.radio,
             "resultado": {k: m[k] for k in ("lat", "lon", "rumbo", "angulo", "camara")},
             "margen": s["margen"], "toca_el_borde": s["borde"],
             "pruebas": [{k: x[k] for k in ("prueba", "lat", "lon", "se_mueve", "alcance")} for x in s["casos"]],
             "trazos": afinar.trazos(d, s)}
    (e.carpeta / "afinar.json").write_text(json.dumps(datos, ensure_ascii=False, indent=1), encoding="utf-8")
    afinar.pintar(imagen.orientada(e.ruta(p)), datos["trazos"], s["margen"]).save(e.carpeta / "afinar.png")
    print(f"Creado: {e.carpeta / 'afinar.png'}\nLos datos quedan en afinar.json para poder repetirlo. "
          "Es un cálculo propio, no otra fuente: abre la imagen y compárala.")


def situar(a):
    with Expediente.editar(a.caso) as e:
        m = e.pieza(a.ref)
        if a.coordenadas and a.lejos:
            raise ErrorUso("Usa --coordenadas o --lejos, no las dos.")
        if a.coordenadas:
            lat, lon = _lat_lon(a.coordenadas)
            e.situar(a.ref, lat, lon, "a mano")
            print(f"{a.ref} situada a mano.")
            return
        cam = e.datos.get("camaras", {}).get(m.get("evidencia"))
        if a.lejos:
            if not cam:
                raise ErrorUso("Para señalar una dirección hace falta la cámara calculada.")
            e.situar(a.ref, None, None, "lejos")
            print(f"{a.ref} queda más allá del plano. Se dibujará solo su dirección.")
            return
        if not cam or not a.mapa:
            raise ErrorUso("Hace falta la cámara calculada y --mapa, o bien --coordenadas.")
        e.marca_visible(a.ref)
        lat, lon, d = plano.situar(cam, plano.leer(a.mapa), *plano.centro(m))
        e.situar(a.ref, lat, lon, "camara")
    print(f"{a.ref} situada en {lat},{lon}, a unos {d} m de la cámara.")


def hacer_visual(a):
    import visual  # Necesita PyMuPDF. El resto del programa funciona sin él.
    aerea = visual.leer_aerea(a.aerea, a.limites, a.credito_aerea) if a.aerea or a.limites else None
    if aerea:
        print(f"La foto aérea se cita así: {aerea[2]}")
    e = Expediente.abrir(a.caso)
    for ruta in visual.generar(e, a.imagen, a.titulo, a.subtitulo, a.mapa, a.hito, aerea):
        print(f"Creado: {ruta}")
    if motivo := visual.comprobacion(e, a.imagen)[1]:
        print(f"Aviso: el informe no lleva la comprobación de «afinar» porque {motivo}.")


def revisar(a):
    if a.sin_contra and a.contra:
        raise ErrorUso("Usa --contra o --sin-contra, no las dos. Las objeciones que indiques ya sustituyen a las anteriores.")
    with Expediente.editar(a.caso) as e:
        e.modelo = a.modelo
        r = e.revisar(a.ref, a.motivo, a.dictamen, a.texto, a.apoya,
                      [] if a.sin_contra else a.contra, a.cambiaria, _punto(a), a.contexto)
    _mostrar(r)
    if r["versiones"][-2]["punto"] and not r["versiones"][-1]["punto"]:
        print("Aviso: esta versión queda sin coordenadas. Si siguen valiendo, repítelas al revisar.")


def segunda_revision(a):
    with Expediente.editar(a.caso) as e:
        e.modelo = a.modelo
        r = e.segunda_revision(a.ref, a.veredicto, a.impresion, a.motivo, a.cita, a.alternativa)
    print(f"{a.ref} · versión {r['version']} · revisada por {r['modelo']} · {r['veredicto']}")


def pendiente(a):
    with Expediente.editar(a.caso) as e:
        p = e.pendiente(a.texto)
    print(f"{p['id']} anotado.")


def resolver(a):
    with Expediente.editar(a.caso) as e:
        e.resolver(a.ref, a.nota)
    print(f"{a.ref} resuelto.")


def estado(a):
    with Expediente.editar(a.caso) as e:
        e.cambiar_estado(a.estado)
    print(f"{e.datos['id']} · {a.estado}")


def retomar(a):
    e = Expediente.abrir(a.caso)
    print(informe.redactar(e))
    print("## Para continuar\n")
    print(f"Carpeta: {e.carpeta}")
    for p in e.datos["evidencias"]:
        print(f"{p['id']}: envío al modelo {'permitido' if p['permiso_modelo'] else 'no permitido'}, "
              f"{'inspeccionada' if p['inspeccion'] else 'sin inspeccionar'}")
    print("Últimas acciones:")
    for h in e.datos["historial"][-8:]:
        print(f"- {h['fecha']} {h['accion']} {h['ref']}")


def hacer_informe(a):
    e = Expediente.abrir(a.caso)
    ruta = e.carpeta / "informe.md"
    ruta.write_text(informe.redactar(e), "utf-8", newline="\n")
    print(f"Informe: {ruta}")


def verificar(a):
    fallos = Expediente.abrir(a.caso).verificar()
    print("\n".join(fallos) or "Integridad correcta.")
    return 1 if fallos else 0


def buscar(a):
    aguja, n = a.texto.casefold(), 0
    for c in ex.carpetas():
        d = Expediente(c).datos
        partes = [("caso", d["titulo"] + " " + d["pregunta"])]
        partes += [(x["id"], x["nombre"] + " " + x["origen"]) for x in d["evidencias"]]
        partes += [(x["id"], " ".join((x["titulo"], x["dice"], x["url"] or ""))) for x in d["fuentes"]]
        partes += [(x["id"], v["texto"]) for x in d["afirmaciones"] for v in x["versiones"][-1:]]
        partes += [(x["id"], x["texto"]) for x in d["pendientes"] + d.get("hipotesis", [])]
        for ref, t in partes:
            if aguja in t.casefold():
                print(f"{d['id']} · {ref} · {' '.join(t.split())[:160]}")
                n += 1
    if not n:
        print("Sin resultados.")


def construir():
    p = argparse.ArgumentParser(prog="osint", description="Expedientes OSINT locales. No usa la red.")
    sub = p.add_subparsers(dest="orden", required=True)

    def orden(nombre, funcion, ayuda, *args):
        s = sub.add_parser(nombre, help=ayuda, description=ayuda)
        s.set_defaults(funcion=funcion)
        for x in args:
            s.add_argument(x)
        return s

    s = orden("nuevo", nuevo, "Crear un expediente", "titulo")
    s.add_argument("--pregunta", required=True)
    s = orden("lista", lista, "Ver los expedientes abiertos")
    s.add_argument("--todos", action="store_true", help="incluir los cerrados")
    s = orden("incorporar", incorporar, "Guardar un original con su huella", "caso", "archivo")
    s.add_argument("--origen", required=True, help="de dónde sale el archivo")
    s.add_argument("--permiso-modelo", choices=("si", "no"), required=True,
                   help="si el usuario permite mostrarlo al modelo remoto")
    s.add_argument("--deriva-de", help="E1 o F1 si procede del mismo original")
    orden("inspeccionar", inspeccionar, "Leer los metadatos de una imagen", "caso", "ref")
    s = orden("ver", ver, "Crear una copia sin metadatos para examinarla", "caso", "ref")
    s.add_argument("--recorte", help="x,y,ancho,alto sobre la imagen ya orientada")
    s = orden("fuente", fuente, "Registrar una fuente web o un cálculo propio", "caso")
    s.add_argument("--url", help="obligatoria salvo con --calculo-propio")
    s.add_argument("--titulo", required=True)
    s.add_argument("--dice", required=True, help="qué aporta exactamente")
    s.add_argument("--publicada")
    s.add_argument("--deriva-de", help="E1 o F1 del que procede")
    s.add_argument("--calculo-propio", action="store_true", help="resultado de un cálculo nuestro sobre el material")
    orden("siguiente", siguiente, "Ver qué pasos del método faltan y la orden que toca", "caso")
    s = orden("hipotesis", hipotesis, "Anotar una respuesta posible", "caso", "texto")
    s.add_argument("--distingue", required=True, help="qué rasgo la separa de las demás")
    s.add_argument("--dimension", choices=ex.DIMENSIONES, default="lugar")
    s = orden("descartar", descartar, "Descartar una hipótesis con pruebas", "caso", "ref")
    s.add_argument("--cita", action="append", required=True, help="«F1: qué la desmiente». Se puede repetir")
    s = orden("reabrir", reabrir, "Recuperar una hipótesis descartada", "caso", "ref")
    s.add_argument("--motivo", required=True)
    s = orden("resultado", resultado, "Anotar si un dictamen acertó, cuando se sabe la verdad", "caso", "ref")
    s.add_argument("--acierto", choices=ex.ACIERTOS, required=True)
    s.add_argument("--segun", choices=ex.SEGUN, required=True, help="quién lo confirma")
    s.add_argument("--nota", required=True, help="cómo se sabe")
    s.add_argument("--version", type=int, help="versión que se juzga. Por defecto, la última")
    s.add_argument("--coordenadas", help="punto real, con --coordenadas=lat,lon")
    orden("examen", preparar_examen, "Preparar las fotos del examen, sin GPS, fecha ni nombre")
    s = orden("evaluar", evaluar, "Resumir aciertos y fallos de todos los casos")
    s.add_argument("--json", action="store_true")
    for nombre, funcion, ayuda in (("afirmar", afirmar, "Emitir un dictamen"),
                                   ("revisar", revisar, "Corregir un dictamen conservando el anterior")):
        s = orden(nombre, funcion, ayuda, "caso")
        if nombre == "afirmar":
            s.add_argument("--dimension", choices=ex.DIMENSIONES, required=True)
        else:
            s.add_argument("ref")
            s.add_argument("--motivo", required=True)
            s.add_argument("--sin-contra", action="store_true", help="retirar las objeciones anteriores")
        s.add_argument("--dictamen", choices=ex.DICTAMENES, required=True)
        s.add_argument("--texto", required=nombre == "afirmar")
        s.add_argument("--cambiaria", required=nombre == "afirmar", help="qué dato cambiaría la conclusión")
        s.add_argument("--modelo", help="nombre del modelo que dictamina, para comparar resultados")
        s.add_argument("--apoya", action="append", help="prueba: «E1: qué se observa y dónde». Se puede repetir. Al revisar sustituye a las anteriores")
        s.add_argument("--contexto", action="append", help="igual, para lo que enmarca y no prueba")
        s.add_argument("--contra", action="append", help="igual, para las objeciones")
        s.add_argument("--coordenadas", help="usa --coordenadas=lat,lon")
        s.add_argument("--radio", type=float, help="incertidumbre en metros")
        s.add_argument("--punto", choices=ex.TIPOS_PUNTO, help="qué señalan las coordenadas")
    s = orden("segunda-revision", segunda_revision, "Anotar si otro modelo ha podido tumbar un dictamen", "caso", "ref")
    s.add_argument("--veredicto", choices=ex.VEREDICTOS, required=True)
    s.add_argument("--impresion", required=True, help="qué creyó al ver la foto, antes de leer el dictamen")
    s.add_argument("--motivo", required=True, help="qué ha comprobado y por qué aguanta o cae")
    s.add_argument("--cita", action="append", help="«E1: qué no encaja». Obligatoria salvo si se sostiene")
    s.add_argument("--alternativa", help="el sitio que encaja mejor, si lo hay")
    s.add_argument("--modelo", help="nombre del modelo que revisa. Tiene que ser otro")
    s = orden("marcar", marcar, "Señalar algo en la imagen para el informe visual", "caso", "ref")
    s.add_argument("--tipo", choices=tuple(ex.TIPOS_MARCA), required=True)
    s.add_argument("--coords", required=True,
                   help="píxeles: caja y tapar x,y,ancho,alto · linea x1,y1,x2,y2 · punto x,y")
    s.add_argument("--titulo", default="")
    s.add_argument("--detalle", default="", help="una frase corta")
    s.add_argument("--ampliar", action="store_true", help="mostrar además esa caja ampliada")
    s = orden("referencia", referencia, "Poner una foto con licencia libre junto a la ampliación de una marca", "caso", "archivo")
    s.add_argument("--marca", required=True, help="M1, creada con --ampliar")
    s.add_argument("--fuente", required=True, help="F1, la página de donde sale")
    s.add_argument("--autor", required=True)
    s.add_argument("--licencia", required=True, help="CC0, CC BY 4.0, CC BY-SA 4.0, Dominio público o Propia")
    s.add_argument("--recorte", help="x,y,ancho,alto para enseñar lo mismo que la ampliación")
    orden("desmarcar", desmarcar, "Retirar una marca", "caso", "ref")
    s = orden("plano", hacer_plano, "Dibujar los edificios de una zona con sus esquinas numeradas", "caso")
    s.add_argument("--mapa", required=True, help="archivo .osm o JSON de OpenStreetMap ya descargado")
    s.add_argument("--centro", required=True, help="usa --centro=lat,lon")
    s.add_argument("--radio", type=float, default=60)
    s = orden("camara", camara, "Calcular desde dónde y hacia dónde se hizo la foto", "caso", "ref")
    s.add_argument("--esquina", action="append",
                   help="«x1,y1 x2,y2: lat,lon». Dos píxeles, alto y bajo, de la misma esquina vertical. Mínimo cuatro")
    s.add_argument("--horizonte", type=float, help="altura en píxeles del horizonte, si se aprecia")
    s.add_argument("--fija", help="sin edificios: posición hallada por otro método, con --fija=lat,lon")
    s.add_argument("--rumbo", type=float, help="con --fija: grados desde el norte hacia los que mira")
    s.add_argument("--angulo", type=float, help="con --fija: grados que abarca a lo ancho")
    s.add_argument("--margen", type=float, help="con --fija: incertidumbre en metros")
    s.add_argument("--metodo", help="con --fija: cómo se ha hallado, en una frase corta")
    centro = "píxel del centro de la foto entera, con --centro=x,y, si es un recorte. Puede caer fuera"
    s = orden("region", buscar_region, "Buscar en una región grande desde dónde se ve la línea de montañas", "caso", "ref")
    s.add_argument("--descargas", action="store_true", help="solo dice qué relieve y caminos bajar para --zona")
    s.add_argument("--repaso", action="store_true", help="vuelve a mirar los sitios hallados, ahora con relieve de 10 m o mejor")
    s.add_argument("--zona", help="límites de la búsqueda, con --zona=oeste,sur,este,norte")
    s.add_argument("--relieve", action="append", help="GeoTIFF o carpeta con varios. Se puede repetir")
    s.add_argument("--mapa", action="append", help="caminos de OpenStreetMap: .osm, JSON, .gpkg de Geofabrik o una carpeta. Se puede repetir")
    s.add_argument("--linea", help="«x,y x,y…» en píxeles, siguiendo las cumbres contra el cielo")
    s.add_argument("--vertical", action="append",
                   help="«x1,y1 x2,y2» de algo vertical: esquina, poste, tronco. Dos o más dan la inclinación de la cámara")
    s.add_argument("--centro", help=centro)
    s.add_argument("--angulo", type=float, help="grados que abarca la foto a lo ancho, si se sabe")
    s.add_argument("--sol", help="píxel del Sol, si sale en la foto, con --sol=x,y")
    s.add_argument("--minimo", type=float, default=0, help="metros a los que está, como poco, la montaña de la foto. Quita muchos falsos")
    s.add_argument("--altitud", help="solo caminos entre dos altitudes, con --altitud=mínima,máxima")
    s.add_argument("--solo", choices=("senderos", "carreteras"))
    s.add_argument("--cada", type=int, default=120, help="metros entre los puntos que se prueban. Junto a los mejores, la mitad")
    s.add_argument("--alcance", type=float, default=20, help="kilómetros hasta los que se buscan montañas")
    s.set_defaults(conocido=None, camino=None)
    s = orden("cumbres", buscar_cumbres, "Buscar desde qué camino se ve la línea de montañas de la foto", "caso", "ref")
    s.add_argument("--relieve", required=True, help="GeoTIFF del terreno ya descargado, en grados")
    s.add_argument("--mapa", required=True, help="caminos de la zona: .osm, JSON de OpenStreetMap con geometría o .gpkg de Geofabrik")
    s.add_argument("--linea", required=True,
                   help="«x,y x,y…» en píxeles, siguiendo las cumbres contra el cielo. Usa y=0 donde se salgan por arriba")
    s.add_argument("--conocido", action="append", help="«x,y: lat,lon» de algo reconocido: una torre, una casa")
    s.add_argument("--camino", help="«x,y x,y…» por el centro del camino que se ve en la foto. Separa puntos casi iguales")
    s.add_argument("--angulo", type=float, help="grados que abarca la foto a lo ancho, si se sabe")
    s.add_argument("--solo", choices=("senderos", "carreteras"))
    s.add_argument("--zona", help="limita los puntos con --zona=oeste,sur,este,norte. El relieve puede ser mayor")
    s.add_argument("--centro", help=centro)
    s = orden("afinar", afinar_punto, "Afinar el punto de la cámara en un sitio ya identificado y medir su margen", "caso", "ref")
    s.add_argument("--relieve", required=True, help="GeoTIFF del terreno, de 10 m o mejor")
    s.add_argument("--linea", required=True, help="«x,y x,y…» en píxeles, siguiendo las cumbres contra el cielo")
    s.add_argument("--desde", required=True, help="punto de partida, con --desde=lat,lon")
    s.add_argument("--radio", type=float, default=150, help="metros que se miran alrededor")
    s.add_argument("--conocido", action="append", help="«x,y: lat,lon» de algo reconocido. Se puede repetir")
    s.add_argument("--ladera", action="append",
                   help="«x,y x,y…» por el borde de una ladera cercana contra lo que tiene detrás. Se puede repetir")
    s.add_argument("--camino", help="«x,y x,y…» por el centro del camino que se ve en la foto")
    s.add_argument("--mapa", help="caminos de la zona, solo con --camino")
    s.add_argument("--centro", help=centro)
    s.add_argument("--angulo", type=float, help="grados que abarca la foto a lo ancho, si se sabe")
    s = orden("situar", situar, "Colocar una marca en el plano", "caso", "ref")
    s.add_argument("--mapa", help="busca la primera fachada en la dirección de la marca")
    s.add_argument("--coordenadas", help="o a mano, con --coordenadas=lat,lon")
    s.add_argument("--lejos", action="store_true", help="o solo su dirección, si queda más allá del plano")
    s = orden("informe-visual", hacer_visual, "Crear el informe en PDF y la imagen para redes", "caso")
    s.add_argument("--imagen", default="E1")
    s.add_argument("--titulo", required=True)
    s.add_argument("--subtitulo", default="")
    s.add_argument("--mapa", help="archivo .osm o JSON de OpenStreetMap ya descargado")
    s.add_argument("--hito", action="append", help="«Nombre: lat,lon» para situarlo en el croquis")
    s.add_argument("--aerea", help="ortofoto ya descargada, como fondo del plano de la cámara")
    s.add_argument("--credito-aerea", help="autor y licencia de la ortofoto, si no es la española PNOA")
    s.add_argument("--limites", help="los de la ortofoto, con --limites=oeste,sur,este,norte")
    orden("pendiente", pendiente, "Anotar algo por comprobar", "caso", "texto")
    s = orden("resolver", resolver, "Cerrar un pendiente", "caso", "ref")
    s.add_argument("--nota", required=True)
    s = orden("estado", estado, "Cambiar el estado del expediente", "caso")
    s.add_argument("estado", choices=ex.ESTADOS)
    orden("retomar", retomar, "Mostrar todo lo necesario para continuar", "caso")
    orden("informe", hacer_informe, "Escribir informe.md", "caso")
    orden("verificar", verificar, "Comprobar que los archivos no han cambiado", "caso")
    orden("buscar", buscar, "Buscar en todos los expedientes", "texto")
    return p


def main(argv=None):
    for flujo in (sys.stdout, sys.stderr):
        if hasattr(flujo, "reconfigure"):
            flujo.reconfigure(encoding="utf-8")
    a = construir().parse_args(argv)
    try:
        return a.funcion(a) or 0
    except ErrorUso as e:
        print(f"No se ha hecho: {e}", file=sys.stderr)
        return 2
    except MemoryError:
        print("No se ha hecho: el ordenador se ha quedado sin memoria. Cierra programas, o reduce la zona, y repite la orden.",
              file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
