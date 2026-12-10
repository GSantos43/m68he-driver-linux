"""Global X11 shortcuts on a separate display connection, polled by Qt."""
import ctypes as C
import ctypes.util
import os
from PySide6.QtCore import QObject, QTimer, Signal, Qt
from PySide6.QtGui import QKeySequence
from .profile_controls import AppInput


def normalize_shortcut(value):
    if not value:
        return ''
    sequence = QKeySequence.fromString(str(value), QKeySequence.SequenceFormat.PortableText)
    if sequence.count() != 1 or sequence.isEmpty():
        raise ValueError('Use uma combinação de teclas, como Ctrl+Alt+1.')
    combination = sequence[0]
    if not combination.keyboardModifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.MetaModifier):
        raise ValueError('O atalho precisa incluir Ctrl, Alt ou Super.')
    return sequence.toString(QKeySequence.SequenceFormat.PortableText)


class ShortcutInput(AppInput):
    def __init__(self,parent=None):
        super().__init__(parent)
        self.setReadOnly(True)
        self.setPlaceholderText('Clique e pressione o atalho')
        self.setToolTip('Ctrl, Alt ou Super + tecla. Backspace remove o atalho.')

    def keyPressEvent(self,event):
        if event.key() in (Qt.Key.Key_Control, Qt.Key.Key_Alt, Qt.Key.Key_Shift, Qt.Key.Key_Meta, Qt.Key.Key_AltGr):
            return
        if event.key() in (Qt.Key.Key_Backspace, Qt.Key.Key_Delete):
            self.clear()
            return
        if event.key() in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
            return super().keyPressEvent(event)
        try:
            value = normalize_shortcut(QKeySequence(event.keyCombination()).toString(QKeySequence.SequenceFormat.PortableText))
        except ValueError:
            return
        self.setText(value)


class GlobalProfileShortcuts(QObject):
    activated = Signal(str)

    def __init__(self,parent=None):
        super().__init__(parent)
        self.display = None
        self.bindings = {}
        self._pressed = set()
        self.errors = []
        self.timer = QTimer(self)
        self.timer.setInterval(40)
        self.timer.timeout.connect(self.poll)
        if os.environ.get('XDG_SESSION_TYPE') == 'wayland':
            self.errors = ['Atalhos globais disponíveis nesta versão em sessões X11.']
            return
        try:
            self.x = C.CDLL(C.util.find_library('X11') or 'libX11.so.6')
            for name,args,result in [
                ('XOpenDisplay',[C.c_char_p],C.c_void_p),('XDefaultRootWindow',[C.c_void_p],C.c_ulong),
                ('XStringToKeysym',[C.c_char_p],C.c_ulong),('XKeysymToKeycode',[C.c_void_p,C.c_ulong],C.c_uint),
                ('XGrabKey',[C.c_void_p,C.c_int,C.c_uint,C.c_ulong,C.c_int,C.c_int,C.c_int],C.c_int),
                ('XUngrabKey',[C.c_void_p,C.c_int,C.c_uint,C.c_ulong],C.c_int),
                ('XSync',[C.c_void_p,C.c_int],C.c_int),('XPending',[C.c_void_p],C.c_int),
                ('XNextEvent',[C.c_void_p,C.c_void_p],C.c_int),('XCloseDisplay',[C.c_void_p],C.c_int)]:
                fn=getattr(self.x,name);fn.argtypes=args;fn.restype=result
            self.display=self.x.XOpenDisplay(None)
            if self.display:
                self.root=self.x.XDefaultRootWindow(self.display)
                self.x.XkbSetDetectableAutoRepeat.argtypes=[C.c_void_p,C.c_int,C.POINTER(C.c_int)]
                supported=C.c_int()
                self.x.XkbSetDetectableAutoRepeat(self.display,True,C.byref(supported))
        except (OSError,AttributeError):
            self.display=None
        if not self.display:
            self.errors=['Não foi possível conectar os atalhos ao servidor X11.']

    def configure(self,profiles):
        if not self.display: return
        self.x.XUngrabKey(self.display,0,1<<15,self.root)
        self.bindings={};self.errors=[];self._pressed.clear()
        # Capture BadAccess during grabs rather than letting Xlib terminate the app.
        callback_type=C.CFUNCTYPE(C.c_int,C.c_void_p,C.c_void_p)
        failed=[]
        callback=callback_type(lambda *_: failed.append(True) or 0)
        self.x.XSetErrorHandler.argtypes=[C.c_void_p]
        self.x.XSetErrorHandler.restype=C.c_void_p
        previous=self.x.XSetErrorHandler(C.cast(callback,C.c_void_p))
        try:
            for profile in profiles:
                text=profile.get('shortcut','')
                if not text: continue
                try: text=normalize_shortcut(text)
                except ValueError: continue
                parts=text.split('+'); key=parts[-1]
                aliases={'Esc':'Escape','Space':'space','Del':'Delete','PgUp':'Prior','PgDown':'Next'}
                symbol=self.x.XStringToKeysym(aliases.get(key,key).encode())
                code=self.x.XKeysymToKeycode(self.display,symbol)
                mask=sum({'Ctrl':4,'Alt':8,'Shift':1,'Meta':64}.get(p,0) for p in parts[:-1])
                failed.clear()
                if not code or (code,mask) in self.bindings:
                    self.errors.append(f'Atalho inválido ou duplicado: {text}');continue
                for locks in (0,2,16,18):
                    self.x.XGrabKey(self.display,code,mask|locks,self.root,False,1,1)
                self.x.XSync(self.display,False)
                if failed:
                    for locks in (0,2,16,18): self.x.XUngrabKey(self.display,code,mask|locks,self.root)
                    self.errors.append(f'Atalho em uso por outro aplicativo: {text}')
                else: self.bindings[code,mask]=profile['id']
        finally:
            self.x.XSetErrorHandler(previous)
        self.timer.start()

    def poll(self):
        while self.display and self.x.XPending(self.display):
            event=XEvent();self.x.XNextEvent(self.display,C.byref(event))
            if event.key.type==3:
                self._pressed.discard(event.key.keycode)
            if event.key.type==2 and event.key.keycode not in self._pressed:
                self._pressed.add(event.key.keycode)
                identity=self.bindings.get((event.key.keycode,event.key.state & ~(2|16)))
                if identity: self.activated.emit(identity)

    def close(self):
        self.timer.stop()
        if self.display:
            self.x.XCloseDisplay(self.display);self.display=None


class XKeyEvent(C.Structure):
    _fields_=[('type',C.c_int),('serial',C.c_ulong),('send_event',C.c_int),('display',C.c_void_p),('window',C.c_ulong),('root',C.c_ulong),('subwindow',C.c_ulong),('time',C.c_ulong),('x',C.c_int),('y',C.c_int),('x_root',C.c_int),('y_root',C.c_int),('state',C.c_uint),('keycode',C.c_uint),('same_screen',C.c_int)]


class XEvent(C.Union):
    _fields_=[('key',XKeyEvent),('pad',C.c_long*24)]
