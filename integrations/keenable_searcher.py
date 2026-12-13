import asyncio
import json
import os
from typing import Any
from urllib.request import Request, urlopen

PUBLIC_SEARCH_URL = "https://api.keenable.ai/v1/search/public"
KEYED_SEARCH_URL = "https://api.keenable.ai/v1/search"
APP_TITLE = "metac-bot-template"
NO_RESULTS_TEXT = "No Keenable search results found."


def result_snippet(item: dict[str, Any]) -> str:
    """결과 하나에 붙은 설명 글(눈치봇 F094: 조사 글 길이 맞추기가 이 글을 잘라요)."""
    return item.get("description") or item.get("snippet") or ""


def format_result(
    rank: int, item: dict[str, Any], snippet: str | None = None, date_line: str | None = None
) -> str:
    """결과 하나를 글로. snippet을 주면 원래 설명 대신 그 글을 써요(F094, 잘린 설명).
    date_line을 주면 주소 줄 바로 아래에 그 줄을 넣어요(눈치봇 F026, bot/result_dates.py)."""
    title = item.get("title") or item.get("url") or "Untitled"
    url = item.get("url") or ""
    if snippet is None:
        snippet = result_snippet(item)
    if date_line:
        return f"{rank}. {title}\n   {url}\n   {date_line}\n   {snippet}".rstrip()
    return f"{rank}. {title}\n   {url}\n   {snippet}".rstrip()


def format_results(results: list[dict[str, Any]]) -> str:
    if not results:
        return NO_RESULTS_TEXT
    return "\n\n".join(
        format_result(rank, item) for rank, item in enumerate(results, start=1)
    )


class KeenableSearcher:
    """Keyless web search via Keenable. Optional KEENABLE_API_KEY raises limits."""

    def __init__(
        self,
        api_key: str | None = None,
        max_results: int = 10,
        timeout_seconds: int = 30,
    ) -> None:
        self.api_key = (api_key or os.getenv("KEENABLE_API_KEY") or "").strip() or None
        self.max_results = max(1, min(max_results, 50))
        self.timeout_seconds = timeout_seconds
        # 눈치봇(F025): 마지막 검색의 결과 수. 검색 전이면 None. 로그의 '검색 결과 수' 줄이 읽어요.
        self.last_result_count: int | None = None

    async def invoke(self, query: str) -> str:
        return await asyncio.to_thread(self.get_formatted_results, query)

    async def invoke_results(self, query: str) -> list[dict[str, Any]]:
        """눈치봇(F094): 글 대신 결과 목록을 돌려줘요. 조사 글 길이를 맞출 때 결과마다 설명을 자르려고요."""
        return await asyncio.to_thread(self.search_results, query)

    def search_results(self, query: str) -> list[dict[str, Any]]:
        self.last_result_count = None
        results = self._search(query)
        self.last_result_count = len(results)
        return results

    def get_formatted_results(self, query: str) -> str:
        return format_results(self.search_results(query))

    def _search(self, query: str) -> list[dict[str, Any]]:
        url = KEYED_SEARCH_URL if self.api_key else PUBLIC_SEARCH_URL
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "X-Keenable-Title": APP_TITLE,
        }
        payload = json.dumps(
            {"query": query, "max_results": self.max_results}
        ).encode("utf-8")
        request = Request(url, data=payload, headers=headers, method="POST")
        if self.api_key:
            request.add_unredirected_header("X-API-Key", self.api_key)
        with urlopen(request, timeout=self.timeout_seconds) as response:
            body = json.loads(response.read().decode("utf-8"))
        return [item for item in body["results"] if item.get("url")]
