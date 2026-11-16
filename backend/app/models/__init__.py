"""模型集中导入：Alembic autogenerate 与 metadata.create_all 都依赖这里的导入。

否则会出现"迁移脚本生成出空 diff"——因为 Base.metadata 里压根没有这些表。
新增模型文件后必须在此追加一行，这是唯一容易漏的地方。
"""

from app.models.agent_config import AiAgentConfig
from app.models.base import Base
from app.models.batch import BizTicketBatch
from app.models.chat import AiChatMessage, AiChatSession, AiExecRecord
from app.models.dict import SysDict
from app.models.eval import BizEvalCase, BizEvalRun
from app.models.faq import BizFaqCandidate, BizFaqVersion
from app.models.model_config import AiModelConfig
from app.models.op_log import SysOpLog
from app.models.rag import RagChunk, RagDocument
from app.models.role import SysPermission, SysRole, SysRolePermission
from app.models.ticket import BizTicket
from app.models.ticket_event import BizTicketEvent
from app.models.user import SysUser

__all__ = [
    "AiAgentConfig",
    "AiChatMessage",
    "AiChatSession",
    "AiExecRecord",
    "AiModelConfig",
    "Base",
    "BizEvalCase",
    "BizEvalRun",
    "BizFaqCandidate",
    "BizFaqVersion",
    "BizTicket",
    "BizTicketBatch",
    "BizTicketEvent",
    "RagChunk",
    "RagDocument",
    "SysDict",
    "SysOpLog",
    "SysPermission",
    "SysRole",
    "SysRolePermission",
    "SysUser",
]
