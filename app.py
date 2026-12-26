"""Pogo uygulaması (pencere)."""
import json
import os
import queue
import socket
import subprocess
import sys
import threading
import uuid
from pathlib import Path
from tkinter import filedialog

import customtkinter as ctk

import pogo as K
import updater
from version import __version__

CONF = Path.home() / ".pogo.json"
INBOX = Path.home() / "Downloads" / "Pogo"
MAC, WIN = sys.platform == "darwin", sys.platform == "win32"
FONT = "Segoe UI" if WIN else "Helvetica Neue" if MAC else "DejaVu Sans"
MONO = "Consolas" if WIN else "Menlo" if MAC else "DejaVu Sans Mono"
# (açık tema, koyu tema)
BG, CARD = ("#EEF1F4", "#14191F"), ("#FFFFFF", "#1E252D")
INK, MUTED = ("#17202A", "#EDF1F5"), ("#5B6875", "#9AA7B4")
LINE, FIELD = ("#D3DAE1", "#35404B"), ("#F4F6F8", "#161C22")
RED, RED_HOVER = ("#C8412B", "#C8412B"), ("#A83421", "#A83421")
GREEN, AMBER = ("#1F8A5B", "#3FBF85"), ("#A86A00", "#E5A93C")


def load_conf():
    try:
        c = json.loads(CONF.read_text("utf-8"))
    except (OSError, ValueError):
        c = {}
    c = c if isinstance(c, dict) else {}
    c.setdefault("id", uuid.uuid4().hex)
    c.setdefault("code", K.new_code())
    c.setdefault("side", "right")
    c.setdefault("mode", "host")
    c.setdefault("clip", True)
    return c


def save_conf(c):
    try:
        fd = os.open(CONF, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(c, f)
    except OSError:
        pass


def get_backend():
    if WIN:
        from backend_win import Backend
    elif MAC:
        from backend_mac import Backend
    else:
        from backend_null import Backend
    return Backend


def open_folder(path):
    path.mkdir(parents=True, exist_ok=True)
    if WIN:
        os.startfile(path)
    else:
        subprocess.Popen(["open" if MAC else "xdg-open", str(path)])


class App(ctk.CTk):
    def __init__(self):
        self.Backend = get_backend()
        self.backend = self.Backend()              # Windows'ta DPI ayarı pencereden önce
        super().__init__(fg_color=BG)
        self.title("Pogo")
        self.geometry("420x680")
        self.minsize(400, 660)
        self.conf = load_conf()
        self.ui = queue.Queue()                    # diğer thread'lerden arayüze
        self.state_, self.peer, self.detail = "idle", "", ""
        self.picked = self.conf.get("peer_id")
        self.shown_peers = None
        self.engine = None
        self._build()
        self.protocol("WM_DELETE_WINDOW", self.quit_app)
        self.after(80, self._pump)
        self.new_version = None
        if getattr(sys, "frozen", False):          # yalnızca kurulu uygulamada
            self.after(3000, self._check_update)
        if self.Backend.allowed(prompt=True):
            self._start()
        else:
            self._show(self.perm)
            self.after(1500, self._wait_permission)

    # ------------------------------------------------------------ kurulum
    def _label(self, parent, text="", size=14, color=INK, bold=False, **kw):
        return ctk.CTkLabel(parent, text=text, text_color=color, justify="left",
                            font=(FONT, size, "bold" if bold else "normal"), **kw)

    def _button(self, parent, text, cmd, main=False):
        style = dict(fg_color=RED, hover_color=RED_HOVER, text_color="#FFFFFF") if main else \
            dict(fg_color="transparent", hover_color=LINE, text_color=INK, border_width=1,
                 border_color=LINE)
        return ctk.CTkButton(parent, text=text, command=cmd, height=42, corner_radius=8,
                             font=(FONT, 14, "bold" if main else "normal"), **style)

    def _build(self):
        self.canvas = ctk.CTkCanvas(self, height=170, highlightthickness=0, cursor="hand2")
        self.canvas.pack(fill="x", padx=20, pady=(18, 0))
        self.canvas.bind("<Configure>", lambda e: self._draw())
        self.canvas.bind("<Button-1>", lambda e: self._swap())
        self.status = self._label(self, size=17, bold=True)
        self.status.pack(pady=(4, 0))
        self.hint = self._label(self, size=12, color=MUTED)
        self.hint.pack(pady=(0, 12))
        ctk.CTkLabel(self, text="// built by Üso", font=(MONO, 11), text_color=MUTED,
                     height=16).pack(side="bottom", pady=(0, 10))
        foot = ctk.CTkFrame(self, fg_color="transparent")
        foot.pack(side="bottom", fill="x", padx=20, pady=(8, 4))
        self.ver_lbl = self._label(foot, f"Sürüm {__version__}", 12, MUTED, wraplength=230)
        self.ver_lbl.pack(side="left")
        self.up_btn = self._button(foot, "Güncelle", self._update, True)
        self.up_btn.configure(height=32, width=110)
        self.body = ctk.CTkFrame(self, fg_color=CARD, corner_radius=12)
        self.body.pack(fill="both", expand=True, padx=20)

        # izin (Mac)
        self.perm = self._page()
        self._label(self.perm, "Bir izin gerekiyor", 17, bold=True).pack(anchor="w")
        self._label(self.perm, "Pogo'nun klavye ve mouse'u diğer bilgisayara taşıyabilmesi için "
                    "Sistem Ayarları'nda Erişilebilirlik iznini aç. İzin verilince bu ekran "
                    "kendiliğinden geçer.", color=MUTED, wraplength=320).pack(anchor="w", pady=10)
        self._button(self.perm, "Ayarları aç", self._open_privacy, True).pack(fill="x", pady=6)

        # bağlanma
        self.pair = self._page()
        self.mode = ctk.CTkSegmentedButton(
            self.pair, values=["Kod göster", "Kod gir"], command=self._mode_changed, height=36,
            font=(FONT, 14), fg_color=FIELD, unselected_color=FIELD, unselected_hover_color=LINE,
            selected_color=LINE, selected_hover_color=LINE, text_color=INK)
        self.mode.pack(fill="x", pady=(0, 14))

        self.hostf = ctk.CTkFrame(self.pair, fg_color="transparent")
        self._label(self.hostf, "Bu kodu diğer bilgisayardaki Pogo'ya yaz.",
                    color=MUTED, wraplength=320).pack(anchor="w")
        self.code_lbl = ctk.CTkLabel(self.hostf, text="", font=(MONO, 36, "bold"), text_color=INK)
        self.code_lbl.pack(pady=22)
        self._button(self.hostf, "Yeni kod üret", self._new_code).pack(fill="x")
        self.ip_lbl = self._label(self.hostf, size=12, color=MUTED, wraplength=320)
        self.ip_lbl.pack(anchor="w", pady=(12, 0))

        self.joinf = ctk.CTkFrame(self.pair, fg_color="transparent")
        self._label(self.joinf, "Ağdaki bilgisayarlar", 13, bold=True).pack(anchor="w")
        self.peerbox = ctk.CTkFrame(self.joinf, fg_color="transparent")
        self.peerbox.pack(fill="x", pady=(4, 8))
        entry = dict(height=42, corner_radius=8, border_width=1, border_color=LINE,
                     fg_color=FIELD, text_color=INK, placeholder_text_color=MUTED)
        self.ip_in = ctk.CTkEntry(self.joinf, placeholder_text="Listede yoksa IP adresi",
                                  font=(FONT, 14), **entry)
        self.ip_in.pack(fill="x", pady=(0, 8))
        self.code_in = ctk.CTkEntry(self.joinf, placeholder_text="Kod", font=(MONO, 18), **entry)
        self.code_in.pack(fill="x", pady=(0, 10))
        self.code_in.bind("<Return>", lambda e: self._join())
        self.join_btn = self._button(self.joinf, "Bağlan", self._join, True)
        self.join_btn.pack(fill="x")

        # bağlı
        self.live = self._page()
        self._button(self.live, "Dosya gönder", self._pick_files, True).pack(fill="x")
        self.file_lbl = self._label(self.live, size=12, color=MUTED, wraplength=320)
        self.file_lbl.pack(anchor="w", pady=(8, 2))
        self.bar = ctk.CTkProgressBar(self.live, height=6, progress_color=RED, fg_color=LINE)
        self.bar.set(0)
        self.bar.pack(fill="x", pady=(0, 12))
        self._button(self.live, "Gelen dosyaları aç", lambda: open_folder(INBOX)).pack(fill="x")
        self.clip_sw = ctk.CTkSwitch(self.live, text="Kopyala-yapıştır ortak olsun",
                                     font=(FONT, 14), text_color=INK, progress_color=RED,
                                     command=self._clip_changed)
        self.clip_sw.pack(anchor="w", pady=16)
        if self.conf["clip"]:
            self.clip_sw.select()
        self._button(self.live, "Bağlantıyı kes", self._disconnect).pack(fill="x", side="bottom")

    def _page(self):
        return ctk.CTkFrame(self.body, fg_color="transparent")

    def _show(self, page):
        for p in (self.perm, self.pair, self.live):
            if p is not page:
                p.pack_forget()
        page.pack(fill="both", expand=True, padx=18, pady=18)
        self._refresh()

    # ------------------------------------------------------------ ekran çizimi
    def _draw(self):
        c, dark = self.canvas, ctk.get_appearance_mode() == "Dark"
        pick = lambda pair: pair[1 if dark else 0]
        c.delete("all")
        c.configure(bg=pick(BG))
        W, H = c.winfo_width(), c.winfo_height()
        z = W / 380
        on = self.state_ == "connected"
        me_left = self.conf["side"] == "right"
        names = ["Bu bilgisayar", self.peer or "Diğer bilgisayar"]
        if not me_left:
            names.reverse()
        sw, sh, y = 116 * z, 72 * z, H * 0.34
        xs = (W * 0.04, W * 0.96 - sw)
        # imlecin yolu: bir ekrandan sıçrar, ortada yere değer, diğerine konar
        col = pick(RED) if on else pick(LINE)
        x0, x1, mid, ground = xs[0] + sw * .5, xs[1] + sw * .5, W / 2, y + sh * .8
        hop = lambda a, b, ya, yb, top: [
            (a + (b - a) * t / 24, ya + (yb - ya) * t / 24 - top * (1 - (t / 12 - 1) ** 2))
            for t in range(25)]
        for pts in (hop(x0, mid, y - 6 * z, ground, 62 * z), hop(mid, x1, ground, y - 6 * z, 62 * z)):
            c.create_line(*[v for p in pts for v in p], fill=col, width=3.5 * z, smooth=True,
                          dash=(7, 5), capstyle="round")
        c.create_line(mid - 13 * z, ground + 3 * z, mid + 13 * z, ground + 3 * z, fill=col,
                      width=4 * z, capstyle="round")
        for x, name in zip(xs, names):
            mine = name == "Bu bilgisayar"
            c.create_rectangle(x, y, x + sw, y + sh, fill=pick(CARD), width=2 * z,
                               outline=pick(INK) if mine or on else pick(LINE))
            c.create_line(x + sw * .3, y + sh + 7 * z, x + sw * .7, y + sh + 7 * z, width=4 * z,
                          fill=pick(INK) if mine or on else pick(LINE))
            c.create_text(x + sw / 2, y + sh / 2, text=name, width=sw - 12, justify="center",
                          fill=pick(INK) if mine or on else pick(MUTED), font=(FONT, 11))

    def _refresh(self):
        s = self.state_
        text, color, hint = {
            "connected": ("Bağlı", GREEN, "İmleci diğer ekranın olduğu kenara götür. Acil çıkış: Ctrl+Alt+Esc"),
            "waiting": ("Bekleniyor", AMBER, "Yer değiştirmek için ekranlara tıkla"),
            "connecting": (self.detail, AMBER, "İki bilgisayar aynı ağda olmalı"),
            "badcode": ("Kod yanlış", RED, "Diğer ekrandaki kodu kontrol et"),
            "error": ("Açılamadı", RED, self.detail),
        }.get(s, ("Bağlı değil", MUTED, "Yer değiştirmek için ekranlara tıkla"))
        self.status.configure(text=text, text_color=color)
        self.hint.configure(text=hint)
        self._draw()

    # ------------------------------------------------------------ başlatma
    def _open_privacy(self):
        subprocess.Popen(["open", "x-apple.systempreferences:com.apple.preference.security"
                          "?Privacy_Accessibility"])

    def _wait_permission(self):
        if self.Backend.allowed():
            self._start()
        else:
            self.after(1500, self._wait_permission)

    def _start(self):
        name = socket.gethostname().removesuffix(".local")
        self.finder = K.Finder(self.conf["id"])
        core = K.Core(self.backend, self.conf["side"], self.backend.name)
        put = self.ui.put
        self.engine = K.Engine(core, K.Clipboard(self.backend), self.conf["id"], name, INBOX,
                               lambda *a: put(("status", *a)), lambda *a: put(("file", *a)),
                               self.finder)
        self.engine.clip_on = self.conf["clip"]
        self.engine.on_side = lambda s: put(("side", s))

        def listen():
            try:
                self.backend.run(core)
            except Exception as e:                 # hook kurulamadı: kullanıcıya göster
                put(("status", "error", str(e)))
        threading.Thread(target=listen, daemon=True).start()
        self._show(self.pair)
        self._peers_tick()
        joining = self.conf["mode"] == "join"
        self.mode.set("Kod gir" if joining else "Kod göster")
        self._mode_changed(self.mode.get())
        if joining and self.conf.get("peer_code"):
            self.code_in.insert(0, self.conf["peer_code"])
            self._join()

    # ------------------------------------------------------------ güncelleme
    def _check_update(self):
        def work():
            try:
                info = updater.check()
            except Exception:                      # internet yok vb.: sonra yine bakılır
                return
            if info:
                self.ui.put(("newver", info))
        threading.Thread(target=work, daemon=True).start()
        self.after(6 * 3600 * 1000, self._check_update)

    def _update(self):
        self.up_btn.configure(state="disabled")

        def work():
            try:
                path = updater.download(self.new_version,
                                        lambda f: self.ui.put(
                                            ("upprog", f"İndiriliyor: %{f * 100:.0f}")))
                self.ui.put(("upprog", "Kuruluyor"))
                updater.install(path)
                self.ui.put(("quit",))
            except updater.UpdateError as e:
                self.ui.put(("uperr", str(e)))
            except Exception:
                self.ui.put(("uperr", "Güncelleme indirilemedi. Tekrar dene."))
        threading.Thread(target=work, daemon=True).start()

    def _on_update_event(self, kind, arg=None):
        if kind == "newver":
            self.new_version = arg
            self.ver_lbl.configure(text=f"Sürüm {arg['version']} hazır", text_color=INK)
            self.up_btn.pack(side="right")
        elif kind == "upprog":
            self.ver_lbl.configure(text=arg)
        else:
            self.ver_lbl.configure(text=arg)
            self.up_btn.configure(state="normal")

    # ------------------------------------------------------------ olaylar
    def _pump(self):
        latest_file = None
        while True:
            try:
                kind, *a = self.ui.get_nowait()
            except queue.Empty:
                break
            if kind == "status":
                self._on_status(*a)
            elif kind == "side":
                self._set_side(a[0], tell=False)
            elif kind == "quit":
                return self.quit_app()
            elif kind in ("newver", "upprog", "uperr"):
                self._on_update_event(kind, *a)
            else:
                latest_file = a
        if latest_file:
            ev, name, frac = latest_file
            self.file_lbl.configure(text={
                "sending": f"Gönderiliyor: {name}", "sent": f"Gönderildi: {name}",
                "receiving": f"Alınıyor: {name}", "received": f"Geldi: {name}",
                "failed": f"Aktarılamadı: {name}",
                "ready": f"Geldi, yapıştırabilirsin: {name}",
                "folder": "Klasör kopyalanamaz. Önce zip yap.",
                "toobig": "1 GB'tan büyük. Dosya gönder düğmesini kullan."}[ev])
            self.bar.set(frac)
        self.after(80, self._pump)

    def _on_status(self, state, detail):
        was, self.state_, self.detail = self.state_, state, detail
        if state == "connected":
            self.peer = detail
            self.file_lbl.configure(text=f"Dosyalar {INBOX.parent.name}/{INBOX.name} klasörüne gelir")
            self.bar.set(0)
            self._show(self.live)
        elif was == "connected":
            self._show(self.pair)
        else:
            self._refresh()

    def _swap(self):
        if self.engine:
            self._set_side(K.OPPOSITE[self.conf["side"]])

    def _set_side(self, side, tell=True):
        self.conf["side"] = side
        save_conf(self.conf)
        if tell:
            self.engine.set_side(side)
        self._draw()

    def _mode_changed(self, value):
        join = value == "Kod gir"
        self.conf["mode"] = "join" if join else "host"
        save_conf(self.conf)
        (self.hostf if join else self.joinf).pack_forget()
        (self.joinf if join else self.hostf).pack(fill="both", expand=True)
        self.engine.stop()
        self.ui.put(("status", "idle", ""))
        if not join:
            self.code_lbl.configure(text=self.conf["code"])
            self.ip_lbl.configure(text="Listede görünmezse IP: " + ", ".join(K.local_ips()))
            self.engine.host(self.conf["code"])

    def _new_code(self):
        self.conf["code"] = K.new_code()
        self._mode_changed("Kod göster")

    def _peers_tick(self):
        peers = self.finder.peers()
        key = (tuple(sorted(peers.items())), self.picked)
        if key != self.shown_peers:
            if self.picked not in peers and len(peers) == 1 and not self.conf.get("peer_id"):
                self.picked = next(iter(peers))
            self.shown_peers = (key[0], self.picked)
            for w in self.peerbox.winfo_children():
                w.destroy()
            if not peers:
                self._label(self.peerbox, "Aranıyor. Diğer bilgisayarda Pogo'yu aç ve "
                            "\"Kod göster\"i seç.", 13, MUTED, wraplength=320).pack(anchor="w")
            for pid, (name, ip, _port) in list(sorted(peers.items()))[:3]:
                b = self._button(self.peerbox, f"{name}  ({ip})", lambda p=pid: self._pick(p))
                b.configure(border_color=RED if pid == self.picked else LINE,
                            border_width=2 if pid == self.picked else 1)
                b.pack(fill="x", pady=3)
        self.after(1000, self._peers_tick)

    def _pick(self, pid):
        self.picked = pid
        self.ip_in.delete(0, "end")

    def _join(self):
        code, ip = K.clean_code(self.code_in.get()), self.ip_in.get().strip()
        peers, pid, port = self.finder.peers(), None, K.PORT
        if not ip:
            if self.picked in peers:
                pid = self.picked
                _, ip, port = peers[pid]
            elif self.conf.get("peer_ip"):
                pid, ip = self.conf.get("peer_id"), self.conf["peer_ip"]
        if not ip:
            return self.hint.configure(text="Önce listeden bir bilgisayar seç ya da IP yaz")
        if len(code) != 8:
            return self.hint.configure(text="Kod 8 karakter olmalı")
        self.conf.update(peer_ip=ip, peer_id=pid, peer_code=code)
        save_conf(self.conf)
        self.engine.connect(ip, port, code, pid)

    def _disconnect(self):
        self.engine.stop()
        self.conf.pop("peer_code", None)
        save_conf(self.conf)
        self._mode_changed(self.mode.get())

    def _pick_files(self):
        for p in filedialog.askopenfilenames(title="Gönderilecek dosyalar"):
            self.engine.send_file(p)

    def _clip_changed(self):
        self.conf["clip"] = self.engine.clip_on = bool(self.clip_sw.get())
        save_conf(self.conf)

    def quit_app(self):
        if self.engine:
            self.engine.stop()
        self.destroy()


if __name__ == "__main__":
    App().mainloop()
