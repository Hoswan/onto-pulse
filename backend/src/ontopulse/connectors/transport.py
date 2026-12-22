"""Shared HTTP transport for configured sources. Writes never use paging or retry."""

import hashlib
import ssl
import threading
import time
from collections.abc import Callable
from typing import Any
from urllib.parse import urljoin, urlsplit

import httpx

Row = dict[str, Any]

_TOKEN_CACHE_LOCK = threading.Lock()
_OAUTH_TOKEN_CACHE: dict[str, tuple[str, float]] = {}


def clear_token_cache() -> None:
    from ontopulse.connectors.resilience import get_circuit_breaker

    with _TOKEN_CACHE_LOCK:
        _OAUTH_TOKEN_CACHE.clear()
    get_circuit_breaker().clear_cached_tokens()


def tls(config: Row) -> ssl.SSLContext | bool:
    if not any(config.get(k) for k in ("client_cert", "ca_cert", "client_key")):
        return True
    ctx = ssl.create_default_context(cafile=config.get("ca_cert"))
    if config.get("client_cert"):
        ctx.load_cert_chain(config["client_cert"], config.get("client_key"))
    return ctx


def headers(config: Row, base: dict[str, str]) -> dict[str, str]:
    oauth = config.get("oauth2")
    if oauth:
        from ontopulse.connectors.resilience import get_circuit_breaker

        url = oauth["token_url"]
        if not url.startswith("https://"):
            raise ValueError("OAuth 令牌地址需要 HTTPS")
        cache_key = hashlib.sha256(
            f"{url}|{oauth['client_id']}|{oauth.get('scope', '')}".encode()
        ).hexdigest()
        cb = get_circuit_breaker()
        shared_tok = cb.get_cached_token(cache_key)
        if shared_tok:
            base["Authorization"] = "Bearer " + shared_tok
            return base
        now = time.monotonic()
        with _TOKEN_CACHE_LOCK:
            cached = _OAUTH_TOKEN_CACHE.get(cache_key)
        if cached and cached[1] > now:
            base["Authorization"] = "Bearer " + cached[0]
            return base
        with httpx.Client(timeout=10, verify=tls(config)) as client:
            payload = (
                client.post(
                    url,
                    auth=(oauth["client_id"], oauth["client_secret"]),
                    data={"grant_type": "client_credentials", "scope": oauth.get("scope", "")},
                )
                .raise_for_status()
                .json()
            )
            token = str(payload["access_token"])
            raw_exp = payload.get("expires_in", oauth.get("cache_ttl"))
        if raw_exp is not None:
            expires_in = float(raw_exp)
            if expires_in > 0:
                margin = min(60.0, expires_in * 0.1)
                ttl = max(5.0, expires_in - margin)
                with _TOKEN_CACHE_LOCK:
                    _OAUTH_TOKEN_CACHE[cache_key] = (token, now + ttl)
                cb.set_cached_token(cache_key, token, ttl)
        base["Authorization"] = "Bearer " + token
    return base


def drain(fetch: Callable[[Row], Any], args: Row, cfg: Row) -> Any:
    paging = cfg.get("pagination", {})
    field = paging.get("items")
    token = paging.get("next")
    result: list[Any] = []
    seen = set()
    for _ in range(min(int(paging.get("max_pages", 100)), 1000)):
        data = fetch(dict(args))
        if not isinstance(data, dict):
            if seen or field:
                raise ValueError("分页结构不一致")
            return data
        cursor = next(
            (
                data[k]
                for k in (
                    token,
                    "next_token",
                    "nextToken",
                    "next_cursor",
                    "nextCursor",
                    "next",
                    "@odata.nextLink",
                )
                if k and data.get(k) not in (None, "", False)
            ),
            None,
        )
        if not cursor and (data.get("hasMore") or data.get("has_more") or data.get("isTruncated")):
            raise ValueError("未获取完整结果")
        if not field and not seen and not cursor:
            return data
        items = data.get(field or "items")
        if not isinstance(items, list):
            raise ValueError("缺少分页数组")
        result.extend(items)
        if len(result) > 10000:
            raise ValueError("远端结果超出范围，请增加筛选条件")
        if not cursor:
            return result
        if not paging or not isinstance(cursor, (str, int)) or cursor in seen:
            raise ValueError("缺少游标配置或游标重复")
        seen.add(cursor)
        args = {**args, paging.get("param", "cursor"): cursor}
    raise ValueError("分页超限")


def rest_get(client: httpx.Client, url: str, args: Row, cfg: Row, auth: dict[str, str]) -> Any:
    def fetch(params: Row) -> Any:
        target = url
        if next_url := params.pop("__odata_link", None):
            target = urljoin(url, str(next_url))
            if (
                urlsplit(target)[:2] != urlsplit(url)[:2]
                or urlsplit(target).path != urlsplit(url).path
            ):
                raise ValueError("跨地址分页")
            params = {}
        response: httpx.Response | None = None
        for attempt in range(3):
            response = client.get(target, headers=auth, params=params or None)
            if response.status_code not in (429, 500, 502, 503, 504) or attempt == 2:
                break
            delay = response.headers.get("Retry-After", "")
            if delay and (not delay.isdigit() or int(delay) > 5):
                raise ValueError("服务限流，请稍后重试")
            time.sleep(float(delay) if delay else 0.2 * 2**attempt)
        assert response is not None
        response.raise_for_status()
        if response.status_code == 206 or "next" in response.links:
            raise ValueError("接口分页不完整")
        try:
            return response.json()
        except ValueError:
            if (
                "json" in response.headers.get("content-type", "").lower()
                or len(response.text) > 2000
            ):
                raise
            return response.text

    return drain(fetch, args, cfg)


def rest_post_query(
    client: httpx.Client,
    url: str,
    body: Row,
    cfg: Row,
    auth: dict[str, str],
    *,
    query_params: Row | None = None,
) -> Any:
    """Execute a read-only POST search query with retry on transient 429/5xx and pagination support."""

    def fetch(payload: Row) -> Any:
        response: httpx.Response | None = None
        for attempt in range(3):
            response = client.post(
                url, headers=auth, params=query_params or None, json=payload
            )
            if response.status_code not in (429, 500, 502, 503, 504) or attempt == 2:
                break
            delay = response.headers.get("Retry-After", "")
            if delay and (not delay.isdigit() or int(delay) > 5):
                raise ValueError("服务限流，请稍后重试")
            time.sleep(float(delay) if delay else 0.2 * 2**attempt)
        assert response is not None
        response.raise_for_status()
        try:
            return response.json()
        except ValueError:
            raise ValueError("远端 POST 查询响应不是合法 JSON") from None

    return drain(fetch, body, cfg)
