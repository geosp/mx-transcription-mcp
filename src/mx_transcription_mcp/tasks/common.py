"""Shared pieces for the tasks: the caller-mistake error and the backend session factory."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import httpx

from ..backend.client import BackendClient
from ..backend.errors import Category
from ..config import MxtMcpConfig


class TaskError(Exception):
    """A request the server refuses before or instead of a backend call. Safe to show."""

    def __init__(self, category: Category, message: str, next_action: str | None = None):
        super().__init__(message)
        self.category = category
        self.message = message
        self.next_action = next_action


@dataclass
class Backend:
    """Opens backend sessions; one per tool call.

    A client per call is deliberate: the kit's service hooks are synchronous, so there is no
    place to close a long-lived async client, and a call's client never outlives its event loop.
    (mx-tts-mcp `tasks/common.py`, fa2fd6c.)
    """

    config: MxtMcpConfig
    transport_factory: Callable[[], httpx.AsyncBaseTransport] | None = None

    def session(self, *, admin: bool = False) -> BackendClient:
        key = self.config.backend_api_key
        admin_key = self.config.backend_admin_key if admin else None
        return BackendClient(
            self.config.backend_url,
            key.get_secret_value() if key else None,
            admin_key=admin_key.get_secret_value() if admin_key else None,
            connect_timeout=self.config.connect_timeout_s,
            request_timeout=self.config.request_timeout_s,
            idle_timeout=self.config.transfer_idle_timeout_s,
            transport=self.transport_factory() if self.transport_factory else None,
        )
