import os
import sys
import asyncio
import json
import logging
import re
import pandas as pd
from typing import List, Set, Optional, Tuple, Dict
from urllib.parse import urljoin, urlparse
from playwright.async_api import async_playwright
from playwright_stealth import Stealth
from bs4 import BeautifulSoup
import trafilatura
import httpx
import random
from itables import show
from dotenv import load_dotenv

# Load environment variables
load_dotenv(dotenv_path="research/.env")
load_dotenv(dotenv_path=".env")

# Setup Logging
logger = logging.getLogger("BROWSER_AUDIT")
logger.setLevel(logging.INFO)
handler = logging.StreamHandler(sys.stdout)
handler.setFormatter(logging.Formatter("%(asctime)s | %(levelname)s | %(message)s"))
if not logger.handlers:
    logger.addHandler(handler)


class PlaywrightCrawlerAsync:
    def __init__(self, page_limit=3):
        self.visited_urls = set()
        self.queue = []
        self.page_limit = page_limit
        self.results = []
        self.links_found = []
        self.preferred_netloc = ""
        self.robots_content = ""
        self.protocol_consistent = True

    async def run(self, start_url: str):
        async with async_playwright() as p:
            logger.info("[SETUP] Launching Chromium browser...")
            # Launch with more realistic setup
            browser = await p.chromium.launch(
                headless=True,
                args=[
                    "--disable-blink-features=AutomationControlled",
                    "--no-sandbox",
                    "--disable-infobars",
                ],
            )
            # Randomize viewport slightly
            width = 1920 + random.randint(-100, 100)
            height = 1080 + random.randint(-100, 100)
            logger.info(
                f"[SETUP] Creating browser context with viewport {width}x{height}"
            )

            context = await browser.new_context(
                user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36",
                viewport={"width": width, "height": height},
                java_script_enabled=True,
                extra_http_headers={
                    "Accept-Language": "en-US,en;q=0.9",
                    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7",
                    "Sec-Fetch-Site": "none",
                    "Sec-Fetch-Mode": "navigate",
                    "Sec-Fetch-User": "?1",
                    "Sec-Fetch-Dest": "document",
                },
            )

            page = await context.new_page()
            stealth = Stealth()
            logger.info("[SETUP] Applying stealth evasions to page...")
            await stealth.apply_stealth_async(page)

            # Diverse referers
            referers = [
                "https://www.google.com/",
                "https://www.bing.com/",
                "https://duckduckgo.com/",
            ]
            target_referer = random.choice(referers)
            logger.info(f"[INIT] Accessing {start_url} via {target_referer}")

            try:
                # Set a referer before navigation
                await page.set_extra_http_headers({"Referer": target_referer})

                # Slow down the initial visit
                initial_wait = random.uniform(2.0, 5.0)
                logger.info(
                    f"[STEALTH] Pausing for {initial_wait:.2f}s before navigation..."
                )
                await asyncio.sleep(initial_wait)

                logger.info(f"[NAV] Navigating to {start_url}...")
                res = await page.goto(
                    start_url, wait_until="domcontentloaded", timeout=90000
                )

                # Jitter mouse a bit
                logger.info("[STEALTH] Performing mouse jitter maneuvers...")
                for _ in range(3):
                    await page.mouse.move(
                        random.randint(0, 500), random.randint(0, 500)
                    )
                    await asyncio.sleep(random.uniform(0.1, 0.4))

                title = await page.title()
                status = res.status if res else "None"
                logger.info(f"[SCAN] Current Page - Status: {status} | Title: {title}")

                # Block Detection
                block_signs = [
                    "Access Denied",
                    "Just a moment",
                    "Pardon Our Interruption",
                    "Security Check",
                ]
                if any(sign in title for sign in block_signs) or (
                    res and res.status == 403
                ):
                    logger.warning(
                        f"[BLOCK] Blocked at {start_url}. Capturing diagnostic data."
                    )
                    screenshot_path = os.path.join(
                        os.path.dirname(os.path.abspath(__file__)),
                        "block_diagnostic.png",
                    )
                    await page.screenshot(path=screenshot_path)
                    logger.info(f"[DIAG] Screenshot saved to {screenshot_path}")

                    # Try one retry after a long pause and scroll
                    retry_wait = 10.0
                    logger.info(
                        f"[RETRY] Cooling down for {retry_wait}s before attempt 2..."
                    )
                    await asyncio.sleep(retry_wait)

                    logger.info("[RETRY] Scrolling to simulate human interaction...")
                    await page.evaluate("window.scrollBy(0, 100)")

                    logger.info(f"[RETRY] Re-navigating to {start_url}...")
                    res = await page.goto(
                        start_url, wait_until="networkidle", timeout=60000
                    )
                    title = await page.title()
                    logger.info(
                        f"[RETRY SCAN] Status: {res.status if res else 'None'} | Title: {title}"
                    )

                # If still blocked, exit gracefully but log it
                if any(sign in title for sign in block_signs):
                    logger.error(
                        "[BLOCK] Persistent block detected. Crawl results may be limited."
                    )

                post_nav_wait = random.uniform(3.0, 7.0)
                logger.info(
                    f"[STEALTH] Pausing for {post_nav_wait:.2f}s post-navigation..."
                )
                await asyncio.sleep(post_nav_wait)

                logger.info("[STEALTH] Performing smooth scroll to bottom context...")
                await page.evaluate("window.scrollTo({top: 500, behavior: 'smooth'})")
                await asyncio.sleep(random.uniform(2.0, 4.0))

                final_url = page.url
                parsed = urlparse(final_url)
                self.preferred_netloc = parsed.netloc
                self.protocol_consistent = parsed.scheme == "https"

                self.queue.append((final_url, 0))
            except Exception as e:
                logger.error(f"[INIT] Critical navigation error: {e}")
                await browser.close()
                return self

            # Crawl loop with high latency
            while self.queue and len(self.visited_urls) < self.page_limit:
                url, depth = self.queue.pop(0)
                if url in self.visited_urls:
                    continue

                # Random delay between pages
                delay = random.uniform(5.0, 12.0)
                logger.info(
                    f"[CRAWL] Deep Scan: Waiting {delay:.2f}s before accessing {url}..."
                )
                await asyncio.sleep(delay)

                try:
                    logger.info(f"[NAV] Accessing internal link: {url}")
                    res = await page.goto(url, wait_until="networkidle", timeout=60000)
                    if res and res.status == 200:
                        logger.info(
                            f"[SCAN] Successfully loaded {url}. Processing content..."
                        )
                        html = await page.content()
                        await self.process_page(url, html, res.status)
                        await self.extract_links(html, url, depth)
                        self.visited_urls.add(url)
                    else:
                        logger.warning(
                            f"[SCAN] Failed to load {url} - Status: {res.status if res else 'Unknown'}"
                        )
                except Exception as e:
                    logger.error(f"[CRAWL] Error for {url}: {e}")

            logger.info("[FINISH] Closing browser and context.")
            await browser.close()
        return self

    async def process_page(self, url: str, html: str, status: int):
        soup = BeautifulSoup(html, "lxml")
        main_content = trafilatura.extract(html) or " ".join(
            [p.get_text() for p in soup.find_all("p")]
        )

        schemas = []
        for tag in soup.find_all("script", type="application/ld+json"):
            try:
                ld = json.loads(tag.string)
                if isinstance(ld, dict):
                    schemas.append(ld.get("@type"))
            except:
                continue

        data = {
            "url": url,
            "status_code": status,
            "title": soup.title.string.strip() if soup.title else None,
            "h1s": [h1.get_text(strip=True) for h1 in soup.find_all("h1")],
            "h2s": [h2.get_text(strip=True) for h2 in soup.find_all("h2")],
            "h3s": [h3.get_text(strip=True) for h3 in soup.find_all("h3")],
            "word_count": len(main_content.split()),
            "og": {
                tag.get("property"): tag.get("content")
                for tag in soup.find_all("meta", property=re.compile(r"^og:"))
            },
            "schemas": [s for s in list(set(schemas)) if s],
        }
        self.results.append(data)

    async def extract_links(self, html: str, current_url: str, depth: int):
        soup = BeautifulSoup(html, "lxml")
        for a in soup.find_all("a", href=True):
            link = a["href"]
            try:
                abs_link = urljoin(current_url, link).split("#")[0].rstrip("/")
                if urlparse(abs_link).netloc == self.preferred_netloc:
                    if abs_link not in self.visited_urls and abs_link not in [
                        q[0] for q in self.queue
                    ]:
                        self.queue.append((abs_link, depth + 1))
            except:
                continue


class FullAuditAnalyzerBrowser:
    def __init__(self, crawler: PlaywrightCrawlerAsync):
        self.crawler = crawler
        self.audit_results = []
        self.performance_data = []

    def log_check(
        self,
        name,
        status,
        severity,
        message,
        suggestion="Keep it up!",
        url="Global",
        category="SEO",
    ):
        self.audit_results.append(
            {
                "Category": category,
                "Check Name": name,
                "Status": "✅ PASS" if status else "❌ FAIL",
                "Severity": severity,
                "Message": message,
                "Suggestion": suggestion,
                "URL": url,
            }
        )

    async def run_audit(self, psi_api_key: Optional[str] = None):
        pages = self.crawler.results
        if not pages:
            logger.error("No pages found to audit.")
            return

        self.log_check(
            "6.1 robots.txt",
            bool(self.crawler.robots_content),
            "High",
            "Found" if self.crawler.robots_content else "Missing",
            "",
        )

        for p in pages:
            u = p["url"]
            self.log_check(
                "6.2 Title",
                bool(p["title"]),
                "High",
                "Present" if p["title"] else "Missing",
                "",
                u,
            )
            self.log_check(
                "7.2 Chunkability",
                (len(p["h2s"]) + len(p["h3s"])) > 0,
                "Low",
                "Headers found",
                "",
                u,
                "GEO",
            )

        # PSI
        if pages:
            u = pages[0]["url"]
            logger.info(f"[PSI] Auditing {u}...")
            api_url = f"https://www.googleapis.com/pagespeedonline/v5/runPagespeed?url={u}&strategy=mobile"
            if psi_api_key:
                api_url += f"&key={psi_api_key}"
            try:
                async with httpx.AsyncClient() as client:
                    r = await client.get(api_url, timeout=60.0)
                    perf = (
                        r.json()["lighthouseResult"]["categories"]["performance"][
                            "score"
                        ]
                        * 100
                    )
                    self.performance_data.append({"URL": u, "Perf": round(perf)})
            except Exception as e:
                logger.warning(f"PSI Failed: {e}")

    def save_results(self, output_filename="audit_output.json"):
        script_dir = os.path.dirname(os.path.abspath(__file__))
        output_file = os.path.join(script_dir, output_filename)
        data = {
            "summary": "BROWSER AUDIT COMPLETE",
            "performance": self.performance_data,
            "results": self.audit_results,
        }
        with open(output_file, "w") as f:
            json.dump(data, f)
        logger.info(f"Results saved to {output_file}")


async def main():
    target = "https://wikipedia.org"
    api_key = os.getenv("PSI_API_KEY")

    crawler = PlaywrightCrawlerAsync(page_limit=2)
    await crawler.run(target)

    analyzer = FullAuditAnalyzerBrowser(crawler)
    await analyzer.run_audit(psi_api_key=api_key)
    analyzer.save_results()


if __name__ == "__main__":
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())
    asyncio.run(main())
