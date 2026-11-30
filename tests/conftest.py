"""
pytest conftest — 环境补丁
修复 asyncio.to_thread 和 run_in_executor 在容器环境中挂起的问题
"""

import asyncio
import concurrent.futures
import contextlib
import os
import sys

# 确保项目根目录在 sys.path 中
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))


def _prewarm_chinese_tokenizer() -> None:
    """在覆盖率追踪启动前预热 jieba，避免 3.12 覆盖率车道卡死。

    coverage.py 的 C tracer 在 Python 3.12 上会让 jieba 首次加载词典从 ~0.6s
    放大到 ~50s（实测）。CI 的合并覆盖率步骤因此看起来像“卡死”。这里在追踪
    暂停时完成单例初始化，覆盖率数字不变，但去掉了插桩成本。
    """
    try:
        import coverage as _coverage
    except Exception:
        return
    try:
        cov = _coverage.Coverage.current()
    except Exception:
        cov = None
    paused = False
    if cov is not None:
        try:
            cov.pause()
            paused = True
        except Exception:
            paused = False
    with contextlib.suppress(Exception):
        from core.session.token_counter import _tokenize_chinese

        _tokenize_chinese("预热")
    if paused:
        with contextlib.suppress(Exception):
            cov.resume()


_prewarm_chinese_tokenizer()


# ── asyncio.to_thread 补丁 ──
# 在容器环境中，共享 ThreadPoolExecutor 可能导致 to_thread 挂起。
async def _patched_to_thread(func, *args, **kwargs):
    loop = asyncio.get_running_loop()
    executor = concurrent.futures.ThreadPoolExecutor(max_workers=2)
    try:
        return await loop.run_in_executor(executor, lambda: func(*args, **kwargs))
    finally:
        executor.shutdown(wait=False)


asyncio.to_thread = _patched_to_thread

# ── run_in_executor 补丁 ──
# 补丁 BaseEventLoop.run_in_executor 以确保使用显式 executor
_original_run_in_executor = asyncio.BaseEventLoop.run_in_executor


def _patched_run_in_executor(self, executor, func, *args):
    """保持 run_in_executor 的原始同步签名，避免 pytest/Starlette 卡死。"""
    if executor is None:
        executor = concurrent.futures.ThreadPoolExecutor(max_workers=2)
        future = _original_run_in_executor(self, executor, func, *args)

        def _shutdown_executor(_future):
            executor.shutdown(wait=False)

        future.add_done_callback(_shutdown_executor)
        return future
    return _original_run_in_executor(self, executor, func, *args)


asyncio.BaseEventLoop.run_in_executor = _patched_run_in_executor
