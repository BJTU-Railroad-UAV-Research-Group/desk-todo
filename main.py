import sys, os, json, threading, time
from dataclasses import dataclass
from typing import Dict
from PySide6.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QLineEdit,
    QListWidget, QListWidgetItem, QLabel, QDialog, QSlider, QSpinBox,
    QColorDialog, QSystemTrayIcon, QMenu, QTextEdit, QMessageBox, QTabWidget,
    QSplitter
)
from PySide6.QtCore import Qt, QPoint, Signal, QObject
from PySide6.QtGui import QAction, QIcon, QColor

import markdown
import keyboard  # global hotkey (admin may be needed)

DATA_FILE = os.path.join(os.path.expanduser("~"), ".sticky_todo_pro.json")
CATEGORIES = ["Today", "This Week", "Later"]


# ============================
# Data IO
# ============================
def load_data():
    if os.path.exists(DATA_FILE):
        try:
            with open(DATA_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except:
            pass

    return {
        "todos": {c: [] for c in CATEGORIES},
        "opacity": 0.92,
        "always_on_top": True,
        "font_size": 12,
        "bg_color": "#202020",
        "accent_color": "#5DADEC",
        "auto_start": False
    }


def save_data(data):
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


# ============================
# Windows Autostart (Registry)
# ============================
def set_autostart(app_name: str, exe_path: str, enable: bool):
    """
    Enable/disable autostart via:
    HKCU\Software\Microsoft\Windows\CurrentVersion\Run
    """
    try:
        import winreg
        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Run",
            0,
            winreg.KEY_SET_VALUE
        )
        if enable:
            winreg.SetValueEx(key, app_name, 0, winreg.REG_SZ, exe_path)
        else:
            try:
                winreg.DeleteValue(key, app_name)
            except FileNotFoundError:
                pass

        winreg.CloseKey(key)
        return True
    except Exception as e:
        print("Autostart error:", e)
        return False


def get_executable_path():
    # For PyInstaller packaged exe, this is exe path
    return sys.executable


# ============================
# Signals for hotkey thread
# ============================
class HotkeyBridge(QObject):
    toggle_signal = Signal()


# ============================
# Todo Model
# ============================
@dataclass
class TodoItem:
    title: str
    note: str = ""
    done: bool = False


def to_dict(item: TodoItem):
    return {"title": item.title, "note": item.note, "done": item.done}


def from_dict(d):
    return TodoItem(d.get("title", ""), d.get("note", ""), d.get("done", False))


# ============================
# Settings Dialog
# ============================
class SettingsDialog(QDialog):
    def __init__(self, parent, data):
        super().__init__(parent)
        self.setWindowTitle("设置")
        self.setFixedSize(300, 280)
        self.data = data

        layout = QVBoxLayout(self)

        layout.addWidget(QLabel("透明度"))
        self.opacity_slider = QSlider(Qt.Horizontal)
        self.opacity_slider.setRange(20, 100)
        self.opacity_slider.setValue(int(self.data["opacity"] * 100))
        layout.addWidget(self.opacity_slider)

        row = QHBoxLayout()
        row.addWidget(QLabel("字体大小"))
        self.font_spin = QSpinBox()
        self.font_spin.setRange(10, 20)
        self.font_spin.setValue(self.data["font_size"])
        row.addWidget(self.font_spin)
        layout.addLayout(row)

        self.top_btn = QPushButton(f"切换置顶（当前：{'是' if self.data['always_on_top'] else '否'}）")
        self.top_btn.clicked.connect(self.toggle_top)
        layout.addWidget(self.top_btn)

        self.autostart_btn = QPushButton(f"开机自启（当前：{'开' if self.data['auto_start'] else '关'}）")
        self.autostart_btn.clicked.connect(self.toggle_autostart)
        layout.addWidget(self.autostart_btn)

        self.color_btn = QPushButton("选择背景色")
        self.color_btn.clicked.connect(self.pick_bg_color)
        layout.addWidget(self.color_btn)

        self.accent_btn = QPushButton("选择强调色")
        self.accent_btn.clicked.connect(self.pick_accent_color)
        layout.addWidget(self.accent_btn)

        self.ok_btn = QPushButton("保存")
        self.ok_btn.clicked.connect(self.accept)
        layout.addWidget(self.ok_btn)

    def toggle_top(self):
        self.data["always_on_top"] = not self.data["always_on_top"]
        self.top_btn.setText(f"切换置顶（当前：{'是' if self.data['always_on_top'] else '否'}）")

    def toggle_autostart(self):
        self.data["auto_start"] = not self.data["auto_start"]
        self.autostart_btn.setText(f"开机自启（当前：{'开' if self.data['auto_start'] else '关'}）")

    def pick_bg_color(self):
        color = QColorDialog.getColor(QColor(self.data["bg_color"]), self, "选择背景色")
        if color.isValid():
            self.data["bg_color"] = color.name()

    def pick_accent_color(self):
        color = QColorDialog.getColor(QColor(self.data["accent_color"]), self, "选择强调色")
        if color.isValid():
            self.data["accent_color"] = color.name()

    def get_values(self):
        self.data["opacity"] = self.opacity_slider.value() / 100.0
        self.data["font_size"] = self.font_spin.value()
        return self.data


# ============================
# Edit Todo Dialog (Markdown)
# ============================
class EditTodoDialog(QDialog):
    def __init__(self, parent, todo: TodoItem):
        super().__init__(parent)
        self.setWindowTitle("编辑 ToDo")
        self.setFixedSize(520, 420)
        self.todo = todo

        root = QVBoxLayout(self)

        self.title_edit = QLineEdit(todo.title)
        self.title_edit.setPlaceholderText("标题（单行）")
        root.addWidget(self.title_edit)

        splitter = QSplitter(Qt.Horizontal)
        root.addWidget(splitter, 1)

        left = QWidget()
        lyt = QVBoxLayout(left)
        lyt.setContentsMargins(0, 0, 0, 0)

        self.note_edit = QTextEdit(todo.note)
        self.note_edit.setPlaceholderText(
            "备注（支持 Markdown / 多行）\n例如：\n- 任务\n- [x] 已完成\n**重点**"
        )
        lyt.addWidget(QLabel("备注编辑"))
        lyt.addWidget(self.note_edit, 1)

        btnrow = QHBoxLayout()
        self.btn_preview = QPushButton("预览 Markdown")
        self.btn_preview.clicked.connect(self.update_preview)
        btnrow.addWidget(self.btn_preview)

        self.btn_done = QPushButton("保存")
        self.btn_done.clicked.connect(self.accept)
        btnrow.addWidget(self.btn_done)

        self.btn_cancel = QPushButton("取消")
        self.btn_cancel.clicked.connect(self.reject)
        btnrow.addWidget(self.btn_cancel)

        lyt.addLayout(btnrow)

        right = QWidget()
        ryt = QVBoxLayout(right)
        ryt.setContentsMargins(0, 0, 0, 0)

        ryt.addWidget(QLabel("预览"))
        self.preview = QTextEdit()
        self.preview.setReadOnly(True)
        ryt.addWidget(self.preview, 1)

        splitter.addWidget(left)
        splitter.addWidget(right)
        splitter.setSizes([300, 220])

        self.update_preview()

    def update_preview(self):
        md_text = self.note_edit.toPlainText()
        html = markdown.markdown(md_text, extensions=["extra", "nl2br"])
        self.preview.setHtml(f"<div style='font-family:Segoe UI; font-size:12px;'>{html}</div>")

    def get_result(self):
        self.todo.title = self.title_edit.text().strip()
        self.todo.note = self.note_edit.toPlainText()
        return self.todo


# ============================
# Enhanced DragDrop List
# - smooth highlight
# - auto scroll
# ============================
class DragDropList(QListWidget):
    dropped = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)

        # Drag-drop between lists
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setDefaultDropAction(Qt.MoveAction)
        self.setDragDropMode(QListWidget.DragDrop)
        self.setSelectionMode(QListWidget.SingleSelection)

        # Smoothness improvements
        self.setDragDropOverwriteMode(False)  # avoid overwrite jitter
        self.setAutoScroll(True)
        self.setAutoScrollMargin(26)
        self.setVerticalScrollMode(QListWidget.ScrollPerPixel)

        self._drag_hover_row = -1

    def dragMoveEvent(self, event):
        super().dragMoveEvent(event)

        # Keep hover highlight stable
        item = self.itemAt(event.position().toPoint())
        row = self.row(item) if item else -1
        if row != self._drag_hover_row:
            self._drag_hover_row = row
            self.viewport().update()

        # Make autoscroll more responsive
        p = event.position().toPoint()
        margin = self.autoScrollMargin()
        if p.y() < margin:
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - 12)
        elif p.y() > self.viewport().height() - margin:
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() + 12)

    def dropEvent(self, event):
        super().dropEvent(event)
        self._drag_hover_row = -1
        self.dropped.emit()


# ============================
# Main App
# ============================
class StickyTodoPro(QWidget):
    def __init__(self):
        super().__init__()
        self.data = load_data()

        self.setWindowTitle("StickyTodo Pro")
        self.setFixedSize(360, 520)

        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Tool)
        self.apply_window_flags()
        self.setWindowOpacity(self.data["opacity"])

        self.drag_pos = QPoint()

        self.layout = QVBoxLayout(self)
        self.layout.setContentsMargins(10, 10, 10, 10)

        # Top bar
        top_bar = QHBoxLayout()
        self.title = QLabel("ToDo")
        self.title.setStyleSheet("color:white;font-size:16px;font-weight:bold;")
        top_bar.addWidget(self.title)
        top_bar.addStretch()

        self.btn_settings = QPushButton("⚙")
        self.btn_settings.setFixedWidth(36)
        self.btn_settings.clicked.connect(self.open_settings)
        self.btn_settings.setStyleSheet("background:transparent;color:white;font-size:16px;")
        top_bar.addWidget(self.btn_settings)

        self.btn_close = QPushButton("✕")
        self.btn_close.setFixedWidth(36)
        self.btn_close.clicked.connect(self.hide_to_tray)
        self.btn_close.setStyleSheet("background:transparent;color:white;font-size:16px;")
        top_bar.addWidget(self.btn_close)

        self.layout.addLayout(top_bar)

        # Tabs / Categories
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)

        self.lists: Dict[str, DragDropList] = {}
        for c in CATEGORIES:
            lw = DragDropList()
            lw.setContextMenuPolicy(Qt.CustomContextMenu)
            lw.customContextMenuRequested.connect(lambda pos, cat=c: self.open_context_menu(cat, pos))
            lw.itemDoubleClicked.connect(lambda item, cat=c: self.edit_selected(cat))
            lw.dropped.connect(self.sync_data_from_ui)  # save after drag
            self.lists[c] = lw
            self.tabs.addTab(lw, c)

        self.layout.addWidget(self.tabs, 1)

        # Input row
        input_row = QHBoxLayout()
        self.input = QLineEdit()
        self.input.setPlaceholderText("回车添加（自动到当前分类）")
        self.input.returnPressed.connect(self.add_todo)
        input_row.addWidget(self.input, 1)

        self.btn_add = QPushButton("+")
        self.btn_add.setFixedWidth(36)
        self.btn_add.clicked.connect(self.add_todo)
        input_row.addWidget(self.btn_add)

        self.layout.addLayout(input_row)

        hint = QLabel("拖拽排序/跨分类移动 | 双击编辑 | 右键删除/编辑 | Ctrl+Alt+T")
        hint.setStyleSheet("color: rgba(255,255,255,0.55); font-size: 11px;")
        self.layout.addWidget(hint)

        self.apply_style()
        self.load_all()

        # Tray
        self.tray = QSystemTrayIcon(QIcon())
        self.tray.setToolTip("StickyTodo Pro")

        menu = QMenu()
        act_toggle = QAction("显示/隐藏 (Ctrl+Alt+T)", self)
        act_settings = QAction("设置", self)
        act_quit = QAction("退出", self)

        act_toggle.triggered.connect(self.toggle_show_hide)
        act_settings.triggered.connect(self.open_settings)
        act_quit.triggered.connect(self.quit_app)

        menu.addAction(act_toggle)
        menu.addAction(act_settings)
        menu.addSeparator()
        menu.addAction(act_quit)

        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self.on_tray_click)
        self.tray.show()

        # Hotkey thread -> UI
        self.bridge = HotkeyBridge()
        self.bridge.toggle_signal.connect(self.toggle_show_hide)
        t = threading.Thread(target=self.hotkey_thread, daemon=True)
        t.start()

        # Apply autostart
        self.apply_autostart_registry()

    # ---------------- Window Flags ----------------
    def apply_window_flags(self):
        flags = Qt.FramelessWindowHint | Qt.Tool
        if self.data["always_on_top"]:
            flags |= Qt.WindowStaysOnTopHint
        self.setWindowFlags(flags)
        self.show()

    # ---------------- Style ----------------
    def apply_style(self):
        bg = self.data["bg_color"]
        ac = self.data["accent_color"]
        fs = self.data["font_size"]

        self.setStyleSheet(f"""
            QWidget {{
                background-color: {bg};
                border-radius: 14px;
            }}
            QLineEdit {{
                padding: 8px;
                border-radius: 10px;
                border: 1px solid rgba(255,255,255,0.12);
                background: rgba(255,255,255,0.06);
                color: white;
                font-size: {fs}px;
            }}
            QPushButton {{
                border-radius: 10px;
                padding: 6px;
                background: rgba(255,255,255,0.08);
                color: white;
                font-size: {fs}px;
            }}
            QPushButton:hover {{
                background: rgba(255,255,255,0.12);
            }}
            QTabWidget::pane {{
                border: none;
                background: transparent;
            }}
            QTabBar::tab {{
                padding: 6px 10px;
                background: rgba(255,255,255,0.06);
                color: rgba(255,255,255,0.8);
                border-radius: 10px;
                margin-right: 6px;
            }}
            QTabBar::tab:selected {{
                background: rgba(255,255,255,0.12);
                color: white;
                border: 1px solid rgba(255,255,255,0.10);
            }}
            QListWidget {{
                border: none;
                background: transparent;
                color: white;
                font-size: {fs}px;
                outline: none;
            }}
            QListWidget::item {{
                padding: 8px;
                border-radius: 12px;
                margin-bottom: 6px;
                background: rgba(255,255,255,0.05);
            }}
            QListWidget::item:hover {{
                background: rgba(255,255,255,0.09);
            }}
            QListWidget::item:selected {{
                background: rgba(93, 173, 236, 0.25);
                border: 1px solid rgba(255,255,255,0.08);
            }}
            QListWidget::item:selected:hover {{
                background: rgba(93, 173, 236, 0.30);
            }}
        """)

        self.btn_add.setStyleSheet(
            f"background:{ac}; color:black; font-weight:bold; border-radius:10px;"
        )

    # ---------------- Load / Save ----------------
    def load_all(self):
        for cat in CATEGORIES:
            self.lists[cat].clear()
            for d in self.data["todos"].get(cat, []):
                self.add_list_item(cat, from_dict(d), save=False)

    def sync_data_from_ui(self):
        for cat in CATEGORIES:
            lw = self.lists[cat]
            arr = []
            for i in range(lw.count()):
                it = lw.item(i)
                arr.append(it.data(Qt.UserRole))
            self.data["todos"][cat] = arr
        save_data(self.data)

    # ---------------- List item helpers ----------------
    def refresh_item_text(self, item: QListWidgetItem, todo: TodoItem):
        title = todo.title if todo.title else "(未命名)"
        done_prefix = "☑ " if todo.done else "☐ "
        note_hint = "  ·  有备注" if todo.note.strip() else ""
        item.setText(done_prefix + title + note_hint)

    def add_list_item(self, category: str, todo: TodoItem, save=True):
        lw = self.lists[category]
        item = QListWidgetItem()
        self.refresh_item_text(item, todo)
        item.setData(Qt.UserRole, to_dict(todo))
        lw.addItem(item)
        if save:
            self.sync_data_from_ui()

    def current_category(self):
        return CATEGORIES[self.tabs.currentIndex()]

    # ---------------- Actions ----------------
    def add_todo(self):
        text = self.input.text().strip()
        if not text:
            return
        cat = self.current_category()
        todo = TodoItem(title=text)
        self.add_list_item(cat, todo, save=True)
        self.input.clear()

    def open_context_menu(self, category, pos):
        lw = self.lists[category]
        item = lw.itemAt(pos)
        if not item:
            return

        menu = QMenu(self)
        act_done = QAction("切换完成", self)
        act_edit = QAction("编辑 (双击)", self)
        act_delete = QAction("删除", self)

        act_done.triggered.connect(lambda: self.toggle_done(category))
        act_edit.triggered.connect(lambda: self.edit_selected(category))
        act_delete.triggered.connect(lambda: self.delete_selected(category))

        menu.addAction(act_done)
        menu.addAction(act_edit)
        menu.addSeparator()
        menu.addAction(act_delete)
        menu.exec(lw.mapToGlobal(pos))

    def selected_item(self, category):
        lw = self.lists[category]
        items = lw.selectedItems()
        return items[0] if items else None

    def toggle_done(self, category):
        item = self.selected_item(category)
        if not item:
            return
        todo = from_dict(item.data(Qt.UserRole))
        todo.done = not todo.done
        self.refresh_item_text(item, todo)
        item.setData(Qt.UserRole, to_dict(todo))
        self.sync_data_from_ui()

    def edit_selected(self, category):
        item = self.selected_item(category)
        if not item:
            return
        todo = from_dict(item.data(Qt.UserRole))
        dlg = EditTodoDialog(self, todo)
        if dlg.exec():
            todo2 = dlg.get_result()
            if not todo2.title.strip():
                todo2.title = "(未命名)"
            self.refresh_item_text(item, todo2)
            item.setData(Qt.UserRole, to_dict(todo2))
            self.sync_data_from_ui()

    def delete_selected(self, category):
        lw = self.lists[category]
        item = self.selected_item(category)
        if not item:
            return

        r = QMessageBox.question(self, "删除", "确定删除这个 ToDo？", QMessageBox.Yes | QMessageBox.No)
        if r == QMessageBox.Yes:
            lw.takeItem(lw.row(item))
            self.sync_data_from_ui()

    # ---------------- Settings ----------------
    def open_settings(self):
        dlg = SettingsDialog(self, self.data.copy())
        if dlg.exec():
            new_data = dlg.get_values()
            self.data.update(new_data)

            self.setWindowOpacity(self.data["opacity"])
            self.apply_window_flags()
            self.apply_style()
            save_data(self.data)

            self.apply_autostart_registry()

    def apply_autostart_registry(self):
        exe_path = get_executable_path()
        set_autostart("StickyTodoPro", exe_path, self.data.get("auto_start", False))

    # ---------------- Tray / Show Hide ----------------
    def hide_to_tray(self):
        self.hide()

    def show_normal(self):
        self.show()
        self.raise_()
        self.activateWindow()

    def toggle_show_hide(self):
        if self.isHidden():
            self.show_normal()
        else:
            self.hide()

    def on_tray_click(self, reason):
        if reason == QSystemTrayIcon.Trigger:
            self.toggle_show_hide()

    def quit_app(self):
        self.tray.hide()
        QApplication.quit()

    # ---------------- Frameless drag ----------------
    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.drag_pos = event.globalPosition().toPoint()

    def mouseMoveEvent(self, event):
        if event.buttons() == Qt.LeftButton:
            delta = event.globalPosition().toPoint() - self.drag_pos
            self.move(self.pos() + delta)
            self.drag_pos = event.globalPosition().toPoint()

    # ---------------- Hotkey ----------------
    def hotkey_thread(self):
        try:
            keyboard.add_hotkey("ctrl+alt+t", lambda: self.bridge.toggle_signal.emit())
            while True:
                time.sleep(1)
        except Exception as e:
            print("Hotkey listener error:", e)


# ============================
# main
# ============================
if __name__ == "__main__":
    app = QApplication(sys.argv)
    w = StickyTodoPro()
    w.show()
    sys.exit(app.exec())
