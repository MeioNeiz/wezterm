#!/usr/bin/env python3
"""Builds cc-agents.ttf: agent logos as glyphs for the tab bar, which draws only text.

Logo paths: simple-icons (CC0), 24x24 viewBox. Needs fonttools (pip install fonttools).
Glyph geometry must match ICON_ADVANCE in wezterm.lua.
"""
import re
from pathlib import Path

from fontTools.fontBuilder import FontBuilder
from fontTools.pens.cu2quPen import Cu2QuPen
from fontTools.pens.transformPen import TransformPen
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.svgLib.path import parse_path

HERE = Path(__file__).parent
EM = 2048
SIZE = 1536  # 0.75 em: about Roboto's cap height plus a little
BEARING = 160
ADVANCE = SIZE + 2 * BEARING
CENTRE = 728  # middle of Roboto Bold's cap height (1456)
# Supplementary PUA-B: Nerd Fonts' Material Design set fills PUA-A
GLYPHS = {0x100000: 'claude', 0x100001: 'openai', 0x100002: 'fable', 0x100003: 'astra'}


def glyph(name):
    svg = (HERE / 'src' / f'{name}.svg').read_text()
    d = re.search(r'<path d="([^"]+)"', svg).group(1)
    pen = TTGlyphPen(None)
    scale = SIZE / 24
    # SVG y runs down: flip, then lift the centre onto CENTRE
    to_font = (scale, 0, 0, -scale, BEARING, CENTRE + SIZE / 2)
    parse_path(d, TransformPen(Cu2QuPen(pen, max_err=1, reverse_direction=True), to_font))
    return pen.glyph()


def main():
    names = ['.notdef', 'space'] + list(GLYPHS.values())
    fb = FontBuilder(EM, isTTF=True)
    fb.setupGlyphOrder(names)
    fb.setupCharacterMap({0x20: 'space', **GLYPHS})
    empty = TTGlyphPen(None).glyph()
    glyphs = {n: glyph(n) for n in GLYPHS.values()}
    fb.setupGlyf({'.notdef': empty, 'space': empty, **glyphs})
    for g in glyphs.values():
        g.recalcBounds(fb.font['glyf'])
    # lsb must be the outline's own left edge, or renderers shift the glyph
    metrics = {n: (ADVANCE, g.xMin) for n, g in glyphs.items()}
    metrics.update({'.notdef': (ADVANCE, 0), 'space': (510, 0)})
    fb.setupHorizontalMetrics(metrics)
    fb.setupHorizontalHeader(ascent=1900, descent=-500)
    fb.setupNameTable({'familyName': 'CC Agents', 'styleName': 'Regular'})
    fb.setupOS2(sTypoAscender=1900, sTypoDescender=-500, usWinAscent=1900, usWinDescent=500)
    fb.setupPost()
    fb.save(HERE / 'cc-agents.ttf')


if __name__ == '__main__':
    main()
