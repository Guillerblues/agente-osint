# Ficha · Informe visual

Es lo que se entrega, no parte de la prueba. Hazlo al cerrar cada caso, con el [método](../SKILL.md) ya completo.
No publiques los archivos. Sin punto de cámara no hay lámina: se entregan el PDF e `informe-redes.png`.

1. **Marcar.** De cuatro a ocho señales con `marcar`, en píxeles del original. Si la copia de `ver` está reducida o
   recortada, la orden dice cómo convertirlos. Usa `--ampliar` en
   las dos o tres que más pesan, no en las que se ven borrosas o no prueban nada, y `--tipo tapar` sobre la cabeza de cualquier persona reconocible y sobre las matrículas.
2. **Situar las marcas**, si la cámara está calculada. `situar <caso> M1 --mapa ...` si está en una fachada,
   `--coordenadas=lat,lon` a mano, o `--lejos` si queda fuera del plano. No sitúes personas.
3. **Foto aérea de fondo**, en España. Descarga la ortofoto de una zona algo más amplia que el plano y pásala con
   `--aerea orto.jpg --limites=oeste,sur,este,norte`. La dirección está en [Lugar de una foto](lugar-de-una-foto.md).
   Fuera de España usa las [fuentes por país](fuentes-por-pais.md) y añade `--credito-aerea "autor y licencia"`.
4. **Foto de comparación**, si la hay con licencia libre (Wikimedia Commons, por ejemplo). `referencia <caso> foto.jpg --marca M1
   --fuente F1 --autor "..." --licencia "CC BY 4.0" --recorte x,y,ancho,alto` la pone junto a la ampliación. Recorta las dos para que
   enseñen lo mismo. Las capturas de Google y la prensa no valen: se quedan como enlace.
5. **Generar.** `informe-visual <caso> --titulo "..." --mapa ...`. Con la cámara calculada, `informe-lamina.png` reúne
   foto y plano.
   Si usaste `afinar`, el PDF añade solo la foto con lo calculado encima y el plano de puntos posibles. Si el lugar declarado
   ya no contiene ese punto, no lo pone y avisa: repite `afinar`.
6. **Comprobar.** Abre los archivos y mira que cada marca cae en su sitio y que las caras están tapadas.
