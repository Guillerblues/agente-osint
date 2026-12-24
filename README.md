# Agente OSINT

Un método, unas herramientas y un informe para que un modelo de IA averigüe **dónde se hizo una foto** y lo demuestre.

Le das la foto a tu asistente de siempre (Claude Code, Codex u otro que pueda leer archivos y ejecutar órdenes). Este proyecto le dice cómo
investigarla, le da los cálculos que no sabe hacer solo y le obliga a justificar cada conclusión. Al final te entrega un informe.

![Informe de ejemplo: foto con marcas, plano con el punto de la cámara y su margen](ejemplo/lamina.jpg)

*[PDF completo del ejemplo](ejemplo/informe.pdf). Foto de Bengt Nyman, CC BY-SA 4.0, recortada. [Créditos](ejemplo/LEER.md).*

## Qué contiene

| Parte | Qué hace |
|---|---|
| **Instrucciones** | Un método paso a paso, igual para cualquier modelo: mirar, plantear al menos dos sitios, contrastar, descartar y pedir a otro modelo que intente tumbar el resultado |
| **Herramientas** | Calculan el punto de la cámara y su margen de error, con las esquinas de los edificios o con la línea de montañas. Pueden buscar en una región entera |
| **Expediente** | Una carpeta por caso con la foto, las fuentes y las dudas. El programa no admite una conclusión sin pruebas, y se puede retomar otro día |
| **Informe** | PDF, lámina con la foto y el plano, e imagen para redes. Dice la confianza, las objeciones y lo que no se sabe |

## Empezar

Hace falta Python 3.12 o posterior. Está probado en Windows, con 3.12 y 3.14.

```
pip install -r requirements.txt
python app/osint.py --help
```

Crea aquí una carpeta `fotos` y guarda en ella la tuya, en JPEG o PNG. Las HEIC de iPhone hay que exportarlas antes a JPEG. Git ignora esa
carpeta, así que no se sube si compartes el proyecto. Después abre el proyecto con tu asistente y pídele:

> Investiga fotos/mi-foto.jpg: ¿dónde se hizo y desde qué punto?

Tarda desde unos minutos hasta cerca de una hora, según la foto. **Cualquier pista tuya ayuda mucho**, aunque sea solo la isla o el país.
Cuando sepas la respuesta, díselo: queda anotado si acertó.

## Hasta dónde llega

Lo medido son pocas fotos. Orienta, no demuestra.

- **Aciertos.** En 19 lugares con respuesta conocida: 12 aciertos, 5 a medias y 2 fallos. Las 10 conclusiones con confianza alta o confirmada, de lugar o
  de fecha, fueron correctas. Los dos fallos iban con confianza baja.
- **Dónde aporta.** En fotos de montaña sin carteles. En tres, con el mismo acceso a internet:

  | Foto | GPT-6.2 Sol solo | Gemini 4 Neon solo | Con este sistema |
  |---|---|---|---|
  | Costa con montañas | 111 m | 375 m | 3 m |
  | Barranco, sabiendo la isla | 20 km | 290 m | 13 m |
  | Montaña, sin ninguna pista | 157 km | 17 km | 8 m |

  Es la distancia al punto real. El margen que declaró el sistema fue de 45 a 125 m. Las dos primeras fotos se usaron para desarrollar el cálculo, y
  con el sistema trabajó un modelo que ya conocía el proyecto.
- **Dónde no aporta.** En sitios reconocibles, un modelo solo los identifica igual. Tampoco mejoró al modelo solo al comprobar fotos de noticias.
- **Dónde falla.** En una prueba a ciegas de montaña, un modelo estuvo 53 minutos y no dio respuesta. El fallo está corregido, pero no se ha repetido con
  otra foto nueva. La fecha casi siempre queda sin determinar.
- **Sin probar.** Fotos con zoom, gran angular o dron. Tampoco se ha probado en Mac ni en Linux.

## Privacidad y límites

- **El programa no usa la red** y guarda los casos en `expedientes/`, en tu ordenador.
- **El modelo sí:** cuando mira tu foto, la envía a su proveedor. También consulta mapas, y eso revela la zona que investiga.
- No sirve para identificar a personas ni para averiguar dónde vive o está alguien. Tampoco para situar tropas ni hechos en curso. Son normas para el modelo, no un candado.
- **Revisa el informe antes de publicarlo.** Lo escribe una IA y puede equivocarse, también en el margen.

## Pruebas

```
python -m unittest discover -s app/tests
```

Tardan unos minutos y no usan internet.

## Licencia

El programa y las instrucciones, [AGPL-3.0](LICENSE). El informe usa [PyMuPDF](https://pymupdf.readthedocs.io), que tiene esa misma licencia.
El ejemplo lleva [la suya](ejemplo/LEER.md). Los mapas, las fotos aéreas y el relieve que descargue el modelo tienen cada uno sus condiciones: el
informe cita los que usa.
