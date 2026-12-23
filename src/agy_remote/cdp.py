from __future__ import annotations

import asyncio
import base64
import json
import logging
from dataclasses import dataclass
from typing import Any, Protocol

import aiohttp

logger = logging.getLogger(__name__)


class CDPError(RuntimeError):
    pass


@dataclass(slots=True)
class CDPTarget:
    id: str
    title: str
    url: str
    type: str
    ws_url: str


class CDPTransport(Protocol):
    async def ensure_connected(self) -> CDPTarget: ...

    async def eval_js(self, expression: str, *, await_promise: bool = True) -> Any: ...

    async def screenshot_png(self, clip: dict[str, float] | None = None) -> bytes: ...

    async def insert_text(self, text: str) -> None: ...

    async def press_enter(self) -> None: ...

    async def press_escape(self) -> None: ...

    async def click_at(self, x: float, y: float) -> None: ...

    async def hover_at(self, x: float, y: float) -> None: ...

    async def clear_focused_input(self) -> None: ...

    async def set_intercept_file_chooser(self, enabled: bool) -> None: ...

    async def wait_for_event(self, method: str, timeout: float = 5.0) -> dict[str, Any]: ...

    async def set_file_input_files(
        self,
        files: list[str],
        *,
        selector: str | None = None,
        backend_node_id: int | None = None,
    ) -> None: ...


class AsyncCDPClient:
    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 9222,
        target_filter: str = "Antigravity",
        request_timeout: float = 20.0,
    ) -> None:
        self.host = host
        self.port = port
        self.target_filter = target_filter
        self.request_timeout = request_timeout

        self._session: aiohttp.ClientSession | None = None
        self._ws: aiohttp.ClientWebSocketResponse | None = None
        self._target: CDPTarget | None = None
        self._reader_task: asyncio.Task[None] | None = None
        self._pending: dict[int, asyncio.Future[dict[str, Any]]] = {}
        self._event_waiters: dict[str, list[asyncio.Future[dict[str, Any]]]] = {}
        self._next_id = 0
        self._connect_lock = asyncio.Lock()

    @property
    def base_url(self) -> str:
        return f"http://{self.host}:{self.port}"

    @property
    def current_target(self) -> CDPTarget | None:
        return self._target

    @property
    def is_connected(self) -> bool:
        return self._ws is not None and not self._ws.closed

    async def _ensure_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            timeout = aiohttp.ClientTimeout(total=self.request_timeout)
            self._session = aiohttp.ClientSession(timeout=timeout)
        return self._session

    async def list_targets(self) -> list[CDPTarget]:
        session = await self._ensure_session()
        url = f"{self.base_url}/json/list"
        try:
            async with session.get(url) as resp:
                if resp.status != 200:
                    raise CDPError(f"CDP target list failed with HTTP {resp.status} at {url}")
                raw_items = await resp.json()
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as exc:
            raise CDPError(
                f"Cannot reach Antigravity CDP at {self.base_url}. "
                f"Ensure Antigravity 2.0 was launched with --remote-debugging-port={self.port}."
            ) from exc
        except ValueError as exc:
            raise CDPError(f"CDP target list returned invalid JSON at {url}") from exc

        targets: list[CDPTarget] = []
        for item in raw_items:
            ws_url = item.get("webSocketDebuggerUrl")
            if not ws_url:
                continue
            targets.append(
                CDPTarget(
                    id=str(item.get("id", "")),
                    title=str(item.get("title", "")),
                    url=str(item.get("url", "")),
                    type=str(item.get("type", "")),
                    ws_url=str(ws_url),
                )
            )
        return targets

    def pick_target(self, targets: list[CDPTarget]) -> CDPTarget:
        pages = [
            t
            for t in targets
            if t.type == "page" and not t.url.startswith("devtools://")
        ]
        if not pages:
            raise CDPError("No debuggable Antigravity page targets found over CDP.")

        candidates = [
            t
            for t in pages
            if "/view/mcp-app" not in t.url.lower()
            and t.url
            and t.url != "about:blank"
            and not t.url.lower().startswith("data:")
        ]
        pool = candidates or pages

        needle = self.target_filter.strip().lower()
        if needle:
            for target in pool:
                if needle in target.title.lower() or needle in target.url.lower():
                    return target

        for target in pool:
            if target.url and target.url != "about:blank" and not target.url.startswith("data:"):
                return target
        return pool[0]

    async def ensure_connected(self) -> CDPTarget:
        if self.is_connected and self._target is not None:
            return self._target

        async with self._connect_lock:
            if self.is_connected and self._target is not None:
                return self._target
            await self._disconnect_ws_only()
            targets = await self.list_targets()
            target = self.pick_target(targets)
            session = await self._ensure_session()
            logger.info("Connecting to CDP target: %r (%s)", target.title, target.url)
            try:
                ws = await session.ws_connect(
                    target.ws_url,
                    max_msg_size=64 * 1024 * 1024,
                    heartbeat=20.0,
                )
                self._ws = ws
                self._reader_task = asyncio.create_task(self._read_loop(), name="cdp-reader")
                for method in ("Runtime.enable", "Page.enable"):
                    self._raise_on_error(method, await self._request(ws, method, {}))
            except (CDPError, aiohttp.ClientError, asyncio.TimeoutError, OSError) as exc:
                await self._disconnect_ws_only()
                raise CDPError(f"CDP handshake with {target.title!r} failed: {exc!r}") from exc
            self._target = target
            return target

    async def _request(
        self,
        ws: aiohttp.ClientWebSocketResponse,
        method: str,
        params: dict[str, Any],
    ) -> dict[str, Any]:
        self._next_id += 1
        msg_id = self._next_id
        fut: asyncio.Future[dict[str, Any]] = asyncio.get_running_loop().create_future()
        self._pending[msg_id] = fut
        try:
            await ws.send_json({"id": msg_id, "method": method, "params": params})
            return await asyncio.wait_for(fut, timeout=self.request_timeout)
        finally:
            self._pending.pop(msg_id, None)

    @staticmethod
    def _raise_on_error(method: str, response: dict[str, Any]) -> None:
        if "error" in response:
            err = response["error"]
            raise CDPError(f"CDP {method} error {err.get('code')}: {err.get('message')}")

    async def _read_loop(self) -> None:
        ws = self._ws
        if ws is None:
            return
        try:
            async for msg in ws:
                if msg.type == aiohttp.WSMsgType.TEXT:
                    payload = json.loads(msg.data)
                    msg_id = payload.get("id")
                    if msg_id is not None:
                        fut = self._pending.pop(int(msg_id), None)
                        if fut is not None and not fut.done():
                            fut.set_result(payload)
                    elif "method" in payload:
                        method_name = str(payload["method"])
                        waiters = self._event_waiters.pop(method_name, [])
                        params = payload.get("params") or {}
                        for w in waiters:
                            if not w.done():
                                w.set_result(params)
                elif msg.type in (aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.ERROR):
                    break
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("CDP WebSocket reader stopped: %s", exc)
        finally:
            self._fail_pending(CDPError("CDP WebSocket disconnected."))

    def _fail_pending(self, exc: Exception) -> None:
        for fut in self._pending.values():
            if not fut.done():
                fut.set_exception(exc)
        self._pending.clear()
        for waiters in self._event_waiters.values():
            for w in waiters:
                if not w.done():
                    w.set_exception(exc)
        self._event_waiters.clear()

    async def _disconnect_ws_only(self) -> None:
        if self._reader_task is not None:
            self._reader_task.cancel()
            try:
                await self._reader_task
            except asyncio.CancelledError:
                pass
            self._reader_task = None
        if self._ws is not None:
            try:
                await self._ws.close()
            except Exception:
                pass
            self._ws = None
        self._target = None
        self._fail_pending(CDPError("CDP connection closed."))

    async def close(self) -> None:
        await self._disconnect_ws_only()
        if self._session is not None and not self._session.closed:
            await self._session.close()
            self._session = None

    async def send(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        retry: bool = True,
    ) -> dict[str, Any]:
        for attempt in range(2 if retry else 1):
            await self.ensure_connected()
            ws = self._ws
            if ws is None or ws.closed:
                if attempt == 0 and retry:
                    await self._disconnect_ws_only()
                    continue
                raise CDPError("CDP WebSocket is closed.")

            try:
                response = await self._request(ws, method, params or {})
            except (CDPError, aiohttp.ClientError, asyncio.TimeoutError, ConnectionError) as exc:
                await self._disconnect_ws_only()
                if attempt == 0 and retry:
                    logger.info("Retrying CDP command %s after reconnect...", method)
                    continue
                raise CDPError(f"CDP command {method} failed: {exc}") from exc

            self._raise_on_error(method, response)
            return response.get("result", {})

        raise CDPError(f"CDP command {method} failed after retry.")

    async def eval_js(self, expression: str, *, await_promise: bool = True) -> Any:
        result = await self.send(
            "Runtime.evaluate",
            {
                "expression": expression,
                "returnByValue": True,
                "awaitPromise": await_promise,
                "userGesture": True,
            },
        )
        if "exceptionDetails" in result:
            details = result["exceptionDetails"]
            desc = (
                details.get("exception", {}).get("description")
                or details.get("text")
                or "Unknown JS exception"
            )
            raise CDPError(f"JS evaluation error: {desc}")
        return result.get("result", {}).get("value")

    async def screenshot_png(self, clip: dict[str, float] | None = None) -> bytes:
        params: dict[str, Any] = {"format": "png", "fromSurface": True}
        if clip is not None:
            params["clip"] = {
                "x": max(0.0, float(clip["x"])),
                "y": max(0.0, float(clip["y"])),
                "width": max(1.0, float(clip["width"])),
                "height": max(1.0, float(clip["height"])),
                "scale": 1.0,
            }
        result = await self.send("Page.captureScreenshot", params)
        data_b64 = result.get("data")
        if not data_b64:
            raise CDPError("CDP Page.captureScreenshot returned empty image data.")
        return base64.b64decode(data_b64)

    async def insert_text(self, text: str) -> None:
        await self.send("Input.insertText", {"text": text})

    async def press_enter(self) -> None:
        for event_type in ("rawKeyDown", "char", "keyUp"):
            params: dict[str, Any] = {
                "type": event_type,
                "key": "Enter",
                "code": "Enter",
                "windowsVirtualKeyCode": 13,
                "nativeVirtualKeyCode": 13,
            }
            if event_type == "char":
                params["text"] = "\r"
                params["unmodifiedText"] = "\r"
            await self.send("Input.dispatchKeyEvent", params)

    async def press_escape(self) -> None:
        for event_type in ("rawKeyDown", "keyUp"):
            await self.send(
                "Input.dispatchKeyEvent",
                {
                    "type": event_type,
                    "key": "Escape",
                    "code": "Escape",
                    "windowsVirtualKeyCode": 27,
                    "nativeVirtualKeyCode": 27,
                },
            )

    async def click_at(self, x: float, y: float) -> None:
        px = round(float(x), 1)
        py = round(float(y), 1)
        await self.send(
            "Input.dispatchMouseEvent",
            {"type": "mouseMoved", "x": px, "y": py, "button": "none"},
            retry=False,
        )
        await asyncio.sleep(0.03)
        await self.send(
            "Input.dispatchMouseEvent",
            {
                "type": "mousePressed",
                "x": px,
                "y": py,
                "button": "left",
                "buttons": 1,
                "clickCount": 1,
            },
            retry=False,
        )
        await asyncio.sleep(0.03)
        await self.send(
            "Input.dispatchMouseEvent",
            {
                "type": "mouseReleased",
                "x": px,
                "y": py,
                "button": "left",
                "buttons": 0,
                "clickCount": 1,
            },
            retry=False,
        )

    async def hover_at(self, x: float, y: float) -> None:
        px = round(float(x), 1)
        py = round(float(y), 1)
        nudge_x = max(0.0, px - 6.0)
        await self.send(
            "Input.dispatchMouseEvent",
            {"type": "mouseMoved", "x": nudge_x, "y": py, "button": "none"},
        )
        await asyncio.sleep(0.02)
        await self.send(
            "Input.dispatchMouseEvent",
            {"type": "mouseMoved", "x": px, "y": py, "button": "none"},
        )

    async def clear_focused_input(self) -> None:
        await self.send(
            "Input.dispatchKeyEvent",
            {
                "type": "rawKeyDown",
                "modifiers": 2,
                "key": "a",
                "code": "KeyA",
                "windowsVirtualKeyCode": 65,
                "nativeVirtualKeyCode": 65,
            },
        )
        await self.send(
            "Input.dispatchKeyEvent",
            {
                "type": "keyUp",
                "modifiers": 2,
                "key": "a",
                "code": "KeyA",
                "windowsVirtualKeyCode": 65,
                "nativeVirtualKeyCode": 65,
            },
        )
        for event_type in ("rawKeyDown", "keyUp"):
            await self.send(
                "Input.dispatchKeyEvent",
                {
                    "type": event_type,
                    "key": "Backspace",
                    "code": "Backspace",
                    "windowsVirtualKeyCode": 8,
                    "nativeVirtualKeyCode": 8,
                },
            )

    async def set_intercept_file_chooser(self, enabled: bool) -> None:
        await self.send("Page.setInterceptFileChooserDialog", {"enabled": bool(enabled)})

    async def wait_for_event(self, method: str, timeout: float = 5.0) -> dict[str, Any]:
        await self.ensure_connected()
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[dict[str, Any]] = loop.create_future()
        self._event_waiters.setdefault(method, []).append(fut)
        try:
            return await asyncio.wait_for(fut, timeout=timeout)
        except asyncio.TimeoutError as exc:
            waiters = self._event_waiters.get(method, [])
            if fut in waiters:
                waiters.remove(fut)
            raise CDPError(f"Timed out waiting for CDP event {method}") from exc

    async def set_file_input_files(
        self,
        files: list[str],
        *,
        selector: str | None = None,
        backend_node_id: int | None = None,
    ) -> None:
        if not files:
            raise CDPError("No files provided to set_file_input_files.")
        await self.send("DOM.enable", {})
        if backend_node_id is not None:
            await self.send(
                "DOM.setFileInputFiles",
                {"files": files, "backendNodeId": int(backend_node_id)},
            )
            return
        if not selector:
            raise CDPError("Either selector or backend_node_id is required.")
        doc = await self.send("DOM.getDocument", {"depth": 1})
        root_id = int(doc.get("root", {}).get("nodeId", 0))
        if not root_id:
            raise CDPError("DOM.getDocument returned no root nodeId.")
        queried = await self.send(
            "DOM.querySelector",
            {"nodeId": root_id, "selector": selector},
        )
        node_id = int(queried.get("nodeId", 0))
        if not node_id:
            raise CDPError(f"File input selector not found in DOM: {selector}")
        await self.send("DOM.setFileInputFiles", {"files": files, "nodeId": node_id})
