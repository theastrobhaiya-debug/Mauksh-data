#!/usr/bin/env python3
"""hanumanchalisa.py

Posts hanuman_chalisa_full.jpg immediately (no scheduling / no dueAt) to X
via Buffer GraphQL API using only the HANUMANJI secret (auto-resolves org
and X channel).
"""

from __future__ import annotations

import json
import mimetypes
import os
import sys
import uuid
from pathlib import Path
from typing import Any

import requests

BUFFER_GRAPHQL_URL = "https://api.buffer.com"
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


def graphql_request(api_key: str, query: str, variables: dict[str, Any] | None = None) -> dict[str, Any]:
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    response = requests.post(
        clean_url(BUFFER_GRAPHQL_URL),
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

    org_id = str(orgs[0]["id"])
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


def upload_image_via_graphql(api_key: str, org_id: str, image_path: Path) -> str:
    if not image_path.exists():
        raise FileNotFoundError(f"Image not found: {image_path}")

    mime_type = mimetypes.guess_type(image_path.name)[0] or "image/jpeg"
    file_bytes = image_path.read_bytes()

    data = graphql_request(
        api_key,
        """
        mutation CreateUpload($input: CreateUploadInput!) {
          createUpload(input: $input) {
            id
            uploadUrl
          }
        }
        """,
        {
            "input": {
                "organizationId": org_id,
                "name": image_path.name,
                "mimeType": mime_type,
                "size": len(file_bytes),
            }
        },
    )
    upload = data.get("createUpload") or {}
    upload_url = clean_url(str(upload.get("uploadUrl") or ""))
    asset_id = str(upload.get("id") or "")

    if not upload_url or not asset_id:
        raise RuntimeError(f"Buffer createUpload did not return uploadUrl/id: {data}")

    put_resp = requests.put(
        upload_url,
        headers={"Content-Type": mime_type},
        data=file_bytes,
        timeout=120,
    )
    put_resp.raise_for_status()
    return asset_id


def publish_now_x_post(
    api_key: str,
    channel_id: str,
    asset_id: str,
    text: str = DEFAULT_TEXT,
) -> str:
    mutation = """
    mutation CreateImmediatePost($input: CreatePostInput!) {
      createPost(input: $input) {
        ... on PostActionSuccess {
          post {
            id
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
            "mode": "shareNow",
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
    caption = os.environ.get("POST_TEXT", DEFAULT_TEXT)
    dry_run = os.environ.get("DRY_RUN", "").strip().lower() in {"1", "true", "yes"}

    if dry_run:
        print(
            json.dumps(
                {
                    "dry_run": True,
                    "mode": "shareNow",
                    "org_id": org_id,
                    "channel_id": channel_id,
                    "image_path": str(image_path),
                    "text": caption,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    asset_id = upload_image_via_graphql(api_key, org_id, image_path)
    post_id = publish_now_x_post(
        api_key=api_key,
        channel_id=channel_id,
        asset_id=asset_id,
        text=caption,
    )
    print(f"Published Hanuman Chalisa X post via Buffer: post_id={post_id} org_id={org_id} channel_id={channel_id} asset_id={asset_id}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)