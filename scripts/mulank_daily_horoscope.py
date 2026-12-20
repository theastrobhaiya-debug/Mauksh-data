import json
import os
import re
import time
from datetime import datetime
from zoneinfo import ZoneInfo
from pathlib import Path

import requests
from openai import OpenAI
from PIL import Image, ImageDraw, ImageFont


# ==========================================================
# MAUKSH DAILY MULANK ENERGY REPORT
# ==========================================================

TZ = ZoneInfo("Asia/Kolkata")
TODAY = datetime.now(TZ)
DATE_TEXT = TODAY.strftime("%d %B %Y")

WIDTH, HEIGHT = 1080, 1350
OUTPUT_PATH = "/tmp/mauksh_daily_mulank.jpg"

GOLD = (255, 210, 70)
DARK = (45, 29, 8)
CARD = (255, 246, 215)
ACCENT = (218, 157, 22)

MODEL = os.getenv("OPENAI_MODEL", "gpt-5-mini")
PREVIEW_ONLY = os.getenv("PREVIEW_ONLY", "false").lower() == "true"

MULANKS = [
    (1, "1, 10, 19, 28"),
    (2, "2, 11, 20, 29"),
    (3, "3, 12, 21, 30"),
    (4, "4, 13, 22, 31"),
    (5, "5, 14, 23"),
    (6, "6, 15, 24"),
    (7, "7, 16, 25"),
    (8, "8, 17, 26"),
    (9, "9, 18, 27"),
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

    prompt = f"""
You are the lead Indian numerology researcher and editorial
writer for MAUKSH.

Create a professional DAILY MULANK ENERGY REPORT.

DATE: {DATE_TEXT}
UNIVERSAL DAY NUMBER: {daily_number}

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

These are traditional Indian numerology associations.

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

CORE OBJECTIVE:

Explain how the Universal Day Number interacts with
each individual Mulank.

Use traditional Indian numerology principles.

Do not simply describe the personality of each number.
Analyse the day's numerical vibration in relation
to the Mulank.

Create nine genuinely different readings.

FOR EACH MULANK GENERATE:

1. poster_text:
   - Exactly 18-20 words.
   - A concise daily energy reading.
   - Suitable for a social media poster.
   - Complete sentence.

2. overall_energy:
   - Explain the central theme of the day.

3. career_business:
   - Work, career, professional opportunities,
     business and communication.

4. money:
   - Financial discipline, spending, planning
     and practical money decisions.

5. relationships:
   - Emotional understanding, communication
     and personal relationships.

6. opportunities:
   - What the person should make use of today.

7. caution:
   - What needs patience or attention.
   - Never use fear-based language.

8. focus:
   - The most useful priority for the day.

9. practical_advice:
   - One actionable suggestion.

10. thread_text:
    - Combine career, money, relationships,
      opportunities and caution into a concise
      social-media reading.
    - Target 30-38 words.
    - Maximum 205 characters.
    - Make it meaningful, not generic.
    - It will be published as one post in an X
      and Threads sequence.

EDITORIAL RULES:

- English only.
- Warm, intelligent, practical and grounded.
- No guaranteed predictions.
- No fear, superstition-based threats or miracle claims.
- No fabricated planetary positions, transits,
  conjunctions, nakshatras or astronomical events.
- Do not claim that a person's destiny is fixed.
- Avoid repeated sentence structures.
- Avoid repeating the same central theme across Mulanks.
- Consider the relationship between the daily number
  and each Mulank.
- Do not put the numerical calculation inside
  the individual prediction.
- Do not use hashtags in individual readings.
- Avoid medical predictions.
- No Hindi or Hinglish.
- No Markdown inside JSON values.

IMPORTANT:

The poster reading and detailed reading must be
consistent with each other.

The X/Threads text must summarise the same
interpretation, not introduce a contradictory prediction.

Return exactly nine Mulanks in numerical order.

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

Include all nine entries.
"""

    for attempt in range(1, 4):

        print(f"Generating AI report: attempt {attempt}/3")

        response = client.responses.create(
            model=MODEL,
            input=prompt,
        )

        data = parse_json_response(response.output_text)

        if data.get("universal_day") != daily_number:
            raise ValueError("Incorrect Universal Day Number returned.")

        horoscopes = data.get("horoscopes", [])

        if not isinstance(horoscopes, list) or len(horoscopes) != 9:
            raise ValueError("Expected exactly nine Mulank readings.")

        valid = True

        for index, item in enumerate(horoscopes):

            expected = index + 1

            if not isinstance(item, dict):
                valid = False
                break

            if item.get("mulank") != expected:
                valid = False
                break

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

            if any(not str(item.get(k, "")).strip() for k in required):
                valid = False
                break

            poster_words = len(item["poster_text"].split())

            if not 18 <= poster_words <= 20:
                valid = False
                break

            if len(item["thread_text"]) > 205:
                valid = False
                break

            if not item["poster_text"].rstrip().endswith((".", "!", "?")):
                valid = False
                break

        if valid:
            print("Nine Mulank readings validated successfully.")
            return data

        print("Validation failed. Regenerating.")

    raise ValueError("Unable to generate a valid report after 3 attempts.")


# ==========================================================
# FIT TEXT INTO POSTER CARD
# ==========================================================

def fit_horoscope_text(draw, text, max_width, max_height):

    for font_size in (17, 16, 15, 14, 13, 12):

        font = get_font(font_size)
        words = text.split()

        lines = []
        current_line = ""

        for word in words:

            candidate = f"{current_line} {word}".strip()
            bbox = draw.textbbox((0, 0), candidate, font=font)

            if bbox[2] - bbox[0] <= max_width:
                current_line = candidate
            else:
                if current_line:
                    lines.append(current_line)

                current_line = word

                bbox = draw.textbbox((0, 0), word, font=font)

                if bbox[2] - bbox[0] > max_width:
                    raise ValueError(f"Word cannot fit: {word}")

        if current_line:
            lines.append(current_line)

        line_height = font_size + 7
        total_height = len(lines) * line_height

        if total_height <= max_height:
            return font, lines, line_height

    raise ValueError("Poster text cannot fit inside card.")


# ==========================================================
# CREATE GOLDEN MAUKSH POSTER
# ==========================================================

def create_poster(report):

    horoscopes = report["horoscopes"]

    image = Image.new("RGB", (WIDTH, HEIGHT), GOLD)
    draw = ImageDraw.Draw(image)

    draw.arc(
        (-180, -180, 250, 250),
        0, 270, fill=(232, 168, 30), width=5
    )

    draw.arc(
        (850, 1130, 1260, 1540),
        180, 360, fill=(232, 168, 30), width=5
    )

    draw.text(
        (WIDTH // 2, 22),
        "mauksh.com",
        font=get_font(43, True),
        fill=DARK,
        anchor="mt"
    )

    draw.text(
        (WIDTH // 2, 73),
        "SPIRITUALITY IS PERSONAL",
        font=get_font(17, True),
        fill=DARK,
        anchor="mt"
    )

    draw.text(
        (WIDTH // 2, 116),
        "MAUKSH DAILY ENERGY",
        font=get_font(43, True),
        fill=DARK,
        anchor="mt"
    )

    draw.text(
        (WIDTH // 2, 176),
        f"FOR {DATE_TEXT.upper()}",
        font=get_font(27, True),
        fill=DARK,
        anchor="mt"
    )

    daily_number = report["universal_day"]

    draw.text(
        (WIDTH // 2, 221),
        f"UNIVERSAL DAY {daily_number} | MULANK 1-9",
        font=get_font(17, True),
        fill=DARK,
        anchor="mt"
    )

    margin_x = 55
    gap_x = 14
    card_w = (WIDTH - 2 * margin_x - 2 * gap_x) // 3

    top = 270
    gap_y = 12
    card_h = 290

    for index, item in enumerate(horoscopes):

        col = index % 3
        row = index // 3

        x = margin_x + col * (card_w + gap_x)
        y = top + row * (card_h + gap_y)

        draw.rounded_rectangle(
            (x, y, x + card_w, y + card_h),
            radius=18,
            fill=CARD,
            outline=(255, 255, 255),
            width=2
        )

        mulank = item["mulank"]
        birth_dates = dict(MULANKS)[mulank]

        draw.text(
            (x + card_w // 2, y + 12),
            f"MULANK {mulank}",
            font=get_font(23, True),
            fill=DARK,
            anchor="mt"
        )

        draw.text(
            (x + card_w // 2, y + 47),
            f"Born on {birth_dates}",
            font=get_font(12, True),
            fill=DARK,
            anchor="mt"
        )

        draw.line(
            (
                x + card_w // 2 - 24,
                y + 70,
                x + card_w // 2 + 24,
                y + 70
            ),
            fill=ACCENT,
            width=3
        )

        font, lines, line_height = fit_horoscope_text(
            draw,
            item["poster_text"],
            card_w - 34,
            card_h - 88
        )

        yy = y + 88

        for line in lines:

            draw.text(
                (x + 17, yy),
                line,
                font=font,
                fill=DARK
            )

            yy += line_height

    draw.text(
        (WIDTH // 2, 1239),
        "mauksh.com",
        font=get_font(31, True),
        fill=DARK,
        anchor="mt"
    )

    draw.text(
        (WIDTH // 2, 1283),
        "NUMEROLOGY | SELF GROWTH | A BETTER YOU",
        font=get_font(14, True),
        fill=DARK,
        anchor="mt"
    )

    image.save(
        OUTPUT_PATH,
        "JPEG",
        quality=94,
        optimize=True
    )

    print("Poster created:", OUTPUT_PATH)

    return OUTPUT_PATH


# ==========================================================
# SAVE FULL DAILY REPORT
# ==========================================================

def save_daily_report(report):

    output_dir = Path("reports")
    output_dir.mkdir(exist_ok=True)

    filename = output_dir / f"{TODAY.strftime('%Y-%m-%d')}.md"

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

        lines.extend([
            f"## Mulank {n}",
            "",
            f"**Born on:** {dict(MULANKS)[n]}",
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

def buffer_graphql(access_token, query, variables=None):

    response = requests.post(
        "https://api.buffer.com",
        headers={
            "Authorization": "Bearer " + access_token,
            "Content-Type": "application/json",
        },
        json={
            "query": query,
            "variables": variables or {}
        },
        timeout=60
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
            {"organizationId": organization["id"]}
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

    print(
        f"Selected {platform_name}:",
        channel.get("name", platform_name)
    )

    return channel["id"]


def get_instagram_channel_id():
    return get_channel_id(
        os.environ["BUFFER_ACCESS_TOKEN"],
        "instagram",
        "Instagram"
    )


def get_facebook_channel_id():
    return get_channel_id(
        os.environ["BUFFER_FACEBOOK_ACCESS_TOKEN"],
        "facebook",
        "Facebook"
    )


def get_x_channel_id():
    return get_channel_id(
        os.environ["BUFFER_X_ACCESS_TOKEN"],
        "twitter",
        "X"
    )


def get_threads_channel_id():
    return get_channel_id(
        os.environ["BUFFER_API_KEY"],
        "threads",
        "Threads"
    )


# ==========================================================
# UPLOAD IMAGE TO PICRD
# ==========================================================

def upload_to_picrd(image_path):

    api_key = os.environ.get("PIC")

    if not api_key:
        raise RuntimeError("PIC secret is missing.")

    with open(image_path, "rb") as file:

        response = requests.post(
            "https://picrd.com/api/upload",
            headers={
                "Authorization": f"Bearer {api_key}"
            },
            files={
                "file": (
                    "mauksh_daily_mulank.jpg",
                    file,
                    "image/jpeg"
                )
            },
            data={
                "ttl": "24h"
            },
            timeout=120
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
        raise RuntimeError(
            "Picrd did not return raw_url: " + json.dumps(result)
        )

    if not image_url.startswith("https://"):
        raise RuntimeError("Image host returned an invalid HTTPS URL.")

    print("Image uploaded successfully.")
    print("Direct image URL:", image_url)

    return image_url, None


# ==========================================================
# CREATE BUFFER POST
# ==========================================================

def create_buffer_post(
    access_token,
    channel_id,
    text,
    metadata,
    assets=None
):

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
        "metadata": metadata
    }

    if assets is not None:
        post_input["assets"] = assets

    data = buffer_graphql(
        access_token,
        mutation,
        {"input": post_input}
    )

    result = data.get("createPost", {})

    if result.get("message"):
        raise RuntimeError(result["message"])

    post = result.get("post")

    if not post or not post.get("id"):
        raise RuntimeError(
            "Buffer did not return a post ID: " + json.dumps(data)
        )

    print("Buffer post ID:", post["id"])
    print("Initial status:", post.get("status"))

    return post


# ==========================================================
# INSTAGRAM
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
        {
            "instagram": {
                "type": "post",
                "shouldShareToFeed": True
            }
        },
        [{"image": {"url": image_url}}]
    )


# ==========================================================
# FACEBOOK
# ==========================================================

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
        [{"image": {"url": image_url}}]
    )


# ==========================================================
# CREATE DETAILED NINE-PART THREAD
# ==========================================================

def create_thread_items(report, platform):

    thread_posts = []

    for item in report["horoscopes"]:

        mulank = item["mulank"]
        birth_dates = dict(MULANKS)[mulank]

        post_text = (
            f"Mulank {mulank} | Born on {birth_dates}\n\n"
            f"{item['thread_text']}"
        )

        thread_posts.append({"text": post_text})

    # The first post introduces the date and universal energy.
    # Keep the opening information within the first Mulank post.

    first = report["horoscopes"][0]

    thread_posts[0]["text"] = (
        f"MAUKSH DAILY ENERGY\n"
        f"{DATE_TEXT}\n"
        f"Universal Day {report['universal_day']}\n\n"
        f"Mulank 1 | Born on {dict(MULANKS)[1]}\n"
        f"{first['thread_text']}"
    )

    # Add a disclaimer without exceeding platform limits.
    thread_posts[-1]["text"] += (
        "\n\nNumerology is guidance, not certainty."
    )

    for index, post in enumerate(thread_posts):

        limit = 280 if platform == "x" else 500

        if len(post["text"]) > limit:
            raise ValueError(
                f"{platform} post {index + 1} exceeds "
                f"{limit} characters: {len(post['text'])}"
            )

    return thread_posts


# ==========================================================
# PUBLISH X THREAD
# ==========================================================

def publish_to_x(report):

    token = os.environ["BUFFER_X_ACCESS_TOKEN"]
    channel_id = get_x_channel_id()

    thread_posts = create_thread_items(report, "x")

    print("\n========== X THREAD ==========\n")

    for index, item in enumerate(thread_posts):
        print(
            f"X [{index + 1}/9] "
            f"{len(item['text'])} characters"
        )

    return create_buffer_post(
        token,
        channel_id,
        thread_posts[0]["text"],
        {"twitter": {"thread": thread_posts}}
    )


# ==========================================================
# PUBLISH THREADS THREAD
# ==========================================================

def publish_to_threads(report):

    token = os.environ["BUFFER_API_KEY"]
    channel_id = get_threads_channel_id()

    thread_posts = create_thread_items(report, "threads")

    print("\n======= THREADS THREAD =======\n")

    for index, item in enumerate(thread_posts):
        print(
            f"Threads [{index + 1}/9] "
            f"{len(item['text'])} characters"
        )

    return create_buffer_post(
        token,
        channel_id,
        thread_posts[0]["text"],
        {"threads": {"thread": thread_posts}}
    )


# ==========================================================
# WAIT FOR PUBLICATION
# ==========================================================

def wait_until_published(
    post_id,
    access_token,
    platform_name,
    timeout_seconds=900
):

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

        data = buffer_graphql(
            access_token,
            query,
            {"id": post_id}
        )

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


# ==========================================================
# SAFE PLATFORM PUBLISHER
# ==========================================================

def publish_and_confirm(
    platform_name,
    publish_function,
    access_token
):

    try:

        post = publish_function()

        confirmed = wait_until_published(
            post["id"],
            access_token,
            platform_name
        )

        if confirmed:
            print(f"{platform_name}: publication confirmed.")
        else:
            print(
                f"{platform_name}: publication not confirmed. "
                "Check Buffer before retrying."
            )

        return confirmed

    except Exception as exc:

        print(
            f"{platform_name} failed: "
            f"{type(exc).__name__}: {exc}"
        )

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
        print(
            f"Mulank {item['mulank']}: "
            f"{item['poster_text']}"
        )

    # Save the detailed report.
    save_daily_report(report)

    # Generate the poster.
    image_path = create_poster(report)

    if PREVIEW_ONLY:
        print("\nPREVIEW MODE ENABLED.")
        print("No social media publishing will occur.")
        print("Generated image:", image_path)
        return

    # Upload poster.
    print("\n========== IMAGE UPLOAD ==========")

    image_url, _ = upload_to_picrd(image_path)

    # Instagram.
    print("\n========== INSTAGRAM ==========")

    publish_and_confirm(
        "Instagram",
        lambda: publish_to_instagram(image_url),
        os.environ["BUFFER_ACCESS_TOKEN"]
    )

    # Facebook.
    print("\n========== FACEBOOK ==========")

    publish_and_confirm(
        "Facebook",
        lambda: publish_to_facebook(image_url),
        os.environ["BUFFER_FACEBOOK_ACCESS_TOKEN"]
    )

    # X.
    print("\n========== X ==========")

    publish_and_confirm(
        "X",
        lambda: publish_to_x(report),
        os.environ["BUFFER_X_ACCESS_TOKEN"]
    )

    # Threads.
    print("\n========== THREADS ==========")

    publish_and_confirm(
        "Threads",
        lambda: publish_to_threads(report),
        os.environ["BUFFER_API_KEY"]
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