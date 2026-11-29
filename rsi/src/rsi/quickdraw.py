"""Doodles from Google's Quick, Draw! dataset, as strokes the arm can draw and pages the models can look at.

The dataset holds people's 20-second doodles of 345 words, stored as pen strokes. Each doodle carries
`recognized`: whether Google's classifier named it during the game. So one word gives real line drawings
that a viewer did recognise and ones a viewer did not, with no arm and no marker needed.

Data: https://github.com/googlecreativelab/quickdraw-dataset, made available by Google, Inc. under
CC BY 4.0. Credit it wherever these drawings are shown.

The "simplified" files are used: one JSON object per line, strokes as [[x...], [y...]] in a 0-255
box with +y down.
"""

import io
import json
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterable, Iterator
from pathlib import Path

from PIL import Image, ImageDraw

from rsi.strokes import Stroke, render, stroke_length

URL = "https://storage.googleapis.com/quickdraw_dataset/full/simplified/{}.ndjson"
CATEGORIES = "https://github.com/googlecreativelab/quickdraw-dataset/blob/master/categories.txt"
ATTRIBUTION = (
    "The Quick, Draw! Dataset, Google, Inc., CC BY 4.0. https://github.com/googlecreativelab/quickdraw-dataset"
)


def to_strokes(drawing: list[list[list[float]]], width_mm: float, height_mm: float, margin_mm: float) -> list[Stroke]:
    """One doodle, scaled to fill the drawing area inside `margin_mm` and centred, in mm with +y up."""
    strokes = [list(zip(xs, ys)) for xs, ys in drawing if len(xs) >= 2]
    points = [point for stroke in strokes for point in stroke]
    if not points:
        return []
    left, right = min(x for x, _ in points), max(x for x, _ in points)
    top, bottom = min(y for _, y in points), max(y for _, y in points)
    scale = min((width_mm - 2 * margin_mm) / max(right - left, 1), (height_mm - 2 * margin_mm) / max(bottom - top, 1))
    x0 = (width_mm - (right - left) * scale) / 2
    y0 = (height_mm - (bottom - top) * scale) / 2
    return [
        [(round(x0 + (x - left) * scale, 2), round(height_mm - y0 - (y - top) * scale, 2)) for x, y in stroke]
        for stroke in strokes
    ]


def read_lines(category: str, file: Path | None = None) -> Iterator[str]:
    """The category's doodles, one JSON line each. A download stops as soon as the caller stops reading."""
    if file is not None:
        with file.open() as lines:
            yield from lines
        return
    url = URL.format(urllib.parse.quote(category))
    try:
        with urllib.request.urlopen(url, timeout=30) as response:
            for line in response:
                yield line.decode()
    except urllib.error.HTTPError as error:
        raise SystemExit(
            f'Could not get "{category}" ({error.code}) from {url}\n'
            f"Category names are lowercase words, such as cat or hot air balloon. The 345 names: {CATEGORIES}"
        ) from error


def pick(
    lines: Iterable[str], recognised: int, unrecognised: int, max_strokes: int, skip: int = 0, scan: int = 5000
) -> list[dict]:
    """The first doodles of each kind with at most `max_strokes` strokes, from at most `scan` lines after `skip`."""
    wanted = {True: recognised, False: unrecognised}
    picked: list[dict] = []
    for number, line in enumerate(lines):
        if number < skip:
            continue
        if number >= skip + scan or not any(wanted.values()):
            break
        doodle = json.loads(line)
        kind = bool(doodle["recognized"])
        if wanted[kind] and 1 <= len(doodle["drawing"]) <= max_strokes:
            wanted[kind] -= 1
            picked.append(doodle)
    return sorted(picked, key=lambda doodle: not doodle["recognized"])


def contact_sheet(pages: list[tuple[bytes, str]], columns: int = 4) -> bytes:
    """The pages in a grid, each under its label."""
    images = [Image.open(io.BytesIO(jpeg)) for jpeg, _ in pages]
    width, height, label = images[0].width, images[0].height, 30
    rows = -(-len(images) // columns)
    sheet = Image.new("RGB", (columns * width, rows * (height + label)), "white")
    draw = ImageDraw.Draw(sheet)
    for index, (image, (_, text)) in enumerate(zip(images, pages)):
        x, y = (index % columns) * width, (index // columns) * (height + label)
        draw.text((x + 8, y + 4), text, fill="black", font_size=20)
        sheet.paste(image, (x, y + label))
        draw.rectangle((x, y + label, x + width - 1, y + label + height - 1), outline="lightgray")
    buffer = io.BytesIO()
    sheet.save(buffer, "JPEG", quality=90)
    return buffer.getvalue()


def fetch(
    category: str,
    out: Path,
    config: dict,
    *,
    recognised: int,
    unrecognised: int,
    max_strokes: int,
    margin_mm: float,
    skip: int = 0,
    file: Path | None = None,
) -> list[dict]:
    """Write each picked doodle as a strokes file and a page, with a contact sheet and an index.

    The strokes files are what `rsi plot` draws. The pages show each doodle as the pen would draw it.
    """
    drawing = config["drawing"]
    width, height = drawing["width_mm"], drawing["height_mm"]
    folder = out / category.replace(" ", "_")
    folder.mkdir(parents=True, exist_ok=True)
    index, pages = [], []
    for number, doodle in enumerate(
        pick(read_lines(category, file), recognised, unrecognised, max_strokes, skip), start=1
    ):
        strokes = to_strokes(doodle["drawing"], width, height, margin_mm)
        kind = "recognised" if doodle["recognized"] else "unrecognised"
        name = f"{number:02d}_{kind}_{doodle['key_id']}"
        page = render(strokes, width, height, drawing["marker_width_mm"])
        (folder / f"{name}.json").write_text(json.dumps(strokes))
        (folder / f"{name}.jpg").write_bytes(page)
        pages.append((page, f"{number:02d} {kind}, {len(strokes)} strokes"))
        index.append(
            {
                "file": f"{name}.json",
                "page": f"{name}.jpg",
                "word": doodle["word"],
                "recognised": doodle["recognized"],
                "key_id": doodle["key_id"],
                "country": doodle.get("countrycode"),
                "strokes": len(strokes),
                "line_mm": round(sum(map(stroke_length, strokes))),
            }
        )
    if pages:
        (folder / "sheet.jpg").write_bytes(contact_sheet(pages))
    (folder / "index.json").write_text(json.dumps({"attribution": ATTRIBUTION, "drawings": index}, indent=2))
    return index
