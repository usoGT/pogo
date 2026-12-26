"""Linux'ta arayüzü geliştirirken kullanılan boş arka uç."""
import time


class Backend:
    name = "linux"

    @staticmethod
    def allowed(prompt=False):
        return True

    def bounds(self):
        return 0, 0, 1920, 1080

    def run(self, core):
        while True:
            time.sleep(1)

    def clip_seq(self):
        return 0

    def clip_files(self):
        return []

    def warp(self, *a): pass
    set_capture = inject_move = inject_button = inject_scroll = inject_key = clip_set_files = warp
