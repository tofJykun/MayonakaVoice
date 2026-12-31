"""MayonakaVoice desktop entry point. Keep child-process bootstrap ahead of Qt and CUDA imports."""
import multiprocessing
import os
from pathlib import Path
import sys


def make_app():
    from PySide6.QtWidgets import QApplication
    from dot import theme
    from dot.settings import Settings
    app = QApplication.instance()
    if app is not None:
        return app
    app = QApplication(sys.argv[:1])
    app.setApplicationName("MayonakaVoice")
    app.setOrganizationName("MayonakaVoice")
    app.setStyle("Fusion")
    theme.apply(app,Settings())
    return app


def main():
    from dot.resources import load_numpy
    load_numpy()
    if getattr(sys,"frozen",False):
        # Stable base for FST's narrow filename API even when launched from a shortcut.
        os.chdir(Path(sys.executable).resolve().parent)
    if "--check" in sys.argv:
        from dot.selftest import run_check
        return run_check(sys.argv[1:])
    if os.name == "nt":
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("MayonakaVoice.Desktop.1")
    app = make_app()
    from dot.settings import Settings
    from dot.runtime import configure_speech
    settings = Settings.read()
    configure_speech(reserve_gpu=settings.reserve_gpu, adaptive_memory=settings.adaptive_memory)
    from dot.window import Window
    window = Window(cfg=settings)
    window.show()
    return app.exec()


if __name__ == "__main__":
    multiprocessing.freeze_support()
    sys.exit(main())
