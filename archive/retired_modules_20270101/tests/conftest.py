"""归档遗产契约：默认不被 pytest 收集。

这些用例描述的是已退役模块的历史行为，保留作复原凭据；
它们按旧 `app.*` 路径 import，直接收集会产生 ModuleNotFoundError，
污染全仓测试并违反「archive/ 零 import」的活跃面约定。
如需人工复核，可在归档目录内用 importlib 按文件路径加载模块后逐条执行。
"""
collect_ignore_glob = ["test_*.py"]
