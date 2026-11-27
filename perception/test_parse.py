"""Run: .venv/bin/python -m pytest -q test_parse.py (needs no GPU or weights)."""

import importlib.util
import sys
import types
from pathlib import Path


def load_parse_point():
    # server.py imports torch, SAM2 and transformers at module level; stub them so the parser loads alone.
    for name in ("torch", "sam2", "sam2.sam2_image_predictor", "transformers", "transformers.dynamic_module_utils"):
        stub = types.ModuleType(name)
        stub.SAM2ImagePredictor = stub.AutoModelForCausalLM = stub.AutoProcessor = stub.GenerationConfig = stub.get_imports = object
        sys.modules.setdefault(name, stub)
    spec = importlib.util.spec_from_file_location("server", Path(__file__).parent / "server.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.parse_point


def test_percent_point_becomes_pixels():
    parse_point = load_parse_point()
    text = 'the grasp is on the handle.\n\n<point x="28.6" y="20.7" alt="Where to grasp">Where</point>'
    assert parse_point(text, 640, 480) == (28.6 / 100 * 640, 20.7 / 100 * 480)


def test_no_point_gives_none():
    assert load_parse_point()("I cannot see a mug.", 640, 480) is None
