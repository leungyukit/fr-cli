"""
prompt_toolkit 样式表 —— 主会话与独立选择器**共用**（v2.8.15）

背景
----
``class:status-cyan`` / ``class:status-gray`` 这些是**自定义**样式类，
prompt_toolkit 的**默认**样式表里根本没有它们 —— 用了没定义 ``style=`` 的
``PromptSession``，这些类会**全部回落成默认前景色**。

此前就踩过这个坑：``security/interactive.py::_pick_standalone`` 裸开
``PromptSession()``（没传 style），于是「启动时的 PyPI 更新提示」里
**选中的选项和未选中的选项颜色一模一样**，只剩一个 ``❯`` 标记能区分
（实测输出里 0 个颜色序列）。

所以样式表必须**共用**，不能各写一份 —— 每多一个会话就多一个漏传
``style=`` 的机会。

样式类命名
----------
``class:<name>`` 里的 ``<name>`` 就是这张表的键。

| 类 | 用途 |
|---|---|
| ``status-selected`` | **方向键选择器里当前选中的选项**（亮青 + 加粗） |
| ``status-gray`` | 未选中的选项 / 次要说明文字（暗灰） |
| ``status-yellow`` | 提示标题、警告 |
| ``status-red`` | 高危标记 |
| ``status-green`` | 成功 |
| ``status-cyan`` | 状态栏里的模型名等**普通**高亮（非选中态） |
| ``queue-item`` | 队列面板条目（灰底白字，必须显式 noreverse） |

⚠️ ``status-selected`` 与 ``status-cyan`` **刻意分开**：
``status-cyan`` 是"普通高亮"（状态栏模型名也用它），语义上不等于"被选中"。
让选中项有独立类，"选中项长什么样"就只有这一处定义 —— 渲染路径一律
引用下面两个常量，**不要硬编码类名字符串**：

| 常量 | 值 | 用途 |
|---|---|---|
| ``STYLE_SELECTED`` | ``class:status-selected`` | 当前选中的选项 |
| ``STYLE_UNSELECTED`` | ``class:status-gray`` | 未选中的选项 |

改类名时只改这一处；渲染路径跟着走。若某条路径把 ``"class:status-selected"``
写死，改类名后它会**静默回落成默认前景色** —— 那正是本次修掉的那个 bug
（独立会话漏传 ``style=`` 时颜色全丢）。
"""
from __future__ import annotations

#: 当前选中的选项所用的样式类（单一真相源 —— 渲染路径请引用，不要硬编码）
STYLE_SELECTED = "class:status-selected"
#: 未选中的选项所用的样式类
STYLE_UNSELECTED = "class:status-gray"

#: prompt_toolkit 样式表（模块级常量，便于测试锁定"蓝色箭头"不回退）
PROMPT_STYLE = {
    "indicator": "ansibrightblue bold",
    "placeholder": "ansibrightblack",
    "separator": "ansibrightblack",
    "input-label": "bg:ansicyan ansiblack bold",
    "hint": "ansiyellow",
    "status-yellow": "ansiyellow",
    # 方向键选择器的**当前选中项** —— 亮青 + 加粗，与未选中的暗灰一眼可辨。
    # ⚠️ 加粗是"再加一层保险"：有些终端的 ansi 亮青与暗灰对比很弱
    #    （浅色主题尤其明显），光靠颜色区分不够。
    "status-selected": "ansibrightcyan bold",
    "status-cyan": "ansibrightcyan",
    "status-green": "ansigreen",
    "status-gray": "ansibrightblack",
    "status-magenta": "ansimagenta",
    "status-red": "ansired",
    "status-sep": "ansibrightblack",
    "completion-menu": "bg:#1e1e1e #ffffff",
    "completion-menu.completion": "bg:#1e1e1e #cccccc",
    "completion-menu.completion.current": "bg:#094771 #ffffff bold",
    "completion-menu.meta": "bg:#1e1e1e #888888",
    "completion-menu.meta.current": "bg:#094771 #ffffff",
    "scrollbar.arrow": "bg:#1e1e1e #888888",
    "scrollbar": "bg:#444444",
    # 队列面板：灰底白字 —— 排队中的问题要和"正在输入的内容"明显区分开，
    # 一眼看出它还没被处理。
    #
    # ⚠️ 必须显式写 "noreverse"：prompt_toolkit 默认给整个 bottom-toolbar 加
    # 反显（"bottom-toolbar": "reverse"），而反显会把前景/背景**对调** ——
    # 不写 noreverse 的话，"灰底白字"会被渲染成"白底灰字"，正好反了。
    #
    # 背景用中灰 #3a3a3a 而不是浅灰：浅灰底 + 白字在亮色终端上根本看不清，
    # 白字只在中灰/深灰底上才读得出来。
    "queue-item": "bg:#3a3a3a #ffffff noreverse",
    "queue-item-index": "bg:#3a3a3a #ffffff bold noreverse",
}
