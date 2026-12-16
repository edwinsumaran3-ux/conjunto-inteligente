"""SLO verificados: disponibilidad 99.9%, latencia p95 < 400ms, errores < 1%."""
from dataclasses import dataclass

@dataclass
class SLOReport:
    availability: float
    p95_latency_ms: float
    error_rate: float
    burn_rate: float

SLO_TARGETS = {"availability": 0.999, "p95_latency_ms": 400.0, "error_rate": 0.01}

def slo_report(uptime_s: float, total_s: float, latencies_ms: list[float],
               errors: int, requests: int) -> SLOReport:
    avail = uptime_s / max(total_s, 1e-9)
    p95 = sorted(latencies_ms)[int(0.95 * len(latencies_ms))] if latencies_ms else 0.0
    err = errors / max(requests, 1)
    budget = 1 - SLO_TARGETS["availability"]
    burn = (1 - avail) / max(budget, 1e-9)
    return SLOReport(avail, p95, err, burn)

def alerting(report: SLOReport) -> list[str]:
    alerts = []
    if report.availability < SLO_TARGETS["availability"]:
        alerts.append("SLOAvailabilityBurn")
    if report.p95_latency_ms > SLO_TARGETS["p95_latency_ms"]:
        alerts.append("HighLatencyP95")
    if report.error_rate > SLO_TARGETS["error_rate"]:
        alerts.append("ErrorBudgetBurn")
    return alerts
