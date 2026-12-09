"""Optional web renderer for user-provided visual backgrounds.

The renderer deliberately exposes no Python bridge to page JavaScript. Web pages
can still make network requests, so only load content from sources you trust.
"""
from __future__ import annotations

import html
import json
import os
from importlib import resources
from pathlib import Path
from urllib.parse import urlparse

from PySide6.QtCore import QUrl, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QComboBox, QDialog, QFileDialog, QHBoxLayout, QLabel,
                               QMessageBox, QPlainTextEdit, QPushButton, QSpinBox, QVBoxLayout)

PAPER_EXAMPLE = '''<div id="background"></div>
<script type="module">
import { ShaderMount, meshGradientFragmentShader, getShaderColorFromString } from 'https://esm.sh/@paper-design/shaders@0.0.68';
const colors = ['#020617', '#064e3b', '#10b981', '#0f172a'];
new ShaderMount(document.getElementById('background'), meshGradientFragmentShader, {
  u_colors: colors.map(getShaderColorFromString), u_colorsCount: colors.length,
  u_distortion: 0.8, u_swirl: 0.2, u_grainMixer: 0, u_grainOverlay: 0,
  u_fit: 0, u_rotation: 0, u_scale: 1, u_offsetX: 0, u_offsetY: 0,
  u_originX: 0.5, u_originY: 0.5, u_worldWidth: 1, u_worldHeight: 1
}, undefined, 0.4, 0, 1, 921600);
</script>'''

DEFAULT_WELCOME_SCENE = {"kind": "wave", "value": "night", "base": ""}


def scene_html(kind: str, value: str) -> str:
    """Wrap supported scene inputs in a full-viewport HTML document."""
    value = value.strip()
    if not value:
        raise ValueError('Informe o código, endereço ou ID da cena.')
    if kind == 'wave':
        if value != 'night':
            raise ValueError('Variante de Wave Mesh desconhecida.')
        return resources.files('m68he').joinpath('assets/wave-mesh.html').read_text(encoding='utf-8')
    if kind == 'spline':
        parsed = urlparse(value)
        if parsed.scheme != 'https' or not parsed.netloc:
            raise ValueError('Informe a URL HTTPS da cena Spline (.splinecode).')
        content = ('<script type="module" src="https://unpkg.com/@splinetool/viewer@2.0.75/build/spline-viewer.js"></script>'
                   '<spline-viewer url="' + html.escape(value, quote=True) + '"></spline-viewer>')
    elif kind == 'unicorn':
        if not all(c.isalnum() or c in '_-' for c in value):
            raise ValueError('Informe apenas o ID publicado da cena Unicorn Studio.')
        hide_layers = ""
        if value == 's8IaFsZJ8csCB32NiIvD':
            # These are the scene's own text and grain layers, not the service branding.
            hide_layers = "scenes.forEach(s=>['text','text1','grain'].forEach(n=>s.getLayer(n)?.hide()));"
        content = ('<div data-us-scale="0.5" data-us-dpi="1" data-us-fps="30" data-us-project="' + html.escape(value, quote=True) + '"></div>'
                   '<script src="https://cdn.jsdelivr.net/gh/hiunicornstudio/unicornstudio.js@v2.6.2/dist/unicornStudio.umd.js"></script>'
                   '<script>UnicornStudio.init().then(scenes=>{' + hide_layers + '});</script>')
    elif kind == 'javascript':
        content = '<div id="background"></div><script type="module">\n' + value + '\n</script>'
    elif kind == 'html':
        content = value
    else:
        raise ValueError('Tipo de conteúdo web desconhecido.')
    # Complete documents are passed through: their own CSS controls sizing.
    if kind == 'html' and ('<html' in content.lower() or '<!doctype' in content.lower()):
        return content
    return ('''<!doctype html><html><head><meta charset="utf-8"><style>
html,body,#background,[data-us-project],spline-viewer { margin:0;width:100%;height:100%;display:block;overflow:hidden;background:#050505 }
canvas { display:block; }
</style></head><body>''' + content + '</body></html>')


def create_view(parent=None):
    # Lazy import keeps the existing application usable without the optional extra.
    from PySide6.QtWebEngineWidgets import QWebEngineView
    from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineSettings

    class ScenePage(QWebEnginePage):
        javascript_error = Signal(str)

        def javaScriptConsoleMessage(self, level, message, line, source):
            if level == QWebEnginePage.JavaScriptConsoleMessageLevel.ErrorMessageLevel:
                self.javascript_error.emit(f'{message} (linha {line})')

    view = QWebEngineView(parent)
    view.setPage(ScenePage(view))
    view.page().setBackgroundColor(QColor("#06070a"))
    view.setStyleSheet("background: #06070a;")
    view.settings().setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, True)
    return view


def load_scene(view, kind: str, value: str, base: str = '') -> None:
    document = scene_html(kind, value)
    base_url = QUrl.fromLocalFile(str(Path(base).resolve()) + '/') if base else QUrl('https://localhost/')
    view.setHtml(document, base_url)


def forward_mouse_position(view, x: int, y: int) -> None:
    """Forward the cursor through the Qt overlay without consuming button clicks."""
    view.page().runJavaScript(
        "(()=>{const x=%d,y=%d,t=document.elementFromPoint(x,y)||document;"
        "t.dispatchEvent(new PointerEvent('pointermove',{clientX:x,clientY:y,bubbles:true,pointerType:'mouse'}));"
        "t.dispatchEvent(new MouseEvent('mousemove',{clientX:x,clientY:y,bubbles:true}));})()" % (x, y)
    )


def forward_mouse_press(view, x: int, y: int) -> None:
    view.page().runJavaScript(
        "(()=>{const x=%d,y=%d,t=document.elementFromPoint(x,y)||document;"
        "t.dispatchEvent(new PointerEvent('pointerdown',{clientX:x,clientY:y,bubbles:true,pointerType:'mouse',button:0,buttons:1}));})()" % (x, y)
    )


def scene_config_path() -> Path:
    if os.name == 'nt':
        return Path(os.environ.get('APPDATA', Path.home())) / 'M68HE-Control' / 'web_background.json'
    return Path(os.environ.get('XDG_CONFIG_HOME', Path.home() / '.config')) / 'm68he-control' / 'web_background.json'


def save_welcome_scene(kind: str, value: str, base: str = '') -> None:
    scene_html(kind, value)
    path = scene_config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({'kind': kind, 'value': value, 'base': base}, ensure_ascii=False), encoding='utf-8')


def read_welcome_scene() -> dict | None:
    try:
        data = json.loads(scene_config_path().read_text(encoding='utf-8'))
        if not isinstance(data, dict) or not all(isinstance(data.get(k, ''), str) for k in ('kind', 'value', 'base')):
            return None
        scene_html(data.get('kind', ''), data.get('value', ''))
        return data
    except (OSError, ValueError, TypeError):
        return None


def default_welcome_scene() -> dict[str, str]:
    """Return the bundled Wave Mesh scene used by a fresh installation."""
    return dict(DEFAULT_WELCOME_SCENE)


class WebBackgroundDialog(QDialog):
    applied = Signal(str, str, str, str)  # target, kind, content, base directory
    closed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle('Fundo web e Mural')
        self.resize(850, 700)
        layout = QVBoxLayout(self)
        label = QLabel('Use apenas código e cenas confiáveis. Conteúdo web pode acessar a rede. A prévia deve permanecer aberta para alimentar o Mural.')
        label.setWordWrap(True)
        layout.addWidget(label)
        row = QHBoxLayout()
        self.kind = QComboBox()
        for label, data in [('HTML / Paper Shaders', 'html'), ('Wave Mesh', 'wave'), ('JavaScript (módulo)', 'javascript'),
                            ('Spline: URL .splinecode', 'spline'), ('Unicorn: ID publicado', 'unicorn')]:
            self.kind.addItem(label, data)
        row.addWidget(self.kind)
        open_btn = QPushButton('Abrir HTML / JS')
        open_btn.clicked.connect(self.open_file)
        row.addWidget(open_btn)
        row.addWidget(QLabel('FPS Mural'))
        self.capture_fps = QSpinBox()
        self.capture_fps.setRange(1, 30)
        self.capture_fps.setValue(10)
        self.capture_fps.setToolTip('Limita a frequência de captura para o Mural; não altera o FPS da cena web.')
        row.addWidget(self.capture_fps)
        layout.addLayout(row)
        self.editor = QPlainTextEdit(PAPER_EXAMPLE)
        self.editor.setPlaceholderText('Cole HTML, JavaScript, URL da cena Spline ou ID do Unicorn.')
        self.editor.setMaximumHeight(180)
        layout.addWidget(self.editor)
        self.kind.currentIndexChanged.connect(self._select_kind)
        self.base = ''
        self.preview = create_view(self)
        self.preview.setMinimumHeight(230)
        layout.addWidget(self.preview, 1)
        self.status = QLabel('Prévia não carregada.')
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.preview.loadFinished.connect(lambda ok: self.status.setText(
            'Documento carregado. Recursos externos podem ainda estar carregando.' if ok else 'Não foi possível carregar o documento.'))
        self.preview.page().javascript_error.connect(lambda message: self.status.setText('Erro JavaScript: ' + message))
        buttons = QHBoxLayout()
        for label, target in [('Pré-visualizar', 'preview'), ('Usar na tela inicial', 'welcome'), ('Usar no Mural', 'mural')]:
            button = QPushButton(label)
            button.clicked.connect(lambda _checked=False, t=target: self.apply(t))
            buttons.addWidget(button)
        layout.addLayout(buttons)

    def open_file(self):
        path, _ = QFileDialog.getOpenFileName(self, 'Abrir conteúdo web', '', 'Conteúdo web (*.html *.htm *.js *.mjs);;Todos (*)')
        if not path:
            return
        try:
            file = Path(path)
            self.editor.setPlainText(file.read_text(encoding='utf-8'))
            self.base = str(file.resolve().parent)
            self.kind.setCurrentIndex(self.kind.findData('javascript' if file.suffix.lower() in ('.js', '.mjs') else 'html'))
        except (OSError, UnicodeError) as exc:
            QMessageBox.warning(self, 'Abrir conteúdo web', str(exc))

    def _select_kind(self):
        if self.kind.currentData() == 'wave':
            self.editor.setPlainText('night')

    def apply(self, target):
        kind, value = self.kind.currentData(), self.editor.toPlainText()
        try:
            load_scene(self.preview, kind, value, self.base)
        except ValueError as exc:
            QMessageBox.warning(self, 'Conteúdo web', str(exc))
            return
        if target != 'preview':
            self.applied.emit(target, kind, value, self.base)

    def closeEvent(self, event):
        self.closed.emit()
        super().closeEvent(event)
