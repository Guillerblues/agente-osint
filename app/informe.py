"""Resumen en Markdown de un expediente, con enlaces a las pruebas."""
from expediente import ahora

ETIQUETA = {"confirmado": "Confirmado", "alta": "Confianza alta", "media": "Confianza media",
            "baja": "Confianza baja", "indeterminado": "Indeterminado"}
VEREDICTO = {"se-sostiene": "se sostiene", "con-dudas": "se sostiene con dudas", "no-se-sostiene": "no se sostiene"}
ACIERTO = {"si": "acertó", "parcial": "acertó a medias", "no": "falló"}
DIMENSION = {"origen": "Origen", "lugar": "Lugar", "fecha": "Fecha", "autoria": "Autoría",
             "contexto": "Contexto"}
PUNTO = {"camara": "posición de la cámara", "objeto": "objeto fotografiado", "zona": "zona"}


def limpio(texto):
    """El texto externo no debe alterar la estructura ni ejecutar HTML."""
    t = " ".join(str(texto).split())
    for a, b in (("&", "&amp;"), ("<", "&lt;"), (">", "&gt;"), ("|", "\\|"), ("[", "\\["), ("]", "\\]")):
        t = t.replace(a, b)
    return t


def _enlace(exp, ref):
    x = exp.pieza(ref)
    destino = x["url"] if ref.startswith("F") else x["archivo"]
    return f"[{ref}](<{destino}>)" if destino else ref


def _citas(exp, citas):
    return [f"  - {_enlace(exp, c['ref'])}. {limpio(c['detalle'])}" for c in citas]


def redactar(exp):
    d = exp.datos
    s = [f"# {limpio(d['titulo'])}", "", f"**Pregunta.** {limpio(d['pregunta'])}", "",
         f"Expediente `{d['id']}` · {d['estado']} · informe del {ahora()}", "", "## Conclusiones", ""]
    if not d["afirmaciones"]:
        s += ["Todavía no hay dictámenes.", ""]
    for a in d["afirmaciones"]:
        v = a["versiones"][-1]
        s += [f"### {a['id']} · {DIMENSION[a['dimension']]} · {ETIQUETA[v['dictamen']]}", "",
              limpio(v["texto"]), ""]
        if v["punto"]:
            p = v["punto"]
            s += [f"- **Coordenadas ({PUNTO[p['tipo']]}).** {p['lat']}, {p['lon']} con un radio de "
                  f"{p['radio_m']:g} m. [Ver en el mapa](https://www.openstreetmap.org/?mlat={p['lat']}"
                  f"&mlon={p['lon']}#map=16/{p['lat']}/{p['lon']})"]
        if v["apoya"]:
            s += [f"- **A favor.** Orígenes independientes que lo prueban, según quien investiga: {len(v['origenes_independientes'])}"]
            s += _citas(exp, v["apoya"])
        if v.get("contexto"):
            s += ["- **Contexto.** No cuenta como prueba."] + _citas(exp, v["contexto"])
        if v["contra"]:
            s += ["- **En contra.**"] + _citas(exp, v["contra"])
        for r in a.get("revisiones", []):
            s += [f"- **Segunda revisión.** {limpio(r['modelo'])}, sobre la versión {r['version']} de "
                  f"{len(a['versiones'])}: {VEREDICTO[r['veredicto']]}. {limpio(r['motivo'])}",
                  f"  - Antes de leer el dictamen pensó: {limpio(r['impresion'])}"]
            s += [f"  - Propone: {limpio(r['alternativa'])}"] if r["alternativa"] else []
            s += _citas(exp, r["citas"])
        for r in a.get("resultados", []):
            s += [f"- **Comprobado después, según {r['segun']}.** La versión {r['version']} de {len(a['versiones'])} "
                  f"{ACIERTO[r['acierto']]}"
                  + (f", a {r['error_m']:g} m del punto real" if r["error_m"] is not None else "") + f". {limpio(r['nota'])}"]
        s += [f"- **Qué lo cambiaría.** {limpio(v['cambiaria'])}"]
        if len(a["versiones"]) > 1:
            s += ["- **Dictámenes anteriores.**"]
            s += [f"  - {ETIQUETA[w['dictamen']]} ({w['fecha']}): {limpio(w['texto'])}" for w in a["versiones"][:-1]]
            s += [f"  - Motivo del último cambio: {limpio(v['motivo'])}"]
        s += [""]
    if d.get("hipotesis"):
        s += ["## Hipótesis consideradas", ""]
        for h in d["hipotesis"]:
            s += [f"- {h['id']} · {h['estado']}. {limpio(h['texto'])}. La distingue: {limpio(h['distingue'])}"]
            s += _citas(exp, h["descarte"]["citas"]) if h["descarte"] else []
        s += [""]
    abiertos = [p for p in d["pendientes"] if not p["resuelto"]]
    s += ["## Qué queda abierto", ""]
    s += [f"- {p['id']}. {limpio(p['texto'])}" for p in abiertos] or ["Nada registrado."]
    s += ["", "## Material", "", "| Ref. | Archivo | Origen declarado | SHA-256 |", "|---|---|---|---|"]
    s += [f"| {_enlace(exp, e['id'])} | {limpio(e['nombre'])} | {limpio(e['origen'])} | `{e['sha256']}` |"
          for e in d["evidencias"]]
    if d["derivados"]:
        s += ["", "Copias derivadas: " + ", ".join(
            f"{_enlace(exp, x['id'])} ({x['operacion']['tipo']} de {x['padre']})" for x in d["derivados"]) + "."]
    if d["fuentes"]:
        hay_calculos = any(f.get("calculo_propio") for f in d["fuentes"])
        s += ["", "## Fuentes consultadas y cálculos" if hay_calculos else "## Fuentes consultadas", ""]
        for f in d["fuentes"]:
            ficha = ("Cálculo propio." if f.get("calculo_propio") else
                     f"Publicada: {limpio(f['publicada'] or 'sin determinar')}. Consultada: {f['consultada']}.")
            s += [f"- {_enlace(exp, f['id'])}. {limpio(f['titulo'])}. {limpio(f['dice']).rstrip('.')}. {ficha}"
                  + (f" Depende de {f['deriva_de']}." if f["deriva_de"] else "")]
    fallos = exp.verificar()
    s += ["", "## Límites", "",
          "- Integridad de los archivos: " + ("correcta." if not fallos else "; ".join(fallos) + "."),
          "- La independencia de los orígenes la declara quien investiga. El programa no la demuestra.",
          "- La segunda revisión es de otro modelo, no de una persona."
          if any(a.get("revisiones") for a in d["afirmaciones"]) else "- No consta una revisión independiente.", ""]
    return "\n".join(s)
