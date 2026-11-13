"""日志：统一格式与级别，uvicorn 与业务日志共用一套输出。

为什么不用 loguru：项目要部署到内网服务器，标准库 logging 零依赖、可与 uvicorn
的 logger 体系共存；第三方日志库会带来两套 handler，排查时容易漏日志。
"""

import logging
import sys

_FORMAT = "%(asctime)s | %(levelname)-7s | %(name)s | %(message)s"


def setup_logging(level: str = "INFO") -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(logging.Formatter(_FORMAT, datefmt="%Y-%m-%d %H:%M:%S"))

    root = logging.getLogger()
    root.setLevel(level)
    # 幂等：模块重载或测试多次调用时不重复挂 handler
    if not any(isinstance(h, logging.StreamHandler) for h in root.handlers):
        root.addHandler(handler)

    # SQLAlchemy 的 echo 已由引擎控制，这里压掉它的 INFO 噪声
    logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)
