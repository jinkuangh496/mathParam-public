"""Present signed component sizes and return the user's selection to the updater."""
from time import perf_counter
import tkinter as tk
from tkinter import font
import sys
from pathlib import Path

# 单独运行或作为模块导入时，都能静态导入 src 下的其他 F_窗体模块。
for _parent in Path(__file__).resolve().parents:
    if _parent.name == 'src':
        if str(_parent) not in sys.path: sys.path.insert(0, str(_parent))
        break

if __package__:
    from .组件下载_ui import 组件下载_UI
else:
    from 组件下载_ui import 组件下载_UI

from py880.form_runtime.business_logging import get_logger
from mathparam.i18n import choose_font, tr
from mathparam.panels import FormStyle

log = get_logger(__name__)

class 组件下载(组件下载_UI):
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
        self.started = perf_counter()
        data = self._输入数据 or {}
        self.selection = None
        self.release = data.get('release', dict(size=0, version='', notes=''))
        self.choices = data.get('choices', ())
        self.flags = {}
        self.names = dict(pysr='公式', aifeynman='物理', python='脚本')
        self.flags['core'] = tk.BooleanVar(master=self.root, value=True)
        self.ui['基础选择'].configure(variable=self.flags['core'], state='disabled')
        self.ui['基础大小'].configure(text=self._size(self.release['size']))
        for row in self.choices:
            part = row.part
            name = self.names[part.id]
            flag = self.flags[part.id] = tk.BooleanVar(master=self.root, value=row.state=='changed')
            self.ui[name+'选择'].configure(variable=flag, state='disabled' if row.state=='current' else 'normal')
            self.ui[name+'大小'].configure(text=self._size(0 if row.state=='current' else part.size))
        self.translate(data.get('language','zh_CN'))
        log.info("component dialog opened version=%s",self.release['version'])

    @staticmethod
    def _size(size):
        return f'{size/1048576:.1f} MiB' if size >= 1048576 else (f'{size/1024:.1f} KiB' if size else '0 MiB')

    def translate(self, language):
        self.language = language
        family = choose_font(language, font.families(root=self.root))
        title = tr(language,'parts_title')+'   '+self.release['version']
        self.root.title('mathParam  ·  '+title)
        self.ui['更新标题'].configure(text=title, font=(family,14,'bold'))
        notes = self.ui['版本说明']
        notes.configure(state='normal')
        notes.delete('1.0','end')
        notes.insert('1.0',self.release['notes']+'\n\n'+tr(language,'update_ask'))
        notes.configure(state='disabled')
        self.ui['基础状态'].configure(text=tr(language,'parts_core'))
        self.ui['选择说明'].configure(text=tr(language,'parts_tip'),justify='left',
                                      wraplength=self.root.winfo_fpixels('6.9i'))
        self.ui['下载按钮'].configure(text=tr(language,'parts_get'))
        self.ui['取消按钮'].configure(text=tr(language,'hint_cancel'))
        for row in self.choices:
            name = self.names[row.part.id]
            self.ui[name+'选择'].configure(text=tr(language,'parts_'+row.part.id))
            self.ui[name+'状态'].configure(text=tr(language,'parts_'+row.state))
        self.refresh()

    def selected(self):
        return tuple(row.part.id for row in self.choices
                     if row.state!='current' and self.flags[row.part.id].get())

    def refresh(self):
        selected = self.selected()
        self.total = self.release['size'] + sum(row.part.size for row in self.choices if row.part.id in selected)
        self.ui['下载合计'].configure(text=tr(self.language,'parts_total')+'   '+self._size(self.total))
        log.info("component selection bytes=%d parts=%s", self.total, selected)

    def accept(self):
        self.selection = self.selected()
        self.关闭窗口()

    def _bind_events(self):
        for name in self.names.values():
            self.ui[name+'选择'].configure(command=self.refresh)
        self.ui['下载按钮'].configure(command=self.accept)
        self.ui['取消按钮'].configure(command=self.关闭窗口)
        self.root.bind('<Escape>', lambda event:self.关闭窗口())

    def _on_ui_loaded(self):
        super()._on_ui_loaded()
        # 首次显示后执行；切换标签页不会重复触发。可在这里加载数据。
        log.info('窗体界面加载完成')

    def _on_closing(self):
        # 返回 False 可阻止关闭；返回数据放入 self._返回数据。
        log.info('component dialog closed selected=%s elapsed=%.3f',self.selection,perf_counter()-self.started)
        return True


def 启动():
    log.info('启动窗体：组件下载')
    ui = 组件下载.显示()
    if '--smoke-test' in sys.argv:
        ui.after(400, ui.关闭窗口)
    if ui._运行模式 == '独立': ui.root.mainloop()
    return ui


main = 启动

if __name__ == '__main__':
    启动()
