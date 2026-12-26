"""UI invariant tests enforcing zero Impeccable audit regressions in index.html."""

import re
from pathlib import Path

INDEX_HTML = Path("index.html")


def _non_db_html() -> str:
    """Return index.html content with the injected DB JSON payload stripped."""
    content = INDEX_HTML.read_text(encoding="utf-8")
    return re.sub(r"let DB = .*?;", "let DB = {};", content, count=1, flags=re.DOTALL)


def test_no_overused_geist_font():
    html = _non_db_html()
    assert "Geist" not in html, "Geist / Geist Mono font references must not appear in index.html"


def test_no_pulsing_status_dot():
    html = _non_db_html()
    assert "animate-pulse" not in html, "animate-pulse must not be used on status dots"


def test_no_nested_card_callout():
    html = _non_db_html()
    assert "p-3 rounded bg-gh-dark/50 border border-gh-border/60" not in html


def test_no_undersized_or_tiny_text():
    html = _non_db_html()
    assert "text-[10px]" not in html, "10px functional text is below the 11px floor"
    assert "text-[11px]" not in html, "11px body text must be at least 12px (text-xs)"
    svg_small_fonts = re.findall(r'font-size="([0-9]+)"', html)
    for size in svg_small_fonts:
        assert int(size) >= 11, f"SVG font-size={size} is below 11px floor"


def test_no_low_contrast_subtext_opacity():
    html = _non_db_html()
    low_contrast = re.findall(r"text-gh-subtext/(?:[1-6]0)\b", html)
    assert not low_contrast, f"Low-contrast subtext opacity classes found: {low_contrast}"


def test_no_em_dashes_in_ui_copy():
    html = _non_db_html()
    assert "\u2014" not in html and "&mdash;" not in html, "Em-dashes found in UI markup/templates"


def test_no_decorative_grid_line_background():
    html = _non_db_html()
    assert "linear-gradient(to right" not in html
    assert "linear-gradient(to bottom" not in html
