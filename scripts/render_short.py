import json, os, subprocess, textwrap, urllib.request
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
import requests

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/"output"; FRAMES=OUT/"frames"; OUT.mkdir(exist_ok=True); FRAMES.mkdir(exist_ok=True)
TOPICS=json.loads((ROOT/"content/topics.json").read_text())["topics"]
topic=next((t for t in TOPICS if t["status"]=="verified"),None)
if not topic: raise SystemExit("No verified topic available")
W,H=720,1280
BG=(10,18,29); LAND=(38,55,68); BORDER=(112,133,145); ACCENT=(255,190,74); WHITE=(245,247,250); MUTED=(166,184,197)
font_path="/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
font_reg="/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
def font(sz,bold=False):
    p=font_path if bold else font_reg
    return ImageFont.truetype(p,sz)
def wrap(draw,txt,f,maxw):
    words=txt.split(); lines=[]; cur=""
    for word in words:
        test=(cur+" "+word).strip()
        if draw.textbbox((0,0),test,font=f)[2] <= maxw: cur=test
        else:
            if cur: lines.append(cur)
            cur=word
    if cur: lines.append(cur)
    return lines
def get_world():
    p=OUT/"countries.geojson"
    if not p.exists():
        url="https://raw.githubusercontent.com/datasets/geo-countries/master/data/countries.geojson"
        r=requests.get(url,timeout=60); r.raise_for_status(); p.write_bytes(r.content)
    return json.loads(p.read_text())
world=get_world()
features=world["features"]
def geom_coords(g):
    typ=g["type"]; c=g["coordinates"]
    if typ=="Polygon": return c
    if typ=="MultiPolygon": return [ring for poly in c for ring in poly]
    return []
# West Africa viewport
bounds=(-18.5, -12.0, 18.5, 18.5)
def project(lon,lat,box):
    x0,y0,x1,y1=box
    pad=42
    sx=(W-2*pad)/(x1-x0); sy=(H-360-2*pad)/(y1-y0); s=min(sx,sy)
    ox=(W-(x1-x0)*s)/2; oy=190+(H-360-(y1-y0)*s)/2
    return (ox+(lon-x0)*s, H-(oy+(lat-y0)*s))
def render_frame(index,headline,sub,box,highlight=True):
    im=Image.new("RGB",(W,H),BG); d=ImageDraw.Draw(im)
    d.text((42,42),"WHY IS IT LIKE THIS?",font=font(25,True),fill=ACCENT)
    d.rounded_rectangle((40,100,W-40,104),radius=2,fill=(45,62,75))
    # Map layers: surrounding country shapes and highlighted Gambia
    for feat in features:
        name=feat.get("properties",{}).get("name","")
        if name not in ("The Gambia","Senegal","Guinea-Bissau","Guinea","Mauritania"):
            continue
        is_gambia=name=="The Gambia"
        fill=ACCENT if is_gambia and highlight else LAND
        for ring in geom_coords(feat["geometry"]):
            pts=[project(x,y,box) for x,y,*_ in ring]
            if len(pts)>2:
                d.polygon(pts,fill=fill,outline=BORDER if not is_gambia else WHITE)
    # map labels
    for label,xy in [("SENEGAL",(-14.5,14.2)),("THE GAMBIA",(-15.5,13.35)),("ATLANTIC OCEAN",(-17.0,12.0))]:
        x,y=project(*xy,box); d.text((x,y),label,font=font(18,True),fill=WHITE if label!="ATLANTIC OCEAN" else MUTED,stroke_width=1,stroke_fill=BG)
    # River schematic line, clearly presented as geographic guide
    river=[(-16.7,13.45),(-15.8,13.48),(-14.8,13.43),(-13.8,13.40),(-12.8,13.42),(-11.8,13.45),(-10.8,13.46),(-9.8,13.48),(-8.8,13.50),(-7.8,13.52),(-6.8,13.53),(-5.8,13.55),(-4.8,13.58),(-3.8,13.6),(-2.8,13.62),(-1.8,13.65),(-0.8,13.68),(.2,13.70),(1.2,13.72),(2.2,13.75),(3.2,13.78),(4.2,13.8)]
    if index>=2:
        pts=[project(x,y,box) for x,y in river]
        if len(pts)>1: d.line(pts,fill=(83,190,220),width=5)
    # lower text panel
    y=H-300
    d.rounded_rectangle((34,y,W-34,H-38),radius=24,fill=(17,29,42),outline=(54,73,88),width=2)
    f=font(34,True); lines=wrap(d,headline,f,W-100)
    yy=y+28
    for line in lines[:2]:
        d.text((58,yy),line,font=f,fill=WHITE); yy+=44
    f2=font(22)
    for line in wrap(d,sub,f2,W-100)[:3]:
        d.text((58,yy+8),line,font=f2,fill=MUTED); yy+=32
    d.text((W-210,H-72),"BORDER STORIES",font=font(17,True),fill=ACCENT)
    return im

# Camera progression: continent -> region -> country -> river corridor -> explanatory end card
boxes=[(-25,-2,25,28),(-20,4,5,22),(-18,10,-12,17),(-17.5,12.5, -13.0,14.2),(-17.5,12.5,-13.0,14.2)]
headlines=["WHY IS THIS COUNTRY SO NARROW?","LOOK AT THE MAP","A COUNTRY FOLLOWING A RIVER","THE 1889 ANGLO-FRENCH AGREEMENT","A BORDER SHAPED BY A RIVER"]
subs=["The Gambia, surrounded by Senegal on three sides.","A long, narrow strip in West Africa.","The Gambia River runs through the country.","Britain secured territory along the river; borders were later demarcated.","Its unusual outline reflects geography and colonial history."]
for i in range(5):
    box=boxes[i]
    # avoid excessive crop for very narrow Gambia; retain regional context
    render_frame(i,headlines[i],subs[i],box).save(FRAMES/f"{i:02d}.png")
# Compose a 35-second vertical video from five 7-second map shots.
concat=OUT/"frames.txt"
with concat.open("w") as f:
    for i in range(5):
        f.write(f"file '{(FRAMES/f'{i:02d}.png').as_posix()}'\nduration 7\n")
    f.write(f"file '{(FRAMES/'04.png').as_posix()}'\n")
subprocess.run(["ffmpeg","-y","-f","concat","-safe","0","-i",str(concat),"-vf","fps=30,format=yuv420p","-c:v","libx264","-preset","medium","-crf","20",str(OUT/"silent.mp4")],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
text=topic["narration"]
(OUT/"narration.txt").write_text(text)
# Free offline scratch narration; voice is replaceable after key setup if desired.
subprocess.run(["espeak-ng","-v","en-us","-s","158","-a","170","-f",str(OUT/"narration.txt"),"-w",str(OUT/"voice.wav")],check=True)
subprocess.run(["ffmpeg","-y","-i",str(OUT/"silent.mp4"),"-i",str(OUT/"voice.wav"),"-filter_complex","[1:a]apad=pad_dur=3,volume=1.15[a]","-map","0:v","-map","[a]","-shortest","-c:v","copy","-c:a","aac","-b:a","160k","-movflags","+faststart",str(OUT/"why_the_gambia_is_narrow.mp4")],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
# Metadata and provenance
(OUT/"metadata.txt").write_text(topic["title"]+"\n\n"+topic["narration"]+"\n\nSources:\n"+"\n".join(topic["sources"]))
print("Rendered:",OUT/"why_the_gambia_is_narrow.mp4")
