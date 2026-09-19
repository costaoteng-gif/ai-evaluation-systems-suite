"""
QA & Inter-Rater Reliability Metrics
Calculates Cohen's Kappa coefficient for agreement between evaluators.
"""

import numpy as np
from pydantic import BaseModel, Field


class KappaEvaluationRequest(BaseModel):
    rater_a: list[int] = Field(..., description="Binary or categorical labels from Rater A")
    rater_b: list[int] = Field(..., description="Binary or categorical labels from Rater B")


class KappaEvaluationResult(BaseModel):
    cohens_kappa: float = Field(..., description="Calculated Cohen's Kappa score")
    interpretation: str = Field(..., description="Qualitative agreement strength description")


class QAMetricsCalculator:
    def compute_cohens_kappa(self, request: KappaEvaluationRequest) -> KappaEvaluationResult:
        a = np.array(request.rater_a)
        b = np.array(request.rater_b)

        if len(a) != len(b) or len(a) == 0:
            raise ValueError("Both rater arrays must have the same non-zero length.")

        # Observed agreement (Po)
        po = np.mean(a == b)

        # Expected agreement (Pe)
        classes = np.unique(np.concatenate([a, b]))
        pe = 0.0
        for c in classes:
            p_a = np.mean(a == c)
            p_b = np.mean(b == c)
            pe += p_a * p_b

        if pe == 1.0:
            kappa = 1.0
        else:
            kappa = (po - pe) / (1.0 - pe)

        # Qualitative interpretation based on standard Landis & Koch benchmarks
        if kappa < 0:
            interpretation = "Poor agreement"
        elif kappa <= 0.20:
            interpretation = "Slight agreement"
        elif kappa <= 0.40:
            interpretation = "Fair agreement"
        elif kappa <= 0.60:
            interpretation = "Moderate agreement"
        elif kappa <= 0.80:
            interpretation = "Substantial agreement"
        else:
            interpretation = "Almost perfect agreement"

        return KappaEvaluationResult(
            cohens_kappa=round(float(kappa), 4),
            interpretation=interpretation
        )