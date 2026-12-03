import ctypes
import json
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
import urllib.request
import winreg
import zipfile
from pathlib import Path
from tkinter import filedialog

APP_NAME = "FileHub.Nest"
APP_EXE = APP_NAME + ".exe"
UNINSTALL_EXE = "uninstall.exe"
VERSION = "1.1.0"
PUBLISHER = "nestxgod"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE = "FileHub.Nest"  # то же имя использует сама программа в своём переключателе автозапуска
RUN_VALUE_OLD = "FileHubNest"  # имя из версии 1.x, удаляем при выключении
MENU_KEY = r"Software\Classes\*\shell\FileHubNest"
UNINST_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\FileHubNest"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
DETACHED = 0x00000008  # DETACHED_PROCESS

C = {
    "bg": "#000000", "line": "#1a1a1a", "text": "#ececec", "dim": "#6b6b6b",
    "white": "#ffffff", "btn_hover": "#d9d9d9", "err": "#ff5c5c", "track": "#1a1a1a",
}
FONT = "Segoe UI"
W, H = 520, 440

# ---------- ЯЗЫК УСТАНОВЩИКА (по языку Windows) ----------
LANG = "en"
STR = {
    "ru": {
        "brand_install": "FILEHUB · УСТАНОВКА", "brand_uninstall": "FILEHUB · УДАЛЕНИЕ",
        "title_install": "Установка", "title_update": "Обновление", "title_uninstall": "Удаление",
        "sub_install": "Конвертер файлов в один клик.\nОткрывается по Ctrl+Shift+X.",
        "sub_update": "Обновить FileHub.Nest до версии {v}?\nНастройки сохранятся.",
        "sub_uninstall": "Удалить FileHub.Nest и его параметры с этого компьютера?",
        "btn_install": "Установить", "btn_update": "Обновить", "btn_uninstall": "Удалить",
        "folder_hint": "Папка установки (нажмите, чтобы изменить)", "folder_pick": "Папка установки",
        "opt_autostart": "Запускать вместе с Windows",
        "opt_menu": "Добавить «Открыть в FileHub.Nest» в меню правой кнопки",
        "opt_desktop": "Ярлык на рабочем столе",
        "opt_tools": "Скачать ffmpeg и pandoc: аудио, видео, документы",
        "prog_install": "Установка…", "prog_update": "Обновление…", "prog_uninstall": "Удаление…",
        "done_err": "Ошибка", "done_ok": "Готово", "done_removed": "Удалено",
        "btn_close": "Закрыть", "btn_launch": "Запустить", "close_link": "закрыть",
        "removed_msg": "FileHub.Nest удалён с этого компьютера.",
        "installed_msg": "FileHub.Nest установлен в:\n{folder}\n\nНажмите Ctrl+Shift+X, чтобы открыть окно.",
        "p_stop": "Закрываю запущенную программу…", "p_mkdir": "Создаю папку…",
        "p_copy": "Копирую файлы…", "p_dl_app": "Загрузка FileHub.Nest…",
        "p_dl_app_pct": "Загрузка FileHub.Nest… {p}%", "p_shortcuts": "Создаю ярлыки и параметры…",
        "p_present": "{name} уже установлен", "p_dl": "Загрузка {name}…",
        "p_dl_pct": "Загрузка {name}… {p}%", "p_unzip": "Распаковка {name}…",
        "p_uninst_stop": "Закрываю программу…", "p_uninst_reg": "Удаляю параметры…",
        "p_uninst_links": "Удаляю ярлыки…", "p_uninst_files": "Удаляю файлы…",
        "err_app_url": "В установщик не вшита ссылка на программу. Соберите его заново.",
        "err_app_dl": "Не удалось скачать программу. Проверьте интернет и запустите установку ещё раз.",
        "err_tools": "Не удалось скачать: {names}. Проверьте интернет и запустите установку ещё раз. "
                     "Без них не будут работать аудио, видео и документы.",
        "ctx_label": "Открыть в FileHub.Nest", "uninstall_lnk": "Удалить FileHub.Nest",
    },
    "en": {
        "brand_install": "FILEHUB · SETUP", "brand_uninstall": "FILEHUB · UNINSTALL",
        "title_install": "Setup", "title_update": "Update", "title_uninstall": "Uninstall",
        "sub_install": "File converter in one click.\nOpens with Ctrl+Shift+X.",
        "sub_update": "Update FileHub.Nest to version {v}?\nYour settings will be kept.",
        "sub_uninstall": "Remove FileHub.Nest and its settings from this computer?",
        "btn_install": "Install", "btn_update": "Update", "btn_uninstall": "Uninstall",
        "folder_hint": "Install folder (click to change)", "folder_pick": "Install folder",
        "opt_autostart": "Start with Windows",
        "opt_menu": "Add “Open in FileHub.Nest” to the right-click menu",
        "opt_desktop": "Desktop shortcut",
        "opt_tools": "Download ffmpeg and pandoc: audio, video, documents",
        "prog_install": "Installing…", "prog_update": "Updating…", "prog_uninstall": "Removing…",
        "done_err": "Error", "done_ok": "Done", "done_removed": "Removed",
        "btn_close": "Close", "btn_launch": "Launch", "close_link": "close",
        "removed_msg": "FileHub.Nest has been removed from this computer.",
        "installed_msg": "FileHub.Nest is installed in:\n{folder}\n\nPress Ctrl+Shift+X to open the window.",
        "p_stop": "Closing the running program…", "p_mkdir": "Creating folder…",
        "p_copy": "Copying files…", "p_dl_app": "Downloading FileHub.Nest…",
        "p_dl_app_pct": "Downloading FileHub.Nest… {p}%", "p_shortcuts": "Creating shortcuts and settings…",
        "p_present": "{name} is already installed", "p_dl": "Downloading {name}…",
        "p_dl_pct": "Downloading {name}… {p}%", "p_unzip": "Unpacking {name}…",
        "p_uninst_stop": "Closing the program…", "p_uninst_reg": "Removing settings…",
        "p_uninst_links": "Removing shortcuts…", "p_uninst_files": "Removing files…",
        "err_app_url": "No program link is built into the installer. Rebuild it.",
        "err_app_dl": "Could not download the program. Check your internet and run setup again.",
        "err_tools": "Could not download: {names}. Check your internet and run setup again. "
                     "Audio, video and document conversion need them.",
        "ctx_label": "Open in FileHub.Nest", "uninstall_lnk": "Uninstall FileHub.Nest",
    },
}


def t(key: str, **kw) -> str:
    s = STR.get(LANG, STR["en"]).get(key) or STR["en"].get(key) or key
    return s.format(**kw) if kw else s


def detect_lang() -> str:
    try:
        lid = ctypes.windll.kernel32.GetUserDefaultUILanguage()
        return "ru" if (lid & 0x3FF) == 0x19 else "en"
    except Exception:
        return "en"


def ease_out(t_):
    return 1 - (1 - t_) ** 3


def bundled(name):
    """Файлы, вшитые внутрь установщика, лежат во временной папке PyInstaller."""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(sys.argv[0])))
    return os.path.join(base, name)


def is_uninstall():
    return "--uninstall" in sys.argv or os.path.basename(sys.executable).lower() == UNINSTALL_EXE


def default_dir():
    return os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), APP_NAME)


def start_menu_dir():
    return os.path.join(os.environ.get("APPDATA", ""), "Microsoft", "Windows", "Start Menu", "Programs")


def desktop_dir():
    return os.path.join(os.path.expanduser("~"), "Desktop")


def installed_version():
    """Версия уже установленной программы (из «Приложения и возможности») или пустая строка."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, UNINST_KEY) as k:
            return winreg.QueryValueEx(k, "DisplayVersion")[0]
    except OSError:
        return ""


def ps_quote(s):
    return s.replace("'", "''")


def make_shortcut(lnk, target, args=""):
    cmd = (f"$s=(New-Object -ComObject WScript.Shell).CreateShortcut('{ps_quote(lnk)}');"
           f"$s.TargetPath='{ps_quote(target)}';$s.Arguments='{ps_quote(args)}';"
           f"$s.WorkingDirectory='{ps_quote(os.path.dirname(target))}';"
           f"$s.IconLocation='{ps_quote(target)},0';$s.Save()")
    subprocess.run(["powershell", "-NoProfile", "-Command", cmd],
                   creationflags=NO_WINDOW, capture_output=True)


def set_autostart(exe, on):
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if on:
            winreg.SetValueEx(k, RUN_VALUE, 0, winreg.REG_SZ, f'"{exe}"')
        for name in (RUN_VALUE, RUN_VALUE_OLD):
            if on and name == RUN_VALUE:
                continue
            try:
                winreg.DeleteValue(k, name)
            except FileNotFoundError:
                pass


def set_context_menu(exe, on):
    if on:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, MENU_KEY) as k:
            winreg.SetValueEx(k, "", 0, winreg.REG_SZ, t("ctx_label"))
            winreg.SetValueEx(k, "Icon", 0, winreg.REG_SZ, exe)
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, MENU_KEY + r"\command") as k:
            winreg.SetValueEx(k, "", 0, winreg.REG_SZ, f'"{exe}" "%1"')
    else:
        for sub in (MENU_KEY + r"\command", MENU_KEY):
            try:
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, sub)
            except FileNotFoundError:
                pass


def set_uninstall_entry(folder, on):
    """Запись в «Приложения и возможности» Windows."""
    if on:
        values = {
            "DisplayName": APP_NAME,
            "DisplayVersion": VERSION,
            "Publisher": PUBLISHER,
            "InstallLocation": folder,
            "DisplayIcon": os.path.join(folder, APP_EXE),
            "UninstallString": f'"{os.path.join(folder, UNINSTALL_EXE)}" --uninstall',
        }
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, UNINST_KEY) as k:
            for name, val in values.items():
                winreg.SetValueEx(k, name, 0, winreg.REG_SZ, val)
    else:
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, UNINST_KEY)
        except FileNotFoundError:
            pass


def stop_app():
    subprocess.run(["taskkill", "/F", "/IM", APP_EXE], creationflags=NO_WINDOW, capture_output=True)


# Туда же смотрит и сама программа (TOOLS_DIR в filehub_nest.py)
TOOLS_DIR = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), APP_NAME, "tools")
FFMPEG_URL = "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip"
PANDOC_API = "https://api.github.com/repos/jgm/pandoc/releases/latest"


def tool_present(exe):
    return bool(shutil.which(exe)) or any(Path(TOOLS_DIR).rglob(exe + ".exe"))


def download(url, dest, on_percent=None):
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
                if pct != last:  # сообщаем только при смене процента
                    last = pct
                    on_percent(pct)


def extract_exe(zip_path, exe_name, out_dir):
    """Достаёт из архива один exe: остальное (ffplay, ffprobe, документация) не нужно."""
    os.makedirs(out_dir, exist_ok=True)
    with zipfile.ZipFile(zip_path) as zf:
        for member in zf.namelist():
            if os.path.basename(member).lower() == exe_name.lower():
                with zf.open(member) as src, open(os.path.join(out_dir, exe_name), "wb") as dst:
                    shutil.copyfileobj(src, dst)
                return
    raise RuntimeError(exe_name + " не найден в архиве")


def pandoc_url():
    req = urllib.request.Request(PANDOC_API, headers={"User-Agent": APP_NAME,
                                                      "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        data = json.load(r)
    for asset in data.get("assets", []):
        if asset["name"].endswith("windows-x86_64.zip"):
            return asset["browser_download_url"]
    raise RuntimeError("pandoc archive not found")


def install_tools(report, lo, hi):
    """Скачивает ffmpeg и pandoc в папку программы. Возвращает список того, что не удалось."""
    failed = []
    jobs = [("ffmpeg", lambda: FFMPEG_URL), ("pandoc", pandoc_url)]
    step = (hi - lo) / len(jobs)
    for i, (name, get_url) in enumerate(jobs):
        start = lo + step * i
        if tool_present(name):
            report(start + step, t("p_present", name=name))
            continue
        tmp = os.path.join(tempfile.gettempdir(), f"fhn_{name}.zip")
        try:
            report(start, t("p_dl", name=name))
            download(get_url(), tmp,
                     lambda p, s=start, n=name: report(s + step * 0.9 * p / 100,
                                                       t("p_dl_pct", name=n, p=p)))
            report(start + step * 0.92, t("p_unzip", name=name))
            extract_exe(tmp, name + ".exe", os.path.join(TOOLS_DIR, name))
        except Exception:
            failed.append(name)
        finally:
            try:
                os.remove(tmp)
            except OSError:
                pass
    return failed


def payload_url():
    """Ссылка на FileHub.Nest.exe, записанная в установщик при сборке (лёгкий режим)."""
    try:
        return Path(bundled("payload_url.txt")).read_text(encoding="utf-8-sig").strip()
    except OSError:
        return ""


def fetch_app(dest, report, lo, hi):
    """Скачивает программу по ссылке во временный файл, проверяет его и ставит на место."""
    url = payload_url()
    if not url:
        raise RuntimeError(t("err_app_url"))
    tmp = dest + ".part"
    try:
        report(lo, t("p_dl_app"))
        download(url, tmp, lambda p: report(lo + (hi - lo) * p / 100, t("p_dl_app_pct", p=p)))
        with open(tmp, "rb") as f:
            magic = f.read(2)
        if magic != b"MZ" or os.path.getsize(tmp) < 1_000_000:
            raise ValueError("не exe")
        os.replace(tmp, dest)
    except Exception:
        raise RuntimeError(t("err_app_dl"))
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


def do_install(folder, opts, report):
    report(0.05, t("p_stop"))
    stop_app()
    report(0.15, t("p_mkdir"))
    os.makedirs(folder, exist_ok=True)
    exe = os.path.join(folder, APP_EXE)
    uninstall_exe = os.path.join(folder, UNINSTALL_EXE)
    if os.path.exists(bundled(APP_EXE)):
        # полный установщик: программа вшита внутрь
        report(0.25, t("p_copy"))
        shutil.copy2(bundled(APP_EXE), exe)
        shutil.copy2(bundled(UNINSTALL_EXE), uninstall_exe)
    else:
        # лёгкий установщик: программу скачиваем, а деинсталлятором служит его копия
        fetch_app(exe, report, 0.15, 0.34)
        report(0.34, t("p_copy"))
        shutil.copy2(sys.executable, uninstall_exe)
    failed = install_tools(report, 0.35, 0.80) if opts["tools"] else []
    report(0.85, t("p_shortcuts"))
    menu = os.path.join(start_menu_dir(), APP_NAME)
    os.makedirs(menu, exist_ok=True)
    make_shortcut(os.path.join(menu, APP_NAME + ".lnk"), exe)
    make_shortcut(os.path.join(menu, t("uninstall_lnk") + ".lnk"),
                  os.path.join(folder, UNINSTALL_EXE), "--uninstall")
    if opts["desktop"]:
        make_shortcut(os.path.join(desktop_dir(), APP_NAME + ".lnk"), exe)
    set_autostart(exe, opts["autostart"])
    set_context_menu(exe, opts["menu"])
    set_uninstall_entry(folder, True)
    report(1.0, t("done_ok"))
    if failed:
        return t("err_tools", names=", ".join(failed))
    return ""


def do_uninstall(folder, report):
    report(0.10, t("p_uninst_stop"))
    stop_app()
    report(0.40, t("p_uninst_reg"))
    set_autostart(None, False)
    set_context_menu(None, False)
    set_uninstall_entry(folder, False)
    report(0.60, t("p_uninst_links"))
    shutil.rmtree(os.path.join(start_menu_dir(), APP_NAME), ignore_errors=True)
    try:
        os.remove(os.path.join(desktop_dir(), APP_NAME + ".lnk"))
    except OSError:
        pass
    report(0.85, t("p_uninst_files"))
    shutil.rmtree(TOOLS_DIR, ignore_errors=True)
    # этот же uninstall.exe лежит в папке, поэтому папку удаляем уже после выхода
    subprocess.Popen(f'cmd /c ping 127.0.0.1 -n 3 >nul & rmdir /s /q "{folder}"',
                     creationflags=NO_WINDOW | DETACHED)
    report(1.0, t("done_ok"))


def round_corners(root):
    """Скруглённые углы окна на Windows 11."""
    try:
        hwnd = ctypes.windll.user32.GetParent(root.winfo_id())
        pref = ctypes.c_int(2)  # DWMWCP_ROUND
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(pref), ctypes.sizeof(pref))
    except Exception:
        pass


class SetupApp:
    def __init__(self, root, uninstall):
        self.root = root
        self.uninstall = uninstall
        if uninstall and getattr(sys, "frozen", False):
            self.folder = os.path.dirname(sys.executable)
        else:
            self.folder = default_dir()
        # программа уже стоит: это обновление, настройки и папка сохраняются
        self.updating = (not uninstall) and os.path.exists(os.path.join(default_dir(), APP_EXE))
        self.opts = {"autostart": True, "menu": True, "desktop": True, "tools": False}
        self.events: queue.Queue = queue.Queue()
        self.target = 0.0
        self.shown = 0.0
        self.current = None
        self._drag = None
        self._done_cmd = None

        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
        root.title(APP_NAME)
        try:
            root.iconbitmap(bundled("FileHub.Nest.ico"))
        except Exception:
            pass
        root.overrideredirect(True)
        root.attributes("-topmost", True)
        root.attributes("-alpha", 0.0)
        root.configure(bg=C["bg"])
        root.geometry(f"{W}x{H}+{(sw - W) // 2}+{(sh - H) // 3}")
        root.bind("<Escape>", lambda e: root.destroy())

        wrap = tk.Frame(root, bg=C["bg"], highlightthickness=1, highlightbackground=C["line"])
        wrap.pack(fill="both", expand=True)

        head = tk.Frame(wrap, bg=C["bg"])
        head.pack(fill="x", padx=22, pady=(14, 0))
        brand = tk.Label(head, text=t("brand_uninstall") if uninstall else t("brand_install"),
                         bg=C["bg"], fg=C["dim"], font=(FONT, 8, "bold"))
        brand.pack(side="left")
        close = tk.Label(head, text="esc", bg=C["bg"], fg=C["dim"], font=(FONT, 8), cursor="hand2")
        close.pack(side="right")
        close.bind("<Button-1>", lambda e: root.destroy())
        for w in (head, brand):
            w.bind("<ButtonPress-1>", self._drag_start)
            w.bind("<B1-Motion>", self._drag_move)

        self.body = tk.Frame(wrap, bg=C["bg"])
        self.body.pack(fill="both", expand=True)

        self.pages = {"main": self._page_main(), "progress": self._page_progress(), "done": self._page_done()}
        self._fill_main()
        self.go("main", instant=True)

        root.after(40, lambda: self._fade_in(time.perf_counter()))
        root.after(40, self._pump)

    # --- страницы ---
    def _button(self, parent, text, cmd):
        b = tk.Label(parent, text=text, bg=C["white"], fg="#000000", font=(FONT, 10, "bold"),
                     padx=26, pady=9, cursor="hand2")
        b.bind("<Button-1>", lambda e: cmd())
        b.bind("<Enter>", lambda e: b.config(bg=C["btn_hover"]))
        b.bind("<Leave>", lambda e: b.config(bg=C["white"]))
        return b

    def _toggle(self, parent, key, text):
        row = tk.Frame(parent, bg=C["bg"])
        row.pack(fill="x", pady=3)
        dot = tk.Label(row, text="", bg=C["bg"], font=(FONT, 11), width=2, cursor="hand2")
        dot.pack(side="left")
        lbl = tk.Label(row, text=text, bg=C["bg"], fg=C["text"], font=(FONT, 10), cursor="hand2")
        lbl.pack(side="left")

        def render():
            on = self.opts[key]
            dot.config(text="●" if on else "○", fg=C["white"] if on else C["dim"])

        def click(e=None):
            self.opts[key] = not self.opts[key]
            render()

        for w in (row, dot, lbl):
            w.bind("<Button-1>", click)
        render()

    def _page_main(self):
        page = tk.Frame(self.body, bg=C["bg"])
        # Нижнюю панель упаковываем первой, чтобы она не выпадала из окна
        bottom = tk.Frame(page, bg=C["bg"])
        bottom.pack(side="bottom", fill="x", padx=36, pady=(0, 26))
        self.main_btn = self._button(bottom, "", self.start_work)
        self.main_btn.pack(side="left")
        inner = tk.Frame(page, bg=C["bg"])
        inner.pack(fill="both", expand=True, padx=36, pady=(26, 0))
        self.main_title = tk.Label(inner, text="", bg=C["bg"], fg=C["text"], font=(FONT, 24, "bold"), anchor="w")
        self.main_title.pack(fill="x")
        self.main_sub = tk.Label(inner, text="", bg=C["bg"], fg=C["dim"], font=(FONT, 10),
                                 anchor="w", justify="left", wraplength=W - 72)
        self.main_sub.pack(fill="x", pady=(4, 22))
        if not self.uninstall:
            row = tk.Frame(inner, bg=C["bg"])
            row.pack(fill="x", pady=(0, 14))
            tk.Label(row, text=t("folder_hint"), bg=C["bg"], fg=C["dim"],
                     font=(FONT, 9), anchor="w").pack(fill="x")
            self.folder_lbl = tk.Label(row, text=self.folder, bg=C["bg"], fg=C["text"], font=(FONT, 10),
                                       anchor="w", cursor="hand2")
            self.folder_lbl.pack(fill="x", pady=(2, 0))
            self.folder_lbl.bind("<Button-1>", self._pick_folder)
            self.folder_lbl.bind("<Enter>", lambda e: self.folder_lbl.config(fg=C["white"]))
            self.folder_lbl.bind("<Leave>", lambda e: self.folder_lbl.config(fg=C["text"]))
            opts = tk.Frame(inner, bg=C["bg"])
            opts.pack(fill="x")
            self._toggle(opts, "autostart", t("opt_autostart"))
            self._toggle(opts, "menu", t("opt_menu"))
            self._toggle(opts, "desktop", t("opt_desktop"))
            self._toggle(opts, "tools", t("opt_tools"))
        return page

    def _fill_main(self):
        if self.uninstall:
            self.main_title.config(text=t("title_uninstall"))
            self.main_sub.config(text=t("sub_uninstall"))
            self.main_btn.config(text=t("btn_uninstall"))
        elif self.updating:
            self.main_title.config(text=t("title_update"))
            self.main_sub.config(text=t("sub_update", v=VERSION))
            self.main_btn.config(text=t("btn_update"))
        else:
            self.main_title.config(text=t("title_install"))
            self.main_sub.config(text=t("sub_install"))
            self.main_btn.config(text=t("btn_install"))

    def _page_progress(self):
        page = tk.Frame(self.body, bg=C["bg"])
        inner = tk.Frame(page, bg=C["bg"])
        inner.pack(fill="both", expand=True, padx=36, pady=(26, 0))
        self.prog_title = tk.Label(inner, text=t("prog_install"), bg=C["bg"], fg=C["text"],
                                   font=(FONT, 24, "bold"), anchor="w")
        self.prog_title.pack(fill="x")
        self.bar = tk.Canvas(inner, width=W - 72, height=3, bg=C["track"], highlightthickness=0)
        self.bar.pack(fill="x", pady=(28, 12))
        self.bar_fill = self.bar.create_rectangle(0, 0, 0, 3, fill=C["white"], width=0)
        self.prog_msg = tk.Label(inner, text="", bg=C["bg"], fg=C["dim"], font=(FONT, 10), anchor="w")
        self.prog_msg.pack(fill="x")
        return page

    def _page_done(self):
        page = tk.Frame(self.body, bg=C["bg"])
        bottom = tk.Frame(page, bg=C["bg"])
        bottom.pack(side="bottom", fill="x", padx=36, pady=(0, 26))
        self.done_btn = self._button(bottom, "", lambda: self._done_cmd())
        self.done_btn.pack(side="left")
        close = tk.Label(bottom, text=t("close_link"), bg=C["bg"], fg=C["dim"], font=(FONT, 10), cursor="hand2")
        close.pack(side="left", padx=18)
        close.bind("<Button-1>", lambda e: self.root.destroy())
        inner = tk.Frame(page, bg=C["bg"])
        inner.pack(fill="both", expand=True, padx=36, pady=(26, 0))
        self.done_title = tk.Label(inner, text="", bg=C["bg"], fg=C["text"], font=(FONT, 24, "bold"), anchor="w")
        self.done_title.pack(fill="x")
        self.done_msg = tk.Label(inner, text="", bg=C["bg"], fg=C["dim"], font=(FONT, 10),
                                 anchor="w", justify="left", wraplength=W - 72)
        self.done_msg.pack(fill="x", pady=(4, 0))
        return page

    # --- переходы между страницами ---
    def go(self, name, instant=False):
        old = self.pages.get(self.current)
        new = self.pages[name]
        self.current = name
        new.place(x=0 if instant else W, y=0, relwidth=1, relheight=1)
        new.lift()
        if not instant:
            self._slide(new, old)

    def _slide(self, new, old, ms=420):
        start = time.perf_counter()
        dur = ms / 1000

        def step():
            t_ = min(1.0, (time.perf_counter() - start) / dur)
            e = ease_out(t_)
            new.place_configure(x=round(W * (1 - e)))
            if old is not None:
                old.place_configure(x=round(-W * 0.25 * e))
            if t_ < 1.0:
                self.root.after(8, step)
            elif old is not None:
                old.place_forget()

        step()

    def _fade_in(self, t0):
        t_ = min(1.0, (time.perf_counter() - t0) / 0.32)
        self.root.attributes("-alpha", ease_out(t_))
        if t_ < 1.0:
            self.root.after(8, lambda: self._fade_in(t0))
        else:
            round_corners(self.root)

    # --- действия ---
    def _pick_folder(self, e=None):
        chosen = filedialog.askdirectory(initialdir=self.folder, title=t("folder_pick"))
        if chosen:
            if os.path.basename(chosen).lower() != APP_NAME.lower():
                chosen = os.path.join(chosen, APP_NAME)
            self.folder = chosen
            self.folder_lbl.config(text=self.folder)

    def start_work(self):
        self.prog_title.config(text=t("prog_uninstall") if self.uninstall
                               else (t("prog_update") if self.updating else t("prog_install")))
        self.prog_msg.config(text="")
        self.target = 0.0
        self.shown = 0.0
        self.go("progress")

        def report(frac, msg):
            self.events.put(("p", frac, msg))

        def work():
            try:
                note = ""
                if self.uninstall:
                    do_uninstall(self.folder, report)
                else:
                    note = do_install(self.folder, dict(self.opts), report)
                self.events.put(("ok", note))
            except Exception as e:
                self.events.put(("err", str(e)))

        threading.Thread(target=work, daemon=True).start()

    def _launch_and_close(self):
        exe = os.path.join(self.folder, APP_EXE)
        if os.path.exists(exe):
            subprocess.Popen([exe], creationflags=DETACHED, close_fds=True)
        self.root.destroy()

    def _finish(self, ok, err, note=""):
        self.target = 1.0
        if not ok:
            self.done_title.config(text=t("done_err"))
            self.done_msg.config(text=err, fg=C["err"])
            self.done_btn.config(text=t("btn_close"))
            self._done_cmd = self.root.destroy
        elif self.uninstall:
            self.done_title.config(text=t("done_removed"))
            self.done_msg.config(text=t("removed_msg"), fg=C["dim"])
            self.done_btn.config(text=t("btn_close"))
            self._done_cmd = self.root.destroy
        else:
            self.done_title.config(text=t("done_ok"))
            self.done_msg.config(text=t("installed_msg", folder=self.folder)
                                 + (f"\n\n{note}" if note else ""), fg=C["dim"])
            self.done_btn.config(text=t("btn_launch"))
            self._done_cmd = self._launch_and_close
        self.root.after(350, lambda: self.go("done"))

    def _pump(self):
        try:
            while True:
                ev = self.events.get_nowait()
                if ev[0] == "p":
                    _, frac, msg = ev
                    if frac is not None:
                        self.target = max(self.target, frac)
                    self.prog_msg.config(text=msg)
                elif ev[0] == "ok":
                    self._finish(True, "", ev[1] if len(ev) > 1 else "")
                elif ev[0] == "err":
                    self._finish(False, ev[1])
        except queue.Empty:
            pass
        # плавное движение полоски прогресса
        self.shown += (self.target - self.shown) * 0.12
        self.bar.coords(self.bar_fill, 0, 0, self.bar.winfo_width() * self.shown, 3)
        self.root.after(16, self._pump)

    def _drag_start(self, e):
        self._drag = (e.x_root - self.root.winfo_x(), e.y_root - self.root.winfo_y())

    def _drag_move(self, e):
        if self._drag:
            self.root.geometry(f"+{e.x_root - self._drag[0]}+{e.y_root - self._drag[1]}")


def enable_sharp_text():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def main():
    global LANG
    LANG = detect_lang()
    enable_sharp_text()
    root = tk.Tk()
    SetupApp(root, is_uninstall())
    root.mainloop()


if __name__ == "__main__":
    main()
