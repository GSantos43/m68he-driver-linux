"""Small cross-platform desktop monitor for the M68 HE."""

from datetime import datetime
from decimal import Decimal, InvalidOperation
from importlib import resources
import json
import tkinter as tk
from tkinter import messagebox, ttk

from .protocol import (
    RapidTrigger, get_key_travel, get_model_code, get_rapid_trigger,
    set_key_travel, set_rapid_trigger,
)
from .transport import DeviceInfo, HidTransport, find_devices


class App(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("M68 HE Control")
        self.geometry("880x620")
        self.minsize(760, 530)
        self.configure(bg="#10151e")
        self.transport: HidTransport | None = None
        self.devices: list[DeviceInfo] = []
        self.monitoring = False
        self.selected_key_id: int | None = None
        self.key_shapes: dict[int, int] = {}
        self.status = tk.StringVar(value="Procurando teclado…")
        self.device_text = tk.StringVar(value="—")
        self.selected_text = tk.StringVar(value="Selecione uma tecla no desenho")
        self.travel_text = tk.StringVar(value="2.00")
        self.rapid_enabled = tk.BooleanVar(value=False)
        self.rapid_press_text = tk.StringVar(value="0.00")
        self.rapid_release_text = tk.StringVar(value="0.00")
        self._make_widgets()
        self.refresh_devices()
        self.after(20, self._poll)
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    def _make_widgets(self) -> None:
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure("TFrame", background="#10151e")
        style.configure("TLabel", background="#10151e", foreground="#d8e1ef", font=("Segoe UI", 10))
        style.configure("Title.TLabel", font=("Segoe UI", 20, "bold"), foreground="#f5f8ff")
        style.configure("Muted.TLabel", foreground="#8290a5")
        style.configure("TButton", padding=(14, 8), font=("Segoe UI", 10))
        style.configure("Accent.TButton", background="#b8f46b", foreground="#10200d")
        style.map("Accent.TButton", background=[("active", "#d1ff96"), ("disabled", "#65765e")])

        outer = ttk.Frame(self, padding=24)
        outer.pack(fill="both", expand=True)
        ttk.Label(outer, text="M68 HE Control", style="Title.TLabel").pack(anchor="w")
        ttk.Label(
            outer,
            text="Diagnóstico HID local para Windows e Linux",
            style="Muted.TLabel",
        ).pack(anchor="w", pady=(0, 20))

        device_row = ttk.Frame(outer)
        device_row.pack(fill="x")
        ttk.Label(device_row, textvariable=self.device_text).pack(side="left", fill="x", expand=True)
        ttk.Button(device_row, text="Atualizar", command=self.refresh_devices).pack(side="right", padx=(8, 0))
        self.connect_button = ttk.Button(
            device_row, text="Conectar", style="Accent.TButton", command=self.toggle_connection
        )
        self.connect_button.pack(side="right")

        ttk.Label(outer, textvariable=self.status, style="Muted.TLabel").pack(
            anchor="w", pady=(8, 20)
        )
        tabs = ttk.Notebook(outer)
        tabs.pack(fill="both", expand=True)
        key_tab = ttk.Frame(tabs, padding=(10, 14))
        monitor_tab = ttk.Frame(tabs, padding=(10, 14))
        tabs.add(key_tab, text="Acionamento")
        tabs.add(monitor_tab, text="Monitor HID")

        ttk.Label(
            key_tab,
            text="Clique na posição física da tecla para ler o ponto de acionamento.",
            style="Muted.TLabel",
        ).pack(anchor="w", pady=(0, 10))
        self.keyboard_canvas = tk.Canvas(
            key_tab, height=265, bg="#0a0f17", highlightthickness=0
        )
        self.keyboard_canvas.pack(fill="x", expand=False)
        controls = ttk.Frame(key_tab)
        controls.pack(fill="x", pady=(14, 0))
        ttk.Label(controls, textvariable=self.selected_text).pack(side="left", padx=(0, 18))
        ttk.Label(controls, text="Acionamento (mm)").pack(side="left")
        self.travel_spin = ttk.Spinbox(
            controls, from_=0.10, to=3.40, increment=0.01,
            textvariable=self.travel_text, width=7, state="disabled"
        )
        self.travel_spin.pack(side="left", padx=(8, 10))
        self.save_button = ttk.Button(
            controls, text="Aplicar", style="Accent.TButton", command=self.save_travel, state="disabled"
        )
        self.save_button.pack(side="left")
        rapid_controls = ttk.Frame(key_tab)
        rapid_controls.pack(fill="x", pady=(12, 0))
        self.rapid_toggle = ttk.Checkbutton(
            rapid_controls, text="Rapid Trigger", variable=self.rapid_enabled, state="disabled"
        )
        self.rapid_toggle.pack(side="left", padx=(0, 18))
        ttk.Label(rapid_controls, text="Pressionar").pack(side="left")
        self.rapid_press_spin = ttk.Spinbox(
            rapid_controls, from_=0.01, to=3.40, increment=0.01,
            textvariable=self.rapid_press_text, width=7, state="disabled"
        )
        self.rapid_press_spin.pack(side="left", padx=(7, 14))
        ttk.Label(rapid_controls, text="Soltar").pack(side="left")
        self.rapid_release_spin = ttk.Spinbox(
            rapid_controls, from_=0.01, to=3.40, increment=0.01,
            textvariable=self.rapid_release_text, width=7, state="disabled"
        )
        self.rapid_release_spin.pack(side="left", padx=(7, 14))
        self.rapid_save_button = ttk.Button(
            rapid_controls, text="Aplicar Rapid Trigger", command=self.save_rapid, state="disabled"
        )
        self.rapid_save_button.pack(side="left")

        heading = ttk.Frame(monitor_tab)
        heading.pack(fill="x", pady=(0, 8))
        ttk.Label(heading, text="Relatórios recebidos").pack(side="left")
        self.monitor_button = ttk.Button(
            heading, text="Iniciar monitor", command=self.toggle_monitor, state="disabled"
        )
        self.monitor_button.pack(side="right")

        log_frame = ttk.Frame(monitor_tab)
        log_frame.pack(fill="both", expand=True)
        self.log = tk.Text(
            log_frame,
            bg="#0a0f17",
            fg="#b8f46b",
            insertbackground="#b8f46b",
            font=("Consolas", 10),
            wrap="none",
            state="disabled",
            relief="flat",
            padx=12,
            pady=12,
        )
        self.log.pack(side="left", fill="both", expand=True)
        scrollbar = ttk.Scrollbar(log_frame, orient="vertical", command=self.log.yview)
        scrollbar.pack(side="right", fill="y")
        self.log.configure(yscrollcommand=scrollbar.set)
        ttk.Label(
            monitor_tab,
            text="Monitor passivo: mostra respostas do teclado; não altera configurações.",
            style="Muted.TLabel",
        ).pack(anchor="w", pady=(10, 0))

    def refresh_devices(self) -> None:
        try:
            self.devices = find_devices()
        except OSError as exc:
            self.status.set(f"Falha ao procurar dispositivo: {exc}")
            return
        if self.devices:
            device = self.devices[0]
            self.device_text.set(f"{device.product}  ·  USB 372E:10A3  ·  revisão {device.release:04X}")
            if self.transport is None:
                self.status.set("Teclado encontrado. Pronto para conectar.")
        else:
            self.device_text.set("Nenhum M68 HE encontrado")
            self.status.set("Conecte o teclado e pressione Atualizar.")
        self.connect_button.configure(state="normal" if self.devices or self.transport else "disabled")

    def toggle_connection(self) -> None:
        if self.transport:
            self._disconnect()
            return
        if not self.devices:
            return
        try:
            transport = HidTransport(self.devices[0])
            transport.open()
            self.transport = transport
        except OSError as exc:
            messagebox.showerror("Falha HID", str(exc), parent=self)
            return
        self.connect_button.configure(text="Desconectar")
        self.monitor_button.configure(state="normal")
        try:
            model = get_model_code(transport)
            self._load_keyboard(model)
            self.status.set(f"Conectado. Variante {model:012X}.")
        except (OSError, ValueError, TimeoutError) as exc:
            self.status.set(f"Conectado, mas não foi possível ler o modelo: {exc}")

    def _load_keyboard(self, model: int) -> None:
        filename = {
            0x110000000061: "layout_ansi.json",
            0x110000000064: "layout_iso_pt_br.json",
        }.get(model)
        if filename is None:
            self.status.set(f"Variante {model:012X} sem mapa de teclas.")
            return
        keys = json.loads(resources.files("m68he").joinpath(filename).read_text(encoding="utf-8"))
        self.keyboard_canvas.delete("all")
        self.key_shapes.clear()
        scale = 45
        for key in keys:
            key_id = key["id"]
            x1 = 14 + key["x"] * scale
            y1 = 12 + key["y"] * scale
            x2 = x1 + key["width"] * scale - 3
            y2 = y1 + key["height"] * scale - 3
            tag = f"key-{key_id}"
            shape = self.keyboard_canvas.create_rectangle(
                x1, y1, x2, y2, fill="#1d2937", outline="#43556b", width=1,
                tags=(tag,)
            )
            label = "Esc" if key_id == 1 else f"{key_id:X}"
            self.keyboard_canvas.create_text(
                (x1 + x2) / 2, (y1 + y2) / 2,
                text=label, fill="#d8e1ef", font=("Segoe UI", 8), tags=(tag,)
            )
            self.keyboard_canvas.tag_bind(
                tag, "<Button-1>", lambda _event, selected=key_id: self.select_key(selected)
            )
            self.key_shapes[key_id] = shape

    def select_key(self, key_id: int) -> None:
        if not self.transport:
            return
        try:
            value = get_key_travel(self.transport, key_id)
            rapid = get_rapid_trigger(self.transport, key_id)
        except (OSError, ValueError, TimeoutError) as exc:
            messagebox.showerror("Leitura da tecla", str(exc), parent=self)
            return
        if self.selected_key_id in self.key_shapes:
            self.keyboard_canvas.itemconfigure(
                self.key_shapes[self.selected_key_id], fill="#1d2937", outline="#43556b"
            )
        self.selected_key_id = key_id
        self.keyboard_canvas.itemconfigure(
            self.key_shapes[key_id], fill="#2b4632", outline="#b8f46b"
        )
        self.selected_text.set(f"Tecla {key_id:X}")
        self.travel_text.set(f"{value / 100:.2f}")
        self.travel_spin.configure(state="normal")
        self.save_button.configure(state="normal")
        self.rapid_enabled.set(rapid.enabled)
        self.rapid_press_text.set(f"{rapid.press / 100:.2f}")
        self.rapid_release_text.set(f"{rapid.release / 100:.2f}")
        self.rapid_toggle.configure(state="normal")
        self.rapid_press_spin.configure(state="normal")
        self.rapid_release_spin.configure(state="normal")
        self.rapid_save_button.configure(state="normal")
        self.status.set(f"Tecla {key_id:X}: {value / 100:.2f} mm.")

    def save_travel(self) -> None:
        if not self.transport or self.selected_key_id is None:
            return
        try:
            hundredths = int(Decimal(self.travel_text.get().replace(",", ".")) * 100)
            actual = set_key_travel(self.transport, self.selected_key_id, hundredths)
        except (InvalidOperation, OSError, ValueError, TimeoutError) as exc:
            messagebox.showerror("Aplicar acionamento", str(exc), parent=self)
            return
        self.travel_text.set(f"{actual / 100:.2f}")
        self.status.set(f"Tecla {self.selected_key_id:X} salva e verificada em {actual / 100:.2f} mm.")

    def save_rapid(self) -> None:
        if not self.transport or self.selected_key_id is None:
            return
        try:
            setting = RapidTrigger(
                enabled=self.rapid_enabled.get(),
                press=int(Decimal(self.rapid_press_text.get().replace(",", ".")) * 100),
                release=int(Decimal(self.rapid_release_text.get().replace(",", ".")) * 100),
            )
            actual = set_rapid_trigger(self.transport, self.selected_key_id, setting)
        except (InvalidOperation, OSError, ValueError, TimeoutError) as exc:
            messagebox.showerror("Aplicar Rapid Trigger", str(exc), parent=self)
            return
        self.status.set(
            f"Rapid Trigger da tecla {self.selected_key_id:X} salvo e verificado: "
            f"{'ligado' if actual.enabled else 'desligado'}."
        )

    def toggle_monitor(self) -> None:
        self.monitoring = not self.monitoring
        self.monitor_button.configure(text="Parar monitor" if self.monitoring else "Iniciar monitor")
        self.status.set("Monitorando relatórios recebidos…" if self.monitoring else "Monitor pausado.")

    def _poll(self) -> None:
        if self.transport and self.monitoring:
            try:
                for _ in range(20):
                    report = self.transport.read()
                    if not report:
                        break
                    stamp = datetime.now().strftime("%H:%M:%S.%f")[:-3]
                    self._append_log(f"{stamp}  {report.hex(' ')}\n")
            except OSError as exc:
                self.status.set(f"Conexão perdida: {exc}")
                self._disconnect()
        self.after(20, self._poll)

    def _append_log(self, line: str) -> None:
        self.log.configure(state="normal")
        self.log.insert("end", line)
        self.log.see("end")
        self.log.configure(state="disabled")

    def _disconnect(self) -> None:
        self.monitoring = False
        if self.transport:
            self.transport.close()
            self.transport = None
        self.monitor_button.configure(text="Iniciar monitor", state="disabled")
        self.connect_button.configure(text="Conectar")
        self.travel_spin.configure(state="disabled")
        self.save_button.configure(state="disabled")
        self.rapid_toggle.configure(state="disabled")
        self.rapid_press_spin.configure(state="disabled")
        self.rapid_release_spin.configure(state="disabled")
        self.rapid_save_button.configure(state="disabled")
        self.selected_key_id = None
        self.status.set("Desconectado.")

    def _on_close(self) -> None:
        self._disconnect()
        self.destroy()


def main() -> None:
    App().mainloop()


if __name__ == "__main__":
    main()
