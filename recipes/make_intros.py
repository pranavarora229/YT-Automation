"""Text-on-black intro clips for the 2026-12-04 format copies (V1 call dialogue, V3 small italic line)."""
import subprocess
from pathlib import Path
FF = "/Users/mymac/Apps/ffmpeg/ffmpeg"
R = Path(__file__).parent
T = R / "intro_txt"; T.mkdir(exist_ok=True)
OUT = R.parent / "candidates" / "fmt_intro"; OUT.mkdir(exist_ok=True)

def alpha(a, b, fi=0.12, fo=0.10):
    return (f"if(lt(t\\,{a})\\,0\\,if(lt(t\\,{a+fi:.2f})\\,(t-{a})/{fi}\\,"
            f"if(lt(t\\,{b-fo:.2f})\\,1\\,if(lt(t\\,{b})\\,({b}-t)/{fo}\\,0))))")

def make(name, lines, font, size, dur=10):
    dt = []
    for i, (a, b, text, col) in enumerate(lines):
        f = T / f"{name}_{i}.txt"; f.write_text(text)
        dt.append(f"drawtext=fontfile='{font}':textfile='{f}':fontsize={size}:fontcolor={col}:"
                  f"x=(w-tw)/2:y=(h-th)/2:alpha='{alpha(a, b)}'")
    fg = (f"color=c=black:s=1080x1920:r=60:d={dur},format=gbrp,{','.join(dt)},split[a][b];"
          f"[b]gblur=sigma=14[g];[a][g]blend=all_mode=screen,format=yuv420p[v]")
    script = T / f"{name}_fg.txt"; script.write_text(fg)
    subprocess.run([FF, "-y", "-v", "error", "-filter_complex_script", str(script), "-map", "[v]",
                    "-c:v", "libx264", "-crf", "14", "-pix_fmt", "yuv420p", str(OUT / f"{name}.mp4")], check=True)
    print("made", OUT / f"{name}.mp4")

W, G = "white", "0x7CFF8A"
make("callintro", [
    (0.50, 1.10, "Emergency line. What's going on?", W),
    (1.15, 1.75, "There's a car outside my house.", W),
    (1.80, 2.40, "Okay. What is it doing?", W),
    (2.45, 3.05, "Nothing. It's just sitting there.", W),
    (3.10, 3.65, "Glowing.", G),
    (3.70, 4.25, "Glowing?", W),
    (4.30, 4.95, "Green lights. Under it.", W),
    (5.00, 9.90, "VRRRAAAP", G),
], "/System/Library/Fonts/SFNS.ttf", 56)
make("listenintro", [(4.20, 9.90, "*just listen*", W)], "/System/Library/Fonts/SFNSItalic.ttf", 50)
