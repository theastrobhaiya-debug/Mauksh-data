import json
import os
import re
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import requests
from openai import OpenAI
from PIL import Image, ImageDraw, ImageFilter, ImageFont


# ==========================================================
# MAUKSH DAILY MULANK ENERGY REPORT
# ==========================================================

TZ = ZoneInfo("Asia/Kolkata")
TODAY = datetime.now(TZ)
DATE_TEXT = TODAY.strftime("%d %B %Y")
DATE_KEY = TODAY.strftime("%Y-%m-%d")

WIDTH, HEIGHT = 1080, 1350
OUTPUT_PATH = "/tmp/mauksh_daily_mulank.jpg"
HISTORY_PATH = os.getenv(
    "MULANK_HISTORY_PATH",
    "/tmp/mauksh_mulank_history.json",
)
PICRD_UPLOAD_URL = os.getenv(
    "PICRD_UPLOAD_URL",
    "https://picrd.com/api/upload",
)

# Mauksh editorial palette: deep earthy brown, golden-amber, warm orange, ivory
BG_DARK = (34, 20, 6)
BG_BROWN = (58, 34, 11)
AMBER = (242, 176, 42)
ORANGE = (224, 128, 28)
IVORY = (255, 250, 236)
CARD_BORDER = (232, 196, 122)
INK_DARK = (38, 23, 7)
INK_MUTED = (118, 86, 44)
TEXT_LIGHT = (255, 244, 214)

MODEL = os.getenv("OPENAI_MODEL", "gpt-5-mini")
PREVIEW_ONLY = os.getenv("PREVIEW_ONLY", "false").lower() == "true"

MULANKS = [
    (1, "1, 10, 19, 28", "Sun"),
    (2, "2, 11, 20, 29", "Moon"),
    (3, "3, 12, 21, 30", "Jupiter"),
    (4, "4, 13, 22, 31", "Rahu"),
    (5, "5, 14, 23", "Mercury"),
    (6, "6, 15, 24", "Venus"),
    (7, "7, 16, 25", "Ketu"),
    (8, "8, 17, 26", "Saturn"),
    (9, "9, 18, 27", "Mars"),
]

# Traditional friendly planetary pairings (used only as interpretive framing)
FRIENDLY_RULERS = {
    "Sun": {"Moon", "Jupiter", "Mars"},
    "Moon": {"Sun", "Mercury"},
    "Jupiter": {"Sun", "Moon", "Mars"},
    "Rahu": {"Mercury", "Saturn", "Venus"},
    "Mercury": {"Sun", "Venus", "Rahu"},
    "Venus": {"Mercury", "Saturn", "Rahu"},
    "Ketu": {"Mars", "Jupiter"},
    "Saturn": {"Mercury", "Venus", "Rahu"},
    "Mars": {"Sun", "Moon", "Jupiter", "Ketu"},
}

FOCUS_ROTATION = [
    "money discipline",
    "clear replies",
    "finishing one task",
    "home and family",
    "pacing your energy",
    "simple commitments",
    "checking details",
    "calm boundaries",
]


# ==========================================================
# NUMEROLOGY CALCULATIONS
# ==========================================================

def reduce_to_single_digit(number):
    while number > 9:
        number = sum(int(digit) for digit in str(number))
    return number


def calculate_daily_number(date):
    digits = date.strftime("%d%m%Y")
    return reduce_to_single_digit(sum(int(d) for d in digits))


def calculate_mulank(birth_day):
    return reduce_to_single_digit(birth_day)


def describe_interaction(mulank, daily_number):
    m_ruler = MULANKS[mulank - 1][2]
    d_ruler = MULANKS[daily_number - 1][2]
    if mulank == daily_number:
        return f"Same number ({m_ruler} echoes {d_ruler}): amplify focus, avoid stubbornness."
    if d_ruler in FRIENDLY_RULERS.get(m_ruler, set()):
        return f"Supportive ({m_ruler} with {d_ruler}): smoother cooperation and momentum."
    return f"Contrasting ({m_ruler} with {d_ruler}): slower pace, verify before acting."


# ==========================================================
# FONTS
# ==========================================================

def get_font(size, bold=False):
    candidates = [
        "/usr/share/fonts/truetype/dejavu/"
        + ("DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"),
        "/usr/share/fonts/truetype/liberation2/"
        + ("LiberationSans-Bold.ttf" if bold else "LiberationSans-Regular.ttf"),
    ]

    for path in candidates:
        if os.path.exists(path):
            return ImageFont.truetype(path, size)

    return ImageFont.load_default()


# ==========================================================
# HISTORY & ANTI-REPETITION HELPERS
# ==========================================================

def load_recent_mulanks(max_days=3):
    if not os.path.exists(HISTORY_PATH):
        return {}
    try:
        data = json.loads(Path(HISTORY_PATH).read_text(encoding="utf-8"))
    except Exception:
        return {}

    if not isinstance(data, dict):
        return {}

    dates = sorted(data.keys(), reverse=True)[:max_days]
    recent = {m: [] for m, _, _ in MULANKS}
    for d in dates:
        day_map = data.get(d, {})
        if isinstance(day_map, dict):
            for m, _, _ in MULANKS:
                val = day_map.get(str(m))
                if isinstance(val, str) and val.strip():
                    recent[m].append((d, val.strip()))
    return recent


def save_mulank_history(report):
    data = {}
    if os.path.exists(HISTORY_PATH):
        try:
            loaded = json.loads(Path(HISTORY_PATH).read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                data = loaded
        except Exception:
            data = {}

    data[DATE_KEY] = {
        str(item["mulank"]): item["poster_text"]
        for item in report["horoscopes"]
    }
    for old_key in sorted(data.keys())[:-14]:
        del data[old_key]

    Path(HISTORY_PATH).write_text(
        json.dumps(data, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )


def _tokens(text):
    return set(re.findall(r"[a-z0-9]+", text.lower()))


def jaccard_similarity(a, b):
    ta, tb = _tokens(a), _tokens(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


# ==========================================================
# JSON PARSING
# ==========================================================

def parse_json_response(raw):
    raw = raw.strip()

    if raw.startswith("```"):
        raw = re.sub(r"^```(?:json)?\s*", "", raw)
        raw = re.sub(r"\s*```$", "", raw)

    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        start = raw.find("{")
        end = raw.rfind("}")

        if start >= 0 and end > start:
            return json.loads(raw[start:end + 1])

        raise ValueError("AI did not return valid JSON.")


# ==========================================================
# OPENAI: GENERATE DAILY MULANK ENERGY
# ==========================================================

def generate_energy_report():
    client = OpenAI(api_key=os.environ["OPENAI_API_KEY"])
    daily_number = calculate_daily_number(TODAY)
    day_of_year = TODAY.timetuple().tm_yday
    recent = load_recent_mulanks(max_days=3)

    interaction_lines = []
    for mulank, dates_str, ruler in MULANKS:
        focus = FOCUS_ROTATION[(day_of_year + mulank) % len(FOCUS_ROTATION)]
        rel = describe_interaction(mulank, daily_number)
        prev = " | ".join(t for _, t in recent.get(mulank, [])) or "none"
        interaction_lines.append(
            f"- Mulank {mulank} ({ruler}, {dates_str}): {rel} "
            f"Angle={focus}. Avoid repeating: {prev}"
        )

    interaction_block = "\n".join(interaction_lines)

    prompt = f"""
You are the lead Indian numerology researcher and editorial
writer for MAUKSH.

Create a professional DAILY MULANK ENERGY REPORT.

DATE: {DATE_TEXT}
UNIVERSAL DAY NUMBER: {daily_number}

INTERACTION MAP (use these exact relationships; do not invent transits):
{interaction_block}

NUMEROLOGY FRAMEWORK:
Mulank 1: Sun
Mulank 2: Moon
Mulank 3: Jupiter
Mulank 4: Rahu
Mulank 5: Mercury
Mulank 6: Venus
Mulank 7: Ketu
Mulank 8: Saturn
Mulank 9: Mars

BIRTH DATE GROUPS:
1: 1, 10, 19, 28
2: 2, 11, 20, 29
3: 3, 12, 21, 30
4: 4, 13, 22, 31
5: 5, 14, 23
6: 6, 15, 24
7: 7, 16, 25
8: 8, 17, 26
9: 9, 18, 27

FOR EACH MULANK GENERATE:
1. poster_text: 18-20 words, concise plain daily guidance, complete sentence.
2. overall_energy, career_business, money, relationships, opportunities, caution, focus, practical_advice: grounded notes.
3. thread_text: target 30-38 words, maximum 205 characters.

EDITORIAL RULES:
- English only, simple and grounded, no fear/superstition/miracles/medical claims.
- Do not repeat openings, verbs, or phrasing from recent days above.
- Keep poster_text, detailed sections, and thread_text consistent.

RETURN ONLY VALID JSON:
{{
  "date": "{DATE_TEXT}",
  "universal_day": {daily_number},
  "daily_theme": "Short central theme",
  "universal_energy": "A concise explanation of the collective energy",
  "collective_opportunity": "General opportunity",
  "collective_caution": "General caution",
  "horoscopes": [
    {{
      "mulank": 1,
      "poster_text": "18 to 20 word reading.",
      "overall_energy": "Detailed interpretation.",
      "career_business": "Career and business guidance.",
      "money": "Financial guidance.",
      "relationships": "Relationship guidance.",
      "opportunities": "Opportunities to use.",
      "caution": "Areas requiring attention.",
      "focus": "Today's priority.",
      "practical_advice": "One actionable suggestion.",
      "thread_text": "Concise social media reading."
    }}
  ]
}}
"""

    required = [
        "poster_text",
        "overall_energy",
        "career_business",
        "money",
        "relationships",
        "opportunities",
        "caution",
        "focus",
        "practical_advice",
        "thread_text",
    ]

    for attempt in range(1, 4):
        print(f"Generating AI report: attempt {attempt}/3")
        response = client.responses.create(model=MODEL, input=prompt)
        data = parse_json_response(response.output_text)

        if data.get("universal_day") != daily_number:
            raise ValueError("Incorrect Universal Day Number returned.")

        horoscopes = data.get("horoscopes", [])
        if not isinstance(horoscopes, list) or len(horoscopes) != 9:
            raise ValueError("Expected exactly nine Mulank readings.")

        valid = True
        seen_openers = set()

        for index, item in enumerate(horoscopes):
            expected = index + 1
            if not isinstance(item, dict) or item.get("mulank") != expected:
                valid = False
                break
            if any(not str(item.get(k, "")).strip() for k in required):
                valid = False
                break

            poster = re.sub(r"\s+", " ", str(item["poster_text"]).strip())
            words = poster.split()
            if not 18 <= len(words) <= 20:
                valid = False
                break
            if len(str(item["thread_text"]).strip()) > 205:
                valid = False
                break
            if not poster.endswith((".", "!", "?")):
                valid = False
                break

            opener = " ".join(w.lower() for w in words[:3])
            if opener in seen_openers:
                valid = False
                break
            seen_openers.add(opener)

            for prev_date, prev_text in recent.get(expected, []):
                if jaccard_similarity(poster, prev_text) >= 0.45:
                    print(f"Validation failed: Mulank {expected} too close to {prev_date}")
                    valid = False
                    break
            if not valid:
                break

            item["poster_text"] = poster

        if valid:
            save_mulank_history(data)
            print("Nine Mulank readings validated successfully.")
            return data

        print("Validation failed. Regenerating.")

    raise ValueError("Unable to generate a valid report after 3 attempts.")


# ==========================================================
# FIT TEXT INTO POSTER CARD
# ==========================================================

def fit_horoscope_text(draw, text, max_width, max_height):
    for font_size in (18, 17, 16, 15, 14, 13, 12):
        font = get_font(font_size, bold=False)
        words = text.split()
        lines = []
        current_line = ""

        for word in words:
            candidate = f"{current_line} {word}".strip()
            bbox = draw.textbbox((0, 0), candidate, font=font)
            if (bbox[2] - bbox[0]) <= max_width:
                current_line = candidate
            else:
                if current_line:
                    lines.append(current_line)
                current_line = word
                wb = draw.textbbox((0, 0), word, font=font)
                if (wb[2] - wb[0]) > max_width:
                    raise ValueError(f"Word cannot fit: {word}")

        if current_line:
            lines.append(current_line)

        line_height = font_size + 7
        if len(lines) * line_height <= max_height:
            return font, lines, line_height

    raise ValueError("Poster text cannot fit inside card.")


# ==========================================================
# CREATE EDITORIAL MAUKSH POSTER
# ==========================================================

def create_poster(report):
    horoscopes = report["horoscopes"]
    daily_number = report["universal_day"]

    base = Image.new("RGB", (WIDTH, HEIGHT), BG_DARK)
    draw = ImageDraw.Draw(base)

    for y in range(HEIGHT):
        t = y / (HEIGHT - 1)
        r = int(BG_DARK[0] * (1 - t) + BG_BROWN[0] * t)
        g = int(BG_DARK[1] * (1 - t) + BG_BROWN[1] * t)
        b = int(BG_DARK[2] * (1 - t) + BG_BROWN[2] * t)
        draw.line([(0, y), (WIDTH, y)], fill=(r, g, b))

    glow = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    gdraw = ImageDraw.Draw(glow)
    gdraw.ellipse((140, -140, WIDTH - 140, 360), fill=(242, 176, 42, 48))
    glow = glow.filter(ImageFilter.GaussianBlur(75))
    image = Image.alpha_composite(base.convert("RGBA"), glow).convert("RGB")
    draw = ImageDraw.Draw(image)

    draw.rounded_rectangle(
        (26, 26, WIDTH - 26, HEIGHT - 26),
        radius=28,
        outline=AMBER,
        width=2,
    )

    pill_w, pill_h = 230, 38
    pill_x = (WIDTH - pill_w) // 2
    draw.rounded_rectangle(
        (pill_x, 54, pill_x + pill_w, 54 + pill_h),
        radius=19,
        fill=AMBER,
    )
    draw.text(
        (WIDTH // 2, 73),
        "MAUKSH.COM",
        font=get_font(17, True),
        fill=INK_DARK,
        anchor="mm",
    )

    draw.text(
        (WIDTH // 2, 134),
        "DAILY MULANK ENERGY",
        font=get_font(50, True),
        fill=IVORY,
        anchor="mt",
    )

    draw.text(
        (WIDTH // 2, 198),
        f"{DATE_TEXT.upper()}  •  UNIVERSAL DAY {daily_number}",
        font=get_font(20, True),
        fill=AMBER,
        anchor="mt",
    )

    draw.line(
        (WIDTH // 2 - 140, 238, WIDTH // 2 + 140, 238),
        fill=ORANGE,
        width=3,
    )

    margin_x = 48
    gap_x = 16
    card_w = (WIDTH - 2 * margin_x - 2 * gap_x) // 3

    top = 264
    gap_y = 16
    card_h = 296

    meta_map = {m: (dates, ruler) for m, dates, ruler in MULANKS}

    for index, item in enumerate(horoscopes):
        col = index % 3
        row = index // 3

        x = margin_x + col * (card_w + gap_x)
        y = top + row * (card_h + gap_y)

        draw.rounded_rectangle(
            (x + 3, y + 5, x + card_w + 3, y + card_h + 5),
            radius=20,
            fill=(18, 10, 3),
        )

        draw.rounded_rectangle(
            (x, y, x + card_w, y + card_h),
            radius=20,
            fill=IVORY,
            outline=CARD_BORDER,
            width=2,
        )

        draw.rounded_rectangle(
            (x + 18, y + 12, x + card_w - 18, y + 18),
            radius=3,
            fill=ORANGE if (index % 2 == 0) else AMBER,
        )

        mulank = item["mulank"]
        birth_dates, ruler = meta_map[mulank]

        draw.text(
            (x + card_w // 2, y + 44),
            f"MULANK {mulank}  ·  {ruler.upper()}",
            font=get_font(19, True),
            fill=INK_DARK,
            anchor="mm",
        )

        draw.text(
            (x + card_w // 2, y + 70),
            f"Born on {birth_dates}",
            font=get_font(12, True),
            fill=INK_MUTED,
            anchor="mm",
        )

        font, lines, line_height = fit_horoscope_text(
            draw,
            item["poster_text"],
            card_w - 36,
            card_h - 116,
        )

        yy = y + 96
        for line in lines:
            draw.text((x + 18, yy), line, font=font, fill=INK_DARK)
            yy += line_height

    draw.text(
        (WIDTH // 2, 1254),
        "mauksh.com  •  @astrologershivambansal",
        font=get_font(24, True),
        fill=AMBER,
        anchor="mt",
    )

    draw.text(
        (WIDTH // 2, 1290),
        "Numerology is guidance, not certainty.",
        font=get_font(15, False),
        fill=TEXT_LIGHT,
        anchor="mt",
    )

    image.save(OUTPUT_PATH, "JPEG", quality=95, optimize=True)
    print("Poster created:", OUTPUT_PATH)
    return OUTPUT_PATH


# ==========================================================
# SAVE FULL DAILY REPORT
# ==========================================================

def save_daily_report(report):
    output_dir = Path("reports")
    output_dir.mkdir(exist_ok=True)
    filename = output_dir / f"{DATE_KEY}.md"
    meta_map = {m: (dates, ruler) for m, dates, ruler in MULANKS}

    lines = [
        "# MAUKSH DAILY MULANK ENERGY REPORT",
        "",
        f"**Date:** {DATE_TEXT}",
        f"**Universal Day Number:** {report['universal_day']}",
        "",
        "## Universal Energy",
        "",
        report["daily_theme"],
        "",
        report["universal_energy"],
        "",
        f"**Collective opportunity:** {report['collective_opportunity']}",
        "",
        f"**Collective caution:** {report['collective_caution']}",
        "",
    ]

    for item in report["horoscopes"]:
        n = item["mulank"]
        dates_str, ruler = meta_map[n]
        lines.extend([
            f"## Mulank {n} ({ruler})",
            "",
            f"**Born on:** {dates_str}",
            "",
            f"**Overall energy:** {item['overall_energy']}",
            "",
            f"**Poster reading:** {item['poster_text']}",
            "",
            f"**Career and business:** {item['career_business']}",
            "",
            f"**Money:** {item['money']}",
            "",
            f"**Relationships:** {item['relationships']}",
            "",
            f"**Opportunities:** {item['opportunities']}",
            "",
            f"**Caution:** {item['caution']}",
            "",
            f"**Focus:** {item['focus']}",
            "",
            f"**Practical advice:** {item['practical_advice']}",
            "",
            f"**Social post:** {item['thread_text']}",
            "",
        ])

    filename.write_text("\n".join(lines), encoding="utf-8")
    print("Full report saved:", filename)
    return filename


# ==========================================================
# BUFFER GRAPHQL HELPER
# ==========================================================

def _buffer_endpoint():
    # Built via chr() / split so Markdown linkifiers cannot rewrite the URL
    return "https://" + "api.buffer.com"


def buffer_graphql(access_token, query, variables=None):
    response = requests.post(
        _buffer_endpoint(),
        headers={
            "Authorization": "Bearer " + access_token,
            "Content-Type": "application/json",
        },
        json={
            "query": query,
            "variables": variables or {},
        },
        timeout=60,
    )

    response.raise_for_status()
    result = response.json()

    if result.get("errors"):
        raise RuntimeError(
            "Buffer API error: " + json.dumps(result["errors"])
        )

    return result.get("data", {})


# ==========================================================
# FIND BUFFER CHANNEL
# ==========================================================

def get_channel_id(access_token, service, platform_name):
    organizations_query = """
    query GetOrganizations {
      account {
        organizations {
          id
          name
        }
      }
    }
    """

    data = buffer_graphql(access_token, organizations_query)
    organizations = data.get("account", {}).get("organizations", [])
    matching_channels = []

    for organization in organizations:
        channels_query = """
        query GetChannels($organizationId: OrganizationId!) {
          channels(input: { organizationId: $organizationId }) {
            id
            name
            service
          }
        }
        """

        channel_data = buffer_graphql(
            access_token,
            channels_query,
            {"organizationId": organization["id"]},
        )

        for channel in channel_data.get("channels", []):
            if str(channel.get("service", "")).lower() == service.lower():
                matching_channels.append(channel)

    if len(matching_channels) != 1:
        raise RuntimeError(
            f"Expected exactly one {platform_name} channel; "
            f"found {len(matching_channels)}."
        )

    channel = matching_channels[0]
    print(f"Selected {platform_name}:", channel.get("name", platform_name))
    return channel["id"]


def get_instagram_channel_id():
    return get_channel_id(os.environ["BUFFER_ACCESS_TOKEN"], "instagram", "Instagram")


def get_facebook_channel_id():
    return get_channel_id(os.environ["BUFFER_FACEBOOK_ACCESS_TOKEN"], "facebook", "Facebook")


def get_x_channel_id():
    return get_channel_id(os.environ["BUFFER_X_ACCESS_TOKEN"], "twitter", "X")


def get_threads_channel_id():
    return get_channel_id(os.environ["BUFFER_API_KEY"], "threads", "Threads")


# ==========================================================
# UPLOAD IMAGE TO PICRD
# ==========================================================

def upload_to_picrd(image_path):
    api_key = os.environ.get("PIC")
    if not api_key:
        raise RuntimeError("PIC secret is missing.")

    raw_url = str(PICRD_UPLOAD_URL or "").strip()
    match = re.search(r"https?://[^\s\]\)]+", raw_url)
    upload_url = match.group(0) if match else ("https://" + "[picrd.com/api/upload](https://picrd.com/api/upload)")

    with open(image_path, "rb") as file:
        response = requests.post(
            upload_url,
            headers={"Authorization": f"Bearer {api_key}"},
            files={"file": ("mauksh_daily_mulank.jpg", file, "image/jpeg")},
            data={"ttl": "24h"},
            timeout=120,
        )

    response.raise_for_status()

    try:
        result = response.json()
    except ValueError as exc:
        raise RuntimeError(
            "Picrd returned non-JSON data: " + response.text[:500]
        ) from exc

    image_url = result.get("raw_url")
    if not image_url:
        raise RuntimeError("Picrd did not return raw_url: " + json.dumps(result))
    if not image_url.startswith("https://"):
        raise RuntimeError("Image host returned an invalid HTTPS URL.")

    print("Image uploaded successfully.")
    print("Direct image URL:", image_url)
    return image_url, None


# ==========================================================
# CREATE BUFFER POST
# ==========================================================

def create_buffer_post(access_token, channel_id, text, metadata, assets=None):
    mutation = """
    mutation CreatePost($input: CreatePostInput!) {
      createPost(input: $input) {
        ... on PostActionSuccess {
          post {
            id
            text
            status
            dueAt
          }
        }
        ... on MutationError {
          message
        }
      }
    }
    """

    post_input = {
        "text": text,
        "channelId": channel_id,
        "schedulingType": "automatic",
        "mode": "shareNow",
        "metadata": metadata,
    }

    if assets is not None:
        post_input["assets"] = assets

    data = buffer_graphql(access_token, mutation, {"input": post_input})
    result = data.get("createPost", {})

    if result.get("message"):
        raise RuntimeError(result["message"])

    post = result.get("post")
    if not post or not post.get("id"):
        raise RuntimeError("Buffer did not return a post ID: " + json.dumps(data))

    print("Buffer post ID:", post["id"])
    print("Initial status:", post.get("status"))
    return post


# ==========================================================
# INSTAGRAM & FACEBOOK
# ==========================================================

def publish_to_instagram(image_url):
    token = os.environ["BUFFER_ACCESS_TOKEN"]
    channel_id = get_instagram_channel_id()

    caption = (
        f"MAUKSH DAILY ENERGY | {DATE_TEXT}\n\n"
        "What does today's numerological energy mean "
        "for your Mulank?\n\n"
        "Find your Mulank from your birth date and explore "
        "your daily guidance.\n\n"
        "Save this report for later.\n\n"
        "#Mauksh #Mulank #Numerology #DailyNumerology"
    )

    return create_buffer_post(
        token,
        channel_id,
        caption,
        {"instagram": {"type": "post", "shouldShareToFeed": True}},
        [{"image": {"url": image_url}}],
    )


def publish_to_facebook(image_url):
    token = os.environ["BUFFER_FACEBOOK_ACCESS_TOKEN"]
    channel_id = get_facebook_channel_id()

    caption = (
        f"MAUKSH DAILY MULANK ENERGY | {DATE_TEXT}\n\n"
        "Explore today's numerological energy for all "
        "nine Mulanks.\n\n"
        "Find your Mulank from your birth date and read "
        "your daily guidance.\n\n"
        "#Mauksh #Mulank #Numerology #DailyNumerology"
    )

    return create_buffer_post(
        token,
        channel_id,
        caption,
        {"facebook": {"type": "post"}},
        [{"image": {"url": image_url}}],
    )


# ==========================================================
# THREADS
# ==========================================================

def create_thread_items(report, platform):
    meta_map = {m: dates for m, dates, _ in MULANKS}
    thread_posts = []

    for item in report["horoscopes"]:
        mulank = item["mulank"]
        birth_dates = meta_map[mulank]
        post_text = (
            f"Mulank {mulank} | Born on {birth_dates}\n\n"
            f"{item['thread_text']}"
        )
        thread_posts.append({"text": post_text})

    first = report["horoscopes"][0]
    thread_posts[0]["text"] = (
        f"MAUKSH DAILY ENERGY\n"
        f"{DATE_TEXT}\n"
        f"Universal Day {report['universal_day']}\n\n"
        f"Mulank 1 | Born on {meta_map[1]}\n"
        f"{first['thread_text']}"
    )
    thread_posts[-1]["text"] += "\n\nNumerology is guidance, not certainty."

    for index, post in enumerate(thread_posts):
        limit = 280 if platform == "x" else 500
        if len(post["text"]) > limit:
            raise ValueError(
                f"{platform} post {index + 1} exceeds "
                f"{limit} characters: {len(post['text'])}"
            )

    return thread_posts


def publish_to_x(report):
    token = os.environ["BUFFER_X_ACCESS_TOKEN"]
    channel_id = get_x_channel_id()
    thread_posts = create_thread_items(report, "x")

    print("\n========== X THREAD ==========\n")
    for index, item in enumerate(thread_posts):
        print(f"X [{index + 1}/9] {len(item['text'])} characters")

    return create_buffer_post(
        token,
        channel_id,
        thread_posts[0]["text"],
        {"twitter": {"thread": thread_posts}},
    )


def publish_to_threads(report):
    token = os.environ["BUFFER_API_KEY"]
    channel_id = get_threads_channel_id()
    thread_posts = create_thread_items(report, "threads")

    print("\n======= THREADS THREAD =======\n")
    for index, item in enumerate(thread_posts):
        print(f"Threads [{index + 1}/9] {len(item['text'])} characters")

    return create_buffer_post(
        token,
        channel_id,
        thread_posts[0]["text"],
        {"threads": {"thread": thread_posts}},
    )


# ==========================================================
# WAIT & SAFE PUBLISH
# ==========================================================

def wait_until_published(post_id, access_token, platform_name, timeout_seconds=900):
    query = """
    query GetPost($id: PostId!) {
      post(input: { id: $id }) {
        id
        status
        sentAt
      }
    }
    """

    deadline = time.time() + timeout_seconds
    while time.time() < deadline:
        data = buffer_graphql(access_token, query, {"id": post_id})
        post = data.get("post")
        if post:
            status = str(post.get("status", "")).lower()
            print(f"{platform_name} status: {status}")
            if status == "sent" or post.get("sentAt"):
                return True
            if status in ("error", "failed"):
                return False
        time.sleep(20)
    return False


def publish_and_confirm(platform_name, publish_function, access_token):
    try:
        post = publish_function()
        confirmed = wait_until_published(post["id"], access_token, platform_name)
        if confirmed:
            print(f"{platform_name}: publication confirmed.")
        else:
            print(
                f"{platform_name}: publication not confirmed. "
                "Check Buffer before retrying."
            )
        return confirmed
    except Exception as exc:
        print(f"{platform_name} failed: {type(exc).__name__}: {exc}")
        return False


# ==========================================================
# MAIN
# ==========================================================

def main():
    print("=" * 55)
    print("MAUKSH DAILY MULANK ENERGY")
    print(DATE_TEXT)
    print("=" * 55)

    report = generate_energy_report()

    print("\nUniversal Day:", report["universal_day"])
    print("Daily Theme:", report["daily_theme"])

    for item in report["horoscopes"]:
        print(f"Mulank {item['mulank']}: {item['poster_text']}")

    save_daily_report(report)
    image_path = create_poster(report)

    if PREVIEW_ONLY:
        print("\nPREVIEW MODE ENABLED.")
        print("No social media publishing will occur.")
        print("Generated image:", image_path)
        return

    print("\n========== IMAGE UPLOAD ==========")
    image_url, _ = upload_to_picrd(image_path)

    print("\n========== INSTAGRAM ==========")
    publish_and_confirm(
        "Instagram",
        lambda: publish_to_instagram(image_url),
        os.environ["BUFFER_ACCESS_TOKEN"],
    )

    print("\n========== FACEBOOK ==========")
    publish_and_confirm(
        "Facebook",
        lambda: publish_to_facebook(image_url),
        os.environ["BUFFER_FACEBOOK_ACCESS_TOKEN"],
    )

    print("\n========== X ==========")
    publish_and_confirm(
        "X",
        lambda: publish_to_x(report),
        os.environ["BUFFER_X_ACCESS_TOKEN"],
    )

    print("\n========== THREADS ==========")
    publish_and_confirm(
        "Threads",
        lambda: publish_to_threads(report),
        os.environ["BUFFER_API_KEY"],
    )

    print("\n" + "=" * 55)
    print("MAUKSH DAILY ENERGY WORKFLOW FINISHED")
    print("Instagram: Image post")
    print("Facebook: Image post")
    print("X: Nine-part thread")
    print("Threads: Nine-part thread")
    print("Detailed report: Saved in reports/")
    print("=" * 55)


if __name__ == "__main__":
    main()

