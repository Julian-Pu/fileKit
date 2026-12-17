"""界面主题：日间 / 夜间双模式 + 皮肤（主色）+ 自定义配色。

整套 QSS 由一组颜色令牌生成，换主题只改令牌，不改任何控件代码。
偏好存在 QSettings（HKCU\\Software\\FileKit\\文件处理工具）里，下次启动自动套用。
"""

from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass
from string import Template

# ---------------------------------------------------------------- 皮肤
SKINS: dict[str, tuple[str, str]] = {
    # 皮肤 ID: (显示名, 主色)
    "default": ("经典蓝", "#2F6BFF"),
    "ocean": ("静谧青", "#0E8C93"),
    "forest": ("森林绿", "#2E9B5B"),
    "sakura": ("樱花粉", "#E0568F"),
    "grape": ("葡萄紫", "#7A5AF8"),
    "amber": ("琥珀橙", "#E0891F"),
    "custom": ("自定义", "#2F6BFF"),
}

LIGHT_BASE = {
    "text": "#2B2F3A",
    "subtext": "#3A4050",
    "muted": "#8A90A2",
    "root_bg": "#F5F6FA",
    "card_bg": "#FFFFFF",
    "alt_bg": "#FAFBFD",
    "hover_bg": "#F2F4F9",
    "border": "#EBEDF3",
    "field_border": "#D9DEE9",
    "field_bg": "#FFFFFF",
    "header_bg": "#F7F8FC",
    "disabled_bg": "#F7F8FB",
    "disabled_text": "#B4B9C6",
    "scroll": "#D3D8E4",
    "scroll_hover": "#BFC5D4",
    "progress_bg": "#EDF0F7",
    "tooltip_bg": "#2B2F3A",
    "tooltip_text": "#FFFFFF",
    "danger": "#E5484D",
    "danger_soft": "#FFF3F3",
    "danger_border": "#F0C7C8",
    "selection_text": "#1F2430",
}

DARK_BASE = {
    "text": "#E4E7EF",
    "subtext": "#C7CCD9",
    "muted": "#9AA2B8",
    "root_bg": "#12141A",
    "card_bg": "#1B1E26",
    "alt_bg": "#1F232C",
    "hover_bg": "#262B36",
    "border": "#2B303B",
    "field_border": "#39404E",
    "field_bg": "#15181F",
    "header_bg": "#20242D",
    "disabled_bg": "#22262F",
    "disabled_text": "#5D6474",
    "scroll": "#3A4150",
    "scroll_hover": "#4B5364",
    "progress_bg": "#262B36",
    "tooltip_bg": "#0D0F14",
    "tooltip_text": "#F2F4F8",
    "danger": "#FF6B6F",
    "danger_soft": "#3A2326",
    "danger_border": "#6B3538",
    "selection_text": "#F4F6FB",
}


# ---------------------------------------------------------------- 颜色工具
def _clamp(value: float) -> int:
    return max(0, min(255, int(round(value))))


def _rgb(color: str) -> tuple[int, int, int]:
    text = (color or "").strip().lstrip("#")
    if len(text) == 3:
        text = "".join(ch * 2 for ch in text)
    if len(text) != 6:
        return (47, 107, 255)
    try:
        return (int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16))
    except ValueError:
        return (47, 107, 255)


def _hex(rgb: tuple[int, int, int]) -> str:
    return "#{:02X}{:02X}{:02X}".format(_clamp(rgb[0]), _clamp(rgb[1]), _clamp(rgb[2]))


def mix(first: str, second: str, ratio: float) -> str:
    """把 second 按 ratio(0~1) 混进 first。"""
    a, b = _rgb(first), _rgb(second)
    return _hex(tuple(a[i] * (1 - ratio) + b[i] * ratio for i in range(3)))


def lighten(color: str, ratio: float) -> str:
    return mix(color, "#FFFFFF", ratio)


def darken(color: str, ratio: float) -> str:
    return mix(color, "#000000", ratio)


def readable_on(color: str) -> str:
    """给某个底色挑一个对比度够的文字色。"""
    r, g, b = _rgb(color)
    luma = 0.299 * r + 0.587 * g + 0.114 * b
    return "#FFFFFF" if luma < 150 else "#141824"


def is_hex_color(value: str) -> bool:
    text = (value or "").strip().lstrip("#")
    if len(text) != 6:
        return False
    try:
        int(text, 16)
    except ValueError:
        return False
    return True


# ---------------------------------------------------------------- 偏好
@dataclass
class ThemePrefs:
    mode: str = "light"      # light / dark
    skin: str = "default"
    accent: str = "#2F6BFF"  # 仅 skin == custom 时生效
    bg: str = ""             # 仅 skin == custom 时生效，空表示用模式默认背景

    @property
    def is_dark(self) -> bool:
        return self.mode == "dark"

    def resolved_accent(self) -> str:
        if self.skin == "custom" and is_hex_color(self.accent):
            return "#" + self.accent.strip().lstrip("#").upper()
        return SKINS.get(self.skin, SKINS["default"])[1]


def load_prefs() -> ThemePrefs:
    from .widgets import settings

    store = settings()
    mode = str(store.value("theme_mode", "light", str) or "light").lower()
    skin = str(store.value("theme_skin", "default", str) or "default")
    accent = str(store.value("theme_accent", "#2F6BFF", str) or "#2F6BFF")
    bg = str(store.value("theme_bg", "", str) or "")
    if mode not in ("light", "dark"):
        mode = "light"
    if skin not in SKINS:
        skin = "default"
    return ThemePrefs(mode=mode, skin=skin, accent=accent, bg=bg)


def save_prefs(prefs: ThemePrefs) -> None:
    from .widgets import settings

    store = settings()
    store.setValue("theme_mode", prefs.mode)
    store.setValue("theme_skin", prefs.skin)
    store.setValue("theme_accent", prefs.accent)
    store.setValue("theme_bg", prefs.bg)


# ---------------------------------------------------------------- 调色板
def build_palette(prefs: ThemePrefs) -> dict[str, str]:
    base = dict(DARK_BASE if prefs.is_dark else LIGHT_BASE)
    accent = prefs.resolved_accent()
    card = base["card_bg"]

    if prefs.skin == "custom" and is_hex_color(prefs.bg):
        tint = "#" + prefs.bg.strip().lstrip("#").upper()
        if prefs.is_dark:
            base["root_bg"] = darken(tint, 0.0)
            base["card_bg"] = lighten(tint, 0.06)
            base["alt_bg"] = lighten(tint, 0.03)
            base["hover_bg"] = lighten(tint, 0.10)
            base["header_bg"] = lighten(tint, 0.08)
            base["field_bg"] = darken(tint, 0.06)
            base["border"] = lighten(tint, 0.14)
            base["field_border"] = lighten(tint, 0.22)
        else:
            base["root_bg"] = tint
            base["card_bg"] = mix(tint, "#FFFFFF", 0.82)
            base["alt_bg"] = mix(tint, "#FFFFFF", 0.55)
            base["hover_bg"] = mix(tint, "#000000", 0.05)
            base["header_bg"] = mix(tint, "#FFFFFF", 0.62)
            base["field_bg"] = mix(tint, "#FFFFFF", 0.88)
            base["border"] = mix(tint, "#000000", 0.06)
            base["field_border"] = mix(tint, "#000000", 0.14)
        card = base["card_bg"]

    base["accent"] = accent
    base["accent_hover"] = darken(accent, 0.10) if not prefs.is_dark else lighten(accent, 0.10)
    base["accent_pressed"] = darken(accent, 0.18) if not prefs.is_dark else lighten(accent, 0.18)
    base["accent_text"] = readable_on(accent)
    base["accent_soft"] = mix(accent, card, 0.88) if not prefs.is_dark else mix(accent, card, 0.80)
    base["accent_border"] = mix(accent, card, 0.55) if not prefs.is_dark else mix(accent, card, 0.40)
    base["accent_disabled_bg"] = mix(accent, card, 0.86)
    base["record_sel_bg"] = mix(accent, card, 0.72)
    base["record_sel_inactive"] = mix(accent, card, 0.84)
    base["record_sel_text"] = darken(accent, 0.55) if not prefs.is_dark else lighten(accent, 0.62)
    return base


# ---------------------------------------------------------------- QSS 模板
_TEMPLATE = Template("""
* {
    font-family: "Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI", sans-serif;
    font-size: 13px;
    color: $text;
}
QWidget#Root { background: $root_bg; }
QDialog, QMessageBox, QInputDialog, QColorDialog { background: $card_bg; }
QFrame#Sidebar { background: $card_bg; border-right: 1px solid $border; }
QFrame#Card { background: $card_bg; border: 1px solid $border; border-radius: 10px; }
QFrame#Footer { background: $card_bg; border-top: 1px solid $border; }
QFrame#RuleRow { background: $alt_bg; border: 1px solid $border; border-radius: 8px; }

QLabel#AppTitle { font-size: 16px; font-weight: 600; }
QLabel#AppSub { color: $muted; font-size: 11px; }
QLabel#PageTitle { font-size: 19px; font-weight: 600; }
QLabel#SectionTitle { font-size: 13px; font-weight: 600; color: $subtext; }
QLabel#Hint { color: $muted; font-size: 12px; }
QLabel#Stat { color: $subtext; }
QLabel#Danger { color: $danger; }

QListWidget#Nav { background: transparent; border: none; outline: none; }
QListWidget#Nav::item { height: 38px; border-radius: 8px; padding-left: 10px; color: $subtext; }
QListWidget#Nav::item:hover { background: $hover_bg; }
QListWidget#Nav::item:selected { background: $accent_soft; color: $accent; font-weight: 600; }

QPushButton {
    background: $card_bg; border: 1px solid $field_border; border-radius: 7px;
    padding: 6px 14px; color: $subtext;
}
QPushButton:hover { border-color: $accent; color: $accent; }
QPushButton:pressed { background: $accent_soft; }
QPushButton:disabled { color: $disabled_text; border-color: $border; background: $disabled_bg; }
QPushButton#Primary { background: $accent; border: 1px solid $accent; color: $accent_text; font-weight: 600; }
QPushButton#Primary:hover { background: $accent_hover; border-color: $accent_hover; color: $accent_text; }
QPushButton#Primary:pressed { background: $accent_pressed; }
QPushButton#Primary:disabled { background: $accent_disabled_bg; border-color: $accent_disabled_bg; color: $muted; }
QPushButton#Ghost { background: transparent; border: 1px dashed $field_border; color: $muted; }
QPushButton#Ghost:hover { border-color: $accent; color: $accent; }
QPushButton#Danger { color: $danger; border-color: $danger_border; }
QPushButton#Danger:hover { background: $danger_soft; border-color: $danger; color: $danger; }
QPushButton#Danger:disabled { color: $disabled_text; border-color: $border; background: $disabled_bg; }
QPushButton#Link { background: transparent; border: none; color: $accent; padding: 4px 6px; }
QPushButton#Link:hover { text-decoration: underline; }
QPushButton#Link:disabled { color: $disabled_text; }
QPushButton#Segment { background: $alt_bg; border: 1px solid $border; color: $muted; padding: 4px 12px; }
QPushButton#Segment:hover { border-color: $accent_border; color: $accent; }
QPushButton#Segment:checked { background: $accent_soft; border-color: $accent_border; color: $accent; font-weight: 600; }
QPushButton#Swatch { border-radius: 6px; padding: 2px; }

QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {
    background: $field_bg; border: 1px solid $field_border; border-radius: 7px;
    padding: 5px 8px; min-height: 20px; selection-background-color: $accent_soft;
    selection-color: $text;
}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus { border-color: $accent; }
QLineEdit:disabled, QComboBox:disabled { background: $disabled_bg; color: $muted; }
QComboBox QAbstractItemView {
    border: 1px solid $field_border; background: $card_bg; color: $text; outline: none;
    selection-background-color: $accent_soft; selection-color: $accent;
}
QLineEdit#PathEdit { padding-left: 10px; font-size: 13px; }

QTableView, QTreeWidget, QListWidget#Records {
    background: $card_bg; border: 1px solid $border; border-radius: 8px;
    gridline-color: transparent; alternate-background-color: $alt_bg;
    selection-background-color: $accent_soft; selection-color: $selection_text;
    outline: none;
}
QTableView::item, QTreeWidget::item { padding: 3px 6px; border: none; }
QListWidget#Records::item { padding: 6px 8px; border-radius: 6px; border-left: 3px solid transparent; }
QListWidget#Records::item:hover { background: $hover_bg; }
QListWidget#Records::item:selected {
    background: $record_sel_bg; color: $record_sel_text; border-left: 3px solid $accent;
}
QListWidget#Records::item:selected:!active {
    background: $record_sel_inactive; color: $record_sel_text; border-left: 3px solid $accent_border;
}
QTableView::item:selected, QTreeWidget::item:selected { background: $accent_soft; color: $selection_text; }
QListView::indicator, QListWidget#Records::indicator, QTreeWidget::indicator, QTreeView::indicator {
    width: 14px; height: 14px; border: 1px solid $field_border;
    border-radius: 4px; background: $field_bg;
}
QListView::indicator:checked, QListWidget#Records::indicator:checked,
QTreeWidget::indicator:checked, QTreeView::indicator:checked {
    background: $accent; border-color: $accent; image: $check_img;
}
QHeaderView::section {
    background: $header_bg; border: none; border-bottom: 1px solid $border;
    padding: 7px 8px; color: $muted; font-weight: 600;
}
QTableCornerButton::section { background: $header_bg; border: none; }

QProgressBar {
    border: none; border-radius: 5px; background: $progress_bg;
    height: 10px; text-align: center; font-size: 10px; color: transparent;
}
QProgressBar::chunk { background: $accent; border-radius: 5px; }

QCheckBox { spacing: 6px; }
QRadioButton { spacing: 6px; }
QCheckBox::indicator, QRadioButton::indicator {
    width: 14px; height: 14px; border: 1px solid $field_border; background: $field_bg;
}
QCheckBox::indicator { border-radius: 4px; }
QRadioButton::indicator { border-radius: 7px; }
QCheckBox::indicator:hover, QRadioButton::indicator:hover { border-color: $accent; }
QCheckBox::indicator:checked { background: $accent; border-color: $accent; image: $check_img; }
QRadioButton::indicator:checked { background: $accent; border-color: $accent; image: $dot_img; }
QGroupBox { border: 1px solid $border; border-radius: 10px; margin-top: 14px; padding: 14px 12px 10px 12px; background: $card_bg; font-weight: 600; }
QGroupBox::title { subcontrol-origin: margin; left: 14px; padding: 0 4px; color: $subtext; }

QScrollArea, QScrollArea > QWidget, QScrollArea > QWidget > QWidget { background: transparent; border: none; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: $scroll; border-radius: 5px; min-height: 30px; }
QScrollBar::handle:vertical:hover { background: $scroll_hover; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; width: 0; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 2px; }
QScrollBar::handle:horizontal { background: $scroll; border-radius: 5px; min-width: 30px; }
QScrollBar::handle:horizontal:hover { background: $scroll_hover; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }

QToolTip { background: $tooltip_bg; color: $tooltip_text; border: none; padding: 5px 8px; }
QSplitter::handle { background: transparent; }
QMenu { background: $card_bg; border: 1px solid $border; padding: 4px; color: $text; }
QMenu::item { padding: 6px 18px; border-radius: 5px; }
QMenu::item:selected { background: $accent_soft; color: $accent; }
""")


def build_qpalette(tokens: dict[str, str]):
    """把令牌映射成 QPalette，让表格勾选框、菜单等原生绘制部分也跟着变深/变浅。"""
    from PySide6.QtGui import QColor, QPalette

    pal = QPalette()
    roles = {
        QPalette.Window: tokens["root_bg"],
        QPalette.WindowText: tokens["text"],
        QPalette.Base: tokens["field_bg"],
        QPalette.AlternateBase: tokens["alt_bg"],
        QPalette.Text: tokens["text"],
        QPalette.Button: tokens["card_bg"],
        QPalette.ButtonText: tokens["subtext"],
        QPalette.BrightText: tokens["danger"],
        QPalette.Highlight: tokens["accent"],
        QPalette.HighlightedText: tokens["accent_text"],
        QPalette.ToolTipBase: tokens["tooltip_bg"],
        QPalette.ToolTipText: tokens["tooltip_text"],
        QPalette.PlaceholderText: tokens["muted"],
        QPalette.Link: tokens["accent"],
    }
    for role, color in roles.items():
        pal.setColor(role, QColor(color))
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        pal.setColor(QPalette.Disabled, role, QColor(tokens["disabled_text"]))
    return pal


def _glyph_images(tokens: dict[str, str]) -> dict[str, str]:
    """生成勾/圆点两张小图并返回 QSS 的 url() 写法（纯 QSS 画不出对勾）。"""
    from PySide6.QtCore import QPointF, QRectF, Qt
    from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPen, QPixmap

    color = tokens.get("accent_text", "#FFFFFF")
    if QGuiApplication.instance() is None:
        return {"check_img": "none", "dot_img": "none"}
    folder = os.path.join(tempfile.gettempdir(), "filekit_theme")
    tag = color.strip("#").upper()
    check = os.path.join(folder, f"check-{tag}.png")
    dot = os.path.join(folder, f"dot-{tag}.png")
    try:
        os.makedirs(folder, exist_ok=True)
        if not os.path.exists(check):
            pix = QPixmap(14, 14)
            pix.fill(Qt.transparent)
            painter = QPainter(pix)
            painter.setRenderHint(QPainter.Antialiasing, True)
            pen = QPen(QColor(color), 2.0)
            pen.setCapStyle(Qt.RoundCap)
            pen.setJoinStyle(Qt.RoundJoin)
            painter.setPen(pen)
            painter.setBrush(Qt.NoBrush)
            painter.drawPolyline(
                [QPointF(3.2, 7.2), QPointF(5.9, 10.0), QPointF(10.8, 4.4)]
            )
            painter.end()
            pix.save(check)
        if not os.path.exists(dot):
            pix = QPixmap(14, 14)
            pix.fill(Qt.transparent)
            painter = QPainter(pix)
            painter.setRenderHint(QPainter.Antialiasing, True)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(color))
            painter.drawEllipse(QRectF(4.6, 4.6, 4.8, 4.8))
            painter.end()
            pix.save(dot)
    except Exception:  # 生成失败就退回纯色块，不影响主题可用
        return {"check_img": "none", "dot_img": "none"}
    return {
        "check_img": f'url("{check.replace(os.sep, "/")}")',
        "dot_img": f'url("{dot.replace(os.sep, "/")}")',
    }


def build_qss(prefs: ThemePrefs | None = None) -> str:
    tokens = build_palette(prefs or ThemePrefs())
    tokens.update(_glyph_images(tokens))
    return _TEMPLATE.substitute(tokens)


_CURRENT: dict[str, str] = build_palette(ThemePrefs())


def current_palette() -> dict[str, str]:
    """最近一次套用的调色板；自绘控件（委托、模型着色）用它取色。"""
    return _CURRENT


def apply_theme(app, prefs: ThemePrefs | None = None) -> ThemePrefs:
    """套用主题；传 None 时读取已保存的偏好。返回实际使用的偏好。"""
    global _CURRENT
    from PySide6.QtGui import QFont

    if prefs is None:
        try:
            prefs = load_prefs()
        except Exception:  # QSettings 尚未初始化等异常时退回默认浅色
            prefs = ThemePrefs()
    _CURRENT = build_palette(prefs)
    font = QFont("Microsoft YaHei UI")
    font.setPointSize(9)
    app.setFont(font)
    app.setPalette(build_qpalette(_CURRENT))
    app.setStyleSheet(build_qss(prefs))
    app.setProperty("filekit_dark", prefs.is_dark)
    return prefs


from .icon import make_app_icon  # noqa: E402,F401  （统一从 icon 模块导出，避免重复实现）
