"""Strange Borders: 1 long video + 3 Shorts a day. Needs bot.py and long_bot.py next to it.
Usage: python border_bot.py long | short"""
import asyncio
import json
import math
import os
import re
import random
import shutil
import subprocess
import sys
import time
from datetime import date
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

import bot
import long_bot as L

bot.VOICE = "en-US-AndrewNeural"
bot.VOICE_RATE = "+5%"
WORK = Path("work_border")
SHORT_WORK = Path("work_shorts")
STATE = Path("border_state.json")
L.WORK = WORK
FONT = L.FONT
FPS = 30
NE = "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_{}_admin_0_countries.geojson"
SEA, LAND, EDGE = (13, 27, 48), (54, 68, 88), (112, 128, 150)
COLORS = [(232, 93, 76), (38, 166, 154), (240, 166, 44), (126, 107, 201)]
YELLOW = (255, 222, 40)

TOPICS = [
    "Baarle: the town split between Belgium and the Netherlands", "Bir Tawil: the land no country wants",
    "The Diomede Islands: two countries, one day apart", "Why Alaska belongs to the United States",
    "The Northwest Angle", "Point Roberts", "Why Chile is so long", "The Caprivi Strip",
    "The Wakhan Corridor", "Kaliningrad", "Llivia: a Spanish town inside France",
    "Campione d'Italia", "Busingen: the German town inside Switzerland", "Why The Gambia follows a river",
    "Pheasant Island changes country twice a year", "Hans Island and the Whisky War",
    "The Darien Gap", "Why Bolivia lost its coast", "The India Bangladesh enclaves",
    "Nakhchivan", "Oecusse", "Cabinda", "San Marino: why it survived", "Lesotho",
    "The Mason Dixon line", "The 49th parallel", "The Durand Line", "The Sykes Picot lines",
    "Why Papua New Guinea's island is cut in half", "Cyprus and the Green Line",
    "Gibraltar", "Ceuta and Melilla", "The Korean border at the 38th parallel",
    "Why Canada and Denmark now share a land border", "Vennbahn: a railway that moved a border",
    "Sealand", "Liberland", "Tannu Tuva: a country that vanished", "Neutral Moresnet",
    "The Free City of Danzig",
]


# ---------------------------------------------------------------- MAP ENGINE
_geo = {}


def geo(res):
    if res not in _geo:
        path = WORK / f"ne_{res}.json"
        if not path.exists():
            r = bot.SESSION.get(NE.format(res), headers=L.UA, timeout=180)
            r.raise_for_status()
            path.write_bytes(r.content)
        countries = []
        for f in json.loads(path.read_text(encoding="utf-8"))["features"]:
            p, g = f["properties"], f["geometry"]
            polys = g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]
            rings = []
            for poly in polys:
                pts = [(x, y) for x, y in poly[0]]
                xs, ys = [a for a, _ in pts], [b for _, b in pts]
                rings.append((pts, (min(xs), min(ys), max(xs), max(ys))))
            names = {str(p.get(k, "")).lower() for k in ("ADMIN", "NAME", "NAME_LONG", "SOVEREIGNT")
                     if k != "SOVEREIGNT" or p.get("ADMIN") == p.get("SOVEREIGNT")}
            countries.append((names, rings))
        _geo[res] = countries
    return _geo[res]


ALIASES = {"usa": "united states of america", "united states": "united states of america",
           "uk": "united kingdom", "czech republic": "czechia", "gambia": "the gambia",
           "east timor": "east timor", "timor-leste": "east timor", "drc": "democratic republic of the congo"}


def find(name, res):
    n = str(name).strip().lower()
    n = ALIASES.get(n, n)
    for names, rings in geo(res):
        if n in names:
            return rings
    return []


def invalid_job_map_countries(job):
    """Return non-country/unknown labels in every map saved in a cached job."""
    invalid = []
    for section_index, section_item in enumerate(job.get("sections", []), start=1):
        for shot_index, shot in enumerate(section_item.get("shots", []), start=1):
            if not isinstance(shot, dict) or shot.get("type") != "map":
                continue
            countries = shot.get("countries", [])
            if not isinstance(countries, list) or not countries:
                invalid.append(f"section {section_index}, shot {shot_index}: empty country list")
                continue
            for name in countries:
                if not find(name, "50m"):
                    invalid.append(f"section {section_index}, shot {shot_index}: {name}")
    thumb = job.get("thumb_map", {})
    if isinstance(thumb, dict):
        for name in thumb.get("countries", []):
            if not find(name, "50m"):
                invalid.append(f"thumbnail map: {name}")
    return invalid


def default_focus(names):
    boxes = []
    for n in names:
        rings = find(n, "50m")
        if rings:
            boxes.append(max(rings, key=lambda r: len(r[0]))[1])
    if not boxes:
        return {"lat": 30, "lon": 10, "span": 120}
    x0, y0 = min(b[0] for b in boxes), min(b[1] for b in boxes)
    x1, y1 = max(b[2] for b in boxes), max(b[3] for b in boxes)
    return {"lon": (x0 + x1) / 2, "lat": (y0 + y1) / 2, "span": max(x1 - x0, y1 - y0) * 1.3}


def scene(shot):
    names = [str(c) for c in shot.get("countries", [])][:4]
    f = shot.get("focus") or default_focus(names)
    try:
        focus = (float(f["lon"]), max(-70, min(75, float(f["lat"]))), max(0.15, min(150, float(f["span"]))))
    except (KeyError, TypeError, ValueError):
        d = default_focus(names)
        focus = (d["lon"], d["lat"], d["span"])
    return names, focus, shot.get("labels", [])[:5]


def projector(lon, lat, span, w, h):
    k = w / span
    ky = k / math.cos(math.radians(lat))
    return lambda x, y: ((x - lon) * k + w / 2, h / 2 - (y - lat) * ky)


def shared_border(names, res):
    """Segments that two highlighted countries have in common."""
    seen, out = {}, []
    for i, n in enumerate(names):
        for pts, _ in find(n, res):
            for a, b in zip(pts, pts[1:]):
                key = frozenset(((round(a[0], 5), round(a[1], 5)), (round(b[0], 5), round(b[1], 5))))
                if seen.setdefault(key, i) != i:
                    out.append((a, b))
    return out


def base_map(names, lon, lat, span, w, h, ss=1):
    res = "50m" if span > 25 else "10m"
    W, H = w * ss, h * ss
    px = projector(lon, lat, span, W, H)
    img = Image.new("RGB", (W, H), SEA)
    d = ImageDraw.Draw(img)
    half_x = span / 2
    half_y = span * h / w / 2 * math.cos(math.radians(lat))
    view = (lon - half_x, lat - half_y * 1.3, lon + half_x, lat + half_y * 1.3)

    def draw(rings, fill, outline, width):
        for pts, b in rings:
            if b[2] < view[0] or b[0] > view[2] or b[3] < view[1] or b[1] > view[3]:
                continue
            poly = [px(x, y) for x, y in pts]
            d.polygon(poly, fill=fill)
            d.line(poly, fill=outline, width=width)

    for _, rings in geo(res):
        draw(rings, LAND, EDGE, ss)
    for i, n in enumerate(names):
        rings = find(n, res)
        if not rings:
            raise RuntimeError(f"Map validation failed: country not found in Natural Earth ({n})")
        draw(rings, COLORS[i], (255, 255, 255), 3 * ss)
    return img, px


def text(d, xy, value, size, fill="white", stroke=5, anchor="mm"):
    d.text(xy, value, font=ImageFont.truetype(FONT, size), fill=fill,
           stroke_width=stroke, stroke_fill=(0, 0, 0), anchor=anchor)


def final_map(names, focus, labels, w, h, ss=2):
    img, px = base_map(names, *focus, w, h, ss)
    d = ImageDraw.Draw(img)
    for label in labels:
        try:
            x, y = px(float(label["lon"]), float(label["lat"]))
        except (KeyError, TypeError, ValueError):
            continue
        if 0 < x < img.width and 0 < y < img.height:
            d.ellipse([x - 9 * ss, y - 9 * ss, x + 9 * ss, y + 9 * ss], fill=YELLOW, outline="black", width=2 * ss)
            label_text = str(label.get("name", ""))[:28]
            label_size = 56 * ss
            while label_size > 28 * ss and d.textlength(label_text, font=ImageFont.truetype(FONT, label_size)) > w * ss * 0.42:
                label_size -= 2 * ss
            label_font = ImageFont.truetype(FONT, label_size)
            label_width = d.textlength(label_text, font=label_font)
            half_label = label_width / 2
            label_x = min(max(x, half_label + 12 * ss), img.width - half_label - 12 * ss)
            label_y = min(max(y - 40 * ss, label_size / 2 + 12 * ss), img.height - label_size / 2 - 12 * ss)
            text(d, (label_x, label_y), label_text, label_size, stroke=4 * ss)
    return img.resize((w, h), Image.LANCZOS), px


def animate(shot, out, duration, w, h, cover=None):
    """Use HyperFrames only when explicitly enabled; retain the existing renderer by default."""
    if os.environ.get("USE_HYPERFRAMES", "0").strip() == "1" and cover is None:
        geo_res = "50m" if float((shot.get("focus") or {}).get("span", 25)) > 25 else "10m"
        geo_path = WORK / f"ne_{geo_res}.json"
        if not geo_path.exists():
            geo(geo_res)
        scene_path = Path(out).with_suffix(".hyperframes.json")
        scene_path.write_text(json.dumps(shot, ensure_ascii=False), encoding="utf-8")
        cmd = [
            "node", "hyperframes-render.mjs",
            "--scene", str(scene_path.resolve()),
            "--geojson", str(geo_path.resolve()),
            "--output", str(Path(out).resolve()),
            "--duration", f"{float(duration):.3f}",
            "--width", str(w),
            "--height", str(h),
        ]
        print("HyperFrames map render:", " ".join(cmd), flush=True)
        result = subprocess.run(cmd, check=False)
        if result.returncode != 0:
            raise RuntimeError(f"HyperFrames render failed with exit code {result.returncode}")
        if not Path(out).exists() or Path(out).stat().st_size < 1000:
            raise RuntimeError("HyperFrames did not produce a valid MP4 output")
        return
    names, focus, labels = scene(shot)
    lon, lat, span = focus
    still, px1 = final_map(names, focus, labels, w, h)
    scale = 1
    segments = []
    px = projector(lon, lat, span, w, h)
    for a, b in shared_border(names, "50m" if span > 25 else "10m"):
        p, q = px(*a), px(*b)
        if -50 < p[0] < w + 50 and -50 < p[1] < h + 50:
            segments.append((p, q))
    n = math.ceil(duration * FPS)
    # Shorts begin with motion; the cover is uploaded separately.
    n_cover = 0
    n_zoom = min(int(0.8 * FPS), n)
    n_draw = max(1, min(int(3 * FPS), n - n_zoom))
    ff = subprocess.Popen([
        "ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}",
        "-r", str(FPS), "-i", "-", *L.ENC, "-vf", "setsar=1", str(out)], stdin=subprocess.PIPE)
    drawn = still.copy()
    done = 0
    wide = max(80 if span < 60 else span * 1.35, span)  # quicker, closer opening
    for i in range(n):
        j = i - n_cover
        if i < n_cover:
            frame = cover
        elif j < n_zoom:
            t = j / max(n_zoom - 1, 1)
            t = t * t * (3 - 2 * t)
            cur = wide * (span / wide) ** t
            frame = still if j == n_zoom - 1 else base_map(names, lon, lat, cur, w, h)[0]
        else:
            m = j - n_zoom
            goal = min(len(segments), int(len(segments) * (m + 1) / n_draw))
            if goal > done:
                d = ImageDraw.Draw(drawn)
                for p, q in segments[done:goal]:
                    d.line([p, q], fill=YELLOW, width=8 * scale, joint="curve")
                    d.ellipse([q[0] - 4, q[1] - 4, q[0] + 4, q[1] + 4], fill=YELLOW)
                done = goal
            z = 1 + 0.07 * m / max(n - n_cover - n_zoom, 1)
            cw, ch = w / z, h / z
            frame = drawn.resize((w, h), Image.BILINEAR, box=((w - cw) / 2, (h - ch) / 2, (w + cw) / 2, (h + ch) / 2))
        ff.stdin.write(frame.tobytes())
    ff.stdin.close()
    if ff.wait() != 0:
        raise RuntimeError("ffmpeg failed while drawing map")


def thumbnail(shot, words, w=1280, h=720):
    """Zoomed map, yellow border, red ring and 2-4 huge words."""
    names, focus, _ = scene(shot)
    lon, lat, span = focus
    img, px = base_map(names, lon, lat, span * 1.05, w, h, 2)
    d = ImageDraw.Draw(img)
    res = "50m" if span * 1.05 > 25 else "10m"
    for a, b in shared_border(names, res):
        d.line([px(*a), px(*b)], fill=YELLOW, width=18)
    img = img.resize((w, h), Image.LANCZOS)
    shade = Image.new("L", (w, h), 0)
    sd = ImageDraw.Draw(shade)
    top = int(h * 0.46)
    for y in range(top):
        sd.line([(0, y), (w, y)], fill=int(235 * (1 - (y / top) ** 2)))
    img = Image.composite(Image.new("RGB", (w, h), "black"), img, shade)
    d = ImageDraw.Draw(img)
    r = int(min(w, h) * 0.085)
    # Place the marker on the real Guantanamo Bay coordinates, not at frame center.
    target_x, target_y = px(-75.15, 19.9)
    marker_x, marker_y = target_x / 2, target_y / 2
    d.ellipse([marker_x - r, marker_y - r, marker_x + r, marker_y + r],
              outline=(255, 40, 40), width=max(8, min(w, h) // 140))
    half_x = span * 1.05 / 2
    half_y = half_x * h / w * math.cos(math.radians(lat))
    for n in names[:2]:
        rings = find(n, res)
        if not rings:
            continue
        x0, y0, x1, y1 = max(rings, key=lambda ring: len(ring[0]))[1]
        x0, x1 = max(x0, lon - half_x), min(x1, lon + half_x)
        y0, y1 = max(y0, lat - half_y), min(y1, lat + half_y * 0.2)
        if x0 < x1 and y0 < y1:
            x, _ = px((x0 + x1) / 2, lat)
            x = min(max(x / 2, w * 0.2), w * 0.8)  # px is in 2x coordinates
            label = n.upper()
            size_n = int(min(w, h) * 0.06)
            while size_n > 24 and d.textlength(label, font=ImageFont.truetype(FONT, size_n)) > w * 0.38:
                size_n -= 3
            text(d, (x, h * 0.86), label, size_n, stroke=6)
    parts = str(words).upper().split()[:4] or ["WHY HERE?"]
    half = math.ceil(len(parts) / 2)
    lines = [" ".join(parts[:half]), " ".join(parts[half:])] if len(parts) > 1 else parts
    size = int(w * 0.13)
    while size > 40 and max(d.textlength(t, font=ImageFont.truetype(FONT, size)) for t in lines) > w * 0.9:
        size -= 4
    y = size * 0.75 if h < w else h * 0.14
    for i, line in enumerate(lines):
        text(d, (w / 2, y + i * size * 1.12), line, size, YELLOW if i else "white", stroke=max(6, size // 12))
    return img


# ---------------------------------------------------------------- SCRIPT
STYLE = """EDITORIAL VOICE — Strange Borders:
Write like an excellent human documentary storyteller: confident, curious, vivid, precise and conversational. Use natural spoken English, contractions, varied sentence lengths and strong verbs. The narrator sounds like a knowledgeable friend revealing an extraordinary true story—not a textbook, trailer voice or AI.
NON-NEGOTIABLE STORYTELLING:
- Build a real story with a subject, a place, a problem or strange fact, a cause, consequences and a clear resolution.
- Use active voice. Put decisions, people, borders, geography and events into motion. Explain who did what, where, when and why whenever the sources establish it.
- Every sentence must add a verified fact, clarify geography, explain cause and effect, raise a precise question the story will answer, or deliver the payoff.
- Never repeat the same fact in different words. Never use empty suspense, generic scene-setting, filler, vague rhetorical questions or inflated claims.
HOOK: Immediately name the actual place, border or event and state its most surprising VERIFIED fact or consequence. The subject and stakes must be unmistakable. No greeting, title readout or vague question.
NARRATIVE LOGIC: Move from the surprising fact to geographic context, the origin, decisive events and choices, present-day consequences and a satisfying explanation. Explain cause and effect; do not jump between dates or locations without connecting them.
FACTUAL DISCIPLINE: Use only SOURCES. Never invent dialogue, motives, dates, numbers, treaties, legal status, quotations or causal links. Distinguish established facts from disputed interpretations. If sources do not support a dramatic claim, choose a less dramatic but accurate angle.
SPOKEN-QUALITY TEST: Read every sentence aloud mentally. Prefer clear, concrete words and short-to-medium sentences. Explain unfamiliar names and terms at first mention. Avoid robotic transitions, list-like narration and phrases such as “in this video”, “let's dive in”, “but here's the thing” or “little did they know”.
ENDING: Resolve the opening hook explicitly before the CTA. Leave one memorable real-world or geographic insight, then invite viewers naturally to subscribe for more surprising stories hidden on the map."""

MAP_RULES = """A map object is {"countries":["Natural Earth English country names, max 3"],
"focus":{"lat":0.0,"lon":0.0,"span":map width in degrees of longitude (enclave 0.3, small region 8, country 25, continent 80)},
"labels":[{"name":"place","lat":0.0,"lon":0.0}]}. Coordinates must be accurate.
Borders are modern ones: for vanished states list today's countries and mark places with labels."""


def wiki(query):
    """Find a source-backed English Wikipedia article using progressively broader searches."""
    stop = {"the", "and", "for", "why", "border", "geography", "history", "line", "green",
            "between", "inside", "belongs", "follows"}
    raw_tokens = [t for t in re.findall(r"[a-z0-9]+", query.lower()) if len(t) > 2]
    meaningful = [t for t in raw_tokens if t not in stop]
    base = query.split(":")[0].strip()
    searches = []
    for candidate in (query, base, " ".join(meaningful), " ".join(meaningful[:4])):
        candidate = candidate.strip()
        if candidate and candidate.lower() not in {x.lower() for x in searches}:
            searches.append(candidate)

    best = None
    best_score = -1
    for search_query in searches:
        try:
            search_response = bot.SESSION.get(
                "https://en.wikipedia.org/w/api.php", headers=L.UA, timeout=30,
                params={"action": "query", "format": "json", "list": "search",
                        "srsearch": search_query, "srlimit": 8, "srnamespace": 0}
            )
            search_response.raise_for_status()
            results = search_response.json().get("query", {}).get("search", [])
            pageids = [str(item.get("pageid")) for item in results if item.get("pageid")]
            if not pageids:
                continue
            page_response = bot.SESSION.get(
                "https://en.wikipedia.org/w/api.php", headers=L.UA, timeout=30,
                params={"action": "query", "format": "json", "pageids": "|".join(pageids),
                        "prop": "extracts|info", "explaintext": 1, "exchars": 9000,
                        "inprop": "url"}
            )
            page_response.raise_for_status()
            pages = list(page_response.json().get("query", {}).get("pages", {}).values())
            for page in pages:
                extract = str(page.get("extract", "")).strip()
                title = re.sub(r"[^a-z0-9]+", " ", str(page.get("title", "")).lower())
                title_hits = sum(1 for token in meaningful if token in title)
                body_hits = sum(1 for token in meaningful if token in extract.lower())
                # Require a real connection to the topic, but do not demand
                # every word in a long topic title to appear in the article.
                if len(extract) < 250 or (meaningful and title_hits == 0 and body_hits < 2):
                    continue
                score = title_hits * 5 + body_hits
                if score > best_score:
                    best_score = score
                    best = (extract[:9000], page.get("fullurl", ""), page.get("title", ""))
            if best and best_score >= 5:
                break
        except Exception as exc:
            print(f"Wikipedia search error for '{search_query}': {type(exc).__name__}: {exc}", flush=True)

    if best:
        print(f"Wikipedia source selected: {best[2]}", flush=True)
        return best[0], best[1]
    print(f"No relevant Wikipedia result for query: {query}", flush=True)
    return "", ""


def pick_topic(state):
    used = {h.get("topic") for h in state["history"]} | set(state.get("skipped", []))
    for t in TOPICS:
        if t not in used:
            return t
    data = bot.gemini("Suggest one new, surprising border story not in this list: "
                      + "; ".join(sorted(filter(None, used))) + ' Return JSON {"topic":"..."}')
    return str(data["topic"])


def write_script(topic):
    sources, links = [], []
    for q in (topic, topic.split(":")[0] + " border history"):
        content, link = wiki(q)
        if content and link not in links:
            sources.append(content)
            links.append(link)
    if not sources:
        raise RuntimeError("No sources found")
    src = "\n---\n".join(sources)
    job = bot.gemini(f"""TOPIC: {topic}
{STYLE}
SOURCES:
{src}
{MAP_RULES}
Write a publish-ready 5-8 minute YouTube geography documentary for Strange Borders. Write finished spoken narration, not an outline or encyclopedia summary.
FIRST, silently identify the strongest source-supported angle: the surprising fact, its real cause, the people/institutions/physical geography involved and the consequence today. If sources do not support a coherent story about this exact topic, return JSON with "reject_topic":true and a concise "reject_reason"; do not invent a story.
NARRATIVE BLUEPRINT — exactly 8 sections, each with a distinct job:
1. COLD OPEN: name the place and reveal the strongest verified surprise. Plant the exact question the documentary will answer.
2. WHERE WE ARE: orient viewers geographically and explain why the location matters; no generic geography lecture.
3. THE ORIGIN: establish the historical situation and first decisive event or decision, with supported dates and actors.
4. THE TURNING POINT: explain the decisions, negotiations, conflict or geographic constraints that shaped the border. Make cause and effect explicit.
5. WHY THE LINE LOOKS THIS WAY: explain the actual geographic, political or historical mechanism with concrete source-backed examples.
6. THE HUMAN / PRACTICAL CONSEQUENCE: show what this arrangement changes for people, travel, access or administration only where sources support it.
7. THE MISUNDERSTOOD DETAIL: correct a tempting misconception or reveal the overlooked fact that makes the story click. Do not repeat earlier sections.
8. THE ANSWER: directly resolve the opening question, connect causes to the present-day result, explain why it matters and finish with one natural subscribe CTA.
These are narrative functions, not permission to fabricate. Adapt any unsupported section honestly to the strongest available evidence.
PACING AND PROSE:
- Each section should contain 2-4 substantial paragraphs of spoken narration. Use enough detail to make the story understandable; never pad to hit a word count.
- Start each section with a forward-moving sentence, not a recap. End sections 1-7 with a specific unresolved point that the next section actually answers; never force cliffhangers.
- Explain causes before consequences. Keep names, dates and geography consistent.
- Include concrete details, not strings of abstract claims. Define unfamiliar terms naturally at first mention.
- Avoid repeating the hook, restating facts, generic transitions and unsupported superlatives.
- The opening must work with audio alone; the ending must deliver a clear answer.
FACT CHECK:
- Use only SOURCES. No invented dialogue, motives, statistics, dates, treaty terms, legal conclusions or causal links.
- Do not turn correlation into causation or present disputed claims as settled.
- If a detail is missing, omit it or state the uncertainty plainly.
VISUAL PLAN:
- Exactly 8 sections and 5 shots per section (40 total).
- First shot of each section must be a map establishing that section's location.
- Every shot must match its narration moment. Its cue must be 4-12 words copied verbatim from that section's narration.
- Use varied purposeful visuals: regional orientation, border close-up, terrain/coastline, enclave geometry, city/landmark, historical map, document or archival photo.
- Never use generic image queries or invent archival subjects. If no suitable archival image is supported, use a distinct informative map view.
- Map country names must be sovereign countries in the map dataset, never states, provinces, cities or regions. Use current country names; show historic borders using present-day countries and place labels.
Return one valid JSON object only, without markdown or commentary:
{{"title":"max 70 characters; specific place name plus a compelling accurate angle","thumb_words":"2-4 concise words","thumb_map":{{map}},"description":"3-4 informative paragraphs, 700-1400 characters, accurate context and a natural question; no keyword stuffing","tags":["15-20 specific searchable tags"],"sections":[{{"heading":"specific heading","text":"finished spoken narration","shots":[...]}}]}}""")
    sections = job.get("sections", [])
    # Gemini sometimes returns narration with an incomplete visual plan.
    # Repair the plan once rather than restarting the whole research process.
    def visual_plan_errors(items):
        errors = []
        if not isinstance(items, list) or len(items) != 8:
            return ["The script must contain exactly 8 sections."]
        for index, section_item in enumerate(items, start=1):
            if not isinstance(section_item, dict):
                errors.append(f"Section {index} is not an object.")
                continue
            section_text = str(section_item.get("text", "")).strip()
            shots = section_item.get("shots", [])
            if not section_text:
                errors.append(f"Section {index} has no narration.")
            if not isinstance(shots, list) or len(shots) != 5:
                errors.append(f"Section {index} must contain exactly 5 visual shots.")
                continue
            for shot_index, shot in enumerate(shots, start=1):
                if not isinstance(shot, dict):
                    errors.append(f"Section {index}, shot {shot_index} is not an object.")
            if shots and (not isinstance(shots[0], dict) or shots[0].get("type") != "map"):
                errors.append(f"Section {index} must start with a map shot.")
        return errors

    def reject_non_country_map_labels(items, thumbnail_map=None):
        """Reject a topic if Gemini labels a state/province or unknown place as a country."""
        candidates = []
        for section_index, section_item in enumerate(items, start=1):
            for shot_index, shot in enumerate(section_item.get("shots", []), start=1):
                if isinstance(shot, dict) and shot.get("type") == "map":
                    candidates.append((f"section {section_index}, shot {shot_index}", shot))
        if isinstance(thumbnail_map, dict):
            candidates.append(("thumbnail map", thumbnail_map))
        for location, map_item in candidates:
            countries = map_item.get("countries", [])
            if not isinstance(countries, list) or not countries:
                raise RuntimeError(f"Topic rejected: {location} has no valid country list.")
            invalid = [str(name) for name in countries if not find(name, "50m")]
            if invalid:
                raise RuntimeError(
                    f"Topic rejected: {location} lists non-country/unknown map labels as countries: "
                    + ", ".join(invalid)
                )

    errors = visual_plan_errors(sections)
    if errors:
        print("Repairing incomplete long-video visual plan:", "; ".join(errors[:8]), flush=True)
        repaired = bot.gemini(f"""Repair this documentary JSON. Preserve all existing narration exactly and do not invent facts.
TOPIC: {topic}
SOURCE MATERIAL:
{src}
DRAFT:
{json.dumps(job, ensure_ascii=False)}
REQUIREMENTS:
- Return one complete JSON object with title, thumb_words, thumb_map, description, tags, and exactly 8 sections.
- Preserve each section heading and narration text. If a section is missing, create only the missing section using source-supported facts.
- Every section must have exactly 5 visual shots.
- Every shot must be an object. Include a cue if possible; the program will synchronize cues locally.
- The first shot of every section must be a map with valid countries, focus (lat, lon, span), and labels.
- Other shots may be a map or a specific relevant archival image query.
- Do not return markdown fences or commentary. Return valid JSON only.
""")
        if isinstance(repaired, dict):
            job.update({k: v for k, v in repaired.items() if v is not None})
        sections = job.get("sections", [])
        errors = visual_plan_errors(sections)
        if errors:
            raise RuntimeError("Visual-plan repair failed: " + "; ".join(errors[:6]))
    reject_non_country_map_labels(sections, job.get("thumb_map"))
    edit = bot.gemini(f"""You are the final documentary story editor and fact checker. {STYLE}
Review every section against SOURCES. Preserve the 8-section narrative arc and meaning while improving clarity, rhythm, transitions and spoken naturalness.
Remove unsupported claims. Correct factual errors only when SOURCES clearly establish the correction. Never invent replacement dates, numbers, motives, quotes, legal status or causal explanations. If a claim cannot be verified, remove it or qualify it.
Do not reduce the documentary to a summary. Do not repeat points. Keep section order and return exactly 8 complete narration strings, one per input section.
SOURCES:
{src}
SECTION NARRATIONS:
{json.dumps([s['text'] for s in sections], ensure_ascii=False)}
Return valid JSON only: {{"sections":["complete narration for section 1", "... exactly 8 strings total"]}}""")
    fixed = edit.get("sections", [])
    if len(fixed) != len(sections):
        raise RuntimeError("Fact check did not return every section")
    for item, value in zip(sections, fixed):
        item["text"] = str(value).strip()
    # Rebuild exact narration cues locally after fact-check editing. This
    # prevents imperfect model-generated cues from discarding a good script.
    def synchronize_visual_cues(section_item):
        narration = str(section_item.get("text", "")).strip()
        tokens = list(re.finditer(r"[A-Za-z0-9]+(?:['’][A-Za-z0-9]+)?", narration))
        shots = section_item.get("shots", [])
        if len(tokens) < 5 or not isinstance(shots, list) or len(shots) != 5:
            raise RuntimeError("Cannot synchronize visual cues: narration or five-shot plan is incomplete.")
        max_start = max(0, len(tokens) - 6)
        for index, shot in enumerate(shots):
            start = round(index * max_start / max(len(shots) - 1, 1))
            end = min(start + 6, len(tokens))
            if end - start < 4:
                start = max(0, end - 4)
            shot["cue"] = narration[tokens[start].start():tokens[end - 1].end()]

    for section_item in sections:
        synchronize_visual_cues(section_item)
    section_counts = [len(str(s.get("text", "")).split()) for s in sections]
    if any(words < 40 for words in section_counts):
        raise RuntimeError(f"Section is too short to be meaningful: {section_counts}")
    job.update(topic=topic, sources=links)
    return job



# ---------------------------------------------------------------- INDEPENDENT SHORTS
def gemini_with_retry(prompt, topic, attempts=3):
    """Retry temporary Gemini failures without losing the rest of a Shorts batch."""
    delays = (5, 12)
    last_error = None
    for attempt in range(attempts):
        try:
            return bot.gemini(prompt)
        except Exception as exc:
            last_error = exc
            print(
                f"Gemini Short retry {attempt + 1}/{attempts} for {topic}: "
                f"{type(exc).__name__}: {exc}",
                flush=True,
            )
            if attempt < attempts - 1:
                time.sleep(delays[min(attempt, len(delays) - 1)])
    raise RuntimeError(f"Gemini failed after {attempts} attempts for {topic}: {last_error}")


def normalize_topic_key(value):
    return re.sub(r"[^a-z0-9]+", " ", str(value).lower()).strip()


def discover_fresh_short_topics(state, needed=12):
    """Discover genuinely new Shorts subjects and verify each has a source."""
    used = []
    for key in ("short_history", "history", "queue", "short_failed"):
        for entry in state.get(key, []):
            if isinstance(entry, dict):
                used.extend(str(entry.get(field, "")).strip()
                            for field in ("topic", "title") if entry.get(field))
            elif isinstance(entry, str):
                used.append(entry)
    used_keys = {normalize_topic_key(x) for x in used}
    used_keys.update(normalize_topic_key(x) for x in state.get("skipped", []) if x)
    prompt = f"""You are the senior topic editor for Strange Borders, an English-language WORLD GEOGRAPHY, MAPS AND HISTORY channel.
The channel is NOT limited to borders. Do not keep suggesting border disputes, enclaves or tiny territorial oddities. Border stories are at most 1 in every 8 suggestions.
Suggest {max(needed * 4, 40)} genuinely NEW, highly clickable, fact-based video topics with broad variety across these pillars:
A) PHYSICAL GEOGRAPHY: deserts, mountains, rivers, lakes, islands, volcanoes, tectonic plates, unusual landforms, climate zones and natural wonders.
B) COUNTRIES & PEOPLE: why countries look the way they do, population patterns, capitals, migration, languages, city growth and unusual settlement patterns.
C) MAP MYSTERIES: strange place locations, remote inhabited places, geographic isolation, road/rail connections, islands and archipelagos.
D) WORLD HISTORY THROUGH MAPS: empires rising/falling, ancient trade routes, exploration, colonization, historical geography and how past events reshaped regions.
E) INFRASTRUCTURE & GEOPOLITICS: canals, straits, chokepoints, dams, tunnels, major shipping routes, strategic geography and international connections.
F) BORDERS: only occasional genuinely exceptional border stories, never repeat the same familiar border/enclave format.
Choose specific story angles, not generic subjects. Examples of the desired breadth (do not copy these exact examples): why the Nile flows north; how the Sahara became a desert; why Nepal has this shape; the city built across two continents; how a canal changed global trade; why some islands have unique wildlife; how mountains redirect monsoons; why a capital was moved.
Each suggestion must have a clear map-friendly visual story, a surprising central question, a satisfying evidence-based explanation, and reliable public documentation. Prefer topics with a dedicated English Wikipedia article or authoritative sources. Do not invent facts.
Never repeat, paraphrase or create a near-duplicate of anything in this excluded list (published, queued, failed or previously used):
{json.dumps(sorted(used), ensure_ascii=False)}
Return JSON only: {{"topics":["specific story angle 1","specific story angle 2"]}}"""
    result = gemini_with_retry(prompt, "fresh topic discovery", attempts=3)
    if isinstance(result, str):
        result = json.loads(result)
    candidates = result.get("topics", []) if isinstance(result, dict) else []
    fresh, seen = [], set(used_keys)
    for candidate in candidates:
        topic = re.sub(r"\s+", " ", str(candidate)).strip(" -•\t\r\n")
        key = normalize_topic_key(topic)
        if len(topic) < 8 or key in seen:
            continue
        seen.add(key)
        source, link = wiki(topic)
        if not source or not link:
            print(f"Fresh topic rejected: no reliable source for {topic}", flush=True)
            continue
        fresh.append(topic)
        print(f"Fresh source-backed topic added: {topic}", flush=True)
        if len(fresh) >= needed:
            break
    return fresh


def make_independent_shorts(state):
    """Create three standalone Shorts using never-before-used topics only."""
    used = []
    for key in ("short_history", "history", "queue", "short_failed"):
        for entry in state.get(key, []):
            if isinstance(entry, dict):
                used.extend(str(entry.get(field, "")).strip()
                            for field in ("topic", "title") if entry.get(field))
            elif isinstance(entry, str):
                used.append(entry)
    used_keys = {normalize_topic_key(x) for x in used}
    used_keys.update(normalize_topic_key(x) for x in state.get("skipped", []) if x)

    topics, seen = [], set(used_keys)
    for candidate in TOPICS:
        key = normalize_topic_key(candidate)
        if key and key not in seen:
            topics.append(candidate)
            seen.add(key)

    if len(topics) < 3:
        print(
            f"Only {len(topics)} unused built-in topics remain; discovering new topics. "
            "Previously used topics will NOT be recycled.",
            flush=True,
        )
        for candidate in discover_fresh_short_topics(state, needed=12):
            key = normalize_topic_key(candidate)
            if key not in seen:
                topics.append(candidate)
                seen.add(key)

    if len(topics) < 3:
        raise RuntimeError(
            f"Only {len(topics)} verified unused topics are available. "
            "No old topics were reused; add fresh research topics or rerun discovery later."
        )

    random.shuffle(topics)
    output = []
    for topic in topics:
        sources, links = [], []
        for query in (topic, topic.split(":")[0] + " geography history"):
            content, link = wiki(query)
            if content and link not in links:
                sources.append(content)
                links.append(link)
        if not sources:
            print(f"Skipping topic with no reliable Wikipedia source: {topic}", flush=True)
            continue
        source_text = "\n---\n".join(sources)
        try:
            item = gemini_with_retry(f"""You are the lead writer for Strange Borders, a WORLD GEOGRAPHY, MAPS AND HISTORY channel—not a borders-only channel. Create ONE excellent standalone YouTube Short that tells a compelling, factual mini-story.
TOPIC: {topic}
{STYLE}
SOURCE MATERIAL (the ONLY authority for factual claims):
{source_text}
Find the single most surprising supported fact and explain WHY it is true. Topics may concern physical geography, natural wonders, countries, cities, population, historical maps, empires, trade routes, infrastructure or geopolitics—not just borders. Build a clear story with a map-friendly visual explanation. If sources do not support a clear story, return JSON with "reject_topic":true and "reject_reason".
Write 75-85 spoken words including CTA: immediate place-specific hook; geographic setup; verified cause; satisfying answer; final natural like-and-subscribe line.
Use active, natural spoken English. No filler, repeated claims or invented dates, numbers, motives, quotes, legal status or causal links. The hook must be answered before the CTA.
VISUALS: exactly 4 distinct map scenes in story order. Every cue is an exact 3-7 word phrase copied from narration. "countries" may contain only sovereign country names, never states, provinces, cities or regions.
Map schema: {MAP_RULES}
Return JSON only:
{{"title":"specific accurate title, max 60 characters","thumb_words":"2-4 words","text":"75-85 word narration","description":"3-4 factual paragraphs, 500-1000 characters","tags":["12-18 specific tags"],"scenes":[{{"cue":"exact phrase","countries":["sovereign countries"],"focus":{{"lat":0,"lon":0,"span":20}},"labels":[{{"name":"place","lat":0,"lon":0}}]}}]}}""", topic)
            if not isinstance(item, dict) or item.get("reject_topic"):
                print(f"Gemini rejected unsupported topic: {topic}", flush=True)
                continue
            narration = str(item.get("text", "")).strip()
            scenes = item.get("scenes", [])
            if not item.get("title") or not narration:
                raise RuntimeError(f"Gemini returned incomplete Short: {topic}")
            sentences = re.split(r"(?<=[.!?])\s+", narration)
            final_line = sentences[-1].strip() if sentences else ""
            has_cta = re.search(r"\blike\b", final_line, re.I) and re.search(r"\bsubscribe\b", final_line, re.I)
            if not has_cta or not 6 <= len(final_line.split()) <= 10:
                narration = " ".join(sentences[:-1]).strip()
                item["text"] = (narration + " Like this map mystery and subscribe for more.").strip()
            else:
                item["text"] = narration
            scenes = [x for x in scenes if isinstance(x, dict)]
            if not scenes:
                scenes = [item.get("map", {})]
            while len(scenes) < 4:
                clone = dict(scenes[len(scenes) % len(scenes)])
                clone["cue"] = ""
                focus = dict(clone.get("focus") or {})
                if focus:
                    focus["span"] = float(focus.get("span", 20) or 20) * 1.15
                    clone["focus"] = focus
                scenes.append(clone)
            item["scenes"] = scenes[:4]
            item["topic"] = topic
            item["map"] = item["scenes"][0]
            item["sources"] = links
            output.append(item)
            if len(output) >= 3:
                break
        except Exception as exc:
            print(f"Short generation failed for NEW topic {topic}: {type(exc).__name__}: {exc}", flush=True)
            continue
    if not output:
        raise RuntimeError("No source-backed NEW Shorts could be generated. No previous topics were reused.")
    if len(output) < 3:
        print(f"Only {len(output)} new Shorts are ready; old topics were not reused.", flush=True)
    return output

# ---------------------------------------------------------------- AUDIO, UPLOAD
def speak(value, path):
    if globals().get("SPECIAL_STRICT_TTS", False):
        return guantanamo_speak(value, path)
    """Try Edge TTS first, then use free gTTS as a resilient English fallback.

    Edge word timings are preserved when available. gTTS has no word-boundary
    data, so downstream caption/scene timing code uses its existing fallback.
    """
    edge_delays = (8, 15, 30, 45)
    for attempt, delay in enumerate(edge_delays, start=1):
        try:
            path.unlink(missing_ok=True)
            words = asyncio.run(bot._edge(value, path))
            if path.exists() and path.stat().st_size > 5000:
                print("Voice provider: Edge TTS", flush=True)
                return words
            raise RuntimeError("Edge TTS returned an empty or incomplete audio file")
        except Exception as exc:
            path.unlink(missing_ok=True)
            print(f"Edge TTS error ({attempt}/{len(edge_delays)}): {type(exc).__name__}: {exc}", flush=True)
            if attempt < len(edge_delays):
                print(f"Retrying Edge TTS in {delay}s...", flush=True)
                time.sleep(delay)

    # Edge's websocket endpoint can temporarily reject GitHub-hosted runners.
    # gTTS is already included in requirements-long.txt and needs no API key.
    from gtts import gTTS

    fallback_delays = (5, 12, 20)
    last_error = None
    for attempt, delay in enumerate(fallback_delays, start=1):
        try:
            path.unlink(missing_ok=True)
            gTTS(text=value, lang="en", slow=False, timeout=(10, 60)).save(str(path))
            if path.exists() and path.stat().st_size > 5000:
                print("Voice provider: gTTS fallback (English; estimated word timings)", flush=True)
                return []
            raise RuntimeError("gTTS returned an empty or incomplete audio file")
        except Exception as exc:
            last_error = exc
            path.unlink(missing_ok=True)
            print(f"gTTS fallback error ({attempt}/{len(fallback_delays)}): {type(exc).__name__}: {exc}", flush=True)
            if attempt < len(fallback_delays):
                time.sleep(delay)

    raise RuntimeError(
        "Voice generation failed: Edge TTS and gTTS fallback both failed. "
        f"Last gTTS error: {type(last_error).__name__}: {last_error}"
    )


def build_short_tags(item):
    """Build a relevant 15-20 tag set; never trust a sparse model tag list."""
    raw = item.get("tags") or []
    if isinstance(raw, str):
        raw = re.split(r"[,;|]", raw)
    if not isinstance(raw, list):
        raw = []

    topic = str(item.get("topic", ""))
    title = str(item.get("title", ""))
    candidates = list(raw)
    candidates.extend([
        title, topic,
        "geography", "world geography", "geography facts",
        "world borders", "border facts", "weird borders",
        "strange borders", "map facts", "countries explained",
        "geography explained", "history facts", "world history",
        "country borders", "geopolitics", "educational shorts",
        "YouTube Shorts",
    ])

    result = []
    seen = set()
    for value in candidates:
        tag = re.sub(r"\s+", " ", str(value)).strip(" #,;|")
        if not tag:
            continue
        key = tag.casefold()
        if key in seen or len(tag) < 3:
            continue
        if sum(len(x) + 1 for x in result) + len(tag) > 480:
            continue
        seen.add(key)
        result.append(tag[:100])
        if len(result) >= 20:
            break

    for tag in [
        "geography", "world geography", "geography facts", "world borders",
        "border facts", "weird borders", "map facts", "geography explained",
        "country borders", "world history", "educational shorts",
        "YouTube Shorts", "Strange Borders", "geopolitics", "history facts",
    ]:
        if len(result) >= 15:
            break
        if tag.casefold() not in seen and sum(len(x) + 1 for x in result) + len(tag) <= 480:
            seen.add(tag.casefold())
            result.append(tag)
    return result[:20]


def upload(path, title, description, tags, cover):
    from googleapiclient.http import MediaFileUpload

    request = bot.youtube_baglan().videos().insert(part="snippet,status", body={
        "snippet": {"title": re.sub(r"[<>]", "", title)[:100],
                    "description": re.sub(r"[<>]", "", description)[:4900], "tags": L.etiketler(tags),
                    "categoryId": "27", "defaultLanguage": "en", "defaultAudioLanguage": "en"},
        "status": {"privacyStatus": bot.YOUTUBE_PRIVACY, "selfDeclaredMadeForKids": False},
    }, media_body=MediaFileUpload(str(path), chunksize=-1, resumable=True, mimetype="video/mp4"))
    response = None
    while response is None:
        _, response = request.next_chunk(num_retries=5)
    print("Uploaded:", response["id"])
    return response["id"], cover


# ---------------------------------------------------------------- LONG VIDEO
def cue_time(text_value, word_times, cue, duration, fallback):
    """Return the audio timestamp for an exact phrase in the narration."""
    tokens = re.findall(r"[a-z0-9']+", text_value.lower())
    phrase = re.findall(r"[a-z0-9']+", str(cue).lower())
    if phrase:
        for index in range(max(0, len(tokens) - len(phrase) + 1)):
            if tokens[index:index + len(phrase)] == phrase and index < len(word_times):
                return max(0.0, min(duration - 0.25, float(word_times[index][0])))
    return fallback


def varied_map_fallback(source, shot_index):
    """Create a distinct map treatment when a relevant archive image cannot be found."""
    fallback = dict(source) if isinstance(source, dict) else {}
    focus = dict(fallback.get("focus") or {})
    span = float(focus.get("span", 20) or 20)
    # Cycle through overview, closer border view, and wider regional context.
    factors = (1.0, 0.68, 1.35, 0.82, 1.65)
    factor = factors[shot_index % len(factors)]
    focus["span"] = max(0.15, min(150.0, span * factor))
    fallback["focus"] = focus
    labels = list(fallback.get("labels") or [])
    treatments = ["BORDER OVERVIEW", "CLOSE-UP", "REGIONAL CONTEXT", "BORDER DETAIL", "WIDER VIEW"]
    label = treatments[shot_index % len(treatments)]
    fallback["labels"] = (labels[:3] + [label])[:5]
    return fallback


def section(i, part):
    out = WORK / f"section_{i}.mp4"
    if out.exists():
        return out
    voice = WORK / f"voice_{i}.mp3"
    words = speak(part["text"], voice)
    duration = math.ceil((bot.sure_al(voice) + 0.5) * FPS) / FPS
    shots = [s for s in part.get("shots", []) if isinstance(s, dict)]
    if not shots:
        raise RuntimeError(f"Section {i + 1} has no visual plan")
    # Use exact narration cues when Edge TTS supplies word boundaries; otherwise distribute shots evenly.
    scheduled = []
    for j, shot in enumerate(shots):
        fallback = duration * j / len(shots)
        start = cue_time(part["text"], words, shot.get("cue", ""), duration, fallback)
        scheduled.append((start, shot))
    scheduled.sort(key=lambda item: item[0])
    timeline = []
    for start, shot in scheduled:
        if timeline and start - timeline[-1][0] < 1.5:
            continue
        timeline.append((start, shot))
    if not timeline or timeline[0][0] > 0.5:
        timeline.insert(0, (0.0, shots[0]))
    files = []
    for j, (start, shot) in enumerate(timeline):
        end = timeline[j + 1][0] if j + 1 < len(timeline) else duration
        each = max(1.0, end - start)
        p = WORK / f"shot_{i}_{j}.mp4"
        ok = False
        if shot.get("type") == "image":
            picture = p.with_suffix(".img")
            query = str(shot.get("query", "")).strip()
            if query and L.commons_indir(query, picture, []):
                try:
                    L.resim_hareket(picture, p, each, j)
                    ok = True
                except Exception as exc:
                    print("Archive image failed:", type(exc).__name__)
        if not ok:
            # Retry relevant archive searches with broader, simpler query variants.
            if shot.get("type") == "image":
                base_query = str(shot.get("query", "")).strip()
                variants = []
                if base_query:
                    variants.extend([base_query, " ".join(base_query.split()[:3]), " ".join(base_query.split()[-3:])])
                for query_variant in dict.fromkeys(variants):
                    if L.commons_indir(query_variant, picture, []):
                        try:
                            L.resim_hareket(picture, p, each, j)
                            ok = True
                            print(f"Archive fallback succeeded: {query_variant}", flush=True)
                            break
                        except Exception as exc:
                            print("Archive fallback render failed:", type(exc).__name__)
            if not ok:
                map_shot = shot if shot.get("type") == "map" else next(
                    (candidate for candidate in shots if candidate.get("type") == "map"), shots[0]
                )
                map_shot = varied_map_fallback(map_shot, j)
                animate(map_shot, p, each, 1920, 1080)
                print(f"Visual fallback: alternate map treatment in section {i + 1}, shot {j + 1}", flush=True)
        files.append(f"file '{p.resolve().as_posix()}'")
    lst = WORK / f"list_{i}.txt"
    lst.write_text("\n".join(files), encoding="utf-8")
    subs = WORK / f"sub_{i}.ass"
    L.altyazi(part["text"], duration, words, subs)
    tmp = WORK / f"tmp_{i}.mp4"
    L.ff("-f", "concat", "-safe", "0", "-i", lst, "-i", voice,
         "-f", "lavfi", "-i", "anoisesrc=color=pink:duration=0.7:sample_rate=44100",
         "-filter_complex",
         f"[0:v]ass='{subs.resolve().as_posix()}'[v];"
         "[2:a]highpass=f=400,lowpass=f=3000,volume=0.25,afade=t=in:d=0.3,afade=t=out:st=0.35:d=0.35[w];"
         "[1:a]aresample=44100,apad[s];[s][w]amix=inputs=2:duration=first:normalize=0[a]",
         "-map", "[v]", "-map", "[a]", "-t", f"{duration:.3f}", *L.ENC,
         "-c:a", "aac", "-ar", "44100", "-ac", "2", tmp)
    tmp.replace(out)
    print(f"Section {i + 1}: {len(timeline)} narration-timed shots / {duration:.1f}s", flush=True)
    for p in WORK.glob(f"shot_{i}_*"):
        p.unlink()
    return out


def quality_check(video, cover):
    """Block publishing when the render is incomplete or missing an audio/video stream."""
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type",
                            "-of", "json", str(video)], check=True, capture_output=True, text=True)
    data = json.loads(probe.stdout)
    streams = {item.get("codec_type") for item in data.get("streams", [])}
    duration = float(data.get("format", {}).get("duration", 0))
    if not {"video", "audio"}.issubset(streams):
        raise RuntimeError("Quality check failed: video/audio stream missing")
    if duration < 30:
        raise RuntimeError(f"Quality check failed: video is unexpectedly short ({duration:.1f}s)")
    if not cover.exists() or cover.stat().st_size < 10_000:
        raise RuntimeError("Quality check failed: thumbnail missing or too small")
    if video.stat().st_size < 2_000_000:
        raise RuntimeError("Quality check failed: rendered video file is suspiciously small")
    report = WORK / "preview_report.txt"
    report.write_text(f"Video: {video.name}\nDuration: {duration:.1f}s\nVideo/audio streams: OK\nThumbnail: {cover.name}\n", encoding="utf-8")
    print("Quality check passed:", report.read_text(encoding="utf-8"), flush=True)
    return duration

def run_long(state):
    job_file = WORK / "job.json"
    job = L.oku(job_file, {})
    if job.get("done") or job.get("attempts", 0) >= 3:
        if not job.get("done") and job.get("topic"):
            state.setdefault("skipped", []).append(job["topic"])
            L.yaz(STATE, state)
        shutil.rmtree(WORK, ignore_errors=True)
        WORK.mkdir()
        job = {}

    # Revalidate cached jobs created before map checks were added. Never start
    # rendering from a stale script that contains an invalid country label.
    if job.get("sections"):
        bad_maps = invalid_job_map_countries(job)
        if bad_maps:
            old_topic = job.get("topic", "unknown topic")
            print(
                f"Discarding cached topic '{old_topic}': invalid map country labels: "
                + "; ".join(bad_maps[:12]),
                flush=True,
            )
            skipped = state.setdefault("skipped", [])
            if old_topic != "unknown topic" and old_topic not in skipped:
                skipped.append(old_topic)
            L.yaz(STATE, state)
            shutil.rmtree(WORK, ignore_errors=True)
            WORK.mkdir()
            job = {}

    job["attempts"] = job.get("attempts", 0) + 1
    L.yaz(job_file, job)
    if "sections" not in job:
        # A bad topic/map plan is discarded completely. Move to a different
        # topic instead of trying to reinterpret a state/province as a country.
        last_error = None
        for attempt in range(8):
            topic = pick_topic(state)
            try:
                print(f"Long-video topic candidate {attempt + 1}/8: {topic}", flush=True)
                generated = write_script(topic)
                job.update(generated)
                break
            except Exception as exc:
                last_error = exc
                print(f"Topic rejected ({topic}): {type(exc).__name__}: {exc}", flush=True)
                skipped = state.setdefault("skipped", [])
                if topic not in skipped:
                    skipped.append(topic)
                L.yaz(STATE, state)
        else:
            job["topic"] = topic
            L.yaz(job_file, job)
            raise RuntimeError(f"Could not write a valid script after 8 different topics. Last error: {last_error}")
        L.yaz(job_file, job)
    parts = []
    for i, part in enumerate(job["sections"]):
        print(f"Section {i + 1}/{len(job['sections'])}", flush=True)
        parts.append(section(i, part))
    final, total = L.birlestir(parts)
    print(f"Length: {total / 60:.1f} min")
    if total < 30:
        for p in parts:
            p.unlink()
        job = {"attempts": job["attempts"]}
        L.yaz(job_file, job)
        raise RuntimeError(f"Rendered video is unexpectedly short ({total:.1f}s); not uploaded")
    cover = WORK / "thumbnail.jpg"
    thumbnail(job.get("thumb_map", {}), job.get("thumb_words", "")).save(cover, quality=92)
    quality_check(final, cover)
    if not bot.UPLOAD:
        job["attempts"] = 0
        L.yaz(job_file, job)
        return
    t, chapters = 0.0, []
    for part, p in zip(job["sections"], parts):
        chapters.append(f"{int(t // 60)}:{int(t % 60):02} {part.get('heading', 'Chapter')}")
        t += bot.sure_al(p)
    description = (str(job.get("description", "")) + "\n\n" + "\n".join(chapters)
                   + "\n\nSources:\n" + "\n".join(job["sources"]))
    video_id, _ = upload(final, job["title"], description, job.get("tags"), cover)
    job["done"] = True
    L.yaz(job_file, job)
    state["history"].append({"topic": job["topic"], "title": job["title"], "video_id": video_id,
                             "date": date.today().isoformat()})
    L.yaz(STATE, state)
    bot.kapak_yukle(video_id, cover)


def short_quality_check(video, cover):
    """Reject incomplete Shorts before preview approval or upload."""
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type", "-of", "json", str(video)], check=True, capture_output=True, text=True)
    data = json.loads(probe.stdout)
    streams = {item.get("codec_type") for item in data.get("streams", [])}
    duration = float(data.get("format", {}).get("duration", 0))
    if not {"video", "audio"}.issubset(streams):
        raise RuntimeError("Short quality check failed: video/audio stream missing")
    if not 5 <= duration <= 180:
        raise RuntimeError(f"Short quality check failed: duration outside 5-180 seconds ({duration:.1f}s)")
    if not cover.exists() or cover.stat().st_size < 10000:
        raise RuntimeError("Short quality check failed: cover missing or too small")
    if not video.exists() or video.stat().st_size < 100000:
        raise RuntimeError("Short quality check failed: rendered file missing or suspiciously small")
    report = WORK / "short_preview_report.txt"
    report.write_text(f"Video: {video.name}\\nDuration: {duration:.1f}s\\nVideo/audio streams: OK\\nCover: {cover.name}\\n", encoding="utf-8")
    print("Short quality check passed:", report.read_text(encoding="utf-8"), flush=True)
    return duration


# ---------------------------------------------------------------- SHORTS
def run_short(state):
    # Shorts use their own work directory and can run without a long-video job.
    global WORK
    WORK = SHORT_WORK
    L.WORK = WORK
    WORK.mkdir(exist_ok=True)

    # Generate a standalone batch when the Shorts queue is empty.
    queue = state.get("queue", [])
    if not queue:
        print("Shorts queue empty; generating an independent batch.", flush=True)
        independent_shorts = make_independent_shorts(state)
        state["queue"] = independent_shorts
        L.yaz(STATE, state)
        queue = state["queue"]
        print(f"Generated {len(queue)} independent Shorts; none depend on a long video.", flush=True)
    item = queue[0]
    attempts = int(item.get("_attempts", 0))
    if attempts >= 3:
        failed = state.setdefault("short_failed", [])
        failed.append({"topic": item.get("topic", item.get("title", "unknown")), "reason": "3 consecutive generation failures", "date": date.today().isoformat()})
        state["short_failed"] = failed[-100:]
        state["queue"].pop(0)
        L.yaz(STATE, state)
        raise RuntimeError("Short skipped after three failed attempts; rerun to process the next queue item.")
    item["_attempts"] = attempts + 1
    L.yaz(STATE, state)
    voice = WORK / "short.mp3"
    words = speak(item["text"], voice)
    # Use the actual generated voice duration. Never reject or pad a Short
    # merely because it is shorter or longer than the target estimate.
    duration = max(1.0, bot.sure_al(voice) + 0.4)
    scenes = item.get("scenes") or [item.get("map", {})]
    cover_img = thumbnail(scenes[0], item.get("thumb_words", item["title"]), 1080, 1920)
    # Time map changes to exact narration cues instead of equal-length chunks.
    silent = WORK / "short_map.mp4"
    scheduled = []
    for index, map_scene in enumerate(scenes):
        fallback = duration * index / len(scenes)
        start = cue_time(item["text"], words, map_scene.get("cue", ""), duration, fallback)
        scheduled.append((start, map_scene))
    scheduled.sort(key=lambda entry: entry[0])
    timeline = []
    for start, map_scene in scheduled:
        if timeline and start - timeline[-1][0] < 1.5:
            continue
        timeline.append((start, map_scene))
    if not timeline or timeline[0][0] > 0.5:
        timeline.insert(0, (0.0, scenes[0]))
    scene_files = []
    for index, (start, map_scene) in enumerate(timeline):
        end = timeline[index + 1][0] if index + 1 < len(timeline) else duration
        scene_duration = max(1.0, end - start)
        scene_file = WORK / f"short_scene_{index}.mp4"
        animate(map_scene, scene_file, scene_duration, 1080, 1920,
                cover=cover_img if index == 0 else None)
        scene_files.append(scene_file)
    scene_list = WORK / "short_scene_list.txt"
    scene_list.write_text("\n".join(f"file '{p.resolve().as_posix()}'" for p in scene_files), encoding="utf-8")
    L.ff("-f", "concat", "-safe", "0", "-i", scene_list, "-c", "copy", silent)
    subs = WORK / "short.ass"
    bot.altyazi_yaz(item["text"], "", duration, words, subs)
    music = WORK / "short_music.mp3"
    bot.prosedurel_muzik_uret(music, duration, "mysterious")
    final = WORK / "short.mp4"
    L.ff("-i", silent, "-i", voice, "-i", music, "-filter_complex",
         f"[0:v]ass='{subs.resolve().as_posix()}'[v];[2:a]volume=0.4[m];"
         "[1:a]aresample=44100,apad[s];[s][m]amix=inputs=2:duration=first:normalize=0,loudnorm=I=-14:TP=-1.5[a]",
         "-map", "[v]", "-map", "[a]", "-t", f"{duration:.2f}", *L.ENC,
         "-c:a", "aac", "-ar", "44100", "-movflags", "+faststart", final)
    cover = WORK / "short_cover.jpg"
    cover_img.save(cover, quality=88)
    short_quality_check(final, cover)
    if not bot.UPLOAD:
        return
    description = str(item.get("description", "")).strip()
    if not description:
        description = (f"{item['title']}\n\nA quick look at the geography and history behind this surprising border story. "
                       "What detail surprised you most? Share your thoughts below.")
    # Shorts are standalone uploads: never append a long-video link.
    description = description.replace("Full story:", "").strip()
    description += "\n\n#Shorts #geography #borders #maps"
    tags = build_short_tags(item)
    print(f"Short SEO tags ({len(tags)}): {', '.join(tags)}", flush=True)
    video_id, _ = upload(final, item["title"], description, tags, cover)
    state["queue"].pop(0)
    state.setdefault("short_history", []).append({
        "topic": item.get("topic", item["title"]), "date": date.today().isoformat(), "video_id": video_id
    })
    L.yaz(STATE, state)
    bot.kapak_yukle(video_id, cover)



# ---------------------------------------------------------------- ONE-OFF GUANTANAMO PAIR
SPECIAL_STRICT_TTS = False

def guantanamo_speak(value, path):
    """Edge-only speech for this special: never silently change narrator."""
    edge_delays = (8, 15, 30, 45)
    last_error = None
    for attempt, delay in enumerate(edge_delays, start=1):
        try:
            path.unlink(missing_ok=True)
            words = asyncio.run(bot._edge(value, path))
            if path.exists() and path.stat().st_size > 5000:
                print("Guantanamo voice provider: Edge TTS / en-US-AndrewNeural", flush=True)
                return words
            raise RuntimeError("Edge TTS returned an empty or incomplete audio file")
        except Exception as exc:
            last_error = exc
            path.unlink(missing_ok=True)
            print(f"Guantanamo Edge TTS error ({attempt}/{len(edge_delays)}): {type(exc).__name__}: {exc}", flush=True)
            if attempt < len(edge_delays):
                time.sleep(delay)
    raise RuntimeError(
        "Guantanamo production stopped: required Edge TTS voice failed; "
        f"no fallback voice is permitted. Last error: {type(last_error).__name__}: {last_error}"
    )

def guantanamo_shot(cue, query, focus_span=18):
    return [
        {"type": "image", "cue": cue, "query": query},
        {"type": "map", "cue": "", "countries": ["Cuba", "United States of America"],
         "focus": {"lon": -78.7, "lat": 21.8, "span": focus_span},
         "labels": [{"name": "GUANTANAMO BAY", "lon": -75.15, "lat": 19.9}]}
    ]

def parse_guantanamo_sections(markdown):
    chunks = re.split(r"(?m)^## (\d{2}) — (.+)$", markdown)
    sections = []
    for index in range(1, len(chunks), 3):
        heading = chunks[index + 1].strip()
        body = chunks[index + 2].strip()
        body = re.sub(r"(?m)^---+\s*$", "", body).strip()
        if not body:
            continue
        if heading.startswith("A PIECE"):
            shots = guantanamo_shot("American military base inside Cuba", "Guantanamo Bay naval station aerial view Cuba", 14)
        elif heading.startswith("THE WAR"):
            shots = guantanamo_shot("Spanish-American War in Cuba 1898", "Spanish American War Cuba 1898 historical photograph", 35)
        elif heading.startswith("THE PLATT"):
            shots = guantanamo_shot("Platt Amendment 1901", "Orville Platt senator portrait 1901 Platt Amendment document", 30)
        elif heading.startswith("THE AGREEMENT"):
            shots = guantanamo_shot("July 2 1903 lease agreement", "Guantanamo Bay 1903 lease treaty historical document", 14)
        elif heading.startswith("1934"):
            shots = guantanamo_shot("Article Three 1934 Treaty of Relations", "Franklin D Roosevelt 1934 portrait treaty document", 14)
        elif heading.startswith("FIDEL"):
            shots = guantanamo_shot("Fidel Castro Cuban Revolution 1959", "Fidel Castro Havana 1959 historical photograph", 22)
        elif heading.startswith("THE COLD"):
            shots = guantanamo_shot("Cuban Missile Crisis 1962", "Cuban Missile Crisis 1962 Cuba archival photograph", 30)
        elif heading.startswith("FROM NAVAL"):
            shots = guantanamo_shot("Guantanamo detention facility 2002", "Guantanamo Bay detention camp 2002 official photograph", 14)
        elif heading.startswith("OBAMA"):
            shots = guantanamo_shot("Barack Obama Raúl Castro 2016", "Barack Obama Raul Castro Havana 2016 official photograph", 30)
        else:
            shots = guantanamo_shot("Who controls Guantanamo Bay today", "Naval Station Guantanamo Bay aerial view", 14)
        sections.append({"heading": heading.title(), "text": body, "shots": shots})
    if len(sections) != 10:
        raise RuntimeError(f"Expected 10 Guantanamo chapters, found {len(sections)}")
    return sections

def run_guantanamo_pair():
    global WORK, SPECIAL_STRICT_TTS
    WORK = Path("work_guantanamo")
    L.WORK = WORK
    # Special preview reruns must never reuse stale shots from a previous render.
    shutil.rmtree(WORK, ignore_errors=True)
    WORK.mkdir(exist_ok=True)
    SPECIAL_STRICT_TTS = True
    bot.VOICE = "en-US-AndrewNeural"
    bot.VOICE_RATE = "+5%"
    root = Path("specials/guantanamo")
    long_text = (root / "LONG_SCRIPT.md").read_text(encoding="utf-8")
    short_text = (root / "SHORT_SCRIPT.md").read_text(encoding="utf-8")
    sections = parse_guantanamo_sections(long_text)
    print(f"Guantanamo: rendering {len(sections)} long-form chapters.", flush=True)

    parts = []
    for index, part in enumerate(sections):
        parts.append(section(index, part))
    final, total = L.birlestir(parts, "mysterious")
    cover_map = {"countries": ["Cuba", "United States of America"],
                 "focus": {"lon": -78.7, "lat": 21.8, "span": 14},
                 "labels": [{"name": "GUANTANAMO BAY", "lon": -75.15, "lat": 19.9}]}
    cover = WORK / "guantanamo_thumbnail.jpg"
    thumbnail(cover_map, "CUBA WANTS IT BACK").save(cover, quality=92)
    quality_check(final, cover)
    if not 600 <= total <= 720:
        raise RuntimeError(
            f"Guantanamo long video is {total/60:.1f} minutes; required 10–12 minutes. "
            "No upload performed. Shorten or expand the narration and rerun."
        )

    # Render the companion Short using the same approved narrator and visual language.
    short_item = {
        "title": "The American Base Cuba Wants Back",
        "topic": "Guantanamo Bay",
        "text": re.sub(r"(?m)^#.*$", "", short_text).strip(),
        "description": "Why does the United States still operate a military base inside Cuba? The answer goes back to a lease signed in 1903.",
        "tags": ["Guantanamo Bay", "Cuba", "United States", "history", "geography", "Strange Borders"]
    }
    short_voice = WORK / "guantanamo_short.mp3"
    short_words = guantanamo_speak(short_item["text"], short_voice)
    short_duration = max(1.0, bot.sure_al(short_voice) + 0.4)
    short_focus = {"lon": -77.6, "lat": 20.5}
    short_beats = [
        ("There's a US military base inside Cuba", 42),
        ("The story began in 1903", 30),
        ("Then, in 1934", 23),
        ("When Fidel Castro took power", 17),
        ("Today, the United States still operates the base", 13),
    ]
    short_timeline = []
    for index, (cue, span) in enumerate(short_beats):
        fallback = short_duration * index / len(short_beats)
        start_at = cue_time(short_item["text"], short_words, cue, short_duration, fallback)
        short_timeline.append((start_at, span, cue))
    short_timeline.sort(key=lambda item: item[0])
    short_scenes = []
    for index, (start_at, span, cue) in enumerate(short_timeline):
        end_at = short_timeline[index + 1][0] if index + 1 < len(short_timeline) else short_duration
        scene_duration = max(1.0, end_at - start_at)
        short_map = {
            "countries": ["Cuba", "United States of America"],
            "focus": {**short_focus, "span": span},
            "labels": [{"name": "GUANTANAMO BAY", "lon": -75.15, "lat": 19.9}],
        }
        scene_file = WORK / f"guantanamo_short_scene_{index}.mp4"
        animate(short_map, scene_file, scene_duration, 1080, 1920)
        short_scenes.append(scene_file)
        print(f"Short visual beat {index + 1}/{len(short_timeline)}: {cue} ({scene_duration:.1f}s)", flush=True)
    missing_scenes = [str(p) for p in short_scenes if not p.exists() or p.stat().st_size == 0]
    if missing_scenes:
        raise RuntimeError("Short scene render missing or empty: " + ", ".join(missing_scenes))
    short_scene = WORK / "guantanamo_short_scene.mp4"
    concat_inputs = []
    concat_labels = []
    for index, scene_file in enumerate(short_scenes):
        concat_inputs.extend(["-i", str(scene_file.resolve())])
        concat_labels.append(f"[{index}:v]")
    concat_filter = "".join(concat_labels) + f"concat=n={len(short_scenes)}:v=1:a=0[v]"
    L.ff(*concat_inputs, "-filter_complex", concat_filter, "-map", "[v]",
         "-an", *L.ENC, "-movflags", "+faststart", short_scene)
    short_cover_img = thumbnail({
        "countries": ["Cuba", "United States of America"],
        "focus": {**short_focus, "span": 20},
        "labels": [{"name": "GUANTANAMO BAY", "lon": -75.15, "lat": 19.9}],
    }, "BASE INSIDE CUBA", 1080, 1920)
    short_subs = WORK / "guantanamo_short.ass"
    bot.altyazi_yaz(short_item["text"], "", short_duration, short_words, short_subs)
    short_music = WORK / "guantanamo_short_music.mp3"
    bot.prosedurel_muzik_uret(short_music, short_duration, "mysterious")
    short_final = WORK / "guantanamo_short.mp4"
    L.ff("-i", short_scene, "-i", short_voice, "-i", short_music, "-filter_complex",
         f"[0:v]ass='{short_subs.resolve().as_posix()}'[v];[2:a]volume=0.4[m];"
         "[1:a]aresample=44100,apad[s];[s][m]amix=inputs=2:duration=first:normalize=0,loudnorm=I=-14:TP=-1.5[a]",
         "-map", "[v]", "-map", "[a]", "-t", f"{short_duration:.2f}", *L.ENC,
         "-c:a", "aac", "-movflags", "+faststart", short_final)
    short_cover = WORK / "guantanamo_short_cover.jpg"
    short_cover_img.save(short_cover, quality=90)
    short_quality_check(short_final, short_cover)

    print(f"PAIR READY: long={total/60:.2f} min; short={short_duration:.1f}s", flush=True)
    print(f"Long preview: {final.resolve()}", flush=True)
    print(f"Short preview: {short_final.resolve()}", flush=True)
    if "--upload" not in sys.argv:
        print("Preview-only mode. Add --upload to publish both after successful quality checks.", flush=True)
        return

    long_description = (
        "The story of the United States military base at Guantanamo Bay, Cuba — from the 1898 war "
        "and the Platt Amendment to the 1903 lease, the 1934 treaty and today's dispute.\\n\\n"
        "Chapters:\\n" + "\\n".join(
            f"{int(sum(bot.sure_al(p) for p in parts[:i])//60)}:{int(sum(bot.sure_al(p) for p in parts[:i])%60):02} {s['heading']}"
            for i, s in enumerate(sections)
        ) + "\\n\\nSources and further reading are listed in the project research dossier."
    )
    long_id, _ = upload(final, "The American Base Cuba Wants Back — Why the US Still Controls Guantanamo Bay",
                        long_description, ["Guantanamo Bay", "Cuba", "United States", "history", "geopolitics", "Strange Borders"], cover)
    short_description = short_item["description"] + f"\\n\\nWatch the full documentary: https://www.youtube.com/watch?v={long_id}\\n\\n#Shorts #Cuba #history #geography"
    short_id, _ = upload(short_final, short_item["title"], short_description, build_short_tags(short_item), short_cover)
    bot.kapak_yukle(long_id, cover)
    bot.kapak_yukle(short_id, short_cover)
    print(f"PAIR UPLOADED: long={long_id}; short={short_id}", flush=True)
    SPECIAL_STRICT_TTS = False

def main():
    WORK.mkdir(exist_ok=True)
    state = L.oku(STATE, {"history": [], "queue": [], "skipped": []})
    mode = sys.argv[1] if len(sys.argv) > 1 else "long"
    if mode == "guantanamo_pair":
        run_guantanamo_pair()
    else:
        (run_short if mode == "short" else run_long)(state)


if __name__ == "__main__":
    main()
