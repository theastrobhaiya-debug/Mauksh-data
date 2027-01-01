#!/usr/bin/env python3
"""hanumanchalisa.py

Posts Hanuman Chalisa image immediately (shareNow) to X via Buffer GraphQL API
using only the HANUMANJI secret (auto-resolves org and X channel).
"""

from __future__ import annotations

import json
import os
import sys
import uuid
from typing import Any
from urllib.parse import quote

import requests

BUFFER_GRAPHQL_URL = "https://api.buffer.com"
DEFAULT_IMAGE_PATH = "hanuman_chalisa_full.jpg"
DEFAULT_TEXT = "श्री हनुमान चालीसा\n\nSpirituality is Personal"


def clean_url(raw: str) -> str:
    url = raw.strip()
    if url.startswith("[") and "](" in url and url.endswith(")"):
        url = url.split("](", 1)[1][:-1].strip()
    return url


def build_raw_github_url(image_path: str) -> str:
    repo = os.environ.get("GITHUB_REPOSITORY", "theastrobhaiya-debug/Mauksh-data").strip()
    ref = os.environ.get("GITHUB_REF_NAME", "main").strip() or "main"
    encoded_path = quote(image_path.lstrip("/"), safe="/")
    return f"https://raw.githubusercontent.com/{repo}/{ref}/{encoded_path}"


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


def publish_now_x_post(
    api_key: str,
    channel_id: str,
    image_url: str,
    text: str = DEFAULT_TEXT,
    scheduling_type: str = "automatic",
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
            "text": text.strip(),
            "mode": "shareNow",
            "schedulingType": scheduling_type,
            "assets": {
                "image": {"url": image_url},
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

    explicit_url = clean_url(os.environ.get("IMAGE_URL", ""))
    image_path = os.environ.get("IMAGE_PATH", DEFAULT_IMAGE_PATH).strip() or DEFAULT_IMAGE_PATH
    image_url = explicit_url or build_raw_github_url(image_path)
    caption = os.environ.get("POST_TEXT", DEFAULT_TEXT)
    scheduling_type = os.environ.get("SCHEDULING_TYPE", "automatic").strip() or "automatic"

    post_id = publish_now_x_post(
        api_key=api_key,
        channel_id=channel_id,
        image_url=image_url,
        text=caption,
        scheduling_type=scheduling_type,
    )
    print(
        f"Published Hanuman Chalisa X post via Buffer: "
        f"post_id={post_id} org_id={org_id} channel_id={channel_id} image_url={image_url}"
    )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)