import asyncio

from rsi.arm import MockArm
from rsi.config import load_config
from rsi.console import Console
from rsi.keyboard import BACKSPACE, ENTER
from rsi.loop import next_goal, type_checked

NEIGHBOUR = {"a": "s", "t": "y"}


class FaultyArm(MockArm):
    """A mock arm whose presses go wrong in the ways a real keyboard allows, by press number."""

    def __init__(self, console, faults: dict[int, str]) -> None:
        super().__init__(console, load_config())
        self.faults, self.presses = faults, []

    async def type_text(self, text):
        for char in text:
            fault = self.faults.get(len(self.presses))
            self.presses.append(char)
            if fault == "miss":
                continue
            self.console.key(NEIGHBOUR[char] if fault == "neighbour" else char)
            if fault == "double":
                self.console.key(char)


def _type(text, faults):
    console = Console()
    arm = FaultyArm(console, faults)

    async def go():
        ok = await type_checked(console, arm, text)
        return ok, (await console.read_goal() if console.lines_waiting else None)

    return *asyncio.run(go()), arm.presses


def test_clean_typing_presses_each_key_once():
    ok, received, presses = _type("cat", {})
    assert ok and received == "cat" and presses == ["c", "a", "t", ENTER]


def test_a_key_that_did_not_register_is_pressed_again():
    ok, received, presses = _type("cat", {1: "miss", 4: "miss"})
    assert ok and received == "cat" and presses == ["c", "a", "a", "t", ENTER, ENTER]


def test_a_neighbouring_key_is_taken_back_and_retyped():
    ok, received, presses = _type("cat", {1: "neighbour"})
    assert ok and received == "cat" and presses == ["c", "a", BACKSPACE, "a", "t", ENTER]


def test_a_doubled_key_is_taken_back():
    ok, received, presses = _type("cat", {2: "double"})
    assert ok and received == "cat" and presses == ["c", "a", "t", BACKSPACE, ENTER]


def test_a_keyboard_that_sends_nothing_fails_fast_and_the_goal_is_pasted():
    ok, received, presses = _type("cat face", dict.fromkeys(range(100), "miss"))
    assert not ok and received is None and len(presses) == 4

    console = Console()
    arm = FaultyArm(console, dict.fromkeys(range(100), "miss"))
    goal, mode = asyncio.run(next_goal(console, arm, "cat face", paste=False))
    assert (goal, mode) == ("cat face", "paste after typing failed")
