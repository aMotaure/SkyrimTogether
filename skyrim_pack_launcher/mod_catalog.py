"""Catalogo de mods del pack v23: nombres, descripciones y categorias en español."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ModInfo:
    name: str
    description: str
    category: str


CATEGORIES_ORDER = [
    "Entorno",
    "Cielo y clima",
    "Agua",
    "Vegetacion",
    "Criaturas",
    "Personajes",
    "Equipo y ropa",
    "Magia y efectos",
    "Objetos y muebles",
    "Interfaz y señales",
    "Cuerpos (opcional)",
]

# nexus_mod_id -> ModInfo
CATALOG: dict[int, ModInfo] = {
    # === Entorno ===
    34179: ModInfo(
        "Skyland AIO",
        "Retexturiza terreno, rocas, ruinas, ciudades y edificios completos.",
        "Entorno",
    ),
    95032: ModInfo(
        "Skyland Bits and Bobs",
        "Mejora objetos pequeños: barriles, sacos, cestas, cajas y decoración.",
        "Entorno",
    ),
    32376: ModInfo(
        "Glorious Doors of Skyrim",
        "Reemplaza todas las puertas del juego con texturas detalladas.",
        "Entorno",
    ),
    161559: ModInfo(
        "Natural Caves 2K",
        "Retexturiza las cuevas con aspecto más natural y detallado.",
        "Entorno",
    ),
    86055: ModInfo(
        "Real Dwemer Pipes",
        "Mejora las tuberias y mecanismos de las ruinas enanas.",
        "Entorno",
    ),
    37890: ModInfo(
        "ESRGAN Tree Bark",
        "Mejora la corteza de los árboles con texturas de alta resolución.",
        "Entorno",
    ),
    65122: ModInfo(
        "HD Road Signs en español",
        "Señales de camino en alta definición traducidas al español.",
        "Entorno",
    ),
    197869: ModInfo(
        "SLOPPY Spider Webs 2K",
        "Reemplaza las telarañas con versiones más realistas.",
        "Entorno",
    ),
    33394: ModInfo(
        "JS Shrines of the Divines",
        "Mejora los santuarios de los nueve divinos con detalle 2K.",
        "Entorno",
    ),
    23552: ModInfo(
        "Skyrim 3D Furniture",
        "Sustituye muebles planos por modelos 3D con volumen real.",
        "Objetos y muebles",
    ),

    # === Cielo y clima ===
    2393: ModInfo(
        "Ethereal Clouds SE",
        "Reemplaza las texturas de las nubes por versiones etéreas.",
        "Cielo y clima",
    ),
    5728: ModInfo(
        "Ethereal Cosmos",
        "Mejora estrellas, nebulosas y la galaxia del cielo nocturno.",
        "Cielo y clima",
    ),
    58263: ModInfo(
        "Picta Improved Sky Meshes",
        "Corrige las mallas del cielo para eliminar costuras visibles.",
        "Cielo y clima",
    ),
    190159: ModInfo(
        "Concept Art Moons",
        "Reemplaza las lunas por versiones basadas en arte conceptual.",
        "Cielo y clima",
    ),
    156700: ModInfo(
        "Much Dimmer Fog and Mist",
        "Reduce la niebla y la neblina para mejorar la visibilidad.",
        "Cielo y clima",
    ),
    121276: ModInfo(
        "Simple Rain Replacer",
        "Cambia el efecto visual de la lluvia por gotas más naturales.",
        "Cielo y clima",
    ),

    # === Agua ===
    3617: ModInfo(
        "Improved Vanilla Water",
        "Mejora el aspecto del agua sin cambiar la jugabilidad.",
        "Agua",
    ),
    77971: ModInfo(
        "FYX Water Splash",
        "Corrige las salpicaduras del agua para que se vean correctas.",
        "Agua",
    ),
    97713: ModInfo(
        "FYX Water Mesh Optimization",
        "Optimiza las mallas del agua para mejor rendimiento.",
        "Agua",
    ),
    52322: ModInfo(
        "Animated Forge Water",
        "Añade animación al agua de las fraguas y forjas.",
        "Agua",
    ),
    57268: ModInfo(
        "Water in Wells",
        "Añade agua animada dentro de los pozos del juego.",
        "Agua",
    ),
    170403: ModInfo(
        "YTR Water Foam",
        "Mejora la espuma y los bordes del agua en rios y costas.",
        "Agua",
    ),

    # === Vegetacion ===
    45294: ModInfo(
        "Pine Branches Redone 2K",
        "Mejora las ramas de los pinos con texturas detalladas.",
        "Vegetacion",
    ),
    45952: ModInfo(
        "Mari's Flora",
        "Reemplaza flores, setas y plantas con modelos más vivos.",
        "Vegetacion",
    ),
    164230: ModInfo(
        "Better Vanilla Grass",
        "Mejora la hierba del juego manteniendo el estilo original.",
        "Vegetacion",
    ),

    # === Criaturas ===
    2636: ModInfo(
        "BellyAches HD Dragon Replacer",
        "Mejora las texturas de todos los dragones del juego.",
        "Criaturas",
    ),
    70493: ModInfo(
        "BellyAches Animal Pack Revamp",
        "Retexturiza lobos, osos, zorros, ciervos y más animales.",
        "Criaturas",
    ),
    5848: ModInfo(
        "Draugr 2K",
        "Mejora las texturas de los draugr con detalle 2K.",
        "Criaturas",
    ),
    6179: ModInfo(
        "Giant 2K",
        "Retexturiza a los gigantes con texturas de alta resolución.",
        "Criaturas",
    ),
    18107: ModInfo(
        "Rustic Spriggan",
        "Mejora las texturas y efectos de los spriggans.",
        "Criaturas",
    ),
    19272: ModInfo(
        "Rustic Daedra",
        "Mejora las texturas de los daedra: atronachs, dremora y más.",
        "Criaturas",
    ),
    86338: ModInfo(
        "Falmers 2K",
        "Retexturiza a los falmer con detalle de alta resolución.",
        "Criaturas",
    ),
    88344: ModInfo(
        "Frost Flame Storm Atronach Retexture",
        "Mejora las texturas de los tres tipos de atronach.",
        "Criaturas",
    ),
    94508: ModInfo(
        "Higher Poly Dragon Skeleton",
        "Mejora el modelo del esqueleto de dragón con más poligonos.",
        "Criaturas",
    ),
    17282: ModInfo(
        "Skeleton and Human Bones 2K",
        "Mejora las texturas de esqueletos y huesos humanos.",
        "Criaturas",
    ),

    # === Personajes ===
    7902: ModInfo(
        "Tempered Skins for Males",
        "Mejora las texturas de piel de los personajes masculinos.",
        "Personajes",
    ),
    8505: ModInfo(
        "Tempered Skins for Females",
        "Mejora las texturas de piel de los personajes femeninos.",
        "Personajes",
    ),
    41863: ModInfo(
        "High Poly Vanilla Hair",
        "Mejora el pelo con más poligonos manteniendo el estilo vanilla.",
        "Personajes",
    ),
    5445: ModInfo(
        "Eye Normal Map Fix",
        "Corrige los mapas normales de los ojos para mejor iluminación.",
        "Personajes",
    ),

    # === Equipo y ropa ===
    4703: ModInfo(
        "Rustic Clothing",
        "Retexturiza toda la ropa del juego a 2K/1K.",
        "Equipo y ropa",
    ),
    35593: ModInfo(
        "Project Clarity - Armor",
        "Mejora todas las texturas de armaduras del juego.",
        "Equipo y ropa",
    ),
    36222: ModInfo(
        "Project Clarity - Weapons",
        "Mejora todas las texturas de armas del juego a 2K.",
        "Equipo y ropa",
    ),
    110655: ModInfo(
        "Robes Retexture",
        "Mejora las texturas de las túnicas y togas de magos.",
        "Equipo y ropa",
    ),

    # === Magia y efectos ===
    6359: ModInfo(
        "Daedra-tastic Rune Spells",
        "Mejora las texturas de las runas mágicas en el suelo.",
        "Magia y efectos",
    ),
    29316: ModInfo(
        "Inferno - Fire Effects Redux",
        "Reemplaza todos los efectos de fuego del juego.",
        "Magia y efectos",
    ),
    18384: ModInfo(
        "Refracting Ice Form Debris",
        "Mejora los fragmentos de hielo del hechizo Forma de Hielo.",
        "Magia y efectos",
    ),
    18535: ModInfo(
        "Holy Wards",
        "Retexturiza los escudos mágicos de protección (guardas).",
        "Magia y efectos",
    ),
    38948: ModInfo(
        "Runic Enchantment",
        "Mejora el efecto visual de los encantamientos rúnicos.",
        "Magia y efectos",
    ),
    46648: ModInfo(
        "Near Voltage",
        "Mejora los efectos de rayos y electricidad de los hechizos.",
        "Magia y efectos",
    ),
    109414: ModInfo(
        "KittyVFX - Fire",
        "Mejora los efectos visuales de las llamas de destrucción.",
        "Magia y efectos",
    ),
    112509: ModInfo(
        "KittyVFX - Frost",
        "Mejora los efectos visuales de los hechizos de hielo.",
        "Magia y efectos",
    ),
    124520: ModInfo(
        "KittyVFX - Lightning",
        "Mejora los efectos visuales de los rayos de destrucción.",
        "Magia y efectos",
    ),
    133774: ModInfo(
        "KittyVFX - Healing",
        "Mejora los efectos visuales de los hechizos de curación.",
        "Magia y efectos",
    ),
    135614: ModInfo(
        "KittyVFX - Portals",
        "Mejora los efectos de los portales de invocación.",
        "Magia y efectos",
    ),
    151787: ModInfo(
        "Light Magic VFX Edit",
        "Mejora los efectos de magia de luz y candlelight.",
        "Magia y efectos",
    ),
    117415: ModInfo(
        "Illusion Gradients 2K",
        "Mejora los efectos visuales de los hechizos de ilusión.",
        "Magia y efectos",
    ),
    38444: ModInfo(
        "DUST",
        "Mejora las particulas de polvo que flotan en el ambiente.",
        "Magia y efectos",
    ),
    38456: ModInfo(
        "SOUL",
        "Mejora los efectos visuales de las gemas de alma.",
        "Magia y efectos",
    ),
    91291: ModInfo(
        "Vanilla Ice Adjusted",
        "Ajusta las texturas de hielo y escarcha del juego.",
        "Magia y efectos",
    ),
    169989: ModInfo(
        "Simplicity of Splatter",
        "Mejora las texturas de salpicaduras de sangre en combate.",
        "Magia y efectos",
    ),

    # === Objetos y muebles ===
    145295: ModInfo(
        "Skyking Potent Potables",
        "Retexturiza todas las pociones y venenos del juego a 2K.",
        "Objetos y muebles",
    ),
    4247: ModInfo(
        "Spanish Signs - Letreros Legendarios",
        "Letreros de tiendas y carteles en español y alta resolución.",
        "Interfaz y señales",
    ),
    4423: ModInfo(
        "Static Mesh Improvement Mod",
        "Mejora modelos 3D de objetos estáticos: cuerdas, cadenas, cestas.",
        "Objetos y muebles",
    ),

    # === Cuerpos ===
    146732: ModInfo(
        "BHUNP (cuerpo femenino)",
        "Reemplaza el cuerpo femenino por BHUNP con fisica y nevernude.",
        "Cuerpos (opcional)",
    ),
    46311: ModInfo(
        "HIMBO (cuerpo masculino)",
        "Reemplaza el cuerpo masculino por HIMBO con ropa interior.",
        "Cuerpos (opcional)",
    ),
    1988: ModInfo(
        "XPMSE (esqueleto extendido)",
        "Esqueleto necesario para cuerpos BHUNP/HIMBO y animaciones.",
        "Cuerpos (opcional)",
    ),
    10980: ModInfo(
        "UUNP Vanilla Outfits (ropa de mujer)",
        "Ropa y armaduras adaptadas al cuerpo femenino.",
        "Cuerpos (opcional)",
    ),
    43773: ModInfo(
        "Legacy UUNP (piel de la ropa de mujer)",
        "Hace que la piel siga al cuerpo en trajes, guantes y botas.",
        "Cuerpos (opcional)",
    ),
    201: ModInfo(
        "BodySlide (generador de cuerpos)",
        "El launcher lo usa para crear los cuerpos del server. No se instala en Skyrim.",
        "Cuerpos (opcional)",
    ),
    21224: ModInfo(
        "CBPC (fisicas)",
        "Fisica de los cuerpos, con la configuracion del server.",
        "Cuerpos (opcional)",
    ),
}


def get_mod_info(nexus_mod_id: int) -> ModInfo:
    """Devuelve la info del mod o un fallback generico."""
    if nexus_mod_id in CATALOG:
        return CATALOG[nexus_mod_id]
    return ModInfo(
        name=f"Mod {nexus_mod_id}",
        description="Mod grafico del pack v23.",
        category="Otros",
    )


def get_categories_with_mods(
    mod_ids: list[int],
) -> list[tuple[str, list[int]]]:
    """Devuelve categorias ordenadas con sus mod_ids."""
    cat_mods: dict[str, list[int]] = {}
    for mid in mod_ids:
        info = get_mod_info(mid)
        cat_mods.setdefault(info.category, []).append(mid)

    result = []
    for cat in CATEGORIES_ORDER:
        if cat in cat_mods:
            result.append((cat, cat_mods.pop(cat)))
    for cat, mids in sorted(cat_mods.items()):
        result.append((cat, mids))
    return result
