"""bim_structural — motor de análisis estructural lineal de pórticos espaciales."""
from .combinations import ComboDef, build_combinations, envelope_member, nsr10_strength_combinations
from .model import LoadCase, Material, Member, Model, ModelError, Node, Section, Support
from .solver import CaseResult, MechanismError, Solver, combine

__version__ = "0.1.0"
__all__ = [
    "ComboDef", "build_combinations", "envelope_member", "nsr10_strength_combinations",
    "LoadCase", "Material", "Member", "Model", "ModelError", "Node", "Section", "Support",
    "CaseResult", "MechanismError", "Solver", "combine",
]
