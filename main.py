"""Entry point for the GB/T 27930 charger simulator."""
import sys

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QApplication, QMainWindow
from qfluentwidgets import setThemeColor

from config_manager import ConfigManager
from HDL_CAN import CANDev
from ui.charger_widget import ChargerWidget


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self._cfg = ConfigManager().load()
        self._can = CANDev(
            baud_rate=self._cfg.can_baud_rate,
            channel=self._cfg.can_channel,
        )
        setThemeColor("#28afe9")
        self._widget = ChargerWidget(can_dev=self._can, config=self._cfg, parent=self)
        self.setCentralWidget(self._widget)
        self.setWindowTitle(self._cfg.device_name)
        self.resize(1280, 820)
        self.setMinimumSize(1100, 700)

    def closeEvent(self, ev):
        try:
            self._widget.close()
        finally:
            if self._can.isCanOpen:
                self._can.close_device()
        ev.accept()


def main():
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps)
    app = QApplication(sys.argv)
    w = MainWindow(); w.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
