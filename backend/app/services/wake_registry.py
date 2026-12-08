"""Single-worker wake tickets and active sockets. Mutations run on the ASGI loop."""

import secrets
from time import monotonic

from fastapi import WebSocket


class WakeRegistry:
    def __init__(self):
        self.tickets: dict[str, tuple[str, float]] = {}
        self.active: dict[str, WebSocket] = {}

    def issue(self, user_id: str) -> str:
        now = monotonic()
        self.tickets = {k: v for k, v in self.tickets.items() if v[1] > now}
        ticket = secrets.token_urlsafe(32)
        self.tickets[ticket] = (user_id, now + 30)
        return ticket

    def consume(self, ticket: str) -> str | None:
        entry = self.tickets.pop(ticket, None)
        return entry[0] if entry and entry[1] > monotonic() else None
