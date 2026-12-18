# -*- coding: utf-8 -*-
"""守卫：check_links.classify 的四态判定（#2907）。

缺陷（#2907）：G4 可达守卫把**一切非 2xx 一律当失败**。2026-11 结算 #71 时实测：
四项渠道里有 404（贡献者删了自有仓）也有「本机连不上」（Telegra.ph 超时），
两者被同一条判据记成「链接坏了」。本机测不到 ≠ 人家删了。

本守卫的正面主张：**accusing 要有证据** —— 只有 404/410 才判 GONE；
网络故障、鉴权失败、限流一律 UNKNOWN，不判死。

不触网：classify() 的 fetch 可注入，本文件全部用替身。

用法：python -X utf8 tests/test_link_classify.py
      python -X utf8 tests/test_link_classify.py --mutate
退出码：0 全绿；1 有失败；2 变异锚点缺失。
"""
import contextlib
import io
import os
import sys

sys.dont_write_bytecode = True

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPT = os.path.join(ROOT, "scripts", "check_links.py")
MUTATE_ONLY = "--mutate" in sys.argv


def load(src=None):
    """编译源码执行：绕开 __pycache__（变异前后同尺寸时旧 .pyc 会复用）。"""
    text = src if src is not None else io.open(SCRIPT, encoding="utf-8").read()
    mod = type(sys)("check_links_k")
    mod.__file__ = SCRIPT
    exec(compile(text, SCRIPT, "exec"), mod.__dict__)
    return mod


class _R(object):
    def __init__(self, status, final_url):
        self.status = status
        self.final_url = final_url


def fetch_of(status, final=None, seen=None):
    def f(url, method):
        if seen is not None:
            seen.append(method)
        return _R(status, final if final is not None else url)
    return f


def boom(url, method):
    raise TimeoutError("timed out")


def run_checks(m):
    """在给定模块上跑全部断言。返回失败项的名字清单（空 = 全绿）。"""
    fails = []
    total = [0]

    def ck(name, ok, detail=""):
        total[0] += 1
        if not ok:
            fails.append(name)
        print("[%s] %s%s" % ("OK " if ok else "NG ", name,
                             (" - " + str(detail)) if detail else ""))

    # --- 1. GONE：只有 404 / 410 才算「确证已消失」 ---
    for code in (404, 410):
        st, why = m.classify("https://x.test/a", fetch_of(code))
        ck("K1 %d => GONE" % code, st == m.GONE, "%s %s" % (st, why))

    # --- 2. ALIVE / MOVED ---
    st, _ = m.classify("https://x.test/a", fetch_of(200))
    ck("K2 200 未跳转 => ALIVE", st == m.ALIVE, st)

    st, why = m.classify("https://x.test/a", fetch_of(200, final="https://x.test/b"))
    ck("K3 200 但跳到别处 => MOVED", st == m.MOVED, "%s %s" % (st, why))

    st, _ = m.classify("https://x.test/a", fetch_of(200, final="https://x.test/a/"))
    ck("K4 仅尾部斜杠差异不算跳转 => ALIVE", st == m.ALIVE, st)

    # --- 3. UNKNOWN：测不到不等于没了（本守卫的核心） ---
    st, why = m.classify("https://x.test/a", boom)
    ck("K5 超时 => UNKNOWN 而非 GONE", st == m.UNKNOWN, "%s %s" % (st, why))

    for code in (401, 403, 429, 500, 502, 503, 504):
        st, _ = m.classify("https://x.test/a", fetch_of(code))
        ck("K6 %d => UNKNOWN 而非 GONE" % code, st == m.UNKNOWN, st)

    # --- 4. HEAD 405/501 回退 GET ---
    seen = []
    m.classify("https://x.test/a", fetch_of(405, seen=seen))
    ck("K7 405 回退 GET（两次调用）", seen == ["HEAD", "GET"], "%r" % seen)

    seen = []
    m.classify("https://x.test/a", fetch_of(200, seen=seen))
    ck("K8 200 时只调用 HEAD 一次", seen == ["HEAD"], "%r" % seen)

    # --- 5. run_classify 的退出码语义 ---
    orig = m.classify

    def fake(table):
        return lambda url: table.get(url, ("UNKNOWN", "stub"))

    def call(urls):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = m.run_classify(urls)
        return rc, buf.getvalue()

    try:
        m.classify = fake({"https://x.test/dead": ("GONE", "HTTP 404"),
                           "https://x.test/live": ("ALIVE", "HTTP 200")})
        rc, _ = call(["https://x.test/dead", "https://x.test/live"])
        ck("K9 有 GONE => 退出码 1", rc == 1, "rc=%d" % rc)

        m.classify = fake({"https://x.test/unk": ("UNKNOWN", "timeout")})
        rc, _ = call(["https://x.test/unk"])
        ck("K10 只有 UNKNOWN => 退出码 0（网络故障不判红）", rc == 0, "rc=%d" % rc)

        m.classify = fake({"https://x.test/live": ("ALIVE", "HTTP 200")})
        rc, _ = call(["https://x.test/live"])
        ck("K11 只有 ALIVE => 退出码 0", rc == 0, "rc=%d" % rc)

        m.classify = fake({"https://x.test/mv": ("MOVED", "HTTP 200 -> y")})
        rc, out = call(["https://x.test/mv"])
        ck("K12 只有 MOVED => 退出码 0 且提示更新",
           rc == 0 and "重定向" in out, "rc=%d" % rc)
    finally:
        m.classify = orig

    # --- 6. 反向判据：GONE 集合必须真的只有 404/410 ---
    ck("K13 GONE_CODES 恰为 (404, 410)",
       tuple(m.GONE_CODES) == (404, 410), "%r" % (m.GONE_CODES,))

    return fails, total[0]


# 定点变异：注入已知缺陷，断言守卫必红并点名对应判据。
MUTATIONS = [
    ("GONE_CODES 清空（一切都不算消失）",
     "GONE_CODES = (404, 410)", "GONE_CODES = ()", "K1 404 => GONE"),
    ("网络异常改判 GONE（本机测不到 = 没了）",
     'return UNKNOWN, "%s: %s" % (type(exc).__name__, str(exc)[:80])',
     'return GONE, "%s: %s" % (type(exc).__name__, str(exc)[:80])', "K5 超时 => UNKNOWN 而非 GONE"),
    ("UNKNOWN 也判红（网络故障算贡献者的错）",
     "    if counts[GONE]:", "    if counts[GONE] or counts[UNKNOWN]:",
     "K10 只有 UNKNOWN => 退出码 0（网络故障不判红）"),
    ("非 404 状态码改判 GONE（403/429 也当没了）",
     '        return UNKNOWN, "HTTP %d" % status   # 403/429/5xx 等：无法确证存亡',
     '        return GONE, "HTTP %d" % status', "K6 403 => UNKNOWN 而非 GONE"),
]


def main():
    print("=== 判定（正常模块）===")
    fails, total = run_checks(load())
    print("")
    print("通过 %d / 失败 %d" % (total - len(fails), len(fails)))
    if fails:
        print("失败项：%r" % fails)
        return 1

    if not MUTATE_ONLY:
        return 0

    print("")
    print("=== 定点变异自证 ===")
    src = io.open(SCRIPT, encoding="utf-8").read()
    ok = True
    for i, (name, old, new, expect) in enumerate(MUTATIONS, 1):
        n = src.count(old)
        if n != 1:
            print("[NG ] M%d 锚点缺失（%d 处）：%s" % (i, n, name))
            ok = False
            continue
        mutated = src.replace(old, new, 1)
        with contextlib.redirect_stdout(io.StringIO()):
            got, _t = run_checks(load(mutated))
        if expect in got:
            print("[OK ] M%d 变异被抓到并点名 %s：%s" % (i, expect, name))
        else:
            print("[NG ] M%d 变异未被抓到（未点名 %s）：%s" % (i, expect, name))
            ok = False
    print("")
    print("变异自证：%s" % ("全部被抓到" if ok else "有漏网——守卫不可信"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
