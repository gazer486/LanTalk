"""하드웨어와 무관한 float PCM 레벨 계산."""
import math
import numpy as np


def measure(samples):
    data = np.asarray(samples, dtype=np.float64)
    if data.size == 0:
        return {"rms": 0.0, "peak": 0.0, "dbfs": -120.0, "peak_dbfs": -120.0}
    data = np.nan_to_num(data, nan=0.0, posinf=0.0, neginf=0.0)
    rms = float(np.sqrt(np.mean(data * data)))
    peak = float(np.max(np.abs(data)))
    def db(value):
        return max(-120.0, 20 * math.log10(value)) if value > 0 else -120.0
    return {"rms": rms, "peak": peak, "dbfs": db(rms), "peak_dbfs": db(peak)}
