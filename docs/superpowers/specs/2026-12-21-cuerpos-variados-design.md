# Cuerpos variados, desnudez opcional y progreso visible

Estudio del 21-12-2026. **No hay nada programado.** Contrastado en dos rondas con GPT-6.3 Astra (Ultra).
Cada dato va marcado: **[medido]** en los archivos del PC, **[leído]** en código o ficha oficial, **[por probar]** sin comprobar.

## 1. Qué se quiere

1. Un mundo muy distinto: personajes con cuerpos diferentes, también vestidos.
2. Poder elegir el estilo de cuerpos.
3. Desnudez completa opcional en adultos de ambos sexos, sin animaciones ni escenas de sexo.
4. Que todos los jugadores vean lo mismo.
5. Que la instalación diga siempre qué está haciendo.
6. No perder el aspecto medio actual, que es el que gusta.

**Regla fija:** los personajes infantiles no se tocan nunca. Usan su propia malla (`ChildBody.nif`) **[medido]** y OBody los salta **[leído]**. El launcher comprobará que ningún archivo ni regla los incluya.

## 2. Conclusión

- **Sin añadir DLL ni ESP** se gana variedad de flaco a grande. En hombres se nota mucho; en mujeres, solo algo. Es seguro y sale primero.
- **Para un mundo "muy distinto" de verdad hace falta OBody NG**: tipos de cuerpo distintos por personaje, con la ropa adaptada. Requiere permiso para 5 DLL y 2 ESP.
- **Mujer desnuda:** posible con lo que ya se descarga.
- **Hombre desnudo:** la opción buena es The New Gentleman (TNG): 1 DLL y 1 ESP más.

## 3. Lo que hay hoy

| Dato | Valor |
|---|---|
| Mallas que genera el launcher | 1615; 1608 cambian con el peso **[medido]** |
| Mujeres adultas en el juego | 1108; un 29 % muy finas y un 14 % muy grandes **[medido]** |
| Hombres adultos | 2003; un 27 % muy finos y un 15 % muy grandes **[medido]** |
| Ropa de mujer que sigue el cuerpo actual | 314 de 328 conjuntos; los otros 14 son amuletos **[medido]** |

El peso viene en los archivos del juego, así que es el mismo para todos los jugadores.

### Fallos encontrados en la v1.6.0

1. **Dos trajes de mujer (Ancient Nord y Fur 2):** faltan datos y la piel no sigue a la ropa. También afecta a 20 guantes y botas, donde apenas se notará. Se arregla añadiendo Legacy UUNP (Nexus 43773, archivo 176674, 12,6 MB) a la carpeta temporal **[medido; el arreglo, por probar]**.
2. **Comprobación de cuerpos instalados:** solo mira el tamaño. Dos estilos distintos pueden pesar lo mismo, así que con selector hay que comparar el contenido **[medido]**.
3. **Barra de progreso:** avisa una vez por mod, no mientras descomprime. Además el hueco mide 48 px y no caben las tres líneas **[medido]**.

## 4. Opciones estudiadas

| Opción | Variedad | Añade | Decisión |
|---|---|---|---|
| A. Extremos más marcados según el peso | Media | Nada | **Sí, primero** |
| B. Distinto cuerpo según la ropa | Media | Nada | No: tu personaje cambiaría de cuerpo al cambiar de ropa |
| C. OBody NG con reparto fijo | Alta | 5 DLL, 2 ESP, scripts | **Sí, como objetivo, tras una prueba** |
| D. OBodyWeight sobre C | Muy alta | Otra DLL | Más adelante: algunos NPC podrían salir distintos en cada PC **[leído]** |
| E. ESP con un cuerpo por raza | Baja | ESP | No: solo cambia el cuerpo sin ropa |

### Opción A con números

"Rango" es la diferencia de forma entre el más flaco y el más grande **[medido]**. Es orientativo: el ajuste final se hace mirando capturas.

| Mezcla | Rango | ¿Cambia el cuerpo medio? |
|---|---|---|
| Mujer, hoy | 0,71 | – |
| Mujer, de UNP fino a Bombshell | 1,48 | Sí, menos voluptuoso: descartada como opción por defecto |
| Mujer, silueta abierta sin tocar la media | 1,02 | No |
| Hombre, hoy (Joseb) | 1,30 | – |
| Hombre, Joseb abierto hacia Chonky | 2,69 a 3,30 | No |

**Método:** se resta en el peso 0 y se suma en el peso 100 de forma que el peso 40, el del NPC mediano, quede idéntico. Solo se usan los 64 deslizadores que comparten cuerpo y ropa. Aruru6Duck queda fuera porque ninguna prenda lo admite.

**Punto de partida**, para ajustar con capturas:

- Mujer: Bombshell con estos cambios (peso 0 / peso 100): Hips −30/+45, Thighs −30/+45, ChubbyWaist −15/+22, BigButt −24/+36, ChubbyLegs −18/+27, ChubbyArms −15/+22.
- Hombre: Joseb más un 35 % de la diferencia entre HIMBO Simple fino y HIMBO Chonky grande.

### Opción C: cómo conseguir que todos vean lo mismo

- OBody reparte al azar en cada PC, y cada uno vería cuerpos distintos **[leído]**. Se evita con un archivo que asigna un cuerpo a cada uno de los ~3100 NPC. Lo genera el launcher y es el mismo para todos.
- Se empieza con 8 tipos de mujer y 8 de hombre. Por ejemplo: delgada, atlética, media, curvilínea, voluptuosa, ancha, robusta y mayor. Más peso para el estilo actual.
- NPC de aparición aleatoria: OBody busca también su ficha original **[leído]**. En los registros hay al menos 2 casos en los que Together no pudo igualarlos entre jugadores **[medido]**.
- Los jugadores quedan fuera del reparto. **But Better 1.4.4 y posteriores ya comparte el cuerpo de RaceMenu entre jugadores [leído]**, así que cada uno elige el suyo.
- El instalador actual pone la **1.4.3**. La última es la **1.4.5** y exige la misma versión en el servidor y en todos los PC.
- La ropa se genera neutra y con sus datos de forma (`--trimorphs`).

**Piezas a autorizar.** RaceMenu, OBody, PapyrusUtil, TNG y powerofthree's Tweaks indican soporte para el juego 1.7.x en Nexus **[leído]**; SKSE Menu Framework no lo detalla.

| Pieza | Nexus | DLL | ESP |
|---|---|---|---|
| RaceMenu 0.5.0.0-beta | 19080 | sí | sí |
| OBody NG 5.3.3 | 77016 | sí | sí |
| PapyrusUtil 4.8 | 13048 | sí | no |
| SKSE Menu Framework 3.24 | 120352 | sí | no |
| powerofthree's Tweaks 1.18 | 51073 | sí | no |

**Riesgos:** RaceMenu está en beta; más DLL significa más posibilidades de cierres; quitar OBody a mitad de partida deja restos en la partida guardada. Por eso va con copia de seguridad y como modo aparte.

## 5. Desnudez

Una casilla por sexo, con ropa interior marcada por defecto. Solo afecta a lo que ve cada uno en su PC.

- **Mujer:** se activan las opciones No Bra, No Panty y No Belly Ring del cuerpo actual **[medido]**. No hay que descargar nada más.
- **Hombre, recomendado: TNG 4.2.7** (104215) con el HIMBO Nude (46311, archivo 728971). Misma forma que con ropa y excluye a los niños **[leído]**. Necesita texturas compatibles con SOS Full. El pack usa la versión "Dressed", así que habría que cambiarlas.
- **Hombre, alternativa sin DLL:** Tempered Skins for Males, versión Nude (7902, archivo 162983). Es del mismo mod que ya se usa, pero al desnudarse cambiaría a una forma distinta de HIMBO y pueden verse cortes en manos y cuello **[por probar]**.

Descartados: SOS Light (147469), porque lleva plugin y archivos de fuera de Nexus, y SOS completo, porque TNG es su sustituto mantenido.

## 6. Progreso visible

- La línea dirá qué hace en cada momento: `Mod 12 de 63 · HIMBO · descomprimiendo 340 de 621 · 1:24`.
- El tiempo y una señal en movimiento se actualizan solos cada medio segundo, aunque el archivo sea enorme.
- La descompresión informará archivo a archivo.
- Más alto el hueco de la barra, para que no se corte nada.
- Si pasan 60 segundos sin avanzar, dirá "archivo grande, sigue trabajando" en vez de quedarse callado.

## 7. Orden de trabajo

Cada versión se publica por separado, con permiso previo.

### v1.6.1 – Arreglos y mujer desnuda
Progreso visible, Legacy UUNP, comprobación por contenido y casilla de mujer.

**Hecho cuando:** nunca pasan más de 2 segundos sin que algo se mueva en pantalla; cero datos ausentes en los trajes; los dos trajes se ven bien en captura; cambiar la casilla y volver atrás deja los archivos idénticos.

### v1.7.0 – Más variedad sin DLL y selector
Estilos: "Como hasta ahora", "Variado" (recomendado) y "Muy variado". Aviso si alguien lleva un estilo distinto al del grupo.

**Hecho cuando:** dos PC generan archivos idénticos; 20 conjuntos por sexo a pesos 0, 20, 40, 70 y 100 no muestran piel atravesando la ropa; el peso 40 es igual que hoy.

### Prueba de una tarde – Decide si se hace la v2.0
Dos PC con partidas desechables y un servidor de pruebas con But Better 1.4.5. A mano, sin tocar el launcher.

1. RaceMenu solo, sin OBody.
2. OBody con 4 cuerpos muy distintos, 10 NPC fijos y 10 aleatorios.
3. Cambiar de ropa, cruzar zonas, reconectar y entrar en otro orden.

**Falla si:** el juego se cierra, los dos ven cuerpos distintos más de 20 segundos, el cuerpo de un jugador cambia solo o la ropa no sigue al cuerpo. En ese caso nos quedamos con la v1.7.0.

### v1.8.0 – Hombre desnudo
TNG como opción aparte, si se autoriza.

**Hecho cuando:** 50 cambios de ropa sin cortes visibles, cero archivos infantiles tocados y desinstalación limpia.

### v2.0.0 – Mundo variado con OBody
Solo si pasa la prueba. Modo opcional, con copia de las partidas antes de instalar.

**Hecho cuando:** 30 NPC fijos y 20 aleatorios coinciden en dos PC tras 3 reconexiones y la ciudad más cargada no pierde más de un 10 % de fotogramas.

## 8. Decisiones pendientes de Motta

1. ¿Se autorizan las 5 DLL y los 2 ESP de OBody, solo para la prueba?
2. ¿Se autoriza TNG para el hombre desnudo?
3. ¿Quien lleva el servidor puede subirlo a But Better 1.4.5? Hace falta para la v2.0.0.

La v1.6.1 y la v1.7.0 no dependen de ninguna de las tres.

## 9. Fuentes

- OBody NG: https://www.nexusmods.com/skyrimspecialedition/mods/77016 y https://github.com/Aietos/OBody-NG
- RaceMenu: https://www.nexusmods.com/skyrimspecialedition/mods/19080
- But Better: https://github.com/IAREBENCH6969/skyrim-together-but-better
- OBodyWeight: https://github.com/OFuziCoder/OBodyweight
- TNG: https://www.nexusmods.com/skyrimspecialedition/mods/104215
- HIMBO: https://www.nexusmods.com/skyrimspecialedition/mods/46311
- Legacy UUNP: https://www.nexusmods.com/skyrimspecialedition/mods/43773
- UUNP Vanilla Outfits: https://www.nexusmods.com/skyrimspecialedition/mods/10980
- Tempered Skins for Males: https://www.nexusmods.com/skyrimspecialedition/mods/7902

## 10. Resultados (2026-12-21)

**v1.7.0, estilos.** Tres estilos: Como hasta ahora, Variado (el del grupo) y Muy variado. A peso 40 el cuerpo no cambia. 1.615 de 1.615 mallas iguales a una generación independiente en los tres; 804 parejas medidas, con un máximo de 0,84 % de piel nueva a través de la ropa; costuras sin cambios. El diario se guarda antes de copiar, así que un corte a mitad no deja mallas sin dueño.

**OBody y RaceMenu en una copia del juego (1.7.104, But Better 1.4.5).** Los 6 DLL cargan. OBody reparte solo la lista fija (`npcFormID`, unos 1.140 NPC) con 161 razas bloqueadas, y dos clientes en el mismo PC dieron los mismos cuerpos (4 de 4). Las mallas llevan ya el estilo Variado y los presets solo la diferencia: si OBody falla, todo se ve como sin él.

**Sin resolver:** un cierre del juego (`SkyrimSE.exe+154BC2B`, lectura de una cámara nula al entrar en la Yegua Abanderada). Recorridos completos de comparación: sin mods, 1 sin cierres; RaceMenu, ninguno; todo, ninguno. Windows Defender puso en cuarentena `SkyrimTogetherButBetter.exe` de la copia (`Bearfoos.A!ml`) y las pruebas están paradas.

**Criterio de Astra para ofrecerlo como beta:** 10 recorridos sin mods, 10 solo con RaceMenu, 30 con todo y 20 más en dos PC, con cero cierres; 5 reconexiones, 5 guardados y recargas y 2 sesiones de 2 horas. Además:

- `skee64.ini`: `bEnableBodyMorph=1`, `bEnableBodyGen=0`, `iBodyMorphMode=0`. La copia aún tiene BodyGen a 1.
- Al activar, copiar las partidas (`.ess` y `.skse`), `plugins.txt` y los INI. No prometer una desinstalación limpia sobre una partida ya usada con OBody.
- Quien no lo tenga verá otros cuerpos en los NPC.
- TNG aparte: vigilar la ranura 52, reconexiones y cambios de ropa; excluir de forma explícita razas y NPC infantiles, y no activarlo si hay dudas con algún registro.

**Antivirus (20:30).** A las 17:38 Defender también quitó `SkyrimTogetherButBetter.exe` del juego real y a las 18:50 una prueba de arranque del launcher lo repuso sin preguntar. Desde este cambio de la v1.7.0 el launcher avisa y pregunta antes de volver a descargarlo. 35 + 15 pruebas pasan.

**TNG 4.2.7, revisado por dentro.** El plugin es ligero (ESL), depende de Skyrim, Dawnguard y Dragonborn y solo añade registros propios (1.101): no modifica ninguno del juego, tampoco razas ni NPC infantiles. Lo que hace el DLL al jugar está sin probar. No depende de But Better, así que se puede probar en un jugador con la copia.
