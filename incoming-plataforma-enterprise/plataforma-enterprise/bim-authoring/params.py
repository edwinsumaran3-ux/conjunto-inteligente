"""Motor paramétrico: tipos/familias con restricciones y regeneración dependiente."""
from dataclasses import dataclass, field
from typing import Callable

@dataclass
class Parameter:
    name: str
    value: float
    min_v: float = 0.0
    max_v: float = 1e9
    read_only: bool = False          # parámetro de informe (ej. área)

@dataclass
class FamilyType:
    """Familia paramétrica: cada dimensión deriva de otros parámetros."""
    name: str
    params: dict[str, Parameter]
    rules: dict[str, Callable[[dict], float]] = field(default_factory=dict)

    def set(self, name: str, value: float) -> None:
        p = self.params[name]
        assert not p.read_only, f"{name} es de solo lectura"
        if not (p.min_v <= value <= p.max_v):
            raise ValueError(f"{name}={value} fuera de [{p.min_v},{p.max_v}]")
        p.value = value
        self._regenerate()

    def _regenerate(self) -> None:
        vals = {k: p.value for k, p in self.params.items()}
        for target, rule in self.rules.items():
            self.params[target].value = rule(vals)

def wall_family(length: float, height: float, thickness: float = 0.15) -> FamilyType:
    f = FamilyType("Wall", {
        "Length": Parameter("Length", length, 0.1, 50),
        "Height": Parameter("Height", height, 0.1, 10),
        "Thickness": Parameter("Thickness", thickness, 0.05, 1.0),
        "Area": Parameter("Area", 0, read_only=True),
        "Volume": Parameter("Volume", 0, read_only=True),
    }, {
        "Area": lambda v: v["Length"] * v["Height"],
        "Volume": lambda v: v["Length"] * v["Height"] * v["Thickness"],
    })
    f._regenerate()
    return f
