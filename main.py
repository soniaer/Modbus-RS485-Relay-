"""
Relay Master Control GUI — PyQt5  (v1 — updated)
Changes vs original:
  - Custom relay-symbol window icon (drawn via QPainter)
  - Dark title bar on Windows 11 (DWM DWMWA_CAPTION_COLOR)
  - Info button in header -> full usage dialog
  - "Modbus RTU · Master Controller" shifted further right
  - Grey text ("GLOBAL CONTROL", status bar "Disconnected") made visible
  - more updates www.digitalmonk.biz
"""

import sys
import time
import ctypes
import serial
import serial.tools.list_ports
from PyQt5.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QGridLayout, QPushButton, QLabel, QComboBox, QSpinBox,
    QGroupBox, QFrame, QTextEdit, QSplitter, QStatusBar,
    QSizePolicy, QScrollArea, QDialog,
)
from PyQt5.QtCore import Qt, QThread, pyqtSignal
from PyQt5.QtGui import (
    QFont, QColor, QPalette, QTextCursor,
    QIcon, QPixmap, QPainter, QPen, QBrush,
)


# ─── Custom relay icon ────────────────────────────────────────────────────────

def make_relay_icon(size: int = 32) -> QIcon:
    """Draw a relay coil + contact symbol as a QIcon."""
    pix = QPixmap(size, size)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    s = size

    # Dark background circle
    p.setPen(Qt.NoPen)
    p.setBrush(QBrush(QColor("#0d1520")))
    p.drawEllipse(1, 1, s - 2, s - 2)

    lw = max(1, s // 16)

    # Coil box (lower portion)
    coil_pen = QPen(QColor("#00e676"), lw)
    coil_pen.setJoinStyle(Qt.RoundJoin)
    p.setPen(coil_pen)
    p.setBrush(Qt.NoBrush)
    cw, ch = int(s * 0.46), int(s * 0.22)
    cx, cy = s // 2, int(s * 0.65)
    p.drawRect(cx - cw // 2, cy - ch // 2, cw, ch)
    # Coil internal dividers
    thin = QPen(QColor("#00e676"), max(1, s // 22))
    p.setPen(thin)
    for k in range(1, 4):
        x = cx - cw // 2 + k * (cw // 4)
        p.drawLine(x, cy - ch // 2, x, cy + ch // 2)

    # Contact / switch (upper portion)
    con_pen = QPen(QColor("#4fc3f7"), lw)
    con_pen.setCapStyle(Qt.RoundCap)
    p.setPen(con_pen)
    lx, rx = int(s * 0.22), int(s * 0.78)
    ty = int(s * 0.22)
    my = int(s * 0.42)
    p.drawLine(lx, ty, rx, ty)        # top bar
    p.drawLine(lx, ty, lx, my)        # left leg down
    p.drawLine(rx, ty, rx, int(my * 0.86))  # right leg

    # Switch arm (open = angled)
    sw_pen = QPen(QColor("#00e676"), lw)
    sw_pen.setCapStyle(Qt.RoundCap)
    p.setPen(sw_pen)
    p.drawLine(lx, my, int(lx + s * 0.30), int(my - s * 0.16))

    p.end()
    return QIcon(pix)


# ─── CRC helpers ─────────────────────────────────────────────────────────────

def crc16(data: bytes) -> int:
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            if crc & 0x0001:
                crc = (crc >> 1) ^ 0xA001
            else:
                crc >>= 1
    return crc

def append_crc(data: bytes) -> bytes:
    c = crc16(data)
    return data + bytes([c & 0xFF, (c >> 8) & 0xFF])

def check_crc(data: bytes) -> bool:
    if len(data) < 3:
        return False
    calc = crc16(data[:-2])
    return data[-2] == (calc & 0xFF) and data[-1] == ((calc >> 8) & 0xFF)

def build_coil_command(device_addr: int, coil_addr: int, state: bool) -> bytes:
    value = 0xFF00 if state else 0x0000
    payload = bytes([
        device_addr, 0x05,
        (coil_addr >> 8) & 0xFF, coil_addr & 0xFF,
        (value >> 8) & 0xFF, value & 0xFF,
    ])
    return append_crc(payload)


# ─── Serial Worker Thread ─────────────────────────────────────────────────────

class SerialWorker(QThread):
    response_received = pyqtSignal(bytes, bytes, bool)
    error_occurred    = pyqtSignal(str)

    def __init__(self, port, baudrate, timeout=1.0):
        super().__init__()
        self.port     = port
        self.baudrate = baudrate
        self.timeout  = timeout
        self._ser     = None
        self._queue   = []
        self._running = False

    def open(self):
        try:
            self._ser = serial.Serial(self.port, self.baudrate, timeout=self.timeout)
            self._running = True
            return True
        except serial.SerialException as e:
            self.error_occurred.emit(str(e))
            return False

    def close(self):
        self._running = False
        if self._ser and self._ser.is_open:
            self._ser.close()

    def send(self, raw: bytes):
        self._queue.append(raw)

    def run(self):
        while self._running:
            if self._queue and self._ser and self._ser.is_open:
                raw = self._queue.pop(0)
                try:
                    self._ser.reset_input_buffer()
                    self._ser.write(raw)
                    time.sleep(0.15)
                    rx = self._ser.read(self._ser.in_waiting or 16)
                    ok = check_crc(rx) if rx else False
                    self.response_received.emit(raw, rx, ok)
                except serial.SerialException as e:
                    self.error_occurred.emit(str(e))
            else:
                time.sleep(0.01)


# ─── Relay Toggle Button ──────────────────────────────────────────────────────

class RelayButton(QFrame):
    toggled = pyqtSignal(int, bool)

    def __init__(self, relay_num: int, parent=None):
        super().__init__(parent)
        self.relay_num = relay_num
        self.state     = False
        self._setup_ui()

    def _setup_ui(self):
        self.setFixedSize(130, 130)
        self.setCursor(Qt.PointingHandCursor)
        layout = QVBoxLayout(self)
        layout.setAlignment(Qt.AlignCenter)
        layout.setSpacing(4)
        layout.setContentsMargins(6, 6, 6, 6)

        num_lbl = QLabel(f"RELAY {self.relay_num}")
        num_lbl.setAlignment(Qt.AlignCenter)
        num_lbl.setFont(QFont("Courier New", 9, QFont.Bold))
        num_lbl.setStyleSheet("color: #ffffff; letter-spacing: 1px;")

        self.state_lbl = QLabel("OFF")
        self.state_lbl.setAlignment(Qt.AlignCenter)
        self.state_lbl.setFont(QFont("Courier New", 22, QFont.Bold))

        hint_lbl = QLabel("CLICK TO\nTOGGLE")
        hint_lbl.setAlignment(Qt.AlignCenter)
        hint_lbl.setFont(QFont("Courier New", 6))
        hint_lbl.setStyleSheet("color: #dddddd; letter-spacing: 0px;")
        hint_lbl.setWordWrap(True)

        layout.addWidget(num_lbl)
        layout.addWidget(self.state_lbl)
        layout.addWidget(hint_lbl)
        self._apply_style()

    def _apply_style(self):
        if self.state:
            bg, border, text = "#0a2a1a", "#00e676", "#00e676"
            self.state_lbl.setText("ON")
        else:
            bg, border, text = "#2a0a0a", "#ef5350", "#ef5350"
            self.state_lbl.setText("OFF")
        self.setStyleSheet(f"""
            QFrame {{
                background: {bg};
                border: 2px solid {border};
                border-radius: 12px;
            }}
        """)
        self.state_lbl.setStyleSheet(
            f"color: {text}; background: transparent; border: none;")

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.state = not self.state
            self._apply_style()
            self.toggled.emit(self.relay_num, self.state)

    def set_state(self, state: bool, silent=False):
        self.state = state
        self._apply_style()
        if not silent:
            self.toggled.emit(self.relay_num, self.state)

    def force_state(self, state: bool):
        self.state = state
        self._apply_style()


# ─── Log Console ──────────────────────────────────────────────────────────────

class LogConsole(QTextEdit):
    def __init__(self):
        super().__init__()
        self.setReadOnly(True)
        self.setFont(QFont("Courier New", 9))
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOn)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.setStyleSheet("""
            QTextEdit {
                background: #060d14;
                color: #44cc88;
                border: 1px solid #1a3a5a;
                border-radius: 8px;
                padding: 8px;
            }
        """)
        self.setMinimumHeight(160)

    def log(self, msg: str, color="#44cc88"):
        self.append(f'<span style="color:{color};">{msg}</span>')
        self.moveCursor(QTextCursor.End)

    def log_tx(self, tx: bytes):
        self.log(f"  TX &#9658;  {tx.hex(' ').upper()}", "#4fc3f7")

    def log_rx(self, rx: bytes, ok: bool):
        tag = "&#10003; CRC OK" if ok else "&#10007; CRC BAD"
        col = "#66bb6a" if ok else "#ef5350"
        self.log(f"  RX &#9668;  {rx.hex(' ').upper()}  [{tag}]", col)

    def log_info(self, msg: str):
        self.log(f"  i  {msg}", "#aabbcc")

    def log_err(self, msg: str):
        self.log(f"  !  {msg}", "#ef5350")


# ─── Info Dialog ──────────────────────────────────────────────────────────────

_INFO_SECTIONS = [
    ("WHAT IS THIS?",
     "Relay Master Control is a desktop GUI for controlling Modbus RTU relay modules "
     "over a serial (RS-485 / COM) port. It sends standard Modbus FC05 (Write Single Coil) "
     "commands to toggle individual relays ON or OFF, and supports batch ALL ON / ALL OFF "
     "global commands. Up to 8 relays per device address are supported."),

    ("HARDWARE REQUIREMENTS",
     "• A USB-to-RS485 adapter (or native COM port) connected to your PC.\n"
     "• A Modbus RTU relay board (1–8 channel relay module).\n"
     "• Correct wiring: A(+) and B(−) of the adapter to the relay board.\n"
     "• Power supply for the relay board (typically 5 V or 12 V DC)."),

    ("CONNECTION SETTINGS",
     "PORT   — Select the COM port your RS-485 adapter appears on.\n"
     "         Click  ⟳  to refresh the list after plugging in.\n"
     "BAUD   — Baud rate of your relay module (default 9600).\n"
     "ADDR   — Modbus device address of the relay board (1–247, default 1).\n"
     "QTY    — Number of relays on your board (1–8).\n"
     "         Changing this rebuilds the relay button panel instantly."),

    ("HOW TO USE",
     "1. Connect your RS-485 adapter and power up the relay board.\n"
     "2. Select the correct PORT and BAUD rate.\n"
     "3. Set ADDR to your relay module's Modbus address.\n"
     "4. Set QTY to match the relay count on your board.\n"
     "5. Click CONNECT — the button turns red and shows DISCONNECT when live.\n"
     "6. Click any RELAY button to toggle it ON (green) or OFF (red).\n"
     "7. Use ALL ON / ALL OFF for instant global control of every relay.\n"
     "8. Watch the TRANSACTION LOG for TX/RX frames and CRC status.\n"
     "9. Click DISCONNECT or close the window to release the COM port."),

    ("MODBUS PROTOCOL DETAIL",
     "Function Code : FC05 — Write Single Coil\n"
     "Frame format  : [ADDR][05][COIL_HI][COIL_LO][VAL_HI][VAL_LO][CRC_LO][CRC_HI]\n"
     "ON  value     : 0xFF00\n"
     "OFF value     : 0x0000\n"
     "Coil addresses: start at 0  (Relay 1 = coil 0, Relay 2 = coil 1, …)\n"
     "CRC           : Modbus CRC-16, polynomial 0xA001, init value 0xFFFF."),

    ("TRANSACTION LOG LEGEND",
     "TX ► (blue)   — bytes sent to the relay board.\n"
     "RX ◄ (green)  — bytes received back; shows CRC OK or CRC BAD.\n"
     "i   (light)   — informational messages (connect, disconnect, relay state).\n"
     "!   (red)     — serial port errors.\n"
     "Click CLEAR to wipe the log at any time."),
]


class InfoDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("About — Relay Master Control")
        self.setMinimumSize(560, 500)
        self.setModal(True)
        self._build()

    def _build(self):
        self.setStyleSheet("""
            QDialog, QWidget { background: #080f18; color: #aabbcc; font-family: 'Courier New'; }
            QLabel { background: transparent; }
            QScrollArea { background: transparent; border: none; }
            QWidget#body { background: transparent; }
            QPushButton {
                background: #0a2010; color: #00e676;
                border: 2px solid #00e676; border-radius: 8px;
                font-family: 'Courier New'; font-size: 9pt; font-weight: bold;
                letter-spacing: 1px; padding: 6px 24px;
            }
            QPushButton:hover { background: #0f3020; }
            QPushButton:pressed { background: #1a4030; }
            QScrollBar:vertical {
                background: #060d14; width: 14px;
                border: 1px solid #1a3a5a; border-radius: 4px;
                margin: 18px 0 18px 0;
            }
            QScrollBar::handle:vertical {
                background: #1e4060; border-radius: 3px; min-height: 20px;
            }
            QScrollBar::handle:vertical:hover { background: #2a6090; }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
                background: #0d1a28; border: 1px solid #1a3a5a;
                border-radius: 3px; height: 16px;
            }
            QScrollBar::up-arrow:vertical {
                border-left: 4px solid transparent; border-right: 4px solid transparent;
                border-bottom: 6px solid #4fc3f7;
            }
            QScrollBar::down-arrow:vertical {
                border-left: 4px solid transparent; border-right: 4px solid transparent;
                border-top: 6px solid #4fc3f7;
            }
            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: none; }
        """)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 20, 20, 16)
        root.setSpacing(12)

        title = QLabel("⚡  RELAY MASTER CONTROL")
        title.setFont(QFont("Courier New", 15, QFont.Bold))
        title.setStyleSheet("color: #00e676; letter-spacing: 3px;")
        title.setAlignment(Qt.AlignCenter)
        root.addWidget(title)

        sep = QFrame()
        sep.setFrameShape(QFrame.HLine)
        sep.setStyleSheet("color: #1a3a5a;")
        root.addWidget(sep)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)

        body = QWidget()
        body.setObjectName("body")
        vbox = QVBoxLayout(body)
        vbox.setContentsMargins(4, 4, 14, 8)
        vbox.setSpacing(10)

        for heading, text in _INFO_SECTIONS:
            h = QLabel(heading)
            h.setFont(QFont("Courier New", 9, QFont.Bold))
            h.setStyleSheet("color: #4fc3f7; letter-spacing: 2px; margin-top: 6px;")
            b = QLabel(text)
            b.setFont(QFont("Courier New", 9))
            b.setStyleSheet("color: #c8d8e8;")
            b.setWordWrap(True)
            b.setTextInteractionFlags(Qt.TextSelectableByMouse)
            vbox.addWidget(h)
            vbox.addWidget(b)

        vbox.addStretch()
        scroll.setWidget(body)
        root.addWidget(scroll, 1)

        sep2 = QFrame()
        sep2.setFrameShape(QFrame.HLine)
        sep2.setStyleSheet("color: #1a3a5a;")
        root.addWidget(sep2)

        close_btn = QPushButton("CLOSE")
        close_btn.setFixedHeight(36)
        close_btn.clicked.connect(self.accept)
        root.addWidget(close_btn, 0, Qt.AlignCenter)


# ─── Labeled SpinBox helper ───────────────────────────────────────────────────

def make_labeled_spin(label_text: str, spin: QSpinBox) -> QWidget:
    w = QWidget()
    v = QVBoxLayout(w)
    v.setContentsMargins(0, 0, 0, 0)
    v.setSpacing(2)
    lbl = QLabel(label_text)
    lbl.setFont(QFont("Courier New", 7, QFont.Bold))
    lbl.setStyleSheet("color: #4488aa; letter-spacing: 1px;")
    lbl.setAlignment(Qt.AlignCenter)
    spin.setPrefix("")
    spin.setFixedWidth(70)
    v.addWidget(lbl)
    v.addWidget(spin)
    return w


# ─── Button styles ────────────────────────────────────────────────────────────

STYLE_CONNECT = """
    QPushButton {
        background: #0a2010; color: #00e676;
        border: 2px solid #00e676; border-radius: 8px;
        font-family: 'Courier New'; font-size: 9pt;
        font-weight: bold; letter-spacing: 1px; padding: 0px 8px;
    }
    QPushButton:hover { background: #0f3020; border-color: #66ffaa; color: #ffffff; }
    QPushButton:pressed { background: #1a4030; }
"""

STYLE_DISCONNECT = """
    QPushButton {
        background: #2a0808; color: #ef5350;
        border: 2px solid #ef5350; border-radius: 8px;
        font-family: 'Courier New'; font-size: 9pt;
        font-weight: bold; letter-spacing: 1px; padding: 0px 8px;
    }
    QPushButton:hover { background: #3a0a0a; border-color: #ff7070; color: #ffffff; }
    QPushButton:pressed { background: #4a1010; }
"""


# ─── Main Window ─────────────────────────────────────────────────────────────

class RelayMasterGUI(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Relay Master Control")
        self.setMinimumSize(900, 680)
        self.worker        = None
        self.relay_buttons = []

        self.setWindowIcon(make_relay_icon(32))
        self._setup_ui()
        self._apply_global_style()
        self._refresh_ports()
        self._apply_dark_titlebar()

    # ── Windows 11 dark title bar ─────────────────────────────────────────────
    def _apply_dark_titlebar(self):
        try:
            hwnd = int(self.winId())
            DWMWA_CAPTION_COLOR = 35          # Windows 11 22000+
            color = ctypes.c_int(0x00180F08)  # BGR of #080f18
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                hwnd, DWMWA_CAPTION_COLOR,
                ctypes.byref(color), ctypes.sizeof(color))
        except Exception:
            pass

    def showEvent(self, event):
        super().showEvent(event)
        self._apply_dark_titlebar()

    # ── UI assembly ───────────────────────────────────────────────────────────
    def _setup_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setSpacing(12)
        root.setContentsMargins(16, 16, 16, 12)

        root.addWidget(self._make_header())
        root.addWidget(self._make_connection_bar())

        splitter = QSplitter(Qt.Vertical)
        splitter.addWidget(self._make_relay_panel())
        splitter.addWidget(self._make_log_panel())
        splitter.setStretchFactor(0, 2)
        splitter.setStretchFactor(1, 1)
        root.addWidget(splitter)

        sb = self.statusBar()
        sb.showMessage("Disconnected")
        sb.setStyleSheet(
            "color: #7fa8c0; font-family: 'Courier New'; font-size: 9pt;"
            "background: #060d14; border-top: 1px solid #1a3a5a;")

    def _make_header(self):
        frame = QFrame()
        layout = QHBoxLayout(frame)
        layout.setContentsMargins(0, 0, 0, 0)

        title = QLabel("RELAY MASTER")
        title.setFont(QFont("Courier New", 22, QFont.Bold))
        title.setStyleSheet("color: #00e676; letter-spacing: 4px;")
        layout.addWidget(title)
        layout.addStretch()

        # Right block: subtitle + info button
        right = QFrame()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 0, 0)
        rv.setSpacing(4)

        sub = QLabel("Modbus RTU  ·  Master Controller")
        sub.setFont(QFont("Courier New", 9))
        sub.setStyleSheet("color: #4488aa; letter-spacing: 2px;")
        sub.setAlignment(Qt.AlignRight | Qt.AlignVCenter)

        info_btn = QPushButton("ⓘ  INFO")
        info_btn.setFont(QFont("Courier New", 8, QFont.Bold))
        info_btn.setFixedHeight(26)
        info_btn.setCursor(Qt.PointingHandCursor)
        info_btn.setStyleSheet("""
            QPushButton {
                background: #0d1a28; color: #4fc3f7;
                border: 1px solid #2a5a7a; border-radius: 6px;
                padding: 0px 12px; letter-spacing: 1px;
                font-family: 'Courier New'; font-size: 8pt; font-weight: bold;
            }
            QPushButton:hover { background: #102030; border-color: #4fc3f7; color: #ffffff; }
            QPushButton:pressed { background: #1a3a50; }
        """)
        info_btn.clicked.connect(self._show_info)

        rv.addWidget(sub,      0, Qt.AlignRight)
        rv.addWidget(info_btn, 0, Qt.AlignRight)
        layout.addWidget(right, 0, Qt.AlignRight | Qt.AlignVCenter)
        return frame

    def _show_info(self):
        InfoDialog(self).exec_()

    def _make_connection_bar(self):
        box = QGroupBox("CONNECTION")
        box.setFont(QFont("Courier New", 8, QFont.Bold))
        layout = QHBoxLayout(box)
        layout.setSpacing(12)
        layout.setContentsMargins(12, 14, 12, 10)

        # PORT
        port_block = QWidget()
        pv = QVBoxLayout(port_block)
        pv.setContentsMargins(0, 0, 0, 0)
        pv.setSpacing(2)
        port_lbl = QLabel("PORT")
        port_lbl.setFont(QFont("Courier New", 7, QFont.Bold))
        port_lbl.setStyleSheet("color: #4488aa; letter-spacing: 1px;")
        port_lbl.setAlignment(Qt.AlignCenter)
        self.port_combo = QComboBox()
        self.port_combo.setFixedWidth(110)
        self.port_combo.setFont(QFont("Courier New", 9))
        pv.addWidget(port_lbl)
        pv.addWidget(self.port_combo)

        # REFRESH
        refresh_btn = QPushButton("⟳")
        refresh_btn.setFixedSize(28, 28)
        refresh_btn.setToolTip("Refresh COM ports")
        refresh_btn.setFont(QFont("Courier New", 12))
        refresh_btn.clicked.connect(self._refresh_ports)
        refresh_btn.setStyleSheet("""
            QPushButton {
                background: #0d1a28; color: #4488aa;
                border: 1px solid #1a3a5a; border-radius: 6px; padding: 0px;
            }
            QPushButton:hover { color: #00e676; border-color: #00e676; background: #0a2010; }
            QPushButton:pressed { background: #152030; }
        """)

        # BAUD
        baud_block = QWidget()
        bv = QVBoxLayout(baud_block)
        bv.setContentsMargins(0, 0, 0, 0)
        bv.setSpacing(2)
        baud_lbl = QLabel("BAUD")
        baud_lbl.setFont(QFont("Courier New", 7, QFont.Bold))
        baud_lbl.setStyleSheet("color: #4488aa; letter-spacing: 1px;")
        baud_lbl.setAlignment(Qt.AlignCenter)
        self.baud_combo = QComboBox()
        self.baud_combo.addItems(["9600", "19200", "38400", "57600", "115200"])
        self.baud_combo.setCurrentText("9600")
        self.baud_combo.setFixedWidth(90)
        self.baud_combo.setFont(QFont("Courier New", 9))
        bv.addWidget(baud_lbl)
        bv.addWidget(self.baud_combo)

        # ADDR / QTY spinboxes
        self.addr_spin = QSpinBox()
        self.addr_spin.setRange(1, 247)
        self.addr_spin.setValue(1)
        self.addr_spin.setFont(QFont("Courier New", 9))
        addr_block = make_labeled_spin("ADDR", self.addr_spin)

        self.relay_count_spin = QSpinBox()
        self.relay_count_spin.setRange(1, 8)
        self.relay_count_spin.setValue(4)
        self.relay_count_spin.setFont(QFont("Courier New", 9))
        self.relay_count_spin.valueChanged.connect(self._rebuild_relay_grid)
        qty_block = make_labeled_spin("QTY", self.relay_count_spin)

        div = QFrame()
        div.setFrameShape(QFrame.VLine)
        div.setStyleSheet("color: #1a3a5a;")
        div.setFixedWidth(1)

        self.connect_btn = QPushButton("CONNECT")
        self.connect_btn.setMinimumWidth(150)
        self.connect_btn.setFixedHeight(44)
        self.connect_btn.setFont(QFont("Courier New", 10, QFont.Bold))
        self.connect_btn.setCheckable(True)
        self.connect_btn.setCursor(Qt.PointingHandCursor)
        self.connect_btn.clicked.connect(self._toggle_connection)
        self.connect_btn.setStyleSheet(STYLE_CONNECT)

        layout.addWidget(port_block)
        layout.addWidget(refresh_btn, 0, Qt.AlignBottom)
        layout.addWidget(baud_block)
        layout.addWidget(addr_block)
        layout.addWidget(qty_block)
        layout.addWidget(div)
        layout.addStretch()
        layout.addWidget(self.connect_btn, 0, Qt.AlignVCenter)
        return box

    def _make_relay_panel(self):
        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        ctrl_frame = QFrame()
        ctrl_layout = QHBoxLayout(ctrl_frame)
        ctrl_layout.setContentsMargins(0, 0, 0, 0)
        ctrl_layout.setSpacing(10)

        # Brighter label so it's visible in dark mode
        lbl = QLabel("GLOBAL CONTROL")
        lbl.setFont(QFont("Courier New", 9, QFont.Bold))
        lbl.setStyleSheet("color: #7fa8c0; letter-spacing: 2px;")

        self.all_on_btn  = self._make_global_btn("ALL ON",  "#00e676", self._all_on)
        self.all_off_btn = self._make_global_btn("ALL OFF", "#ef5350", self._all_off)

        ctrl_layout.addWidget(lbl)
        ctrl_layout.addStretch()
        ctrl_layout.addWidget(self.all_on_btn)
        ctrl_layout.addWidget(self.all_off_btn)

        self.relay_grid_widget = QWidget()
        self.relay_grid = QGridLayout(self.relay_grid_widget)
        self.relay_grid.setSpacing(10)

        scroll = QScrollArea()
        scroll.setWidget(self.relay_grid_widget)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setStyleSheet("background: transparent;")

        layout.addWidget(ctrl_frame)
        layout.addWidget(scroll, 1)

        self._rebuild_relay_grid(self.relay_count_spin.value())
        return container

    def _make_global_btn(self, text, color, slot):
        btn = QPushButton(text)
        btn.setFont(QFont("Courier New", 10, QFont.Bold))
        btn.setFixedSize(120, 38)
        btn.setCursor(Qt.PointingHandCursor)
        btn.setStyleSheet(f"""
            QPushButton {{
                background: #0a0f18; color: {color};
                border: 2px solid {color}; border-radius: 8px; letter-spacing: 2px;
            }}
            QPushButton:hover {{ background: {color}22; }}
            QPushButton:pressed {{ background: {color}44; }}
            QPushButton:disabled {{ color: #334455; border-color: #223344; }}
        """)
        btn.clicked.connect(slot)
        return btn

    def _make_log_panel(self):
        container = QWidget()
        outer = QVBoxLayout(container)
        outer.setContentsMargins(6, 6, 6, 6)
        outer.setSpacing(6)

        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)

        title_lbl = QLabel("TRANSACTION LOG")
        title_lbl.setFont(QFont("Courier New", 9, QFont.Bold))
        title_lbl.setStyleSheet("color: #4488aa; letter-spacing: 3px;")

        self.log = LogConsole()
        self.log.log_info("Waiting for connection...")

        clr_btn = QPushButton("CLEAR")
        clr_btn.setFixedSize(80, 26)
        clr_btn.setFont(QFont("Courier New", 8, QFont.Bold))
        clr_btn.setStyleSheet("""
            QPushButton {
                background: #0d1520; color: #4488aa;
                border: 1px solid #1a3a5a; border-radius: 5px; letter-spacing: 1px;
            }
            QPushButton:hover { color: #ef5350; border-color: #ef5350; background: #1a0808; }
            QPushButton:pressed { background: #2a0a0a; }
        """)
        clr_btn.clicked.connect(self.log.clear)

        header.addWidget(title_lbl)
        header.addStretch()
        header.addWidget(clr_btn)

        outer.addLayout(header)
        outer.addWidget(self.log, 1)
        return container

    def _rebuild_relay_grid(self, count):
        for btn in self.relay_buttons:
            self.relay_grid.removeWidget(btn)
            btn.deleteLater()
        self.relay_buttons.clear()

        cols = 4
        for i in range(count):
            btn = RelayButton(i + 1)
            btn.toggled.connect(self._on_relay_toggled)
            row, col = divmod(i, cols)
            self.relay_grid.addWidget(btn, row, col)
            self.relay_buttons.append(btn)

        if self.worker is None:
            self._set_controls_enabled(False)

    def _refresh_ports(self):
        self.port_combo.clear()
        ports = [p.device for p in serial.tools.list_ports.comports()]
        self.port_combo.addItems(ports if ports else ["(none)"])

    def _toggle_connection(self, checked):
        if checked:
            self._connect()
        else:
            self._disconnect()

    def _connect(self):
        port = self.port_combo.currentText()
        baud = int(self.baud_combo.currentText())
        self.worker = SerialWorker(port, baud)
        self.worker.response_received.connect(self._on_response)
        self.worker.error_occurred.connect(self._on_error)
        if self.worker.open():
            self.worker.start()
            self.connect_btn.setText("DISCONNECT")
            self.connect_btn.setStyleSheet(STYLE_DISCONNECT)
            self.statusBar().showMessage(f"Connected  ·  {port} @ {baud} baud")
            self.log.log_info(f"Connected to {port} @ {baud} baud")
            self._set_controls_enabled(True)
        else:
            self.connect_btn.setChecked(False)

    def _disconnect(self):
        if self.worker:
            self.worker.close()
            self.worker.wait()
            self.worker = None
        self.connect_btn.setText("CONNECT")
        self.connect_btn.setStyleSheet(STYLE_CONNECT)
        self.connect_btn.setChecked(False)
        self.statusBar().showMessage("Disconnected")
        self.log.log_info("Disconnected.")
        self._set_controls_enabled(False)

    def _set_controls_enabled(self, enabled):
        self.all_on_btn.setEnabled(enabled)
        self.all_off_btn.setEnabled(enabled)
        for btn in self.relay_buttons:
            btn.setEnabled(enabled)

    def _send_relay(self, relay_num: int, state: bool):
        if not self.worker:
            return
        cmd = build_coil_command(self.addr_spin.value(), relay_num - 1, state)
        self.log.log_info(f"Relay {relay_num}  ->  {'ON' if state else 'OFF'}")
        self.log.log_tx(cmd)
        self.worker.send(cmd)

    def _on_relay_toggled(self, relay_num: int, state: bool):
        self._send_relay(relay_num, state)

    def _all_on(self):
        if not self.worker:
            return
        addr = self.addr_spin.value()
        self.log.log_info("Global -> ALL ON")
        for i, btn in enumerate(self.relay_buttons):
            cmd = build_coil_command(addr, i, True)
            self.log.log_tx(cmd)
            self.worker.send(cmd)
            btn.force_state(True)

    def _all_off(self):
        if not self.worker:
            return
        addr = self.addr_spin.value()
        self.log.log_info("Global -> ALL OFF")
        for i, btn in enumerate(self.relay_buttons):
            cmd = build_coil_command(addr, i, False)
            self.log.log_tx(cmd)
            self.worker.send(cmd)
            btn.force_state(False)

    def _on_response(self, tx: bytes, rx: bytes, ok: bool):
        if rx:
            self.log.log_rx(rx, ok)
        else:
            self.log.log("  RX  (No Response)", "#ff7043")

    def _on_error(self, msg: str):
        self.log.log_err(f"Serial error: {msg}")
        self.statusBar().showMessage(f"Error: {msg}")

    def _apply_global_style(self):
        self.setStyleSheet("""
            QMainWindow, QWidget {
                background: #080f18;
                color: #aabbcc;
                font-family: 'Courier New';
            }
            QGroupBox {
                border: 1px solid #1a3a5a;
                border-radius: 10px;
                margin-top: 10px;
                padding-top: 14px;
                color: #4488aa;
                font-size: 8pt;
                letter-spacing: 2px;
            }
            QGroupBox::title {
                subcontrol-origin: margin;
                left: 12px;
                padding: 0 6px;
            }
            QComboBox, QSpinBox {
                background: #0d1520;
                color: #aabbcc;
                border: 1px solid #2a4a6a;
                border-radius: 6px;
                padding: 4px 6px;
                font-family: 'Courier New';
                font-size: 9pt;
            }
            QComboBox:hover, QSpinBox:hover { border-color: #4488aa; }
            QComboBox::drop-down { border: none; width: 20px; }
            QComboBox::down-arrow {
                width: 0; height: 0;
                border-left: 5px solid transparent;
                border-right: 5px solid transparent;
                border-top: 6px solid #4488aa;
            }
            QComboBox QAbstractItemView {
                background: #0d1520; color: #aabbcc;
                selection-background-color: #1a3a5a;
                border: 1px solid #2a4a6a;
            }
            QSpinBox { padding-right: 26px; }
            QSpinBox::up-button {
                subcontrol-position: top right; subcontrol-origin: border;
                width: 24px; height: 15px; background: #0f2030;
                border-left: 1px solid #2a4a6a; border-bottom: 1px solid #2a4a6a;
                border-top-right-radius: 5px;
            }
            QSpinBox::down-button {
                subcontrol-position: bottom right; subcontrol-origin: border;
                width: 24px; height: 15px; background: #0f2030;
                border-left: 1px solid #2a4a6a; border-top: 1px solid #2a4a6a;
                border-bottom-right-radius: 5px;
            }
            QSpinBox::up-button:hover, QSpinBox::down-button:hover { background: #1a3a5a; }
            QSpinBox::up-button:pressed, QSpinBox::down-button:pressed { background: #0a2a1a; }
            QSpinBox::up-arrow {
                width: 0; height: 0;
                border-left: 5px solid transparent; border-right: 5px solid transparent;
                border-bottom: 7px solid #00e676;
            }
            QSpinBox::down-arrow {
                width: 0; height: 0;
                border-left: 5px solid transparent; border-right: 5px solid transparent;
                border-top: 7px solid #00e676;
            }
            QPushButton {
                background: #0d1520; color: #aabbcc;
                border: 1px solid #1a3a5a; border-radius: 6px;
                padding: 6px 14px; font-family: 'Courier New'; font-size: 9pt;
            }
            QPushButton:hover { border-color: #4488aa; color: #ccdde8; }
            QPushButton:pressed { background: #152030; }
            QLabel { background: transparent; }
            QSplitter::handle { background: #1a3a5a; height: 2px; }
            QScrollArea { background: transparent; border: none; }
            QScrollBar:vertical {
                background: #060d14; width: 18px;
                border: 1px solid #1a3a5a; border-radius: 5px;
                margin: 22px 0px 22px 0px;
            }
            QScrollBar::handle:vertical {
                background: #1e4060; border-radius: 4px; min-height: 28px;
            }
            QScrollBar::handle:vertical:hover { background: #2a6090; }
            QScrollBar::handle:vertical:pressed { background: #3a80b0; }
            QScrollBar::add-line:vertical {
                background: #0d1a28; border: 1px solid #1a3a5a;
                border-radius: 4px; height: 20px;
                subcontrol-position: bottom; subcontrol-origin: margin;
            }
            QScrollBar::sub-line:vertical {
                background: #0d1a28; border: 1px solid #1a3a5a;
                border-radius: 4px; height: 20px;
                subcontrol-position: top; subcontrol-origin: margin;
            }
            QScrollBar::add-line:vertical:hover, QScrollBar::sub-line:vertical:hover {
                background: #1a3a5a; border-color: #4488aa;
            }
            QScrollBar::up-arrow:vertical {
                width: 0; height: 0;
                border-left: 5px solid transparent; border-right: 5px solid transparent;
                border-bottom: 7px solid #4fc3f7;
            }
            QScrollBar::down-arrow:vertical {
                width: 0; height: 0;
                border-left: 5px solid transparent; border-right: 5px solid transparent;
                border-top: 7px solid #4fc3f7;
            }
            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: none; }
            QStatusBar {
                background: #060d14;
                color: #7fa8c0;
                font-size: 8pt;
                border-top: 1px solid #1a3a5a;
            }
        """)

    def closeEvent(self, event):
        if self.worker:
            self.worker.close()
            self.worker.wait()
        event.accept()


# ─── Entry point ──────────────────────────────────────────────────────────────

if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setStyle("Fusion")

    pal = QPalette()
    pal.setColor(QPalette.Window,          QColor("#080f18"))
    pal.setColor(QPalette.WindowText,      QColor("#aabbcc"))
    pal.setColor(QPalette.Base,            QColor("#0d1520"))
    pal.setColor(QPalette.AlternateBase,   QColor("#0a1018"))
    pal.setColor(QPalette.ToolTipBase,     QColor("#0d1520"))
    pal.setColor(QPalette.ToolTipText,     QColor("#aabbcc"))
    pal.setColor(QPalette.Text,            QColor("#aabbcc"))
    pal.setColor(QPalette.Button,          QColor("#0d1520"))
    pal.setColor(QPalette.ButtonText,      QColor("#aabbcc"))
    pal.setColor(QPalette.BrightText,      QColor("#00e676"))
    pal.setColor(QPalette.Link,            QColor("#4488aa"))
    pal.setColor(QPalette.Highlight,       QColor("#1a3a5a"))
    pal.setColor(QPalette.HighlightedText, QColor("#ffffff"))
    app.setPalette(pal)

    win = RelayMasterGUI()
    win.show()
    sys.exit(app.exec_())
