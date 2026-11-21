-- ============================================================================
-- 03-seed-rbac.sql — 内置角色 / 权限矩阵 / 数据字典 / 演示账号
-- 目标库：smartdesk（MySQL 8.0，utf8mb4）
-- 特性：可重复执行（幂等）。角色/权限/字典走 ON DUPLICATE KEY UPDATE，
--       账号走 INSERT IGNORE —— 重复执行不会覆盖已改过的密码。
--
-- 演示口令（bcrypt 12 轮哈希已写入，库里不存明文）：
--   admin       / Admin@123    管理员，全部权限
--   supervisor  / Smart@123    服务台主管
--   frontline   / Smart@123    一线调度
--   frontline02 / Smart@123    一线调度（第二人，用于演示改派）
--   frontline03 / Smart@123    一线调度（第三人；三一线平级共处理整批）
--   secondline  / Smart@123    二线工程师·桌面 desk
--   secondline02/ Smart@123    二线工程师·网络 network
--   secondline03/ Smart@123    二线工程师·应用 app
--   secondline04/ Smart@123    二线工程师·账号 account
--   secondline05/ Smart@123    二线工程师·硬件 hardware
--   viewer      / Smart@123    只读
--   reporter    / Smart@123    报单人·张敏（提交工单、验收确认本人单）
--   reporter02  / Smart@123    报单人·李娜
--   reporter03  / Smart@123    报单人·王磊
-- 这几个账号仅用于本地演示与验收，部署到任何共享环境前必须改密。
-- ============================================================================

SET NAMES utf8mb4;

-- ---------------------------------------------------------------- 角色（6 个内置）
INSERT INTO sys_role (code, name, is_builtin, remark, is_deleted)
VALUES
    ('admin',      '管理员',     1, '全部权限，不可删改',           0),
    ('supervisor', '服务台主管', 1, '分派+复核+FAQ+评估+日志',       0),
    ('frontline',  '一线调度',   1, '分派台操作、提交 FAQ 候选',     0),
    ('secondline', '二线工程师', 1, '复核回填、处理权限类工单',      0),
    ('reporter',   '报单人',     1, '提交工单、验收确认本人工单',    0),
    ('viewer',     '只读',       1, '仅查看工单与知识问答',          0)
ON DUPLICATE KEY UPDATE name = VALUES(name), remark = VALUES(remark), is_builtin = 1;

-- ---------------------------------------------------------------- 权限码（20 个，模块.动作）
INSERT INTO sys_permission (code, module, action, name, is_deleted)
VALUES
    ('ticket:view',    'ticket', 'view',    '工单查看',       0),
    ('ticket:query',   'ticket', 'query',   '工单检索（工具）', 0),
    ('ticket:assign',  'ticket', 'assign',  '工单分派',       0),
    ('ticket:review',  'ticket', 'review',  '二线复核',       0),
    ('ticket:redirect','ticket', 'redirect','错分回退（受限，不含分派权）', 0),
    ('ticket:submit',  'ticket', 'submit',  '提交工单（报单人）', 0),
    ('ticket:confirm', 'ticket', 'confirm', '验收确认本人工单（报单人）', 0),
    ('faq:propose',    'faq',    'propose', 'FAQ 候选提交',   0),
    ('faq:confirm',    'faq',    'confirm', 'FAQ 复核生效',   0),
    ('faq:manage',     'faq',    'manage',  'FAQ 手工增删改（管理员/主管）', 0),
    ('kb:chat',        'kb',     'chat',    '知识问答',       0),
    ('kb:manage',      'kb',     'manage',  '知识库管理',     0),
    ('eval:run',       'eval',   'run',     '问答评估运行',   0),
    ('agent:run',      'agent',  'run',     '智能体运行',     0),
    ('agent:manage',   'agent',  'manage',  '智能体编排',     0),
    ('model:manage',   'model',  'manage',  '模型服务管理',   0),
    ('report:view',    'report', 'view',    '运营周报查看',   0),
    ('report:generate','report', 'generate','运营周报生成',   0),
    ('system:user',    'system', 'user',    '用户管理',       0),
    ('system:role',    'system', 'role',    '角色权限',       0),
    ('system:dict',    'system', 'dict',    '数据字典',       0),
    ('system:log',     'system', 'log',     '操作日志',       0)
ON DUPLICATE KEY UPDATE module = VALUES(module), action = VALUES(action), name = VALUES(name);

-- ---------------------------------------------------------------- 权限矩阵
-- 先按角色清空再插入：矩阵是完整快照，重复执行时避免"旧勾选残留"
DELETE rp FROM sys_role_permission rp
JOIN sys_role r ON r.id = rp.role_id
WHERE r.code IN ('admin', 'supervisor', 'frontline', 'secondline', 'reporter', 'viewer');

-- 管理员：全部
INSERT INTO sys_role_permission (role_id, permission_id)
SELECT r.id, p.id FROM sys_role r CROSS JOIN sys_permission p
WHERE r.code = 'admin' AND p.is_deleted = 0;

-- 服务台主管：业务全流程 + 评估 + 智能体 + 模型 + 日志（不含系统用户/角色/字典）
INSERT INTO sys_role_permission (role_id, permission_id)
SELECT r.id, p.id FROM sys_role r JOIN sys_permission p
WHERE r.code = 'supervisor' AND p.code IN (
    'ticket:view', 'ticket:query', 'ticket:assign', 'ticket:review',
    'faq:propose', 'faq:confirm', 'faq:manage', 'kb:chat', 'kb:manage',
    'eval:run', 'agent:run', 'agent:manage', 'model:manage', 'system:log',
    'report:view', 'report:generate'
);

-- 一线调度：分派台 + 候选提交 + 问答；无复核权限（红线：不能自己提自己批）
INSERT INTO sys_role_permission (role_id, permission_id)
SELECT r.id, p.id FROM sys_role r JOIN sys_permission p
WHERE r.code = 'frontline' AND p.code IN (
    'ticket:view', 'ticket:query', 'ticket:assign',
    'faq:propose', 'kb:chat', 'agent:run'
);

-- 二线工程师：复核回填 + 问答 + 评估 + 错分回退；无分派权限（权限类单只能由二线处理，不是分派）
-- ticket:redirect 是受限权限：只能把 assigned 且非权限类的单退回 pending，不能采纳/批量确认。
INSERT INTO sys_role_permission (role_id, permission_id)
SELECT r.id, p.id FROM sys_role r JOIN sys_permission p
WHERE r.code = 'secondline' AND p.code IN (
    'ticket:view', 'ticket:query', 'ticket:review', 'ticket:redirect',
    'faq:propose', 'kb:chat', 'eval:run', 'agent:run'
);

-- 报单人：提交工单 + 验收本人单 + 查看本人单 + 知识问答；无分派/处理/复核权。
-- 注意：报单人只能验自己的单（Service 层 reporter_id == 当前用户.id 硬校验）；
-- 管理员另有 ticket:confirm，可代验任意单，事件里会同时记报单人/验收人并标注代验。
INSERT INTO sys_role_permission (role_id, permission_id)
SELECT r.id, p.id FROM sys_role r JOIN sys_permission p
WHERE r.code = 'reporter' AND p.code IN (
    'ticket:view', 'ticket:submit', 'ticket:confirm', 'kb:chat'
);

-- 只读：看单 + 问答
INSERT INTO sys_role_permission (role_id, permission_id)
SELECT r.id, p.id FROM sys_role r JOIN sys_permission p
WHERE r.code = 'viewer' AND p.code IN ('ticket:view', 'kb:chat');

-- ---------------------------------------------------------------- 数据字典（6 类）
-- 历史种子把 faq_status 的生效态写成 effective，而代码（Literal/Service/前端）全用
-- approved。旧库里两行并存会让下拉出现一个"点了查不到数据"的选项，先清掉旧键。
DELETE FROM sys_dict WHERE dict_type = 'faq_status' AND dict_key = 'effective';

INSERT INTO sys_dict (dict_type, dict_key, dict_value, sort, remark, is_deleted)
VALUES
    -- 专业组（5 个）
    ('ticket_group', 'desk',     '桌面终端', 1, 'PC/笔记本/外设/办公软件',      0),
    ('ticket_group', 'network',  '网络通信', 2, '有线无线/VPN/专线/视频会议',   0),
    ('ticket_group', 'app',      '应用系统', 3, 'ERP/MES/OA/邮件等业务系统',    0),
    ('ticket_group', 'account',  '账号权限', 4, '开户/停用/授权/密码重置',      0),
    ('ticket_group', 'hardware', '硬件设备', 5, '服务器/打印设备/机房设施',     0),
    -- 工单状态（与 biz_ticket.status 严格一致）
    ('ticket_status', 'pending',    '待分派', 1, NULL, 0),
    ('ticket_status', 'assigned',   '已分派', 2, NULL, 0),
    ('ticket_status', 'processing', '处理中', 3, NULL, 0),
    ('ticket_status', 'replied',    '已回复', 4, NULL, 0),
    ('ticket_status', 'reviewing',  '待复核', 5, NULL, 0),
    ('ticket_status', 'pending_confirm', '待确认', 6, '待报单人验收确认', 0),
    ('ticket_status', 'closed',     '已关闭', 7, NULL, 0),
    -- 工单类型
    ('ticket_type', 'fault',      '故障报修', 1, NULL, 0),
    ('ticket_type', 'request',    '服务请求', 2, NULL, 0),
    ('ticket_type', 'permission', '权限申请', 3, '命中即 is_permission=1', 0),
    ('ticket_type', 'consult',    '咨询',     4, NULL, 0),
    ('ticket_type', 'change',     '变更申请', 5, NULL, 0),
    -- 园区（3 个）
    ('campus', 'HQ',   '总部园区', 1, NULL, 0),
    ('campus', 'EAST', '东区园区', 2, NULL, 0),
    ('campus', 'WEST', '西区园区', 3, NULL, 0),
    -- FAQ 候选状态
    ('faq_status', 'pending',   '待复核', 1, NULL, 0),
    ('faq_status', 'approved',  '已生效', 2, NULL, 0),
    ('faq_status', 'rejected',  '已驳回', 3, NULL, 0),
    -- 同源批次状态
    ('batch_status', 'candidate', '待确认', 1, NULL, 0),
    ('batch_status', 'confirmed', '已确认', 2, NULL, 0),
    ('batch_status', 'dismissed', '已忽略', 3, NULL, 0)
ON DUPLICATE KEY UPDATE dict_value = VALUES(dict_value), sort = VALUES(sort), remark = VALUES(remark);

-- ---------------------------------------------------------------- 演示账号
-- role_id 用子查询取，避免把自增 id 写死（重建库后 id 会变）
INSERT IGNORE INTO sys_user
    (username, name, employee_no, password_hash, role_id, campus, status, is_deleted)
SELECT 'admin', '系统管理员', 'E10001',
       '$2b$12$HxQKuhQ1eMQXi6AvP8Q1UOkseKgT0pnZZld1QZYZq04M0LA0fdGya',
       r.id, 'HQ', 1, 0
FROM sys_role r WHERE r.code = 'admin';

INSERT IGNORE INTO sys_user
    (username, name, employee_no, password_hash, role_id, campus, status, is_deleted)
SELECT 'supervisor', '陈志远', 'E10012',
       '$2b$12$VpbRdK3K2LNHGCkIfZMmxuRvMKfGu81cCyPPPGxID076POjg6ZosG',
       r.id, 'HQ', 1, 0
FROM sys_role r WHERE r.code = 'supervisor';

INSERT IGNORE INTO sys_user
    (username, name, employee_no, password_hash, role_id, campus, status, is_deleted)
SELECT 'frontline', '李晓峰', 'E10023',
       '$2b$12$VpbRdK3K2LNHGCkIfZMmxuRvMKfGu81cCyPPPGxID076POjg6ZosG',
       r.id, 'EAST', 1, 0
FROM sys_role r WHERE r.code = 'frontline';

INSERT IGNORE INTO sys_user
    (username, name, employee_no, password_hash, role_id, campus, status, is_deleted)
SELECT 'frontline02', '王倩', 'E10024',
       '$2b$12$VpbRdK3K2LNHGCkIfZMmxuRvMKfGu81cCyPPPGxID076POjg6ZosG',
       r.id, 'WEST', 1, 0
FROM sys_role r WHERE r.code = 'frontline';

INSERT IGNORE INTO sys_user
    (username, name, employee_no, password_hash, role_id, campus, status, is_deleted)
SELECT 'secondline', '周建国', 'E10035',
       '$2b$12$VpbRdK3K2LNHGCkIfZMmxuRvMKfGu81cCyPPPGxID076POjg6ZosG',
       r.id, 'HQ', 1, 0
FROM sys_role r WHERE r.code = 'secondline';

INSERT IGNORE INTO sys_user
    (username, name, employee_no, password_hash, role_id, campus, status, is_deleted)
SELECT 'viewer', '赵敏', 'E10046',
       '$2b$12$VpbRdK3K2LNHGCkIfZMmxuRvMKfGu81cCyPPPGxID076POjg6ZosG',
       r.id, 'EAST', 1, 0
FROM sys_role r WHERE r.code = 'viewer';

-- 第三个一线：与 frontline / frontline02 完全平级，三人共处理同一批待分派工单
INSERT IGNORE INTO sys_user
    (username, name, employee_no, password_hash, role_id, campus, status, is_deleted)
SELECT 'frontline03', '孙浩', 'E10025',
       '$2b$12$VpbRdK3K2LNHGCkIfZMmxuRvMKfGu81cCyPPPGxID076POjg6ZosG',
       r.id, 'HQ', 1, 0
FROM sys_role r WHERE r.code = 'frontline';

-- 二线另两人：secondline/02/03 已建（DB 内可能残留旧种子），这里补齐 04/05
INSERT IGNORE INTO sys_user
    (username, name, employee_no, password_hash, role_id, campus, status, is_deleted)
SELECT 'secondline04', '冯涛', 'E10038',
       '$2b$12$VpbRdK3K2LNHGCkIfZMmxuRvMKfGu81cCyPPPGxID076POjg6ZosG',
       r.id, 'EAST', 1, 0
FROM sys_role r WHERE r.code = 'secondline';

INSERT IGNORE INTO sys_user
    (username, name, employee_no, password_hash, role_id, campus, status, is_deleted)
SELECT 'secondline05', '许静', 'E10039',
       '$2b$12$VpbRdK3K2LNHGCkIfZMmxuRvMKfGu81cCyPPPGxID076POjg6ZosG',
       r.id, 'WEST', 1, 0
FROM sys_role r WHERE r.code = 'secondline';

-- ---------------------------------------------------------------- 报单人（3 个，验收本人提的单）
INSERT IGNORE INTO sys_user
    (username, name, employee_no, password_hash, role_id, campus, status, is_deleted)
SELECT 'reporter', '张敏', 'E20001',
       '$2b$12$VpbRdK3K2LNHGCkIfZMmxuRvMKfGu81cCyPPPGxID076POjg6ZosG',
       r.id, 'HQ', 1, 0
FROM sys_role r WHERE r.code = 'reporter';

INSERT IGNORE INTO sys_user
    (username, name, employee_no, password_hash, role_id, campus, status, is_deleted)
SELECT 'reporter02', '李娜', 'E20002',
       '$2b$12$VpbRdK3K2LNHGCkIfZMmxuRvMKfGu81cCyPPPGxID076POjg6ZosG',
       r.id, 'EAST', 1, 0
FROM sys_role r WHERE r.code = 'reporter';

INSERT IGNORE INTO sys_user
    (username, name, employee_no, password_hash, role_id, campus, status, is_deleted)
SELECT 'reporter03', '王磊', 'E20003',
       '$2b$12$VpbRdK3K2LNHGCkIfZMmxuRvMKfGu81cCyPPPGxID076POjg6ZosG',
       r.id, 'WEST', 1, 0
FROM sys_role r WHERE r.code = 'reporter';

-- ---------------------------------------------------------------- 二线专业组绑定
-- 用 UPDATE 而非 INSERT：secondline02/03 可能由旧种子先建，这里统一刷组别，保证幂等。
-- 一人一组：desk / network / app / account / hardware
UPDATE sys_user u JOIN sys_role r ON u.role_id = r.id
SET u.expert_group = 'desk'
WHERE r.code = 'secondline' AND u.username = 'secondline' AND u.is_deleted = 0;

UPDATE sys_user u JOIN sys_role r ON u.role_id = r.id
SET u.expert_group = 'network'
WHERE r.code = 'secondline' AND u.username = 'secondline02' AND u.is_deleted = 0;

UPDATE sys_user u JOIN sys_role r ON u.role_id = r.id
SET u.expert_group = 'app'
WHERE r.code = 'secondline' AND u.username = 'secondline03' AND u.is_deleted = 0;

UPDATE sys_user u JOIN sys_role r ON u.role_id = r.id
SET u.expert_group = 'account'
WHERE r.code = 'secondline' AND u.username = 'secondline04' AND u.is_deleted = 0;

UPDATE sys_user u JOIN sys_role r ON u.role_id = r.id
SET u.expert_group = 'hardware'
WHERE r.code = 'secondline' AND u.username = 'secondline05' AND u.is_deleted = 0;

-- ---------------------------------------------------------------- 自检（执行后可核对）
SELECT '角色' AS 项, COUNT(*) AS 数量 FROM sys_role WHERE is_deleted = 0
UNION ALL SELECT '权限码', COUNT(*) FROM sys_permission WHERE is_deleted = 0
UNION ALL SELECT '矩阵行', COUNT(*) FROM sys_role_permission
UNION ALL SELECT '字典项', COUNT(*) FROM sys_dict WHERE is_deleted = 0
UNION ALL SELECT '账号', COUNT(*) FROM sys_user WHERE is_deleted = 0;
