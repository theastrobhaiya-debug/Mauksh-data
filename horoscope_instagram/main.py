import json
import os
import re
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import requests
from openai import OpenAI
from PIL import Image, ImageDraw, ImageFilter, ImageFont


# ==================================================
# MAUKSH DAILY HOROSCOPE
# ==================================================

TZ = ZoneInfo("Asia/Kolkata")
TODAY = datetime.now(TZ)

WIDTH, HEIGHT = 1080, 1350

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

OUTPUT_PATH = "/tmp/mauksh_daily_horoscope.jpg"
HISTORY_PATH = os.getenv(
    "HOROSCOPE_HISTORY_PATH",
    "/tmp/mauksh_horoscope_history.json",
)

SIGNS = [
    ("ARIES", "21 MAR – 19 APR", "♈"),
    ("TAURUS", "20 APR – 20 MAY", "♉"),
    ("GEMINI", "21 MAY – 20 JUN", "♊"),
    ("CANCER", "21 JUN – 22 JUL", "♋"),
    ("LEO", "23 JUL – 22 AUG", "♌"),
    ("VIRGO", "23 AUG – 22 SEP", "♍"),
    ("LIBRA", "23 SEP – 22 OCT", "♎"),
    ("SCORPIO", "23 OCT – 21 NOV", "♏"),
    ("SAGITTARIUS", "22 NOV – 21 DEC", "♐"),
    ("CAPRICORN", "22 DEC – 19 JAN", "♑"),
    ("AQUARIUS", "20 JAN – 18 FEB", "♒"),
    ("PISCES", "19 FEB – 20 MAR", "♓"),
]

FOCUS_ROTATION = [
    "money and spending",
    "clear conversations",
    "work priorities",
    "family and home",
    "boundaries and rest",
    "finishing one task",
    "honest feedback",
    "calm decision-making",
]


# ==================================================
# FONTS
# ==================================================

def get_font(size, bold=False):
    candidates = [
        "/usr/share/fonts/truetype/dejavu/"
        + ("DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"),
        "/usr/share/fonts/truetype/liberation2/"
        + (
            "LiberationSans-Bold.ttf"
            if bold else "LiberationSans-Regular.ttf"
        ),
    ]

    for path in candidates:
        if os.path.exists(path):
            return ImageFont.truetype(path, size)

    return ImageFont.load_default()


# ==================================================
# HISTORY & ANTI-REPETITION HELPERS
# ==================================================

def load_recent_horoscopes(max_days=3):
    if not os.path.exists(HISTORY_PATH):
        return {}
    try:
        with open(HISTORY_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return {}

    if not isinstance(data, dict):
        return {}

    dates = sorted(data.keys(), reverse=True)[:max_days]
    recent = {sign: [] for sign, _, _ in SIGNS}
    for d in dates:
        day_map = data.get(d, {})
        if isinstance(day_map, dict):
            for sign, _, _ in SIGNS:
                line = day_map.get(sign)
                if isinstance(line, str) and line.strip():
                    recent[sign].append((d, line.strip()))
    return recent


def save_horoscope_history(date_key, horoscopes):
    data = {}
    if os.path.exists(HISTORY_PATH):
        try:
            with open(HISTORY_PATH, "r", encoding="utf-8") as f:
                loaded = json.load(f)
                if isinstance(loaded, dict):
                    data = loaded
        except Exception:
            data = {}

    data[date_key] = {item["sign"]: item["text"] for item in horoscopes}
    # Keep only the most recent 14 days
    for old_key in sorted(data.keys())[:-14]:
        del data[old_key]

    with open(HISTORY_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def _tokens(text):
    return set(re.findall(r"[a-z0-9]+", text.lower()))


def jaccard_similarity(a, b):
    ta, tb = _tokens(a), _tokens(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


# ==================================================
# GENERATE 12 VEDIC HOROSCOPES
# ==================================================

def generate_horoscopes():
    client = OpenAI(api_key=os.environ["OPENAI_API_KEY"])
    date_key = TODAY.strftime("%Y-%m-%d")
    date_text = TODAY.strftime("%d %B %Y")
    day_of_year = TODAY.timetuple().tm_yday
    sign_names = [sign for sign, _, _ in SIGNS]

    recent = load_recent_horoscopes(max_days=3)
    avoid_lines = []
    for idx, (sign, _, _) in enumerate(SIGNS):
        focus = FOCUS_ROTATION[(day_of_year + idx) % len(FOCUS_ROTATION)]
        prev_texts = [t for _, t in recent.get(sign, [])]
        prev_summary = " | ".join(prev_texts) if prev_texts else "none"
        avoid_lines.append(
            f"- {sign}: Today's angle = {focus}. Avoid repeating: {prev_summary}"
        )

    avoid_block = "\n".join(avoid_lines)

    prompt = f"""
You are writing plain, grounded daily guidance for Mauksh.

DATE: {date_text}
SYSTEM: Vedic sidereal framing (interpretive only, no fake transits).

Write one simple, easy-to-understand daily line for each of the 12 signs.

SIMPLICITY & ACCURACY RULES:
- Use everyday, plain English a busy reader gets in 3 seconds.
- No jargon, no poetic filler, no vague clichés ("universe", "align", "cosmic", "tap into").
- Do not invent planetary positions, degrees, nakshatras, retrogrades, or conjunctions.
- Do not name planets in the published text.
- Frame as practical guidance, never guaranteed outcomes or fear.
- English only. No Hindi, Hinglish, emojis, hashtags, or Markdown.
- Exactly 15–19 words per sign.
- Must be one or two complete sentences ending with a period.

ANTI-REPETITION (CRITICAL):
- Do not reuse openings, verbs, or phrasing from recent days below.
- Give every sign a different action to take today.

PER-SIGN FOCUS & RECENT LINES TO AVOID:
{avoid_block}

Return ONLY valid JSON with signs in this exact order:
{json.dumps(sign_names)}

{{
  "horoscopes": [
    {{"sign": "ARIES", "text": "Plain complete guidance."}}
  ]
}}
"""

    last_error = None
    for attempt in range(1, 4):
        response = client.responses.create(
            model=os.getenv("OPENAI_MODEL", "gpt-6.1-terra"),
            input=prompt,
        )

        raw = response.output_text.strip()
        if raw.startswith("```"):
            raw = raw.split("\n", 1)[1].rsplit("```", 1)[0].strip()

        try:
            data = json.loads(raw)
            horoscopes = data.get("horoscopes", [])
            if not isinstance(horoscopes, list) or len(horoscopes) != 12:
                raise ValueError("Expected exactly 12 horoscopes.")

            validated = []
            seen_openers = set()

            for index, item in enumerate(horoscopes):
                expected_sign = SIGNS[index][0]
                if not isinstance(item, dict):
                    raise ValueError("Invalid horoscope entry.")
                if str(item.get("sign", "")).upper() != expected_sign:
                    raise ValueError(f"Expected {expected_sign} at {index + 1}.")

                text = re.sub(r"\s+", " ", str(item.get("text", "")).strip())
                words = text.split()
                if not 15 <= len(words) <= 19:
                    raise ValueError(
                        f"{expected_sign} has {len(words)} words; expected 15–19."
                    )
                if not text.endswith((".", "!", "?")):
                    raise ValueError(f"{expected_sign} lacks sentence ending.")

                opener = " ".join(w.lower() for w in words[:3])
                if opener in seen_openers:
                    raise ValueError(f"Repeated opener across signs: {opener}")
                seen_openers.add(opener)

                for prev_date, prev_text in recent.get(expected_sign, []):
                    sim = jaccard_similarity(text, prev_text)
                    if sim >= 0.45:
                        raise ValueError(
                            f"{expected_sign} too close to {prev_date} ({sim:.2f})."
                        )

                validated.append({"sign": expected_sign, "text": text})

            save_horoscope_history(date_key, validated)
            print(f"Generated and validated 12 horoscopes for {date_text} (attempt {attempt}).")
            return validated

        except Exception as exc:
            last_error = exc
            print(f"Attempt {attempt} failed validation: {exc}")

    raise RuntimeError(f"Failed to generate distinct horoscopes: {last_error}")


# ==================================================
# FIT COMPLETE TEXT INSIDE A CARD
# ==================================================

def fit_horoscope_text(draw, text, max_width, max_height):
    """
    Reduce font size until the complete text fits without truncation.
    """
    for font_size in (17, 16, 15, 14, 13):
        font = get_font(font_size, bold=False)
        words = text.split()
        lines = []
        current = ""

        for word in words:
            candidate = f"{current} {word}".strip()
            bbox = draw.textbbox((0, 0), candidate, font=font)
            if (bbox[2] - bbox[0]) <= max_width:
                current = candidate
            else:
                if current:
                    lines.append(current)
                current = word
                wb = draw.textbbox((0, 0), word, font=font)
                if (wb[2] - wb[0]) > max_width:
                    raise ValueError(f"Word cannot fit inside card: {word}")

        if current:
            lines.append(current)

        line_height = font_size + 7
        if len(lines) * line_height <= max_height:
            return font, lines, line_height

    raise ValueError("Complete horoscope cannot fit inside its card.")


# ==================================================
# CREATE EDITORIAL MAUKSH POSTER
# ==================================================

def create_poster(horoscopes):
    # Subtle vertical gradient from earthy dark brown to warm umber
    base = Image.new("RGB", (WIDTH, HEIGHT), BG_DARK)
    draw = ImageDraw.Draw(base)

    for y in range(HEIGHT):
        t = y / (HEIGHT - 1)
        r = int(BG_DARK[0] * (1 - t) + BG_BROWN[0] * t)
        g = int(BG_DARK[1] * (1 - t) + BG_BROWN[1] * t)
        b = int(BG_DARK[2] * (1 - t) + BG_BROWN[2] * t)
        draw.line([(0, y), (WIDTH, y)], fill=(r, g, b))

    # Soft amber glow behind the header
    glow = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    gdraw = ImageDraw.Draw(glow)
    gdraw.ellipse((140, -140, WIDTH - 140, 360), fill=(242, 176, 42, 48))
    glow = glow.filter(ImageFilter.GaussianBlur(75))
    image = Image.alpha_composite(base.convert("RGBA"), glow).convert("RGB")
    draw = ImageDraw.Draw(image)

    # Outer gold frame
    draw.rounded_rectangle(
        (26, 26, WIDTH - 26, HEIGHT - 26),
        radius=28,
        outline=AMBER,
        width=2,
    )

    # Header pill + title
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
        "DAILY HOROSCOPE",
        font=get_font(52, True),
        fill=IVORY,
        anchor="mt",
    )

    draw.text(
        (WIDTH // 2, 198),
        f"{TODAY.strftime('%d %B %Y').upper()}  •  SIMPLE GUIDANCE",
        font=get_font(20, True),
        fill=AMBER,
        anchor="mt",
    )

    # Accent divider
    draw.line(
        (WIDTH // 2 - 140, 238, WIDTH // 2 + 140, 238),
        fill=ORANGE,
        width=3,
    )

    # 3x4 Ivory Cards
    margin_x = 48
    gap_x = 16
    card_w = (WIDTH - 2 * margin_x - 2 * gap_x) // 3

    top = 262
    gap_y = 14
    card_h = 224

    for index, item in enumerate(horoscopes):
        col = index % 3
        row = index // 3

        x = margin_x + col * (card_w + gap_x)
        y = top + row * (card_h + gap_y)

        # Subtle drop shadow
        draw.rounded_rectangle(
            (x + 3, y + 5, x + card_w + 3, y + card_h + 5),
            radius=20,
            fill=(18, 10, 3),
        )

        # Card surface
        draw.rounded_rectangle(
            (x, y, x + card_w, y + card_h),
            radius=20,
            fill=IVORY,
            outline=CARD_BORDER,
            width=2,
        )

        # Top amber accent bar inside card
        draw.rounded_rectangle(
            (x + 18, y + 12, x + card_w - 18, y + 18),
            radius=3,
            fill=ORANGE if (index % 2 == 0) else AMBER,
        )

        sign, date_range, glyph = SIGNS[index]

        draw.text(
            (x + card_w // 2, y + 44),
            f"{glyph}  {sign}",
            font=get_font(21, True),
            fill=INK_DARK,
            anchor="mm",
        )

        draw.text(
            (x + card_w // 2, y + 70),
            date_range,
            font=get_font(12, True),
            fill=INK_MUTED,
            anchor="mm",
        )

        font, lines, line_height = fit_horoscope_text(
            draw=draw,
            text=item["text"],
            max_width=card_w - 36,
            max_height=card_h - 104,
        )

        yy = y + 92
        for line in lines:
            draw.text(
                (x + 18, yy),
                line,
                font=font,
                fill=INK_DARK,
            )
            yy += line_height

    # Footer
    draw.text(
        (WIDTH // 2, 1254),
        "mauksh.com  •  @astrologershivambansal",
        font=get_font(24, True),
        fill=AMBER,
        anchor="mt",
    )
    draw.text(
        (WIDTH // 2, 1290),
        "Reflective guidance only — choose what fits your day.",
        font=get_font(15, False),
        fill=TEXT_LIGHT,
        anchor="mt",
    )

    image.save(OUTPUT_PATH, "JPEG", quality=95, optimize=True)
    print("Poster created:", OUTPUT_PATH)
    return OUTPUT_PATH


# ==================================================
# BUFFER GRAPHQL
# ==================================================

def buffer_graphql(access_token, query, variables=None):
    response = requests.post(
        "https://api.buffer.com",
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


# ==================================================
# FIND BUFFER CHANNEL
# ==================================================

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
            f"found {len(matching_channels)}. No post was created."
        )

    channel = matching_channels[0]
    print(f"Selected {platform_name} channel:", channel.get("name", platform_name))
    return channel["id"]


def get_instagram_channel_id():
    return get_channel_id(os.environ["BUFFER_ACCESS_TOKEN"], "instagram", "Instagram")


def get_facebook_channel_id():
    return get_channel_id(os.environ["BUFFER_FACEBOOK_ACCESS_TOKEN"], "facebook", "Facebook")


def get_x_channel_id():
    return get_channel_id(os.environ["BUFFER_X_ACCESS_TOKEN"], "twitter", "X")


def get_threads_channel_id():
    return get_channel_id(os.environ["BUFFER_API_KEY"], "threads", "Threads")


# ==================================================
# UPLOAD TO PICRD
# ==================================================

def upload_to_picrd(image_path):
    api_key = os.environ.get("PIC")
    if not api_key:
        raise RuntimeError("PIC secret is missing.")

    with open(image_path, "rb") as file:
        response = requests.post(
            "https://picrd.com/api/upload",
            headers={"Authorization": f"Bearer {api_key}"},
            files={"file": ("mauksh_daily_horoscope.jpg", file, "image/jpeg")},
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

    print("Image uploaded successfully to Picrd.")
    print("Image URL:", image_url)
    return image_url, None


# ==================================================
# BUFFER CREATE POST HELPER
# ==================================================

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


# ==================================================
# SOCIAL PUBLISHERS
# ==================================================

def publish_to_instagram(image_url):
    token = os.environ["BUFFER_ACCESS_TOKEN"]
    channel_id = get_instagram_channel_id()
    caption = (
        f"Daily Horoscope for {TODAY.strftime('%d %B %Y')}\n\n"
        "Simple guidance for today. Keep what helps and leave the rest.\n\n"
        "#Mauksh #DailyHoroscope #ZodiacSigns #SelfGrowth"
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
        f"Daily Horoscope for {TODAY.strftime('%d %B %Y')}\n\n"
        "Simple guidance for today. Keep what helps and leave the rest.\n\n"
        "#Mauksh #DailyHoroscope #ZodiacSigns #SelfGrowth"
    )
    return create_buffer_post(
        token,
        channel_id,
        caption,
        {"facebook": {"type": "post"}},
        [{"image": {"url": image_url}}],
    )


ZODIAC_SYMBOLS = {sign: glyph for sign, _, glyph in SIGNS}


def create_thread_items(horoscopes, platform):
    thread_posts = []
    for index, item in enumerate(horoscopes):
        sign = item["sign"]
        symbol = ZODIAC_SYMBOLS[sign]
        if index == 0:
            post_text = (
                f"Daily Horoscope for {TODAY.strftime('%d %B %Y')}\n\n"
                f"{symbol} {sign.title()}\n\n{item['text']}"
            )
        else:
            post_text = f"{symbol} {sign.title()}\n\n{item['text']}"
        thread_posts.append({"text": post_text})

    thread_posts[-1]["text"] += (
        "\n\nReflective guidance only.\n\n#Mauksh #DailyHoroscope"
    )

    if platform == "x":
        for index, post in enumerate(thread_posts):
            if len(post["text"]) > 280:
                if index == 11:
                    post["text"] = (
                        f"{ZODIAC_SYMBOLS['PISCES']} Pisces\n\n"
                        f"{horoscopes[-1]['text']}\n\n#Mauksh #DailyHoroscope"
                    )
                if len(post["text"]) > 280:
                    raise ValueError(f"X post {index + 1} exceeds 280 characters.")

    return thread_posts


def publish_to_x(horoscopes):
    token = os.environ["BUFFER_X_ACCESS_TOKEN"]
    channel_id = get_x_channel_id()
    thread_posts = create_thread_items(horoscopes, "x")
    return create_buffer_post(
        token,
        channel_id,
        thread_posts[0]["text"],
        {"twitter": {"thread": thread_posts}},
    )


def publish_to_threads(horoscopes):
    token = os.environ["BUFFER_API_KEY"]
    channel_id = get_threads_channel_id()
    thread_posts = create_thread_items(horoscopes, "threads")
    return create_buffer_post(
        token,
        channel_id,
        thread_posts[0]["text"],
        {"threads": {"thread": thread_posts}},
    )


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


# ==================================================
# MAIN
# ==================================================

def main():
    print("==================================")
    print("Starting Mauksh Daily Horoscope")
    print(TODAY.strftime("%d %B %Y"))
    print("==================================")

    horoscopes = generate_horoscopes()
    image_path = create_poster(horoscopes)

    if os.getenv("PREVIEW_ONLY", "false").lower() == "true":
        print("Preview mode enabled. No social posts will be created.")
        return

    print("\n======= IMAGE UPLOAD ========\n")
    image_url, _ = upload_to_picrd(image_path)

    for label, fn, token_env in [
        ("Instagram", lambda: publish_to_instagram(image_url), "BUFFER_ACCESS_TOKEN"),
        ("Facebook", lambda: publish_to_facebook(image_url), "BUFFER_FACEBOOK_ACCESS_TOKEN"),
        ("X", lambda: publish_to_x(horoscopes), "BUFFER_X_ACCESS_TOKEN"),
        ("Threads", lambda: publish_to_threads(horoscopes), "BUFFER_API_KEY"),
    ]:
        print(f"\n========== {label.upper()} ==========\n")
        try:
            post = fn()
            published = wait_until_published(post["id"], os.environ[token_env], label)
            print(f"{label} publication confirmed." if published else f"{label} publication not confirmed.")
        except Exception as exc:
            print(f"{label} failed:", type(exc).__name__, str(exc))

    print("\nMauksh horoscope workflow finished.")


if __name__ == "__main__":
    main()