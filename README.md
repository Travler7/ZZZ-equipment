# 装备强化数据采集与预测系统

基于 `装备系统.md` 和 `需求.md` 的 P0/P1 MVP 实现。

## 已实现

- 左栏选择主词条与最多 4 个副词条
- 记录独立强化事件
- 命中词条下拉仅显示当前合法集合
- 补腿 / 满腿行视觉区分
- 暴击% / 爆伤% 命中高亮
- 表格选中行深色高亮
- 副词条按勾选顺序显示 1 / 2 / 3 / 4 编号
- 命中词条冲突时显示明确错误提示
- 备注编辑
- 撤销最近一条记录
- SQLite 本地持久化
- 顶部“设置 > 导出数据”支持 Excel（.xlsx）/ JSON / CSV 导出
- 导出默认文件名使用年月日，如 `20260629-装备强化记录.xlsx`
- 右栏预留模型预测区，并展示当前 mask、Top-K 频率基线和数据质量

## 开发运行

```bash
python desktop_app.py
```

## 打包 exe

```bash
pyinstaller --noconfirm --windowed --onefile --name 装备强化预测 desktop_app.py
```

打包完成后 exe 位于：

```text
dist/装备强化预测.exe
```

SQLite 数据文件会自动创建在程序同级目录下的 `data/equipment_events.sqlite3`。
