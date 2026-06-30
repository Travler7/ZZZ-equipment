# 装备强化预测模型系统 · 开发设计文档

> 基于「需求.md」「装备系统.md」「README.md」及已批准的架构方案编写。
> 本文档为 M1~M7 阶段的详细技术规格，不包含具体代码实现。

---

## 目录

1. [系统架构总览](#1-系统架构总览)
2. [数据层设计](#2-数据层设计)
3. [特征工程规范](#3-特征工程规范)
4. [模型层设计](#4-模型层设计)
5. [训练体系设计](#5-训练体系设计)
6. [API 接口规范](#6-api-接口规范)
7. [桌面应用集成方案](#7-桌面应用集成方案)
8. [评估体系](#8-评估体系)
9. [分阶段实现计划](#9-分阶段实现计划)
10. [测试策略](#10-测试策略)

---

## 1. 系统架构总览

### 1.1 物理架构

```
┌──────────────────────────────────────────────────────────────────┐
│                        用户电脑 (Windows)                         │
│                                                                  │
│  ┌─────────────────────┐          ┌─────────────────────────────┐│
│  │  desktop_app.py      │  HTTP    │  backend/ (FastAPI + uvicorn)││
│  │  (Tkinter GUI)       │◄────────►│  localhost:8000              ││
│  │                      │  REST   │                              ││
│  │  数据录入 / 预测展示  │          │  PyTorch 模型推理 + 训练     ││
│  └─────────┬────────────┘          └──────────┬──────────────────┘│
│            │                                  │                   │
│            │         共享 SQLite               │                   │
│            └──────────┬───────────────────────┘                   │
│                       ▼                                           │
│            ┌─────────────────────┐                                │
│            │  data/               │                                │
│            │  equipment_events.   │                                │
│            │  sqlite3             │                                │
│            └─────────────────────┘                                │
└──────────────────────────────────────────────────────────────────┘
```

- **桌面应用**和**后端服务**运行在同一台机器上
- 两者共享同一个 SQLite 数据库文件
- 桌面应用通过 `requests` 库调用后端 REST API
- 后端不可用时，桌面应用自动降级为本地频率基线

### 1.2 逻辑架构

```
┌──────────────────────────────────────────────────────────────┐
│                        API 层 (FastAPI Router)                 │
│  /predict    /train/batch    /train/online    /feedback       │
│  /analysis   /model/info     /health                          │
└──────────────────────────┬───────────────────────────────────┘
                           │
              ┌────────────┼────────────┐
              ▼            │            ▼
┌──────────────────┐       │    ┌──────────────────┐
│   推理服务         │       │    │   训练服务         │
│  - 特征编码        │       │    │  - 监督训练        │
│  - 模型前向传播    │       │    │  - 奖励模型训练    │
│  - Mask 应用       │       │    │  - 在线增量更新    │
│  - Top-K 排序      │       │    │  - 批量重训练      │
└────────┬──────────┘       │    └────────┬─────────┘
         │                  │             │
         └──────────────────┼─────────────┘
                            ▼
┌──────────────────────────────────────────────────────────────┐
│                        模型层 (PyTorch nn.Module)              │
│                                                               │
│  ┌──────────┐    ┌──────────────┐    ┌──────────────┐        │
│  │ Encoder  │───►│ Predictor    │    │ RewardModel  │        │
│  │ (共享)    │    │ → MaskedSoftmax│   │ → Sigmoid    │        │
│  └──────────┘    └──────────────┘    └──────────────┘        │
│                                                               │
│  ┌──────────────────────────────────────────────────┐        │
│  │ ModelEnsemble (版本管理 / 保存 / 加载 / 降级)      │        │
│  └──────────────────────────────────────────────────┘        │
└──────────────────────────────────────────────────────────────┘
                            │
                            ▼
┌──────────────────────────────────────────────────────────────┐
│                      数据层                                   │
│  ┌────────────────┐  ┌────────────────┐  ┌──────────────┐   │
│  │ SQLite 读取     │  │ Dataset 封装    │  │ 反馈数据存储  │   │
│  │ (events 表)     │  │ (PyTorch)      │  │ (feedbacks 表)│   │
│  └────────────────┘  └────────────────┘  └──────────────┘   │
└──────────────────────────────────────────────────────────────┘
```

---

## 2. 数据层设计

### 2.1 数据库新增表

在现有 `events` 表基础上，新增两张表：

#### 2.1.1 `feedbacks` 表 — 用户反馈记录

```sql
CREATE TABLE IF NOT EXISTS feedbacks (
    feedback_id  INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id     INTEGER NOT NULL,
    timestamp    TEXT NOT NULL,
    predicted_affix TEXT NOT NULL,
    actual_affix    TEXT NOT NULL,
    user_rating  TEXT NOT NULL CHECK(user_rating IN ('correct', 'wrong', 'partial')),
    user_note    TEXT NOT NULL DEFAULT '',
    model_version TEXT NOT NULL DEFAULT '',
    FOREIGN KEY (event_id) REFERENCES events(event_id)
);
```

字段说明：
| 字段 | 类型 | 说明 |
|------|------|------|
| `feedback_id` | INTEGER | 自增主键 |
| `event_id` | INTEGER | 关联的强化事件 ID |
| `predicted_affix` | TEXT | 模型当时预测的词条 |
| `actual_affix` | TEXT | 实际命中的词条（＝ `events.hit_affix`） |
| `user_rating` | TEXT | 用户主观评价：`correct` / `wrong` / `partial` |
| `user_note` | TEXT | 用户自由文本备注 |
| `model_version` | TEXT | 做出该预测时的模型版本号 |

#### 2.1.2 `model_versions` 表 — 模型版本记录

```sql
CREATE TABLE IF NOT EXISTS model_versions (
    version_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    version_name  TEXT NOT NULL UNIQUE,
    created_at    TEXT NOT NULL,
    model_type    TEXT NOT NULL,          -- 'mlp' | 'transformer'
    encoder_params INTEGER NOT NULL,      -- 参数量
    predictor_params INTEGER NOT NULL,
    reward_params  INTEGER NOT NULL,
    train_samples  INTEGER NOT NULL,      -- 训练样本数
    top1_accuracy  REAL,                  -- 验证集 Top-1 准确率
    top3_accuracy  REAL,                  -- 验证集 Top-3 准确率
    ece            REAL,                  -- 校准误差
    checkpoint_path TEXT NOT NULL,        -- 模型文件路径
    notes          TEXT NOT NULL DEFAULT ''
);
```

### 2.2 数据加载器设计

`training/data_loader.py` 负责从 SQLite 读取数据，构造 PyTorch Dataset。

**数据流**：

```
SQLite events 表
    │
    ▼
fetch_events() → List[dict]
    │  每条 event 包含完整字段
    ▼
filter: hit_affix IS NOT NULL (只使用有标签的事件)
    │
    ▼
EventDataset(torch.utils.data.Dataset)
    │  __getitem__(idx) → (features_dict, label_index)
    │  features_dict = {
    │      "main_stat": int,        # 0~12
    │      "subs_before": [int],    # 长度 4，空位=-1
    │      "event_type": int,       # 0=fill, 1=full
    │      "strengthen_seq": float, # 可为 0
    │      "mask": [bool],          # 长度 10，True=可选
    │      "allowed_set_indices": [int],  # 合法词条索引列表
    │  }
    │  label_index: int             # 0~9，实际命中词条在 SUB_POOL 中的索引
    ▼
DataLoader(batch_size=32, shuffle=True)
```

**关键设计决策**：
- 只使用 `hit_affix IS NOT NULL` 的事件进行训练（未填命中词条的记录不参与训练）
- `strengthen_seq` 为空时填充为 `0`
- 训练/验证集按 80/20 随机分割
- 支持按时间排序的增量加载（用于模拟在线学习场景）

---

## 3. 特征工程规范

### 3.1 词条到索引的映射

```python
# 副词条池（用于预测目标）
SUB_POOL = ["生命", "攻击", "防御", "暴击%", "爆伤%", "生命%", "攻击%", "防御%", "异常精通", "穿透值"]
# 索引:     0       1       2       3        4        5       6       7       8         9

# 主词条池（用于输入特征）
MAIN_POOL = [
    "生命", "攻击", "防御", "暴击%", "爆伤%", "生命%", "攻击%", "防御%",
    "异常精通", "属性伤害%", "穿透率%", "异常掌控%", "能量恢复效率%"
]
# 索引: 0~12

# 空位表示（subs_before 中的 null）
EMPTY_SLOT_INDEX = -1
```

### 3.2 特征编码详细说明

| 特征名 | 原始类型 | 编码方式 | 输出维度 | 说明 |
|--------|----------|----------|----------|------|
| `main_stat` | str (13类) | `nn.Embedding(13, 16)` | 16 | 主词条类别嵌入 |
| `subs_before[0]` | str or None (11类) | `nn.Embedding(11, 16)` + position encoding | 16 | 含"空"类 |
| `subs_before[1]` | 同上 | 同上 | 16 | |
| `subs_before[2]` | 同上 | 同上 | 16 | |
| `subs_before[3]` | 同上 | 同上 | 16 | |
| `event_type` | str (2类) | `nn.Embedding(2, 8)` | 8 | fill / full |
| `strengthen_seq` | int (1~15 or None) | `Linear(1, 4)` → ReLU | 4 | None→填0 |
| **拼接后** | — | Concat | **16+64+8+4 = 92** | MLP Encoder 输入 |

### 3.3 Mask 构建逻辑

```python
def build_mask(main_stat: str, subs_before: list[str | None]) -> torch.Tensor:
    """
    返回 shape=(10,) 的 bool tensor，True 表示可选词条。
    
    规则：
    1. 补腿 (<4): mask = SUB_POOL - subs_before - main_stat (如果 main_stat 在 SUB_POOL 中)
    2. 满腿 (=4): mask = subs_before 本身
    """
    subs = [s for s in subs_before if s is not None]
    
    if len(subs) >= 4:
        # 满腿：只能在已有词条中强化
        return tensor([s in subs for s in SUB_POOL])  # bool
    
    # 补腿：排除已有词条和主词条
    blocked = set(subs)
    if main_stat in SUB_POOL:
        blocked.add(main_stat)
    return tensor([s not in blocked for s in SUB_POOL])  # bool
```

### 3.4 数据增强策略

| 策略 | 说明 | 适用条件 |
|------|------|----------|
| 槽位排列置换 | 对 `subs_before` 的 4 个槽位做全排列，保持 mask 不变 | 补腿状态 (fill)，因为槽位顺序无实际意义 |
| 负样本采样 | 从 `allowed_set` 中采样未命中词条作为负样本 | 仅用于 RewardModel 训练 |
| 时序加权 | 为近期事件赋予更高的采样权重 | 批量训练时 |

---

## 4. 模型层设计

### 4.1 MLP Encoder（M2 基线）

```
输入特征 (各 Embedding 后拼接)
    │  dim = 16 + 64 + 8 + 4 = 92
    ▼
Linear(92, 128)
    │  BatchNorm1d(128)
    ▼
ReLU
    │  Dropout(0.1)
    ▼
Linear(128, 64)
    │  BatchNorm1d(64)
    ▼
ReLU → 输出 h (dim=64)
```

**设计说明**：
- 两层 MLP，逐步压缩维度
- BatchNorm 保证训练稳定性
- Dropout 防止小样本过拟合
- 参数量 ≈ 92×128 + 128 + 128×64 + 64 ≈ 20K

### 4.2 Transformer Encoder（M6 升级）

```
输入: 5 个 token (main_stat + 4 个 subs_before 槽位)
    │  每个 token = Embedding(类别) + LearnablePositionEncoding
    │  token_dim = 64
    ▼
TransformerEncoderLayer × 2
    │  d_model=64, nhead=4, dim_feedforward=128
    │  dropout=0.1, activation=gelu
    ▼
Mean Pooling over 5 tokens
    │  dim = 64
    ▼
Linear(64, 64) → LayerNorm → GELU → 输出 h (dim=64)
```

**设计说明**：
- 只用 Encoder 部分（类似 BERT），不需要 Decoder
- 2 层 Self-Attention 足够捕捉 5 个 token 间的交互（如"暴击% 主词条 + 爆伤% 副词条"的组合模式）
- 4 个注意力头分别关注：词条类型、数值形式（% vs 非%）、主副关系、空位模式
- 参数量 ≈ 词条嵌入 + Transformer 层 ≈ 35K
- 数据量 ≥ 500 条后切换此架构

### 4.3 PredictionModel（预测模型）

```
Encoder(s) → h (dim=64)
    │
    ▼
Linear(64, 32)
    │  ReLU
    │  Dropout(0.1)
    ▼
Linear(32, 10)  →  logits (未归一化，dim=10)
    │
    ▼
Mask 应用: logits[~mask] = -inf
    │
    ▼
Softmax(dim=-1)  →  P(hit_affix | s)  ∈ R^10, Σ=1.0
```

**损失函数**：

```python
# 主损失：Cross-Entropy
loss_ce = F.cross_entropy(logits, label_index)

# 可选：Label Smoothing（当数据 >500 条时启用）
# loss = F.cross_entropy(logits, label_index, label_smoothing=0.05)
```

### 4.4 RewardModel（奖励模型）

```
Encoder(s) → h (dim=64)
    │
    ├──→ h (64 dim)
    │
    ▼
Concat(h, affix_embedding)
    │  affix_embedding: nn.Embedding(10, 16) → 目标词条的嵌入
    │  concat_dim = 64 + 16 = 80
    ▼
Linear(80, 32) → ReLU → Dropout(0.1)
    ▼
Linear(32, 1) → Sigmoid
    ▼
R(s, affix) ∈ [0, 1]
```

**训练数据构造**（每个 event 生成多个样本）：

```python
for event in labeled_events:
    state = encode(event)
    allowed = event["allowed_set"]
    
    # 正样本：实际命中的词条
    positive_sample = (state, event["hit_affix"], label=1.0)
    
    # 负样本：合法但未命中的词条（最多采样 3 个）
    negative_pool = [a for a in allowed if a != event["hit_affix"]]
    n_neg = min(3, len(negative_pool))
    negative_samples = [(state, a, label=0.0) for a in random.sample(negative_pool, n_neg)]
```

**损失函数**：Binary Cross-Entropy

**奖励模型对预测模型的反馈**：

```python
# 在批量训练中，奖励模型为预测损失提供加权
with torch.no_grad():
    rewards = reward_model(states, predicted_affixes)  # [batch, 1]
    weights = rewards / rewards.sum() * len(rewards)    # 归一化权重

# 加权 CE Loss
loss_weighted = -(weights * F.log_softmax(logits, dim=-1)[range(batch), labels]).mean()

# 混合损失
loss = alpha * loss_ce + (1 - alpha) * loss_weighted
# alpha 初始 0.7，随训练逐步衰减到 0.3（越来越信任 Reward）
```

### 4.5 ModelEnsemble（模型集成管理器）

**职责**：
1. 管理 Encoder + Predictor + Reward 三个模块的协同
2. 模型保存/加载（PyTorch checkpoint）
3. 版本管理（记录每次训练的版本信息到 `model_versions` 表）
4. 降级处理（模型未就绪时返回频率基线）

**checkpoint 格式**：

```python
checkpoint = {
    "version": "v1.0.0",
    "encoder_state_dict": encoder.state_dict(),
    "predictor_state_dict": predictor.state_dict(),
    "reward_state_dict": reward.state_dict(),
    "encoder_type": "mlp",  # "mlp" | "transformer"
    "config": {
        "encoder_dim": 64,
        "num_sub_pool": 10,
        "num_main_pool": 13,
    },
    "metrics": {
        "top1_accuracy": 0.35,
        "top3_accuracy": 0.68,
        "ece": 0.08,
        "train_samples": 856,
    },
    "timestamp": "2026-06-29T20:00:00",
}
```

---

## 5. 训练体系设计

### 5.1 三阶段训练流程

```
┌──────────────────────────────────────────────────────────────┐
│ Phase 1: 监督预训练 (Supervised Pretraining)                  │
│                                                               │
│  触发条件: 首次启动 或 用户手动触发                             │
│  输入: 所有 hit_affix IS NOT NULL 的事件                       │
│  过程:                                                        │
│    1. 80/20 分割训练集/验证集                                  │
│    2. 训练 Encoder + Predictor (Reward 不参与)                 │
│    3. epochs=50, batch_size=32, lr=1e-3, AdamW                │
│    4. Early Stopping: 验证 loss 连续 10 epoch 不降则停止       │
│    5. 保存最佳 checkpoint                                      │
│  评估: Top-1/3 Accuracy, Perplexity, Mask Violation=0          │
└──────────────────────────────────────────────────────────────┘
                           │
                           ▼
┌──────────────────────────────────────────────────────────────┐
│ Phase 2: 奖励模型训练 (Reward Model Training)                  │
│                                                               │
│  触发条件: Phase 1 完成后自动执行                               │
│  输入: 所有 labeled 事件 + Phase 1 训练好的 Encoder             │
│  过程:                                                        │
│    1. 从每个事件构造正负样本 (正:1个, 负:最多3个)               │
│    2. 冻结 Encoder 权重，只训练 RewardModel 头部               │
│    3. epochs=30, batch_size=64, lr=5e-4, AdamW                │
│    4. 保存 checkpoint                                          │
│  评估: BCE Loss, 正负样本分类 AUC                               │
└──────────────────────────────────────────────────────────────┘
                           │
                           ▼
┌──────────────────────────────────────────────────────────────┐
│ Phase 3: 迭代优化 (Iterative Refinement)                      │
│                                                               │
│  3.1 在线增量更新 (每条新事件):                                 │
│    - 触发: 每次 POST /train/online                             │
│    - 过程: 单步 SGD 更新 Predictor + Reward                    │
│    - lr=1e-4 (比批量训练小一个数量级)                           │
│    - 同步更新模型版本号的 minor 位                              │
│                                                               │
│  3.2 批量重训练 (触发条件满足时):                               │
│    - 触发:                                                     │
│      · 新增记录 ≥ 100 条 (自上次批量训练)                      │
│      · 用户手动 POST /train/batch                              │
│      · 启动时检测数据量增长 ≥ 20%                              │
│    - 过程: 执行完整 Phase 1 + Phase 2，使用全量数据             │
│    - 更新模型版本号的 major 位                                  │
│    - 生成新旧模型对比报告                                       │
└──────────────────────────────────────────────────────────────┘
```

### 5.2 训练超参数配置

| 参数 | Phase 1 (监督) | Phase 2 (奖励) | Phase 3 (在线) | Phase 3 (批量) |
|------|---------------|---------------|---------------|---------------|
| Optimizer | AdamW | AdamW | SGD | AdamW |
| Learning Rate | 1e-3 | 5e-4 | 1e-4 | 1e-3 |
| Batch Size | 32 | 64 | 1 (单样本) | 32 |
| Epochs | 50 (early stop) | 30 | — | 50 (early stop) |
| Weight Decay | 1e-4 | 1e-4 | 0 | 1e-4 |
| Dropout | 0.1 | 0.1 | — | 0.1 |
| LR Scheduler | CosineAnnealing | CosineAnnealing | — | CosineAnnealing |
| Early Stop Patience | 10 epochs | 10 epochs | — | 10 epochs |

### 5.3 训练调度器

`training/scheduler.py` 的调度逻辑：

```
启动时:
  ├── 检查 models/checkpoints/ 是否有已保存模型
  │   ├── 有: 加载最新版本，计算"上次训练后新增数据量"
  │   │   ├── 新增 ≥ 100 条 → 自动触发批量重训练
  │   │   ├── 新增 ≥ 20% → 自动触发批量重训练
  │   │   └── 否则 → 使用现有模型
  │   └── 无: 进入"未训练"状态，API 返回频率基线
  │
运行时:
  ├── 每条 /train/online → 执行在线更新，计数器 +1
  │   └── 计数器 ≥ 100 → 标记"建议批量训练"
  ├── /train/batch → 执行批量训练，计数器归零
  └── /feedback → 记录反馈，不触发训练

模型状态机:
  UNTRAINED ──(Phase 1 完成)──► PRETRAINED ──(Phase 2 完成)──► READY
      ▲                              │                            │
      │                              │                            │
      └──────────────────────────────┴────────────────────────────┘
                 (数据不足 / 训练失败等异常)
```

### 5.4 防止灾难性遗忘

在线增量学习可能让模型"忘记"早期学到的模式。应对策略：

1. **经验回放**：在线更新时，从历史数据中随机采样 4 条作为上下文
2. **学习率衰减**：在线更新使用极低学习率（1e-4）
3. **弹性权重固化 (EWC)**：对重要参数施加正则化，限制其偏离批量训练结果
4. **定期批量重训**：每 100 条重新全量训练，从根本上解决遗忘

---

## 6. API 接口规范

### 6.1 通用规范

- **Base URL**: `http://localhost:8000/api/v1`
- **Content-Type**: `application/json`
- **编码**: UTF-8
- **错误响应格式**:

```json
{
  "error": true,
  "code": "MODEL_NOT_READY",
  "message": "模型尚未训练，请先触发批量训练"
}
```

### 6.2 端点详细规格

#### 6.2.1 `GET /health` — 健康检查

**用途**: 桌面应用检测后端是否在线。

```
Response 200:
{
  "status": "ok",
  "model_ready": true,
  "model_version": "v1.2.0",
  "database_connected": true,
  "uptime_seconds": 3600
}
```

#### 6.2.2 `POST /predict` — 预测

**用途**: 给定当前装备状态，返回模型预测的概率分布。

```
Request:
{
  "main_stat": "暴击%",
  "subs_before": ["攻击%", "防御%", null, null],
  "strengthen_seq": 3
}

Response 200 (模型就绪):
{
  "predictions": [
    {"affix": "生命",   "probability": 0.32, "confidence": 0.78},
    {"affix": "爆伤%",  "probability": 0.25, "confidence": 0.65},
    {"affix": "穿透值", "probability": 0.15, "confidence": 0.52},
    {"affix": "生命%",  "probability": 0.12, "confidence": 0.41},
    ...
  ],
  "mask": ["生命", "防御", "暴击%", "爆伤%", "生命%", "攻击%", "防御%", "异常精通", "穿透值"],
  "model_version": "v1.2.0",
  "event_type": "fill"
}

Response 200 (模型未就绪，降级为频率基线):
{
  "predictions": [...],   // 频率基线结果
  "mask": [...],
  "model_version": "fallback",
  "fallback": true,
  "message": "模型尚未训练，当前为频率基线预测"
}
```

**处理流程**：
1. 校验输入合法性（主词条在 MAIN_POOL，副词条在 SUB_POOL，不重复）
2. 构建 mask
3. 调用模型前向传播
4. 对预测结果按概率降序排列
5. 调用 RewardModel 为每个预测计算置信度
6. 返回完整结果

#### 6.2.3 `POST /train/batch` — 批量训练

**用途**: 触发全量批量重训练。

```
Request:
{
  "force": false    // true = 强制重训即使数据未增长
}

Response 202:
{
  "accepted": true,
  "message": "批量训练已启动",
  "task_id": "train_20260629_200000",
  "current_samples": 856,
  "estimated_seconds": 30
}
```

**注**: 训练为异步执行，可通过 `GET /model/info` 查看进度。

#### 6.2.4 `POST /train/online` — 在线更新

**用途**: 桌面应用记录新事件后自动调用，执行单步在线学习。

```
Request:
{
  "event_id": 123,
  "main_stat": "暴击%",
  "subs_before": ["攻击%", "防御%", null, null],
  "hit_affix": "生命%",
  "event_type": "fill",
  "strengthen_seq": 3
}

Response 200:
{
  "ok": true,
  "loss_ce": 1.85,
  "loss_reward": 0.42,
  "samples_since_last_batch": 47
}
```

#### 6.2.5 `POST /feedback` — 用户反馈

**用途**: 用户对某次预测结果的主观评价。

```
Request:
{
  "event_id": 123,
  "predicted_affix": "生命",
  "actual_affix": "爆伤%",
  "user_rating": "wrong",
  "user_note": "感觉最近爆伤概率变高了"
}

Response 200:
{
  "ok": true,
  "feedback_id": 42,
  "message": "感谢反馈，已记录"
}
```

**处理流程**：
1. 验证 `event_id` 存在且 `hit_affix` 已填充
2. 写入 `feedbacks` 表
3. 如果反馈量积累到 50 条，标记为可用于 Reward 模型微调
4. 返回确认

#### 6.2.6 `GET /analysis` — 模型分析数据

**用途**: 桌面应用右栏刷新时调用，获取 Top-K、Mask、数据质量。

```
Response 200:
{
  "top_k": [
    {"affix": "生命", "probability": 0.32, "confidence": 0.78},
    {"affix": "爆伤%", "probability": 0.25, "confidence": 0.65},
    {"affix": "穿透值", "probability": 0.15, "confidence": 0.52}
  ],
  "mask": {
    "生命": "可选", "攻击": "禁止", ...  // 10 个词条的状态
  },
  "data_quality": {
    "total_samples": 856,
    "completed": 823,
    "mask_violations": 0,
    "feedbacks": 42
  },
  "model_version": "v1.2.0",
  "fallback": false
}
```

#### 6.2.7 `GET /model/info` — 模型信息

**用途**: 查看当前模型状态。

```
Response 200:
{
  "model_version": "v1.2.0",
  "model_type": "mlp",
  "status": "ready",           // "untrained" | "training" | "ready"
  "parameters": {
    "encoder": 20128,
    "predictor": 2210,
    "reward": 3633,
    "total": 25971
  },
  "training": {
    "train_samples": 856,
    "last_batch_train": "2026-06-29T19:30:00",
    "online_updates_since_batch": 47,
    "top1_accuracy": 0.35,
    "top3_accuracy": 0.68
  }
}
```

---

## 7. 桌面应用集成方案

### 7.1 修改 `desktop_app.py` 变更清单

| 序号 | 修改位置 | 变更内容 |
|------|----------|----------|
| 1 | 文件头部 | 新增 `import requests`, `import threading` |
| 2 | 类常量区 | 新增 `API_BASE = "http://localhost:8000/api/v1"` |
| 3 | `build_menu()` | "设置"菜单下新增"模型训练"项 → `POST /train/batch` |
| 4 | `build_right()` | `self.top_list` 增加 `confidence` 列 |
| 5 | 新增方法 `api_request()` | 通用 HTTP 请求封装，含超时和异常处理 |
| 6 | 新增方法 `is_backend_available()` | 调用 `GET /health` 检测后端状态 |
| 7 | `refresh_analysis()` | 优先调用 `/analysis`，失败回退到本地频率基线 |
| 8 | `save_hit()` | 完成后自动调用 `POST /train/online` (异步) |
| 9 | `create_event()` | 完成后自动调用 `POST /train/online` (异步) |
| 10 | `build_right()` 新增 | 预测结果旁增加"✓正确 / ✗错误"快捷反馈按钮 |
| 11 | `build_ui()` top栏 | 状态栏新增模型状态指示（版本号 / 未就绪） |
| 12 | 新增方法 `submit_feedback()` | 调用 `POST /feedback` |

### 7.2 降级策略

```
refresh_analysis() 流程:
  1. 尝试调用 GET /analysis (timeout=2s)
     ├── 成功 → 使用模型预测结果更新右栏
     │   └── 状态栏显示: "模型 v1.2.0"
     └── 失败 (连接超时/拒绝/HTTP错误)
         ├── 静默降级，不弹错误提示
         ├── 使用本地 Counter 频率基线 (当前已有逻辑)
         ├── status_var 标识: "(离线模式)"
         └── 下次 refresh 时重新尝试连接
```

### 7.3 异步调用策略

所有后端调用必须异步执行，不阻塞 UI 线程：

```python
def _async_call(self, fn, *args, **kwargs):
    """在后台线程执行 API 调用"""
    def run():
        try:
            fn(*args, **kwargs)
        except Exception:
            pass  # 静默失败，降级处理
    threading.Thread(target=run, daemon=True).start()

# 使用示例
def save_hit(self):
    # ... 保存逻辑 ...
    self._async_call(self._post_online_update, event)
```

---

## 8. 评估体系

### 8.1 核心评估指标

#### 8.1.1 Top-K Accuracy

```python
def top_k_accuracy(logits, labels, mask, k=1):
    """计算 Top-K 准确率"""
    logits = logits.clone()
    logits[~mask] = -float('inf')          # 应用 mask
    _, topk_indices = logits.topk(k, dim=-1)
    correct = (topk_indices == labels.unsqueeze(-1)).any(dim=-1)
    return correct.float().mean().item()
```

| 指标 | 计算 | 目标 (MLP) | 目标 (Transformer) |
|------|------|-----------|-------------------|
| Top-1 | 最高概率词条 = 实际命中 | > 30% | > 35% |
| Top-3 | 实际命中在 Top-3 内 | > 60% | > 68% |

**基线参考**：
- 均匀分布 Top-1 = 1/|mask| ≈ 11~17%（取决于 mask 大小）
- 频率基线 ≈ 15~25%

#### 8.1.2 Expected Calibration Error (ECE)

衡量预测置信度与实际准确率的对齐程度。

```python
def expected_calibration_error(confidences, accuracies, n_bins=10):
    """
    confidences: 模型对每个预测的最高概率值 [N]
    accuracies: 该预测是否正确 [N] (0/1)
    
    将 [0,1] 分 n_bins 个区间，计算每个 bin 内：
      |avg_confidence - avg_accuracy| × bin_count / N
    """
    # 详见 utils/metrics.py
```

目标：ECE < 0.1

#### 8.1.3 Mask Violation Rate

```python
def mask_violation_rate(predictions, mask):
    """
    predictions 的最高概率词条是否在 mask 之外
    必须始终为 0%
    """
    top1_idx = predictions.argmax(dim=-1)
    violations = (~mask[range(len(top1_idx)), top1_idx]).sum()
    return violations.item() / len(predictions)
```

目标：**必须 = 0%**，任何 >0 都是 bug。

#### 8.1.4 Perplexity

```python
def perplexity(loss_ce):
    return torch.exp(loss_ce).item()
```

- 均匀分布（|mask|=8 时）：Perplexity ≈ 8.0
- 目标：< 5.0（MLP），< 4.0（Transformer）

### 8.2 评估流程

```
批量训练完成后:
  1. 加载验证集 (20% 数据)
  2. 前向传播获取 logits
  3. 计算 Top-1/3 Accuracy
  4. 计算 ECE (bins=10)
  5. 验证 Mask Violation = 0
  6. 计算 Perplexity
  7. 写入 model_versions 表
  8. 与上一版本对比 (若存在):
     ├── Top-1 提升 → 保留新模型
     ├── Top-1 下降 >5% → 保留旧模型, 标记新模型为 "degraded"
     └── 其他 → 保留新模型
```

### 8.3 对比基准

| 方法 | 说明 | 预期 Top-1 |
|------|------|-----------|
| Uniform | 均匀分布在 mask 上 | 1/|mask| (~12%) |
| Frequency | 当前实现，基于全局频率计数 | 15~25% |
| Conditional Freq | 按 main_stat + event_type 分组频率 | 20~28% |
| MLP (M2) | 本方案 MLP 模型 | 30~38% |
| Transformer (M6) | 本方案 Transformer 模型 | 35~42% |

---

## 9. 分阶段实现计划

### M1: 基础后端 + 用户反馈

**目标**: 可启动的 FastAPI 服务，能连接数据库，反馈端点可用。

**产出物**:
- `backend/main.py` — FastAPI 入口，注册路由，health check
- `backend/config.py` — 配置管理
- `backend/utils/__init__.py` + `feature.py` — 特征工程函数
- `backend/training/__init__.py` + `data_loader.py` — 数据库读取
- `backend/api/__init__.py` + `feedback.py` — `/feedback` 端点
- `backend/requirements.txt` — 依赖清单
- 新增 `feedbacks` 表和 `model_versions` 表到数据库

**验证**: 启动 uvicorn → `GET /health` 返回 200 → `POST /feedback` 写入数据库

### M2: MLP 基线模型

**目标**: 完成监督预训练闭环，可实现端到端预测。

**产出物**:
- `backend/models/__init__.py` + `encoder.py` — MLP Encoder
- `backend/models/predictor.py` — PredictionModel
- `backend/models/ensemble.py` — 模型管理器
- `backend/training/supervised.py` — 监督预训练脚本
- `backend/api/predict.py` — `/predict` 端点
- `backend/api/train.py` — `/train/batch` 端点
- `backend/api/` 新增 `/analysis`, `/model/info`

**验证**: 用历史数据训练 → 预测 Top-1 > 频率基线 → 模型正确保存和加载

### M3: 奖励模型

**目标**: 输出置信度评分，实现加权反馈训练。

**产出物**:
- `backend/models/reward.py` — RewardModel
- `backend/training/reward_train.py` — 奖励模型训练
- 修改 `supervised.py` — 集成 Reward 加权损失

**验证**: Reward 输出的置信度与实际准确率正相关 → ECE < 0.15

### M4: 在线学习

**目标**: 边记录边学习，自动调度批量重训。

**产出物**:
- `backend/training/online.py` — 在线增量更新
- `backend/training/scheduler.py` — 训练调度器
- `backend/api/train.py` 新增 `/train/online`

**验证**: 逐条录入事件 → 准确率递增 → 100 条后自动触发批量重训

### M5: 桌面端集成

**目标**: 桌面应用完整接入模型服务。

**产出物**:
- `desktop_app.py` 按第 7 节清单修改
- 降级策略验证

**验证**: 启动后端 → 启动桌面应用 → 右栏显示模型预测 → 录入事件 → 自动上报

### M6: Transformer 升级

**目标**: 数据 ≥500 条后升级架构。

**产出物**:
- `backend/models/encoder.py` 新增 TransformerEncoder 类
- 对比评估脚本
- 架构切换逻辑

**验证**: Transformer Top-1 > MLP Top-1 → 对比报告

### M7: 高级特性

**目标**: 完整的智能预测系统。

**产出物**:
- 不确定性估计（MC Dropout / Ensemble）
- 模型可解释性（注意力权重可视化、特征重要性）
- A/B 测试框架（同时运行两个模型版本对比）

---

## 10. 测试策略

### 10.1 单元测试

| 测试文件 | 测试对象 | 关键用例 |
|----------|----------|----------|
| `tests/test_encoder.py` | Encoder | 输入/输出维度正确；空槽位编码正确；不同 encoder_type 切换 |
| `tests/test_predictor.py` | PredictionModel | Mask 后概率分布和为 1；非法词条概率为 0；填充/满腿两种模式 |
| `tests/test_reward.py` | RewardModel | 输出范围 [0,1]；正样本得分 > 负样本得分（统计显著性） |
| `tests/test_feature.py` | 特征工程 | build_mask 补腿/满腿正确性；词条索引映射正确；subs 归一化 |

### 10.2 集成测试

| 测试文件 | 测试对象 | 关键用例 |
|----------|----------|----------|
| `tests/test_api.py` | API 端点 | 完整请求/响应格式验证；模型未就绪降级；并发请求 |

### 10.3 离线评估

- 在历史数据上 80/20 split
- 对比：Uniform / Frequency / MLP / Transformer 四组
- 输出：Top-1/3 准确率 + ECE + Perplexity

### 10.4 在线学习模拟

- 按时间顺序逐条喂入事件
- 每 10 条记录一次 Top-1 准确率
- 绘制学习曲线：准确率应随数据量增加而单调上升
- 验证 100 条后批量重训触发正确

---

## 附录 A: 依赖清单

```
# backend/requirements.txt
fastapi>=0.110.0
uvicorn[standard]>=0.27.0
torch>=2.0.0
pandas>=2.0.0
numpy>=1.24.0
pydantic>=2.0.0
```

桌面应用额外依赖（已在用）：
```
# 无额外新增，使用标准库 requests（需确认是否存在，否则添加）
# 或使用 urllib.request（标准库，无需安装）
```

## 附录 B: 数据库迁移步骤

```
1. 检测 feedBacks 表是否存在
2. 不存在 → CREATE TABLE feedbacks (...)
3. 检测 model_versions 表是否存在
4. 不存在 → CREATE TABLE model_versions (...)
5. 迁移在 backend 启动时自动执行（init_db 逻辑）
```

---

> 文档版本: v1.0 | 日期: 2026-06-29 | 基于批准方案 `serialized-knitting-newt.md` 编写
