#!/usr/bin/env python3
"""
Touch Keyboard Settings — Dedicated touch-friendly Settings app for the
Linux Touch Keyboard (Swype, Hacker's Keyboard, Sizing, Cursor Swipe,
Auto-Open, and Adaptive Dictionary).
"""

import json
import os
import sys
from pathlib import Path
from typing import Any, Dict

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSlider,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

KBD_CFG_PATH = Path.home() / ".config" / "touch-desktop" / "keyboard_config.json"
USER_LM_PATH = Path.home() / ".config" / "touch-desktop" / "swype_user_lm.json"
RELOAD_SIGNAL = Path("/tmp/touch-kbd-reload")
OPEN_SIGNAL = Path("/tmp/touch-kbd-open")

DEFAULT_KBD_CFG: Dict[str, Any] = {
    "default_layout": "swype",       # "swype" or "hacker"
    "portrait_height": 454,          # 260..540 px (base at 600p -> ~817px at 1080p matching Android Gboard!)
    "landscape_height": 270,         # 180..360 px
    "swype_enabled": True,
    "swype_threshold_px": 32,        # 20..56 px
    "auto_capitalize": True,
    "show_predictions": True,
    "spacebar_cursor_swipe": True,
    "spacebar_step_px": 16,          # 10..28 px
    "auto_open_on_textbox": True,
    "tap_outside_to_hide": True,
    "auto_hide_on_android_kbd": True,
    "use_fast_xtest": True,
    "haptic_enabled": True,
    "haptic_ms": 18,
}


def load_kbd_config() -> Dict[str, Any]:
    cfg = dict(DEFAULT_KBD_CFG)
    if KBD_CFG_PATH.is_file():
        try:
            data = json.loads(KBD_CFG_PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                cfg.update(data)
        except Exception:
            pass
    return cfg


def save_kbd_config(cfg: Dict[str, Any]) -> None:
    KBD_CFG_PATH.parent.mkdir(parents=True, exist_ok=True)
    KBD_CFG_PATH.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    try:
        RELOAD_SIGNAL.write_text("1", encoding="utf-8")
    except OSError:
        pass


def make_card(title: str, subtitle: str = "") -> tuple[QFrame, QVBoxLayout]:
    card = QFrame()
    card.setObjectName("Card")
    lay = QVBoxLayout(card)
    lay.setContentsMargins(16, 14, 16, 14)
    lay.setSpacing(10)
    t = QLabel(title)
    t.setObjectName("CardTitle")
    lay.addWidget(t)
    if subtitle:
        s = QLabel(subtitle)
        s.setObjectName("CardSub")
        s.setWordWrap(True)
        lay.addWidget(s)
    return card, lay


class SliderRow(QWidget):
    def __init__(self, label: str, min_v: int, max_v: int, val: int, unit: str = "", step: int = 2, on_change=None):
        super().__init__()
        self.unit = unit
        self.on_change = on_change
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 4, 0, 4)
        lay.setSpacing(6)

        top = QHBoxLayout()
        lbl = QLabel(label)
        lbl.setObjectName("RowLabel")
        self.val_lbl = QLabel(f"{val}{unit}")
        self.val_lbl.setObjectName("ValuePill")
        self.val_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        top.addWidget(lbl)
        top.addStretch()
        top.addWidget(self.val_lbl)
        lay.addLayout(top)

        row = QHBoxLayout()
        row.setSpacing(8)
        b_m = QPushButton("−")
        b_m.setObjectName("StepBtn")
        b_m.setFixedSize(40, 40)
        b_p = QPushButton("+")
        b_p.setObjectName("StepBtn")
        b_p.setFixedSize(40, 40)

        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setMinimum(min_v)
        self.slider.setMaximum(max_v)
        self.slider.setSingleStep(step)
        self.slider.setPageStep(step * 2)
        self.slider.setValue(val)
        self.slider.setMinimumHeight(38)

        b_m.clicked.connect(lambda: self.slider.setValue(max(min_v, self.slider.value() - step)))
        b_p.clicked.connect(lambda: self.slider.setValue(min(max_v, self.slider.value() + step)))
        self.slider.valueChanged.connect(self._changed)

        row.addWidget(b_m)
        row.addWidget(self.slider, 1)
        row.addWidget(b_p)
        lay.addLayout(row)

    def _changed(self, v: int):
        self.val_lbl.setText(f"{v}{self.unit}")
        if self.on_change:
            self.on_change(v)

    def set_value(self, v: int):
        self.slider.blockSignals(True)
        self.slider.setValue(int(v))
        self.val_lbl.setText(f"{int(v)}{self.unit}")
        self.slider.blockSignals(False)


class KeyboardSettingsWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.cfg = load_kbd_config()
        self.setWindowTitle("Touch Keyboard Settings")
        self.resize(560, 820)
        self.setMinimumSize(360, 500)

        root = QWidget()
        self.setCentralWidget(root)
        main_lay = QVBoxLayout(root)
        main_lay.setContentsMargins(12, 12, 12, 12)
        main_lay.setSpacing(10)

        # Header
        h_title = QLabel("Touch Keyboard Settings")
        h_title.setObjectName("AppTitle")
        h_sub = QLabel("Swype • Hacker's Keyboard • Sizing • Voice & Behavior")
        h_sub.setObjectName("AppSub")
        main_lay.addWidget(h_title)
        main_lay.addWidget(h_sub)

        # Tabs
        tab_bar = QHBoxLayout()
        tab_bar.setSpacing(6)
        self.tab_btns = []
        for idx, name in enumerate(["Layout && Size", "Swype && Typing", "Behavior"]):
            b = QPushButton(name)
            b.setObjectName("TabBtn")
            b.setCheckable(True)
            b.setMinimumHeight(44)
            b.clicked.connect(lambda checked, i=idx: self._switch_tab(i))
            tab_bar.addWidget(b)
            self.tab_btns.append(b)
        main_lay.addLayout(tab_bar)

        self.stack = QStackedWidget()
        main_lay.addWidget(self.stack, 1)
        self.stack.addWidget(self._wrap(self._build_layout_page()))
        self.stack.addWidget(self._wrap(self._build_swype_page()))
        self.stack.addWidget(self._wrap(self._build_behavior_page()))

        # Toast
        self.toast_lbl = QLabel("")
        self.toast_lbl.setObjectName("StatusToast")
        self.toast_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.toast_lbl.hide()
        main_lay.addWidget(self.toast_lbl)

        # Sticky bottom bar
        bot = QHBoxLayout()
        bot.setSpacing(10)
        btn_test = QPushButton("Open Keyboard")
        btn_test.setObjectName("SecondaryBtn")
        btn_test.setMinimumHeight(50)
        btn_test.clicked.connect(self._open_keyboard)

        btn_apply = QPushButton("Apply Changes")
        btn_apply.setObjectName("PrimaryBtn")
        btn_apply.setMinimumHeight(50)
        btn_apply.clicked.connect(self._apply)

        bot.addWidget(btn_test, 1)
        bot.addWidget(btn_apply, 2)
        main_lay.addLayout(bot)

        self._switch_tab(0)
        self._sync_ui()
        self._apply_style()

    def _wrap(self, w: QWidget) -> QScrollArea:
        sa = QScrollArea()
        sa.setWidgetResizable(True)
        sa.setFrameShape(QFrame.Shape.NoFrame)
        sa.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        sa.setWidget(w)
        return sa

    def _switch_tab(self, idx: int):
        self.stack.setCurrentIndex(idx)
        for i, b in enumerate(self.tab_btns):
            b.setChecked(i == idx)

    def _build_layout_page(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(2, 4, 2, 12)
        lay.setSpacing(12)

        c1, l1 = make_card("Default Keyboard Layout", "Choose which layout opens by default (you can still flip anytime with >_).")
        r = QHBoxLayout()
        self.btn_lay_swype = QPushButton("Swype QWERTY\nPhone + Predictions + Emojis")
        self.btn_lay_swype.setObjectName("SegBtn")
        self.btn_lay_swype.setCheckable(True)
        self.btn_lay_swype.setMinimumHeight(62)
        self.btn_lay_hacker = QPushButton("Hacker's Keyboard\nFull 5-Row PC + F1–F12")
        self.btn_lay_hacker.setObjectName("SegBtn")
        self.btn_lay_hacker.setCheckable(True)
        self.btn_lay_hacker.setMinimumHeight(62)
        self.btn_lay_swype.clicked.connect(lambda: self._set_layout("swype"))
        self.btn_lay_hacker.clicked.connect(lambda: self._set_layout("hacker"))
        r.addWidget(self.btn_lay_swype)
        r.addWidget(self.btn_lay_hacker)
        l1.addLayout(r)
        lay.addWidget(c1)

        c2, l2 = make_card("Fixed Keyboard Height", "Locks exact keyboard height so it never randomly resizes.")
        self.sl_port_h = SliderRow("Portrait Height (600p base)", 260, 540, self.cfg["portrait_height"], " px", step=10, on_change=lambda v: self.cfg.__setitem__("portrait_height", v))
        self.sl_land_h = SliderRow("Landscape Height (600p base)", 180, 360, self.cfg["landscape_height"], " px", step=10, on_change=lambda v: self.cfg.__setitem__("landscape_height", v))
        l2.addWidget(self.sl_port_h)
        l2.addWidget(self.sl_land_h)
        lay.addWidget(c2)

        lay.addStretch()
        return w

    def _build_swype_page(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(2, 4, 2, 12)
        lay.setSpacing(12)

        c1, l1 = make_card("Swype & Predictions")
        self.chk_swype = QCheckBox("Enable Swype glide-typing with glowing trail")
        self.chk_swype.setMinimumHeight(40)
        self.chk_swype.toggled.connect(lambda v: self.cfg.__setitem__("swype_enabled", v))
        self.sl_swype_px = SliderRow("Swype Activation Distance", 20, 56, self.cfg["swype_threshold_px"], " px", step=2, on_change=lambda v: self.cfg.__setitem__("swype_threshold_px", v))
        self.chk_preds = QCheckBox("Show context-aware next-word prediction bar")
        self.chk_preds.setMinimumHeight(40)
        self.chk_preds.toggled.connect(lambda v: self.cfg.__setitem__("show_predictions", v))
        self.chk_autocap = QCheckBox("Auto-capitalize sentence starts")
        self.chk_autocap.setMinimumHeight(40)
        self.chk_autocap.toggled.connect(lambda v: self.cfg.__setitem__("auto_capitalize", v))
        l1.addWidget(self.chk_swype)
        l1.addWidget(self.sl_swype_px)
        l1.addWidget(self.chk_preds)
        l1.addWidget(self.chk_autocap)
        lay.addWidget(c1)

        c2, l2 = make_card("Spacebar Cursor Control & Learning")
        self.chk_sb_swipe = QCheckBox("Swipe left/right on Spacebar to move text cursor")
        self.chk_sb_swipe.setMinimumHeight(40)
        self.chk_sb_swipe.toggled.connect(lambda v: self.cfg.__setitem__("spacebar_cursor_swipe", v))
        self.sl_sb_step = SliderRow("Cursor Swipe Sensitivity", 10, 28, self.cfg["spacebar_step_px"], " px", step=2, on_change=lambda v: self.cfg.__setitem__("spacebar_step_px", v))
        btn_clear_lm = QPushButton("Clear Learned Swype Dictionary")
        btn_clear_lm.setObjectName("DangerBtn")
        btn_clear_lm.setMinimumHeight(44)
        btn_clear_lm.clicked.connect(self._clear_learned_lm)
        l2.addWidget(self.chk_sb_swipe)
        l2.addWidget(self.sl_sb_step)
        l2.addWidget(btn_clear_lm)
        lay.addWidget(c2)

        lay.addStretch()
        return w

    def _build_behavior_page(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(2, 4, 2, 12)
        lay.setSpacing(12)

        c1, l1 = make_card("Smart Visibility & Input Engine")
        self.chk_auto_open = QCheckBox("Auto-open keyboard when tapping text boxes")
        self.chk_auto_open.setMinimumHeight(40)
        self.chk_auto_open.toggled.connect(lambda v: self.cfg.__setitem__("auto_open_on_textbox", v))
        self.chk_tap_out = QCheckBox("Dismiss keyboard when tapping outside")
        self.chk_tap_out.setMinimumHeight(40)
        self.chk_tap_out.toggled.connect(lambda v: self.cfg.__setitem__("tap_outside_to_hide", v))
        self.chk_android_hide = QCheckBox("Auto-hide when Android soft keyboard opens")
        self.chk_android_hide.setMinimumHeight(40)
        self.chk_android_hide.toggled.connect(lambda v: self.cfg.__setitem__("auto_hide_on_android_kbd", v))
        self.chk_xtest = QCheckBox("Use ultra-fast in-process libXtst key injection (Recommended)")
        self.chk_xtest.setMinimumHeight(40)
        self.chk_xtest.toggled.connect(lambda v: self.cfg.__setitem__("use_fast_xtest", v))
        self.chk_haptic = QCheckBox("Haptic / Taptic vibration on keypress")
        self.chk_haptic.setMinimumHeight(40)
        self.chk_haptic.toggled.connect(lambda v: self.cfg.__setitem__("haptic_enabled", v))
        self.sl_haptic_ms = SliderRow(
            "Vibration Strength", 10, 40, int(self.cfg.get("haptic_ms", 18)), " ms", step=2,
            on_change=lambda v: self.cfg.__setitem__("haptic_ms", v),
        )
        for wdg in (self.chk_auto_open, self.chk_tap_out, self.chk_android_hide, self.chk_xtest, self.chk_haptic, self.sl_haptic_ms):
            l1.addWidget(wdg)
        lay.addWidget(c1)

        c2, l2 = make_card("Reset Defaults")
        btn_reset = QPushButton("Reset Keyboard Settings to Defaults")
        btn_reset.setObjectName("SecondaryBtn")
        btn_reset.setMinimumHeight(44)
        btn_reset.clicked.connect(self._reset_defaults)
        l2.addWidget(btn_reset)
        lay.addWidget(c2)

        lay.addStretch()
        return w

    def _set_layout(self, val: str):
        self.cfg["default_layout"] = val
        self.btn_lay_swype.setChecked(val == "swype")
        self.btn_lay_hacker.setChecked(val == "hacker")

    def _sync_ui(self):
        self._set_layout(self.cfg.get("default_layout", "swype"))
        self.sl_port_h.set_value(self.cfg["portrait_height"])
        self.sl_land_h.set_value(self.cfg["landscape_height"])
        self.chk_swype.setChecked(bool(self.cfg["swype_enabled"]))
        self.sl_swype_px.set_value(self.cfg["swype_threshold_px"])
        self.chk_preds.setChecked(bool(self.cfg["show_predictions"]))
        self.chk_autocap.setChecked(bool(self.cfg["auto_capitalize"]))
        self.chk_sb_swipe.setChecked(bool(self.cfg["spacebar_cursor_swipe"]))
        self.sl_sb_step.set_value(self.cfg["spacebar_step_px"])
        self.chk_auto_open.setChecked(bool(self.cfg["auto_open_on_textbox"]))
        self.chk_tap_out.setChecked(bool(self.cfg["tap_outside_to_hide"]))
        self.chk_android_hide.setChecked(bool(self.cfg["auto_hide_on_android_kbd"]))
        self.chk_xtest.setChecked(bool(self.cfg["use_fast_xtest"]))
        self.chk_haptic.setChecked(bool(self.cfg.get("haptic_enabled", True)))
        self.sl_haptic_ms.set_value(int(self.cfg.get("haptic_ms", 18)))

    def _toast(self, msg: str):
        self.toast_lbl.setText(msg)
        self.toast_lbl.show()
        QTimer.singleShot(3000, self.toast_lbl.hide)

    def _apply(self):
        save_kbd_config(self.cfg)
        self._toast("Saved & reloaded Touch Keyboard live!")

    def _open_keyboard(self):
        save_kbd_config(self.cfg)
        try:
            OPEN_SIGNAL.write_text("1", encoding="utf-8")
        except OSError:
            pass

    def _clear_learned_lm(self):
        ans = QMessageBox.question(
            self,
            "Clear Learned Swype Words",
            "Reset your adaptive personal Swype word history?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if ans == QMessageBox.StandardButton.Yes:
            try:
                USER_LM_PATH.unlink(missing_ok=True)
            except OSError:
                pass
            save_kbd_config(self.cfg)
            self._toast("Cleared adaptive Swype dictionary.")

    def _reset_defaults(self):
        self.cfg = dict(DEFAULT_KBD_CFG)
        self._sync_ui()
        self._apply()

    def _apply_style(self):
        self.setStyleSheet("""
        QMainWindow, QWidget { background-color: #0E1118; color: #EEF2F8; font-family: "Noto Sans", sans-serif; font-size: 13px; }
        QScrollArea { background: transparent; }
        QLabel#AppTitle { font-size: 20px; font-weight: 700; color: #FFFFFF; }
        QLabel#AppSub { font-size: 11px; color: #8B96AB; }
        QFrame#Card { background-color: #161B26; border: 1px solid #242C3D; border-radius: 14px; }
        QLabel#CardTitle { font-size: 15px; font-weight: 700; color: #F4F7FC; background: transparent; }
        QLabel#CardSub { font-size: 11px; color: #8E99AF; background: transparent; }
        QLabel#RowLabel { font-size: 13px; font-weight: 600; background: transparent; }
        QLabel#ValuePill { background-color: #20283A; color: #4C9AFF; border-radius: 8px; padding: 3px 10px; font-weight: 700; min-width: 68px; }
        QLabel#StatusToast { background-color: #18293E; border: 1px solid #4C9AFF; color: #E8F2FF; border-radius: 10px; padding: 8px 12px; font-weight: 600; }
        QPushButton#TabBtn { background-color: #171C28; border: 1px solid #242D40; border-radius: 10px; color: #9BA7BE; font-weight: 600; }
        QPushButton#TabBtn:checked { background-color: #4C9AFF; border-color: #4C9AFF; color: #0B1018; font-weight: 700; }
        QPushButton#SegBtn { background-color: #1D2434; border: 1px solid #2B354C; border-radius: 12px; color: #DCE4F2; font-weight: 600; padding: 8px; }
        QPushButton#SegBtn:checked { background-color: #1A2C44; border: 2px solid #4C9AFF; color: #FFFFFF; }
        QPushButton#StepBtn { background-color: #222A3C; border: 1px solid #303C54; border-radius: 10px; font-size: 18px; font-weight: 700; color: #FFFFFF; }
        QPushButton#PrimaryBtn { background-color: #4C9AFF; border: none; border-radius: 12px; color: #0B1018; font-size: 15px; font-weight: 700; }
        QPushButton#SecondaryBtn { background-color: #1E2536; border: 1px solid #2F3A52; border-radius: 12px; color: #E5ECF7; font-weight: 600; }
        QPushButton#DangerBtn { background-color: #3A1D24; border: 1px solid #7C3340; border-radius: 12px; color: #FFD6DC; font-weight: 700; }
        QSlider::groove:horizontal { height: 8px; background: #252E42; border-radius: 4px; }
        QSlider::sub-page:horizontal { background: #4C9AFF; border-radius: 4px; }
        QSlider::handle:horizontal { background: #FFFFFF; border: 3px solid #4C9AFF; width: 24px; height: 24px; margin: -10px 0; border-radius: 14px; }
        QCheckBox { spacing: 10px; background: transparent; }
        QCheckBox::indicator { width: 22px; height: 22px; border-radius: 6px; border: 2px solid #3B4863; background-color: #1B2230; }
        QCheckBox::indicator:checked { background-color: #4C9AFF; border-color: #4C9AFF; }
        """)


def main():
    os.environ.setdefault("QT_QPA_PLATFORM", "xcb")
    app = QApplication(sys.argv)
    app.setFont(QFont("Noto Sans", 11))
    win = KeyboardSettingsWindow()
    try:
        ui_mode = json.loads((Path.home() / ".config" / "touch-desktop" / "config.json").read_text(encoding="utf-8")).get("ui_mode", "phone")
    except Exception:
        ui_mode = "phone"
    if ui_mode != "desktop":
        win.showMaximized()
    else:
        win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
