"""Prepare optional runtime dependencies inside the application's own window."""
from __future__ import annotations

import codecs
import hashlib
import os
from pathlib import Path
import signal
import sys

from PySide6.QtCore import QObject, QProcess, QTimer, Qt, Signal
from PySide6.QtWidgets import QLabel, QProgressBar, QPushButton, QVBoxLayout, QWidget


def dependency_signature(project_root: Path) -> str:
    return "in-app-v1:" + hashlib.sha256((project_root / "pyproject.toml").read_bytes()).hexdigest()


class StartupPage(QWidget):
    retry_requested = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("startup-page")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet("""
            QWidget#startup-page { background: #06070A; }
            QWidget#startup-content { background: transparent; }
            QLabel { background: transparent; border: 0; font-family: Poppins; }
            QLabel#startup-brand { color: #8E8E93; font-size: 13px; }
            QLabel#startup-title { color: #F5F5F5; font-size: 26px; font-weight: 600; }
            QLabel#startup-message { color: #A5A5AC; font-size: 13px; }
            QProgressBar { background: #202226; border: 0; border-radius: 2px; height: 4px; }
            QProgressBar::chunk { background: #C8ED3D; border-radius: 2px; }
            QPushButton { background: #C8ED3D; color: #10120B; border: 0;
                border-radius: 8px; padding: 10px 22px; font-family: Poppins; font-weight: 600; }
            QPushButton:focus { border: 2px solid #F5F5F5; }
        """)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 28, 28, 28)
        layout.addStretch()
        content = QWidget(self)
        content.setObjectName("startup-content")
        content.setMaximumWidth(470)
        box = QVBoxLayout(content)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(18)
        brand = QLabel("M68 HE Control")
        brand.setObjectName("startup-brand")
        brand.setAlignment(Qt.AlignmentFlag.AlignCenter)
        box.addWidget(brand)
        self.title = QLabel("Preparando seu dispositivo")
        self.title.setObjectName("startup-title")
        self.title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        box.addWidget(self.title)
        self.message = QLabel("Verificando os recursos do aplicativo…")
        self.message.setObjectName("startup-message")
        self.message.setWordWrap(True)
        self.message.setAlignment(Qt.AlignmentFlag.AlignCenter)
        box.addWidget(self.message)
        box.addSpacing(8)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(4)
        box.addWidget(self.progress)
        self.retry = QPushButton("Tentar novamente")
        self.retry.setCursor(Qt.CursorShape.PointingHandCursor)
        self.retry.clicked.connect(self.retry_requested)
        self.retry.hide()
        box.addWidget(self.retry, 0, Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(content, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addStretch()

    def begin(self) -> None:
        self.title.setText("Preparando seu dispositivo")
        self.message.setText("Verificando os recursos do aplicativo…")
        self.progress.show()
        self.progress.setRange(0, 0)
        self.retry.hide()
        self.setToolTip("")

    def show_error(self, message: str, log_path: Path) -> None:
        self.title.setText("A preparação não foi concluída")
        self.message.setText(message)
        self.progress.hide()
        self.retry.show()
        self.setToolTip(f"Detalhes: {log_path}")
        self.retry.setFocus()


class DependencyPreparation(QObject):
    message_changed = Signal(str)
    completed = Signal()
    failed = Signal(str)

    def __init__(self, project_root: Path, parent=None, *, install_command=None, verify_command=None,
                 log_path: Path | None = None) -> None:
        super().__init__(parent)
        self.root = Path(project_root)
        self.marker = self.root / ".venv" / ".m68he-deps"
        cache = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
        self.log_path = log_path or cache / "m68he-control" / "startup.log"
        self.install_command = install_command or [sys.executable, "-m", "pip", "install", "-e", ".[web]", "--progress-bar", "off"]
        self.verify_command = verify_command or [sys.executable, "-c",
            "from PySide6 import QtWidgets, QtWebEngineWidgets; from PIL import Image; import m68he.transport"]
        self.process = QProcess(self)
        self.process.setWorkingDirectory(str(self.root))
        self.process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        if sys.platform == "linux":
            self.process.setUnixProcessParameters(QProcess.UnixProcessFlag.CreateNewSession)
        self.process.readyReadStandardOutput.connect(self._read_output)
        self.process.finished.connect(self._finished)
        self.process.errorOccurred.connect(self._process_error)
        self._log = None
        self._cancelled = False
        self._tried_install = False
        self._stage = ""
        self._signature = ""
        self._decoder = codecs.getincrementaldecoder("utf-8")("replace")
        self._buffer = ""

    def start(self) -> None:
        if self.process.state() != QProcess.ProcessState.NotRunning:
            return
        self._cancelled = False
        self._tried_install = False
        self._buffer = ""
        self._decoder.reset()
        try:
            self._signature = dependency_signature(self.root)
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            self._log = self.log_path.open("w", encoding="utf-8")
            cached = self.marker.exists() and self.marker.read_text().strip() == self._signature
        except OSError:
            self._fail("Não foi possível preparar os arquivos locais. Verifique a permissão de escrita nesta pasta.")
            return
        if cached:
            self._verify()
        else:
            self._install()

    def _start_process(self, command: list[str]) -> None:
        self._buffer = ""
        self._decoder.reset()
        if self._log:
            self._log.write(f"\n[{self._stage}]\n")
            self._log.flush()
        self.process.start(command[0], command[1:])

    def _install(self) -> None:
        if self._cancelled:
            return
        self._tried_install = True
        self._stage = "install"
        self.message_changed.emit("Baixando e instalando os recursos necessários…")
        self._start_process(self.install_command)

    def _verify(self) -> None:
        if self._cancelled:
            return
        self._stage = "verify"
        self.message_changed.emit("Verificando se está tudo pronto…")
        self._start_process(self.verify_command)

    def _read_output(self) -> None:
        text = self._decoder.decode(bytes(self.process.readAllStandardOutput()))
        if self._log:
            self._log.write(text)
            self._log.flush()
        self._buffer += text
        lines = self._buffer.split("\n")
        self._buffer = lines.pop()
        for line in lines:
            if line.lstrip().startswith(("Downloading", "Using cached")):
                self.message_changed.emit("Preparando os recursos visuais…")
            elif line.startswith("Installing collected packages"):
                self.message_changed.emit("Instalando os recursos visuais…")

    def _finished(self, code: int, status: QProcess.ExitStatus) -> None:
        self._read_output()
        if self._cancelled:
            return
        if code != 0 or status != QProcess.ExitStatus.NormalExit:
            if self._stage == "verify" and not self._tried_install:
                try:
                    self.marker.unlink(missing_ok=True)
                except OSError:
                    self._fail("Não foi possível atualizar os recursos. Verifique a permissão de escrita nesta pasta.")
                    return
                QTimer.singleShot(0, self._install)
            else:
                self._fail("Não foi possível concluir a preparação. Verifique a conexão com a internet e tente novamente.")
            return
        if self._stage == "install":
            QTimer.singleShot(0, self._verify)
            return
        try:
            self.marker.parent.mkdir(parents=True, exist_ok=True)
            self.marker.write_text(self._signature + "\n", encoding="utf-8")
        except OSError:
            self._fail("Não foi possível salvar a preparação. Verifique a permissão de escrita nesta pasta.")
            return
        self._close_log()
        self.completed.emit()

    def _process_error(self, error: QProcess.ProcessError) -> None:
        if error == QProcess.ProcessError.FailedToStart and not self._cancelled:
            self._fail("Não foi possível iniciar a preparação. Verifique o ambiente Python e tente novamente.")

    def _fail(self, message: str) -> None:
        self._close_log()
        self.failed.emit(message)

    def _close_log(self) -> None:
        if self._log:
            self._log.close()
            self._log = None

    def cancel(self) -> None:
        self._cancelled = True
        if self.process.state() != QProcess.ProcessState.NotRunning:
            pid = self.process.processId()
            try:
                if sys.platform == "linux" and pid > 0:
                    os.killpg(pid, signal.SIGTERM)
                else:
                    self.process.terminate()
            except ProcessLookupError:
                pass
            if not self.process.waitForFinished(1000):
                if sys.platform == "linux" and pid > 0:
                    try:
                        os.killpg(pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                else:
                    self.process.kill()
                self.process.waitForFinished(1000)
        self._close_log()


class LogoSplash(QWidget):
    """Small black logo tile, full-window black card, then content."""
    finished = Signal()
    frame_changed = Signal()

    def __init__(self, size, parent: QWidget | None = None):
        if parent is None:
            super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.SplashScreen)
        else:
            super().__init__(parent)
        from importlib import resources
        from PySide6.QtCore import QVariantAnimation, QEasingCurve, QSequentialAnimationGroup, QPauseAnimation
        from PySide6.QtSvg import QSvgRenderer
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.resize(size)
        self._intro = 0.0
        self._expansion = 0.0
        self._logo_opacity = 1.0
        self._surface_opacity = 1.0
        logo = resources.files('m68he').joinpath('assets/m68-logo-mark.svg').read_bytes()
        self._renderer = QSvgRenderer(logo.replace(b'fill="black"', b'fill="white"'), self)
        self._sequence = QSequentialAnimationGroup(self)
        def animate(attribute, start, end, duration):
            animation = QVariantAnimation(self._sequence)
            animation.setStartValue(start)
            animation.setEndValue(end)
            animation.setDuration(duration)
            animation.setEasingCurve(QEasingCurve.Type.InOutCubic)
            def update(value):
                setattr(self, attribute, float(value))
                self.update()
                self.frame_changed.emit()
            animation.valueChanged.connect(update)
            self._sequence.addAnimation(animation)
        from .themes import motion_duration
        animate('_intro', 0.0, 1.0, motion_duration(220))
        self._sequence.addAnimation(QPauseAnimation(motion_duration(250)))
        animate('_expansion', 0.0, 1.0, motion_duration(550))
        # Keep the logo until the welcome scene is ready for the final crossfade.
        self._sequence.addAnimation(QPauseAnimation(motion_duration(100)))
        self._sequence.finished.connect(self.finished.emit)

    def showEvent(self, event):
        super().showEvent(event)
        if self.parentWidget() is None:
            self.move(self.screen().availableGeometry().center() - self.rect().center())
        else:
            self.setGeometry(self.parentWidget().rect())
        if self._sequence.state() != self._sequence.State.Running:
            self._sequence.start()

    def hideEvent(self, event):
        if self._sequence.state() == self._sequence.State.Running:
            self._sequence.stop()
        super().hideEvent(event)

    def paintEvent(self, event):
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QColor, QPainter
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        width = 120 + (self.width() - 120) * self._expansion
        height = 120 + (self.height() - 120) * self._expansion
        card = QRectF((self.width() - width) / 2, (self.height() - height) / 2, width, height)
        painter.setOpacity(self._intro * self._surface_opacity)
        # Match the Wave Mesh base color for a seamless handoff.
        painter.setBrush(QColor('#06070a'))
        painter.drawRoundedRect(card, 18, 18)
        # Keep the initially small card legible without changing its surface
        # color; the outline disappears naturally into the full-size scene.
        painter.setPen(QColor(201, 214, 234, 28))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(card.adjusted(.5, .5, -.5, -.5), 18, 18)
        painter.setOpacity(self._intro * self._logo_opacity * self._surface_opacity)
        self._renderer.render(painter, QRectF((self.width() - 72) / 2, (self.height() - 72) / 2, 72, 72))


class StartupTransition(QObject):
    """One native window, clipped to the growing card; no effects on WebEngine."""
    finished = Signal()

    def __init__(self, window):
        super().__init__(window)
        from PySide6.QtCore import QVariantAnimation, QEasingCurve
        self.window = window
        self.content = window.centralWidget()
        self.status = window.statusBar()
        self._status_visible = not self.status.isHidden()
        self._style = window.styleSheet()
        self.content.hide()
        self.status.hide()
        window.setStyleSheet(self._style + '\nQMainWindow { background: #06070a; }')
        self.splash = LogoSplash(window.size(), parent=window)
        self.splash.frame_changed.connect(self._clip_card)
        self.splash.finished.connect(self._expanded)
        self._revealing = False
        self._done = False
        self._fade = QVariantAnimation(self)
        self._fade.setStartValue(0.0)
        self._fade.setEndValue(1.0)
        self._fade.setEasingCurve(QEasingCurve.Type.InOutCubic)
        self._fade.valueChanged.connect(self._fade_frame)
        self._fade.finished.connect(self._finish)
        self._ready_timer = QTimer(self)
        self._ready_timer.setSingleShot(True)
        self._ready_timer.timeout.connect(self.reveal)

    def start(self):
        from .themes import prefers_reduced_motion
        if not prefers_reduced_motion():
            self.window.setWindowOpacity(0.0)
        self._clip_card()
        self.window.show()
        self.splash.show()
        self.splash.raise_()

    def _clip_card(self):
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QPainterPath,QRegion
        splash = self.splash
        width = 120+(self.window.width()-120)*splash._expansion
        height = 120+(self.window.height()-120)*splash._expansion
        path = QPainterPath()
        path.addRoundedRect(QRectF((self.window.width()-width)/2,
                                  (self.window.height()-height)/2,width,height),18,18)
        self.window.setMask(QRegion(path.toFillPolygon().toPolygon()))
        self.window.setWindowOpacity(splash._intro)

    def _expanded(self):
        self.window.setWindowOpacity(1.0)
        self.window.clearMask()
        self.content.show()
        if self._status_visible:
            self.status.show()
        self.splash.raise_()
        view = getattr(self.window,'_welcome_web',None)
        if view is not None and not getattr(self.window,'_welcome_web_ready',False):
            view.loadFinished.connect(self._scene_loaded)
            self._ready_timer.start(12000)
        else:
            self._ready_timer.start(180)

    def _scene_loaded(self,*_):
        if not self._revealing and not self._done:
            self._ready_timer.start(180)

    def reveal(self):
        if self._revealing or self._done:
            return
        from .themes import motion_duration
        self._revealing = True
        self._ready_timer.stop()
        self._fade.setDuration(motion_duration(650))
        self._fade.start()

    def _fade_frame(self,value):
        # Fade the mark first, then dissolve only the black overlay.  The real
        # content is painted directly, including the native WebEngine surface.
        value = float(value)
        self.splash._logo_opacity = max(0.0,1-value/.35)
        self.splash._surface_opacity = 1-max(0.0,(value-.25)/.75)
        self.splash.update()

    def _finish(self):
        self._done = True
        self.splash.hide()
        self.window.clearMask()
        self.window.setWindowOpacity(1.0)
        self.window.setStyleSheet(self._style)
        self.finished.emit()
