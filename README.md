# ZZZ Equipment Enhancement Predictor

简体中文 | [English](README_EN.md)

> Beta 版本。一个面向 **ZZZ（绝区零）** 的非官方装备强化数据采集与词条预测工具。

## 项目简介

工具用于记录独立强化事件：

```text
主词条 + 强化前副词条集合 -> 实际命中词条
```

它提供 Windows 桌面 GUI、本地 SQLite 持久化、Excel / JSON / CSV 导出、Mask 可视化，以及轻量级本地频率预测。

## 当前状态

当前版本：**Beta**

已实现：

- ZZZ 装备强化记录桌面 GUI
- 主词条选择、副词条勾选
- 合法命中词条集合自动计算
- 重复副词条和主副词条冲突校验
- 补腿 / 满腿记录视觉区分
- 暴击% / 爆伤% 命中高亮
- 表格选中行高亮与状态回填
- SQLite 本地持久化
- 导出 Excel `.xlsx`、JSON、CSV
- 日期格式导出文件名
- 记录批次管理，支持新建批次并清空当前表格显示
- Top-K 本地频率预测
- Mask 可视化与数据质量展示

## 技术栈

- Python 3.14
- Tkinter / ttk
- SQLite
- PyInstaller
- Python 标准库导出：
  - `csv`
  - `json`
  - `zipfile` 生成 `.xlsx` OpenXML 文件
- `unittest`

## 项目结构

```text
.
├── desktop_app.py              # 主桌面程序
├── predictors/
│   ├── __init__.py
│   └── frequency.py            # 本地频率预测逻辑
├── tests/
│   └── test_frequency.py       # 单元测试
├── build_exe.ps1               # 本地 exe 打包脚本
├── requirements.txt            # 打包依赖
├── README.md                   # 中文说明
├── README_EN.md                # English README
└── .gitignore
```

## 从源码运行

```bash
python desktop_app.py
```

运行后会在本地创建数据库：

```text
data/equipment_events.sqlite3
```

程序会按日期自动创建当前记录批次。中间表格默认只显示当前批次，历史数据仍保存在 SQLite 中，并继续用于本地频率预测。

## 运行测试

```bash
python -m unittest discover -s tests
```

## 本地打包 exe

安装依赖：

```bash
pip install -r requirements.txt
```

打包：

```bash
pyinstaller --noconfirm --windowed --onefile --name "装备强化预测" desktop_app.py
```

或在 Windows PowerShell 中运行：

```powershell
.\build_exe.ps1
```

生成文件位于：

```text
dist/装备强化预测.exe
```

## 免责声明

这是一个非官方粉丝工具，用于 ZZZ（绝区零）数据记录和分析。项目与 HoYoverse 无关，也未获得其官方认可。
