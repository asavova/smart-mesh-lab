import argparse
import sys

from PySide6.QtWidgets import QApplication, QMessageBox

from .importer import PlanImportError
from .window import DEFAULT_PLAN
from .installer import InstallerWindow


def main():
    parser = argparse.ArgumentParser(description="Smart Mesh Lab property viewer")
    parser.add_argument("plan", nargs="?", default=DEFAULT_PLAN, help="Property DXF file")
    args = parser.parse_args()
    app = QApplication(sys.argv[:1])
    app.setApplicationName("Smart Mesh Lab")
    try:
        window = InstallerWindow(args.plan)
    except PlanImportError as exc:
        QMessageBox.critical(None, "Cannot open plan", str(exc))
        return 1
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
