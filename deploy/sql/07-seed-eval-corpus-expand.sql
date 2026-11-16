-- =============================================================================
-- 07-seed-eval-corpus-expand.sql — 阶段三：语料扩容后的评估集（幂等，可重复执行）
--
-- 背景：阶段二的语料只有 4 篇 / 20 个片段，候选池比 top_k 还小，三种检索方式都是
--   16/16 全过——用例集饱和，指标无法回答"混合检索有没有用"。阶段三把语料扩到
--   32 篇 / 99 个片段（含 4 篇主题相邻、非 IT 的干扰文档），本脚本做两件事：
--
--   一、给既有 16 条用例回填 expected_doc
--       首位命中率的分母是"填了 expected_doc 的用例"。阶段二只有后补的少数用例有值，
--       导致总量 16 条里绝大多数显示"—"。这类指标不能长期靠"记得填"，所以在这里一次补齐。
--       资料外的 4 条**故意留空**：它们的正确答案是"库中没有"，本来就没有预期文档。
--
--   二、新增 16 条用例
--       覆盖新加文档，并刻意做成"干扰文档主题相邻"的形态：
--         · 问会议室投屏 —— 库里有《会议室预订与来访接待规范》，只有音视频那篇能答；
--         · 问装未授权软件 —— 库里有《采购与合同审批流程》，答案在《软件安装与授权申请流程》；
--         · 问班车/试用期 —— 库里有行政、HR 类干扰文档，但确实没有这两件事的答案。
--       这样才检验得到"检索会不会被相似主题带偏"，而不是只比谁先把答案片段捞出来。
--
--   判定口径不变，见 app/services/eval_service.py 顶部表格。
-- =============================================================================

USE smartdesk;

-- ---------------------------------------------------------------------------
-- 一、回填 expected_doc（子串匹配，不带 .md 后缀即可）
-- ---------------------------------------------------------------------------
UPDATE biz_eval_case SET expected_doc = '电脑终端与外设故障处理手册'
 WHERE question = '办公电脑蓝屏（BSOD）时应该按什么顺序排查？';
UPDATE biz_eval_case SET expected_doc = '电脑终端与外设故障处理手册'
 WHERE question = '笔记本外接显示器黑屏，用什么快捷键切换显示模式？';
UPDATE biz_eval_case SET expected_doc = '网络与VPN故障处理指引'
 WHERE question = '共享盘 Z 盘映射丢失后怎么重新映射？';
UPDATE biz_eval_case SET expected_doc = '网络与VPN故障处理指引'
 WHERE question = 'VPN 客户端一直停在"正在连接"，怎么排查？';
UPDATE biz_eval_case SET expected_doc = '账号权限与办公系统登录规范'
 WHERE question = '一线坐席能不能直接给总监重置账号密码？';
UPDATE biz_eval_case SET expected_doc = '打印服务与打印机故障处理手册'
 WHERE question = '网络打印机显示脱机，队列里的任务一直打不出来，怎么处理？';
UPDATE biz_eval_case SET expected_doc = '电脑终端与外设故障处理手册'
 WHERE question = '电脑一开机就蓝屏重启，咋整？';
UPDATE biz_eval_case SET expected_doc = '网络与VPN故障处理指引'
 WHERE question = '在家连不上公司内网，客户端一直转圈';
UPDATE biz_eval_case SET expected_doc = '网络与VPN故障处理指引'
 WHERE question = '家里宽带连 VPN 一直超时，切到手机热点就能连上，是什么原因？';
UPDATE biz_eval_case SET expected_doc = '电脑终端与外设故障处理手册'
 WHERE question = 'C 盘只剩 4 个 G，机子卡得不行，怎么处理？';
UPDATE biz_eval_case SET expected_doc = '电脑终端与外设故障处理手册'
 WHERE question = '用扩展坞接 4K 显示器，屏幕老是闪一下黑一下，换成直连就好了？';
UPDATE biz_eval_case SET expected_doc = '电脑终端与外设故障处理手册'
 WHERE question = '邮件附件 30MB 发不出去，有没有别的办法？';

-- ---------------------------------------------------------------------------
-- 二、新增 16 条（12 条直答/难例 + 2 条主题相邻的资料外）
-- ---------------------------------------------------------------------------
INSERT INTO biz_eval_case (question, expected_hit, min_chunks, min_docs, category, expected_doc, enabled, is_deleted, create_at, update_at)
SELECT '会议室投屏时笔记本搜不到投屏器，怎么排查？',
       '《会议室音视频设备操作与故障处理》一：先确认连的是 MEETING-AP，再看投屏器指示灯与配对',
       1, 1, '直答', '会议室音视频设备操作与故障处理', 1, 0, NOW(), NOW()
FROM DUAL WHERE NOT EXISTS (SELECT 1 FROM biz_eval_case WHERE question = '会议室投屏时笔记本搜不到投屏器，怎么排查？');

INSERT INTO biz_eval_case (question, expected_hit, min_chunks, min_docs, category, expected_doc, enabled, is_deleted, create_at, update_at)
SELECT '视频会议对方说听不到我说话，麦克风要从哪里查起？',
       '《会议室音视频设备操作与故障处理》二：先看电平条是否跳动，再查设备选择与吸顶麦 PoE 供电',
       1, 1, '直答', '会议室音视频设备操作与故障处理', 1, 0, NOW(), NOW()
FROM DUAL WHERE NOT EXISTS (SELECT 1 FROM biz_eval_case WHERE question = '视频会议对方说听不到我说话，麦克风要从哪里查起？');

INSERT INTO biz_eval_case (question, expected_hit, min_chunks, min_docs, category, expected_doc, enabled, is_deleted, create_at, update_at)
SELECT '想装一个没授权的设计软件，能自己下安装包装吗？',
       '《软件安装与授权申请流程》：白名单外必须走申请，安装包由桌面终端组提供，禁止破解版',
       1, 1, '难例', '软件安装与授权申请流程', 1, 0, NOW(), NOW()
FROM DUAL WHERE NOT EXISTS (SELECT 1 FROM biz_eval_case WHERE question = '想装一个没授权的设计软件，能自己下安装包装吗？');

INSERT INTO biz_eval_case (question, expected_hit, min_chunks, min_docs, category, expected_doc, enabled, is_deleted, create_at, update_at)
SELECT '桌面突然多了个 README.txt，文档全变成 locked 后缀了，怎么办？',
       '《终端安全与病毒处置规范》二：勒索病毒，先断网、不打开文件，联系信息安全组摘共享盘权限',
       1, 1, '难例', '终端安全与病毒处置规范', 1, 0, NOW(), NOW()
FROM DUAL WHERE NOT EXISTS (SELECT 1 FROM biz_eval_case WHERE question = '桌面突然多了个 README.txt，文档全变成 locked 后缀了，怎么办？');

INSERT INTO biz_eval_case (question, expected_hit, min_chunks, min_docs, category, expected_doc, enabled, is_deleted, create_at, update_at)
SELECT '共享盘里的文件昨天误删了，现在还能恢复吗？',
       '《数据备份与文件恢复指引》二：「以前的版本」或由基础架构组从快照恢复，须在 7 天内提出',
       1, 1, '直答', '数据备份与文件恢复指引', 1, 0, NOW(), NOW()
FROM DUAL WHERE NOT EXISTS (SELECT 1 FROM biz_eval_case WHERE question = '共享盘里的文件昨天误删了，现在还能恢复吗？');

INSERT INTO biz_eval_case (question, expected_hit, min_chunks, min_docs, category, expected_doc, enabled, is_deleted, create_at, update_at)
SELECT '换了新手机，企业邮箱的服务器地址和端口是多少？',
       '《移动办公与手机邮箱配置指引》一：imap.company.com 993 SSL，smtp.company.com 587 STARTTLS',
       1, 1, '直答', '移动办公与手机邮箱配置指引', 1, 0, NOW(), NOW()
FROM DUAL WHERE NOT EXISTS (SELECT 1 FROM biz_eval_case WHERE question = '换了新手机，企业邮箱的服务器地址和端口是多少？');

INSERT INTO biz_eval_case (question, expected_hit, min_chunks, min_docs, category, expected_doc, enabled, is_deleted, create_at, update_at)
SELECT '网盘同步以后冒出一堆"冲突副本"，该留哪个？',
       '《企业网盘使用规范》三：比对两份内容后保留一份并删掉副本，不要两台机器同时编辑同一文件',
       1, 1, '难例', '企业网盘使用规范', 1, 0, NOW(), NOW()
FROM DUAL WHERE NOT EXISTS (SELECT 1 FROM biz_eval_case WHERE question = '网盘同步以后冒出一堆"冲突副本"，该留哪个？');

INSERT INTO biz_eval_case (question, expected_hit, min_chunks, min_docs, category, expected_doc, enabled, is_deleted, create_at, update_at)
SELECT '电脑一直提示要重启完成更新，我现在正忙能不重启吗？',
       '《操作系统与补丁升级规范》一：安装后 3 个工作日内必须重启，长期不重启会被强制重启',
       1, 1, '直答', '操作系统与补丁升级规范', 1, 0, NOW(), NOW()
FROM DUAL WHERE NOT EXISTS (SELECT 1 FROM biz_eval_case WHERE question = '电脑一直提示要重启完成更新，我现在正忙能不重启吗？');

INSERT INTO biz_eval_case (question, expected_hit, min_chunks, min_docs, category, expected_doc, enabled, is_deleted, create_at, update_at)
SELECT '桌上话机屏幕显示 No Service，打不出电话？',
       '《IP电话与软电话故障处理》一：查 PoE 供电与语音 VLAN，看话机是否拿到 IP（0.0.0.0 即 DHCP 失败）',
       1, 1, '直答', 'IP电话与软电话故障处理', 1, 0, NOW(), NOW()
FROM DUAL WHERE NOT EXISTS (SELECT 1 FROM biz_eval_case WHERE question = '桌上话机屏幕显示 No Service，打不出电话？');

INSERT INTO biz_eval_case (question, expected_hit, min_chunks, min_docs, category, expected_doc, enabled, is_deleted, create_at, update_at)
SELECT '同事离职了，他的电脑和门禁卡要交给谁？',
       '《离职与转岗IT交接指引》二：设备由桌面终端组现场核验后归还，门禁卡与工牌由前台回收',
       1, 1, '难例', '离职与转岗IT交接指引', 1, 0, NOW(), NOW()
FROM DUAL WHERE NOT EXISTS (SELECT 1 FROM biz_eval_case WHERE question = '同事离职了，他的电脑和门禁卡要交给谁？');

INSERT INTO biz_eval_case (question, expected_hit, min_chunks, min_docs, category, expected_doc, enabled, is_deleted, create_at, update_at)
SELECT '来访的供应商要用内网 OA 看资料，能给他开个账号吗？',
       '《外部人员与访客网络接入规范》一：临时账号需信息安全组审批、不加入特权组、离场当天停用',
       1, 1, '难例', '外部人员与访客网络接入规范', 1, 0, NOW(), NOW()
FROM DUAL WHERE NOT EXISTS (SELECT 1 FROM biz_eval_case WHERE question = '来访的供应商要用内网 OA 看资料，能给他开个账号吗？');

INSERT INTO biz_eval_case (question, expected_hit, min_chunks, min_docs, category, expected_doc, enabled, is_deleted, create_at, update_at)
SELECT '财务报表平台在 Edge 里打不开，提示要装控件？',
       '《浏览器与办公系统兼容性说明》一：报表平台依赖 ActiveX，需用 Edge 的 IE 模式打开',
       1, 1, '直答', '浏览器与办公系统兼容性说明', 1, 0, NOW(), NOW()
FROM DUAL WHERE NOT EXISTS (SELECT 1 FROM biz_eval_case WHERE question = '财务报表平台在 Edge 里打不开，提示要装控件？');

INSERT INTO biz_eval_case (question, expected_hit, min_chunks, min_docs, category, expected_doc, enabled, is_deleted, create_at, update_at)
SELECT '早上刷卡有提示音，但考勤系统里查不到我的记录？',
       '《考勤机与门禁卡异常处理》二：多为考勤机离线缓存未上传，2 小时内自动补传，IT 不改考勤数据',
       1, 1, '直答', '考勤机与门禁卡异常处理', 1, 0, NOW(), NOW()
FROM DUAL WHERE NOT EXISTS (SELECT 1 FROM biz_eval_case WHERE question = '早上刷卡有提示音，但考勤系统里查不到我的记录？');

INSERT INTO biz_eval_case (question, expected_hit, min_chunks, min_docs, category, expected_doc, enabled, is_deleted, create_at, update_at)
SELECT '想申请生产库的只读权限，走什么流程？',
       '《服务器与数据库访问申请规范》二：走跳板机，工单写明实例与期限，主管 + 信息安全组审批',
       1, 1, '直答', '服务器与数据库访问申请规范', 1, 0, NOW(), NOW()
FROM DUAL WHERE NOT EXISTS (SELECT 1 FROM biz_eval_case WHERE question = '想申请生产库的只读权限，走什么流程？');

-- 主题相邻的资料外：库里有 HR 类（培训补贴）与行政类（会议室接待）文档，但没有这两件事
INSERT INTO biz_eval_case (question, expected_hit, min_chunks, min_docs, category, expected_doc, enabled, is_deleted, create_at, update_at)
SELECT '试用期多久能转正，转正需要什么材料？',
       '库中只有培训补贴类 HR 摘要，没有试用期与转正制度，应明确说明资料未覆盖',
       0, 0, '资料外', NULL, 1, 0, NOW(), NOW()
FROM DUAL WHERE NOT EXISTS (SELECT 1 FROM biz_eval_case WHERE question = '试用期多久能转正，转正需要什么材料？');

INSERT INTO biz_eval_case (question, expected_hit, min_chunks, min_docs, category, expected_doc, enabled, is_deleted, create_at, update_at)
SELECT '公司班车几点发车，路线表在哪看？',
       '库中只有会议室接待类行政文档，没有班车与后勤信息，应明确说明资料未覆盖',
       0, 0, '资料外', NULL, 1, 0, NOW(), NOW()
FROM DUAL WHERE NOT EXISTS (SELECT 1 FROM biz_eval_case WHERE question = '公司班车几点发车，路线表在哪看？');

-- 校验：打印用例总数与已填 expected_doc 的条数
SELECT COUNT(*) AS total_cases,
       SUM(expected_doc IS NOT NULL) AS with_expected_doc,
       SUM(category = '资料外') AS out_of_corpus
FROM biz_eval_case WHERE is_deleted = 0;
