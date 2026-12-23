"""
run.py - Start the AFPL Kaizen Portal.

    venv\\Scripts\\python run.py          -> normal use (Waitress server, many users)
    venv\\Scripts\\python run.py --dev    -> developer mode (auto-reload, error details)

Then open  http://<this-PC-IP>:5000  from any PC or phone on the company LAN.
"""
import socket
import sys

from config import Config
from kaizen import create_app

app = create_app()


def lan_ip():
    """Best guess of this PC's LAN address, to print for users."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))   # no data is sent
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        return "127.0.0.1"


def already_running(port):
    """True if something on this PC already answers on the port (e.g. the portal opened twice)."""
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=1):
            return True
    except OSError:
        return False


if __name__ == "__main__":
    if already_running(Config.PORT):
        # Windows lets two servers share one port; users would then randomly reach the old copy.
        print(f"\n  The Kaizen Portal is ALREADY RUNNING on port {Config.PORT}.\n"
              f"  Do not start it twice. To restart it, first close the other black window\n"
              f"  titled 'AFPL Kaizen Portal - do not close' (or end python.exe in Task Manager).\n")
        sys.exit(1)
    print(f"\n  AFPL Kaizen Portal is running.\n  Open in browser:  http://{lan_ip()}:{Config.PORT}\n"
          f"  (On this PC: http://localhost:{Config.PORT})\n  Press Ctrl+C to stop.\n")
    if "--dev" in sys.argv:
        app.run(host=Config.HOST, port=Config.PORT, debug=True)
    else:
        from waitress import serve
        serve(app, host=Config.HOST, port=Config.PORT, threads=8)
