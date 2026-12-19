"""Bind the designer worksheet tabs and toolbar to the active question controller."""
import sys
from pathlib import Path

# 单独运行或作为模块导入时，都能静态导入 src 下的其他 F_窗体模块。
for _parent in Path(__file__).resolve().parents:
    if _parent.name == 'src':
        if str(_parent) not in sys.path: sys.path.insert(0, str(_parent))
        break

if __package__:
    from .题目工作簿_ui import 题目工作簿_UI
else:
    from 题目工作簿_ui import 题目工作簿_UI

from py880.form_runtime.business_logging import get_logger

log = get_logger(__name__)

class 题目工作簿(题目工作簿_UI):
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

    def _build_ui(self):
        from mathparam.panels import FormStyle
        self.style = FormStyle(self.style)
        return super()._build_ui()

    def _init_data(self):
        from mathparam.workbook_panel import WorkbookPanel
        self.panel = WorkbookPanel(self)
        # 输入参数已经在 self._输入数据 中；控件通过 self.控件名 访问。
        log.debug('初始化业务数据')

    def _bind_events(self):
        self.panel.bind_actions()
        log.debug('绑定业务事件')

    def _on_ui_loaded(self):
        super()._on_ui_loaded()
        # 首次显示后执行；切换标签页不会重复触发。可在这里加载数据。
        log.info('窗体界面加载完成')

    def _on_closing(self):
        # 返回 False 可阻止关闭；返回数据放入 self._返回数据。
        log.info('收到窗体关闭请求')
        return self.panel.close()


def 启动():
    log.info('启动窗体：题目工作簿')
    ui = 题目工作簿.显示()
    if '--smoke-test' in sys.argv:
        ui.after(400, ui.关闭窗口)
    if ui._运行模式 == '独立': ui.root.mainloop()
    return ui


main = 启动

if __name__ == '__main__':
    启动()
