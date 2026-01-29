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
            browser = await p.chromium.launch(headless=True)
            context = await browser.new_context(
                user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36",
                viewport={"width": 1920, "height": 1080},
            )

            page = await context.new_page()
            stealth = Stealth()
            await stealth.apply_stealth_async(page)

            logger.info(f"[INIT] Pinging {start_url}...")
            try:
                await page.goto(start_url, wait_until="domcontentloaded", timeout=60000)
                final_url = page.url
                parsed = urlparse(final_url)
                self.preferred_netloc = parsed.netloc
                self.protocol_consistent = parsed.scheme == "https"

                # Robots check via browser fetch
                robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
                try:
                    robots_res = await page.evaluate(
                        "async (url) => { try { const r = await fetch(url); return r.ok ? await r.text() : ''; } catch { return ''; } }",
                        robots_url,
                    )
                    if robots_res:
                        self.robots_content = robots_res
                except:
                    pass

                self.queue.append((final_url, 0))
            except Exception as e:
                logger.error(f"[INIT] Ping failed: {e}")
                await browser.close()
                return self

            while self.queue and len(self.visited_urls) < self.page_limit:
                url, depth = self.queue.pop(0)
                if url in self.visited_urls:
                    continue

                logger.info(f"[CRAWL] Accessing {url}...")
                try:
                    res = await page.goto(url, wait_until="networkidle", timeout=60000)
                    if res.status == 200:
                        html = await page.content()
                        await self.process_page(url, html, res.status)
                        await self.extract_links(html, url, depth)
                        self.visited_urls.add(url)
                except Exception as e:
                    logger.error(f"[CRAWL] Error for {url}: {e}")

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
    target = "https://brilliant-ai.co.uk"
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
