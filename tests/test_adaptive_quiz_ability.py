"""Tests for the pure Bayesian ability estimator in adaptive quiz."""

import math
from itertools import pairwise

from src.agents.adaptive_quiz import estimate_bayesian_ability


class TestEstimateBayesianAbility:
    def test_no_attempts_returns_prior_unchanged(self):
        ability, uncertainty = estimate_bayesian_ability(
            0,
            0,
            prior_ability=1.25,
            prior_uncertainty=2.5,
        )

        assert ability == 1.25
        assert uncertainty == 2.5

    def test_no_attempts_returns_default_prior_unchanged(self):
        assert estimate_bayesian_ability(0, 0) == (0.0, 3.0)

    def test_majority_correct_raises_ability_above_prior(self):
        prior_ability = 0.0

        ability, _ = estimate_bayesian_ability(
            correct_count=8,
            total_count=10,
            prior_ability=prior_ability,
        )

        assert ability > prior_ability

    def test_majority_wrong_lowers_ability_below_prior(self):
        prior_ability = 0.0

        ability, _ = estimate_bayesian_ability(
            correct_count=2,
            total_count=10,
            prior_ability=prior_ability,
        )

        assert ability < prior_ability

    def test_uncertainty_strictly_decreases_with_total_count(self):
        uncertainties = [
            estimate_bayesian_ability(
                correct_count=total // 2,
                total_count=total,
            )[1]
            for total in (1, 2, 5, 10, 100)
        ]

        for previous, current in pairwise(uncertainties):
            assert current < previous

    def test_all_correct_with_large_total_is_finite(self):
        ability, uncertainty = estimate_bayesian_ability(
            correct_count=10_000,
            total_count=10_000,
        )

        assert math.isfinite(ability)
        assert math.isfinite(uncertainty)

    def test_all_wrong_with_large_total_is_finite(self):
        ability, uncertainty = estimate_bayesian_ability(
            correct_count=0,
            total_count=10_000,
        )

        assert math.isfinite(ability)
        assert math.isfinite(uncertainty)

    def test_all_correct_ability_is_above_all_wrong_ability(self):
        all_correct, _ = estimate_bayesian_ability(10_000, 10_000)
        all_wrong, _ = estimate_bayesian_ability(0, 10_000)

        assert all_correct > all_wrong
