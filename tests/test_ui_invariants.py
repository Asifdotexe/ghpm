"""UI invariant tests enforcing Impeccable and visual-craft rules in index.html."""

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


def test_no_multicolor_gradients():
    html = _non_db_html()
    assert "bg-gradient-to-" not in html, "Multi-color Tailwind gradients must not be used"
    body_css = re.search(r"body\s*\{[^}]*\}", html)
    assert body_css and "radial-gradient(" not in body_css.group(0), (
        "Decorative radial-gradient must not be used on body"
    )


def test_asymmetric_hero_kpi_without_icon_tiles():
    html = _non_db_html()
    kpi_match = re.search(
        r'<section aria-label="Key metrics".*?</section>',
        html,
        flags=re.DOTALL,
    )
    assert kpi_match, "Key metrics section must exist"
    kpi_section = kpi_match.group(0)
    assert "<svg" not in kpi_section, "KPI cards must not contain colored SVG icon tiles"
    assert "text-4xl" in kpi_section, "Hero KPI must use text-4xl (36px) hierarchy"
    assert 'id="hero-sparkline"' in kpi_section, "Hero KPI must include inline sparkline"
    assert kpi_section.count("text-2xl") == 3, "Exactly 3 secondary KPIs at text-2xl"


def test_shadows_only_on_floating_elements():
    html = _non_db_html()
    assert "shadow-sm" not in html, "Static cards/badges must not use shadow-sm"


def test_border_clutter_eliminated_and_horizontal_only_table():
    html = _non_db_html()
    assert "border-gh-border" not in html, "Container border-gh-border outlines must be removed"
    total_borders = [
        b for b in re.findall(r"\bborder(?:-[a-zA-Z0-9/\[\].]+)?", html)
        if b not in {"border-radius", "border-collapse"}
    ]
    assert len(total_borders) <= 30, f"Expected >= 80% border reduction (<=30), got {len(total_borders)}"
    assert "divide-white/[0.07]" in html, "Table rows must use 7% white horizontal dividers"
    assert "border-[#6e7681]" in html, "Search input must retain >= 3:1 visible border"


def test_strict_type_scale_and_contextual_copy():
    html = _non_db_html()
    disallowed_sizes = re.findall(r"\btext-(?:base|lg|xl|3xl|5xl)\b", html)
    assert not disallowed_sizes, f"Disallowed intermediate type sizes found: {disallowed_sizes}"
    assert 'id="overview-context-copy"' in html
    assert "function renderHeroSparkline" in html


def test_applicable_microinteractions_present():
    html = _non_db_html()
    assert "content-fade-in" in html
    assert "empty-state-enter" in html
    assert "function toggleSurfaceTheme" in html
    assert "startViewTransition" in html


def test_five_vanilla_react_bits_ports_and_zero_runtime_bloat():
    html = _non_db_html()
    assert "function animateCountUp" in html
    assert "spotlight-card" in html
    assert 'id="spark-readout"' in html and "spark-guide" in html
    assert 'id="vel-rubber-thumb"' in html and "function positionVelThumb" in html
    assert "function triggerClickSpark" in html
    assert "prefers-reduced-motion" in html

    script_srcs = re.findall(r'<script[^>]+src="([^"]+)"', html)
    for src in script_srcs:
        assert not any(lib in src.lower() for lib in ("react", "gsap", "three", "ogl", "framer")), (
            f"External heavy runtime script not allowed: {src}"
        )


def test_distilled_table_and_ddmmyyyy_date_format():
    html = _non_db_html()
    assert "function formatDateDDMMYYYY" in html
    assert "whitespace-nowrap" in html
    assert 'colspan="4"' in html
