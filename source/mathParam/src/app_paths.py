"""资源随程序打包；用户数据放在程序外可写目录。"""
from pathlib import Path
import os
import sys


def resource_path(relative):
    if hasattr(sys, '_MEIPASS'):
        root = Path(sys._MEIPASS)
    elif '__compiled__' in globals():
        root = Path(sys.modules['__main__'].__file__).resolve().parent
    else:
        root = Path(__file__).resolve().parents[1]
    return root / relative


def user_data_path(app_name='mathParam'):
    if os.name == 'nt':
        base = Path(os.environ.get('LOCALAPPDATA', str(Path.home())))
    else:
        base = Path(os.environ.get('XDG_DATA_HOME', str(Path.home() / '.local' / 'share')))
    root = base / app_name
    root.mkdir(parents=True, exist_ok=True)
    return root
