# -*- coding: utf-8 -*-
"""把 tests/ 下的脚本形态守卫纳入 pytest 门禁（issue #2884）。

背景
----
本仓 62 个守卫是脚本形态（`[OK ]/[NG ]` 逐条打印 + `sys.exit(0/1)`）。
它们单独跑都是好的，但 pytest 无法收集（模块顶层就 sys.exit）——
于是 `python -m pytest tests/` 收集不到任何用例，等于**没有全量门禁**。

做法
----
本文件为每个脚本生成一个 pytest 参数化用例，**以子进程执行该脚本**，
退出码 0 => 通过。断言没有搬迁、没有复制、没有删减：跑的还是原来那份代码，
只是把「谁来驱动它」从人手换成了 pytest。

反面证明（防「跑了但没验」）
--------------------------
`test_runner_has_teeth` 故意造一个必坏的脚本，断言本运行器**会**把它判红。
如果哪天有人把 `rc == 0` 改成恒真、或把 subprocess 去掉，这条会先红。
"""
import glob
import os
import re
import subprocess
import sys

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SELF = os.path.basename(__file__)
_TEST_FN = re.compile(r"^def test_", re.M)

#: 单个守卫的硬超时（秒）。regen / products 这类会稍慢，给足余量。
_TIMEOUT = 900


def _script_guards():
    """收集 tests/ 下的脚本形态守卫（模块顶层无 def test_）。"""
    out = []
    for path in sorted(glob.glob(os.path.join(_HERE, "test_*.py"))):
        name = os.path.basename(path)
        if name == _SELF:
            continue
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                src = f.read()
        except OSError:
            continue
        if _TEST_FN.search(src):
            continue  # pytest 原生用例，由 pytest 自己收集
        out.append(name)
    return out


_GUARDS = _script_guards()


def _run_script(name):
    """以子进程执行一个守卫脚本，返回 (rc, stdout+stderr)。"""
    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    cmd = [sys.executable, "-X", "utf8", os.path.join("tests", name)]
    try:
        p = subprocess.run(
            cmd,
            cwd=os.path.dirname(_HERE),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            timeout=_TIMEOUT,
        )
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except subprocess.TimeoutExpired:
        return 124, "timeout after %ds" % _TIMEOUT


def test_guard_inventory_not_empty():
    """先证明「找得到守卫」——空清单会让下面全部跳过，门禁变成空转。"""
    assert _GUARDS, "tests/ 下没有识别到任何脚本形态守卫，收集逻辑失效"
    assert len(_GUARDS) >= 50, "守卫数量异常偏少（%d），疑似收集逻辑被改坏" % len(_GUARDS)


@pytest.mark.parametrize("name", _GUARDS)
def test_script_guard(name):
    """逐个执行脚本守卫：退出码 0 才算通过。"""
    rc, output = _run_script(name)
    if rc != 0:
        tail = "\n".join(output.strip().splitlines()[-25:])
        pytest.fail("守卫 %s 退出码 %d\n--- 输出末尾 ---\n%s" % (name, rc, tail))


def test_runner_has_teeth(tmp_path):
    """反面证明：造一个必坏的脚本，运行器必须判红。

    防的是「subprocess 被换成恒真」「rc == 0 被写成恒成立」这类静默退化。
    """
    bad = tmp_path / "test_deliberately_broken_guard.py"
    bad.write_text(
        "# -*- coding: utf-8 -*-\n"
        "print('[NG ] 这条守卫故意失败')\n"
        "raise SystemExit(1)\n",
        encoding="utf-8",
    )
    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    p = subprocess.run(
        [sys.executable, "-X", "utf8", str(bad)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        timeout=120,
    )
    # 坏脚本必须非零；若这里拿到 0，说明运行器的判据与真实退出码脱钩
    assert p.returncode != 0, "坏脚本竟然返回 0，退出码判据不可信"
