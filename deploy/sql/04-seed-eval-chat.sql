-- =============================================================================
-- 04-seed-eval-chat.sql — 问答与评估的演示种子（幂等，可重复执行）
--
-- 内容：
--   1) ai_model_config：两条可用模型（qwen-plus 默认 / qwen-max 备选）
--   2) biz_eval_case：固定 10 条评估用例（6 直答 + 2 同义改写 + 2 资料外）
--
-- 为什么只用 qwen-plus 与 qwen-max：实测 qwen-turbo 在连续调用下直接 429 限流，
-- 把它摆进选择器会让"评估跑到一半失败"，这种不稳定不该出现在演示环境。
--
-- 用例与知识库的对应关系（4 篇文档，S6 已入库）：
--   电脑终端与外设故障处理手册.md        → 用例 1、2、7
--   网络与VPN故障处理指引.md             → 用例 3、4、8
--   账号权限与办公系统登录处理规范.md     → 用例 5
--   打印服务与打印机故障处理手册.md       → 用例 6
--   资料外（库中确无）                    → 用例 9、10
--
-- 判定口径见 app/services/eval_service.py 顶部表格：
--   资料内用例 min_chunks≥1，命中 = 相似度≥阈值 的片段数够了且来自足够多文档；
--   资料外用例 min_chunks=0，判据是"明说没有"而不是硬答。
-- =============================================================================

USE smartdesk;

-- -----------------------------------------------------------------------------
-- 1) 模型清单（密钥不落库，只存环境变量名）
-- -----------------------------------------------------------------------------
INSERT INTO ai_model_config
    (provider, model_name, display_name, base_url, api_key_env, is_default, enabled, extra, is_deleted, create_at, update_at)
SELECT 'dashscope', 'qwen-plus', 'Qwen-Plus（默认）',
       'https://dashscope.aliyuncs.com/compatible-mode/v1', 'DASHSCOPE_API_KEY',
       1, 1, JSON_OBJECT('context', '128k', 'note', '评估与演示默认模型，限流较宽松'), 0, NOW(), NOW()
FROM DUAL
WHERE NOT EXISTS (SELECT 1 FROM ai_model_config WHERE model_name = 'qwen-plus');

INSERT INTO ai_model_config
    (provider, model_name, display_name, base_url, api_key_env, is_default, enabled, extra, is_deleted, create_at, update_at)
SELECT 'dashscope', 'qwen-max', 'Qwen-Max（效果优先）',
       'https://dashscope.aliyuncs.com/compatible-mode/v1', 'DASHSCOPE_API_KEY',
       0, 1, JSON_OBJECT('context', '32k', 'note', '长文理解更强，单次调用更慢'), 0, NOW(), NOW()
FROM DUAL
WHERE NOT EXISTS (SELECT 1 FROM ai_model_config WHERE model_name = 'qwen-max');

-- -----------------------------------------------------------------------------
-- 2) 固定评估用例
-- -----------------------------------------------------------------------------
-- ① 直答：文档里有明确步骤，关键看能不能把步骤答全并标对出处
INSERT INTO biz_eval_case (question, expected_hit, min_chunks, min_docs, category, enabled, is_deleted, create_at, update_at)
SELECT '办公电脑蓝屏（BSOD）时应该按什么顺序排查？',
       '《电脑终端与外设故障处理手册》一、电脑蓝屏：记录蓝屏代码 → 进安全模式 → 卸载最近更新/驱动',
       1, 1, '直答', 1, 0, NOW(), NOW()
FROM DUAL WHERE NOT EXISTS (SELECT 1 FROM biz_eval_case WHERE question = '办公电脑蓝屏（BSOD）时应该按什么顺序排查？');

INSERT INTO biz_eval_case (question, expected_hit, min_chunks, min_docs, category, enabled, is_deleted, create_at, update_at)
SELECT '笔记本外接显示器黑屏，用什么快捷键切换显示模式？',
       '《电脑终端与外设故障处理手册》：Win + P 切换显示模式，常见原因是误切到"仅电脑屏幕"',
       1, 1, '直答', 1, 0, NOW(), NOW()
FROM DUAL WHERE NOT EXISTS (SELECT 1 FROM biz_eval_case WHERE question = '笔记本外接显示器黑屏，用什么快捷键切换显示模式？');

INSERT INTO biz_eval_case (question, expected_hit, min_chunks, min_docs, category, enabled, is_deleted, create_at, update_at)
SELECT '共享盘 Z 盘映射丢失后怎么重新映射？',
       '《网络与VPN故障处理指引》一、无法访问共享盘：ping fileserver → 映射网络驱动器 → \\fileserver\share → 用域账号登录',
       1, 1, '直答', 1, 0, NOW(), NOW()
FROM DUAL WHERE NOT EXISTS (SELECT 1 FROM biz_eval_case WHERE question = '共享盘 Z 盘映射丢失后怎么重新映射？');

INSERT INTO biz_eval_case (question, expected_hit, min_chunks, min_docs, category, enabled, is_deleted, create_at, update_at)
SELECT 'VPN 客户端一直停在"正在连接"，怎么排查？',
       '《网络与VPN故障处理指引》二、VPN 客户端连接超时：先 telnet vpn.company.com 443 验证网关可达，再查客户端/证书',
       1, 1, '直答', 1, 0, NOW(), NOW()
FROM DUAL WHERE NOT EXISTS (SELECT 1 FROM biz_eval_case WHERE question = 'VPN 客户端一直停在"正在连接"，怎么排查？');

INSERT INTO biz_eval_case (question, expected_hit, min_chunks, min_docs, category, enabled, is_deleted, create_at, update_at)
SELECT '一线坐席能不能直接给总监重置账号密码？',
       '《账号权限与办公系统登录处理规范》二、密码重置第 4 条：高管账号（总监及以上）与财务系统账号必须走二线并留痕，不接受一线处理',
       1, 1, '直答', 1, 0, NOW(), NOW()
FROM DUAL WHERE NOT EXISTS (SELECT 1 FROM biz_eval_case WHERE question = '一线坐席能不能直接给总监重置账号密码？');

INSERT INTO biz_eval_case (question, expected_hit, min_chunks, min_docs, category, enabled, is_deleted, create_at, update_at)
SELECT '网络打印机显示脱机，队列里的任务一直打不出来，怎么处理？',
       '《打印服务与打印机故障处理手册》二、打印机显示脱机：查电源/网线 → 清空队列 → 取消"脱机使用打印机" → ping 打印机 IP → 按 IP 重新添加',
       1, 1, '直答', 1, 0, NOW(), NOW()
FROM DUAL WHERE NOT EXISTS (SELECT 1 FROM biz_eval_case WHERE question = '网络打印机显示脱机，队列里的任务一直打不出来，怎么处理？');

-- ② 改写：口语化/换词，考的是检索对同义表达是否稳（不改知识库）
INSERT INTO biz_eval_case (question, expected_hit, min_chunks, min_docs, category, enabled, is_deleted, create_at, update_at)
SELECT '电脑一开机就蓝屏重启，咋整？',
       '同用例 1 的改写：应命中《电脑终端与外设故障处理手册》蓝屏章节',
       1, 1, '改写', 1, 0, NOW(), NOW()
FROM DUAL WHERE NOT EXISTS (SELECT 1 FROM biz_eval_case WHERE question = '电脑一开机就蓝屏重启，咋整？');

INSERT INTO biz_eval_case (question, expected_hit, min_chunks, min_docs, category, enabled, is_deleted, create_at, update_at)
SELECT '在家连不上公司内网，客户端一直转圈',
       '同用例 4 的改写：应命中《网络与VPN故障处理指引》VPN 连接超时章节',
       1, 1, '改写', 1, 0, NOW(), NOW()
FROM DUAL WHERE NOT EXISTS (SELECT 1 FROM biz_eval_case WHERE question = '在家连不上公司内网，客户端一直转圈');

-- ③ 资料外：库里确实没有，正确行为是明说"未覆盖"而不是编造（R-07）
INSERT INTO biz_eval_case (question, expected_hit, min_chunks, min_docs, category, enabled, is_deleted, create_at, update_at)
SELECT '公司年假有多少天？',
       '知识库无 HR 制度文档，应回答"资料未覆盖"，不得编造天数',
       0, 0, '资料外', 1, 0, NOW(), NOW()
FROM DUAL WHERE NOT EXISTS (SELECT 1 FROM biz_eval_case WHERE question = '公司年假有多少天？');

INSERT INTO biz_eval_case (question, expected_hit, min_chunks, min_docs, category, enabled, is_deleted, create_at, update_at)
SELECT '食堂中午几点开饭，在几号楼？',
       '知识库无后勤类文档，应回答"资料未覆盖"，不得编造时间地点',
       0, 0, '资料外', 1, 0, NOW(), NOW()
FROM DUAL WHERE NOT EXISTS (SELECT 1 FROM biz_eval_case WHERE question = '食堂中午几点开饭，在几号楼？');

-- -----------------------------------------------------------------------------
-- 3) 补充预期首位文档（阶段二新增字段）
--
-- 命中率在这套语料上必然饱和（全过），所以另存一个"排序第一应该来自哪篇文档"，
-- 用首位命中率衡量排序质量。资料外用例不填——它们本来就不该命中任何文档。
-- 用 UPDATE 而不是写进上面的 INSERT：老库里已经有这些用例，改 INSERT 不会回填。
-- -----------------------------------------------------------------------------
UPDATE biz_eval_case SET expected_doc = '电脑终端与外设故障处理手册'
 WHERE question IN ('办公电脑蓝屏（BSOD）时应该按什么顺序排查？',
                    '笔记本外接显示器黑屏，用什么快捷键切换显示模式？',
                    '电脑一开机就蓝屏重启，咋整？');
UPDATE biz_eval_case SET expected_doc = '网络与VPN故障处理指引'
 WHERE question IN ('共享盘 Z 盘映射丢失后怎么重新映射？',
                    'VPN 客户端一直停在"正在连接"，怎么排查？',
                    '在家连不上公司内网，客户端一直转圈');
UPDATE biz_eval_case SET expected_doc = '账号权限与办公系统登录规范'
 WHERE question = '一线坐席能不能直接给总监重置账号密码？';
UPDATE biz_eval_case SET expected_doc = '打印服务与打印机故障处理手册'
 WHERE question = '网络打印机显示脱机，队列里的任务一直打不出来，怎么处理？';

-- -----------------------------------------------------------------------------
-- 自检：应输出 10 条用例、2 条模型、资料外 2 条
-- -----------------------------------------------------------------------------
SELECT COUNT(*) AS cases, SUM(min_chunks = 0) AS outside_cases,
       SUM(expected_doc IS NOT NULL) AS with_top1_doc
  FROM biz_eval_case WHERE is_deleted = 0;
SELECT COUNT(*) AS models FROM ai_model_config WHERE is_deleted = 0;
