# -*- coding: utf-8 -*-
"""pytest 收集策略：脚本形态的守卫文件不参与 pytest 原生导入。

为什么需要这个文件
------------------
本仓 tests/ 下 62 / 63 个文件是**脚本形态**的守卫：模块顶层直接执行断言，
末尾调用 `sys.exit(...)`；另有 40 个在模块顶层调用 `sys.stdout.reconfigure()`。
pytest 收集时会 **import** 这些模块，于是：

  * `sys.exit()` 在导入期抛 SystemExit  -> pytest INTERNALERROR, "no tests ran", rc=3
  * `sys.stdout.reconfigure()` 在 pytest 的捕获对象上可能抛 AttributeError

结果是 `python -m pytest tests/` 在本仓**从来没跑通过**（issue #2884）。

处理方式
--------
不在 62 个文件里做机械改写（那要动 62 个文件、改错一处就是一整片回归），
而是：

  1. 这里用 `pytest_ignore_collect` 让 pytest **不去 import** 脚本形态的文件；
  2. 断言一条不丢 —— 由 `tests/test_script_guards.py` 以**子进程**逐个执行，
     并以退出码作为判据（见该文件的说明）。

「脚本形态」的判据是动态识别（模块顶层没有 `def test_`），不是硬编码名单，
这样新增脚本自动纳入，不会陈化。
"""
import os
import re

_HERE = os.path.dirname(os.path.abspath(__file__))
_TEST_FN = re.compile(r"^def test_", re.M)


def _is_script_form(path):
    """模块顶层没有 `def test_` => 脚本形态（自带 check()/sys.exit 的守卫）。"""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            src = f.read()
    except OSError:
        return False
    return not _TEST_FN.search(src)


def pytest_ignore_collect(collection_path, config):
    """脚本形态的 *.py 不交给 pytest 导入（否则 INTERNALERROR）。"""
    p = str(collection_path)
    if not p.endswith(".py"):
        return None
    if os.path.basename(p) == os.path.basename(__file__):
        return None
    if os.path.basename(p) == "test_script_guards.py":
        return None
    if os.path.basename(p).startswith("test_") and _is_script_form(p):
        return True
    return None
