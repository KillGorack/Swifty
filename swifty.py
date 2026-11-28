# swifty.py: the supervisor. Starts the services enabled on this machine and serves the dashboard.
import logging
import signal
import threading
import time
from collections import deque
from multiprocessing import Process, Queue, Event
from importlib import import_module
import sys

import swifty_config
from swifty_config import SERVICES   # every known service; config.json says which run on this machine

# Core settings (dashboard address and port, log level) come from config.json; see swifty_config.CORE_DEFAULTS.

ACTIVITY_SIZE = 50    # recent messages kept in memory per service (OK + NOK), shown under "Recent"
PROBLEM_STATUSES = {"NOK", "CRASH"}   # START / STOP / OK never raise an alert


class ServiceManager:
    def __init__(self):
        logging.basicConfig(
            filename=swifty_config.log_path(),
            level=logging.INFO,
            format='[%(asctime)s][%(levelname)s] %(message)s',
            datefmt='%Y-%m-%d %H:%M:%S'
        )

        self.log_all = swifty_config.load_config()["log_level"] == "all"
        self.queue = Queue()
        self.shutdown_event = Event()
        self.lock = threading.RLock()
        self.started_at = time.time()

        self.services = {}
        self.activity = {}   # service name -> deque of recent messages
        for name in SERVICES:
            self._state(name)   # the dashboard lists every service, enabled or not

        signal.signal(signal.SIGTERM, self._handle_signal)
        signal.signal(signal.SIGINT, self._handle_signal)

    # -------------------------
    # Signal handling
    # -------------------------
    def _handle_signal(self, signum, frame):
        logging.info(f"Received signal {signum}, shutting down.")
        self.stop_all()

    # -------------------------
    # Bookkeeping
    # -------------------------
    def _state(self, name):
        if name not in self.services:
            self.services[name] = {
                "proc": None,
                "event": None,
                "desired": "stopped",
                "started_at": None,
                "restarts": 0,
                "last_seen": None,
                "last_status": None,
                "last_message": "",
                "last_error": "",
                "last_error_at": None,
                "last_ok_at": None,
            }
        return self.services[name]

    def _record(self, name, status, message):
        now = time.time()
        entry = {"time": now, "name": name, "status": status, "message": message}

        with self.lock:
            self.activity.setdefault(name, deque(maxlen=ACTIVITY_SIZE)).append(entry)

            if name in self.services:
                state = self.services[name]
                state["last_seen"] = now
                state["last_status"] = status
                state["last_message"] = message
                if status in PROBLEM_STATUSES:
                    state["last_error"] = message
                    state["last_error_at"] = now
                elif status == "OK":
                    state["last_ok_at"] = now

    # -------------------------
    # Service lifecycle
    # -------------------------
    def start_service(self, name):
        with self.lock:
            state = self._state(name)
            state["desired"] = "running"

            if state["proc"] and state["proc"].is_alive():
                return True

            try:
                module = import_module(f"services.{name}")
                event = Event()
                proc = Process(
                    target=module.main,
                    args=(self.queue, event),
                    name=name,
                    daemon=False
                )
                proc.start()
            except Exception as e:
                state["proc"] = None
                logging.error(f"Failed to start service {name}: {e}")
                self._record(name, "NOK", f"Failed to start: {e}")
                return False

            state["proc"] = proc
            state["event"] = event
            state["started_at"] = time.time()

        logging.info(f"Started service: {name}")
        self._record(name, "START", "Service started")
        return True

    def stop_service(self, name):
        with self.lock:
            state = self.services.get(name)
            if not state:
                return
            state["desired"] = "stopped"
            proc = state["proc"]
            if not proc:
                return
            state["event"].set()

        # Join outside the lock so the supervisor and dashboard keep running
        logging.info(f"Stopping service: {name}")
        proc.join(timeout=10)

        if proc.is_alive():
            logging.warning(f"Force terminating {name}")
            proc.terminate()
            proc.join(timeout=5)

        with self.lock:
            if state["proc"] is proc:
                state["proc"] = None
                state["started_at"] = None

        self._record(name, "STOP", "Service stopped")

    def set_enabled(self, name, enabled):
        """Turn a service on or off for this machine (saved in config.json) and apply it now."""
        if name not in SERVICES:
            return False
        swifty_config.set_enabled(name, enabled)
        if enabled:
            return self.start_service(name)
        self.stop_service(name)
        return True

    def restart_service(self, name):
        self.stop_service(name)
        return self.start_service(name)

    def stop_all(self):
        self.shutdown_event.set()

        with self.lock:
            running = [(n, s["proc"]) for n, s in self.services.items() if s["proc"]]
            for name, _ in running:
                self.services[name]["event"].set()

        for name, proc in running:
            proc.join(timeout=10)
            if proc.is_alive():
                proc.terminate()
            logging.info(f"Stopped service: {name}")

        sys.exit(0)

    def status(self):
        """Snapshot of everything the dashboard shows."""
        with self.lock:
            services = []
            for name, s in self.services.items():
                proc = s["proc"]
                alive = bool(proc and proc.is_alive())
                services.append({
                    "name": name,
                    "enabled": swifty_config.is_enabled(name),
                    "running": alive,
                    "desired": s["desired"],
                    "pid": proc.pid if alive else None,
                    "started_at": s["started_at"] if alive else None,
                    "restarts": s["restarts"],
                    "last_seen": s["last_seen"],
                    "last_status": s["last_status"],
                    "last_message": s["last_message"],
                    "last_error": s["last_error"],
                    "last_error_at": s["last_error_at"],
                    "last_ok_at": s["last_ok_at"],
                })

            return {
                "now": time.time(),
                "started_at": self.started_at,
                "services": services,
                "activity": {n: list(d) for n, d in self.activity.items()},
            }

    # -------------------------
    # Supervision loop
    # -------------------------
    def supervise(self):
        while not self.shutdown_event.is_set():
            self._process_messages()
            self._check_children()
            time.sleep(1)

    def _process_messages(self):
            while True:
                try:
                    msg = self.queue.get_nowait()
                except Exception:
                    break

                name = msg.get("name")
                status = msg.get("status")
                message = msg.get("message", "")

                self._record(name, status, message)

                if not self.log_all and status == "OK":
                    continue

                logging.info(f"[{name}][{status}] {message}")

    def _check_children(self):
        with self.lock:
            crashed = [
                (name, s["proc"].exitcode)
                for name, s in self.services.items()
                if s["desired"] == "running" and s["proc"] and not s["proc"].is_alive()
            ]

        for name, exitcode in crashed:
            logging.error(f"Service crashed: {name}, restarting.")
            self._record(name, "CRASH", f"Exited with code {exitcode}, restarting")
            with self.lock:
                self.services[name]["restarts"] += 1
            self.start_service(name)


SERVICE_UNIT = """[Unit]
Description=Swifty service supervisor
After=network-online.target
Wants=network-online.target

[Service]
User={user}
Environment=SWIFTY_HOME={home}
# Starts this python (the pipx venv's) and loads swifty as a module. Running the swifty script directly
# is blocked by SELinux on Fedora (a system service may not execute files in the home folder).
ExecStart={python} -m swifty
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
"""


def main():
    if "service" in sys.argv[1:]:         # `swifty service`: print the systemd unit file for this install and user
        import getpass
        print(SERVICE_UNIT.format(user=getpass.getuser(), home=swifty_config.home(), python=sys.executable), end="")
        return
    notes = swifty_config.ensure_home()   # first run: create the data folder, migrate old files
    if "init" in sys.argv[1:]:            # `swifty init`: create the data folder and stop
        print(f"Data folder ready: {swifty_config.home()}")
        for note in notes:
            print(" ", note)
        return
    manager = ServiceManager()
    for note in notes:
        logging.info(note)

    for service in SERVICES:
        if swifty_config.is_enabled(service):
            manager.start_service(service)
        else:
            logging.info(f"Service disabled on this machine, not started: {service}")

    from dashboard import start_dashboard
    dash = swifty_config.load_config()["dashboard"]
    start_dashboard(manager, dash["host"], dash["port"], swifty_config.log_path())

    logging.info("Swiftsync core started.")
    print(f"Swifty is running. Open http://localhost:{dash["port"]} in a browser. Press Ctrl+C to stop.", flush=True)
    manager.supervise()


if __name__ == "__main__":
    main()
