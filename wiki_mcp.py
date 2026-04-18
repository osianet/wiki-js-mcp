"""Wiki.js MCP server — read/write wiki pages via the GraphQL API."""

import os
import re
from pathlib import Path

import httpx
from dotenv import load_dotenv
from mcp.server.fastmcp import FastMCP

# Load .env from project root (no-op if already set in environment)
load_dotenv(Path(__file__).parent / ".env")

WIKI_URL: str = os.getenv("WIKIJS_URL", "http://localhost:3000/graphql")
_API_KEY: str = os.getenv("WIKIJS_API_KEY", "")

mcp = FastMCP("wiki-js")

# ── GraphQL transport ──────────────────────────────────────────────────────────


async def _gql(query: str, variables: dict | None = None) -> dict:
    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.post(
            WIKI_URL,
            json={"query": query, "variables": variables or {}},
            headers={
                "Authorization": f"Bearer {_API_KEY}",
                "Content-Type": "application/json",
            },
        )
        resp.raise_for_status()
        return resp.json()


def _ok(**kwargs) -> dict:
    return {"success": True, "error": None, **kwargs}


def _err(msg: str) -> dict:
    return {"success": False, "error": msg}


# ── Tool: wiki_get_page ────────────────────────────────────────────────────────


@mcp.tool()
async def wiki_get_page(path: str) -> dict:
    """
    Read a wiki page by its path (e.g. 'desks/geopolitical-and-security').
    Returns id, title, description, tags, content, created_at, updated_at.
    """
    query = """
    query GetPage($path: String!) {
      pages {
        singleByPath(path: $path, locale: "en") {
          id path title description
          tags { tag }
          content createdAt updatedAt
        }
      }
    }
    """
    try:
        data = await _gql(query, {"path": path})
        page = (data.get("data") or {}).get("pages", {}).get("singleByPath")
        if not page:
            return _err(f"Page not found: {path}")
        return _ok(
            id=page["id"],
            path=page["path"],
            title=page["title"],
            description=page.get("description", ""),
            tags=[t["tag"] for t in (page.get("tags") or [])],
            content=page["content"],
            created_at=page["createdAt"],
            updated_at=page["updatedAt"],
        )
    except Exception as exc:
        return _err(str(exc))


# ── Tool: wiki_create_page ─────────────────────────────────────────────────────


@mcp.tool()
async def wiki_create_page(
    path: str,
    title: str,
    content: str,
    description: str = "",
    tags: list[str] | None = None,
) -> dict:
    """
    Create a new wiki page at the given path with markdown content.
    Returns the new page id and path on success.
    """
    query = """
    mutation CreatePage(
      $path: String!, $title: String!, $content: String!,
      $description: String!, $tags: [String]!
    ) {
      pages {
        create(
          path: $path
          title: $title
          content: $content
          description: $description
          editor: "markdown"
          isPublished: true
          isPrivate: false
          locale: "en"
          tags: $tags
        ) {
          responseResult { succeeded errorCode message }
          page { id path }
        }
      }
    }
    """
    try:
        data = await _gql(query, {
            "path": path,
            "title": title,
            "content": content,
            "description": description,
            "tags": tags or [],
        })
        result = data["data"]["pages"]["create"]["responseResult"]
        if result["succeeded"]:
            page = data["data"]["pages"]["create"]["page"]
            return _ok(id=page["id"], path=page["path"])
        return _err(f"{result['errorCode']}: {result['message']}")
    except Exception as exc:
        return _err(str(exc))


# ── Tool: wiki_update_page ─────────────────────────────────────────────────────


@mcp.tool()
async def wiki_update_page(
    path: str,
    content: str | None = None,
    title: str | None = None,
    description: str | None = None,
    tags: list[str] | None = None,
    section: str | None = None,
    section_content: str | None = None,
) -> dict:
    """
    Update an existing wiki page by path.

    Modes:
    - Full replace: pass `content` to overwrite the entire page body.
    - Section patch: pass `section` + `section_content` to update only the
      content between <!-- OSIA:AUTO:section --> ... <!-- /OSIA:AUTO:section -->
      markers, leaving the rest of the page untouched.
    - Metadata only: pass `title`, `description`, or `tags` without `content`
      or `section` to update metadata without touching the body.

    Returns id, path, updated_at on success.
    """
    # Fetch current page for ID and existing body
    existing = await wiki_get_page(path)
    if not existing["success"]:
        return existing

    page_id: int = existing["id"]
    body: str = existing["content"]

    if section is not None and section_content is not None:
        open_marker = f"<!-- OSIA:AUTO:{section} -->"
        close_marker = f"<!-- /OSIA:AUTO:{section} -->"
        if open_marker not in body:
            return _err(f"AUTO section not found in page: {section!r}")
        body = re.sub(
            rf"{re.escape(open_marker)}.*?{re.escape(close_marker)}",
            f"{open_marker}\n{section_content.strip()}\n{close_marker}",
            body,
            flags=re.DOTALL,
        )
    elif content is not None:
        body = content

    query = """
    mutation UpdatePage(
      $id: Int!, $content: String!, $title: String!,
      $description: String!, $tags: [String]!
    ) {
      pages {
        update(
          id: $id
          content: $content
          title: $title
          description: $description
          editor: "markdown"
          isPublished: true
          isPrivate: false
          locale: "en"
          tags: $tags
        ) {
          responseResult { succeeded errorCode message }
          page { id path updatedAt }
        }
      }
    }
    """
    try:
        data = await _gql(query, {
            "id": page_id,
            "content": body,
            "title": title if title is not None else existing["title"],
            "description": description if description is not None else existing["description"],
            "tags": tags if tags is not None else existing["tags"],
        })
        result = data["data"]["pages"]["update"]["responseResult"]
        if result["succeeded"]:
            page = data["data"]["pages"]["update"]["page"]
            return _ok(id=page["id"], path=page["path"], updated_at=page["updatedAt"])
        return _err(f"{result['errorCode']}: {result['message']}")
    except Exception as exc:
        return _err(str(exc))


# ── Tool: wiki_search_pages ────────────────────────────────────────────────────


@mcp.tool()
async def wiki_search_pages(query_str: str) -> dict:
    """
    Full-text search across all wiki pages.
    Returns a list of results with id, title, path, description, tags, and total_hits.
    """
    query = """
    query SearchPages($query: String!) {
      pages {
        search(query: $query, locale: "en") {
          results { id title path description tags }
          totalHits
        }
      }
    }
    """
    try:
        data = await _gql(query, {"query": query_str})
        search = (data.get("data") or {}).get("pages", {}).get("search", {})
        return _ok(
            results=search.get("results", []),
            total_hits=search.get("totalHits", 0),
        )
    except Exception as exc:
        return _err(str(exc))


# ── Tool: wiki_list_pages ──────────────────────────────────────────────────────


@mcp.tool()
async def wiki_list_pages(path_prefix: str = "") -> dict:
    """
    List wiki pages, optionally filtered to those whose path starts with path_prefix.
    Returns a list of pages with id, path, title, description, tags, updated_at.
    Pass path_prefix='' to list all pages.
    """
    query = """
    query ListPages {
      pages {
        list(orderBy: PATH) {
          id path title description tags updatedAt
        }
      }
    }
    """
    try:
        data = await _gql(query)
        pages: list[dict] = (data.get("data") or {}).get("pages", {}).get("list", [])
        if path_prefix:
            prefix = path_prefix.strip("/")
            pages = [p for p in pages if p["path"].startswith(prefix)]
        return _ok(pages=pages, count=len(pages))
    except Exception as exc:
        return _err(str(exc))


# ── Tool: wiki_move_page ───────────────────────────────────────────────────────


@mcp.tool()
async def wiki_move_page(path: str, new_path: str) -> dict:
    """
    Move/rename a wiki page to a new path.
    The page is looked up by its current path; new_path is the destination.
    Returns old_path and new_path on success.
    """
    existing = await wiki_get_page(path)
    if not existing["success"]:
        return existing

    page_id: int = existing["id"]

    query = """
    mutation MovePage($id: Int!, $destinationPath: String!, $destinationLocale: String!) {
      pages {
        move(
          id: $id
          destinationPath: $destinationPath
          destinationLocale: $destinationLocale
        ) {
          responseResult { succeeded errorCode message }
        }
      }
    }
    """
    try:
        data = await _gql(query, {
            "id": page_id,
            "destinationPath": new_path,
            "destinationLocale": "en",
        })
        result = data["data"]["pages"]["move"]["responseResult"]
        if result["succeeded"]:
            return _ok(old_path=path, new_path=new_path)
        return _err(f"{result['errorCode']}: {result['message']}")
    except Exception as exc:
        return _err(str(exc))


# ── Entry point ────────────────────────────────────────────────────────────────


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
