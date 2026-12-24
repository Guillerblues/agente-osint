# Ficha · Fuentes por país

Foto aérea y relieve fuera de España, sin clave ni registro. Para España, la dirección está en [Lugar de una foto](lugar-de-una-foto.md).
Comprobadas el 23 de diciembre de 2026 con una descarga cada una. Solo se envían coordenadas. Rigen los [permisos del método](../SKILL.md).

| Zona | Foto aérea | Relieve | Cómo citar |
|---|---|---|---|
| Portugal continental | DGT 2025, 25 cm | El mundial | Direção-Geral do Território, CC BY 4.0 |
| Francia metropolitana | IGN, 20 cm | IGN, hasta 1 m | IGN, Licence Ouverte 2.0 |
| Suiza | swisstopo, 10 cm | swisstopo, hasta 0,5 m, en metros | «SWISSIMAGE, © swisstopo», o el producto usado |
| Italia | Ninguna con licencia clara | INGV TINITALY, 10 m | Tarquini et al. 2023, INGV, CC BY 4.0 |
| Resto del mundo | Ninguna libre con detalle. Compara a ojo, sin copiar, como con Street View | Copernicus GLO-30, 30 m | Abajo |

Sin comprobar: Azores, Madeira y los territorios franceses de ultramar.

**Caminos en cualquier país.** Para una región, lo más rápido es el extracto de Geofabrik: busca su dirección `gpkg` en
`https://download.geofabrik.de/index-v1-nogeom.json`. Uno de 100 MB baja en segundos y el de un país mediano ronda 1 GB. Cita OpenStreetMap, ODbL.
Para una comarca basta `overpass-api.de`. Si no responde, `https://maps.mail.ru/osm/tools/overpass/api/interpreter` admite las mismas consultas. De una en una.

**Portugal, foto aérea.** Límites en el orden oeste,sur,este,norte:
`https://cartografia.dgterritorio.gov.pt/wms/ortos2025?SERVICE=WMS&VERSION=1.1.1&REQUEST=GetMap&LAYERS=Ortos2025-RGB&STYLES=&SRS=EPSG:4326&BBOX=oeste,sur,este,norte&WIDTH=…&HEIGHT=…&FORMAT=image/jpeg`

**Francia.** Ojo, aquí el orden es sur,oeste,norte,este. En `--limites` del informe sigue siendo oeste,sur,este,norte.
- Foto aérea: `https://data.geopf.fr/wms-r/wms?SERVICE=WMS&VERSION=1.3.0&REQUEST=GetMap&LAYERS=ORTHOIMAGERY.ORTHOPHOTOS&STYLES=&CRS=EPSG:4326&BBOX=sur,oeste,norte,este&WIDTH=…&HEIGHT=…&FORMAT=image/jpeg`
- Relieve: la misma dirección con `LAYERS=ELEVATION.ELEVATIONGRIDCOVERAGE.HIGHRES` y `FORMAT=image/geotiff`. El detalle depende del tamaño que
  pidas: para celdas de 5 m, `HEIGHT` = grados de alto × 22200 y `WIDTH` = grados de ancho × 22200 × coseno de la latitud.

**Suiza, foto aérea.** Límites en el orden oeste,sur,este,norte:
`https://wms.geo.admin.ch/?SERVICE=WMS&VERSION=1.3.0&REQUEST=GetMap&LAYERS=ch.swisstopo.swissimage&STYLES=&CRS=CRS:84&BBOX=oeste,sur,este,norte&WIDTH=…&HEIGHT=…&FORMAT=image/jpeg`
El relieve suizo viene en metros y el programa solo lee grados: hay que convertirlo. Las direcciones salen de
`https://data.geo.admin.ch/api/stac/v0.9/collections/ch.swisstopo.swissalti3d/items?bbox=oeste,sur,este,norte&limit=100` y, con árboles y edificios, de `ch.swisstopo.swisssurface3d-raster`.

**Italia, relieve.** Sirve para `cumbres` y para `afinar`:
`https://tinitaly.pi.ingv.it/TINItaly_1_1/wcs?service=WCS&version=2.0.1&request=GetCoverage&coverageId=TINItaly_1_1__tinitaly_dem&subsettingCrs=http://www.opengis.net/def/crs/EPSG/0/4326&outputCrs=http://www.opengis.net/def/crs/EPSG/0/4326&subset=Lat(sur,norte)&subset=Long(oeste,este)&format=image/tiff`

**Relieve mundial, 30 m.** Un archivo por cada grado, con el nombre de su esquina suroeste. Para la latitud 33,07 y la longitud -16,34 es `N33` y `W017`:
`https://copernicus-dem-30m.s3.eu-central-1.amazonaws.com/Copernicus_DSM_COG_10_N33_00_W017_00_DEM/Copernicus_DSM_COG_10_N33_00_W017_00_DEM.tif`
- Sirve para `region` y `cumbres`. `afinar` lo rechaza, porque necesita 10 m o menos: el punto se queda con un margen amplio.
- Mide la superficie, con árboles y edificios incluidos. Ocupa hasta 40 MB por archivo.
- Cita: «Copernicus DEM GLO-30, © DLR e.V. 2010-2014 y © Airbus Defence and Space GmbH 2014-2018, facilitado por la Unión Europea y la ESA».
