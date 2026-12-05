#!/usr/bin/env python3
"""Control de un corte antes de mostrarlo o publicarlo.

Uso: python3 -I control.py reels/NN_tema/out/video.mp4 [carpeta_de_salida]

1. Detecta por programa los cambios de escena y los cuadros oscuros, y los compara con los cortes
   previstos (tmp/timeline.json, que deja build.py junto al cfg).
2. Arma hojas con cuatro cuadros por segundo de todo el video.
3. Arma una hoja con el cuadro anterior y el posterior de cada corte.
Las hojas hay que mirarlas: el programa no ve un tramo ajeno ni una marca a la vista.
"""
import json
import os
import subprocess
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont

src = sys.argv[1]
out = sys.argv[2] if len(sys.argv) > 2 else os.path.join(os.path.dirname(os.path.abspath(src)), "..", "tmp", "control")
os.makedirs(out, exist_ok=True)


def probe(entry):
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", entry,
                        "-of", "csv=p=0", src], capture_output=True, text=True)
    return r.stdout.strip().split("\n")[0]


num, den = probe("stream=r_frame_rate").split("/")
fps = float(num) / float(den)
W, H = 135, 240
raw = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", src, "-vf", f"scale={W}:{H}",
                      "-pix_fmt", "rgb24", "-f", "rawvideo", "-"], capture_output=True).stdout
fr = np.frombuffer(raw, np.uint8).reshape(-1, H, W, 3).astype(np.float32)
n = len(fr)
print(f"{os.path.basename(src)}: {n} cuadros a {fps:g} por segundo = {n / fps:.2f} s")

# 1a. cuadros oscuros
luma = fr.mean(axis=(1, 2, 3))
dark = [i for i in range(n) if luma[i] < 22]
runs = []
for i in dark:
    if runs and i == runs[-1][1] + 1:
        runs[-1][1] = i
    else:
        runs.append([i, i])
print("cuadros oscuros:", ", ".join(f"{a}-{b} ({a / fps:.2f}-{(b + 1) / fps:.2f} s)" for a, b in runs) or "ninguno")

# 1b. cambios de escena: diferencia entre cuadros, sin contar la franja de los subtítulos ni el logo
body = fr[:, 20:150, 8:90]
diff = np.abs(body[1:] - body[:-1]).mean(axis=(1, 2, 3))
med = np.median(diff)
cuts = [i + 1 for i in range(len(diff)) if diff[i] > max(18.0, 6 * med)
        and diff[i] > 2.2 * max(diff[max(0, i - 3):i].max(initial=0), diff[i + 1:i + 4].max(initial=0))]
tl = os.path.join(os.path.dirname(os.path.abspath(src)), "..", "tmp", "timeline.json")
exp = []
if os.path.exists(tl):
    t = json.load(open(tl))
    exp = sorted({round(a * fps) for a, _ in t["spans"] if a > 0})
    end = round(t["t_endcard"] * fps)
    print("cortes previstos (cuadro):", exp, "| placa final desde", end)
print("cortes detectados (cuadro):", cuts)
if exp:
    falta = [c for c in exp if not any(abs(c - d) <= 1 for d in cuts)]
    sobra = [d for d in cuts if not any(abs(c - d) <= 1 for c in exp) and d < end]
    print("previstos sin detectar:", falta or "ninguno", "| detectados de más:", sobra or "ninguno")

font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 13)


def grab(i, w):
    b = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", src, "-vf",
                        f"select='eq(n,{i})',scale={w}:-2", "-vsync", "0", "-frames:v", "1",
                        "-f", "image2pipe", "-vcodec", "mjpeg", "-q:v", "3", "-"], capture_output=True).stdout
    import io
    return Image.open(io.BytesIO(b)).convert("RGB")


# 2. cuatro cuadros por segundo (de la tanda ya decodificada, agrandada)
step = max(1, round(fps / 4))
idx = list(range(0, n, step))
cols, tw, th = 18, 108, 192
for k in range(0, len(idx), cols * 2):
    grp = idx[k:k + cols * 2]
    rows = (len(grp) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * (tw + 3) + 3, rows * (th + 18) + 3), (25, 25, 25))
    d = ImageDraw.Draw(sheet)
    for j, i in enumerate(grp):
        x, y = 3 + (j % cols) * (tw + 3), 2 + (j // cols) * (th + 18)
        d.text((x + 1, y), f"{i / fps:.2f}", fill=(255, 220, 120), font=font)
        sheet.paste(Image.fromarray(fr[i].astype(np.uint8)).resize((tw, th), Image.LANCZOS), (x, y + 15))
    name = os.path.join(out, f"hoja_4xs_{k // (cols * 2) + 1}.jpg")
    sheet.save(name, quality=85)
    print("hoja:", name, sheet.size)

# 3. cuadro anterior y posterior de cada corte (previstos y detectados)
marks = sorted(set(exp) | set(cuts) | ({end} if exp else set()))
w = 190
hh = round(w * 16 / 9)
por_hoja = 5
for k in range(0, len(marks), por_hoja):
    grp = marks[k:k + por_hoja]
    sheet = Image.new("RGB", (len(grp) * (2 * w + 14) + 4, hh + 24), (25, 25, 25))
    d = ImageDraw.Draw(sheet)
    for j, c in enumerate(grp):
        x = 4 + j * (2 * w + 14)
        d.text((x, 2), f"corte en {c} ({c / fps:.2f} s): antes / después", fill=(255, 220, 120), font=font)
        sheet.paste(grab(max(0, c - 1), w), (x, 20))
        sheet.paste(grab(min(n - 1, c), w), (x + w + 2, 20))
    name = os.path.join(out, f"hoja_cortes_{k // por_hoja + 1}.jpg")
    sheet.save(name, quality=88)
    print("hoja:", name, sheet.size)
