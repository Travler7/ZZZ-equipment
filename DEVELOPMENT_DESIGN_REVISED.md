# 装备强化预测模型系统 · 修订版开发设计文档

> 本文档基于 `DEVELOPMENT_DESIGN.md` 的审查意见修订生成。  
> 修订目标：降低首阶段复杂度，优先交付稳定可用的桌面端预测闭环；将 FastAPI、在线学习、RewardModel、Transformer 作为后续可选增强。

---

## 1. 修订结论

原设计总体方向可实现，但对当前产品阶段偏“大而全”。当前工具已经是可打包的 Windows 桌面 exe，若立即引入 FastAPI + PyTorch 后端，会带来端口占用、子进程管理、打包体积、Windows 防火墙/杀软、后端崩溃降级等额外复杂度。

因此本修订版建议：

- 近期不拆本地 HTTP 后端。
- 模型训练与推理先作为 Python 模块内嵌到桌面程序同进程运行。
- 先实现频率基线、条件频率基线、MLP 手动训练闭环。
- RewardModel、在线学习、Transformer 后移到数据量充足后再评估。

---

## 2. 修订后架构

### 2.1 M1~M3 推荐架构：单体桌面应用

```text
┌──────────────────────────────────────────────┐
│             装备强化预测.exe                  │
│                                              │
│  ┌────────────────────────────────────────┐  │
│  │ Tkinter GUI                            │  │
│  │ - 数据录入                              │  │
│  │ - 命中词条选择                          │  │
│  │ - 预测展示                              │  │
│  │ - 导出 Excel / JSON / CSV               │  │
│  └───────────────────┬────────────────────┘  │
│                      │                       │
│  ┌───────────────────▼────────────────────┐  │
│  │ 本地模型模块                            │  │
│  │ - Uniform baseline                      │  │
│  │ - Frequency baseline                    │  │
│  │ - Conditional Frequency baseline        │  │
│  │ - MLP Predictor                         │  │
│  └───────────────────┬────────────────────┘  │
│                      │                       │
│  ┌───────────────────▼────────────────────┐  │
│  │ SQLite                                  │  │
│  │ data/equipment_events.sqlite3           │  │
│  └────────────────────────────────────────┘  │
└──────────────────────────────────────────────┘
```

### 2.2 M4 之后可选架构：本地服务拆分

只有在以下条件满足后，才考虑拆出 FastAPI 后端：

- 模型模块已稳定运行。
- 用户确实需要后台训练、异步任务或外部调用接口。
- 能接受 exe 体积增加和本地服务管理复杂度。

可选拆分架构：

```text
Tkinter GUI  ← HTTP/REST →  FastAPI Backend  → PyTorch Model
     │                              │
     └──────────── SQLite ──────────┘
```

---

## 3. 数据层修订

### 3.1 现有 `events` 表继续作为核心数据源

训练数据只使用已完成记录：

```sql
SELECT *
FROM events
WHERE hit_affix IS NOT NULL
ORDER BY event_id ASC;
```

### 3.2 SQLite 并发与稳定性

即使 M1~M3 仍为单体应用，也建议在初始化数据库时启用：

```sql
PRAGMA journal_mode=WAL;
PRAGMA busy_timeout=5000;
```

作用：

- WAL 降低读写互斥概率。
- `busy_timeout` 避免短暂锁竞争时直接失败。
- 为后续拆分后端预留安全基础。

### 3.3 新增 `model_versions` 表

建议保留模型版本表，但先简化字段：

```sql
CREATE TABLE IF NOT EXISTS model_versions (
    version_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    version_name     TEXT NOT NULL UNIQUE,
    created_at       TEXT NOT NULL,
    model_type       TEXT NOT NULL,       -- frequency | conditional_frequency | mlp
    train_samples    INTEGER NOT NULL,
    top1_accuracy    REAL,
    top3_accuracy    REAL,
    ece              REAL,
    checkpoint_path  TEXT NOT NULL DEFAULT '',
    notes            TEXT NOT NULL DEFAULT ''
);
```

### 3.4 `feedbacks` 表暂缓

原设计中的 `feedbacks` 表可以后置。原因：

- 当前主要标签已经来自 `events.hit_affix`。
- “用户觉得预测对不对”的主观反馈，不等于监督学习标签。
- 反馈机制需要额外 UI 和解释逻辑，短期收益有限。

若后续实现，再使用：

```sql
CREATE TABLE IF NOT EXISTS feedbacks (
    feedback_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id          INTEGER NOT NULL,
    timestamp         TEXT NOT NULL,
    predicted_affix   TEXT NOT NULL,
    actual_affix      TEXT NOT NULL,
    user_rating       TEXT NOT NULL CHECK(user_rating IN ('correct', 'wrong', 'partial')),
    user_note         TEXT NOT NULL DEFAULT '',
    model_version     TEXT NOT NULL DEFAULT '',
    FOREIGN KEY (event_id) REFERENCES events(event_id)
);
```

注意：迁移步骤中统一使用小写表名 `feedbacks`，不要写成 `feedBacks`。

---

## 4. 特征工程修订

### 4.1 词条池保持不变

```python
SUB_POOL = ["生命", "攻击", "防御", "暴击%", "爆伤%", "生命%", "攻击%", "防御%", "异常精通", "穿透值"]

MAIN_POOL = [
    "生命", "攻击", "防御", "暴击%", "爆伤%", "生命%", "攻击%", "防御%",
    "异常精通", "属性伤害%", "穿透率%", "异常掌控%", "能量恢复效率%"
]
```

### 4.2 mask 逻辑保持原规则

```python
def build_mask(main_stat: str, subs_before: list[str | None]) -> list[bool]:
    subs = [item for item in subs_before if item]

    if len(subs) >= 4:
        return [affix in subs for affix in SUB_POOL]

    blocked = set(subs)
    if main_stat in SUB_POOL:
        blocked.add(main_stat)
    return [affix not in blocked for affix in SUB_POOL]
```

### 4.3 条件频率分组特征

在 M2 阶段，优先实现条件频率基线，而不是直接上神经网络。

推荐分组键：

```python
group_key = (
    main_stat,
    event_type,          # fill | full
    sub_count,           # 0~4
)
```

可选增强分组键：

```python
group_key = (
    main_stat,
    event_type,
    sub_count,
    tuple(sorted(subs_before_without_none)),
)
```

当精细分组样本不足时，逐级回退：

```text
main_stat + event_type + sub_count + sub_set
  → main_stat + event_type + sub_count
  → event_type + sub_count
  → global frequency
  → uniform over mask
```

---

## 5. 模型层修订

### 5.1 M1：Uniform Baseline

未积累数据时，在合法 mask 上均匀分布：

```python
probability = 1 / len(allowed_set)
```

### 5.2 M2：Frequency / Conditional Frequency Baseline

全局频率：

```python
P(affix) = count(hit_affix = affix) / total_completed_events
```

条件频率：

```python
P(affix | group_key) = count(group_key, hit_affix = affix) / count(group_key)
```

所有频率结果必须重新应用 mask：

```python
for affix not in allowed_set:
    probability[affix] = 0
normalize(probability over allowed_set)
```

### 5.3 M3：MLP Predictor

MLP 仍可实现，但建议将 BatchNorm 改为 LayerNorm。

原因：

- 后续若支持在线单样本训练，`BatchNorm1d` 对 batch size = 1 不友好。
- `LayerNorm` 对小 batch 更稳定。

推荐结构：

```text
Embedding features concat
  → Linear(92, 128)
  → LayerNorm(128)
  → ReLU
  → Dropout(0.1)
  → Linear(128, 64)
  → LayerNorm(64)
  → ReLU
  → Linear(64, 10)
  → Masked Softmax
```

### 5.4 暂缓 RewardModel

原设计中 RewardModel 将“合法但本次未命中”的词条作为负样本，这在随机抽取问题中不严格成立。

原因：

- 某词条本次未命中，不代表它是错误选择。
- 它只是随机过程的一次未发生结果。
- 将其标记为负样本会引入偏差，尤其小样本时风险较高。

结论：

- M1~M3 不实现 RewardModel。
- 若后续要做，应重新定义监督信号，避免把未命中简单等价为负样本。

### 5.5 Transformer 后置

Transformer 仅在满足以下条件后评估：

- 已完成样本数 ≥ 500。
- MLP 已稳定训练。
- 条件频率和 MLP 的对比报告显示模型确实有学习空间。

---

## 6. 训练体系修订

### 6.1 不默认在线学习

M1~M3 不做每条记录后的在线 SGD。

理由：

- 随机过程数据噪声高。
- 单样本更新容易不稳定。
- 用户难以理解模型为什么忽然变化。
- 测试和复现成本较高。

### 6.2 推荐训练方式

```text
用户手动点击：设置 > 模型 > 训练模型
  → 读取所有已完成事件
  → 样本数检查
  → 训练 / 更新模型
  → 写入 model_versions
  → 更新右侧预测
```

### 6.3 样本数阈值

| 数据量 | 策略 |
|------:|------|
| 0~20 | Uniform baseline |
| 20~100 | Global Frequency |
| 100~300 | Conditional Frequency |
| 300+ | 可尝试 MLP |
| 500+ | 可评估 Transformer |

### 6.4 训练/验证切分

小样本阶段不强制 80/20 随机切分，可改为：

- 数据 < 100：只展示频率统计，不展示准确率承诺。
- 数据 100~300：时间顺序后 20% 作为验证集。
- 数据 300+：固定 random seed 做 80/20 split，并记录 seed。

---

## 7. 评估体系修订

### 7.1 不承诺固定准确率目标

原文中的：

```text
MLP Top-1 > 30%
Transformer Top-1 > 35%
```

建议改为相对目标：

```text
MLP Top-1 相比 Conditional Frequency baseline 有稳定提升
Transformer Top-1 相比 MLP 有稳定提升
```

原因：

- 如果游戏机制接近均匀随机，模型不会凭空预测未来。
- 固定准确率目标可能误导开发判断。

### 7.2 核心指标

保留：

- Top-1 Accuracy
- Top-3 Accuracy
- ECE
- Perplexity
- Mask Violation Rate

Mask Violation Rate 必须始终为 0。

### 7.3 在线学习评估修订

原设计“准确率应随数据量增加而单调上升”不现实。

修订为：

```text
滚动窗口指标不显著劣化；
长期趋势优于基线；
mask 违规率始终为 0。
```

---

## 8. API 方案修订

### 8.1 M1~M3 不实现 API

桌面端直接调用本地模型模块。

### 8.2 若 M4 后拆出 FastAPI

需要修正原 API 设计：

#### `/analysis` 改为 POST

原设计为：

```text
GET /analysis
```

问题：分析结果依赖当前主词条和副词条状态，GET 不携带状态无法计算当前 mask。

修订为：

```http
POST /api/v1/analysis
Content-Type: application/json
```

Request：

```json
{
  "main_stat": "暴击%",
  "subs_before": ["攻击%", "防御%", null, null],
  "strengthen_seq": 3
}
```

Response：

```json
{
  "top_k": [
    {"affix": "生命", "probability": 0.32},
    {"affix": "爆伤%", "probability": 0.25},
    {"affix": "穿透值", "probability": 0.15}
  ],
  "mask": {
    "生命": "可选",
    "攻击": "禁止"
  },
  "model_version": "conditional_frequency",
  "fallback": false
}
```

#### `create_event()` 不触发在线训练

新建事件时通常还没有 `hit_affix`，没有监督标签，不能训练。

正确触发点：

```text
save_hit() 成功保存命中词条后
  → 可选调用 train/update
```

---

## 9. 桌面端集成修订

### 9.1 M1~M3 桌面端新增菜单

建议在顶部菜单扩展：

```text
设置
  ├─ 导出数据
  │   ├─ 导出 Excel（.xlsx）
  │   ├─ 导出 JSON（训练格式）
  │   └─ 导出 CSV（表格格式）
  └─ 模型
      ├─ 训练模型
      ├─ 查看模型信息
      └─ 重置为频率基线
```

### 9.2 右侧模型分析显示

右侧保留：

- Top-K 预测
- Mask 可视化
- 数据质量
- 当前模型来源：Uniform / Frequency / Conditional Frequency / MLP

### 9.3 降级策略

同进程模型模块失败时：

```text
MLP 失败
  → Conditional Frequency
  → Global Frequency
  → Uniform over mask
```

降级不弹错误阻塞用户录入，只在状态栏显示。

---

## 10. 打包与路径策略

### 10.1 exe 环境路径

当前策略保留：

```python
ROOT = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
```

数据与模型放在 exe 同级目录：

```text
data/equipment_events.sqlite3
models/checkpoints/
exports/
```

### 10.2 PyTorch 打包风险

如果 M3 引入 PyTorch：

- exe 体积会明显增加。
- 首次启动可能变慢。
- PyInstaller 对 torch 的依赖收集更复杂。

建议：

- M1/M2 不引入 torch。
- M3 再评估是否接受 exe 体积增长。
- 若体积不可接受，MLP 可作为独立“训练版”工具，主 exe 只加载训练产物。

---

## 11. 修订后分阶段计划

### M1：数据稳定性与导出完善

目标：强化当前桌面工具的数据可靠性。

产出：

- SQLite 初始化加入 WAL 和 busy_timeout。
- 导出文件名按日期生成。
- Excel / JSON / CSV 导出稳定。
- 数据 schema version 记录。

验证：

- 连续录入、撤销、导出不丢数据。
- 关闭重开后历史记录恢复。

### M2：条件频率预测

目标：实现无需深度学习的可解释预测。

产出：

- `predictors/frequency.py`
- Global Frequency
- Conditional Frequency
- fallback 链路
- 右侧展示当前预测来源

验证：

- mask 外概率始终为 0。
- 数据量增加后预测分布随历史频率变化。

### M3：MLP 手动训练

目标：在样本量充足后提供神经网络预测。

产出：

- `models/mlp.py`
- `training/supervised.py`
- `models/checkpoints/`
- 顶部菜单“训练模型”
- `model_versions` 表记录训练结果

验证：

- 训练完成后可加载 checkpoint。
- Top-1/Top-3 与条件频率基线对比。
- mask 违规率为 0。

### M4：可选 FastAPI 后端

目标：当需要后台训练或外部接口时拆分服务。

前置条件：

- M3 模型稳定。
- 用户接受本地服务复杂度。

修订要求：

- 后端由桌面端子进程管理。
- 自动选择可用端口或明确处理端口占用。
- UI 退出时关闭后端进程。
- 后端不可用时自动降级。

### M5：在线学习实验

目标：只作为实验功能，不默认开启。

要求：

- 可开关。
- 可回滚到上一个模型版本。
- 使用滚动窗口评估，不要求单调上升。

### M6：Transformer 研究版

目标：数据量足够后尝试更复杂模型。

前置条件：

- 已完成样本 ≥ 500。
- MLP 相比条件频率确实有稳定收益。

---

## 12. 测试策略修订

### 12.1 必测单元

| 测试对象 | 关键用例 |
|---|---|
| mask 构建 | 补腿、满腿、主副互斥、副词条重复 |
| 频率预测 | mask 外概率为 0，概率和为 1 |
| 条件频率 fallback | 精细分组无样本时逐级回退 |
| Excel 导出 | 文件可被 Excel 打开，中文正常 |
| SQLite 初始化 | WAL 和 busy_timeout 生效 |

### 12.2 MLP 测试

| 测试对象 | 关键用例 |
|---|---|
| 特征编码 | 空槽位、主词条、副词条索引正确 |
| 前向传播 | 输出 shape = 10 |
| masked softmax | 非法词条概率为 0 |
| checkpoint | 保存后可加载，预测一致 |

### 12.3 集成测试

- 录入事件 → 保存命中 → 右侧预测刷新。
- 导出 Excel / JSON / CSV。
- 关闭应用 → 重开 → 历史记录恢复。
- 模型文件缺失 → 自动降级频率基线。

---

## 13. 已修正的问题清单

相对原 `DEVELOPMENT_DESIGN.md`，本修订版修正：

- 不再默认引入 FastAPI 后端。
- 不再把 `requests` 误称为标准库。
- 暂缓 RewardModel，避免错误负样本假设。
- 将 BatchNorm 改为更适合小 batch 的 LayerNorm。
- 将固定准确率目标改为相对基线提升。
- 将 `/analysis` 从 GET 修订为 POST。
- 移除 `create_event()` 后在线训练触发点。
- 增加 SQLite WAL / busy_timeout 建议。
- 明确 PyTorch 打包风险。
- 将在线学习和 Transformer 后置为实验阶段。

---

## 14. 审批建议

建议按本修订版推进：

```text
批准 M1 + M2 立即开发；
M3 在样本量达到 300 条后启动；
M4~M6 暂不开发，仅保留设计。
```

这样能保证工具持续可用，同时逐步增加预测能力，避免一次性引入过多复杂系统。

---

文档版本：v1.1-revised  
修订日期：2026-06-29  
修订依据：对 `DEVELOPMENT_DESIGN.md` 的可实现性、复杂度和风险审查
