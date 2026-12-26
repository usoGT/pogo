"""Pogo motoru: şifreli bağlantı, imleç geçişi, pano ve dosya aktarımı (arayüzsüz)."""
import base64, json, os, queue, re, socket, struct, sys, threading, time, unicodedata
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

BEACON_PORT = 47801
CHUNK = 128 * 1024
PORT = 47800
MAX_FRAME = 8 * 1024 * 1024
MAX_CLIP = 2 * 1024 * 1024
MAX_CLIP_FILES = 1024 ** 3      # kopyalanınca kendiliğinden giden dosyaların toplamı
PING_EVERY, DEAD_AFTER = 2, 7
OPPOSITE = {"left": "right", "right": "left"}

# Tuşlar ağda PC scancode'u olarak gider (0xE000 = "extended").
LCTRL, RCTRL, LALT, RALT, ESC = 0x1D, 0xE01D, 0x38, 0xE038, 0x01
LWIN, RWIN = 0xE05B, 0xE05C
# Mac <-> Windows arasında Ctrl ile Cmd yer değiştirir: Ctrl+C her yerde kopyalar.
SWAP = {LCTRL: LWIN, LWIN: LCTRL, RCTRL: RWIN, RWIN: RCTRL}


# ---------------------------------------------------------------- şifreli bağlantı
def new_code():
    s = base64.b32encode(os.urandom(5)).decode()           # 40 bit + yavaş scrypt
    return s[:4] + "-" + s[4:]


def clean_code(text):
    return re.sub(r"[^A-Z2-7]", "", text.upper())


class BadCode(Exception):
    pass


def _recv_exact(sock, n):
    buf = bytearray()
    while len(buf) < n:
        part = sock.recv(n - len(buf))
        if not part:
            raise ConnectionError("bağlantı kapandı")
        buf += part
    return bytes(buf)


class SecureLink:
    """Kodu bilmeyen bağlanamaz, araya giren okuyamaz veya paket tekrarlayamaz."""

    def __init__(self, sock, code, is_host):
        self.sock = sock
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        sock.settimeout(DEAD_AFTER)
        mine = os.urandom(16)
        sock.sendall(mine)
        theirs = _recv_exact(sock, 16)
        salt = mine + theirs if is_host else theirs + mine
        secret = Scrypt(salt, 32, 2 ** 16, 8, 1).derive(clean_code(code).encode())
        keys = HKDF(hashes.SHA256(), 64, salt, b"pogo-v2").derive(secret)
        h2c, c2h = ChaCha20Poly1305(keys[:32]), ChaCha20Poly1305(keys[32:])
        self._tx, self._rx = (h2c, c2h) if is_host else (c2h, h2c)
        self._txn = self._rxn = 0
        self._lock = threading.Lock()

    def send(self, msg):
        data = json.dumps(msg, separators=(",", ":")).encode()
        with self._lock:
            ct = self._tx.encrypt(struct.pack("<Q4x", self._txn), data, None)
            self._txn += 1
            self.sock.sendall(struct.pack(">I", len(ct)) + ct)

    def recv(self):
        n = struct.unpack(">I", _recv_exact(self.sock, 4))[0]
        if not 16 <= n <= MAX_FRAME:
            raise ConnectionError("geçersiz paket")
        pt = self._rx.decrypt(struct.pack("<Q4x", self._rxn), _recv_exact(self.sock, n), None)
        self._rxn += 1
        return json.loads(pt)

    def close(self):
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.sock.close()


# ---------------------------------------------------------------- imleç geçişi mantığı
class Core:
    """backend: bounds, warp, set_capture, inject_move/button/scroll/key sağlar.
    on_* fonksiyonları True dönerse olay bu bilgisayarda yutulur."""

    def __init__(self, backend, side, os_name):
        self.b, self.side, self.os = backend, side, os_name
        self.lock = threading.RLock()
        self.out = None            # gönderme kuyruğu; None = bağlı değil
        self.remote_bounds = None
        self.swap = False
        self.capturing = False     # ben karşıyı kontrol ediyorum
        self.controlled = False    # karşı taraf beni kontrol ediyor
        self.vx = self.vy = 0
        self.local_keys, self.local_btns = set(), set()    # bu makinede basılı
        self.sent_keys, self.sent_btns = set(), set()      # karşıda basılı bıraktıklarım
        self.inj_keys, self.inj_btns = set(), set()        # karşının bende bastıkları

    def _send(self, *msg):
        if self.out is not None:
            self.out.put(msg)

    def set_side(self, side):
        with self.lock:
            self._leave()
            self.side = side

    # --- bağlantı durumu
    def connected(self, out, bounds, remote_os):
        with self.lock:
            self.out, self.remote_bounds = out, bounds
            self.swap = remote_os != self.os

    def disconnected(self):
        with self.lock:
            self.out = None
            self._leave(notify=False)
            self._release_injected()

    def _leave(self, notify=True):
        if not self.capturing:
            return
        self.capturing = False
        self.sent_keys.clear(); self.sent_btns.clear()
        if notify:
            self._send("leave")
        l, t, r, b = self.b.bounds()
        self.b.set_capture(False)
        rl, rt, rr, rb = self.remote_bounds
        y = t + (self.vy - rt) / max(1, rb - rt) * (b - t)
        self.b.warp(r - 4 if self.side == "right" else l + 3, min(max(y, t), b - 1))

    def _release_injected(self):
        for k in list(self.inj_keys):
            self.b.inject_key(k, False)
        for n in list(self.inj_btns):
            self.b.inject_button(n, False)
        self.inj_keys.clear(); self.inj_btns.clear()
        self.controlled = False

    # --- yerel olaylar
    def on_move(self, dx, dy, x, y):
        with self.lock:
            if self.capturing:
                rl, rt, rr, rb = self.remote_bounds
                self.vx += dx
                self.vy = min(max(self.vy + dy, rt), rb - 1)
                back = self.vx < rl if self.side == "right" else self.vx > rr - 1
                if back and not self.sent_btns:
                    self._leave()
                    return True
                self.vx = min(max(self.vx, rl), rr - 1)
                self._send("m", round(self.vx), round(self.vy))
                return True
            if self.out is None or self.controlled or self.local_btns:
                return False
            l, t, r, b = self.b.bounds()
            if not (x >= r - 1 if self.side == "right" else x <= l):
                return False
            rl, rt, rr, rb = self.remote_bounds
            self.vx = rl + 2 if self.side == "right" else rr - 3
            self.vy = min(max(rt + (y - t) / max(1, b - t) * (rb - rt), rt), rb - 1)
            self.capturing = True
            self.b.set_capture(True)
            self._send("enter")
            self._send("m", round(self.vx), round(self.vy))
            return True

    def _on_press(self, item, down, local, sent, wire, kind):
        if not self.capturing or (not down and item in local):
            (local.add if down else local.discard)(item)
            return False
        (sent.add if down else sent.discard)(wire)
        self._send(kind, wire, int(down))
        return True

    def on_button(self, n, down):
        with self.lock:
            return self._on_press(n, down, self.local_btns, self.sent_btns, n, "b")

    def on_key(self, code, down):
        with self.lock:
            wire = SWAP.get(code, code) if self.swap else code
            if self.capturing and down and code == ESC:
                held = self.sent_keys
                ctrl = {SWAP.get(k, k) if self.swap else k for k in (LCTRL, RCTRL)}
                if held & ctrl and held & {LALT, RALT}:    # acil çıkış: Ctrl+Alt+Esc
                    self._leave()
                    return True
            return self._on_press(code, down, self.local_keys, self.sent_keys, wire, "k")

    def on_scroll(self, dx, dy):
        with self.lock:
            if not self.capturing:
                return False
            self._send("s", dx, dy)
            return True

    # --- karşıdan gelenler
    def handle(self, msg):
        kind, *a = msg
        with self.lock:
            if kind == "enter":
                self._leave(notify=False)
                self.controlled = True
            elif kind == "leave":
                self._release_injected()
            elif kind == "ping":
                self.remote_bounds = tuple(int(v) for v in a[0])
            elif not self.controlled:
                return
            elif kind == "m":
                self.b.inject_move(int(a[0]), int(a[1]), next(iter(self.inj_btns), None))
            elif kind == "b":
                n, down = int(a[0]), bool(a[1])
                (self.inj_btns.add if down else self.inj_btns.discard)(n)
                self.b.inject_button(n, down)
            elif kind == "k":
                k, down = int(a[0]), bool(a[1])
                (self.inj_keys.add if down else self.inj_keys.discard)(k)
                self.b.inject_key(k, down)
            elif kind == "s":
                self.b.inject_scroll(int(a[0]), int(a[1]))


# ---------------------------------------------------------------- oturum
class Clipboard:
    """Yazı ve dosya panosu. backend: clip_seq, clip_files, clip_set_files sağlar."""

    def __init__(self, backend):
        import pyperclip
        self.pc, self.b, self.last, self.seq = pyperclip, backend, None, None

    def read(self):
        try:
            return self.pc.paste()
        except Exception:
            return None

    def sync(self):
        """Şu anki içeriği 'görüldü' say; karşıya geri yankılanmasın."""
        self.seq, self.last = self.b.clip_seq(), self.read()

    def changed(self):
        seq = self.b.clip_seq()
        if seq == self.seq:
            return None
        files = self.b.clip_files()
        text = None if files else self.read()
        if not files and text is None:
            return None                      # pano meşgul, sonraki turda tekrar dene
        self.seq = seq
        if files:
            self.last = None
            return "files", files
        if not text or text == self.last:
            return None
        self.last = text
        return ("text", text) if len(text.encode("utf-8", "replace")) <= MAX_CLIP else None

    def write(self, text):
        try:
            self.pc.copy(text)
        except Exception as e:
            print("Pano yazılamadı:", e, file=sys.stderr)
        self.sync()

    def write_files(self, paths):
        self.b.clip_set_files([str(p) for p in paths])
        self.sync()


# ---------------------------------------------------------------- dosya aktarımı
def safe_name(name):
    name = unicodedata.normalize("NFC", str(name))      # Mac'in ayrık ö, ş harfleri
    name = re.sub(r'[\x00-\x1f<>:"/\\|?*]', "_", name).strip(" .")[-150:].strip(" .")
    if not name or re.fullmatch(r"(?i)(con|prn|aux|nul|com\d|lpt\d)(\..*)?", name):
        name = "_" + name
    return name


def free_path(folder, name):
    p, i = folder / name, 1
    while p.exists():
        p = folder / f"{Path(name).stem} ({i}){Path(name).suffix}"
        i += 1
    return p


class Receiver:
    def __init__(self, folder, report):
        self.folder, self.report, self.f = Path(folder), report, None
        self.batch = None          # kopyala-yapıştır ile gelen dosyalar

    def start(self, name, size):
        self.abort()
        self.folder.mkdir(parents=True, exist_ok=True)
        self.name, self.size, self.got = safe_name(name), int(size), 0
        self.part = free_path(self.folder, self.name + ".part")
        self.f = open(self.part, "xb")

    def data(self, b64):
        if not self.f:
            return
        raw = base64.b64decode(b64)
        self.got += len(raw)
        if self.got > self.size:
            self.abort()
            raise ConnectionError("dosya boyutu uyuşmuyor")
        self.f.write(raw)
        self.report("receiving", self.name, self.got / max(1, self.size))

    def end(self):
        if not self.f:
            return
        self.f.close()
        self.f = None
        if self.got != self.size:
            self.part.unlink(missing_ok=True)
            self.report("failed", self.name, 0)
            return
        final = free_path(self.folder, self.name)
        self.part.rename(final)
        if self.batch is not None:
            self.batch.append(final)
        self.report("received", final.name, 1)

    def abort(self):
        if self.f:
            self.f.close()
            self.f = None
            self.part.unlink(missing_ok=True)


def file_messages(path, report):
    """Dosyayı parça parça üretir; klavye ve mouse her zaman önceliklidir."""
    path = Path(path)
    try:
        size, sent = path.stat().st_size, 0
        with open(path, "rb") as f:
            yield "fstart", path.name, size
            while sent < size:
                raw = f.read(min(CHUNK, size - sent))
                if not raw:
                    break
                sent += len(raw)
                report("sending", path.name, sent / size)
                yield "fdata", base64.b64encode(raw).decode()
            yield ("fend",)
        report("sent" if sent == size else "failed", path.name, 1)
    except OSError:
        report("failed", path.name, 0)


def batch_messages(paths, report):
    yield ("fbatch",)
    for p in paths:
        yield from file_messages(p, report)
    yield ("fbatchend",)


# ---------------------------------------------------------------- ağda bulma
def local_ips():
    ips = set()
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.0.2.1", 9))          # paket göndermez, sadece arayüzü seçtirir
        ips.add(s.getsockname()[0])
    except OSError:
        pass
    finally:
        s.close()
    try:
        ips.update(socket.gethostbyname_ex(socket.gethostname())[2])
    except OSError:
        pass
    return sorted(ip for ip in ips if not ip.startswith("127.")) or ["127.0.0.1"]


def beacon(info, stop):
    data = json.dumps({"pogo": 2, **info}).encode()
    while not stop.is_set():
        for ip in local_ips():
            try:
                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                    s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                    s.bind((ip, 0))
                    s.sendto(data, ("255.255.255.255", BEACON_PORT))
            except OSError:
                pass
        stop.wait(1.5)


class Finder:
    """Ağdaki Pogo'ları dinler: {id: (isim, ip, port, son görülme)}"""

    def __init__(self, my_id):
        self.my_id, self.seen = my_id, {}
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("0.0.0.0", BEACON_PORT))
        except OSError:
            return
        while True:
            try:
                data, addr = s.recvfrom(2048)
                self.feed(data, addr[0])
            except OSError:
                time.sleep(1)

    def feed(self, data, ip):
        try:
            d = json.loads(data)
            pid, name, port = str(d["id"])[:40], str(d["name"])[:40], int(d["port"])
        except (ValueError, KeyError, TypeError):
            return
        if d.get("pogo") == 2 and pid != self.my_id and 0 < port < 65536 \
                and (pid in self.seen or len(self.seen) < 50):
            self.seen[pid] = (name, ip, port, time.monotonic())

    def peers(self):
        now = time.monotonic()
        return {k: v[:3] for k, v in list(self.seen.items()) if now - v[3] < 6}


# ---------------------------------------------------------------- motor
ERRORS = (OSError, InvalidTag, ValueError, TypeError, KeyError, IndexError)


class Engine:
    """on_status(durum, metin): waiting | connecting | connected | badcode | error | idle
    on_file(olay, isim, oran): sending | sent | receiving | received | failed
    | ready (yapıştırılabilir) | folder | toobig"""

    def __init__(self, core, clip, my_id, my_name, folder, on_status, on_file, finder=None):
        self.core, self.clip, self.id, self.name = core, clip, my_id, my_name
        self.folder, self.on_status, self.on_file = folder, on_status, on_file
        self.finder = finder
        self.clip_on = True
        self.files = queue.Queue()
        self.on_side = lambda side: None
        self._stop = threading.Event()
        self._sock = self._srv = self._thread = None

    # --- dışarıdan çağrılanlar
    def stop(self):
        self._stop.set()
        for s in (self._sock, self._srv):
            if s:
                try:
                    s.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                s.close()
        if self._thread and self._thread is not threading.current_thread():
            self._thread.join(5)
        self._sock = self._srv = self._thread = None

    def _start(self, fn, *args):
        self.stop()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=fn, args=args, daemon=True)
        self._thread.start()

    def host(self, code, port=PORT):
        self._start(self._host, code, port, self._stop)

    def connect(self, ip, port, code, peer_id=None):
        self._start(self._connect, ip, port, code, peer_id)

    def set_side(self, side):
        self.core.set_side(side)
        out = self.core.out
        if out is not None:
            out.put(("side", OPPOSITE[side]))

    def send_file(self, path):
        if self.core.out is not None:
            self.files.put(path)

    def _copied_files(self, paths):
        files = [p for p in paths if os.path.isfile(p)]
        if len(files) < len(paths):
            self.on_file("folder", "", 0)
        try:
            size = sum(os.path.getsize(p) for p in files)
        except OSError:
            return
        if size > MAX_CLIP_FILES:
            self.on_file("toobig", "", 0)
        elif files:
            self.files.put(files)

    # --- döngüler
    def _host(self, code, port, _):
        stop = self._stop
        srv = socket.socket()
        if sys.platform != "win32":
            srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            srv.bind(("0.0.0.0", port))
        except OSError:
            srv.close()
            self.on_status("error", "Port kullanımda. Pogo zaten açık olabilir.")
            return
        srv.listen(1)
        self._srv, self.port = srv, srv.getsockname()[1]
        info = {"id": self.id, "name": self.name, "port": self.port}
        threading.Thread(target=beacon, args=(info, stop), daemon=True).start()
        while not stop.is_set():
            self.on_status("waiting", "Diğer bilgisayar bekleniyor")
            try:
                sock, _addr = srv.accept()
            except OSError:
                break
            try:
                self._session(sock, code, True)
            except BadCode:
                time.sleep(0.5)          # deneme yanılmayı yavaşlatır
            except ERRORS:
                pass
        srv.close()

    def _connect(self, ip, port, code, peer_id):
        stop = self._stop
        while not stop.is_set():
            if self.finder and peer_id in self.finder.peers():     # IP değişmiş olabilir
                _, ip, port = self.finder.peers()[peer_id]
            self.on_status("connecting", "Bağlanıyor")
            try:
                self._session(socket.create_connection((ip, port), 5), code, False)
            except BadCode:
                self.on_status("badcode", "Kod yanlış. Diğer ekrandaki kodu kontrol et.")
                return
            except ERRORS:
                pass
            if not stop.is_set():
                self.on_status("connecting", "Ulaşılamadı, tekrar deneniyor")
                stop.wait(3)

    def _session(self, sock, code, is_host):
        core, link, out = self.core, None, None
        self._sock = sock
        done = threading.Event()
        recv = Receiver(self.folder, self.on_file)
        try:
            link = SecureLink(sock, code, is_host)
            link.send(["hello", core.os, core.b.bounds(), OPPOSITE[core.side], self.name])
            try:
                kind, r_os, r_bounds, side, r_name = link.recv()
            except InvalidTag:
                time.sleep(0.3)          # karşı taraf da hatayı okuyabilsin
                raise BadCode
            if kind != "hello" or side not in OPPOSITE:
                raise ConnectionError("beklenmeyen yanıt")
            if not is_host:
                core.set_side(side)
                self.on_side(side)
            while not self.files.empty():
                self.files.get_nowait()
            out = queue.Queue()
            core.connected(out, tuple(int(v) for v in r_bounds), r_os)
            self.on_status("connected", str(r_name)[:40])
            for f in (self._sender, self._ticker):
                threading.Thread(target=f, args=(link, out, done), daemon=True).start()
            while True:
                msg = link.recv()
                kind = msg[0]
                if kind == "clip":
                    if self.clip and self.clip_on:
                        self.clip.write(str(msg[1]))
                elif kind == "side" and msg[1] in OPPOSITE:
                    core.set_side(msg[1])
                    self.on_side(msg[1])
                elif kind == "fstart":
                    recv.start(msg[1], msg[2])
                elif kind == "fdata":
                    recv.data(msg[1])
                elif kind == "fend":
                    recv.end()
                elif kind == "fbatch":
                    recv.batch = []
                elif kind == "fbatchend":
                    got, recv.batch = recv.batch, None
                    if got and self.clip and self.clip_on:
                        self.clip.write_files(got)
                        self.on_file("ready", got[0].name if len(got) == 1
                                     else f"{len(got)} dosya", 1)
                else:
                    core.handle(msg)
        finally:
            done.set()
            core.disconnected()          # klavye/mouse asla kilitli kalmasın
            recv.abort()
            if out:
                out.put(None)
            link.close() if link else sock.close()

    def _sender(self, link, out, done):
        held = transfer = None
        try:
            while not done.is_set():
                msg, held = held, None
                if msg is None:
                    if transfer is None and not self.files.empty():
                        item = self.files.get_nowait()
                        make = batch_messages if isinstance(item, list) else file_messages
                        transfer = make(item, self.on_file)
                    try:
                        msg = out.get_nowait() if transfer else out.get(timeout=0.2)
                    except queue.Empty:
                        if transfer:
                            part = next(transfer, None)
                            if part is None:
                                transfer = None
                            else:
                                link.send(part)
                        continue
                    if msg is None:
                        return
                while msg[0] == "m":     # biriken hareketlerin sonuncusu yeter
                    try:
                        nxt = out.get_nowait()
                    except queue.Empty:
                        break
                    if nxt is None:
                        return
                    if nxt[0] != "m":
                        held = nxt
                        break
                    msg = nxt
                link.send(msg)
        except OSError:
            link.close()
        finally:
            if transfer:
                transfer.close()

    def _ticker(self, link, out, done):
        clip = self.clip
        if clip:
            clip.sync()                  # bağlanmadan önceki panoyu gönderme
        next_ping = 0
        while not done.wait(0.4):
            if time.monotonic() >= next_ping:
                out.put(("ping", self.core.b.bounds()))
                next_ping = time.monotonic() + PING_EVERY
            new = clip.changed() if clip else None
            if new and self.clip_on:
                if new[0] == "files":
                    self._copied_files(new[1])
                else:
                    out.put(("clip", new[1]))
