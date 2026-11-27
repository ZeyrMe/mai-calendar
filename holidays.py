"""Static annual China holiday JSON sync and local disk cache."""

from __future__ import annotations

import asyncio
import ipaddress
import json
import os
import tempfile
import time
from datetime import date, datetime
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from .network import read_endpoint, verification_page

MAX_HOLIDAY_BYTES = 512 * 1024


def validate_public_url(url: str) -> str:
    parsed = urlsplit(url.strip())
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("节假日数据源必须是有效的 http/https 地址")
    host = parsed.hostname.rstrip(".").lower()
    if (
        "%" in host
        or host == "localhost"
        or host.endswith((".localhost", ".local", ".internal", ".home", ".lan"))
    ):
        raise ValueError("节假日数据源禁止使用内网或本地地址")
    try:
        addr = ipaddress.ip_address(host)
    except ValueError:
        if "." not in host:
            raise ValueError("节假日数据源禁止使用本地名称") from None
        return url
    if not addr.is_global or addr.is_multicast:
        raise ValueError("节假日数据源禁止使用非公网地址")
    return url


def parse_holiday_payload(year: int, raw: bytes, synced_at: str) -> dict:
    payload = json.loads(raw.decode("utf-8"))
    if not isinstance(payload, dict) or not isinstance(payload.get("days"), list):
        raise ValueError("年度节假日数据格式无效")
    if payload.get("year", year) != year or not payload["days"]:
        raise ValueError("节假日年份不符或没有条目")
    days: dict[str, dict] = {}
    for row in payload["days"]:
        if not isinstance(row, dict):
            raise ValueError("节假日条目格式无效")
        day_str = str(row.get("date") or "").strip()
        is_off = row.get("isOffDay")
        if not day_str or not isinstance(is_off, bool):
            raise ValueError("节假日日期或工作日标识无效")
        parsed = date.fromisoformat(day_str)
        if parsed.year != year or day_str in days:
            raise ValueError("节假日日期不属于该年或重复")
        days[day_str] = {
            "name": str(row.get("name") or "").strip()[:60],
            "is_off_day": is_off,
        }
    return {
        "schema_version": 1,
        "year": year,
        "synced_at": synced_at,
        "days": days,
    }


class HolidayStore:
    def __init__(self, directory: Path):
        self.directory = directory
        self.years: dict[int, dict] = {}
        self.retry_at: dict[int, float] = {}
        self.failures: dict[int, int] = {}
        self.lock = asyncio.Lock()

    def _year_path(self, year: int) -> Path:
        return self.directory / f"{year}.json"

    def load_year(self, year: int) -> bool:
        path = self._year_path(year)
        if not path.is_file():
            return False
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if (
                isinstance(loaded, dict)
                and loaded.get("year") == year
                and isinstance(loaded.get("days"), dict)
                and loaded["days"]
            ):
                self.years[year] = loaded
                return True
        except Exception:
            return False
        return False

    def load_from_disk(self, years: list[int]) -> None:
        for year in years:
            self.load_year(year)

    def _save_year(self, year: int, data: dict) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        fd, temp_name = tempfile.mkstemp(prefix=f".holiday-{year}-", dir=self.directory)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(data, handle, ensure_ascii=False)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp_name, self._year_path(year))
        finally:
            if os.path.exists(temp_name):
                os.unlink(temp_name)
        self.years[year] = data

    def has_year(self, year: int) -> bool:
        return year in self.years

    def lookup(self, day: date) -> dict | None:
        table = self.years.get(day.year)
        if not table:
            return None
        entry = table.get("days", {}).get(day.isoformat())
        if not entry:
            return None
        is_off = bool(entry.get("is_off_day"))
        name = str(entry.get("name") or "")
        title = name if is_off else (f"{name}调休补班" if name else "调休补班")
        return {
            "is_workday": not is_off,
            "is_off_day": is_off,
            "title": title,
            "name": name,
        }

    def should_refresh(self, year: int, now: datetime, refresh_interval_days: int) -> bool:
        if time.monotonic() < self.retry_at.get(year, 0):
            return False
        if year in self.failures:
            return True
        table = self.years.get(year)
        if not table:
            return True
        synced_at = table.get("synced_at") or ""
        try:
            age = (now - datetime.fromisoformat(synced_at)).total_seconds()
            return age >= refresh_interval_days * 86400
        except ValueError:
            return True

    def summary_text(self, current_year: int) -> str:
        parts = []
        for year in (current_year, current_year + 1):
            parts.append(f"{year}({'已同步' if self.has_year(year) else '未同步'})")
        return "、".join(parts)

    async def _fetch_bytes(self, client: httpx.AsyncClient, url: str, timeout: float) -> bytes:
        _, body, _ = await read_endpoint(client, url, budget=timeout, max_bytes=MAX_HOLIDAY_BYTES)
        if verification_page(body):
            raise ValueError("节假日源返回验证页")
        return body

    async def sync_year(
        self,
        year: int,
        feed_urls: list[str],
        *,
        timeout_seconds: float = 8.0,
        now: datetime | None = None,
        client_factory=None,
        total_timeout=20,
    ) -> bool:
        synced_at = (now or datetime.now().astimezone()).isoformat()
        async with self.lock:
            async with (client_factory or httpx.AsyncClient)() as client:
                deadline = asyncio.get_running_loop().time() + total_timeout
                for template in feed_urls:
                    remaining = deadline - asyncio.get_running_loop().time()
                    if remaining <= 0:
                        break
                    if "{year}" not in template:
                        continue
                    try:
                        url = template.replace("{year}", str(year))
                        raw = await self._fetch_bytes(client, url, min(remaining, timeout_seconds))
                        parsed = parse_holiday_payload(year, raw, synced_at)
                        await asyncio.to_thread(self._save_year, year, parsed)
                    except (httpx.HTTPError, TimeoutError, ValueError, OSError):
                        continue
                    self.failures.pop(year, None)
                    self.retry_at.pop(year, None)
                    return True
            delays = (600, 3600, 21600, 86400)
            tries = self.failures[year] = min(len(delays), self.failures.get(year, 0) + 1)
            self.retry_at[year] = time.monotonic() + delays[tries - 1]
            return False
