"""Mantenimiento predictivo: z-score móvil + umbral de anomalía por RMS."""
import numpy as np

class VibrationMonitor:
    """Anomalía en rodamientos: RMS y kurtosis sobre ventana de 256 muestras."""
    def __init__(self, window: int = 256):
        self.window = window
        self.buf: list[float] = []

    def push(self, sample: float) -> dict | None:
        self.buf.append(sample)
        if len(self.buf) < self.window:
            return None
        w = np.array(self.buf[-self.window:])
        rms = np.sqrt(np.mean(w**2))
        kurt = float(((w - w.mean())**4).mean() / (w.std()**4 + 1e-9))
        alert = rms > 2.0 * w.std() + abs(w.mean()) or kurt > 4.0
        return {"rms": round(float(rms), 3), "kurtosis": round(kurt, 2),
                "anomaly": bool(alert), "action": "orden_mantenimiento" if alert else "ok"}

def remaining_useful_life(current_mm: float, wear_rate_mm_h: float) -> float:
    """RUL simple: espesor restante / tasa de desgaste."""
    LIMIT = 2.0  # mm mínimo según fabricante
    if wear_rate_mm_h <= 0: return float("inf")
    return max(0.0, (current_mm - LIMIT) / wear_rate_mm_h)
