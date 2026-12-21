"""Blanc browser tools - web search, page fetch, optional Playwright automation.

Stdlib only. Playwright optional hai, lazy import hota hai.
User-facing strings Roman Hinglish me hain.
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
    "Browser automation ke liye Playwright installed nahi hai, Lavish.\n"
    "Install karne ke liye ye do command chalao:\n"
    "  pip install playwright\n"
    "  playwright install chromium\n"
    "Uske baad Blanc browser khol payega. Tab tak web_search aur "
    "fetch_url_text bina Playwright ke chalte rahenge."
)


def _default_opener(url):
    """URL khol ke text wapas karta hai (utf-8, errors ignore)."""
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
    """DuckDuckGo redirect (//duckduckgo.com/l/?uddg=...) ko asal URL me badlo."""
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
    """DuckDuckGo html endpoint ke page se results nikalo.

    Wapas: list of dicts {title, url, snippet}
    """
    if not html_text:
        return []
    results = []

    # Har result block: result__a anchor + uske baad wala result__snippet.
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
        # Anchor ke baad aane wala pehla snippet, agle anchor se pehle wala.
        next_start = anchors[index + 1].start() if index + 1 < len(anchors) else len(html_text)
        for snip in snippets:
            if match.end() <= snip.start() < next_start:
                snippet = _clean_text(snip.group(1))
                break
        results.append({"title": title, "url": url, "snippet": snippet})
    return results


def web_search(query, max_results=5, opener=None):
    """DuckDuckGo se keyless web search. Kabhi raise nahi karta."""
    query = (query or "").strip()
    if not query:
        return "Search ke liye kuch likho to sahi, Lavish. Query khaali hai."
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
            f"Web search nahi ho paya, Lavish. Internet check karo ya thodi der baad try karo. "
            f"(error: {exc})"
        )
    try:
        results = parse_duckduckgo_html(page)[:max_results]
    except Exception as exc:
        return f"Search results padh nahi paya, Lavish. (error: {exc})"
    if not results:
        return f"'{query}' ke liye koi result nahi mila, Lavish. Kuch aur shabdon me try karo."
    lines = [f"'{query}' ke search results:"]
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
    """Raw HTML se (title, text) nikalo. Script/style hat jata hai."""
    if not raw_html:
        return ("", "")
    parser = _PageExtractor()
    try:
        parser.feed(raw_html)
        parser.close()
    except Exception:
        # Parser fail ho to simple regex fallback.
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
    """Kisi http/https page ka title + text lao. Kabhi raise nahi karta."""
    url = (url or "").strip()
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return "Sirf http:// ya https:// wala sahi URL do, Lavish. Ye URL nahi chalega."
    fetch = opener or _default_opener
    try:
        page = fetch(url)
    except Exception as exc:
        return f"Page khul nahi paya, Lavish: {url}\nInternet ya URL check karo. (error: {exc})"
    title, text = extract_page(page)
    if len(text) > _MAX_TEXT_CHARS:
        text = text[:_MAX_TEXT_CHARS].rstrip() + "\n\n... (aage ka text kata gaya hai)"
    if not text:
        text = "(page par padhne layak text nahi mila)"
    return f"Title: {title or '(bina title)'}\n\n{text}"


class BrowserAutomation:
    """Optional Playwright browser. Persistent profile se login session bacha rehta hai.

    Playwright na ho to har method install instructions deta hai, raise nahi karta.
    gate: ApprovalGate jaisa object jisme request(description) -> bool ho.
    """

    # Tests is flag ko False karke missing-playwright wala rasta check kar sakte hain.
    _force_unavailable = False

    def __init__(self, profile_dir, gate=None):
        self.profile_dir = Path(profile_dir)
        self.gate = gate
        self._playwright = None
        self._context = None
        self._page = None

    def available(self):
        """Playwright installed hai ya nahi."""
        if self._force_unavailable:
            return False
        try:
            import playwright  # noqa: F401
        except Exception:
            return False
        return True

    def _ensure_page(self):
        """Page taiyaar karo. (page, error_string) wapas karta hai."""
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
                f"Browser khul nahi paya, Lavish. (error: {exc})\n"
                "Agar Chromium download nahi hua hai to chalao: playwright install chromium"
            )

    def open(self, url):
        url = (url or "").strip()
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            return "Sirf http:// ya https:// wala sahi URL do, Lavish."
        page, error = self._ensure_page()
        if error:
            return error
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=30000)
            return f"Page khul gaya: {page.title()} ({page.url})"
        except Exception as exc:
            return f"Page khul nahi paya, Lavish: {url} (error: {exc})"

    def read_text(self):
        page, error = self._ensure_page()
        if error:
            return error
        try:
            text = page.inner_text("body")
            title = page.title()
        except Exception as exc:
            return f"Page ka text padh nahi paya, Lavish. (error: {exc})"
        text = (text or "").strip()
        if len(text) > _MAX_TEXT_CHARS:
            text = text[:_MAX_TEXT_CHARS].rstrip() + "\n\n... (aage ka text kata gaya hai)"
        return f"Title: {title or '(bina title)'}\n\n{text or '(khaali page)'}"

    def click(self, selector):
        page, error = self._ensure_page()
        if error:
            return error
        try:
            page.click(selector, timeout=10000)
            return f"Click ho gaya: {selector} (ab page: {page.url})"
        except Exception as exc:
            return f"Click nahi ho paya, Lavish: {selector} (error: {exc})"

    def fill(self, selector, text):
        page, error = self._ensure_page()
        if error:
            return error
        try:
            page.fill(selector, text, timeout=10000)
            return f"Bhar diya: {selector}"
        except Exception as exc:
            return f"Field bhar nahi paya, Lavish: {selector} (error: {exc})"

    def submit(self, selector):
        """Form submit / final button - pehle approval, phir click."""
        if self.gate is None or not self.gate.request(
            f"Browser me submit/click karna hai: {selector}"
        ):
            return "Submit rok diya gaya, Lavish - approval nahi mila. Kuch bheja nahi gaya."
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
            return f"Screenshot save ho gaya: {target}"
        except Exception as exc:
            return f"Screenshot nahi ban paya, Lavish. (error: {exc})"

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
        return "Browser band ho gaya, Lavish."
