"""Reusable domain handling for portable derivative-free optimizers.

The package depends only on NumPy and a caller-provided NumPy Generator.
It deliberately keeps bound presence, initial-value presence, integer flags,
and physical scales separate.
"""

from .spec import ParameterSpec, DomainSpec
from .initialize import sample_domain
from .repair import repair_population, project_linear
from .scale import AdaptiveScale
from .restart import RestartController
from .local import bfgs_polish

__all__ = [
    "ParameterSpec",
    "DomainSpec",
    "sample_domain",
    "repair_population",
    "project_linear",
    "AdaptiveScale",
    "RestartController",
    "bfgs_polish",
]
