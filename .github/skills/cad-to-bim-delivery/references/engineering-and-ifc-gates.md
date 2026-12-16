# Engineering and IFC review gates

## Engineering gate

- Identify the responsible licensed architect, structural engineer, and each required MEP/civil/fire/site professional under the confirmed jurisdiction.
- Require signed/approved source documents and project criteria before converting a line or block into a design fact.
- Structural analysis, member sizing, reinforcement, stability, foundations, electrical loads/protection, water and drainage sizing, gas piping, HVAC sizing, fire protection, accessibility, and code compliance remain professional responsibilities.
- Agents may compare, catalogue, flag, and prepare alternatives for review. They do not calculate, choose, approve, or certify those designs.
- An illustrative model, demo, AI inference, geometric fit, clash-free view, or IFC schema check is not engineering validation.

## IFC gate

For an actual exported IFC, record:

- Input/output identity, authoring tool/version, IFC schema/version as read from the file, units, georeferencing/placements if present, buildings/storeys/spaces, and object counts.
- Required entity and property checks against an approved project-specific information requirement; do not invent the requirement.
- GlobalId presence/uniqueness, spatial containment, source/revision provenance, and explicit treatment of unsupported or omitted entities.
- Clash/coordination checks only when a configured tool ran them; include settings and limitations.
- Discipline professional review status and exact unresolved blockers.

Use `pass`, `fail`, `not-run`, or `blocked` per check. Do not transform `not-run` into `pass`. An IFC can be syntactically valid and still be incomplete, dimensionally wrong, unsafe, or unsuitable for construction.
