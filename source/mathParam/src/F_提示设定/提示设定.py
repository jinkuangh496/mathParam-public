"""提示设定窗体。由 HintPanel 处理悬停区域的预览与保存。"""
import sys
from pathlib import Path

# 单独运行或作为模块导入时，都能静态导入 src 下的其他 F_窗体模块。
for _parent in Path(__file__).resolve().parents:
    if _parent.name == 'src':
        if str(_parent) not in sys.path: sys.path.insert(0, str(_parent))
        break

if __package__:
    from .提示设定_ui import 提示设定_UI
else:
    from 提示设定_ui import 提示设定_UI

from py880.form_runtime.business_logging import get_logger

log = get_logger(__name__)

from mathparam.hint_settings import HintPanel
from mathparam.panels import FormStyle


class 提示设定(提示设定_UI):
    hint_dialog = True

    def _build_ui(self):
        self.style = FormStyle(self.style)
        return super()._build_ui()

    def __init__(self, root=None, 主题=None, *, 输入数据=None, 回调函数=None, 自动加载=True, 嵌入=False):
        log.info('窗体初始化开始：%s', type(self).__name__)
        super().__init__(_root=root, themename=主题, 输入数据=输入数据,
                         回调函数=回调函数, 自动加载=自动加载, 嵌入=嵌入)
        try:
            self._init_data()
            self._bind_events()
            log.info('窗体初始化完成：%s', type(self).__name__)
        except Exception:
            log.exception('窗体业务初始化失败：%s', type(self).__name__)
            if self._运行模式 == 'ui组件': self.destroy()
            else: self.root.destroy()
            raise

    def _init_data(self):
        self.panel = HintPanel(self)

    def _bind_events(self):
        self.panel.bind_actions()

    def _on_ui_loaded(self):
        super()._on_ui_loaded()
        # 首次显示后执行；切换标签页不会重复触发。可在这里加载数据。
        log.info('窗体界面加载完成')

    def _on_closing(self):
        return self.panel.close()


def 启动():
    log.info('启动窗体：提示设定')
    ui = 提示设定.显示()
    if '--smoke-test' in sys.argv:
        ui.after(400, ui.关闭窗口)
    if ui._运行模式 == '独立': ui.root.mainloop()
    return ui


main = 启动

if __name__ == '__main__':
    启动()
