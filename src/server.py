"""Zero-dependency stdlib HTTP server for the Daily News Dashboard."""

from __future__ import annotations

import json
import mimetypes
import threading
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from .config import WEB_DIR, load_categories, load_dotenv
from .gtm import annotate_digest_topics, build_gtm_for_digest
from .pipeline import compute_digest_audit, get_current_health_summary, run_refresh
from .rankings import get_rankings_for_categories
from .rankings_collector import refresh_boardgame_rankings, refresh_furniture_retail_trends
from .store import list_digest_dates, load_digest, load_read_state, update_read_state

_REFRESH_LOCK = threading.Lock()
_REFRESH_JOB: dict[str, Any] = {
    "status": "idle",
    "stage": "",
    "error": "",
    "rankings_warning": "",
    "result": None,
}


def _execute_refresh_task(cat: str) -> dict[str, Any]:
    """Execute full refresh + optional boardgame rankings update and return response payload."""
    res = run_refresh(category=cat)
    warnings: list[str] = []
    if cat in ("all", "boardgame"):
        try:
            refresh_boardgame_rankings()
        except Exception as exc:
            warnings.append(f"桌游实时榜单更新失败，已保留历史榜单：{str(exc)[:100]}")
    if cat in ("all", "furniture"):
        try:
            refresh_furniture_retail_trends()
        except Exception as exc:
            warnings.append(f"家具海外免费风向更新失败，已保留历史风向：{str(exc)[:100]}")
    rankings_warning = "；".join(warnings)
    digest = load_digest(res["date"])
    if digest:
        digest = annotate_digest_topics(digest)
    dates = list_digest_dates()
    read_map = load_read_state()
    rankings = get_rankings_for_categories(["furniture", "boardgame"])
    health_summary = res.get("health_summary") or get_current_health_summary()
    gtm = build_gtm_for_digest(digest, rankings) if digest else {}
    audit = compute_digest_audit(digest, health_summary) if digest else {}
    return {
        "ok": True,
        "summary": res,
        "digest": digest,
        "dates": dates,
        "read_ids": list(read_map.keys()),
        "rankings": rankings,
        "health_summary": health_summary,
        "gtm": gtm,
        "audit": audit,
        "rankings_warning": rankings_warning,
    }


def _run_refresh_background(cat: str) -> None:
    try:
        _REFRESH_JOB.update({"status": "running", "stage": "正在抓取信源并生成简报...", "error": "", "rankings_warning": "", "result": None})
        payload = _execute_refresh_task(cat)
        _REFRESH_JOB.update(
            {
                "status": "done",
                "stage": "刷新完成",
                "error": "",
                "rankings_warning": payload.get("rankings_warning", ""),
                "result": payload,
            }
        )
    except Exception as exc:
        _REFRESH_JOB.update({"status": "error", "stage": "刷新失败", "error": str(exc), "result": None})
    finally:
        _REFRESH_LOCK.release()


class DashboardHandler(BaseHTTPRequestHandler):
    """Serve static frontend assets and JSON API endpoints."""

    server_version = "DailyNewsDashboard/0.2"

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        # Keep console logs clean and readable
        print(f"[HTTP] {self.address_string()} - {format % args}")

    def _send_json(self, status: int, payload: Any) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _send_static(self, rel_path: str) -> None:
        clean_rel = rel_path.lstrip("/") or "index.html"
        target = (WEB_DIR / clean_rel).resolve()
        web_root = WEB_DIR.resolve()
        if web_root not in target.parents and target != web_root:
            self.send_error(HTTPStatus.FORBIDDEN, "Forbidden")
            return
        if not target.is_file():
            self.send_error(HTTPStatus.NOT_FOUND, "Not Found")
            return
        mime, _ = mimetypes.guess_type(str(target))
        content = target.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", f"{mime or 'application/octet-stream'}; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def _read_json_body(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        return json.loads(raw.decode("utf-8"))

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/api/health":
            self._send_json(HTTPStatus.OK, {"ok": True, "health_summary": get_current_health_summary()})
            return

        if path == "/api/refresh-status":
            self._send_json(HTTPStatus.OK, dict(_REFRESH_JOB))
            return

        if path == "/api/dates":
            dates = list_digest_dates()
            self._send_json(HTTPStatus.OK, {"dates": dates, "latest": dates[0] if dates else None})
            return

        if path == "/api/digest":
            qs = parse_qs(parsed.query)
            req_date = (qs.get("date") or [None])[0]
            digest = load_digest(req_date)
            if digest:
                digest = annotate_digest_topics(digest)
            dates = list_digest_dates()
            read_map = load_read_state()
            categories = [
                {"id": c.id, "label": c.label, "conclusion_title": c.conclusion_title}
                for c in load_categories()
            ]
            rankings = get_rankings_for_categories(["furniture", "boardgame"])
            health_summary = get_current_health_summary()
            gtm = build_gtm_for_digest(digest, rankings) if digest else {}
            audit = compute_digest_audit(digest, health_summary) if digest else {}
            self._send_json(
                HTTPStatus.OK,
                {
                    "digest": digest,
                    "dates": dates,
                    "read_ids": list(read_map.keys()),
                    "categories": categories,
                    "rankings": rankings,
                    "health_summary": health_summary,
                    "gtm": gtm,
                    "audit": audit,
                },
            )
            return

        self._send_static(path)

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/api/read-state":
            try:
                body = self._read_json_body()
                item_ids = body.get("item_ids") or []
                is_read = bool(body.get("read", True))
                if not isinstance(item_ids, list):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "item_ids must be a list"})
                    return
                state = update_read_state([str(i) for i in item_ids], is_read=is_read)
                self._send_json(HTTPStatus.OK, {"ok": True, "read_ids": list(state.keys())})
            except Exception as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return

        if path == "/api/refresh":
            if not _REFRESH_LOCK.acquire(blocking=False):
                self._send_json(HTTPStatus.CONFLICT, {"error": "刷新任务正在进行中，请稍候"})
                return
            try:
                body = self._read_json_body()
                cat = body.get("category") or "all"
                run_async = bool(body.get("async", False))
                if run_async:
                    _REFRESH_JOB.update({"status": "running", "stage": "已启动后台刷新...", "error": "", "rankings_warning": "", "result": None})
                    t = threading.Thread(target=_run_refresh_background, args=(cat,), daemon=True)
                    t.start()
                    self._send_json(HTTPStatus.ACCEPTED, {"ok": True, "status": "running", "stage": "已启动后台刷新..."})
                    return

                payload = _execute_refresh_task(cat)
                self._send_json(HTTPStatus.OK, payload)
                _REFRESH_LOCK.release()
            except Exception as exc:
                _REFRESH_LOCK.release()
                self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Unknown endpoint"})


def serve_dashboard(host: str = "127.0.0.1", port: int = 8787, open_browser: bool = False) -> None:
    """Start local dashboard HTTP server until interrupted."""
    load_dotenv()
    server = ThreadingHTTPServer((host, port), DashboardHandler)
    url = f"http://{host}:{port}"
    print(f"Daily News Dashboard listening at {url}")
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down server...")
    finally:
        server.server_close()
