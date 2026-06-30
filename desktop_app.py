from __future__ import annotations

import csv
import json
import sqlite3
import sys
import zipfile
from collections import Counter
from datetime import datetime
from html import escape
from pathlib import Path
from tkinter import BOTH, END, LEFT, RIGHT, X, BooleanVar, Menu, StringVar, Tk, filedialog, messagebox
from tkinter import ttk


APP_TITLE = "装备强化预测 · 数据与预测"
ROOT = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
DB_PATH = DATA_DIR / "equipment_events.sqlite3"

SUB_POOL = ["生命", "攻击", "防御", "暴击%", "爆伤%", "生命%", "攻击%", "防御%", "异常精通", "穿透值"]
MAIN_POOL = [
    "生命",
    "攻击",
    "防御",
    "暴击%",
    "爆伤%",
    "生命%",
    "攻击%",
    "防御%",
    "异常精通",
    "属性伤害%",
    "穿透率%",
    "异常掌控%",
    "能量恢复效率%",
]


def normalize_subs(values: list[str]) -> list[str | None]:
    clean = values[:4]
    return clean + [None] * (4 - len(clean))


def allowed_set(main_stat: str, subs_before: list[str | None]) -> list[str]:
    subs = [item for item in subs_before if item]
    if len(subs) >= 4:
        return subs[:4]
    blocked = set(subs)
    if main_stat in SUB_POOL:
        blocked.add(main_stat)
    return [item for item in SUB_POOL if item not in blocked]


def event_type(subs_before: list[str | None]) -> str:
    return "full" if len([item for item in subs_before if item]) >= 4 else "fill"


def default_export_name(extension: str) -> str:
    return f"{datetime.now().strftime('%Y%m%d')}-装备强化记录.{extension}"


class EquipmentApp:
    def __init__(self) -> None:
        self.root = Tk()
        self.root.title(APP_TITLE)
        self.root.geometry("1280x760")
        self.root.minsize(1080, 660)

        self.main_stat = StringVar(value=MAIN_POOL[0])
        self.hit_var = StringVar()
        self.note_var = StringVar()
        self.seq_var = StringVar()
        self.status_var = StringVar(value="准备录入")
        self.last_update_var = StringVar(value="最后更新：暂无")
        self.selected_event_id: int | None = None
        self.sub_vars = {affix: BooleanVar(value=False) for affix in SUB_POOL}
        self.sub_order: list[str] = []

        self.init_db()
        self.build_menu()
        self.build_ui()
        self.load_events()
        self.root.bind("<Control-z>", lambda _event: self.undo_latest())

    def init_db(self) -> None:
        DATA_DIR.mkdir(exist_ok=True)
        with sqlite3.connect(DB_PATH) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS events (
                    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    main_stat TEXT NOT NULL,
                    subs_before TEXT NOT NULL,
                    strengthen_seq INTEGER,
                    allowed_set TEXT NOT NULL,
                    hit_affix TEXT,
                    event_type TEXT NOT NULL,
                    notes TEXT NOT NULL DEFAULT '',
                    meta TEXT NOT NULL
                )
                """
            )

    def build_menu(self) -> None:
        menubar = Menu(self.root)
        settings_menu = Menu(menubar, tearoff=False)
        export_menu = Menu(settings_menu, tearoff=False)

        export_menu.add_command(label="导出 Excel（.xlsx）", command=self.export_excel)
        export_menu.add_command(label="导出 JSON（训练格式）", command=self.export_json)
        export_menu.add_command(label="导出 CSV（表格格式）", command=self.export_csv)
        settings_menu.add_cascade(label="导出数据", menu=export_menu)
        settings_menu.add_separator()
        settings_menu.add_command(label="退出", command=self.root.destroy)

        menubar.add_cascade(label="设置", menu=settings_menu)
        self.root.config(menu=menubar)

    def build_ui(self) -> None:
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("Top.TFrame", background="#17202c")
        style.configure("Top.TLabel", background="#17202c", foreground="#ffffff")
        style.configure("Muted.Top.TLabel", background="#17202c", foreground="#c8d1dc")
        style.configure("Panel.TLabelframe", padding=10)
        style.configure("Treeview", rowheight=30)
        style.map("Treeview", background=[("selected", "#1769aa")], foreground=[("selected", "#ffffff")])

        top = ttk.Frame(self.root, style="Top.TFrame", padding=(18, 14))
        top.pack(fill=X)
        ttk.Label(top, text=APP_TITLE, style="Top.TLabel", font=("Microsoft YaHei UI", 15, "bold")).pack(side=LEFT)
        ttk.Label(top, textvariable=self.status_var, style="Muted.Top.TLabel").pack(side=RIGHT)

        body = ttk.Frame(self.root, padding=12)
        body.pack(fill=BOTH, expand=True)

        left = ttk.LabelFrame(body, text="词条选择区", style="Panel.TLabelframe", width=280)
        left.pack(side=LEFT, fill=BOTH, padx=(0, 10))
        left.pack_propagate(False)
        self.build_left(left)

        center = ttk.LabelFrame(body, text="强化记录表格", style="Panel.TLabelframe")
        center.pack(side=LEFT, fill=BOTH, expand=True, padx=(0, 10))
        self.build_center(center)

        right = ttk.LabelFrame(body, text="模型分析", style="Panel.TLabelframe", width=300)
        right.pack(side=RIGHT, fill=BOTH)
        right.pack_propagate(False)
        self.build_right(right)

        bottom = ttk.Frame(self.root, padding=(12, 8))
        bottom.pack(fill=X)
        ttk.Label(bottom, textvariable=self.last_update_var).pack(side=LEFT)
        ttk.Label(bottom, text="Ctrl+Z 撤销最近记录").pack(side=RIGHT)

    def build_left(self, parent: ttk.Frame) -> None:
        ttk.Label(parent, text="主词条").pack(anchor="w")
        main_combo = ttk.Combobox(parent, textvariable=self.main_stat, values=MAIN_POOL, state="readonly")
        main_combo.pack(fill=X, pady=(4, 12))
        main_combo.bind("<<ComboboxSelected>>", self.on_main_changed)

        ttk.Label(parent, text="副词条（最多 4 个）").pack(anchor="w")
        self.sub_check_buttons: dict[str, ttk.Checkbutton] = {}
        for affix in SUB_POOL:
            btn = ttk.Checkbutton(
                parent,
                text=affix,
                variable=self.sub_vars[affix],
                command=lambda affix=affix: self.on_sub_changed(affix),
            )
            btn.pack(anchor="w", pady=2)
            self.sub_check_buttons[affix] = btn

        ttk.Label(parent, text="强化序号").pack(anchor="w", pady=(14, 0))
        ttk.Entry(parent, textvariable=self.seq_var).pack(fill=X, pady=(4, 10))

        ttk.Label(parent, text="备注").pack(anchor="w")
        ttk.Entry(parent, textvariable=self.note_var).pack(fill=X, pady=(4, 14))

        ttk.Button(parent, text="记录本次强化", command=self.create_event).pack(fill=X, pady=(0, 8))
        ttk.Button(parent, text="撤销上条", command=self.undo_latest).pack(fill=X, pady=(0, 14))

    def build_center(self, parent: ttk.Frame) -> None:
        columns = ("main", "sub1", "sub2", "sub3", "sub4", "hit", "notes")
        self.tree = ttk.Treeview(parent, columns=columns, show="headings", selectmode="browse")
        headings = ["主词条", "副1", "副2", "副3", "副4", "命中词条", "备注"]
        widths = [92, 82, 82, 82, 82, 104, 160]
        for column, heading, width in zip(columns, headings, widths):
            self.tree.heading(column, text=heading)
            self.tree.column(column, width=width, minwidth=70, anchor="center")
        self.tree.tag_configure("fill", background="#e8f3ff")
        self.tree.tag_configure("full", background="#e9f8ef")
        self.tree.tag_configure("crit", foreground="#8a4b00")
        self.tree.tag_configure("selected_row", background="#1769aa", foreground="#ffffff")
        self.tree.pack(fill=BOTH, expand=True)
        self.tree.bind("<<TreeviewSelect>>", self.on_row_selected)
        self.tree.bind("<Double-1>", self.restore_selected_to_left)

        editor = ttk.Frame(parent, padding=(0, 10, 0, 0))
        editor.pack(fill=X)
        ttk.Label(editor, text="所选行命中").pack(side=LEFT)
        self.hit_combo = ttk.Combobox(editor, textvariable=self.hit_var, state="readonly", width=16)
        self.hit_combo.pack(side=LEFT, padx=8)
        ttk.Button(editor, text="保存命中", command=self.save_hit).pack(side=LEFT, padx=(0, 14))
        ttk.Label(editor, text="备注").pack(side=LEFT)
        ttk.Entry(editor, textvariable=self.note_var).pack(side=LEFT, fill=X, expand=True, padx=8)
        ttk.Button(editor, text="保存备注", command=self.save_note).pack(side=LEFT)

    def build_right(self, parent: ttk.Frame) -> None:
        ttk.Label(parent, text="Top-K 预测（频率基线）", font=("Microsoft YaHei UI", 10, "bold")).pack(anchor="w")
        self.top_list = ttk.Treeview(parent, columns=("affix", "prob"), show="headings", height=4)
        self.top_list.heading("affix", text="词条")
        self.top_list.heading("prob", text="概率")
        self.top_list.column("affix", width=150, anchor="center")
        self.top_list.column("prob", width=80, anchor="center")
        self.top_list.pack(fill=X, pady=(6, 18))

        ttk.Label(parent, text="Mask 可视化", font=("Microsoft YaHei UI", 10, "bold")).pack(anchor="w")
        self.mask_list = ttk.Treeview(parent, columns=("affix", "state"), show="headings", height=10)
        self.mask_list.heading("affix", text="词条")
        self.mask_list.heading("state", text="状态")
        self.mask_list.column("affix", width=150, anchor="center")
        self.mask_list.column("state", width=80, anchor="center")
        self.mask_list.pack(fill=X, pady=(6, 18))

        ttk.Label(parent, text="数据质量", font=("Microsoft YaHei UI", 10, "bold")).pack(anchor="w")
        self.quality_label = ttk.Label(parent, text="", justify=LEFT)
        self.quality_label.pack(anchor="w", pady=(6, 0))

    def current_subs(self) -> list[str]:
        ordered = [affix for affix in self.sub_order if self.sub_vars[affix].get()]
        missing = [affix for affix, var in self.sub_vars.items() if var.get() and affix not in ordered]
        self.sub_order = ordered + missing
        return self.sub_order[:]

    def on_sub_changed(self, affix: str) -> None:
        if self.sub_vars[affix].get() and affix not in self.sub_order:
            self.sub_order.append(affix)
        if not self.sub_vars[affix].get() and affix in self.sub_order:
            self.sub_order.remove(affix)
        selected = self.current_subs()
        if len(selected) > 4:
            self.sub_vars[affix].set(False)
            if affix in self.sub_order:
                self.sub_order.remove(affix)
            messagebox.showwarning(APP_TITLE, "副词条最多选择 4 个")
        self.sync_sub_checks()

    def on_main_changed(self, _event=None) -> None:
        main = self.main_stat.get()
        if self.sub_vars.get(main) and self.sub_vars[main].get():
            self.sub_vars[main].set(False)
            if main in self.sub_order:
                self.sub_order.remove(main)
            messagebox.showwarning(APP_TITLE, f"主词条「{main}」不能同时作为副词条，已从副词条中移除。")
        self.sync_sub_checks()

    def sync_sub_checks(self) -> None:
        main = self.main_stat.get()
        if main in self.sub_vars:
            self.sub_vars[main].set(False)
            if main in self.sub_order:
                self.sub_order.remove(main)
        selected = self.current_subs()
        for affix, button in self.sub_check_buttons.items():
            if affix == main:
                button.state(["disabled"])
            elif len(selected) >= 4 and not self.sub_vars[affix].get():
                button.state(["disabled"])
            else:
                button.state(["!disabled"])
            text = f"{self.sub_order.index(affix) + 1}. {affix}" if affix in self.sub_order else affix
            button.configure(text=text)
        self.refresh_analysis()

    def create_event(self) -> None:
        main = self.main_stat.get()
        subs = normalize_subs(self.current_subs())
        if main in [item for item in subs if item]:
            messagebox.showerror(APP_TITLE, "主词条不能进入副词条")
            return

        try:
            seq = int(self.seq_var.get()) if self.seq_var.get().strip() else None
        except ValueError:
            messagebox.showerror(APP_TITLE, "强化序号必须是数字")
            return

        allowed = allowed_set(main, subs)
        with sqlite3.connect(DB_PATH) as conn:
            conn.execute(
                """
                INSERT INTO events (
                    timestamp, main_stat, subs_before, strengthen_seq, allowed_set,
                    hit_affix, event_type, notes, meta
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    datetime.now().isoformat(timespec="seconds"),
                    main,
                    json.dumps(subs, ensure_ascii=False),
                    seq,
                    json.dumps(allowed, ensure_ascii=False),
                    None,
                    event_type(subs),
                    self.note_var.get().strip(),
                    json.dumps({"player_id": "main", "game_version": ""}, ensure_ascii=False),
                ),
            )
        self.status_var.set("已新增强化事件")
        self.load_events()

    def fetch_events(self) -> list[dict]:
        with sqlite3.connect(DB_PATH) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute("SELECT * FROM events ORDER BY event_id ASC").fetchall()
        events = []
        for row in rows:
            events.append(
                {
                    "event_id": row["event_id"],
                    "timestamp": row["timestamp"],
                    "main_stat": row["main_stat"],
                    "subs_before": json.loads(row["subs_before"]),
                    "strengthen_seq": row["strengthen_seq"],
                    "allowed_set": json.loads(row["allowed_set"]),
                    "hit_affix": row["hit_affix"],
                    "event_type": row["event_type"],
                    "notes": row["notes"],
                    "meta": json.loads(row["meta"]),
                }
            )
        return events

    def load_events(self) -> None:
        self.events = self.fetch_events()
        self.tree.delete(*self.tree.get_children())
        for event in self.events:
            subs = event["subs_before"]
            self.tree.insert(
                "",
                END,
                iid=str(event["event_id"]),
                values=(
                    event["main_stat"],
                    subs[0] or "-",
                    subs[1] or "-",
                    subs[2] or "-",
                    subs[3] or "-",
                    event["hit_affix"] or "待选择",
                    event["notes"],
                ),
                tags=tuple(self.row_tags(event)),
            )
        if self.selected_event_id and self.tree.exists(str(self.selected_event_id)):
            self.tree.selection_set(str(self.selected_event_id))
            self.tree.focus(str(self.selected_event_id))
            self.highlight_selected_row()
        self.status_var.set(f"已记录次数：{len(self.events)}")
        self.last_update_var.set(f"最后更新：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        self.refresh_analysis()

    def row_tags(self, event: dict) -> list[str]:
        tags = ["full" if event["event_type"] == "full" else "fill"]
        if event["hit_affix"] in ("暴击%", "爆伤%"):
            tags.append("crit")
        if event["event_id"] == self.selected_event_id:
            tags.append("selected_row")
        return tags

    def highlight_selected_row(self) -> None:
        for event in self.events:
            item_id = str(event["event_id"])
            if self.tree.exists(item_id):
                self.tree.item(item_id, tags=tuple(self.row_tags(event)))

    def selected_event(self) -> dict | None:
        if not self.selected_event_id:
            return None
        return next((event for event in self.events if event["event_id"] == self.selected_event_id), None)

    def on_row_selected(self, _event=None) -> None:
        selected = self.tree.selection()
        if not selected:
            return
        self.selected_event_id = int(selected[0])
        event = self.selected_event()
        if not event:
            return
        self.hit_combo["values"] = event["allowed_set"]
        self.hit_var.set(event["hit_affix"] or "")
        self.note_var.set(event["notes"] or "")
        self.highlight_selected_row()
        self.status_var.set(f"当前选择：#{event['event_id']}，允许命中：{', '.join(event['allowed_set'])}")

    def restore_selected_to_left(self, _event=None) -> None:
        event = self.selected_event()
        if not event:
            return
        self.main_stat.set(event["main_stat"])
        for affix, var in self.sub_vars.items():
            var.set(affix in event["subs_before"])
        self.sub_order = [affix for affix in event["subs_before"] if affix]
        self.seq_var.set("" if event["strengthen_seq"] is None else str(event["strengthen_seq"]))
        self.note_var.set(event["notes"] or "")
        self.sync_sub_checks()
        self.status_var.set("已回填该行状态")

    def save_hit(self) -> None:
        event = self.selected_event()
        if not event:
            messagebox.showwarning(APP_TITLE, "请先选择一行记录")
            return
        hit = self.hit_var.get()
        if not hit:
            messagebox.showwarning(APP_TITLE, "请选择命中词条")
            return
        if hit not in event["allowed_set"]:
            messagebox.showerror(
                APP_TITLE,
                "命中词条与当前记录的合法集合冲突。\n\n"
                f"当前选择：{hit}\n"
                f"允许命中：{', '.join(event['allowed_set'])}",
            )
            return
        with sqlite3.connect(DB_PATH) as conn:
            conn.execute("UPDATE events SET hit_affix = ? WHERE event_id = ?", (hit, event["event_id"]))
        self.status_var.set("命中词条已保存")
        self.load_events()

    def save_note(self) -> None:
        event = self.selected_event()
        if not event:
            messagebox.showwarning(APP_TITLE, "请先选择一行记录")
            return
        with sqlite3.connect(DB_PATH) as conn:
            conn.execute("UPDATE events SET notes = ? WHERE event_id = ?", (self.note_var.get(), event["event_id"]))
        self.status_var.set("备注已保存")
        self.load_events()

    def undo_latest(self) -> None:
        with sqlite3.connect(DB_PATH) as conn:
            row = conn.execute("SELECT event_id FROM events ORDER BY event_id DESC LIMIT 1").fetchone()
            if not row:
                messagebox.showinfo(APP_TITLE, "没有可撤销的记录")
                return
            conn.execute("DELETE FROM events WHERE event_id = ?", (row[0],))
        self.status_var.set("已撤销最近一条记录")
        self.load_events()

    def refresh_analysis(self) -> None:
        main = self.main_stat.get()
        current_allowed = allowed_set(main, normalize_subs(self.current_subs()))
        hits = [event["hit_affix"] for event in getattr(self, "events", []) if event["hit_affix"]]
        counts = Counter(hits)

        self.top_list.delete(*self.top_list.get_children())
        total_allowed_hits = sum(counts[item] for item in current_allowed)
        for affix in sorted(current_allowed, key=lambda item: (-counts[item], item))[:3]:
            probability = counts[affix] / total_allowed_hits if total_allowed_hits else 1 / max(1, len(current_allowed))
            self.top_list.insert("", END, values=(affix, f"{probability:.0%}"))

        self.mask_list.delete(*self.mask_list.get_children())
        for affix in SUB_POOL:
            self.mask_list.insert("", END, values=(affix, "可选" if affix in current_allowed else "禁止"))

        events = getattr(self, "events", [])
        violations = sum(1 for event in events if event["hit_affix"] and event["hit_affix"] not in event["allowed_set"])
        completed = sum(1 for event in events if event["hit_affix"])
        self.quality_label.configure(text=f"样本量：{len(events)}\n已完成：{completed}\nmask违规：{violations}")

    def export_json(self) -> None:
        target = filedialog.asksaveasfilename(
            title="导出 JSON（训练格式）",
            defaultextension=".json",
            filetypes=[("JSON 文件", "*.json")],
            initialfile=default_export_name("json"),
        )
        if not target:
            return
        Path(target).write_text(json.dumps(self.fetch_events(), ensure_ascii=False, indent=2), encoding="utf-8-sig")
        self.status_var.set("JSON 已导出")
        messagebox.showinfo(APP_TITLE, f"JSON 已导出：\n{target}")

    def export_csv(self) -> None:
        target = filedialog.asksaveasfilename(
            title="导出 CSV（表格格式）",
            defaultextension=".csv",
            filetypes=[("CSV 文件", "*.csv")],
            initialfile=default_export_name("csv"),
        )
        if not target:
            return
        events = self.fetch_events()
        with Path(target).open("w", encoding="utf-8-sig", newline="") as file:
            writer = csv.DictWriter(
                file,
                fieldnames=[
                    "event_id",
                    "timestamp",
                    "main_stat",
                    "sub_1",
                    "sub_2",
                    "sub_3",
                    "sub_4",
                    "strengthen_seq",
                    "allowed_set",
                    "hit_affix",
                    "event_type",
                    "notes",
                ],
            )
            writer.writeheader()
            for event in events:
                subs = event["subs_before"]
                writer.writerow(
                    {
                        "event_id": event["event_id"],
                        "timestamp": event["timestamp"],
                        "main_stat": event["main_stat"],
                        "sub_1": subs[0],
                        "sub_2": subs[1],
                        "sub_3": subs[2],
                        "sub_4": subs[3],
                        "strengthen_seq": event["strengthen_seq"],
                        "allowed_set": "|".join(event["allowed_set"]),
                        "hit_affix": event["hit_affix"],
                        "event_type": event["event_type"],
                        "notes": event["notes"],
                    }
                )
        self.status_var.set("CSV 已导出")
        messagebox.showinfo(APP_TITLE, f"CSV 已导出：\n{target}")

    def export_excel(self) -> None:
        target = filedialog.asksaveasfilename(
            title="导出 Excel（.xlsx）",
            defaultextension=".xlsx",
            filetypes=[("Excel 文件", "*.xlsx")],
            initialfile=default_export_name("xlsx"),
        )
        if not target:
            return
        self.write_xlsx(Path(target), self.fetch_events())
        self.status_var.set("Excel 已导出")
        messagebox.showinfo(APP_TITLE, f"Excel 已导出：\n{target}")

    def write_xlsx(self, target: Path, events: list[dict]) -> None:
        rows = [self.export_headers()]
        rows.extend(self.event_to_export_row(event) for event in events)
        sheet_xml = self.sheet_xml(rows)
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("[Content_Types].xml", self.content_types_xml())
            archive.writestr("_rels/.rels", self.root_rels_xml())
            archive.writestr("xl/workbook.xml", self.workbook_xml())
            archive.writestr("xl/_rels/workbook.xml.rels", self.workbook_rels_xml())
            archive.writestr("xl/styles.xml", self.styles_xml())
            archive.writestr("xl/worksheets/sheet1.xml", sheet_xml)

    def export_headers(self) -> list[str]:
        return [
            "event_id",
            "timestamp",
            "main_stat",
            "sub_1",
            "sub_2",
            "sub_3",
            "sub_4",
            "strengthen_seq",
            "allowed_set",
            "hit_affix",
            "event_type",
            "notes",
        ]

    def event_to_export_row(self, event: dict) -> list[str | int | None]:
        subs = event["subs_before"]
        return [
            event["event_id"],
            event["timestamp"],
            event["main_stat"],
            subs[0],
            subs[1],
            subs[2],
            subs[3],
            event["strengthen_seq"],
            "|".join(event["allowed_set"]),
            event["hit_affix"],
            event["event_type"],
            event["notes"],
        ]

    def sheet_xml(self, rows: list[list[str | int | None]]) -> str:
        row_xml = []
        for row_index, row in enumerate(rows, start=1):
            cells = []
            for column_index, value in enumerate(row, start=1):
                ref = f"{self.column_letter(column_index)}{row_index}"
                text = "" if value is None else str(value)
                cells.append(f'<c r="{ref}" t="inlineStr"><is><t>{escape(text)}</t></is></c>')
            row_xml.append(f'<row r="{row_index}">{"".join(cells)}</row>')
        return (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            '<sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" '
            'activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>'
            '<sheetData>'
            f'{"".join(row_xml)}'
            '</sheetData>'
            '</worksheet>'
        )

    def column_letter(self, index: int) -> str:
        result = ""
        while index:
            index, remainder = divmod(index - 1, 26)
            result = chr(65 + remainder) + result
        return result

    def content_types_xml(self) -> str:
        return (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            '<Override PartName="/xl/worksheets/sheet1.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            '<Override PartName="/xl/styles.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
            '</Types>'
        )

    def root_rels_xml(self) -> str:
        return (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
            'Target="xl/workbook.xml"/>'
            '</Relationships>'
        )

    def workbook_xml(self) -> str:
        return (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            '<sheets><sheet name="强化记录" sheetId="1" r:id="rId1"/></sheets>'
            '</workbook>'
        )

    def workbook_rels_xml(self) -> str:
        return (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
            'Target="worksheets/sheet1.xml"/>'
            '<Relationship Id="rId2" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" '
            'Target="styles.xml"/>'
            '</Relationships>'
        )

    def styles_xml(self) -> str:
        return (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            '<fonts count="1"><font><sz val="11"/><name val="Microsoft YaHei UI"/></font></fonts>'
            '<fills count="1"><fill><patternFill patternType="none"/></fill></fills>'
            '<borders count="1"><border/></borders>'
            '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
            '<cellXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/></cellXfs>'
            '</styleSheet>'
        )

    def run(self) -> None:
        self.root.mainloop()


if __name__ == "__main__":
    EquipmentApp().run()
