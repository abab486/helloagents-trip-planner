-- 行程持久化表（D4）
--
-- 存的是「快照」而不是拆开的行程结构：
--   导出与重算要的是「生成那一刻的 facts + plan」，拆成表后一旦景点价格/坐标更新，
--   旧行程就会和新数据对不上（用户看到的总价会变）。存 JSON 快照保证「所见即所存」。
--
-- 参考数据（景点/酒店/餐厅）仍然只在 CSV 里，见 docs/product-roadmap.md 第 2 节的分工。

CREATE TABLE IF NOT EXISTS trip (
  trip_id       VARCHAR(40)   NOT NULL COMMENT '生成时分配的 ID，形如 trip_xxxxxxxxxxxx',
  owner_uid     VARCHAR(64)   NOT NULL COMMENT '匿名身份（签名 cookie 里的 uid）',
  share_token   VARCHAR(64)       NULL COMMENT '只读分享令牌，D5 起使用；NULL 表示不可分享',
  request_json  JSON          NOT NULL COMMENT 'TripRequest 快照',
  facts_json    JSON          NOT NULL COMMENT '生成时的 Facts 快照（价格/坐标都锁在这里）',
  plan_json     JSON          NOT NULL COMMENT 'PlanDraft 快照',
  result_json   JSON          NOT NULL COMMENT 'TripResult 快照（页面与导出都读它）',
  data_version  VARCHAR(32)   NOT NULL DEFAULT '' COMMENT 'CSV 数据集版本，便于回答「这份行程基于哪版数据」',
  created_at    DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at    DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  deleted_at    DATETIME          NULL COMMENT '软删：用户点删除只是打个时间戳，便于排查',
  PRIMARY KEY (trip_id),
  UNIQUE KEY uk_trip_share_token (share_token),
  KEY idx_trip_owner_created (owner_uid, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='用户保存的行程快照';
