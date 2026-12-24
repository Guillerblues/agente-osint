"""Prepara las fotos del examen: copias sin GPS, fecha ni nombre original, repartidas en dos grupos.

«ajuste» sirve para mejorar el agente. «reserva» solo para medirlo. Nada de lo que se muestra
revela el nombre original ni los metadatos, porque quien ejecuta la orden puede ser quien se examina.
"""
import csv
import os
import re
from pathlib import Path

import expediente as ex
import imagen

GRUPOS = ("ajuste", "reserva")
CAMPOS = ("codigo", "grupo", "archivo_original", "sha256", "huella_perceptual")
PARECIDO = 10  # Dos tomas casi iguales van al mismo grupo, para que la reserva siga siendo inédita.

LEER = """# Examen del agente

1. Copia tus fotos en `entrada`. Que sean tuyas y no sensibles. Mejor los originales del móvil, en JPEG o PNG.
2. Pide al agente que prepare el examen, o ejecuta `python app/osint.py examen`.
3. Mueve los originales de `entrada` a una carpeta fuera del proyecto. Llevan el GPS dentro.
4. Apunta las respuestas fuera del proyecto. `clave/clave.csv` dice qué foto tuya es cada código.

`ajuste` se usa para mejorar el agente. `reserva` se guarda para medirlo y no se mira antes.

Las copias no llevan GPS, fecha ni nombre. Si la cámara escribió el lugar o la fecha sobre la foto, seguirá viéndose.
Ningún modelo debe abrir `entrada` ni `clave`. Es una norma, no un candado.
"""


def raiz():
    ruta = os.environ.get("OSINT_EXAMEN")
    return Path(ruta) if ruta else ex.RAIZ_PROYECTO / "examen"


def crear_carpetas():
    r = raiz()
    for nombre in ("entrada", "clave", *GRUPOS):
        (r / nombre).mkdir(parents=True, exist_ok=True)
    if not (r / "LEER.md").exists():
        (r / "LEER.md").write_text(LEER, "utf-8", newline="\n")
    return r


def _leer_clave(ruta):
    if not ruta.exists():
        return []
    with open(ruta, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f, delimiter=";"))


def _guardar(ruta, campos, filas):
    temporal = ruta.with_name(ruta.name + ".tmp")
    with open(temporal, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, campos, delimiter=";")
        w.writeheader()
        w.writerows(filas)
    os.replace(temporal, ruta)


def _grupo(filas, huella):
    for f in filas:
        if imagen.distancia(f["huella_perceptual"], huella) <= PARECIDO:
            return f["grupo"]
    return min(GRUPOS, key=lambda g: sum(f["grupo"] == g for f in filas))


def preparar():
    r = crear_carpetas()
    filas = _leer_clave(r / "clave" / "clave.csv")
    vistas = {f["sha256"] for f in filas}
    n = max((int(f["codigo"][1:]) for f in filas), default=0)
    nuevas, repetidas, fallidas = [], 0, []
    entradas = [p for p in (r / "entrada").rglob("*") if p.is_file()]
    # El orden sale de la huella del archivo, para que el código no siga la fecha ni el nombre.
    for huella, p in sorted((ex.sha256(p), p) for p in entradas):
        if huella in vistas:
            repetidas += 1
            continue
        try:
            img = imagen.orientada(p)
        except ex.ErrorUso as e:
            fallidas.append({"archivo_original": p.relative_to(r / "entrada").as_posix(), "motivo": str(e)})
            continue
        perceptual = imagen.dhash(img)
        n += 1
        fila = {"codigo": f"X{n:02d}", "grupo": _grupo(filas, perceptual), "sha256": huella,
                "archivo_original": p.relative_to(r / "entrada").as_posix(), "huella_perceptual": perceptual}
        imagen.guardar_limpia(img, r / fila["grupo"] / f"{fila['codigo']}.jpg")
        filas.append(fila)
        vistas.add(huella)
        nuevas.append(fila)
        _guardar(r / "clave" / "clave.csv", CAMPOS, filas)
    _guardar(r / "clave" / "no-leidas.csv", ("archivo_original", "motivo"), fallidas)
    tipos = sorted({re.sub(r"\W", "", Path(f["archivo_original"]).suffix.lower())[:8] or "sin extensión"
                    for f in fallidas})
    return {"carpeta": r, "nuevas": len(nuevas), "repetidas": repetidas, "fallidas": len(fallidas), "tipos": tipos,
            "total": {g: sum(f["grupo"] == g for f in filas) for g in GRUPOS}, "originales": len(entradas)}
