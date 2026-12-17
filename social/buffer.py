"""Buffer API (official, free plan includes 1 API key) + Shopify Files hosting for the media Buffer pulls.

Buffer docs: https://developers.buffer.com  (GraphQL at https://api.buffer.com, uploads at uploads.buffer.com)
Env: BUFFER_API_KEY. For hosting: SHOPIFY_STORE, SHOPIFY_CLIENT_ID, SHOPIFY_CLIENT_SECRET (app scopes read_files,
write_files).

Buffer's per-network post fields change over time, so post metadata is filtered against the live schema
(introspection) and unknown keys are dropped instead of failing the post. Run `engine.py buffer-check` once after
connecting channels: it prints the channels, the board ids and the metadata fields Buffer accepts today.
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import requests

API = "https://api.buffer.com"
UPLOADS = "https://uploads.buffer.com/uploads"
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))


def _headers() -> dict:
    key = os.environ.get("BUFFER_API_KEY")
    if not key:
        raise RuntimeError("BUFFER_API_KEY is not set (Buffer > Settings > API).")
    return {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}


def gql(query: str, variables: dict | None = None) -> dict:
    r = requests.post(API, headers=_headers(), json={"query": query, "variables": variables or {}}, timeout=60)
    if r.status_code >= 400:
        raise RuntimeError(f"Buffer HTTP {r.status_code}: {r.text[:400]}")
    body = r.json()
    if body.get("errors"):
        raise RuntimeError(f"Buffer errors: {body['errors']}")
    return body["data"]


def organization_id() -> str:
    orgs = gql("query { account { organizations { id name } } }")["account"]["organizations"]
    if not orgs:
        raise RuntimeError("Buffer account has no organization")
    return os.environ.get("BUFFER_ORG_ID") or orgs[0]["id"]


def channels(org: str) -> list[dict]:
    return gql("""query($org: OrganizationId!) { channels(input: { organizationId: $org }) {
                    id name displayName service isQueuePaused } }""", {"org": org})["channels"]


# ---------------------------------------------------------------- schema-aware metadata

_types: dict[str, dict] = {}


def input_fields(type_name: str) -> dict[str, dict]:
    """{field_name: type_ref} of a GraphQL input type, cached."""
    if type_name not in _types:
        data = gql("""query($n: String!) { __type(name: $n) { name inputFields { name
                        type { kind name ofType { kind name ofType { kind name } } } } } }""", {"n": type_name})
        t = data.get("__type") or {}
        _types[type_name] = {f["name"]: f["type"] for f in t.get("inputFields") or []}
    return _types[type_name]


def _named(t: dict) -> str | None:
    while t and t.get("name") is None:
        t = t.get("ofType")
    return t.get("name") if t else None


def build_metadata(service: str, wanted: dict) -> dict | None:
    """Keeps only keys the live schema accepts for this network. Board ids go to whatever field Buffer calls it."""
    root = input_fields("PostInputMetaData")
    if service not in root:
        return None
    fields = input_fields(_named(root[service]) or "")
    out = {}
    for k, v in wanted.items():
        if v in (None, ""):
            continue
        if k in fields:
            out[k] = v
        elif k == "board":
            for cand in ("boardServiceId", "boardId", "board"):
                if cand in fields:
                    out[cand] = v
                    break
        elif k == "url":
            for cand in ("url", "link", "destinationUrl"):
                if cand in fields:
                    out[cand] = v
                    break
    return {service: out} if out else None


# ---------------------------------------------------------------- media

def upload_from_url(url: str, name: str, org: str, wait: int = 50) -> str:
    """Buffer downloads the file from a public URL and returns an asset id once it is ready."""
    r = requests.post(f"{UPLOADS}/url", headers={**_headers(), "Prefer": f"wait={wait}"},
                      json={"url": url, "metadata": {"name": name, "organizationId": org}}, timeout=wait + 30)
    if r.status_code not in (200, 201, 202):
        raise RuntimeError(f"Buffer upload HTTP {r.status_code}: {r.text[:300]}")
    body = r.json()
    asset_id = body.get("id") or (body.get("asset") or {}).get("id")
    status = body.get("status") or (body.get("asset") or {}).get("status")
    delay = 5
    for _ in range(12):
        if status == "ready":
            return asset_id
        if status == "failed":
            raise RuntimeError(f"Buffer could not process {name}")
        time.sleep(delay)
        delay = min(60, delay * 2)
        data = gql("""query($ids: [AssetId!]!, $org: OrganizationId!) {
                        assets(input: { ids: $ids, organizationId: $org }) { id status } }""",
                   {"ids": [asset_id], "org": org})
        status = (data["assets"] or [{}])[0].get("status")
    raise RuntimeError(f"Buffer asset {asset_id} still {status}")


def upload_file(path: Path, org: str) -> str:
    """Uploads a local file straight to Buffer (tus protocol at uploads.buffer.com) and returns the asset id.
    No outside hosting needed."""
    import base64
    data = Path(path).read_bytes()
    mime = "video/mp4" if str(path).lower().endswith(".mp4") else "image/png"
    md = ",".join(f"{k} {base64.b64encode(v.encode()).decode()}" for k, v in
                  {"filename": Path(path).name, "filetype": mime, "name": Path(path).name,
                   "organizationId": org, "contentType": mime}.items())
    auth = _headers()["Authorization"]
    r = requests.post(UPLOADS, headers={"Authorization": auth, "Tus-Resumable": "1.0.0",
                                        "Upload-Length": str(len(data)), "Upload-Metadata": md}, timeout=60)
    if r.status_code != 201 or not r.headers.get("Location"):
        raise RuntimeError(f"Buffer upload start HTTP {r.status_code}: {r.text[:300]}")
    loc = r.headers["Location"]
    if loc.startswith("/"):
        loc = "https://uploads.buffer.com" + loc
    asset_id = r.headers.get("asset-id")
    offset, chunk = 0, 8 * 1024 * 1024
    body: dict = {}
    while offset < len(data):
        part = data[offset:offset + chunk]
        p = requests.patch(loc, headers={"Authorization": auth, "Tus-Resumable": "1.0.0", "Upload-Offset": str(offset),
                                         "Content-Type": "application/offset+octet-stream"}, data=part, timeout=300)
        if p.status_code not in (200, 204):
            raise RuntimeError(f"Buffer upload HTTP {p.status_code}: {p.text[:300]}")
        offset = int(p.headers.get("upload-offset") or offset + len(part))
        try:
            body = p.json()
        except ValueError:
            body = {}
    asset_id = body.get("id") or asset_id
    status = body.get("status")
    delay = 5
    for _ in range(14):
        if status == "ready":
            return asset_id
        if status == "failed":
            raise RuntimeError(f"Buffer could not process {Path(path).name}")
        time.sleep(delay)
        delay = min(60, delay * 2)
        try:
            got = gql("""query($ids: [AssetId!]!, $org: OrganizationId!) {
                            assets(input: { ids: $ids, organizationId: $org }) { edges { node { id status } } } }""",
                      {"ids": [asset_id], "org": org})["assets"]
            nodes = [e["node"] for e in got.get("edges") or []]
            status = (nodes or [{}])[0].get("status")
        except Exception:  # noqa: BLE001  (schema differences: just keep waiting, then try the post)
            status = status or None
    return asset_id


def create_post(channel_id: str, text: str, due_at_iso: str, asset_id: str, kind: str,
                metadata: dict | None = None) -> str:
    asset = {"video": {"id": asset_id}} if kind == "video" else {"image": {"id": asset_id}}
    inp = {"channelId": channel_id, "text": text, "schedulingType": "automatic", "mode": "customScheduled",
           "dueAt": due_at_iso, "assets": [asset]}
    if metadata:
        inp["metadata"] = metadata
    data = gql("""mutation($input: CreatePostInput!) { createPost(input: $input) {
                    ... on PostActionSuccess { post { id dueAt } }
                    ... on MutationError { message } } }""", {"input": inp})
    res = data["createPost"]
    if "post" not in res:
        raise RuntimeError(f"Buffer refused the post: {res.get('message')}")
    return res["post"]["id"]


def edit_post_media(post_id: str, asset_id: str, kind: str, text: str, due_at_iso: str, channel_id: str,
                    metadata: dict | None = None) -> str:
    """Swaps the media on a queued post (keeps its time). Tries the smallest input the schema accepts."""
    t = gql('{ __type(name: "EditPostInput") { inputFields { name type { kind name ofType { name } } } } }')["__type"]
    fields = {f["name"]: f for f in (t or {}).get("inputFields") or []}
    asset = {"video": {"id": asset_id}} if kind == "video" else {"image": {"id": asset_id}}
    full = {"id": post_id, "postId": post_id, "text": text, "assets": [asset], "dueAt": due_at_iso,
            "schedulingType": "automatic", "mode": "customScheduled", "channelId": channel_id}
    if metadata:
        full["metadata"] = metadata
    inp = {k: v for k, v in full.items() if k in fields}
    data = gql("""mutation($input: EditPostInput!) { editPost(input: $input) {
                    __typename ... on PostActionSuccess { post { id dueAt } } ... on MutationError { message } } }""",
               {"input": inp})
    res = data["editPost"]
    if "post" not in res:
        raise RuntimeError(f"Buffer refused the edit ({sorted(fields)}): {res.get('message') or res}")
    return res["post"]["id"]


# ---------------------------------------------------------------- hosting on the store's Files CDN

def host_on_shopify(path: Path, alt: str) -> tuple[str, str]:
    """Uploads a file to Shopify Files and returns (public_url, file_gid)."""
    import shopify

    is_video = path.suffix.lower() == ".mp4"
    mime = "video/mp4" if is_video else "image/png"
    tgt = shopify.gql("""mutation($i: [StagedUploadInput!]!) { stagedUploadsCreate(input: $i) {
                          stagedTargets { url resourceUrl parameters { name value } } userErrors { message } } }""",
                      {"i": [{"filename": path.name, "mimeType": mime, "httpMethod": "POST",
                              "resource": "VIDEO" if is_video else "IMAGE",
                              "fileSize": str(path.stat().st_size)}]})["stagedUploadsCreate"]
    if tgt["userErrors"]:
        raise RuntimeError(f"Shopify staged upload: {tgt['userErrors']}")
    t = tgt["stagedTargets"][0]
    with path.open("rb") as fh:
        up = requests.post(t["url"], data={p["name"]: p["value"] for p in t["parameters"]},
                           files={"file": (path.name, fh, mime)}, timeout=300)
    if up.status_code >= 300:
        raise RuntimeError(f"Shopify upload HTTP {up.status_code}: {up.text[:300]}")
    made = shopify.gql("""mutation($f: [FileCreateInput!]!) { fileCreate(files: $f) {
                           files { id fileStatus } userErrors { message } } }""",
                       {"f": [{"originalSource": t["resourceUrl"], "contentType": "VIDEO" if is_video else "IMAGE",
                               "alt": alt[:500]}]})["fileCreate"]
    if made["userErrors"]:
        raise RuntimeError(f"Shopify fileCreate: {made['userErrors']}")
    gid = made["files"][0]["id"]
    for _ in range(40):
        node = shopify.gql("""query($id: ID!) { node(id: $id) {
                               ... on Video { fileStatus sources { url mimeType } }
                               ... on MediaImage { fileStatus image { url } } } }""", {"id": gid})["node"]
        if node["fileStatus"] == "READY":
            if is_video:
                mp4 = [s for s in node["sources"] if s["mimeType"] == "video/mp4"] or node["sources"]
                return mp4[0]["url"], gid
            return node["image"]["url"], gid
        if node["fileStatus"] == "FAILED":
            raise RuntimeError(f"Shopify could not process {path.name}")
        time.sleep(6)
    raise RuntimeError(f"Shopify file {gid} not ready in time")


def delete_shopify_files(gids: list[str]) -> None:
    import shopify

    if gids:
        shopify.gql("""mutation($ids: [ID!]!) { fileDelete(fileIds: $ids) { deletedFileIds userErrors { message } } }""",
                    {"ids": gids})
