"""Turn page data into one self-contained HTML document."""

from __future__ import annotations

import base64
import json
from functools import lru_cache
from importlib import resources
from typing import Any


def _asset(name: str) -> str:
    return resources.files("driftogram").joinpath("web").joinpath(name).read_text(encoding="utf-8")


@lru_cache(maxsize=1)
def _fonts_css() -> str:
    """The website's two typefaces, inside the page, so it needs no request to show them.

    Newsreader for headings, Instrument Sans for everything else, and the letters of the name
    cut from Archivo; all under the SIL Open Font Licence, whose texts ship beside the files.
    """
    web = resources.files("driftogram").joinpath("web")
    rules = []
    for family, name, weights in (("Newsreader", "newsreader.woff2", "300 700"), ("Instrument Sans", "instrument-sans.woff2", "400 700"),
                                  ("Driftogram Wordmark", "wordmark.woff2", "760")):
        data = base64.b64encode(web.joinpath(name).read_bytes()).decode("ascii")
        rules.append(f'@font-face{{font-family:"{family}";src:url(data:font/woff2;base64,{data}) format("woff2");'
                     f"font-weight:{weights};font-style:normal;font-display:swap}}")
    return "".join(rules)


def safe_json(data: Any) -> str:
    """JSON that is safe inside a <script> element whatever the prompts contain.

    Prompts routinely hold ``</script>``, HTML comments and odd line separators. Escaping
    ``<``, ``>`` and ``&`` means the data can never end the script element or open a tag.
    """
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    return (text.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
            .replace("\u2028", "\\u2028").replace("\u2029", "\\u2029"))


def render_page(data: dict[str, Any], live: bool) -> str:
    data = dict(data)
    data["meta"] = dict(data["meta"], live=live)
    html = _asset("index.html")
    # Data goes in last, and only once, so nothing inside it can be mistaken for a placeholder.
    html = html.replace("/*__CSS__*/", _fonts_css() + _asset("style.css")).replace("/*__JS__*/", _asset("app.js"))
    return html.replace("__DATA__", safe_json(data), 1)


def render_progress(theme: str = "auto") -> str:
    """The page shown while the command is still reading and embedding, in the chosen colour mode."""
    html = _asset("progress.html").replace("/*__FONTS__*/", _fonts_css())
    if theme in ("light", "dark"):
        html = html.replace('<html lang="en">', f'<html lang="en" data-theme="{theme}">', 1)
    return html
