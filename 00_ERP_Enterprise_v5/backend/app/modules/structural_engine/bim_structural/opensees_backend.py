"""Optional OpenSeesPy backend for independent nonlinear/dynamic cross-checks."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

try:
    import openseespy.opensees as ops
except ImportError:  # pragma: no cover - optional production dependency
    ops = None

from .model import LoadCase, Model, ModelError


@dataclass(frozen=True)
class OpenSeesResult:
    backend: str
    converged: bool
    displacements: dict
    reactions: dict
    warnings: tuple[str, ...] = ()


class OpenSeesBackend:
    def __init__(self, model: Model):
        if ops is None:
            raise ModelError("OpenSeesPy no está instalado")
        model.validate()
        self.model = model
        self.node_tags = {nid: i + 1 for i, nid in enumerate(model.nodes)}
        self.member_tags = {mid: i + 1 for i, mid in enumerate(model.members)}
        self._build()

    def _build(self) -> None:
        unsupported = [
            member.id
            for member in self.model.members.values()
            if member.releases_i or member.releases_j
        ]
        if unsupported:
            raise ModelError(
                "OpenSeesPy backend no admite liberaciones: " + ", ".join(sorted(unsupported))
            )
        ops.wipe()
        ops.model("basic", "-ndm", 3, "-ndf", 6)
        for nid, tag in self.node_tags.items():
            node = self.model.nodes[nid]
            ops.node(tag, node.x, node.y, node.z)
        for support in self.model.supports:
            tag = self.node_tags[support.node]
            ops.fix(tag, *(1 if fixed else 0 for fixed in support.fixed))
        for mid, member in self.model.members.items():
            mat = self.model.materials[member.material]
            sec = self.model.sections[member.section]
            transf_tag = self.member_tags[mid]
            ops.geomTransf("PDelta", transf_tag, 0.0, 0.0, 1.0)
            ops.element(
                "elasticBeamColumn",
                self.member_tags[mid],
                self.node_tags[member.ni],
                self.node_tags[member.nj],
                sec.A,
                mat.E,
                mat.G,
                sec.J,
                sec.Iy,
                sec.Iz,
                transf_tag,
            )

    def solve_static(
        self,
        case: LoadCase,
        *,
        nonlinear: bool = False,
    ) -> OpenSeesResult:
        self._build()
        ops.constraints("Transformation")
        ops.numberer("RCM")
        ops.system("BandGeneral")
        ops.test("NormUnbalance", 1e-8, 40)
        ops.algorithm("Newton")
        ops.integrator("LoadControl", 1.0)
        ops.analysis("Static")

        pattern_tag = 1
        ops.timeSeries("Linear", pattern_tag)
        ops.pattern("Plain", pattern_tag, pattern_tag)
        for nid, load in case.nodal.items():
            if nid not in self.node_tags:
                raise ModelError(f"OpenSees: nodo inexistente {nid}")
            ops.load(self.node_tags[nid], *[float(v) for v in load])

        try:
            code = ops.analyze(1)
        except Exception as exc:
            return OpenSeesResult(
                backend="openseespy",
                converged=False,
                displacements={},
                reactions={},
                warnings=(f"excepción OpenSees: {type(exc).__name__}: {exc}",),
            )

        converged = code == 0
        displacements = {}
        reactions = {}
        if converged:
            for nid, tag in self.node_tags.items():
                displacements[nid] = [float(v) for v in ops.nodeDisp(tag)]
            for support in self.model.supports:
                tag = self.node_tags[support.node]
                reactions[support.node] = [float(v) for v in ops.nodeReaction(tag)]
        return OpenSeesResult(
            backend="openseespy",
            converged=converged,
            displacements=displacements,
            reactions=reactions,
            warnings=(
                ("P-Delta no convergió" if nonlinear and not converged else ""),
            ) if nonlinear and not converged else (),
        )
