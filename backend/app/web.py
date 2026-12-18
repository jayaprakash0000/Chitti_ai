import asyncio
import ipaddress
import re
import socket
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse

import httpx

from .config import env

transport: httpx.AsyncBaseTransport | None = None


class WebError(Exception):
    pass


def client() -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=transport, timeout=20, trust_env=transport is None)


def search_provider() -> str | None:
    if env("TAVILY_API_KEY"):
        return "tavily"
    if env("BRAVE_API_KEY"):
        return "brave"
    if env("SEARXNG_URL"):
        return "searxng"
    return None


async def search(query: str) -> list[dict]:
    provider = search_provider()
    if not provider:
        raise WebError("Web search is not configured. Set TAVILY_API_KEY, BRAVE_API_KEY or SEARXNG_URL.")
    try:
        async with client() as c:
            if provider == "tavily":
                r = await c.post("https://api.tavily.com/search", json={"query": query, "max_results": 6},
                                 headers={"Authorization": f"Bearer {env('TAVILY_API_KEY')}"})
                r.raise_for_status()
                items = [(x.get("title"), x.get("url"), x.get("content"), x.get("published_date")) for x in r.json()["results"]]
            elif provider == "brave":
                r = await c.get("https://api.search.brave.com/res/v1/web/search", params={"q": query, "count": 6},
                                headers={"X-Subscription-Token": env("BRAVE_API_KEY")})
                r.raise_for_status()
                items = [(x.get("title"), x.get("url"), x.get("description"), x.get("page_age"))
                         for x in r.json().get("web", {}).get("results", [])]
            else:
                r = await c.get(env("SEARXNG_URL").rstrip("/") + "/search", params={"q": query, "format": "json"})
                r.raise_for_status()
                items = [(x.get("title"), x.get("url"), x.get("content"), x.get("publishedDate")) for x in r.json()["results"][:6]]
    except (httpx.HTTPError, KeyError, ValueError) as e:
        raise WebError(f"Search failed ({type(e).__name__}).") from e
    return [{"title": t or u, "url": u, "site": urlparse(u).netloc, "snippet": (s or "")[:600], "published": d}
            for t, u, s, d in items if u and u.startswith(("http://", "https://"))]


async def resolve_public(url: str) -> tuple[str, str]:
    """Return (ip, host) only if every address for the host is public (SSRF guard)."""
    p = urlparse(url)
    if p.scheme not in ("http", "https") or not p.hostname or p.username or p.port not in (None, 80, 443):
        raise WebError("Only public http(s) URLs are allowed.")
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(p.hostname, None, type=socket.SOCK_STREAM)
    except socket.gaierror as e:
        raise WebError("The host name could not be resolved.") from e
    ips = [ipaddress.ip_address(i[4][0].split("%")[0]) for i in infos]
    if not ips or not all(ip.is_global and not ip.is_multicast for ip in ips):
        raise WebError("That address is not public.")
    return str(ips[0]), p.hostname


class _Text(HTMLParser):
    SKIP = {"script", "style", "noscript", "svg", "nav", "footer", "header", "form"}

    def __init__(self):
        super().__init__()
        self.depth, self.out = 0, []

    def handle_starttag(self, tag, attrs):
        self.depth += tag in self.SKIP

    def handle_endtag(self, tag):
        if tag in self.SKIP and self.depth:
            self.depth -= 1

    def handle_data(self, data):
        if not self.depth and data.strip():
            self.out.append(data.strip())


async def fetch_page(url: str) -> str:
    for _ in range(4):
        ip, host = await resolve_public(url)
        parsed = urlparse(url)
        # Connect to the vetted address so DNS cannot change between the check and the request.
        netloc = f"[{ip}]" if ":" in ip else ip
        pinned = parsed._replace(netloc=netloc).geturl()
        try:
            async with client() as c:
                req = c.build_request("GET", pinned, headers={"Host": host, "User-Agent": "ChittiAI/1.0"})
                req.extensions["sni_hostname"] = host
                r = await c.send(req, stream=True)
                try:
                    if r.is_redirect:
                        url = urljoin(url, r.headers.get("location", ""))
                        continue
                    r.raise_for_status()
                    ctype = r.headers.get("content-type", "")
                    if not ctype.startswith(("text/", "application/json", "application/xhtml")):
                        raise WebError("Only text web pages can be read.")
                    body = bytearray()
                    async for block in r.aiter_bytes():
                        body += block
                        if len(body) > 2_000_000:
                            break
                finally:
                    await r.aclose()
        except httpx.HTTPError as e:
            raise WebError(f"Could not read the page ({type(e).__name__}).") from e
        text = body.decode(r.charset_encoding or "utf-8", errors="replace")
        if "html" in ctype:
            parser = _Text()
            parser.feed(text)
            text = "\n".join(parser.out)
        return re.sub(r"\n{3,}", "\n\n", text)[:12000]
    raise WebError("Too many redirects.")
