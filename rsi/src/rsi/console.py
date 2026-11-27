"""The console: the one channel a goal reaches the loop through.

A human or the real arm types on the keyboard into this terminal. The mock arm presses `key()`
directly, the sim keyboard sends its key events here, and the paste fallback calls `submit()`.
The console knows the line as typed so far, so plain code can check that each key landed.
"""

import asyncio
import atexit
import json
import sys
import threading
from pathlib import Path

from rsi.keyboard import BACKSPACE, ENTER


class Console:
    def __init__(self) -> None:
        self._lines: asyncio.Queue[str] = asyncio.Queue()
        self.line = ""  # typed so far, not yet entered
        self.reads_single_keys = False  # true once stdin is a terminal read key by key
        self.mirror: Path | None = None  # a file that always holds `line`, for the viewer

    def listen_to_stdin(self) -> None:
        """Keys from a terminal arrive one at a time; piped input arrives a line at a time."""
        loop = asyncio.get_running_loop()
        if sys.stdin.isatty():
            import termios
            import tty

            descriptor = sys.stdin.fileno()
            saved = termios.tcgetattr(descriptor)
            tty.setcbreak(descriptor)  # no line buffering and no echo: `key()` echoes
            atexit.register(termios.tcsetattr, descriptor, termios.TCSADRAIN, saved)
            self.reads_single_keys = True

            def read_keys() -> None:
                while char := sys.stdin.read(1):
                    if char == "\x1b":  # an arrow or function key sends Escape and a short sequence: types nothing
                        char = sys.stdin.read(1)
                        if char in "[O":
                            while not "@" <= sys.stdin.read(1) <= "~":
                                pass
                            continue
                    loop.call_soon_threadsafe(self.key, {"\r": ENTER, "\x7f": BACKSPACE}.get(char, char))

            threading.Thread(target=read_keys, daemon=True).start()
            return

        def read_lines() -> None:
            for line in sys.stdin:
                loop.call_soon_threadsafe(self._lines.put_nowait, line.rstrip("\n"))

        threading.Thread(target=read_lines, daemon=True).start()

    async def listen_to_sim_keyboard(self, port: int) -> None:
        """Key-down events from the keyboard in the MuJoCo scene (scripts/sim_with_keyboard.py)."""
        console = self

        class KeyEvents(asyncio.DatagramProtocol):
            def datagram_received(self, data: bytes, address) -> None:
                event = json.loads(data)
                if event["event"] == "down":
                    console.key(event["key"])

        await asyncio.get_running_loop().create_datagram_endpoint(KeyEvents, local_addr=("127.0.0.1", port))

    def submit(self, text: str) -> None:
        self._lines.put_nowait(text)

    def key(self, char: str) -> None:
        """One keypress, echoed as a terminal would. Keys that type nothing (Shift, F5, arrows) are ignored."""
        if char == ENTER:
            print(flush=True)
            self.submit(self.line)
            self.line = ""
        elif char == BACKSPACE:
            if self.line:
                self.line = self.line[:-1]
                print("\b \b", end="", flush=True)
        elif len(char) == 1 and char.isprintable():
            self.line += char
            print(char, end="", flush=True)
        self._show_line()

    def _show_line(self) -> None:
        if self.mirror is None:
            return
        try:
            self.mirror.write_text(self.line)
        except OSError:  # the viewer is a spectator: it must never stop a key from landing
            pass

    @property
    def lines_waiting(self) -> int:
        return self._lines.qsize()

    def clear(self) -> None:
        """Drop what was typed while nobody was asking, so it cannot become the next goal."""
        while not self._lines.empty():
            self._lines.get_nowait()
        if self.line:
            print("\b \b" * len(self.line), end="", flush=True)
            self.line = ""
        self._show_line()

    async def read_goal(self) -> str:
        while not (line := (await self._lines.get()).strip()):
            pass
        print(f"goal> {line}", flush=True)
        return line

    async def wait_for_enter(self, message: str) -> None:
        print(message, flush=True)
        self.clear()
        await self._lines.get()

    @staticmethod
    def show(text: str) -> None:
        print(text, flush=True)
