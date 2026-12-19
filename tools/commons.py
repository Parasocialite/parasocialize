#!/usr/bin/env python3
"""commons.py - the Commons, hosted on GitHub Discussions.

The site is a static folder: there is no server, no login and no database in
it. The conversation side uses the repository's own Discussions, so every
post is a real public one with a real account behind it and the repository's
moderation rules apply.

  --seed    post the opening prompts from data/commons_seed.json if they are
            not already there (maintainer account; skips titles that exist)
  --fetch   write the snapshot data/commons.json the site renders from

The site build never calls GitHub. `build_cards.py` reads the snapshot, so an
outage in the API cannot take the site down; the page prints the snapshot
date rather than pretending a stale list is live.

Auth: GH_TOKEN or GITHUB_TOKEN, else `gh auth token` locally. Repo defaults to
Parasocialite/parasocialize.
"""
from __future__ import annotations

import argparse
import datetime
import json
import pathlib
import re
import subprocess
import sys
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "commons.json"
SEED = ROOT / "data" / "commons_seed.json"
ENDPOINT = "https://api.github.com/graphql"

CATEGORY_QUERY = """
query($owner:String!, $name:String!) {
  repository(owner:$owner, name:$name) {
    id
    hasDiscussionsEnabled
    discussionCategories(first:30) {
      nodes { id name slug description isAnswerable }
    }
  }
}
"""

THREADS_QUERY = """
query($owner:String!, $name:String!, $n:Int!) {
  repository(owner:$owner, name:$name) {
    discussions(first:$n, orderBy:{field:UPDATED_AT, direction:DESC}) {
      totalCount
      nodes {
        title
        url
        number
        createdAt
        updatedAt
        upvoteCount
        isAnswered
        author { login }
        category { name slug }
        bodyText
        comments(last:3) {
          totalCount
          nodes {
            author { login }
            bodyText
            createdAt
            url
            isAnswer
            replyTo { author { login } }
            replies(last:3) {
              totalCount
              nodes {
                author { login }
                bodyText
                createdAt
                url
              }
            }
          }
        }
      }
    }
  }
}
"""

CREATE_MUTATION = """
mutation($repo:ID!, $cat:ID!, $title:String!, $body:String!) {
  createDiscussion(input:{repositoryId:$repo, categoryId:$cat, title:$title, body:$body}) {
    discussion { title url number }
  }
}
"""


def token() -> str:
    import os
    for k in ("GH_TOKEN", "GITHUB_TOKEN"):
        v = os.environ.get(k, "").strip()
        if v:
            return v
    try:
        r = subprocess.run(["gh", "auth", "token"], capture_output=True,
                           text=True, timeout=20)
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.strip()
    except OSError:
        pass
    raise SystemExit("commons: no GitHub token (set GH_TOKEN or log in with gh)")


def gql(query: str, variables: dict | None = None) -> dict:
    body = json.dumps({"query": query, "variables": variables or {}}).encode()
    req = urllib.request.Request(ENDPOINT, data=body, headers={
        "Authorization": "bearer " + token(),
        "Content-Type": "application/json",
        "User-Agent": "parasocialize-commons",
    })
    try:
        with urllib.request.urlopen(req, timeout=40) as r:
            data = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise SystemExit(f"commons: GitHub HTTP {exc.code}: {exc.read()[:300]!r}")
    except urllib.error.URLError as exc:
        raise SystemExit(f"commons: GitHub unreachable: {exc}")
    if data.get("errors"):
        raise SystemExit("commons: " + "; ".join(
            str(e.get("message")) for e in data["errors"]))
    return data["data"]


def repo_view(owner: str, name: str) -> dict:
    return gql(CATEGORY_QUERY, {"owner": owner, "name": name})["repository"]


def existing_titles(owner: str, name: str) -> set[str]:
    data = gql(THREADS_QUERY, {"owner": owner, "name": name, "n": 100})
    return {n["title"] for n in data["repository"]["discussions"]["nodes"]}


def seed(owner: str, name: str) -> int:
    repo = repo_view(owner, name)
    if not repo.get("hasDiscussionsEnabled"):
        print("commons: Discussions are not enabled on the repository")
        return 1
    cats = {c["slug"]: c["id"] for c in repo["discussionCategories"]["nodes"]}
    have = existing_titles(owner, name)
    doc = json.loads(SEED.read_text(encoding="utf-8"))
    made = 0
    for t in doc.get("threads") or []:
        if t["title"] in have:
            print("  have ", t["title"])
            continue
        cid = cats.get(t["category"])
        if not cid:
            print(f"  SKIP  {t['title']}: no category {t['category']!r}")
            continue
        d = gql(CREATE_MUTATION, {"repo": repo["id"], "cat": cid,
                                  "title": t["title"], "body": t["body"]})
        made += 1
        print("  made ", d["createDiscussion"]["discussion"]["url"])
    print(f"commons seed: {made} created, {len(have)} already there")
    return 0


def _excerpt(text: str, limit: int = 180) -> str:
    """One readable line from a discussion body or comment; never mid-word."""
    s = re.sub(r"\s+", " ", str(text or "")).strip()
    if len(s) <= limit:
        return s
    cut = s[:limit]
    ends = [m.end() for m in re.finditer(r"[.!?](?=\s)", cut)]
    if ends and ends[-1] >= int(limit * 0.55):
        return cut[:ends[-1]]
    if " " in cut:
        cut = cut[:cut.rfind(" ")]
    return cut.rstrip(" ,;:-") + "\u2026"


def fetch(owner: str, name: str) -> int:
    repo = repo_view(owner, name)
    if not repo.get("hasDiscussionsEnabled"):
        print("commons: Discussions are not enabled on the repository")
        return 1
    data = gql(THREADS_QUERY, {"owner": owner, "name": name, "n": 40})
    conn = data["repository"]["discussions"]
    nodes = conn["nodes"]
    threads = []
    reply_by_url = {}
    for n in nodes:
        title = n.get("title") or ""
        url = n.get("url") or ""
        comments = n.get("comments") or {}
        # `comments(last:3)` holds the latest top-level comments; each may have
        # up to three nested replies. Flatten both, keyed by comment URL so a
        # comment reached twice still appears once.
        for cm in (comments.get("nodes") or []):
            for rc in [cm] + list(((cm.get("replies") or {}).get("nodes") or [])):
                rurl = rc.get("url") or ""
                if not rurl or rurl in reply_by_url:
                    continue
                reply_by_url[rurl] = {
                    "author": (rc.get("author") or {}).get("login") or "",
                    "created": rc.get("createdAt") or "",
                    "url": rurl,
                    "body": _excerpt(rc.get("bodyText") or "", 170),
                    "thread_title": title,
                    "thread_url": url,
                    "answer": bool(rc.get("isAnswer")),
                }
        threads.append({
            "title": title,
            "url": url,
            "number": n.get("number"),
            "category": (n.get("category") or {}).get("name") or "",
            "category_slug": (n.get("category") or {}).get("slug") or "",
            "author": (n.get("author") or {}).get("login") or "",
            "created": n.get("createdAt") or "",
            "updated": n.get("updatedAt") or "",
            "replies": int(comments.get("totalCount") or 0),
            "upvotes": int(n.get("upvoteCount") or 0),
            "answered": bool(n.get("isAnswered")),
            "excerpt": _excerpt(n.get("bodyText") or "", 180),
        })
    latest_replies = sorted(reply_by_url.values(),
                            key=lambda r: r["created"], reverse=True)[:6]
    # The content of the snapshot is everything except the time it was taken.
    # `fetched` only moves when this content moves: a scheduled refresh that
    # finds the same threads, counts, replies and categories writes nothing,
    # so the daily loop stays a no-op instead of committing a new timestamp
    # every three hours. The page's printed date is therefore the date of the
    # snapshot's content, which errs older rather than newer.
    content = {
        "repo": f"{owner}/{name}",
        "url": f"https://github.com/{owner}/{name}/discussions",
        "total_threads": int(conn.get("totalCount") or len(threads)),
        "categories": [
            {"name": c["name"], "slug": c["slug"],
             "description": c.get("description") or "",
             "answerable": bool(c.get("isAnswerable"))}
            for c in repo["discussionCategories"]["nodes"]],
        "threads": threads,
        "latest_replies": latest_replies,
    }
    replies = sum(t["replies"] for t in threads)
    try:
        old = json.loads(OUT.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        old = {}
    if old.get("fetched") and all(old.get(k) == v for k, v in content.items()):
        print(f"commons fetch: {len(threads)} threads, {replies} replies, "
              f"unchanged -> {OUT.relative_to(ROOT)} "
              f"(snapshot stays {old['fetched']})")
        return 0
    doc = {
        "_note": ("Snapshot of the repository's public GitHub Discussions, "
                  "written by tools/commons.py --fetch. Threads and replies "
                  "are readers' own words, not the encyclopedia's claims; "
                  "nothing here is part of the record and no post is promoted "
                  "without a source. The page prints the snapshot's fetch "
                  "time rather than pretending the list is live; `fetched` "
                  "moves only when this content does."),
        "repo": content["repo"],
        "url": content["url"],
        "fetched": datetime.datetime.now(datetime.timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"),
        "total_threads": content["total_threads"],
        "categories": content["categories"],
        "threads": content["threads"],
        "latest_replies": content["latest_replies"],
    }
    OUT.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n",
                   encoding="utf-8")
    print(f"commons fetch: {len(threads)} threads, {replies} replies, "
          f"{len(latest_replies)} recent comment(s) -> {OUT.relative_to(ROOT)}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", action="store_true")
    ap.add_argument("--fetch", action="store_true")
    ap.add_argument("--repo", default="Parasocialite/parasocialize")
    a = ap.parse_args()
    if not (a.seed or a.fetch):
        ap.error("give --seed or --fetch")
    owner, _, name = a.repo.partition("/")
    rc = 0
    if a.seed:
        rc = seed(owner, name) or rc
    if a.fetch:
        rc = fetch(owner, name) or rc
    return rc


if __name__ == "__main__":
    sys.exit(main())
