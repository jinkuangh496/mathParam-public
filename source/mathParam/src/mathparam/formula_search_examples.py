"""Built-in datasets for the formula-search window."""
import math


def _rows(xs, function):
    return [[float(x), float(function(x))] for x in xs]


FORMULA_EXAMPLES = (
    dict(key="linear", label_key="fs_example_linear", hint_key="fs_example_linear_hint",
         headers=("x", "y"), rows=_rows(range(12), lambda x: 2 * x + 3)),
    dict(key="quadratic", label_key="fs_example_quadratic", hint_key="fs_example_quadratic_hint",
         headers=("x", "y"), rows=_rows(range(-5, 7), lambda x: 0.5 * x * x - 2 * x + 1)),
    dict(key="exponential", label_key="fs_example_exponential", hint_key="fs_example_exponential_hint",
         headers=("x", "y"), rows=_rows([0.5 * i for i in range(9)],
                                        lambda x: 2.5 * math.exp(-0.7 * x) + 1.2)),
    dict(key="logarithm", label_key="fs_example_logarithm", hint_key="fs_example_logarithm_hint",
         headers=("x", "y"), rows=_rows([0.5 + 0.5 * i for i in range(10)],
                                        lambda x: 3 * math.log(x) - 1)),
    dict(key="sine", label_key="fs_example_sine", hint_key="fs_example_sine_hint",
         headers=("x", "y"), rows=_rows([0.25 * i for i in range(17)],
                                        lambda x: 1.5 * math.sin(2 * x) + 0.5)),
    dict(key="power", label_key="fs_example_power", hint_key="fs_example_power_hint",
         headers=("x", "y"), rows=_rows([0.5 + 0.5 * i for i in range(10)],
                                        lambda x: 2.4 * x ** 1.7 - 0.3)),
    dict(key="reciprocal", label_key="fs_example_reciprocal", hint_key="fs_example_reciprocal_hint",
         headers=("x", "y"), rows=_rows([0.5 + 0.5 * i for i in range(8)],
                                        lambda x: 4 / (x + 1) + 2)),
)
