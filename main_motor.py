# main.py
"""Entry point for the 250kW motor controller HMI."""
import sys

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QIcon
from PyQt5.QtWidgets import QApplication, QMainWindow
from qfluentwidgets import setThemeColor

from config_manager import ConfigManager
from HDL_CAN import CANDev
from motor_widget import MotorWidget


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self._cfg = ConfigManager().load()
        self._can = CANDev(
            baud_rate=self._cfg.can_baud_rate,
            channel=self._cfg.can_channel,
        )
        setThemeColor("#28afe9")

        self._widget = MotorWidget(can_device=self._can, config=self._cfg, parent=self)
        self.setCentralWidget(self._widget)
        self.setWindowTitle(self._cfg.device_name)
        self.setWindowIcon(QIcon("./img/star.png"))
        self.resize(1200, 800)
        self.setMinimumSize(1024, 720)

    def closeEvent(self, event):
        # MotorWidget.closeEvent handles safe-stop; just close device on quit.
        try:
            self._widget.close()
        finally:
            if self._can.isCanOpen:
                self._can.close_device()
        event.accept()


def main():
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps)
    app = QApplication(sys.argv)
    w = MainWindow()
    w.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
