-- ============================================================================
-- 05-seed-agents.sql — 智能体运营配置 + 补充模型清单
-- 目标库：smartdesk（MySQL 8.0，utf8mb4）
-- 特性：可重复执行。智能体行用 INSERT IGNORE：已存在的行（含运营改过的提示词）
--       不被覆盖 —— 重跑种子不该把别人调好的提示词重置回默认。
--
-- 为什么这里只写 agent_id 与 enabled：
-- 架构/工具/确认点/流程图在 app/agents/registry.py，是代码事实；这张表只放
-- 启停、提示词覆盖、模型覆盖。system_prompt 留 NULL 表示"用代码默认提示词"。
-- ============================================================================

SET NAMES utf8mb4;

INSERT IGNORE INTO ai_agent_config
    (agent_id, enabled, system_prompt, model, temperature, updated_by, create_at, update_at, is_deleted)
VALUES
    ('dispatch',  1, NULL, NULL, NULL, NULL, NOW(), NOW(), 0),
    ('faq_draft', 1, NULL, NULL, NULL, NULL, NOW(), NOW(), 0),
    ('router',    1, NULL, NULL, NULL, NULL, NOW(), NOW(), 0),
    ('rag_qa',    1, NULL, NULL, NULL, NULL, NOW(), NOW(), 0),
    ('weekly',    1, NULL, NULL, NULL, NULL, NOW(), NOW(), 0);

-- 补充两条"演示不同状态"的模型：本地 Ollama 默认停用（本机已装则可一键启用，
-- 但 7B 模型会明显拖慢问答，演示默认还是走云端），DeepSeek 默认停用（避免误用计费额度）。
-- 两条都能在模型页点"连通性测试"看到真实结果：通了不代表要默认开。
INSERT INTO ai_model_config
    (provider, model_name, display_name, base_url, api_key_env, is_default, enabled, extra, create_at, update_at, is_deleted)
SELECT 'ollama', 'qwen2.5:7b-instruct-q4_K_M', 'Qwen2.5-7B（本地 Ollama）',
       'http://127.0.0.1:11434', NULL, 0, 0,
       JSON_OBJECT('note', '本机已装 Ollama 可启用；默认停用以避免拖慢问答', 'vram', '约 4.4GB'), NOW(), NOW(), 0
FROM DUAL
WHERE NOT EXISTS (
    SELECT 1 FROM ai_model_config WHERE model_name = 'qwen2.5:7b-instruct-q4_K_M'
);

INSERT INTO ai_model_config
    (provider, model_name, display_name, base_url, api_key_env, is_default, enabled, extra, create_at, update_at, is_deleted)
SELECT 'deepseek', 'deepseek-chat', 'DeepSeek-Chat',
       'https://api.deepseek.com/v1', 'DEEPSEEK_API_KEY', 0, 0,
       JSON_OBJECT('note', '演示停用：确认计费与配额后再启用'), NOW(), NOW(), 0
FROM DUAL
WHERE NOT EXISTS (
    SELECT 1 FROM ai_model_config WHERE model_name = 'deepseek-chat'
);
