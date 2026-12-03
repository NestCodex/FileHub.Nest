import collections
import ctypes
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
import tkinter as tk
import urllib.request
import webbrowser
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, simpledialog

# Pillow, pypdf и openpyxl импортируются только при конвертации (экономия памяти)
from pynput import keyboard

APP_NAME = "FileHub.Nest"
FONT = "Segoe UI"  # на Windows 11 заменяется на Segoe UI Variable, если он есть
# Сюда второй запуск (из меню Проводника) записывает путь к файлу для работающей копии
INBOX = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / APP_NAME / "open.txt"

# ---------- НАСТРОЙКИ ----------
HOTKEY_VK = 0x58          # клавиша X
REQUIRE_CTRL = True    # Ctrl (вместе с Shift получается Ctrl+Shift+X)
REQUIRE_ALT = False    # True = добавить Alt (Ctrl+Alt+X)
REQUIRE_SHIFT = True   # True = добавить Shift (Ctrl+Shift+X)
# --------------------------------

IMAGES = {"png", "jpg", "jpeg", "webp", "bmp", "gif", "tiff", "tif", "ico"}
TABLES = {"csv", "xlsx", "json"}
AUDIO = {"mp3", "wav", "flac", "ogg", "m4a", "aac"}
VIDEO = {"mp4", "mkv", "avi", "mov", "webm"}
TEXT = {"txt", "md", "html", "docx", "odt", "rtf", "epub", "tex"}

events: "queue.Queue[str]" = queue.Queue()
held: set = set()
MODS_CTRL = {keyboard.Key.ctrl_l, keyboard.Key.ctrl_r}
MODS_ALT = {keyboard.Key.alt_l, keyboard.Key.alt_r, keyboard.Key.alt_gr}
MODS_SHIFT = {keyboard.Key.shift_l, keyboard.Key.shift_r}


def _modifiers_ok() -> bool:
    if REQUIRE_CTRL and not (held & MODS_CTRL):
        return False
    if REQUIRE_ALT and not (held & MODS_ALT):
        return False
    if REQUIRE_SHIFT and not (held & MODS_SHIFT):
        return False
    return True

hotkey_down = False  # защита от автоповтора, пока клавиша зажата


def on_press(key):
    global hotkey_down
    held.add(key)
    if isinstance(key, keyboard.KeyCode) and key.vk == HOTKEY_VK:
        if hotkey_down:
            return
        hotkey_down = True
        if not _modifiers_ok():
            return
        events.put("show")


def on_release(key):
    global hotkey_down
    held.discard(key)
    if isinstance(key, keyboard.KeyCode) and key.vk == HOTKEY_VK:
        hotkey_down = False


# ---------- ФОРМАТЫ ----------
def targets_for(ext: str) -> list[str]:
    if ext in IMAGES:
        return sorted((IMAGES | {"pdf"}) - {ext})
    if ext in TABLES:
        return sorted(TABLES - {ext})
    if ext == "pdf":
        return ["txt"]
    if ext in VIDEO:
        # из видео можно сделать другое видео, gif или вытащить звук
        return sorted((VIDEO | AUDIO | {"gif"}) - {ext})
    if ext in AUDIO:
        return sorted(AUDIO - {ext})
    if ext in TEXT:
        return sorted(TEXT - {ext})
    return []


def convert_image(src: Path, dst: Path):
    from PIL import Image
    with Image.open(src) as im:
        if dst.suffix.lower() in (".jpg", ".jpeg", ".pdf") and im.mode not in ("RGB", "L"):
            im = im.convert("RGB")
        im.save(dst)


def read_table(src: Path) -> list[dict]:
    """Читает таблицу в список строк. Без pandas — экономим сотни мегабайт."""
    ext = src.suffix.lower()
    if ext == ".csv":
        import csv
        with open(src, newline="", encoding="utf-8-sig") as f:
            return list(csv.DictReader(f))
    if ext == ".json":
        import json
        with open(src, encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, list) or not all(isinstance(r, dict) for r in data):
            raise ValueError("JSON должен быть списком объектов")
        return data
    if ext == ".xlsx":
        from openpyxl import load_workbook
        wb = load_workbook(src, read_only=True, data_only=True)
        rows = list(wb.active.iter_rows(values_only=True))
        wb.close()
        if not rows:
            return []
        headers = [str(h) if h is not None else f"col{i + 1}" for i, h in enumerate(rows[0])]
        return [dict(zip(headers, r)) for r in rows[1:]]
    raise ValueError(f"неизвестный формат таблицы: {ext}")


def write_table(rows: list[dict], dst: Path):
    headers: list[str] = []
    for r in rows:
        for k in r:
            if k not in headers:
                headers.append(k)
    ext = dst.suffix.lower()
    if ext == ".csv":
        import csv
        with open(dst, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=headers)
            w.writeheader()
            w.writerows(rows)
    elif ext == ".json":
        import json
        with open(dst, "w", encoding="utf-8") as f:
            json.dump(rows, f, ensure_ascii=False, indent=2, default=str)
    elif ext == ".xlsx":
        from openpyxl import Workbook
        wb = Workbook()
        ws = wb.active
        ws.append(headers)
        for r in rows:
            ws.append([r.get(h) for h in headers])
        wb.save(dst)


def pdf_to_txt(src: Path, dst: Path):
    from pypdf import PdfReader
    text = "\n\n".join(page.extract_text() or "" for page in PdfReader(str(src)).pages)
    dst.write_text(text, encoding="utf-8")


TOOLS_DIR = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / APP_NAME / "tools"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # без чёрного окна консоли


def find_tool(name: str) -> str | None:
    """Ищем программу в PATH, в папке установки и в стандартной папке pandoc.
    PATH после установки обновляется только в новых сеансах Windows."""
    found = shutil.which(name)
    if found:
        return found
    exe = name + ".exe"
    for p in TOOLS_DIR.rglob(exe):
        return str(p)
    pf = Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
    for p in [pf / "Pandoc" / exe]:
        if p.exists():
            return str(p)
    return None


def run_tool(cmd: list[str]):
    r = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, creationflags=NO_WINDOW)
    if r.returncode != 0:
        msg = r.stderr.decode("utf-8", "replace").strip()
        raise RuntimeError(msg[-300:] or f"код ошибки {r.returncode}")


DURATION_RE = re.compile(r"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)")
ERROR_RE = re.compile(r"error|invalid|no such|failed|unable", re.I)


def ffmpeg(src: Path, dst: Path, progress=None):
    """Запускает ffmpeg без окна. progress(pct) вызывается при изменении процента."""
    exe = find_tool("ffmpeg")
    if not exe:
        raise RuntimeError("ffmpeg не найден. Переустановите программу с галочкой «ffmpeg и pandoc»")
    cmd = [exe, "-y", "-hide_banner", "-loglevel", "info", "-nostats",
           "-progress", "pipe:1", "-i", str(src), str(dst)]
    p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, creationflags=NO_WINDOW)
    log = collections.deque(maxlen=60)
    duration = [0.0]  # длительность исходного файла, сек (ffmpeg печатает её в stderr)

    def read_log():
        # stderr читаем в отдельном потоке, иначе ffmpeg может зависнуть на полном буфере
        for raw in p.stderr:
            line = raw.decode("utf-8", "replace").strip()
            if line:
                log.append(line)
            if not duration[0]:
                m = DURATION_RE.search(line)
                if m:
                    h, mi, s = m.groups()
                    duration[0] = int(h) * 3600 + int(mi) * 60 + float(s)

    reader = threading.Thread(target=read_log, daemon=True)
    reader.start()
    last = -1
    for raw in p.stdout:
        line = raw.decode("utf-8", "replace").strip()
        if progress and duration[0] and line.startswith("out_time_us="):
            try:
                pct = int(int(line.split("=", 1)[1]) / 1_000_000 / duration[0] * 100)
            except ValueError:
                continue
            pct = min(99, pct)
            if pct >= 0 and pct != last:
                last = pct
                progress(pct)
    p.wait()
    reader.join(timeout=5)
    if p.returncode != 0:
        errors = [l for l in log if ERROR_RE.search(l)]
        msg = errors[-1] if errors else (log[-1] if log else "")
        raise RuntimeError(msg or f"код ошибки {p.returncode}")
    if progress:
        progress(100)


def pandoc(src: Path, dst: Path):
    exe = find_tool("pandoc")
    if not exe:
        raise RuntimeError("pandoc не найден. Переустановите программу с галочкой «ffmpeg и pandoc»")
    run_tool([exe, str(src), "-o", str(dst)])


def convert(src: Path, target: str, progress=None) -> Path:
    s = src.suffix.lower().lstrip(".")
    dst = src.with_suffix("." + target)
    if dst.exists():
        dst = src.with_name(f"{src.stem}_converted.{target}")

    if s in IMAGES and target in IMAGES | {"pdf"}:
        convert_image(src, dst)
    elif s in TABLES and target in TABLES:
        write_table(read_table(src), dst)
    elif s == "pdf" and target == "txt":
        pdf_to_txt(src, dst)
    elif s in VIDEO and target in VIDEO | AUDIO | {"gif"}:
        ffmpeg(src, dst, progress)
    elif s in AUDIO and target in AUDIO:
        ffmpeg(src, dst, progress)
    elif s in TEXT and target in TEXT:
        pandoc(src, dst)
    else:
        raise ValueError(f"Конвертация {s} → {target} не поддерживается")
    return dst


# ---------- ЦВЕТА (чёрная минималистичная тема) ----------
C = {
    "bg": "#000000",
    "line": "#1a1a1a",
    "item": "#0b0b0b",
    "item_active": "#1c1c1c",
    "text": "#ececec",
    "dim": "#6b6b6b",
    "accent": "#ffffff",
    "err": "#ff5c5c",
    "thumb": "#262626",
}
PALETTE = C  # AnimatedList использует те же ключи


def mix(c1: str, c2: str, t: float) -> str:
    """Смешивает два цвета #rrggbb: t=0 даёт c1, t=1 даёт c2."""
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    t = min(max(t, 0.0), 1.0)
    return "#%02x%02x%02x" % tuple(round(x + (y - x) * t) for x, y in zip(a, b))


def rounded_points(x1, y1, x2, y2, r):
    return [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
            x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
            x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]


# ---------- АНИМИРОВАННЫЙ СПИСОК ----------
class AnimatedList(tk.Frame):
    """Вертикальный список: масштаб при появлении в зоне видимости,
    затухание у краёв, навигация стрелками, выбор по Enter или клику."""

    PAD = 14          # внутренний отступ
    FADE = 50         # высота зоны затухания у верхнего и нижнего края, px
    ANIM_MS = 16      # шаг анимации, мс
    SCROLL_W = 8      # ширина полосы прокрутки, px
    MARGIN = 50       # отступ при авто-прокрутке к выбранному элементу

    def __init__(self, master, on_select=None, width=320, height=160,
                 item_h=32, gap=6, show_gradients=True,
                 enable_arrow_navigation=True, display_scrollbar=True,
                 initial_selected_index=-1):
        super().__init__(master, bg=C["bg"])
        self.on_select = on_select
        self.w, self.h = width, height
        self.item_h, self.gap = item_h, gap
        self.show_gradients = show_gradients
        self.display_scrollbar = display_scrollbar
        self.inner_w = width - 2 * self.PAD - (self.SCROLL_W + 4 if display_scrollbar else 0)

        self.items: list[str] = []
        self.scale: list[float] = []
        self.selected = initial_selected_index
        self.scroll_y = 0.0

        self.canvas = tk.Canvas(self, width=width, height=height,
                                bg=C["bg"], highlightthickness=0, cursor="hand2")
        self.canvas.pack()
        self.canvas.bind("<Motion>", self._on_motion)
        self.canvas.bind("<Button-1>", self._on_click)
        self.canvas.bind("<MouseWheel>", self._on_wheel)
        self.canvas.bind("<Button-4>", lambda e: self._scroll_by(-40))
        self.canvas.bind("<Button-5>", lambda e: self._scroll_by(40))

        if enable_arrow_navigation:
            top = self.winfo_toplevel()
            top.bind("<Up>", lambda e: self._move(-1))
            top.bind("<Down>", lambda e: self._move(1))
            top.bind("<Return>", lambda e: self._activate())

        self._tick()

    def set_items(self, items):
        self.items = list(items)
        self.scale = [0.7] * len(self.items)
        self.selected = 0 if self.items else -1
        self.scroll_y = 0.0
        self._draw()
        self.wake()

    def replay(self):
        """Заново проигрывает появление элементов (вырастают из 70%)."""
        self.scale = [0.7] * len(self.items)
        self.wake()

    def _content_h(self) -> float:
        return len(self.items) * (self.item_h + self.gap) + self.gap

    def _max_scroll(self) -> float:
        return max(0.0, self._content_h() - self.h)

    def _scroll_by(self, dy: float):
        self.scroll_y = min(max(self.scroll_y + dy, 0.0), self._max_scroll())
        self._draw()
        self.wake()

    def _ensure_visible(self, i: int):
        top = i * (self.item_h + self.gap) + self.gap
        bottom = top + self.item_h
        if top < self.scroll_y + self.MARGIN:
            self.scroll_y = max(top - self.MARGIN, 0.0)
        elif bottom > self.scroll_y + self.h - self.MARGIN:
            self.scroll_y = bottom - self.h + self.MARGIN
        self.scroll_y = min(max(self.scroll_y, 0.0), self._max_scroll())

    def _move(self, step: int):
        if not self.items:
            return
        self.selected = min(max(self.selected + step, 0), len(self.items) - 1)
        self._ensure_visible(self.selected)
        self._draw()
        self.wake()

    def _activate(self):
        if 0 <= self.selected < len(self.items) and self.on_select:
            self.on_select(self.items[self.selected], self.selected)

    def _index_at(self, y: float):
        cy = y + self.scroll_y - self.gap
        step = self.item_h + self.gap
        i = int(cy // step)
        if 0 <= i < len(self.items) and 0 <= cy - i * step < self.item_h:
            return i
        return None

    def _on_motion(self, e):
        i = self._index_at(e.y)
        if i is not None and i != self.selected:
            self.selected = i
            self._draw()
            self.wake()

    def _on_click(self, e):
        i = self._index_at(e.y)
        if i is not None:
            self.selected = i
            self._draw()
            self.wake()
            if self.on_select:
                self.on_select(self.items[i], i)

    def _on_wheel(self, e):
        self._scroll_by(-e.delta / 3)

    def _target_scale(self, i: int) -> float:
        top = i * (self.item_h + self.gap) + self.gap - self.scroll_y
        visible = max(0.0, min(top + self.item_h, self.h) - max(top, 0.0))
        frac = visible / self.item_h
        return 0.7 + 0.3 * min(1.0, frac / 0.5)

    def wake(self):
        """Запускает анимацию, если она остановлена (когда всё на месте, процессор не нагружается)."""
        if self._tick_id is None:
            self._tick()

    def _tick(self):
        """Один кадр анимации. Если кадр не менял ничего, таймер останавливается."""
        changed = False
        for i in range(len(self.items)):
            target = self._target_scale(i)
            cur = self.scale[i]
            if abs(target - cur) > 0.002:
                self.scale[i] = cur + (target - cur) * 0.25
                changed = True
        if changed:
            self._draw()
            self._tick_id = self.after(self.ANIM_MS, self._tick)
        else:
            self._tick_id = None  # всё на месте — останавливаемся

    def _draw(self):
        c = self.canvas
        c.delete("all")
        bg = C["bg"]
        step = self.item_h + self.gap

        top_fade = min(1.0, self.scroll_y / self.FADE) if self.show_gradients else 0.0
        max_s = self._max_scroll()
        bottom_fade = (min(1.0, (max_s - self.scroll_y) / self.FADE)
                       if self.show_gradients and max_s > 0 else 0.0)

        cx = self.PAD + self.inner_w / 2
        for i, text in enumerate(self.items):
            top = i * step + self.gap - self.scroll_y
            if top + self.item_h < 0 or top > self.h:
                continue
            s = self.scale[i]
            cy = top + self.item_h / 2

            fade = 0.0
            if top_fade > 0:
                fade = max(fade, top_fade * min(1.0, max(0.0, 1 - cy / self.FADE)))
            if bottom_fade > 0:
                fade = max(fade, bottom_fade * min(1.0, max(0.0, 1 - (self.h - cy) / self.FADE)))
            vis = 1.0 - fade

            bw, bh = self.inner_w * s, self.item_h * s
            x1, x2 = cx - bw / 2, cx + bw / 2
            y1, y2 = cy - bh / 2, cy + bh / 2
            base = C["item_active"] if i == self.selected else C["item"]
            c.create_polygon(rounded_points(x1, y1, x2, y2, 6), smooth=True,
                             fill=mix(bg, base, vis), outline="")
            c.create_text(x1 + 14, cy, text=text, anchor="w",
                          fill=mix(bg, C["text"], vis),
                          font=(FONT, max(7, round(10 * s)),
                                "bold" if i == self.selected else "normal"))

        if self.display_scrollbar and max_s > 0:
            th = max(24.0, self.h * self.h / self._content_h())
            ty = (self.scroll_y / max_s) * (self.h - th)
            x = self.w - self.SCROLL_W - 2
            c.create_rectangle(x, ty, x + self.SCROLL_W, ty + th,
                               fill=C["thumb"], outline="")


# ---------- ИНТЕРФЕЙС ----------
class App:
    W = 400           # ширина окна, px

    def __init__(self, root: tk.Tk):
        global FONT
        self.root = root
        self.path: Path | None = None
        import tkinter.font as tkfont
        if "Segoe UI Variable Text" in tkfont.families():
            FONT = "Segoe UI Variable Text"
        self._rounded = False
        self.visible = False
        self.busy = False          # открыт системный диалог — не прятать окно
        self.armed = False         # окно хотя бы раз получило фокус
        self.x = 0
        self.y = 0
        self._anim_token = 0
        self.converting = False    # идёт ли конвертация в фоне
        self._target = ""          # в какой формат идёт конвертация
        self.bar_target = 0.0      # куда движется полоска прогресса, %
        self.bar_shown = 0.0       # где полоска сейчас, %
        self._bar_running = False
        self._drop_on = False      # приём перетаскиваемых файлов включён
        self._wndproc = None
        self._old_proc = None
        self.results: queue.Queue = queue.Queue()  # (вид, данные) из фоновых потоков

        root.withdraw()
        root.overrideredirect(True)          # без рамки окна Windows
        root.attributes("-topmost", True)
        root.attributes("-alpha", 0.0)
        root.configure(bg=C["bg"])
        root.title(APP_NAME)
        try:
            root.iconbitmap(resource("FileHub.Nest.ico"))  # иконка для системных окон
        except Exception:
            pass
        root.bind("<Escape>", lambda e: self.hide())
        root.bind("<FocusOut>", lambda e: root.after(120, self._maybe_hide))

        frame = tk.Frame(root, bg=C["bg"], highlightthickness=1, highlightbackground=C["line"])
        frame.pack(fill="both", expand=True)
        body = tk.Frame(frame, bg=C["bg"])
        body.pack(fill="both", expand=True, padx=14, pady=12)

        # шапка
        head = tk.Frame(body, bg=C["bg"])
        head.pack(fill="x")
        tk.Label(head, text="FILEHUB.NEST", bg=C["bg"], fg=C["dim"],
                 font=(FONT, 8, "bold")).pack(side="left")
        close = tk.Label(head, text="esc", bg=C["bg"], fg=C["dim"], font=(FONT, 8),
                         cursor="hand2")
        close.pack(side="right")
        close.bind("<Button-1>", lambda e: self.hide())

        # выбор файла
        self.file_lbl = tk.Label(body, text="Нажмите, чтобы выбрать файл", bg=C["bg"],
                                 fg=C["text"], font=(FONT, 11), anchor="w",
                                 justify="left", wraplength=self.W - 28, cursor="hand2")
        self.file_lbl.pack(fill="x", pady=(10, 10))
        self.file_lbl.bind("<Button-1>", lambda e: self.pick_file())
        self.file_lbl.bind("<Enter>", lambda e: self.file_lbl.config(fg=C["accent"]))
        self.file_lbl.bind("<Leave>", lambda e: self.file_lbl.config(fg=C["text"]))

        # список форматов
        self.list = AnimatedList(body, on_select=self.convert_selected,
                                 width=self.W - 28, height=200, item_h=36, gap=8)
        self.list.pack(fill="x")

        # действия текстом
        acts = tk.Frame(body, bg=C["bg"])
        acts.pack(fill="x", pady=(10, 0))
        for text, cmd in [("инфо", self.info), ("переименовать", self.rename),
                          ("папка", self.open_folder), ("копировать путь", self.copy_path)]:
            self._link(acts, text, cmd).pack(side="left", padx=(0, 14))

        # строка статуса
        self.status_lbl = tk.Label(body, text="", bg=C["bg"], fg=C["dim"],
                                   font=(FONT, 9), anchor="w")
        self.status_lbl.pack(fill="x", pady=(12, 0))

        # полоска прогресса конвертации (высота постоянная, окно не «прыгает»)
        self.bar_w = self.W - 28
        self.bar = tk.Canvas(body, width=self.bar_w, height=2, bg=C["line"], highlightthickness=0)
        self.bar.pack(fill="x", pady=(8, 0))
        self.bar_fill = self.bar.create_rectangle(0, 0, 0, 2, fill=C["accent"], width=0)

        # ссылка на новую версию (появляется, только если она есть)
        self.update_lbl = tk.Label(acts, text="", bg=C["bg"], fg=C["accent"], font=(FONT, 9),
                                   cursor="hand2")
        self.update_lbl.bind("<Button-1>", lambda e: webbrowser.open(RELEASES_PAGE))

        root.after(50, self.poll)
        self._start_update_checks()

    def _link(self, parent, text, cmd):
        lbl = tk.Label(parent, text=text, bg=C["bg"], fg=C["dim"],
                       font=(FONT, 9), cursor="hand2")
        lbl.bind("<Button-1>", lambda e: cmd())
        lbl.bind("<Enter>", lambda e: lbl.config(fg=C["text"]))
        lbl.bind("<Leave>", lambda e: lbl.config(fg=C["dim"]))
        return lbl

    @contextmanager
    def _dialog(self):
        self.busy = True
        try:
            yield
        finally:
            self.busy = False
            self.root.after(60, self.root.focus_force)

    # --- показ и скрытие с анимацией ---
    def _layout(self):
        self.root.update_idletasks()
        h = self.root.winfo_reqheight()
        self.x = (self.root.winfo_screenwidth() - self.W) // 2
        self.y = int(self.root.winfo_screenheight() * 0.26)
        return h

    # --- кривые движения ---
    @staticmethod
    def _ease_out_cubic(t):
        return 1 - (1 - t) ** 3

    @staticmethod
    def _ease_out_back(t):
        # небольшой «отскок» в конце — окно будто садится на место
        c1 = 1.1
        c3 = c1 + 1
        return 1 + c3 * (t - 1) ** 3 + c1 * (t - 1) ** 2

    @staticmethod
    def _ease_in_cubic(t):
        return t ** 3

    def _animate(self, a0, a1, y0, y1, ms, h, done=None, ease_a=None, ease_y=None):
        # Время считается по часам, а не по числу шагов: движение остаётся
        # плавным, даже если кадр пришёл с задержкой
        self._anim_token += 1
        token = self._anim_token
        ease_a = ease_a or self._ease_out_cubic
        ease_y = ease_y or self._ease_out_cubic
        start = time.perf_counter()
        dur = ms / 1000.0

        def step():
            if token != self._anim_token:
                return
            t = min(1.0, (time.perf_counter() - start) / dur)
            alpha = a0 + (a1 - a0) * ease_a(t)
            self.root.attributes("-alpha", min(1.0, max(0.0, alpha)))
            y = round(y0 + (y1 - y0) * ease_y(t))
            self.root.geometry(f"{self.W}x{h}+{self.x}+{y}")
            if t < 1.0:
                self.root.after(8, step)
            elif done:
                done()

        step()

    def _round(self):
        """Скруглённые углы окна (Windows 11), как у окон macOS."""
        if self._rounded:
            return
        self._rounded = True
        try:
            hwnd = ctypes.windll.user32.GetParent(self.root.winfo_id())
            pref = ctypes.c_int(2)  # DWMWCP_ROUND
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(pref), ctypes.sizeof(pref))
        except Exception:
            pass

    def show(self):
        if self.visible:
            return
        self.visible = True
        self.armed = False
        h = self._layout()
        self.list.replay()                         # элементы вырастают заново
        self.root.attributes("-alpha", 0.0)
        self.root.geometry(f"{self.W}x{h}+{self.x}+{self.y + 36}")
        self.root.deiconify()
        self._round()
        self._enable_drop()
        self.root.lift()
        self.root.focus_force()
        self._animate(0.0, 0.97, self.y + 36, self.y, 460, h,
                      ease_y=self._ease_out_back)
        self.root.after(500, self._arm)

    def _enable_drop(self):
        """Файл можно перетащить из Проводника прямо в окно (WM_DROPFILES)."""
        if self._drop_on:
            return
        self._drop_on = True
        try:
            user32 = ctypes.windll.user32
            shell32 = ctypes.windll.shell32
            user32.GetParent.argtypes = [ctypes.c_void_p]
            user32.GetParent.restype = ctypes.c_void_p
            hwnd = user32.GetParent(self.root.winfo_id())
            user32.DragAcceptFiles(hwnd, True)
            set_long = getattr(user32, "SetWindowLongPtrW", None) or user32.SetWindowLongW
            set_long.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p]
            set_long.restype = ctypes.c_void_p
            call = user32.CallWindowProcW
            call.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint,
                             ctypes.c_size_t, ctypes.c_ssize_t]
            call.restype = ctypes.c_ssize_t
            shell32.DragQueryFileW.argtypes = [ctypes.c_void_p, ctypes.c_uint,
                                               ctypes.c_wchar_p, ctypes.c_uint]
            shell32.DragQueryFileW.restype = ctypes.c_uint
            shell32.DragFinish.argtypes = [ctypes.c_void_p]

            def wndproc(h, msg, wp, lp):
                if msg == WM_DROPFILES:
                    try:
                        n = shell32.DragQueryFileW(wp, 0, None, 0)  # длина первого файла
                        buf = ctypes.create_unicode_buffer(n + 1)
                        shell32.DragQueryFileW(wp, 0, buf, n + 1)
                        self.results.put(("drop", buf.value))
                    finally:
                        shell32.DragFinish(wp)
                    return 0
                return call(self._old_proc, h, msg, wp, lp)

            self._wndproc = WNDPROC(wndproc)  # держим ссылку, иначе её удалит сборщик мусора
            self._old_proc = set_long(hwnd, GWLP_WNDPROC, ctypes.cast(self._wndproc, ctypes.c_void_p))
        except Exception:
            pass  # перетаскивание не работает, но выбор файла по клику остаётся

    def _set_progress(self, pct):
        """pct=None — полоска плавно уходит в ноль; иначе плавно едет к pct процентам."""
        if pct is None:
            self.bar_target = 0.0
        else:
            self.bar_target = float(pct)
            self.status_lbl.config(text=f"Конвертация в {self._target}… {pct}%", fg=C["text"])
        if not self._bar_running:
            self._bar_running = True
            self._bar_tick()

    def _bar_tick(self):
        # каждый кадр приближаемся к цели: полоска движется ровно, без рывков
        diff = self.bar_target - self.bar_shown
        self.bar_shown = self.bar_target if abs(diff) < 0.05 else self.bar_shown + diff * 0.14
        self.bar.coords(self.bar_fill, 0, 0, self.bar_w * self.bar_shown / 100, 2)
        if self.bar_shown == self.bar_target:
            self._bar_running = False
            return
        self.root.after(16, self._bar_tick)

    def _fade_color(self, widget, c_from: str, c_to: str, ms: int = 350, opt: str = "fg"):
        """Плавно меняет цвет виджета — вместо мгновенного появления."""
        t0 = time.perf_counter()

        def step():
            k = min(1.0, (time.perf_counter() - t0) * 1000 / ms)
            widget.config(**{opt: mix(c_from, c_to, 1 - (1 - k) ** 3)})
            if k < 1:
                self.root.after(16, step)

        step()

    def _start_update_checks(self):
        def found(tag):
            self.results.put(("update", tag))

        def loop():
            while True:
                check_update(found)
                time.sleep(CHECK_EVERY)

        threading.Thread(target=loop, daemon=True).start()

    def _arm(self):
        if self.visible:
            self.armed = True

    def hide(self):
        if not self.visible or self.busy:
            return
        self.visible = False
        h = self.root.winfo_height()
        self._animate(0.97, 0.0, self.y, self.y + 22, 300, h,
                      done=self.root.withdraw,
                      ease_a=self._ease_in_cubic, ease_y=self._ease_in_cubic)

    def _maybe_hide(self):
        # прячем по потере фокуса только после того, как окно было активно
        if self.visible and self.armed and not self.busy and self.root.focus_get() is None:
            self.hide()

    def poll(self):
        try:
            while True:
                ev = events.get_nowait()
                if ev == "quit":  # «Выход» из трея
                    tray = getattr(self, "tray", None)
                    if tray:
                        tray.stop()
                    self.root.destroy()
                    return
                # Ctrl+Shift+X или клик по трею открывает окно, повторное — закрывает
                if self.visible:
                    self.hide()
                else:
                    self.show()
        except queue.Empty:
            pass
        self._check_inbox()
        try:
            while True:
                kind, text = self.results.get_nowait()
                if kind == "update":
                    self.update_lbl.config(text=f"обновить до {text}")
                    self.update_lbl.pack(side="right")
                    self._fade_color(self.update_lbl, C["bg"], C["accent"])
                    continue
                if kind == "drop":
                    if Path(text).is_file():
                        self.set_file(text)
                        if not self.visible:
                            self.show()
                    continue
                if kind == "prog":
                    if self.converting:
                        self._set_progress(text)
                    continue
                self.converting = False
                self._set_progress(None)
                if kind == "ok":
                    self.status(f"Сохранено: {short(text, 48)}")
                else:
                    lines = [l.strip() for l in text.splitlines() if l.strip()]
                    self.status(f"Ошибка: {short(lines[-1] if lines else text, 56)}", err=True)
        except queue.Empty:
            pass
        self.root.after(30, self.poll)  # ~33 раза в секунду: статус отвечает без задержки

    def _check_inbox(self):
        if not INBOX.exists():
            return
        try:
            p = INBOX.read_text(encoding="utf-8").strip()
            INBOX.unlink()
        except OSError:
            return
        if p and Path(p).exists():
            self.set_file(p)
            self.show()

    # --- статус ---
    def status(self, text: str, err: bool = False):
        self.status_lbl.config(text=text, fg=C["err"] if err else C["text"])
        self._flash(0)

    def _flash(self, i: int):
        if i > 20:
            return
        col = mix(C["text"], C["dim"], i / 20)
        self.status_lbl.config(fg=col)
        self.root.after(40, self._flash, i + 1)

    # --- файлы ---
    def set_file(self, path: str):
        self.path = Path(path)
        self.file_lbl.config(text=self.path.name)
        self._fade_color(self.file_lbl, C["dim"], C["text"], 300)
        targets = targets_for(self.path.suffix.lower().lstrip("."))
        self.list.set_items(targets)
        if targets:
            n = len(targets)
            self.status(f"Доступно {n} {plural(n, 'формат', 'формата', 'форматов')} · Enter — конвертировать")
        else:
            self.status("Для этого файла нет форматов", err=True)

    def pick_file(self):
        with self._dialog():
            path = filedialog.askopenfilename(title="Выберите файл")
        if path:
            self.set_file(path)

    def need_file(self) -> bool:
        if not self.path or not self.path.exists():
            self.status("Сначала выберите файл", err=True)
            return False
        return True

    def convert_selected(self, target: str | None = None, _index=None):
        if not self.need_file() or self.converting:
            return
        if target is None:
            if not self.list.items or self.list.selected < 0:
                self.status("Нет доступных форматов", err=True)
                return
            target = self.list.items[self.list.selected]

        self.converting = True
        self._target = target
        self.status(f"Конвертация в {target}…")
        self._set_progress(0)
        src = self.path

        def progress(pct):
            self.results.put(("prog", pct))

        def work():
            # Конвертация идёт в фоне, окно при этом не зависает
            try:
                out = convert(src, target, progress)
                self.results.put(("ok", out.name))
            except Exception as e:
                self.results.put(("err", str(e) or "неизвестная ошибка"))

        threading.Thread(target=work, daemon=True).start()

    def info(self):
        if not self.need_file():
            return
        st = self.path.stat()
        size_mb = st.st_size / (1024 * 1024)
        self.status(f"{size_mb:.2f} МБ · {datetime.fromtimestamp(st.st_mtime):%d.%m.%Y %H:%M}")

    def rename(self):
        if not self.need_file():
            return
        with self._dialog():
            new = simpledialog.askstring("Переименовать", "Новое имя файла (с расширением):",
                                         initialvalue=self.path.name, parent=self.root)
        new = (new or "").strip()
        if not new or new == self.path.name:
            return
        try:
            new_path = self.path.with_name(new)
            if new_path.exists():
                self.status("Файл с таким именем уже есть", err=True)
                return
            self.path.rename(new_path)
        except (OSError, ValueError):
            self.status("Не удалось переименовать файл", err=True)
            return
        self.set_file(str(new_path))

    def open_folder(self):
        if self.need_file():
            os.startfile(self.path.parent)

    def copy_path(self):
        if self.need_file():
            self.root.clipboard_clear()
            self.root.clipboard_append(str(self.path))
            self.status("Путь скопирован")


def plural(n: int, one: str, few: str, many: str) -> str:
    """Склонение по числу: 1 формат, 2 формата, 5 форматов."""
    n10, n100 = n % 10, n % 100
    if n10 == 1 and n100 != 11:
        return one
    if 2 <= n10 <= 4 and not 12 <= n100 <= 14:
        return few
    return many


def short(text: str, limit: int) -> str:
    """Обрезает длинную строку, чтобы статус помещался в одну строку."""
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


# ---------- ОБНОВЛЕНИЯ (через GitHub Releases) ----------
VERSION = "1.0.1"
UPDATE_API = "https://api.github.com/repos/NestCodex/FileHub.Nest/releases/latest"
RELEASES_PAGE = "https://github.com/NestCodex/FileHub.Nest/releases/latest"
UPDATE_STATE = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / APP_NAME / "update.json"
CHECK_EVERY = 6 * 3600  # секунд между проверками


def version_tuple(s: str) -> tuple:
    nums = [int(n) for n in re.findall(r"\d+", s)][:4]
    return tuple(nums + [0] * (4 - len(nums)))


def check_update(found):
    """Тихо спрашивает GitHub о новой версии. Без интернета ничего не делает."""
    try:
        state = {}
        try:
            state = json.loads(UPDATE_STATE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
        if time.time() - float(state.get("checked", 0)) < CHECK_EVERY:
            latest = state.get("latest", "")
            if latest and version_tuple(latest) > version_tuple(VERSION):
                found(latest)
            return
        req = urllib.request.Request(UPDATE_API, headers={"User-Agent": APP_NAME,
                                                          "Accept": "application/vnd.github+json"})
        with urllib.request.urlopen(req, timeout=8) as r:
            tag = json.load(r).get("tag_name", "")
        UPDATE_STATE.parent.mkdir(parents=True, exist_ok=True)
        UPDATE_STATE.write_text(json.dumps({"checked": time.time(), "latest": tag}), encoding="utf-8")
        if tag and version_tuple(tag) > version_tuple(VERSION):
            found(tag)
    except Exception:
        pass  # нет интернета или GitHub недоступен: просто молчим


# ---------- ПЕРЕТАСКИВАНИЕ ФАЙЛОВ (WM_DROPFILES) ----------
WM_DROPFILES = 0x0233
GWLP_WNDPROC = -4
WNDPROC = getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)(
    ctypes.c_ssize_t, ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t)


_single_instance_mutex = None  # держим ссылку, иначе мьютекс освободится


def already_running() -> bool:
    """Только одна копия программы: иначе каждая копия откроет своё окно."""
    global _single_instance_mutex
    kernel32 = ctypes.windll.kernel32
    _single_instance_mutex = kernel32.CreateMutexW(None, False, "FileHubNest.SingleInstance")
    return kernel32.GetLastError() == 183  # ERROR_ALREADY_EXISTS


def resource(name: str) -> str:
    """Файл, вшитый в exe (PyInstaller распаковывает его во временную папку)."""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(sys.argv[0])))
    return os.path.join(base, name)


def start_tray():
    """Иконка в трее: нажатие открывает окно, «Выход» закрывает программу."""
    try:
        import pystray
        from PIL import Image
        icon_img = Image.open(resource("FileHub.Nest.ico"))
        menu = pystray.Menu(
            pystray.MenuItem("Открыть (Ctrl+Shift+X)", lambda icon, item: events.put("show"), default=True),
            pystray.MenuItem("Выход", lambda icon, item: events.put("quit")),
        )
        tray = pystray.Icon(APP_NAME, icon_img, APP_NAME, menu)
        tray.run_detached()
        return tray
    except Exception:
        return None  # программа продолжит работать и без трея


def enable_sharp_text():
    """Чёткий текст на экранах с масштабированием Windows (иначе он размыт)."""
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # per-monitor DPI
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def main():
    file_arg = sys.argv[1] if len(sys.argv) > 1 else None

    if already_running():
        if file_arg:
            # второй запуск из меню Проводника: передаём файл работающей копии
            INBOX.parent.mkdir(parents=True, exist_ok=True)
            INBOX.write_text(file_arg, encoding="utf-8")
        else:
            ctypes.windll.user32.MessageBoxW(
                0, "FileHub.Nest уже запущен. Нажмите Ctrl+Shift+X, чтобы открыть окно.", APP_NAME, 0x40)
        return

    listener = keyboard.Listener(on_press=on_press, on_release=on_release)
    listener.daemon = True
    listener.start()

    enable_sharp_text()  # до создания окна Tk
    root = tk.Tk()
    app = App(root)
    app.tray = start_tray()
    if file_arg and Path(file_arg).exists():
        app.set_file(file_arg)
        app.show()
    root.mainloop()


if __name__ == "__main__":
    main()
