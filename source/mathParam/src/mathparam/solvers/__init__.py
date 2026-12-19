"""Numeric adapters shared by all mathParam entry points.

Source classification, papers and licence notes are indexed in
``resources/ALGORITHM-SOURCES.md``.
"""
from .planning import Method, prepare
from .scipy_adapter import Outcome, solve

__all__ = ["Method", "Outcome", "prepare", "solve"]
