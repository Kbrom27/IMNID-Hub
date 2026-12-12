#!/usr/bin/env python3
"""
IMNID Hub Standalone Application Launcher
Health Information Interoperability & Data Platform

Provides a unified runner for Windows tray background service, Linux systemd daemon,
and console/development deployments:
- Ensures persistent writable storage (logs, SQLite WAL DB, checkpoints, exports)
- Detects an already-running background instance on the target port and opens its UI
- Redirects stdout/stderr safely to a log file when launched windowless (--noconsole / pythonw)
- Hosts a Windows System Tray icon (Open / View Logs / Status / Stop Background Service)
  so closing browser tabs never interrupts scheduled sync tasks
"""

from __future__ import annotations

import argparse
import multiprocessing
import os
import signal
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path
from typing import Optional

APP_ROOT = Path(__file__).resolve().parent
if getattr(sys, "frozen", False):
    base_dir = Path(getattr(sys, "_MEIPASS", APP_ROOT))
else:
    base_dir = APP_ROOT

for p in [
    base_dir,
    base_dir / "backend",
    base_dir / "backend" / "modules" / "interop",
    base_dir / "backend" / "modules" / "interop" / "o3app",
    APP_ROOT,
    APP_ROOT / "backend",
    APP_ROOT / "backend" / "modules" / "interop",
    APP_ROOT / "backend" / "modules" / "interop" / "o3app",
]:
    try:
        p_str = str(p.resolve())
    except Exception:
        p_str = str(p)
    if p_str not in sys.path:
        sys.path.insert(0, p_str)

try:
    from backend.modules.interop import register_interop_aliases
    register_interop_aliases()
except Exception:
    pass


def _resolve_early_log_path() -> Path:
    data_env = (os.getenv("DATA_DIR") or "").strip()
    if data_env:
        root = Path(data_env).expanduser()
    elif Path("/var/lib/imnid-hub/data").is_dir() and os.access("/var/lib/imnid-hub/data", os.W_OK):
        root = Path("/var/lib/imnid-hub/data")
    else:
        root = Path.home() / ".imnid-hub" / "data"
    logs_dir = root / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    return logs_dir / "imnid-hub-service.log"


def _ensure_windowless_stdio() -> Optional[object]:
    """Ensure sys.stdout and sys.stderr are writable even in PyInstaller --noconsole mode."""
    if sys.stdout is not None and sys.stderr is not None:
        return None
    log_path = _resolve_early_log_path()
    stream = open(log_path, "a", encoding="utf-8", buffering=1)
    if sys.stdout is None:
        sys.stdout = stream  # type: ignore[assignment]
    if sys.stderr is None:
        sys.stderr = stream  # type: ignore[assignment]
    return stream


def _is_port_accepting(host: str, port: int, timeout: float = 0.6) -> bool:
    probe_host = "127.0.0.1" if host in ("0.0.0.0", "", "::") else host
    try:
        with socket.create_connection((probe_host, int(port)), timeout=timeout):
            return True
    except OSError:
        return False


def _open_browser_when_ready(
    hub_url: str,
    bind_host: str,
    bind_port: int,
    stop_event: threading.Event,
    timeout_s: float = 15.0,
) -> None:
    def _worker() -> None:
        deadline = time.monotonic() + timeout_s
        while not stop_event.is_set() and time.monotonic() < deadline:
            if _is_port_accepting(bind_host, bind_port, timeout=0.4):
                break
            time.sleep(0.25)
        if not stop_event.is_set():
            try:
                webbrowser.open(hub_url)
            except Exception:
                pass

    threading.Thread(target=_worker, name="imnid-browser-opener", daemon=True).start()


def _open_folder(path: Path) -> None:
    try:
        target = str(path.resolve())
        if sys.platform == "win32":
            os.startfile(target)  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", target])
        else:
            subprocess.Popen(["xdg-open", target])
    except Exception:
        pass


def _load_tray_icon_image():
    from PIL import Image, ImageDraw

    candidates = [
        base_dir / "frontend" / "public" / "icon.jpeg",
        APP_ROOT / "frontend" / "public" / "icon.jpeg",
        APP_ROOT / "icon.ico",
        base_dir / "icon.ico",
        Path("/opt/imnid-hub/icon.jpeg"),
    ]
    for cand in candidates:
        try:
            if cand.is_file():
                with Image.open(cand) as img:
                    return img.convert("RGBA").resize((64, 64))
        except Exception:
            continue

    # Crisp geometric teal fallback badge
    img = Image.new("RGBA", (64, 64), (13, 148, 136, 255))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle([(4, 4), (60, 60)], radius=12, fill=(13, 148, 136, 255), outline=(255, 255, 255, 220), width=3)
    draw.rectangle([(18, 18), (26, 46)], fill=(255, 255, 255, 255))
    draw.rectangle([(38, 18), (46, 46)], fill=(255, 255, 255, 255))
    draw.rectangle([(26, 29), (38, 35)], fill=(255, 255, 255, 255))
    return img


def _run_with_system_tray(server, hub_url: str, bind_port: int, logs_dir: Path, stop_event: threading.Event) -> bool:
    """Run pystray system tray controller on main thread while uvicorn runs in background.

    Returns True if tray ran and exited cleanly, False if tray backend is unavailable.
    """
    try:
        import pystray
    except Exception:
        return False

    try:
        image = _load_tray_icon_image()
    except Exception:
        return False

    def _on_open(icon, item=None):  # noqa: ARG001
        try:
            webbrowser.open(hub_url)
        except Exception:
            pass

    def _on_logs(icon, item=None):  # noqa: ARG001
        _open_folder(logs_dir)

    def _on_stop(icon, item=None):  # noqa: ARG001
        stop_event.set()
        server.should_exit = True
        try:
            icon.visible = False
        except Exception:
            pass
        try:
            icon.stop()
        except Exception:
            pass

    menu = pystray.Menu(
        pystray.MenuItem("Open IMNID Hub", _on_open, default=True),
        pystray.MenuItem("Open Service Logs", _on_logs),
        pystray.MenuItem(f"Background Service Active (:{bind_port})", lambda *_: None, enabled=False),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Stop Background Service", _on_stop),
    )

    icon = pystray.Icon(
        name="IMNID-Hub",
        icon=image,
        title=f"IMNID Hub — Background Service (:{bind_port})",
        menu=menu,
    )

    def _shutdown_signal_handler(_sig, _frame):
        _on_stop(icon)

    for sig_name in ("SIGINT", "SIGTERM"):
        sig = getattr(signal, sig_name, None)
        if sig is not None:
            try:
                signal.signal(sig, _shutdown_signal_handler)
            except Exception:
                pass

    # If the uvicorn thread exits early (e.g. fatal bind error), close tray too
    def _watch_server():
        while not stop_event.is_set() and server.started is False:
            time.sleep(0.2)
        while not stop_event.is_set() and not server.should_exit:
            time.sleep(0.5)
        try:
            icon.stop()
        except Exception:
            pass

    threading.Thread(target=_watch_server, name="imnid-tray-watcher", daemon=True).start()

    try:
        icon.run()
        return True
    except Exception:
        return False


def main() -> int:
    _log_handle = _ensure_windowless_stdio()
    try:
        parser = argparse.ArgumentParser(
            description="IMNID Hub - Health Information Interoperability Platform"
        )
        parser.add_argument("--host", default="0.0.0.0", help="Host IP to bind (default: 0.0.0.0)")
        parser.add_argument("--port", type=int, default=8085, help="Port to bind (default: 8085)")
        parser.add_argument("--no-browser", action="store_true", help="Do not open browser automatically")
        parser.add_argument("--background", action="store_true", help="Start silently in background without opening a browser tab")
        parser.add_argument("--tray", action="store_true", help="Enable desktop system tray icon if available")
        parser.add_argument("--no-tray", action="store_true", help="Disable desktop system tray icon (headless/daemon mode)")
        parser.add_argument("--data-dir", default=None, help="Custom path for data/db/exports storage")
        args = parser.parse_args()

        if args.data_dir:
            os.environ["DATA_DIR"] = str(Path(args.data_dir).resolve())

        from backend.core.config import settings
        from backend.core.database import init_db
        from backend.app import app
        import uvicorn

        bind_host = args.host
        bind_port = args.port or settings.BACKEND_PORT
        display_host = "localhost" if bind_host in ("0.0.0.0", "127.0.0.1") else bind_host
        hub_url = f"http://{display_host}:{bind_port}"
        no_browser = bool(args.no_browser or args.background or os.getenv("IMNID_NO_BROWSER"))

        # Single-instance guard: if IMNID Hub is already running in background, open browser and exit cleanly.
        if _is_port_accepting(bind_host, bind_port):
            print(f"[INFO] IMNID Hub is already running at {hub_url}")
            if not no_browser:
                webbrowser.open(hub_url)
            return 0

        init_db()

        print("=" * 68)
        print("  IMNID Hub - Health Information Interoperability Platform")
        print(f"  Access UI at: {hub_url}")
        print(f"  Data Directory: {settings.DATA_DIR}")
        print("=" * 68)

        stop_event = threading.Event()
        has_tty = bool(sys.stdout is not None and hasattr(sys.stdout, "isatty") and sys.stdout.isatty())
        uv_config = uvicorn.Config(
            app,
            host=bind_host,
            port=bind_port,
            log_level="info",
            use_colors=has_tty,
        )
        server = uvicorn.Server(uv_config)

        use_tray = (
            not args.no_tray
            and not os.getenv("IMNID_NO_TRAY")
            and (args.tray or sys.platform == "win32")
        )

        if not no_browser:
            _open_browser_when_ready(hub_url, bind_host, bind_port, stop_event)

        if use_tray:
            server_thread = threading.Thread(
                target=server.run,
                name="imnid-uvicorn-server",
                daemon=False,
            )
            server_thread.start()

            tray_ran = _run_with_system_tray(
                server=server,
                hub_url=hub_url,
                bind_port=bind_port,
                logs_dir=settings.logs_dir,
                stop_event=stop_event,
            )
            if tray_ran:
                stop_event.set()
                server.should_exit = True
                server_thread.join(timeout=10)
            else:
                # Fallback gracefully if no tray/GUI session is present
                server_thread.join()
        else:
            server.run()
        return 0
    finally:
        if _log_handle is not None:
            try:
                _log_handle.close()
            except Exception:
                pass


if __name__ == "__main__":
    multiprocessing.freeze_support()
    try:
        sys.exit(main())
    except Exception:
        import traceback

        try:
            err_path = _resolve_early_log_path()
            with open(err_path, "a", encoding="utf-8") as f:
                f.write(f"\n[{time.strftime('%Y-%m-%d %H:%M:%S')}] Fatal Startup Error:\n")
                traceback.print_exc(file=f)
        except Exception:
            pass
        if sys.stderr is not None:
            try:
                traceback.print_exc()
            except Exception:
                pass
        sys.exit(1)
