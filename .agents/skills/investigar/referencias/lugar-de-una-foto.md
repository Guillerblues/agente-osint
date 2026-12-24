# Ficha · Lugar de una foto

Complementa el [método común](../SKILL.md). No lo sustituye.

## Qué mirar

De lo que más acota a lo que menos: rótulos y matrículas, idioma, edificios singulares, mobiliario urbano,
señales y pavimento, arquitectura corriente, relieve y costa, vegetación, sombras.

## Confusiones ya vistas

- **Vecinas casi iguales.** Una calle paralela, la playa de al lado o la otra entrada del mismo puente. Compara
  siempre la candidata con su vecina antes de dictaminar.
- **Elementos que se repiten.** Una estructura modular o una carretera con árboles no señala un punto por sí sola.
  Decide lo que la rodea.
- **Lo temporal tomado por fijo.** Banderas, carpas y pancartas no describen el sitio. Pregúntate qué evento las pone:
  suele tener lugar y fecha.
- **Una empresa con varias sedes.** Revisa todas antes de rendirte, no solo las más conocidas.
- **Nombre correcto, punto equivocado.** Acertar el sitio no es acertar desde dónde se hizo la foto. Son dos dictámenes
  distintos de precisión.

## Fuentes

| Para | Fuente | Condición |
|---|---|---|
| Plano y edificios | `https://api.openstreetmap.org/api/0.6/map?bbox=oeste,sur,este,norte` | Citar OpenStreetMap, ODbL |
| Foto aérea en España | Ortofoto PNOA del IGN, dirección más abajo | Citar «CC BY 4.0 scne.es» |
| Relieve en España | Modelo del terreno del IGN, dirección más abajo | Citar igual que la ortofoto |
| Lo mismo en otros países | [Fuentes por país](fuentes-por-pais.md) | Cada una dice cómo citarla |
| Vista a pie de calle | Google Street View | Solo comparar. No copiar capturas. Navegador en incógnito |
| Fotos publicadas | Prensa, ayuntamientos, Wikimedia Commons | Solo comparar, salvo licencia que lo permita |

Ortofoto, hasta 4096 píxeles por lado:
`https://www.ign.es/wms-inspire/pnoa-ma?SERVICE=WMS&VERSION=1.1.1&REQUEST=GetMap&LAYERS=OI.OrthoimageCoverage&STYLES=&SRS=EPSG:4326&BBOX=oeste,sur,este,norte&WIDTH=…&HEIGHT=…&FORMAT=image/jpeg`

## Buscar en una región entera

Cuando se ven montañas y solo sabes el país o la cordillera. `region` recorre todos los caminos de una zona y propone por dónde empezar. No prueba nada.

1. **Acota la zona** con lo que diga la foto: vegetación, idioma, trazado de la carretera, nieve. Cuanto menor, mejor.
2. **Mira qué descargar** con `region <caso> E1 --descargas --zona=oeste,sur,este,norte`. Guarda el relieve en una carpeta y los caminos en otra.
   Para los caminos, baja el extracto de Geofabrik de esa región: es un solo archivo y tarda segundos. Se descomprime con `python -m zipfile -e archivo.zip carpeta`.
3. **Di lo que sepas de la cámara y de la montaña.** Es lo que decide: con la línea sola encajan demasiados sitios.
   - `--angulo`: lo que abarca a lo ancho. La cámara principal de un móvil, sin recortar, ronda 70° con el móvil tumbado y 55° de pie. Admite unos 15° de error.
     Si es un recorte o usa zoom y no tienes idea, no lo pongas.
   - `--minimo`: metros a los que está, como poco, la montaña más cercana de la línea. Quita sitios pegados a un talud, que imitan cualquier perfil.
     Quédate corto: si parece estar a 1 km, pon 500.
   - `--vertical "x1,y1 x2,y2"`, dos o más: esquinas o postes, en lados distintos de la foto. Dan la inclinación. Los troncos sirven si son varios y
     rectos. Si avisa de que no se ponen de acuerdo, repite sin ellas.
   - `--sol=x,y` solo si se ve el disco del Sol. Un resplandor no vale: el Sol puede estar varios grados fuera de la foto.
   - `--centro=x,y` si es un recorte o una captura y sabes dónde caía el centro de la foto entera.
4. **Lanza la búsqueda** con `region <caso> E1 --relieve carpeta --mapa carpeta --linea "x,y x,y…" --zona=…` y lo anterior. Son unos 30.000 puntos por minuto.
   `--solo carreteras` y `--altitud` la acortan. Espera a que acabe la propia orden, sin pausas fijas. Si se corta, repítela y sigue donde estaba.
5. **Repasa los mejores con relieve fino, siempre y antes de probar otra región.** `region <caso> E1 --descargas --repaso` dice qué bajar.
   Guárdalo en una carpeta nueva y repite la orden del paso 4 con `--repaso` y ese relieve. Tarda alrededor de un minuto.
   Con relieve de 30 m el sitio cierto queda mezclado con los falsos. Que ninguno encaje bien ahí no descarta la región.
6. **Mira si alguno destaca.** Los sitios falsos quedan casi empatados. El cierto se separa: en las fotos medidas se desvió entre 1,3 y 3,2 veces menos
   que el siguiente. Si ninguno destaca, revisa el trazo de la línea y los datos del paso 3 antes de cambiar de región.
7. **Abre `region-fino.png`** y tacha lo que no cuadre: la forma, y si el monte de delante está a la distancia que se ve en la foto.
   Sigue con vista de calle y `afinar`. Hasta tener otra prueba, el sitio no pasa de `baja`.

## Buscar por la línea de montañas

Cuando se ven cumbres contra el cielo y ya sabes la isla o la comarca. Propone sitios. No los prueba.

1. **Descarga** el relieve y los caminos de la zona, y guárdalos en la carpeta del caso.
   - Relieve: `https://servicios.idee.es/wcs-inspire/mdt?service=WCS&version=2.0.1&request=GetCoverage&coverageId=Elevacion4258_25&subset=Lat(sur,norte)&subset=Long(oeste,este)&format=image/tiff`
   - Caminos, hasta el tamaño de una isla pequeña: `https://overpass-api.de/api/interpreter?data=[out:json];way[highway](sur,oeste,norte,este);out geom;`
2. **Traza la línea** con 15 o 25 puntos sobre el original, sin seguir árboles ni nubes. Si al fondo hay mar, sigue la tierra y no el horizonte. Lanza
   `cumbres <caso> E1 --relieve zona.tif --mapa vias.json --linea "x,y x,y…"`. Una isla entera tarda alrededor de un minuto.
3. **Repite cerca** de cada sitio que salga, no solo del primero, con relieve de 5 m (`Elevacion4258_5`) y `--zona`. Añade `--camino` si se ve
   el camino en la foto y `--conocido` si has reconocido una torre o una casa.
4. **Compruébalo** en `cumbres.png` y con algo que no hayas usado: rocas, casas, vista de calle o fotos libres de ese punto. Si no lo encuentras, no pases de `baja`.

La línea sola acierta menos de la mitad de las veces. Con cumbres a menos de 1 km falla más. El margen que da la orden es el mínimo que puedes declarar.
Guarda el trazo y los parámetros en la carpeta del caso, para que quien revise pueda repetirlo. `afinar` ya lo hace en `afinar.json`.

## Buscar fotos libres de ese punto

Con un sitio candidato, pide a Wikimedia Commons lo que hay alrededor. Solo se envían coordenadas, nunca la foto:
`https://commons.wikimedia.org/w/api.php?action=query&list=geosearch&gscoord=lat|lon&gsradius=1200&gsnamespace=6&gslimit=60&format=json`

Sirve para comparar rasgos, para `referencia` y a veces aparece la misma foto. Si es la misma, compara las nubes o las sombras, guárdala con `incorporar
--deriva-de F1`, mira sus metadatos y dictamina también `origen` y `autoria`. Pon autor y licencia en el subtítulo del informe.
Su GPS y su página son un solo origen: para confirmar el lugar hace falta otro.

## Situar la cámara

Solo cuando el sitio ya está identificado. Guarda el plano en la carpeta del caso como `mapa.osm`.

**Con edificios.**
1. `plano <caso> --mapa ... --centro=lat,lon` numera las esquinas.
2. `camara <caso> E1 --esquina "x1,y1 x2,y2: lat,lon"` con cuatro o más esquinas verticales. Mejor seis, a distintas
   distancias y en las dos aceras. Repite sin alguna dudosa: si el punto salta, está mal emparejada.

**Sin edificios.** Compara con la ortofoto, el eje de la vía o el perfil de las montañas. Anota el resultado con
`camara <caso> E1 --fija=lat,lon --rumbo --angulo --margen --metodo "..."`.
Las montañas lejanas casi no cambian al andar 100 m. Busca otros puntos que encajen igual y sepáralos con algo cercano que no hayas usado
en el cálculo: la curva del camino, un muro, un talud. Si no puedes separarlos, el margen los incluye a todos.

**Con montañas, usa `afinar`.** Mira alrededor de un punto ya identificado y calcula el margen quitando una pista cada vez.
Con la línea de cumbres sola no hay margen: añade al menos otra pista cercana.
`afinar <caso> E1 --relieve 5m.tif --linea "x,y x,y…" --desde=lat,lon --radio 150`, y todas las pistas que tengas:
- `--conocido "x,y: lat,lon"`: una esquina de edificio, una torre. Lo cercano fija más que lo lejano. Mide las coordenadas en la ortofoto.
- `--ladera "x,y x,y…"`: el borde de una ladera próxima contra lo que tiene detrás. Es lo que más ayuda si no hay edificios.
  Un borde muy recto que cruza la montaña puede ser un rayo de luz en la bruma. Si el punto salta al añadir una ladera, mírala otra vez.
- `--camino` con `--mapa`: el camino que se ve en la foto.

Si avisa de que una pista no encaja, revísala: puede estar mal reconocida. No la quites solo para que baje el margen.
Declara el margen que da, no menos. Abre `afinar.png`: lo amarillo y lo rojo, que son lo calculado, deben caer sobre la foto.

Al dictaminar usa `--punto camara` y como mínimo ese margen. El cálculo supone el objetivo principal de un móvil.
Con gran angular, zoom o dron no está probado: dilo.
Si señalas un edificio y no la cámara, usa `--punto objeto` y un `--radio` que llegue a su esquina más lejana. Mídelo en el plano, no a ojo.
Si la foto es un recorte o una captura, `cumbres` y `afinar` admiten también `--centro=x,y`, el centro de la foto entera.
En capturas o fotos que miran muy hacia arriba, da siempre `--angulo` a `afinar`: sin él puede irse a una cámara falsa. Si el ángulo que sale no es creíble, desconfía del punto.
Al registrar el ajuste con `fuente --calculo-propio`, indica en `--dice` qué rasgos usaste y qué margen salió.
Si pones el enlace al relieve, identifica qué datos tomaste de él.
