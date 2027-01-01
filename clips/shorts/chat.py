"""The all-chat of a short, drawn over it the way the game draws its own chat (panorama/styles/chat.css).

`feed(...)` says which message is on screen when, `Painter(...).frame(t)` is the picture of a moment.
The game's own panel isn't filmed: it shows the players' Steam names and every line that was typed.
Here it is hero names, and only the lines the plan names.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

WIDTH, HEIGHT = 1080, 620  # the strip of the video that the chat has
K = 2.9  # the game's sizes are for a desktop screen
LEFT, RIGHT = 50, 130  # on the right, the apps have their buttons
LINES = 3  # at once
APPEAR_S, FADE_S = 0.2, 0.3

OFF_WHITE, ENEMY, SELF, CHANNEL = (255, 239, 215), (255, 213, 213), (153, 255, 214), (190, 190, 190)


@dataclass(frozen=True)
class Message:
    start: float  # seconds of the video
    end: float
    hero: str
    side: str  # "YOU", "ally" or "enemy"
    text: str


def reading_s(text: str) -> float:
    """How long a message needs at the very least to be read; a drawn-out "NOOOOO" is one short word."""
    return max(1.0, 0.5 + len(re.sub(r"(.)\1{2,}", r"\1\1", text)) * 0.04)


def feed(said: list[tuple[float, str, str, str]], total: float) -> list[Message]:
    """Messages from (second, hero, side, text). One stays over a cut, so that an answer stands below its
    question; an older one never outlives a newer one, or the newer one would slide down."""
    out, last = [], 0.0
    for t, hero, side, text in sorted(said):
        last = max(last, t + reading_s(text) + 1.2)
        out.append(Message(t, min(last, total), hero, side, text))
    return out


class Painter:
    def __init__(self, messages: list[Message], portraits: dict[str, Path], fonts: list[Path]):
        self.messages, self.fonts = messages, fonts
        self.drawn = [self._message(m, portraits.get(m.hero)) for m in messages]
        self._last: tuple = ()
        self._bytes = b""

    def frame(self, t: float) -> bytes:
        """The strip as raw RGBA at this second of the video."""
        rows = []
        for m, pic in zip(self.messages, self.drawn, strict=True):
            if m.start <= t < m.end:
                come = min(1.0, (t - m.start) / APPEAR_S)
                rows.append((pic, 1 - (1 - come) ** 3, min(1.0, (m.end - t) / FADE_S)))
        key = tuple((id(p), come, go) for p, come, go in rows)
        if key != self._last or not self._bytes:
            self._last, self._bytes = key, self._strip(rows[-LINES - 1 :])
        return self._bytes

    def _strip(self, rows) -> bytes:
        strip = Image.new("RGBA", (WIDTH, HEIGHT))
        newer, bottom = 0.0, HEIGHT
        for pic, come, go in reversed(rows):
            # A new one pushes the others up; the one too many goes while it does.
            seen = come * go * max(0.0, min(1.0, LINES - newer))
            bottom -= round(pic.height * come)
            if seen > 0:
                layer = Image.new("RGBA", strip.size)
                layer.paste(pic, (0, bottom))
                layer.putalpha(layer.getchannel("A").point(lambda a, s=seen: round(a * s)))
                strip.alpha_composite(layer)
            newer += come
        return strip.tobytes()

    def _font(self, text: str, size: float) -> ImageFont.FreeTypeFont:
        """The first font that has all the letters; the site's has no Polish or Cyrillic ones."""
        for path in self.fonts:
            font = ImageFont.truetype(str(path), round(size))
            nothing = bytes(font.getmask("\uffff"))
            if all(c.isspace() or bytes(font.getmask(c)) != nothing for c in set(text)):
                return font
        return ImageFont.truetype(str(self.fonts[0]), round(size))

    def _message(self, m: Message, portrait: Path | None) -> Image.Image:
        """One message in the full width, drawn twice as big for smooth edges."""
        k = K * 2
        mine = m.side == "YOU"
        text_font, name_font = self._font(m.text, 16 * k), self._font(m.hero, 14 * k)
        face, pad, gap = round(42 * k), round(9 * k), round(5 * k)
        room = (WIDTH - LEFT - RIGHT) * 2 - face - gap - 2 * pad
        lines = wrap(m.text, lambda s: text_font.getlength(s) <= room)
        line_h = round(19 * k)
        wide = round(max(text_font.getlength(s) for s in lines)) + 2 * pad
        high = line_h * len(lines) + round(5 * k)
        head = round(18 * k)
        pic = Image.new("RGBA", (WIDTH * 2, max(face, head + high) + round(8 * k)))
        draw = ImageDraw.Draw(pic)
        foot = pic.height
        edge = (WIDTH - RIGHT) * 2 if mine else LEFT * 2
        if portrait:
            img = Image.open(portrait).convert("RGBA").resize((face, face), Image.LANCZOS)
            pic.alpha_composite(img, (edge - face if mine else edge, foot - face))
        edge += -(face + gap) if mine else face + gap
        x = edge - wide if mine else edge
        top = foot - high
        draw.rounded_rectangle(
            (x, top, x + wide, foot - 1), round(8 * k), fill=ENEMY if m.side == "enemy" else OFF_WHITE
        )
        for n, s in enumerate(lines):
            draw.text((x + pad, top + round(2.5 * k) + line_h * (n + 0.5)), s, (0, 0, 0), text_font, anchor="lm")
        name = m.hero
        tag_font = ImageFont.truetype(str(self.fonts[0]), round(13 * k))
        tag_w = tag_font.getlength("[All]") + round(4 * k)
        at = edge - gap - tag_w - name_font.getlength(name) if mine else edge + gap
        line = {"stroke_width": round(0.8 * k), "stroke_fill": (0, 0, 0, 190), "anchor": "ls"}
        draw.text((at, top - round(5 * k)), "[All]", CHANNEL, tag_font, **line)
        draw.text((at + tag_w, top - round(5 * k)), name, SELF if mine else OFF_WHITE, name_font, **line)
        return pic.resize((WIDTH, pic.height // 2), Image.LANCZOS)


def wrap(text: str, fits) -> list[str]:
    """Lines that fit; a word longer than a line ("NOOOOO…") is broken."""
    lines = [""]
    for word in text.split():
        longer = f"{lines[-1]} {word}".strip()
        if fits(longer):
            lines[-1] = longer
            continue
        if lines[-1]:
            lines.append("")
        while not fits(word):
            n = next((n for n in range(len(word) - 1, 1, -1) if fits(word[:n])), 1)
            lines[-1], word = word[:n], word[n:]
            lines.append("")
        lines[-1] = word
    return lines
