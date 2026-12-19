"""VIP developer SDK. No client is constructed when this module is imported."""
from . import DEFAULT_FE, DEFAULT_SEED, _service
from ._service import MAX_TEXT, VERSION, rejection
from .model import Diagnostic
from .logging_api import get_logger

log = get_logger(__name__)


def _denied():
    try:
        from 一机一码客户端.应用授权 import developer_allowed
        if developer_allowed():
            return None
    except Exception:
        log.exception("developer client unavailable")
    return Diagnostic("E061", detail="vip_required")


def _call(operation, payload, cancel, notify, disabled_toolboxes, **host):
    issue = _denied()
    if issue:
        log.warning("VIP required for developer request")
        if notify is not None:
            try:
                notify(dict(seq=1,event="terminal",status="rejected",fe=0))
            except Exception:
                log.exception("observer failed on rejection")
        return rejection(issue)
    return operation(payload, cancel=cancel, notify=notify, disabled_toolboxes=disabled_toolboxes, **host)


def request(payload, *, cancel=None, notify=None, disabled_toolboxes=(), trust_python=None, output_dir=None,
            allow_absolute_output=False):
    """Consent is host-only. A JSON document cannot grant permission to execute Python."""
    return _call(_service.request,payload,cancel,notify,disabled_toolboxes,trust_python=trust_python,
                 output_dir=output_dir, allow_absolute_output=allow_absolute_output)


def experiment(payload, *, cancel=None, notify=None, disabled_toolboxes=()):
    return _call(_service.experiment,payload,cancel,notify,disabled_toolboxes)


def group_fit(payload, *, cancel=None, notify=None, disabled_toolboxes=()):
    return _call(_service.group_fit,payload,cancel,notify,disabled_toolboxes)


def check(source, *, disabled_toolboxes=(), **options):
    return request(dict(version=VERSION, action="check", source=source, **options),
                   disabled_toolboxes=disabled_toolboxes)


def run(source, *, cancel=None, notify=None, disabled_toolboxes=(), trust_python=None,
        output_dir=None, **options):
    return request(dict(version=VERSION, action="run", source=source, **options),
                   output_dir=options.get("base_dir") if output_dir is None else output_dir,
                   allow_absolute_output=output_dir is None,
                   cancel=cancel, notify=notify, disabled_toolboxes=disabled_toolboxes, trust_python=trust_python)


def analyze(source, analysis, *, cancel=None, notify=None, disabled_toolboxes=(), trust_python=None, **options):
    """Compute samples or statistics at a specified point without a new fit."""
    return request(dict(version=VERSION, action="analyze", source=source, analysis=analysis, **options),
                   cancel=cancel, notify=notify, disabled_toolboxes=disabled_toolboxes, trust_python=trust_python)


def restart_from(block):
    issue = _denied()
    if issue:
        raise issue
    return _service.restart_from(block)
