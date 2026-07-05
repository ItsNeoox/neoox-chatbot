# Génère le logo professionnel de Neoox Chatbot :
# carré arrondi avec dégradé diagonal indigo -> violet -> fuchsia,
# reflet doux, N géométrique blanc avec ombre portée, point lumineux.
from PIL import Image, ImageDraw, ImageFilter, ImageChops

S = 1024  # rendu haute résolution, réduit ensuite


def lerp(c1, c2, t):
    return tuple(int(c1[i] + (c2[i] - c1[i]) * t) for i in range(3))


# ---- Dégradé diagonal ----
C1, C2, C3 = (99, 102, 241), (139, 92, 246), (217, 70, 239)
small = Image.new("RGB", (64, 64))
for y in range(64):
    for x in range(64):
        t = (x + y) / 126
        col = lerp(C1, C2, t / 0.55) if t < 0.55 else lerp(C2, C3, (t - 0.55) / 0.45)
        small.putpixel((x, y), col)
grad = small.resize((S, S), Image.LANCZOS).convert("RGBA")

# ---- Masque carré arrondi ----
mask = Image.new("L", (S, S), 0)
ImageDraw.Draw(mask).rounded_rectangle([0, 0, S - 1, S - 1], radius=int(S * 0.225), fill=255)

img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
img.paste(grad, (0, 0), mask)

# ---- Reflet doux en haut à gauche ----
sheen = Image.new("RGBA", (S, S), (0, 0, 0, 0))
ImageDraw.Draw(sheen).ellipse(
    [-S * 0.35, -S * 0.55, S * 0.95, S * 0.38], fill=(255, 255, 255, 55))
sheen = sheen.filter(ImageFilter.GaussianBlur(S * 0.06))
sheen.putalpha(ImageChops.multiply(sheen.getchannel("A"), mask))
img = Image.alpha_composite(img, sheen)

# ---- Liseré interne subtil ----
edge = Image.new("RGBA", (S, S), (0, 0, 0, 0))
ImageDraw.Draw(edge).rounded_rectangle(
    [S * 0.012, S * 0.012, S * 0.988, S * 0.988],
    radius=int(S * 0.21), outline=(255, 255, 255, 45), width=int(S * 0.008))
img = Image.alpha_composite(img, edge)


# ---- Lettre N géométrique ----
def n_shapes(draw, fill):
    x0, x1 = 0.275, 0.725     # bords gauche/droit du N
    w = 0.095                 # épaisseur des barres
    y0, y1 = 0.27, 0.73       # haut/bas
    p = lambda x, y: (x * S, y * S)
    draw.polygon([p(x0, y0), p(x0 + w, y0), p(x0 + w, y1), p(x0, y1)], fill=fill)
    draw.polygon([p(x1 - w, y0), p(x1, y0), p(x1, y1), p(x1 - w, y1)], fill=fill)
    draw.polygon([p(x0, y0), p(x0 + w, y0), p(x1, y1), p(x1 - w, y1)], fill=fill)


# ombre portée du N
shadow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
n_shapes(ImageDraw.Draw(shadow), (20, 10, 50, 110))
shadow = shadow.filter(ImageFilter.GaussianBlur(S * 0.018))
shadow = ImageChops.offset(shadow, 0, int(S * 0.016))
shadow.putalpha(ImageChops.multiply(shadow.getchannel("A"), mask))
img = Image.alpha_composite(img, shadow)

# N blanc
letter = Image.new("RGBA", (S, S), (0, 0, 0, 0))
n_shapes(ImageDraw.Draw(letter), (255, 255, 255, 255))
img = Image.alpha_composite(img, letter)

# ---- Point lumineux (étincelle IA) ----
spark = Image.new("RGBA", (S, S), (0, 0, 0, 0))
sd = ImageDraw.Draw(spark)
cx, cy, r = 0.775 * S, 0.235 * S, 0.038 * S
glow = spark.copy()
ImageDraw.Draw(glow).ellipse([cx - r * 2.2, cy - r * 2.2, cx + r * 2.2, cy + r * 2.2],
                             fill=(255, 255, 255, 70))
glow = glow.filter(ImageFilter.GaussianBlur(S * 0.02))
img = Image.alpha_composite(img, glow)
sd.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(255, 255, 255, 245))
img = Image.alpha_composite(img, spark)

# ---- Export ----
final = img.resize((512, 512), Image.LANCZOS)
out = r"C:\Users\nacli\Desktop\Fable\NeooxChatbot"
final.save(out + r"\neoox_logo.png")
final.save(out + r"\neoox.ico",
           sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
print("Logo et icone generes")
