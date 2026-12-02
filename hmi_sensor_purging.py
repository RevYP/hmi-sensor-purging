import sys
import os
import time
from datetime import datetime

from PyQt5.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
    QPushButton, QLabel, QFrame, QTextEdit, QProgressBar, QMessageBox
)
from PyQt5.QtCore import QThread, pyqtSignal, Qt, QTimer
from PyQt5.QtGui import QFont, QPixmap

# ==============================================================================
# PALET & TIPOGRAFI (gaya HMI industri: abu-abu netral, warna hanya untuk status)
# ==============================================================================
C = {
    "bg":       "#1b1f24",
    "header":   "#23282f",
    "panel":    "#242a31",
    "inner":    "#1a1e23",
    "border":   "#3a424c",
    "text":     "#e4e7eb",
    "text_dim": "#8e98a4",
    "ok":       "#3fae5a",
    "warn":     "#e0a526",
    "alarm":    "#d64545",
    "water":    "#3d9bd1",
    "inactive": "#6b7480",
}
UI_FONT   = "Segoe UI"     # Pada Raspberry Pi (Linux) ganti ke "DejaVu Sans"
MONO_FONT = "Consolas"     # Pada Raspberry Pi (Linux) ganti ke "DejaVu Sans Mono"

APP_QSS = f"""
QMainWindow {{ background: {C['bg']}; }}
QWidget#central {{ background: {C['bg']}; }}
QFrame#header {{
    background: {C['header']};
    border-bottom: 2px solid {C['border']};
}}
QFrame#panel {{
    background: {C['panel']};
    border: 1px solid {C['border']};
}}
QFrame#inner {{
    background: {C['inner']};
    border: 1px solid {C['border']};
}}
QFrame#sep {{
    background: {C['border']};
    border: none;
}}
QTextEdit#log {{
    background: #15181d;
    color: #c9d1d9;
    border: 1px solid {C['border']};
    font-family: {MONO_FONT};
    font-size: 9pt;
    padding: 6px;
}}
QProgressBar {{
    border: 1px solid {C['border']};
    background: #15181d;
    color: {C['text']};
    text-align: center;
    font-size: 8pt;
}}
QProgressBar::chunk {{
    background: {C['ok']};
}}
QStatusBar {{
    background: {C['header']};
    color: {C['text_dim']};
    border-top: 1px solid {C['border']};
}}
QStatusBar QLabel {{
    background: transparent;
}}
"""

# ==============================================================================
# KONFIGURASI PIN GPIO (MODE BCM)
# ==============================================================================
# Unit Partikuler (2 katup)
SOL_P_WATER   = 17  # Pin 11 -> Relay IN1 (K1): Katup Air Partikuler
SOL_P_AIR     = 27  # Pin 13 -> Relay IN2 (K2): Katup Udara Partikuler

# Unit Amonia (4 katup: 2 air, 2 udara)
SOL_A_WATER_1 = 22  # Pin 15 -> Relay IN3 (K3): Katup Air Amonia 1
SOL_A_WATER_2 = 23  # Pin 16 -> Relay IN4 (K4): Katup Air Amonia 2
SOL_A_AIR_1   = 24  # Pin 18 -> Relay IN5 (K5): Katup Udara Amonia 1
SOL_A_AIR_2   = 25  # Pin 22 -> Relay IN6 (K6): Katup Udara Amonia 2

ALL_PINS = [
    SOL_P_WATER, SOL_P_AIR,
    SOL_A_WATER_1, SOL_A_WATER_2, SOL_A_AIR_1, SOL_A_AIR_2
]

GROUPS = {
    "P": {"water": [SOL_P_WATER],                   "air": [SOL_P_AIR]},
    "A": {"water": [SOL_A_WATER_1, SOL_A_WATER_2],  "air": [SOL_A_AIR_1, SOL_A_AIR_2]},
}

# Logika relay active-LOW (0 = energized / katup terbuka, 1 = de-energized / katup tertutup)
RELAY_ON  = 0
RELAY_OFF = 1

try:
    import RPi.GPIO as GPIO
    GPIO.setmode(GPIO.BCM)
    GPIO.setwarnings(False)
    for pin in ALL_PINS:
        GPIO.setup(pin, GPIO.OUT, initial=RELAY_OFF)
    IS_PI = True
except (ImportError, RuntimeError):
    IS_PI = False

# ==============================================================================
# KONFIGURASI MODUL ADC ADS1115 (ALAMAT I2C 0x48)
# ==============================================================================
try:
    import board
    import busio
    import adafruit_ads1x15.ads1115 as ADS
    from adafruit_ads1x15.analog_in import AnalogIn
    i2c = busio.I2C(board.SCL, board.SDA)
    ads = ADS.ADS1115(i2c, address=0x48)
    chan_p = AnalogIn(ads, ADS.P0)  # Kanal A0: HW-685 #1 (Partikuler)
    chan_a = AnalogIn(ads, ADS.P1)  # Kanal A1: HW-685 #2 (Amonia)
    HAS_ADC = True
except Exception:
    HAS_ADC = False

# ==============================================================================
# PARAMETER OPERASI & SKALA TRANSMITTER TELEDYNE LGA 4000Z
# ==============================================================================
WATER_DURATION_SEC = 30 * 60  # Tahap 1: pembilasan air, 30 menit
AIR_DURATION_SEC   = 30 * 60  # Tahap 2: pengeringan udara, 30 menit

FAULT_LOW_MA  = 3.0           # Batas bawah sinyal fault (< 3.0 mA)
FAULT_HIGH_MA = 20.0          # Batas atas sinyal fault (> 20.0 mA)

PARTICULATE_MIN, PARTICULATE_MAX = 0.0, 100.0  # mg/Nm3
AMMONIA_MIN, AMMONIA_MAX         = 0.0, 50.0   # ppm

ANALYZERS = {
    "P": {
        "name": "PARTIKULER",
        "title": "ANALYZER PARTIKULER  |  Teledyne LGA 4000Z",
        "subtitle": "Input ADC ADS1115 kanal A0  |  Aktuator: 1 katup air, 1 katup udara",
        "unit": "mg/Nm³",
        "eng_min": PARTICULATE_MIN,
        "eng_max": PARTICULATE_MAX,
    },
    "A": {
        "name": "AMONIA",
        "title": "ANALYZER AMONIA (NH3)  |  Teledyne LGA 4000Z",
        "subtitle": "Input ADC ADS1115 kanal A1  |  Aktuator: 2 katup air, 2 katup udara",
        "unit": "ppm",
        "eng_min": AMMONIA_MIN,
        "eng_max": AMMONIA_MAX,
    },
}

# (key, jenis katup, judul, label tag/GPIO)
VALVE_DEFS = {
    "P": [
        ("w1", "water", "Katup Air",       "GPIO 17 / K1"),
        ("a1", "air",   "Katup Udara",     "GPIO 27 / K2"),
    ],
    "A": [
        ("w1", "water", "Katup Air 1",     "GPIO 22 / K3"),
        ("w2", "water", "Katup Air 2",     "GPIO 23 / K4"),
        ("a1", "air",   "Katup Udara 1",   "GPIO 24 / K5"),
        ("a2", "air",   "Katup Udara 2",   "GPIO 25 / K6"),
    ],
}


# ==============================================================================
# HELPER UI
# ==============================================================================
def lbl(text="", size=9, bold=False, color=None, mono=False, align=None):
    label = QLabel(text)
    font = QFont(MONO_FONT if mono else UI_FONT, size)
    font.setBold(bold)
    label.setFont(font)
    label.setStyleSheet(f"color: {color or C['text']}; background: transparent; border: none;")
    if align is not None:
        label.setAlignment(align)
    return label


def hline():
    line = QFrame()
    line.setObjectName("sep")
    line.setFixedHeight(1)
    return line


def badge(label, text, fg, bg):
    label.setText(text)
    label.setStyleSheet(f"color: {fg}; background: {bg}; padding: 3px 8px; border: none;")


def valve_style(kind, is_open):
    if not is_open:
        return (f"background: {C['inner']}; color: {C['text_dim']}; "
                f"border: 1px solid {C['border']}; padding: 8px;")
    col = C["water"] if kind == "water" else C["ok"]
    return f"background: {C['inner']}; color: {col}; border: 2px solid {col}; padding: 8px;"


def set_gpio_group(pins, state_on: bool):
    """Mengubah status logika keluaran GPIO pada kelompok pin aktuator."""
    if IS_PI:
        logic_level = RELAY_ON if state_on else RELAY_OFF
        for pin in pins:
            GPIO.output(pin, logic_level)


# ==============================================================================
# THREAD SIKLUS PURGING SEKUENSIAL
# ==============================================================================
class PurgingWorker(QThread):
    status_signal   = pyqtSignal(str, str, str)    # kode_unit, teks_status, warna_hex
    log_signal      = pyqtSignal(str)              # pesan_log
    valve_signal    = pyqtSignal(str, bool, bool)  # kode_unit, air_terbuka, udara_terbuka
    progress_signal = pyqtSignal(str, int, str)    # kode_unit, persen, sisa_waktu
    finished_signal = pyqtSignal(str, bool)        # kode_unit, selesai_normal

    def __init__(self, unit_code, unit_label, water_pins, air_pins):
        super().__init__()
        self.unit_code = unit_code
        self.unit_label = unit_label
        self.water_pins = water_pins
        self.air_pins = air_pins
        self._is_running = True

    def _run_phase(self, duration, remain_label, status_text, color,
                   water_open, air_open, log_msg, elapsed, total):
        self.log_signal.emit(f"[{self.unit_label}] {log_msg}")
        self.status_signal.emit(self.unit_code, status_text, color)
        self.apply_valves(water_open=water_open, air_open=air_open)

        for rem in range(duration, 0, -1):
            if not self._is_running:
                break
            mins, secs = divmod(rem, 60)
            pct = int((elapsed / total) * 100)
            self.progress_signal.emit(self.unit_code, pct, f"{remain_label}: {mins:02d}:{secs:02d}")
            time.sleep(1)
            elapsed += 1
        return elapsed

    def run(self):
        if not self._is_running:
            return

        total = WATER_DURATION_SEC + AIR_DURATION_SEC
        elapsed = 0

        elapsed = self._run_phase(
            WATER_DURATION_SEC, "Sisa tahap air",
            "TAHAP 1/2  PEMBILASAN AIR", C["water"],
            water_open=True, air_open=False,
            log_msg="Tahap 1/2 dimulai: katup udara ditutup, katup air dibuka selama 30 menit.",
            elapsed=elapsed, total=total,
        )

        if self._is_running:
            elapsed = self._run_phase(
                AIR_DURATION_SEC, "Sisa tahap udara",
                "TAHAP 2/2  PENGERINGAN UDARA", C["warn"],
                water_open=False, air_open=True,
                log_msg="Tahap 2/2 dimulai: katup air ditutup, katup udara dibuka selama 30 menit.",
                elapsed=elapsed, total=total,
            )

        if self._is_running:
            self.apply_valves(water_open=False, air_open=True)
            self.log_signal.emit(
                f"[{self.unit_label}] Siklus purging selesai. Unit kembali ke operasi normal (udara kontinu)."
            )
            self.status_signal.emit(self.unit_code, "OPERASI NORMAL  UDARA KONTINU", C["ok"])
            self.progress_signal.emit(self.unit_code, 100, "Siaga (udara kontinu)")
            self.finished_signal.emit(self.unit_code, True)
        else:
            self.apply_valves(water_open=False, air_open=False)
            self.log_signal.emit(
                f"[{self.unit_label}] Siklus dihentikan operator. Seluruh katup unit ditutup."
            )
            self.status_signal.emit(self.unit_code, "DIHENTIKAN  KATUP TERTUTUP", C["alarm"])
            self.progress_signal.emit(self.unit_code, 0, "Dihentikan")
            self.finished_signal.emit(self.unit_code, False)

    def apply_valves(self, water_open: bool, air_open: bool):
        set_gpio_group(self.water_pins, water_open)
        set_gpio_group(self.air_pins, air_open)
        self.valve_signal.emit(self.unit_code, water_open, air_open)

    def stop(self):
        self._is_running = False


# ==============================================================================
# ANTARMUKA UTAMA HMI
# ==============================================================================
class TeledyneAutoPurgingHMI(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("HMI Auto-Purging Analyzer Teledyne LGA 4000Z - PT Pupuk Kujang Cikampek")
        self.resize(1280, 800)
        self.setStyleSheet(APP_QSS)

        self.workers = {"P": None, "A": None}
        self.fault_latched = {"P": False, "A": False}
        self.ui = {"P": {}, "A": {}}

        self.init_ui()

        self.set_normal_continuous_air("P", write_log=False)
        self.set_normal_continuous_air("A", write_log=False)
        self.append_log("Sistem diinisialisasi. Operasi normal harian aktif (seluruh katup udara terbuka kontinu).")

        self.scan_timer = QTimer(self)
        self.scan_timer.timeout.connect(self.scan_cycle)
        self.scan_timer.start(1000)

        self.showMaximized()

    # --------------------------------------------------------------------------
    # Utilitas
    # --------------------------------------------------------------------------
    def resolve_logo_path(self):
        """Mencari berkas logo pada direktori aplikasi."""
        base_dir = os.path.dirname(os.path.abspath(__file__))
        candidates = [
            "logo_undip.png", "logo_undip.jpg", "logo_undip.jpeg", "logo_undip",
            os.path.join(base_dir, "logo_undip.png"),
            os.path.join(base_dir, "logo_undip.jpg"),
            os.path.join(base_dir, "logo_undip.jpeg"),
            os.path.join(base_dir, "logo_undip"),
        ]
        for path in candidates:
            if os.path.isfile(path):
                return path
        return None

    def _busy(self, code):
        worker = self.workers[code]
        return bool(worker and worker.isRunning())

    # --------------------------------------------------------------------------
    # Pembangunan layout
    # --------------------------------------------------------------------------
    def init_ui(self):
        central = QWidget()
        central.setObjectName("central")
        root = QVBoxLayout(central)
        root.setContentsMargins(12, 10, 12, 10)
        root.setSpacing(10)

        root.addWidget(self._build_header())

        grid = QGridLayout()
        grid.setSpacing(10)
        grid.addWidget(self.build_analyzer_card("P"), 0, 0)
        grid.addWidget(self.build_analyzer_card("A"), 0, 1)
        root.addLayout(grid, stretch=3)

        root.addWidget(self._build_control_panel())
        root.addWidget(self._build_log_panel(), stretch=2)

        self.setCentralWidget(central)
        self._build_statusbar()

    def _build_header(self):
        frame = QFrame()
        frame.setObjectName("header")
        lay = QHBoxLayout(frame)
        lay.setContentsMargins(14, 8, 14, 8)
        lay.setSpacing(14)

        logo = QLabel()
        logo.setStyleSheet("background: transparent; border: none;")
        logo_path = self.resolve_logo_path()
        if logo_path:
            pixmap = QPixmap(logo_path)
            logo.setPixmap(pixmap.scaledToHeight(48, Qt.SmoothTransformation))
        lay.addWidget(logo)

        title_col = QVBoxLayout()
        title_col.setSpacing(0)
        title_col.addWidget(lbl("SISTEM AUTO-PURGING ANALYZER TELEDYNE LGA 4000Z", 14, True))
        title_col.addWidget(lbl("PT Pupuk Kujang Cikampek  |  Area Prilling Tower", 9, color=C["text_dim"]))
        lay.addLayout(title_col)
        lay.addStretch()

        self.lbl_clock = lbl("--/--/----  --:--:--", 13, True, mono=True, align=Qt.AlignRight)
        lay.addWidget(self.lbl_clock)
        return frame

    def _build_control_panel(self):
        frame = QFrame()
        frame.setObjectName("panel")
        lay = QHBoxLayout(frame)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(8)

        self.btn_purge_p = self._make_button(
            "PURGING PARTIKULER", "Siklus 30 menit air + 30 menit udara", "#2c4a63", "#38607f")
        self.btn_purge_p.clicked.connect(lambda: self.start_purging("P", manual=True))
        lay.addWidget(self.btn_purge_p)

        self.btn_purge_a = self._make_button(
            "PURGING AMONIA", "Siklus 30 menit air + 30 menit udara", "#2c4a63", "#38607f")
        self.btn_purge_a.clicked.connect(lambda: self.start_purging("A", manual=True))
        lay.addWidget(self.btn_purge_a)

        self.btn_resume = self._make_button(
            "KEMBALI KE OPERASI NORMAL", "Udara kontinu pada seluruh katup udara", "#2e4a38", "#3a5d48")
        self.btn_resume.clicked.connect(self.resume_all_normal_air)
        lay.addWidget(self.btn_resume)

        self.btn_estop = self._make_button(
            "STOP DARURAT", "Tutup seluruh 6 solenoid", "#7a2626", "#943030")
        self.btn_estop.clicked.connect(self.emergency_stop_all)
        lay.addWidget(self.btn_estop)

        self.btn_exit = self._make_button("KELUAR", "", "#353c45", "#444c57")
        self.btn_exit.setFixedWidth(120)
        self.btn_exit.clicked.connect(self.close)
        lay.addWidget(self.btn_exit)

        return frame

    def _make_button(self, title, sub, bg, hover):
        text = f"{title}\n{sub}" if sub else title
        btn = QPushButton(text)
        btn.setCursor(Qt.PointingHandCursor)
        font = QFont(UI_FONT, 10)
        font.setBold(True)
        btn.setFont(font)
        btn.setMinimumHeight(56)
        btn.setStyleSheet(f"""
            QPushButton {{
                background: {bg};
                color: #f2f4f7;
                border: 1px solid {hover};
                padding: 8px 10px;
            }}
            QPushButton:hover {{ background: {hover}; }}
            QPushButton:pressed {{ background: {C['border']}; }}
        """)
        return btn

    def _build_log_panel(self):
        frame = QFrame()
        frame.setObjectName("panel")
        lay = QVBoxLayout(frame)
        lay.setContentsMargins(12, 8, 12, 10)
        lay.setSpacing(6)
        lay.addWidget(lbl("LOG KEJADIAN", 9, True, color=C["text_dim"]))

        self.txt_log = QTextEdit()
        self.txt_log.setObjectName("log")
        self.txt_log.setReadOnly(True)
        lay.addWidget(self.txt_log)
        return frame

    def _build_statusbar(self):
        sb = self.statusBar()
        sb.setSizeGripEnabled(False)

        io_ok = IS_PI and HAS_ADC
        text = "Terhubung (GPIO & ADS1115)" if io_ok else "Tidak terdeteksi"
        color = C["ok"] if io_ok else C["alarm"]

        sb.addWidget(lbl("Teknologi Rekayasa Otomasi, Universitas Diponegoro", 8, color=C["text_dim"]))
        self.lbl_hw = lbl(f"Status I/O: {text}", 9, True, color=color)
        sb.addPermanentWidget(self.lbl_hw)

    def build_analyzer_card(self, code):
        meta = ANALYZERS[code]

        card = QFrame()
        card.setObjectName("panel")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(10)

        lay.addWidget(lbl(meta["title"], 11, True))
        lay.addWidget(lbl(meta["subtitle"], 8, color=C["text_dim"]))
        lay.addWidget(hline())

        # Panel pembacaan transmitter
        inner = QFrame()
        inner.setObjectName("inner")
        il = QHBoxLayout(inner)
        il.setContentsMargins(14, 10, 14, 10)

        left = QVBoxLayout()
        left.setSpacing(2)
        left.addWidget(lbl("NILAI TERUKUR", 8, True, color=C["text_dim"]))
        eng = lbl(f"--- {meta['unit']}", 24, True, C["ok"], mono=True)
        left.addWidget(eng)
        il.addLayout(left)
        il.addStretch()

        right = QVBoxLayout()
        right.setSpacing(2)
        right.addWidget(lbl("ARUS LOOP", 8, True, color=C["text_dim"], align=Qt.AlignRight))
        ma = lbl("--.-- mA", 16, True, C["water"], mono=True, align=Qt.AlignRight)
        right.addWidget(ma)
        sig = lbl("MENUNGGU DATA", 8, True, align=Qt.AlignRight)
        badge(sig, "MENUNGGU DATA", C["text_dim"], C["inner"])
        right.addWidget(sig)
        il.addLayout(right)

        lay.addWidget(inner)

        # Indikator katup
        vg = QGridLayout()
        vg.setSpacing(8)
        valves = []
        for i, (_key, kind, title, tag) in enumerate(VALVE_DEFS[code]):
            v = QLabel()
            v.setAlignment(Qt.AlignCenter)
            v.setFont(QFont(UI_FONT, 9))
            v.setMinimumHeight(64)
            v.setText(f"{title}\n{tag}\nTUTUP")
            v.setStyleSheet(valve_style(kind, False))
            valves.append((v, kind, title, tag))
            vg.addWidget(v, 0, i)
        lay.addLayout(vg)

        # Status operasi
        srow = QHBoxLayout()
        status = lbl("OPERASI NORMAL  UDARA KONTINU", 9, True, C["ok"])
        timer = lbl("Siaga (udara kontinu)", 9, color=C["text_dim"], mono=True, align=Qt.AlignRight)
        srow.addWidget(status)
        srow.addStretch()
        srow.addWidget(timer)
        lay.addLayout(srow)

        pbar = QProgressBar()
        pbar.setValue(0)
        pbar.setFixedHeight(14)
        lay.addWidget(pbar)

        self.ui[code] = {
            "eng": eng, "ma": ma, "sig": sig, "valves": valves,
            "status": status, "timer": timer, "pbar": pbar, "unit": meta["unit"],
        }
        return card

    # --------------------------------------------------------------------------
    # Akuisisi data ADC & evaluasi ambang batas
    # --------------------------------------------------------------------------
    def read_analog_current_ma(self, code):
        """Membaca tegangan ADS1115 dan mengonversinya menjadi arus loop (mA)."""
        if not HAS_ADC:
            return None
        try:
            channel = chan_p if code == "P" else chan_a
            voltage = channel.voltage
            current_ma = (voltage / 3.3) * 20.0
            return max(0.0, min(current_ma, 25.0))
        except Exception:
            return None

    def scan_cycle(self):
        self.lbl_clock.setText(datetime.now().strftime("%d/%m/%Y  %H:%M:%S WIB"))
        for code in ("P", "A"):
            ma = self.read_analog_current_ma(code)
            self.refresh_transmitter_ui(code, ma)
            self.check_fault(code, ma)

    def check_fault(self, code, ma):
        if ma is None:
            return

        faulted = ma < FAULT_LOW_MA or ma > FAULT_HIGH_MA
        if not faulted:
            self.fault_latched[code] = False
            return

        # Latch: siklus tidak berulang tanpa jeda saat fault permanen
        if self.fault_latched[code] or self._busy(code):
            return

        self.fault_latched[code] = True
        name = ANALYZERS[code]["name"]
        cond = f"< {FAULT_LOW_MA:.1f} mA" if ma < FAULT_LOW_MA else f"> {FAULT_HIGH_MA:.1f} mA"
        self.append_log(
            f"[TRIGGER OTOMATIS {name}] Arus sensor terbaca {ma:.2f} mA ({cond}). Siklus purging dimulai."
        )
        self.start_purging(code, manual=False)

    def refresh_transmitter_ui(self, code, ma_val):
        u = self.ui[code]
        meta = ANALYZERS[code]
        unit = meta["unit"]

        if ma_val is None:
            u["ma"].setText("--.-- mA")
            u["ma"].setStyleSheet(f"color: {C['text_dim']}; background: transparent; border: none;")
            u["eng"].setText("TIDAK ADA SINYAL")
            u["eng"].setStyleSheet(f"color: {C['alarm']}; background: transparent; border: none;")
            badge(u["sig"], "ADC TIDAK TERBACA", C["alarm"], "#3a1c1c")
            return

        u["ma"].setText(f"{ma_val:.2f} mA")

        if ma_val < FAULT_LOW_MA:
            u["eng"].setText("FAULT")
            u["eng"].setStyleSheet(f"color: {C['alarm']}; background: transparent; border: none;")
            u["ma"].setStyleSheet(f"color: {C['alarm']}; background: transparent; border: none;")
            badge(u["sig"], f"SINYAL RENDAH (< {FAULT_LOW_MA:.1f} mA)", C["alarm"], "#3a1c1c")

        elif ma_val > FAULT_HIGH_MA:
            u["eng"].setText("FAULT")
            u["eng"].setStyleSheet(f"color: {C['alarm']}; background: transparent; border: none;")
            u["ma"].setStyleSheet(f"color: {C['alarm']}; background: transparent; border: none;")
            badge(u["sig"], f"SINYAL TINGGI (> {FAULT_HIGH_MA:.1f} mA)", C["alarm"], "#3a1c1c")

        else:
            ratio = max(0.0, min(1.0, (ma_val - 4.0) / 16.0))
            eng_val = meta["eng_min"] + ratio * (meta["eng_max"] - meta["eng_min"])
            u["eng"].setText(f"{eng_val:.1f} {unit}")
            u["eng"].setStyleSheet(f"color: {C['ok']}; background: transparent; border: none;")
            u["ma"].setStyleSheet(f"color: {C['water']}; background: transparent; border: none;")
            badge(u["sig"], "SINYAL NORMAL (3-20 mA)", C["ok"], "#15301f")

    # --------------------------------------------------------------------------
    # Pengendalian aktuator & siklus purging
    # --------------------------------------------------------------------------
    def set_normal_continuous_air(self, code, write_log=True):
        """Unit ke kondisi harian: katup air tertutup, katup udara terbuka kontinu."""
        g = GROUPS[code]
        set_gpio_group(g["water"], False)
        set_gpio_group(g["air"], True)
        self.update_valve_indicators(code, water_open=False, air_open=True)

        u = self.ui[code]
        u["status"].setText("OPERASI NORMAL  UDARA KONTINU")
        u["status"].setStyleSheet(f"color: {C['ok']}; background: transparent; border: none;")
        u["timer"].setText("Siaga (udara kontinu)")
        u["pbar"].setValue(0)

        if write_log:
            if code == "P":
                self.append_log("[PARTIKULER] Operasi normal harian diaktifkan (katup udara terbuka kontinu).")
            else:
                self.append_log("[AMONIA] Operasi normal harian diaktifkan (2 katup udara terbuka kontinu).")

    def start_purging(self, code, manual=True):
        name = ANALYZERS[code]["name"]
        if self._busy(code):
            self.append_log(f"[INFO] Siklus purging unit {name} masih berlangsung.")
            return
        if manual:
            self.append_log(f"[OPERATOR] Perintah purging unit {name} dijalankan.")

        g = GROUPS[code]
        worker = PurgingWorker(code, name, g["water"], g["air"])
        self.workers[code] = worker
        self.connect_worker(worker)
        worker.start()

    def connect_worker(self, worker):
        worker.status_signal.connect(self.on_worker_status)
        worker.log_signal.connect(self.append_log)
        worker.valve_signal.connect(self.update_valve_indicators)
        worker.progress_signal.connect(self.on_worker_progress)

    def on_worker_status(self, code, text, color):
        u = self.ui[code]
        u["status"].setText(text)
        u["status"].setStyleSheet(f"color: {color}; background: transparent; border: none;")

    def on_worker_progress(self, code, pct, time_str):
        self.ui[code]["pbar"].setValue(pct)
        self.ui[code]["timer"].setText(time_str)

    def update_valve_indicators(self, code, water_open, air_open):
        for widget, kind, title, tag in self.ui[code]["valves"]:
            is_open = water_open if kind == "water" else air_open
            state = "TERBUKA" if is_open else "TUTUP"
            widget.setText(f"{title}\n{tag}\n{state}")
            widget.setStyleSheet(valve_style(kind, is_open))

    def _stop_worker(self, code):
        if self._busy(code):
            self.workers[code].stop()
            self.workers[code].wait()

    def resume_all_normal_air(self):
        self._stop_worker("P")
        self._stop_worker("A")
        self.fault_latched["P"] = False
        self.fault_latched["A"] = False
        self.set_normal_continuous_air("P", write_log=True)
        self.set_normal_continuous_air("A", write_log=True)

    def emergency_stop_all(self):
        self._stop_worker("P")
        self._stop_worker("A")

        set_gpio_group(ALL_PINS, False)
        self.update_valve_indicators("P", water_open=False, air_open=False)
        self.update_valve_indicators("A", water_open=False, air_open=False)

        for code in ("P", "A"):
            u = self.ui[code]
            u["status"].setText("STOP DARURAT  SELURUH KATUP TERTUTUP")
            u["status"].setStyleSheet(f"color: {C['alarm']}; background: transparent; border: none;")
            u["timer"].setText("Dihentikan (stop darurat)")
            u["pbar"].setValue(0)

        self.append_log("[STOP DARURAT] Seluruh 6 katup solenoid ditutup paksa oleh operator.")

    def append_log(self, msg):
        ts = datetime.now().strftime("%H:%M:%S")
        self.txt_log.append(f"[{ts}] {msg}")

    def closeEvent(self, event):
        if any(self._busy(c) for c in ("P", "A")):
            reply = QMessageBox.question(
                self, "Konfirmasi",
                "Siklus purging masih berjalan. Hentikan siklus dan tutup aplikasi?",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No
            )
            if reply != QMessageBox.Yes:
                event.ignore()
                return

        self._stop_worker("P")
        self._stop_worker("A")
        if IS_PI:
            set_gpio_group(ALL_PINS, False)
            GPIO.cleanup()
        event.accept()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    window = TeledyneAutoPurgingHMI()
    window.show()
    sys.exit(app.exec_())
