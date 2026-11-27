import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PROMPTS = ROOT / "prompts"


def load_config(path: Path = ROOT / "config.toml") -> dict:
    with path.open("rb") as file:
        return tomllib.load(file)


def load_prompt(name: str, **fields) -> str:
    return (PROMPTS / f"{name}.md").read_text().format(**fields)
