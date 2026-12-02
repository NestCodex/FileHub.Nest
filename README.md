# FileHub.Nest

A minimal black desktop tool for Windows. Press **Ctrl+Shift+X** to open a small window, pick a file, and convert it to another format or run a quick action.

## Features

- Convert images, PDF, tables (CSV, XLSX, JSON), text documents, audio, video and GIF
- Quick actions: file info, rename, open folder, copy path
- Opens from the tray icon, the hotkey, or **Open in FileHub.Nest** in the right-click menu
- Smooth animated window, low memory and CPU use

## Install

1. Download `FileHub.Nest-Setup.exe` from the [latest release](../../releases/latest).
2. Run it and choose the options you want (autostart, context menu, desktop shortcut, ffmpeg and pandoc).
3. Press **Ctrl+Shift+X**.

ffmpeg and pandoc are needed only for audio, video and document conversion. The installer can download them for you.

To uninstall, use **Apps & features** in Windows or the shortcut in the Start menu.

## Build from source

Requires Python 3.11 or newer on Windows.

```bat
install.bat
```

The script builds `FileHub.Nest-Setup.exe` in the project folder.

## Notes

- Windows only.
- Antivirus software may flag the executable because it uses a global keyboard hook. This is a false positive.
- The installer is not code-signed, so Windows SmartScreen may show a warning. Choose **More info → Run anyway**.

## License

MIT (or choose your own).
