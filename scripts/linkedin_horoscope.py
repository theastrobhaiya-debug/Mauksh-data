Same exact Markdown-linkified URL issue as before—your scripts/linkedin_horoscope.py still has [https://api.github.com/repos/](https://api.github.com/repos/) (or an older copy without the fix) inside github_file_url(), so requests.get() fails with InvalidSchema.
Here is the complete, fixed scripts/linkedin_horoscope.py with URLs assembled via concatenation (so they can't get corrupted by linkifiers) plus the career-only + anti-repetition logic.
import base64
import json
import os
import re
from datetime import datetime
from zoneinfo import ZoneInfo

import requests
import swisseph as swe
from openai import OpenAI


# ============================================================
# MAUKSH DAILY CAREER HOROSCOPE — LINKEDIN
# FULL AUTOMATED VERSION
# ============================================================

TZ = ZoneInfo("Asia/Kolkata")
UTC = ZoneInfo("UTC")

TODAY = datetime.now(TZ)
DATE_TEXT = TODAY.strftime("%d %B %Y")

OPENAI_API_KEY = os.environ["OPENAI_API_KEY"]
BUFFER_TOKEN = os.environ["MAUKSH_CAREER_BUFFER_TOKEN"]

OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-6.1-terra")
BUFFER_URL = "https://" + "api.buffer.com"

# GitHub history
HISTORY_PATH = "data/linkedin_history.json"
GITHUB_REPOSITORY = os.getenv("GITHUB_REPOSITORY", "")
GITHUB_TOKEN = os.getenv("GH_HISTORY_TOKEN", "")
GITHUB_BRANCH = os.getenv("GITHUB_REF_NAME", "main")

PREVIEW_ONLY = os.getenv("PREVIEW_ONLY", "false").lower() == "true"
RAHU_NODE_MODE = os.getenv("RAHU_NODE_MODE", "mean").lower()

client = OpenAI(api_key=OPENAI_API_KEY)


# ============================================================
# ZODIAC SIGNS & LORDS
# ============================================================

SIGNS = [
    ("ARIES", "♈"),
    ("TAURUS", "♉"),
    ("GEMINI", "♊"),
    ("CANCER", "♋"),
    ("LEO", "♌"),
    ("VIRGO", "♍"),
    ("LIBRA", "♎"),
    ("SCORPIO", "♏"),
    ("SAGITTARIUS", "♐"),
    ("CAPRICORN", "♑"),
    ("AQUARIUS", "♒"),
    ("PISCES", "♓"),
]

SIGN_NAMES = [item[0] for item in SIGNS]
SYMBOLS = dict(SIGNS)

SIGN_NAMES_FULL = [
    "Aries", "Taurus", "Gemini", "Cancer", "Leo", "Virgo",
    "Libra", "Scorpio", "Sagittarius", "Capricorn", "Aquarius", "Pisces",
]

SIGN_LORDS = {
    "ARIES": "Mars", "TAURUS": "Venus", "GEMINI": "Mercury",
    "CANCER": "Moon", "LEO": "Sun", "VIRGO": "Mercury",
    "LIBRA": "Venus", "SCORPIO": "Mars", "SAGITTARIUS": "Jupiter",
    "CAPRICORN": "Saturn", "AQUARIUS": "Saturn", "PISCES": "Jupiter",
}

PLANET_BODIES = {
    "Sun": swe.SUN, "Moon": swe.MOON, "Mars": swe.MARS,
    "Mercury": swe.MERCURY, "Jupiter": swe.JUPITER,
    "Venus": swe.VENUS, "Saturn": swe.SATURN,
}

ASPECTS = {
    "Sun": [7], "Moon": [7], "Mars": [4, 7, 8],
    "Mercury": [7], "Jupiter": [5, 7, 9],
    "Venus": [7], "Saturn": [3, 7, 10],
}

ROLE_TRACKS = [
    "employee workflow & manager review",
    "client delivery & freelance scope",
    "business operations & vendor timelines",
    "job search, interviews & hiring updates",
    "team ownership & cross-department handoffs",
    "pricing, invoices & commercial approvals",
]


# ============================================================
# HELPERS
# ============================================================

def sanitize_url(raw_url):
    cleaned = str(raw_url or "").strip()
    match = re.search(r"https?://[^\s\]\)]+", cleaned)
    url = match.group(0) if match else cleaned
    if not url.startswith("https://"):
        raise RuntimeError(f"Invalid HTTPS URL: {raw_url!r}")
    return url


def get_ordinal(number):
    suffix = "th"
    if number % 100 not in (11, 12, 13):
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(number % 10, "th")
    return f"{number}{suffix}"


def get_sign_and_degree(longitude):
    longitude = longitude % 360
    sign_index = int(longitude // 30)
    return SIGN_NAMES_FULL[sign_index], round(longitude % 30, 4), sign_index


def get_motion(speed):
    if abs(speed) < 0.0001:
        return "stationary"
    return "retrograde" if speed < 0 else "direct"


def parse_json(raw):
    raw = raw.strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```(?:json)?\s*", "", raw)
        raw = re.sub(r"\s*```$", "", raw)
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError("OpenAI returned invalid JSON: " + raw[:1000]) from exc


def _tokens(text):
    return set(re.findall(r"[a-z0-9]+", text.lower()))


def jaccard_similarity(a, b):
    ta, tb = _tokens(a), _tokens(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def extract_recent_sign_lines(history, max_records=5):
    recent = {s: [] for s in SIGN_NAMES}
    for record in history[-max_records:]:
        post_text = str(record.get("post", ""))
        date_label = record.get("date", "previous")
        for line in post_text.splitlines():
            for sign in SIGN_NAMES:
                prefix = f"{SYMBOLS[sign]} {sign.title()}:"
                if line.strip().startswith(prefix):
                    text = line.strip()[len(prefix):].strip()
                    if text:
                        recent[sign].append((date_label, text))
    return recent


# ============================================================
# GITHUB HISTORY API
# ============================================================

def github_headers():
    if not GITHUB_TOKEN:
        raise RuntimeError("GH_HISTORY_TOKEN is missing.")
    return {
        "Authorization": f"Bearer {GITHUB_TOKEN}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }


def github_file_url():
    if not GITHUB_REPOSITORY or "/" not in GITHUB_REPOSITORY:
        raise RuntimeError("GITHUB_REPOSITORY is missing or invalid.")
    repo = GITHUB_REPOSITORY.strip()
    path = HISTORY_PATH.lstrip("/")
    base = "https://" + "[api.github.com/repos/](https://api.github.com/repos/)"
    return sanitize_url(f"{base}{repo}/contents/{path}")


def load_history():
    print("Loading LinkedIn history from GitHub...")
    response = requests.get(
        github_file_url(),
        headers=github_headers(),
        params={"ref": GITHUB_BRANCH},
        timeout=30,
    )
    if response.status_code == 404:
        print("History file not found. Starting with empty history.")
        return [], None
    if response.status_code != 200:
        raise RuntimeError(
            f"GitHub history read failed: {response.status_code} {response.text[:1000]}"
        )
    result = response.json()
    if result.get("encoding") != "base64":
        raise RuntimeError("Unexpected GitHub history encoding.")
    content = base64.b64decode(result["content"]).decode("utf-8")
    history = json.loads(content)
    if not isinstance(history, list):
        raise RuntimeError("GitHub history must contain a JSON list.")
    print(f"Loaded {len(history)} history records.")
    return history[-30:], result.get("sha")


def save_history(history, existing_sha=None):
    print("Saving history to GitHub...")
    content = json.dumps(history[-30:], ensure_ascii=False, indent=2) + "\n"
    payload = {
        "message": f"Update LinkedIn career horoscope history: {DATE_TEXT}",
        "content": base64.b64encode(content.encode("utf-8")).decode("ascii"),
        "branch": GITHUB_BRANCH,
    }
    if existing_sha:
        payload["sha"] = existing_sha
    response = requests.put(
        github_file_url(),
        headers=github_headers(),
        json=payload,
        timeout=30,
    )
    if response.status_code not in (200, 201):
        raise RuntimeError(
            f"GitHub history write failed: {response.status_code} {response.text[:1000]}"
        )
    print("LinkedIn history successfully committed.")


# ============================================================
# STAGE 1A: CALCULATE REAL PLANETARY POSITIONS
# ============================================================

def calculate_transits():
    print("\nCalculating Lahiri sidereal planetary positions...")
    if RAHU_NODE_MODE not in ("mean", "true"):
        raise ValueError("RAHU_NODE_MODE must be mean or true.")

    swe.set_sid_mode(swe.SIDM_LAHIRI, 0, 0)
    reference_time = datetime(TODAY.year, TODAY.month, TODAY.day, 12, 0, 0, tzinfo=TZ)
    utc_time = reference_time.astimezone(UTC)
    utc_hour = utc_time.hour + utc_time.minute / 60 + utc_time.second / 3600
    jd = swe.julday(utc_time.year, utc_time.month, utc_time.day, utc_hour, swe.GREG_CAL)
    flags = swe.FLG_MOSEPH | swe.FLG_SIDEREAL | swe.FLG_SPEED

    ayanamsha = swe.get_ayanamsa_ut(jd)
    transits = []
    raw_positions = {}

    for planet, body in PLANET_BODIES.items():
        xx, _ = swe.calc_ut(jd, body, flags)
        longitude = xx[0] % 360
        speed = xx[3]
        sign, degree, sign_index = get_sign_and_degree(longitude)
        raw_positions[planet] = {
            "longitude": longitude, "speed": speed, "sign_index": sign_index,
        }
        transits.append({
            "planet": planet, "sign": sign, "degree": degree,
            "longitude": round(longitude, 6), "daily_speed": round(speed, 6),
            "motion": get_motion(speed), "confidence": "ephemeris_calculated",
        })

    node_body = swe.TRUE_NODE if RAHU_NODE_MODE == "true" else swe.MEAN_NODE
    xx, _ = swe.calc_ut(jd, node_body, flags)
    rahu_lon, rahu_speed = xx[0] % 360, xx[3]
    ketu_lon = (rahu_lon + 180) % 360

    r_sign, r_deg, r_idx = get_sign_and_degree(rahu_lon)
    k_sign, k_deg, k_idx = get_sign_and_degree(ketu_lon)

    raw_positions["Rahu"] = {"longitude": rahu_lon, "speed": rahu_speed, "sign_index": r_idx}
    raw_positions["Ketu"] = {"longitude": ketu_lon, "speed": rahu_speed, "sign_index": k_idx}

    transits.extend([
        {
            "planet": "Rahu", "sign": r_sign, "degree": r_deg,
            "longitude": round(rahu_lon, 6), "daily_speed": round(rahu_speed, 6),
            "motion": get_motion(rahu_speed), "confidence": "ephemeris_calculated",
            "node_type": RAHU_NODE_MODE,
        },
        {
            "planet": "Ketu", "sign": k_sign, "degree": k_deg,
            "longitude": round(ketu_lon, 6), "daily_speed": round(rahu_speed, 6),
            "motion": get_motion(rahu_speed), "confidence": "calculated_opposite_of_rahu",
            "node_type": RAHU_NODE_MODE,
        },
    ])

    return {
        "date": DATE_TEXT,
        "reference_time": "12:00 PM IST",
        "utc_time": utc_time.isoformat(),
        "zodiac": "Sidereal",
        "ayanamsha": "Lahiri",
        "ayanamsha_value": round(ayanamsha, 6),
        "ephemeris": "Swiss Ephemeris Moshier",
        "node_method": RAHU_NODE_MODE,
        "transits": transits,
        "raw_positions": raw_positions,
    }


# ============================================================
# STAGE 1B: WHOLE-SIGN HOUSE ANALYSIS
# ============================================================

def build_sign_context(transit_data):
    positions = transit_data["raw_positions"]
    contexts = []

    for asc_index, asc_sign in enumerate(SIGN_NAMES):
        house_positions = []
        aspects_received = []
        houses_activated = set()

        for planet, position in positions.items():
            planet_sign = position["sign_index"]
            house = ((planet_sign - asc_index) % 12) + 1
            house_positions.append({
                "planet": planet,
                "house": house,
                "house_ordinal": get_ordinal(house),
                "sign": SIGN_NAMES_FULL[planet_sign],
            })
            houses_activated.add(house)

            for aspect_number in ASPECTS.get(planet, []):
                target_sign_index = (planet_sign + aspect_number - 1) % 12
                target_house = ((target_sign_index - asc_index) % 12) + 1
                aspects_received.append({
                    "planet": planet,
                    "aspect": aspect_number,
                    "target_house": target_house,
                    "target_sign": SIGN_NAMES_FULL[target_sign_index],
                })
                houses_activated.add(target_house)

        career_lords = []
        for house in [2, 6, 10, 11]:
            house_sign_index = (asc_index + house - 1) % 12
            lord = SIGN_LORDS[SIGN_NAMES[house_sign_index]]
            lord_pos = positions[lord]
            career_lords.append({
                "house": house,
                "house_sign": SIGN_NAMES_FULL[house_sign_index],
                "lord": lord,
                "lord_transit_sign": SIGN_NAMES_FULL[lord_pos["sign_index"]],
                "lord_transit_house": ((lord_pos["sign_index"] - asc_index) % 12) + 1,
            })

        contexts.append({
            "sign": asc_sign,
            "ascendant_sign": asc_sign,
            "houses_activated": sorted(houses_activated),
            "transit_house_positions": house_positions,
            "aspects_received": aspects_received,
            "career_house_lords": career_lords,
        })

    return contexts


# ============================================================
# STAGE 1C: OPENAI VEDIC CAREER INTERPRETATION
# ============================================================

def analyze_transits(recent_by_sign):
    transit_data = calculate_transits()
    sign_contexts = build_sign_context(transit_data)
    day_of_year = TODAY.timetuple().tm_yday

    track_lines = []
    for idx, sign in enumerate(SIGN_NAMES):
        track = ROLE_TRACKS[(day_of_year + idx) % len(ROLE_TRACKS)]
        prev = " | ".join(t for _, t in recent_by_sign.get(sign, [])) or "none"
        track_lines.append(f"- {sign}: Track = {track}. Avoid repeating: {prev}")

    prompt = f"""
You are an expert in traditional Vedic sidereal astrology focused STRICTLY on career, business, and work.

CALCULATED TRANSITS (do not alter):
{json.dumps(transit_data, ensure_ascii=False, indent=2)}

WHOLE-SIGN HOUSE CONTEXT:
{json.dumps(sign_contexts, ensure_ascii=False, indent=2)}

TODAY'S PER-SIGN CAREER TRACKS & RECENT POSTS TO AVOID:
{chr(10).join(track_lines)}

RULES:
- Focus ONLY on career, work, hiring, business, clients, pricing, teams, or operations.
- Zero personal romance, health, or general life advice.
- Use whole-sign houses (2nd income/speech, 6th work/competition/workload, 10th role/authority, 11th gains/network).
- Parashari aspects only (no aspects for Rahu/Ketu).
- Give every sign a distinct, concrete workplace event matching its assigned track above.
- Do not repeat situations from the recent posts listed above.

Return ONLY valid JSON:
{{
  "career_analysis": [
    {{
      "sign": "ARIES",
      "houses_activated": [],
      "astrological_factors": [],
      "career_theme": "",
      "real_world_trigger": "",
      "specific_scenario": "",
      "likely_professional_development": "",
      "possible_outcome": ""
    }}
  ]
}}
Include all 12 signs in this order: {json.dumps(SIGN_NAMES)}
"""

    print("\nStage 1: Interpreting calculated Vedic transits (career-only)...")
    response = client.responses.create(model=OPENAI_MODEL, input=prompt)
    data = parse_json(response.output_text)
    analysis = data.get("career_analysis", [])

    if not isinstance(analysis, list) or len(analysis) != 12:
        raise ValueError("Expected exactly 12 career analyses.")

    for index, item in enumerate(analysis):
        if str(item.get("sign", "")).upper() != SIGN_NAMES[index]:
            raise ValueError("Incorrect career analysis order: " + SIGN_NAMES[index])
        for field in (
            "specific_scenario",
            "real_world_trigger",
            "likely_professional_development",
            "possible_outcome",
        ):
            if not str(item.get(field, "")).strip():
                raise ValueError(f"{SIGN_NAMES[index]} missing {field}.")

    transit_data["career_analysis"] = analysis
    return transit_data


# ============================================================
# STAGE 2: LINKEDIN CAREER WRITER (WITH ANTI-REPETITION GUARD)
# ============================================================

def generate_linkedin_post(transit_data, recent_by_sign):
    avoid_lines = []
    for sign in SIGN_NAMES:
        prev = " | ".join(t for _, t in recent_by_sign.get(sign, [])) or "none"
        avoid_lines.append(f"- {sign}: {prev}")

    prompt = f"""
You write Mauksh's daily career-only LinkedIn horoscope for {DATE_TEXT}.

CAREER ANALYSIS:
{json.dumps(transit_data["career_analysis"], ensure_ascii=False, indent=2)}

RECENT LINES TO AVOID REPEATING (same wording, verbs, or scenarios):
{chr(10).join(avoid_lines)}

RULES:
- STRICTLY career, job, business, client, hiring, or workplace events only.
- Simple, direct, conversational English a busy professional reads in 3 seconds.
- Each sign must describe a concrete event + practical consequence (e.g., revised scope, delayed sign-off, interview follow-up).
- 18–26 words per sign, 1–2 complete sentences ending with a period.
- Cautious tone: may, might, could. No guarantees, no planet names, no hashtags, no emojis.
- Every sign must open differently and cover a distinct workplace situation.
- Strictly avoid clichés ("new opportunities are coming", "stay focused", "hard work pays off", "career growth is indicated").

Return ONLY valid JSON:
{{
  "horoscopes": [
    {{"sign": "ARIES", "text": "Specific career scenario."}}
  ]
}}
Order: {json.dumps(SIGN_NAMES)}
"""

    forbidden_phrases = [
        "new opportunities are coming",
        "success is on the way",
        "career growth is indicated",
        "communication will be important",
        "stay focused on your goals",
        "hard work will bring rewards",
        "your efforts will be recognised",
        "a new beginning is possible",
        "challenges will make you stronger",
    ]

    last_error = None
    for attempt in range(1, 4):
        print(f"\nStage 2: Generating career LinkedIn post (attempt {attempt}/3)...")
        response = client.responses.create(model=OPENAI_MODEL, input=prompt)

        try:
            data = parse_json(response.output_text)
            horoscopes = data.get("horoscopes", [])
            if not isinstance(horoscopes, list) or len(horoscopes) != 12:
                raise ValueError("Expected exactly 12 horoscope entries.")

            lines = ["Mauksh Daily Career Horoscope", DATE_TEXT, ""]
            seen_openers = set()

            for index, item in enumerate(horoscopes):
                expected_sign = SIGN_NAMES[index]
                if str(item.get("sign", "")).upper() != expected_sign:
                    raise ValueError(f"Expected {expected_sign} at position {index + 1}.")

                text = re.sub(r"\s+", " ", str(item.get("text", "")).strip())
                words = text.split()
                if not 18 <= len(words) <= 26:
                    raise ValueError(f"{expected_sign} has {len(words)} words; expected 18–26.")
                if not text.endswith((".", "!", "?")):
                    raise ValueError(f"{expected_sign} prediction is incomplete.")

                lower_text = text.lower()
                for phrase in forbidden_phrases:
                    if phrase in lower_text:
                        raise ValueError(f"Generic phrase in {expected_sign}: {phrase}")
                if re.search(r"#|[\U0001F300-\U0001FAFF]", text):
                    raise ValueError(f"Unexpected hashtag/emoji in {expected_sign}.")

                opener = " ".join(w.lower() for w in words[:3])
                if opener in seen_openers:
                    raise ValueError(f"Repeated opener across signs: {opener}")
                seen_openers.add(opener)

                for prev_date, prev_text in recent_by_sign.get(expected_sign, []):
                    sim = jaccard_similarity(text, prev_text)
                    if sim >= 0.45:
                        raise ValueError(
                            f"{expected_sign} too close to {prev_date} ({sim:.2f})."
                        )

                lines.append(f"{SYMBOLS[expected_sign]} {expected_sign.title()}: {text}")
                lines.append("")

            post_text = "\n".join(lines).strip()
            if len(post_text) > 3000:
                raise ValueError(f"LinkedIn post exceeds 3000 chars ({len(post_text)}).")
            return post_text

        except Exception as exc:
            last_error = exc
            print(f"Attempt {attempt} failed validation: {exc}")

    raise RuntimeError(f"Failed to generate distinct career post: {last_error}")


# ============================================================
# BUFFER GRAPHQL & LINKEDIN PUBLISH
# ============================================================

def buffer_graphql(query, variables=None):
    buffer_endpoint = sanitize_url(BUFFER_URL)
    response = requests.post(
        buffer_endpoint,
        headers={
            "Authorization": f"Bearer {BUFFER_TOKEN}",
            "Content-Type": "application/json",
        },
        json={"query": query, "variables": variables or {}},
        timeout=60,
    )
    if response.status_code != 200:
        raise RuntimeError(f"Buffer HTTP {response.status_code}: {response.text[:1000]}")
    result = response.json()
    if result.get("errors"):
        raise RuntimeError("Buffer GraphQL error: " + json.dumps(result["errors"], ensure_ascii=False))
    return result.get("data", {})


def get_linkedin_channel_id():
    data = buffer_graphql(
        "query GetOrganizations { account { organizations { id name } } }"
    )
    organizations = data.get("account", {}).get("organizations", [])
    if not organizations:
        raise RuntimeError("No Buffer organizations found.")

    channels_found = []
    for org in organizations:
        result = buffer_graphql(
            """
            query GetChannels($organizationId: OrganizationId!) {
              channels(input: { organizationId: $organizationId }) {
                id name displayName service
              }
            }
            """,
            {"organizationId": org["id"]},
        )
        for ch in result.get("channels", []):
            if str(ch.get("service", "")).lower() in ("linkedin", "linked_in"):
                channels_found.append(ch)

    requested_id = os.getenv("BUFFER_LINKEDIN_CHANNEL_ID")
    if requested_id:
        selected = [c for c in channels_found if c["id"] == requested_id]
        if len(selected) != 1:
            raise RuntimeError("Configured LinkedIn channel ID was not found.")
        return selected[0]["id"]

    if len(channels_found) != 1:
        raise RuntimeError(f"Expected 1 LinkedIn channel, found {len(channels_found)}.")
    return channels_found[0]["id"]


def publish_to_linkedin(post_text):
    channel_id = get_linkedin_channel_id()
    mutation = """
    mutation CreatePost($input: CreatePostInput!) {
      createPost(input: $input) {
        ... on PostActionSuccess { post { id text dueAt } }
        ... on MutationError { message }
      }
    }
    """
    data = buffer_graphql(
        mutation,
        {
            "input": {
                "text": post_text,
                "channelId": channel_id,
                "schedulingType": "automatic",
                "mode": "shareNow",
            }
        },
    )
    result = data.get("createPost", {})
    if result.get("message"):
        raise RuntimeError("Buffer could not create post: " + result["message"])
    post = result.get("post")
    if not post or not post.get("id"):
        raise RuntimeError("Buffer did not return a post ID.")
    return post


# ============================================================
# MAIN
# ============================================================

def main():
    print("=" * 65)
    print("MAUKSH DAILY CAREER HOROSCOPE — LINKEDIN")
    print("Date:", DATE_TEXT, "| Model:", OPENAI_MODEL, "| Preview:", PREVIEW_ONLY)
    print("=" * 65)

    history, history_sha = load_history()
    recent_by_sign = extract_recent_sign_lines(history, max_records=5)

    transit_data = analyze_transits(recent_by_sign)
    post_text = generate_linkedin_post(transit_data, recent_by_sign)

    print("\n" + "=" * 65)
    print(post_text)
    print("=" * 65)

    if PREVIEW_ONLY:
        print("\nPREVIEW_ONLY enabled. Nothing was published.")
        return

    post = publish_to_linkedin(post_text)
    record = {
        "date": DATE_TEXT,
        "post_id": post["id"],
        "post": post_text,
        "transits": transit_data["transits"],
    }
    history = [item for item in history if item.get("date") != DATE_TEXT]
    history.append(record)
    save_history(history[-30:], history_sha)
    print("\nWorkflow completed. Buffer Post ID:", post["id"])


if __name__ == "__main__":
    main()

