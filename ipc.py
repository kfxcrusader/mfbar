"""Control socket: `mfutils reload`, `mfutils toggle NAME`, ... talk to the running instance."""
import os, socket

SOCK = os.path.join(os.environ.get("XDG_RUNTIME_DIR", "/tmp"), "mfutils.sock")

def send(line, timeout=2.0):
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM); s.settimeout(timeout)
    try:
        s.connect(SOCK); s.sendall(line.strip().encode()); s.shutdown(socket.SHUT_WR)
        buf = b""
        while chunk := s.recv(4096): buf += chunk
        return buf.decode().rstrip("\n")
    finally:
        s.close()

class Server:
    def __init__(self): self.handlers, self.sock = {}, None
    def add(self, name, fn): self.handlers[name] = fn   # fn(args: str) -> str | None

    def bind(self):
        if os.path.exists(SOCK):
            try:
                send("ping", 0.3)           # any answer means a live instance owns the socket
            except OSError: pass            # nobody answered: stale socket file
            else: raise RuntimeError("another mfutils is already running")
            try: os.unlink(SOCK)
            except FileNotFoundError: pass
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.bind(SOCK); os.chmod(SOCK, 0o600); self.sock.listen(8); self.sock.setblocking(False)

    def start(self):
        from gi.repository import GLib
        self.bind()
        GLib.io_add_watch(self.sock.fileno(), GLib.IOCondition.IN, lambda fd, cond: self.on_ready())

    def on_ready(self):
        try: conn, _ = self.sock.accept()
        except BlockingIOError: return True
        with conn:
            conn.settimeout(1.0)
            try: conn.sendall(self.dispatch(conn.recv(4096).decode().strip()).encode())
            except OSError: pass
        return True

    def close(self):
        if not self.sock:
            return
        try: self.sock.close()
        except OSError: pass
        self.sock = None
        try: os.unlink(SOCK)
        except FileNotFoundError: pass
        except OSError: pass

    def dispatch(self, line):
        if not line: return "empty command"
        name, _, args = line.partition(" ")
        if name == "ping": return "pong"
        if name == "help": return "commands: " + ", ".join(sorted(self.handlers))
        fn = self.handlers.get(name)
        if not fn: return f"unknown command '{name}' (try: help)"
        try: return str(fn(args.strip()) or "ok")
        except Exception as e: return f"error: {e}"
