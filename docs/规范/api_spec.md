# api_spec.md — 后端接口规范
> 渐进披露：只在「接口开发」阶段 Read。

- 基础前缀 /api/v1；认证 Bearer JWT（access 30min / refresh 7d）
- 统一返回 {code:int, msg:str, data:any}；200 成功 / 400 参数 / 401 未登录 / 403 无权限 / 404 不存在 / 500 内部异常

## 接口清单（核心）
| 方法 | 路径 | 说明 |
| - | - | - |
| POST | /api/v1/auth/register / login / refresh | 注册、登录、刷新 |
| GET | /health, /health/ready | 存活探针（不查库）；就绪探针（含数据库 SELECT 1，失败 503） |
| CRUD | /api/v1/users, /users/{id} | 用户管理（分页/筛选） |
| CRUD | /api/v1/tickets, /tickets/{id} | 工单 CRUD；GET 支持 status/group/keyword 筛选 |
| POST | /api/v1/tickets/{id}/recommend | 分派推荐 Agent 触发 |
| POST | /api/v1/tickets/{id}/adopt | 采纳/改派【人工确认点】 |
| POST | /api/v1/tickets/{id}/start | 开始处理（assigned→processing） |
| POST | /api/v1/tickets/{id}/reply | 按历史方案回复（→replied） |
| POST | /api/v1/tickets/{id}/submit-review | 提交二线复核（replied→reviewing） |
| GET | /api/v1/tickets/import/template | 下载 CSV 导入模板 |
| POST | /api/v1/tickets/import | 批量导入工单（CSV/XLSX，需 ticket:assign；逐行校验、部分成功） |
| POST | /api/v1/tickets/batches/confirm | 同源批量合并确认【人工确认点】（另见 /batches/scan） |
| POST | /api/v1/tickets/{id}/effectiveness | 二线有效性回填【人工确认点】 |
| CRUD | /api/v1/faq/candidates, /faq/versions | 候选管理与版本对比 |
| POST | /api/v1/faq/candidates/{id}/confirm | 候选复核生效【人工确认点】 |
| CRUD | /api/v1/faq/entries | 管理员/主管手工增删改 FAQ（直接生效/生成新版本/下架，需 faq:manage） |
| POST | /api/v1/tickets/import/check, /api/v1/kb/documents/check-names | 上传前查重（只查不写） |
| POST | /api/v1/kb/documents | 上传文档（触发分块入库） |
| GET | /api/v1/kb/documents/{id}/chunks | 分块预览 |
| GET | /api/v1/kb/search | 独立检索（返回片段/来源/分数） |
| DELETE | /api/v1/kb/documents/{id} | 删除并同步向量 |
| POST | /api/v1/chat/sessions；POST /api/v1/chat/ask | 新建会话；提问（检索 → 带引用回答） |
| GET | /api/v1/chat/sessions/{session_id}/messages | 会话历史（刷新不丢） |
| POST | /api/v1/agents/{agent_id}/run | 运行智能体（Router 总入口 = /api/v1/agents/router/run） |
| GET | /api/v1/agents/exec-records/{id} | 执行记录摘要（模型/耗时/工具次数/步骤数）+ `langsmith_run_id` 与 trace 跳转链接；决策步骤在 LangSmith 查看 |
| CRUD | /api/v1/eval/cases；POST /eval/run | 评估用例管理；运行选中/全部启用用例 |
| POST | /api/v1/reports?days=7 | 生成运营周报【异步】：立即返回 generating，后台跑周报智能体（需 report:generate） |
| GET | /api/v1/reports/{id} | 周报详情（正文 + 数据底稿），生成中轮询这个接口（需 report:view） |
| CRUD | /api/v1/models, POST /models/{id}/test | 模型服务管理与连通性测试 |
| CRUD | /api/v1/system/roles, /roles/{id}/permissions | 角色权限矩阵（保存后需重新登录生效） |
| GET | /api/v1/system/dicts, /system/logs, /system/logs/modules | 数据字典、操作日志、日志模块下拉（按库里实际 module 聚合，含条数） |

## 出参红线
工单与用户相关接口：员工姓名/工号必须经 desensitize()；禁止直接返回 ORM 对象或原始字典。
