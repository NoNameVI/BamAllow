from __future__ import annotations

import ctypes
import logging
import sys
from contextlib import AbstractContextManager

logger = logging.getLogger(__name__)

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001


class AwakeGuard(AbstractContextManager["AwakeGuard"]):
    def __init__(self, enabled: bool = True) -> None:
        self.enabled = enabled
        self._active = False

    def start(self) -> bool:
        if not self.enabled or sys.platform != "win32":
            return False
        try:
            result = ctypes.windll.kernel32.SetThreadExecutionState(
                ES_CONTINUOUS | ES_SYSTEM_REQUIRED
            )
            if result == 0:
                logger.warning("SetThreadExecutionState returned 0; sleep prevention may not be active.")
                return False
            self._active = True
            logger.info("Windows sleep prevention enabled (Win+L screen lock remains available).")
            return True
        except Exception as exc:
            logger.warning("Failed to enable Windows sleep prevention: %s", exc)
            return False

    def stop(self) -> None:
        if not self._active or sys.platform != "win32":
            return
        try:
            ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS)
            logger.info("Windows sleep prevention restored to normal.")
        except Exception as exc:
            logger.warning("Failed to restore power execution state: %s", exc)
        finally:
            self._active = False

    def __enter__(self) -> AwakeGuard:
        self.start()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.stop()
