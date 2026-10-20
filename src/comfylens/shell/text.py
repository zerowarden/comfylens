"""Read the stopword list from the bundled data or from the configured file."""

from importlib import resources
from pathlib import Path


def load_stopwords(path: str = "") -> frozenset[str]:
    """The bundled list, or one word per line from `path`; # starts a comment."""
    if path:
        text = Path(path).expanduser().read_text("utf-8")
    else:
        text = resources.files("comfylens.data").joinpath("stopwords_en.txt").read_text("utf-8")
    words = (line.split("#", 1)[0].strip().lower() for line in text.splitlines())
    return frozenset(w for w in words if w)
