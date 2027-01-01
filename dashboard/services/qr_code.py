"""A QR code shown once on a page: a phone's tunnel configuration, an
admin phone's, or the OptiGate app's enrolment code."""
from __future__ import annotations


class QrCode:
    SCALE = 4
    BORDER = 2

    def __init__(self, text: str) -> None:
        self._text = text

    def data_uri(self) -> str:
        """A standalone SVG for an <img>: svg_inline() leaves out the SVG
        namespace, and a browser shows such an image as broken."""
        import segno

        return segno.make(self._text, error="m").svg_data_uri(scale=self.SCALE, border=self.BORDER)
