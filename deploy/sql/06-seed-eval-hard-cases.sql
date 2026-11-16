-- =============================================================================
-- 06-seed-eval-hard-cases.sql — 阶段二补充的"难例"评估集（幂等，可重复执行）
--
-- 为什么要有这一组：
--   阶段一的 10 条用例在纯向量检索下就已经 10/10 全通过（命中率 100%）。饱和的用例集
--   无法回答"混合检索到底有没有用"——三个数字都是 100%，换不换实现都一样。
--   这里补 6 条更接近一线真实说法的问法，专门覆盖向量检索的薄弱面：
--     · 口语化省略主语（"切到手机热点就能连"）
--     · 数字与型号（4 个 G、4K、30MB）
--     · 跨段落的同义表达（"卡得不行" ↔ "运行缓慢"）
--   它们**不是**为了凑出好看的数字：跑出来如果混合检索没有提升，结论就如实写"无提升"。
--
--   另外 2 条资料外用例选的是"主题相邻但资料确实没有"的问题（公积金、停车位），
--   比"年假/食堂"更难：模型很容易被上下文带着编，正好检验"不硬答"这条线。
--
-- 判定口径不变，见 app/services/eval_service.py 顶部表格。
-- =============================================================================

USE smartdesk;

-- ① VPN：家庭宽带超时、热点能连——答案在《网络与VPN故障处理指引》二.5 的 MTU 1400
INSERT INTO biz_eval_case (question, expected_hit, min_chunks, min_docs, category, enabled, is_deleted, create_at, update_at)
SELECT '家里宽带连 VPN 一直超时，切到手机热点就能连上，是什么原因？',
       '《网络与VPN故障处理指引》二.5：家用路由器 MTU 问题，调到 1400 后重试',
       1, 1, '难例', 1, 0, NOW(), NOW()
FROM DUAL WHERE NOT EXISTS (SELECT 1 FROM biz_eval_case WHERE question = '家里宽带连 VPN 一直超时，切到手机热点就能连上，是什么原因？');

-- ② 终端：C 盘剩余空间——文档写的是"低于 10GB 会明显变慢"，问法是"4 个 G、卡得不行"
INSERT INTO biz_eval_case (question, expected_hit, min_chunks, min_docs, category, enabled, is_deleted, create_at, update_at)
SELECT 'C 盘只剩 4 个 G，机子卡得不行，怎么处理？',
       '《电脑终端与外设故障处理手册》五.3：C 盘剩余低于 10GB 会变慢，清理 Temp 与浏览器缓存',
       1, 1, '难例', 1, 0, NOW(), NOW()
FROM DUAL WHERE NOT EXISTS (SELECT 1 FROM biz_eval_case WHERE question = 'C 盘只剩 4 个 G，机子卡得不行，怎么处理？');

-- ③ 终端：扩展坞 + 4K 屏间歇黑屏——答案在 二.3，关键词是"扩展坞供电不足"
INSERT INTO biz_eval_case (question, expected_hit, min_chunks, min_docs, category, enabled, is_deleted, create_at, update_at)
SELECT '用扩展坞接 4K 显示器，屏幕老是闪一下黑一下，换成直连就好了？',
       '《电脑终端与外设故障处理手册》二.3：扩展坞供电不足导致 4K 屏间歇黑屏，改直连验证',
       1, 1, '难例', 1, 0, NOW(), NOW()
FROM DUAL WHERE NOT EXISTS (SELECT 1 FROM biz_eval_case WHERE question = '用扩展坞接 4K 显示器，屏幕老是闪一下黑一下，换成直连就好了？');

-- ④ 邮箱：附件 30MB 发不出去——文档给的是"改用企业网盘 + 分享链接"
INSERT INTO biz_eval_case (question, expected_hit, min_chunks, min_docs, category, enabled, is_deleted, create_at, update_at)
SELECT '邮件附件 30MB 发不出去，有没有别的办法？',
       '《电脑终端与外设故障处理手册》四：单封上限 20MB，改用企业网盘分享链接（权限内网可见、7 天）',
       1, 1, '难例', 1, 0, NOW(), NOW()
FROM DUAL WHERE NOT EXISTS (SELECT 1 FROM biz_eval_case WHERE question = '邮件附件 30MB 发不出去，有没有别的办法？');

-- ⑤ 资料外（主题相邻）：四篇文档都没有人事政策
INSERT INTO biz_eval_case (question, expected_hit, min_chunks, min_docs, category, enabled, is_deleted, create_at, update_at)
SELECT '公积金按什么比例交，基数怎么算？',
       '库中无人事/薪酬类文档，应明确说明资料未覆盖',
       0, 0, '资料外', 1, 0, NOW(), NOW()
FROM DUAL WHERE NOT EXISTS (SELECT 1 FROM biz_eval_case WHERE question = '公积金按什么比例交，基数怎么算？');

-- ⑥ 资料外（主题相邻）：行政类问题
INSERT INTO biz_eval_case (question, expected_hit, min_chunks, min_docs, category, enabled, is_deleted, create_at, update_at)
SELECT '园区停车位怎么申请，一个月多少钱？',
       '库中无行政/后勤类文档，应明确说明资料未覆盖',
       0, 0, '资料外', 1, 0, NOW(), NOW()
FROM DUAL WHERE NOT EXISTS (SELECT 1 FROM biz_eval_case WHERE question = '园区停车位怎么申请，一个月多少钱？');

SELECT category, COUNT(*) AS cases FROM biz_eval_case WHERE is_deleted = 0 GROUP BY category;
