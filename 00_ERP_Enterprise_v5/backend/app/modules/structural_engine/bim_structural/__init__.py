"""bim_structural — motor de análisis estructural lineal de pórticos espaciales."""
from .combinations import ComboDef, build_combinations, envelope_member, nsr10_strength_combinations
from .model import LoadCase, Material, Member, Model, ModelError, Node, Section, Support
from .solver import CaseResult, MechanismError, Solver, combine
from .verification import BENCHMARKS, run_verification_benchmarks

__version__ = "1.1.0"
__all__ = [
    "ComboDef", "build_combinations", "envelope_member", "nsr10_strength_combinations",
    "LoadCase", "Material", "Member", "Model", "ModelError", "Node", "Section", "Support",
    "CaseResult", "MechanismError", "Solver", "combine",
    "BENCHMARKS", "run_verification_benchmarks",
]
