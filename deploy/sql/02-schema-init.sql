-- ============================================================================
-- 仅首次执行（非幂等）！
-- 本文件由 alembic 迁移导出，CREATE TABLE / CREATE INDEX 均无 IF NOT EXISTS，
-- 且末尾 INSERT alembic_version 无 ON DUPLICATE KEY。重复执行会因对象已存在报错。
-- 初始化一次即可；后续结构变更走新的 alembic 迁移，不要重跑本文件。
-- ============================================================================

CREATE TABLE alembic_version (
    version_num VARCHAR(32) NOT NULL, 
    CONSTRAINT alembic_version_pkc PRIMARY KEY (version_num)
);

-- Running upgrade  -> 9de0df6f7755

CREATE TABLE ai_chat_message (
    session_id BIGINT NOT NULL COMMENT '会话 id', 
    `role` VARCHAR(16) NOT NULL COMMENT 'user / assistant / tool / system', 
    content TEXT COMMENT '消息正文', 
    tool_name VARCHAR(64) COMMENT 'role=tool 时的工具名', 
    tool_args JSON COMMENT '工具入参摘要（不含敏感值）', 
    citations JSON COMMENT '引用出处：文档/片段/分数', 
    exec_id BIGINT COMMENT '关联执行记录 id', 
    token_in INTEGER COMMENT '输入 token', 
    token_out INTEGER COMMENT '输出 token', 
    create_at DATETIME NOT NULL COMMENT '创建时间（消息只增不改）' DEFAULT now(), 
    id BIGINT NOT NULL COMMENT '主键' AUTO_INCREMENT, 
    CONSTRAINT pk_ai_chat_message PRIMARY KEY (id)
);

CREATE INDEX ix_ai_chat_message_session_time ON ai_chat_message (session_id, create_at);

CREATE TABLE ai_chat_session (
    user_id BIGINT NOT NULL COMMENT '会话归属用户', 
    title VARCHAR(100) COMMENT '会话标题（首句截取）', 
    agent_id VARCHAR(32) COMMENT '最近使用的智能体，router 表示总入口', 
    model VARCHAR(64) COMMENT '最近使用的模型', 
    message_count SMALLINT NOT NULL COMMENT '消息数，列表页展示' DEFAULT '0', 
    last_message_at DATETIME COMMENT '最后消息时间，列表倒序用', 
    id BIGINT NOT NULL COMMENT '主键' AUTO_INCREMENT, 
    create_at DATETIME NOT NULL COMMENT '创建时间' DEFAULT now(), 
    update_at DATETIME NOT NULL COMMENT '更新时间' DEFAULT now(), 
    is_deleted SMALLINT NOT NULL COMMENT '软删除：0 正常 1 已删' DEFAULT '0', 
    CONSTRAINT pk_ai_chat_session PRIMARY KEY (id)
);

CREATE INDEX ix_ai_chat_session_last_message_at ON ai_chat_session (last_message_at);

CREATE INDEX ix_ai_chat_session_user_id ON ai_chat_session (user_id);

CREATE TABLE ai_exec_record (
    agent_id VARCHAR(32) NOT NULL COMMENT '智能体标识', 
    session_id BIGINT COMMENT '会话 id', 
    message_id BIGINT COMMENT '对应回答消息 id', 
    model VARCHAR(64) COMMENT '实际调用的模型', 
    provider VARCHAR(20) COMMENT 'ollama / dashscope / deepseek', 
    query VARCHAR(500) COMMENT '本次输入摘要', 
    cost_ms INTEGER COMMENT '总耗时毫秒', 
    tool_calls SMALLINT NOT NULL COMMENT '工具调用次数（上限 5）' DEFAULT '0', 
    steps SMALLINT NOT NULL COMMENT '推理步数' DEFAULT '0', 
    result_status VARCHAR(20) NOT NULL COMMENT 'success / fail / need_input（信息不足反问）' DEFAULT 'success', 
    langsmith_run_id VARCHAR(64) COMMENT 'LangSmith run id，在线时回写；离线为 null', 
    error_msg VARCHAR(500) COMMENT '失败原因（只存受控文案）', 
    create_at DATETIME NOT NULL COMMENT '创建时间（只增不改）' DEFAULT now(), 
    id BIGINT NOT NULL COMMENT '主键' AUTO_INCREMENT, 
    CONSTRAINT pk_ai_exec_record PRIMARY KEY (id)
);

CREATE INDEX ix_ai_exec_record_agent_time ON ai_exec_record (agent_id, create_at);

CREATE INDEX ix_ai_exec_record_session_id ON ai_exec_record (session_id);

CREATE TABLE ai_model_config (
    provider VARCHAR(20) NOT NULL COMMENT 'ollama / dashscope / deepseek', 
    model_name VARCHAR(64) NOT NULL COMMENT '调用名，如 qwen2.5:7b-instruct-q4_K_M', 
    display_name VARCHAR(64) NOT NULL COMMENT '选择器展示名', 
    base_url VARCHAR(200) COMMENT '本地 Ollama 或 API 地址', 
    api_key_env VARCHAR(64) COMMENT '密钥所在环境变量名，如 DASHSCOPE_API_KEY（不存密钥本体）', 
    is_default SMALLINT NOT NULL COMMENT '1 默认模型（全局唯一，由 Service 保证）' DEFAULT '0', 
    enabled SMALLINT NOT NULL COMMENT '1 启用' DEFAULT '1', 
    extra JSON COMMENT '可选参数：上下文长度、是否支持工具调用、显存占用标注', 
    id BIGINT NOT NULL COMMENT '主键' AUTO_INCREMENT, 
    create_at DATETIME NOT NULL COMMENT '创建时间' DEFAULT now(), 
    update_at DATETIME NOT NULL COMMENT '更新时间' DEFAULT now(), 
    is_deleted SMALLINT NOT NULL COMMENT '软删除：0 正常 1 已删' DEFAULT '0', 
    CONSTRAINT pk_ai_model_config PRIMARY KEY (id)
);

CREATE INDEX ix_ai_model_config_provider ON ai_model_config (provider);

CREATE TABLE biz_eval_case (
    question TEXT NOT NULL COMMENT '问题', 
    expected_hit TEXT COMMENT '预期检索到的资料概览/知识点举例', 
    min_chunks SMALLINT NOT NULL COMMENT '最低来源片段数' DEFAULT '1', 
    min_docs SMALLINT NOT NULL COMMENT '最低来源资料数' DEFAULT '1', 
    category VARCHAR(50) COMMENT '主题，便于分类统计命中率', 
    enabled SMALLINT NOT NULL COMMENT '1 启用 0 停用' DEFAULT '1', 
    id BIGINT NOT NULL COMMENT '主键' AUTO_INCREMENT, 
    create_at DATETIME NOT NULL COMMENT '创建时间' DEFAULT now(), 
    update_at DATETIME NOT NULL COMMENT '更新时间' DEFAULT now(), 
    is_deleted SMALLINT NOT NULL COMMENT '软删除：0 正常 1 已删' DEFAULT '0', 
    CONSTRAINT pk_biz_eval_case PRIMARY KEY (id)
);

CREATE INDEX ix_biz_eval_case_enabled_cat ON biz_eval_case (enabled, category);

CREATE TABLE biz_eval_run (
    case_id BIGINT NOT NULL COMMENT '用例 id', 
    run_name VARCHAR(64) NOT NULL COMMENT '一次批量运行的名称', 
    hit_chunks SMALLINT NOT NULL COMMENT '命中片段数' DEFAULT '0', 
    hit_docs SMALLINT NOT NULL COMMENT '命中资料数' DEFAULT '0', 
    answer TEXT COMMENT '模型回答', 
    citations JSON COMMENT '引用列表：文档名/片段位置/分数', 
    manual_judge VARCHAR(20) NOT NULL COMMENT 'pass 通过 / fail 不通过 / pending 待人工判定' DEFAULT 'pending', 
    cost_ms INTEGER COMMENT '耗时（毫秒）', 
    model VARCHAR(64) COMMENT '本次使用的模型', 
    created_by BIGINT, 
    id BIGINT NOT NULL COMMENT '主键' AUTO_INCREMENT, 
    create_at DATETIME NOT NULL COMMENT '创建时间' DEFAULT now(), 
    update_at DATETIME NOT NULL COMMENT '更新时间' DEFAULT now(), 
    CONSTRAINT pk_biz_eval_run PRIMARY KEY (id)
);

CREATE INDEX ix_biz_eval_run_case_id ON biz_eval_run (case_id);

CREATE INDEX ix_biz_eval_run_name_case ON biz_eval_run (run_name, case_id);

CREATE TABLE biz_faq_candidate (
    title VARCHAR(200) NOT NULL COMMENT '候选标题', 
    content TEXT NOT NULL COMMENT '候选内容（Agent 起草，人工复核）', 
    source_event_ids JSON COMMENT '来源工单事件 id 列表，用于溯源', 
    status VARCHAR(20) NOT NULL COMMENT 'pending 待复核 / approved 已生效 / rejected 已驳回' DEFAULT 'pending', 
    proposer_id BIGINT COMMENT '起草人（Agent 时 null）', 
    reviewer_id BIGINT COMMENT '复核人，必须人工', 
    reviewed_at DATETIME COMMENT '复核时间', 
    review_remark VARCHAR(500) COMMENT '复核意见，含驳回原因', 
    id BIGINT NOT NULL COMMENT '主键' AUTO_INCREMENT, 
    create_at DATETIME NOT NULL COMMENT '创建时间' DEFAULT now(), 
    update_at DATETIME NOT NULL COMMENT '更新时间' DEFAULT now(), 
    is_deleted SMALLINT NOT NULL COMMENT '软删除：0 正常 1 已删' DEFAULT '0', 
    CONSTRAINT pk_biz_faq_candidate PRIMARY KEY (id)
);

CREATE INDEX ix_biz_faq_candidate_status_time ON biz_faq_candidate (status, create_at);

CREATE TABLE biz_faq_version (
    doc_key VARCHAR(64) NOT NULL COMMENT 'FAQ 条目稳定标识', 
    version_no SMALLINT NOT NULL COMMENT '版本号，只增不减', 
    candidate_id BIGINT COMMENT '来源候选 id', 
    title VARCHAR(200) NOT NULL COMMENT '标题快照', 
    content TEXT NOT NULL COMMENT '内容快照（冻结，不随候选改）', 
    effective_at DATETIME COMMENT '生效时间', 
    created_by BIGINT COMMENT '生效操作人', 
    id BIGINT NOT NULL COMMENT '主键' AUTO_INCREMENT, 
    create_at DATETIME NOT NULL COMMENT '创建时间' DEFAULT now(), 
    update_at DATETIME NOT NULL COMMENT '更新时间' DEFAULT now(), 
    is_deleted SMALLINT NOT NULL COMMENT '软删除：0 正常 1 已删' DEFAULT '0', 
    CONSTRAINT pk_biz_faq_version PRIMARY KEY (id), 
    CONSTRAINT uq_faq_doc_version UNIQUE (doc_key, version_no)
);

CREATE TABLE biz_ticket (
    ticket_no VARCHAR(32) NOT NULL COMMENT '业务侧生成 TS-yyyymmdd-序号，不用自增主键对外', 
    title VARCHAR(200) NOT NULL COMMENT '标题，常极短（''打印机''）', 
    description TEXT COMMENT '描述', 
    reporter_id BIGINT COMMENT '提单人 id', 
    reporter_campus VARCHAR(32) COMMENT '提单园区', 
    group_code VARCHAR(32) NOT NULL COMMENT '专业组编码（5 组）', 
    status VARCHAR(20) NOT NULL COMMENT '状态' DEFAULT 'pending', 
    is_permission SMALLINT NOT NULL COMMENT '1 权限类（账号/权限）强制二线，一线不可采纳自动推荐' DEFAULT '0', 
    batch_id BIGINT COMMENT '同源批量合并批次（可空）', 
    assignee_id BIGINT COMMENT '当前处理人', 
    closed_at DATETIME COMMENT '关闭时间，算处理时长用', 
    id BIGINT NOT NULL COMMENT '主键' AUTO_INCREMENT, 
    create_at DATETIME NOT NULL COMMENT '创建时间' DEFAULT now(), 
    update_at DATETIME NOT NULL COMMENT '更新时间' DEFAULT now(), 
    is_deleted SMALLINT NOT NULL COMMENT '软删除：0 正常 1 已删' DEFAULT '0', 
    CONSTRAINT pk_biz_ticket PRIMARY KEY (id), 
    CONSTRAINT ck_biz_ticket_ticket_status_enum CHECK (status IN ('pending','assigned','processing','replied','reviewing','pending_confirm','closed')), 
    CONSTRAINT uq_biz_ticket_ticket_no UNIQUE (ticket_no)
);

CREATE INDEX ix_biz_ticket_batch_id ON biz_ticket (batch_id);

CREATE INDEX ix_biz_ticket_group_code ON biz_ticket (group_code);

CREATE INDEX ix_biz_ticket_reporter_id ON biz_ticket (reporter_id);

CREATE INDEX ix_biz_ticket_status_group ON biz_ticket (status, group_code);

CREATE TABLE biz_ticket_batch (
    batch_no VARCHAR(32) NOT NULL COMMENT '业务侧生成 BT-yyyymmdd-序号，对外展示用', 
    source_sig VARCHAR(128) NOT NULL COMMENT '归并指纹：组+园区+现象关键词的 hash，同指纹才允许进同一批', 
    group_code VARCHAR(32) NOT NULL COMMENT '专业组编码（5 组）', 
    campus VARCHAR(32) COMMENT '园区；为空表示跨园区合并', 
    window_start DATETIME NOT NULL COMMENT '合并时间窗起点', 
    window_end DATETIME NOT NULL COMMENT '合并时间窗终点', 
    ticket_count INTEGER NOT NULL COMMENT '入批工单数，回填时按实际重算' DEFAULT '0', 
    status VARCHAR(20) NOT NULL COMMENT 'candidate 待一线确认 / confirmed 已确认合并 / dismissed 已忽略' DEFAULT 'candidate', 
    confirmed_by BIGINT COMMENT '确认人 id；candidate 状态下为空', 
    confirmed_at DATETIME COMMENT '确认时间，批量单均耗时从窗口起点算到这里', 
    note TEXT COMMENT '忽略原因或合并说明', 
    id BIGINT NOT NULL COMMENT '主键' AUTO_INCREMENT, 
    create_at DATETIME NOT NULL COMMENT '创建时间' DEFAULT now(), 
    update_at DATETIME NOT NULL COMMENT '更新时间' DEFAULT now(), 
    is_deleted SMALLINT NOT NULL COMMENT '软删除：0 正常 1 已删' DEFAULT '0', 
    CONSTRAINT pk_biz_ticket_batch PRIMARY KEY (id), 
    CONSTRAINT ck_biz_ticket_batch_batch_status_enum CHECK (status IN ('candidate','confirmed','dismissed')), 
    CONSTRAINT uq_biz_ticket_batch_batch_no UNIQUE (batch_no)
);

CREATE INDEX ix_biz_ticket_batch_group_code ON biz_ticket_batch (group_code);

CREATE INDEX ix_biz_ticket_batch_source_sig ON biz_ticket_batch (source_sig);

CREATE INDEX ix_biz_ticket_batch_status_window ON biz_ticket_batch (status, window_start);

CREATE TABLE biz_ticket_event (
    ticket_id BIGINT NOT NULL COMMENT '工单 id', 
    action VARCHAR(20) NOT NULL COMMENT 'recommend/adopt/reassign/reply/effectiveness/close/batch_merge', 
    operator_id BIGINT COMMENT '操作人 id，Agent 触发时为 null', 
    operator_name VARCHAR(50) COMMENT '操作人姓名快照（出参脱敏）', 
    summary TEXT COMMENT '摘要：为什么改派 / 方案是什么', 
    payload JSON COMMENT '结构化明细，如来源事件 ids', 
    create_at DATETIME NOT NULL COMMENT '创建时间（只增不改）' DEFAULT now(), 
    id BIGINT NOT NULL COMMENT '主键' AUTO_INCREMENT, 
    CONSTRAINT pk_biz_ticket_event PRIMARY KEY (id)
);

CREATE INDEX ix_biz_ticket_event_ticket_action ON biz_ticket_event (ticket_id, action);

CREATE TABLE rag_chunk (
    document_id BIGINT NOT NULL COMMENT '文档 id', 
    chunk_index SMALLINT NOT NULL COMMENT '块序号，从 0 开始', 
    content TEXT NOT NULL COMMENT '块文本', 
    char_start INTEGER COMMENT '原文起始字符偏移', 
    char_end INTEGER COMMENT '原文结束字符偏移', 
    token_count SMALLINT COMMENT '估算 token 数', 
    vector_id VARCHAR(64) COMMENT 'Chroma 中的向量 id，删除时按此精确删除', 
    create_at DATETIME NOT NULL COMMENT '创建时间' DEFAULT now(), 
    id BIGINT NOT NULL COMMENT '主键' AUTO_INCREMENT, 
    CONSTRAINT pk_rag_chunk PRIMARY KEY (id), 
    CONSTRAINT uq_chunk_doc_index UNIQUE (document_id, chunk_index)
);

CREATE TABLE rag_document (
    doc_name VARCHAR(200) NOT NULL COMMENT '文档名', 
    file_type VARCHAR(20) NOT NULL COMMENT 'md / txt / pdf / docx', 
    file_path VARCHAR(300) COMMENT '落盘相对路径', 
    file_size BIGINT COMMENT '字节数', 
    chunk_count SMALLINT NOT NULL COMMENT '分块数，删除时核对用' DEFAULT '0', 
    status VARCHAR(20) NOT NULL COMMENT 'pending 待处理 / ready 已入库 / failed 失败' DEFAULT 'pending', 
    owner_id BIGINT COMMENT '上传人', 
    remark VARCHAR(300) COMMENT '版本/适用范围说明', 
    id BIGINT NOT NULL COMMENT '主键' AUTO_INCREMENT, 
    create_at DATETIME NOT NULL COMMENT '创建时间' DEFAULT now(), 
    update_at DATETIME NOT NULL COMMENT '更新时间' DEFAULT now(), 
    is_deleted SMALLINT NOT NULL COMMENT '软删除：0 正常 1 已删' DEFAULT '0', 
    CONSTRAINT pk_rag_document PRIMARY KEY (id)
);

CREATE INDEX ix_rag_document_doc_name ON rag_document (doc_name);

CREATE INDEX ix_rag_document_status ON rag_document (status);

CREATE TABLE sys_dict (
    dict_type VARCHAR(50) NOT NULL COMMENT '字典类型，如 ticket_group', 
    dict_key VARCHAR(50) NOT NULL COMMENT '字典键', 
    dict_value VARCHAR(100) NOT NULL COMMENT '展示值', 
    sort SMALLINT NOT NULL COMMENT '排序' DEFAULT '0', 
    remark VARCHAR(200), 
    id BIGINT NOT NULL COMMENT '主键' AUTO_INCREMENT, 
    create_at DATETIME NOT NULL COMMENT '创建时间' DEFAULT now(), 
    update_at DATETIME NOT NULL COMMENT '更新时间' DEFAULT now(), 
    is_deleted SMALLINT NOT NULL COMMENT '软删除：0 正常 1 已删' DEFAULT '0', 
    CONSTRAINT pk_sys_dict PRIMARY KEY (id), 
    CONSTRAINT uq_dict_type_key UNIQUE (dict_type, dict_key)
);

CREATE INDEX ix_sys_dict_dict_type ON sys_dict (dict_type);

CREATE TABLE sys_op_log (
    user_id BIGINT COMMENT '操作人 id', 
    username VARCHAR(50) COMMENT '操作人登录名快照', 
    module VARCHAR(32) NOT NULL COMMENT '模块', 
    action VARCHAR(32) NOT NULL COMMENT '动作', 
    target VARCHAR(100) COMMENT '对象标识，如 ticket:TS-20261113-0001', 
    detail JSON COMMENT '变更明细（不含敏感字段）', 
    ip VARCHAR(45) COMMENT '客户端 IP，兼容 IPv6', 
    create_at DATETIME NOT NULL COMMENT '创建时间（只增不改）' DEFAULT now(), 
    id BIGINT NOT NULL COMMENT '主键' AUTO_INCREMENT, 
    CONSTRAINT pk_sys_op_log PRIMARY KEY (id)
);

CREATE INDEX ix_sys_op_log_module ON sys_op_log (module);

CREATE INDEX ix_sys_op_log_user_time ON sys_op_log (user_id, create_at);

CREATE TABLE sys_permission (
    code VARCHAR(100) NOT NULL COMMENT '模块.动作，如 ticket:view', 
    module VARCHAR(32) NOT NULL COMMENT '所属模块', 
    action VARCHAR(32) NOT NULL COMMENT '动作', 
    name VARCHAR(64) NOT NULL COMMENT '中文名，权限矩阵展示用', 
    id BIGINT NOT NULL COMMENT '主键' AUTO_INCREMENT, 
    create_at DATETIME NOT NULL COMMENT '创建时间' DEFAULT now(), 
    update_at DATETIME NOT NULL COMMENT '更新时间' DEFAULT now(), 
    is_deleted SMALLINT NOT NULL COMMENT '软删除：0 正常 1 已删' DEFAULT '0', 
    CONSTRAINT pk_sys_permission PRIMARY KEY (id), 
    CONSTRAINT uq_sys_permission_code UNIQUE (code)
);

CREATE INDEX ix_sys_permission_module ON sys_permission (module);

CREATE TABLE sys_role (
    code VARCHAR(50) NOT NULL COMMENT 'admin/supervisor/frontline/secondline/viewer', 
    name VARCHAR(50) NOT NULL COMMENT '角色名', 
    is_builtin SMALLINT NOT NULL COMMENT '1 内置角色不可删改' DEFAULT '0', 
    remark VARCHAR(200), 
    id BIGINT NOT NULL COMMENT '主键' AUTO_INCREMENT, 
    create_at DATETIME NOT NULL COMMENT '创建时间' DEFAULT now(), 
    update_at DATETIME NOT NULL COMMENT '更新时间' DEFAULT now(), 
    is_deleted SMALLINT NOT NULL COMMENT '软删除：0 正常 1 已删' DEFAULT '0', 
    CONSTRAINT pk_sys_role PRIMARY KEY (id), 
    CONSTRAINT uq_sys_role_code UNIQUE (code)
);

CREATE TABLE sys_role_permission (
    role_id BIGINT NOT NULL, 
    permission_id BIGINT NOT NULL, 
    id BIGINT NOT NULL COMMENT '主键' AUTO_INCREMENT, 
    create_at DATETIME NOT NULL COMMENT '创建时间' DEFAULT now(), 
    update_at DATETIME NOT NULL COMMENT '更新时间' DEFAULT now(), 
    CONSTRAINT pk_sys_role_permission PRIMARY KEY (id), 
    CONSTRAINT uq_role_perm UNIQUE (role_id, permission_id)
);

CREATE INDEX ix_sys_role_permission_permission_id ON sys_role_permission (permission_id);

CREATE TABLE sys_user (
    username VARCHAR(50) NOT NULL COMMENT '登录名', 
    name VARCHAR(50) NOT NULL COMMENT '姓名，出参必须脱敏', 
    employee_no VARCHAR(32) COMMENT '工号，出参必须脱敏', 
    password_hash VARCHAR(100) NOT NULL COMMENT 'bcrypt 哈希，禁止明文', 
    role_id BIGINT NOT NULL COMMENT '角色 id', 
    campus VARCHAR(32) COMMENT '所属园区（3 个）', 
    status SMALLINT NOT NULL COMMENT '1 启用 0 停用' DEFAULT '1', 
    last_login_at DATETIME COMMENT '最后登录时间', 
    id BIGINT NOT NULL COMMENT '主键' AUTO_INCREMENT, 
    create_at DATETIME NOT NULL COMMENT '创建时间' DEFAULT now(), 
    update_at DATETIME NOT NULL COMMENT '更新时间' DEFAULT now(), 
    is_deleted SMALLINT NOT NULL COMMENT '软删除：0 正常 1 已删' DEFAULT '0', 
    CONSTRAINT pk_sys_user PRIMARY KEY (id), 
    CONSTRAINT uq_sys_user_username UNIQUE (username)
);

CREATE INDEX ix_sys_user_role_status ON sys_user (role_id, status);

INSERT INTO alembic_version (version_num) VALUES ('9de0df6f7755');

