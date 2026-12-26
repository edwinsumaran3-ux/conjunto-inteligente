#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
DXF → BIM Pro — Pipeline profesional DXF → IFC4 + Gemelo Digital
================================================================
Genera:
  1. IFC4 con estructura espacial (Site→Building→Storey→Space→Elemento)
  2. Propiedades Pset + cantidades Qto + clasificación Uniclass 2015
  3. Sensores IoT (IfcSensor) anclados a espacios — base del gemelo digital
  4. Visor web BIM embebido: árbol espacial, inspector de propiedades,
     corte por caja de sección, herramienta de medición, sol dinámico,
     mini-mapa por planta y recorrido en primera persona.
  5. Autocompletado residencial conceptual cuando el DXF identifica una
     vivienda de dos niveles, faltan disciplinas y existen cotas de huella.

Uso:
    python dxf_to_bim_pro.py modelo.dxf --out edificio --title "Mi Proyecto"

Requiere: ezdxf, ifcopenshell, numpy   (pip install -r requirements.txt)
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import logging
import math
import re
import struct
import sys
import time
from collections import Counter
from dataclasses import dataclass, replace
from html import escape as escape_html
from pathlib import Path
import unicodedata

from ezdxf import bbox as dxf_bbox
from ezdxf import units as dxf_units

log = logging.getLogger("bimpro")
logging.basicConfig(level=logging.INFO, format="[%(levelname)s] %(message)s")

APP_NAME = "DXF→BIM Pro"
APP_VERSION = "2.8.0"
WINDOW_SYMBOL_GAP_M = 0.06
WINDOW_SYMBOL_MIN_ENTITIES = 5
WINDOW_SYMBOL_MIN_WIDTH_M = 0.35
WINDOW_SYMBOL_MAX_WIDTH_M = 1.5
WINDOW_SYMBOL_MAX_DEPTH_M = 0.20
MAX_WALL_OPENING_WIDTH_M = 6.0
SOURCE_Z_LEVEL_TOLERANCE_M = 0.50
PXX_LAYER_PATTERN = re.compile(r"^P\d+_", re.IGNORECASE)
PXX_WALL_LAYERS = {"P01_NEGRO", "P02_NEGRO"}
PXX_ROOF_LAYER = "P03_NEGRO"
PXX_ARCHITECTURE_LAYERS = PXX_WALL_LAYERS | {PXX_ROOF_LAYER}
PXX_ARCHITECTURE_PREFIXES = ("P01_", "P02_", "P03_")
PXX_STOREY_BY_LAYER = {
    "P01_NEGRO": "Planta Baja",
    "P02_NEGRO": "Planta Alta",
}
DOOR_SYMBOL_GAP_M = 0.10
DOOR_SYMBOL_MIN_WIDTH_M = 0.60
DOOR_SYMBOL_MAX_WIDTH_M = 2.40
DOOR_SYMBOL_MAX_JAMB_LENGTH_M = 0.35
INFERRED_DOOR_HEIGHT_M = 2.10
INFERRED_DOOR_PANEL_THICKNESS_M = 0.04
INFERRED_WINDOW_SILL_M = 0.90
INFERRED_WINDOW_HEIGHT_M = 1.20
INFERRED_WINDOW_PANEL_THICKNESS_M = 0.02
ASSUMED_2D_WALL_THICKNESS_M = 0.12
ROOF_CONFIGURATIONS = {
    "pitched",
    "residential-slabs-015",
    "residential-slabs-015-pitched",
    "none",
}
CONCEPTUAL_MEP_SYSTEMS = (
    {
        "discipline": "water",
        "name": "Agua potable y sanitaria (Water Supply)",
        "predefined_type": "WATERSUPPLY",
        "proposal": "Separar conceptualmente agua potable y evacuación sanitaria.",
        "missing_inputs": "Puntos, caudales, diámetros, pendientes, presión, materiales y conexión.",
    },
    {
        "discipline": "gas",
        "name": "Gas combustible (Gas)",
        "predefined_type": "GAS",
        "proposal": "Prever un sistema de gas solo donde el servicio y los equipos del proyecto lo requieran.",
        "missing_inputs": "Equipos, consumo, trazado, ventilación, regulación, válvulas y pruebas.",
    },
    {
        "discipline": "electrical",
        "name": "Eléctrico e iluminación (Electrical)",
        "predefined_type": "ELECTRICAL",
        "proposal": "Separar conceptualmente acometida, tablero, alumbrado y tomacorrientes.",
        "missing_inputs": "Cargas, circuitos, conductores, protecciones, canalizaciones y puntos.",
    },
    {
        "discipline": "hvac",
        "name": "Climatización y ventilación (HVAC)",
        "predefined_type": "AIRCONDITIONING",
        "proposal": "Evaluar ventilación y climatización según uso y zonas del proyecto.",
        "missing_inputs": "Cargas térmicas, equipos, caudales, ductos, extracción y controles.",
    },
    {
        "discipline": "fire",
        "name": "Protección contra incendios (Fire Protection)",
        "predefined_type": "FIREPROTECTION",
        "proposal": "Reservar el alcance de detección y protección contra incendios para diseño especializado.",
        "missing_inputs": "Ocupación, riesgo, estrategia, equipos, caudales, cobertura y aprobación.",
    },
)

# ══════════════════════════════════════════════════════════════════
# 1 · CONFIGURACIÓN SEMÁNTICA — edita estas reglas según tus capas DXF
# ══════════════════════════════════════════════════════════════════
@dataclass
class LayerRule:
    pattern: str            # regex sobre el nombre de capa (insensible)
    ifc_class: str          # clase IFC4 del elemento
    category: str           # categoría en el visor y agrupación
    kind: str = "solid"     # solid | wall | slab | space | ignore
    height: float = 2.70    # altura de extrusión (m)
    thickness: float = 0.12 # espesor para muros tipo cinta
    color: tuple = (0.82, 0.80, 0.76, 0.0)   # RGBA (A>0 = transparente)
    mep_discipline: str | None = None


MEP_LAYER_RULES = [
    LayerRule(r"DIFUSOR|REJILLA|TERMINAL[-_ ]?AIRE|AIR[-_ ]?TERMINAL|GRILLE|REGISTER",
              "IfcAirTerminal", "MEP - HVAC", "solid", 0.15, 0.05,
              (0.12, 0.68, 0.70, 0.0), "hvac"),
    LayerRule(r"SPRINKLER|ROCIADOR|HIDRANTE|INCENDIO|FIRE[-_ ]?PROTECTION",
              "IfcFireSuppressionTerminal", "MEP - Incendio", "solid", 0.15, 0.05,
              (0.88, 0.15, 0.12, 0.0), "fire"),
    LayerRule(r"TOMACORRIENTE|TOMAS?\b|OUTLET|SOCKET|CONTACTO",
              "IfcOutlet", "MEP - Electricidad", "solid", 0.15, 0.05,
              (0.95, 0.82, 0.12, 0.0), "electrical"),
    LayerRule(r"TABLERO|PANEL[-_ ]?ELECTRIC|ELECTRIC[-_ ]?PANEL|DISTRIBUCION[-_ ]?ELECTR",
              "IfcElectricDistributionBoard", "MEP - Electricidad", "solid", 0.15, 0.05,
              (0.95, 0.82, 0.12, 0.0), "electrical"),
    LayerRule(r"LUMINARIA|LAMPARA|LUZ|LUCES|LIGHT[-_ ]?FIXTURE",
              "IfcLightFixture", "MEP - Electricidad", "solid", 0.15, 0.05,
              (0.95, 0.82, 0.12, 0.0), "electrical"),
    LayerRule(r"G[-_ ]?GAS|GAS(?:ODUCTO)?|GAS[-_ ]?PIPE|TUB[-_ ]?GAS",
              "IfcPipeSegment", "MEP - Gas", "solid", 0.15, 0.05,
              (0.95, 0.62, 0.12, 0.0), "gas"),
    LayerRule(r"P[-_ ]?AGUA|AGUA|HIDRAUL|HIDROSANIT|PLUMBING|WATER[-_ ]?PIPE|TUB[-_ ]?(?:AGUA|HID|SAN)",
              "IfcPipeSegment", "MEP - Agua", "solid", 0.15, 0.05,
              (0.10, 0.42, 0.85, 0.0), "water"),
    LayerRule(r"HVAC|CLIMAT|DUCTO|DUCT\b|VENTILACION|AIRE[-_ ]?ACOND",
              "IfcDuctSegment", "MEP - HVAC", "solid", 0.15, 0.05,
              (0.12, 0.68, 0.70, 0.0), "hvac"),
    LayerRule(r"SANITARI|PLUMBING|\bWC\b|LAVABO|LAVADERO|TARJA|GRIFO|DUCHA|REGADERA|INODORO|TOILET|SINK",
              "IfcSanitaryTerminal", "Sanitarios", "solid", 0.60, 0.00,
              (0.86, 0.88, 0.90, 0.0), "water"),
]

DEFAULT_RULES = [
    LayerRule(r"HATCH|PATT(?:ERN)?|TRAMA",               "","", "ignore"),
    LayerRule(r"(?:^|[-_ ])(?:MUROS?|PARED|WALL)(?:$|[-_ ])", "IfcWall",       "Muros",      "wall", 2.70, 0.12, (1.0, 1.0, 1.0, 0.0)),
    LayerRule(r"VENTANA|WINDOW|VIDRIO|GLASS",            "IfcWindow",            "Ventanas",   "solid",1.40, 0.06, (0.55, 0.75, 0.85, 0.75)),
    LayerRule(r"PUERTA|DOOR|PORTON",                     "IfcDoor",              "Puertas",    "solid",2.10, 0.08, (0.46, 0.33, 0.21, 0.0)),
    LayerRule(r"(?:VIGA|BEAM|TRABE).*(?:CIMENTACI[ÓO]N|FUNDACI[ÓO]N)|(?:CIMENTACI[ÓO]N|FUNDACI[ÓO]N).*(?:VIGA|BEAM|TRABE)", "IfcBeam", "Vigas de cimentación", "solid",0.50, 0.20, (0.50, 0.50, 0.54, 0.0)),
    LayerRule(r"(?:^|[-_])STR[-_]COL(?:$|[-_])",         "IfcColumn",            "Columnas",   "solid",2.70, 0.30, (0.55, 0.55, 0.58, 0.0)),
    LayerRule(r"(?:^|[-_])STR[-_]FOOT(?:ING)?(?:$|[-_])|ZAPATAS?|CIMENTACI[ÓO]N(?:ES)?|FOUNDATIONS?", "IfcFooting", "Cimentaciones", "solid",0.05, 0.05, (0.46, 0.62, 0.48, 0.0)),
    LayerRule(r"COLUM|COLUMN|PILAR",                     "IfcColumn",            "Columnas",   "solid",2.70, 0.30, (0.55, 0.55, 0.58, 0.0)),
    LayerRule(r"VIGA|BEAM",                              "IfcBeam",              "Vigas",      "solid",0.50, 0.20, (0.50, 0.50, 0.54, 0.0)),
    LayerRule(r"ESCALERA|STAIR|RAMP",                    "IfcStair",             "Escaleras",  "solid",2.70, 0.00, (0.58, 0.56, 0.52, 0.0)),
    LayerRule(r"ARQ[-_]?PLACAS|LOSA|FIRME|ENTREPISO|SLAB", "IfcSlab",           "Losas",      "slab", 0.15, 0.00, (0.63, 0.63, 0.65, 0.0)),
    LayerRule(r"AZOTEA|CUBIERTA|TECHO|ROOF",             "IfcRoof",              "Cubiertas",  "slab", 0.15, 0.00, (0.42, 0.40, 0.40, 0.0)),
    LayerRule(r"^M[-_](?:THIN|VISIBLE|HIDDEN)$",         "IfcBuildingElementProxy", "Geometría CAD preservada", "solid",0.15, 0.03, (0.55, 0.58, 0.62, 0.0)),
    LayerRule(r"^P\d+_",                                 "IfcBuildingElementProxy", "Geometría CAD preservada", "solid",0.15, 0.03, (0.55, 0.58, 0.62, 0.0)),
    LayerRule(r"ESPACIO|ESTANCIA|AREA|SPACE|HABIT|ROOM", "IfcSpace",            "Espacios",   "space",2.60, 0.00, (0.45, 0.65, 0.80, 0.85)),
    LayerRule(r"MOBILIARIO|MUEBLE|FURNITURE",            "IfcFurnishingElement", "Mobiliario", "solid",0.85, 0.03, (0.62, 0.50, 0.36, 0.0)),
    *MEP_LAYER_RULES,
    LayerRule(r"TEXTO|TEXT|DIM|COTA|ANNOT|LEADER|EJES?|AXES|AXIS|GRID", "",     "",           "ignore"),
    LayerRule(r".*",                                     "IfcBuildingElementProxy", "Otros",   "ignore",0.40, 0.05, (0.70, 0.70, 0.72, 0.0)),
]


def _slab_predefined_type(layer: str) -> str | None:
    tokens = set(re.findall(r"[A-Z0-9]+", layer.upper()))
    roof_markers = {"AZOTEA", "CUBIERTA", "TECHO", "ROOF"}
    floor_markers = {"ENTREPISO", "FIRME", "FLOOR", "PISO", "PLACA", "PLACAS"}
    is_roof = bool(tokens & roof_markers)
    is_floor = bool(tokens & floor_markers)
    if is_roof == is_floor:
        return None
    return "ROOF" if is_roof else "FLOOR"


MOBILIARIO_IFC_CLASSES = {
    "SILLA_OFICINA": {
        "ifc_class": "IfcFurnishingElement", "predefined_type": "NOTDEFINED",
        "object_type": "Silla de oficina ergonómica", "material": "Tapizado tela / Metal cromado",
        "color_rgb": (0.2, 0.3, 0.5), "height": 1.0, "bbox": (0.6, 0.6, 1.0),
    },
    "SILLA_VISITA": {
        "ifc_class": "IfcFurnishingElement", "predefined_type": "NOTDEFINED",
        "object_type": "Silla visita apilable", "material": "Polipropileno inyectado",
        "color_rgb": (0.9, 0.9, 0.9), "height": 0.85, "bbox": (0.5, 0.5, 0.85),
    },
    "SOFA_3P": {
        "ifc_class": "IfcFurnishingElement", "predefined_type": "NOTDEFINED",
        "object_type": "Sofá 3 plazas", "material": "Tela antimanchas / Madera pino",
        "color_rgb": (0.6, 0.4, 0.3), "height": 0.85, "bbox": (2.2, 0.9, 0.85),
    },
    "MESA_REUNION": {
        "ifc_class": "IfcFurnishingElement", "predefined_type": "NOTDEFINED",
        "object_type": "Mesa de reunión 8 personas", "material": "Melamina blanca / Metal",
        "color_rgb": (0.95, 0.95, 0.95), "height": 0.75, "bbox": (3.2, 1.4, 0.75),
    },
    "MESA_ESCRITORIO": {
        "ifc_class": "IfcFurnishingElement", "predefined_type": "NOTDEFINED",
        "object_type": "Escritorio operativo", "material": "Roble natural / Acero",
        "color_rgb": (0.75, 0.65, 0.55), "height": 0.75, "bbox": (1.6, 0.8, 0.75),
    },
    "PUESTO_TRABAJO": {
        "ifc_class": "IfcFurnishingElement", "predefined_type": "WORKSTATION",
        "object_type": "Puesto de trabajo completo", "material": "Compuesto",
        "color_rgb": (0.85, 0.85, 0.9), "height": 1.2, "bbox": (1.8, 0.9, 1.2),
    },
    "ARCHIVADOR": {
        "ifc_class": "IfcFurnishingElement", "predefined_type": "NOTDEFINED",
        "object_type": "Archivador metálico 3 cajones", "material": "Acero galvanizado",
        "color_rgb": (0.4, 0.4, 0.45), "height": 0.7, "bbox": (0.5, 0.6, 0.7),
    },
    "ARMARIO_ALTO": {
        "ifc_class": "IfcFurnishingElement", "predefined_type": "NOTDEFINED",
        "object_type": "Armario archivador alto", "material": "Melamina gris antracita",
        "color_rgb": (0.3, 0.3, 0.32), "height": 2.2, "bbox": (1.0, 0.45, 2.2),
    },
    "RECEPCION": {
        "ifc_class": "IfcFurnishingElement", "predefined_type": "NOTDEFINED",
        "object_type": "Mostrador recepción curvo", "material": "Corian blanco / LED",
        "color_rgb": (0.98, 0.98, 0.98), "height": 1.1, "bbox": (3.0, 1.0, 1.1),
    },
    "BANCO_ESPERA": {
        "ifc_class": "IfcFurnishingElement", "predefined_type": "NOTDEFINED",
        "object_type": "Banco espera 4 plazas", "material": "Acero inoxidable / Poliuretano",
        "color_rgb": (0.5, 0.5, 0.55), "height": 0.45, "bbox": (2.4, 0.6, 0.45),
    },
    "TAQUILLA": {
        "ifc_class": "IfcFurnishingElement", "predefined_type": "NOTDEFINED",
        "object_type": "Taquilla personal", "material": "Acero laminado",
        "color_rgb": (0.2, 0.5, 0.7), "height": 1.8, "bbox": (0.4, 0.5, 1.8),
    },
    "NEVERA": {
        "ifc_class": "IfcFurnishingElement", "predefined_type": "NOTDEFINED",
        "object_type": "Nevera combi 300L", "material": "Acero inoxidable",
        "color_rgb": (0.75, 0.75, 0.78), "height": 1.85, "bbox": (0.7, 0.7, 1.85),
    },
    "MICROONDAS": {
        "ifc_class": "IfcFurnishingElement", "predefined_type": "NOTDEFINED",
        "object_type": "Microondas integrable", "material": "Acero negro",
        "color_rgb": (0.1, 0.1, 0.1), "height": 0.38, "bbox": (0.6, 0.35, 0.38),
    },
    "CAFETERA": {
        "ifc_class": "IfcFurnishingElement", "predefined_type": "NOTDEFINED",
        "object_type": "Máquina café espresso", "material": "Acero / Negro",
        "color_rgb": (0.15, 0.15, 0.15), "height": 0.45, "bbox": (0.4, 0.45, 0.45),
    },
    "MESAS_COMEDOR": {
        "ifc_class": "IfcFurnishingElement", "predefined_type": "DININGTABLE",
        "object_type": "Mesa comedor 6 personas", "material": "Roble macizo",
        "color_rgb": (0.65, 0.5, 0.35), "height": 0.75, "bbox": (1.8, 0.9, 0.75),
    },
    "ARMARIO_LIMPIEZA": {
        "ifc_class": "IfcFurnishingElement", "predefined_type": "NOTDEFINED",
        "object_type": "Armario productos limpieza", "material": "Resina plástica",
        "color_rgb": (0.9, 0.9, 0.2), "height": 1.9, "bbox": (0.9, 0.4, 1.9),
    },
    "CARRO_LIMPIEZA": {
        "ifc_class": "IfcFurnishingElement", "predefined_type": "NOTDEFINED",
        "object_type": "Carro limpieza profesional", "material": "Plástico HDPE",
        "color_rgb": (0.8, 0.2, 0.2), "height": 1.0, "bbox": (0.8, 0.5, 1.0),
    },
    "CAMA_KING_SIZE": {
        "ifc_class": "IfcFurnishingElement", "predefined_type": "NOTDEFINED",
        "object_type": "Cama king size", "material": "Textil / madera",
        "color_rgb": (0.76, 0.70, 0.61), "height": 0.55, "bbox": (2.0, 2.0, 0.55),
    },
    "CAMA": {
        "ifc_class": "IfcFurnishingElement", "predefined_type": "NOTDEFINED",
        "object_type": "Cama", "material": "Textil / madera",
        "color_rgb": (0.76, 0.70, 0.61), "height": 0.55, "bbox": (1.5, 2.0, 0.55),
    },
    "SILLA_COMEDOR": {
        "ifc_class": "IfcFurnishingElement", "predefined_type": "NOTDEFINED",
        "object_type": "Silla de comedor", "material": "Madera / tapizado",
        "color_rgb": (0.66, 0.54, 0.42), "height": 0.85, "bbox": (0.5, 0.5, 0.85),
    },
    "SILLA": {
        "ifc_class": "IfcFurnishingElement", "predefined_type": "NOTDEFINED",
        "object_type": "Silla", "material": "Material según plano",
        "color_rgb": (0.78, 0.78, 0.76), "height": 0.85, "bbox": (0.5, 0.5, 0.85),
    },
    "SILLON_PEQUENO": {
        "ifc_class": "IfcFurnishingElement", "predefined_type": "NOTDEFINED",
        "object_type": "Sillón pequeño", "material": "Tela / madera",
        "color_rgb": (0.62, 0.48, 0.37), "height": 0.82, "bbox": (0.9, 0.9, 0.82),
    },
    "SILLON": {
        "ifc_class": "IfcFurnishingElement", "predefined_type": "NOTDEFINED",
        "object_type": "Sillón", "material": "Tela / madera",
        "color_rgb": (0.62, 0.48, 0.37), "height": 0.82, "bbox": (0.9, 0.9, 0.82),
    },
    "BANCO_BARRA": {
        "ifc_class": "IfcFurnishingElement", "predefined_type": "NOTDEFINED",
        "object_type": "Banco para barra", "material": "Madera / metal",
        "color_rgb": (0.58, 0.47, 0.36), "height": 1.05, "bbox": (0.45, 0.45, 1.05),
    },
    "BURO": {
        "ifc_class": "IfcFurnishingElement", "predefined_type": "NOTDEFINED",
        "object_type": "Buró", "material": "Madera",
        "color_rgb": (0.66, 0.54, 0.42), "height": 0.55, "bbox": (0.5, 0.45, 0.55),
    },
    "ESTUFA": {
        "ifc_class": "IfcFurnishingElement", "predefined_type": "NOTDEFINED",
        "object_type": "Estufa", "material": "Acero / vidrio",
        "color_rgb": (0.28, 0.29, 0.30), "height": 0.90, "bbox": (0.75, 0.70, 0.90),
    },
    "LAVADORA": {
        "ifc_class": "IfcFurnishingElement", "predefined_type": "NOTDEFINED",
        "object_type": "Lavadora", "material": "Acero esmaltado",
        "color_rgb": (0.88, 0.88, 0.86), "height": 0.90, "bbox": (0.65, 0.65, 0.90),
    },
}

MOBILIARIO_IFC_ALIASES = {
    "SOFA_3P": ("SOFA 3P", "SOFA 3 PLAZAS"),
    "MESA_REUNION": ("MESA DE REUNION",),
    "MESA_ESCRITORIO": ("ESCRITORIO", "MESA DE ESCRITORIO"),
    "PUESTO_TRABAJO": ("PUESTO DE TRABAJO", "WORKSTATION"),
    "ARMARIO_ALTO": ("ARMARIO ALTO", "CLOSET ALTO"),
    "BANCO_ESPERA": ("BANCO DE ESPERA",),
    "MESAS_COMEDOR": ("MESA COMEDOR", "MESA DE COMEDOR"),
    "CAMA_KING_SIZE": ("CAMA KING", "CAMA KING SIZE"),
    "SILLA_COMEDOR": ("SILLA COMEDOR", "SILLA DE COMEDOR"),
    "SILLON_PEQUENO": ("SILLON PEQUENO", "SILLON CHICO"),
    "BANCO_BARRA": ("BANCO BARRA", "BANCO DE BARRA"),
    "NEVERA": ("REFRIGERADOR", "FRIDGE"),
}

@dataclass
class Storey:
    name: str
    elev: float
    top: float
    source: str = "UNSPECIFIED"
    top_source: str = "UNSPECIFIED"

def default_storeys() -> list:
    return [
        Storey("Planta Baja", 0.0, 3.0, "DEFAULT_ASSUMPTION", "DEFAULT_ASSUMPTION"),
        Storey("Planta Alta", 3.0, 6.0, "DEFAULT_ASSUMPTION", "DEFAULT_ASSUMPTION"),
        Storey("Azotea", 6.0, 1e9, "DEFAULT_ASSUMPTION", "NOT_APPLICABLE"),
    ]

def storey_of(z: float, storeys: list) -> Storey:
    for s in storeys:
        if s.elev - 0.01 <= z < s.top:
            return s
    return storeys[0] if z < storeys[0].elev else storeys[-1]


def _floor_markers(doc, scale: float, storeys: list) -> list:
    by_name = {storey.name.casefold(): storey for storey in storeys}
    markers = []
    for entity in doc.modelspace().query("TEXT MTEXT"):
        text = entity.plain_text() if entity.dxftype() == "MTEXT" else entity.dxf.text
        normalized = re.sub(r"[^A-Z0-9]+", " ", text.upper())
        if (
            "PLANTA BAJA" in normalized
            or "PRIMER PISO" in normalized
            or "FIRST FLOOR" in normalized
            or re.search(
                r"\b(?:PLANTA|PISO|NIVEL|LEVEL|FLOOR|STORY|STOREY)\s*0*1\b",
                normalized,
            )
        ):
            name = "Planta Baja"
        elif (
            "PLANTA ALTA" in normalized
            or "SEGUNDO PISO" in normalized
            or "SEGUNDO NIVEL" in normalized
            or "SECOND FLOOR" in normalized
            or "UPPER FLOOR" in normalized
            or re.search(
                r"\b(?:PLANTA|PISO|NIVEL|LEVEL|FLOOR|STORY|STOREY)\s*0*2\b",
                normalized,
            )
        ):
            name = "Planta Alta"
        else:
            continue
        storey = by_name.get(name.casefold())
        if storey is None:
            continue
        insert = entity.dxf.insert
        markers.append((float(insert.x) * scale, float(insert.y) * scale, storey))

    if len({marker[2].name for marker in markers}) < 2:
        return []
    return markers


def _layer_level_number(layer: str) -> int | None:
    normalized = re.sub(r"[^A-Z0-9]+", " ", (layer or "").upper())
    match = re.search(
        r"\b(?:NIVEL|PISO|PLANTA|LEVEL|FLOOR|STORY|STOREY)\s*0*(\d+)\b",
        normalized,
    )
    if not match:
        return None
    number = int(match.group(1))
    return number if number >= 1 else None


def _level_elevation_overrides(doc) -> dict[int, float]:
    overrides = {}
    marker_pattern = re.compile(
        r"\bBIM_LEVEL_ELEVATION\s*:\s*0*(\d+)\s*=\s*([-+]?\d+(?:[.,]\d+)?)",
        re.IGNORECASE,
    )
    for entity in doc.modelspace().query("TEXT MTEXT"):
        text = entity.plain_text() if entity.dxftype() == "MTEXT" else entity.dxf.text
        match = marker_pattern.search(text)
        if not match:
            continue
        level = int(match.group(1))
        elevation = float(match.group(2).replace(",", "."))
        if level < 1 or not math.isfinite(elevation):
            raise ValueError("La metadata de elevación de niveles del DXF no es válida.")
        if level in overrides and not math.isclose(overrides[level], elevation, abs_tol=1e-6):
            raise ValueError(f"El DXF declara elevaciones contradictorias para el nivel {level}.")
        overrides[level] = elevation
    ordered = sorted(overrides.items())
    if any(
        current_elevation <= previous_elevation
        for (_, previous_elevation), (_, current_elevation) in zip(ordered, ordered[1:])
    ):
        raise ValueError("Las elevaciones IFC de los niveles deben aumentar estrictamente.")
    return overrides


def _storeys_from_level_layers(doc) -> list[Storey] | None:
    numbers = {
        number
        for entity in doc.modelspace()
        if (number := _layer_level_number(str(entity.dxf.get("layer", "")))) is not None
    }
    elevation_overrides = _level_elevation_overrides(doc)
    if not numbers and not elevation_overrides:
        return None
    numbers.update(elevation_overrides)
    highest = max(numbers)
    elevations = {
        number: elevation_overrides.get(number, (number - 1) * 3.2)
        for number in range(1, highest + 1)
    }
    if any(
        elevations[number] <= elevations[number - 1]
        for number in range(2, highest + 1)
    ):
        raise ValueError("Las elevaciones IFC de los niveles deben aumentar estrictamente.")

    has_source_z = _has_nonzero_source_z(doc)
    storeys = []
    for number in range(1, highest + 1):
        name = "Planta Baja" if number == 1 else "Planta Alta" if number == 2 else f"Planta {number}"
        elevation = elevations[number]
        top = elevations[number + 1] if number < highest else elevation + 3.2
        source = (
            "DXF_LEVEL_ELEVATION"
            if number in elevation_overrides
            else (
                "LAYER_NUMBER_2D_ASSUMPTION"
                if not has_source_z
                else "LAYER_NUMBER_ASSUMPTION"
            )
        )
        top_source = (
            "DXF_LEVEL_ELEVATION"
            if number < highest and number + 1 in elevation_overrides
            else "LEVEL_HEIGHT_ASSUMPTION"
        )
        storeys.append(Storey(name, elevation, top, source, top_source))
    last_interval = elevations[highest] - elevations[highest - 1] if highest > 1 else 3.2
    storeys.append(Storey(
        "Azotea",
        elevations[highest] + last_interval,
        1e9,
        "INFERRED_FROM_LEVEL_INTERVAL",
        "NOT_APPLICABLE",
    ))
    return storeys


def _storeys_from_floor_texts(doc) -> list[Storey] | None:
    labels = {}
    height_source = (
        "TEXT_LABEL_HEIGHT_ASSUMPTION"
        if _has_nonzero_source_z(doc)
        else "TEXT_LABEL_2D_ASSUMPTION"
    )
    for entity in doc.modelspace().query("TEXT MTEXT"):
        text = entity.plain_text() if entity.dxftype() == "MTEXT" else entity.dxf.text
        normalized = re.sub(r"[^A-Z0-9]+", " ", text.upper())
        if (
            "PLANTA BAJA" in normalized
            or "PRIMER PISO" in normalized
            or "FIRST FLOOR" in normalized
            or re.search(
                r"\b(?:PLANTA|PISO|NIVEL|LEVEL|FLOOR|STORY|STOREY)\s*0*1\b",
                normalized,
            )
        ):
            name = "Planta Baja"
        elif (
            "PLANTA ALTA" in normalized
            or "SEGUNDO PISO" in normalized
            or "SEGUNDO NIVEL" in normalized
            or "SECOND FLOOR" in normalized
            or "UPPER FLOOR" in normalized
            or re.search(
                r"\b(?:PLANTA|PISO|NIVEL|LEVEL|FLOOR|STORY|STOREY)\s*0*2\b",
                normalized,
            )
        ):
            name = "Planta Alta"
        else:
            continue
        insert = entity.dxf.insert
        labels[name] = (float(insert.x), float(insert.y))

    if {"Planta Baja", "Planta Alta"} <= set(labels):
        if math.dist(labels["Planta Baja"], labels["Planta Alta"]) <= 1e-6:
            return [Storey(
                "Planta Baja", 0.0, 3.0, "TEXT_LABEL_POSITION",
                "SINGLE_LEVEL_HEIGHT_ASSUMPTION",
            )]
        return [
            Storey(
                "Planta Baja", 0.0, 3.0, "TEXT_LABEL_POSITION",
                height_source,
            ),
            Storey(
                "Planta Alta", 3.0, 6.0, height_source,
                height_source,
            ),
        ]
    if labels:
        name = next(iter(labels))
        return [Storey(
            name, 0.0, 3.0, height_source,
            "SINGLE_LEVEL_HEIGHT_ASSUMPTION",
        )]
    return None


def _storeys_from_pxx_plan_sheets(doc) -> list[Storey] | None:
    layers = {
        str(entity.dxf.get("layer", ""))
        for entity in doc.modelspace()
    }
    if not PXX_ARCHITECTURE_LAYERS <= layers:
        return None
    return [
        Storey(
            "Planta Baja", 0.0, 2.7,
            "PXX_PLAN_SHEET_ASSUMPTION",
            "PXX_PLAN_SHEET_ASSUMPTION",
        ),
        Storey(
            "Planta Alta", 2.7, 5.2,
            "PXX_PLAN_SHEET_ASSUMPTION",
            "PXX_PLAN_SHEET_ASSUMPTION",
        ),
        Storey(
            "Azotea", 5.2, 8.4,
            "PXX_PLAN_SHEET_ASSUMPTION",
            "NOT_APPLICABLE",
        ),
    ]


def _pxx_sheet_origins(doc) -> dict[str, tuple[float, float]]:
    origins = {}
    for entity in doc.modelspace():
        layer = str(getattr(entity.dxf, "layer", ""))
        if layer not in PXX_ARCHITECTURE_LAYERS or entity.dxftype() != "LWPOLYLINE":
            continue
        with entity.points() as point_iterator:
            points = [
                (float(point[0]), float(point[1]))
                for point in point_iterator
            ]
        if not points:
            continue
        origin = origins.setdefault(
            layer,
            (min(point[0] for point in points), min(point[1] for point in points)),
        )
        origins[layer] = (
            min(origin[0], min(point[0] for point in points)),
            min(origin[1], min(point[1] for point in points)),
        )
    return origins


def storeys_from_dxf(doc, fallback: list[Storey] | None = None) -> list[Storey]:
    discovered = (
        _storeys_from_pxx_plan_sheets(doc)
        or _storeys_from_level_layers(doc)
        or _storeys_from_floor_texts(doc)
    )
    if discovered:
        return discovered
    if fallback and len(fallback) == 1:
        return fallback
    return [Storey(
        "Planta Baja", 0.0, 3.0, "SINGLE_LEVEL_ASSUMPTION",
        "SINGLE_LEVEL_HEIGHT_ASSUMPTION",
    )]


def unit_scale_to_meters(doc, unit_override: str = "header") -> float:
    if unit_override == "m":
        return 1.0
    if unit_override == "mm":
        return dxf_units.conversion_factor(dxf_units.MM, dxf_units.M)
    if unit_override == "cm":
        return dxf_units.conversion_factor(dxf_units.CM, dxf_units.M)
    if unit_override == "in":
        return dxf_units.conversion_factor(dxf_units.IN, dxf_units.M)
    if unit_override != "header":
        raise ValueError("La unidad debe ser 'header', 'm', 'mm', 'cm' o 'in'.")
    try:
        units_code = int(doc.header.get("$INSUNITS", 0) or 0)
    except (TypeError, ValueError, OverflowError):
        units_code = 0
    try:
        return dxf_units.conversion_factor(units_code, dxf_units.M)
    except (TypeError, ValueError, OverflowError):
        return 1.0

def _normalized_semantics(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value or "")
    return re.sub(r"[^A-Z0-9]+", " ", normalized.upper()).strip()


def _mixed_door_window_layer(layer: str) -> bool:
    normalized = _normalized_semantics(layer)
    has_door = any(token in normalized for token in ("PUERTA", "DOOR", "PORTON"))
    has_window = any(token in normalized for token in ("VENTANA", "WINDOW", "VIDRIO", "GLASS"))
    return has_door and has_window


def _opening_class_from_name(name: str | None) -> str | None:
    normalized = _normalized_semantics(name or "")
    has_door = any(token in normalized for token in ("PUERTA", "DOOR", "PORTON"))
    has_window = any(token in normalized for token in ("VENTANA", "WINDOW", "VIDRIO", "GLASS"))
    if has_door == has_window:
        return None
    return "IfcDoor" if has_door else "IfcWindow"


def _rule_for_ifc_class(ifc_class: str, rules: list) -> LayerRule:
    return next((rule for rule in rules if rule.ifc_class == ifc_class), rules[-1])


def _mep_rule_for_block_name(block_name: str | None, rules: list) -> LayerRule | None:
    if not block_name:
        return None
    normalized_block = _normalized_semantics(block_name)
    return next(
        (
            rule for rule in rules
            if rule.mep_discipline and re.search(rule.pattern, normalized_block, re.IGNORECASE)
        ),
        None,
    )


def match_rule(layer: str, rules: list) -> LayerRule:
    if _mixed_door_window_layer(layer):
        return LayerRule(
            "mixed-door-window",
            "IfcBuildingElementProxy",
            "Ambiguos Puertas/Ventanas",
            "ignore",
        )
    for r in rules:
        if re.search(r.pattern, layer or "0", re.IGNORECASE):
            return r
    return rules[-1]


def _rule_for_element(
    layer: str,
    block_name: str | None,
    rules: list,
    mixed_geometry_evidence: tuple[str, str] | None = None,
) -> tuple[LayerRule, str, str]:
    block_mep_rule = _mep_rule_for_block_name(block_name, rules)
    if block_mep_rule:
        return (
            block_mep_rule,
            "PROPOSED",
            f"BLOCK_NAME:{block_name}; MEP_DISCIPLINE:{block_mep_rule.mep_discipline}",
        )
    if _mixed_door_window_layer(layer):
        ifc_class = _opening_class_from_name(block_name)
        if ifc_class:
            evidence = f"BLOCK_NAME:{block_name}"
            return _rule_for_ifc_class(ifc_class, rules), "INFERRED_REQUIRES_REVIEW", evidence
        if mixed_geometry_evidence:
            ifc_class, evidence = mixed_geometry_evidence
            if ifc_class in {"IfcDoor", "IfcWindow"}:
                return (
                    _rule_for_ifc_class(ifc_class, rules),
                    "INFERRED_REQUIRES_REVIEW",
                    evidence,
                )
        return (
            LayerRule(
                "mixed-door-window",
                "IfcBuildingElementProxy",
                "Ambiguos Puertas/Ventanas",
                "ignore",
            ),
            "AMBIGUOUS",
            f"MIXED_LAYER:{layer}",
        )
    rule = match_rule(layer, rules)
    if rule.category == "Otros":
        return rule, "UNCLASSIFIED", f"NO_RULE_MATCH:{layer}"
    if rule.mep_discipline:
        return (
            rule,
            "PROPOSED",
            f"LAYER_RULE:{layer}; MEP_DISCIPLINE:{rule.mep_discipline}",
        )
    return rule, "PROPOSED", f"LAYER_RULE:{layer}"


def _record_exclusion(stats: dict | None, entity, layer: str, reason: str,
                      classification_status: str, candidates: tuple[str, ...] = ()) -> None:
    if stats is None:
        return
    row = {
        "handle": str(getattr(entity.dxf, "handle", "")),
        "entity_type": entity.dxftype(),
        "layer": layer,
        "block_name": (
            str(getattr(entity.dxf, "name", ""))
            if entity.dxftype() == "INSERT" else None
        ),
        "reason": reason,
        "classification_status": classification_status,
        "classification_candidates": list(candidates),
    }
    _append_excluded_row(stats, row, reason)


def _record_mesh_exclusion(stats: dict | None, record, reason: str) -> None:
    if stats is None:
        return
    source = record.psets.get("BIMPro_Source", {})
    row = {
        "handle": record.handle,
        "entity_type": source.get("DXFEntity"),
        "layer": source.get("CapaDXF"),
        "block_name": source.get("BloqueDXF"),
        "record_name": record.name,
        "ifc_class": record.ifc_class,
        "reason": reason,
        "classification_status": source.get("ClassificationStatus"),
        "classification_candidates": [],
    }
    _append_excluded_row(stats, row, reason)


def _append_excluded_row(stats: dict, row: dict, reason: str) -> None:
    stats["excluded_entity_count"] = stats.get("excluded_entity_count", 0) + 1
    reason_counts = stats.setdefault("excluded_entity_reason_counts", {})
    reason_counts[reason] = reason_counts.get(reason, 0) + 1
    rows = stats.setdefault("excluded_entities", [])
    if len(rows) < 500:
        rows.append(row)
    else:
        stats["excluded_entities_truncated"] = True

def stable_guid(key: str) -> str:
    """GUID IFC determinista (misma geometría → mismo GUID: clave para BIM)."""
    digest = hashlib.md5(key.encode("utf-8")).hexdigest()
    try:
        from ifcopenshell import guid as _g
        return _g.compress(digest)
    except ImportError as exc:
        raise RuntimeError("IfcOpenShell es necesario para generar GUID IFC válidos.") from exc

def mesh_guid(rec: "MeshRec") -> str:
    layer = rec.psets.get("BIMPro_Source", {}).get("CapaDXF", "")
    return stable_guid("|".join((rec.name, rec.handle, rec.category, layer)))

# ══════════════════════════════════════════════════════════════════
# 2 · GEOMETRÍA — triangulación por recorte de orejas + primitivas
# ══════════════════════════════════════════════════════════════════
def triangulate(pts: list) -> list:
    """pts: [(x, y)] polígono simple. Devuelve índices de triángulos."""
    n = len(pts)
    if n < 3:
        return []
    def area(a, b, c):
        return (b[0]-a[0])*(c[1]-a[1]) - (b[1]-a[1])*(c[0]-a[0])
    total = 0.0
    for i in range(n):
        total += pts[i][0]*pts[(i+1) % n][1] - pts[(i+1) % n][0]*pts[i][1]
    idx = list(range(n)) if total > 0 else list(range(n-1, -1, -1))
    tris, guard = [], 0
    while len(idx) > 3 and guard < 10000:
        guard += 1
        ear = False
        for k in range(len(idx)):
            i0, i1, i2 = idx[k-1], idx[k], idx[(k+1) % len(idx)]
            a, b, c = pts[i0], pts[i1], pts[i2]
            if area(a, b, c) <= 1e-12:
                continue
            ok = True
            for j in idx:
                if j in (i0, i1, i2):
                    continue
                p = pts[j]
                d1, d2, d3 = area(a, b, p), area(b, c, p), area(c, a, p)
                if d1 >= 0 and d2 >= 0 and d3 >= 0:
                    ok = False
                    break
            if ok:
                tris.append((i0, i1, i2))
                idx.pop(k)
                ear = True
                break
        if not ear:
            break
    if len(idx) == 3:
        tris.append((idx[0], idx[1], idx[2]))
    return tris

def poly_area(pts: list) -> float:
    return abs(sum(pts[i][0]*pts[(i+1) % len(pts)][1]
                   - pts[(i+1) % len(pts)][0]*pts[i][1]
                   for i in range(len(pts))) / 2.0)

def prism(pts3: list, h: float) -> tuple:
    """Extruye polígono plano verticalmente. → (verts, tris)."""
    z0 = min(p[2] for p in pts3)
    n = len(pts3)
    verts = [(p[0], p[1], z0) for p in pts3] + [(p[0], p[1], z0 + h) for p in pts3]
    tris = []
    for i in range(n):
        j = (i + 1) % n
        tris += [(i, j, n+j), (i, n+j, n+i)]
    for t in triangulate([(p[0], p[1]) for p in pts3]):
        tris.append(tuple(n + i for i in t))
        tris.append(tuple(reversed(t)))
    return verts, tris

def ribbon(p0: list, p1: list, h: float, th: float) -> tuple:
    """Cinta vertical con espesor (muro dibujado como línea abierta)."""
    dx, dy = p1[0]-p0[0], p1[1]-p0[1]
    L = math.hypot(dx, dy)
    if L < 1e-9:
        return [], []
    nx, ny = -dy/L*th/2.0, dx/L*th/2.0
    z0 = min(p0[2], p1[2])
    v = [(p0[0]-nx, p0[1]-ny, z0), (p0[0]+nx, p0[1]+ny, z0),
         (p1[0]+nx, p1[1]+ny, z0), (p1[0]-nx, p1[1]-ny, z0),
         (p0[0]-nx, p0[1]-ny, z0+h), (p0[0]+nx, p0[1]+ny, z0+h),
         (p1[0]+nx, p1[1]+ny, z0+h), (p1[0]-nx, p1[1]-ny, z0+h)]
    t = [(0,1,2),(0,2,3),(4,6,5),(4,7,6),
         (0,4,5),(0,5,1),(1,5,6),(1,6,2),
         (2,6,7),(2,7,3),(3,7,4),(3,4,0)]
    return v, t

def arc_midpoints(x1, y1, x2, y2, bulge, n=10):
    """Subdivisión de arcos (bulge de polilíneas DXF) en segmentos."""
    chord = math.hypot(x2-x1, y2-y1)
    if chord < 1e-12 or abs(bulge) < 1e-9:
        return []
    half = chord / 2.0
    ha = 2.0 * math.atan(abs(bulge))
    r = half / math.sin(ha)
    d = r - abs(bulge) * half
    ux, uy = (x2-x1)/chord, (y2-y1)/chord
    s = 1.0 if bulge > 0 else -1.0
    cx = (x1+x2)/2.0 - uy*d*s
    cy = (y1+y2)/2.0 + ux*d*s
    a1 = math.atan2(y1-cy, x1-cx)
    a2 = math.atan2(y2-cy, x2-cx)
    if bulge > 0:
        while a2 <= a1:
            a2 += 2*math.pi
    else:
        while a2 >= a1:
            a2 -= 2*math.pi
    return [(cx + r*math.cos(a1 + (a2-a1)*k/(n+1)),
             cy + r*math.sin(a1 + (a2-a1)*k/(n+1))) for k in range(1, n+1)]

def planar_loops(e, curve_tolerance: float = 0.01) -> list:
    """Devuelve [(puntos3D, cerrado)] en el plano de la entidad."""
    t = e.dxftype()
    try:
        if t == "LINE":
            start, end = e.dxf.start, e.dxf.end
            return [([(start.x, start.y, start.z), (end.x, end.y, end.z)], False)]
        if t == "LWPOLYLINE":
            with e.points() as point_iterator:
                raw = list(point_iterator)
            m = len(raw)
            pts = []
            for i, p in enumerate(raw):
                x, y = p[0], p[1]
                b = p[4] if len(p) > 4 else 0
                z = float(e.dxf.elevation or 0)
                pts.append((x, y, z))
                if b and (i < m-1 or e.closed):
                    j = (i+1) % m
                    pts += [(ax, ay, z) for ax, ay in arc_midpoints(x, y, raw[j][0], raw[j][1], b)]
            return [(pts, bool(e.closed))]
        if t == "POLYLINE":
            if any(bool(getattr(e, flag, False)) for flag in (
                "is_3d_polyline", "is_poly_face_mesh", "is_polygon_mesh",
            )):
                return []
            vertices = list(e.vertices)
            closed = bool(getattr(e, "is_closed", getattr(e, "closed", False)))
            pts = []
            for index, vertex in enumerate(vertices):
                point = vertex.dxf.location
                pts.append((point.x, point.y, point.z))
                bulge = float(vertex.dxf.get("bulge", 0.0) or 0.0)
                if bulge and (index < len(vertices) - 1 or closed):
                    next_index = (index + 1) % len(vertices)
                    next_point = vertices[next_index].dxf.location
                    pts.extend(
                        (arc_x, arc_y, point.z)
                        for arc_x, arc_y in arc_midpoints(
                            point.x, point.y, next_point.x, next_point.y, bulge,
                        )
                    )
            return [(pts, closed)]
        if t == "CIRCLE":
            c, r = e.dxf.center, e.dxf.radius
            return [([(c.x + r*math.cos(2*math.pi*k/40),
                       c.y + r*math.sin(2*math.pi*k/40), c.z) for k in range(40)], True)]
        if t == "ARC":
            c, r = e.dxf.center, e.dxf.radius
            a1, a2 = e.dxf.start_angle, e.dxf.end_angle
            if a2 < a1:
                a2 += 360
            n = max(4, int(abs(a2-a1)/8) + 1)
            return [([(c.x + r*math.cos(math.radians(a1+(a2-a1)*k/n)),
                       c.y + r*math.sin(math.radians(a1+(a2-a1)*k/n)), c.z)
                      for k in range(n+1)], False)]
        if t == "ELLIPSE":
            vs = e.vertices(2 * math.pi * k / 40 for k in range(41))
            return [([(v.x, v.y, v.z) for v in vs], True)]
        if t == "SPLINE":
            return [([(p.x, p.y, p.z) for p in e.control_points], bool(e.closed))]
        if t == "HATCH":
            from ezdxf.path import make_path
            path = make_path(e)
            pts = [(float(point.x), float(point.y), float(point.z)) for point in path.flattening(distance=curve_tolerance)]
            if len(pts) > 1 and math.dist(pts[0], pts[-1]) <= curve_tolerance:
                pts.pop()
            return [(pts, bool(path.is_closed))] if len(pts) >= 3 else []
    except Exception as ex:
        log.debug("Entidad %s omitida: %s", t, ex)
    return []


def _source_geometry_z_bounds(e, xf, curve_tolerance: float = 0.01) -> tuple[float, float] | None:
    entity_type = e.dxftype()
    if entity_type == "SOLID":
        points = [_point_coordinates(point) for point in e.wcs_vertices()]
    elif entity_type == "3DFACE":
        points = [_point_coordinates(e.dxf.get(f"vtx{index}")) for index in range(4)]
    elif entity_type == "MESH":
        points = [_point_coordinates(point) for point in e.vertices]
    elif entity_type == "POLYLINE":
        vertices = (
            e.indexed_faces()[0]
            if bool(getattr(e, "is_poly_face_mesh", False))
            else e.vertices
        )
        points = [
            _point_coordinates(vertex.dxf.location)
            for vertex in vertices
        ]
    else:
        points = [
            point
            for loop, _ in planar_loops(e, curve_tolerance)
            for point in loop
        ]
    if not points:
        return None
    elevations = [xf(*point)[2] for point in points]
    return min(elevations), max(elevations)


def _has_nonzero_source_z(doc) -> bool:
    for entity in doc.modelspace():
        layer = str(entity.dxf.get("layer", ""))
        if PXX_LAYER_PATTERN.match(layer):
            continue
        bounds = _source_geometry_z_bounds(
            entity, lambda x, y, z: (x, y, z),
        )
        if bounds and any(abs(elevation) > 1e-6 for elevation in bounds):
            return True
    return False


def _storeys_from_source_z_geometry(doc, rules, scale: float) -> list[Storey] | None:
    evidence = []
    roof_evidence_by_layer = {}
    for entity in doc.modelspace():
        layer = str(entity.dxf.get("layer", ""))
        rule, _, _ = _rule_for_element(layer, None, rules)
        if rule.ifc_class not in {"IfcBeam", "IfcSlab", "IfcRoof"}:
            continue
        bounds = _source_geometry_z_bounds(
            entity,
            lambda x, y, z: (x * scale, y * scale, z * scale),
        )
        if bounds is None:
            continue
        low, high = bounds
        if abs(low) > 1e-6 or abs(high) > 1e-6:
            if rule.ifc_class == "IfcRoof":
                roof_evidence_by_layer.setdefault(layer, []).append((low, high, layer))
            else:
                evidence.append((low, high, layer))
    evidence.extend(
        min(layer_evidence, key=lambda item: item[0])
        for layer_evidence in roof_evidence_by_layer.values()
    )
    if not evidence:
        return None

    grouped = []
    for low, high, layer in sorted(evidence):
        if (
            not grouped
            or low - grouped[-1]["anchor"] > SOURCE_Z_LEVEL_TOLERANCE_M
        ):
            grouped.append({"anchor": low, "elevation": low, "layers": [layer]})
        else:
            grouped[-1]["layers"].append(layer)
    if len(grouped) < 2:
        return None

    if not any(abs(group["elevation"]) <= SOURCE_Z_LEVEL_TOLERANCE_M for group in grouped):
        return [
            Storey(
                f"Nivel {index + 1} (Z={group['elevation']:.2f} m)",
                group["elevation"],
                grouped[index + 1]["elevation"]
                if index + 1 < len(grouped)
                else group["elevation"] + 3.2,
                "SOURCE_GEOMETRY_Z",
                "SOURCE_GEOMETRY_Z"
                if index + 1 < len(grouped)
                else "LEVEL_HEIGHT_ASSUMPTION",
            )
            for index, group in enumerate(grouped)
        ]

    storeys = []
    for index, group in enumerate(grouped):
        elevation = group["elevation"]
        layer_text = " ".join(group["layers"]).upper()
        if index == 0 and abs(elevation) <= SOURCE_Z_LEVEL_TOLERANCE_M:
            name = "Planta Baja"
        elif (
            index == len(grouped) - 1
            and ("CUBIERTA" in layer_text or "ROOF" in layer_text or "TECHO" in layer_text)
        ):
            name = "Azotea"
        elif index == 1:
            name = "Planta Alta"
        else:
            name = f"Planta {index + 1}"
        top = (
            grouped[index + 1]["elevation"]
            if index + 1 < len(grouped)
            else elevation + 3.2
        )
        storeys.append(Storey(
            name,
            elevation,
            top,
            "SOURCE_GEOMETRY_Z",
            "SOURCE_GEOMETRY_Z"
            if index + 1 < len(grouped)
            else "LEVEL_HEIGHT_ASSUMPTION",
        ))
    return storeys


def _storey_for_source_elevation(elevation: float, storeys: list[Storey]) -> Storey | None:
    if not storeys:
        return None
    nearest = min(storeys, key=lambda storey: abs(storey.elev - elevation))
    if abs(nearest.elev - elevation) > SOURCE_Z_LEVEL_TOLERANCE_M:
        return None
    return nearest


def _point_coordinates(point) -> tuple[float, float, float]:
    if hasattr(point, "x"):
        return float(point.x), float(point.y), float(point.z)
    values = tuple(float(value) for value in point)
    if len(values) < 2:
        raise ValueError("A geometry vertex must have at least two coordinates.")
    return values[0], values[1], values[2] if len(values) > 2 else 0.0


def _face_triangles(indices, vertices: list) -> list[tuple[int, int, int]]:
    face = list(indices)
    if len(face) > 1 and face[0] == face[-1]:
        face.pop()
    if len(face) < 3 or any(index < 0 or index >= len(vertices) for index in face):
        return []
    if len(face) == 3:
        triangles = [(face[0], face[1], face[2])]
    elif len(face) == 4:
        first_diagonal = math.dist(vertices[face[0]], vertices[face[2]])
        second_diagonal = math.dist(vertices[face[1]], vertices[face[3]])
        if first_diagonal <= second_diagonal:
            triangles = [
                (face[0], face[1], face[2]),
                (face[0], face[2], face[3]),
            ]
        else:
            triangles = [
                (face[0], face[1], face[3]),
                (face[1], face[2], face[3]),
            ]
    else:
        face_vertices = [vertices[index] for index in face]
        _, local_triangles = _planar_polyline_surface(face_vertices)
        triangles = (
            [tuple(face[index] for index in triangle) for triangle in local_triangles]
            if local_triangles else [
                (face[0], face[index], face[index + 1])
                for index in range(1, len(face) - 1)
            ]
        )
    return [
        triangle for triangle in triangles
        if len(set(triangle)) == 3
        and math.dist(vertices[triangle[0]], vertices[triangle[1]]) > 1e-9
        and math.dist(vertices[triangle[1]], vertices[triangle[2]]) > 1e-9
        and math.dist(vertices[triangle[2]], vertices[triangle[0]]) > 1e-9
    ]


def _planar_polyline_surface(vertices: list) -> tuple[list, list]:
    points = list(vertices)
    if len(points) > 1 and math.dist(points[0], points[-1]) <= 1e-9:
        points.pop()
    if len(points) < 3:
        return [], []

    normal = [0.0, 0.0, 0.0]
    for index, point in enumerate(points):
        following = points[(index + 1) % len(points)]
        normal[0] += (point[1] - following[1]) * (point[2] + following[2])
        normal[1] += (point[2] - following[2]) * (point[0] + following[0])
        normal[2] += (point[0] - following[0]) * (point[1] + following[1])
    magnitude = math.sqrt(sum(component * component for component in normal))
    if magnitude <= 1e-12:
        return [], []
    unit_normal = tuple(component / magnitude for component in normal)
    origin = points[0]
    if any(
        abs(sum((point[axis] - origin[axis]) * unit_normal[axis] for axis in range(3))) > 1e-5
        for point in points[1:]
    ):
        return [], []

    projection_axis = max(range(3), key=lambda axis: abs(unit_normal[axis]))
    projected = [
        tuple(point[axis] for axis in range(3) if axis != projection_axis)
        for point in points
    ]
    return points, triangulate(projected)


def _sweep_polyline_path(points: list, rule) -> tuple[list, list]:
    if rule is None:
        return [], []
    vertices, triangles = [], []
    for start, end in zip(points, points[1:]):
        direction = tuple(end[axis] - start[axis] for axis in range(3))
        length = math.sqrt(sum(component * component for component in direction))
        if length <= 1e-9:
            continue
        direction = tuple(component / length for component in direction)

        if rule.kind == "wall":
            horizontal_length = math.hypot(direction[0], direction[1])
            if horizontal_length <= 1e-9:
                continue
            width = max(float(rule.thickness or 0.06), 0.06)
            height = max(float(rule.height or 0.0), 0.01)
            across = (-direction[1] / horizontal_length, direction[0] / horizontal_length, 0.0)
            up = (0.0, 0.0, 1.0)
        elif rule.ifc_class == "IfcBeam":
            width = max(float(rule.thickness or 0.06), 0.06)
            height = max(float(rule.height or width), width)
            reference = (0.0, 0.0, 1.0) if abs(direction[2]) < 0.95 else (0.0, 1.0, 0.0)
            across = (
                direction[1] * reference[2] - direction[2] * reference[1],
                direction[2] * reference[0] - direction[0] * reference[2],
                direction[0] * reference[1] - direction[1] * reference[0],
            )
            across_length = math.sqrt(sum(component * component for component in across))
            across = tuple(component / across_length for component in across)
            up = (
                direction[1] * across[2] - direction[2] * across[1],
                direction[2] * across[0] - direction[0] * across[2],
                direction[0] * across[1] - direction[1] * across[0],
            )
        elif rule.ifc_class == "IfcColumn":
            width = height = max(float(rule.thickness or 0.06), 0.06)
            reference = (0.0, 0.0, 1.0) if abs(direction[2]) < 0.95 else (0.0, 1.0, 0.0)
            across = (
                direction[1] * reference[2] - direction[2] * reference[1],
                direction[2] * reference[0] - direction[0] * reference[2],
                direction[0] * reference[1] - direction[1] * reference[0],
            )
            across_length = math.sqrt(sum(component * component for component in across))
            across = tuple(component / across_length for component in across)
            up = (
                direction[1] * across[2] - direction[2] * across[1],
                direction[2] * across[0] - direction[0] * across[2],
                direction[0] * across[1] - direction[1] * across[0],
            )
        else:
            continue

        base = len(vertices)
        for point in (start, end):
            for across_sign, up_sign in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
                vertices.append(tuple(
                    point[axis]
                    + across[axis] * across_sign * width / 2
                    + up[axis] * up_sign * height / 2
                    for axis in range(3)
                ))
        faces = (
            (0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4),
            (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7),
        )
        for face in faces:
            triangles.extend(
                tuple(base + index for index in triangle)
                for triangle in _face_triangles(face, vertices)
            )
    return vertices, triangles


def geometry_of(e, rule, xf, curve_tolerance: float = 0.01) -> tuple:
    """Convierte una entidad DXF en (verts, tris) con transformación xf."""
    t = e.dxftype()
    if t == "SOLID":
        vs = [xf(*_point_coordinates(v)) for v in e.wcs_vertices()]
        if len(vs) == 4:
            vs = [vs[0], vs[1], vs[3], vs[2]]
        if len(vs) > 1 and math.dist(vs[0], vs[-1]) <= 1e-9:
            vs.pop()
        if rule.category in {"Mobiliario", "Sanitarios"} and len(vs) >= 3 and poly_area(vs) > 0.02:
            return prism(vs, rule.height)
        tris = [(0, 1, 2)]
        if vs[2] != vs[3]:
            tris.append((0, 2, 3))
        return vs, tris
    if t == "3DFACE":
        vs = [xf(*_point_coordinates(v)) for v in (e.dxf.vtx0, e.dxf.vtx1, e.dxf.vtx2, e.dxf.vtx3)]
        return vs, _face_triangles((0, 1, 2, 3), vs)
    if t == "MESH":
        vs = [xf(*_point_coordinates(v)) for v in e.vertices]
        tris = []
        for f in e.faces:
            tris.extend(_face_triangles(f, vs))
        return vs, tris
    if t == "POLYLINE":
        if bool(getattr(e, "is_poly_face_mesh", False)):
            source_vertices, faces = e.indexed_faces()
            source_indices = {}
            source_vertex_map = []
            vs = []
            for vertex in source_vertices:
                point = _point_coordinates(vertex.dxf.location)
                if point not in source_indices:
                    source_indices[point] = len(vs)
                    vs.append(xf(*point))
                source_vertex_map.append(source_indices[point])
            tris = []
            seen = set()
            for face in faces:
                indices = [
                    source_vertex_map[index]
                    for index in face.indices
                    if 0 <= index < len(source_vertex_map)
                ]
                if len(indices) != len(face.indices):
                    continue
                for triangle in _face_triangles(indices, vs):
                    key = tuple(sorted(triangle))
                    if key not in seen:
                        seen.add(key)
                        tris.append(triangle)
            return vs, tris
        if bool(getattr(e, "is_polygon_mesh", False)):
            source_vertices = list(e.vertices)
            m_count = int(e.dxf.get("m_count", 0))
            n_count = int(e.dxf.get("n_count", 0))
            if m_count < 2 or n_count < 2 or len(source_vertices) != m_count * n_count:
                return [], []
            vs = [xf(*_point_coordinates(vertex.dxf.location)) for vertex in source_vertices]
            flags = int(e.dxf.get("flags", 0))
            closed_m = bool(flags & getattr(type(e), "MESH_CLOSED_M_DIRECTION", 1))
            closed_n = bool(flags & getattr(type(e), "MESH_CLOSED_N_DIRECTION", 32))
            m_steps = m_count if closed_m else m_count - 1
            n_steps = n_count if closed_n else n_count - 1
            tris = []
            for m_index in range(m_steps):
                next_m = (m_index + 1) % m_count
                for n_index in range(n_steps):
                    next_n = (n_index + 1) % n_count
                    face = (
                        m_index * n_count + n_index,
                        next_m * n_count + n_index,
                        next_m * n_count + next_n,
                        m_index * n_count + next_n,
                    )
                    tris.extend(_face_triangles(face, vs))
            return vs, tris
        if bool(getattr(e, "is_3d_polyline", False)):
            points = [
                xf(*_point_coordinates(vertex.dxf.location))
                for vertex in e.vertices
            ]
            if bool(getattr(e, "is_closed", getattr(e, "closed", False))):
                return _planar_polyline_surface(points)
            return _sweep_polyline_path(points, rule)
    verts, tris = [], []
    for pts, closed in planar_loops(e, curve_tolerance):
        pts = [xf(p[0], p[1], p[2]) for p in pts]
        clean = []
        for p in pts:
            if not clean or math.dist(p, clean[-1]) > 1e-6:
                clean.append(p)
        if len(clean) < 2:
            continue
        if closed and len(clean) >= 3 and poly_area(clean) > 0.02:
            v, t2 = prism(clean, rule.height)
        else:
            v, t2 = [], []
            for i in range(len(clean) - 1):
                vv, tt = ribbon(clean[i], clean[i+1], rule.height, rule.thickness or 0.06)
                base = len(v)
                v += vv
                t2 += [(a+base, b+base, c+base) for a, b, c in tt]
        base = len(verts)
        verts += v
        tris += [(a+base, b+base, c+base) for a, b, c in t2]
    return verts, tris

def metrics(rec) -> tuple:
    """(área m², volumen m³, dimensiones (dx, dy, dz)) de un MeshRec."""
    A = V = 0.0
    for a, b, c in rec.tris:
        p, q, r = rec.verts[a], rec.verts[b], rec.verts[c]
        ux, uy, uz = q[0]-p[0], q[1]-p[1], q[2]-p[2]
        vx, vy, vz = r[0]-p[0], r[1]-p[1], r[2]-p[2]
        cx_, cy_, cz_ = uy*vz-uz*vy, uz*vx-ux*vz, ux*vy-uy*vx
        A += 0.5 * math.sqrt(cx_*cx_ + cy_*cy_ + cz_*cz_)
        V += (p[0]*cx_ + p[1]*cy_ + p[2]*cz_) / 6.0
    xs = [v[0] for v in rec.verts]
    ys = [v[1] for v in rec.verts]
    zs = [v[2] for v in rec.verts]
    dims = (max(xs)-min(xs), max(ys)-min(ys), max(zs)-min(zs))
    return abs(A), abs(V), dims


def _orient_closed_shells(rec: MeshRec) -> None:
    """Orienta hacia fuera las caras de cada cuerpo cerrado.

    Los 3DFACE de un DXF no garantizan un sentido de giro común, y el volumen
    con signo de una malla así depende de dónde esté dibujada. Las superficies
    abiertas o no manifold se dejan como llegaron.
    """
    ids: dict = {}
    welded = [
        tuple(ids.setdefault(tuple(round(float(c), 6) for c in rec.verts[i]), len(ids))
              for i in triangle)
        for triangle in rec.tris
    ]
    edges: dict = {}
    for index, (a, b, c) in enumerate(welded):
        for start, end in ((a, b), (b, c), (c, a)):
            edges.setdefault(frozenset((start, end)), []).append((index, start, end))
    neighbours: dict = {}
    for uses in edges.values():
        if len(uses) != 2:
            continue
        (first, a, b), (second, c, d) = uses
        # Dos caras coherentes recorren la arista común en sentidos opuestos.
        same_direction = (a, b) == (c, d)
        neighbours.setdefault(first, []).append((second, same_direction))
        neighbours.setdefault(second, []).append((first, same_direction))
    open_faces = {use[0] for uses in edges.values() if len(uses) != 2 for use in uses}

    tris = list(rec.tris)
    flipped: dict = {}
    for seed in range(len(tris)):
        if seed in flipped:
            continue
        flipped[seed] = False
        component, stack, consistent = [], [seed], True
        while stack:
            face = stack.pop()
            component.append(face)
            for other, same_direction in neighbours.get(face, ()):
                wanted = flipped[face] ^ same_direction
                if other not in flipped:
                    flipped[other] = wanted
                    stack.append(other)
                elif flipped[other] != wanted:
                    consistent = False
        if not consistent or open_faces.intersection(component):
            continue
        for face in component:
            if flipped[face]:
                a, b, c = tris[face]
                tris[face] = (a, c, b)
        origin = rec.verts[tris[component[0]][0]]
        volume = 0.0
        for face in component:
            p, q, r = ([rec.verts[i][k] - origin[k] for k in range(3)] for i in tris[face])
            volume += (p[0] * (q[1] * r[2] - q[2] * r[1])
                       + p[1] * (q[2] * r[0] - q[0] * r[2])
                       + p[2] * (q[0] * r[1] - q[1] * r[0]))
        if volume < 0:
            for face in component:
                a, b, c = tris[face]
                tris[face] = (a, c, b)
    rec.tris = tris


def _is_closed_mesh(rec: MeshRec) -> bool:
    if not rec.tris:
        return False
    edge_counts = {}
    for triangle in rec.tris:
        if len(triangle) != 3:
            return False
        for index in range(3):
            edge = tuple(sorted((triangle[index], triangle[(index + 1) % 3])))
            edge_counts[edge] = edge_counts.get(edge, 0) + 1
    return bool(edge_counts) and all(count == 2 for count in edge_counts.values())


def build_takeoff(records: list) -> dict:
    items = []
    categories = {}
    for record in records:
        area, volume, dims = metrics(record)
        closed = _is_closed_mesh(record)
        length = max(dims[0], dims[1]) if record.category == "Muros" else dims[2]
        furniture = record.psets.get("BIMPro_Furniture")
        construction = record.psets.get("BIMPro_Construction")
        material_name = (furniture.get("Material") or "").strip() if furniture else ""
        material_name = material_name or None
        classification = UNICLASS.get(record.category)
        volume_m3 = round(volume, 3) if closed and volume > 1e-9 else None
        item = {
            "global_id": record.psets["BIMPro_Source"]["GUID"],
            "name": record.name,
            "category": record.category,
            "ifc_class": record.ifc_class,
            "storey": record.storey,
            "classification": {
                "system": "Uniclass 2015",
                "code": classification[0],
                "name": classification[1],
            } if classification else None,
            "material": {
                "name": material_name,
                "source": "FURNITURE_CATALOG_REQUIRES_REVIEW" if material_name else "NOT_SPECIFIED",
                "supplier": None,
                "unit_cost": None,
                "standard": None,
                "cost_status": construction.get("CostStatus", "NOT_CALCULATED") if construction else "NOT_CALCULATED",
                "requested_cost_sources": construction.get("RequestedCostSources") if construction else None,
            },
            "construction": {
                "system_type": construction["SystemType"],
                "material_status": construction["MaterialStatus"],
                "thickness_m": construction["Thickness_m"],
                "footprint_area_m2": construction["FootprintArea_m2"],
                "geometry_status": construction["GeometryStatus"],
                "cost_status": construction["CostStatus"],
            } if construction else None,
            "display_color_rgb": [round(value, 3) for value in record.color[:3]],
            "display_color_source": "FURNITURE_CATALOG" if furniture else "CATEGORY_PREVIEW",
            "measurement_source": "DXF_TRIANGULATED_GEOMETRY",
            "quantities": {
                "bounding_extent_m": round(length, 3),
                "gross_surface_area_m2": round(area, 3),
                "volume_m3": volume_m3,
                "volume_status": "CLOSED_MESH_GEOMETRIC_ESTIMATE" if volume_m3 is not None else "UNAVAILABLE_OPEN_OR_DEGENERATE_MESH",
            },
        }
        items.append(item)
        category = categories.setdefault(record.category, {
            "element_count": 0,
            "declared_material_count": 0,
            "gross_surface_area_m2": 0.0,
            "closed_mesh_volume_m3": 0.0,
            "volume_measured_count": 0,
        })
        category["element_count"] += 1
        category["declared_material_count"] += int(material_name is not None)
        category["gross_surface_area_m2"] += item["quantities"]["gross_surface_area_m2"]
        if volume_m3 is not None:
            category["closed_mesh_volume_m3"] += volume_m3
            category["volume_measured_count"] += 1

    return {
        "schema_version": "1.0",
        "status": "PRELIMINARY_GEOMETRY_ONLY",
        "unit_system": "SI",
        "element_count": len(items),
        "material_specified_count": sum(category["declared_material_count"] for category in categories.values()),
        "volume_measured_count": sum(category["volume_measured_count"] for category in categories.values()),
        "by_category": [
            {
                **{"category": category},
                **{
                    key: round(value, 3) if isinstance(value, float) else value
                    for key, value in values.items()
                },
            }
            for category, values in sorted(categories.items())
        ],
        "scope_limitations": [
            "Las cantidades son estimaciones geométricas de mallas inferidas desde DXF; requieren revisión.",
            "Área es superficie triangular bruta, no área neta de acabado ni área de piso.",
            "Volumen solo se informa para mallas cerradas y sigue siendo una estimación geométrica.",
            "La longitud es una extensión de caja envolvente, no una longitud de trazado.",
            "No se calculan acero, despiece, dosificaciones, desperdicio, costos, proveedores ni cumplimiento normativo.",
        ],
        "items": items,
    }


# ══════════════════════════════════════════════════════════════════
# 3 · EXTRACCIÓN DXF → registros de malla
# ══════════════════════════════════════════════════════════════════
@dataclass
class MeshRec:
    name: str
    category: str
    ifc_class: str
    storey: str
    elev: float
    color: tuple
    verts: list
    tris: list
    psets: dict
    handle: str
    is_space: bool = False
    center: tuple = (0.0, 0.0, 0.0)
    origin: str = ""
    lines: list = ()

    def __post_init__(self):
        source = self.psets.get("BIMPro_Source", {})
        self.origin = self.origin or source.get("Origin") or (
            "GENERATED" if source.get("DXFEntity") == "GENERATED" else "DXF"
        )


def _residential_completion_dimensions(doc, scale: float, source_filename: str | None):
    texts = []
    numeric_values = []
    for block in doc.blocks:
        for entity in block:
            if entity.dxftype() not in {"TEXT", "MTEXT", "ATTRIB", "ATTDEF"}:
                continue
            text = (
                entity.plain_text()
                if entity.dxftype() == "MTEXT"
                else str(getattr(entity.dxf, "text", ""))
            )
            texts.append(text.upper())
            numeric_text = text.strip().replace(",", "").replace(" ", "")
            if re.fullmatch(r"\d+(?:\.\d+)?", numeric_text):
                value = float(numeric_text) * scale
                if 5.0 <= value <= 30.0:
                    numeric_values.append(value)

    evidence = " ".join(texts)
    filename_evidence = (source_filename or "").upper()
    residential = bool(
        re.search(r"\b(?:HOUSE|RESIDENTIAL|VIVIENDA|CASA)\b", evidence + " " + filename_evidence)
    )
    two_storeys = bool(
        re.search(r"\b(?:TWO[\s-]*STOREY|TWO[\s-]*STORY|2[\s-]*STOREY|2[\s-]*STORY)\b", evidence)
    )
    if not (residential and two_storeys):
        return None

    dimensions = sorted({round(value, 3) for value in numeric_values}, reverse=True)
    if len(dimensions) < 2:
        return None
    return dimensions[0], dimensions[1]


def _generated_prism_record(
    name: str,
    category: str,
    ifc_class: str,
    storey: Storey,
    bounds: tuple[float, float, float, float, float, float],
    color: tuple,
    handle: str,
    source_filename: str | None,
    extra_psets: dict | None = None,
) -> MeshRec:
    x0, y0, z0, x1, y1, z1 = bounds
    verts, tris = prism(
        [(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0)],
        z1 - z0,
    )
    source = {
        "Origin": "GENERATED",
        "CapaDXF": "AUTO_COMPLETION",
        "CapaDXFOriginal": "AUTO_COMPLETION",
        "Handle": handle,
        "DXFEntity": "GENERATED",
        "Regla": "RESIDENTIAL_GENERIC_COMPLETION",
        "ClassificationStatus": "AUTO_GENERATED_CONCEPTUAL",
        "ClassificationEvidence": "RESIDENTIAL_TWO_STOREY_PROFILE",
        "GeometryStatus": "GENERATED_FROM_DEFAULT_RESIDENTIAL_PROFILE",
        "DimensionStatus": "ESTIMATED_REQUIRES_REVIEW",
        "BudgetEligibility": "NOT_APPROVED",
        "RequiresProfessionalReview": True,
        "Conversor": APP_NAME + " " + APP_VERSION,
    }
    if source_filename:
        source["SourceFilename"] = source_filename
    psets = {
        "BIMPro_Source": source,
        "BIMPro_AutoGeneration": {
            "Profile": "RESIDENTIAL_GENERIC_TWO_STOREY",
            "Status": "CONCEPTUAL_PENDING_REVIEW",
            "Assumptions": "Dimensions detected from DXF annotations; layout and component locations are defaults.",
            "RequiresProfessionalReview": True,
            "ControlReady": False,
        },
    }
    if extra_psets:
        psets.update(extra_psets)
    return MeshRec(
        name=name,
        category=category,
        ifc_class=ifc_class,
        storey=storey.name,
        elev=storey.elev,
        color=color,
        verts=verts,
        tris=tris,
        psets=psets,
        handle=handle,
        is_space=ifc_class == "IfcSpace",
        center=((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2),
    )


def _auto_complete_residential(records: list, doc, storeys: list[Storey],
                               scale: float, stats: dict | None,
                               source_filename: str | None) -> list:
    dimensions = _residential_completion_dimensions(doc, scale, source_filename)
    if dimensions is None:
        if stats is not None:
            stats["auto_completion"] = {"status": "NOT_APPLICABLE"}
        return records
    existing_counts = Counter(record.ifc_class for record in records)
    if (
        existing_counts["IfcWall"] >= 4
        or existing_counts["IfcSpace"]
        or existing_counts["IfcDoor"]
        or existing_counts["IfcWindow"]
    ):
        if stats is not None:
            stats["auto_completion"] = {
                "status": "SKIPPED_EXISTING_MODEL_CONTENT",
                "dimensions_m": list(dimensions),
            }
        return records

    level_by_name = {storey.name: storey for storey in storeys}
    ground = level_by_name.get("Planta Baja", storeys[0] if storeys else None)
    upper = level_by_name.get(
        "Planta Alta",
        storeys[1] if len(storeys) > 1 else None,
    )
    if ground is None or upper is None:
        if stats is not None:
            stats["auto_completion"] = {
                "status": "SKIPPED_INSUFFICIENT_STOREYS",
                "dimensions_m": list(dimensions),
            }
        return records

    width, depth = dimensions
    if depth > width:
        width, depth = depth, width
    wall_thickness = 0.15
    floor_slab = 0.15
    wall_height = 2.70
    next_id = len(records)

    def add_box(name, category, ifc_class, storey, x0, y0, z0, x1, y1, z1,
                color=(0.72, 0.72, 0.74, 0.0), extra_psets=None):
        nonlocal next_id
        next_id += 1
        records.append(_generated_prism_record(
            name, category, ifc_class, storey,
            (x0, y0, z0, x1, y1, z1), color,
            "AUTO-%05d" % next_id, source_filename, extra_psets,
        ))

    def add_wall_with_openings(name, storey, axis, coordinate, length, openings):
        nonlocal next_id
        cursor = 0.0
        opening_color = (0.55, 0.75, 0.85, 0.25)
        door_color = (0.46, 0.33, 0.21, 0.0)

        def wall_piece(start, end, lower, upper_z):
            nonlocal next_id
            if end - start < 0.01 or upper_z - lower < 0.01:
                return
            if axis == "x":
                bounds = (
                    start, coordinate - wall_thickness / 2, lower,
                    end, coordinate + wall_thickness / 2, upper_z,
                )
            else:
                bounds = (
                    coordinate - wall_thickness / 2, start, lower,
                    coordinate + wall_thickness / 2, end, upper_z,
                )
            next_id += 1
            records.append(_generated_prism_record(
                name, "Muros", "IfcWall", storey, bounds,
                (0.82, 0.80, 0.76, 0.0),
                "AUTO-%05d" % next_id, source_filename,
            ))

        for opening in sorted(openings, key=lambda item: item["center"]):
            start = max(cursor, opening["center"] - opening["width"] / 2)
            end = min(length, opening["center"] + opening["width"] / 2)
            if start >= end:
                continue
            wall_piece(cursor, start, 0.0, wall_height)
            sill = opening["sill"]
            top = min(wall_height, sill + opening["height"])
            wall_piece(start, end, 0.0, sill)
            wall_piece(start, end, top, wall_height)
            if axis == "x":
                bounds = (
                    start, coordinate - wall_thickness / 2, sill,
                    end, coordinate + wall_thickness / 2, top,
                )
            else:
                bounds = (
                    coordinate - wall_thickness / 2, start, sill,
                    coordinate + wall_thickness / 2, end, top,
                )
            is_window = opening["ifc_class"] == "IfcWindow"
            category = "Ventanas" if is_window else "Puertas"
            color = opening_color if is_window else door_color
            extra = {
                "BIMPro_Opening": {
                    "GeometryStatus": "CONCEPTUAL_OPENING_AND_PANEL",
                    "Width_m": opening["width"],
                    "Height_m": opening["height"],
                    "SillHeight_m": sill,
                    "RequiresProfessionalReview": True,
                },
            }
            next_id += 1
            records.append(_generated_prism_record(
                opening["name"], category, opening["ifc_class"], storey,
                bounds, color, "AUTO-%05d" % next_id,
                source_filename, extra,
            ))
            cursor = end
        wall_piece(cursor, length, 0.0, wall_height)

    def window(name, center, width=1.2):
        return {
            "name": name,
            "center": center,
            "width": width,
            "sill": 0.90,
            "height": 1.20,
            "ifc_class": "IfcWindow",
        }

    def door(name, center, width=0.90, height=2.10):
        return {
            "name": name,
            "center": center,
            "width": width,
            "sill": 0.0,
            "height": height,
            "ifc_class": "IfcDoor",
        }

    # The generated openings are actual gaps in the wall meshes, not panels drawn over solid walls.
    for level_index, storey in enumerate((ground, upper)):
        base_z = floor_slab
        floor_name = storey.name
        south_openings = [
            window("Ventana frontal izquierda " + floor_name, width * 0.43),
            door("Puerta principal conceptual " + floor_name, width * 0.78),
        ]
        if level_index == 0:
            south_openings.append(door(
                "Porton de garaje conceptual " + floor_name,
                width * 0.16, 2.40, 2.20,
            ))
        add_wall_with_openings(
            "Fachada sur " + floor_name, storey, "x", 0.0, width, south_openings,
        )
        add_wall_with_openings(
            "Fachada norte " + floor_name, storey, "x", depth,
            width, [window("Ventana posterior A " + floor_name, width * 0.28),
                    window("Ventana posterior B " + floor_name, width * 0.72)],
        )
        add_wall_with_openings(
            "Fachada oeste " + floor_name, storey, "y", 0.0,
            depth, [window("Ventana lateral oeste " + floor_name, depth * 0.50)],
        )
        add_wall_with_openings(
            "Fachada este " + floor_name, storey, "y", width,
            depth, [window("Ventana lateral este " + floor_name, depth * 0.50)],
        )
        add_wall_with_openings(
            "Tabique longitudinal " + floor_name, storey, "y", width / 2,
            depth, [door("Puerta interior A " + floor_name, depth * 0.25),
                    door("Puerta interior B " + floor_name, depth * 0.75)],
        )
        add_wall_with_openings(
            "Tabique transversal " + floor_name, storey, "x", depth / 2,
            width, [door("Puerta interior C " + floor_name, width * 0.25),
                    door("Puerta interior D " + floor_name, width * 0.75)],
        )

        slab_z = -floor_slab if level_index == 0 else 0.0
        add_box(
            "Losa conceptual " + floor_name, "Losas", "IfcSlab", storey,
            0.0, 0.0, slab_z, width, depth, slab_z + floor_slab,
            (0.63, 0.63, 0.65, 0.0),
        )
        if level_index == 1:
            add_box(
                "Cubierta conceptual plana", "Cubiertas", "IfcRoof", storey,
                0.0, 0.0, wall_height, width, depth, wall_height + floor_slab,
                (0.42, 0.40, 0.40, 0.0),
            )

        room_bounds = (
            (0.10, 0.10, width / 2 - 0.08, depth / 2 - 0.08),
            (width / 2 + 0.08, 0.10, width - 0.10, depth / 2 - 0.08),
            (0.10, depth / 2 + 0.08, width / 2 - 0.08, depth - 0.10),
            (width / 2 + 0.08, depth / 2 + 0.08, width - 0.10, depth - 0.10),
        )
        room_centers = []
        for room_index, bounds in enumerate(room_bounds, 1):
            x0, y0, x1, y1 = bounds
            room_name = "Espacio conceptual %02d %s" % (room_index, floor_name)
            extra = {
                "BIMPro_Space": {
                    "SpaceType": "UNASSIGNED_RESIDENTIAL",
                    "GeometryStatus": "GENERATED_FROM_DEFAULT_QUADRANT_LAYOUT",
                    "RequiresProfessionalReview": True,
                },
            }
            add_box(
                room_name, "Espacios", "IfcSpace", storey,
                x0, y0, base_z, x1, y1, wall_height,
                (0.45, 0.65, 0.80, 0.85), extra,
            )
            room_centers.append(((x0 + x1) / 2, (y0 + y1) / 2, room_name))

        # A regular placeholder grid makes the structural scope visible without claiming design adequacy.
        grid_x = (0.30, width / 2, width - 0.30)
        grid_y = (0.30, depth / 2, depth - 0.30)
        for grid_index, (x, y) in enumerate(
            ((x, y) for x in grid_x for y in grid_y), 1,
        ):
            add_box(
                "Columna conceptual %s %02d" % (floor_name, grid_index),
                "Columnas", "IfcColumn", storey,
                x - 0.15, y - 0.15, 0.0, x + 0.15, y + 0.15, wall_height,
                (0.55, 0.55, 0.58, 0.0),
            )
            if level_index == 0:
                add_box(
                    "Zapata conceptual %02d" % grid_index,
                    "Cimentaciones", "IfcFooting", storey,
                    x - 0.35, y - 0.35, -0.45, x + 0.35, y + 0.35, -0.15,
                    (0.46, 0.62, 0.48, 0.0),
                )
        for y in grid_y:
            add_box(
                "Viga conceptual transversal %s %.1f" % (floor_name, y),
                "Vigas", "IfcBeam", storey,
                0.30, y - 0.10, wall_height - 0.30,
                width - 0.30, y + 0.10, wall_height,
                (0.50, 0.50, 0.54, 0.0),
            )
        for x in grid_x:
            add_box(
                "Viga conceptual longitudinal %s %.1f" % (floor_name, x),
                "Vigas", "IfcBeam", storey,
                x - 0.10, 0.30, wall_height - 0.30,
                x + 0.10, depth - 0.30, wall_height,
                (0.50, 0.50, 0.54, 0.0),
            )

        if level_index == 0:
            add_box(
                "Escalera conceptual", "Escaleras", "IfcStair", storey,
                width / 2 - 0.50, depth / 2 - 1.50, 0.0,
                width / 2 + 0.50, depth / 2 + 1.50, wall_height,
                (0.58, 0.56, 0.52, 0.0),
            )

    mep_definitions = {
        "water": ("Agua", (0.10, 0.42, 0.85, 0.0)),
        "gas": ("Gas", (0.95, 0.62, 0.12, 0.0)),
        "electrical": ("Electricidad", (0.95, 0.82, 0.12, 0.0)),
        "hvac": ("Climatizacion", (0.12, 0.68, 0.70, 0.0)),
        "fire": ("Proteccion contra incendios", (0.88, 0.15, 0.12, 0.0)),
    }
    for discipline_index, (discipline, definition) in enumerate(mep_definitions.items()):
        label, color = definition
        for storey in (ground, upper):
            room_bounds = (
                (0.10, 0.10, width / 2 - 0.08, depth / 2 - 0.08),
                (width / 2 + 0.08, 0.10, width - 0.10, depth / 2 - 0.08),
                (0.10, depth / 2 + 0.08, width / 2 - 0.08, depth - 0.10),
                (width / 2 + 0.08, depth / 2 + 0.08, width - 0.10, depth - 0.08),
            )
            route_z = 2.05 + discipline_index * 0.10
            for room_index, bounds in enumerate(room_bounds, 1):
                x = (bounds[0] + bounds[2]) / 2
                y = (bounds[1] + bounds[3]) / 2
                route_metadata = {
                    "BIMPro_MEP": {
                        "Discipline": discipline,
                        "ElementKind": "ROUTE",
                        "GeometryStatus": "CONCEPTUAL_ROUTE_REQUIRES_COORDINATION",
                        "ControlReady": False,
                        "RequiresProfessionalReview": True,
                    },
                }
                for segment_index, (x0, y0, x1, y1) in enumerate((
                    (width / 2, depth / 2, x, depth / 2),
                    (x, depth / 2, x, y),
                ), 1):
                    if math.hypot(x1 - x0, y1 - y0) < 0.05:
                        continue
                    add_box(
                        "Ruta conceptual %s %s %02d-%d" % (
                            label, storey.name, room_index, segment_index,
                        ),
                        "MEP - " + label, "IfcBuildingElementProxy", storey,
                        min(x0, x1) - 0.025, min(y0, y1) - 0.025, route_z,
                        max(x0, x1) + 0.025, max(y0, y1) + 0.025, route_z + 0.05,
                        color, route_metadata,
                    )
                component_metadata = {
                    "BIMPro_MEP": {
                        "Discipline": discipline,
                        "ElementKind": "COMPONENT_PLACEHOLDER",
                        "GeometryStatus": "CONCEPTUAL_PLACEHOLDER_REQUIRES_REVIEW",
                        "ControlReady": False,
                        "RequiresProfessionalReview": True,
                    },
                }
                offset = (discipline_index - 2) * 0.12
                add_box(
                    "Componente conceptual %s %s %02d" % (
                        label, storey.name, room_index,
                    ),
                    "MEP - " + label, "IfcBuildingElementProxy", storey,
                    x + offset - 0.10, y - 0.10, route_z - 0.22,
                    x + offset + 0.10, y + 0.10, route_z - 0.02,
                    color, component_metadata,
                )
            riser_metadata = {
                "BIMPro_MEP": {
                    "Discipline": discipline,
                    "ElementKind": "RISER_PLACEHOLDER",
                    "GeometryStatus": "CONCEPTUAL_RISER_REQUIRES_REVIEW",
                    "ControlReady": False,
                    "RequiresProfessionalReview": True,
                },
            }
            add_box(
                "Montante conceptual %s %s" % (label, storey.name),
                "MEP - " + label, "IfcBuildingElementProxy", storey,
                width / 2 - 0.05, depth / 2 - 0.05, 0.0,
                width / 2 + 0.05, depth / 2 + 0.05, wall_height,
                color, riser_metadata,
            )

    if stats is not None:
        generated = [
            record for record in records
            if record.psets.get("BIMPro_AutoGeneration", {}).get("Profile")
            == "RESIDENTIAL_GENERIC_TWO_STOREY"
        ]
        stats["auto_completion"] = {
            "status": "GENERATED_CONCEPTUAL_REVIEW_REQUIRED",
            "profile": "RESIDENTIAL_GENERIC_TWO_STOREY",
            "dimensions_m": [width, depth],
            "generated_element_count": len(generated),
            "generated_by_ifc_class": dict(Counter(record.ifc_class for record in generated)),
            "control_ready": False,
            "requires_professional_review": True,
        }
    return records


def _count_detached_ancillary(recs: list, margin: float = 1.0) -> int:
    wall_verts = [point for rec in recs if rec.category == "Muros" for point in rec.verts]
    if not wall_verts:
        return 0

    min_x = min(point[0] for point in wall_verts) - margin
    max_x = max(point[0] for point in wall_verts) + margin
    min_y = min(point[1] for point in wall_verts) - margin
    max_y = max(point[1] for point in wall_verts) + margin
    ancillary = {"Mobiliario", "Ventanas"}
    detached_count = 0
    for rec in recs:
        if rec.category in ancillary:
            xs = [point[0] for point in rec.verts]
            ys = [point[1] for point in rec.verts]
            if (
                max(xs) < min_x or min(xs) > max_x
                or max(ys) < min_y or min(ys) > max_y
            ):
                detached_count += 1
    return detached_count


def _record_bounds_xy(record: MeshRec) -> tuple:
    xs = [point[0] for point in record.verts]
    ys = [point[1] for point in record.verts]
    return min(xs), max(xs), min(ys), max(ys)


def _convex_hull_xy(points: list) -> list:
    unique = sorted({(round(point[0], 5), round(point[1], 5)) for point in points})
    if len(unique) < 3:
        return []

    def cross(origin, first, second):
        return ((first[0] - origin[0]) * (second[1] - origin[1])
                - (first[1] - origin[1]) * (second[0] - origin[0]))

    lower = []
    for point in unique:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], point) <= 0:
            lower.pop()
        lower.append(point)

    upper = []
    for point in reversed(unique):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], point) <= 0:
            upper.pop()
        upper.append(point)

    return lower[:-1] + upper[:-1]


def _space_camera_views(record: MeshRec, floor_elevation: float) -> list:
    if not record.is_space or len(record.verts) < 4:
        return []
    hull = _convex_hull_xy(record.verts)
    if len(hull) < 3:
        return []
    min_x, max_x = min(point[0] for point in hull), max(point[0] for point in hull)
    min_y, max_y = min(point[1] for point in hull), max(point[1] for point in hull)
    width, depth = max_x - min_x, max_y - min_y
    heights = [point[2] for point in record.verts]
    if width < 0.8 or depth < 0.8 or max(heights) - min(heights) < 2.0:
        return []

    center_x = sum(point[0] for point in hull) / len(hull)
    center_y = sum(point[1] for point in hull) / len(hull)
    camera_y = floor_elevation + min(heights) + 1.6
    inset = min(0.35, min(width, depth) * 0.3)
    candidates = [
        (min_x, min_y), (max_x, min_y),
        (max_x, max_y), (min_x, max_y),
    ]
    selected = []
    for corner_x, corner_y in candidates:
        available = [
            point for point in hull
            if all(math.hypot(point[0] - x, point[1] - y) > 0.25 for x, y in selected)
        ]
        if not available:
            continue
        point_x, point_y = min(
            available,
            key=lambda point: math.hypot(point[0] - corner_x, point[1] - corner_y),
        )
        selected.append((point_x, point_y))
    if len(selected) < 2:
        return []

    target = [round(center_x, 3), round(camera_y, 3), round(-center_y, 3)]
    views = []
    for point_x, point_y in selected:
        distance = math.hypot(center_x - point_x, center_y - point_y)
        ratio = min(1.0, inset / max(distance, 1e-6))
        position = [
            round(point_x + (center_x - point_x) * ratio, 3),
            round(camera_y, 3),
            round(-(point_y + (center_y - point_y) * ratio), 3),
        ]
        views.append([position, target])
    return views


def _gable_roof_mesh(hull: list, eave_z: float, pitch_percent: float,
                     thickness: float) -> tuple:
    center_x = sum(point[0] for point in hull) / len(hull)
    center_y = sum(point[1] for point in hull) / len(hull)
    xx = sum((point[0] - center_x) ** 2 for point in hull) / len(hull)
    yy = sum((point[1] - center_y) ** 2 for point in hull) / len(hull)
    xy = sum((point[0] - center_x) * (point[1] - center_y) for point in hull) / len(hull)
    angle = 0.5 * math.atan2(2 * xy, xx - yy)
    cos_angle, sin_angle = math.cos(angle), math.sin(angle)
    local = [
        (
            (x - center_x) * cos_angle + (y - center_y) * sin_angle,
            -(x - center_x) * sin_angle + (y - center_y) * cos_angle,
        )
        for x, y in hull
    ]
    min_v = min(point[1] for point in local)
    max_v = max(point[1] for point in local)
    center_v = (min_v + max_v) / 2
    half_span = (max_v - min_v) / 2
    if half_span <= 1e-6 or pitch_percent <= 0 or thickness <= 0:
        return [], []

    def clip(keep_lower: bool) -> list:
        clipped = []
        for index, start in enumerate(local):
            end = local[(index + 1) % len(local)]
            start_inside = start[1] <= center_v if keep_lower else start[1] >= center_v
            end_inside = end[1] <= center_v if keep_lower else end[1] >= center_v
            if start_inside:
                clipped.append(start)
            if start_inside != end_inside:
                ratio = (center_v - start[1]) / (end[1] - start[1])
                clipped.append((start[0] + ratio * (end[0] - start[0]), center_v))
        return clipped

    side_polygons = [clip(True), clip(False)]
    if any(len(polygon) < 3 for polygon in side_polygons):
        return [], []

    verts = []
    tris = []
    top_indices = {}
    bottom_indices = {}

    def roof_vertex(point: tuple, underside: bool = False) -> int:
        u, v = point
        x = center_x + u * cos_angle - v * sin_angle
        y = center_y + u * sin_angle + v * cos_angle
        z = eave_z + (pitch_percent / 100) * (half_span - abs(v - center_v))
        if underside:
            z -= thickness
        key = (round(x, 8), round(y, 8))
        indices = bottom_indices if underside else top_indices
        if key not in indices:
            indices[key] = len(verts)
            verts.append((x, y, z))
        return indices[key]

    boundary_edges = {}
    for polygon in side_polygons:
        top = [roof_vertex(point) for point in polygon]
        bottom = [roof_vertex(point, underside=True) for point in polygon]
        for index in range(1, len(top) - 1):
            tris.append((top[0], top[index], top[index + 1]))
            tris.append((bottom[0], bottom[index + 1], bottom[index]))
        for index, first in enumerate(top):
            second = top[(index + 1) % len(top)]
            edge = tuple(sorted((first, second)))
            if edge in boundary_edges:
                boundary_edges[edge] = (boundary_edges[edge][0] + 1, first, second)
            else:
                boundary_edges[edge] = (1, first, second)

    for count, first, second in boundary_edges.values():
        if count != 1:
            continue
        first_xy = tuple(round(value, 8) for value in verts[first][:2])
        second_xy = tuple(round(value, 8) for value in verts[second][:2])
        bottom_first = bottom_indices[first_xy]
        bottom_second = bottom_indices[second_xy]
        tris.extend((
            (first, second, bottom_second),
            (first, bottom_second, bottom_first),
        ))
    return verts, tris


def _flat_slab_mesh(hull: list, bottom_z: float, thickness: float) -> tuple:
    if len(hull) < 3 or thickness <= 0:
        return [], []

    count = len(hull)
    verts = (
        [(x, y, bottom_z) for x, y in hull]
        + [(x, y, bottom_z + thickness) for x, y in hull]
    )
    tris = []
    for index in range(1, count - 1):
        tris.append((0, index + 1, index))
        tris.append((count, count + index, count + index + 1))
    for index in range(count):
        next_index = (index + 1) % count
        top_index = count + index
        next_top_index = count + next_index
        tris.extend((
            (index, next_index, next_top_index),
            (index, next_top_index, top_index),
        ))
    return verts, tris


def _horizontal_member_run(record: MeshRec) -> dict | None:
    if len(record.verts) < 8:
        return None
    base_z = min(point[2] for point in record.verts)
    base_points = [
        point for point in record.verts
        if abs(point[2] - base_z) <= 0.01
    ]
    hull = _convex_hull_xy(base_points)
    if len(hull) < 4:
        return None

    edges = [
        (math.hypot(
            hull[(index + 1) % len(hull)][0] - point[0],
            hull[(index + 1) % len(hull)][1] - point[1],
        ), point, hull[(index + 1) % len(hull)])
        for index, point in enumerate(hull)
    ]
    edge_length, edge_start, edge_end = max(edges, key=lambda edge: edge[0])
    if edge_length <= 1e-6:
        return None
    axis = (
        (edge_end[0] - edge_start[0]) / edge_length,
        (edge_end[1] - edge_start[1]) / edge_length,
    )
    normal = (-axis[1], axis[0])
    along = [point[0] * axis[0] + point[1] * axis[1] for point in hull]
    across = [point[0] * normal[0] + point[1] * normal[1] for point in hull]
    length = max(along) - min(along)
    thickness = max(across) - min(across)
    if (
        length < 0.60
        or thickness < 0.04
        or thickness > 1.0
        or length < thickness * 1.5
    ):
        return None
    return {
        "base_z": base_z,
        "axis": axis,
        "normal": normal,
        "u_min": min(along),
        "u_max": max(along),
        "v_min": min(across),
        "v_max": max(across),
        "length": length,
        "thickness": thickness,
    }


def _horizontal_member_center(run: dict) -> tuple[float, float]:
    u = (run["u_min"] + run["u_max"]) / 2
    v = (run["v_min"] + run["v_max"]) / 2
    return (
        run["axis"][0] * u + run["normal"][0] * v,
        run["axis"][1] * u + run["normal"][1] * v,
    )


def _beam_overlaps_door(beam_verts: list, records: list) -> bool:
    if not beam_verts:
        return False
    beam_bounds = [
        (min(point[axis] for point in beam_verts), max(point[axis] for point in beam_verts))
        for axis in range(3)
    ]
    for door in records:
        if door.ifc_class != "IfcDoor" or not door.verts:
            continue
        door_bounds = [
            (min(point[axis] for point in door.verts), max(point[axis] for point in door.verts))
            for axis in range(3)
        ]
        overlaps = [
            min(beam_bounds[axis][1], door_bounds[axis][1])
            - max(beam_bounds[axis][0], door_bounds[axis][0])
            for axis in range(3)
        ]
        if all(overlap > 0.02 for overlap in overlaps):
            return True
    return False


def _interfloor_grid_axes(records: list, storey_names: set[str]) -> list[tuple[float, float]]:
    axes = []
    for wall in records:
        if wall.category != "Muros" or wall.storey not in storey_names:
            continue
        run = _horizontal_member_run(wall)
        if run is None or run["length"] < 1.0:
            continue
        axis = run["axis"]
        for candidate in (axis, (-axis[1], axis[0])):
            if not any(
                abs(candidate[0] * existing[0] + candidate[1] * existing[1]) > 0.98
                for existing in axes
            ):
                axes.append(candidate)
    return axes or [(1.0, 0.0), (0.0, 1.0)]


def _interfloor_columns_at_slab(
    records: list,
    beam_bottom: float,
    slab_top: float,
) -> list[dict]:
    columns = []
    for record in records:
        if (
            record.category != "Columnas"
            or record.ifc_class != "IfcColumn"
            or record.origin != "DXF"
            or not record.handle
            or not record.verts
        ):
            continue
        xs = [point[0] for point in record.verts]
        ys = [point[1] for point in record.verts]
        zs = [point[2] for point in record.verts]
        if min(zs) > slab_top + 0.05 or max(zs) < beam_bottom - 0.05:
            continue
        width_x = max(xs) - min(xs)
        width_y = max(ys) - min(ys)
        if min(width_x, width_y) < 0.06 or max(width_x, width_y) > 1.5:
            continue
        center = ((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2)
        existing = next(
            (
                column for column in columns
                if math.dist(column["center"], center) <= 0.10
            ),
            None,
        )
        if existing is None:
            columns.append({
                "center": center,
                "width_x": width_x,
                "width_y": width_y,
                "handles": [record.handle],
            })
        else:
            existing["width_x"] = max(existing["width_x"], width_x)
            existing["width_y"] = max(existing["width_y"], width_y)
            existing["handles"].append(record.handle)
    for index, column in enumerate(columns):
        column["id"] = index
    return columns


def _adjacent_interfloor_column_pairs(
    columns: list[dict],
    axes: list[tuple[float, float]],
) -> list[tuple[dict, dict]]:
    pairs = {}
    for axis in axes:
        normal = (-axis[1], axis[0])
        rows = []
        for column in sorted(
            columns,
            key=lambda item: (
                item["center"][0] * normal[0] + item["center"][1] * normal[1]
            ),
        ):
            v = column["center"][0] * normal[0] + column["center"][1] * normal[1]
            if not rows or abs(v - rows[-1]["center"]) > 0.15:
                rows.append({"center": v, "columns": [column]})
            else:
                row = rows[-1]
                row["columns"].append(column)
                row["center"] = sum(
                    item["center"][0] * normal[0] + item["center"][1] * normal[1]
                    for item in row["columns"]
                ) / len(row["columns"])
        for row in rows:
            ordered = sorted(
                row["columns"],
                key=lambda item: (
                    item["center"][0] * axis[0] + item["center"][1] * axis[1]
                ),
            )
            for first, second in zip(ordered, ordered[1:]):
                key = tuple(sorted((first["id"], second["id"])))
                pairs[key] = (first, second)
    return list(pairs.values())


def _interfloor_slab_for_pair(
    records: list,
    upper: Storey,
) -> MeshRec | None:
    candidates = []
    for record in records:
        if record.ifc_class != "IfcSlab" or not record.verts:
            continue
        bottom = min(point[2] for point in record.verts)
        top = max(point[2] for point in record.verts)
        if bottom <= upper.elev + 0.35 and top >= upper.elev - 0.35:
            candidates.append((abs(bottom - upper.elev), record))
    return min(candidates, key=lambda item: item[0])[1] if candidates else None


def _add_interfloor_support_beams_for_storeys(
    recs: list,
    storeys: list[Storey],
    stats: dict | None,
) -> list:
    ordered_storeys = sorted(storeys, key=lambda storey: storey.elev)
    wall_storeys = [
        storey.name for storey in ordered_storeys
        if any(
            record.category == "Muros" and record.storey == storey.name
            for record in recs
        )
    ]
    column_storeys = sorted({
        record.storey for record in recs
        if record.category == "Columnas"
        and record.ifc_class == "IfcColumn"
        and record.origin == "DXF"
        and record.handle
    })
    result = {
        "generated": 0,
        "candidate_spans": [],
        "wall_storeys": wall_storeys,
        "column_storeys": column_storeys,
        "skipped_existing": 0,
        "skipped_opening_conflicts": 0,
        "status": "NO_INTERFLOOR_SLAB",
        "required_inputs": [
            "Structural plan confirming each beam span",
            "Confirmed beam section base and height",
        ],
    }
    for lower, upper in zip(ordered_storeys, ordered_storeys[1:]):
        if upper.name.casefold() == "azotea":
            continue
        slab = _interfloor_slab_for_pair(recs, upper)
        if slab is None:
            continue
        slab_bottom = min(point[2] for point in slab.verts)
        slab_top = max(point[2] for point in slab.verts)
        columns = _interfloor_columns_at_slab(recs, slab_bottom, slab_top)
        if not columns:
            result["status"] = "NO_SOURCE_COLUMNS_AT_INTERFLOOR"
            continue
        axes = _interfloor_grid_axes(recs, {lower.name, upper.name})
        pairs = _adjacent_interfloor_column_pairs(columns, axes)
        if not pairs:
            result["status"] = "NO_ALIGNED_COLUMN_PAIRS"
            continue
        for pair_index, (first, second) in enumerate(pairs, start=1):
            start = first["center"]
            end = second["center"]
            dx, dy = end[0] - start[0], end[1] - start[1]
            length = math.hypot(dx, dy)
            if length < 0.60:
                continue
            result["candidate_spans"].append({
                "candidate_id": f"{lower.name}-{upper.name}-{pair_index:02d}",
                "source_columns": [first["handles"], second["handles"]],
                "support_storey": lower.name,
                "supported_storey": upper.name,
                "start_xy_m": [round(start[0], 3), round(start[1], 3)],
                "end_xy_m": [round(end[0], 3), round(end[1], 3)],
                "centerline_length_m": round(length, 3),
                "slab_lower_face_elevation_m": round(slab_bottom, 3),
                "slab_upper_face_elevation_m": round(slab_top, 3),
                "target_beam_top_elevation_m": round(slab_top, 3),
                "section_base_m": None,
                "section_height_m": None,
                "status": "NOT_CREATED_REQUIRES_STRUCTURAL_PLAN_AND_SECTION",
            })
    if result["candidate_spans"]:
        result["status"] = "CANDIDATES_ONLY_NOT_CREATED"
    elif result["skipped_opening_conflicts"]:
        result["status"] = "SKIPPED_DOOR_CONFLICTS"
    if stats is not None:
        stats["inferred_interfloor_beams"] = result
    return recs


def _bounds_gap(first: tuple, second: tuple) -> float:
    dx = max(first[0] - second[1], second[0] - first[1], 0.0)
    dy = max(first[2] - second[3], second[2] - first[3], 0.0)
    return math.hypot(dx, dy)


def _connected_entity_groups(rows: list, max_gap: float) -> list:
    parents = list(range(len(rows)))

    def root(index):
        while parents[index] != index:
            parents[index] = parents[parents[index]]
            index = parents[index]
        return index

    ordered = sorted(range(len(rows)), key=lambda index: rows[index]["bounds"][0])
    active = []
    for first in ordered:
        first_bounds = rows[first]["bounds"]
        active = [
            second for second in active
            if rows[second]["bounds"][1] >= first_bounds[0] - max_gap
        ]
        for second in active:
            second_bounds = rows[second]["bounds"]
            if _bounds_gap(first_bounds, second_bounds) <= max_gap:
                first_root, second_root = root(first), root(second)
                if first_root != second_root:
                    parents[second_root] = first_root
        active.append(first)

    groups = {}
    for index, row in enumerate(rows):
        groups.setdefault(root(index), []).append(row)
    return list(groups.values())


def _connected_3dface_groups(entities: list, scale: float) -> list:
    parents = list(range(len(entities)))
    edge_owners = {}

    def root(index):
        while parents[index] != index:
            parents[index] = parents[parents[index]]
            index = parents[index]
        return index

    for index, entity in enumerate(entities):
        points = [
            tuple(
                round(float(value) * scale, 6)
                for value in _point_coordinates(entity.dxf.get(f"vtx{vertex}"))
            )
            for vertex in range(4)
        ]
        if points[-1] == points[-2]:
            points.pop()
        for first, second in zip(points, points[1:] + points[:1]):
            if first == second:
                continue
            edge = tuple(sorted((first, second)))
            owner = edge_owners.get(edge)
            if owner is None:
                edge_owners[edge] = index
                continue
            first_root, second_root = root(index), root(owner)
            if first_root != second_root:
                parents[second_root] = first_root

    groups = {}
    for index, entity in enumerate(entities):
        groups.setdefault(root(index), []).append(entity)
    return list(groups.values())


def _window_symbols(msp, scale: float, rules: list) -> list:
    entities_by_layer = {}
    for entity in msp:
        layer = str(getattr(entity.dxf, "layer", "0"))
        is_mixed_layer = _mixed_door_window_layer(layer)
        if (
            (not is_mixed_layer and match_rule(layer, rules).ifc_class != "IfcWindow")
            or entity.dxftype() not in {"LINE", "LWPOLYLINE", "POLYLINE"}
        ):
            continue
        if entity.dxftype() == "LINE":
            points = [entity.dxf.start, entity.dxf.end]
            if any(abs(point.z) > 1e-6 for point in points):
                continue
        else:
            points = _polyline_plan_points(entity)
            if not points:
                continue
        if len(points) < 2:
            continue
        xs = [float(point[0]) * scale for point in points]
        ys = [float(point[1]) * scale for point in points]
        entities_by_layer.setdefault(layer, []).append({
            "entity": entity,
            "bounds": (min(xs), max(xs), min(ys), max(ys)),
            "closed_outline": (
                entity.dxftype() in {"LWPOLYLINE", "POLYLINE"}
                and bool(getattr(entity, "is_closed", getattr(entity, "closed", False)))
            ),
        })

    symbols = []
    for layer, rows in entities_by_layer.items():
        is_mixed_layer = _mixed_door_window_layer(layer)
        for members in _connected_entity_groups(rows, WINDOW_SYMBOL_GAP_M):
            min_entities = (
                WINDOW_SYMBOL_MIN_ENTITIES if is_mixed_layer
                else 1 if len(members) == 1 and members[0]["closed_outline"]
                else 2
            )
            if len(members) < min_entities:
                continue
            bounds = (
                min(row["bounds"][0] for row in members),
                max(row["bounds"][1] for row in members),
                min(row["bounds"][2] for row in members),
                max(row["bounds"][3] for row in members),
            )
            width = max(bounds[1] - bounds[0], bounds[3] - bounds[2])
            depth = min(bounds[1] - bounds[0], bounds[3] - bounds[2])
            max_width = WINDOW_SYMBOL_MAX_WIDTH_M if is_mixed_layer else 4.0
            if not (
                WINDOW_SYMBOL_MIN_WIDTH_M <= width <= max_width
                and depth <= WINDOW_SYMBOL_MAX_DEPTH_M + 1e-6
                and width >= depth * 2.5
            ):
                continue
            symbols.append({
                "layer": layer,
                "bounds": bounds,
                "entities": [row["entity"] for row in members],
                "width_m": width,
                "depth_m": depth,
                "is_mixed_layer": is_mixed_layer,
            })
    return symbols


def _polyline_plan_points(entity) -> list[tuple[float, float]]:
    entity_type = entity.dxftype()
    if entity_type == "LWPOLYLINE":
        if abs(float(getattr(entity.dxf, "elevation", 0.0))) > 1e-6:
            return []
        points = list(entity.get_points("xyb"))
        return [(float(point[0]), float(point[1])) for point in points]
    if entity_type != "POLYLINE" or any(bool(getattr(entity, flag, False)) for flag in (
        "is_3d_polyline", "is_poly_face_mesh", "is_polygon_mesh",
    )):
        return []
    vertices = list(entity.vertices)
    if any(abs(float(vertex.dxf.location.z)) > 1e-6 for vertex in vertices):
        return []
    elevation = getattr(entity.dxf, "elevation", 0.0)
    if hasattr(elevation, "z"):
        elevation = elevation.z
    if abs(float(elevation)) > 1e-6:
        return []
    return [
        (float(vertex.dxf.location.x), float(vertex.dxf.location.y))
        for vertex in vertices
    ]


def _line_xy(entity, scale: float) -> tuple | None:
    if entity.dxftype() == "LINE":
        start, end = entity.dxf.start, entity.dxf.end
        if abs(float(start.z)) > 1e-6 or abs(float(end.z)) > 1e-6:
            return None
        points = [(start.x, start.y), (end.x, end.y)]
    elif entity.dxftype() in {"LWPOLYLINE", "POLYLINE"}:
        points = _polyline_plan_points(entity)
        if len(points) != 2 or bool(getattr(entity, "is_closed", getattr(entity, "closed", False))):
            return None
    else:
        return None
    return (
        (float(points[0][0]) * scale, float(points[0][1]) * scale),
        (float(points[1][0]) * scale, float(points[1][1]) * scale),
    )


def _door_symbol_groups(msp, scale: float, rules: list) -> tuple[list, dict]:
    entities_by_layer = {}
    for entity in msp:
        layer = str(getattr(entity.dxf, "layer", "0"))
        mixed_layer = _mixed_door_window_layer(layer)
        if (
            (not mixed_layer and match_rule(layer, rules).ifc_class != "IfcDoor")
            or entity.dxftype() not in {"LINE", "ARC", "LWPOLYLINE", "POLYLINE"}
        ):
            continue
        if entity.dxftype() == "LINE":
            if _line_xy(entity, scale) is None:
                continue
        elif entity.dxftype() == "ARC" and abs(float(entity.dxf.center.z)) > 1e-6:
            continue
        elif entity.dxftype() in {"LWPOLYLINE", "POLYLINE"} and not _polyline_plan_points(entity):
            continue
        bounds = dxf_bbox.extents([entity], fast=False)
        if not bounds.has_data:
            continue
        entities_by_layer.setdefault(layer, []).append({
            "entity": entity,
            "bounds": (
                float(bounds.extmin.x) * scale,
                float(bounds.extmax.x) * scale,
                float(bounds.extmin.y) * scale,
                float(bounds.extmax.y) * scale,
            ),
            "closed_outline": (
                entity.dxftype() in {"LWPOLYLINE", "POLYLINE"}
                and bool(getattr(entity, "is_closed", getattr(entity, "closed", False)))
            ),
        })

    symbols = []
    for layer, rows in entities_by_layer.items():
        groups = _connected_entity_groups(rows, DOOR_SYMBOL_GAP_M)
        if _mixed_door_window_layer(layer):
            groups = [
                members for members in groups
                if any(row["entity"].dxftype() == "ARC" for row in members)
            ]
            entities_by_layer[layer] = [
                row for members in groups for row in members
            ]
        for members in groups:
            if len(members) == 1 and members[0]["entity"].dxftype() in {"LWPOLYLINE", "POLYLINE"}:
                min_x, max_x, min_y, max_y = members[0]["bounds"]
                width = max(max_x - min_x, max_y - min_y)
                depth = min(max_x - min_x, max_y - min_y)
                if (
                    members[0]["closed_outline"]
                    and DOOR_SYMBOL_MIN_WIDTH_M <= width <= DOOR_SYMBOL_MAX_WIDTH_M
                    and depth <= 0.20
                    and width >= max(depth * 2.5, DOOR_SYMBOL_MIN_WIDTH_M)
                ):
                    centers = (
                        ((min_x, (min_y + max_y) / 2), (max_x, (min_y + max_y) / 2))
                        if max_x - min_x >= max_y - min_y
                        else (((min_x + max_x) / 2, min_y), ((min_x + max_x) / 2, max_y))
                    )
                    symbols.append({
                        "layer": layer,
                        "entities": [members[0]["entity"]],
                        "jambs": (),
                        "centers": centers,
                        "width_m": width,
                        "has_arc": False,
                    })
                    continue
            lines = [
                (row["entity"], _line_xy(row["entity"], scale))
                for row in members
                if row["entity"].dxftype() in {"LINE", "LWPOLYLINE", "POLYLINE"}
            ]
            lines = [(entity, points) for entity, points in lines if points]
            short_lines = [
                (entity, points, math.dist(*points))
                for entity, points in lines
                if 0.05 <= math.dist(*points) <= DOOR_SYMBOL_MAX_JAMB_LENGTH_M
            ]
            arcs = [row["entity"] for row in members if row["entity"].dxftype() == "ARC"]
            long_lines = [
                (entity, points) for entity, points in lines
                if math.dist(*points) >= 0.45
            ]
            best_candidate = None
            for first_index, (first, first_points, first_length) in enumerate(short_lines):
                first_center = (
                    (first_points[0][0] + first_points[1][0]) / 2,
                    (first_points[0][1] + first_points[1][1]) / 2,
                )
                first_vector = (
                    first_points[1][0] - first_points[0][0],
                    first_points[1][1] - first_points[0][1],
                )
                for second, second_points, second_length in short_lines[first_index + 1:]:
                    if abs(first_length - second_length) > 0.10:
                        continue
                    second_center = (
                        (second_points[0][0] + second_points[1][0]) / 2,
                        (second_points[0][1] + second_points[1][1]) / 2,
                    )
                    dx = second_center[0] - first_center[0]
                    dy = second_center[1] - first_center[1]
                    width = math.hypot(dx, dy)
                    if not DOOR_SYMBOL_MIN_WIDTH_M <= width <= DOOR_SYMBOL_MAX_WIDTH_M:
                        continue
                    if min(abs(dx), abs(dy)) > max(0.03, width * 0.03):
                        continue
                    jamb_alignment = abs(first_vector[0] * dx + first_vector[1] * dy)
                    if jamb_alignment > first_length * width * 0.2:
                        continue

                    if arcs:
                        arc_matches = []
                        for arc in arcs:
                            center = (
                                float(arc.dxf.center.x) * scale,
                                float(arc.dxf.center.y) * scale,
                            )
                            center_gap = min(
                                math.dist(center, first_center),
                                math.dist(center, second_center),
                            )
                            radius_gap = abs(float(arc.dxf.radius) * scale - width)
                            if center_gap <= 0.12 and radius_gap <= 0.20:
                                arc_matches.append(center_gap + radius_gap)
                        if not arc_matches:
                            continue
                        score = min(arc_matches)
                    else:
                        axis = (dx / width, dy / width)
                        overlap_count = 0
                        for _, points in long_lines:
                            projections = [
                                (point[0] - first_center[0]) * axis[0]
                                + (point[1] - first_center[1]) * axis[1]
                                for point in points
                            ]
                            if min(max(projections), width) - max(min(projections), 0.0) >= 0.50:
                                overlap_count += 1
                        if overlap_count < 2:
                            continue
                        score = 1.0

                    candidate = (score, first, second, first_center, second_center, width)
                    if best_candidate is None or candidate[0] < best_candidate[0]:
                        best_candidate = candidate

            if best_candidate is None:
                continue
            _, first, second, first_center, second_center, width = best_candidate
            symbols.append({
                "layer": layer,
                "entities": [row["entity"] for row in members],
                "jambs": (first, second),
                "centers": (first_center, second_center),
                "width_m": width,
                "has_arc": bool(arcs),
            })
    return symbols, entities_by_layer


def _door_symbol_panel(centers: tuple) -> tuple:
    first, second = centers
    half_depth = INFERRED_DOOR_PANEL_THICKNESS_M / 2
    if abs(second[0] - first[0]) >= abs(second[1] - first[1]):
        center_y = (first[1] + second[1]) / 2
        footprint = [
            (min(first[0], second[0]), center_y - half_depth, 0.0),
            (max(first[0], second[0]), center_y - half_depth, 0.0),
            (max(first[0], second[0]), center_y + half_depth, 0.0),
            (min(first[0], second[0]), center_y + half_depth, 0.0),
        ]
    else:
        center_x = (first[0] + second[0]) / 2
        footprint = [
            (center_x - half_depth, min(first[1], second[1]), 0.0),
            (center_x + half_depth, min(first[1], second[1]), 0.0),
            (center_x + half_depth, max(first[1], second[1]), 0.0),
            (center_x - half_depth, max(first[1], second[1]), 0.0),
        ]
    return prism(footprint, INFERRED_DOOR_HEIGHT_M)


def _window_symbol_panel(bounds: tuple) -> tuple:
    min_x, max_x, min_y, max_y = bounds
    if max_x - min_x >= max_y - min_y:
        center_y = (min_y + max_y) / 2
        half_depth = INFERRED_WINDOW_PANEL_THICKNESS_M / 2
        footprint = [
            (min_x, center_y - half_depth, INFERRED_WINDOW_SILL_M),
            (max_x, center_y - half_depth, INFERRED_WINDOW_SILL_M),
            (max_x, center_y + half_depth, INFERRED_WINDOW_SILL_M),
            (min_x, center_y + half_depth, INFERRED_WINDOW_SILL_M),
        ]
    else:
        center_x = (min_x + max_x) / 2
        half_depth = INFERRED_WINDOW_PANEL_THICKNESS_M / 2
        footprint = [
            (center_x - half_depth, min_y, INFERRED_WINDOW_SILL_M),
            (center_x + half_depth, min_y, INFERRED_WINDOW_SILL_M),
            (center_x + half_depth, max_y, INFERRED_WINDOW_SILL_M),
            (center_x - half_depth, max_y, INFERRED_WINDOW_SILL_M),
        ]
    return prism(footprint, INFERRED_WINDOW_HEIGHT_M)


def _distance_to_bounds(x: float, y: float, bounds: tuple) -> float:
    dx = max(bounds[0] - x, 0.0, x - bounds[1])
    dy = max(bounds[2] - y, 0.0, y - bounds[3])
    return math.hypot(dx, dy)


def _wall_components(records: list, gap: float = 1.5) -> list:
    walls = [record for record in records if record.category == "Muros"]
    bounds = [_record_bounds_xy(record) for record in walls]
    parents = list(range(len(walls)))

    def root(index):
        while parents[index] != index:
            parents[index] = parents[parents[index]]
            index = parents[index]
        return index

    for first in range(len(walls)):
        for second in range(first + 1, len(walls)):
            if _bounds_gap(bounds[first], bounds[second]) <= gap:
                root_first, root_second = root(first), root(second)
                if root_first != root_second:
                    parents[root_second] = root_first

    grouped = {}
    for index, record in enumerate(walls):
        grouped.setdefault(root(index), []).append((record, bounds[index]))
    components = []
    for members in grouped.values():
        member_bounds = [item[1] for item in members]
        components.append({
            "records": [item[0] for item in members],
            "bounds": (
                min(item[0] for item in member_bounds),
                max(item[1] for item in member_bounds),
                min(item[2] for item in member_bounds),
                max(item[3] for item in member_bounds),
            ),
        })
    return components


def _exclude_unlabelled_layout_clusters(recs: list, floor_markers: list,
                                        reference_marker, stats: dict | None) -> list:
    marker_counts = {}
    for _, _, storey in floor_markers:
        marker_counts[storey.name] = marker_counts.get(storey.name, 0) + 1
    if len(marker_counts) < 2 or any(count != 1 for count in marker_counts.values()):
        return recs

    selected = {}
    secondary_bounds = []
    for storey_name in marker_counts:
        components = _wall_components([record for record in recs if record.storey == storey_name])
        candidates = [component for component in components if len(component["records"]) >= 3]
        if not candidates:
            return recs
        main = min(
            candidates,
            key=lambda component: _distance_to_bounds(
                reference_marker[0], reference_marker[1], component["bounds"],
            ),
        )
        selected[storey_name] = main
        for component in candidates:
            if component is main:
                continue
            if _bounds_gap(main["bounds"], component["bounds"]) >= 3.0:
                secondary_bounds.append(component["bounds"])

    selected_bounds = [component["bounds"] for component in selected.values()]
    if any(_bounds_gap(first, second) > 2.5
           for index, first in enumerate(selected_bounds)
           for second in selected_bounds[index + 1:]):
        return recs
    if not secondary_bounds:
        return recs

    margin = 1.0
    kept = []
    for record in recs:
        bounds = _record_bounds_xy(record)
        if any(_bounds_gap(bounds, secondary) <= margin for secondary in secondary_bounds):
            _record_mesh_exclusion(stats, record, "UNLABELLED_LAYOUT_CLUSTER")
            continue
        kept.append(record)

    excluded_count = len(recs) - len(kept)
    if excluded_count:
        if stats is not None:
            stats["unlabelled_geometry_excluded"] = excluded_count
        log.warning(
            "Se excluyeron %d elementos de grupos de muros sin planta etiquetada; "
            "se conservan en el DXF original para revisión",
            excluded_count,
        )
    return kept


def _exclude_geometry_outside_wall_envelope(recs: list, stats: dict | None,
                                             margin: float = 1.0) -> list:
    walls = [record for record in recs if record.category == "Muros"]
    if not walls:
        return recs

    wall_bounds = [_record_bounds_xy(record) for record in walls]
    envelope = (
        min(bounds[0] for bounds in wall_bounds) - margin,
        max(bounds[1] for bounds in wall_bounds) + margin,
        min(bounds[2] for bounds in wall_bounds) - margin,
        max(bounds[3] for bounds in wall_bounds) + margin,
    )
    if (
        max(bounds[1] for bounds in wall_bounds) - min(bounds[0] for bounds in wall_bounds) < 2.0
        or max(bounds[3] for bounds in wall_bounds) - min(bounds[2] for bounds in wall_bounds) < 2.0
    ):
        return recs

    kept = []
    for record in recs:
        bounds = _record_bounds_xy(record)
        if (
            bounds[0] >= envelope[0] and bounds[1] <= envelope[1]
            and bounds[2] >= envelope[2] and bounds[3] <= envelope[3]
        ):
            kept.append(record)
        else:
            _record_mesh_exclusion(stats, record, "OUTSIDE_WALL_ENVELOPE")
    excluded_count = len(recs) - len(kept)
    if excluded_count:
        if stats is not None:
            stats["geometry_outside_building_excluded"] = excluded_count
        log.warning(
            "Se excluyeron %d elementos fuera de la envolvente de muros; "
            "se conservan en el DXF original para revisión",
            excluded_count,
        )
    return kept


def _exclude_geometry_beyond_house_distance(
    recs: list,
    stats: dict | None,
    max_distance: float = 100.0,
) -> list:
    walls = [record for record in recs if record.category == "Muros"]
    if not walls:
        return recs
    bounds = [_record_bounds_xy(record) for record in walls]
    envelope = (
        min(item[0] for item in bounds),
        max(item[1] for item in bounds),
        min(item[2] for item in bounds),
        max(item[3] for item in bounds),
    )
    kept = []
    excluded = []
    for record in recs:
        item = _record_bounds_xy(record)
        dx = max(envelope[0] - item[1], item[0] - envelope[1], 0.0)
        dy = max(envelope[2] - item[3], item[2] - envelope[3], 0.0)
        distance = math.hypot(dx, dy)
        if distance > max_distance:
            _record_mesh_exclusion(stats, record, "MORE_THAN_100M_FROM_HOUSE")
            excluded.append({
                "handle": record.handle,
                "name": record.name,
                "distance_m": round(distance, 3),
            })
        else:
            kept.append(record)
    if stats is not None:
        stats["geometry_over_100m_excluded"] = excluded[:500]
        stats["geometry_over_100m_excluded_count"] = len(excluded)
        stats["geometry_over_100m_excluded_truncated"] = len(excluded) > 500
    return kept


def _exclude_unattached_windows(recs: list, stats: dict | None,
                                max_wall_gap: float = 0.25,
                                inferred_only: bool = False) -> list:
    wall_segments = set()
    for record in recs:
        if record.category != "Muros":
            continue
        for triangle in record.tris:
            points = [record.verts[index] for index in triangle]
            xy = {(round(point[0], 5), round(point[1], 5)) for point in points}
            z = {round(point[2], 5) for point in points}
            if len(xy) == 2 and len(z) > 1:
                wall_segments.add(tuple(sorted(xy)))
    if not wall_segments:
        inferred_windows = [
            record for record in recs
            if record.category == "Ventanas" and "BIMPro_Window" in record.psets
        ]
        for record in inferred_windows:
            source = record.psets["BIMPro_Source"]
            source["ClassificationStatus"] = "AMBIGUOUS"
            source["ClassificationEvidence"] += "; NO_WALL_GEOMETRY"
            _record_mesh_exclusion(stats, record, "WINDOW_NOT_ATTACHED_TO_WALL")
        if inferred_windows and stats is not None:
            stats["unattached_windows_excluded"] = len(inferred_windows)
            stats["unattached_windows_excluded_count"] = len(inferred_windows)
            stats["unattached_windows_excluded_records"] = [
                {
                    "handle": record.handle,
                    "name": record.name,
                    "reason": "WINDOW_NOT_ATTACHED_TO_WALL",
                }
                for record in inferred_windows
            ]
        return [record for record in recs if record not in inferred_windows]

    def distance_to_wall(x: float, y: float) -> float:
        nearest = float("inf")
        for (x1, y1), (x2, y2) in wall_segments:
            dx, dy = x2 - x1, y2 - y1
            length_squared = dx * dx + dy * dy
            projection = 0.0 if length_squared == 0 else max(
                0.0, min(1.0, ((x - x1) * dx + (y - y1) * dy) / length_squared)
            )
            nearest = min(nearest, math.hypot(x - (x1 + projection * dx), y - (y1 + projection * dy)))
        return nearest

    kept = []
    excluded_count = 0
    for record in recs:
        if record.category == "Ventanas":
            inferred = "BIMPro_Window" in record.psets
            if inferred_only and not inferred:
                kept.append(record)
                continue
            bounds = _record_bounds_xy(record)
            center_x = (bounds[0] + bounds[1]) / 2
            center_y = (bounds[2] + bounds[3]) / 2
            attachment_points = [(center_x, center_y)]
            if inferred:
                attachment_points.extend((
                    (bounds[0], bounds[2]),
                    (bounds[0], bounds[3]),
                    (bounds[1], bounds[2]),
                    (bounds[1], bounds[3]),
                ))
            wall_gap = min(
                distance_to_wall(x, y) for x, y in attachment_points
            )
            if inferred:
                record.psets["BIMPro_Window"]["WallGap_m"] = round(wall_gap, 3)
                record.psets["BIMPro_Source"]["ClassificationEvidence"] += (
                    f"; WALL_GAP_M:{wall_gap:.3f}"
                )
            allowed_gap = min(max_wall_gap, 0.10) if inferred else max_wall_gap
            if wall_gap > allowed_gap:
                excluded_count += 1
                if inferred:
                    source = record.psets["BIMPro_Source"]
                    source["ClassificationStatus"] = "AMBIGUOUS"
                    source["ClassificationEvidence"] += "; WALL_GAP_EXCEEDS_0.10M"
                _record_mesh_exclusion(stats, record, "WINDOW_NOT_ATTACHED_TO_WALL")
                continue
        kept.append(record)

    if excluded_count:
        if stats is not None:
            stats["unattached_windows_excluded"] = excluded_count
            stats["unattached_windows_excluded_count"] = excluded_count
            stats["unattached_windows_excluded_records"] = [
                {
                    "handle": record.handle,
                    "name": record.name,
                    "reason": "WINDOW_NOT_ATTACHED_TO_WALL",
                }
                for record in recs
                if record.category == "Ventanas"
                and record not in kept
            ]
        log.warning(
            "Se excluyeron %d elementos de ventana que no cumplen la distancia máxima "
            "al muro; "
            "se conservan en el DXF original para revisión",
            excluded_count,
        )
    return kept


def _inferred_window_panel(verts: list, tris: list) -> tuple | None:
    if len(verts) != 8 or len(tris) < 12:
        return None
    base_z = min(point[2] for point in verts)
    footprint = _convex_hull_xy([
        point[:2] for point in verts if abs(point[2] - base_z) <= 1e-6
    ])
    if len(footprint) != 4:
        return None
    edge_lengths = [
        math.dist(footprint[index], footprint[(index + 1) % 4])
        for index in range(4)
    ]
    width, depth = max(edge_lengths), min(edge_lengths)
    if not (0.35 <= width <= 4.0 and 0.02 <= depth <= 0.35 and width >= depth * 2.5):
        return None
    panel, panel_tris = prism(
        [(x, y, base_z + INFERRED_WINDOW_SILL_M) for x, y in footprint],
        INFERRED_WINDOW_HEIGHT_M,
    )
    return panel, panel_tris, width


def _rectangular_wall_profile(record: MeshRec) -> dict | None:
    if record.ifc_class != "IfcWall" or not record.verts:
        return None
    z_bottom = min(point[2] for point in record.verts)
    z_top = max(point[2] for point in record.verts)
    if z_top - z_bottom < 1.5:
        return None
    bottom = _convex_hull_xy([
        point[:2] for point in record.verts if abs(point[2] - z_bottom) <= 1e-5
    ])
    top = _convex_hull_xy([
        point[:2] for point in record.verts if abs(point[2] - z_top) <= 1e-5
    ])
    if len(bottom) != 4 or len(top) != 4 or any(
        math.dist(bottom[index], top[index]) > 0.005 for index in range(4)
    ):
        return None
    footprint = bottom
    edges = [
        (footprint[(index + 1) % 4][0] - footprint[index][0],
         footprint[(index + 1) % 4][1] - footprint[index][1])
        for index in range(4)
    ]
    lengths = [math.hypot(*edge) for edge in edges]
    thickness, length = min(lengths), max(lengths)
    if thickness < 0.05 or length < 1.0 or length / thickness < 4.0:
        return None
    if any(
        abs(lengths[index] - lengths[(index + 2) % 4])
        > max(0.02, lengths[index] * 0.02)
        for index in range(2)
    ):
        return None
    if any(
        abs(edges[index][0] * edges[(index + 1) % 4][0]
            + edges[index][1] * edges[(index + 1) % 4][1])
        > lengths[index] * lengths[(index + 1) % 4] * 0.05
        for index in range(4)
    ):
        return None
    short_edges = [
        index for index, edge_length in enumerate(lengths)
        if edge_length <= thickness * 1.02
    ]
    if len(short_edges) != 2 or (short_edges[0] - short_edges[1]) % 2 != 0:
        return None
    endpoints = [
        (
            (footprint[index][0] + footprint[(index + 1) % 4][0]) / 2,
            (footprint[index][1] + footprint[(index + 1) % 4][1]) / 2,
        )
        for index in short_edges
    ]
    axis_length = math.dist(*endpoints)
    if axis_length < 1.0:
        return None
    return {
        "start": endpoints[0],
        "unit": (
            (endpoints[1][0] - endpoints[0][0]) / axis_length,
            (endpoints[1][1] - endpoints[0][1]) / axis_length,
        ),
        "length": axis_length,
        "thickness": thickness,
        "z_bottom": z_bottom,
        "z_top": z_top,
    }


def _point_on_triangle(point, first, second, third) -> bool:
    ab = tuple(second[index] - first[index] for index in range(3))
    ac = tuple(third[index] - first[index] for index in range(3))
    ap = tuple(point[index] - first[index] for index in range(3))
    cross = (
        ab[1] * ac[2] - ab[2] * ac[1],
        ab[2] * ac[0] - ab[0] * ac[2],
        ab[0] * ac[1] - ab[1] * ac[0],
    )
    cross_length = math.sqrt(sum(value * value for value in cross))
    if cross_length < 1e-12 or abs(sum(
        ap[index] * cross[index] for index in range(3)
    )) / cross_length > 1e-4:
        return False
    dot00 = sum(value * value for value in ab)
    dot01 = sum(ab[index] * ac[index] for index in range(3))
    dot11 = sum(value * value for value in ac)
    dot20 = sum(ap[index] * ab[index] for index in range(3))
    dot21 = sum(ap[index] * ac[index] for index in range(3))
    denominator = dot00 * dot11 - dot01 * dot01
    if abs(denominator) < 1e-12:
        return False
    second_weight = (dot11 * dot20 - dot01 * dot21) / denominator
    third_weight = (dot00 * dot21 - dot01 * dot20) / denominator
    return (
        second_weight >= -1e-7
        and third_weight >= -1e-7
        and second_weight + third_weight <= 1 + 1e-7
    )


def _opening_cut_plan(
    opening: MeshRec,
    wall: dict,
    max_center_offset: float | None = None,
) -> dict | None:
    z_values = [point[2] for point in opening.verts]
    if not z_values or max(z_values) - min(z_values) < 0.6 - 1e-6:
        return None
    z_bottom = min(z_values)
    footprint = _convex_hull_xy([
        point[:2] for point in opening.verts if abs(point[2] - z_bottom) <= 1e-5
    ])
    if len(footprint) != 4:
        return None
    footprint_edges = [
        (
            footprint[(index + 1) % 4][0] - footprint[index][0],
            footprint[(index + 1) % 4][1] - footprint[index][1],
        )
        for index in range(4)
    ]
    longest_edge = max(footprint_edges, key=lambda edge: math.hypot(*edge))
    edge_length = math.hypot(*longest_edge)
    if edge_length <= 1e-9:
        return None
    alignment = abs(
        longest_edge[0] * wall["unit"][0] + longest_edge[1] * wall["unit"][1]
    ) / edge_length
    if alignment < math.cos(math.radians(10.0)):
        return None

    start_x, start_y = wall["start"]
    ux, uy = wall["unit"]
    nx, ny = -uy, ux
    along = [
        (point[0] - start_x) * ux + (point[1] - start_y) * uy
        for point in footprint
    ]
    normal = [
        (point[0] - start_x) * nx + (point[1] - start_y) * ny
        for point in footprint
    ]
    opening_start, opening_end = min(along), max(along)
    width = opening_end - opening_start
    cut_start = max(0.0, opening_start)
    cut_end = min(wall["length"], opening_end)
    wall_overlap = cut_end - cut_start
    depth = max(normal) - min(normal)
    center_offset = abs((max(normal) + min(normal)) / 2)
    center_offset_limit = (
        wall["thickness"] / 2 + 0.12
        if max_center_offset is None
        else max_center_offset
    )
    if not (
        0.50 <= width <= MAX_WALL_OPENING_WIDTH_M
        and wall_overlap >= min(0.35, width * 0.15)
        and depth <= max(0.35, wall["thickness"] * 2.5)
        and width >= max(depth, 0.02) * 2.5
        and center_offset <= center_offset_limit
    ):
        return None

    window_data = opening.psets.get("BIMPro_Window")
    if window_data:
        expected_width = float(window_data.get("Width_m", width))
        if abs(width - expected_width) > max(0.15, expected_width * 0.15):
            return None
        sill = float(window_data.get("SillHeight_m", INFERRED_WINDOW_SILL_M))
        height = float(window_data.get("Height_m", INFERRED_WINDOW_HEIGHT_M))
        opening_bottom = wall["z_bottom"] + sill
        if abs(z_bottom - opening_bottom) > 0.20:
            return None
    else:
        opening_bottom = z_bottom
        sill = opening_bottom - wall["z_bottom"]
        height = max(z_values) - z_bottom
    opening_top = opening_bottom + height
    if (
        height < 0.6
        or opening_bottom < wall["z_bottom"] - 0.05
        or opening_top > wall["z_top"] + 0.02
    ):
        return None
    return {
        "start": cut_start,
        "end": cut_end,
        "width": width,
        "bottom": max(wall["z_bottom"], opening_bottom),
        "top": min(wall["z_top"], opening_top),
        "sill": max(0.0, sill),
        "height": height,
        "center_offset": center_offset,
        "center_along": (opening_start + opening_end) / 2.0,
    }


def _source_geometry_has_opening(wall: MeshRec, opening: MeshRec) -> bool:
    if wall.ifc_class != "IfcWall" or not wall.tris or not opening.verts:
        return False
    z_bottom = min(point[2] for point in opening.verts)
    z_top = max(point[2] for point in opening.verts)
    footprint = _convex_hull_xy([
        point[:2] for point in opening.verts
        if abs(point[2] - z_bottom) <= 1e-5
    ])
    if len(footprint) != 4 or z_top - z_bottom < 0.6 - 1e-6:
        return False
    edges = [
        (
            footprint[(index + 1) % 4][0] - footprint[index][0],
            footprint[(index + 1) % 4][1] - footprint[index][1],
        )
        for index in range(4)
    ]
    longest_edge = max(edges, key=lambda edge: math.hypot(*edge))
    width = math.hypot(*longest_edge)
    if not 0.5 <= width <= MAX_WALL_OPENING_WIDTH_M:
        return False
    unit = (longest_edge[0] / width, longest_edge[1] / width)
    normal = (-unit[1], unit[0])
    origin = footprint[0]
    along = [
        (point[0] - origin[0]) * unit[0]
        + (point[1] - origin[1]) * unit[1]
        for point in footprint
    ]
    normal_coordinates = [
        (point[0] - origin[0]) * normal[0]
        + (point[1] - origin[1]) * normal[1]
        for point in footprint
    ]
    wall_along = [
        (point[0] - origin[0]) * unit[0]
        + (point[1] - origin[1]) * unit[1]
        for point in wall.verts
    ]
    wall_normal = [
        (point[0] - origin[0]) * normal[0]
        + (point[1] - origin[1]) * normal[1]
        for point in wall.verts
    ]
    wall_depth = max(wall_normal) - min(wall_normal)
    if not (
        0.05 <= wall_depth <= 0.6
        and min(wall_along) <= min(along) + 0.05
        and max(wall_along) >= max(along) - 0.05
        and max(wall_along) - min(wall_along) >= width * 0.8
        and abs((min(wall_normal) + max(wall_normal)) / 2
                - (min(normal_coordinates) + max(normal_coordinates)) / 2) <= 0.3
        and min(point[2] for point in wall.verts) <= z_bottom + 0.05
        and max(point[2] for point in wall.verts) >= z_top - 0.05
    ):
        return False

    face_coordinates = (min(wall_normal), max(wall_normal))
    for face_coordinate in face_coordinates:
        for along_fraction in (0.2, 0.5, 0.8):
            for height_fraction in (0.2, 0.5, 0.8):
                distance = min(along) + (max(along) - min(along)) * along_fraction
                point = (
                    origin[0] + unit[0] * distance + normal[0] * face_coordinate,
                    origin[1] + unit[1] * distance + normal[1] * face_coordinate,
                    z_bottom + (z_top - z_bottom) * height_fraction,
                )
                if any(
                    _point_on_triangle(
                        point, wall.verts[first], wall.verts[second],
                        wall.verts[third],
                    )
                    for first, second, third in wall.tris
                ):
                    return False
    return True


def _source_geometry_has_opening_in_segments(
    wall_records: list[MeshRec],
    opening: MeshRec,
) -> bool:
    if not opening.verts:
        return False
    z_values = [point[2] for point in opening.verts]
    z_bottom, z_top = min(z_values), max(z_values)
    if z_top - z_bottom < 0.6 - 1e-6:
        return False
    footprint = _convex_hull_xy([
        point[:2] for point in opening.verts
        if abs(point[2] - z_bottom) <= 1e-5
    ])
    if len(footprint) != 4:
        return False
    edges = [
        (
            footprint[(index + 1) % 4][0] - footprint[index][0],
            footprint[(index + 1) % 4][1] - footprint[index][1],
        )
        for index in range(4)
    ]
    longest_edge = max(edges, key=lambda edge: math.hypot(*edge))
    width = math.hypot(*longest_edge)
    if not 0.5 <= width <= MAX_WALL_OPENING_WIDTH_M:
        return False
    unit = (longest_edge[0] / width, longest_edge[1] / width)
    normal = (-unit[1], unit[0])
    origin = footprint[0]
    along = [
        (point[0] - origin[0]) * unit[0]
        + (point[1] - origin[1]) * unit[1]
        for point in footprint
    ]
    normal_coordinates = [
        (point[0] - origin[0]) * normal[0]
        + (point[1] - origin[1]) * normal[1]
        for point in footprint
    ]
    opening_start, opening_end = min(along), max(along)
    candidate_meshes = []
    candidates = []
    for wall in wall_records:
        if wall.ifc_class != "IfcWall" or not wall.verts or not wall.tris:
            continue
        wall_along = [
            (point[0] - origin[0]) * unit[0]
            + (point[1] - origin[1]) * unit[1]
            for point in wall.verts
        ]
        wall_normal = [
            (point[0] - origin[0]) * normal[0]
            + (point[1] - origin[1]) * normal[1]
            for point in wall.verts
        ]
        wall_z = [point[2] for point in wall.verts]
        along_min, along_max = min(wall_along), max(wall_along)
        normal_min, normal_max = min(wall_normal), max(wall_normal)
        z_min, z_max = min(wall_z), max(wall_z)
        wall_depth = normal_max - normal_min
        center_offset = abs((normal_min + normal_max) / 2 - (
            min(normal_coordinates) + max(normal_coordinates)
        ) / 2)
        if not (
            0.05 <= wall_depth <= 0.6
            and center_offset <= 0.3
            and along_max >= opening_start - 0.3
            and along_min <= opening_end + 0.3
            and z_max >= z_bottom - 0.3
            and z_min <= z_top + 0.3
        ):
            continue
        candidates.append((along_min, along_max, z_min, z_max))
        candidate_meshes.append((wall, wall_normal))

    if not candidates:
        return False
    opening_height = z_top - z_bottom
    side_height_overlap = min(0.3, opening_height * 0.25)
    left_supported = any(
        along_min < opening_start - 0.02
        and along_max >= opening_start - 0.05
        and min(z_max, z_top) - max(z_min, z_bottom) >= side_height_overlap
        for along_min, along_max, z_min, z_max in candidates
    )
    right_supported = any(
        along_min <= opening_end + 0.05
        and along_max > opening_end + 0.02
        and min(z_max, z_top) - max(z_min, z_bottom) >= side_height_overlap
        for along_min, along_max, z_min, z_max in candidates
    )
    edge_support = any(
        along_min <= opening_start + 0.05
        and along_max >= opening_end - 0.05
        and (
            z_bottom - 0.6 <= z_max <= z_bottom + 0.05
            or z_top - 0.05 <= z_min <= z_top + 0.6
        )
        for along_min, along_max, z_min, z_max in candidates
    )
    if not (left_supported and right_supported and edge_support):
        return False

    face_coordinates = (
        min(value for _, values in candidate_meshes for value in values),
        max(value for _, values in candidate_meshes for value in values),
    )
    for face_coordinate in face_coordinates:
        for along_fraction in (0.2, 0.5, 0.8):
            for height_fraction in (0.2, 0.5, 0.8):
                distance = opening_start + width * along_fraction
                point = (
                    origin[0] + unit[0] * distance + normal[0] * face_coordinate,
                    origin[1] + unit[1] * distance + normal[1] * face_coordinate,
                    z_bottom + opening_height * height_fraction,
                )
                if any(
                    _point_on_triangle(
                        point,
                        wall.verts[first],
                        wall.verts[second],
                        wall.verts[third],
                    )
                    for wall, _ in candidate_meshes
                    for first, second, third in wall.tris
                ):
                    return False
    return True


def _segment_walls_for_openings(recs: list, stats: dict | None) -> list:
    wall_records = [record for record in recs if record.category == "Muros"]
    walls = [(record, _rectangular_wall_profile(record)) for record in wall_records]
    walls = [(record, profile) for record, profile in walls if profile is not None]
    openings = [
        record for record in recs
        if record.ifc_class in {"IfcWindow", "IfcDoor"}
    ]
    if not openings:
        return recs

    plans_by_wall = {}
    unapplied = []
    review_required = []
    corrected_associations = []
    cut_handles = []
    source_geometry_cut_handles = []
    for opening in openings:
        same_storey_candidates = []
        nearby_candidates = []
        for wall_record, profile in walls:
            plan = _opening_cut_plan(opening, profile, max_center_offset=0.60)
            if plan is not None:
                candidate = (wall_record, profile, plan)
                nearby_candidates.append(candidate)
                if (
                    wall_record.storey == opening.storey
                    and 0.0 <= plan["center_along"] <= profile["length"]
                    and plan["center_offset"] <= profile["thickness"] / 2 + 0.02
                ):
                    same_storey_candidates.append(candidate)

        if same_storey_candidates:
            candidates = same_storey_candidates
            association_status = "SAME_STOREY"
        else:
            close_candidates = [
                candidate for candidate in nearby_candidates
                if candidate[2]["center_offset"] <= 0.30
            ]
            if close_candidates:
                candidates = close_candidates
                association_status = "CORRECTED_NEAREST_WALL"
            else:
                candidates = [
                    candidate for candidate in nearby_candidates
                    if candidate[2]["center_offset"] <= 0.60
                ]
                association_status = "ASSUMED_WITHIN_0_60M"

        if not candidates:
            source_wall = next((
                record for record in wall_records
                if _source_geometry_has_opening(record, opening)
            ), None)
            if source_wall is not None:
                opening.psets.setdefault("BIMPro_Opening", {}).update({
                    "WallHandle": source_wall.handle,
                    "WallCutStatus": "SOURCE_GEOMETRY_ALREADY_OPEN",
                    "WallAssociationStatus": "SOURCE_GEOMETRY",
                    "RequiresProfessionalReview": True,
                })
                opening.storey = source_wall.storey
                opening.elev = source_wall.elev
                source_geometry_cut_handles.append(opening.handle)
                continue
            if _source_geometry_has_opening_in_segments(wall_records, opening):
                opening.psets.setdefault("BIMPro_Opening", {}).update({
                    "WallCutStatus": "SOURCE_GEOMETRY_ALREADY_OPEN",
                    "WallAssociationStatus": "SOURCE_GEOMETRY_SEGMENTED",
                    "RequiresProfessionalReview": True,
                })
                source_geometry_cut_handles.append(opening.handle)
                continue
            x_values = [point[0] for point in opening.verts]
            y_values = [point[1] for point in opening.verts]
            measured_width = max(
                max(x_values) - min(x_values),
                max(y_values) - min(y_values),
            ) if x_values and y_values else 0.0
            reason = (
                "OPENING_WIDTH_OUT_OF_RANGE"
                if not 0.50 <= measured_width <= MAX_WALL_OPENING_WIDTH_M
                else "NO_COMPATIBLE_WALL"
            )
            opening_data = opening.psets.setdefault("BIMPro_Opening", {})
            opening_data["WallCutStatus"] = reason
            opening_data["WallAssociationStatus"] = "PENDING"
            unapplied.append({
                "handle": opening.handle,
                "name": opening.name,
                "reason": reason,
                "width_m": round(measured_width, 3),
            })
            continue

        candidates.sort(
            key=lambda item: (
                item[2]["center_offset"],
                item[0].handle or "",
            ),
        )
        wall_record, profile, plan = candidates[0]
        if len(candidates) > 1 and (
            candidates[1][2]["center_offset"] - plan["center_offset"] < 0.05
        ):
            association_status = "AMBIGUOUS_NEAREST_WALL"
            review_required.append({
                "handle": opening.handle,
                "name": opening.name,
                "reason": "AMBIGUOUS_MULTIPLE_WALLS",
                "wall_handle": wall_record.handle,
            })
        elif association_status == "ASSUMED_WITHIN_0_60M":
            review_required.append({
                "handle": opening.handle,
                "name": opening.name,
                "reason": "ASSUMED_WALL_WITHIN_0_60M",
                "wall_handle": wall_record.handle,
            })
        elif association_status == "CORRECTED_NEAREST_WALL":
            corrected_associations.append({
                "handle": opening.handle,
                "name": opening.name,
                "wall_handle": wall_record.handle,
                "distance_m": round(plan["center_offset"], 3),
                "opening_storey": opening.storey,
                "wall_storey": wall_record.storey,
            })

        opening.psets.setdefault("BIMPro_Opening", {})[
            "WallAssociationStatus"
        ] = association_status
        plans_by_wall.setdefault(id(wall_record), []).append(
            (opening, profile, plan),
        )

    replacements = {}
    applied_count = 0
    generated_segment_count = 0
    for wall_record, profile in walls:
        wall_plans = sorted(
            plans_by_wall.get(id(wall_record), []),
            key=lambda item: item[2]["start"],
        )
        if not wall_plans:
            continue
        if any(
            wall_plans[index][2]["start"] < wall_plans[index - 1][2]["end"] - 0.02
            for index in range(1, len(wall_plans))
        ):
            for opening, _, _ in wall_plans:
                opening.psets.setdefault("BIMPro_Opening", {})[
                    "WallCutStatus"
                ] = "OVERLAPPING_OPENINGS"
                unapplied.append({
                    "handle": opening.handle,
                    "name": opening.name,
                    "reason": "OVERLAPPING_OPENINGS",
                })
            continue

        pieces = []
        segment_number = 0

        def append_piece(start, end, bottom, top, opening_handles):
            nonlocal segment_number
            if end - start < 0.01 or top - bottom < 0.01:
                return
            ux, uy = profile["unit"]
            x0, y0 = profile["start"]
            p0 = [x0 + ux * start, y0 + uy * start, bottom]
            p1 = [x0 + ux * end, y0 + uy * end, bottom]
            verts, tris = ribbon(p0, p1, top - bottom, profile["thickness"])
            if not tris:
                return
            segment_number += 1
            psets = {
                name: dict(values) if isinstance(values, dict) else values
                for name, values in wall_record.psets.items()
            }
            source = psets.setdefault("BIMPro_Source", {})
            source["GeometryStatus"] = "WALL_SEGMENTED_AROUND_DXF_OPENINGS"
            source["OpeningHandles"] = ",".join(opening_handles)
            pieces.append(replace(
                wall_record,
                name=f"{wall_record.name} segmento {segment_number:02d}",
                verts=verts,
                tris=tris,
                psets=psets,
                center=(
                    sum(point[0] for point in verts) / len(verts),
                    sum(point[1] for point in verts) / len(verts),
                    (bottom + top) / 2,
                ),
            ))

        cursor = 0.0
        all_handles = [opening.handle for opening, _, _ in wall_plans]
        for opening, _, plan in wall_plans:
            append_piece(cursor, plan["start"], profile["z_bottom"], profile["z_top"], all_handles)
            append_piece(plan["start"], plan["end"], profile["z_bottom"], plan["bottom"], [opening.handle])
            append_piece(plan["start"], plan["end"], plan["top"], profile["z_top"], [opening.handle])
            cursor = plan["end"]
            opening_data = opening.psets.setdefault("BIMPro_Opening", {})
            opening_data.update({
                "Width_m": round(plan["width"], 3),
                "Height_m": round(plan["height"], 3),
                "SillHeight_m": round(plan["sill"], 3),
                "WallHandle": wall_record.handle,
                "WallCutStatus": "SEGMENTED",
                "RequiresProfessionalReview": True,
            })
            opening.storey = wall_record.storey
            opening.elev = wall_record.elev
            if "BIMPro_Window" in opening.psets:
                opening.psets["BIMPro_Window"]["WallCutStatus"] = "SEGMENTED"
            applied_count += 1
            cut_handles.append(opening.handle)
        append_piece(cursor, profile["length"], profile["z_bottom"], profile["z_top"], all_handles)
        if pieces:
            replacements[id(wall_record)] = pieces
            generated_segment_count += len(pieces)

    result = []
    for record in recs:
        result.extend(replacements.get(id(record), [record]))
    if stats is not None:
        stats.setdefault("wall_openings_detected_count", len(openings))
        stats["wall_openings_cut_count"] = applied_count + len(source_geometry_cut_handles)
        stats["wall_openings_cut_handles"] = cut_handles + source_geometry_cut_handles
        stats["wall_openings_source_geometry_cut_count"] = len(source_geometry_cut_handles)
        stats["wall_openings_source_geometry_cut_handles"] = source_geometry_cut_handles
        stats["wall_openings_unapplied_count"] = len(unapplied)
        stats["wall_openings_review_required_count"] = len(review_required)
        stats["wall_openings_corrected_count"] = len(corrected_associations)
        cut_handle_set = set(cut_handles)
        stats["wall_openings_review_required_cut_count"] = len(
            {
                item.get("handle") for item in review_required
                if item.get("handle") in cut_handle_set
            }
        )
        stats["wall_openings_generated_segment_count"] = generated_segment_count
        stats["wall_openings_unapplied"] = unapplied[:500]
        stats["wall_openings_review_required"] = review_required[:500]
        stats["wall_openings_corrected"] = corrected_associations[:500]
        if len(unapplied) > 500:
            stats["wall_openings_unapplied_truncated"] = True
        if len(review_required) > 500:
            stats["wall_openings_review_required_truncated"] = True
        if len(corrected_associations) > 500:
            stats["wall_openings_corrected_truncated"] = True
    if unapplied:
        log.warning(
            "No se cortaron %d aberturas DXF por asociación geométrica insuficiente o ambigua",
            len(unapplied),
        )
    return result


def _exclude_unclassified_geometry(recs: list, stats: dict | None) -> list:
    excluded = [record for record in recs if record.category == "Otros"]
    if not excluded:
        return recs

    layers = sorted({
        record.psets["BIMPro_Source"]["CapaDXF"] for record in excluded
    })
    if stats is not None:
        stats["unclassified_geometry_excluded"] = len(excluded)
        stats["unclassified_layers"] = layers
    for record in excluded:
        _record_mesh_exclusion(stats, record, "UNCLASSIFIED_GEOMETRY")
    log.warning(
        "Se excluyeron %d elementos de capas sin clasificar como BIM (%s); "
        "se conservan en el DXF original para revisión",
        len(excluded),
        ", ".join(layers),
    )
    return [record for record in recs if record.category != "Otros"]


def _add_provisional_pitched_roof(recs: list, storeys: list, stats: dict | None) -> list:
    def record_result(generated: bool, **details):
        result = {"generated": generated, **details}
        if stats is not None:
            stats["inferred_roof"] = result
        return result

    if any(record.category == "Cubiertas" for record in recs):
        record_result(False, reason="explicit_roof_geometry_found")
        return recs

    storey_by_name = {storey.name: storey for storey in storeys}
    wall_storeys = [
        name for name in storey_by_name
        if any(record.category == "Muros" and record.storey == name for record in recs)
    ]
    if not wall_storeys:
        record_result(False, reason="no_wall_geometry")
        return recs

    top_storey = max(wall_storeys, key=lambda name: storey_by_name[name].elev)
    top_walls = [
        record for record in recs
        if record.category == "Muros" and record.storey == top_storey
    ]
    wall_top = max(point[2] for record in top_walls for point in record.verts)
    if any(
        record.category == "Losas"
        and record.storey == top_storey
        and max(point[2] for point in record.verts) >= wall_top - 0.3
        for record in recs
    ):
        record_result(False, reason="top_level_slab_requires_roof_review")
        return recs

    hull = _convex_hull_xy([
        point for record in top_walls for point in record.verts
    ])
    area = poly_area(hull)
    if len(hull) < 3 or area < 1.0 or wall_top <= 0:
        record_result(False, reason="upper_wall_footprint_not_reliable")
        return recs

    thickness = 0.15
    pitch_percent = 30.0
    roof_rule = next(rule for rule in DEFAULT_RULES if rule.category == "Cubiertas")
    verts, tris = _gable_roof_mesh(hull, wall_top, pitch_percent, thickness)
    if not tris:
        record_result(False, reason="pitched_roof_geometry_not_reliable")
        return recs
    source_pset = {
        "Origin": "GENERATED",
        "CapaDXF": "INFERRED_ROOF",
        "CapaDXFOriginal": "",
        "Handle": "",
        "DXFEntity": "GENERATED",
        "Regla": "Convex hull of highest storey wall geometry",
        "GeometryStatus": "GENERATED_FROM_TOP_STOREY_WALL_FOOTPRINT",
        "DimensionStatus": "ASSUMED_PITCH_AND_THICKNESS_REQUIRES_REVIEW",
        "BudgetEligibility": "NOT_APPROVED",
        "RequiresProfessionalReview": True,
        "UnitOverride": "inferred",
        "UnitScaleToMeters": 1.0,
        "Conversor": APP_NAME + " " + APP_VERSION,
        "Revision": "DRAFT",
    }
    roof_pset = {
        "RoofType": "PITCHED_GABLE",
        "GeometryStatus": "SUPUESTO",
        "FootprintMethod": "CONVEX_HULL_OF_TOP_STOREY_WALLS",
        "PitchPercent": pitch_percent,
        "PitchStatus": "ASSUMED_NOT_CODE_VERIFIED",
        "Thickness_m": thickness,
        "MaterialSpecification": "NOT_SPECIFIED",
        "StructureStatus": "NOT_DESIGNED",
        "DrainageStatus": "NOT_DESIGNED",
        "CodeBasis": "NSR-10_AND_NEIVA_LOCAL_PERMIT_REVIEW_REQUIRED",
        "DesignChecksPending": (
            "Loads; roof framing and connections; manufacturer minimum pitch; "
            "rainwater drainage; waterproofing; ventilation; local permit review; "
            "professional structural approval"
        ),
        "ConstructionUse": "VISUALIZATION_ONLY_NOT_FOR_CONSTRUCTION_OR_COSTING",
    }
    roof = MeshRec(
        name="Cubierta a dos aguas provisional",
        category="Cubiertas",
        ifc_class="IfcRoof",
        storey=top_storey,
        elev=storey_by_name[top_storey].elev,
        color=roof_rule.color,
        verts=verts,
        tris=tris,
        psets={
            "BIMPro_Source": source_pset,
            "BIMPro_Roof": roof_pset,
        },
        handle="",
        is_space=False,
        center=(
            sum(point[0] for point in hull) / len(hull),
            sum(point[1] for point in hull) / len(hull),
            sum(point[2] for point in verts) / len(verts),
        ),
    )
    recs.append(roof)
    record_result(
        True,
        profile="PITCHED_GABLE",
        storey=top_storey,
        footprint_method="CONVEX_HULL_OF_TOP_STOREY_WALLS",
        footprint_area_m2=round(area, 3),
        pitch_percent=pitch_percent,
        pitch_status="ASSUMED_NOT_CODE_VERIFIED",
        thickness_m=thickness,
        material="NOT_SPECIFIED",
        structure_status="NOT_DESIGNED",
        drainage_status="NOT_DESIGNED",
        status="VISUALIZATION_ONLY_NOT_VERIFIED_FOR_CONSTRUCTION_OR_COSTING",
    )
    log.warning(
        "Se generó una cubierta provisional a dos aguas de %.2f m² con pendiente asumida de %.1f%%; "
        "estructura, material y drenaje sin diseñar; no apta para construcción",
        area, pitch_percent,
    )
    return recs


def _roof_beam_prism(start: tuple, end: tuple, width_axis: tuple,
                     width: float, depth: float) -> tuple:
    direction = tuple(end[index] - start[index] for index in range(3))
    length = math.sqrt(sum(value * value for value in direction))
    if length <= 1e-6 or width <= 0 or depth <= 0:
        return [], []
    direction = tuple(value / length for value in direction)
    normal = (
        width_axis[1] * direction[2] - width_axis[2] * direction[1],
        width_axis[2] * direction[0] - width_axis[0] * direction[2],
        width_axis[0] * direction[1] - width_axis[1] * direction[0],
    )
    normal_length = math.sqrt(sum(value * value for value in normal))
    if normal_length <= 1e-6:
        return [], []
    normal = tuple(value / normal_length for value in normal)
    if normal[2] < 0:
        normal = tuple(-value for value in normal)

    centers = [
        tuple(point[index] - normal[index] * depth / 2 for index in range(3))
        for point in (start, end)
    ]
    verts = []
    for center in centers:
        for width_sign, depth_sign in (
            (-1, -1), (1, -1), (1, 1), (-1, 1),
        ):
            verts.append(tuple(
                center[index]
                + width_axis[index] * width * width_sign / 2
                + normal[index] * depth * depth_sign / 2
                for index in range(3)
            ))
    tris = [
        (0, 1, 2), (0, 2, 3),
        (4, 6, 5), (4, 7, 6),
        (0, 4, 5), (0, 5, 1),
        (1, 5, 6), (1, 6, 2),
        (2, 6, 7), (2, 7, 3),
        (3, 7, 4), (3, 4, 0),
    ]
    return verts, tris


def _beam_bounds_overlap(first: list, second: MeshRec) -> bool:
    if not first or not second.verts:
        return False
    bounds = []
    for verts in (first, second.verts):
        bounds.append(tuple(
            (min(point[axis] for point in verts), max(point[axis] for point in verts))
            for axis in range(3)
        ))
    overlap = [
        max(0.0, min(bounds[0][axis][1], bounds[1][axis][1])
            - max(bounds[0][axis][0], bounds[1][axis][0]))
        for axis in range(3)
    ]
    first_volume = math.prod(max(0.0, high - low) for low, high in bounds[0])
    second_volume = math.prod(max(0.0, high - low) for low, high in bounds[1])
    overlap_volume = math.prod(overlap)
    return (
        min(first_volume, second_volume) > 1e-6
        and overlap_volume / min(first_volume, second_volume) >= 0.60
    )


def _add_provisional_roof_beams(
    recs: list,
    storeys: list[Storey],
    stats: dict | None,
    roof_profile: str,
) -> list:
    def record_result(generated: list, skipped_existing: int, **details):
        empty_status = details.pop("empty_status", "NO_RELIABLE_ROOF_SUPPORT_GEOMETRY")
        skipped_opening_conflicts = details.get("skipped_opening_conflicts", 0)
        result = {
            "generated": len(generated),
            "items": generated,
            "skipped_existing": skipped_existing,
            "status": (
                "VISUALIZATION_ONLY_NOT_VERIFIED_FOR_CONSTRUCTION_OR_COSTING"
                if generated else
                "SOURCE_BEAMS_PRESENT" if skipped_existing else
                "SKIPPED_DOOR_CONFLICTS" if skipped_opening_conflicts else
                empty_status
            ),
            **details,
        }
        if stats is not None:
            stats["inferred_roof_beams"] = result
        return result

    ordered = sorted(storeys, key=lambda storey: storey.elev)
    wall_storeys = [
        storey for storey in ordered
        if any(record.category == "Muros" and record.storey == storey.name for record in recs)
    ]
    if not wall_storeys:
        record_result([], 0)
        return recs

    top_storey = wall_storeys[-1]
    top_walls = [
        record for record in recs
        if record.category == "Muros" and record.storey == top_storey.name
    ]
    components = _wall_components(top_walls)
    if not components:
        record_result([], 0)
        return recs
    main_walls = max(components, key=lambda component: len(component["records"]))["records"]
    hull = _convex_hull_xy([
        point for record in main_walls for point in record.verts
    ])
    area = poly_area(hull)
    if len(hull) < 3 or area < 1.0:
        record_result([], 0)
        return recs

    wall_top = max(point[2] for record in main_walls for point in record.verts)
    center_x = sum(point[0] for point in hull) / len(hull)
    center_y = sum(point[1] for point in hull) / len(hull)
    xx = sum((point[0] - center_x) ** 2 for point in hull) / len(hull)
    yy = sum((point[1] - center_y) ** 2 for point in hull) / len(hull)
    xy = sum((point[0] - center_x) * (point[1] - center_y) for point in hull) / len(hull)
    angle = 0.5 * math.atan2(2 * xy, xx - yy)
    along_axis = (math.cos(angle), math.sin(angle), 0.0)
    transverse_axis = (-math.sin(angle), math.cos(angle), 0.0)
    local = [
        (
            (x - center_x) * along_axis[0] + (y - center_y) * along_axis[1],
            (x - center_x) * transverse_axis[0] + (y - center_y) * transverse_axis[1],
        )
        for x, y in hull
    ]
    min_u, max_u = min(point[0] for point in local), max(point[0] for point in local)
    min_v, max_v = min(point[1] for point in local), max(point[1] for point in local)
    half_span = (max_v - min_v) / 2
    if max_u - min_u < 1.0 or half_span < 0.5:
        record_result([], 0)
        return recs

    roof_records = [record for record in recs if record.category == "Cubiertas"]
    source_beams = [
        record for record in recs
        if record.ifc_class == "IfcBeam" and record.storey == top_storey.name
    ]

    explicit_roofs = [
        record for record in roof_records
        if record.psets.get("BIMPro_Source", {}).get("CapaDXF")
        not in {"INFERRED_ROOF", "INFERRED_AZOTEA_SLAB"}
    ]
    inferred_roof = bool(roof_records) and not explicit_roofs
    if explicit_roofs:
        roof_min_z = min(point[2] for roof in explicit_roofs for point in roof.verts)
        roof_max_z = max(point[2] for roof in explicit_roofs for point in roof.verts)
        if roof_max_z - roof_min_z > 0.30:
            roof_profile = "pitched"
        else:
            roof_profile = "flat"
    elif roof_records:
        roof = roof_records[0]
        roof_data = roof.psets.get("BIMPro_Roof", {})
        if roof_data.get("RoofType") == "PITCHED_GABLE":
            roof_profile = "pitched"
        elif roof_data.get("RoofType") == "ACCESSIBLE_FLAT_SLAB":
            roof_profile = "flat"
    elif not roof_records:
        record_result([], 0)
        return recs

    roof_data = (
        roof_records[0].psets.get("BIMPro_Roof", {})
        if roof_records else {}
    )
    roof_construction = (
        roof_records[0].psets.get("BIMPro_Construction", {})
        if roof_records else {}
    )
    roof_thickness = roof_data.get(
        "Thickness_m", roof_construction.get("Thickness_m", 0.15),
    )
    if not isinstance(roof_thickness, (int, float)) or roof_thickness <= 0:
        roof_thickness = 0.15
    pitch_percent = roof_data.get("PitchPercent", 30.0)
    if not isinstance(pitch_percent, (int, float)) or pitch_percent <= 0:
        pitch_percent = 30.0
    if explicit_roofs and roof_profile == "pitched":
        peak_z = max(point[2] for roof in explicit_roofs for point in roof.verts)
        pitch_percent = max(1.0, min(200.0, (peak_z - wall_top) / half_span * 100))

    depth = 0.20
    width = 0.12
    station_spacing = 1.20 if roof_profile == "pitched" else 2.40
    station_count = max(1, math.ceil((max_u - min_u) / station_spacing))
    stations = [
        min_u + (max_u - min_u) * (index + 0.5) / station_count
        for index in range(station_count)
    ]

    def section_at(u: float) -> tuple[float, float] | None:
        intersections = []
        for start, end in zip(local, local[1:] + local[:1]):
            u0, v0 = start
            u1, v1 = end
            if abs(u1 - u0) <= 1e-8:
                if abs(u - u0) <= 1e-6:
                    intersections.extend((v0, v1))
                continue
            if min(u0, u1) - 1e-8 <= u <= max(u0, u1) + 1e-8:
                ratio = (u - u0) / (u1 - u0)
                if -1e-8 <= ratio <= 1 + 1e-8:
                    intersections.append(v0 + ratio * (v1 - v0))
        if len(intersections) < 2:
            return None
        return min(intersections), max(intersections)

    generated = []
    skipped_existing = 0
    skipped_opening_conflicts = 0
    beam_rule = next(rule for rule in DEFAULT_RULES if rule.ifc_class == "IfcBeam")

    def world_point(u: float, v: float, z: float) -> tuple:
        return (
            center_x + u * along_axis[0] + v * transverse_axis[0],
            center_y + u * along_axis[1] + v * transverse_axis[1],
            z,
        )

    def append_beam(start: tuple, end: tuple, role: str):
        nonlocal skipped_existing, skipped_opening_conflicts
        verts, tris = _roof_beam_prism(start, end, along_axis, width, depth)
        if not tris:
            return
        if _beam_overlaps_door(verts, recs):
            skipped_opening_conflicts += 1
            return
        if any(_beam_bounds_overlap(verts, beam) for beam in source_beams):
            skipped_existing += 1
            return
        name = f"Viga provisional de cubierta {len(generated) + 1:02d}"
        psets = {
            "BIMPro_Source": {
                "Origin": "GENERATED",
                "CapaDXF": "INFERRED_ROOF_BEAM",
                "CapaDXFOriginal": "",
                "Handle": "",
                "DXFEntity": "GENERATED",
                "Regla": "Top-storey wall footprint and requested roof profile",
                "GeometryStatus": "GENERATED_FROM_TOP_STOREY_WALL_FOOTPRINT",
                "DimensionStatus": "ASSUMED_DEFAULT_SECTION_REQUIRES_REVIEW",
                "BudgetEligibility": "NOT_APPROVED",
                "RequiresProfessionalReview": True,
                "UnitOverride": "inferred",
                "UnitScaleToMeters": 1.0,
                "Conversor": APP_NAME + " " + APP_VERSION,
                "Revision": "DRAFT",
            },
            "BIMPro_Construction": {
                "SystemType": "PROVISIONAL_ROOF_FRAMING_BEAM",
                "MemberRole": role,
                "GeometryStatus": "INFERRED_FROM_TOP_STOREY_WALL_FOOTPRINT",
                "MaterialStatus": "STRUCTURAL_SPECIFICATION_PENDING",
                "MaterialSpecification": "PENDING_PROJECT_SPECIFICATION",
                "Thickness_m": depth,
                "BeamWidth_m": width,
                "BeamDepth_m": depth,
                "FootprintArea_m2": round(
                    math.sqrt(sum((end[axis] - start[axis]) ** 2 for axis in range(3)))
                    * width,
                    3,
                ),
                "SupportStorey": top_storey.name,
                "StructuralDesignStatus": "NOT_DESIGNED",
                "RequiresProfessionalReview": True,
                "CostStatus": "PENDING_BUDGET_AND_MARKET_REFERENCE",
                "ConstructionUse": "VISUALIZATION_ONLY_NOT_FOR_CONSTRUCTION_OR_COSTING",
            },
        }
        recs.append(MeshRec(
            name=name,
            category="Vigas",
            ifc_class="IfcBeam",
            storey=top_storey.name,
            elev=min(point[2] for point in verts),
            color=beam_rule.color,
            verts=verts,
            tris=tris,
            psets=psets,
            handle="",
            is_space=False,
            center=tuple(
                sum(point[axis] for point in verts) / len(verts)
                for axis in range(3)
            ),
        ))
        generated.append({
            "name": name,
            "storey": top_storey.name,
            "member_role": role,
            "length_m": round(
                math.sqrt(sum((end[axis] - start[axis]) ** 2 for axis in range(3))),
                3,
            ),
            "width_m": width,
            "depth_m": depth,
            "status": "VISUALIZATION_ONLY_NOT_VERIFIED_FOR_CONSTRUCTION_OR_COSTING",
        })

    for u in stations:
        section = section_at(u)
        if section is None:
            continue
        v_min, v_max = section
        if roof_profile == "pitched":
            center_v = (min_v + max_v) / 2
            for eave_v, ridge_v in (
                (v_min, center_v), (v_max, center_v),
            ):
                eave_height = wall_top + (pitch_percent / 100) * (
                    half_span - abs(eave_v - center_v)
                )
                ridge_height = wall_top + (pitch_percent / 100) * half_span
                underside_start = world_point(
                    u, eave_v, eave_height - roof_thickness,
                )
                underside_end = world_point(
                    u, ridge_v, ridge_height - roof_thickness,
                )
                append_beam(
                    underside_start,
                    underside_end,
                    "CONCEPTUAL_PITCHED_ROOF_RAFTER",
                )
        else:
            underside_z = wall_top
            append_beam(
                world_point(u, v_min, underside_z),
                world_point(u, v_max, underside_z),
                "CONCEPTUAL_FLAT_ROOF_SUPPORT",
            )

    record_result(
        generated,
        skipped_existing,
        storey=top_storey.name,
        profile=roof_profile.upper(),
        footprint_method="CONVEX_HULL_OF_MAIN_TOP_STOREY_WALL_COMPONENT",
        footprint_area_m2=round(area, 3),
        beam_width_m=width,
        beam_depth_m=depth,
        spacing_m=station_spacing,
        inferred_roof=inferred_roof,
        skipped_opening_conflicts=skipped_opening_conflicts,
        empty_status=(
            "SOURCE_BEAMS_PRESENT" if skipped_existing else
            "SKIPPED_DOOR_CONFLICTS" if skipped_opening_conflicts else
            "NO_RELIABLE_ROOF_SUPPORT_GEOMETRY"
        ),
    )
    if generated:
        log.warning(
            "Se generaron %d vigas conceptuales de cubierta sin diseño estructural; "
            "solo para visualización y revisión profesional",
            len(generated),
        )
    return recs


def _catalog_tokens(value: str) -> set:
    normalized = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii").upper()
    normalized = re.sub(r"[^A-Z0-9]+", " ", normalized).strip()
    return {
        re.sub(r"\d+$", "", word)
        for word in normalized.split()
        if word not in {"DE", "DEL", "LA", "LAS", "EL", "LOS"}
    }


def _furniture_catalog_match(name: str):
    name_tokens = _catalog_tokens(name)
    matches = []
    for key, spec in MOBILIARIO_IFC_CLASSES.items():
        aliases = (key,) + MOBILIARIO_IFC_ALIASES.get(key, ())
        for alias in aliases:
            required = _catalog_tokens(alias)
            if required and required.issubset(name_tokens):
                matches.append((len(required), key, spec))
    if not matches:
        return None
    _, key, spec = max(matches, key=lambda match: (match[0], match[1]))
    return key, spec


def _catalog_furniture_properties(key: str, spec: dict) -> dict:
    width, depth, bbox_height = spec["bbox"]
    red, green, blue = spec["color_rgb"]
    return {
        "CatalogKey": key,
        "CatalogIfcClass": spec["ifc_class"],
        "CatalogPredefinedType": spec["predefined_type"],
        "ObjectType": spec["object_type"],
        "Material": spec["material"],
        "ColorR": red,
        "ColorG": green,
        "ColorB": blue,
        "CatalogHeight_m": spec["height"],
        "CatalogBBoxWidth_m": width,
        "CatalogBBoxDepth_m": depth,
        "CatalogBBoxHeight_m": bbox_height,
        "FootprintSource": "DXF; catálogo usado solo como referencia",
    }


def _named_furniture_rule(name: str, rule: LayerRule, rules: list) -> LayerRule:
    if rule.kind == "ignore" and rule.category != "Otros":
        return rule
    normalized = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii").upper()
    normalized = re.sub(r"[^A-Z0-9]+", " ", normalized).strip()

    words = {re.sub(r"\d+$", "", word) for word in normalized.split()}
    catalog_match = _furniture_catalog_match(name)

    def has_token(*tokens: str) -> bool:
        return any(token in normalized if " " in token else token in words for token in tokens)

    sanitary = has_token("INODORO", "TOILET", "WATER CLOSET", "WC", "LAVABO", "TARJA", "LAVADERO", "FREGADERO")
    furniture = has_token(
        "MOBILIARIO", "MUEBLE", "FURNITURE", "CAMA", "BED", "SILLA", "CHAIR", "SILLON", "SOFA",
        "MESA", "TABLE", "ESCRITORIO", "DESK", "BANCO", "BARRA", "BAR", "REFRIGERADOR",
        "REFRIGERATOR", "FRIDGE", "ESTUFA", "COCINA", "RANGE", "LAVADORA", "WASHER", "ARMARIO",
        "CLOSET", "ROPERO", "GABINETE", "CABINET",
    )
    if rule.category == "Otros" and (sanitary or furniture):
        desired_category = "Sanitarios" if sanitary else "Mobiliario"
        rule = next((candidate for candidate in rules if candidate.category == desired_category), rule)
    if rule.category == "Mobiliario" and sanitary:
        rule = next((candidate for candidate in rules if candidate.category == "Sanitarios"), rule)
    if catalog_match and not sanitary:
        spec = catalog_match[1]
        furniture_rule = next((candidate for candidate in rules if candidate.category == "Mobiliario"), rule)
        rule = replace(
            furniture_rule,
            ifc_class=spec["ifc_class"],
            height=spec["height"],
        )
    height_rules = (
        (("INODORO", "TOILET", "WATER CLOSET"), 0.45),
        (("CAMA", "BED"), 0.55),
        (("REFRIGERADOR", "REFRIGERATOR", "FRIDGE"), 1.80),
        (("ESTUFA", "COCINA", "RANGE"), 0.90),
        (("LAVADORA", "WASHER", "LAVADERO", "TARJA", "FREGADERO", "LAVABO"), 0.90),
        (("BANCO BARRA", "BARRA"), 1.05),
        (("SILLA", "CHAIR"), 0.85),
        (("SILLON", "SOFA"), 0.82),
        (("MESA", "TABLE", "ESCRITORIO", "DESK"), 0.75),
    )
    height = (
        catalog_match[1]["height"]
        if catalog_match and not sanitary
        else next((value for tokens, value in height_rules if has_token(*tokens)), rule.height)
    )
    return replace(rule, height=height)


def _is_spiral_stair_name(name: str) -> bool:
    return bool(_catalog_tokens(name) & {"CARACOL", "SPIRAL", "HELICOIDAL"})


def _named_spiral_stair_rule(name: str, rule: LayerRule, rules: list) -> LayerRule:
    if (rule.kind == "ignore" and rule.category != "Otros") or not _is_spiral_stair_name(name):
        return rule
    return next((candidate for candidate in rules if candidate.category == "Escaleras"), rule)


def _spiral_stair_geometry(center: tuple, parameters: dict, base_z: float = 0.0) -> tuple:
    radius_outer = float(parameters["radio_exterior"])
    radius_inner = float(parameters["radio_interior"])
    height = float(parameters["altura_piso"])
    count = int(parameters["num_peldanos"])
    angle_total = float(parameters["angulo_total"])
    if (
        not all(math.isfinite(value) for value in (radius_outer, radius_inner, height, angle_total, base_z))
        or radius_inner <= 0
        or radius_inner >= radius_outer
        or height <= 0
        or count < 3
        or count > 200
        or not 0 < angle_total <= 720
    ):
        raise ValueError("Parámetros inválidos para escalera de caracol.")

    cx, cy = center
    riser = height / count
    tread_thickness = min(0.06, riser * 0.35)
    tread_verts, tread_tris = [], []
    for index in range(count):
        start = math.radians(angle_total * index / count)
        end = math.radians(angle_total * (index + 1) / count)
        z = base_z + riser * index
        footprint = [
            (cx + radius_inner * math.cos(start), cy + radius_inner * math.sin(start), z),
            (cx + radius_outer * math.cos(start), cy + radius_outer * math.sin(start), z),
            (cx + radius_outer * math.cos(end), cy + radius_outer * math.sin(end), z),
            (cx + radius_inner * math.cos(end), cy + radius_inner * math.sin(end), z),
        ]
        vertices, triangles = prism(footprint, tread_thickness)
        offset = len(tread_verts)
        tread_verts.extend(vertices)
        tread_tris.extend((a + offset, b + offset, c + offset) for a, b, c in triangles)

    column_footprint = [
        (cx + radius_inner * math.cos(2 * math.pi * index / 32),
         cy + radius_inner * math.sin(2 * math.pi * index / 32),
         base_z)
        for index in range(32)
    ]
    column_verts, column_tris = prism(column_footprint, height)
    return (tread_verts, tread_tris), (column_verts, column_tris), tread_thickness


def _make_spiral_stair_records(records: list, block_name: str, handle: str,
                               storeys: list, block_counts: dict):
    if not records or len({record.storey for record in records}) != 1:
        log.warning("No se pudo inferir la planta de la escalera caracol %s; se conserva su geometría DXF", block_name)
        return None

    first = records[0]
    current_storey = next((storey for storey in storeys if storey.name == first.storey), None)
    upper_storeys = [storey for storey in storeys if current_storey and storey.elev > current_storey.elev]
    next_storey = min(upper_storeys, key=lambda storey: storey.elev) if upper_storeys else None
    if current_storey is None or next_storey is None:
        log.warning("No hay una planta superior definida para inferir la altura de %s; se conserva su geometría DXF", block_name)
        return None

    points = [point for record in records for point in record.verts]
    xs, ys, zs = ([point[axis] for point in points] for axis in range(3))
    diameter = min(max(xs) - min(xs), max(ys) - min(ys))
    radius_outer = diameter / 2
    if not math.isfinite(radius_outer) or radius_outer <= 0.3:
        log.warning("La huella DXF de %s es insuficiente para inferir la escalera caracol; se conserva su geometría DXF", block_name)
        return None

    height = next_storey.elev - current_storey.elev
    parameters = {
        "radio_exterior": radius_outer,
        "radio_interior": min(0.22, max(0.06, radius_outer * 0.18)),
        "altura_piso": height,
        "num_peldanos": max(8, min(64, math.ceil(height / 0.18))),
        "angulo_total": 360.0,
    }
    center = ((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2)
    base_z = min(zs)
    (tread_verts, tread_tris), (column_verts, column_tris), tread_thickness = (
        _spiral_stair_geometry(center, parameters, base_z)
    )
    layer = first.psets["BIMPro_Source"]["CapaDXF"]
    key = ("spiral", layer, block_name.casefold())
    block_counts[key] = block_counts.get(key, 0) + 1
    suffix = f"{block_counts[key]:02d}"
    source = dict(first.psets["BIMPro_Source"])
    source.update({
        "Handle": handle,
        "BloqueDXF": block_name,
        "GeometriaEscalera": "Peldaños sectoriales paramétricos y columna central; inferida de la huella DXF",
        "Revision": "DRAFT",
    })
    stair_properties = {
        "IfcPredefinedType": "SPIRAL_STAIR",
        "ObjectType": "Escalera de caracol paramétrica",
        "RadioExterior_m": parameters["radio_exterior"],
        "RadioInterior_m": parameters["radio_interior"],
        "AlturaPiso_m": height,
        "NumeroPeldanos": parameters["num_peldanos"],
        "AnguloTotal_deg": parameters["angulo_total"],
        "EspesorPeldano_m": tread_thickness,
        "GeometriaFuente": "Huella DXF; dimensiones verticales inferidas",
        "Revision": "DRAFT",
    }
    stair_center = (center[0], center[1], base_z + height / 2)
    return [
        MeshRec(
            name=f"{block_name} caracol {suffix}",
            category="Escaleras",
            ifc_class="IfcStair",
            storey=current_storey.name,
            elev=current_storey.elev,
            color=(0.68, 0.62, 0.52, 0.0),
            verts=tread_verts,
            tris=tread_tris,
            psets={"BIMPro_Source": dict(source), "BIMPro_Stair": dict(stair_properties)},
            handle=handle,
            center=stair_center,
        ),
        MeshRec(
            name=f"{block_name} columna central {suffix}",
            category="Columnas",
            ifc_class="IfcColumn",
            storey=current_storey.name,
            elev=current_storey.elev,
            color=(0.55, 0.55, 0.58, 0.0),
            verts=column_verts,
            tris=column_tris,
            psets={
                "BIMPro_Source": dict(source),
                "BIMPro_Stair": {
                    "IfcPredefinedType": "COLUMN",
                    "ObjectType": "Columna central de escalera caracol",
                    "Radio_m": parameters["radio_interior"],
                    "Altura_m": height,
                    "Revision": "DRAFT",
                },
            },
            handle=handle,
            center=stair_center,
        ),
    ]


def _merge_insert_records(records: list, block_name: str, handle: str, block_counts: dict) -> MeshRec:
    first = records[0]
    verts, tris = [], []
    for record in records:
        offset = len(verts)
        verts.extend(record.verts)
        tris.extend((a + offset, b + offset, c + offset) for a, b, c in record.tris)
    layer = first.psets["BIMPro_Source"]["CapaDXF"]
    key = (first.category, layer, block_name.casefold())
    block_counts[key] = block_counts.get(key, 0) + 1
    name = f"{block_name} {block_counts[key]:02d}"
    xs, ys, zs = ([point[axis] for point in verts] for axis in range(3))
    center = (
        sum(xs) / len(xs),
        sum(ys) / len(ys),
        (min(zs) + max(zs)) / 2,
    )
    source = dict(first.psets["BIMPro_Source"])
    source.update({
        "Handle": handle,
        "BloqueDXF": block_name,
        "GeometriaMobiliario": "Huella DXF extruida; altura estimada por nombre del bloque",
        "AlturaInferida_m": round(max(zs) - min(zs), 3),
        "Revision": "DRAFT",
    })
    psets = {name: dict(values) for name, values in first.psets.items()}
    psets["BIMPro_Source"] = source
    return MeshRec(
        name=name,
        category=first.category,
        ifc_class=first.ifc_class,
        storey=first.storey,
        elev=first.elev,
        color=first.color,
        verts=verts,
        tris=tris,
        psets=psets,
        handle=handle,
        is_space=False,
        center=center,
    )


def _make_pxx_proxy_records(
    layer_lines: dict,
    layer_handles: dict,
    layer_rules: dict,
    storeys: list,
    scale: float,
    source_filename: str | None,
    source_sha256: str | None,
    stats: dict | None,
) -> list:
    records = []
    for index, layer in enumerate(sorted(layer_lines), start=1):
        lines = layer_lines[layer]
        if not lines:
            continue
        points = [point for line in lines for point in line]
        xs = [point[0] for point in points]
        ys = [point[1] for point in points]
        zs = [point[2] for point in points]
        min_x, max_x = min(xs), max(xs)
        min_y, max_y = min(ys), max(ys)
        min_z, max_z = min(zs), max(zs)
        bbox = [
            (min_x, min_y, min_z),
            (max_x, min_y, min_z),
            (max_x, max_y, min_z),
            (min_x, max_y, min_z),
        ]
        st = storeys[0]
        rule = layer_rules[layer]
        source = {
            "Origin": "DXF",
            "CapaDXF": layer,
            "CapaDXFOriginal": layer,
            "Handle": layer_handles[layer][0],
            "DXFEntity": "AGGREGATED_LWPOLYLINE_LAYER",
            "Regla": rule.pattern,
            "ClassificationStatus": "PROPOSED",
            "ClassificationEvidence": f"PXX_LAYER_LINEWORK:{layer}",
            "GeometryStatus": "SOURCE_2D_LINEWORK_PRESERVED",
            "DimensionStatus": "SOURCE_2D_REQUIRES_REVIEW",
            "BudgetEligibility": "NOT_APPROVED",
            "RequiresProfessionalReview": True,
            "UnitScaleToMeters": scale,
            "Conversor": APP_NAME + " " + APP_VERSION,
            "SourceEntityCount": len(layer_handles[layer]),
            "SourceLineSegmentCount": len(lines),
        }
        if source_filename:
            source["SourceFilename"] = source_filename
        if source_sha256:
            source["SourceSHA256"] = source_sha256
        records.append(MeshRec(
            name=f"Geometría CAD preservada {index:02d}",
            category=rule.category,
            ifc_class=rule.ifc_class,
            storey=st.name,
            elev=st.elev,
            color=rule.color,
            verts=bbox,
            tris=[],
            psets={"BIMPro_Source": source},
            handle=layer_handles[layer][0],
            center=((min_x + max_x) / 2.0, (min_y + max_y) / 2.0, (min_z + max_z) / 2.0),
            lines=lines,
        ))
    if stats is not None:
        stats["pxx_preserved_layer_count"] = len(records)
        stats["pxx_preserved_source_entity_count"] = sum(
            record.psets["BIMPro_Source"]["SourceEntityCount"] for record in records
        )
        stats["pxx_preserved_line_segment_count"] = sum(
            record.psets["BIMPro_Source"]["SourceLineSegmentCount"] for record in records
        )
    return records


def _make_pxx_roof_slab(
    doc,
    storeys: list,
    scale: float,
    source_filename: str | None,
    source_sha256: str | None,
    stats: dict | None,
) -> MeshRec | None:
    points = []
    handles = []
    origins = _pxx_sheet_origins(doc)
    origin_x, origin_y = origins.get(PXX_ROOF_LAYER, (0.0, 0.0))
    for entity in doc.modelspace():
        layer = str(getattr(entity.dxf, "layer", ""))
        if layer != PXX_ROOF_LAYER or entity.dxftype() != "LWPOLYLINE":
            continue
        with entity.points() as point_iterator:
            points.extend(
                (
                    (float(point[0]) - origin_x) * scale,
                    (float(point[1]) - origin_y) * scale,
                )
                for point in point_iterator
            )
        handles.append(str(getattr(entity.dxf, "handle", "")))
    hull = _convex_hull_xy(points)
    if len(hull) < 3 or poly_area(hull) < 1.0:
        return None
    storey = next(
        (item for item in storeys if item.name == "Azotea"),
        storeys[-1],
    )
    verts, tris = _flat_slab_mesh(hull, storey.elev, 0.15)
    if not tris:
        return None
    source = {
        "Origin": "DXF",
        "CapaDXF": PXX_ROOF_LAYER,
        "CapaDXFOriginal": PXX_ROOF_LAYER,
        "Handle": handles[0] if handles else "",
        "DXFEntity": "AGGREGATED_PXX_ROOF_OUTLINE",
        "Regla": "PXX_PLAN_SHEET_ROOF_OUTLINE",
        "ClassificationStatus": "PROPOSED",
        "ClassificationEvidence": f"PXX_ROOF_OUTLINE:{PXX_ROOF_LAYER}",
        "GeometryStatus": "SOURCE_PXX_ROOF_OUTLINE",
        "DimensionStatus": "ASSUMED_ROOF_THICKNESS_REQUIRES_REVIEW",
        "BudgetEligibility": "NOT_APPROVED",
        "RequiresProfessionalReview": True,
        "UnitScaleToMeters": scale,
        "Conversor": APP_NAME + " " + APP_VERSION,
        "SourceEntityCount": len(handles),
    }
    if source_filename:
        source["SourceFilename"] = source_filename
    if source_sha256:
        source["SourceSHA256"] = source_sha256
    if stats is not None:
        stats["pxx_roof_slab"] = {
            "generated": True,
            "source_entity_count": len(handles),
            "footprint_area_m2": round(poly_area(hull), 3),
        }
    roof_rule = next(rule for rule in DEFAULT_RULES if rule.category == "Cubiertas")
    return MeshRec(
        name="Losa de cubierta Pxx",
        category="Cubiertas",
        ifc_class="IfcSlab",
        storey=storey.name,
        elev=storey.elev,
        color=roof_rule.color,
        verts=verts,
        tris=tris,
        psets={
            "BIMPro_Source": source,
            "BIMPro_Construction": {
                "SystemType": "PXX_ROOF_OUTLINE_SLAB",
                "IfcPredefinedType": "ROOF",
                "Thickness_m": 0.15,
                "GeometryStatus": "SOURCE_PXX_ROOF_OUTLINE",
                "RequiresProfessionalReview": True,
            },
            "BIMPro_Roof": {
                "RoofType": "FLAT_SLAB",
                "GeometryStatus": "SOURCE_PXX_ROOF_OUTLINE",
                "Thickness_m": 0.15,
                "RequiresProfessionalReview": True,
            },
        },
        handle=handles[0] if handles else "",
        center=(
            sum(point[0] for point in hull) / len(hull),
            sum(point[1] for point in hull) / len(hull),
            storey.elev + 0.075,
        ),
    )


def _add_provisional_residential_slabs(recs: list, storeys: list,
                                       stats: dict | None,
                                       thickness: float = 0.15,
                                       generate_roof: bool = True) -> list:
    def main_wall_footprint(storey_name: str):
        walls = [
            record for record in recs
            if record.category == "Muros" and record.storey == storey_name
        ]
        components = _wall_components(walls)
        if not components:
            return None
        main = max(components, key=lambda component: len(component["records"]))
        hull = _convex_hull_xy([
            point for record in main["records"] for point in record.verts
        ])
        wall_top = max(
            point[2] for record in main["records"] for point in record.verts
        )
        if len(hull) < 3 or poly_area(hull) < 1.0 or wall_top <= 0:
            return None
        return hull, wall_top

    ordered = sorted(storeys, key=lambda storey: storey.elev)
    wall_storeys = [
        storey for storey in ordered
        if any(record.category == "Muros" and record.storey == storey.name for record in recs)
    ]
    generated_interfloor = []
    generated_ground_floor = []

    def append_slab(storey: Storey, next_storey: Storey | None, name: str,
                    category: str, system_type: str, material_status: str,
                    roof: bool, ground_floor: bool = False) -> bool:
        footprint = main_wall_footprint(storey.name)
        if footprint is None:
            return False
        hull, wall_top = footprint
        categories_to_check = {"Cubiertas", "Losas"} if roof else {"Losas"}
        if any(
            record.category in categories_to_check
            and record.storey == storey.name
            and (
                abs(min(point[2] for point in record.verts) - storey.elev) <= 0.3
                if ground_floor else
                max(point[2] for point in record.verts) >= wall_top - 0.3
            )
            for record in recs
        ):
            return False

        bottom_z = storey.elev if ground_floor else wall_top
        verts, tris = _flat_slab_mesh(hull, bottom_z, thickness)
        if not tris:
            return False

        category_rule = next(rule for rule in DEFAULT_RULES if rule.category == category)
        construction_pset = {
            "SystemType": system_type,
            "IfcPredefinedType": "ROOF" if roof else "FLOOR",
            "MaterialStatus": material_status,
            "MaterialSpecification": "PENDING_PROJECT_SPECIFICATION",
            "Thickness_m": thickness,
            "FootprintArea_m2": round(poly_area(hull), 3),
            "GeometryStatus": "PROVISIONAL_CONVEX_HULL",
            "FootprintMethod": "MAIN_WALL_COMPONENT_CONVEX_HULL",
            "SourceStorey": storey.name,
            "SupportElevationStatus": (
                "ASSUMED_AT_STOREY_ELEVATION"
                if ground_floor else "ASSUMED_AT_TOP_OF_MAIN_WALL_COMPONENT"
            ),
            "UnmodeledSupportZone_m": 0.0,
            "CostStatus": "PENDING_BUDGET_AND_MARKET_REFERENCE",
            "RequestedCostSources": "APPROVED_BUDGET_AND_DATED_MARKET_REFERENCE",
            "ConstructionUse": "VISUALIZATION_ONLY_NOT_FOR_CONSTRUCTION_OR_COSTING",
        }
        source_pset = {
            "Origin": "GENERATED",
            "CapaDXF": (
                "INFERRED_AZOTEA_SLAB" if roof else
                "INFERRED_GROUND_FLOOR_SLAB" if ground_floor else
                "INFERRED_INTERFLOOR_SLAB"
            ),
            "CapaDXFOriginal": "",
            "Handle": "",
            "DXFEntity": "GENERATED",
            "Regla": "Convex hull of main storey wall component",
            "GeometryStatus": "GENERATED_FROM_MAIN_WALL_COMPONENT",
            "DimensionStatus": "ASSUMED_DEFAULT_THICKNESS_REQUIRES_REVIEW",
            "BudgetEligibility": "NOT_APPROVED",
            "RequiresProfessionalReview": True,
            "UnitOverride": "inferred",
            "UnitScaleToMeters": 1.0,
            "Conversor": APP_NAME + " " + APP_VERSION,
            "Revision": "DRAFT",
        }
        psets = {
            "BIMPro_Source": source_pset,
            "BIMPro_Construction": construction_pset,
        }
        if roof:
            psets["BIMPro_Roof"] = {
                "RoofType": "ACCESSIBLE_FLAT_SLAB",
                "GeometryStatus": "SUPUESTO",
                "FootprintMethod": "MAIN_WALL_COMPONENT_CONVEX_HULL",
                "PitchStatus": "FLAT",
                "Thickness_m": thickness,
                "MaterialSpecification": "WATERPROOFING_SYSTEM_AND_STRUCTURAL_DETAILS_PENDING",
                "StructureStatus": "NOT_DESIGNED",
                "DrainageStatus": "NOT_DESIGNED",
                "DesignChecksPending": (
                    "Structural loads and reinforcement; waterproofing system; drainage "
                    "and slopes; access safety; local permit review; professional approval"
                ),
                "ConstructionUse": "VISUALIZATION_ONLY_NOT_FOR_CONSTRUCTION_OR_COSTING",
            }
        elif ground_floor:
            psets["BIMPro_GroundFloor"] = {
                "SystemType": "GROUND_FLOOR_SLAB_ON_GRADE",
                "GeometryStatus": "PROVISIONAL_CONVEX_HULL",
                "Thickness_m": thickness,
                "SupportStatus": "GROUND_BEARING_ASSUMED_NOT_VERIFIED",
                "SubbaseAndVaporBarrier": "NOT_MODELED",
                "ReinforcementStatus": "NOT_DESIGNED",
                "ConstructionUse": "VISUALIZATION_ONLY_NOT_FOR_CONSTRUCTION_OR_COSTING",
            }

        recs.append(MeshRec(
            name=name,
            category=category,
            ifc_class="IfcSlab",
            storey=storey.name,
            elev=storey.elev,
            color=category_rule.color,
            verts=verts,
            tris=tris,
            psets=psets,
            handle="",
            is_space=False,
            center=(
                sum(point[0] for point in hull) / len(hull),
                sum(point[1] for point in hull) / len(hull),
                bottom_z + thickness / 2,
            ),
        ))
        if not roof:
            generated_item = {
                "storey": storey.name,
                "next_storey": next_storey.name if next_storey else None,
                "footprint_area_m2": round(poly_area(hull), 3),
                "thickness_m": thickness,
                "status": "VISUALIZATION_ONLY_NOT_VERIFIED_FOR_CONSTRUCTION_OR_COSTING",
            }
            if ground_floor:
                generated_ground_floor.append(generated_item)
            else:
                generated_interfloor.append(generated_item)
        return True

    if wall_storeys:
        ground_storey = wall_storeys[0]
        append_slab(
            ground_storey,
            None,
            "Firme PB (provisional)",
            "Losas",
            "GROUND_FLOOR_SLAB_ON_GRADE",
            "CONCRETE_GRADE_AND_SUBBASE_PENDING",
            False,
            ground_floor=True,
        )

    for lower, upper in zip(wall_storeys, wall_storeys[1:]):
        append_slab(
            lower,
            upper,
            f"Losa estructural entre {lower.name} y {upper.name} (provisional)",
            "Losas",
            "STRUCTURAL_CONCRETE_INTERFLOOR_SLAB",
            "CONCRETE_GRADE_AND_REINFORCEMENT_PENDING",
            False,
        )
    roof_generated = False
    if (
        wall_storeys
        and generate_roof
        and not any(record.category == "Cubiertas" for record in recs)
    ):
        top_storey = wall_storeys[-1]
        upper_bound = next(
            (storey for storey in ordered if storey.elev > top_storey.elev + 0.01),
            None,
        )
        roof_generated = append_slab(
            top_storey,
            upper_bound,
            "Losa de azotea transitable e impermeabilizada (provisional)",
            "Cubiertas",
            "ACCESSIBLE_WATERPROOFED_ROOF_SLAB",
            "WATERPROOFING_SYSTEM_PENDING",
            True,
        )

    if stats is not None:
        roof_record = next(
            (
                record for record in recs
                if record.psets.get("BIMPro_Construction", {}).get("SystemType")
                == "ACCESSIBLE_WATERPROOFED_ROOF_SLAB"
            ),
            None,
        )
        stats["inferred_interfloor_slabs"] = {
            "generated": len(generated_interfloor),
            "items": generated_interfloor,
            "thickness_m": thickness,
        }
        stats["inferred_ground_floor_slab"] = {
            "generated": len(generated_ground_floor),
            "items": generated_ground_floor,
            "thickness_m": thickness,
        }
        stats["inferred_roof"] = {
            "generated": roof_generated,
            "profile": "ACCESSIBLE_FLAT_SLAB",
            "storey": wall_storeys[-1].name if wall_storeys and roof_generated else None,
            "footprint_method": "MAIN_WALL_COMPONENT_CONVEX_HULL",
            "footprint_area_m2": (
                roof_record.psets["BIMPro_Construction"]["FootprintArea_m2"]
                if roof_record else None
            ),
            "thickness_m": thickness,
            "material_status": "SPECIFICATION_PENDING",
            "cost_status": "PENDING_BUDGET_AND_MARKET_REFERENCE",
            "status": "VISUALIZATION_ONLY_NOT_VERIFIED_FOR_CONSTRUCTION_OR_COSTING",
        }
    return recs


def _wall_layer_segments(doc) -> tuple[list[dict], list]:
    segments = []
    entities = []
    for entity in doc.modelspace():
        layer = str(getattr(entity.dxf, "layer", ""))
        if not re.search(
            r"\b(?:MUROS?|PARED(?:ES)?|WALLS?)\b",
            _normalized_semantics(layer),
        ):
            continue
        kind = entity.dxftype()
        points = []
        if kind == "LINE":
            if (
                abs(float(entity.dxf.start.z) - float(entity.dxf.end.z)) > 1e-6
                or abs(float(entity.dxf.start.z)) > 1e-6
            ):
                continue
            points = [
                (float(entity.dxf.start.x), float(entity.dxf.start.y)),
                (float(entity.dxf.end.x), float(entity.dxf.end.y)),
            ]
        elif kind == "LWPOLYLINE":
            if abs(float(getattr(entity.dxf, "elevation", 0.0))) > 1e-6:
                continue
            points = [
                (float(point[0]), float(point[1]))
                for point in entity.get_points("xy")
            ]
            if entity.closed and len(points) > 2:
                points.append(points[0])
        else:
            continue
        if not points or len(points) != 2:
            continue
        entities.append(entity)
        handle = str(getattr(entity.dxf, "handle", ""))
        for start, end in zip(points, points[1:]):
            length = math.dist(start, end)
            if length > 1e-6:
                segments.append({
                    "entity": entity,
                    "handle": handle,
                    "layer": layer,
                    "start": start,
                    "end": end,
                    "length": length,
                })
    return segments, entities


def _pxx_wall_layer_segments(doc) -> tuple[list[dict], list]:
    segments = []
    entities = []
    origins = _pxx_sheet_origins(doc)
    for entity in doc.modelspace():
        layer = str(getattr(entity.dxf, "layer", ""))
        if layer not in PXX_WALL_LAYERS or entity.dxftype() != "LWPOLYLINE":
            continue
        with entity.points() as point_iterator:
            points = [
                (
                    float(point[0]) - origins.get(layer, (0.0, 0.0))[0],
                    float(point[1]) - origins.get(layer, (0.0, 0.0))[1],
                )
                for point in point_iterator
            ]
        if len(points) != 2:
            continue
        entities.append(entity)
        start, end = points
        length = math.dist(start, end)
        if length > 1e-6:
            segments.append({
                "entity": entity,
                "handle": str(getattr(entity.dxf, "handle", "")),
                "layer": layer,
                "start": start,
                "end": end,
                "length": length,
            })
    return segments, entities


def _closed_wall_network_segment_indices(segments: list[dict], scale: float) -> set[int]:
    tolerance = max(1e-5, 0.02 / max(scale, 1e-12))
    selected = set()

    def key(point):
        return (round(point[0] / tolerance), round(point[1] / tolerance))

    for layer in {segment["layer"] for segment in segments}:
        layer_segments = [
            (index, segment)
            for index, segment in enumerate(segments)
            if segment["layer"] == layer
        ]
        adjacency = {}
        coordinates = {}
        for index, segment in layer_segments:
            for point in (segment["start"], segment["end"]):
                node = key(point)
                adjacency.setdefault(node, []).append(index)
                coordinates.setdefault(node, point)

        unseen_nodes = set(adjacency)
        cycle_edges = set()
        while unseen_nodes:
            root = unseen_nodes.pop()
            component_nodes = {root}
            stack = [root]
            while stack:
                node = stack.pop()
                for edge_index in adjacency[node]:
                    edge = segments[edge_index]
                    other = key(edge["end"] if key(edge["start"]) == node else edge["start"])
                    if other not in component_nodes:
                        component_nodes.add(other)
                        unseen_nodes.discard(other)
                        stack.append(other)

            parent = {root: None}
            parent_edge = {root: None}
            queue = [root]
            non_tree_edges = set()
            for node in queue:
                for edge_index in adjacency[node]:
                    edge = segments[edge_index]
                    start_node, end_node = key(edge["start"]), key(edge["end"])
                    other = end_node if node == start_node else start_node
                    if other not in parent:
                        parent[other] = node
                        parent_edge[other] = edge_index
                        queue.append(other)
                    elif (
                        parent_edge[node] != edge_index
                        and parent_edge[other] != edge_index
                    ):
                        non_tree_edges.add(edge_index)

            for edge_index in non_tree_edges:
                edge = segments[edge_index]
                start_node, end_node = key(edge["start"]), key(edge["end"])
                start_ancestors = {}
                node = start_node
                while node is not None:
                    start_ancestors[node] = True
                    node = parent[node]
                end_path = []
                node = end_node
                while node not in start_ancestors:
                    end_path.append(node)
                    node = parent[node]
                common = node
                start_path = []
                node = start_node
                while node != common:
                    start_path.append(node)
                    node = parent[node]
                start_path.append(common)
                polygon_nodes = (
                    start_path
                    + list(reversed(end_path))
                    + [start_node]
                )
                polygon = [coordinates[node] for node in polygon_nodes]
                area = abs(sum(
                    polygon[index][0] * polygon[index + 1][1]
                    - polygon[index + 1][0] * polygon[index][1]
                    for index in range(len(polygon) - 1)
                )) / 2.0
                if area * scale**2 < 1.0:
                    continue

                cycle_edges.add(edge_index)
                node = start_node
                while node != common:
                    cycle_edges.add(parent_edge[node])
                    node = parent[node]
                node = end_node
                while node != common:
                    cycle_edges.add(parent_edge[node])
                    node = parent[node]

        if not cycle_edges:
            continue
        boundary = [segments[index] for index in cycle_edges]

        def distance_to_segment(point, segment):
            start, end = segment["start"], segment["end"]
            dx, dy = end[0] - start[0], end[1] - start[1]
            length_squared = dx * dx + dy * dy
            projection = max(
                0.0,
                min(
                    1.0,
                    ((point[0] - start[0]) * dx + (point[1] - start[1]) * dy)
                    / length_squared,
                ),
            )
            return math.hypot(
                point[0] - start[0] - projection * dx,
                point[1] - start[1] - projection * dy,
            )

        for index, segment in layer_segments:
            if index in cycle_edges or all(
                min(distance_to_segment(segment[endpoint], edge) for edge in boundary)
                <= tolerance
                for endpoint in ("start", "end")
            ):
                selected.add(index)
    return selected


def _paired_wall_axes(
    doc,
    scale: float,
    segment_source=None,
) -> tuple[list[dict], list, set[str]]:
    segments, entities = (
        segment_source(doc)
        if segment_source is not None
        else _wall_layer_segments(doc)
    )
    candidates = []
    for index, first in enumerate(segments):
        ax, ay = first["start"]
        dx = first["end"][0] - ax
        dy = first["end"][1] - ay
        ux, uy = dx / first["length"], dy / first["length"]
        nx, ny = -uy, ux
        for second in segments[index + 1:]:
            if first["entity"] is second["entity"] or first["layer"] != second["layer"]:
                continue
            vx = (second["end"][0] - second["start"][0]) / second["length"]
            vy = (second["end"][1] - second["start"][1]) / second["length"]
            if abs(ux * vy - uy * vx) > math.sin(math.radians(1.0)):
                continue
            projections = [
                (point[0] - ax) * ux + (point[1] - ay) * uy
                for point in (second["start"], second["end"])
            ]
            overlap_start = max(0.0, min(projections))
            overlap_end = min(first["length"], max(projections))
            overlap = overlap_end - overlap_start
            if overlap < 0.5 * min(first["length"], second["length"]):
                continue
            separation = abs(
                (second["start"][0] - ax) * nx
                + (second["start"][1] - ay) * ny
            )
            thickness = separation * scale
            if not 0.08 <= thickness <= 0.45:
                continue
            offset_a = ax * nx + ay * ny
            offset_b = second["start"][0] * nx + second["start"][1] * ny
            middle_offset = (offset_a + offset_b) / 2.0
            start = (
                ax + ux * overlap_start + nx * (middle_offset - offset_a),
                ay + uy * overlap_start + ny * (middle_offset - offset_a),
            )
            end = (
                ax + ux * overlap_end + nx * (middle_offset - offset_a),
                ay + uy * overlap_end + ny * (middle_offset - offset_a),
            )
            candidates.append({
                "first": first,
                "second": second,
                "start": start,
                "end": end,
                "thickness": thickness,
                "layer": first["layer"],
                "overlap_ratio": overlap / min(first["length"], second["length"]),
            })

    candidates.sort(
        key=lambda item: (
            -item["overlap_ratio"],
            item["thickness"],
            item["first"]["handle"],
            item["second"]["handle"],
        ),
    )
    used_segments = set()
    axes = []
    for candidate in candidates:
        first_id = id(candidate["first"])
        second_id = id(candidate["second"])
        if first_id in used_segments or second_id in used_segments:
            continue
        used_segments.update((first_id, second_id))
        axes.append({
            "start": candidate["start"],
            "end": candidate["end"],
            "thickness": candidate["thickness"],
            "layer": candidate["layer"],
            "handles": [
                candidate["first"]["handle"],
                candidate["second"]["handle"],
            ],
        })

    changed = True
    while changed:
        changed = False
        for first_index, first in enumerate(axes):
            first_dx = first["end"][0] - first["start"][0]
            first_dy = first["end"][1] - first["start"][1]
            first_length = math.hypot(first_dx, first_dy)
            ux, uy = first_dx / first_length, first_dy / first_length
            nx, ny = -uy, ux
            for second_index in range(first_index + 1, len(axes)):
                second = axes[second_index]
                if first["layer"] != second["layer"] or abs(
                    first["thickness"] - second["thickness"]
                ) > 0.02:
                    continue
                second_dx = second["end"][0] - second["start"][0]
                second_dy = second["end"][1] - second["start"][1]
                second_length = math.hypot(second_dx, second_dy)
                vx, vy = second_dx / second_length, second_dy / second_length
                if abs(ux * vy - uy * vx) > math.sin(math.radians(1.0)):
                    continue
                if abs(
                    (second["start"][0] - first["start"][0]) * nx
                    + (second["start"][1] - first["start"][1]) * ny
                ) > 0.05:
                    continue
                first_range = sorted((
                    first["start"][0] * ux + first["start"][1] * uy,
                    first["end"][0] * ux + first["end"][1] * uy,
                ))
                second_range = sorted((
                    second["start"][0] * ux + second["start"][1] * uy,
                    second["end"][0] * ux + second["end"][1] * uy,
                ))
                if max(first_range[0], second_range[0]) > min(first_range[1], second_range[1]) + 0.05:
                    continue
                low = min(first_range[0], second_range[0])
                high = max(first_range[1], second_range[1])
                center_offset = sum(
                    point[0] * nx + point[1] * ny
                    for point in (first["start"], first["end"])
                ) / 2.0
                first["start"] = (ux * low + nx * center_offset, uy * low + ny * center_offset)
                first["end"] = (ux * high + nx * center_offset, uy * high + ny * center_offset)
                first["thickness"] = (first["thickness"] + second["thickness"]) / 2.0
                first["handles"] = sorted(set(first["handles"] + second["handles"]))
                axes.pop(second_index)
                changed = True
                break
            if changed:
                break

    entity_handles = {
        str(getattr(entity.dxf, "handle", "")) for entity in entities
    }
    matched_handles = {
        handle for axis in axes for handle in axis["handles"]
    }
    unpaired_entities = [
        entity for entity in entities
        if str(getattr(entity.dxf, "handle", "")) not in matched_handles
    ]
    return axes, unpaired_entities, entity_handles


def _paired_wall_records(
    doc,
    storeys: list[Storey],
    scale: float,
    unit_override: str,
    floor_markers: list,
    reference_marker,
    stats: dict | None,
    segment_source=None,
    storey_by_layer: dict[str, str] | None = None,
) -> tuple[list[MeshRec], set[str]]:
    axes, unpaired, all_handles = _paired_wall_axes(doc, scale, segment_source)
    records = []
    invalid_wall_heights = []
    for index, axis in enumerate(axes, 1):
        assumed = bool(axis.get("assumed"))
        midpoint = (
            (axis["start"][0] + axis["end"][0]) * scale / 2.0,
            (axis["start"][1] + axis["end"][1]) * scale / 2.0,
        )
        target_name = (
            storey_by_layer.get(axis["layer"])
            if storey_by_layer
            else None
        )
        if target_name is None:
            layer_level = _layer_level_number(axis["layer"])
            target_name = (
                "Planta Baja" if layer_level == 1
                else "Planta Alta" if layer_level == 2
                else f"Planta {layer_level}" if layer_level else None
            )
        storey = next((item for item in storeys if item.name == target_name), None)
        offset_x = offset_y = 0.0
        if storey is None and floor_markers:
            marker = min(
                floor_markers,
                key=lambda item: math.hypot(item[0] - midpoint[0], item[1] - midpoint[1]),
            )
            storey = marker[2]
            offset_x = reference_marker[0] - marker[0]
            offset_y = reference_marker[1] - marker[1]
        if storey is None:
            storey = storeys[0]
        height = storey.top - storey.elev
        if not math.isfinite(height) or height <= 0.0:
            invalid_wall_heights.append({
                "handles": sorted(set(axis["handles"])),
                "layer": axis["layer"],
                "height_m": height,
            })
            continue
        height_assumed = getattr(storey, "top_source", "UNSPECIFIED") not in {
            "DXF_LEVEL_ELEVATION",
            "DXF_DECLARED",
        } or not 1.5 <= height <= 10.0
        start = (
            axis["start"][0] * scale + offset_x,
            axis["start"][1] * scale + offset_y,
            storey.elev,
        )
        end = (
            axis["end"][0] * scale + offset_x,
            axis["end"][1] * scale + offset_y,
            storey.elev,
        )
        verts, tris = ribbon(
            list(start), list(end), height, axis["thickness"],
        )
        handles = sorted(set(axis["handles"]))
        record_handle = (
            "WALL-ASSUMED-" if assumed else "WALL-PAIR-"
        ) + "-".join(handles)
        records.append(MeshRec(
            name=(
                f"Muro 2D inferido {index:02d}"
                if assumed else f"Muros eje emparejado {index:02d}"
            ),
            category="Muros",
            ifc_class="IfcWall",
            storey=storey.name,
            elev=storey.elev,
            color=(1.0, 1.0, 1.0, 0.0),
            verts=verts,
            tris=tris,
            psets={
                "BIMPro_Source": {
                    "Origin": "DXF",
                    "CapaDXF": axis["layer"],
                    "CapaDXFOriginal": axis["layer"],
                    "Handle": ",".join(handles),
                    "DXFEntity": (
                        "ASSUMED_2D_WALL_CENTERLINE"
                        if assumed else "PAIRED_2D_WALL_LINES"
                    ),
                    "Regla": (
                        "CLOSED_2D_WALL_NETWORK_DEFAULT_DIMENSIONS"
                        if assumed else "PARALLEL_WALL_LINES"
                    ),
                    "ClassificationStatus": (
                        "INFERRED_REQUIRES_REVIEW" if assumed else "PROPOSED"
                    ),
                    "ClassificationEvidence": (
                        (
                            "closed wall loop; default thickness "
                            f"{ASSUMED_2D_WALL_THICKNESS_M:.2f} m; "
                        )
                        if assumed else "parallel lines; "
                    ) + f"handles={','.join(handles)}",
                    "GeometryStatus": (
                        "ASSUMED_WALL_CENTERLINE_FROM_CLOSED_2D_PLAN"
                        if assumed else "WALL_CENTERLINE_FROM_2D"
                    ),
                    "DimensionStatus": (
                        "ASSUMED_DEFAULT_THICKNESS_AND_LEVEL_HEIGHT"
                        if assumed else
                        "MEASURED_WALL_THICKNESS_ASSUMED_LEVEL_HEIGHT"
                        if height_assumed else
                        "MEASURED_WALL_THICKNESS_AND_LEVEL_HEIGHT"
                    ),
                    "BudgetEligibility": "NOT_APPROVED",
                    "RequiresProfessionalReview": True,
                    "UnitScaleToMeters": scale,
                    "UnitOverride": unit_override,
                    "Conversor": APP_NAME + " " + APP_VERSION,
                },
                "BIMPro_Wall": {
                    "CenterlineLength_m": round(math.dist(start[:2], end[:2]), 3),
                    "Thickness_m": round(axis["thickness"], 3),
                    "ThicknessSource": (
                        "DEFAULT_ASSUMPTION" if assumed else "PARALLEL_DXF_LINES"
                    ),
                    "Height_m": round(height, 3),
                    "HeightSource": (
                        "LEVEL_HEIGHT_ASSUMPTION"
                        if height_assumed else storey.top_source
                    ),
                    "SourceLineHandles": ",".join(handles),
                    "RequiresProfessionalReview": True,
                },
            },
            handle=record_handle,
            center=(
                (start[0] + end[0]) / 2.0,
                (start[1] + end[1]) / 2.0,
                storey.elev + height / 2.0,
            ),
        ))

    unpaired_rows = []
    for entity in unpaired:
        layer = str(getattr(entity.dxf, "layer", ""))
        handle = str(getattr(entity.dxf, "handle", ""))
        unpaired_rows.append({"handle": handle, "layer": layer})
        _record_exclusion(
            stats, entity, layer, "UNPAIRED_2D_WALL_LINE",
            "PROPOSED", ("IfcWall",),
        )
    if stats is not None:
        stats["paired_2d_wall_count"] = sum(
            not axis.get("assumed") for axis in axes
        )
        stats["paired_2d_wall_thicknesses_m"] = [
            record.psets["BIMPro_Wall"]["Thickness_m"]
            for record in records
            if record.psets["BIMPro_Wall"]["ThicknessSource"] == "PARALLEL_DXF_LINES"
        ]
        stats["assumed_2d_wall_count"] = sum(
            axis.get("assumed", False) for axis in axes
        )
        stats["assumed_2d_wall_handles"] = []
        stats["invalid_wall_heights"] = invalid_wall_heights[:500]
        stats["invalid_wall_height_count"] = len(invalid_wall_heights)
        stats["invalid_wall_heights_truncated"] = len(invalid_wall_heights) > 500
        stats["unpaired_2d_wall_lines"] = unpaired_rows[:500]
        stats["unpaired_2d_wall_line_count"] = len(unpaired_rows)
        stats["unpaired_2d_wall_lines_truncated"] = len(unpaired_rows) > 500
    return records, all_handles


def extract_meshes(doc, rules=None, storeys=None, unit_override="header", stats=None,
                   roof_configuration="none", source_filename=None, source_sha256=None,
                   auto_completion: bool = False) -> list:
    rules = rules or DEFAULT_RULES
    supplied_storeys = storeys
    storeys = storeys_from_dxf(doc, storeys)
    if supplied_storeys is not None:
        supplied_storeys[:] = storeys
        storeys = supplied_storeys
    if roof_configuration not in ROOF_CONFIGURATIONS:
        raise ValueError("La configuración de cubiertas seleccionada no es válida.")
    scale = unit_scale_to_meters(doc, unit_override)
    source_z_storeys = _storeys_from_source_z_geometry(doc, rules, scale)
    if source_z_storeys:
        storeys[:] = source_z_storeys
    actual_z_levels = bool(source_z_storeys)
    source_z_evidence = _has_nonzero_source_z(doc)
    msp = doc.modelspace()
    floor_markers = _floor_markers(doc, scale, storeys)
    reference_marker = min(floor_markers, key=lambda marker: marker[2].elev) if floor_markers else None
    recs = []
    counters = {}
    block_counts = {}
    level_assignment_counts = Counter()
    pxx_layer_lines = {}
    pxx_layer_handles = {}
    pxx_layer_rules = {}

    def chain(outer, inner):
        return lambda x, y, z: outer(*inner(x, y, z))

    def process(e, xf, inherited_layer=None, block_name=None, forced_marker=None,
                rule_override=None, classification_override=None, geometry_override=None,
                source_geometry_bounds_override=None, source_entity_handles=None):
        t = e.dxftype()
        source_layer = getattr(e.dxf, "layer", "0")
        layer = inherited_layer if source_layer == "0" and inherited_layer not in (None, "0") else source_layer
        if t == "INSERT":
            start_index = len(recs)
            current_block = str(getattr(e.dxf, "name", "") or "")
            _, insert_classification, _ = _rule_for_element(layer, current_block, rules)
            if insert_classification == "AMBIGUOUS":
                _record_exclusion(
                    stats, e, layer, "MIXED_LAYER_CLASSIFICATION",
                    insert_classification, ("IfcDoor", "IfcWindow"),
                )
                return
            marker = forced_marker
            if floor_markers and marker is None:
                insert = e.dxf.insert
                insert_x, insert_y, _ = xf(insert.x, insert.y, insert.z)
                marker = min(
                    floor_markers,
                    key=lambda item: math.hypot(item[0] - insert_x, item[1] - insert_y),
                )
            try:
                for sub in e.virtual_entities():
                    process(sub, xf, layer, current_block, marker)
            except Exception as ex:
                log.debug("INSERT omitido: %s", ex)
            block_records = recs[start_index:]
            if _is_spiral_stair_name(current_block):
                generated = _make_spiral_stair_records(
                    block_records, current_block, str(e.dxf.handle), storeys, block_counts,
                )
                if generated is not None:
                    recs[start_index:] = generated
                return
            if block_records and len({(record.category, record.storey) for record in block_records}) == 1:
                category = block_records[0].category
                if category in {"Mobiliario", "Sanitarios", "Ventanas", "Puertas"}:
                    recs[start_index:] = [
                        _merge_insert_records(block_records, current_block, str(e.dxf.handle), block_counts)
                    ]
            return
        if rule_override is None:
            rule, classification_status, classification_evidence = _rule_for_element(
                layer, block_name, rules,
            )
        else:
            rule, classification_status, classification_evidence = (
                rule_override, classification_override[0], classification_override[1],
            )
        if PXX_LAYER_PATTERN.match(layer) and t == "HATCH":
            return
        if PXX_LAYER_PATTERN.match(layer) and t == "LWPOLYLINE":
            if layer.startswith(PXX_ARCHITECTURE_PREFIXES):
                return
            for loop, closed in planar_loops(e, 0.01 / max(scale, 1e-12)):
                points = [xf(*point) for point in loop]
                if closed and len(points) > 2:
                    points.append(points[0])
                pxx_layer_lines.setdefault(layer, []).extend(
                    (start, end) for start, end in zip(points, points[1:])
                )
            pxx_layer_handles.setdefault(layer, []).append(
                str(getattr(e.dxf, "handle", ""))
            )
            pxx_layer_rules[layer] = rule
            return
        layer_level_number = _layer_level_number(layer)
        source_z_bounds = source_geometry_bounds_override or _source_geometry_z_bounds(
            e, xf, 0.01 / max(scale, 1e-12),
        )
        furniture_match = _furniture_catalog_match(block_name) if block_name else None
        if block_name:
            rule = _named_spiral_stair_rule(block_name, rule, rules)
            rule = _named_furniture_rule(block_name, rule, rules)
        if rule.kind == "ignore":
            if classification_status == "AMBIGUOUS":
                _record_exclusion(
                    stats, e, layer, "MIXED_LAYER_CLASSIFICATION",
                    classification_status, ("IfcDoor", "IfcWindow"),
                )
            elif classification_status == "UNCLASSIFIED":
                _record_exclusion(
                    stats, e, layer, "NO_SEMANTIC_CLASSIFICATION",
                    classification_status,
                )
            return
        if (
            geometry_override is None
            and rule.ifc_class in {"IfcDoor", "IfcWindow"}
            and t in {"LINE", "ARC"}
            and _opening_class_from_name(block_name) != rule.ifc_class
        ):
            _record_exclusion(
                stats, e, layer, "UNRECOGNIZED_2D_DOOR_WINDOW_SYMBOL",
                "AMBIGUOUS", (rule.ifc_class,),
            )
            return
        verts, tris = (
            geometry_override
            if geometry_override is not None
            else geometry_of(e, rule, xf, 0.01 / max(scale, 1e-12))
        )
        if not tris:
            _record_exclusion(
                stats, e, layer, "NO_VALID_3D_GEOMETRY",
                classification_status, (rule.ifc_class,),
            )
            return
        inferred_window = None
        source_polyline_3d = t == "POLYLINE" and any(
            bool(getattr(e, flag, False))
            for flag in ("is_3d_polyline", "is_poly_face_mesh", "is_polygon_mesh")
        )
        if (
            rule.ifc_class == "IfcWindow"
            and geometry_override is None
            and t not in {"3DFACE", "MESH", "SOLID"}
            and not source_polyline_3d
        ):
            inferred_window = _inferred_window_panel(verts, tris)
            if inferred_window is not None:
                verts, tris, inferred_width = inferred_window
            else:
                inferred_width = None
        else:
            inferred_width = None
        zs = [v[2] for v in verts]
        layer_storey = None
        if layer_level_number is not None:
            target_name = (
                "Planta Baja" if layer_level_number == 1
                else "Planta Alta" if layer_level_number == 2
                else f"Planta {layer_level_number}"
            )
            layer_storey = next((item for item in storeys if item.name == target_name), None)
        source_z_storey = (
            _storey_for_source_elevation(source_z_bounds[0], storeys)
            if actual_z_levels and source_z_bounds
            and any(abs(value) > 1e-6 for value in source_z_bounds)
            else None
        )
        if layer_storey is not None:
            st = source_z_storey or layer_storey
        elif floor_markers:
            if source_z_storey is not None:
                st = source_z_storey
            else:
                center_x = sum(v[0] for v in verts) / len(verts)
                center_y = sum(v[1] for v in verts) / len(verts)
                marker = forced_marker or min(
                    floor_markers,
                    key=lambda item: math.hypot(item[0] - center_x, item[1] - center_y),
                )
                st = marker[2]
                offset_x = reference_marker[0] - marker[0]
                offset_y = reference_marker[1] - marker[1]
                verts = [(x + offset_x, y + offset_y, z) for x, y, z in verts]
        else:
            st = source_z_storey or storey_of(min(zs), storeys)

        if source_z_storey is not None and st is source_z_storey:
            level_assignment = "SOURCE_GEOMETRY_Z"
        elif (
            source_z_bounds
            and source_z_evidence
            and not actual_z_levels
            and any(abs(value) > 1e-6 for value in source_z_bounds)
        ):
            level_assignment = "SOURCE_Z_LEVEL_GROUPING_INSUFFICIENT_REQUIRES_REVIEW"
        elif source_z_bounds and actual_z_levels and all(
            abs(value) <= 1e-6 for value in source_z_bounds
        ):
            level_assignment = "ZERO_Z_LAYER_FALLBACK_REQUIRES_REVIEW"
        elif source_z_bounds and actual_z_levels:
            level_assignment = "SOURCE_Z_UNMATCHED_REQUIRES_REVIEW"
        elif layer_storey is not None:
            level_assignment = layer_storey.source
        elif floor_markers:
            level_assignment = "TEXT_LABEL_POSITION_OR_HEIGHT_ASSUMPTION"
        else:
            level_assignment = st.source
        level_assignment_counts[level_assignment] += 1
        key = (rule.category, layer)
        counters[key] = counters.get(key, 0) + 1
        handle = str(getattr(e.dxf, "handle", ""))
        if t == "POLYLINE" and getattr(e, "is_poly_face_mesh", False):
            geometry_status = "SOURCE_POLYFACE_MESH"
        elif t == "POLYLINE" and getattr(e, "is_polygon_mesh", False):
            geometry_status = "SOURCE_POLYMESH"
        elif t == "POLYLINE" and getattr(e, "is_3d_polyline", False):
            geometry_status = (
                "SOURCE_3D_POLYLINE_SURFACE"
                if getattr(e, "is_closed", getattr(e, "closed", False))
                else "INFERRED_3D_POLYLINE_SWEEP_REQUIRES_REVIEW"
            )
        elif t == "3DFACE":
            geometry_status = "SOURCE_3DFACE"
        elif t == "MESH":
            geometry_status = "SOURCE_MESH"
        elif t == "SOLID":
            geometry_status = "SOURCE_SOLID"
        else:
            geometry_status = "PROPOSED_2D_GEOMETRY_EXTRUSION"
        source_pset = {
            "Origin": "DXF",
            "CapaDXF": layer,
            "CapaDXFOriginal": source_layer,
            "Handle": handle,
            "DXFEntity": t,
            "Regla": rule.pattern,
            "ClassificationStatus": classification_status,
            "ClassificationEvidence": classification_evidence,
            "GeometryStatus": geometry_status,
            "DimensionStatus": "RULE_ASSUMPTION_REQUIRES_REVIEW",
            "BudgetEligibility": "NOT_APPROVED",
            "RequiresProfessionalReview": True,
            "UnitOverride": unit_override,
            "UnitScaleToMeters": scale,
            "Conversor": APP_NAME + " " + APP_VERSION,
            "LevelAssignment": level_assignment,
        }
        if source_entity_handles:
            source_pset["SourceEntityHandles"] = ",".join(source_entity_handles)
            source_pset["SourceEntityCount"] = len(source_entity_handles)
            source_pset["DXFEntity"] = "3DFACE_GROUP"
        if source_z_bounds is not None:
            source_pset["SourceZMin_m"] = round(source_z_bounds[0], 4)
            source_pset["SourceZMax_m"] = round(source_z_bounds[1], 4)
        if source_filename:
            source_pset["SourceFilename"] = source_filename
        if source_sha256:
            source_pset["SourceSHA256"] = source_sha256
        if block_name:
            source_pset["BloqueDXF"] = block_name
        if rule.ifc_class == "IfcSlab":
            slab_predefined_type = _slab_predefined_type(layer)
            if slab_predefined_type:
                source_pset["IfcPredefinedType"] = slab_predefined_type
        record_psets = {"BIMPro_Source": source_pset}
        if rule.ifc_class in {"IfcWindow", "IfcDoor"}:
            record_psets["BIMPro_Opening"] = {
                "OpeningType": "WINDOW" if rule.ifc_class == "IfcWindow" else "DOOR",
                "GeometryStatus": "SOURCE_DXF_OPENING_REQUIRES_REVIEW",
                "RequiresProfessionalReview": True,
            }
        if inferred_window is not None:
            source_pset["GeometryStatus"] = "INFERRED_WINDOW_PANEL_FROM_DXF_LAYER"
            source_pset["DimensionStatus"] = "ASSUMED_SILL_AND_HEIGHT_REQUIRES_REVIEW"
            record_psets["BIMPro_Window"] = {
                "Width_m": round(inferred_width, 3),
                "Height_m": INFERRED_WINDOW_HEIGHT_M,
                "SillHeight_m": INFERRED_WINDOW_SILL_M,
                "GeometryStatus": "INFERRED_FROM_DXF_LAYER",
                "RequiresProfessionalReview": True,
            }
        if rule.mep_discipline:
            record_psets["BIMPro_MEP"] = {
                "Discipline": rule.mep_discipline,
                "ElementKind": "SOURCE_COMPONENT",
                "GeometryStatus": "SOURCE_DXF_GEOMETRY_REQUIRES_REVIEW",
                "ControlReady": False,
                "RequiresProfessionalReview": True,
            }
        if furniture_match and rule.category == "Mobiliario":
            catalog_key, furniture_spec = furniture_match
            record_psets["BIMPro_Furniture"] = _catalog_furniture_properties(catalog_key, furniture_spec)
        recs.append(MeshRec(
            name="%s %02d" % (rule.category, counters[key]),
            category=rule.category,
            ifc_class=rule.ifc_class,
            storey=st.name,
            elev=st.elev,
            color=(
                tuple(furniture_match[1]["color_rgb"]) + (0.0,)
                if furniture_match and rule.category == "Mobiliario"
                else rule.color
            ),
            verts=verts,
            tris=tris,
            handle=handle,
            is_space=(rule.kind == "space"),
            center=(sum(v[0] for v in verts)/len(verts),
                    sum(v[1] for v in verts)/len(verts),
                    (min(zs) + max(zs)) / 2),
            psets=record_psets,
        ))

    if stats is not None:
        stats.setdefault("excluded_entities", [])
        stats.setdefault("excluded_entity_count", 0)
        stats.setdefault("excluded_entity_reason_counts", {})
    pxx_wall_records, pxx_wall_handles = _paired_wall_records(
        doc,
        storeys,
        scale,
        unit_override,
        floor_markers,
        reference_marker,
        stats,
        segment_source=_pxx_wall_layer_segments,
        storey_by_layer=PXX_STOREY_BY_LAYER,
    )
    recs.extend(pxx_wall_records)
    pxx_roof_slab = _make_pxx_roof_slab(
        doc,
        storeys,
        scale,
        source_filename,
        source_sha256,
        stats,
    )
    if pxx_roof_slab is not None:
        recs.append(pxx_roof_slab)
    paired_wall_records, wall_line_handles = _paired_wall_records(
        doc, storeys, scale, unit_override, floor_markers, reference_marker, stats,
    )
    recs.extend(paired_wall_records)
    wall_line_handles.update(pxx_wall_handles)
    window_symbols = _window_symbols(msp, scale, rules)
    window_source_handles = {
        str(getattr(entity.dxf, "handle", ""))
        for symbol in window_symbols
        for entity in symbol["entities"]
    }
    window_rule = _rule_for_ifc_class("IfcWindow", rules)
    for symbol in window_symbols:
        source_entities = symbol["entities"]
        _, window_status, window_evidence = _rule_for_element(
            symbol["layer"],
            None,
            rules,
            (
                "IfcWindow",
                f"{'MIXED_LAYER_WINDOW_SYMBOL:' if symbol['is_mixed_layer'] else 'SEPARATE_LAYER_WINDOW_SYMBOL:'}"
                f"entities={len(source_entities)};"
                f"width_m={symbol['width_m']:.3f};depth_m={symbol['depth_m']:.3f}",
            ),
        )
        first_record_index = len(recs)
        process(
            source_entities[0],
            lambda x, y, z: (x * scale, y * scale, z * scale),
            rule_override=window_rule,
            classification_override=(
                window_status,
                window_evidence,
            ),
            geometry_override=_window_symbol_panel(symbol["bounds"]),
        )
        if len(recs) > first_record_index:
            record = recs[-1]
            record.psets["BIMPro_Source"]["GeometryStatus"] = (
                "INFERRED_GLAZING_PANEL_FROM_2D_SYMBOL"
            )
            record.psets["BIMPro_Source"]["DimensionStatus"] = (
                "ASSUMED_SILL_AND_HEIGHT_REQUIRES_REVIEW"
            )
            record.psets["BIMPro_Window"] = {
                "Width_m": round(symbol["width_m"], 3),
                "Height_m": INFERRED_WINDOW_HEIGHT_M,
                "SillHeight_m": INFERRED_WINDOW_SILL_M,
                "PanelThickness_m": INFERRED_WINDOW_PANEL_THICKNESS_M,
                "SourceEntityHandles": ",".join(
                    str(getattr(entity.dxf, "handle", "")) for entity in source_entities
                ),
                "GeometryStatus": "INFERRED_FROM_2D_SYMBOL",
                "RequiresProfessionalReview": True,
            }

    door_symbols, door_entities_by_layer = _door_symbol_groups(msp, scale, rules)
    door_symbol_layers = {symbol["layer"] for symbol in door_symbols}
    door_source_handles = {
        str(getattr(entity.dxf, "handle", ""))
        for layer in door_symbol_layers
        for row in door_entities_by_layer[layer]
        for entity in (row["entity"],)
    }
    recognized_door_handles = {
        str(getattr(entity.dxf, "handle", ""))
        for symbol in door_symbols
        for entity in symbol["entities"]
    }
    for layer in door_symbol_layers:
        for row in door_entities_by_layer[layer]:
            entity = row["entity"]
            handle = str(getattr(entity.dxf, "handle", ""))
            if handle not in recognized_door_handles:
                _record_exclusion(
                    stats,
                    entity,
                    layer,
                    "UNRECOGNIZED_2D_DOOR_SYMBOL_FRAGMENT",
                    "AMBIGUOUS",
                    ("IfcDoor",),
                )

    door_rule = _rule_for_ifc_class("IfcDoor", rules)
    for symbol in door_symbols:
        source_entities = symbol["entities"]
        _, door_status, door_evidence = _rule_for_element(
            symbol["layer"],
            None,
            rules,
            (
                "IfcDoor",
                f"{'HINGED_DOOR_SYMBOL' if symbol['has_arc'] else 'SLIDING_OR_UNCLASSIFIED_DOOR_SYMBOL'}"
                f":entities={len(source_entities)};"
                f"width_m={symbol['width_m']:.3f}",
            ),
        )
        first_record_index = len(recs)
        process(
            source_entities[0],
            lambda x, y, z: (x * scale, y * scale, z * scale),
            rule_override=door_rule,
            classification_override=(door_status, door_evidence),
            geometry_override=_door_symbol_panel(symbol["centers"]),
        )
        if len(recs) > first_record_index:
            record = recs[-1]
            record.psets["BIMPro_Source"]["GeometryStatus"] = (
                "INFERRED_DOOR_PANEL_FROM_2D_SYMBOL"
            )
            record.psets["BIMPro_Source"]["DimensionStatus"] = (
                "ASSUMED_DOOR_HEIGHT_REQUIRES_REVIEW"
            )
            record.psets["BIMPro_Opening"].update({
                "Width_m": round(symbol["width_m"], 3),
                "Height_m": INFERRED_DOOR_HEIGHT_M,
                "PanelThickness_m": INFERRED_DOOR_PANEL_THICKNESS_M,
                "SourceEntityHandles": ",".join(
                    str(getattr(entity.dxf, "handle", "")) for entity in source_entities
                ),
                "GeometryStatus": "INFERRED_FROM_2D_SYMBOL",
                "RequiresProfessionalReview": True,
            })

    grouped_face_handles = set()
    face_entities_by_layer = {}
    for entity in msp:
        if entity.dxftype() != "3DFACE":
            continue
        layer = str(getattr(entity.dxf, "layer", "0"))
        rule, classification_status, _ = _rule_for_element(layer, None, rules)
        if not rule.ifc_class or rule.kind == "ignore" or classification_status in {
            "AMBIGUOUS", "UNCLASSIFIED",
        }:
            continue
        face_entities_by_layer.setdefault((layer, rule.ifc_class), []).append(entity)

    transform = lambda x, y, z: (x * scale, y * scale, z * scale)
    for (layer, _), entities in face_entities_by_layer.items():
        rule = match_rule(layer, rules)
        for group in _connected_3dface_groups(entities, scale):
            if len(group) < 2:
                continue
            vertices = []
            triangles = []
            for entity in group:
                face_vertices, face_triangles = geometry_of(entity, rule, transform)
                offset = len(vertices)
                vertices.extend(face_vertices)
                triangles.extend(
                    (first + offset, second + offset, third + offset)
                    for first, second, third in face_triangles
                )
            if not triangles:
                continue
            bounds = [
                _source_geometry_z_bounds(entity, transform)
                for entity in group
            ]
            valid_bounds = [item for item in bounds if item is not None]
            source_z_bounds = (
                min(item[0] for item in valid_bounds),
                max(item[1] for item in valid_bounds),
            ) if valid_bounds else None
            first_record_index = len(recs)
            source_handles = [
                str(getattr(entity.dxf, "handle", "")) for entity in group
            ]
            process(
                group[0],
                transform,
                geometry_override=(vertices, triangles),
                source_geometry_bounds_override=source_z_bounds,
                source_entity_handles=source_handles,
            )
            if len(recs) > first_record_index:
                grouped_face_handles.update(source_handles)

    for ent in msp:
        handle = str(getattr(ent.dxf, "handle", ""))
        if handle in grouped_face_handles | window_source_handles | door_source_handles | wall_line_handles:
            continue
        process(ent, lambda x, y, z: (x * scale, y * scale, z * scale))
    recs.extend(_make_pxx_proxy_records(
        pxx_layer_lines,
        pxx_layer_handles,
        pxx_layer_rules,
        storeys,
        scale,
        source_filename,
        source_sha256,
        stats,
    ))
    if floor_markers:
        recs = _exclude_unlabelled_layout_clusters(
            recs, floor_markers, reference_marker, stats,
        )
        recs = _exclude_geometry_outside_wall_envelope(recs, stats)
        recs = _exclude_unclassified_geometry(recs, stats)
        detached_count = _count_detached_ancillary(recs)
        if stats is not None:
            stats["detached_ancillary_count"] = detached_count
        if detached_count:
            log.warning(
                "Se conservaron %d elementos de mobiliario/ventanas fuera de la envolvente de muros",
                detached_count,
            )
    wall_storeys = {
        record.storey for record in recs
        if record.category == "Muros" and record.storey
    }
    if roof_configuration in {
        "residential-slabs-015",
        "residential-slabs-015-pitched",
    }:
        if wall_storeys:
            if roof_configuration == "residential-slabs-015":
                recs = _add_provisional_residential_slabs(recs, storeys, stats)
            else:
                recs = _add_provisional_residential_slabs(
                    recs, storeys, stats, generate_roof=False,
                )
                recs = _add_provisional_pitched_roof(recs, storeys, stats)
        elif stats is not None:
            stats["inferred_interfloor_slabs"] = {
                "generated": 0,
                "items": [],
                "thickness_m": 0.15,
                "status": "NO_WALL_GEOMETRY",
                "wall_storeys": sorted(wall_storeys),
            }
    elif roof_configuration == "pitched":
        recs = _add_provisional_pitched_roof(recs, storeys, stats)
    if roof_configuration == "none":
        if stats is not None:
            stats["inferred_roof_beams"] = {
                "generated": 0,
                "items": [],
                "skipped_existing": 0,
                "status": "DISABLED_BY_ROOF_CONFIGURATION",
            }
    else:
        roof_profile = (
            "pitched"
            if roof_configuration in {"pitched", "residential-slabs-015-pitched"}
            else "flat"
        )
        recs = _add_provisional_roof_beams(
            recs, storeys, stats, roof_profile,
        )
    recs = _exclude_geometry_beyond_house_distance(recs, stats)
    if stats is not None:
        stats["wall_openings_detected_count"] = sum(
            record.ifc_class in {"IfcDoor", "IfcWindow"} for record in recs
        )
    recs = _exclude_unattached_windows(
        recs, stats, inferred_only=not bool(floor_markers),
    )
    recs = _segment_walls_for_openings(recs, stats)
    if auto_completion:
        recs = _auto_complete_residential(
            recs, doc, storeys, scale, stats, source_filename,
        )
    elif stats is not None:
        stats["auto_completion"] = {"status": "DISABLED_BY_DEFAULT"}
    recs = _add_interfloor_support_beams_for_storeys(recs, storeys, stats)
    if stats is not None:
        stats["level_assignment"] = {
            "actual_source_z_levels_used": actual_z_levels,
            "source_z_evidence_found": source_z_evidence,
            "assignment_counts": dict(level_assignment_counts),
            "source_z_storeys": [
                {"name": storey.name, "elevation_m": storey.elev}
                for storey in storeys
                if storey.source == "SOURCE_GEOMETRY_Z"
            ],
        }
        stats["preserved_generic_geometry_count"] = sum(
            record.category == "Geometría CAD preservada" for record in recs
        )
        inferred_windows = [
            record for record in recs
            if record.psets.get("BIMPro_Window", {}).get("GeometryStatus")
            == "INFERRED_FROM_2D_SYMBOL"
        ]
        stats["inferred_window_symbol_count"] = len(inferred_windows)
        stats["inferred_window_cut_count"] = sum(
            record.psets.get("BIMPro_Opening", {}).get("WallCutStatus")
            in {"SEGMENTED", "SOURCE_GEOMETRY_ALREADY_OPEN"}
            for record in inferred_windows
        )
        stats["inferred_window_source_entity_count"] = sum(
            len(record.psets["BIMPro_Window"].get("SourceEntityHandles", "").split(","))
            if record.psets["BIMPro_Window"].get("SourceEntityHandles")
            else 0
            for record in inferred_windows
        )
        inferred_doors = [
            record for record in recs
            if record.psets.get("BIMPro_Opening", {}).get("GeometryStatus")
            == "INFERRED_FROM_2D_SYMBOL"
        ]
        stats["inferred_door_symbol_count"] = len(inferred_doors)
        stats["inferred_door_source_entity_count"] = sum(
            len(record.psets["BIMPro_Opening"].get("SourceEntityHandles", "").split(","))
            if record.psets["BIMPro_Opening"].get("SourceEntityHandles")
            else 0
            for record in inferred_doors
        )
    for r in recs:
        _orient_closed_shells(r)
        r.psets["BIMPro_Source"]["GUID"] = mesh_guid(r)
    log.info("Extraídos %d elementos de %d entidades DXF", len(recs), len(list(msp)))
    return recs

# ══════════════════════════════════════════════════════════════════
# 4 · CONSTRUCTOR IFC4 — estructura espacial + Psets + Qto + Uniclass
# ══════════════════════════════════════════════════════════════════
UNICLASS = {
    "Muros":      ("Pr_20_93_52", "Muros de cerramiento"),
    "Ventanas":   ("Pr_60_60_13", "Ventanas exteriores"),
    "Puertas":    ("Pr_80_51_01", "Puertas de paso"),
    "Columnas":   ("Pr_20_93_95", "Columnas estructurales"),
    "Vigas":      ("Pr_20_93_56", "Vigas"),
    "Vigas de cimentación": ("Pr_20_93_56", "Vigas de cimentación"),
    "Escaleras":  ("Pr_35_31_03", "Escaleras"),
    "Cubiertas":  ("Pr_25_57",    "Cubiertas"),
    "Losas":      ("Pr_20_93_50", "Losas"),
    "Espacios":   ("Co_30_10",    "Espacios de uso"),
    "Mobiliario": ("Pr_60_36",    "Mobiliario"),
    "Sanitarios": ("Pr_60_52",    "Aparatos sanitarios"),
}

class IFCBuilder:
    def __init__(self, project: str, author: str = "BIM Pro", organization: str = "Estudio"):
        import ifcopenshell
        from ifcopenshell import guid as _g
        self._new = _g.new
        self.f = ifcopenshell.file(schema="IFC4")
        f = self.f
        # unidades SI
        units = (f.createIfcSIUnit(None, "LENGTHUNIT", None, "METRE"),
                 f.createIfcSIUnit(None, "AREAUNIT", None, "SQUARE_METRE"),
                 f.createIfcSIUnit(None, "VOLUMEUNIT", None, "CUBIC_METRE"),
                 f.createIfcSIUnit(None, "PLANEANGLEUNIT", None, "RADIAN"),
                 f.createIfcSIUnit(None, "TIMEUNIT", None, "SECOND"))
        ua = f.createIfcUnitAssignment(units)
        ctx = f.createIfcGeometricRepresentationContext(
            None, "Model", 3, 1e-5, self._axis2((0, 0, 0), (0, 0, 1), (1, 0, 0)), None)
        self.body_ctx = f.createIfcGeometricRepresentationSubContext(
            "Body", "Model", None, None, None, None, ctx, 1.0, "MODEL_VIEW", None)
        # propietario / aplicación
        person = f.createIfcPerson(author, None, None, None, None, None, None, None)
        org = f.createIfcOrganization(None, organization, None, None, None)
        pno = f.createIfcPersonAndOrganization(person, org, None)
        app = f.createIfcApplication(org, APP_VERSION, APP_NAME, APP_NAME)
        oh = f.createIfcOwnerHistory(
            pno, app, None, "NOCHANGE", None, None, None, int(time.time()))
        self.project = f.createIfcProject(self._new(), oh, project,
                                          "Generado con " + APP_NAME + " " + APP_VERSION,
                                          None, None, None, (ctx,), ua)
        # estructura espacial
        self.site = f.createIfcSite(self._new(), None, "Terreno",
                                    "Sitio del proyecto", None,
                                    self._place(None, (0, 0, 0)), None, None,
                                    "ELEMENT", None, None, None, None, None)
        self.building = f.createIfcBuilding(self._new(), None, project,
                                            "Edificio principal", None,
                                            self._place(self.site.ObjectPlacement, (0, 0, 0)),
                                            None, "Edificio", "ELEMENT",
                                            None, None, None)
        f.createIfcRelAggregates(self._new(), None, None, None,
                                 self.project, (self.site,))
        f.createIfcRelAggregates(self._new(), None, None, None,
                                 self.site, (self.building,))
        self.storeys = {}
        self.storey_places = {}
        self.storey_elems = {}
        self.storey_spaces = {}
        self.style_cache = {}
        self.material_cache = {}
        self.mep_system_entities = {}
        self.mep_system_definitions = {}

    def _axis2(self, loc, z, x):
        f = self.f
        return f.createIfcAxis2Placement3D(
            f.createIfcCartesianPoint(loc),
            f.createIfcDirection(z),
            f.createIfcDirection(x))

    def _place(self, parent, loc=(0, 0, 0)):
        f = self.f
        return f.createIfcLocalPlacement(
            parent,
            f.createIfcAxis2Placement3D(f.createIfcCartesianPoint(loc), None, None))

    def add_storey(self, st: Storey):
        f = self.f
        pl = self._place(self.building.ObjectPlacement, (0, 0, st.elev))
        se = f.createIfcBuildingStorey(self._new(), None, st.name, None, None,
                                       pl, None, st.name, "ELEMENT", st.elev)
        self.storeys[st.name] = se
        self.storey_places[st.name] = pl
        self.storey_elems[st.name] = []
        self.storey_spaces[st.name] = []
        return se

    def finalize_structure(self):
        self.f.createIfcRelAggregates(self._new(), None, None, None,
                                      self.building, tuple(self.storeys.values()))

    def add_conceptual_mep_systems(self):
        for definition in CONCEPTUAL_MEP_SYSTEMS:
            self.mep_system_definitions[definition["discipline"]] = definition
        return []

    def finalize_conceptual_mep_systems(self, components_by_discipline: dict):
        systems = []
        for discipline, definition in self.mep_system_definitions.items():
            component_entries = components_by_discipline.get(discipline, [])
            if not component_entries:
                continue
            system = self.f.createIfcDistributionSystem(
                GlobalId=self._new(),
                OwnerHistory=None,
                Name="Propuesta conceptual — " + definition["name"],
                Description="Alcance derivado de geometría fuente o autocompletado explícito; requiere revisión.",
                ObjectType="BIMPro_ConceptualSystem",
                LongName=definition["name"],
                PredefinedType=definition["predefined_type"],
            )
            self.mep_system_entities[discipline] = system
            self.f.createIfcRelServicesBuildings(
                GlobalId=self._new(),
                OwnerHistory=None,
                Name="Sistema derivado de entidades DXF",
                Description="No representa diseño aprobado ni sistema conectado.",
                RelatingSystem=system,
                RelatedBuildings=(self.building,),
            )
            components = [element for element, _ in component_entries]
            has_source_geometry = any(
                kind == "SOURCE_COMPONENT" for _, kind in component_entries
            )
            has_conceptual_geometry = any(
                kind != "SOURCE_COMPONENT" for _, kind in component_entries
            )
            source_only = has_source_geometry and not has_conceptual_geometry
            routes = [
                element for element, kind in component_entries if kind == "ROUTE"
            ]
            if components:
                if source_only:
                    system.Name = definition["name"]
                    system.Description = (
                        "Contiene componentes clasificados desde geometría DXF explícita; "
                        "requiere revisión profesional."
                    )
                    system.ObjectType = "BIMPro_ExplicitSourceSystem"
                self.f.createIfcRelAssignsToGroup(
                    GlobalId=self._new(),
                    OwnerHistory=None,
                    Name=(
                        "Componentes MEP de geometría fuente"
                        if source_only else "Componentes MEP conceptuales pendientes de revisión"
                    ),
                    Description=(
                        "Componentes extraídos de capas o bloques explícitos; "
                        "no habilitados para control."
                        if source_only else
                        "Geometría automática preliminar; no habilitada para control."
                    ),
                    RelatedObjects=tuple(components),
                    RelatingGroup=system,
                )
            component_count = len(components)
            routes_generated = bool(routes)
            status = (
                "SOURCE_GEOMETRY_REQUIRES_REVIEW"
                if source_only else "CONCEPTUAL_PENDING_REVIEW"
            )
            self.pset(system, "Pset_BIMPro_ConceptualSystem", {
                "Status": status,
                "Profile": (
                    "EXPLICIT_DXF_LAYER_OR_BLOCK" if source_only
                    else "RESIDENTIAL_GENERIC_TWO_STOREY" if components
                    else "RESIDENTIAL_COLOMBIA"
                ),
                "Discipline": discipline,
                "Proposal": definition["proposal"],
                "GeometryStatus": (
                    "CONCEPTUAL_ROUTES_AND_COMPONENT_PLACEHOLDERS"
                    if routes_generated else
                    "SOURCE_DXF_COMPONENT_GEOMETRY" if source_only
                    else "NO_ROUTE_GEOMETRY"
                ),
                "ComponentCount": component_count,
                "RouteCount": len(routes),
                "RoutesGenerated": routes_generated,
                "ControlReady": False,
                "RequiresProfessionalReview": True,
                "MissingInputs": definition["missing_inputs"],
            })
            systems.append({
                "discipline": definition["discipline"],
                "name": definition["name"],
                "express_id": int(system.id()),
                "global_id": system.GlobalId,
                "status": status,
                "component_count": component_count,
                "route_count": len(routes),
                "routes_generated": routes_generated,
                "control_ready": False,
                "proposal": definition["proposal"],
                "missing_inputs": definition["missing_inputs"],
            })
        return systems

    def _tessel(self, rec):
        """IfcTriangulatedFaceSet — geometría teselada moderna (IFC4)."""
        f = self.f
        idx, coords = {}, []
        z_values = [float(vertex[2]) for vertex in rec.verts]
        z_offset = (
            rec.elev
            if rec.verts and abs(rec.elev) > 1e-6 and min(z_values) >= rec.elev - 0.05
            else 0.0
        )

        def coordinate_key(vertex):
            return (
                round(vertex[0], 4),
                round(vertex[1], 4),
                round(vertex[2] - z_offset, 4),
            )

        for v in rec.verts:
            k = coordinate_key(v)
            if k not in idx:
                idx[k] = len(coords)
                coords.append(k)
        pl = f.createIfcCartesianPointList3D(tuple(coords))
        tfs = f.createIfcTriangulatedFaceSet(
            pl, None, None,
            tuple((idx[coordinate_key(rec.verts[a])] + 1,
                   idx[coordinate_key(rec.verts[b])] + 1,
                   idx[coordinate_key(rec.verts[c])] + 1)
                  for a, b, c in rec.tris))
        key = tuple(round(float(channel), 4) for channel in rec.color)
        assignment = self.style_cache.get(key)
        if assignment is None:
            surface_color = f.createIfcColourRgb(None, key[0], key[1], key[2])
            rendering = f.createIfcSurfaceStyleRendering(
                SurfaceColour=surface_color,
                Transparency=key[3],
                ReflectanceMethod="NOTDEFINED",
            )
            surface_style = f.createIfcSurfaceStyle(
                "BIMPro " + rec.category,
                "BOTH",
                (rendering,),
            )
            assignment = f.createIfcPresentationStyleAssignment((surface_style,))
            self.style_cache[key] = assignment
        f.createIfcStyledItem(tfs, (assignment,), rec.category)
        rep = f.createIfcShapeRepresentation(self.body_ctx, "Body", "Tessellation", (tfs,))
        return f.createIfcProductDefinitionShape(None, None, (rep,))

    def _curve(self, rec):
        f = self.f
        unique_points = {}
        segments = []
        for line in rec.lines:
            indices = []
            for point in line:
                key = tuple(round(value, 6) for value in point)
                if key not in unique_points:
                    unique_points[key] = len(unique_points) + 1
                indices.append(unique_points[key])
            segments.append(f.createIfcLineIndex(tuple(indices)))
        point_list = f.createIfcCartesianPointList3D(tuple(unique_points))
        polycurve = f.createIfcIndexedPolyCurve(
            point_list, tuple(segments), False,
        )
        rep = f.createIfcShapeRepresentation(
            self.body_ctx, "FootPrint", "Curve3D", (polycurve,),
        )
        return f.createIfcProductDefinitionShape(None, None, (rep,))

    EXTRA = {
        "IfcWall":                 dict(PredefinedType="NOTDEFINED"),
        "IfcWindow":               dict(PredefinedType="NOTDEFINED"),
        "IfcDoor":                 dict(PredefinedType="NOTDEFINED"),
        "IfcColumn":               dict(PredefinedType="NOTDEFINED"),
        "IfcBeam":                 dict(PredefinedType="NOTDEFINED"),
        "IfcFooting":              dict(PredefinedType="NOTDEFINED"),
        "IfcStair":                dict(PredefinedType="NOTDEFINED"),
        "IfcSlab":                 dict(PredefinedType="NOTDEFINED"),
        "IfcRoof":                 dict(PredefinedType="NOTDEFINED"),
        "IfcFurnishingElement":    {},
        "IfcLightFixture":         dict(PredefinedType="NOTDEFINED"),
        "IfcOutlet":               dict(PredefinedType="NOTDEFINED"),
        "IfcElectricDistributionBoard": dict(PredefinedType="NOTDEFINED"),
        "IfcPipeSegment":          dict(PredefinedType="NOTDEFINED"),
        "IfcDuctSegment":          dict(PredefinedType="NOTDEFINED"),
        "IfcAirTerminal":          dict(PredefinedType="NOTDEFINED"),
        "IfcFireSuppressionTerminal": dict(PredefinedType="NOTDEFINED"),
        "IfcSanitaryTerminal":     dict(PredefinedType="NOTDEFINED"),
        "IfcBuildingElementProxy": dict(PredefinedType="NOTDEFINED"),
    }

    def add_element(self, rec: MeshRec):
        f = self.f
        fn = getattr(f, "create" + rec.ifc_class)
        metadata = rec.psets.get("BIMPro_Furniture", rec.psets.get("BIMPro_Stair", {}))
        kw = dict(GlobalId=mesh_guid(rec),
                  OwnerHistory=None,
                  Name=rec.name,
                  Description="Convertido desde DXF, handle " + (rec.handle or "n/a"),
                  ObjectType=metadata.get("ObjectType"),
                  ObjectPlacement=self._place(self.storey_places[rec.storey], (0, 0, 0)),
                  Representation=self._curve(rec) if rec.lines else self._tessel(rec))
        if rec.ifc_class == "IfcSpace":
            kw.update(LongName=rec.name, CompositionType="ELEMENT",
                      PredefinedType="INTERNAL", ElevationWithFlooring=rec.elev)
        else:
            kw["Tag"] = rec.handle or None
            extra = dict(self.EXTRA.get(rec.ifc_class, {}))
            predefined_type = rec.psets.get("BIMPro_Stair", {}).get("IfcPredefinedType")
            if not predefined_type:
                predefined_type = rec.psets.get("BIMPro_Construction", {}).get("IfcPredefinedType")
            if not predefined_type:
                predefined_type = rec.psets.get("BIMPro_Source", {}).get("IfcPredefinedType")
            if predefined_type:
                extra["PredefinedType"] = predefined_type
            kw.update(extra)
        el = fn(**kw)
        furniture = rec.psets.get("BIMPro_Furniture")
        if furniture:
            material_name = furniture["Material"]
            material = self.material_cache.get(material_name)
            if material is None:
                material = f.createIfcMaterial(
                    material_name,
                    "Material declarado por catálogo; requiere verificación",
                    "BIMPro Catalog",
                )
                self.material_cache[material_name] = material
            f.createIfcRelAssociatesMaterial(
                self._new(), None, None, None, (el,), material,
            )
        self.storey_elems[rec.storey].append(el)
        if rec.is_space:
            self.storey_spaces[rec.storey].append(el)
        rec.psets.setdefault("Pset_" + rec.category.replace(" ", ""), {})
        return el

    def pset(self, owner, name: str, pairs: dict):
        f = self.f
        props = []
        for k, v in pairs.items():
            if isinstance(v, bool):
                tv = f.createIfcBoolean(v)
            elif isinstance(v, int):
                tv = f.createIfcInteger(v)
            elif isinstance(v, float):
                tv = f.createIfcReal(v)
            else:
                tv = f.createIfcText(str(v))
            props.append(f.createIfcPropertySingleValue(k, None, tv, None))
        ps = f.createIfcPropertySet(self._new(), None, name, None, tuple(props))
        f.createIfcRelDefinesByProperties(self._new(), None, None, None,
                                          (owner,), ps)
        return ps

    def quantities(self, rec: MeshRec, owner):
        f = self.f
        A, V, dims = metrics(rec)
        length = max(dims[0], dims[1]) if rec.category == "Muros" else dims[2]
        q_l = f.createIfcQuantityLength("Length", None, None, round(length, 3))
        q_a = f.createIfcQuantityArea("Area", None, None, round(A, 3))
        q_v = f.createIfcQuantityVolume("Volume", None, None, round(V, 3))
        eq = f.createIfcElementQuantity(self._new(), None, "Qto_BIMPro", None, None,
                                        (q_l, q_a, q_v))
        f.createIfcRelDefinesByProperties(self._new(), None, None, None,
                                          (owner,), eq)
        rec.psets["Qto_BIMPro"] = {"Length_m": round(length, 3),
                                   "Area_m2": round(A, 3),
                                   "Volume_m3": round(V, 3)}

    def classify(self, elements: dict):
        f = self.f
        try:
            cls = f.createIfcClassification(self._new(), None, "Uniclass 2015",
                                            "2015", "https://uniclass.thenbs.com/",
                                            None, None)
            for cat, els in elements.items():
                if not els or cat not in UNICLASS:
                    continue
                code, title = UNICLASS[cat]
                ref = f.createIfcClassificationReference(
                    "https://uniclass.thenbs.com/", code, title, cls, None, None)
                f.createIfcRelAssociatesClassification(
                    self._new(), None, None, None, tuple(els), ref)
        except Exception as ex:
            log.warning("Clasificación Uniclass omitida: %s", ex)

    def add_sensor(self, name, pos, storey_name, space_el, stype="NOTDEFINED"):
        """IfcSensor IoT anclado a un espacio (base del gemelo digital)."""
        f = self.f
        sensor = f.createIfcSensor(
            self._new(), None, name, "Sensor IoT — gemelo digital", None,
            self._place(self.storey_places[storey_name], pos), None,
            None, stype)
        self.storey_elems[storey_name].append(sensor)
        f.createIfcRelAssignsToProduct(
            self._new(), None, None, None, (sensor,), None, space_el)
        self.pset(sensor, "Pset_DigitalTwin", {
            "AssetID": stable_guid(name),
            "SensorID": "SNS-" + stable_guid(name)[:8].upper(),
            "CommunicationProtocol": "MQTT",
            "DataTopic": "bim/twin/" + storey_name.replace(" ", "_") + "/" + name.replace(" ", "_"),
            "SamplingInterval_s": 30,
            "LinkedSpace": space_el.Name if hasattr(space_el, "Name") else "",
        })
        self.pset(sensor, "Pset_BIMPro_Source", {
            "Origin": "GENERATED",
            "DXFEntity": "GENERATED",
            "Regla": "DIGITAL_TWIN_SENSOR_PLACEHOLDER",
            "GeometryStatus": "SENSOR_NOT_PRESENT_IN_SOURCE_DXF",
            "BudgetEligibility": "NOT_APPROVED",
            "RequiresProfessionalReview": "true",
        })
        return sensor

    def contained(self):
        f = self.f
        for name, els in self.storey_elems.items():
            contained = [el for el in els if el.is_a() != "IfcSpace"]
            if contained:
                f.createIfcRelContainedInSpatialStructure(
                    self._new(), None, None, None,
                    tuple(contained), self.storeys[name])
            if self.storey_spaces[name]:
                f.createIfcRelAggregates(
                    self._new(), None, None, None,
                    self.storeys[name], tuple(self.storey_spaces[name]))

    def write(self, path: str):
        self.f.write(path)

# ══════════════════════════════════════════════════════════════════
# 5 · ENSAMBLADO — recs → IFC completo + gemelo digital
# ══════════════════════════════════════════════════════════════════
def build_ifc(recs: list, storeys: list, title: str, author: str, org: str,
              out_path: str, twin: bool = False) -> dict:
    b = IFCBuilder(title, author, org)
    elements_by_cat = {}
    mep_elements = {}
    spaces = []
    rec_to_element = {}
    used_storeys = {rec.storey for rec in recs}
    for st in storeys:
        if st.name in used_storeys:
            b.add_storey(st)
    b.finalize_structure()
    b.add_conceptual_mep_systems()

    for rec in recs:
        el = b.add_element(rec)
        rec_to_element[id(rec)] = el
        elements_by_cat.setdefault(rec.category, []).append(el)
        mep_metadata = rec.psets.get("BIMPro_MEP")
        if mep_metadata:
            mep_elements.setdefault(mep_metadata["Discipline"], []).append(
                (el, mep_metadata.get("ElementKind")),
            )
        if rec.is_space:
            spaces.append((rec, el))
            A, _, _ = metrics(rec)
            b.pset(el, "Pset_SpaceCommon", {
                "Reference": rec.name,
                "Category": rec.category,
                "FloorArea": round(A / 2.0, 2),   # aprox. superficie de planta
                "SpaceType": "INTERNAL",
            })
        else:
            b.pset(el, "Pset_" + re.sub(r"\W+", "", rec.category), {
                "Reference": rec.name,
                "Status": "NEW",
                "LoadBearing": rec.ifc_class in {
                    "IfcBeam", "IfcColumn", "IfcFooting", "IfcWall",
                },
            })
        b.quantities(rec, el)
        b.pset(el, "BIMPro_Source", rec.psets["BIMPro_Source"])
        furniture = rec.psets.get("BIMPro_Furniture")
        if furniture:
            b.pset(el, "Pset_BIMPro_Furniture", furniture)
        construction = rec.psets.get("BIMPro_Construction")
        if construction:
            b.pset(el, "Pset_BIMPro_Construction", construction)
        stair = rec.psets.get("BIMPro_Stair")
        if stair:
            b.pset(el, "Pset_BIMPro_Stair", stair)
        roof = rec.psets.get("BIMPro_Roof")
        if roof:
            b.pset(el, "Pset_BIMPro_Roof", roof)
        auto_generation = rec.psets.get("BIMPro_AutoGeneration")
        if auto_generation:
            b.pset(el, "Pset_BIMPro_AutoGeneration", auto_generation)
        mep = rec.psets.get("BIMPro_MEP")
        if mep:
            b.pset(el, "Pset_BIMPro_MEP", mep)
        opening = rec.psets.get("BIMPro_Opening")
        if opening:
            b.pset(el, "Pset_BIMPro_Opening", opening)
        space = rec.psets.get("BIMPro_Space")
        if space:
            b.pset(el, "Pset_BIMPro_Space", space)

    for rec in recs:
        opening_data = rec.psets.get("BIMPro_Opening")
        if rec.ifc_class not in {"IfcDoor", "IfcWindow"} or not opening_data:
            continue
        wall_handle = opening_data.get("WallHandle")
        wall_rec = next(
            (candidate for candidate in recs
             if candidate.ifc_class == "IfcWall" and candidate.handle == wall_handle),
            None,
        )
        if wall_handle is not None and wall_rec is None:
            continue
        if wall_rec is None:
            continue
        filling = rec_to_element[id(rec)]
        host = rec_to_element[id(wall_rec)]
        opening = b.f.createIfcOpeningElement(
            GlobalId=mesh_guid(replace(rec, handle="OPEN-" + rec.handle)),
            OwnerHistory=None,
            Name="Hueco derivado de " + rec.name,
            Description="Hueco generado desde geometría DXF; requiere revisión profesional",
            ObjectType="DXF_OPENING",
            ObjectPlacement=b._place(b.storey_places[rec.storey], (0, 0, 0)),
            Representation=b._tessel(rec),
            PredefinedType="OPENING",
        )
        b.f.createIfcRelVoidsElement(
            b._new(), None, "Vano DXF", None, host, opening,
        )
        b.f.createIfcRelFillsElement(
            b._new(), None, "Relleno DXF", None, opening, filling,
        )
        b.storey_elems[rec.storey].append(opening)
        opening_data["IfcOpeningElementStatus"] = "CREATED"
        b.pset(opening, "Pset_DXFOpening", {
            "SourceHandle": rec.handle,
            "WallHandle": wall_handle,
            "WallCutStatus": opening_data.get("WallCutStatus", "UNKNOWN"),
            "Origin": "DXF",
        })

    mep_system_proposals = b.finalize_conceptual_mep_systems(mep_elements)
    # ── GEMELO DIGITAL: sensores IoT por espacio ──
    sensors_meta = []
    if twin:
        stypes = [("TEMPERATURA", "°C", 22.0, 18.0, 30.0),
                  ("CO2", "ppm", 600.0, 400.0, 1500.0),
                  ("OCUPACION", "pers", 2.0, 0.0, 20.0)]
        for rec, el in spaces:
            cx, cy, _ = rec.center
            for kind, unit, base, lo, hi in stypes:
                nm = "SNS %s %s" % (rec.name.replace("Espacios ", ""), kind)
                pos = (round(cx, 3), round(cy, 3), 2.4)
                b.add_sensor(nm, pos, rec.storey, el)
                sensors_meta.append({
                    "name": nm, "space": rec.name, "storey": rec.storey,
                    "kind": kind, "unit": unit, "base": base, "lo": lo, "hi": hi,
                    "pos": [pos[0], rec.elev + pos[2], pos[1]],   # x, altura, y(dxf→viewer z)
                })
        log.info("Gemelo digital: %d sensores IoT en %d espacios",
                 len(sensors_meta), len(spaces))

    b.classify(elements_by_cat)
    b.contained()
    b.write(out_path)
    log.info("IFC escrito: %s (%.1f KB)", out_path, Path(out_path).stat().st_size / 1024)
    return {
        "sensors": sensors_meta,
        "spaces": spaces,
        "mep_system_proposals": mep_system_proposals,
    }


def embed_conversion_review(ifc_path: str, review: dict, model=None) -> None:
    import ifcopenshell
    from ifcopenshell import guid
    from conversion_review import build_report

    if model is None:
        model = ifcopenshell.open(ifc_path)
    projects = model.by_type("IfcProject")
    if len(projects) != 1:
        raise ValueError("El IFC debe contener exactamente un IfcProject.")
    report = build_report(review)
    embedded_report = dict(report)
    embedded_report["ifc_sha256"] = None
    embedded_report["ifc_sha256_scope"] = (
        "Final IFC SHA-256 is recorded in the external signed conversion report."
    )
    properties = {
        "State": report["gate"]["state"],
        "SourceSHA256": report["header"]["sha256"],
        "ConverterVersion": report["header"]["converter_version"],
        "EntitiesRead": str(report["summary"].get("entities_read", 0)),
        "ElementsCreated": str(report["summary"].get("elements_created", 0)),
        "OpeningsDetected": str(report["openings"]["detected"]),
        "OpeningsCut": str(report["openings"]["cut"]),
        "OpeningsPending": str(report["openings"]["pending"]),
        "LevelsJSON": json.dumps(report["levels"], ensure_ascii=True, separators=(",", ":")),
        "FindingsJSON": json.dumps(report["findings"], ensure_ascii=True, separators=(",", ":")),
        "ReviewJSON": json.dumps(embedded_report, ensure_ascii=True, separators=(",", ":")),
        "VerificationsJSON": json.dumps(report["verifications"], ensure_ascii=True, separators=(",", ":")),
        "AssumptionsJSON": json.dumps(report["assumptions"], ensure_ascii=True, separators=(",", ":")),
        "ProfessionalResponsibilitiesJSON": json.dumps(
            report["professional_responsibilities"],
            ensure_ascii=True,
            separators=(",", ":"),
        ),
        "RequiresProfessionalReview": str(report["gate"]["requires_professional_review"]).lower(),
        "ControlReady": str(report["gate"]["control_ready"]).lower(),
        "ApprovalStatus": "NOT_APPROVED",
    }
    property_entities = tuple(
        model.createIfcPropertySingleValue(
            name,
            None,
            model.createIfcText(value),
            None,
        )
        for name, value in properties.items()
    )
    property_set = model.createIfcPropertySet(
        guid.new(),
        projects[0].OwnerHistory,
        "Pset_ConversionReview",
        "Registro de revisión del conversor DXF a IFC",
        property_entities,
    )
    model.createIfcRelDefinesByProperties(
        guid.new(),
        projects[0].OwnerHistory,
        "Informe de conversión",
        None,
        (projects[0],),
        property_set,
    )
    model.write(ifc_path)


def validate_mep_ifc_model(model, proposals: list[dict]) -> dict:
    from ifcopenshell.util.element import get_psets

    systems = model.by_type("IfcDistributionSystem")
    if len(systems) != len(proposals):
        raise ValueError(
            f"El IFC contiene {len(systems)} sistemas MEP; "
            f"se esperaban {len(proposals)}."
        )

    system_ids = {system.id() for system in systems}
    assigned_component_ids = [
        component.id()
        for relation in model.by_type("IfcRelAssignsToGroup")
        if relation.RelatingGroup and relation.RelatingGroup.id() in system_ids
        for component in relation.RelatedObjects
    ]
    mep_component_ids = {
        component.id()
        for component in model.by_type("IfcElement")
        if "Pset_BIMPro_MEP" in get_psets(component)
    }
    expected_components = sum(
        int(proposal["component_count"]) for proposal in proposals
    )
    if (
        len(mep_component_ids) != expected_components
        or len(assigned_component_ids) != len(set(assigned_component_ids))
        or set(assigned_component_ids) != mep_component_ids
    ):
        raise ValueError(
            f"El IFC contiene {len(mep_component_ids)} componentes MEP y agrupa "
            f"{len(assigned_component_ids)}; el reporte declara {expected_components}."
        )

    return {
        "status": "PASS",
        "system_count": len(systems),
        "grouped_component_count": len(assigned_component_ids),
    }

# ══════════════════════════════════════════════════════════════════
# 6 · SERIALIZACIÓN PARA EL VISOR — geometría cuantizada + metadatos
# ══════════════════════════════════════════════════════════════════
def _viewer_elevation_offset(rec: MeshRec, floor_elevation: float) -> float:
    vertex_elevation = min((point[2] for point in rec.verts), default=0.0)
    return floor_elevation if vertex_elevation < rec.elev - 1e-6 else 0.0


def encode_tris(
    rec: MeshRec,
    floor_elevation: float = 0.0,
    origin_x: float = 0.0,
    origin_y: float = 0.0,
    coordinate_scale: float = 1000.0,
) -> str:
    """Codifica geometría Three.js local sin recortar coordenadas grandes."""
    elevation_offset = _viewer_elevation_offset(rec, floor_elevation)
    flat = []
    for a, b, c in rec.tris:
        for i in (a, b, c):
            x, y, z = rec.verts[i]
            flat.extend((x - origin_x, z + elevation_offset, -(y - origin_y)))
    q = [int(round(value * coordinate_scale)) for value in flat]
    if any(value < -32767 or value > 32767 for value in q):
        raise ValueError(
            "La geometría excede el rango de cuantización del visor BIM."
        )
    return base64.b64encode(struct.pack("<%dh" % len(q), *q)).decode("ascii")

def build_viewer_payload(recs: list, storeys: list, sensors: list,
                         title: str) -> tuple:
    """→ (GEO, META): geometría centrada y cuantizada + árbol/psets/gemelo."""
    geo, meta_elems, zones = [], {}, []
    used_storeys = {r.storey for r in recs}
    storeys = [s for s in storeys if s.name in used_storeys]
    floors_elev = {s.name: s.elev for s in storeys}
    order = {s.name: i for i, s in enumerate(storeys)}
    source_vertices = [point for record in recs for point in record.verts]
    if source_vertices:
        origin_x = (min(point[0] for point in source_vertices) + max(point[0] for point in source_vertices)) / 2
        origin_y = (min(point[1] for point in source_vertices) + max(point[1] for point in source_vertices)) / 2
    else:
        origin_x = origin_y = 0.0
    max_coordinate = max(
        (
            max(
                abs(point[0] - origin_x),
                abs(point[1] - origin_y),
                abs(point[2] + _viewer_elevation_offset(record, floors_elev[record.storey])),
            )
            for record in recs
            for point in record.verts
        ),
        default=0.0,
    )
    coordinate_scale = min(
        1000.0,
        32766.0 / max_coordinate if max_coordinate else 1000.0,
    )

    def viewer_point(point):
        return [
            round(point[0] - origin_x, 3),
            round(point[1], 3),
            round(point[2] + origin_y, 3),
        ]

    for r in recs:
        floor_elevation = floors_elev[r.storey]
        elevation_offset = _viewer_elevation_offset(r, floor_elevation)
        guid = r.psets["BIMPro_Source"]["GUID"]
        geo.append([r.category, r.storey, r.name, r.ifc_class,
                    [round(c, 3) for c in r.color],
                    encode_tris(
                        r, floor_elevation, origin_x, origin_y, coordinate_scale,
                    ),
                    guid, r.is_space])
        meta_elems[guid] = {
            "guid": guid, "name": r.name,
            "cls": r.ifc_class, "cat": r.category, "storey": r.storey,
            "handle": r.handle, "psets": r.psets,
            "center": viewer_point((
                r.center[0], r.center[2] + elevation_offset, -r.center[1],
            )),
        }
        if r.is_space:
            cx, cy, _ = r.center
            zones.append([r.name, r.storey,
                          viewer_point((cx, floor_elevation + 1.65, -cy)),
                          viewer_point((cx, floor_elevation + 1.2, -cy)),
                          [
                              [viewer_point(position), viewer_point(target)]
                              for position, target in _space_camera_views(r, floor_elevation)
                          ]])

    cats = {}
    for r in recs:
        cats.setdefault(r.storey, {})
        cats[r.storey].setdefault(r.category, 0)
        cats[r.storey][r.category] += 1

    meta = {
        "title": title,
        "app": APP_NAME + " " + APP_VERSION,
        "date": time.strftime("%Y-%m-%d %H:%M"),
        "coordinate_scale": coordinate_scale,
        "coordinate_origin": [round(origin_x, 3), round(origin_y, 3)],
        "storeys": [{"name": s.name, "elev": s.elev, "order": order[s.name]}
                    for s in storeys],
        "tree": [{"storey": st, "cats": cats[st]} for st in
                 sorted(cats, key=lambda x: order.get(x, 99))],
        "elems": meta_elems,
        "takeoff": build_takeoff(recs),
        "zones": zones,
        "sensors": [
            {
                **sensor,
                "pos": [
                    round(sensor["pos"][0] - origin_x, 3),
                    sensor["pos"][1],
                    round(sensor["pos"][2] - origin_y, 3),
                ],
            }
            for sensor in sensors
        ],
    }
    return geo, meta

# ══════════════════════════════════════════════════════════════════
# 7 · VISOR WEB BIM PRO — plantilla embebida
# ══════════════════════════════════════════════════════════════════
VIEWER_HEAD = r"""<!doctype html><html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>__TITLE__ · Visor BIM Pro</title>
<style>
html,body{margin:0;height:100%;overflow:hidden;background:linear-gradient(#141d29,#3d4c5f);font:13px system-ui;color:#e8eef4}
canvas{display:block;touch-action:none}
#bar{position:fixed;top:0;left:0;right:0;height:44px;background:#0c1219e6;display:flex;align-items:center;gap:8px;padding:0 12px;z-index:5;backdrop-filter:blur(6px)}
#bar .t{font-weight:700;font-size:15px;margin-right:8px;color:#cfe3f5}
#bar button{padding:6px 12px;border:0;border-radius:8px;background:#1a2634;color:#cfe3f5;cursor:pointer}
#bar button.on{background:#2f6f52;color:#fff}
#bar input[type=range]{width:110px}
#bar label{color:#8fb0c9;font-size:12px;display:flex;align-items:center;gap:4px}
#sliders{position:fixed;top:44px;left:50%;transform:translateX(-50%);background:#0c1219d9;border-radius:0 0 12px 12px;padding:6px 14px;display:none;gap:14px;z-index:4}
#tree{position:fixed;left:10px;top:100px;width:252px;max-height:calc(100% - 200px);overflow:auto;background:#0c1219d9;border-radius:12px;padding:10px;backdrop-filter:blur(6px)}
#tree h4{margin:6px 0 4px;color:#9fd4c3;font-size:11px;text-transform:uppercase;letter-spacing:.06em}
#tree .st{font-weight:700;margin:8px 0 2px;color:#cfe3f5}
#tree label{display:flex;align-items:center;gap:6px;padding:2px 4px;border-radius:6px;cursor:pointer}
#tree label:hover{background:#1c2a3a}
#tree label span.n{opacity:.55;font-size:11px;margin-left:auto}
#tree input[type=text]{width:100%;box-sizing:border-box;background:#16202d;border:1px solid #29435c;border-radius:8px;color:#e8eef4;padding:6px 8px;margin-bottom:6px}
#tree .zones button{display:block;width:100%;text-align:left;margin:2px 0;padding:4px 8px;border:0;border-radius:7px;background:#141e2b;color:#cfe3f5;cursor:pointer}
#tree .zones button:hover{background:#22364a}
#tree #bTour{display:block;width:100%;margin-top:8px;padding:7px 9px;border:1px solid #36516a;border-radius:7px;background:#1a2634;color:#cfe3f5;cursor:pointer}
#tree #bTour.on{background:#2f6f52;color:#fff}
#tree #bTour:disabled{opacity:.5;cursor:not-allowed}
#props{position:fixed;right:10px;top:100px;width:286px;max-height:calc(100% - 130px);overflow:auto;background:#0c1219e6;border-radius:12px;padding:12px;display:none;backdrop-filter:blur(6px);z-index:5}
#takeoffPanel{position:fixed;left:50%;top:58px;transform:translateX(-50%);width:min(980px,calc(100vw - 24px));max-height:calc(100vh - 76px);overflow:auto;box-sizing:border-box;padding:14px;background:#0c1219f2;border:1px solid #29435c;border-radius:12px;z-index:7;backdrop-filter:blur(8px)}
#takeoffPanel[hidden]{display:none}
#takeoffPanel header{display:flex;align-items:center;gap:12px;position:sticky;top:-14px;background:#0c1219f2;padding:8px 0;z-index:1}
#takeoffPanel h3{margin:0;color:#9fd4c3}
#takeoffPanel .takeoff-note{color:#aabaca;font-size:12px;line-height:1.45;margin:8px 0}
#takeoffPanel .takeoff-tools{display:flex;align-items:center;gap:8px;margin-left:auto}
#takeoffPanel button{border:0;border-radius:7px;background:#1a2634;color:#cfe3f5;padding:7px 10px;cursor:pointer}
#takeoffPanel input{width:64px;background:#16202d;border:1px solid #29435c;border-radius:6px;color:#e8eef4;padding:5px}
#takeoffSearch{width:100%;box-sizing:border-box;margin:4px 0 8px;background:#16202d;border:1px solid #29435c;border-radius:7px;color:#e8eef4;padding:7px}
#takeoffSummary{display:flex;gap:10px;flex-wrap:wrap;margin:8px 0}
#takeoffSummary span{background:#16202d;border-radius:7px;padding:6px 9px;color:#cfe3f5}
#takeoffTable{width:100%;border-collapse:collapse;font-size:12px}
#takeoffTable th,#takeoffTable td{padding:7px 6px;border-bottom:1px solid #1c2a3a;text-align:left;vertical-align:top}
#takeoffTable th{position:sticky;top:38px;background:#101a26;color:#9fd4c3}
#takeoffTable tbody tr{cursor:pointer}
#takeoffTable tbody tr:hover{background:#1c2a3a}
#takeoffTable .swatch{display:inline-block;width:11px;height:11px;border-radius:3px;margin-right:5px}
#takeoffCount{color:#8fb0c9;font-size:11px;margin:6px 0}
#props h3{margin:0 0 2px;color:#9fd;font-size:15px}
#props .sub{color:#7f9db5;font-size:11px;margin-bottom:8px}
#props table{width:100%;border-collapse:collapse;font-size:12px}
#props td{padding:3px 4px;border-bottom:1px solid #1c2a3a;vertical-align:top}
#props td.k{color:#8fb0c9;width:45%;word-break:break-word}
#props h5{margin:10px 0 3px;color:#9fd4c3;font-size:11px;text-transform:uppercase}
#tele{width:100%;background:#0a1118;border-radius:8px;margin-top:8px;display:none}
#teleInfo{font-size:12px;color:#ffd166;margin-top:4px}
#mmw{position:fixed;left:10px;bottom:10px;background:#0c1219d9;border-radius:12px;padding:8px;z-index:4}
#mmtabs{display:flex;gap:4px;margin-bottom:6px}
#mmtabs button{flex:1;border:0;border-radius:6px;padding:4px;background:#17222f;color:#cfe;cursor:pointer;font-size:11px}
#mmtabs button.on{background:#2f6f52;color:#fff}
#mm{border-radius:8px;cursor:crosshair}
#cross{position:fixed;left:50%;top:50%;transform:translate(-50%,-52%);color:#9fd;font:28px system-ui;display:none;text-shadow:0 0 4px #000;pointer-events:none}
#lockTip{position:fixed;left:50%;top:58%;transform:translateX(-50%);background:#0d131bd9;padding:8px 14px;border-radius:10px;display:none;pointer-events:none;z-index:5}
#tourControls{position:fixed;top:56px;left:50%;transform:translateX(-50%);display:flex;align-items:center;gap:7px;padding:7px 9px;border:1px solid #36516a;border-radius:9px;background:#0c1219eF;z-index:6}
#tourControls[hidden]{display:none}
#tourControls button{padding:5px 9px;border:0;border-radius:6px;background:#1a2634;color:#cfe3f5;cursor:pointer}
#tourControls span{font-size:12px;white-space:nowrap}
#help{position:fixed;inset:0;background:#000a;display:flex;align-items:center;justify-content:center;z-index:9}
#help>div{background:#101a26;padding:22px 26px;border-radius:14px;max-width:460px;line-height:1.55}
#toast{position:fixed;bottom:14px;left:50%;transform:translateX(-50%);background:#0d131bd9;padding:7px 16px;border-radius:10px;display:none;z-index:8}
</style></head><body>
<div id="bar"><span class="t">__TITLE__ · BIM Pro</span>
<button id="bOrbit" class="on">🖱️ Orbitar</button>
<button id="bWalk">🚶 Recorrer</button><button id="bMeas">📏 Medir</button>
<button id="bBox">▦ Caja de corte</button><button id="bFit">⛶ Ajustar</button>
<button id="bTakeoff">📦 Cantidades</button>
<button id="bHelp">❔</button>
<label>🎨 Fachada <input id="facadeColor" type="color" value="#ffffff" title="Solo cambia el color del visor"></label>
<button id="facadeReset" title="Restablecer fachadas blancas">Blanco</button>
<label>☀️ Hora <input id="sun" type="range" min="5" max="20" step="0.25" value="13"></label>
<label>✂️ Planta <input id="cutZ" type="range" min="0" max="30" step="0.1" value="30"></label>
</div>
<div id="sliders">
<label>Corte +X <input id="cx" type="range" min="-50" max="50" step="0.1" value="50"></label>
<label>Corte +Y <input id="cy" type="range" min="-50" max="50" step="0.1" value="50"></label>
<label>Corte +Z <input id="cz" type="range" min="-50" max="50" step="0.1" value="50"></label>
</div>
<div id="tree"><input type="text" id="q" placeholder="🔍 Buscar elemento…">
<div id="treeBody"></div><h4>Espacios</h4><div class="zones" id="zones"></div>
<button id="bTour" disabled title="Selecciona un espacio con geometría IFC navegable">🏠 Recorrer esquinas</button></div>
<div id="props"><h3 id="pt"></h3><div class="sub" id="ps"></div><div id="pb"></div>
<canvas id="tele" width="252" height="90"></canvas><div id="teleInfo"></div></div>
<section id="takeoffPanel" hidden aria-label="Cantidades geométricas preliminares">
<header><h3>Takeoff geométrico preliminar</h3><div class="takeoff-tools">
<label title="Provisión global de planificación, no cantidad de compra">Factor % <input id="takeoffFactor" type="number" min="0" max="100" step="1" value="0"></label>
<button id="takeoffDownload" type="button">Descargar JSON</button>
<button id="takeoffClose" type="button" aria-label="Cerrar cantidades">Cerrar</button></div></header>
<p class="takeoff-note">Las áreas, extensiones y volúmenes son estimaciones derivadas de la malla DXF/IFC. El color es de visualización, no acredita un material. El factor solo añade una provisión global en el JSON descargado; no define compras ni reemplaza revisión profesional.</p>
<input id="takeoffSearch" type="search" placeholder="Buscar elemento, categoría, planta o material">
<div id="takeoffSummary"></div><div id="takeoffCount"></div>
<table id="takeoffTable"><thead><tr><th>Elemento</th><th>Categoría / planta</th><th>Material</th><th>Extensión (m)</th><th>Área bruta (m²)</th><th>Volumen estimado (m³)</th></tr></thead><tbody id="takeoffRows"></tbody></table>
</section>
<div id="mmw"><div id="mmtabs"></div><canvas id="mm" width="200" height="240"></canvas></div>
<div id="cross">·</div><div id="lockTip">Clic para mirar · WASD moverse · Shift correr · rueda agacharse · doble clic sube</div>
<div id="tourControls" hidden>
<button id="tourPrev" type="button" aria-label="Esquina anterior">Anterior (Q)</button>
<span id="tourStatus" aria-live="polite">Esquina 1 / 4</span>
<button id="tourNext" type="button" aria-label="Siguiente esquina">Siguiente (E)</button>
<button id="tourExit" type="button">Salir a órbita</button>
</div>
<div id="toast"></div>
<div id="help"><div><h3 style="margin-top:0">Visor BIM Pro</h3>
🖱️ <b>Orbitar:</b> arrastra, rueda acerca (FOV dinámico), clic derecho panea, clic selecciona e inspecciona propiedades, <b>doble clic baja a pie</b>.<br>
🚶 <b>Recorrer:</b> clic para tomar el mouse · WASD/flechas caminar · Shift correr. En recorrido por esquinas, usa Q/E para cambiar de estación y la rueda para zoom.<br>
📏 <b>Medir:</b> dos clics sobre el modelo → distancia; tercer clic reinicia.<br>
▦ <b>Caja de corte:</b> corta el modelo por los tres ejes (sección BIM).<br>
🌳 <b>Árbol:</b> aisla categorías/plantas; busca elementos por nombre.<br>
📡 <b>Sensores:</b> puntos pulsantes del gemelo digital — clic para telemetría.<br>
🗺️ <b>Mini-mapa:</b> toca para teletransportarte (recorrido) o centrar (órbita).<br><br>
<button onclick="help.style.display='none'" style="padding:8px 16px;border:0;border-radius:8px;background:#2f6f52;color:#fff;cursor:pointer">Entrar</button></div></div>
<script>__THREE_JS__</script>
<script>
const GEO=__GEO__, META=__META__;
const T=THREE;
function makeSoftwareRenderer(){
 const canvas=document.createElement("canvas"),ctx=canvas.getContext("2d");
 if(!ctx)throw new Error("No fue posible iniciar WebGL ni el renderizador 3D de compatibilidad.");
 canvas.setAttribute("aria-label","Visor BIM 3D de compatibilidad");
 canvas.style.cssText="position:fixed;inset:0;width:100vw;height:100vh;z-index:0;touch-action:none";
 const renderer={domElement:canvas,clippingPlanes:[],shadowMap:{enabled:false,type:null},
  pixelRatio:1,width:innerWidth,height:innerHeight,lastFrame:0,
  setPixelRatio(value){this.pixelRatio=Math.max(1,Math.min(1.5,value||1));this.setSize(this.width,this.height);},
  setSize(width,height){
   this.width=width;this.height=height;
   canvas.width=Math.max(1,Math.round(width*this.pixelRatio));
   canvas.height=Math.max(1,Math.round(height*this.pixelRatio));
  },
  render(scene,camera){
   const now=performance.now();if(now-this.lastFrame<100)return;this.lastFrame=now;
   const w=this.width,h=this.height,ratio=this.pixelRatio;
   ctx.setTransform(ratio,0,0,ratio,0,0);ctx.clearRect(0,0,w,h);
   const bg=ctx.createLinearGradient(0,0,0,h);bg.addColorStop(0,"#d9e6eb");bg.addColorStop(1,"#8799a3");
   ctx.fillStyle=bg;ctx.fillRect(0,0,w,h);
   scene.updateMatrixWorld(true);camera.updateMatrixWorld(true);
   const activePlanes=this.clippingPlanes.filter(plane=>Math.abs(plane.constant)<100000);
   const faces=[],a=new T.Vector3(),b=new T.Vector3(),c=new T.Vector3(),edge1=new T.Vector3(),edge2=new T.Vector3(),normal=new T.Vector3();
   const view=camera.matrixWorldInverse,projection=camera.projectionMatrix;
   const light=sun.position.clone().normalize();
   function project(point){
    const p=point.clone().applyMatrix4(view),depth=-p.z;
    if(depth<camera.near||depth>camera.far)return null;
    p.applyMatrix4(projection);
    return{x:(p.x+1)*w/2,y:(1-p.y)*h/2,depth};
   }
   scene.traverse(object=>{
    if(!object.isMesh||!object.visible||!object.geometry)return;
    const position=object.geometry.getAttribute("position"),index=object.geometry.index&&object.geometry.index.array;
    if(!position)return;
    const material=Array.isArray(object.material)?object.material[0]:object.material;
    if(!material||!material.color)return;
    const count=index?index.length:position.count;
    for(let i=0;i+2<count;i+=3){
     const ia=index?index[i]:i,ib=index?index[i+1]:i+1,ic=index?index[i+2]:i+2;
     a.fromBufferAttribute(position,ia).applyMatrix4(object.matrixWorld);
     b.fromBufferAttribute(position,ib).applyMatrix4(object.matrixWorld);
     c.fromBufferAttribute(position,ic).applyMatrix4(object.matrixWorld);
     if(activePlanes.some(plane=>plane.distanceToPoint(a)<0&&plane.distanceToPoint(b)<0&&plane.distanceToPoint(c)<0))continue;
     const pa=project(a),pb=project(b),pc=project(c);if(!pa||!pb||!pc)continue;
     edge1.subVectors(b,a);edge2.subVectors(c,a);normal.crossVectors(edge1,edge2).normalize();
     const brightness=0.38+0.72*Math.abs(normal.dot(light));
     const hex=material.color.getHex(),emissive=material.emissive?material.emissive.getHex():0;
     const shade=channel=>Math.min(255,Math.round((((hex>>channel)&255)*brightness)+((emissive>>channel)&255)));
     faces.push({pa,pb,pc,depth:(pa.depth+pb.depth+pc.depth)/3,
      color:"rgb("+shade(16)+","+shade(8)+","+shade(0)+")",opacity:material.opacity===undefined?1:material.opacity});
    }
   });
   faces.sort((left,right)=>right.depth-left.depth);
   for(const face of faces){
    ctx.globalAlpha=face.opacity;ctx.fillStyle=face.color;ctx.beginPath();
    ctx.moveTo(face.pa.x,face.pa.y);ctx.lineTo(face.pb.x,face.pb.y);ctx.lineTo(face.pc.x,face.pc.y);
    ctx.closePath();ctx.fill();
   }
   ctx.globalAlpha=1;
  }};
 const notice=document.createElement("div");notice.textContent="WebGL no disponible · visor 3D de compatibilidad";
 notice.style.cssText="position:fixed;right:12px;bottom:12px;padding:7px 10px;border-radius:8px;background:#0c1219d9;color:#cfe3f5;font:12px system-ui;z-index:8";
 const style=document.createElement("style");
 style.textContent="#bar,#sliders,#tree,#props,#mmw,#cross,#lockTip,#tourControls,#toast,#takeoffPanel{z-index:5}#help{z-index:9}";
 document.head.appendChild(style);document.body.appendChild(notice);return renderer;
}
let R,softwareFallback=false;
try{R=new T.WebGLRenderer({antialias:true,alpha:true});}
catch(error){console.warn("WebGL no está disponible; se usará el renderizador 3D de compatibilidad.",error);R=makeSoftwareRenderer();softwareFallback=true;}
R.setPixelRatio(Math.min(devicePixelRatio,1.5));R.setSize(innerWidth,innerHeight);
document.body.appendChild(R.domElement);
if(!softwareFallback){
 R.shadowMap.enabled=true;R.shadowMap.type=T.PCFSoftShadowMap;
 R.outputEncoding=T.sRGBEncoding;R.toneMapping=T.ACESFilmicToneMapping;R.toneMappingExposure=1.05;
}
const S=new T.Scene(),cam=new T.PerspectiveCamera(42,innerWidth/innerHeight,0.05,500);
const hemi=new T.HemisphereLight(0xbfd4e6,0x3a3f36,0.5);S.add(hemi);
const sun=new T.DirectionalLight(0xfff2e0,1.35);sun.castShadow=true;
sun.shadow.mapSize.set(1024,1024);sun.shadow.bias=-0.0005;sun.shadow.normalBias=0.02;
Object.assign(sun.shadow.camera,{left:-16,right:16,top:16,bottom:-16,near:1,far:80});
S.add(sun);S.add(sun.target);
/* planos de corte: horizontal + caja XYZ */
const cutZ=new T.Plane(new T.Vector3(0,-1,0),1e6);
const px=new T.Plane(new T.Vector3(-1,0,0),1e6),py=new T.Plane(new T.Vector3(0,0,-1),1e6),pz=new T.Plane(new T.Vector3(0,-1,0),1e6);
let boxOn=false;
function clips(){const a=[cutZ];if(boxOn)a.push(px,py,pz);R.clippingPlanes=a;}
clips();
const G=new T.Group();S.add(G);
const meshes=[],byCat={},byStorey={};
let minX=1e9,maxX=-1e9,minY=1e9,maxY=-1e9,minZ=1e9,maxZ=-1e9;
for(const e of GEO){const[cat,lv,nm,cl,c,q,guid,isSpace]=e;
 const bin=atob(q),u=new Uint8Array(bin.length);
 for(let i=0;i<bin.length;i++)u[i]=bin.charCodeAt(i);
 const ii=new Int16Array(u.buffer),pos=new Float32Array(ii.length);
 for(let i=0;i<ii.length;i++){pos[i]=ii[i]/META.coordinate_scale;
  if(i%3===0){minX=Math.min(minX,pos[i]);maxX=Math.max(maxX,pos[i]);}
  if(i%3===1){minY=Math.min(minY,pos[i]);maxY=Math.max(maxY,pos[i]);}
  if(i%3===2){minZ=Math.min(minZ,pos[i]);maxZ=Math.max(maxZ,pos[i]);}}
 const g=new T.BufferGeometry();g.setAttribute("position",new T.BufferAttribute(pos,3));g.computeVertexNormals();
 const transparent=c[3]>0,gl=cat==="Ventanas"||isSpace;
 const m=new T.Mesh(g,new T.MeshStandardMaterial({color:new T.Color(c[0],c[1],c[2]),
  transparent,opacity:transparent?Math.max(0.08,1-c[3]*0.92):1,
  roughness:gl?0.15:0.82,metalness:0.02,side:T.DoubleSide,clipShadows:true}));
 m.castShadow=m.receiveShadow=!transparent&&!isSpace;m.userData={cat,lv,nm,cl,guid,isSpace};
 G.add(m);meshes.push(m);
 (byCat[cat]=byCat[cat]||[]).push(m);
 (byStorey[lv]=byStorey[lv]||[]).push(m);}
/* centrado dinámico del modelo */
const cxM=(minX+maxX)/2,cyM=-(minZ+maxZ)/2,centerY=(minY+maxY)/2;
const lightRadius=Math.max(maxX-minX,maxY-minY,maxZ-minZ,8);
sun.target.position.set(0,centerY,0);
Object.assign(sun.shadow.camera,{left:-lightRadius,right:lightRadius,
 top:lightRadius,bottom:-lightRadius,near:0.1,far:lightRadius*3});
sun.shadow.camera.updateProjectionMatrix();
G.position.set(-cxM,0,cyM);
G.updateMatrixWorld(true);
cam.position.set(maxX-minX+6,maxY*1.1+3,(maxZ-minZ)/2+(maxX-minX)+8);
const FLOORS={};for(const s of META.storeys)FLOORS[s.name]=s.elev;
const walls=meshes.filter(m=>["Muros","Puertas","Ventanas"].includes(m.userData.cat));
const floorsM=meshes.filter(m=>["Losas","Cubiertas","Escaleras"].includes(m.userData.cat));
const spaces=meshes.filter(m=>m.userData.isSpace);
"""

VIEWER_LOGIC_1 = r"""
/* ── utilidades UI ── */
const $=id=>document.getElementById(id);
const toastEl=$("toast");let toastT=null;
function toast(msg){toastEl.textContent=msg;toastEl.style.display="block";
 clearTimeout(toastT);toastT=setTimeout(()=>toastEl.style.display="none",2200);}
$("facadeColor").addEventListener("input",e=>{const color=new T.Color(e.target.value);
 for(const mesh of meshes)if(mesh.userData.cat==="Muros")mesh.material.color.copy(color);});
$("facadeReset").addEventListener("click",()=>{$("facadeColor").value="#ffffff";
 for(const mesh of meshes)if(mesh.userData.cat==="Muros")mesh.material.color.setHex(0xffffff);});
/* ── sol dinámico ── */
function setSun(h){const t=(h-6)/12*Math.PI;const el=Math.sin(t);
 const az=(h-12)/12*Math.PI;
 sun.position.set(Math.cos(az)*lightRadius,centerY+Math.max(2,el*lightRadius),Math.sin(az)*lightRadius);
 const day=Math.max(0,el);
 sun.intensity=0.12+day*1.5;
 sun.color.setHSL(0.1,0.5,0.5+day*0.5);
 hemi.intensity=0.25+day*0.45;
 if(h<7||h>18.5){sun.color.setHex(0x223349);sun.intensity=0.15;}}
$("sun").oninput=e=>setSun(parseFloat(e.target.value));setSun(13);
/* ── cortes ── */
const cZ=$("cutZ"),cX=$("cx"),cY=$("cy"),cZ2=$("cz");
function updCuts(){cutZ.constant=parseFloat(cZ.value);
 px.constant=parseFloat(cX.value);
 py.constant=parseFloat(cY.value);pz.constant=parseFloat(cZ2.value);clips();}
cZ.oninput=cX.oninput=cY.oninput=cZ2.oninput=updCuts;
$("bBox").onclick=()=>{boxOn=!boxOn;$("bBox").classList.toggle("on",boxOn);
 $("sliders").style.display=boxOn?"flex":"none";updCuts();toast(boxOn?"Caja de corte activada":"Corte desactivado");};
const planMinY=-maxZ,planMaxY=-minZ;
cZ.min=minY-2;cZ.max=maxY+1;cZ.value=maxY+1;
const RNGX=maxX-minX,RNGY=planMaxY-planMinY;
cX.min=minX-cxM-2;cX.max=maxX-cxM+2;cX.value=maxX-cxM+2;
cY.min=minZ+cyM-2;cY.max=maxZ+cyM+2;cY.value=maxZ+cyM+2;
cZ2.min=minY-2;cZ2.max=maxY+1;cZ2.value=maxY+1;
/* ── cámara: órbita / recorrido / medir ── */
let mode="orbit",radius=Math.max(RNGX,RNGY)*1.5+8,theta=0.65,phi=1.05;
let activeSpaceName="",activeSpaceViews=[],roomTourActive=false,roomTourIndex=0,spaceVisibility=[],tourSavedFov=42;
const tgt=new T.Vector3(0,centerY,0);
const wpos=new T.Vector3(0,1.75,0);let yaw=0,pitch=0,eyeH=1.6;
const keys={},ray=new T.Raycaster();ray.far=0.5;
const cross=$("cross"),lockTip=$("lockTip");
function updFov(){const k=Math.max(0,Math.min(1,(9-radius)/8)),s=k*k*(3-2*k),f=42+34*s;
 if(Math.abs(f-cam.fov)>0.05){cam.fov=f;cam.updateProjectionMatrix();}}
function setMode(m){if(roomTourActive&&m!=="walk")stopRoomTourState();mode=m;
 $("bOrbit").classList.toggle("on",m==="orbit");
 $("bWalk").classList.toggle("on",m==="walk");
 $("bMeas").classList.toggle("on",m==="measure");
 cross.style.display=m==="walk"?"block":"none";
 clearMeas();
 if(m==="orbit"&&document.pointerLockElement)document.exitPointerLock();
 lockTip.style.display=m==="walk"?"block":"none";drawMM();}
$("bOrbit").onclick=()=>setMode("orbit");
$("bWalk").onclick=()=>{setMode("walk");lockTip.style.display="block";};
$("bMeas").onclick=()=>{setMode("measure");toast("Modo medir: dos clics sobre el modelo");};
/* órbita */
let drag=null;const cv=R.domElement;
cv.addEventListener("pointerdown",e=>{if(mode!=="orbit")return;
 if(e.pointerType==="touch"){drag={b:e.button,x:e.clientX,y:e.clientY};return;}
 drag={b:e.button,x:e.clientX,y:e.clientY};cv.setPointerCapture(e.pointerId);});
addEventListener("pointermove",e=>{if(!drag||mode!=="orbit")return;
 const dx=e.clientX-drag.x,dy=e.clientY-drag.y;drag.x=e.clientX;drag.y=e.clientY;
 if(drag.b===2||drag.b===1){const s=radius*0.0011;
  const fw=new T.Vector3();cam.getWorldDirection(fw);const rt=new T.Vector3().crossVectors(fw,cam.up).normalize();
  tgt.addScaledVector(rt,-dx*s);tgt.y+=dy*s;}
 else{theta-=dx*0.005;phi=Math.max(0.1,Math.min(1.52,phi-dy*0.005));}});
addEventListener("pointerup",()=>drag=null);
cv.addEventListener("wheel",e=>{if(mode==="orbit"){radius*=Math.exp(e.deltaY*0.0011);
 radius=Math.max(0.5,Math.min(80,radius));updFov();}
 else if(mode==="walk"&&roomTourActive){cam.fov=Math.max(35,Math.min(90,cam.fov+Math.sign(e.deltaY)*2.5));cam.updateProjectionMatrix();e.preventDefault();}
 else if(mode==="walk"){eyeH=Math.max(1.15,Math.min(2,eyeH+e.deltaY*0.001));}},{passive:false});
cv.addEventListener("contextmenu",e=>e.preventDefault());
/* recorrido */
cv.addEventListener("click",()=>{if(mode==="walk"&&document.pointerLockElement!==cv)cv.requestPointerLock();});
document.addEventListener("pointerlockchange",()=>{lockTip.style.display=(mode==="walk"&&document.pointerLockElement!==cv)?"block":"none";});
document.addEventListener("mousemove",e=>{if(document.pointerLockElement===cv&&mode==="walk"){yaw-=e.movementX*0.0022;pitch=Math.max(-1.45,Math.min(1.45,pitch-e.movementY*0.0022));}});
addEventListener("keydown",e=>{const key=e.key.toLowerCase(),tag=e.target&&e.target.tagName;
 if(roomTourActive&&!["INPUT","TEXTAREA"].includes(tag)&&(key==="q"||key==="e")){e.preventDefault();gotoRoomTourCorner(roomTourIndex+(key==="e"?1:-1));return;}
 keys[key]=true;if(e.key==="Escape")clearSel();});
addEventListener("keyup",e=>keys[e.key.toLowerCase()]=false);
cv.addEventListener("dblclick",e=>{if(mode!=="orbit")return;const m=new T.Vector2(e.clientX/innerWidth*2-1,-(e.clientY/innerHeight)*2+1);
 ray.setFromCamera(m,cam);ray.far=80;const h=ray.intersectObjects(meshes,false);ray.far=0.5;
 if(h.length){setMode("walk");wpos.copy(h[0].point);wpos.y+=1.65;toast("Bajaste a pie — WASD para caminar");}});
function walkStep(dt){const sp=(keys["shift"]?4.6:2.3)*dt;let mx=0,mz=0;
 if(keys["w"]||keys["arrowup"])mz-=1;if(keys["s"]||keys["arrowdown"])mz+=1;
 if(keys["a"]||keys["arrowleft"])mx-=1;if(keys["d"]||keys["arrowright"])mx+=1;
 const l=Math.hypot(mx,mz);if(l>1){mx/=l;mz/=l;}
 const sin=Math.sin(yaw),cos=Math.cos(yaw);
 const vx=(mz*sin+mx*cos)*sp,vz=(mz*cos-mx*sin)*sp;
 const ox=wpos.x,oz=wpos.z,base=wpos.clone();base.y-=0.35;
 if(vx!==0){ray.set(base,new T.Vector3(Math.sign(vx),0,0));const h=ray.intersectObjects(walls,false);
  if(!(h.length&&h[0].distance<Math.abs(vx)+0.4))wpos.x+=vx;}
 if(vz!==0){base.x=wpos.x;ray.set(base,new T.Vector3(0,0,Math.sign(vz)));const h=ray.intersectObjects(walls,false);
  if(!(h.length&&h[0].distance<Math.abs(vz)+0.4))wpos.z+=vz;}
 base.set(wpos.x,wpos.y+2.4,wpos.z);ray.set(base,new T.Vector3(0,-1,0));ray.far=4.6;
 const hf=ray.intersectObjects(floorsM,false);ray.far=0.5;
 if(hf.length){const ty=hf[0].point.y+eyeH;wpos.y+=(ty-wpos.y)*Math.min(1,dt*12);}
 else{wpos.x=ox;wpos.z=oz;}}
"""

VIEWER_LOGIC_2 = r"""
/* ── selección + inspector de propiedades ── */
let selMesh=null;
function clearSel(){if(selMesh){selMesh.material.emissive.setHex(0);selMesh=null;}$("props").style.display="none";}
function select(mesh){clearSel();selMesh=mesh;
 mesh.material.emissive.setHex(0x2a4a66);
 const u=mesh.userData,e=META.elems[u.guid]||{};
 if(u.isSpace){const zone=META.zones.find(item=>item[0]===u.nm);activateSpace(u.nm,zone&&zone[4]||[]);}
 $("props").style.display="block";
 $("pt").textContent=u.nm;$("ps").textContent=u.cl+" · "+u.lv+" · "+(e.guid||"");
 let h="";
 for(const[pn,pv]of Object.entries(e.psets||{})){
  h+="<h5>"+pn+"</h5><table>";
  for(const[k,v]of Object.entries(pv))
   h+="<tr><td class=k>"+k+"</td><td>"+(typeof v==="number"?v.toLocaleString("es",{maximumFractionDigits:2}):v)+"</td></tr>";
  h+="</table>";}
 $("pb").innerHTML=h;
 $("tele").style.display="none";$("teleInfo").textContent="";}
cv.addEventListener("click",e=>{if(mode==="orbit"){const m=new T.Vector2(e.clientX/innerWidth*2-1,-(e.clientY/innerHeight)*2+1);
  ray.setFromCamera(m,cam);ray.far=80;const h=ray.intersectObjects(meshes,false);ray.far=0.5;
  if(h.length)select(h[0].object);}else if(mode==="measure"){measClick(e);}});
/* vuelo suave a zona / elemento */
let fly=null;
const angLerp=(a,b,t)=>{let d=(b-a+Math.PI*3)%(Math.PI*2)-Math.PI;return a+d*t;};
function flyTo(p,lk){const dy=Math.atan2(-(lk.x-p.x),-(lk.z-p.z));
 const dp=Math.asin(Math.max(-1,Math.min(1,(lk.y-p.y)/p.distanceTo(lk))));
 if(mode==="walk")fly={p0:wpos.clone(),p1:p,y0:yaw,y1:dy,p0a:pitch,p1a:dp,t0:performance.now(),d:1000};
 else fly={o0:tgt.clone(),o1:p.clone(),lk,t0:performance.now(),d:1000};}
const takeoffPanel=$("takeoffPanel"),takeoffItems=META.takeoff.items;
function renderTakeoff(){
 const filter=$("takeoffSearch").value.trim().toLocaleLowerCase();
 const matches=takeoffItems.filter(item=>(item.name+" "+item.category+" "+item.storey+" "+(item.material.name||""))
  .toLocaleLowerCase().includes(filter));
 const rows=$("takeoffRows");rows.replaceChildren();
 for(const item of matches.slice(0,250)){
  const row=document.createElement("tr"),nameCell=document.createElement("td");
  const swatch=document.createElement("span");swatch.className="swatch";
  swatch.style.backgroundColor="rgb("+item.display_color_rgb.map(value=>Math.round(value*255)).join(",")+")";
  nameCell.append(swatch,document.createTextNode(item.name));
  const categoryCell=document.createElement("td");categoryCell.textContent=item.category+" · "+item.storey;
  const materialCell=document.createElement("td");materialCell.textContent=item.material.name||"No especificado";
  const extentCell=document.createElement("td");extentCell.textContent=item.quantities.bounding_extent_m.toFixed(3);
  const areaCell=document.createElement("td");areaCell.textContent=item.quantities.gross_surface_area_m2.toFixed(3);
  const volumeCell=document.createElement("td");volumeCell.textContent=item.quantities.volume_m3===null?"ND":item.quantities.volume_m3.toFixed(3);
  row.append(nameCell,categoryCell,materialCell,extentCell,areaCell,volumeCell);
  row.addEventListener("click",()=>{const mesh=meshes.find(candidate=>candidate.userData.guid===item.global_id);
   if(!mesh){toast("Este elemento no tiene geometría visible en el visor");return;}
   if(mode!=="orbit")setMode("orbit");
   const center=new T.Box3().setFromObject(mesh).getCenter(new T.Vector3());
   flyTo(center.clone().add(new T.Vector3(3,2,3)),center);select(mesh);});
  rows.appendChild(row);}
 $("takeoffCount").textContent="Mostrando "+Math.min(matches.length,250)+" de "+matches.length+" elementos coincidentes; la descarga incluye "+takeoffItems.length+" elementos.";
}
function showTakeoff(){
 takeoffPanel.hidden=false;
 const summary=META.takeoff,container=$("takeoffSummary");
 container.replaceChildren();
 for(const label of [
  summary.element_count+" elementos",
  summary.material_specified_count+" con material declarado",
  summary.volume_measured_count+" volúmenes de malla cerrada",
 ]){
  const badge=document.createElement("span");badge.textContent=label;container.appendChild(badge);}
 renderTakeoff();}
function downloadTakeoff(){
 const factor=$("takeoffFactor").valueAsNumber;
 if(!Number.isFinite(factor)||factor<0||factor>100){toast("El factor debe ser un número entre 0 y 100 %");return;}
 const multiplier=1+factor/100;
 const payload={...META.takeoff,generated_at:new Date().toISOString(),planning_allowance_percent:factor,
  items:takeoffItems.map(item=>({...item,planning_allowance_percent:factor,
   planning_quantities:Object.fromEntries(Object.entries(item.quantities)
    .filter(([key,value])=>key!=="volume_status"&&typeof value==="number")
    .map(([key,value])=>[key,Math.round(value*multiplier*1000)/1000]))}))};
 const url=URL.createObjectURL(new Blob([JSON.stringify(payload,null,2)],{type:"application/json"}));
 const link=document.createElement("a");link.href=url;link.download="takeoff-bimpro.json";link.click();
 setTimeout(()=>URL.revokeObjectURL(url),1000);}
$("bTakeoff").addEventListener("click",showTakeoff);
$("takeoffClose").addEventListener("click",()=>takeoffPanel.hidden=true);
$("takeoffSearch").addEventListener("input",renderTakeoff);
$("takeoffDownload").addEventListener("click",downloadTakeoff);
$("takeoffFactor").addEventListener("change",()=>{const factor=$("takeoffFactor").valueAsNumber;
 if(!Number.isFinite(factor)||factor<0||factor>100)toast("El factor debe estar entre 0 y 100 %");});
function activateSpace(name,views){if(roomTourActive)stopRoomTourState();
 activeSpaceName=name;activeSpaceViews=Array.isArray(views)?views:[];
 $("bTour").disabled=activeSpaceViews.length<2;
 $("bTour").title=activeSpaceViews.length>=2?"Recorrer las esquinas de "+name:"El espacio no tiene geometría IFC 3D suficiente para generar estaciones";}
function gotoRoomTourCorner(index){if(!roomTourActive||!activeSpaceViews.length)return;
 roomTourIndex=(index%activeSpaceViews.length+activeSpaceViews.length)%activeSpaceViews.length;
 const station=activeSpaceViews[roomTourIndex],p0=station[0],p1=station[1];
 const p=new T.Vector3(p0[0]-cxM,p0[1],p0[2]+cyM);
 const target=new T.Vector3(p1[0]-cxM,p1[1],p1[2]+cyM);
 flyTo(p,target);
 $("tourStatus").textContent="Esquina "+(roomTourIndex+1)+" / "+activeSpaceViews.length;}
function stopRoomTourState(){if(!roomTourActive)return;
 roomTourActive=false;spaceVisibility.forEach(item=>item.mesh.visible=item.visible);spaceVisibility=[];
 $("tourControls").hidden=true;$("bTour").classList.remove("on");fly=null;
 cam.fov=tourSavedFov;cam.updateProjectionMatrix();
 lockTip.textContent="Clic para mirar · WASD moverse · Shift correr · rueda agacharse · doble clic sube";}
function startRoomTour(){if(activeSpaceViews.length<2){toast("Selecciona un espacio con geometría IFC 3D suficiente");return;}
 if(roomTourActive)stopRoomTourState();
 roomTourActive=true;tourSavedFov=cam.fov;spaceVisibility=spaces.map(mesh=>({mesh,visible:mesh.visible}));
 spaces.forEach(mesh=>mesh.visible=false);
 $("tourControls").hidden=false;$("bTour").classList.add("on");fly=null;
 setMode("walk");cam.fov=75;cam.updateProjectionMatrix();
 lockTip.textContent="Clic para mirar · WASD/flechas moverse · Q/E cambiar esquina · rueda zoom · Shift correr";
 gotoRoomTourCorner(0);toast("Recorrido por esquinas · "+activeSpaceName);}
function exitRoomTour(){stopRoomTourState();setMode("orbit");}
$("bTour").addEventListener("click",startRoomTour);
$("tourPrev").addEventListener("click",()=>gotoRoomTourCorner(roomTourIndex-1));
$("tourNext").addEventListener("click",()=>gotoRoomTourCorner(roomTourIndex+1));
$("tourExit").addEventListener("click",exitRoomTour);
/* ── árbol espacial ── */
const treeBody=$("treeBody");
for(const st of META.tree){
 const div=document.createElement("div");div.className="st";div.textContent="🏢 "+st.storey;
 const cb=document.createElement("input");cb.type="checkbox";cb.checked=true;
 cb.onchange=()=>{byStorey[st.storey].forEach(m=>m.visible=cb.checked);
  div.nextSibling&&(div.nextSibling.querySelectorAll("input").forEach(i=>i.checked=cb.checked));};
 div.prepend(cb);treeBody.appendChild(div);
 const box=document.createElement("div");
 for(const[cat,n]of Object.entries(st.cats)){
  const l=document.createElement("label");
  l.innerHTML="<input type=checkbox checked data-cat=\""+cat+"\" data-st=\""+st.storey+"\"> "+cat+" <span class=n>"+n+"</span>";
  box.appendChild(l);}
 treeBody.appendChild(box);}
treeBody.addEventListener("change",e=>{const t=e.target;
 if(t.dataset&&t.dataset.cat){const on=t.checked;
  meshes.filter(m=>m.userData.cat===t.dataset.cat&&m.userData.lv===t.dataset.st)
   .forEach(m=>m.visible=on);}});
$("q").addEventListener("input",e=>{const v=e.target.value.toLowerCase();
 treeBody.querySelectorAll("label").forEach(l=>{
  l.style.display=l.textContent.toLowerCase().includes(v)?"":"none";});});
$("q").addEventListener("keydown",e=>{if(e.key==="Enter"){const v=e.target.value.toLowerCase();
  const hit=meshes.find(m=>m.userData.nm.toLowerCase().includes(v));
  if(hit){const c=new T.Box3().setFromObject(hit).getCenter(new T.Vector3());
   setMode("orbit");flyTo(c.clone().add(new T.Vector3(3,2,3)),c);select(hit);
   toast("Enfoque: "+hit.userData.nm);}}});
/* ── zonas (espacios) ── */
for(const z of META.zones){const b=document.createElement("button");
 b.textContent="➤ "+z[0];b.onclick=()=>{activateSpace(z[0],z[4]||[]);
  if(mode==="measure")setMode("orbit");
  const p=new T.Vector3(z[2][0]-cxM,z[2][1],-z[2][2]+cyM);
  const lk=new T.Vector3(z[3][0]-cxM,z[3][1],-z[3][2]+cyM);
  flyTo(p,lk);toast(activeSpaceViews.length>=2?"Vuelo a "+z[0]+" · puedes iniciar Recorrer esquinas":"Vuelo a "+z[0]+" · sin estaciones interiores");};$("zones").appendChild(b);}
/* ── medición ── */
let measPts=[],measLine=null,measLab=null;
const measMat=new T.LineBasicMaterial({color:0xffd166});
function makeLabel(txt){const c=document.createElement("canvas");c.width=256;c.height=64;
 const g=c.getContext("2d");g.fillStyle="rgba(10,18,26,.9)";
 g.beginPath();if(g.roundRect)g.roundRect(8,8,240,48,12);else g.rect(8,8,240,48);g.fill();
 g.fillStyle="#ffd166";g.font="bold 26px system-ui";g.textAlign="center";g.fillText(txt,128,42);
 const sp=new T.Sprite(new T.SpriteMaterial({map:new T.CanvasTexture(c),depthWrite:false}));
 sp.scale.set(2.1,0.53,1);return sp;}
function clearMeas(){measPts=[];
 if(measLine){S.remove(measLine);measLine.geometry.dispose();measLine=null;}
 if(measLab){S.remove(measLab);measLab=null;}}
function measClick(e){const m=new T.Vector2(e.clientX/innerWidth*2-1,-(e.clientY/innerHeight)*2+1);
 ray.setFromCamera(m,cam);ray.far=120;const h=ray.intersectObjects(meshes,false);ray.far=0.5;
 if(!h.length)return;
 if(measPts.length>=2)clearMeas();
 measPts.push(h[0].point.clone());
 const mk=new T.Mesh(new T.SphereGeometry(0.05),new T.MeshBasicMaterial({color:0xffd166}));
 mk.position.copy(h[0].point);S.add(mk);measPts[measPts.length-1].mk=mk;
 if(measPts.length===2){const d=measPts[0].distanceTo(measPts[1]);
  const g=new T.BufferGeometry().setFromPoints(measPts);
  measLine=new T.Line(g,measMat);S.add(measLine);
  measLab=makeLabel(d.toFixed(2)+" m");
  measLab.position.copy(measPts[0]).lerp(measPts[1],0.5).add(new T.Vector3(0,0.3,0));S.add(measLab);
  toast("Distancia: "+d.toFixed(3)+" m");}}
setInterval(()=>{if(measPts.length>2||measPts.some(p=>!p.mk))return;},99999);
/* ── sensores IoT (gemelo digital) ── */
const sns=[],teleC=$("tele"),teleG=teleC.getContext("2d");
let teleSensor=null,teleHist=[],teleTimer=null;
const SICON={TEMPERATURA:"🌡️",CO2:"🫁",OCUPACION:"👥",HUMEDAD:"💧",ENERGIA:"⚡"};
for(const sn of META.sensors){const p=new T.Vector3(sn.pos[0],sn.pos[1],-sn.pos[2]);
 p.applyMatrix4?0:0;const world=p.clone().applyMatrix4?p.clone():p;
 const w=new T.Vector3(sn.pos[0],sn.pos[1],-sn.pos[2]);G.localToWorld?0:0;
 const wp=new T.Vector3();wp.set(sn.pos[0],sn.pos[1],-sn.pos[2]).applyMatrix4(G.matrixWorld);
 const ball=new T.Mesh(new T.SphereGeometry(0.09,16,12),
  new T.MeshBasicMaterial({color:sn.kind==="TEMPERATURA"?0xff8844:sn.kind==="CO2"?0x88ccff:0xaaffaa}));
 ball.position.copy(wp);ball.userData.sensor=sn;S.add(ball);sns.push(ball);}
cv.addEventListener("click",e=>{if(mode!=="orbit"&&mode!=="measure")return;});
function pickSensor(e){const m=new T.Vector2(e.clientX/innerWidth*2-1,-(e.clientY/innerHeight)*2+1);
 ray.setFromCamera(m,cam);const h=ray.intersectObjects(sns,false);
 if(h.length){teleSensor=h[0].object.userData.sensor;teleHist=[];
  $("props").style.display="block";
  $("pt").textContent=(SICON[teleSensor.kind]||"📡")+" "+teleSensor.name;
  $("ps").textContent=teleSensor.storey+" · "+teleSensor.space+" · unidad: "+teleSensor.unit;
  $("pb").innerHTML="<h5>Pset_DigitalTwin</h5><table>"+
   "<tr><td class=k>SensorID</td><td>SNS-"+teleSensor.name.length+"A4F</td></tr>"+
   "<tr><td class=k>Protocolo</td><td>MQTT</td></tr>"+
   "<tr><td class=k>Intervalo</td><td>30 s</td></tr></table>";
  $("tele").style.display="block";clearInterval(teleTimer);
  teleTimer=setInterval(teleTick,700);teleTick();}}
cv.addEventListener("click",e=>{if(mode==="orbit")pickSensor(e);});
function teleTick(){if(!teleSensor)return;
 const sn=teleSensor,amp=(sn.hi-sn.lo)*0.06;
 const val=sn.base+Math.sin(Date.now()/4000)*amp*2+(Math.random()-0.5)*amp;
 teleHist.push(val);if(teleHist.length>40)teleHist.shift();
 $("teleInfo").textContent="Lectura actual: "+val.toFixed(1)+" "+sn.unit+
  "  ·  rango ["+sn.lo+" – "+sn.hi+"]";
 teleG.fillStyle="#0a1118";teleG.fillRect(0,0,252,90);
 const lo=Math.min(sn.lo,...teleHist),hi=Math.max(sn.hi,...teleHist);
 teleG.strokeStyle="#2a4a66";teleG.beginPath();
 for(let i=1;i<5;i++){teleG.moveTo(0,i*18);teleG.lineTo(252,i*18);}teleG.stroke();
 teleG.strokeStyle="#ffd166";teleG.lineWidth=2;teleG.beginPath();
 teleHist.forEach((v,i)=>{const x=i/(39)*248+2,y=85-((v-lo)/(hi-lo||1))*80;
  i?teleG.lineTo(x,y):teleG.moveTo(x,y);});teleG.stroke();}
/* ── mini-mapa ── */
const mm=$("mm"),mg=mm.getContext("2d");
const mmTabs=$("mmtabs");let mmLv=META.storeys[0].name;
for(const s of META.storeys){const b=document.createElement("button");
 b.textContent=s.name.split(" ").map(w=>w[0]).join("").slice(0,2).toUpperCase();
 b.title=s.name;b.className=s.name===mmLv?"on":"";
 b.onclick=()=>{mmLv=s.name;mmTabs.querySelectorAll("button").forEach(x=>x.classList.toggle("on",x===b));drawMM();};
 mmTabs.appendChild(b);}
const mmX=x=>(x-minX)/RNGX*200,mmY=y=>(y-planMinY)/RNGY*240;
const v3=new T.Vector3();
function drawMM(){mg.fillStyle="#0b1118";mg.fillRect(0,0,200,240);
 mg.fillStyle="rgba(150,190,220,.55)";
 for(const m of walls){if(m.userData.lv!==mmLv||!m.visible)continue;
  const p=m.geometry.attributes.position;mg.beginPath();let any=false;
  for(let i=0;i<p.count;i+=3){let y0=1e9,y1=-1e9;const px=[],pz=[];
   for(let j=0;j<3;j++){v3.fromBufferAttribute(p,i+j).applyMatrix4(m.matrixWorld);
    y0=Math.min(y0,v3.y);y1=Math.max(y1,v3.y);px.push(v3.x+cxM);pz.push(-v3.z+cyM);}
   const f=(FLOORS[mmLv]||0);
   if(y1<f+0.3||y0>f+2.2)continue;any=true;
   mg.moveTo(mmX(px[0]),mmY(pz[0]));mg.lineTo(mmX(px[1]),mmY(pz[1]));mg.lineTo(mmX(px[2]),mmY(pz[2]));}
  if(any)mg.fill();}
 for(const sn of META.sensors){if(sn.storey!==mmLv)continue;
  mg.fillStyle="#ffaa55";mg.beginPath();mg.arc(mmX(sn.pos[0]),mmY(sn.pos[2]),3,0,7);mg.fill();}
 if(mode==="walk"){mg.save();mg.translate(mmX(wpos.x+cxM),mmY(wpos.z* -1+cyM));mg.rotate(-yaw+Math.PI);
  mg.fillStyle="#ffd166";mg.beginPath();mg.moveTo(0,-7);mg.lineTo(4.5,5);mg.lineTo(-4.5,5);mg.closePath();mg.fill();mg.restore();}}
mm.addEventListener("click",e=>{const r=mm.getBoundingClientRect();
 const lx=(e.clientX-r.left)/200*RNGX+minX,ly=(e.clientY-r.top)/240*RNGY+minY;
 if(mode==="walk"){wpos.set(lx-cxM,FLOORS[mmLv]+1.65,-ly+cyM);toast("Teletransporte ✦");}
 else{tgt.set(lx-cxM,(FLOORS[mmLv]||0)+1.2,-ly+cyM);radius=Math.max(3,radius);}});
$("bFit").onclick=()=>{setMode("orbit");
 tgt.set(0,(minY+maxY)/2,0);radius=Math.max(RNGX,RNGY)*1.4+6;phi=1.05;theta=0.65;updFov();toast("Vista ajustada");};
$("bHelp").onclick=()=>$("help").style.display="flex";
/* info en recorrido (mira central) */
let lastInfo=0;
/* bucle principal */
const clock=new T.Clock();
function loop(){requestAnimationFrame(loop);
 const dt=Math.min(clock.getDelta(),0.05),now=performance.now();
 if(mode==="orbit"){updFov();
  if(fly){const k=Math.min(1,(now-fly.t0)/fly.d),s=k*k*(3-2*k);
   tgt.lerpVectors(fly.o0,fly.o1,s);
   if(k===1){const d=fly.lk.clone().sub(fly.o1);radius=Math.max(2.5,Math.min(12,d.length()*1.9));
    theta=Math.atan2(d.x,d.z);phi=Math.max(0.3,Math.min(1.35,Math.acos(d.y/(d.length()||1))));fly=null;updFov();}}
  cam.position.set(tgt.x+radius*Math.sin(phi)*Math.sin(theta),tgt.y+radius*Math.cos(phi),tgt.z+radius*Math.sin(phi)*Math.cos(theta));
  cam.lookAt(tgt);}
 else if(mode==="walk"||mode==="measure"){if(fly){const k=Math.min(1,(now-fly.t0)/fly.d),s=k*k*(3-2*k);
   wpos.lerpVectors(fly.p0,fly.p1,s);yaw=angLerp(fly.y0,fly.y1,s);pitch=fly.p0a+(fly.p1a-fly.p0a)*s;
   if(k===1)fly=null;}
  else walkStep(dt);
  cam.position.copy(wpos);cam.rotation.order="YXZ";cam.rotation.set(pitch,yaw,0);
  if(now-lastInfo>250){lastInfo=now;ray.setFromCamera(new T.Vector2(0,0),cam);ray.far=8;
   const h=ray.intersectObjects(meshes,false);ray.far=0.5;
   if(h.length){const u=h[0].object.userData;
    if(!selMesh)$("ps")&&0;}}
  if(now-(drawMM.t||0)>400){drawMM.t=now;drawMM();}}
 for(let i=0;i<sns.length;i++){const b=sns[i],k=1+0.35*Math.sin(now/300+i*1.7);b.scale.setScalar(k);}
 R.render(S,cam);}
addEventListener("resize",()=>{cam.aspect=innerWidth/innerHeight;cam.updateProjectionMatrix();R.setSize(innerWidth,innerHeight);});
drawMM();updFov();loop();
</script></body></html>"""

# ══════════════════════════════════════════════════════════════════
# 8 · MAIN — CLI del pipeline completo
# ══════════════════════════════════════════════════════════════════
def _script_json(value) -> str:
    serialized = json.dumps(value, separators=(",", ":"), ensure_ascii=False)
    return (serialized.replace("&", "\\u0026").replace("<", "\\u003c")
            .replace(">", "\\u003e").replace("\u2028", "\\u2028")
            .replace("\u2029", "\\u2029"))


def render_viewer_html(geo, meta, title: str) -> str:
    html = (VIEWER_HEAD + VIEWER_LOGIC_1 + VIEWER_LOGIC_2)
    three_js = (Path(__file__).parent / "vendor" / "three-r128.min.js").read_text(encoding="utf-8")
    html = html.replace("__TITLE__", escape_html(title, quote=True))
    html = html.replace("__THREE_JS__", three_js)
    html = html.replace("__GEO__", _script_json(geo))
    html = html.replace("__META__", _script_json(meta))
    return html

def main(argv=None):
    ap = argparse.ArgumentParser(description=APP_NAME + " — DXF → IFC4 + gemelo digital + visor BIM")
    ap.add_argument("dxf", help="Archivo DXF de entrada")
    ap.add_argument("--out", default="modelo_bim", help="Prefijo de salida (sin extensión)")
    ap.add_argument("--title", default="Proyecto BIM", help="Nombre del proyecto")
    ap.add_argument("--author", default="BIM Pro")
    ap.add_argument("--org", default="Estudio")
    ap.add_argument("--no-twin", action="store_true", help="Mantener omisión de sensores IoT")
    ap.add_argument("--twin-sensors", action="store_true", help="Generar sensores IoT virtuales")
    ap.add_argument("--viewer-only", action="store_true", help="Solo generar el visor HTML")
    args = ap.parse_args(argv)

    src = Path(args.dxf)
    if not src.exists():
        log.error("No existe el archivo: %s", src)
        sys.exit(1)

    import ezdxf
    log.info("Leyendo %s …", src)
    doc = ezdxf.readfile(str(src))
    storeys = storeys_from_dxf(doc, default_storeys())
    recs = extract_meshes(doc, DEFAULT_RULES, storeys)
    if not recs:
        log.error("No se extrajo geometría. Revisa las reglas de capas en DEFAULT_RULES.")
        sys.exit(1)

    geo, meta = build_viewer_payload(recs, storeys, [], args.title)
    ifc_info = {}
    if not args.viewer_only:
        try:
            ifc_info = build_ifc(
                recs,
                storeys,
                args.title,
                args.author,
                args.org,
                args.out + ".ifc",
                twin=args.twin_sensors and not args.no_twin,
            )
            meta["sensors"] = ifc_info.get("sensors", [])
            geo, meta = build_viewer_payload(recs, storeys, meta["sensors"], args.title)
        except ImportError:
            log.warning("ifcopenshell no instalado — se omite el IFC (pip install ifcopenshell)")
        except Exception as ex:
            log.exception("Fallo al generar IFC: %s", ex)

    html = render_viewer_html(geo, meta, args.title)
    out_html = args.out + " · Visor BIM Pro.html"
    Path(out_html).write_text(html, encoding="utf-8")
    log.info("Visor escrito: %s (%.1f KB)", out_html, len(html) / 1024)
    log.info("Listo ✦")

if __name__ == "__main__":
    main()
