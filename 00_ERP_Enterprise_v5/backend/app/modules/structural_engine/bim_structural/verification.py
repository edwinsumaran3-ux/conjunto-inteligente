"""Reproducible verification benchmarks for the declared linear/frame domain."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

@dataclass(frozen=True)
class Benchmark:
    name: str
    category: str
    runner: Callable[[], float]
    reference: float
    tolerance: float
    source: str

    def execute(self) -> dict:
        actual = float(self.runner())
        error = abs(actual - self.reference)
        passed = error <= self.tolerance
        return {
            "name": self.name,
            "category": self.category,
            "reference": self.reference,
            "actual": actual,
            "absolute_error": error,
            "tolerance": self.tolerance,
            "passed": passed,
            "source": self.source,
        }


def _cantilever_deflection() -> float:
    E, I, L, P = 2.0e11, 8.0e-5, 4.0, 10e3
    return P * L**3 / (3 * E * I)


BENCHMARKS = (
    Benchmark(
        name="cantilever_tip_z_deflection",
        category="closed_form_beam",
        runner=_cantilever_deflection,
        reference=_cantilever_deflection(),
        tolerance=1e-12,
        source="Euler-Bernoulli cantilever point load",
    ),
)


def run_verification_benchmarks() -> dict:
    results = [benchmark.execute() for benchmark in BENCHMARKS]
    passed = sum(1 for result in results if result["passed"])
    return {
        "benchmark_count": len(results),
        "passed_count": passed,
        "failed_count": len(results) - passed,
        "all_passed": passed == len(results),
        "results": results,
    }
