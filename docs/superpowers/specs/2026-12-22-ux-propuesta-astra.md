# Propuesta UX · SpanishWorld Skyrim Together

**El jugador debería saber si puede jugar nada más abrir el launcher, sin tener que pulsar ningún botón.**

He revisado `gui.py`, los módulos de `core/` y los manifiestos actuales. El problema principal está localizado. El botón general comprueba qué archivos tienes descargados antes de comprobar qué tienes instalado.

Mi propuesta es invertir ese proceso y convertir INICIO en el centro de control del launcher.

## A) Estructura de pestañas

Mantendría la estética actual, el vídeo de fondo, los marcos dorados y la ventana de 1280 × 720. Ampliaría ligeramente el panel izquierdo para ganar legibilidad.

```text
 INICIO    TOGETHER    MODS GRÁFICOS    CUERPOS
```

### 1. INICIO — Todo lo que necesita el jugador

```text
┌──────────────────────────────────────────────┐
│          SPANISHWORLD · SKYRIM               │
│                                              │
│       ✔ TODO INSTALADO CORRECTAMENTE         │
│       Coincides con el servidor              │
│                                              │
│  ✔ Skyrim Special Edition        Detectado   │
│  ✔ Together But Better          Al día       │
│  ✔ Pack gráfico                 63/63       │
│  ✔ Cuerpos y físicas            Variado      │
│  ✔ Aspecto de personajes        Correcto     │
│                                              │
│        ╔══════════════════════════╗          │
│        ║          JUGAR           ║          │
│        ╚══════════════════════════╝          │
│                                              │
│  Comprobar instalación   ·   Ver detalles    │
└──────────────────────────────────────────────┘
```

El botón grande cambia según lo que necesite el jugador. En una instalación nueva aparecería **INSTALAR TODO**.

### 2. TOGETHER — Multijugador

```text
┌──────────────────────────────────────────────┐
│  MULTIJUGADOR                                │
│  ✔ Preparado para jugar en SpanishWorld      │
│                                              │
│  ✔ SKSE64                       Instalado    │
│  ✔ Address Library              Instalado    │
│  ✔ Together Reborn              Instalado    │
│  ✔ But Better                   Al día       │
│                                              │
│  Versión del servidor           Confirmada   │
│                                              │
│  [ COMPROBAR COMPONENTES ]                   │
│  ▸ Opciones avanzadas                        │
└──────────────────────────────────────────────┘
```

Si falta algo, el botón cambia a **INSTALAR TOGETHER** o **ACTUALIZAR TOGETHER**. Las físicas pasan a CUERPOS.

### 3. MODS GRÁFICOS — El mundo de Skyrim

```text
┌──────────────────────────────────────────────┐
│  GRÁFICOS DEL MUNDO                          │
│  ✔ 59 de 59 mods instalados                  │
│  ████████████████████████████████ 100 %      │
│                                              │
│  [ Buscar un mod...                       ]  │
│                                              │
│  ▸ Paisajes y arquitectura             ✔    │
│  ▸ Vegetación y árboles                ✔    │
│  ▸ Agua, cielo y clima                 ✔    │
│  ▸ Criaturas                           ✔    │
│  ▸ Equipamiento y efectos              ✔    │
│                                              │
│  [ COMPROBAR GRÁFICOS ]                      │
│  ▸ Personalizar mods                         │
│  ▸ Opciones avanzadas                        │
└──────────────────────────────────────────────┘
```

**Un detalle importante del catálogo actual.** Los 63 mods base incluyen cuatro de personajes, correspondientes a piel masculina, piel femenina, pelo y ojos. Mostraría 59 aquí y los otros cuatro en CUERPOS. Seguirían formando parte del mismo pack técnico.

### 4. CUERPOS — Aspecto de los personajes

```text
┌──────────────────────────────────────────────┐
│  CUERPOS Y PERSONAJES                        │
│  ✔ Configuración de SpanishWorld             │
│                                              │
│  ASPECTO                                     │
│  ✔ Caras, piel, pelo y ojos       4/4        │
│  ✔ Cuerpos, ropa y físicas        Instalados │
│                                              │
│  ESTILO DE CUERPOS                           │
│  ( ) Normal  (●) Variado ★  ( ) Muy variado  │
│                                              │
│  PERSONALIZACIÓN                             │
│  [ ] Mujeres adultas sin ropa interior       │
│  [ ] Hombres adultos sin ropa interior (TNG) │
│  [x] Cuerpos distintos por NPC (OBody)       │
│                                              │
│  [ APLICAR CAMBIOS ]                         │
│  Restaurar configuración del servidor        │
└──────────────────────────────────────────────┘
```

Añadiría pequeñas ilustraciones de las tres siluetas vestidas para entender visualmente los estilos. Las casillas prepararían los cambios y un único botón los aplicaría.

## B) Un botón que lo instala todo

El jugador abre el launcher y pulsa **INSTALAR TODO**. El launcher se ocupa del orden y las dependencias.

| Paso | Operación |
|---|---|
| 1 | Detectar Skyrim y comprobar la instalación existente. |
| 2 | Instalar o actualizar Together y But Better si hace falta. |
| 3 | Instalar o reparar los archivos gráficos pendientes. |
| 4 | Preparar cuerpos, ropa, caras y físicas. |
| 5 | Aplicar TNG y OBody según la configuración elegida. |
| 6 | Verificar el resultado completo y habilitar JUGAR. |

**La regla fundamental para evitar el susto de las 63 descargas** es seguir siempre este orden.

1. Comprobar los archivos instalados en Skyrim mediante `verify_pack`.
2. Descartar todo lo que esté correctamente instalado.
3. Identificar los paquetes exactos necesarios para reparar lo pendiente.
4. Buscar únicamente esos paquetes en las carpetas locales y cachés.
5. Solicitar a Nexus exclusivamente lo que siga faltando.

Si todo está instalado, se termina en el primer paso. Da igual que Descargas esté completamente vacía.

### Progreso permanente en la barra inferior

```text
 PASO 3 DE 6 · Instalando gráficos del mundo
 ████████████████████░░░░░░░░░░░░░  64 %
 Skyland AIO · 38 de 59 mods completados
```

Si Nexus necesita intervención, la instalación queda pausada.

```text
 ! NECESITAMOS TU AYUDA EN NEXUS
 Inicia sesión o completa la comprobación del navegador.
 Conservaremos todo el progreso realizado.
 [ ABRIR NEXUS ]              [ CONTINUAR ]
```

Al reanudar, vuelve a comprobar lo pendiente. Si Skyrim está abierto, espera a que se cierre. Mientras haya una tarea activa se bloquean las demás operaciones de instalación.

## C) Panel de «Todo instalado»

Utilizaría cinco estados visuales, siempre acompañados de texto.

| Estado | Significado |
|---|---|
| 🟢 ✔ Correcto | Comprobado y conforme al perfil. |
| 🟡 ! Personalizado | Funciona, pero difiere del servidor. |
| 🟠 ! Incompleto | Faltan archivos o necesitan reparación. |
| 🔴 ✖ Error | Existe un problema que impide completar la operación. |
| ⚪ ○ Comprobando | Todavía no se ha podido confirmar. |

La comprobación incluiría Together, versión confirmada de But Better, integridad del pack, caras, cuerpos, estilo realmente instalado, físicas, ropa interior, TNG y OBody.

Actualmente `_detect_pack_installed()` examina una muestra de archivos. Reservaría el verde definitivo para una verificación completa, realizada en segundo plano.

Mostraría dos indicadores independientes.

- **✔ Listo para jugar** cuando se cumplen los requisitos del multijugador.
- **✔ Coincides con SpanishWorld** cuando también coincide toda la configuración gráfica.

Así se conserva la posibilidad actual de jugar sin instalar los gráficos opcionales.

## D) Conseguir que todos tengan lo mismo

Crearía un **perfil oficial de SpanishWorld**, versionado y distribuido con el launcher.

| Configuración | Perfil que propongo |
|---|---|
| Pack gráfico | Completo |
| Caras, piel, pelo y ojos | Activados |
| Estilo | Variado ★ |
| Cuerpos, ropa y físicas | Activados |
| OBody y RaceMenu | Activados, con reparto fijo |
| Desnudez femenina y TNG | Desactivados por defecto |

Variado ya es el estilo de grupo definido en la receta actual. Los demás valores son mi recomendación y los decidiría el dueño del servidor.

El jugador podría personalizar cualquier opción y volver al perfil oficial con **USAR CONFIGURACIÓN DEL SERVIDOR**.

Si cambia algo, aparecería «Tienes una configuración personalizada. Algunos personajes pueden verse diferentes».

OBody ya dispone de un reparto fijo para NPC adultos. La coincidencia visual de los avatares entre jugadores requiere además comprobar la sincronización de But Better y RaceMenu con dos clientes reales.

## E) Textos exactos de la interfaz

| Situación | Botón principal o mensaje |
|---|---|
| Primera instalación | **INSTALAR TODO** |
| Instalación incompleta | **COMPLETAR INSTALACIÓN** |
| Archivos dañados | **REPARAR INSTALACIÓN** |
| Nueva configuración oficial | **ACTUALIZAR AL SERVIDOR** |
| Todo correcto | **JUGAR** |
| Durante el análisis | «Estamos comprobando tu instalación…» |
| Descargas borradas, pack correcto | «Todo está instalado. No necesitas descargar nada.» |
| Faltan dos paquetes | «Solo necesitas descargar 2 archivos. El resto está correcto.» |
| Juego abierto | «Cierra Skyrim y Together para continuar.» |
| Sin conexión | «No hemos podido confirmar la versión del servidor.» |
| Finalización | «¡Todo listo! Ya puedes jugar en SpanishWorld.» |

## F) Qué simplificaría

| Elemento actual | Nuevo destino |
|---|---|
| Todo, Ninguno y casillas individuales | Personalizar mods |
| DESCARGAR e INSTALAR | Una única acción automática |
| VERIFICAR / REPARAR | Comprobar instalación y reparación contextual |
| DESINSTALAR MODS | Opciones avanzadas, con confirmación y alcance detallado |
| Enlaces individuales de Nexus | Detalles de cada mod |
| Rutas, carpetas e instalación local | Opciones avanzadas |
| Ventana inicial con instrucciones | Integrada en INICIO |
| Reinstalación forzada | Opciones avanzadas |

## G) Orden de trabajo y riesgos

1. **Corregir primero el problema de las descargas.** Verificar lo instalado antes de buscar archivos descargados.
2. **Crear un estado global compartido** entre todas las pestañas. Separar la comprobación de cualquier operación que modifique archivos.
3. **Separar CUERPOS de MODS GRÁFICOS**, conservando las funciones existentes y sus dependencias.
4. **Rediseñar INICIO** con semáforos y botón principal dinámico.
5. **Incorporar el perfil oficial** y la comparación con las preferencias personales.
6. **Encadenar las instalaciones** mediante un coordinador único que respete pausas, errores y reanudaciones.
7. **Probar en carpetas aisladas** instalaciones nuevas, Descargas vacía, archivos dañados, interrupciones, Nexus y cambios de estilo. Conservar las copias de seguridad de OBody y las protecciones de archivos superpuestos.

**¿Hay que tocar `core/`?** Gran parte del rediseño puede hacerse desde `gui.py`. Para garantizar una reparación completamente selectiva de Together habría que modificar su instalador, que actualmente utiliza un ZIP conjunto. También reforzaría la comprobación de versiones exactas, la integridad de las capas de personajes y la pausa ante captchas.

**Mi prioridad absoluta sería que, después de actualizar el launcher, el dueño pueda abrirlo, leer «Todo instalado correctamente» y pulsar JUGAR sin preguntarse si tiene que reinstalar algo.**

No he modificado ningún archivo. Todo lo anterior es una propuesta de diseño basada en la lectura del código actual.

