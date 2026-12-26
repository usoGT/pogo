"""Sahte ekranlarla uçtan uca test: python test_pogo.py"""
import time
import pogo as K
from keymap_mac import PC_TO_MAC


class Fake:
    def __init__(s, name, b): s.name, s._b, s.log, s.cap = name, b, [], False
    def bounds(s): return s._b
    def warp(s, x, y): s.log.append(("warp", int(x), int(y)))
    def set_capture(s, on): s.cap = on
    def inject_move(s, *a): s.log.append(("m", *a))
    def inject_button(s, *a): s.log.append(("b", *a))
    def inject_scroll(s, *a): s.log.append(("s", *a))
    def inject_key(s, *a): s.log.append(("k", *a))
    seq, clip = 0, ""
    def put(s, c): s.clip = c; s.seq += 1
    def clip_seq(s): return s.seq
    def clip_files(s): return s.clip if isinstance(s.clip, list) else []
    def clip_set_files(s, p): s.put(p)


class FakeClip(K.Clipboard):
    def __init__(s, b): s.b, s.last, s.seq = b, None, None
    def read(s): return s.b.clip if isinstance(s.b.clip, str) else "ad"
    def write(s, t): s.b.put(t); s.sync()


def until(f, t=5):
    end = time.time() + t
    while not f():
        assert time.time() < end, "zaman aşımı"
        time.sleep(.01)


assert len(set(PC_TO_MAC.values())) == len(PC_TO_MAC)
w, m = Fake("windows", (0, 0, 1920, 1080)), Fake("mac", (0, 0, 1440, 900))
cw, cm = K.Core(w, "right", "windows"), K.Core(m, "right", "mac")
pw, pm = FakeClip(w), FakeClip(m)
import pathlib, tempfile
st, fl = {"w": [], "m": []}, []
tmp = pathlib.Path(tempfile.mkdtemp())
fnd = K.Finder("m")
ew = K.Engine(cw, pw, "w", "PC", tmp / "w", lambda *a: st["w"].append(a), lambda *a: None)
em = K.Engine(cm, pm, "m", "Mac", tmp / "m", lambda *a: st["m"].append(a), lambda *a: fl.append(a), fnd)
code = K.new_code()
ew.host(code, 0)
until(lambda: st["w"])
em.connect("127.0.0.1", ew.port, "AAAA-AAAA")          # yanlış kod reddedilir
until(lambda: st["m"][-1:] and st["m"][-1][0] == "badcode")
assert cw.out is None and cm.out is None
em.connect("127.0.0.1", ew.port, code.lower().replace("-", " "))
until(lambda: cw.out and cm.out)
until(lambda: st["m"][-1] == ("connected", "PC"))
assert cm.side == "left"

assert not cw.on_move(5, 0, 900, 540) and not cw.on_key(0x1E, True) and not cw.on_key(0x1E, False)
cw.on_key(0x2A, True)                                  # shift geçişten önce basılı
assert cw.on_move(5, 0, 1919, 540) and w.cap           # kenardan Mac'e geçiş
until(lambda: ("m", 2, 450, None) in m.log)
assert not cw.on_key(0x2A, False)                      # bırakma yerelde kalır
assert cw.on_key(K.LCTRL, True) and cw.on_key(0x2E, True)
until(lambda: ("k", 0x2E, True) in m.log)
assert ("k", K.LWIN, True) in m.log                    # Ctrl -> Cmd
cw.on_move(100, 0, 0, 0); cw.on_button(0, True); cw.on_move(10, 0, 0, 0); cw.on_scroll(0, 120)
until(lambda: ("s", 0, 120) in m.log)
assert m.log.index(("m", 102, 450, None)) < m.log.index(("b", 0, True)) < m.log.index(("m", 112, 450, 0))
assert not cm.on_move(0, 0, 0, 100)                    # kontrol edilen taraf geri kapmaz
cw.on_button(0, False)
assert cw.on_move(-500, 0, 0, 0) and not w.cap and w.log[-1] == ("warp", 1916, 540)
until(lambda: ("k", 0x2E, False) in m.log and ("k", K.LWIN, False) in m.log)   # takılı tuş yok
until(lambda: not cm.controlled)

assert cm.on_move(-3, 0, 0, 450) and m.cap             # ters yön
cm.on_key(K.LCTRL, True); cm.on_key(K.LALT, True)
assert cm.on_key(K.ESC, True) and not m.cap            # acil çıkış
until(lambda: not cw.controlled)

time.sleep(.6)
w.put("Merhaba ğüşıöç 👋"); until(lambda: m.clip == w.clip)
m.put("geri"); until(lambda: w.clip == "geri")
src = tmp / "kopya"; src.mkdir()
(src / "o\u0308dev.zip").write_bytes(b"zip" * 99999); (src / "b.txt").write_text("b")
w.put([str(src / "o\u0308dev.zip"), str(src / "b.txt"), str(src)])   # dosya kopyala (klasör atlanır)
until(lambda: m.clip == [str(tmp / "m" / "ödev.zip"), str(tmp / "m" / "b.txt")])
assert (tmp / "m" / "ödev.zip").read_bytes() == b"zip" * 99999
until(lambda: fl[-1] == ("ready", "2 dosya", 1))
time.sleep(1); assert w.seq == 3 and m.seq == 3        # geri yankı yok
fl.clear()

big = tmp / "ödev.bin"; big.write_bytes(__import__("os").urandom(3_000_000))
(tmp / "bos.txt").write_bytes(b"")
ew.send_file(big); ew.send_file(tmp / "bos.txt"); ew.send_file(big)
until(lambda: sum(e[0] == "received" for e in fl) == 3)
assert (tmp / "m" / "ödev (1).bin").read_bytes() == big.read_bytes()
assert (tmp / "m" / "bos.txt").exists() and not list((tmp / "m").glob("*.part"))
for bad in ("../../x", "..\\y", "C:\\a", "", "..", "nul.txt"):
    n = K.safe_name(bad); assert n not in ("", "..") and not set(n) & set("/\\:"), n
assert K.safe_name("nul.txt") == "_nul.txt"

em.set_side("right"); until(lambda: cw.side == "left")
ew.set_side("right"); until(lambda: cm.side == "left")

fnd.feed(b"bozuk", "1.1.1.1"); fnd.feed(b"[]", "1.1.1.1")
fnd.feed(b'{"pogo":2,"id":"z","name":"PC","port":5}', "10.0.0.2")
assert fnd.peers()["z"] == ("PC", "10.0.0.2", 5)

assert cw.on_move(5, 0, 1919, 10) and w.cap            # kontrol sırasında kopma
em.stop()
until(lambda: not w.cap and cw.out is None)
until(lambda: st["w"][-1][0] == "waiting")
em.connect("127.0.0.1", ew.port, code); until(lambda: cw.out and cm.out)   # yeniden bağlanma
em.stop(); ew.stop()

import hashlib, io, json, updater as U                  # güncelleme
pkg = b"paket" * 1000
rel = {"tag_name": "v99.0.0", "assets": [{"name": U.asset_name(), "browser_download_url": "x",
       "digest": "sha256:" + hashlib.sha256(pkg).hexdigest()}]}


class Resp(io.BytesIO):
    headers = {"Content-Length": str(len(pkg))}


U._open = lambda url: Resp(json.dumps(rel).encode() if url == U.API else pkg)
info = U.check()
assert info["version"] == "99.0.0" and U.download(info).read_bytes() == pkg
try: U.download({**info, "sha256": "0" * 64}); assert False
except U.UpdateError: pass
rel["tag_name"] = "v" + U.__version__; assert U.check() is None
rel["tag_name"] = "v0.10.0"; assert U.check() and U.parse("0.10.0") > U.parse("0.9.9")
print("TÜM TESTLER GEÇTİ")
