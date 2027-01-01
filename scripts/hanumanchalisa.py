#!/usr/bin/env python3
"""hanumanchalisa.py

Daily 9:00 AM IST X publisher via Buffer GraphQL API for the full Hanuman Chalisa image.
Uses only HANUMANJI (GitHub secret) and auto-resolves organization ID and X channel ID.
"""

from __future__ import annotations

import json
import os
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import requests

BUFFER_GRAPHQL_URL = "https://api.buffer.com"
BUFFER_UPLOAD_URL_ENDPOINT = "https://uploads.buffer.com/uploads/url"
BUFFER_TUS_ENDPOINT = "https://uploads.buffer.com/files"
IST = timezone(timedelta(hours=5, minutes=30))

DEFAULT_TEXT = "श्री हनुमान चालीसा\n\nSpirituality is Personal"


def clean_url(raw: str) -> str:
    url = raw.strip()
    if url.startswith("[") and "](" in url and url.endswith(")"):
        url = url.split("](", 1)[1][:-1].strip()
    return url


def require_api_key() -> str:
    for name in ("HANUMANJI", "BUFFER_API_KEY"):
        value = os.environ.get(name, "").strip()
        if value:
            return value
    raise RuntimeError("Missing required environment variable: HANUMANJI")


def next_9am_ist_iso(now_ist: datetime | None = None) -> str:
    current = now_ist or datetime.now(IST)
    target = current.replace(hour=9, minute=0, second=0, microsecond=0)
    if target <= current:
        target += timedelta(days=1)
    return target.isoformat()


def graphql_request(api_key: str, query: str, variables: dict[str, Any] | None = None) -> dict[str, Any]:
    endpoint = clean_url(BUFFER_GRAPHQL_URL)
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    response = requests.post(
        endpoint,
        headers=headers,
        json={"query": query, "variables": variables or {}},
        timeout=30,
    )
    response.raise_for_status()
    payload = response.json()
    if payload.get("errors"):
        raise RuntimeError(f"Buffer GraphQL errors: {json.dumps(payload['errors'], ensure_ascii=False)}")
    return payload.get("data", {})


def resolve_org_and_channel(api_key: str) -> tuple[str, str]:
    explicit_org = os.environ.get("BUFFER_ORG_ID", "").strip()
    explicit_ch = os.environ.get("BUFFER_X_CHANNEL_ID", "").strip()
    if explicit_org and explicit_ch:
        return explicit_org, explicit_ch

    orgs_data = graphql_request(
        api_key,
        """
        query GetOrgs {
          account {
            organizations {
              id
              name
            }
          }
        }
        """,
    )
    orgs = ((orgs_data.get("account") or {}).get("organizations")) or []
    if not orgs:
        raise RuntimeError("No Buffer organizations found for HANUMANJI token.")

    org_id = explicit_org or str(orgs[0]["id"])
    if explicit_ch:
        return org_id, explicit_ch

    channels: list[dict[str, Any]] = []
    try:
        ch_data = graphql_request(
            api_key,
            """
            query GetChannels($input: ChannelsInput!) {
              channels(input: $input) {
                id
                service
              }
            }
            """,
            {"input": {"organizationId": org_id}},
        )
        channels = ch_data.get("channels") or []
    except Exception:
        fallback = graphql_request(
            api_key,
            """
            query GetOrgChannels {
              account {
                organizations {
                  id
                  channels {
                    id
                    service
                  }
                }
              }
            }
            """,
        )
        for org in ((fallback.get("account") or {}).get("organizations")) or []:
            if str(org.get("id")) == org_id:
                channels = org.get("channels") or []
                break

    for ch in channels:
        if str(ch.get("service", "")).lower() in {"twitter", "x"}:
            return org_id, str(ch["id"])

    if len(channels) == 1 and channels[0].get("id"):
        return org_id, str(channels[0]["id"])

    raise RuntimeError("Could not auto-resolve X channel ID from Buffer API.")


def upload_image_tus(api_key: str, org_id: str, image_path: Path) -> str:
    if not image_path.exists():
        raise FileNotFoundError(f"Image not found: {image_path}")

    data = image_path.read_bytes()
    endpoint = clean_url(BUFFER_TUS_ENDPOINT)
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Tus-Resumable": "1.0.0",
        "Upload-Length": str(len(data)),
        "Upload-Metadata": f"filename {image_path.name},organizationId {org_id}",
        "Content-Type": "application/offset+octet-stream",
    }

    create_resp = requests.post(endpoint, headers=headers, timeout=60)
    if create_resp.status_code in (404, 405):
        create_resp = requests.post(endpoint, headers=headers, data=data, timeout=120)
        create_resp.raise_for_status()
        body = create_resp.json() if create_resp.text.strip() else {}
        asset_id = body.get("id") or body.get("data", {}).get("id")
        if asset_id:
            return str(asset_id)
        raise RuntimeError(f"Unexpected upload response: {body}")

    create_resp.raise_for_status()
    upload_location = clean_url(create_resp.headers.get("Location", ""))
    if upload_location:
        patch_headers = {
            "Authorization": f"Bearer {api_key}",
            "Tus-Resumable": "1.0.0",
            "Upload-Offset": "0",
            "Content-Type": "application/offset+octet-stream",
        }
        patch_resp = requests.patch(upload_location, headers=patch_headers, data=data, timeout=120)
        patch_resp.raise_for_status()

    try:
        body = create_resp.json()
    except ValueError:
        body = {}

    asset_id = (
        body.get("id")
        or body.get("data", {}).get("id")
        or create_resp.headers.get("Upload-Id")
        or (upload_location.rstrip("/").split("/")[-1] if upload_location else "")
    )
    if not asset_id:
        raise RuntimeError(f"Could not determine Buffer asset ID from upload response: {body}")
    return str(asset_id)


def upload_image_by_url(api_key: str, org_id: str, image_url: str) -> str:
    endpoint = clean_url(BUFFER_UPLOAD_URL_ENDPOINT)
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    payload = {
        "url": clean_url(image_url),
        "metadata": {"organizationId": org_id},
    }
    resp = requests.post(endpoint, headers=headers, json=payload, timeout=60)
    resp.raise_for_status()
    body = resp.json()
    asset_id = body.get("id") or body.get("data", {}).get("id")
    if not asset_id:
        raise RuntimeError(f"Unexpected URL upload response: {body}")
    return str(asset_id)


def create_scheduled_x_post(
    api_key: str,
    channel_id: str,
    asset_id: str,
    due_at_iso: str,
    text: str = DEFAULT_TEXT,
) -> str:
    mutation = """
    mutation CreateScheduledPost($input: CreatePostInput!) {
      createPost(input: $input) {
        ... on PostActionSuccess {
          post {
            id
            dueAt
          }
        }
        ... on MutationError {
          message
        }
      }
    }
    """
    variables = {
        "input": {
            "channelId": channel_id,
            "text": text,
            "schedulingType": "customScheduled",
            "dueAt": due_at_iso,
            "assets": {
                "images": [{"id": asset_id}],
            },
        }
    }
    data = graphql_request(api_key, mutation, variables)
    result = data.get("createPost", {})
    if "message" in result and "post" not in result:
        raise RuntimeError(f"Buffer createPost failed: {result['message']}")
    post = result.get("post") or {}
    return str(post.get("id") or uuid.uuid4())


def main() -> int:
    api_key = require_api_key()
    org_id, channel_id = resolve_org_and_channel(api_key)

    image_path = Path(os.environ.get("IMAGE_PATH", "hanuman_chalisa_full.jpg"))
    image_url = os.environ.get("IMAGE_URL", "").strip()
    caption = os.environ.get("POST_TEXT", DEFAULT_TEXT)
    dry_run = os.environ.get("DRY_RUN", "").strip().lower() in {"1", "true", "yes"}
    due_at_iso = os.environ.get("DUE_AT_ISO", "").strip() or next_9am_ist_iso()

    if dry_run:
        print(
            json.dumps(
                {
                    "dry_run": True,
                    "org_id": org_id,
                    "channel_id": channel_id,
                    "image_path": str(image_path),
                    "image_url": clean_url(image_url) if image_url else None,
                    "due_at_iso": due_at_iso,
                    "text": caption,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    if image_url:
        asset_id = upload_image_by_url(api_key, org_id, image_url)
    else:
        asset_id = upload_image_tus(api_key, org_id, image_path)

    post_id = create_scheduled_x_post(
        api_key=api_key,
        channel_id=channel_id,
        asset_id=asset_id,
        due_at_iso=due_at_iso,
        text=caption,
    )
    print(
        f"Scheduled Hanuman Chalisa X post via Buffer: "
        f"post_id={post_id} org_id={org_id} channel_id={channel_id} asset_id={asset_id} due_at={due_at_iso}"
    )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)