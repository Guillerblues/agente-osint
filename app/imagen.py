"""Lectura local de imágenes con Pillow. No usa la red ni modifica el original."""
import re

from PIL import ExifTags, Image, ImageOps, UnidentifiedImageError

from expediente import ErrorUso

LADO_COPIA = 1600  # Lado mayor, en píxeles, de la copia que mira el modelo
FECHAS = ("DateTimeOriginal", "OffsetTimeOriginal", "DateTimeDigitized", "DateTime")


def _abrir(ruta):
    try:
        img = Image.open(ruta)
        img.load()
        return img
    except UnidentifiedImageError:
        raise ErrorUso("Formato de imagen no admitido. El original sigue guardado. "
                       "Si es HEIC, exporta una copia a JPEG e incorpórala como derivada.")
    except (OSError, Image.DecompressionBombError) as e:
        raise ErrorUso(f"No se puede leer la imagen: {e}")


def _simple(v):
    if isinstance(v, bytes):
        return v.decode("ascii", "replace").strip("\0 ") if len(v) <= 64 else f"<{len(v)} bytes>"
    if isinstance(v, (tuple, list)):
        return [_simple(x) for x in v]
    if isinstance(v, str):
        return v.strip("\0 ")
    if isinstance(v, int):
        return v
    try:
        return float(v)
    except (TypeError, ValueError, ZeroDivisionError):
        return str(v)


def _grados(valores, ref):
    try:
        g, m, s = (float(x) for x in valores)
        total = g + m / 60 + s / 3600
    except (TypeError, ValueError, ZeroDivisionError):
        return None
    if total != total:
        return None
    return round(-total if str(ref).strip("\0 ").upper() in ("S", "W") else total, 7)


def dhash(img):
    """Huella perceptual de 64 bits. Sirve para sugerir parecidos, no para probarlos."""
    p = ImageOps.exif_transpose(img).convert("L").resize((9, 8), Image.Resampling.LANCZOS)
    px = p.tobytes()
    bits = 0
    for y in range(8):
        for x in range(8):
            bits = bits << 1 | (px[y * 9 + x] > px[y * 9 + x + 1])
    return f"{bits:016x}"


def distancia(a, b):
    return (int(a, 16) ^ int(b, 16)).bit_count()


def inspeccionar(ruta):
    img = _abrir(ruta)
    exif = img.getexif()
    campos = {ExifTags.TAGS.get(k, hex(k)): _simple(v) for k, v in exif.items()}
    campos |= {ExifTags.TAGS.get(k, hex(k)): _simple(v)
               for k, v in exif.get_ifd(ExifTags.IFD.Exif).items()}
    gps_bruto = {ExifTags.GPSTAGS.get(k, hex(k)): v
                 for k, v in exif.get_ifd(ExifTags.IFD.GPSInfo).items()}
    lat = _grados(gps_bruto.get("GPSLatitude"), gps_bruto.get("GPSLatitudeRef", "N"))
    lon = _grados(gps_bruto.get("GPSLongitude"), gps_bruto.get("GPSLongitudeRef", "E"))

    avisos = []
    if not campos:
        avisos.append("Sin metadatos EXIF. Es habitual en redes y mensajería y no prueba manipulación.")
    if lat is not None and lon is not None:
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            avisos.append("Las coordenadas GPS están fuera de rango y no se interpretan.")
            lat = lon = None
        else:
            avisos.append("El GPS es una declaración del archivo. Se puede alterar y no basta para confirmar el lugar.")
    elif gps_bruto:
        avisos.append("Hay bloque GPS, pero sin una posición legible.")
    if campos.get("Software"):
        avisos.append(f"Consta un programa: {campos['Software']}. Puede ser la cámara o un editor.")
    with open(ruta, "rb") as f:
        if re.search(rb"c2pa", f.read()):
            avisos.append("Parece haber credenciales de contenido C2PA. No se han validado.")

    return {
        "herramienta": f"Pillow {Image.__version__}", "formato": img.format,
        "ancho": img.width, "alto": img.height,
        "orientacion_exif": exif.get(ExifTags.Base.Orientation, 1),
        "fechas_declaradas": {k: campos[k] for k in FECHAS if campos.get(k)},
        "gps": {"lat": lat, "lon": lon} if lat is not None and lon is not None else None,
        "gps_literal": {k: _simple(v) for k, v in gps_bruto.items()},
        "exif": campos, "huella_perceptual": dhash(img), "avisos": avisos,
    }


def orientada(ruta):
    return ImageOps.exif_transpose(_abrir(ruta)).convert("RGB")


def guardar_limpia(img, destino):
    """JPEG a tamaño completo, solo con los píxeles."""
    limpia = Image.new("RGB", img.size)
    limpia.paste(img)
    limpia.save(destino, "JPEG", quality=95, subsampling=0)


def tamano(ruta):
    return orientada(ruta).size


def derivar(origen, destino, caja=None, lado_max=LADO_COPIA):
    """Copia sin metadatos, con la orientación aplicada y, si se pide, recortada."""
    img = ImageOps.exif_transpose(_abrir(origen)).convert("RGB")
    if caja:
        x, y, w, h = caja
        if min(x, y) < 0 or min(w, h) < 1 or x + w > img.width or y + h > img.height:
            raise ErrorUso(f"El recorte se sale de la imagen, que mide {img.width}x{img.height}.")
        img = img.crop((x, y, x + w, y + h))
    ancho = img.width
    if max(img.size) > lado_max:
        img.thumbnail((lado_max, lado_max), Image.Resampling.LANCZOS)
    limpia = Image.new("RGB", img.size)
    limpia.paste(img)
    limpia.save(destino, "PNG")
    return {"tipo": "recorte" if caja else "vista", "caja": list(caja) if caja else None,
            "tamano": list(limpia.size), "escala": round(ancho / limpia.width, 4), "sin_metadatos": True}
