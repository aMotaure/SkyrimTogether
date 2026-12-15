# Relevo a Claude · Spanish World Skyrim Together

## Objetivo que confirmó Motta

El launcher es para restaurar **su propia instalación actual** después de formatear el PC. Punto de partida: Skyrim Special Edition recién instalado desde Steam y una copia privada conservada fuera de la unidad que se formatea. El recorrido debe ser abrir el launcher, seleccionar el respaldo, pulsar **Restaurar mi instalación** y, cuando Together esté listo, **Jugar**. Debe recuperar Together Reborn con But Better, los mods gráficos y los ajustes de esa instalación que se identifiquen como necesarios. La restauración desde el respaldo no debe depender de Nexus, descargas nuevas o 65 confirmaciones. Es una copia privada, sin publicación ni distribución.

El pack sigue siendo opcional para jugar. La UI debe conservar el logo original, fondo nórdico y marcos de Recursos-Visuales, con navegación clara y estados reales como en PZ. Usar PZ como referencia de experiencia. Cuentas, actualizador y telemetría de PZ quedan fuera.

## Rutas y punto de partida

- Código y arte: `D:\SpanishWorld\SkyrimTogether`. No trabajar en ProyectosVideos. En la revisión anterior esa raíz no tenía repositorio Git detectable.
- Relevos previos: `docs\RELEVO-CODEX-SKYRIM.md` y `docs\REDISENO-LAUNCHER-PZ-REFERENCIA.md`. El objetivo de restauración privada de este documento actualiza el flujo de adquisición descrito allí.
- Skyrim vivo de Steam: `E:\SteamLibrary\steamapps\common\Skyrim Special Edition`, AppID 489830. **No escribir, lanzar ni reemplazar nada allí durante el desarrollo.** Tampoco tocar partidas, INI del perfil real ni servidor.
- Archivos originales del pack: `D:\COSAS\DESCARGAS`. Se encontraron **65 de 65 por nombre exacto** según el lock. El cálculo SHA-256 se inició, pero al redactar este relevo todavía no había resultado confirmado.
- Instalador exacto: `D:\COSAS\DESCARGAS\SkyrimTogetherButBetter-Installer.zip` (184.912.580 bytes). Se listó sin ejecutar. Contiene `Install-SkyrimTogetherButBetter.ps1`, `Install.cmd`, `LEEME.txt` y ZIP de Address Library, Together Reborn y Together But Better. El script declara v1.4.3. La carpeta `D:\juegos\SkyrimTogether-Installer` es un instalador anterior y distinto.
- Catálogo v23: `data\SkyrimT-Pack-v23.lock.json` y `data\SkyrimT-Assets-v23.csv`. 63 mods, 65 archivos Nexus, 7.579 destinos DDS/NIF/TRI, unos 17,8 GB de fuentes y 21,4 GB de archivos instalados. El CSV tiene hash fijado en el lock.

## Estado del código y los binarios

- La GUI actual es Tkinter en `skyrim_pack_launcher/gui.py`; la CLI y el motor están en el mismo paquete. Reutilizar detector, hashes, importador, motor de instalación, journal/backups, verificación, reparación y reversión.
- `dist\SkyrimTogetherLauncher.exe` (42.323.716 bytes en la revisión) es el original con los recursos y el catálogo. También existe `dist\SkyrimTogetherVisualPack.exe`. Conservar ambos.
- `dist\revision-guiada\SkyrimTogetherLauncher.exe` añade búsqueda, carpeta de descargas visible y **Preparar / instalar selección**. Escanea por SHA-256, ofrece abrir solo los enlaces Nexus pendientes y pasa la selección al motor. Antes validaba la selección pero enviaba el manifiesto entero. El escaneo de la GUI usa una carpeta de archivos originales; un RAR que contenga esos archivos requiere extracción previa. Las capturas `Inicio.png` y `Mods-graficos.png` en esa carpeta proceden de la GUI ejecutada desde código con detección simulada, a 1280 × 720.
- `dist\revision-but-better\SkyrimTogetherLauncher.exe` incluye lo anterior y prioriza `SkyrimTogetherButBetter.exe` sobre `SkyrimTogether.exe` en `core/launcher.py`. Jugar vuelve a detectar al pulsar y no necesita el pack. Se probó con ejecutables ficticios y arranque simulado. Si el cliente externo vuelve a pedir una ruta y recuerda una selección equivocada, su persistencia sigue sin diagnosticar.
- El tester abrió solo el launcher y se quedó descargando archivos sin un siguiente paso claro. **Verificar de nuevo** detectaba componentes; no instalaba Together. El rediseño completo y el asistente de restauración siguen pendientes. No existe aún respaldo consolidado.

## Trabajo para cerrar la restauración

1. **Auditar la instalación actual en lectura.** Comparar los 7.579 destinos con el catálogo v23 y registrar faltantes, hashes distintos y cualquier mod posterior. Inventariar los componentes del cliente que usa Motta, sus versiones y los ajustes necesarios para reproducirlo. Mantener partidas, credenciales y ajustes personales fuera salvo petición expresa. No copiar los componentes del servidor por el mero hecho de que estén presentes en la carpeta del cliente.
2. **Crear el respaldo privado verificable.** Validar los 65 archivos frente a los SHA-256 fijados, conservar los originales sin extraer y añadir el instalador correcto y un manifiesto de restauración con versiones y hashes. Si se usa un archivo exterior, considerar ZIP64 o RAR sin compresión. Diseñar la lectura e importación local para que no dependa de instalar WinRAR. Elegir con Motta una unidad fuera del formateo antes de crear la copia final y verificar espacio, formato de unidad e integridad después de copiar. Conservar también el launcher.
3. **Resolver Together / But Better.** Inspeccionar el ZIP mediante lectura antes de lanzar nada. El instalador anterior v1.4.3 copió componentes en un PC de prueba, pero abortó al escribir `Skyrim.ini` para el respawn. El script declara 60 horas. Eso no certifica el valor efectivo en el equipo de Motta. Registrar el valor real, y probar el manejo del INI con perfil y rutas de prueba. Si But Better ya está presente, detectar su versión y sus componentes antes de considerar una reparación. Distinguir cliente disponible, instalación completa, ajuste pendiente y error.
4. **Integrar el flujo guiado.** En Inicio, ofrecer **Restaurar mi instalación** cuando proceda y **Jugar** como acción principal cuando But Better esté listo. Mostrar fases y resultados reales: respaldo validado, Together, archivos del pack, verificación y reparación. Si hay un error, indicar el paso y cómo continuar. Mantener el catálogo y poder verificar, reparar o revertir. Para abrir Together, usar el ejecutable correcto detectado y mostrar su nombre.
5. **Probar y entregar.** Compilar por separado del original. Probar restauración en un destino desechable, primero con archivos sintéticos y después con el respaldo completo si hay espacio. Comprobar partida limpia, segundo intento sin cambios, pack ausente, archivo dañado, cancelación, reparación y reversión. Medir coincidencia de hashes y contar los destinos. Capturar Inicio y Mods gráficos de la ventana del ejecutable nuevo a 1280 × 720 y comprobar escala de 125 %. Documentar con claridad qué se simuló y qué se ejecutó.

## Evidencia y límites

- Pasaron 14 pruebas del motor, incluidas instalación, verificación, reparación y reversión en temporal. Se omitió deliberadamente la verificación de Data real en esa ejecución. También se probó con mocks la entrega de la selección al motor y la prioridad de But Better.
- El historial del v23 contiene una auditoría de hashes instalada en su momento. Eso no demuestra que la instalación actual coincida exactamente con v23.
- Quedan sin verificar la restauración integral desde cero, el ajuste de respawn, la ejecución real de Jugar con el nuevo binario, la escala al 125 % y multijugador. El servidor y la instalación viva quedaron fuera de las pruebas.
- No sustituir el ejecutable anterior, no publicar y no dar por hecho que el usuario quiere incluir partidas. El resultado que debe poder usar Motta es el launcher y su respaldo privado fuera de la unidad formateada.
