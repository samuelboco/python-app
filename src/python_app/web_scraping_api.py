import ipaddress
import socket
from html.parser import HTMLParser
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlsplit, urlunsplit
from urllib.request import (
    HTTPRedirectHandler,
    ProxyHandler,
    Request,
    build_opener,
)

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

router = APIRouter(prefix="/scrape", tags=["web scraping"])

MAX_HTML_BYTES = 1_000_000
MAX_LINKS = 20
REQUEST_TIMEOUT_SECONDS = 10


class ScrapeRequest(BaseModel):
    url: str


class _NoRedirectHandler(HTTPRedirectHandler):
    def redirect_request(
        self, req, fp, code, msg, headers, newurl
    ):
        return None


class _PageParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title_parts: list[str] = []
        self.headings: list[str] = []
        self.links: list[tuple[str, str]] = []
        self._in_title = False
        self._in_heading = False
        self._heading_parts: list[str] = []
        self._anchor_href: str | None = None
        self._anchor_parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        if tag == "title":
            self._in_title = True
        elif tag == "h1":
            self._in_heading = True
            self._heading_parts = []
        elif tag == "a" and len(self.links) < MAX_LINKS:
            self._anchor_href = attributes.get("href")
            self._anchor_parts = []

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self._in_title = False
        elif tag == "h1" and self._in_heading:
            heading = " ".join("".join(self._heading_parts).split())
            if heading:
                self.headings.append(heading)
            self._in_heading = False
        elif tag == "a" and self._anchor_href is not None:
            text = " ".join("".join(self._anchor_parts).split())
            self.links.append((self._anchor_href, text))
            self._anchor_href = None

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title_parts.append(data)
        if self._in_heading:
            self._heading_parts.append(data)
        if self._anchor_href is not None:
            self._anchor_parts.append(data)


def validate_public_url(url: str) -> str:
    try:
        parsed = urlsplit(url)
        scheme = parsed.scheme.lower()
        hostname = parsed.hostname
        port = parsed.port
    except ValueError as error:
        raise HTTPException(status_code=422, detail="Invalid URL") from error

    if (
        scheme not in {"http", "https"}
        or not hostname
        or parsed.username is not None
        or parsed.password is not None
    ):
        raise HTTPException(
            status_code=422,
            detail="URL must be a public HTTP or HTTPS address without credentials",
        )
    if port is not None and port != (443 if scheme == "https" else 80):
        raise HTTPException(
            status_code=422, detail="Only standard HTTP and HTTPS ports are allowed"
        )

    try:
        hostname = hostname.encode("idna").decode("ascii")
        address = ipaddress.ip_address(hostname)
        addresses = {address}
    except (UnicodeError, ValueError):
        try:
            resolved = socket.getaddrinfo(
                hostname,
                port or (443 if scheme == "https" else 80),
                type=socket.SOCK_STREAM,
            )
            addresses = {
                ipaddress.ip_address(result[4][0].split("%", 1)[0])
                for result in resolved
            }
        except (OSError, ValueError) as error:
            raise HTTPException(status_code=422, detail="Could not resolve URL host") from error

    if not addresses or any(not address.is_global for address in addresses):
        raise HTTPException(
            status_code=422, detail="URL host must resolve to public IP addresses"
        )

    netloc = f"[{hostname}]" if ":" in hostname else hostname
    if port is not None:
        netloc = f"{netloc}:{port}"
    return urlunsplit((scheme, netloc, parsed.path or "/", parsed.query, ""))


def fetch_html(url: str) -> tuple[str, str]:
    request = Request(
        url,
        headers={
            "User-Agent": "python-app-scraper/1.0",
            "Accept": "text/html,application/xhtml+xml",
        },
    )
    opener = build_opener(ProxyHandler({}), _NoRedirectHandler())

    try:
        with opener.open(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
            content_type = response.headers.get_content_type()
            if content_type not in {"text/html", "application/xhtml+xml"}:
                raise HTTPException(
                    status_code=415, detail="The requested page is not HTML"
                )
            body = response.read(MAX_HTML_BYTES + 1)
            if len(body) > MAX_HTML_BYTES:
                raise HTTPException(
                    status_code=413, detail="The HTML page exceeds the size limit"
                )
            charset = response.headers.get_content_charset() or "utf-8"
            try:
                html = body.decode(charset, errors="replace")
            except LookupError as error:
                raise HTTPException(
                    status_code=502, detail="The page uses an unsupported character set"
                ) from error
            return html, response.geturl()
    except HTTPException:
        raise
    except HTTPError as error:
        raise HTTPException(
            status_code=502, detail=f"Upstream page returned HTTP {error.code}"
        ) from error
    except (URLError, TimeoutError, socket.timeout) as error:
        raise HTTPException(
            status_code=502, detail="Could not fetch the requested page"
        ) from error


@router.post("")
def scrape_page(data: ScrapeRequest) -> dict[str, object]:
    url = validate_public_url(data.url)
    html, final_url = fetch_html(url)
    parser = _PageParser()
    parser.feed(html)
    parser.close()

    links = []
    for href, text in parser.links:
        link_url = urljoin(final_url, href)
        if urlsplit(link_url).scheme in {"http", "https"}:
            links.append({"text": text, "url": link_url})

    title = " ".join("".join(parser.title_parts).split()) or None
    return {
        "url": final_url,
        "title": title,
        "headings": parser.headings,
        "links": links,
    }
