"""The arm interface the loop drives, and the mock backend."""

from typing import Protocol

from rsi.console import Console
from rsi.strokes import Stroke, marker_faults, render


class Arm(Protocol):
    async def draw_polyline(self, points_mm: Stroke) -> None:
        """Draw one pen-down stroke through points in drawing-area millimetres (+y up)."""

    async def type_text(self, text: str) -> None:
        """Press each key of `text` on the keyboard; "\\n" is Enter."""

    async def photograph(self) -> bytes:
        """A JPEG of the page."""

    def new_page(self) -> None:
        """Forget earlier rounds' strokes (a human swaps the real sheet)."""


class MockArm:
    """Records strokes and renders them as the page photo; types into the console directly."""

    def __init__(self, console: Console, config: dict) -> None:
        self.console = console
        self.config = config
        self.drawn: list[Stroke] = []

    async def draw_polyline(self, points_mm: Stroke) -> None:
        self.drawn.append(list(points_mm))

    async def type_text(self, text: str) -> None:
        for char in text:
            self.console.key(char)

    async def photograph(self) -> bytes:
        return render_page(self.drawn, self.config, with_faults=True)

    def new_page(self) -> None:
        self.drawn = []


def render_page(strokes: list[Stroke], config: dict, *, with_faults: bool = False) -> bytes:
    """The page as drawn: clean for the plan, or with fake marker faults standing in for a photo."""
    drawing, blots = config["drawing"], []
    if with_faults:
        marker = config["fake_marker"]
        strokes, blots = marker_faults(
            strokes,
            drawing["corner_split_degrees"],
            marker["blot_mm"],
            marker["min_feature_mm"],
            marker["wobble_mm"],
            marker["seed"],
        )
    return render(strokes, drawing["width_mm"], drawing["height_mm"], drawing["marker_width_mm"], blots)
