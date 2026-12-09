# 契约规范 · meal_combo_feats

## 1. 领域模型与存储表

SQLite WAL 模式（`PRAGMA journal_mode=WAL`）持久化三张核心表：

1. `menu_schema_editions`：`edition_id`（主键）、`revision`（递增乐观锁版本号）、`effective_start_ts` / `effective_end_ts`（半开区间 `[start, end)`）、`schema_digest`（SHA-256 规范哈希）、`payload_json`、`is_active`、`updated_at_ms`。
2. `combo_feat_snapshots`：`snapshot_id`、`edition_id`、`schema_digest`、`downgrade_mask`、`batch_rows`、`snapshot_json`、`created_at_ms`。
3. `meal_audit_events`：`event_seq`、`request_id`、`store_id`、`edition_id`、`schema_digest`、`downgrade_mask`、`leakage_dropped`、`psi_score`、`cache_epoch`、`detail_json`、`recorded_at_ms`。

## 2. 降级位掩码定义

| 常量 | 掩码值 | 触发条件 |
|---|---:|---|
| `BIT_RUSH_TIMEOUT` | `1` | `elapsed_ms > deadline_ms` |
| `BIT_PSI_DRIFT` | `2` | `taste_psi.drift_alert == True` |
| `BIT_EMPTY_SEQ` | `4` | 过滤后有效点击序列长度 `seq_len == 0` |
| `BIT_SCHEMA_BRIDGE` | `8` | 触发旧版算子字段别名桥接 |

## 3. 跨模块版本传播链

`menu_schema_catalog` 发布或升级菜单版本生成新 `schema_digest` 后，通过 `MealComboFeaturePipeline.propagate_digest()` 同步失效 `combo_seq_encoder`、`taste_psi_monitor` 与 `meal_batch_packer` 的内存缓存并递增 `cache_epoch`，随后在 `combo_feat_receipt` 落盘新 `schema_digest` 与新 `cache_epoch`。
