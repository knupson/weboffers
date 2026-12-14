"""Categoría del sitio desde el dominio de la ficha de ML (domain_id).

Una sola fuente para crecer_desde_ml, corregir_categorias y el validador (match_candidates, 11/11).
"""


# 05/11: categoría del sitio desde el dominio de la ficha de ML (domain_id). Adivinarla por palabras del título de
# Amazon puso un celular en «Cámaras» (por su cámara) y un TV Box en «Almacenamiento» (por sus 32 GB).
DOMINIOS = (
    ("CELLPHONE", "Celulares"), ("SMARTPHONE", "Celulares"),
    ("TABLET", "Tablets y lectores"), ("EBOOK_READER", "Tablets y lectores"), ("E_BOOK", "Tablets y lectores"),
    ("SMARTWATCH", "Relojes"), ("FITNESS_TRACKER", "Relojes"), ("WATCH", "Relojes"),
    ("MONITOR", "Monitores"), ("MINI_PC", "Mini PCs"), ("ROUTER", "Redes"), ("NETWORK", "Redes"), ("MESH", "Redes"),
    ("HARD_DRIVE", "Almacenamiento"), ("SOLID_STATE", "Almacenamiento"), ("SSD", "Almacenamiento"),
    ("MEMORY_CARD", "Almacenamiento"), ("USB_FLASH", "Almacenamiento"), ("PEN_DRIVE", "Almacenamiento"),
    ("KEYBOARD", "Periféricos"), ("MOUSE", "Periféricos"), ("MICE", "Periféricos"), ("WEBCAM", "Periféricos"),
    ("GAME_CONSOLE", "Gaming"), ("VIDEO_GAME", "Gaming"), ("GAMEPAD", "Gaming"), ("JOYSTICK", "Gaming"),
    ("CPU", "Componentes"), ("PROCESSOR", "Componentes"), ("GRAPHICS_CARD", "Componentes"), ("MOTHERBOARD", "Componentes"),
    ("RAM_MEMOR", "Componentes"), ("POWER_SUPPL", "Componentes"), ("COMPUTER_COOLER", "Componentes"),
    ("DRONE", "Cámaras"), ("CAMERA", "Cámaras"), ("LENS", "Cámaras"), ("CAMCORDER", "Cámaras"),
    ("POWER_BANK", "Carga y energía"), ("CHARGER", "Carga y energía"),
    ("PRINTER", "Oficina"),
    ("SPEAKER", "Audio y video"), ("HEADPHONE", "Audio y video"), ("EARPHONE", "Audio y video"), ("SOUNDBAR", "Audio y video"),
    ("STREAMING", "Audio y video"), ("TV_BOX", "Audio y video"), ("TELEVISION", "Audio y video"), ("PROJECTOR", "Audio y video"),
    ("DJ_", "Audio y video"), ("MICROPHONE", "Audio y video"), ("AUDIO_INTERFACE", "Audio y video"), ("SMART_SPEAKER", "Audio y video"),
    ("VOICE_RECORDER", "Audio y video"), ("TURNTABLE", "Audio y video"),
)


def categoria_ml(domain_id):
    dominio = (domain_id or "").upper()
    return next((cat for clave, cat in DOMINIOS if clave in dominio), "")


# 11/11: el validador NO usa la búsqueda por subcadena de arriba (revisor: «BABY_MONITORS» → Monitores, «STOPWATCHES»
# → Relojes, «FOOD_PROCESSORS» → Componentes, «CAMERA_BACKPACKS» → Cámaras). Sólo dominios exactos, cada uno leído
# en una ficha real de ML. Para sumar uno: leer /products/<id> de un par real y agregarlo con su ejemplo.
DOMINIOS_EXACTOS = {
    "MLA-WRISTWATCHES": "Relojes",                                  # Bulova 96B469, Casio DW-H5600 (MLA68598714)
    "MLA-HARD_DRIVES_AND_SSDS": "Almacenamiento",                   # Samsung 9100 PRO 2TB (MLA58973109)
    "MLA-DESKTOP_COMPUTER_POWER_SUPPLIES": "Componentes",           # CORSAIR RM1000x (MLA64603822)
    "MLA-COMPUTER_MONITORS": "Monitores",                           # ARZOPA Z1FC (MLA46016089)
    # 12/11: de las 25 filas de altas-revision.json sin categoría y del catálogo publicado.
    "MLA-HARD_DRIVES_AND_SSDS_ENCLOSURES": "Almacenamiento",        # Synology DS223 (MLA2071000151), UGREEN DXP2800 (MLA52659246)
    "MLA-COMBINED_TOOL_KITS": "Herramientas",                       # Flexcut SK107 (MLA62738921)
    # 13/11 (Alejandro): llaves de impacto. ML junta en este dominio atornilladores eléctricos y llaves de impacto.
    "MLA-ELECTRIC_SCREWDRIVERS_AND_IMPACT_WRENCHES": "Herramientas",  # Milwaukee 2962-20 (MLA44953790)
    # 17/11: categorías que ya existen en el sitio (6 Cámaras y 6 Herramientas publicadas en catalog-auto.json).
    "MLA-CAMERA_FLASHES": "Cámaras",                                # Godox TT685II-C (MLA79386702)
    "MLA-ELECTRIC_RECIPROCATING_SAWS": "Herramientas",              # DeWalt DCS369B (MLA27346009)
    "MLA-MULTIMETERS": "Herramientas",                              # 19/11: Klein Tools ET600 (MLA70506968)
    "MLA-LASER_METERS": "Herramientas",                             # 20/11: Bosch GLM165-25G (MLA37183376)
    "MLA-TONER_DRUMS": "Oficina",                                   # 20/11: Brother DR830 (MLA39172442)
    "MLA-TOY_BUILDING_SETS": "Juguetes",                          # LEGO 10327 (MLA30924256); 28 publicados en Juguetes
    # Ubiquiti G5 Turret Ultra (MLA47225060), publicada en «Herramientas» por la raíz «Tools & Home Improvement».
    # Los Ring de «Hogar» son del catálogo manual (data/catalog.json) y no pasan por el validador.
    "MLA-SURVEILLANCE_CAMERAS": "Cámaras",
    # 12/11 (Alejandro): Hogar ya existe en el sitio (Ring, Roborock).
    "MLA-DIGITAL_WEATHER_STATIONS": "Hogar",                        # Ambient Weather WS-2000 (MLA37550577)
    "MLA-GAS_DETECTORS": "Hogar",                                   # Airthings View Plus 2960 (MLA64662968)
    # 12/11 (Alejandro): categoría nueva. Estuches, cordones y lentes de repuesto tienen otros dominios en ML y
    # además match_candidates los excluye por el título de Amazon (ACCESORIOS_POR_DOMINIO).
    "MLA-SUNGLASSES": "Anteojos",                                   # Burberry BE3133 (MLA46288980), Gucci GG0036SN (MLA50793480)
    # 12/11 (Alejandro): categoría nueva Mochilas. Fundas de lluvia, correas u organizadores: match_candidates.
    "MLA-BACKPACKS": "Mochilas",                                    # Osprey Tropos (MLA38592292), Timbuk2 Q 2.0 (MLA38263799)
    "MLA-LAPTOP_BRIEFCASES": "Mochilas",                            # Bellroy Via Work 14L (MLA62969897)
    # 29/11: SteelSeries Apex Pro Mini Gen 3 (MLA62441725) y Apex Pro TKL Wireless Gen 3 (MLA43643498); 26 en Periféricos.
    "MLA-PC_KEYBOARDS": "Periféricos",
    # 02/12 (Alejandro aprobó el par): GL.iNet GL-BE6500 Flint 3e (MLA65234721); 16 en Redes en data/catalog.json.
    "MLA-ROUTERS_AND_WIRELESS_SYSTEMS": "Redes",
    # 04/12 (Alejandro aprobó los pares): dominios leídos en REVISION_CATEGORIA de la cadena del 04/12 07:22 y 07:25.
    "MLA-RAM_MEMORY_MODULES": "Componentes",                        # Corsair CMK16GX4M2E3200C16 (MLA22251726)
    "MLA-POWER_GRINDERS": "Herramientas",                           # DeWalt DCG413B (MLA14033351)
    # 14/12 (Alejandro aprobó el par): pinzas amperométricas, junto a MLA-MULTIMETERS. REVISION_CATEGORIA del 13 y 14/12.
    "MLA-CLAMP_METERS": "Herramientas",                             # Fluke 302+ 400A (MLA21090756)
}


def categoria_ml_exacta(domain_id):
    return DOMINIOS_EXACTOS.get((domain_id or "").upper(), "")
