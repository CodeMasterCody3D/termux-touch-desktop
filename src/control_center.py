#!/usr/bin/env python3
"""
Touch Desktop Control Center — Unified, touch-friendly settings app for
DPI normalization, icon normalization, typography, window chrome, panels,
and touch ergonomics on Termux:X11 + Debian PRoot.
"""

import os
import subprocess
import sys
from pathlib import Path

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFrame,
    QGridLayout,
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

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine  # noqa: E402

ACCENT_SWATCHES = [
    ("Ocean", "#4C9AFF"),
    ("Violet", "#9B72FF"),
    ("Mint", "#2DD4BF"),
    ("Emerald", "#34D399"),
    ("Amber", "#F59E0B"),
    ("Rose", "#FB7185"),
]

UI_FONTS = ["Noto Sans", "DejaVu Sans", "Nimbus Sans", "Sans"]
MONO_FONTS = ["0xProto Nerd Font Mono", "Noto Mono", "DejaVu Sans Mono", "Monospace"]


def make_card(title: str = "", subtitle: str = "") -> tuple[QFrame, QVBoxLayout]:
    card = QFrame()
    card.setObjectName("Card")
    lay = QVBoxLayout(card)
    lay.setContentsMargins(16, 14, 16, 14)
    lay.setSpacing(10)
    if title:
        t = QLabel(title)
        t.setObjectName("CardTitle")
        lay.addWidget(t)
    if subtitle:
        s = QLabel(subtitle)
        s.setObjectName("CardSub")
        s.setWordWrap(True)
        lay.addWidget(s)
    return card, lay


class TouchSliderRow(QWidget):
    def __init__(self, label: str, min_v: int, max_v: int, val: int, unit: str = "", step: int = 1, on_change=None):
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
        btn_minus = QPushButton("−")
        btn_minus.setObjectName("StepBtn")
        btn_minus.setFixedSize(40, 40)
        btn_plus = QPushButton("+")
        btn_plus.setObjectName("StepBtn")
        btn_plus.setFixedSize(40, 40)

        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setMinimum(min_v)
        self.slider.setMaximum(max_v)
        self.slider.setSingleStep(step)
        self.slider.setPageStep(step * 2)
        self.slider.setValue(val)
        self.slider.setMinimumHeight(38)

        btn_minus.clicked.connect(lambda: self.slider.setValue(max(min_v, self.slider.value() - step)))
        btn_plus.clicked.connect(lambda: self.slider.setValue(min(max_v, self.slider.value() + step)))
        self.slider.valueChanged.connect(self._changed)

        row.addWidget(btn_minus)
        row.addWidget(self.slider, 1)
        row.addWidget(btn_plus)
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

    def value(self) -> int:
        return int(self.slider.value())


class TouchControlCenter(QMainWindow):
    def __init__(self):
        super().__init__()
        self.cfg = engine.load_config()
        self.setWindowTitle("Touch Desktop Settings")
        self.resize(560, 860)
        self.setMinimumSize(360, 520)

        root = QWidget()
        self.setCentralWidget(root)
        main_lay = QVBoxLayout(root)
        main_lay.setContentsMargins(12, 12, 12, 12)
        main_lay.setSpacing(10)

        # Header
        hdr = QHBoxLayout()
        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        h_title = QLabel("Touch Desktop")
        h_title.setObjectName("AppTitle")
        self.h_sub = QLabel("Unified DPI, Icons, Theme & Touch Control")
        self.h_sub.setObjectName("AppSub")
        title_box.addWidget(h_title)
        title_box.addWidget(self.h_sub)
        hdr.addLayout(title_box)
        hdr.addStretch()

        self.disp_pill = QLabel()
        self.disp_pill.setObjectName("DispPill")
        hdr.addWidget(self.disp_pill)
        main_lay.addLayout(hdr)

        # Segmented Tab Bar
        tab_bar = QHBoxLayout()
        tab_bar.setSpacing(6)
        self.tab_buttons: list[QPushButton] = []
        tab_names = ["Scale", "Icons & Text", "Look", "Panels", "System"]
        for idx, name in enumerate(tab_names):
            b = QPushButton(name)
            b.setObjectName("TabBtn")
            b.setCheckable(True)
            b.setMinimumHeight(44)
            b.clicked.connect(lambda checked, i=idx: self.switch_tab(i))
            tab_bar.addWidget(b)
            self.tab_buttons.append(b)
        main_lay.addLayout(tab_bar)

        # Stacked scrollable pages
        self.stack = QStackedWidget()
        main_lay.addWidget(self.stack, 1)

        self.stack.addWidget(self._wrap_scroll(self._build_scale_page()))
        self.stack.addWidget(self._wrap_scroll(self._build_icons_text_page()))
        self.stack.addWidget(self._wrap_scroll(self._build_look_page()))
        self.stack.addWidget(self._wrap_scroll(self._build_panels_page()))
        self.stack.addWidget(self._wrap_scroll(self._build_system_page()))

        # Status Toast
        self.status_lbl = QLabel("")
        self.status_lbl.setObjectName("StatusToast")
        self.status_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status_lbl.hide()
        main_lay.addWidget(self.status_lbl)

        # Sticky Bottom Action Bar
        bottom = QHBoxLayout()
        bottom.setSpacing(10)
        btn_normalize = QPushButton("Normalize All")
        btn_normalize.setObjectName("SecondaryBtn")
        btn_normalize.setMinimumHeight(50)
        btn_normalize.clicked.connect(self.normalize_everything)

        btn_apply = QPushButton("Apply Changes")
        btn_apply.setObjectName("PrimaryBtn")
        btn_apply.setMinimumHeight(50)
        btn_apply.clicked.connect(self.apply_all)

        bottom.addWidget(btn_normalize, 1)
        bottom.addWidget(btn_apply, 2)
        main_lay.addLayout(bottom)

        self.switch_tab(0)
        self._refresh_display_info()
        self._sync_widgets_from_cfg()
        self._apply_stylesheet()

    def _wrap_scroll(self, content: QWidget) -> QScrollArea:
        sa = QScrollArea()
        sa.setWidgetResizable(True)
        sa.setFrameShape(QFrame.Shape.NoFrame)
        sa.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        sa.setWidget(content)
        return sa

    def switch_tab(self, idx: int):
        self.stack.setCurrentIndex(idx)
        for i, b in enumerate(self.tab_buttons):
            b.setChecked(i == idx)

    def _refresh_display_info(self):
        info = engine.get_display_info()
        self.disp_pill.setText(f"{info['width']}×{info['height']}  •  {info['orientation']}")

    # ---------------- TAB 1: QUICK SCALE ----------------
    def _build_scale_page(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(2, 4, 2, 12)
        lay.setSpacing(12)

        # Presets card
        card_mode, clm = make_card("Interface Mode", "Switch anytime between Android-style Phone Shell and Desktop Taskbar.")
        m_row = QHBoxLayout()
        self.btn_mode_phone = QPushButton("📱 Phone Mode\nAndroid Nav + Home + Recents")
        self.btn_mode_phone.setObjectName("SegBtn")
        self.btn_mode_phone.setCheckable(True)
        self.btn_mode_phone.setMinimumHeight(62)
        self.btn_mode_desktop = QPushButton("🖥 Desktop Mode\nTaskbar + Running Apps")
        self.btn_mode_desktop.setObjectName("SegBtn")
        self.btn_mode_desktop.setCheckable(True)
        self.btn_mode_desktop.setMinimumHeight(62)
        self.btn_mode_phone.clicked.connect(lambda: self.switch_ui_mode("phone"))
        self.btn_mode_desktop.clicked.connect(lambda: self.switch_ui_mode("desktop"))
        m_row.addWidget(self.btn_mode_phone)
        m_row.addWidget(self.btn_mode_desktop)
        clm.addLayout(m_row)
        lay.addWidget(card_mode)

        # Keyboard Mode Switcher Card (Linux Swype/Hacker's Keyboard <-> Android System Keyboard)
        card_kbd, clk = make_card("Keyboard Backend", "Switch anytime between the built-in Linux Swype/Hacker's Keyboard and your Android System Keyboard.")
        k_row = QHBoxLayout()
        self.btn_kbd_linux = QPushButton("⌨ Linux Keyboard\nSwype • Hacker's • Arrows")
        self.btn_kbd_linux.setObjectName("SegBtn")
        self.btn_kbd_linux.setCheckable(True)
        self.btn_kbd_linux.setMinimumHeight(62)
        self.btn_kbd_android = QPushButton("📱 Android Keyboard\nSystem IME (Gboard/Samsung)")
        self.btn_kbd_android.setObjectName("SegBtn")
        self.btn_kbd_android.setCheckable(True)
        self.btn_kbd_android.setMinimumHeight(62)
        self.btn_kbd_linux.clicked.connect(lambda: self.switch_keyboard_mode("linux"))
        self.btn_kbd_android.clicked.connect(lambda: self.switch_keyboard_mode("android"))
        k_row.addWidget(self.btn_kbd_linux)
        k_row.addWidget(self.btn_kbd_android)
        clk.addLayout(k_row)

        bridge_row = QHBoxLayout()
        self.kbd_bridge_lbl = QLabel("Checking Wireless ADB / Shizuku…")
        self.kbd_bridge_lbl.setObjectName("CardSub")
        self.kbd_bridge_lbl.setWordWrap(True)
        btn_refresh_bridge = QPushButton("Refresh")
        btn_refresh_bridge.setObjectName("SecondaryBtn")
        btn_refresh_bridge.setFixedSize(88, 36)
        btn_refresh_bridge.clicked.connect(self._refresh_bridge_status)
        bridge_row.addWidget(self.kbd_bridge_lbl, 1)
        bridge_row.addWidget(btn_refresh_bridge)
        clk.addLayout(bridge_row)
        lay.addWidget(card_kbd)

        card, cl = make_card("One-Tap Touch Density", "Sets DPI, icons, text, titlebars, scrollbars, and dock in lockstep.")
        grid = QGridLayout()
        grid.setSpacing(10)
        self.preset_btns: dict[str, QPushButton] = {}
        for idx, (key, meta) in enumerate(engine.PRESETS.items()):
            btn = QPushButton(f"{meta['label']}\n{meta['dpi']} DPI • {meta['icon_size']}px icons")
            btn.setObjectName("PresetBtn")
            btn.setCheckable(True)
            btn.setMinimumHeight(68)
            btn.clicked.connect(lambda checked, k=key: self.select_preset(k))
            grid.addWidget(btn, idx // 2, idx % 2)
            self.preset_btns[key] = btn
        cl.addLayout(grid)
        lay.addWidget(card)

        # Master DPI card
        card2, cl2 = make_card("Master DPI Normalization", "Syncs Xft, GTK3/4, Qt (Debian PRoot), Xresources, and XFCE.")
        self.dpi_slider = TouchSliderRow("Global DPI", 72, 192, self.cfg["dpi"], " DPI", step=4, on_change=lambda v: self._set_cfg("dpi", v))
        cl2.addWidget(self.dpi_slider)
        lay.addWidget(card2)

        lay.addStretch()
        return w

    # ---------------- TAB 2: ICONS & TEXT ----------------
    def _build_icons_text_page(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(2, 4, 2, 12)
        lay.setSpacing(12)

        # Icon Normalization card
        card, cl = make_card("Unified Icon Normalization", "Keep desktop, dock, panel, menu, and file icons proportional.")
        self.chk_norm_icons = QCheckBox("Lock all icon sizes together (Recommended)")
        self.chk_norm_icons.setMinimumHeight(40)
        self.chk_norm_icons.toggled.connect(self._toggle_norm_icons)
        cl.addWidget(self.chk_norm_icons)

        self.master_icon_slider = TouchSliderRow(
            "Master Icon Size", 24, 64, self.cfg["icon_size"], " px", step=2, on_change=self._on_master_icon_changed
        )
        cl.addWidget(self.master_icon_slider)

        self.home_icon_slider = TouchSliderRow(
            "Home / Drawer App Icon Size", 48, 112, int(self.cfg.get("home_icon_size", 84)), " px", step=4,
            on_change=lambda v: self._set_cfg("home_icon_size", v),
        )
        cl.addWidget(self.home_icon_slider)

        self.icon_summary_lbl = QLabel()
        self.icon_summary_lbl.setObjectName("CardSub")
        cl.addWidget(self.icon_summary_lbl)

        # Optional per-surface overrides (shown only when unlocked)
        self.override_box = QWidget()
        ov_lay = QVBoxLayout(self.override_box)
        ov_lay.setContentsMargins(0, 6, 0, 0)
        ov_lay.setSpacing(6)
        self.desk_icon_slider = TouchSliderRow("Desktop Icons", 24, 96, self.cfg["desktop_icon_size"], " px", step=4, on_change=lambda v: self._set_cfg("desktop_icon_size", v))
        self.panel_icon_slider = TouchSliderRow("Dock / Panel Icons", 20, 64, self.cfg["panel_icon_size"], " px", step=2, on_change=lambda v: self._set_cfg("panel_icon_size", v))
        self.menu_icon_slider = TouchSliderRow("Menu / Toolbar Icons", 16, 56, self.cfg["menu_icon_size"], " px", step=2, on_change=lambda v: self._set_cfg("menu_icon_size", v))
        self.cursor_slider = TouchSliderRow("Pointer / Cursor Size", 16, 48, self.cfg["cursor_size"], " px", step=4, on_change=lambda v: self._set_cfg("cursor_size", v))
        ov_lay.addWidget(self.desk_icon_slider)
        ov_lay.addWidget(self.panel_icon_slider)
        ov_lay.addWidget(self.menu_icon_slider)
        ov_lay.addWidget(self.cursor_slider)
        cl.addWidget(self.override_box)

        # Icon theme
        it_row = QHBoxLayout()
        it_row.addWidget(QLabel("Icon Theme"))
        self.combo_icon_theme = QComboBox()
        self.combo_icon_theme.setMinimumHeight(42)
        for t in engine.list_icon_themes():
            self.combo_icon_theme.addItem(t)
        self.combo_icon_theme.currentTextChanged.connect(lambda t: self._set_cfg("icon_theme", t))
        it_row.addWidget(self.combo_icon_theme, 1)
        cl.addLayout(it_row)
        lay.addWidget(card)

        # Typography card
        card2, cl2 = make_card("Unified Typography", "One text size scales UI, titlebars, desktop labels, and terminal.")
        self.font_size_slider = TouchSliderRow("Text Size", 9, 20, self.cfg["font_size"], " pt", step=1, on_change=lambda v: self._set_cfg("font_size", v))
        cl2.addWidget(self.font_size_slider)

        uf_row = QHBoxLayout()
        uf_row.addWidget(QLabel("UI Font"))
        self.combo_ui_font = QComboBox()
        self.combo_ui_font.setMinimumHeight(42)
        for f in UI_FONTS:
            self.combo_ui_font.addItem(f)
        self.combo_ui_font.currentTextChanged.connect(lambda t: self._set_cfg("font_family", t))
        uf_row.addWidget(self.combo_ui_font, 1)
        cl2.addLayout(uf_row)

        mf_row = QHBoxLayout()
        mf_row.addWidget(QLabel("Mono Font"))
        self.combo_mono_font = QComboBox()
        self.combo_mono_font.setMinimumHeight(42)
        for f in MONO_FONTS:
            self.combo_mono_font.addItem(f)
        self.combo_mono_font.currentTextChanged.connect(lambda t: self._set_cfg("mono_family", t))
        mf_row.addWidget(self.combo_mono_font, 1)
        cl2.addLayout(mf_row)
        lay.addWidget(card2)

        lay.addStretch()
        return w

    # ---------------- TAB 3: APPEARANCE ----------------
    def _build_look_page(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(2, 4, 2, 12)
        lay.setSpacing(12)

        # Theme & Accent card
        card, cl = make_card("Theme & Accent")
        mode_row = QHBoxLayout()
        self.btn_dark = QPushButton("Dark Mode")
        self.btn_dark.setObjectName("SegBtn")
        self.btn_dark.setCheckable(True)
        self.btn_dark.setMinimumHeight(46)
        self.btn_light = QPushButton("Light Mode")
        self.btn_light.setObjectName("SegBtn")
        self.btn_light.setCheckable(True)
        self.btn_light.setMinimumHeight(46)
        self.btn_dark.clicked.connect(lambda: self._set_dark_mode(True))
        self.btn_light.clicked.connect(lambda: self._set_dark_mode(False))
        mode_row.addWidget(self.btn_dark)
        mode_row.addWidget(self.btn_light)
        cl.addLayout(mode_row)

        sw_row = QHBoxLayout()
        sw_row.setSpacing(8)
        self.swatch_btns: dict[str, QPushButton] = {}
        for name, hx in ACCENT_SWATCHES:
            b = QPushButton()
            b.setToolTip(name)
            b.setFixedHeight(40)
            b.setStyleSheet(f"background-color: {hx}; border-radius: 10px; border: 2px solid transparent;")
            b.clicked.connect(lambda checked, c=hx: self._set_accent(c))
            sw_row.addWidget(b)
            self.swatch_btns[hx] = b
        cl.addLayout(sw_row)
        lay.addWidget(card)

        # Window Chrome & Scrollbars card
        card2, cl2 = make_card("Touch Window Chrome", "Custom XFWM4 titlebars with big buttons & wide touch scrollbars.")
        self.titlebar_slider = TouchSliderRow("Titlebar Height", 32, 68, self.cfg["titlebar_height"], " px", step=2, on_change=lambda v: self._set_cfg("titlebar_height", v))
        self.scrollbar_slider = TouchSliderRow("Scrollbar Width", 10, 28, self.cfg["scrollbar_width"], " px", step=2, on_change=lambda v: self._set_cfg("scrollbar_width", v))
        cl2.addWidget(self.titlebar_slider)
        cl2.addWidget(self.scrollbar_slider)

        self.chk_desk_icons = QCheckBox("Show desktop icons")
        self.chk_desk_icons.setMinimumHeight(38)
        self.chk_desk_icons.toggled.connect(lambda v: self._set_cfg("show_desktop_icons", v))
        cl2.addWidget(self.chk_desk_icons)

        self.chk_compositor = QCheckBox("Enable window compositor (shadows/transparency)")
        self.chk_compositor.setMinimumHeight(38)
        self.chk_compositor.toggled.connect(lambda v: self._set_cfg("compositor", v))
        cl2.addWidget(self.chk_compositor)
        lay.addWidget(card2)

        # Wallpaper card
        card3, cl3 = make_card("Wallpaper")
        self.combo_wp = QComboBox()
        self.combo_wp.setMinimumHeight(44)
        self.wp_paths = engine.list_wallpapers()
        for wp in self.wp_paths:
            self.combo_wp.addItem(Path(wp).name, wp)
        self.combo_wp.currentIndexChanged.connect(lambda idx: self._set_cfg("wallpaper", self.combo_wp.itemData(idx) or ""))
        cl3.addWidget(self.combo_wp)
        lay.addWidget(card3)

        lay.addStretch()
        return w

    # ---------------- TAB 4: PANELS & TOUCH ----------------
    def _build_panels_page(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(2, 4, 2, 12)
        lay.setSpacing(12)

        card, cl = make_card("Panel Layout", "Phone-friendly locked bars with big touchable launchers.")
        lay_row = QHBoxLayout()
        self.btn_dual = QPushButton("Dual Bar\nTop Status + Bottom Dock")
        self.btn_dual.setObjectName("SegBtn")
        self.btn_dual.setCheckable(True)
        self.btn_dual.setMinimumHeight(60)
        self.btn_single = QPushButton("Single Bottom Bar\nMax Vertical Space")
        self.btn_single.setObjectName("SegBtn")
        self.btn_single.setCheckable(True)
        self.btn_single.setMinimumHeight(60)
        self.btn_dual.clicked.connect(lambda: self._set_panel_layout("dual"))
        self.btn_single.clicked.connect(lambda: self._set_panel_layout("single"))
        lay_row.addWidget(self.btn_dual)
        lay_row.addWidget(self.btn_single)
        cl.addLayout(lay_row)

        self.nav_height_slider = TouchSliderRow("Android Nav Bar Height", 54, 160, int(self.cfg.get("nav_bar_height", 124)), " px", step=4, on_change=lambda v: self._set_cfg("nav_bar_height", v))
        self.dock_slider = TouchSliderRow("Desktop Bottom Dock Height", 40, 84, self.cfg["dock_size"], " px", step=4, on_change=lambda v: self._set_cfg("dock_size", v))
        self.topbar_slider = TouchSliderRow("Top Status Bar Height", 28, 56, self.cfg["topbar_size"], " px", step=2, on_change=lambda v: self._set_cfg("topbar_size", v))
        cl.addWidget(self.nav_height_slider)
        cl.addWidget(self.dock_slider)
        cl.addWidget(self.topbar_slider)

        self.chk_autohide = QCheckBox("Auto-hide bottom dock when apps need space")
        self.chk_autohide.setMinimumHeight(40)
        self.chk_autohide.toggled.connect(lambda v: self._set_cfg("autohide_dock", v))
        cl.addWidget(self.chk_autohide)

        btn_rebuild = QPushButton("Rebuild & Reload Touch Panels Now")
        btn_rebuild.setObjectName("SecondaryBtn")
        btn_rebuild.setMinimumHeight(46)
        btn_rebuild.clicked.connect(self.rebuild_panels)
        cl.addWidget(btn_rebuild)
        lay.addWidget(card)

        card2, cl2 = make_card("Touch Ergonomics", "Prevents accidental drags and missed double-taps with fingers.")
        self.chk_scroll_shim = QCheckBox("Universal 1-finger touch scroll shim (GTK / Browser / X11 apps)")
        self.chk_scroll_shim.setMinimumHeight(40)
        self.chk_scroll_shim.toggled.connect(self._toggle_scroll_shim)
        cl2.addWidget(self.chk_scroll_shim)
        self.dc_dist_slider = TouchSliderRow("Double-Tap Jitter Tolerance", 8, 48, self.cfg["double_click_distance"], " px", step=4, on_change=lambda v: self._set_cfg("double_click_distance", v))
        self.drag_slider = TouchSliderRow("Drag Threshold", 6, 36, self.cfg["drag_threshold"], " px", step=2, on_change=lambda v: self._set_cfg("drag_threshold", v))
        self.dc_time_slider = TouchSliderRow("Double-Tap Window", 300, 800, self.cfg["double_click_time"], " ms", step=50, on_change=lambda v: self._set_cfg("double_click_time", v))
        cl2.addWidget(self.dc_dist_slider)
        cl2.addWidget(self.drag_slider)
        cl2.addWidget(self.dc_time_slider)
        lay.addWidget(card2)

        lay.addStretch()
        return w

    # ---------------- TAB 5: SYSTEM & APPS ----------------
    def _build_system_page(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(2, 4, 2, 12)
        lay.setSpacing(12)

        card, cl = make_card("Quick Tools")
        grid = QGridLayout()
        grid.setSpacing(10)
        tools = [
            ("Audio Mixer", ["pavucontrol"]),
            ("Terminal", ["xfce4-terminal"]),
            ("File Manager", ["thunar"]),
            ("App Launcher", ["xfce4-appfinder"]),
            ("Screenshot", ["xfce4-screenshooter"]),
            ("Display Info", ["xfce4-display-settings"]),
        ]
        for idx, (label, cmd) in enumerate(tools):
            b = QPushButton(label)
            b.setObjectName("SecondaryBtn")
            b.setMinimumHeight(48)
            b.clicked.connect(lambda checked, c=cmd: self._launch_tool(c))
            grid.addWidget(b, idx // 2, idx % 2)
        cl.addLayout(grid)
        lay.addWidget(card)

        card2, cl2 = make_card("Backup & Recovery", "Your original XFCE configuration was backed up before Touch Desktop made any changes.")
        btn_restore = QPushButton("Restore Original XFCE Config")
        btn_restore.setObjectName("DangerBtn")
        btn_restore.setMinimumHeight(48)
        btn_restore.clicked.connect(self.restore_backup)
        cl2.addWidget(btn_restore)
        lay.addWidget(card2)

        lay.addStretch()
        return w

    # ---------------- STATE HELPERS ----------------
    def _set_cfg(self, key: str, value):
        self.cfg[key] = value

    def select_preset(self, key: str):
        self.cfg = engine.apply_preset_to_config(self.cfg, key)
        self._sync_widgets_from_cfg()
        self.apply_all()

    def _toggle_norm_icons(self, checked: bool):
        self.cfg["normalize_icons"] = checked
        self.override_box.setVisible(not checked)
        if checked:
            self.cfg = engine.sync_normalized_icons(self.cfg)
            self._update_icon_summary()
            self.dock_slider.set_value(self.cfg["dock_size"])
            self.topbar_slider.set_value(self.cfg["topbar_size"])

    def _on_master_icon_changed(self, v: int):
        self.cfg["icon_size"] = v
        if self.cfg.get("normalize_icons", True):
            self.cfg = engine.sync_normalized_icons(self.cfg)
            self.desk_icon_slider.set_value(self.cfg["desktop_icon_size"])
            self.panel_icon_slider.set_value(self.cfg["panel_icon_size"])
            self.menu_icon_slider.set_value(self.cfg["menu_icon_size"])
            self.dock_slider.set_value(self.cfg["dock_size"])
            self.topbar_slider.set_value(self.cfg["topbar_size"])
        self._update_icon_summary()

    def _update_icon_summary(self):
        self.icon_summary_lbl.setText(
            f"Synced → Desktop: {self.cfg['desktop_icon_size']}px  •  Dock: {self.cfg['panel_icon_size']}px  •  Menus: {self.cfg['menu_icon_size']}px"
        )

    def _set_dark_mode(self, dark: bool):
        self.cfg["dark_mode"] = dark
        self.btn_dark.setChecked(dark)
        self.btn_light.setChecked(not dark)
        if dark and self.cfg["icon_theme"] == "breeze":
            self.cfg["icon_theme"] = "breeze-dark"
            self._select_combo(self.combo_icon_theme, "breeze-dark")
        elif not dark and self.cfg["icon_theme"] == "breeze-dark":
            self.cfg["icon_theme"] = "breeze"
            self._select_combo(self.combo_icon_theme, "breeze")

    def _set_accent(self, hx: str):
        self.cfg["accent_color"] = hx
        self._apply_stylesheet()

    def _set_panel_layout(self, layout: str):
        self.cfg["panel_layout"] = layout
        self.btn_dual.setChecked(layout == "dual")
        self.btn_single.setChecked(layout == "single")

    def _select_combo(self, combo: QComboBox, text: str):
        idx = combo.findText(text)
        if idx >= 0:
            combo.blockSignals(True)
            combo.setCurrentIndex(idx)
            combo.blockSignals(False)

    def _sync_widgets_from_cfg(self):
        for k, b in self.preset_btns.items():
            b.setChecked(self.cfg.get("preset") == k)
        self.dpi_slider.set_value(self.cfg["dpi"])
        self.chk_norm_icons.blockSignals(True)
        self.chk_norm_icons.setChecked(bool(self.cfg.get("normalize_icons", True)))
        self.chk_norm_icons.blockSignals(False)
        self.override_box.setVisible(not bool(self.cfg.get("normalize_icons", True)))

        self.master_icon_slider.set_value(self.cfg["icon_size"])
        self.desk_icon_slider.set_value(self.cfg["desktop_icon_size"])
        self.panel_icon_slider.set_value(self.cfg["panel_icon_size"])
        self.menu_icon_slider.set_value(self.cfg["menu_icon_size"])
        self.cursor_slider.set_value(self.cfg["cursor_size"])
        self._update_icon_summary()

        self._select_combo(self.combo_icon_theme, self.cfg["icon_theme"])
        self.font_size_slider.set_value(self.cfg["font_size"])
        self._select_combo(self.combo_ui_font, self.cfg["font_family"])
        self._select_combo(self.combo_mono_font, self.cfg["mono_family"])

        self.btn_dark.setChecked(bool(self.cfg["dark_mode"]))
        self.btn_light.setChecked(not bool(self.cfg["dark_mode"]))
        self.titlebar_slider.set_value(self.cfg["titlebar_height"])
        self.scrollbar_slider.set_value(self.cfg["scrollbar_width"])
        self.chk_desk_icons.setChecked(bool(self.cfg.get("show_desktop_icons", True)))
        self.chk_compositor.setChecked(bool(self.cfg.get("compositor", False)))

        wp = self.cfg.get("wallpaper", "")
        for i in range(self.combo_wp.count()):
            if self.combo_wp.itemData(i) == wp:
                self.combo_wp.blockSignals(True)
                self.combo_wp.setCurrentIndex(i)
                self.combo_wp.blockSignals(False)
                break

        self._set_panel_layout(self.cfg.get("panel_layout", "dual"))
        ui_mode = self.cfg.get("ui_mode", "phone")
        self.btn_mode_phone.setChecked(ui_mode == "phone")
        self.btn_mode_desktop.setChecked(ui_mode == "desktop")
        kbd_mode = self.cfg.get("keyboard_mode", "linux")
        self.btn_kbd_linux.setChecked(kbd_mode == "linux")
        self.btn_kbd_android.setChecked(kbd_mode == "android")
        self._refresh_bridge_status()
        self.nav_height_slider.set_value(int(self.cfg.get("nav_bar_height", 124)))
        self.home_icon_slider.set_value(int(self.cfg.get("home_icon_size", 84)))
        self.dock_slider.set_value(self.cfg["dock_size"])
        self.topbar_slider.set_value(self.cfg["topbar_size"])
        self.chk_autohide.setChecked(bool(self.cfg.get("autohide_dock", False)))
        self.chk_scroll_shim.blockSignals(True)
        self.chk_scroll_shim.setChecked(bool(self.cfg.get("universal_scroll_shim", True)))
        self.chk_scroll_shim.blockSignals(False)
        self.dc_dist_slider.set_value(self.cfg["double_click_distance"])
        self.drag_slider.set_value(self.cfg["drag_threshold"])
        self.dc_time_slider.set_value(self.cfg["double_click_time"])

    def _toast(self, msg: str):
        self.status_lbl.setText(msg)
        self.status_lbl.show()
        QTimer.singleShot(3500, self.status_lbl.hide)

    def _toggle_scroll_shim(self, checked: bool):
        self.cfg["universal_scroll_shim"] = checked
        msg = engine.set_universal_scroll_shim(checked)
        self._toast(msg)

    def _refresh_bridge_status(self):
        bridge, status = engine.get_android_ime_bridge_status()
        prefix = "🟢 " if bridge else "⚪ "
        self.kbd_bridge_lbl.setText(prefix + status)

    def switch_keyboard_mode(self, mode: str):
        self.cfg["keyboard_mode"] = mode
        self.btn_kbd_linux.setChecked(mode == "linux")
        self.btn_kbd_android.setChecked(mode == "android")
        msg = engine.set_keyboard_mode(mode)
        self._refresh_bridge_status()
        self._toast(msg)

    def switch_ui_mode(self, mode: str):
        self.cfg["ui_mode"] = mode
        self.btn_mode_phone.setChecked(mode == "phone")
        self.btn_mode_desktop.setChecked(mode == "desktop")
        msg = engine.set_ui_mode(mode)
        self._toast(msg)

    def apply_all(self):
        logs = engine.apply_xfce_settings(self.cfg)
        self._refresh_display_info()
        self._toast("Applied: " + logs[0] + " • " + logs[1])

    def normalize_everything(self):
        self.cfg["normalize_icons"] = True
        self.cfg = engine.sync_normalized_icons(self.cfg)
        self._sync_widgets_from_cfg()
        engine.apply_xfce_settings(self.cfg)
        msg = engine.setup_touch_panels(self.cfg)
        self._refresh_display_info()
        self._toast(f"Normalized everything! ({msg})")

    def rebuild_panels(self):
        engine.apply_xfce_settings(self.cfg)
        msg = engine.setup_touch_panels(self.cfg)
        self._toast(msg)

    def restore_backup(self):
        ans = QMessageBox.question(
            self,
            "Restore Original Config",
            "Restore your original XFCE4 panels, fonts, and settings from backup?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if ans == QMessageBox.StandardButton.Yes:
            msg = engine.restore_backup()
            self._toast(msg)

    def _launch_tool(self, cmd: list[str]):
        exe = cmd[0]
        tbin = engine.TERMUX_BIN / exe
        if tbin.exists():
            ok = engine.launch_on_termux_host([str(tbin)] + cmd[1:])
            if not ok:
                self._toast(f"Failed to launch {exe}")
            return
        env = engine.get_xfce_dbus_env()
        env.pop("LD_PRELOAD", None)
        try:
            subprocess.Popen(cmd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        except Exception as e:
            self._toast(f"Failed to launch {exe}: {e}")

    def _apply_stylesheet(self):
        accent = self.cfg.get("accent_color", "#4C9AFF")
        for hx, b in self.swatch_btns.items():
            bdr = "#FFFFFF" if hx == accent else "transparent"
            b.setStyleSheet(f"background-color: {hx}; border-radius: 10px; border: 3px solid {bdr};")

        self.setStyleSheet(f"""
        QMainWindow, QWidget {{
            background-color: #0E1118;
            color: #EEF2F8;
            font-family: "Noto Sans", "DejaVu Sans", sans-serif;
            font-size: 13px;
        }}
        QScrollArea {{
            background: transparent;
        }}
        QLabel#AppTitle {{
            font-size: 20px;
            font-weight: 700;
            color: #FFFFFF;
        }}
        QLabel#AppSub {{
            font-size: 11px;
            color: #8B96AB;
        }}
        QLabel#DispPill {{
            background-color: #1A2030;
            border: 1px solid #2A3348;
            border-radius: 12px;
            padding: 6px 10px;
            font-size: 11px;
            color: #B8C4DA;
        }}
        QFrame#Card {{
            background-color: #161B26;
            border: 1px solid #242C3D;
            border-radius: 14px;
        }}
        QLabel#CardTitle {{
            font-size: 15px;
            font-weight: 700;
            color: #F4F7FC;
            background: transparent;
        }}
        QLabel#CardSub {{
            font-size: 11px;
            color: #8E99AF;
            background: transparent;
        }}
        QLabel#RowLabel {{
            font-size: 13px;
            font-weight: 600;
            background: transparent;
        }}
        QLabel#ValuePill {{
            background-color: #20283A;
            color: {accent};
            border-radius: 8px;
            padding: 3px 10px;
            font-weight: 700;
            min-width: 68px;
        }}
        QLabel#StatusToast {{
            background-color: #18293E;
            border: 1px solid {accent};
            color: #E8F2FF;
            border-radius: 10px;
            padding: 8px 12px;
            font-weight: 600;
        }}
        QPushButton#TabBtn {{
            background-color: #171C28;
            border: 1px solid #242D40;
            border-radius: 10px;
            color: #9BA7BE;
            font-weight: 600;
            padding: 6px 4px;
        }}
        QPushButton#TabBtn:checked {{
            background-color: {accent};
            border-color: {accent};
            color: #0B1018;
            font-weight: 700;
        }}
        QPushButton#PresetBtn, QPushButton#SegBtn {{
            background-color: #1D2434;
            border: 1px solid #2B354C;
            border-radius: 12px;
            color: #DCE4F2;
            font-weight: 600;
            padding: 8px;
        }}
        QPushButton#PresetBtn:checked, QPushButton#SegBtn:checked {{
            background-color: #1A2C44;
            border: 2px solid {accent};
            color: #FFFFFF;
        }}
        QPushButton#StepBtn {{
            background-color: #222A3C;
            border: 1px solid #303C54;
            border-radius: 10px;
            font-size: 18px;
            font-weight: 700;
            color: #FFFFFF;
        }}
        QPushButton#StepBtn:pressed {{
            background-color: {accent};
            color: #0B1018;
        }}
        QPushButton#PrimaryBtn {{
            background-color: {accent};
            border: none;
            border-radius: 12px;
            color: #0B1018;
            font-size: 15px;
            font-weight: 700;
        }}
        QPushButton#SecondaryBtn {{
            background-color: #1E2536;
            border: 1px solid #2F3A52;
            border-radius: 12px;
            color: #E5ECF7;
            font-weight: 600;
        }}
        QPushButton#DangerBtn {{
            background-color: #3A1D24;
            border: 1px solid #7C3340;
            border-radius: 12px;
            color: #FFD6DC;
            font-weight: 700;
        }}
        QSlider::groove:horizontal {{
            height: 8px;
            background: #252E42;
            border-radius: 4px;
        }}
        QSlider::sub-page:horizontal {{
            background: {accent};
            border-radius: 4px;
        }}
        QSlider::handle:horizontal {{
            background: #FFFFFF;
            border: 3px solid {accent};
            width: 24px;
            height: 24px;
            margin: -10px 0;
            border-radius: 14px;
        }}
        QComboBox {{
            background-color: #1F2636;
            border: 1px solid #303B52;
            border-radius: 10px;
            padding: 6px 12px;
            color: #EEF2F8;
        }}
        QCheckBox {{
            spacing: 10px;
            background: transparent;
        }}
        QCheckBox::indicator {{
            width: 22px;
            height: 22px;
            border-radius: 6px;
            border: 2px solid #3B4863;
            background-color: #1B2230;
        }}
        QCheckBox::indicator:checked {{
            background-color: {accent};
            border-color: {accent};
        }}
        QScrollBar:vertical {{
            width: 14px;
            background: #121620;
            border-radius: 7px;
        }}
        QScrollBar::handle:vertical {{
            background: #2E384E;
            min-height: 44px;
            border-radius: 7px;
        }}
        """)


def main():
    os.environ.setdefault("QT_QPA_PLATFORM", "xcb")
    app = QApplication(sys.argv)
    app.setFont(QFont("Noto Sans", 11))
    win = TouchControlCenter()
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
