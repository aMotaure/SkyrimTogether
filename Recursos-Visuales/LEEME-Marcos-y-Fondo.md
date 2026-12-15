# Spanish World · Skyrim Together | Marcos y fondo

- Fondo principal: fondo-skyrim.png, 16:9. Cubre la ventana sin deformar. Mantén como ancla el lado derecho: ahí está el arco; el lado izquierdo está reservado para la interfaz. Si se estrecha la ventana, conserva el contraste con un degradado negro azulado al 70% hacia la izquierda.
- marco-hero.svg: borde transparente de la vista principal; puede omitirse en ventanas pequeñas.
- marco-panel.svg: panel de diagnóstico, rutas o progreso. marco-tarjeta.svg: tarjetas de pack, estado o descargas. marco-accion.svg: CTA, reservado a Jugar o a una confirmación activa. separador.svg: división entre secciones.
- SVG fuente: conservar en el proyecto; rasterizar a PNG @1x/@2x si Tkinter no pinta SVG. Para tamaños variables, usar nueve cortes y no estirar las esquinas. Mantener textos como controles nativos, no integrarlos en las imágenes.
- Usar junto a marca-horizontal.svg, emblema.svg, iconos y paleta.json del kit anterior. Estética propia, sin reutilizar fondos de Zomboid ni logotipos oficiales de Skyrim.
- Jugar siempre visible sin instalar el pack. Los estados de descarga, verificación, reparación y reversión muestran datos de la operación real. Diferenciar pendiente/éxito/error con texto o icono, no solo color.
- No tocar Skyrim, las partidas, el servidor ni sustituir el catálogo v23 para integrar este arte.

Validación visual: revisar a 1280×720 y 1920×1080; ningún texto encima del arco brillante, márgenes visibles y botones legibles al 125–150% de escala Windows.
