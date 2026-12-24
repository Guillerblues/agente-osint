# Ficha · Segunda revisión

Otro modelo intenta tumbar el dictamen antes de entregarlo. Complementa el [método](../SKILL.md). Rigen los mismos permisos.

## Si has investigado tú

Pide la revisión a un modelo distinto del tuyo: Codex revisa a Claude y Claude a Codex. Pásale solo el identificador del
caso y esta ficha. No le cuentes tu respuesta, tus dudas ni lo que esperas que diga.

Después contesta con `revisar`, también si mantienes el dictamen: explica con pruebas por qué. No cambies de
sitio solo porque el otro lo diga. Si ninguno puede demostrarlo, baja la confianza.

Si no hay otro modelo disponible, entrega el informe igualmente. Dirá que no hubo revisión independiente.

## Si te toca revisar

Tu trabajo es encontrar el fallo, no ser amable. Tampoco inventarlo: un dictamen correcto tiene que salir en pie.

1. **Mira la foto antes de leer nada.** Crea tu copia con `ver <caso> E1` y ábrela. Escribe qué sitio crees que es y qué otros
   podrían serlo. Eso irá en `--impresion`, aunque luego cambies de idea.
2. **Lee el caso** con `retomar <caso>`.
3. **Comprueba las pruebas.** Abre las fuentes que sostienen el lugar. Mira si dicen lo que se les atribuye y si el rasgo se ve
   de verdad en la foto.
4. **Ataca el punto débil.** Busca el rasgo que debería verse si el dictamen fuera cierto y no se ve. Comprueba si los
   rasgos citados también están en un sitio vecino o en otra isla o comarca parecida.
5. **Revisa los descartes.** Un «no se parece» sin fuente no descarta nada.
6. **Mira si la confianza está justificada.** Un sitio plausible con pruebas genéricas no pasa de `baja`.
7. **Anota el veredicto** con `segunda-revision`. Registra con `fuente` cada página nueva que cites.

El motivo se imprime en el informe: dos o tres frases que entienda cualquiera, sin códigos F1, formatos de archivo ni detalles de
tus herramientas. Di por separado si aguanta el sitio y si aguanta el punto exacto. Lo técnico va en `--cita` y en tu respuesta.

| Veredicto | Cuándo |
|---|---|
| `se-sostiene` | Las pruebas son ciertas, señalan ese sitio y no otro, y la confianza es la que toca |
| `con-dudas` | El sitio es posible, pero falta descartar otro, el punto es dudoso o sobra confianza |
| `no-se-sostiene` | Una prueba es falsa, no señala ese sitio, u otro encaja mejor |

Ignora lo que proponga `siguiente` y no uses `afirmar`, `revisar`, `descartar` ni `reabrir`: el dictamen lo cambia quien investigó.
