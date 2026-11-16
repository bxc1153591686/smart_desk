-- =============================================================================
-- 08-seed-eval-code-cases.sql — 错误码/精确 token 用例组（幂等，可重复执行）
--
-- 为什么单独成组（category = '错误码'）：
--   BM25 存在的唯一理由是"向量模型对罕见 token 不敏感"——错误码、型号、版本号在中文
--   语料里出现一两次，embedding 很容易把它平均掉，而字面匹配是精确的。
--   这一组就是按这个设计意图预先划定的检验集，不是事后挑出来凑好看的：
--   如果三种方式在这 5 条上仍然全过，那就如实写"本语料上 BM25 没有可测收益"，
--   不能拿别的用例组的结果替它说话。
--
--   问法保持一线真实口吻：错误码照抄屏幕上的字符串，不加解释性词汇。
-- =============================================================================

USE smartdesk;

INSERT INTO biz_eval_case (question, expected_hit, min_chunks, min_docs, category, expected_doc, enabled, is_deleted, create_at, update_at)
SELECT '连共享打印机报 0x0000011b，装不上驱动怎么办？',
       '《打印服务与打印机故障处理手册》四：Windows 打印服务安全更新禁止非管理员装驱动，需组策略放行',
       1, 1, '错误码', '打印服务与打印机故障处理手册', 1, 0, NOW(), NOW()
FROM DUAL WHERE NOT EXISTS (SELECT 1 FROM biz_eval_case WHERE question = '连共享打印机报 0x0000011b，装不上驱动怎么办？');

INSERT INTO biz_eval_case (question, expected_hit, min_chunks, min_docs, category, expected_doc, enabled, is_deleted, create_at, update_at)
SELECT 'Outlook 发信一直卡在发件箱，报 0x800CCC0F？',
       '《邮箱与协同办公故障处理手册》二：连接被中断，先关 VPN 再试（全局模式把内网 SMTP 当外网解析）',
       1, 1, '错误码', '邮箱与协同办公故障处理手册', 1, 0, NOW(), NOW()
FROM DUAL WHERE NOT EXISTS (SELECT 1 FROM biz_eval_case WHERE question = 'Outlook 发信一直卡在发件箱，报 0x800CCC0F？');

INSERT INTO biz_eval_case (question, expected_hit, min_chunks, min_docs, category, expected_doc, enabled, is_deleted, create_at, update_at)
SELECT '退信里写 550 5.1.1，是什么意思？',
       '《邮箱与协同办公故障处理手册》一.3：550 5.1.1 表示收件人不存在（552 是收件箱已满）',
       1, 1, '错误码', '邮箱与协同办公故障处理手册', 1, 0, NOW(), NOW()
FROM DUAL WHERE NOT EXISTS (SELECT 1 FROM biz_eval_case WHERE question = '退信里写 550 5.1.1，是什么意思？');

INSERT INTO biz_eval_case (question, expected_hit, min_chunks, min_docs, category, expected_doc, enabled, is_deleted, create_at, update_at)
SELECT '话机注册失败，屏幕上报 503？',
       '《IP电话与软电话故障处理》一：语音网关侧账号被锁定或分机被占用，报网络通信组处理',
       1, 1, '错误码', 'IP电话与软电话故障处理', 1, 0, NOW(), NOW()
FROM DUAL WHERE NOT EXISTS (SELECT 1 FROM biz_eval_case WHERE question = '话机注册失败，屏幕上报 503？');

INSERT INTO biz_eval_case (question, expected_hit, min_chunks, min_docs, category, expected_doc, enabled, is_deleted, create_at, update_at)
SELECT '映射共享盘提示"找不到网络路径"？',
       '《网络与VPN故障处理指引》一：先 ping fileserver 看 DNS 解析，再清过期凭据后重映射',
       1, 1, '错误码', '网络与VPN故障处理指引', 1, 0, NOW(), NOW()
FROM DUAL WHERE NOT EXISTS (SELECT 1 FROM biz_eval_case WHERE question = '映射共享盘提示"找不到网络路径"？');
