"""Unit tests for the SVG validation and rendering helpers."""

import pytest

from src.utils.svg_render import render_svg_to_png, validate_svg

VALID_SVG = (
    "<svg xmlns='http://www.w3.org/2000/svg' width='100' height='100'>"
    "<rect width='100' height='100' fill='red'/></svg>"
)
MALFORMED_SVG = "<svg><rect></svg>"
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


class TestValidateSvg:
    def test_accepts_well_formed_svg(self):
        assert validate_svg(VALID_SVG) is True

    def test_rejects_malformed_xml(self):
        assert validate_svg(MALFORMED_SVG) is False

    def test_rejects_empty_string(self):
        assert validate_svg("") is False


class TestRenderSvgToPng:
    def test_returns_png_bytes_for_valid_svg(self):
        result = render_svg_to_png(VALID_SVG, width=100, height=100)

        assert isinstance(result, bytes)
        assert result.startswith(PNG_SIGNATURE)

    def test_raises_value_error_for_invalid_svg(self):
        with pytest.raises(ValueError, match="^Failed to render SVG"):
            render_svg_to_png(MALFORMED_SVG, width=100, height=100)
