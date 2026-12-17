from __future__ import annotations

import sys
import threading
import time
from urllib.parse import quote

import requests

from notion_mirror import messages

NOTION_RETRY_ATTEMPTS = 4
NOTION_RETRY_BACKOFF_SECONDS = 1.5


def is_live_page(page: dict) -> bool:
    return not page.get("in_trash", False) and not page.get("archived", False)


class RateLimiter:
    def __init__(self, rate_per_second=2.8, burst=3):
        self.rate = rate_per_second
        self.capacity = self.tokens = burst
        self.updated = time.monotonic()
        self.paused_until = 0.0
        self.lock = threading.Lock()

    def pause_for(self, seconds):
        with self.lock:
            self.paused_until = max(self.paused_until, time.monotonic() + seconds)

    def acquire(self):
        while self.rate > 0:
            with self.lock:
                now = time.monotonic()
                self.tokens = min(self.capacity, self.tokens + (now - self.updated) * self.rate)
                self.updated = now
                delay = max(self.paused_until - now, (1 - self.tokens) / self.rate)
                if delay <= 0:
                    self.tokens -= 1
                    return
            time.sleep(delay)


class NotionClient:
    def __init__(
        self,
        api_key: str,
        *,
        rate_limit_rps: float = 2.8,
        notion_version: str = "2026-03-11",
        retry_attempts: int = NOTION_RETRY_ATTEMPTS,
        retry_backoff_seconds: float = NOTION_RETRY_BACKOFF_SECONDS,
    ) -> None:
        self.retry_attempts = retry_attempts
        self.retry_backoff_seconds = retry_backoff_seconds
        self.headers = {
            "Authorization": f"Bearer {api_key}",
            "Notion-Version": notion_version,
            "Content-Type": "application/json",
        }
        self.relation_property_cache: dict[tuple[str, str], list[dict]] = {}

        self.rate_limiter = RateLimiter(rate_limit_rps)
        self._local = threading.local()
        self._cache_lock = threading.Lock()

    def _session(self):
        if not hasattr(self._local, "session"):
            session = requests.Session()
            for scheme in ("https://", "http://"):
                session.mount(scheme, requests.adapters.HTTPAdapter(pool_connections=8, pool_maxsize=8))
            self._local.session = session
        return self._local.session

    def notion_request(
        self,
        method: str,
        url: str,
        *,
        json_body: dict | None = None,
        params: dict | None = None,
        timeout: int = 30,
        request_name: str = "Notion API",
    ) -> requests.Response:
        for attempt in range(1, self.retry_attempts + 1):
            try:
                self.rate_limiter.acquire()
                response = self._session().request(
                    method,
                    url,
                    headers=self.headers,
                    json=json_body,
                    params=params,
                    timeout=timeout,
                )
            except requests.RequestException as exc:
                if attempt >= self.retry_attempts:
                    raise
                wait_seconds = self.retry_backoff_seconds * attempt
                print(
                    messages.RETRY_TRANSPORT.format(
                        request_name=request_name,
                        attempt=attempt,
                        max_attempts=self.retry_attempts - 1,
                        exc_type=type(exc).__name__,
                        error=exc,
                    ),
                    file=sys.stderr,
                )
                time.sleep(wait_seconds)
                continue

            if response.ok:
                return response

            should_retry = response.status_code == 429 or 500 <= response.status_code < 600
            if should_retry:
                try:
                    wait_seconds = float(response.headers.get("Retry-After"))
                except (TypeError, ValueError):
                    wait_seconds = self.retry_backoff_seconds * attempt
                if response.status_code == 429:
                    self.rate_limiter.pause_for(wait_seconds)
            if should_retry and attempt < self.retry_attempts:
                print(
                    messages.RETRY_HTTP.format(
                        request_name=request_name,
                        attempt=attempt,
                        max_attempts=self.retry_attempts - 1,
                        status_code=response.status_code,
                    ),
                    file=sys.stderr,
                )
                if response.status_code != 429 or not self.rate_limiter.rate:
                    time.sleep(wait_seconds)
                continue

            if response.status_code == 404 and request_name.startswith("page "):
                response.raise_for_status()
            print(
                messages.REQUEST_ERROR.format(
                    request_name=request_name,
                    status_code=response.status_code,
                    body=response.text,
                ),
                file=sys.stderr,
            )
            response.raise_for_status()

        raise RuntimeError(f"{request_name} exhausted retries without a response")

    def query_data_source(
        self,
        data_source_id: str,
        *,
        sort_by_date: bool = False,
        label: str = "",
        limit: int | None = None,
        in_trash: bool | None = None,
        live_only: bool = True,
    ) -> list[dict]:
        sorts = [{"property": "날짜", "direction": "descending"}] if sort_by_date else None
        return self.query_data_source_filtered(
            data_source_id,
            sorts=sorts,
            label=label,
            limit=limit,
            in_trash=in_trash,
            live_only=live_only,
        )

    def query_data_source_filtered(
        self,
        data_source_id: str,
        *,
        filter_obj: dict | None = None,
        sorts: list[dict] | None = None,
        label: str = "",
        limit: int | None = None,
        live_only: bool = True,
        in_trash: bool | None = None,
    ) -> list[dict]:
        url = f"https://api.notion.com/v1/data_sources/{data_source_id}/query"
        pages: list[dict] = []
        has_more = True
        cursor: str | None = None
        while has_more:
            body: dict = {}
            if sorts is not None:
                body["sorts"] = sorts
            if filter_obj is not None:
                body["filter"] = filter_obj
            if in_trash:
                body["in_trash"] = True
            if limit is not None:
                remaining = limit - len(pages)
                if remaining <= 0:
                    break
                body["page_size"] = min(100, remaining)
            else:
                body["page_size"] = 100
            if cursor:
                body["start_cursor"] = cursor

            response = self.notion_request(
                "POST",
                url,
                json_body=body,
                timeout=30,
                request_name=f"{label or 'data source'} query",
            )
            data = response.json()
            batch = data["results"]
            if live_only:
                pages.extend(page for page in batch if is_live_page(page))
            else:
                pages.extend(batch)
            has_more = data.get("has_more", False)
            cursor = data.get("next_cursor")
            if limit is not None and len(pages) >= limit:
                return pages[:limit]
            if label and has_more:
                print(f"  {label}: {len(pages)}개 로드 중...", flush=True)
        return pages

    def get_blocks(self, block_id: str) -> list[dict]:
        url = f"https://api.notion.com/v1/blocks/{block_id}/children"
        blocks: list[dict] = []
        has_more = True
        cursor: str | None = None
        while has_more:
            params = {"page_size": 100}
            if cursor:
                params["start_cursor"] = cursor
            response = self.notion_request(
                "GET",
                url,
                params=params,
                timeout=30,
                request_name=f"block children {block_id}",
            )
            data = response.json()
            blocks.extend(data["results"])
            has_more = data.get("has_more", False)
            cursor = data.get("next_cursor")
        return blocks

    def get_page(self, page_id: str) -> dict:
        from notion_mirror.link_index import normalize_notion_page_id

        normalized_page_id = normalize_notion_page_id(page_id) or page_id
        url = f"https://api.notion.com/v1/pages/{normalized_page_id}"
        response = self.notion_request(
            "GET",
            url,
            timeout=30,
            request_name=f"page {normalized_page_id}",
        )
        return response.json()

    def get_relation_property_items(self, page_id: str, property_id: str) -> list[dict]:
        cache_key = (page_id, property_id)
        with self._cache_lock:
            cached = self.relation_property_cache.get(cache_key)
        if cached is not None:
            return cached

        url = f"https://api.notion.com/v1/pages/{page_id}/properties/{quote(property_id, safe='%')}"
        relations: list[dict] = []
        has_more = True
        cursor: str | None = None

        while has_more:
            params = {"page_size": 100}
            if cursor:
                params["start_cursor"] = cursor
            response = self.notion_request(
                "GET",
                url,
                params=params,
                timeout=30,
                request_name=f"relation property {page_id}/{property_id}",
            )
            data = response.json()

            if data.get("object") != "list":
                break

            for item in data.get("results", []):
                relation = item.get("relation")
                if relation and relation.get("id"):
                    relations.append({"id": relation["id"]})

            has_more = data.get("has_more", False)
            cursor = data.get("next_cursor")

        with self._cache_lock:
            self.relation_property_cache[cache_key] = relations
        return relations

    def get_page_or_none(self, page_id: str) -> dict | None:
        try:
            return self.get_page(page_id)
        except requests.HTTPError as exc:
            if exc.response is not None and exc.response.status_code == 404:
                return None
            raise
