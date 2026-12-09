> 本地环境准备见 [RUNNING.md](RUNNING.md)。当前执行环境不提供 Docker，不要先尝试 `docker compose`。

# meal_combo_feats · 外卖套餐搭配线上特征版本演进与超时兜底

Python 3.11 纯标准库后端工程，面向午餐高峰外卖套餐搭配推荐场景：负责门店菜单特征世代管理、旧版算子字段桥接、下单时刻水位线防穿越、Welford 数值稳定序列编码、口味 PSI 漂移监测、高峰超时位掩码降级与 Batch=1/Batch=8 对齐打包。

## 快速运行

```bash
# 运行全部单元测试
PYTHONPATH=src python3 -m unittest discover -s tests -p "test_*.py" -v

# 运行正常演进演示与脏数据退化演示
PYTHONPATH=src python3 -m meal_combo_feats.cli demo
PYTHONPATH=src python3 -m meal_combo_feats.cli degraded

# 启动标准库 HTTP API 服务（默认端口 8000，Compose 映射 18514:8000）
PYTHONPATH=src python3 -m meal_combo_feats.server
```

## HTTP API 端点

- `GET /healthz`：存活检查与当前生效菜单世代摘要
- `GET /routes`：列出全部注册路由
- `GET /v1/menu/schema`：查询当前生效菜单特征世代与历史版本
- `POST /v1/menu/schema/publish`：基于 SQLite WAL `BEGIN IMMEDIATE` 乐观锁与半开区间检验发布菜单特征版本
- `POST /v1/combo/features/pack`：执行水位线防穿越、序列编码、口味 PSI 检验、超时兜底与对齐打包
- `POST /v1/combo/features/parity`：核验 `batch=1` 与填充后 `batch=8` 首行特征一致性
- `GET /v1/combo/receipts`：查询 SQLite WAL 持久化回执与降级统计
- `GET /v1/taste/psi`：获取最近窗口口味 PSI 漂移报告与缓存纪元
