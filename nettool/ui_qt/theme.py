# -*- coding: utf-8 -*-
"""色彩 token、字型與全域 QSS。改配色只需改 C。"""
from __future__ import annotations

from PySide6.QtGui import QColor, QFont

C = {
    "bg":            "#0E1420",   # 視窗底色
    "card":          "#151D2C",   # 卡片
    "card_border":   "#212B3D",
    "tile":          "#192233",
    "tile_hover":    "#1F2A3F",
    "tile_border":   "#28344B",
    "tile_border_h": "#3A4A68",
    "field":         "#0F1624",
    "field_border":  "#2A3549",
    "text":          "#E8EDF5",
    "text2":         "#B7C0CF",
    "muted":         "#7F8A9D",
    "dim":           "#5A6477",
    "primary":       "#3B82F6",
    "primary_h":     "#5293F8",
    "primary_p":     "#2C6CDA",
    "primary_bg":    "#152440",
    "success":       "#3FD282",
    "success_bg":    "#11301F",
    "success_bd":    "#2DBE6C",
    "success_btn":   "#1C6B3F",
    "success_btn_h": "#22804B",
    "warning":       "#F3B843",
    "warning_bg":    "#2A2314",
    "danger":        "#F2645F",
    "danger_bg":     "#2D171A",
}

UI_FAMILIES = ["Segoe UI", "Microsoft JhengHei UI", "Microsoft JhengHei",
               "Noto Sans CJK TC", "PingFang TC", "sans-serif"]
MONO_FAMILIES = ["Cascadia Mono", "Consolas", "JetBrains Mono",
                 "Noto Sans Mono CJK TC", "DejaVu Sans Mono", "monospace"]

PANEL_W = 456          # 主視窗寬度（容納 5 分頁與完整 IP/遮罩/標籤不重疊）
DIALOG_W = 468         # 編輯視窗寬度
RADIUS = 10


def qc(key: str, alpha: int | None = None) -> QColor:
    c = QColor(C.get(key, key))
    if alpha is not None:
        c.setAlpha(alpha)
    return c


def font(px: float, weight: int = 400, mono: bool = False) -> QFont:
    f = QFont()
    f.setFamilies(MONO_FAMILIES if mono else UI_FAMILIES)
    f.setPixelSize(int(px + 0.5))
    f.setWeight(QFont.Weight(weight))
    f.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
    if not mono:
        try:  # Qt >= 6.7：表格（等寬）數字，IP 對齊較整齊
            f.setFeature(QFont.Tag("tnum"), 1)
        except Exception:
            pass
    return f


def app_font() -> QFont:
    return font(12.5)


def _check_png() -> str:
    """產生勾選圖示 PNG（QSS 的 image 只吃檔案路徑），失敗則回傳空字串。"""
    try:
        import os
        import tempfile
        from PySide6.QtCore import QPointF, Qt
        from PySide6.QtGui import QPainter, QPen, QPixmap
        path = os.path.join(tempfile.gettempdir(), "nettool_ui_check_v1.png")
        if not os.path.exists(path):
            pm = QPixmap(32, 32); pm.fill(Qt.GlobalColor.transparent)
            p = QPainter(pm); p.setRenderHint(QPainter.RenderHint.Antialiasing)
            pen = QPen(QColor("white"), 4.2); pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin); p.setPen(pen)
            p.drawPolyline([QPointF(7, 16.5), QPointF(13.5, 23), QPointF(25, 9.5)])
            p.end()
            pm.save(path)
        return path.replace("\\", "/")
    except Exception:
        return ""


def qss() -> str:
    c = C
    chk = _check_png()
    chk_img = f"image: url({chk});" if chk else "image: none;"
    return f"""
* {{ color: {c['text']}; outline: none; }}
QToolTip {{
    background: #1B2436; color: {c['text']}; border: 1px solid {c['tile_border_h']};
    padding: 5px 7px; border-radius: 6px; font-size: 12px;
}}
QLabel {{ background: transparent; }}
QLabel[role="muted"] {{ color: {c['muted']}; font-size: 11px; }}
QLabel[role="key"]   {{ color: {c['muted']}; font-size: 11px; }}
QLabel[role="dim"]   {{ color: {c['dim']}; font-size: 11px; }}
QLabel[role="section"] {{ color: {c['text2']}; font-size: 12px; font-weight: 600; }}
QLabel[role="fieldlabel"] {{ color: {c['muted']}; font-size: 11px; }}
QLabel[role="error"] {{ color: {c['danger']}; font-size: 11px; }}
QLabel[role="warning"] {{ color: {c['warning']}; font-size: 11px; }}

QFrame#Card {{ background: {c['card']}; border: 1px solid {c['card_border']}; border-radius: 9px; }}
QFrame#WarnBox {{ background: {c['warning_bg']}; border: 1px solid #4A3B18; border-radius: 6px; }}
QFrame#Divider {{ background: {c['card_border']}; border: none; max-height: 1px; min-height: 1px; }}
QFrame#Footer {{ background: transparent; border-top: 1px solid {c['card_border']}; }}

/* ---- 按鈕 ---- */
QPushButton {{
    background: #1E283A; border: 1px solid {c['tile_border']}; border-radius: 6px;
    padding: 0 12px; min-height: 28px; font-size: 12px; color: {c['text']};
}}
QPushButton:hover {{ background: #253147; border-color: {c['tile_border_h']}; }}
QPushButton:pressed {{ background: #1A2333; }}
QPushButton:disabled {{ color: {c['dim']}; background: #172030; border-color: #1F293A; }}
QPushButton[kind="primary"] {{ background: {c['primary']}; border-color: {c['primary']}; color: white; font-weight: 600; }}
QPushButton[kind="primary"]:hover {{ background: {c['primary_h']}; border-color: {c['primary_h']}; }}
QPushButton[kind="primary"]:pressed {{ background: {c['primary_p']}; }}
QPushButton[kind="success"] {{ background: {c['success_btn']}; border-color: #2A8752; color: white; font-weight: 600; }}
QPushButton[kind="success"]:hover {{ background: {c['success_btn_h']}; }}
QPushButton[kind="ghost"] {{
    background: transparent; border: 1px solid transparent; color: {c['text2']};
    padding: 0 7px; min-height: 22px; max-height: 22px; font-size: 12px; border-radius: 5px;
}}
QPushButton[kind="ghost"]:hover {{ background: #1E283A; border-color: {c['tile_border']}; color: {c['text']}; }}
QPushButton[kind="ghost"]:checked {{ background: {c['primary_bg']}; border-color: #264880; color: #9CC3FF; font-weight: 600; }}
QPushButton[kind="ghost"]:checked:hover {{ background: #1B3058; border-color: {c['primary']}; color: white; }}
QPushButton[kind="ghost"]:disabled {{ color: {c['dim']}; }}
QPushButton[kind="mini"] {{
    background: transparent; border: 1px solid #5A4718; color: {c['warning']};
    padding: 0 8px; min-height: 20px; max-height: 20px; font-size: 11px;
    border-radius: 5px; font-weight: 600;
}}
QPushButton[kind="mini"]:hover {{ background: {c['warning_bg']}; border-color: #8A6A28; color: #FFD56A; }}
QPushButton[kind="mini"]:pressed {{ background: #3A3014; }}
QPushButton[kind="mini"]:disabled {{ color: {c['dim']}; border-color: #2A261C; background: transparent; }}

QToolButton#TitleBtn {{ background: transparent; border: none; border-radius: 5px; padding: 0; }}
QToolButton#TitleBtn:hover {{ background: #222D41; }}
QToolButton#TitleBtn:checked {{ background: {c['primary_bg']}; }}
QToolButton#TitleBtn:checked:hover {{ background: #1B2E52; }}
QToolButton#CloseBtn {{ background: transparent; border: none; border-radius: 5px; }}
QToolButton#CloseBtn:hover {{ background: #C42B1C; }}
QToolButton::menu-indicator {{ image: none; width: 0; }}

/* ---- 選單 ---- */
QMenu {{ background: #182133; border: 1px solid {c['tile_border_h']}; border-radius: 8px; padding: 4px; }}
QMenu::item {{ padding: 5px 18px 5px 10px; border-radius: 5px; font-size: 12px; color: {c['text']}; }}
QMenu::item:selected {{ background: {c['primary_bg']}; color: white; }}
QMenu::item:disabled {{ color: {c['dim']}; }}
QMenu::separator {{ height: 1px; background: {c['card_border']}; margin: 4px 6px; }}
QMenu::icon {{ padding-left: 6px; }}

/* ---- 輸入欄位 ---- */
QLineEdit, QComboBox {{
    background: {c['field']}; border: 1px solid {c['field_border']}; border-radius: 6px;
    padding: 0 8px; min-height: 28px; max-height: 28px; font-size: 13px;
    selection-background-color: {c['primary']};
}}
QLineEdit:hover, QComboBox:hover {{ border-color: #3A4862; }}
QLineEdit:focus, QComboBox:focus {{ border-color: {c['primary']}; }}
QLineEdit:disabled, QComboBox:disabled {{ color: {c['dim']}; background: #121927; border-color: #1C2536; }}
QLineEdit[error="true"], QComboBox[error="true"] {{ border-color: {c['danger']}; background: {c['danger_bg']}; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox::down-arrow {{ image: none; width: 0; }}
QComboBox QLineEdit {{ border: none; background: transparent; padding: 0; min-height: 24px; }}
QComboBox QAbstractItemView {{
    background: #182133; border: 1px solid {c['tile_border_h']}; border-radius: 6px;
    selection-background-color: {c['primary_bg']}; padding: 3px; outline: none;
}}
QComboBox QAbstractItemView::item {{ min-height: 24px; padding: 0 6px; }}

QRadioButton {{ spacing: 6px; font-size: 12px; color: {c['text']}; background: transparent; }}
QRadioButton:disabled {{ color: {c['dim']}; }}
QRadioButton::indicator {{ width: 12px; height: 12px; border-radius: 8px; border: 2px solid #56637A; background: {c['field']}; }}
QRadioButton::indicator:hover {{ border-color: {c['primary_h']}; }}
QRadioButton::indicator:checked {{ border: 4px solid {c['primary']}; background: white; width: 8px; height: 8px; }}

QSpinBox {{
    background: {c['field']}; border: 1px solid {c['field_border']}; border-radius: 6px;
    padding: 0; min-height: 26px; max-height: 26px; font-size: 12px;
    selection-background-color: {c['primary']};
}}
QSpinBox QLineEdit, QAbstractSpinBox QLineEdit {{
    border: none; background: transparent; padding: 0 7px; margin: 0;
    min-height: 0px; max-height: 24px; font-size: 12px;
}}
QSpinBox::up-button, QSpinBox::down-button {{ width: 0px; border: none; }}
QSpinBox::up-arrow, QSpinBox::down-arrow {{ image: none; width: 0px; height: 0px; }}
QSpinBox:hover {{ border-color: #3A4862; }}
QSpinBox:focus {{ border-color: {c['primary']}; }}
QSpinBox:disabled {{ color: {c['dim']}; background: #121927; border-color: #1C2536; }}
QLineEdit[compact="true"], QComboBox[compact="true"] {{ min-height: 26px; max-height: 26px; font-size: 12px; }}
QCheckBox {{ spacing: 5px; font-size: 12px; color: {c['text2']}; background: transparent; }}
QCheckBox:disabled {{ color: {c['dim']}; }}
QCheckBox::indicator {{ width: 12px; height: 12px; border-radius: 3px; border: 2px solid #56637A; background: {c['field']}; }}
QCheckBox::indicator:hover {{ border-color: {c['primary_h']}; }}
QCheckBox::indicator:checked {{ background: {c['primary']}; border-color: {c['primary']}; {chk_img} }}
QTextBrowser#Log {{
    background: {c['field']}; border: 1px solid {c['card_border']}; border-radius: 7px;
    padding: 4px 2px 4px 6px; selection-background-color: {c['primary']};
}}
QPushButton[kind="danger"] {{ background: #B9383A; border-color: #D04A4C; color: white; font-weight: 600; }}
QPushButton[kind="danger"]:hover {{ background: #CC4446; }}
QPushButton[kind="run"] {{ min-height: 26px; max-height: 26px; padding: 0 10px; font-size: 12px; }}
QToolButton#Ghost {{
    background: transparent; border: 1px solid {c['field_border']}; border-radius: 6px;
    color: {c['text2']}; padding: 0 6px; min-height: 24px; max-height: 24px; font-size: 12px;
}}
QToolButton#Ghost:hover {{ background: #1E283A; color: {c['text']}; border-color: {c['tile_border_h']}; }}
QToolButton#Ghost:disabled {{ color: {c['dim']}; }}
QProgressBar {{ background: #1A2333; border: none; border-radius: 2px; max-height: 3px; min-height: 3px; }}
QProgressBar::chunk {{ background: {c['primary']}; border-radius: 2px; }}
QScrollBar:horizontal {{ background: transparent; height: 8px; }}
QScrollBar::handle:horizontal {{ background: #2A3549; border-radius: 4px; min-width: 24px; }}
QScrollBar:vertical {{ background: transparent; width: 8px; }}
QScrollBar::handle:vertical {{ background: #2A3549; border-radius: 4px; min-height: 24px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
QMessageBox {{ background: {c['card']}; }}
QMessageBox QLabel {{ font-size: 13px; color: {c['text']}; }}
QMessageBox QPushButton {{ min-width: 72px; }}
"""
