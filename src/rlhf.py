"""
RLHF Preference Ranking Engine
Implements Bradley-Terry pairwise comparison model using Maximum Likelihood Estimation.
"""

from typing import List, Dict, Tuple
import numpy as np
from scipy.optimize import minimize
from pydantic import BaseModel, Field


class ComparisonPair(BaseModel):
    model_a: str = Field(..., description="Identifier for Model A")
    model_b: str = Field(..., description="Identifier for Model B")
    winner: str = Field(..., description="The winning model identifier ('model_a' or 'model_b' or 'tie')")


class BradleyTerryEngine:
    def __init__(self, comparisons: List[ComparisonPair]):
        self.comparisons = comparisons
        self.models = sorted(list(set(
            [c.model_a for c in comparisons] + [c.model_b for c in comparisons]
        )))
        self.model_to_idx = {model: i for i, model in enumerate(self.models)}

    def compute_ratings(self) -> Dict[str, float]:
        n_models = len(self.models)
        if n_models < 2:
            return {m: 1000.0 for m in self.models}

        # Build win-loss matrix
        wins = np.zeros((n_models, n_models))
        for comp in self.comparisons:
            if comp.winner == comp.model_a:
                wins[self.model_to_idx[comp.model_a], self.model_to_idx[comp.model_b]] += 1.0
            elif comp.winner == comp.model_b:
                wins[self.model_to_idx[comp.model_b], self.model_to_idx[comp.model_a]] += 1.0
            elif comp.winner == "tie":
                wins[self.model_to_idx[comp.model_a], self.model_to_idx[comp.model_b]] += 0.5
                wins[self.model_to_idx[comp.model_b], self.model_to_idx[comp.model_a]] += 0.5

        def negative_log_likelihood(params: np.ndarray) -> float:
            ratings = np.exp(params)
            nll = 0.0
            for i in range(n_models):
                for j in range(n_models):
                    if i != j and wins[i, j] > 0:
                        p_ij = ratings[i] / (ratings[i] + ratings[j])
                        nll -= wins[i, j] * np.log(max(p_ij, 1e-12))
            return nll

        initial_params = np.zeros(n_models)
        result = minimize(negative_log_likelihood, initial_params, method='L-BFGS-B')
        
        raw_ratings = np.exp(result.x)
        # Normalize around a baseline of 1000
        normalized = (raw_ratings / np.mean(raw_ratings)) * 1000.0
        
        return {self.models[i]: float(normalized[i]) for i in range(n_models)}