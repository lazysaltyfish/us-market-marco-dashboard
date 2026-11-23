"""Validation engine (gates G1-G8 and landmarks L01-L35)."""

from tracker.validation.landmarks import LANDMARKS, evaluate_landmarks
from tracker.validation.validator import ValidationReport, run_validation

__all__ = ["LANDMARKS", "ValidationReport", "evaluate_landmarks", "run_validation"]
