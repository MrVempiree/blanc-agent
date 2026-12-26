"""Blanc browser tools - web search, page fetch, optional Playwright automation.

Standard library only. Playwright is optional and imported lazily.
User-facing strings are in English.
"""

import html as _html
import re
import urllib.parse
import urllib.request
from html.parser import HTMLParser
from pathlib import Path

DDG_HTML_URL = "https://html.duckduckgo.com/html/?q="
_USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) BlancAgent"
_MAX_TEXT_CHARS = 8000

PLAYWRIGHT_MISSING = (
    "Playwright is not installed, so browser automation is unavailable.\n"
    "Run these two commands to install it:\n"
    "  pip install playwright\n"
    "  playwright install chromium\n"
    "After that, Blanc will be able to open a browser. Until then, web_search and "
    "fetch_url_text will keep working without Playwright."
)


def _default_opener(url):
    """Open a URL and return its text (utf-8, errors ignored)."""
    request = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT})
    with urllib.request.urlopen(request, timeout=20) as response:
        raw = response.read()
    charset = "utf-8"
    try:
        content_type = response.headers.get_content_charset()
        if content_type:
            charset = content_type
    except Exception:
        pass
    return raw.decode(charset, errors="replace")


def _clean_text(value):
    value = _html.unescape(value or "")
    value = re.sub(r"<[^>]+>", " ", value)
    return re.sub(r"\s+", " ", value).strip()


def _decode_ddg_url(href):
    """Convert a DuckDuckGo redirect (//duckduckgo.com/l/?uddg=...) to the real URL."""
    href = _html.unescape((href or "").strip())
    if not href:
        return ""
    if href.startswith("//"):
        href = "https:" + href
    parsed = urllib.parse.urlparse(href)
    params = urllib.parse.parse_qs(parsed.query)
    if "uddg" in params and params["uddg"]:
        return urllib.parse.unquote(params["uddg"][0])
    return href


def parse_duckduckgo_html(html_text):
    """Extract results from a DuckDuckGo HTML endpoint page.

    Returns: list of dicts {title, url, snippet}
    """
    if not html_text:
        return []
    results = []

    # Each result block: a result__a anchor plus the following result__snippet.
    anchor_pattern = re.compile(
        r'<a[^>]*class="[^"]*result__a[^"]*"[^>]*href="([^"]+)"[^>]*>(.*?)</a>'
        r'|<a[^>]*href="([^"]+)"[^>]*class="[^"]*result__a[^"]*"[^>]*>(.*?)</a>',
        re.IGNORECASE | re.DOTALL,
    )
    snippet_pattern = re.compile(
        r'class="[^"]*result__snippet[^"]*"[^>]*>(.*?)</(?:a|div|span)>',
        re.IGNORECASE | re.DOTALL,
    )
    anchors = list(anchor_pattern.finditer(html_text))
    snippets = list(snippet_pattern.finditer(html_text))

    for index, match in enumerate(anchors):
        href = match.group(1) or match.group(3) or ""
        title_raw = match.group(2) or match.group(4) or ""
        title = _clean_text(title_raw)
        url = _decode_ddg_url(href)
        if not title or not url:
            continue
        snippet = ""
        # The first snippet after the anchor, before the next anchor.
        next_start = anchors[index + 1].start() if index + 1 < len(anchors) else len(html_text)
        for snip in snippets:
            if match.end() <= snip.start() < next_start:
                snippet = _clean_text(snip.group(1))
                break
        results.append({"title": title, "url": url, "snippet": snippet})
    return results


def web_search(query, max_results=5, opener=None):
    """Keyless web search via DuckDuckGo. Never raises."""
    query = (query or "").strip()
    if not query:
        return "Please enter something to search for. The query is empty."
    try:
        max_results = max(1, int(max_results))
    except Exception:
        max_results = 5
    url = DDG_HTML_URL + urllib.parse.quote_plus(query)
    fetch = opener or _default_opener
    try:
        page = fetch(url)
    except Exception as exc:
        return (
            f"Web search failed. Check your internet connection or try again shortly. "
            f"(error: {exc})"
        )
    try:
        results = parse_duckduckgo_html(page)[:max_results]
    except Exception as exc:
        return f"Could not read the search results. (error: {exc})"
    if not results:
        return f"No results found for '{query}'. Try different search terms."
    lines = [f"Search results for '{query}':"]
    for i, result in enumerate(results, 1):
        lines.append(f"\n{i}. {result['title']}")
        lines.append(f"   {result['url']}")
        if result.get("snippet"):
            lines.append(f"   {result['snippet']}")
    return "\n".join(lines)


class _PageExtractor(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title_parts = []
        self.parts = []
        self._skip_depth = 0
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag in ("script", "style", "noscript", "svg"):
            self._skip_depth += 1
        elif tag == "title":
            self._in_title = True
        elif tag in ("p", "br", "div", "li", "h1", "h2", "h3", "h4", "tr"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag in ("script", "style", "noscript", "svg"):
            if self._skip_depth > 0:
                self._skip_depth -= 1
        elif tag == "title":
            self._in_title = False

    def handle_data(self, data):
        if self._skip_depth:
            return
        text = data.strip()
        if not text:
            return
        if self._in_title:
            self.title_parts.append(text)
        else:
            self.parts.append(text)


def extract_page(raw_html):
    """Extract (title, text) from raw HTML. Script/style content is removed."""
    if not raw_html:
        return ("", "")
    parser = _PageExtractor()
    try:
        parser.feed(raw_html)
        parser.close()
    except Exception:
        # Simple regex fallback if the parser fails.
        title_match = re.search(r"<title[^>]*>(.*?)</title>", raw_html, re.I | re.S)
        title = _clean_text(title_match.group(1)) if title_match else ""
        without = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", raw_html, flags=re.I | re.S)
        return (title, _clean_text(without))
    title = re.sub(r"\s+", " ", " ".join(parser.title_parts)).strip()
    text = " ".join(parser.parts)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n\n", text)
    text = "\n".join(line.strip() for line in text.splitlines())
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return (title, text)


def fetch_url_text(url, opener=None):
    """Fetch the title and text of an http/https page. Never raises."""
    url = (url or "").strip()
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return "Please provide a valid http:// or https:// URL. This URL will not work."
    fetch = opener or _default_opener
    try:
        page = fetch(url)
    except Exception as exc:
        return f"Could not open the page: {url}\nCheck your internet connection or the URL. (error: {exc})"
    title, text = extract_page(page)
    if len(text) > _MAX_TEXT_CHARS:
        text = text[:_MAX_TEXT_CHARS].rstrip() + "\n\n... (remaining text truncated)"
    if not text:
        text = "(no readable text found on the page)"
    return f"Title: {title or '(no title)'}\n\n{text}"


class BrowserAutomation:
    """Optional Playwright browser. A persistent profile preserves the login session.

    Without Playwright, every method returns install instructions instead of raising.
    gate: an ApprovalGate-like object with request(description) -> bool.
    """

    # Tests can set this flag to False to exercise the missing-Playwright path.
    _force_unavailable = False

    def __init__(self, profile_dir, gate=None):
        self.profile_dir = Path(profile_dir)
        self.gate = gate
        self._playwright = None
        self._context = None
        self._page = None

    def available(self):
        """Whether Playwright is installed."""
        if self._force_unavailable:
            return False
        try:
            import playwright  # noqa: F401
        except Exception:
            return False
        return True

    def _ensure_page(self):
        """Prepare the page. Returns (page, error_string)."""
        if not self.available():
            return None, PLAYWRIGHT_MISSING
        if self._page is not None:
            return self._page, None
        try:
            from playwright.sync_api import sync_playwright

            self.profile_dir.mkdir(parents=True, exist_ok=True)
            self._playwright = sync_playwright().start()
            self._context = self._playwright.chromium.launch_persistent_context(
                str(self.profile_dir), headless=False
            )
            pages = self._context.pages
            self._page = pages[0] if pages else self._context.new_page()
            return self._page, None
        except Exception as exc:
            self.close()
            return None, (
                f"Could not open the browser. (error: {exc})\n"
                "If Chromium has not been downloaded yet, run: playwright install chromium"
            )

    def open(self, url):
        url = (url or "").strip()
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            return "Please provide a valid http:// or https:// URL."
        page, error = self._ensure_page()
        if error:
            return error
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=30000)
            return f"Page opened: {page.title()} ({page.url})"
        except Exception as exc:
            return f"Could not open the page: {url} (error: {exc})"

    def read_text(self):
        page, error = self._ensure_page()
        if error:
            return error
        try:
            text = page.inner_text("body")
            title = page.title()
        except Exception as exc:
            return f"Could not read the page text. (error: {exc})"
        text = (text or "").strip()
        if len(text) > _MAX_TEXT_CHARS:
            text = text[:_MAX_TEXT_CHARS].rstrip() + "\n\n... (remaining text truncated)"
        return f"Title: {title or '(no title)'}\n\n{text or '(empty page)'}"

    def click(self, selector):
        page, error = self._ensure_page()
        if error:
            return error
        try:
            page.click(selector, timeout=10000)
            return f"Clicked: {selector} (current page: {page.url})"
        except Exception as exc:
            return f"Click failed: {selector} (error: {exc})"

    def fill(self, selector, text):
        page, error = self._ensure_page()
        if error:
            return error
        try:
            page.fill(selector, text, timeout=10000)
            return f"Filled: {selector}"
        except Exception as exc:
            return f"Could not fill the field: {selector} (error: {exc})"

    def submit(self, selector):
        """Form submit / final button - approval first, then click."""
        if self.gate is None or not self.gate.request(
            f"Submit/click in the browser: {selector}"
        ):
            return "Submit cancelled - approval was not granted. Nothing was sent."
        return self.click(selector)

    def screenshot(self, path):
        page, error = self._ensure_page()
        if error:
            return error
        try:
            target = Path(path)
            if target.parent and str(target.parent) not in ("", "."):
                target.parent.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(target))
            return f"Screenshot saved: {target}"
        except Exception as exc:
            return f"Could not take the screenshot. (error: {exc})"

    def close(self):
        try:
            if self._context is not None:
                self._context.close()
        except Exception:
            pass
        try:
            if self._playwright is not None:
                self._playwright.stop()
        except Exception:
            pass
        self._context = None
        self._page = None
        self._playwright = None
        return "Browser closed."
