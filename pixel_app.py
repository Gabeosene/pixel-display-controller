"""
Pixel Display Controller
A simple window app for iPixel Color LED displays, built on pypixelcolor.

Run it with:
    .venv\\Scripts\\python.exe pixel_app.py
"""

import asyncio
import logging
import os
import queue
import tempfile
import threading
import tkinter as tk
from tkinter import colorchooser, filedialog, messagebox, scrolledtext, ttk

from PIL import Image, ImageTk

from pypixelcolor import AsyncClient, scan_devices

try:  # lets the image tab open iPhone .heic photos too
    from pillow_heif import register_heif_opener
    register_heif_opener()
except Exception:
    pass

ANIMATIONS = ["static", "scroll_left", "scroll_right", "scroll_up",
              "scroll_down", "blink", "fade", "snowflake"]
IMAGE_TYPES = [("Images", "*.png *.gif *.jpg *.jpeg *.webp *.bmp *.tiff *.heic *.heif"),
               ("All files", "*.*")]


# --------------------------------------------------------------------------
# Background Bluetooth worker
# --------------------------------------------------------------------------
class BleWorker:
    """Runs all Bluetooth work on one background asyncio loop, one job at a time,
    so the window never freezes and commands never overlap."""

    def __init__(self):
        self.loop = asyncio.new_event_loop()
        self._lock = None
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        asyncio.set_event_loop(self.loop)
        self.loop.run_forever()

    async def _serial(self, job):
        if self._lock is None:
            self._lock = asyncio.Lock()
        async with self._lock:
            return await job()

    def submit(self, job):
        """job: a no-argument function returning a coroutine."""
        return asyncio.run_coroutine_threadsafe(self._serial(job), self.loop)

    def stop(self):
        self.loop.call_soon_threadsafe(self.loop.stop)


class QueueLogHandler(logging.Handler):
    def __init__(self, events):
        super().__init__()
        self.events = events

    def emit(self, record):
        self.events.put(("log", record.levelno, self.format(record)))


# --------------------------------------------------------------------------
# Small widgets
# --------------------------------------------------------------------------
class ColorSwatch(tk.Label):
    """A clickable colour square that opens the colour picker."""

    def __init__(self, master, initial="#ffffff", on_change=None):
        super().__init__(master, width=4, relief="ridge", bd=2, cursor="hand2", bg=initial)
        self.color = initial
        self.on_change = on_change
        self.bind("<Button-1>", self._pick)

    def _pick(self, _event=None):
        _rgb, hex_color = colorchooser.askcolor(self.color, title="Choose a colour")
        if hex_color:
            self.set(hex_color)

    def set(self, hex_color):
        self.color = hex_color
        self.configure(bg=hex_color)
        if self.on_change:
            self.on_change(hex_color)

    @property
    def hex(self):
        """Colour without '#', the format pypixelcolor expects."""
        return self.color.lstrip("#").lower()


# --------------------------------------------------------------------------
# Main application
# --------------------------------------------------------------------------
class PixelApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Pixel Display Controller")
        s = root.winfo_fpixels("1i") / 96  # display scale factor
        self.root.geometry(f"{int(860 * s)}x{int(740 * s)}")
        self.root.minsize(int(760 * s), int(620 * s))

        self.worker = BleWorker()
        self.events = queue.Queue()
        self.client = None
        self.device_addresses = {}
        self.pending_jobs = 0

        handler = QueueLogHandler(self.events)
        handler.setFormatter(logging.Formatter("%(message)s"))
        lib_logger = logging.getLogger("pypixelcolor")
        lib_logger.addHandler(handler)
        lib_logger.setLevel(logging.INFO)

        style = ttk.Style()
        if "vista" in style.theme_names():
            style.theme_use("vista")
        style.configure("Big.TButton", padding=(14, 6))

        self._build_device_bar()
        self._build_tabs()
        self._build_log()

        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.root.after(100, self._poll_events)
        self.log("Welcome! Turn your display on, click 'Scan', pick it, then 'Connect'.")

    # ---------------- layout ----------------
    def _build_device_bar(self):
        bar = ttk.LabelFrame(self.root, text="Device", padding=8)
        bar.pack(fill="x", padx=10, pady=(10, 5))

        ttk.Button(bar, text="Scan", command=self.scan).pack(side="left")
        self.device_var = tk.StringVar()
        self.device_combo = ttk.Combobox(bar, textvariable=self.device_var, width=40)
        self.device_combo.pack(side="left", padx=6)
        self.connect_btn = ttk.Button(bar, text="Connect", command=self.connect)
        self.connect_btn.pack(side="left")
        self.disconnect_btn = ttk.Button(bar, text="Disconnect", command=self.disconnect,
                                         state="disabled")
        self.disconnect_btn.pack(side="left", padx=(6, 0))

        self.status_var = tk.StringVar(value="Not connected")
        self.status_label = ttk.Label(bar, textvariable=self.status_var, foreground="#a33")
        self.status_label.pack(side="left", padx=12)
        self.progress = ttk.Progressbar(bar, mode="determinate", length=90)
        self.progress.pack(side="right")

    def _build_tabs(self):
        nb = ttk.Notebook(self.root)
        nb.pack(fill="both", expand=True, padx=10, pady=5)
        for title, builder in [("Text", self._tab_text), ("Image", self._tab_image),
                               ("Draw", self._tab_draw), ("Clock", self._tab_clock),
                               ("Settings", self._tab_settings), ("Slots", self._tab_slots),
                               ("Extras", self._tab_extras)]:
            frame = ttk.Frame(nb, padding=12)
            nb.add(frame, text=f"  {title}  ")
            builder(frame)

    def _build_log(self):
        frame = ttk.LabelFrame(self.root, text="Activity", padding=4)
        frame.pack(fill="x", padx=10, pady=(0, 10))
        self.log_box = scrolledtext.ScrolledText(frame, height=7, state="disabled",
                                                 font=("Consolas", 9))
        self.log_box.pack(fill="both", expand=True)
        self.log_box.tag_configure("error", foreground="#c00")
        self.log_box.tag_configure("ok", foreground="#070")

    # ---------------- tabs ----------------
    def _tab_text(self, f):
        ttk.Label(f, text="Message:").grid(row=0, column=0, sticky="w")
        self.text_var = tk.StringVar(value="Hello!")
        entry = ttk.Entry(f, textvariable=self.text_var, width=60, font=("Segoe UI", 11))
        entry.grid(row=0, column=1, columnspan=4, sticky="we", pady=4)
        entry.bind("<Return>", lambda _e: self.send_text())
        ttk.Label(f, text="Tip: emoji work, and you can colour parts like "
                          "[#ff0000]red[/] normal", foreground="#666"
                  ).grid(row=1, column=1, columnspan=4, sticky="w")

        ttk.Label(f, text="Text colour:").grid(row=2, column=0, sticky="w", pady=8)
        self.text_color = ColorSwatch(f, "#ffffff")
        self.text_color.grid(row=2, column=1, sticky="w")

        self.use_bg = tk.BooleanVar(value=False)
        ttk.Checkbutton(f, text="Background colour:", variable=self.use_bg
                        ).grid(row=2, column=2, sticky="e")
        self.bg_color = ColorSwatch(f, "#000044")
        self.bg_color.grid(row=2, column=3, sticky="w", padx=6)

        ttk.Label(f, text="Animation:").grid(row=3, column=0, sticky="w", pady=4)
        self.anim_var = tk.StringVar(value="scroll_left")
        ttk.Combobox(f, textvariable=self.anim_var, values=ANIMATIONS, state="readonly",
                     width=16).grid(row=3, column=1, sticky="w")

        ttk.Label(f, text="Speed:").grid(row=4, column=0, sticky="w", pady=4)
        self.speed_var = tk.IntVar(value=80)
        self._labeled_scale(f, self.speed_var, 0, 100).grid(row=4, column=1, columnspan=3,
                                                            sticky="w")

        ttk.Label(f, text="Rainbow effect:").grid(row=5, column=0, sticky="w", pady=4)
        self.rainbow_var = tk.IntVar(value=0)
        ttk.Spinbox(f, from_=0, to=9, textvariable=self.rainbow_var, width=5
                    ).grid(row=5, column=1, sticky="w")
        ttk.Label(f, text="(0 = off, 1–9 = styles)", foreground="#666"
                  ).grid(row=5, column=2, sticky="w")

        ttk.Label(f, text="Save to slot:").grid(row=6, column=0, sticky="w", pady=4)
        self.text_slot = tk.IntVar(value=0)
        ttk.Spinbox(f, from_=0, to=10, textvariable=self.text_slot, width=5
                    ).grid(row=6, column=1, sticky="w")
        ttk.Label(f, text="(0 = just show it, 1–10 = also save it)", foreground="#666"
                  ).grid(row=6, column=2, columnspan=2, sticky="w")

        ttk.Button(f, text="Send text", style="Big.TButton", command=self.send_text
                   ).grid(row=7, column=1, sticky="w", pady=14)
        f.columnconfigure(4, weight=1)

    def _tab_image(self, f):
        self.image_path = tk.StringVar()
        top = ttk.Frame(f)
        top.pack(fill="x")
        ttk.Button(top, text="Choose image or GIF…", command=self.choose_image).pack(side="left")
        ttk.Label(top, textvariable=self.image_path, foreground="#444").pack(side="left", padx=8)

        self.preview = ttk.Label(f, text="No image chosen", anchor="center",
                                 relief="sunken", width=40)
        self.preview.pack(pady=10, ipady=10)

        opts = ttk.Frame(f)
        opts.pack()
        self.resize_var = tk.StringVar(value="fit")
        ttk.Label(opts, text="Resize:").pack(side="left")
        ttk.Radiobutton(opts, text="Fit (show whole image)", value="fit",
                        variable=self.resize_var).pack(side="left", padx=4)
        ttk.Radiobutton(opts, text="Crop (fill the screen)", value="crop",
                        variable=self.resize_var).pack(side="left", padx=4)
        ttk.Label(opts, text="   Save to slot:").pack(side="left")
        self.image_slot = tk.IntVar(value=0)
        ttk.Spinbox(opts, from_=0, to=10, textvariable=self.image_slot, width=5).pack(side="left")

        ttk.Button(f, text="Send image", style="Big.TButton", command=self.send_image
                   ).pack(pady=14)

    def _tab_draw(self, f):
        tools = ttk.Frame(f)
        tools.pack(fill="x")
        ttk.Label(tools, text="Brush:").pack(side="left")
        self.brush = ColorSwatch(tools, "#ff0000")
        self.brush.pack(side="left", padx=4)
        quick = ["#ff0000", "#ff8800", "#ffff00", "#00ff00", "#00ffff",
                 "#0066ff", "#aa00ff", "#ff00aa", "#ffffff"]
        for c in quick:
            sw = tk.Label(tools, bg=c, width=2, relief="raised", cursor="hand2")
            sw.pack(side="left", padx=1)
            sw.bind("<Button-1>", lambda _e, c=c: self.brush.set(c))
        ttk.Button(tools, text="Fill", command=self.fill_canvas).pack(side="left", padx=(10, 2))
        ttk.Button(tools, text="Clear", command=self.clear_canvas).pack(side="left", padx=2)

        size = ttk.Frame(tools)
        size.pack(side="right")
        self.grid_w = tk.IntVar(value=32)
        self.grid_h = tk.IntVar(value=32)
        ttk.Label(size, text="Size:").pack(side="left")
        ttk.Spinbox(size, from_=8, to=448, textvariable=self.grid_w, width=4).pack(side="left")
        ttk.Label(size, text="×").pack(side="left")
        ttk.Spinbox(size, from_=8, to=64, textvariable=self.grid_h, width=4).pack(side="left")
        ttk.Button(size, text="Apply", command=self.new_canvas).pack(side="left", padx=4)

        ttk.Label(f, text="Left-click / drag to paint, right-click to erase. "
                          "The size is set to your display's size when you connect.",
                  foreground="#666").pack(anchor="w", pady=(6, 2))
        self.canvas = tk.Canvas(f, bg="#111", highlightthickness=0)
        self.canvas.pack(pady=4)
        for ev in ("<Button-1>", "<B1-Motion>"):
            self.canvas.bind(ev, lambda e: self.paint(e, self.brush.color))
        for ev in ("<Button-3>", "<B3-Motion>"):
            self.canvas.bind(ev, lambda e: self.paint(e, None))

        bottom = ttk.Frame(f)
        bottom.pack(pady=6)
        ttk.Button(bottom, text="Send drawing", style="Big.TButton",
                   command=self.send_drawing).pack(side="left")
        ttk.Button(bottom, text="Save as PNG…", style="Big.TButton",
                   command=self.save_drawing).pack(side="left", padx=8)
        self.new_canvas()

    def _tab_clock(self, f):
        ttk.Label(f, text="Clock style (0–8):").grid(row=0, column=0, sticky="w", pady=4)
        self.clock_style = tk.IntVar(value=1)
        ttk.Spinbox(f, from_=0, to=8, textvariable=self.clock_style, width=5
                    ).grid(row=0, column=1, sticky="w")
        self.clock_24 = tk.BooleanVar(value=True)
        ttk.Checkbutton(f, text="24-hour format", variable=self.clock_24
                        ).grid(row=1, column=0, columnspan=2, sticky="w", pady=4)
        self.clock_date = tk.BooleanVar(value=True)
        ttk.Checkbutton(f, text="Show date", variable=self.clock_date
                        ).grid(row=2, column=0, columnspan=2, sticky="w", pady=4)
        ttk.Button(f, text="Show clock", style="Big.TButton", command=self.show_clock
                   ).grid(row=3, column=0, sticky="w", pady=12)
        ttk.Button(f, text="Sync time from this PC", command=self.sync_time
                   ).grid(row=3, column=1, sticky="w", padx=8)
        ttk.Label(f, text="Try different style numbers to find the one you like.",
                  foreground="#666").grid(row=4, column=0, columnspan=3, sticky="w")

    def _tab_settings(self, f):
        ttk.Label(f, text="Brightness:").grid(row=0, column=0, sticky="w", pady=6)
        self.brightness = tk.IntVar(value=50)
        self._labeled_scale(f, self.brightness, 0, 100).grid(row=0, column=1, sticky="w")
        ttk.Button(f, text="Set brightness", command=self.set_brightness
                   ).grid(row=0, column=2, padx=8)

        ttk.Label(f, text="Power:").grid(row=1, column=0, sticky="w", pady=6)
        pw = ttk.Frame(f)
        pw.grid(row=1, column=1, sticky="w")
        ttk.Button(pw, text="Turn on", command=lambda: self.set_power(True)).pack(side="left")
        ttk.Button(pw, text="Turn off", command=lambda: self.set_power(False)
                   ).pack(side="left", padx=6)

        ttk.Label(f, text="Rotation:").grid(row=2, column=0, sticky="w", pady=6)
        self.orientation = tk.IntVar(value=0)
        rot = ttk.Frame(f)
        rot.grid(row=2, column=1, sticky="w")
        for i in range(4):
            ttk.Radiobutton(rot, text=str(i), value=i, variable=self.orientation
                            ).pack(side="left", padx=4)
        ttk.Button(f, text="Set rotation", command=self.set_orientation
                   ).grid(row=2, column=2, padx=8)

        ttk.Button(f, text="Show device info", command=self.show_info
                   ).grid(row=3, column=0, sticky="w", pady=16)

    def _tab_slots(self, f):
        ttk.Label(f, text="Text and images you saved to a slot (1–10) can be shown again here."
                  ).grid(row=0, column=0, columnspan=4, sticky="w", pady=(0, 10))
        ttk.Label(f, text="Slot:").grid(row=1, column=0, sticky="w")
        self.slot_var = tk.IntVar(value=1)
        ttk.Spinbox(f, from_=1, to=10, textvariable=self.slot_var, width=5
                    ).grid(row=1, column=1, sticky="w", padx=4)
        ttk.Button(f, text="Show slot", command=self.show_slot).grid(row=1, column=2, padx=4)
        ttk.Button(f, text="Delete slot", command=self.delete_slot).grid(row=1, column=3, padx=4)

    def _tab_extras(self, f):
        sb = ttk.LabelFrame(f, text="Scoreboard", padding=8)
        sb.pack(fill="x", pady=(0, 10))
        self.score1 = tk.IntVar(value=0)
        self.score2 = tk.IntVar(value=0)
        ttk.Label(sb, text="Player 1:").pack(side="left")
        ttk.Spinbox(sb, from_=0, to=99, textvariable=self.score1, width=4).pack(side="left", padx=4)
        ttk.Label(sb, text="Player 2:").pack(side="left", padx=(10, 0))
        ttk.Spinbox(sb, from_=0, to=99, textvariable=self.score2, width=4).pack(side="left", padx=4)
        ttk.Button(sb, text="Show scores", command=self.set_scores).pack(side="left", padx=10)

        tm = ttk.LabelFrame(f, text="Stopwatch / timer", padding=8)
        tm.pack(fill="x")
        for action in ("start", "pause", "stop"):
            ttk.Button(tm, text=action.capitalize(),
                       command=lambda a=action: self.set_timer(a)).pack(side="left", padx=4)

    def _labeled_scale(self, master, var, lo, hi):
        box = ttk.Frame(master)
        ttk.Scale(box, from_=lo, to=hi, variable=var, length=220,
                  command=lambda v: var.set(int(float(v)))).pack(side="left")
        ttk.Label(box, textvariable=var, width=4).pack(side="left", padx=6)
        return box

    # ---------------- job plumbing ----------------
    def log(self, msg, tag=None):
        self.log_box.configure(state="normal")
        self.log_box.insert("end", msg + "\n", tag)
        self.log_box.see("end")
        self.log_box.configure(state="disabled")

    def run_job(self, label, job, on_success=None):
        """Run a Bluetooth coroutine in the background; report back on the UI thread."""
        self.log(f"{label}…")
        self.pending_jobs += 1
        self.progress.configure(mode="indeterminate")
        self.progress.start(12)
        future = self.worker.submit(job)
        future.add_done_callback(lambda fut: self.events.put(("done", label, fut, on_success)))

    def _poll_events(self):
        try:
            while True:
                ev = self.events.get_nowait()
                if ev[0] == "log":
                    _, level, msg = ev
                    self.log("  " + msg, "error" if level >= logging.WARNING else None)
                else:
                    self._finish_job(*ev[1:])
        except queue.Empty:
            pass
        self.root.after(100, self._poll_events)

    def _finish_job(self, label, fut, on_success):
        self.pending_jobs -= 1
        if self.pending_jobs <= 0:
            self.pending_jobs = 0
            self.progress.stop()
            self.progress.configure(mode="determinate", value=0)
        err = fut.exception()
        if err:
            self.log(f"✗ {label} failed: {err}", "error")
            return
        self.log(f"✓ {label} done", "ok")
        if on_success:
            on_success(fut.result())

    def need_client(self):
        if self.client is None:
            messagebox.showinfo("Not connected", "Connect to your display first "
                                "(Scan → pick it → Connect).")
            return None
        return self.client

    def command(self, label, method, *args, **kwargs):
        """Send one pypixelcolor command, e.g. command('Brightness', 'set_brightness', 50)."""
        client = self.need_client()
        if client:
            self.run_job(label, lambda: getattr(client, method)(*args, **kwargs))

    @staticmethod
    def safe_int(var, default=0):
        try:
            return int(var.get())
        except (tk.TclError, ValueError):
            return default

    # ---------------- connection ----------------
    def scan(self):
        def found(devices):
            self.device_addresses = {f"{d.name}  ({d.address})": d.address for d in devices}
            names = list(self.device_addresses)
            self.device_combo["values"] = names
            if names:
                self.device_var.set(names[0])
                self.log(f"Found {len(names)} display(s). Pick one and click Connect.")
            else:
                self.log("No displays found. Is it switched on, and the phone app closed?",
                         "error")
        self.run_job("Scanning for displays (5 s)", lambda: scan_devices(timeout=5.0), found)

    def connect(self):
        choice = self.device_var.get().strip()
        address = self.device_addresses.get(choice, choice)
        if "(" in address and address.endswith(")"):
            address = address[address.rfind("(") + 1:-1]
        if not address:
            messagebox.showinfo("No device", "Click Scan first, or type the device address.")
            return

        async def do_connect():
            client = AsyncClient(address)
            await client.connect()
            return client

        def connected(client):
            self.client = client
            info = client.get_device_info()
            self.status_var.set(f"Connected · {info.width}×{info.height} display")
            self.status_label.configure(foreground="#070")
            self.connect_btn.configure(state="disabled")
            self.disconnect_btn.configure(state="normal")
            self.log(f"Device info: {info}")
            self.grid_w.set(info.width)
            self.grid_h.set(info.height)
            self.new_canvas()

        self.run_job(f"Connecting to {address}", do_connect, connected)

    def disconnect(self):
        client, self.client = self.client, None
        self.status_var.set("Not connected")
        self.status_label.configure(foreground="#a33")
        self.connect_btn.configure(state="normal")
        self.disconnect_btn.configure(state="disabled")
        if client:
            self.run_job("Disconnecting", client.disconnect)

    def on_close(self):
        if self.client:
            try:
                self.worker.submit(self.client.disconnect).result(timeout=5)
            except Exception:
                pass
        self.worker.stop()
        self.root.destroy()

    # ---------------- actions ----------------
    def send_text(self):
        text = self.text_var.get()
        if not text.strip():
            return
        self.command("Sending text", "send_text", text,
                     color=self.text_color.hex,
                     bg_color=self.bg_color.hex if self.use_bg.get() else None,
                     animation=self.anim_var.get(),
                     speed=self.safe_int(self.speed_var, 80),
                     rainbow_mode=self.safe_int(self.rainbow_var),
                     save_slot=self.safe_int(self.text_slot))

    def choose_image(self):
        path = filedialog.askopenfilename(title="Choose an image", filetypes=IMAGE_TYPES)
        if not path:
            return
        self.image_path.set(path)
        try:
            img = Image.open(path)
            img.seek(0)
            img = img.convert("RGB")
            scale = min(320 / img.width, 220 / img.height)
            size = (max(1, int(img.width * scale)), max(1, int(img.height * scale)))
            resample = Image.NEAREST if scale > 1 else Image.LANCZOS  # keep pixel art crisp
            self._preview_img = ImageTk.PhotoImage(img.resize(size, resample))
            self.preview.configure(image=self._preview_img, text="")
        except Exception as e:
            self.preview.configure(image="", text=f"Can't preview this file:\n{e}")

    def send_image(self):
        path = self.image_path.get()
        if not path:
            messagebox.showinfo("No image", "Choose an image first.")
            return
        self.command("Sending image", "send_image", path,
                     resize_method=self.resize_var.get(),
                     save_slot=self.safe_int(self.image_slot))

    # drawing
    def new_canvas(self):
        w = max(1, self.safe_int(self.grid_w, 32))
        h = max(1, self.safe_int(self.grid_h, 32))
        self.pixels = [[None] * w for _ in range(h)]
        scale = self.root.winfo_fpixels("1i") / 96
        self.cell = max(3, int(min(28 * scale, 780 * scale / w, 360 * scale / h)))
        self.canvas.configure(width=w * self.cell, height=h * self.cell)
        self.canvas.delete("all")
        self.rects = [[self.canvas.create_rectangle(
            x * self.cell, y * self.cell, (x + 1) * self.cell, (y + 1) * self.cell,
            fill="#000", outline="#222") for x in range(w)] for y in range(h)]

    def paint(self, event, color):
        x, y = event.x // self.cell, event.y // self.cell
        if 0 <= y < len(self.pixels) and 0 <= x < len(self.pixels[0]):
            self.pixels[y][x] = color
            self.canvas.itemconfigure(self.rects[y][x], fill=color or "#000")

    def fill_canvas(self):
        for y, row in enumerate(self.pixels):
            for x in range(len(row)):
                row[x] = self.brush.color
                self.canvas.itemconfigure(self.rects[y][x], fill=self.brush.color)

    def clear_canvas(self):
        self.new_canvas()

    def drawing_image(self):
        h, w = len(self.pixels), len(self.pixels[0])
        img = Image.new("RGB", (w, h), "black")
        for y, row in enumerate(self.pixels):
            for x, c in enumerate(row):
                if c:
                    img.putpixel((x, y), tuple(int(c[i:i + 2], 16) for i in (1, 3, 5)))
        return img

    def send_drawing(self):
        client = self.need_client()
        if not client:
            return
        fd, path = tempfile.mkstemp(suffix=".png", prefix="pixel_drawing_")
        os.close(fd)
        self.drawing_image().save(path)

        async def job():
            try:
                return await client.send_image(path, resize_method="fit")
            finally:
                os.remove(path)
        self.run_job("Sending drawing", job)

    def save_drawing(self):
        path = filedialog.asksaveasfilename(defaultextension=".png",
                                            filetypes=[("PNG image", "*.png")])
        if path:
            self.drawing_image().save(path)
            self.log(f"Saved drawing to {path}", "ok")

    # clock & settings
    def show_clock(self):
        self.command("Showing clock", "set_clock_mode",
                     style=self.safe_int(self.clock_style, 1),
                     show_date=self.clock_date.get(), format_24=self.clock_24.get())

    def sync_time(self):
        self.command("Syncing time", "set_time")

    def set_brightness(self):
        self.command(f"Brightness {self.brightness.get()}%", "set_brightness",
                     self.safe_int(self.brightness, 50))

    def set_power(self, on):
        self.command("Turning on" if on else "Turning off", "set_power", on)

    def set_orientation(self):
        self.command("Setting rotation", "set_orientation", self.orientation.get())

    def show_info(self):
        client = self.need_client()
        if client:
            info = client.get_device_info()
            messagebox.showinfo("Device info", str(info))

    def show_slot(self):
        self.command(f"Showing slot {self.slot_var.get()}", "show_slot",
                     self.safe_int(self.slot_var, 1))

    def delete_slot(self):
        n = self.safe_int(self.slot_var, 1)
        if self.need_client() and messagebox.askyesno("Delete slot",
                                                      f"Delete what's saved in slot {n}?"):
            self.command(f"Deleting slot {n}", "delete", n)

    def set_scores(self):
        self.command("Showing scores", "set_scores",
                     self.safe_int(self.score1), self.safe_int(self.score2))

    def set_timer(self, action):
        self.command(f"Timer {action}", "set_timer", action)


def make_dpi_aware():
    """Sharp text on Windows displays with scaling (125%, 150%…)."""
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass


def main():
    make_dpi_aware()
    root = tk.Tk()
    PixelApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
