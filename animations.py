"""Small terminal animations for the Go installer (standard library only).

Run this file on its own to preview them without installing anything:

    python animations.py
"""
import os
import shutil
import sys
import threading
import time

CYAN, AQUA, PINK = (0, 173, 216), (93, 201, 226), (206, 50, 98)
GREEN, YELLOW, WHITE, GREY = (80, 200, 120), (240, 190, 70), (255, 255, 255), (120, 130, 140)

LOGO = (
    "  ▄▀▀▀▀ ▄▀▀▀▄",
    " █  ▀█ █   █",
    "▀▄▄▄▀ ▀▄▄▄▀",
)
SPEED_LINES = (5, 8, 3)
FPS = 30

# The classic Windows console font has no Braille, check mark or ◔ glyphs.
FANCY = {"spin": "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏", "ok": "✓", "fail": "✗", "bar": "━", "dot": "·", "gopher": "ʕ◔ϖ◔ʔ", "blink": "ʕ-ϖ-ʔ"}
CLASSIC = {**FANCY, "spin": "|/-\\", "ok": "√", "fail": "×", "gopher": "ʕ•ϖ•ʔ"}
ASCII = {"spin": "|/-\\", "ok": "+", "fail": "x", "bar": "=", "dot": ".", "gopher": "(o.o)", "blink": "(-.-)"}


def mix(a, b, amount):
    amount = max(0.0, min(1.0, amount))
    return tuple(round(x + (y - x) * amount) for x, y in zip(a, b))


def ease_out(t):
    return 1 - (1 - min(1.0, t)) ** 3


def enable_windows_ansi():
    """Turn on escape-code support in the Windows console; False if it has none."""
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32")
    kernel32.GetStdHandle.restype = wintypes.HANDLE
    handle = wintypes.HANDLE(kernel32.GetStdHandle(-11))
    mode = wintypes.DWORD()
    return bool(
        kernel32.GetConsoleMode(handle, ctypes.byref(mode))
        and kernel32.SetConsoleMode(handle, mode.value | 0x0004)
    )


class UI:
    def __init__(self, animate=True):
        env = os.environ
        terminal = sys.stdout.isatty() and env.get("TERM") != "dumb"
        if terminal and os.name == "nt":
            terminal = enable_windows_ansi()
        self.live = terminal and animate
        self.color = terminal and not env.get("NO_COLOR")
        # Terminals that don't announce 24-bit colour (e.g. Terminal.app) get the 256-colour palette.
        self.truecolor = os.name == "nt" or env.get("COLORTERM") in ("truecolor", "24bit")
        self.glyphs = self._pick_glyphs()

    @staticmethod
    def _pick_glyphs():
        try:
            "".join([*FANCY.values(), *LOGO]).encode(sys.stdout.encoding or "ascii")
        except (UnicodeEncodeError, LookupError):
            # Names and paths may still hold characters this terminal can't show.
            sys.stdout.reconfigure(errors="replace")
            return ASCII
        modern = os.name != "nt" or os.environ.get("WT_SESSION") or os.environ.get("TERM_PROGRAM")
        return FANCY if modern else CLASSIC

    # -- drawing helpers ---------------------------------------------------

    def paint(self, text, rgb, bold=False):
        if not self.color:
            return text
        if self.truecolor:
            code = "38;2;{};{};{}".format(*rgb)
        else:
            r, g, b = (round(c / 255 * 5) for c in rgb)
            code = "38;5;{}".format(16 + 36 * r + 6 * g + b)
        return "\x1b[{}{}m{}\x1b[0m".format("1;" if bold else "", code, text)

    def shine(self, text, center, start=0, bold=False):
        """Cyan-to-aqua text with a soft highlight centred on column `center`."""
        out = []
        for i, char in enumerate(text, start):
            base = mix(CYAN, AQUA, i / 30)
            out.append(char if char == " " else self.paint(char, mix(base, WHITE, 1 - abs(i - center) / 4), bold))
        return "".join(out)

    def write(self, text):
        sys.stdout.write(text)
        sys.stdout.flush()

    def play(self, seconds, draw):
        """Call draw(progress 0..1) at a steady frame rate, always ending on 1."""
        frames = max(1, round(seconds * FPS))
        self.write("\x1b[?25l")
        try:
            for frame in range(1, frames + 1):
                draw(frame / frames)
                time.sleep(1 / FPS)
        finally:
            self.write("\x1b[?25h")

    # -- scenes ------------------------------------------------------------

    def intro(self, tagline):
        size = shutil.get_terminal_size()
        if self.glyphs is ASCII or size.columns < 30 or not (self.live or self.color):
            self.write("\n  {}\n\n".format(self.paint(tagline, CYAN, bold=True)))
            return
        travel = max(SPEED_LINES) + 2

        def draw(progress, first=False):
            slide = ease_out(progress / 0.5)
            sweep = (progress - 0.4) / 0.6 * (travel + 24)
            rows = []
            for row, length in zip(LOGO, SPEED_LINES):
                column = round(slide * travel)
                slant = len(row) - len(row.lstrip())
                trail = (self.glyphs["bar"] * round(slide * length)).rjust(max(0, column + slant - 1))
                body = trail.ljust(column + slant) + row.lstrip()
                rows.append("  " + self.shine(body, sweep) + "\x1b[K\n")
            self.write(("" if first else "\x1b[3A\r") + "".join(rows))

        self.write("\n")
        if self.live and size.lines > 5:
            self.write("\n" * 3)
            self.play(1.0, draw)
        else:
            draw(1, first=True)
        self.write("\n  {}\n\n".format(self.paint(tagline[: size.columns - 3], GREY)))

    def step(self, label, total=None):
        return Step(self, label, total)

    def warn(self, message):
        self.write("  {} {}\n".format(self.paint("!", YELLOW, bold=True), message))

    def fail(self, message):
        self.write("\n  {} {}\n\n".format(self.paint(self.glyphs["fail"], PINK, bold=True), message))

    def finale(self, message, hint):
        gopher, blink = self.glyphs["gopher"], self.glyphs["blink"]
        self.write("\n")

        def draw(progress):
            shown = round(ease_out(progress / 0.5) * len(message))
            face = blink if 0.55 < progress < 0.68 else gopher
            text = self.shine(message[:shown], progress * (len(message) + 12) - 6, bold=True)
            self.write("\r  {}  {}\x1b[K".format(self.paint(face, AQUA, bold=True), text))

        if self.live and shutil.get_terminal_size().columns > len(message) + 10:
            self.play(1.0, draw)
        else:
            self.write("  {}  {}".format(self.paint(gopher, AQUA, bold=True), self.paint(message, CYAN, bold=True)))
        self.write("\n  {}  {}\n\n".format(" " * len(gopher), hint))


class Step:
    """One line of output: a spinner (or a running gopher) that settles into a check mark."""

    def __init__(self, ui, label, total=None):
        self.ui, self.label, self.total = ui, label, total
        self.count, self.detail, self.unit = 0, "", ""
        self._shown = 0.0
        self._stop = threading.Event()
        self._thread = None

    def __enter__(self):
        self.started = time.monotonic()
        if self.ui.live:
            self.ui.write("\x1b[?25l")
            self._thread = threading.Thread(target=self._animate, daemon=True)
            self._thread.start()
        elif self.total:
            self.ui.write("    {} ...\n".format(self.label))
        return self

    def __exit__(self, error, *_):
        if self._thread:
            self._stop.set()
            self._thread.join()
            self.ui.write("\r\x1b[K\x1b[?25h")
        glyphs = self.ui.glyphs
        icon = self.ui.paint(glyphs["fail"], PINK, True) if error else self.ui.paint(glyphs["ok"], GREEN, True)
        detail = "stopped" if error else self.detail
        self.ui.write("  {} {:<9} {}\n".format(icon, self.label, detail))

    @property
    def elapsed(self):
        return time.monotonic() - self.started

    def _animate(self):
        frame = 0
        while not self._stop.wait(1 / FPS):
            spin = self.ui.glyphs["spin"]
            icon = self.ui.paint(spin[frame // 3 % len(spin)], CYAN)
            room = shutil.get_terminal_size().columns - 16
            body = self._bar(frame, room) if self.total else self.ui.paint(self.detail[: max(0, room)], GREY)
            self.ui.write("\r  {} {:<9} {}\x1b[K".format(icon, self.label, body))
            frame += 1

    def _bar(self, frame, room):
        """A gopher running along the track, eating the dots in front of it."""
        glyphs = self.ui.glyphs
        self._shown += (min(1.0, self.count / self.total) - self._shown) * 0.25
        stats = "{:>4.0%}".format(self._shown)
        if self.unit == "MB":
            stats += "  {:.1f} MB/s".format(self.count / 1e6 / max(self.elapsed, 0.1))
        gopher = glyphs["blink"] if frame % 75 > 70 else glyphs["gopher"]
        width = min(34, room - len(gopher) - len(stats) - 1)
        if width < 4:
            return stats.strip()
        done = round(self._shown * width)
        track = "".join(glyphs["dot"] if i % 2 else " " for i in range(done, width))
        return "{}{}{} {}".format(
            self.ui.shine(glyphs["bar"] * done, frame * 0.8 % 50),
            self.ui.paint(gopher, AQUA, bold=True),
            self.ui.paint(track, GREY),
            self.ui.paint(stats, GREY),
        )


def demo():
    ui = UI()
    ui.intro("Animation preview - nothing is installed")
    with ui.step("System") as step:
        step.detail = "looking around"
        time.sleep(0.8)
    with ui.step("Download", total=70e6) as step:
        step.unit = "MB"
        for _ in range(100):
            step.count += 0.7e6
            time.sleep(0.03)
        step.detail = "70.0 MB"
    ui.finale("That's all of it", "Run script.py to install Go")


if __name__ == "__main__":
    try:
        demo()
    except KeyboardInterrupt:
        sys.exit(130)
