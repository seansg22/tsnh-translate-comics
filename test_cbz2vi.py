"""Offline check (no claude): render fits Vietnamese text inside the box and erases the old text."""
from PIL import Image, ImageDraw
from cbz2vi import render

img = Image.new("RGB", (400, 300), "gray")
d = ImageDraw.Draw(img)
d.ellipse((40, 40, 360, 200), fill="white", outline="black", width=3)
d.text((120, 110), "HELLO THERE FRIEND", fill="black")
box = [90, 80, 310, 160]
out = render(img, [{"box": box, "src": "HELLO THERE FRIEND", "vi": "Chào bạn, lâu rồi không gặp! Dạo này thế nào?"}])
inside = out.crop(box)
assert min(inside.get_flattened_data()) == (0, 0, 0), "text drawn"
assert out.getpixel((10, 10)) == (128, 128, 128), "outside untouched"
for strip in ((90, 70, 310, 80), (90, 160, 310, 170)):
    assert out.crop(strip).getcolors() == [(2200, (255, 255, 255))], "no text above/below the box"
out.save("/tmp/cbz2vi_test.png")
print("ok")
