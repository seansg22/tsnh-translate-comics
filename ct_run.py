"""Headless driver for comic-translate: detect -> OCR -> translate -> inpaint -> render -> save."""
import os, sys, glob, time, json, logging
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
CT = os.environ.get("CT", "/tmp/sw8/ct")  # comic-translate clone
sys.path.insert(0, CT); os.chdir(CT)
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")

from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QFontDatabase, QImage, QPainter, QTextDocument, QTextOption, QTextCursor, QTextBlockFormat, QColor, QFont, QTextCharFormat, QPen
from PySide6.QtCore import Qt, QRectF
app = QApplication(sys.argv)

import numpy as np, imkit as imk
from modules.detection.processor import TextBlockDetector
from modules.ocr.processor import OCRProcessor
from modules.translation.processor import Translator
from modules.utils.textblock import sort_blk_list
from modules.utils.image_utils import PreparedBlockMasks, generate_mask, get_smart_text_color
from modules.utils.translator_utils import format_translations, is_renderable_translation
from modules.rendering.render import get_best_render_area, pyside_word_wrap
from modules.inpainting.schema import Config
from pipeline.inpainting import InpaintingHandler

FONT_PATH = os.environ.get("CT_FONT", "/System/Library/Fonts/Supplemental/Arial Bold.ttf")
fid = QFontDatabase.addApplicationFont(FONT_PATH)
FAMILY = QFontDatabase.applicationFontFamilies(fid)[0]
print("font family:", FAMILY)

class UI:
    def tr(self, s): return s
class Settings:
    ui = UI()
    def get_tool_selection(self, t):
        return {"detector": "RT-DETR-v2", "ocr": "Default", "translator": "Custom", "inpainter": "LaMa"}[t]
    def is_gpu_enabled(self): return os.environ.get("CT_GPU", "1") == "1"
    def get_llm_settings(self): return {"extra_context": "", "image_input_enabled": False}
    def get_credentials(self, key):
        if key == "Custom":
            return {"api_key": "x", "api_url": "http://127.0.0.1:8765/v1", "model": "sonnet"}
        return {}
class Main:
    settings_page = Settings()
    lang_mapping = {}
    blk_list = []
main = Main()

MAXF, MINF, LINE_SP, OUTLINE_W = 40, 9, 1.0, 0.0

def render(img_rgb, blk_list):
    h, w = img_rgb.shape[:2]
    qimg = QImage(img_rgb.data, w, h, 3 * w, QImage.Format_RGB888).copy()
    p = QPainter(qimg); p.setRenderHint(QPainter.Antialiasing); p.setRenderHint(QPainter.TextAntialiasing)
    for blk in blk_list:
        if not is_renderable_translation(blk.translation):
            continue
        x1, y1, bw, bh = blk.xywh
        text, fs, rw, rh = pyside_word_wrap(blk.translation, FAMILY, bw, bh, LINE_SP, OUTLINE_W, True, False, False,
                                            Qt.AlignmentFlag.AlignCenter, Qt.LayoutDirection.LeftToRight, MAXF, MINF,
                                            False, False, return_metrics=True)
        color = get_smart_text_color(blk.font_color, QColor("#000000"))
        doc = QTextDocument(); f = QFont(FAMILY, fs); f.setBold(True); doc.setDefaultFont(f)
        doc.setPlainText(text)
        cur = QTextCursor(doc); cur.select(QTextCursor.SelectionType.Document)
        bf = QTextBlockFormat(); bf.setLineHeight(LINE_SP * 100, QTextBlockFormat.LineHeightTypes.ProportionalHeight.value)
        bf.setAlignment(Qt.AlignmentFlag.AlignCenter); cur.mergeBlockFormat(bf)
        cf = QTextCharFormat(); cf.setForeground(color)
        cur.mergeCharFormat(cf)  # no outline: Qt outline path drops stacked VN diacritics
        doc.setTextWidth(rw)
        p.save(); p.translate(x1 + (bw - rw) / 2, y1 + (bh - rh) / 2)
        doc.drawContents(p); p.restore()
    p.end()
    ptr = qimg.constBits()
    return np.array(ptr, dtype=np.uint8).reshape(h, qimg.bytesPerLine())[:, : w * 3].reshape(h, w, 3).copy()

def main_run(in_dir, out_dir):
    os.makedirs(out_dir, exist_ok=True)
    det = TextBlockDetector(main.settings_page)
    ocr = OCRProcessor()
    inp = InpaintingHandler(main)
    cfg = Config(hd_strategy=os.environ.get("CT_HD", "Original"))
    tr = Translator(main, "English", "Vietnamese")
    t_all = time.time()
    paths = sorted(glob.glob(os.path.join(in_dir, "*.jpg")))
    failed = []
    for n, path in enumerate(paths, 1):
        t0 = time.time(); name = os.path.basename(path)
        if os.path.exists(os.path.join(out_dir, name)):  # resume: page already done
            continue
        try:
            run_page(det, ocr, inp, cfg, tr, path, name, out_dir)
            print(f"DONE {n}/{len(paths)} {name}: {time.time()-t0:.1f}s", flush=True)
        except Exception as e:  # one bad page must not kill an 800-page run; re-run to retry it
            failed.append(name)
            print(f"FAIL {n}/{len(paths)} {name}: {e!r}", flush=True)
    print(f"TOTAL {time.time()-t_all:.1f}s, failed: {failed}")


def run_page(det, ocr, inp, cfg, tr, path, name, out_dir):
    image = imk.read_image(path)
    blks = det.detect(image)
    ocr.initialize(main, "English"); ocr.process(image, blks)
    blks = sort_blk_list(blks, False)
    tr.translate(blks, image, "")
    if any(b.text and b.text.strip() for b in blks) and not any(b.translation and b.translation.strip() for b in blks):
        raise RuntimeError("no translations came back (is the claude bridge on :8765 up?)")
    todo = [b for b in blks if b.text and b.text.strip() and b.translation and b.translation.strip() and is_renderable_translation(b.translation)]
    pm = PreparedBlockMasks(image)
    mask = generate_mask(image, todo, prepared_masks=pm)
    cleaned = imk.convert_scale_abs(inp.inpaint_image(image, mask, cfg, blk_list=todo, prepared_masks=pm))
    format_translations(blks, "vi", upper_case=True)
    get_best_render_area(blks, image, cleaned)
    out = render(cleaned, blks)
    from PIL import Image; Image.fromarray(out).save(os.path.join(out_dir, name), quality=95)  # imkit default is q75
    with open(os.path.join(out_dir, name + ".json"), "w") as fh:
        json.dump([{"text": b.text, "vi": b.translation, "xyxy": [int(v) for v in b.xyxy], "cls": b.text_class} for b in blks], fh, ensure_ascii=False, indent=1)

if __name__ == "__main__":
    main_run(sys.argv[1], sys.argv[2])
