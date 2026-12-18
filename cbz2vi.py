#!/usr/bin/env python3
"""Translate a comic .cbz to Vietnamese.

usage: python cbz2vi.py book.cbz [out.cbz]
Needs Pillow, tesseract and the `claude` CLI (signed in). Env: WORKERS (default 4), MODEL (default sonnet), FONT,
TITLE (default: ComicInfo.xml, else file name), NOTES (extra hints for the translator).
First step writes <book>.vi/_guide.md: who the characters are and how they address each other. Edit it, then
delete the page .json files to re-translate with it.
Work files go to <book>.vi/ (pages + one .json per page). Re-run to resume: pages with a .json are skipped.
"""
import json, os, re, subprocess, sys, zipfile
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont, ImageStat

FONT = os.environ.get("FONT", "/System/Library/Fonts/Supplemental/Arial Bold.ttf")  # needs Vietnamese glyphs (Comic Sans has none)
MODEL = os.environ.get("MODEL", "sonnet")
WORKERS = int(os.environ.get("WORKERS", "4"))
IMAGES = (".jpg", ".jpeg", ".png", ".webp")

PROMPT = """Read the comic page image at {path} (size {w}x{h} px).
OCR found these words on it (format: id text @x,y = top-left in that image; OCR can misread letters or catch junk from the art):
{words}

Group the words into speech bubbles, caption boxes and narration boxes. Skip sound effects, page numbers, credits and junk.
For each one give:
- "ids": the ids of ALL OCR words that belong to it (this is how we know where to erase, so don't miss any)
- "src": the original text (fix OCR mistakes by looking at the image)
- "vi": a natural Vietnamese translation in comic dialogue style (keep names, pick fitting pronouns, keep it short)
If OCR missed a whole bubble, give "box": [x0, y0, x1, y1] (pixels in the image above) instead of "ids".
Reply with ONLY a JSON array, no other words:
[{{"ids": [3, 4, 5], "src": "...", "vi": "..."}}]
Reply [] if the page has no text.

This page is from: {title}
Pronoun guide for this comic (follow it so each character always speaks the same way):
{guide}
Vietnamese pronouns (xưng hô) must fit the speaker and listener: age, rank, relationship, tone.
Do NOT default to cậu/tớ; use it only for young friends of the same age."""

GUIDE_PROMPT = """You are preparing a Vietnamese translation of the comic: {title}
{notes}
Write a short pronoun guide (xưng hô) for the main characters you know from this comic/event:
for each character, one line: name - who they are - how they refer to themselves and to others
(e.g. "Doctor Doom - ruler of Latveria, arrogant - self: ta; to heroes: ngươi/các ngươi").
Cover heroes, villains, team members, narrators/captions (formal: hắn, anh ta, ông ta...).
Under 40 lines. Plain text only, no intro, no closing remarks."""

CTX = {"title": "", "guide": ""}


def claude(prompt: str, *args) -> str:
    cmd = ["claude", "-p", "--model", MODEL, "--no-session-persistence", *args]
    r = subprocess.run(cmd, input=prompt, capture_output=True, text=True, timeout=900)
    if r.returncode:
        raise RuntimeError(f"claude failed: {(r.stderr or r.stdout)[:300]}")
    return r.stdout


def comic_title(work: Path, src: Path) -> str:
    if os.environ.get("TITLE"):
        return os.environ["TITLE"]
    try:
        info = ET.parse(next(work.rglob("ComicInfo.xml"))).getroot()
        parts = [info.findtext(k) for k in ("Publisher", "Series", "Number", "Title", "Year")]
        if info.findtext("Series"):
            return " / ".join(p for p in parts if p)
    except (StopIteration, ET.ParseError):
        pass
    return src.stem  # ponytail: file name is usually "Secret Wars 001" etc.


def ocr_words(img: Path) -> list:
    """Tesseract word boxes [x0, y0, x1, y1, text] at full resolution."""
    tsv = subprocess.run(["tesseract", str(img), "-", "--psm", "11", "tsv"], capture_output=True, text=True, check=True).stdout
    words = []
    for row in tsv.splitlines()[1:]:
        c = row.split("\t")
        if len(c) == 12 and float(c[10]) >= 0 and re.search(r"[A-Za-z]", c[11]):
            x, y, w, h = map(int, c[6:10])
            words.append([x, y, x + w, y + h, c[11]])
    return words


def ask_claude(img: Path, w: int, h: int, words: list, k: float) -> list:
    listing = "\n".join(f"{i} {t} @{round(x0 / k)},{round(y0 / k)}" for i, (x0, y0, _, _, t) in enumerate(words))
    out = claude(PROMPT.format(path=img, w=w, h=h, words=listing or "(none)", **CTX),
                 "--tools", "Read", "--allowedTools", "Read", "--add-dir", str(img.parent))
    m = re.search(r"\[.*\]", out, re.S)
    if not m:
        raise RuntimeError(f"{img.name}: no JSON from claude: {out[:300]}")
    return json.loads(m.group(0))


def fit(draw, text, w, h):
    """Biggest font size whose word-wrapped text fits in w x h. Returns (font, lines, line_height, size)."""
    for size in range(min(48, max(h, 8)), 7, -1):
        font = ImageFont.truetype(FONT, size)
        lines, cur = [], ""
        for word in text.split():
            nxt = f"{cur} {word}".strip()
            if draw.textlength(nxt, font=font) <= w or not cur:
                cur = nxt
            else:
                lines.append(cur)
                cur = word
        lines.append(cur)
        t, b = font.getbbox("ẾẬỗgÁ", anchor="ma")[1::2]
        lh = b - min(t, 0) + size // 8  # real height incl. stacked Vietnamese accents
        if lh * len(lines) <= h and all(draw.textlength(l, font=font) <= w for l in lines):
            return font, lines, lh, size
    return font, lines, lh, size  # ponytail: smallest size even if it overflows; tiny boxes are rare


def render(img: Image.Image, items: list) -> Image.Image:
    img = img.convert("RGB")
    draw = ImageDraw.Draw(img)
    boxes = []
    for it in items:
        x0, y0, x1, y1 = (int(v) for v in it["box"])
        x0, y0 = max(0, min(x0, x1)), max(0, min(y0, y1))
        x1, y1 = min(img.width, max(x0, x1)), min(img.height, max(y0, y1))
        if x1 - x0 >= 4 and y1 - y0 >= 4 and it.get("vi", "").strip():
            # ponytail: bubble color = median of the box; misses odd shapes, upgrade to a mask/inpaint if needed
            bg = tuple(int(c) for c in ImageStat.Stat(img.crop((x0, y0, x1, y1))).median)
            boxes.append(((x0, y0, x1, y1), bg, it["vi"]))
    for (x0, y0, x1, y1), bg, _ in boxes:  # erase all first, so a neighbor's box never covers drawn text
        draw.rounded_rectangle((x0, y0, x1, y1), radius=min(x1 - x0, y1 - y0) // 4, fill=bg)
    for (x0, y0, x1, y1), bg, vi in boxes:
        fg = (0, 0, 0) if sum(bg) > 380 else (255, 255, 255)
        pad = 2
        font, lines, lh, size = fit(draw, vi, x1 - x0 - 2 * pad, y1 - y0 - 2 * pad)
        y = y0 + (y1 - y0 - lh * len(lines)) // 2
        for line in lines:
            draw.text(((x0 + x1) / 2, y + size // 16), line, font=font, fill=fg, anchor="ma")
            y += lh
    return img


def do_page(img_path: Path):
    cache = img_path.with_suffix(img_path.suffix + ".json")
    if not cache.exists():
        words = ocr_words(img_path)
        # Claude shrinks big images itself, so send a copy <= 1500px; positions are given in its scale.
        small = img_path.with_name(img_path.name + ".claude.jpg")
        with Image.open(img_path) as im:
            k = max(im.size) / 1500 if max(im.size) > 1500 else 1
            im.convert("RGB").resize((round(im.width / k), round(im.height / k))).save(small, quality=90)
            items = ask_claude(small, round(im.width / k), round(im.height / k), words, k)
        small.unlink()
        claimed = {i for it in items for i in it.get("ids", []) if isinstance(i, int)}
        for it in items:
            ws = [words[i] for i in it.get("ids", []) if isinstance(i, int) and 0 <= i < len(words)]
            if ws:
                # Words Claude forgot (e.g. a last line) but sitting within one line of this bubble's text: erase them too
                lh = sum(w[3] - w[1] for w in ws) // len(ws)
                bx = [min(w[0] for w in ws), min(w[1] for w in ws), max(w[2] for w in ws), max(w[3] for w in ws)]
                for i, w in enumerate(words):
                    cx, cy = (w[0] + w[2]) / 2, (w[1] + w[3]) / 2
                    if i not in claimed and bx[0] - lh < cx < bx[2] + lh and bx[1] - 1.5 * lh < cy < bx[3] + 1.5 * lh:
                        ws.append(w)
                        claimed.add(i)
                pad = max(6, lh // 2)  # erase box = all words of the bubble + half a line
                it["box"] = [min(w[0] for w in ws) - pad, min(w[1] for w in ws) - pad,
                             max(w[2] for w in ws) + pad, max(w[3] for w in ws) + pad]
            elif "box" in it:
                it["box"] = [round(v * k) for v in it["box"]]
        items = [it for it in items if "box" in it]
        cache.write_text(json.dumps(items, ensure_ascii=False, indent=1))
        print(f"  {img_path.name}: {len(items)} bubbles", flush=True)
    return json.loads(cache.read_text())


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    src = Path(sys.argv[1])
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else src.with_name(src.stem + ".vi.cbz")
    work = src.with_name(src.stem + ".vi")
    with zipfile.ZipFile(src) as zf:
        names = sorted(zf.namelist())
        zf.extractall(work)  # zipfile strips ../ and absolute paths
    pages = [work / n for n in names if n.lower().endswith(IMAGES)]
    CTX["title"] = comic_title(work, src)
    guide = work / "_guide.md"
    if not guide.exists():
        notes = f"Notes from the reader: {os.environ['NOTES']}" if os.environ.get("NOTES") else ""
        guide.write_text(claude(GUIDE_PROMPT.format(title=CTX["title"], notes=notes), "--tools", "").strip())
    CTX["guide"] = guide.read_text()
    if os.environ.get("NOTES"):
        CTX["guide"] += f"\nReader notes: {os.environ['NOTES']}"
    print(f"Title: {CTX['title']}\nPronoun guide ({guide}):\n{CTX['guide']}\n")
    print(f"{len(pages)} pages, translating with {WORKERS} workers...")
    with ThreadPoolExecutor(WORKERS) as ex:
        results = dict(zip(pages, ex.map(do_page, pages)))

    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as zo:
        for n in names:
            p = work / n
            if p not in results:
                if p.is_file():
                    zo.write(p, n)  # keep ComicInfo.xml etc.
                continue
            with Image.open(p) as im:
                page = render(im, results[p])
            fmt = {".jpg": "JPEG", ".jpeg": "JPEG", ".png": "PNG", ".webp": "WEBP"}[p.suffix.lower()]
            with zo.open(n, "w") as f:
                page.save(f, fmt, **({"quality": 92} if fmt != "PNG" else {}))
    print(f"Done: {out}\nTranslations: {work}/*.json (fix a line, then re-run to re-render)")


if __name__ == "__main__":
    main()
