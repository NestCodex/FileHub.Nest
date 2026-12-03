"""FileHub.Nest: конвертер файлов. Окно открывается по горячей клавише из любого места Windows."""
import collections
import ctypes
import json
import os
import platform
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
import urllib.request
import webbrowser
import zipfile
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, simpledialog
from urllib.parse import quote

# Pillow, pypdf и openpyxl импортируются только при конвертации (экономия памяти)
from pynput import keyboard

APP_NAME = "FileHub.Nest"
VERSION = "1.1.0"
REPO = "NestCodex/FileHub.Nest"
UPDATE_API = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES_PAGE = f"https://github.com/{REPO}/releases/latest"
ISSUE_NEW = f"https://github.com/{REPO}/issues/new"
CHECK_EVERY = 6 * 3600  # секунд между проверками обновлений
FONT = "Segoe UI"       # на Windows 11 заменяется на Segoe UI Variable, если он есть

APP_DIR = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / APP_NAME
SETTINGS_FILE = APP_DIR / "settings.json"
UPDATE_STATE = APP_DIR / "update.json"
LOG_FILE = APP_DIR / "log.txt"
INBOX_DIR = APP_DIR / "inbox"    # второй запуск из Проводника складывает сюда пути файлов
TOOLS_DIR = APP_DIR / "tools"    # ffmpeg и pandoc, если их скачал установщик

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
MENU_KEY = r"Software\Classes\*\shell\FileHubNest"

IMAGES = {"png", "jpg", "jpeg", "webp", "bmp", "gif", "tiff", "tif", "ico"}
TABLES = {"csv", "xlsx", "json"}
AUDIO = {"mp3", "wav", "flac", "ogg", "m4a", "aac"}
VIDEO = {"mp4", "mkv", "avi", "mov", "webm"}
TEXT = {"txt", "md", "html", "docx", "odt", "rtf", "epub", "tex"}
LOSSY_AUDIO = {"mp3", "aac", "m4a", "ogg"}

# ---------- НАСТРОЙКИ ----------
DEFAULT_QUALITY = {"audio": 192, "image": 85, "video": 23}  # kbps, JPG/WebP %, CRF видео
QUALITY_CHOICES = {
    "audio": [128, 192, 320],
    "image": [70, 85, 95],
    "video": [30, 23, 18],  # меньше CRF — выше качество
}
HOTKEY_PRESETS = ["ctrl+shift+x", "ctrl+alt+x", "ctrl+shift+f", "ctrl+alt+f"]
DEFAULTS = {"lang": "", "out_dir": "", "hotkey": "ctrl+shift+x", "quality": dict(DEFAULT_QUALITY), "history": []}


def load_settings() -> dict:
    data = {k: (dict(v) if isinstance(v, dict) else list(v) if isinstance(v, list) else v)
            for k, v in DEFAULTS.items()}
    try:
        saved = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
        for k in DEFAULTS:
            if k in saved:
                if k == "quality" and isinstance(saved[k], dict):
                    data[k].update({a: b for a, b in saved[k].items() if a in DEFAULT_QUALITY})
                else:
                    data[k] = saved[k]
    except (OSError, ValueError):
        pass
    return data


def save_settings():
    try:
        APP_DIR.mkdir(parents=True, exist_ok=True)
        SETTINGS_FILE.write_text(json.dumps(CFG, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass


CFG = load_settings()


def parse_hotkey(name: str) -> dict:
    parts = name.lower().split("+")
    return {"vk": ord(parts[-1].upper()), "alt": "alt" in parts, "shift": "shift" in parts}


HOTKEY = parse_hotkey(CFG["hotkey"] if CFG["hotkey"] in HOTKEY_PRESETS else "ctrl+shift+x")


def apply_hotkey(name: str):
    global HOTKEY
    HOTKEY = parse_hotkey(name)
    CFG["hotkey"] = name
    save_settings()


def hotkey_label() -> str:
    return "+".join(p.upper() if len(p) == 1 else p.capitalize() for p in CFG["hotkey"].split("+"))


# ---------- ЯЗЫКИ ----------
LANG = "ru"
LANG_NAMES = {"ru": "русский", "en": "English"}

RU = {
    "file_pick": "Нажмите, чтобы выбрать файлы",
    "no_formats": "Нет доступных форматов",
    "no_formats_file": "Для этого файла нет форматов",
    "no_common": "Общих форматов для всех файлов нет",
    "pick_first": "Сначала выберите файл",
    "converting_to": "Конвертация в {t}…",
    "progress_one": "Конвертация в {t}… {p}%",
    "progress_many": "Файл {i} из {n} · {p}%",
    "cancel": "отмена",
    "cancelling": "Отмена…",
    "cancelled": "Конвертация отменена",
    "saved": "Сохранено: {name}",
    "saved_n": "Готово: {ok} из {n}",
    "error": "Ошибка: {msg}",
    "busy_file": "Файл занят другой программой. Закройте её и попробуйте снова.",
    "unknown_error": "неизвестная ошибка",
    "ffmpeg_missing": "ffmpeg не найден. Переустановите программу с галочкой «ffmpeg и pandoc»",
    "pandoc_missing": "pandoc не найден. Переустановите программу с галочкой «ffmpeg и pandoc»",
    "act_info": "инфо", "act_rename": "переименовать", "act_folder": "папка",
    "act_copy": "копировать путь", "act_open": "открыть",
    "info": "{mb:.2f} МБ · {date}",
    "rename_title": "Переименовать", "rename_prompt": "Новое имя файла (с расширением):",
    "exists": "Файл с таким именем уже есть", "rename_fail": "Не удалось переименовать файл",
    "path_copied": "Путь скопирован",
    "out_near": "рядом с файлом", "out_in": "в папку: {n}", "out_pick": "Куда сохранять результат",
    "update_to": "обновить до {v}", "update_progress": "Загрузка обновления… {p}%",
    "update_started": "Запускаю установщик обновления",
    "update_fail": "Не удалось скачать обновление. Открыта страница релиза.",
    "no_update": "У вас последняя версия",
    "nav_history": "история", "nav_help": "справка", "nav_settings": "настройки",
    "nav_back": "назад", "esc": "esc",
    "hist_empty": "История пуста", "hist_missing": "Исходный файл не найден",
    "hist_item": "{name} → {t}",
    "help": ("{hk} — открыть или закрыть окно\n"
             "Enter — конвертировать в выбранный формат\n"
             "↑ ↓ — выбрать формат\n"
             "? — эта справка\n"
             "Esc — назад или закрыть окно\n\n"
             "Перетащите файлы из Проводника в окно\n"
             "или нажмите на имя файла, чтобы выбрать их.\n"
             "Несколько файлов сразу — один формат для всех."),
    "set_lang": "язык: {v}", "set_hotkey": "горячая клавиша: {v}",
    "set_autostart": "запуск с Windows: {v}", "set_menu": "меню правой кнопки: {v}",
    "set_out": "папка результата: {v}", "set_aq": "качество аудио: {v}",
    "set_iq": "качество картинок: {v}", "set_vq": "качество видео: {v}",
    "set_check": "проверить обновления", "set_report": "сообщить о проблеме",
    "yes": "да", "no": "нет",
    "q_low": "экономия", "q_normal": "обычное", "q_high": "высокое",
    "frozen_only": "Эта настройка работает только в установленной программе",
    "already": "FileHub.Nest уже запущен. Нажмите {hk}, чтобы открыть окно.",
    "tray_open": "Открыть", "tray_quit": "Выход",
    "ctx_label": "Открыть в FileHub.Nest",
}

EN = {
    "file_pick": "Click to choose files",
    "no_formats": "No formats available",
    "no_formats_file": "No formats for this file",
    "no_common": "No common formats for all files",
    "pick_first": "Choose a file first",
    "converting_to": "Converting to {t}…",
    "progress_one": "Converting to {t}… {p}%",
    "progress_many": "File {i} of {n} · {p}%",
    "cancel": "cancel",
    "cancelling": "Cancelling…",
    "cancelled": "Conversion cancelled",
    "saved": "Saved: {name}",
    "saved_n": "Done: {ok} of {n}",
    "error": "Error: {msg}",
    "busy_file": "The file is in use by another program. Close it and try again.",
    "unknown_error": "unknown error",
    "ffmpeg_missing": "ffmpeg not found. Reinstall and tick \"ffmpeg and pandoc\".",
    "pandoc_missing": "pandoc not found. Reinstall and tick \"ffmpeg and pandoc\".",
    "act_info": "info", "act_rename": "rename", "act_folder": "folder",
    "act_copy": "copy path", "act_open": "open",
    "info": "{mb:.2f} MB · {date}",
    "rename_title": "Rename", "rename_prompt": "New file name (with extension):",
    "exists": "A file with this name already exists", "rename_fail": "Could not rename the file",
    "path_copied": "Path copied",
    "out_near": "next to the file", "out_in": "to: {n}", "out_pick": "Where to save results",
    "update_to": "update to {v}", "update_progress": "Downloading update… {p}%",
    "update_started": "Starting the update installer",
    "update_fail": "Could not download the update. Opened the release page.",
    "no_update": "You have the latest version",
    "nav_history": "history", "nav_help": "help", "nav_settings": "settings",
    "nav_back": "back", "esc": "esc",
    "hist_empty": "History is empty", "hist_missing": "Source file not found",
    "hist_item": "{name} → {t}",
    "help": ("{hk} — open or close the window\n"
             "Enter — convert to the selected format\n"
             "↑ ↓ — choose a format\n"
             "? — this help\n"
             "Esc — back or close the window\n\n"
             "Drag files from Explorer into the window\n"
             "or click the file name to choose them.\n"
             "Several files at once — one format for all."),
    "set_lang": "language: {v}", "set_hotkey": "hotkey: {v}",
    "set_autostart": "start with Windows: {v}", "set_menu": "right-click menu: {v}",
    "set_out": "output folder: {v}", "set_aq": "audio quality: {v}",
    "set_iq": "image quality: {v}", "set_vq": "video quality: {v}",
    "set_check": "check for updates", "set_report": "report a problem",
    "yes": "on", "no": "off",
    "q_low": "smaller", "q_normal": "normal", "q_high": "high",
    "frozen_only": "This setting works only in the installed program",
    "already": "FileHub.Nest is already running. Press {hk} to open the window.",
    "tray_open": "Open", "tray_quit": "Quit",
    "ctx_label": "Open in FileHub.Nest",
}

STR = {"ru": RU, "en": EN}


def tr(key: str, **kw) -> str:
    s = STR.get(LANG, EN).get(key) or EN.get(key) or key
    return s.format(**kw) if kw else s


def detect_lang() -> str:
    if CFG.get("lang") in ("ru", "en"):
        return CFG["lang"]
    try:
        lid = ctypes.windll.kernel32.GetUserDefaultUILanguage()
        return "ru" if (lid & 0x3FF) == 0x19 else "en"  # 0x19 — русский
    except Exception:
        return "en"


def plural(n: int, one: str, few: str, many: str) -> str:
    """Склонение по числу: 1 формат, 2 формата, 5 форматов."""
    n10, n100 = n % 10, n % 100
    if n10 == 1 and n100 != 11:
        return one
    if 2 <= n10 <= 4 and not 12 <= n100 <= 14:
        return few
    return many


def count_text(n: int, kind: str) -> str:
    """«2 файла», «1 format», «5 форматов»."""
    if LANG == "ru":
        words = {"files": ("файл", "файла", "файлов"), "formats": ("формат", "формата", "форматов")}[kind]
        return f"{n} {plural(n, *words)}"
    word = {"files": "file", "formats": "format"}[kind]
    return f"{n} {word}{'' if n == 1 else 's'}"


def short(text: str, limit: int) -> str:
    """Обрезает длинную строку, чтобы статус не занимал слишком много места."""
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


# ---------- ЖУРНАЛ ОШИБОК ----------
def log_error(msg: str):
    try:
        APP_DIR.mkdir(parents=True, exist_ok=True)
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {msg}\n")
    except OSError:
        pass


def trim_log():
    """Журнал не растёт бесконечно: держим последние 500 строк, если он больше 200 КБ."""
    try:
        if LOG_FILE.stat().st_size > 200_000:
            lines = LOG_FILE.read_text(encoding="utf-8", errors="replace").splitlines()
            LOG_FILE.write_text("\n".join(lines[-500:]) + "\n", encoding="utf-8")
    except OSError:
        pass


def issue_url() -> str:
    """Страница новой задачи на GitHub с версией, системой и хвостом журнала."""
    try:
        tail = "\n".join(LOG_FILE.read_text(encoding="utf-8", errors="replace").splitlines()[-40:])
    except OSError:
        tail = "(журнал пуст)"
    body = (f"Version: {VERSION}\nLanguage: {LANG}\nWindows: {platform.platform()}\n\n"
            f"What happened:\n\n\nLog:\n```\n{tail}\n```")
    if len(body) > 3000:
        body = body[-3000:]
    return f"{ISSUE_NEW}?title={quote('Problem in ' + VERSION)}&body={quote(body)}"


# ---------- ГОРЯЧАЯ КЛАВИША ----------
events: "queue.Queue[str]" = queue.Queue()
held: set = set()
MODS_CTRL = {keyboard.Key.ctrl_l, keyboard.Key.ctrl_r}
MODS_ALT = {keyboard.Key.alt_l, keyboard.Key.alt_r, keyboard.Key.alt_gr}
MODS_SHIFT = {keyboard.Key.shift_l, keyboard.Key.shift_r}
VK_CONTROL, VK_SHIFT, VK_MENU = 0x11, 0x10, 0x12


def _win_down(vk: int) -> bool:
    """Текущее состояние клавиши от Windows. Не зависит от пропущенных событий."""
    return bool(ctypes.windll.user32.GetAsyncKeyState(vk) & 0x8000)


def _modifiers_ok() -> bool:
    # Спрашиваем Windows о реальном состоянии клавиш: накопленный список может врать,
    # если отпускание Ctrl или Shift было пропущено (тогда голый X открывал окно).
    try:
        ctrl = _win_down(VK_CONTROL)
        shift = _win_down(VK_SHIFT)
        alt = _win_down(VK_MENU)
    except (AttributeError, OSError):
        ctrl = bool(held & MODS_CTRL)
        shift = bool(held & MODS_SHIFT)
        alt = bool(held & MODS_ALT)
    if not ctrl:
        return False
    if HOTKEY["alt"] and not alt:
        return False
    if HOTKEY["shift"] and not shift:
        return False
    return True


hotkey_down = False  # защита от автоповтора, пока клавиша зажата


def on_press(key):
    global hotkey_down
    held.add(key)
    if isinstance(key, keyboard.KeyCode) and key.vk == HOTKEY["vk"]:
        if hotkey_down:
            return
        hotkey_down = True
        if not _modifiers_ok():
            return
        events.put("show")


def on_release(key):
    global hotkey_down
    held.discard(key)
    if isinstance(key, keyboard.KeyCode) and key.vk == HOTKEY["vk"]:
        hotkey_down = False


# ---------- ФОРМАТЫ ----------
def targets_for(ext: str) -> list[str]:
    if ext == "zip":
        return ["unzip"]
    if ext in IMAGES:
        base = set(IMAGES | {"pdf"}) - {ext}
    elif ext in TABLES:
        base = set(TABLES) - {ext}
    elif ext == "pdf":
        base = {"txt"}
    elif ext in VIDEO:
        # из видео можно сделать другое видео, gif или вытащить звук
        base = (VIDEO | AUDIO | {"gif"}) - {ext}
    elif ext in AUDIO:
        base = set(AUDIO) - {ext}
    elif ext in TEXT:
        base = set(TEXT) - {ext}
    else:
        base = set()
    return sorted(base | {"zip"})  # любой файл можно упаковать в zip


def convert_image(src: Path, dst: Path, q: dict):
    from PIL import Image
    with Image.open(src) as im:
        if dst.suffix.lower() in (".jpg", ".jpeg", ".pdf") and im.mode not in ("RGB", "L"):
            im = im.convert("RGB")
        if dst.suffix.lower() in (".jpg", ".jpeg", ".webp"):
            im.save(dst, quality=q["image"])
        else:
            im.save(dst)


def read_table(src: Path) -> list[dict]:
    """Читает таблицу в список строк. Без pandas — экономим сотни мегабайт."""
    ext = src.suffix.lower()
    if ext == ".csv":
        import csv
        with open(src, newline="", encoding="utf-8-sig") as f:
            return list(csv.DictReader(f))
    if ext == ".json":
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


def pack_zip(src: Path, dst: Path):
    with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.write(src, arcname=src.name)


def extract_zip(src: Path, dst_dir: Path):
    with zipfile.ZipFile(src) as zf:
        zf.extractall(dst_dir)  # zipfile сам не пускает пути вида ../ за пределы папки


NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # без чёрного окна консоли
DURATION_RE = re.compile(r"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)")
ERROR_RE = re.compile(r"error|invalid|no such|failed|unable", re.I)


def find_tool(name: str) -> str | None:
    """Ищем программу в PATH, в папке программы и в стандартной папке pandoc.
    PATH после установки обновляется только в новых сеансах Windows."""
    found = shutil.which(name)
    if found:
        return found
    exe = name + ".exe"
    for p in TOOLS_DIR.rglob(exe):
        return str(p)
    pf = Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
    p = pf / "Pandoc" / exe
    if p.exists():
        return str(p)
    return None


def run_tool(cmd: list[str]):
    r = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, creationflags=NO_WINDOW)
    if r.returncode != 0:
        msg = r.stderr.decode("utf-8", "replace").strip()
        raise RuntimeError(msg[-300:] or f"код ошибки {r.returncode}")


class Cancelled(Exception):
    """Пользователь нажал «отмена» во время конвертации."""


def ffmpeg(src: Path, dst: Path, progress=None, cancel=None, extra=None):
    """Запускает ffmpeg без окна. progress(pct) вызывается при изменении процента.
    cancel — threading.Event: если он взведён, ffmpeg останавливается."""
    exe = find_tool("ffmpeg")
    if not exe:
        raise RuntimeError(tr("ffmpeg_missing"))
    cmd = [exe, "-y", "-hide_banner", "-loglevel", "info", "-nostats",
           "-progress", "pipe:1", "-i", str(src)] + list(extra or []) + [str(dst)]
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
        if cancel is not None and cancel.is_set():
            p.kill()
            break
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
    if cancel is not None and cancel.is_set():
        raise Cancelled()
    if p.returncode != 0:
        errors = [l for l in log if ERROR_RE.search(l)]
        msg = errors[-1] if errors else (log[-1] if log else "")
        raise RuntimeError(msg or f"код ошибки {p.returncode}")
    if progress:
        progress(100)


def ffmpeg_args(target: str, q: dict) -> list[str]:
    """Настройки качества для ffmpeg: битрейт аудио и CRF видео."""
    if target in LOSSY_AUDIO:
        return ["-b:a", f"{q['audio']}k"]
    if target in ("mp4", "mkv", "mov"):
        return ["-crf", str(q["video"])]
    if target == "webm":
        return ["-crf", str(q["video"]), "-b:v", "0"]
    return []


def pandoc(src: Path, dst: Path):
    exe = find_tool("pandoc")
    if not exe:
        raise RuntimeError(tr("pandoc_missing"))
    run_tool([exe, str(src), "-o", str(dst)])


def free_name(folder: Path, stem: str, ext: str) -> Path:
    """Имя, которого ещё нет в папке: name.ext, потом name_converted.ext, name_converted3.ext…"""
    candidate = folder / f"{stem}.{ext}"
    n = 1
    while candidate.exists():
        n += 1
        candidate = folder / (f"{stem}_converted.{ext}" if n == 2 else f"{stem}_converted{n}.{ext}")
    return candidate


def free_dir(folder: Path, stem: str) -> Path:
    candidate = folder / stem
    n = 1
    while candidate.exists():
        n += 1
        candidate = folder / (f"{stem}_converted" if n == 2 else f"{stem}_converted{n}")
    return candidate


def convert(src: Path, target: str, progress=None, cancel=None, out_dir=None, quality=None) -> Path:
    q = quality or DEFAULT_QUALITY
    s = src.suffix.lower().lstrip(".")
    folder = Path(out_dir) if out_dir else src.parent
    dst = free_dir(folder, src.stem) if target == "unzip" else free_name(folder, src.stem, target)
    try:
        if target == "zip":
            pack_zip(src, dst)
        elif target == "unzip":
            if s != "zip":
                raise ValueError("Распаковать можно только zip")
            dst.mkdir(parents=True)
            extract_zip(src, dst)
        elif s in IMAGES and target in IMAGES | {"pdf"}:
            convert_image(src, dst, q)
        elif s in TABLES and target in TABLES:
            write_table(read_table(src), dst)
        elif s == "pdf" and target == "txt":
            pdf_to_txt(src, dst)
        elif s in VIDEO and target in VIDEO | AUDIO | {"gif"}:
            ffmpeg(src, dst, progress, cancel, ffmpeg_args(target, q))
        elif s in AUDIO and target in AUDIO:
            ffmpeg(src, dst, progress, cancel, ffmpeg_args(target, q))
        elif s in TEXT and target in TEXT:
            pandoc(src, dst)
        else:
            raise ValueError(f"Конвертация {s} → {target} не поддерживается")
        if cancel is not None and cancel.is_set():
            raise Cancelled()  # быстрые конвертации нельзя прервать на полпути, поэтому отменяем результат
    except BaseException:
        if dst.is_dir():
            shutil.rmtree(dst, ignore_errors=True)  # неполную папку не оставляем
        else:
            dst.unlink(missing_ok=True)
        raise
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
        self._tick_id = None
        self._dead = False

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

    def dispose(self):
        """Останавливает анимацию перед уничтожением виджета."""
        self._dead = True
        self._tick_id = None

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
        if self._tick_id is None and not self._dead:
            self._tick()

    def _tick(self):
        """Один кадр анимации. Если кадр не менял ничего, таймер останавливается."""
        if self._dead:
            return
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


# ---------- РЕЕСТР WINDOWS (автозапуск и меню правой кнопки) ----------
def _winreg():
    import winreg
    return winreg


def autostart_on() -> bool:
    try:
        wr = _winreg()
        with wr.OpenKey(wr.HKEY_CURRENT_USER, RUN_KEY) as k:
            wr.QueryValueEx(k, APP_NAME)
        return True
    except OSError:
        return False


def set_autostart(on: bool):
    wr = _winreg()
    with wr.OpenKey(wr.HKEY_CURRENT_USER, RUN_KEY, 0, wr.KEY_SET_VALUE) as k:
        if on:
            wr.SetValueEx(k, APP_NAME, 0, wr.REG_SZ, f'"{sys.executable}"')
        else:
            try:
                wr.DeleteValue(k, APP_NAME)
            except OSError:
                pass


def menu_on() -> bool:
    try:
        wr = _winreg()
        wr.CloseKey(wr.OpenKey(wr.HKEY_CURRENT_USER, MENU_KEY))
        return True
    except OSError:
        return False


def set_menu(on: bool):
    wr = _winreg()
    if on:
        k = wr.CreateKey(wr.HKEY_CURRENT_USER, MENU_KEY)
        wr.SetValueEx(k, "", 0, wr.REG_SZ, tr("ctx_label"))
        wr.SetValueEx(k, "Icon", 0, wr.REG_SZ, sys.executable)
        c = wr.CreateKey(k, "command")
        wr.SetValueEx(c, "", 0, wr.REG_SZ, f'"{sys.executable}" "%1"')
        wr.CloseKey(c)
        wr.CloseKey(k)
    else:
        for sub in (MENU_KEY + r"\command", MENU_KEY):
            try:
                wr.DeleteKey(wr.HKEY_CURRENT_USER, sub)
            except OSError:
                pass


# ---------- ОБНОВЛЕНИЯ (через GitHub Releases) ----------
def version_tuple(s: str) -> tuple:
    nums = [int(n) for n in re.findall(r"\d+", s)][:4]
    return tuple(nums + [0] * (4 - len(nums)))


def download_to(url: str, dest: Path, on_percent=None):
    req = urllib.request.Request(url, headers={"User-Agent": APP_NAME})
    with urllib.request.urlopen(req, timeout=30) as r, open(dest, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        got, last = 0, -1
        while True:
            chunk = r.read(256 * 1024)
            if not chunk:
                break
            f.write(chunk)
            got += len(chunk)
            if on_percent and total:
                pct = got * 100 // total
                if pct != last:
                    last = pct
                    on_percent(pct)


def check_update(found, force=False, notify=None):
    """Спрашивает GitHub о новой версии. found(tag, setup_url) — если версия новее.
    notify() — если проверка запрошена вручную и обновлений нет. Без сети молчит."""
    try:
        state = {}
        try:
            state = json.loads(UPDATE_STATE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
        if not force and time.time() - float(state.get("checked", 0)) < CHECK_EVERY:
            tag, url = state.get("latest", ""), state.get("url", "")
        else:
            req = urllib.request.Request(UPDATE_API, headers={"User-Agent": APP_NAME,
                                                              "Accept": "application/vnd.github+json"})
            with urllib.request.urlopen(req, timeout=8) as r:
                data = json.load(r)
            tag = data.get("tag_name", "")
            url = ""
            for asset in data.get("assets", []):
                if asset.get("name") == "FileHub.Nest-Setup.exe":
                    url = asset.get("browser_download_url", "")
            APP_DIR.mkdir(parents=True, exist_ok=True)
            UPDATE_STATE.write_text(json.dumps({"checked": time.time(), "latest": tag, "url": url}),
                                    encoding="utf-8")
        if tag and version_tuple(tag) > version_tuple(VERSION):
            found(tag, url)
        elif notify and force:
            notify()
    except Exception:
        if notify and force:
            notify()  # вручную запрошено, но сети нет — тоже сообщаем


# ---------- ОКНО ----------
WM_DROPFILES = 0x0233
GWLP_WNDPROC = -4
WNDPROC = getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)(
    ctypes.c_ssize_t, ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t)


class App:
    W = 400           # ширина окна, px

    def __init__(self, root: tk.Tk):
        global FONT
        self.root = root
        self.files: list[Path] = []
        self.mode = "formats"      # formats | history — что показано в списке
        self.pane = "list"         # list | help | settings — что показано под файлом
        self.last_out: Path | None = None
        self.update_tag = ""
        self.update_url = ""
        self._last_forward = 0.0   # когда последний раз пришёл файл от второго запуска
        self._tick_n = 0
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
        self._cancel = None        # threading.Event текущей конвертации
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
        root.bind("<Escape>", lambda e: self._on_esc())
        root.bind("<question>", lambda e: self.nav("help"))
        root.bind("<FocusOut>", lambda e: root.after(120, self._maybe_hide))

        self.frame = tk.Frame(root, bg=C["bg"], highlightthickness=1, highlightbackground=C["line"])
        self.frame.pack(fill="both", expand=True)
        self.body = tk.Frame(self.frame, bg=C["bg"])
        self.body.pack(fill="both", expand=True, padx=14, pady=12)
        self.build()

        root.after(50, self.poll)
        self._start_update_checks()

    # --- сборка интерфейса (заново при смене языка) ---
    def build(self):
        for w in self.body.winfo_children():
            w.destroy()
        if self.list_built():
            self.list.dispose()
        body = self.body
        W = self.W

        head = tk.Frame(body, bg=C["bg"])
        head.pack(fill="x")
        tk.Label(head, text="FILEHUB.NEST", bg=C["bg"], fg=C["dim"],
                 font=(FONT, 8, "bold")).pack(side="left")
        close = tk.Label(head, text=tr("esc"), bg=C["bg"], fg=C["dim"], font=(FONT, 8), cursor="hand2")
        close.pack(side="right")
        close.bind("<Button-1>", lambda e: self.hide())
        for name in ("settings", "help", "history"):
            self._link(head, tr("nav_" + name), lambda n=name: self.nav(n)).pack(side="right", padx=(0, 10))

        self.file_lbl = tk.Label(body, text=self.file_text(), bg=C["bg"], fg=C["text"],
                                 font=(FONT, 11), anchor="w", justify="left", wraplength=W - 28,
                                 cursor="hand2")
        self.file_lbl.pack(fill="x", pady=(10, 10))
        self.file_lbl.bind("<Button-1>", lambda e: self.pick_file())
        self.file_lbl.bind("<Enter>", lambda e: self.file_lbl.config(fg=C["accent"]))
        self.file_lbl.bind("<Leave>", lambda e: self.file_lbl.config(fg=C["text"]))

        # область под файлом: список форматов/истории, справка или настройки
        self.pane_host = tk.Frame(body, bg=C["bg"])
        self.pane_host.pack(fill="x")
        self.list = AnimatedList(self.pane_host, on_select=self._on_list_select,
                                 width=W - 28, height=200, item_h=36, gap=8)
        self.help_frame = tk.Frame(self.pane_host, bg=C["bg"], height=200, width=W - 28)
        self.help_frame.pack_propagate(False)
        self.help_lbl = tk.Label(self.help_frame, text="", bg=C["bg"], fg=C["text"], font=(FONT, 9),
                                 justify="left", anchor="nw", wraplength=W - 28)
        self.help_lbl.pack(fill="both", expand=True, anchor="nw")
        self.settings_frame = tk.Frame(self.pane_host, bg=C["bg"], height=200, width=W - 28)
        self.settings_frame.pack_propagate(False)
        self.set_rows: dict[str, tk.Label] = {}
        for key in ("lang", "hotkey", "autostart", "menu", "out", "aq", "iq", "vq", "check", "report"):
            lbl = self._link(self.settings_frame, "", lambda k=key: self.setting_click(k))
            lbl.config(fg=C["text"], font=(FONT, 10))
            lbl.pack(anchor="w", pady=3)
            self.set_rows[key] = lbl
        self.set_rows["out"].bind("<Button-3>", lambda e: self.reset_out_dir())
        self.list.pack(fill="x")

        # действия текстом
        acts = tk.Frame(body, bg=C["bg"])
        acts.pack(fill="x", pady=(10, 0))
        for text, cmd in [(tr("act_info"), self.info), (tr("act_rename"), self.rename),
                          (tr("act_folder"), self.open_folder), (tr("act_copy"), self.copy_path)]:
            self._link(acts, text, cmd).pack(side="left", padx=(0, 14))
        self.open_lbl = self._link(acts, tr("act_open"), self.open_result)
        self.out_lbl = tk.Label(acts, text="", bg=C["bg"], fg=C["dim"], font=(FONT, 9), cursor="hand2")
        self.out_lbl.bind("<Button-1>", lambda e: self.choose_out_dir())
        self.out_lbl.bind("<Button-3>", lambda e: self.reset_out_dir())
        self.out_lbl.pack(side="right")
        self.cancel_lbl = tk.Label(acts, text=tr("cancel"), bg=C["bg"], fg=C["err"], font=(FONT, 9),
                                   cursor="hand2")
        self.cancel_lbl.bind("<Button-1>", lambda e: self.cancel())
        self.update_lbl = tk.Label(acts, text="", bg=C["bg"], fg=C["accent"], font=(FONT, 9),
                                   cursor="hand2")
        self.update_lbl.bind("<Button-1>", lambda e: self.download_update())

        self.status_lbl = tk.Label(body, text="", bg=C["bg"], fg=C["dim"], font=(FONT, 9),
                                   anchor="w", justify="left", wraplength=W - 28)
        self.status_lbl.pack(fill="x", pady=(12, 0))

        # полоска прогресса конвертации (высота постоянная, окно не «прыгает»)
        self.bar_w = W - 28
        self.bar = tk.Canvas(body, width=self.bar_w, height=2, bg=C["line"], highlightthickness=0)
        self.bar.pack(fill="x", pady=(8, 0))
        self.bar_fill = self.bar.create_rectangle(0, 0, 0, 2, fill=C["accent"], width=0)

        self._show_cancel(self.converting)
        self._show_open(self.last_out is not None)
        if self.update_tag:
            self._show_update(self.update_tag)
        self._refresh_out_lbl()
        self._set_pane(self.pane, animate=False)
        if self.mode == "history":
            self._fill_history()
        else:
            self.list.set_items(self._targets())

    def list_built(self) -> bool:
        return hasattr(self, "list") and isinstance(self.list, AnimatedList)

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
        # Время считается по часам, а не по числу шагов: движение остаётся плавным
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

    def _resize_animated(self, h_new: int):
        """Плавно меняет высоту окна, когда переключается панель."""
        if not self.visible:
            return
        h_old = self.root.winfo_height()
        x, y = self.root.winfo_x(), self.root.winfo_y()
        if h_old == h_new:
            return
        t0 = time.perf_counter()
        self._anim_token += 1
        token = self._anim_token

        def step():
            if token != self._anim_token:
                return
            t = min(1.0, (time.perf_counter() - t0) / 0.2)
            h = round(h_old + (h_new - h_old) * self._ease_out_cubic(t))
            self.root.geometry(f"{self.W}x{h}+{x}+{y}")
            if t < 1.0:
                self.root.after(8, step)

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

    def hide(self):
        if not self.visible or self.busy:
            return
        self.visible = False
        h = self.root.winfo_height()
        self._animate(0.97, 0.0, self.y, self.y + 22, 300, h,
                      done=self.root.withdraw,
                      ease_a=self._ease_in_cubic, ease_y=self._ease_in_cubic)

    def _arm(self):
        if self.visible:
            self.armed = True

    def _maybe_hide(self):
        # прячем по потере фокуса только после того, как окно было активно
        if self.visible and self.armed and not self.busy and self.root.focus_get() is None:
            self.hide()

    def _on_esc(self):
        if self.pane != "list":
            self._back()
        else:
            self.hide()

    def _enable_drop(self):
        """Файлы можно перетащить из Проводника прямо в окно (WM_DROPFILES)."""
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
                    paths = []
                    try:
                        count = shell32.DragQueryFileW(wp, 0xFFFFFFFF, None, 0)  # сколько файлов
                        for i in range(count):
                            n = shell32.DragQueryFileW(wp, i, None, 0)
                            buf = ctypes.create_unicode_buffer(n + 1)
                            shell32.DragQueryFileW(wp, i, buf, n + 1)
                            paths.append(buf.value)
                    finally:
                        shell32.DragFinish(wp)
                    self.results.put(("drop", paths))
                    return 0
                return call(self._old_proc, h, msg, wp, lp)

            self._wndproc = WNDPROC(wndproc)  # держим ссылку, иначе её удалит сборщик мусора
            self._old_proc = set_long(hwnd, GWLP_WNDPROC, ctypes.cast(self._wndproc, ctypes.c_void_p))
        except Exception:
            pass  # перетаскивание не работает, но выбор файла по клику остаётся

    # --- панели: список, справка, настройки, история ---
    def nav(self, name: str):
        if self.pane == name or (name == "history" and self.mode == "history"):
            self._back()
            return
        if name == "history":
            self.mode = "history"
            self._fill_history()
            self._set_pane("list")
        else:
            if self.mode == "history":
                self.mode = "formats"
                self._fill_formats()
            self._set_pane(name)

    def _back(self):
        if self.mode == "history":
            self.mode = "formats"
            self._fill_formats()
        self._set_pane("list")

    def _set_pane(self, name: str, animate: bool = True):
        self.pane = name
        for f in (self.list, self.help_frame, self.settings_frame):
            f.pack_forget()
        if name == "help":
            self.help_lbl.config(text=tr("help", hk=hotkey_label()))
            self.help_frame.pack(fill="x")
        elif name == "settings":
            self.refresh_settings()
            self.settings_frame.pack(fill="x")
        else:
            self.list.pack(fill="x")
        if animate:
            self.root.update_idletasks()
            self._resize_animated(self.root.winfo_reqheight())

    def _fill_formats(self):
        self.list.set_items(self._targets())

    def _fill_history(self):
        hist = CFG["history"]
        if not hist:
            self.list.set_items([tr("hist_empty")])
            return
        self.list.set_items([tr("hist_item", name=h["name"], t=h["target"]) for h in hist])

    def _on_list_select(self, item, index):
        if self.pane != "list":
            return
        if self.mode == "history":
            hist = CFG["history"]
            if not hist or index >= len(hist):
                return
            entry = hist[index]
            src = Path(entry["src"])
            if not src.is_file():
                self.status(tr("hist_missing"), err=True)
                return
            self.mode = "formats"
            self.set_files([src])
            self.convert_selected(entry["target"])
            return
        self.convert_selected(item)

    # --- настройки ---
    def refresh_settings(self):
        if not self.set_rows:
            return
        q = CFG["quality"]
        vq_names = {30: tr("q_low"), 23: tr("q_normal"), 18: tr("q_high")}
        texts = {
            "lang": tr("set_lang", v=LANG_NAMES[LANG]),
            "hotkey": tr("set_hotkey", v=hotkey_label()),
            "autostart": tr("set_autostart", v=tr("yes") if autostart_on() else tr("no")),
            "menu": tr("set_menu", v=tr("yes") if menu_on() else tr("no")),
            "out": tr("set_out", v=self._out_text()),
            "aq": tr("set_aq", v=f"{q['audio']} kbps"),
            "iq": tr("set_iq", v=f"{q['image']}%"),
            "vq": tr("set_vq", v=vq_names.get(q["video"], str(q["video"]))),
            "check": tr("set_check"),
            "report": tr("set_report"),
        }
        for key, text in texts.items():
            self.set_rows[key].config(text=text)

    def setting_click(self, key: str):
        if key == "lang":
            if self.converting:
                self.status(tr("cancelling"))
                return
            global LANG
            LANG = "en" if LANG == "ru" else "ru"
            CFG["lang"] = LANG
            save_settings()
            pane = self.pane
            self.build()
            self._set_pane(pane, animate=False)
            self.file_lbl.config(text=self.file_text())
            self.refresh_settings()
            return
        if key == "hotkey":
            cur = CFG["hotkey"] if CFG["hotkey"] in HOTKEY_PRESETS else HOTKEY_PRESETS[0]
            apply_hotkey(HOTKEY_PRESETS[(HOTKEY_PRESETS.index(cur) + 1) % len(HOTKEY_PRESETS)])
        elif key in ("autostart", "menu"):
            if not getattr(sys, "frozen", False):
                self.status(tr("frozen_only"), err=True)
                return
            if key == "autostart":
                set_autostart(not autostart_on())
            else:
                set_menu(not menu_on())
        elif key == "out":
            self.choose_out_dir()
            return
        elif key in ("aq", "iq", "vq"):
            qkey = {"aq": "audio", "iq": "image", "vq": "video"}[key]
            choices = QUALITY_CHOICES[qkey]
            cur = CFG["quality"].get(qkey, DEFAULT_QUALITY[qkey])
            nxt = choices[(choices.index(cur) + 1) % len(choices)] if cur in choices else choices[0]
            CFG["quality"][qkey] = nxt
            save_settings()
        elif key == "check":
            self.status(tr("set_check") + "…")
            threading.Thread(target=lambda: check_update(
                self._found_update, force=True,
                notify=lambda: self.results.put(("noupdate", None))), daemon=True).start()
        elif key == "report":
            webbrowser.open(issue_url())
        self.refresh_settings()

    def _out_text(self) -> str:
        folder = CFG.get("out_dir", "")
        if folder and Path(folder).is_dir():
            return short(Path(folder).name or folder, 18)
        return tr("out_near")

    # --- обновление ---
    def _found_update(self, tag, url):
        self.results.put(("update", (tag, url)))

    def _start_update_checks(self):
        def loop():
            check_update(self._found_update, force=True)  # при запуске проверяем сразу
            while True:
                time.sleep(CHECK_EVERY)
                check_update(self._found_update)

        threading.Thread(target=loop, daemon=True).start()

    def _show_update(self, tag: str):
        self.update_lbl.config(text=tr("update_to", v=tag))
        self.update_lbl.pack(side="right", padx=(0, 14))
        self._fade_color(self.update_lbl, C["bg"], C["accent"])

    def download_update(self):
        if not self.update_url:
            webbrowser.open(RELEASES_PAGE)
            return
        url, tag = self.update_url, self.update_tag

        def work():
            dest = Path(tempfile.gettempdir()) / f"FileHub.Nest-Setup-{tag}.exe"
            try:
                download_to(url, dest, lambda p: self.results.put(("upd_prog", p)))
                with open(dest, "rb") as f:
                    if f.read(2) != b"MZ":
                        raise ValueError("не exe")
                self.results.put(("upd_done", str(dest)))
            except Exception as e:
                log_error(f"update download: {e!r}")
                self.results.put(("upd_fail", None))

        threading.Thread(target=work, daemon=True).start()

    # --- статус и полоска прогресса ---
    def status(self, text: str, err: bool = False):
        self.status_lbl.config(text=text, fg=C["err"] if err else C["text"])
        self._flash(0)

    def _flash(self, i: int):
        if i > 20:
            return
        col = mix(C["text"], C["dim"], i / 20)
        try:
            self.status_lbl.config(fg=col)
        except tk.TclError:
            return  # метка уже пересоздана (смена языка)
        self.root.after(40, self._flash, i + 1)

    def _set_progress(self, pct, label=None):
        """pct=None — полоска плавно уходит в ноль; иначе плавно едет к pct процентам."""
        if pct is None:
            self.bar_target = 0.0
        else:
            self.bar_target = float(pct)
            if label:
                self.status_lbl.config(text=label, fg=C["text"])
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
            try:
                widget.config(**{opt: mix(c_from, c_to, 1 - (1 - k) ** 3)})
            except tk.TclError:
                return  # виджет уже уничтожен (например, при смене языка)
            if k < 1:
                self.root.after(16, step)

        step()

    # --- очередь событий и опрос ---
    def poll(self):
        try:
            while True:
                ev = events.get_nowait()
                if ev == "quit":  # «Выход» из трея или установка обновления
                    self._quit()
                    return
                # Ctrl+Shift+X или клик по трею открывает окно, повторное — закрывает
                if self.visible:
                    self.hide()
                else:
                    self.show()
        except queue.Empty:
            pass
        self._tick_n += 1
        if self._tick_n % 8 == 0:  # ~4 раза в секунду проверяем папку второго запуска
            self._check_inbox()
        try:
            while True:
                kind, data = self.results.get_nowait()
                self._on_result(kind, data)
        except queue.Empty:
            pass
        self.root.after(30, self.poll)

    def _quit(self):
        tray = getattr(self, "tray", None)
        if tray:
            tray.stop()
        self.root.destroy()

    def _on_result(self, kind, data):
        if kind == "update":
            self.update_tag, self.update_url = data
            self._show_update(self.update_tag)
        elif kind == "noupdate":
            self.status(tr("no_update"))
        elif kind == "drop":
            if not self.converting and data:
                self.set_files(data)
                if not self.visible:
                    self.show()
        elif kind == "inbox":
            now = time.time()
            if now - self._last_forward < 2.0:
                # файлы из одного выделения в Проводнике приходят пачкой: добавляем к уже выбранным
                merged = self.files + [Path(p) for p in data if Path(p) not in self.files]
            else:
                merged = [Path(p) for p in data]
            self._last_forward = now
            if not self.converting:
                self.set_files(merged)
            if not self.visible:
                self.show()
        elif kind == "prog":
            overall, i, n, pct = data
            if self.converting:
                label = (tr("progress_many", i=i, n=n, p=int(overall)) if n > 1
                         else tr("progress_one", t=self._target, p=int(overall)))
                self._set_progress(overall, label)
        elif kind == "done":
            ok, total, last, errors, items, target = data
            self._finish(items, target)
            if last is not None:
                self._remember_out(last)
            if ok == total and total == 1:
                self.status(tr("saved", name=short(last.name, 90)))
            elif ok == total:
                self.status(tr("saved_n", ok=ok, n=total))
            else:
                msg = tr("saved_n", ok=ok, n=total)
                if errors:
                    msg += " · " + tr("error", msg=short(errors[0], 90))
                self.status(msg, err=ok == 0)
        elif kind == "cancel":
            ok, last, items, target = data
            self._finish(items, target)
            if last is not None:
                self._remember_out(last)
            self.status(tr("cancelled"))
        elif kind == "upd_prog":
            self.status(tr("update_progress", p=data))
        elif kind == "upd_done":
            self.status(tr("update_started"))
            os.startfile(data)
            events.put("quit")  # старую программу закроет сам установщик
        elif kind == "upd_fail":
            self.status(tr("update_fail"), err=True)
            webbrowser.open(RELEASES_PAGE)

    def _finish(self, items, target):
        self.converting = False
        self._set_progress(None)
        self._show_cancel(False)
        for src, out in items:
            self._record_history(src, target, out)

    def _remember_out(self, out: Path):
        self.last_out = out
        self._show_open(True)

    def _show_cancel(self, on: bool):
        if on:
            self.cancel_lbl.pack(side="right", padx=(0, 14), before=self.out_lbl)
        else:
            self.cancel_lbl.pack_forget()

    def _show_open(self, on: bool):
        if on:
            self.open_lbl.pack(side="left", padx=(0, 14))
        else:
            self.open_lbl.pack_forget()

    def _record_history(self, src: Path, target: str, out: Path):
        CFG["history"].insert(0, {"src": str(src), "name": src.name, "target": target,
                                  "out": str(out), "time": time.time()})
        del CFG["history"][20:]
        save_settings()

    # --- файлы второго запуска (контекстное меню Проводника) ---
    def _check_inbox(self):
        try:
            files = sorted(INBOX_DIR.glob("*.txt"))
        except OSError:
            return
        paths = []
        for f in files:
            try:
                p = f.read_text(encoding="utf-8").strip()
                f.unlink()
            except OSError:
                continue
            if p:
                paths.append(p)
        if paths:
            self.results.put(("inbox", paths))

    # --- файлы ---
    def file_text(self) -> str:
        if not self.files:
            return tr("file_pick")
        if len(self.files) == 1:
            return self.files[0].name
        return f"{count_text(len(self.files), 'files')} · {self.files[0].name}"

    def set_files(self, paths):
        valid = [Path(p) for p in paths if Path(p).is_file()]
        if not valid:
            return
        self.files = valid
        self.file_lbl.config(text=self.file_text())
        self._fade_color(self.file_lbl, C["dim"], C["text"], 300)
        if self.pane == "list" and self.mode == "formats":
            self._fill_formats()
        targets = self._targets()
        if not targets:
            self.status(tr("no_common") if len(self.files) > 1 else tr("no_formats_file"), err=True)
        else:
            n = len(targets)
            if LANG == "ru":
                text = f"Доступно {n} {plural(n, 'формат', 'формата', 'форматов')} · Enter — конвертировать"
            else:
                text = f"{count_text(n, 'formats')} available · Enter to convert"
            self.status(text)

    def _targets(self) -> list[str]:
        if not self.files:
            return []
        sets = [set(targets_for(f.suffix.lower().lstrip("."))) for f in self.files]
        return sorted(set.intersection(*sets))

    def pick_file(self):
        with self._dialog():
            paths = filedialog.askopenfilenames(title=tr("file_pick"))
        if paths:
            self.set_files(list(paths))

    def need_files(self) -> bool:
        if not self.files or not all(f.exists() for f in self.files):
            self.status(tr("pick_first"), err=True)
            return False
        return True

    def convert_selected(self, target: str | None = None, _index=None):
        if not self.need_files() or self.converting:
            return
        if target is None:
            if not self.list.items or self.list.selected < 0:
                self.status(tr("no_formats"), err=True)
                return
            target = self.list.items[self.list.selected]

        files = list(self.files)
        total = len(files)
        cancel = threading.Event()
        self.converting = True
        self._cancel = cancel
        self._target = target
        out_dir = CFG.get("out_dir") or None
        if out_dir and not Path(out_dir).is_dir():
            out_dir = None  # папку удалили: сохраняем рядом с файлом
        quality = dict(CFG["quality"])
        self._set_progress(0, tr("converting_to", t=target))
        self._show_cancel(True)

        def progress(i, pct):
            overall = (i + pct / 100) / total * 100
            self.results.put(("prog", (overall, i + 1, total, pct)))

        def work():
            # Конвертация идёт в фоне, окно при этом не зависает
            ok, last, errors, items = 0, None, [], []
            try:
                for i, src in enumerate(files):
                    try:
                        out = convert(src, target, lambda p, i=i: progress(i, p), cancel,
                                      out_dir, quality)
                        ok += 1
                        last = out
                        items.append((src, out))
                    except Cancelled:
                        raise
                    except PermissionError:
                        errors.append(tr("busy_file"))
                    except Exception as e:
                        log_error(f"{src.name} -> {target}: {e!r}")
                        errors.append(str(e) or tr("unknown_error"))
                self.results.put(("done", (ok, total, last, errors, items, target)))
            except Cancelled:
                self.results.put(("cancel", (ok, last, items, target)))

        threading.Thread(target=work, daemon=True).start()

    def cancel(self):
        if self.converting and self._cancel is not None:
            self._cancel.set()
            self.status(tr("cancelling"))

    def open_result(self):
        if self.last_out and self.last_out.exists():
            os.startfile(self.last_out)

    def _refresh_out_lbl(self):
        self.out_lbl.config(text=tr("out_in", n=self._out_text()) if CFG.get("out_dir")
                            and Path(CFG["out_dir"]).is_dir() else tr("out_near"))

    def choose_out_dir(self):
        if self.converting:
            return
        with self._dialog():
            folder = filedialog.askdirectory(title=tr("out_pick"), parent=self.root)
        if folder:
            CFG["out_dir"] = folder
            save_settings()
            self._refresh_out_lbl()
            self.refresh_settings()

    def reset_out_dir(self):
        CFG["out_dir"] = ""
        save_settings()
        self._refresh_out_lbl()
        self.refresh_settings()

    def info(self):
        if not self.need_files():
            return
        f = self.files[0]
        st = f.stat()
        size_mb = st.st_size / (1024 * 1024)
        self.status(tr("info", mb=size_mb, date=datetime.fromtimestamp(st.st_mtime).strftime("%d.%m.%Y %H:%M")))

    def rename(self):
        if not self.need_files() or len(self.files) != 1:
            return
        with self._dialog():
            new = simpledialog.askstring(tr("rename_title"), tr("rename_prompt"),
                                         initialvalue=self.files[0].name, parent=self.root)
        new = (new or "").strip()
        if not new or new == self.files[0].name:
            return
        try:
            new_path = self.files[0].with_name(new)
            if new_path.exists():
                self.status(tr("exists"), err=True)
                return
            self.files[0].rename(new_path)
        except (OSError, ValueError):
            self.status(tr("rename_fail"), err=True)
            return
        self.set_files([new_path])

    def open_folder(self):
        if self.need_files():
            os.startfile(self.files[0].parent)

    def copy_path(self):
        if self.need_files():
            self.root.clipboard_clear()
            self.root.clipboard_append(str(self.files[0]))
            self.status(tr("path_copied"))


# ---------- СЛУЖЕБНОЕ ----------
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
            pystray.MenuItem(lambda item: f"{tr('tray_open')} ({hotkey_label()})",
                             lambda icon, item: events.put("show"), default=True),
            pystray.MenuItem(lambda item: tr("tray_quit"), lambda icon, item: events.put("quit")),
        )
        tray = pystray.Icon(APP_NAME, icon_img, APP_NAME, menu)
        tray.run_detached()
        return tray
    except Exception:
        log_error("tray unavailable")
        return None  # программа продолжит работать и без трея


_single_instance_mutex = None  # держим ссылку, иначе мьютекс освободится


def already_running() -> bool:
    """Только одна копия программы: иначе каждая копия откроет своё окно."""
    global _single_instance_mutex
    kernel32 = ctypes.windll.kernel32
    _single_instance_mutex = kernel32.CreateMutexW(None, False, "FileHubNest.SingleInstance")
    return kernel32.GetLastError() == 183  # ERROR_ALREADY_EXISTS


def forward_paths(paths: list[str]):
    """Второй запуск передаёт файлы работающей копии: по одному файлу на имя, без гонок."""
    INBOX_DIR.mkdir(parents=True, exist_ok=True)
    for p in paths:
        name = f"{time.time_ns()}_{os.getpid()}.txt"
        (INBOX_DIR / name).write_text(p, encoding="utf-8")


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
    global LANG
    args = [a for a in sys.argv[1:] if os.path.exists(a)]
    LANG = detect_lang()

    if already_running():
        if args:
            forward_paths(args)
        else:
            ctypes.windll.user32.MessageBoxW(
                0, tr("already", hk=hotkey_label()), APP_NAME, 0x40)
        return

    APP_DIR.mkdir(parents=True, exist_ok=True)
    trim_log()
    INBOX_DIR.mkdir(parents=True, exist_ok=True)

    listener = keyboard.Listener(on_press=on_press, on_release=on_release)
    listener.daemon = True
    listener.start()

    enable_sharp_text()  # до создания окна Tk
    root = tk.Tk()
    app = App(root)
    app.tray = start_tray()
    if args:
        app._last_forward = time.time()
        app.set_files(args)
        app.show()
    root.mainloop()


if __name__ == "__main__":
    main()
