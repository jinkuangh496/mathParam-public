"""Use the PY880 business logger in desktop sessions and the host logger in libraries."""
import logging
import sys


def get_logger(name: str) -> logging.Logger:
    # Importing Tk just to initialize a script or SDK logger would bind a GUI dependency.
    # The desktop entry configures PY880 before importing any business modules.
    for module in ("py880.form_runtime.business_logging", "__py880.form_runtime.business_logging"):
        api = sys.modules.get(module)
        if api is not None:
            return api.get_logger(name)
    return logging.getLogger(name)
