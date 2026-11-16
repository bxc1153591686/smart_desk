"""RAG 内核：加载 → 分块 → 向量化 → 向量库。

四件事各自独立成模块，互不 import 业务层（Service 才做编排）：
- loader.py       文件字节 → 纯文本（md/txt/pdf）
- chunker.py      纯文本 → 带字符偏移的片段（纯函数，好单测）
- embedder.py     文本 → 向量（dashscope / local / stub 三选一）
- vector_store.py Chroma 读写（同步客户端，调用方用 to_thread 包一层）

为什么这层不碰 ORM：分块与向量化要能在没有数据库的环境下单独跑（评估脚本、
换分块参数做对比实验都只依赖这几块），一旦 import 了 Session 就绑死了。
"""
