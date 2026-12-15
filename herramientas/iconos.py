"""Genera los iconos de la app (C gruesa + punto de acento sobre fondo casi negro).

Uso local, no lo ejecuta ningún workflow:  python herramientas/iconos.py
Necesita Pillow (pip install Pillow). Dibuja a 4x y reduce para suavizar bordes.
"""
from pathlib import Path

from PIL import Image, ImageDraw

FONDO = (11, 13, 16)
LETRA = (236, 238, 241)
ACENTO = (240, 180, 41)
SALIDA = Path(__file__).resolve().parent.parent / "iconos"


def dibujar(lado: int, escala_contenido: float = 1.0) -> Image.Image:
    k = 4
    L = lado * k
    img = Image.new("RGB", (L, L), FONDO)
    d = ImageDraw.Draw(img)
    c = L / 2
    r = L * 0.25 * escala_contenido          # radio medio del arco
    grosor = L * 0.125 * escala_contenido
    caja = [c - r - grosor / 2, c - r - grosor / 2, c + r + grosor / 2, c + r + grosor / 2]
    d.arc(caja, start=45, end=315, fill=LETRA, width=int(grosor))
    # Extremos redondeados
    import math
    for ang in (45, 315):
        x = c + r * math.cos(math.radians(ang))
        y = c + r * math.sin(math.radians(ang))
        d.ellipse([x - grosor / 2, y - grosor / 2, x + grosor / 2, y + grosor / 2], fill=LETRA)
    # Punto de acento en la abertura
    pr = L * 0.045 * escala_contenido
    px = c + r * 1.0
    d.ellipse([px - pr, c - pr, px + pr, c + pr], fill=ACENTO)
    return img.resize((lado, lado), Image.LANCZOS)


def main() -> None:
    SALIDA.mkdir(exist_ok=True)
    dibujar(180).save(SALIDA / "apple-touch-icon.png")
    dibujar(192).save(SALIDA / "icono-192.png")
    dibujar(512).save(SALIDA / "icono-512.png")
    dibujar(512, 0.8).save(SALIDA / "icono-maskable-512.png")
    dibujar(32).save(SALIDA / "favicon-32.png")
    print("Iconos en", SALIDA)


if __name__ == "__main__":
    main()
