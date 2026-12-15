"""界面主题（浅色、圆角卡片风格）。"""

from __future__ import annotations

QSS = """
* {
    font-family: "Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI", sans-serif;
    font-size: 13px;
    color: #2B2F3A;
}
QWidget#Root { background: #F5F6FA; }
QFrame#Sidebar { background: #FFFFFF; border-right: 1px solid #EBEDF3; }
QFrame#Card { background: #FFFFFF; border: 1px solid #EBEDF3; border-radius: 10px; }
QFrame#Footer { background: #FFFFFF; border-top: 1px solid #EBEDF3; }
QFrame#RuleRow { background: #FAFBFD; border: 1px solid #E6E9F2; border-radius: 8px; }

QLabel#AppTitle { font-size: 16px; font-weight: 600; }
QLabel#AppSub { color: #9AA0B0; font-size: 11px; }
QLabel#PageTitle { font-size: 19px; font-weight: 600; }
QLabel#SectionTitle { font-size: 13px; font-weight: 600; color: #3A4050; }
QLabel#Hint { color: #8A90A2; font-size: 12px; }
QLabel#Stat { color: #4A5060; }
QLabel#Danger { color: #E5484D; }

QListWidget#Nav { background: transparent; border: none; outline: none; }
QListWidget#Nav::item { height: 38px; border-radius: 8px; padding-left: 10px; color: #3C4250; }
QListWidget#Nav::item:hover { background: #F2F4F9; }
QListWidget#Nav::item:selected { background: #E9F0FF; color: #2F6BFF; font-weight: 600; }

QPushButton {
    background: #FFFFFF; border: 1px solid #D9DEE9; border-radius: 7px;
    padding: 6px 14px; color: #3A4050;
}
QPushButton:hover { border-color: #2F6BFF; color: #2F6BFF; }
QPushButton:pressed { background: #F0F4FF; }
QPushButton:disabled { color: #B4B9C6; border-color: #E9EBF2; background: #FAFAFC; }
QPushButton#Primary { background: #2F6BFF; border: 1px solid #2F6BFF; color: #FFFFFF; font-weight: 600; }
QPushButton#Primary:hover { background: #1F5BEF; border-color: #1F5BEF; color: #FFFFFF; }
QPushButton#Primary:pressed { background: #1A4FD8; }
QPushButton#Primary:disabled { background: #E2E7F2; border-color: #E2E7F2; color: #9AA3B8; }
QPushButton#Ghost { background: transparent; border: 1px dashed #D2D7E3; color: #6B7183; }
QPushButton#Ghost:hover { border-color: #2F6BFF; color: #2F6BFF; }
QPushButton#Danger { color: #E5484D; border-color: #F0C7C8; }
QPushButton#Danger:hover { background: #FFF3F3; border-color: #E5484D; color: #D93A3F; }
QPushButton#Link { background: transparent; border: none; color: #2F6BFF; padding: 4px 6px; }
QPushButton#Link:hover { text-decoration: underline; }
QPushButton#Segment { background: #F5F7FB; border: 1px solid #E4E8F0; color: #5A6072; padding: 4px 12px; }
QPushButton#Segment:hover { border-color: #B9CBFF; color: #2F6BFF; }
QPushButton#Segment:checked { background: #E9F0FF; border-color: #C3D4FF; color: #2F6BFF; font-weight: 600; }

QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {
    background: #FFFFFF; border: 1px solid #D9DEE9; border-radius: 7px;
    padding: 5px 8px; min-height: 20px; selection-background-color: #CBDCFF;
}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus { border-color: #2F6BFF; }
QLineEdit:disabled, QComboBox:disabled { background: #F7F8FB; color: #A6ACBB; }
QComboBox::drop-down { border: none; width: 20px; }
QComboBox QAbstractItemView {
    border: 1px solid #D9DEE9; background: #FFFFFF; outline: none;
    selection-background-color: #E9F0FF; selection-color: #2F6BFF;
}
QLineEdit#PathEdit { padding-left: 10px; font-size: 13px; }

QTableView, QTreeWidget, QListWidget#Records {
    background: #FFFFFF; border: 1px solid #EBEDF3; border-radius: 8px;
    gridline-color: transparent; alternate-background-color: #FAFBFD;
    selection-background-color: #E9F0FF; selection-color: #1F2430;
    outline: none;
}
QTableView::item, QTreeWidget::item { padding: 3px 6px; border: none; }
QListWidget#Records::item { padding: 6px 8px; border-radius: 6px; border-left: 3px solid transparent; }
QListWidget#Records::item:hover { background: #F2F5FC; }
QListWidget#Records::item:selected {
    background: #CFE0FD; color: #14357F; border-left: 3px solid #2F6BFF;
}
QListWidget#Records::item:selected:!active { background: #D9E6FD; color: #1B3C8C; border-left: 3px solid #6F93F0; }
QTableView::item:selected, QTreeWidget::item:selected { background: #E9F0FF; color: #1F2430; }
QHeaderView::section {
    background: #F7F8FC; border: none; border-bottom: 1px solid #EBEDF3;
    padding: 7px 8px; color: #5A6072; font-weight: 600;
}
QTableCornerButton::section { background: #F7F8FC; border: none; }

QProgressBar {
    border: none; border-radius: 5px; background: #EDF0F7;
    height: 10px; text-align: center; font-size: 10px; color: transparent;
}
QProgressBar::chunk { background: #2F6BFF; border-radius: 5px; }

QCheckBox { spacing: 6px; }
QRadioButton { spacing: 6px; }
QGroupBox { border: 1px solid #EBEDF3; border-radius: 10px; margin-top: 14px; padding: 14px 12px 10px 12px; background: #FFFFFF; font-weight: 600; }
QGroupBox::title { subcontrol-origin: margin; left: 14px; padding: 0 4px; color: #3A4050; }

QScrollArea, QScrollArea > QWidget, QScrollArea > QWidget > QWidget { background: transparent; border: none; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: #D3D8E4; border-radius: 5px; min-height: 30px; }
QScrollBar::handle:vertical:hover { background: #BFC5D4; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; width: 0; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 2px; }
QScrollBar::handle:horizontal { background: #D3D8E4; border-radius: 5px; min-width: 30px; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }

QToolTip { background: #2B2F3A; color: #FFFFFF; border: none; padding: 5px 8px; }
QSplitter::handle { background: transparent; }
QMenu { background: #FFFFFF; border: 1px solid #E1E5EF; padding: 4px; }
QMenu::item { padding: 6px 18px; border-radius: 5px; }
QMenu::item:selected { background: #E9F0FF; color: #2F6BFF; }
"""


def apply_theme(app) -> None:
    from PySide6.QtGui import QFont

    font = QFont("Microsoft YaHei UI")
    font.setPointSize(9)
    app.setFont(font)
    app.setStyleSheet(QSS)


from .icon import make_app_icon  # noqa: E402,F401  （统一从 icon 模块导出，避免重复实现）
