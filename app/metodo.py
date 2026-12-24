"""El método, igual para cualquier modelo: qué pasos faltan en un caso y cuánto se ha acertado.

Solo lee expedientes. Lo que impide un dictamen sin contraste está en expediente.py.
"""
from collections import defaultdict
from pathlib import Path
from statistics import median

import expediente as ex

MUESTRA_MINIMA = 30  # Por debajo, los recuentos orientan pero no miden la fiabilidad.
TEXTOS = {".txt", ".md", ".pdf", ".html", ".htm", ".csv", ".json", ".docx"}  # Ni se inspeccionan ni se miran con «ver»


def pasos(e):
    """Lista de (hecho, qué, orden sugerida), en el orden del método. «None» en hecho: no se puede hacer."""
    d, caso = e.datos, e.datos["id"]
    piezas = d["evidencias"]
    fotos = [x for x in piezas if Path(x["archivo"]).suffix.lower() not in TEXTOS]
    visibles = [x["id"] for x in fotos if x["permiso_modelo"]]
    copiadas = {x["padre"] for x in d["derivados"]}
    sin_inspeccionar = [x["id"] for x in fotos if not x["inspeccion"]]
    sin_ver = [r for r in visibles if r not in copiadas]
    lugares = e.hipotesis_de("lugar")
    abiertas = [h for h in lugares if h["estado"] == "abierta"]
    ultimo = {a["dimension"]: a["versiones"][-1] for a in d["afirmaciones"]}
    lugar, fecha = ultimo.get("lugar"), ultimo.get("fecha")
    del_lugar = [a for a in d["afirmaciones"] if a["dimension"] == "lugar"][-1:]
    ref = del_lugar[0]["id"] if del_lugar else "A1"
    revision = (del_lugar[0].get("revisiones") or [None])[-1] if del_lugar else None
    sin_lugar = bool(lugar) and lugar["dictamen"] == "indeterminado"
    prudente = bool(lugar) and lugar["dictamen"] not in ex.EXIGEN_CONTRASTE
    respondida = revision and (revision["veredicto"] == "se-sostiene"
                               or (prudente and revision["veredicto"] == "con-dudas")  # La duda ya consta
                               or len(del_lugar[0]["versiones"]) > revision["version"])
    return [
        (bool(piezas), "Guardar el original con su origen y su permiso",
         f'incorporar {caso} <archivo> --origen "..." --permiso-modelo si|no'),
        (bool(piezas) and not sin_inspeccionar, "Leer los metadatos",
         f"inspeccionar {caso} {(sin_inspeccionar or ['E1'])[0]}"),
        (None, "Mirar la foto: ninguna tiene permiso de envío. Pídelo, o sigue sin mirarla y dilo en el dictamen", "")
        if fotos and not visibles else
        (bool(piezas) and not sin_ver, "Mirar la copia sin metadatos",
         f"ver {caso} {(sin_ver or ['E1'])[0]}"),
        (len(lugares) >= 2, "Plantear al menos dos lugares posibles",
         f'hipotesis {caso} "..." --distingue "qué rasgo la separa de las demás"'),
        (any(not f.get("calculo_propio") for f in d["fuentes"]), "Contrastar con fuentes abiertas",
         f'fuente {caso} --url ... --titulo "..." --dice "..."'),
        ((len(lugares) >= 2 and len(abiertas) == 1) or prudente,
         "Descartar con pruebas hasta que quede una, o no pasar de confianza media",
         f'descartar {caso} {abiertas[-1]["id"] if abiertas else "H2"} --cita "F1: qué la desmiente"'),
        (bool(lugar), "Dictaminar el lugar", f"afirmar {caso} --dimension lugar ..."),
        (bool(fecha), "Dictaminar la fecha, aunque sea indeterminada", f"afirmar {caso} --dimension fecha ..."),
        (bool(lugar) and (bool(lugar["contra"]) or lugar["dictamen"] == "indeterminado"),
         "Anotar la objeción más seria al lugar", f'revisar {caso} {ref} --contra "..." --motivo "..."'),
        (bool(revision) or sin_lugar, "Que otro modelo intente tumbar el lugar. Si no hay otro disponible, pasa al informe, que lo dirá",
         f'segunda-revision {caso} {ref} --veredicto {"|".join(ex.VEREDICTOS)} --impresion "..." --motivo "..." --modelo otro'),
        (bool(respondida) or sin_lugar, "Responder a la segunda revisión, aunque se mantenga el dictamen",
         f'revisar {caso} {ref} --dictamen ... --motivo "..."'),
        ((e.carpeta / "informe.md").is_file(), "Escribir el informe", f"informe {caso}"),
        (any(a.get("resultados") for a in d["afirmaciones"]),
         "Preguntar al usuario si se ha acertado y anotarlo",
         f'resultado {caso} A1 --acierto si|parcial|no --segun usuario --nota "..."'),
    ]


def evaluar():
    """Compara lo que se dictaminó con lo que resultó ser cierto. De cada afirmación cuenta la primera versión
    juzgada: las posteriores ya se hicieron conociendo la respuesta."""
    filas, corregidos, comparados = [], 0, 0
    for c in ex.carpetas():
        e = ex.Expediente(c)
        lugares = e.hipotesis_de("lugar")
        if len(lugares) >= 2 and any(h["estado"] == "descartada" for h in lugares):
            comparados += 1
            corregidos += lugares[0]["estado"] == "descartada"
        for a in e.datos["afirmaciones"]:
            if a.get("resultados"):
                primera = min(r["version"] for r in a["resultados"])
                r = [r for r in a["resultados"] if r["version"] == primera][-1]
                v = a["versiones"][r["version"] - 1]
                filas.append({"caso": e.datos["id"], "ref": a["id"], "dimension": a["dimension"],
                              "dictamen": v["dictamen"], "modelo": v.get("modelo") or "sin declarar",
                              "revision": next((x["veredicto"] for x in reversed(a.get("revisiones", []))
                                                if x["version"] == r["version"]), "sin segunda revisión"),
                              "acierto": r["acierto"], "error_m": r["error_m"],
                              "radio_m": (v["punto"] or {}).get("radio_m")})
    return {"filas": filas, "comparados": comparados, "corregidos": corregidos}


def resumen(datos):
    filas = datos["filas"]
    if not filas:
        return "Aún no hay resultados anotados. Usa la orden «resultado» cuando se sepa la verdad."
    s = [f"Dictámenes con resultado conocido: {len(filas)}"]
    for campo, nombre in (("dictamen", "confianza"), ("dimension", "dimensión"), ("modelo", "modelo"),
                          ("revision", "segunda revisión")):
        grupos = defaultdict(list)
        for f in filas:
            grupos[f[campo]].append(f["acierto"])
        s += ["", f"Por {nombre}:"]
        s += [f"- {g}: {v.count('si')} aciertos, {v.count('parcial')} a medias, {v.count('no')} fallos, de {len(v)}"
              for g, v in grupos.items()]
    con_error = [f for f in filas if f["error_m"] is not None]
    if con_error:
        dentro = sum(f["error_m"] <= f["radio_m"] for f in con_error)
        s += ["", f"Distancia al punto real: mediana de {median(f['error_m'] for f in con_error):.0f} m. "
                  f"Dentro del margen declarado: {dentro} de {len(con_error)}."]
    if datos["comparados"]:
        s += ["", f"La primera hipótesis se acabó descartando en {datos['corregidos']} de {datos['comparados']} casos."]
    graves = [f for f in filas if f["acierto"] == "no" and f["dictamen"] in ex.EXIGEN_CONTRASTE]
    s += [f"Fallo con confianza {f['dictamen']}: {f['caso']} {f['ref']}. Revisar qué lo provocó." for f in graves]
    if len(filas) < MUESTRA_MINIMA:
        s += ["", f"Muestra pequeña, menos de {MUESTRA_MINIMA}. Orienta, pero no mide la fiabilidad del agente."]
    return "\n".join(s)
