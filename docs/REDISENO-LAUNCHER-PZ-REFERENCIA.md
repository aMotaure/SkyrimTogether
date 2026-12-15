# Spanish World · Skyrim Together | Rediseño del launcher

Motta quiere el mismo nivel de acabado y facilidad de uso que el launcher de Project Zomboid, no la misma estética zombi. Mantener el logo auténtico de Spanish World y el arte nórdico existente (aurora, piedra y acento ámbar). El fondo y los marcos ya están en Recursos-Visuales: no hay que regenerarlos.

## Referencia primaria
- Repositorio: https://github.com/aMotaure/SpanishWorld-PZ-Launcher
- Estructura: https://raw.githubusercontent.com/aMotaure/SpanishWorld-PZ-Launcher/main/ui/index.html
- El README documenta su interfaz HTML/CSS/JS en pywebview, simulador de vistas, instalación guiada con contadores, estados y reparación. Revisar app.py y ui/css/app.css como referencia, sin trasplantar cuenta, credenciales, updater, endpoints, telemetría ni lógica de PZ.

## Qué cambiar y cómo demostrarlo
1. Interfaz de ancho completo y adaptable: barra de marca y navegación persistentes (Inicio, Together, Mods gráficos, Soporte/Ajustes), portada con aire y fondo a la derecha, paneles de estado útiles; no una pestaña nativa encima de un fondo. Preservar minimizar, maximizar, cerrar y uso con teclado.
2. En Inicio, un Jugar dominante (cuando Together esté listo), más tarjetas con estado real de Skyrim, Together/But Better y pack opcional. Probar sin pack, pack presente y juego no detectado. No mostrar un estado del servidor si no hay fuente real. Detectar archivos ya instalados sin confundir ausencia de diario con ausencia del pack; diferenciar comprobación rápida de verificación completa.
3. En Mods gráficos, dedicar el ancho al catálogo. Nombres legibles en vez de nombres de archivo, búsqueda, filtros útiles, enlaces exactos de Nexus y contadores de selección/descarga/verificación. Estados reales: pendiente, archivo parcial, verificado, error. Mantener el flujo gratuito de Nexus y la caché; nunca redistribuir mods ni simular descargas.
4. En Reparar/Soporte, mostrar qué se comprueba y qué falló, con ruta cuando ayude, sin credenciales ni datos personales en el informe. Ningún ajuste de respawn opcional debe bloquear el diagnóstico. No incorporar un nuevo instalador de dependencias ni modificar INI, partidas, instalación real ni servidor como parte de este rediseño.
5. Recomiendo pywebview con HTML/CSS/JS local para lograr coherencia con PZ. Mantener intacta la CLI y el motor Python; conectar solo operaciones explícitas y validadas, no un acceso genérico a comandos o archivos. Empaquetar recursos localmente y no enlazar contenido remoto dentro de la vista. Mantener la versión Tkinter y su binario como respaldo; compilar la nueva por separado, sin publicar.
6. Entrega: vista inicial y Mods gráficos del launcher real (captura de la ventana correcta), a 1280×720 y a 125% DPI. Verificar que lista 63 mods, 65 fuentes y 7.579 destinos del v23, que Jugar no exige el pack, y que verificación/reparación no regresa. Las pruebas que escriben usan destino desechable. Distinguir lo probado en interfaz de instalación completa y multijugador todavía pendientes.

Prioridad: pulir navegación, legibilidad y estados antes de añadir música, animaciones o características de PZ que Skyrim no necesita.