"""mathParam project entry. Dispatch explicit machine requests before loading Tk."""
import os
import sys
from pathlib import Path
_src = str(Path(__file__).resolve().parent)
if _src not in sys.path:
    sys.path.insert(0, _src)

if __name__ == '__main__':
    for _key in ('OPENBLAS_NUM_THREADS', 'OMP_NUM_THREADS', 'MKL_NUM_THREADS', 'BLIS_NUM_THREADS'):
        os.environ[_key] = '1'
    if sys.argv[1:] and sys.argv[1:] not in (['--py880-diagnose'], ['--smoke-test']):
        from mathparam.cli import main
        raise SystemExit(main())

from py880.form_runtime.diagnostics import install_handlers, run_ui_check
install_handlers()
if '--py880-diagnose' in sys.argv:
    try:
        from F_主窗体 import 主窗体_ui
        _diagnostic_code = run_ui_check(主窗体_ui.create_window)
    except Exception:
        sys.excepthook(*sys.exc_info())
        _diagnostic_code = 1
    raise SystemExit(_diagnostic_code)
from F_主窗体.主窗体 import 启动
if __name__ == '__main__':
    启动()
