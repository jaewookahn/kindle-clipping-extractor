"""Build the two trigger documents as MOBI (personal doc, PDOC) books with colour covers (Kindle Colorsoft).

  telnet-15min.mobi    — "텔넷 켜기 (15분)"
  calibre-connect.mobi — "Calibre 무선 연결"

Opening either book on the Kindle fires telnet_trigger_daemon.sh (it matches the file name stem).
Covers are drawn with Pillow (no third-party artwork); books are made with calibre's ebook-convert.

Usage: python make_trigger_books.py [out_dir]   (default: tools/kindle_daemons/trigger_books)
"""
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "trigger_books"
W, H = 1264, 1680  # Colorsoft 7" panel
FONT = "/System/Library/Fonts/AppleSDGothicNeo.ttc"
EBOOK_CONVERT = "/Applications/calibre.app/Contents/MacOS/ebook-convert"


def font(size, bold=True):
    # AppleSDGothicNeo.ttc: index 6 = Bold, 0 = Regular (macOS 15)
    return ImageFont.truetype(FONT, size, index=6 if bold else 0)


def centered(d, y, text, f, fill):
    w = d.textbbox((0, 0), text, font=f)[2]
    d.text(((W - w) / 2, y), text, font=f, fill=fill)


def cover_telnet(path):
    # light theme: dark covers read poorly on the Colorsoft panel (user feedback 2026-12-14)
    img = Image.new("RGB", (W, H), (226, 241, 231))
    d = ImageDraw.Draw(img)
    # terminal window
    x0, y0, x1, y1 = 182, 300, W - 182, 980
    d.rounded_rectangle((x0, y0, x1, y1), 36, fill=(252, 253, 251), outline=(34, 139, 84), width=12)
    d.rounded_rectangle((x0, y0, x1, y0 + 90), 36, fill=(196, 226, 206))
    d.rectangle((x0, y0 + 50, x1, y0 + 90), fill=(196, 226, 206))
    for i, c in enumerate([(214, 72, 64), (226, 168, 40), (52, 160, 90)]):
        d.ellipse((x0 + 40 + i * 70, y0 + 25, x0 + 80 + i * 70, y0 + 65), fill=c)
    mono = font(78)
    d.text((x0 + 60, y0 + 170), "$ telnet kindle", font=mono, fill=(24, 110, 60))
    d.text((x0 + 60, y0 + 290), "  port 2323", font=mono, fill=(90, 100, 110))
    d.text((x0 + 60, y0 + 410), "> 열림 15:00", font=mono, fill=(196, 110, 10))
    d.rectangle((x0 + 60, y0 + 560, x0 + 110, y0 + 620), fill=(34, 139, 84))
    centered(d, 1110, "텔넷 켜기", font(150), (22, 60, 38))
    centered(d, 1300, "15분 뒤 자동으로 닫힘", font(70, False), (80, 96, 88))
    d.rectangle((0, H - 60, W, H), fill=(34, 139, 84))
    img.save(path, quality=92)


def cover_calibre(path):
    img = Image.new("RGB", (W, H), (245, 240, 228))
    d = ImageDraw.Draw(img)
    # book shelf -> wifi waves -> e-reader
    cx = W // 2
    for i, (w, col) in enumerate([(120, (192, 64, 52)), (100, (48, 110, 170)), (130, (210, 160, 60)), (90, (70, 140, 90))]):
        x = 170 + sum([120, 100, 130, 90][:i]) + i * 18
        d.rounded_rectangle((x, 560 - (i % 2) * 60, x + w, 900), 12, fill=col)
    ox, oy = 720, 735  # wifi waves between the shelf and the reader, never overlapping it
    for r in (55, 105, 155):
        d.arc((ox - r, oy - r, ox + r, oy + r), 305, 55, fill=(40, 60, 90), width=20)
    d.ellipse((ox - 20, oy - 20, ox + 20, oy + 20), fill=(40, 60, 90))
    # e-reader
    rx0, ry0 = W - 360, 470
    d.rounded_rectangle((rx0, ry0, rx0 + 230, ry0 + 330), 26, fill=(30, 34, 40))
    d.rectangle((rx0 + 24, ry0 + 28, rx0 + 206, ry0 + 280), fill=(236, 232, 220))
    for k in range(5):
        d.rectangle((rx0 + 44, ry0 + 60 + k * 40, rx0 + 186 - (k % 2) * 40, ry0 + 72 + k * 40), fill=(150, 150, 150))
    centered(d, 1080, "Calibre", font(170), (40, 60, 90))
    centered(d, 1280, "무선 연결", font(150), (192, 64, 52))
    centered(d, 1470, "맥의 Calibre에 연결합니다", font(64, False), (110, 110, 110))
    img.save(path, quality=92)


BOOKS = [
    ("telnet-15min", "텔넷 켜기 (15분)", cover_telnet, "telnet-15min.txt"),
    ("calibre-connect", "Calibre 무선 연결", cover_calibre, "calibre-connect.txt"),
]


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for stem, title, draw, txt in BOOKS:
        cover = OUT / f"{stem}-cover.jpg"
        draw(cover)
        book = OUT / f"{stem}.mobi"
        subprocess.run([EBOOK_CONVERT, str(HERE / txt), str(book), "--cover", str(cover),
                        "--title", title, "--authors", "Kindle 도우미", "--language", "ko",
                        "--personal-doc", "[PDOC]"],
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        print("built", book, book.stat().st_size, "bytes")


if __name__ == "__main__":
    main()
