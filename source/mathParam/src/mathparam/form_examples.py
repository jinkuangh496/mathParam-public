"""Curated examples and localized guides shared by auxiliary designer forms."""
from .examples import SAMPLES, teaching_sample
from .keyword_help import explain_selection

_BY_KEY = {row[0]: index for index, row in enumerate(SAMPLES)}

FORM_EXAMPLES = {
    "workspace": tuple(_BY_KEY[key] for key in (
        "example_fit", "sample_drift", "sample_weighted", "sample_batches",
        "sample_staged", "sample_batch_params",
    )),
    "experiment": tuple(_BY_KEY[key] for key in (
        "example_fit", "sample_weighted", "sample_batch_params", "sample_staged",
        "sample_batches", "sample_permutation", "sample_mixed_de",
    )),
    "wizard": tuple(_BY_KEY[key] for key in (
        "example_fit", "noisy_fit", "example_solve", "maximize",
        "example_minimize", "sample_batch_params",
    )),
}

_HELP_KEYS = {
    "workspace": "workspace_examples_help",
    "experiment": "experiment_examples_help",
    "wizard": "wizard_examples_help",
}


def options(kind, translate, *, include_current=False):
    """Return dropdown labels for a form and the corresponding sample indices."""
    indexes = FORM_EXAMPLES[kind]
    labels = [translate(SAMPLES[index][0]) for index in indexes]
    if include_current:
        return [translate("form_current_model"), *labels], indexes
    return labels, indexes


def source(index, language="en_US"):
    """Return the commented script loaded into auxiliary forms.

    The default remains canonical English for existing callers. Passing the
    current UI language selects the matching teaching annotations without
    changing model code, task or algorithm identifiers.
    """
    if index not in _BY_KEY.values():
        raise KeyError(index)
    return teaching_sample(index, language)[1]


def preview(index, translate, language):
    """Explain one selected example in the user's UI language."""
    if index is None:
        return translate("form_example_hint")
    label = translate(SAMPLES[index][0])
    script = source(index, language)
    explanation = explain_selection(script, language)
    blocks = [label, translate("form_example_hint"), script]
    if explanation:
        blocks.append(explanation)
    return "\n\n".join(blocks)


def guide(kind, translate, language, index=None):
    """Return the full form guide, optionally with the selected example explained."""
    text = translate(_HELP_KEYS[kind])
    if index is None:
        return text
    return "\n\n".join((text, preview(index, translate, language)))
