"""Erzeugt include/fonts.h aus der Schrift Inter (OFL). Nur nötig, um Schriftgrößen zu ändern:
  pip install pillow   und   python tools/schrift.py <Ordner mit Inter-*.otf> [nur diese Schrift, z. B. font_sek]"""
import re, struct, sys
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont, features

D = Path(sys.argv[1])
TEXT = [c for c in range(33, 127)] + [c for c in range(0xA1, 0x100) if c != 0xAD] + \
       [0x2013, 0x2014, 0x2026, 0x201E, 0x201C, 0x201D, 0x2019, 0x2022, 0x20AC, 0x2212, 0x1E9E]
FONTS = [("font_zeit", "Inter-SemiBold.otf", 62, [ord(c) for c in "0123456789:"]),
         ("font_zeit2", "Inter-SemiBold.otf", 52, [ord(c) for c in "0123456789:"]),   # ab 10 Stunden
         ("font_sek", "Inter-Regular.otf", 24, [ord(c) for c in "0123456789"]),
         ("font_gross", "Inter-SemiBold.otf", 27, TEXT),
         ("font_text", "Inter-Medium.otf", 20, TEXT),
         ("font_klein", "Inter-Medium.otf", 16, TEXT)]


def vlw(path, size, chars):
    f = ImageFont.truetype(str(path), size)
    asc, desc = -f.getbbox("d", anchor="ls")[1], f.getbbox("p", anchor="ls")[3]
    if len(chars) < 20:
        asc, desc = -f.getbbox("0", anchor="ls")[1], 1
    digits = len(chars) < 20
    feat = ["tnum"] if digits and features.check("raqm") else None
    # ohne raqm keine Tabellenziffern: gleiche Breite selbst herstellen, damit nichts wackelt
    fixed = max(round(f.getlength(d)) for d in "0123456789") if digits and not feat else 0
    head, body = b"", b""
    for c in sorted(chars):
        l, t, r, b = f.getbbox(chr(c), anchor="ls", features=feat)
        w, h = max(1, r - l), max(1, b - t)
        own = round(f.getlength(chr(c), features=feat))
        adv = fixed if fixed and chr(c).isdigit() else own
        shift = (adv - own) // 2
        im = Image.new("L", (w, h))
        ImageDraw.Draw(im).text((-l, -t), chr(c), font=f, fill=255, anchor="ls", features=feat)
        head += struct.pack(">iiiiiii", c, h, w, adv, -t, l + shift, 0)
        body += im.tobytes()
    return struct.pack(">iiiiii", len(chars), 11, size, 0, asc, desc) + head + body


def array(name, d):
    return "\n".join([f"static const uint8_t {name}[{len(d)}] = {{"] +
                     [",".join(map(str, d[i:i + 32])) + "," for i in range(0, len(d), 32)] + ["};"])


TARGET = Path(__file__).parent.parent / "include" / "fonts.h"
if len(sys.argv) > 2:                    # nur eine Schrift ersetzen oder ergänzen, den Rest nicht anfassen
    name, file, size, chars = next(f for f in FONTS if f[0] == sys.argv[2])
    new, old = array(name, vlw(D / file, size, chars)), TARGET.read_text(encoding="utf-8")
    pat = rf"static const uint8_t {name}\[\d+\] = \{{.*?\n\}};"
    old = re.sub(pat, new, old, flags=re.S) if re.search(pat, old, re.S) else old.rstrip("\n") + "\n" + new + "\n"
    TARGET.write_text(old, encoding="utf-8")
    sys.exit()

out = ["// Erzeugt von tools/schrift.py. Schrift: Inter, (c) The Inter Project Authors,",
       "// SIL Open Font License 1.1 (https://openfontlicense.org)", "#pragma once", "#include <stdint.h>"]
for name, file, size, chars in FONTS:
    d = vlw(D / file, size, chars)
    out.append(array(name, d))
    print(name, len(d))
TARGET.write_text("\n".join(out) + "\n", encoding="utf-8")
