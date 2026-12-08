import io, math
import cairosvg
from PIL import Image, ImageFilter, ImageChops

S = 1024
def svg(body, defs=""):
    src = f'<svg xmlns="http://www.w3.org/2000/svg" width="{S}" height="{S}" viewBox="0 0 {S} {S}"><defs>{defs}</defs>{body}</svg>'
    return Image.open(io.BytesIO(cairosvg.svg2png(bytestring=src.encode()))).convert("RGBA")
def A(shape): return svg(f'<g fill="#fff">{shape}</g>').split()[3]
def squircle(n=4.2, pad=0):
    a = (S - 2 * pad) / 2; pts = []
    for i in range(720):
        t = 2 * math.pi * i / 720; c, s = math.cos(t), math.sin(t)
        pts.append(f"{S/2 + a*(abs(c)**(2/n))*(1 if c>=0 else -1):.2f},{S/2 + a*(abs(s)**(2/n))*(1 if s>=0 else -1):.2f}")
    return "M" + " L".join(pts) + " Z"
def grad(top, bot, y0=0.0, y1=1.0):
    return svg('<rect width="1024" height="1024" fill="url(#g)"/>',
               f'<linearGradient id="g" x1="0" y1="{y0}" x2="0" y2="{y1}"><stop offset="0" stop-color="{top}"/><stop offset="1" stop-color="{bot}"/></linearGradient>')
def layer(img, alpha):
    img = img.copy(); img.putalpha(ImageChops.multiply(img.split()[3], alpha)); return img
def solid(rgb, alpha, opacity=1.0):
    im = Image.new("RGBA", (S, S), rgb + (0,)); im.putalpha(alpha.point(lambda v: int(v * opacity))); return im

SQ = squircle()
mask = A(f'<path d="{SQ}"/>')

# background: deep navy lit from above, warm-cool screen glow on the floor
art = grad("#17364f", "#05090f", 0, 1)
art = Image.alpha_composite(art, svg('<ellipse cx="512" cy="230" rx="440" ry="250" fill="#7dd3fc" fill-opacity=".30"/>').filter(ImageFilter.GaussianBlur(120)))
art = Image.alpha_composite(art, svg('<ellipse cx="512" cy="815" rx="360" ry="60" fill="#38bdf8" fill-opacity=".50"/>').filter(ImageFilter.GaussianBlur(55)))

parts = [  # back to front: (shape, top colour, bottom colour)
    ('<rect x="258" y="252" width="508" height="352" rx="96"/>', "#d9f3ff", "#5cc2f3"),   # backrest
    ('<rect x="300" y="548" width="424" height="210" rx="56"/>', "#bfe8ff", "#2f9fd8"),   # seat
    ('<rect x="170" y="452" width="190" height="310" rx="92"/>', "#e2f6ff", "#3aaee6"),   # left arm
    ('<rect x="664" y="452" width="190" height="310" rx="92"/>', "#e2f6ff", "#3aaee6"),   # right arm
]
legs = '<rect x="250" y="742" width="60" height="74" rx="22"/><rect x="714" y="742" width="60" height="74" rx="22"/>'

# overall drop shadow
whole = A("".join(p[0] for p in parts) + legs)
sh = solid((2, 6, 12), whole, .8).filter(ImageFilter.GaussianBlur(30)); sh = ImageChops.offset(sh, 0, 40)
art = Image.alpha_composite(art, sh)
art = Image.alpha_composite(art, layer(grad("#2a8cc0", "#14577d"), A(legs)))

for shape, top, bot in parts:
    a = A(shape)
    # contact shadow this part casts on what's behind it
    cs = solid((6, 30, 48), a, .45).filter(ImageFilter.GaussianBlur(14)); cs = ImageChops.offset(cs, 0, 10)
    art = Image.alpha_composite(art, cs)
    art = Image.alpha_composite(art, layer(grad(top, bot, .2, 1), a))
    # crisp rim light along the top edge
    rim = ImageChops.subtract(a, ImageChops.offset(a, 0, 9))
    art = Image.alpha_composite(art, solid((255, 255, 255), rim.filter(ImageFilter.GaussianBlur(2)), .75))
    # gentle shade along the bottom edge
    low = ImageChops.subtract(a, ImageChops.offset(a, 0, -22)).filter(ImageFilter.GaussianBlur(10))
    art = Image.alpha_composite(art, solid((8, 50, 80), ImageChops.multiply(low, a), .35))

# the screen set into the backrest, with a glowing play button
SCREEN = '<rect x="350" y="318" width="324" height="196" rx="40"/>'
PLAY = '<path d="M476 368 Q462 360 462 376 L462 456 Q462 472 476 464 L560 424 Q574 416 560 408 Z"/>'
sa = A(SCREEN)
art = Image.alpha_composite(art, layer(grad("#0f2638", "#050c14", .3, .55), sa))
inset = ImageChops.subtract(sa, ImageChops.offset(sa, 0, 10)).filter(ImageFilter.GaussianBlur(5))   # inner shadow at top
art = Image.alpha_composite(art, solid((0, 0, 0), ImageChops.multiply(inset, sa), .6))
glow = solid((125, 211, 252), A(PLAY), .9).filter(ImageFilter.GaussianBlur(18))
art = Image.alpha_composite(art, layer(glow, sa))
art = Image.alpha_composite(art, layer(grad("#ffffff", "#bfe9ff", .35, .46), A(PLAY)))
art = Image.alpha_composite(art, solid((255, 255, 255), ImageChops.subtract(sa, ImageChops.offset(sa, 0, -4)), .25))  # lit bottom lip

# glass rim + top sheen
art = Image.alpha_composite(art, svg(f'<path d="{squircle(4.2, 3)}" fill="none" stroke="#fff" stroke-opacity=".20" stroke-width="5"/>'))
art = Image.alpha_composite(art, svg(f'<path d="{SQ}" fill="url(#t)"/>',
      '<linearGradient id="t" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#fff" stop-opacity=".09"/><stop offset=".4" stop-color="#fff" stop-opacity="0"/></linearGradient>'))
art.putalpha(ImageChops.multiply(art.split()[3], mask))
art.save("couch-hub-1024.png")  # then export sizes: see README

prev = Image.new("RGB", (1500, 560), "#202020")
big = art.resize((512, 512), Image.LANCZOS); prev.paste(big, (20, 24), big)
x = 560
for s in (256, 128, 64, 48, 32, 16):
    im = art.resize((s, s), Image.LANCZOS); prev.paste(im, (x, 40), im); x += s + 24
light = Image.new("RGB", (900, 120), "#f3f3f3"); x = 20
for s in (64, 48, 32, 16):
    im = art.resize((s, s), Image.LANCZOS); light.paste(im, (x, 20), im); x += s + 30
prev.paste(light, (560, 400)); prev.save("preview2.png")
