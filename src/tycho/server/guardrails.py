from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from enum import StrEnum
from uuid import uuid4

from telegram import InlineKeyboardButton, InlineKeyboardMarkup


class ApprovalStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    TIMED_OUT = "timed_out"


@dataclass(frozen=True, slots=True)
class ApprovalRequest:
    action_name: str
    summary: str
    user_id: int
    request_id: str = field(default_factory=lambda: uuid4().hex[:12])


class ApprovalManager:
    def __init__(self, allowed_user_ids: frozenset[int]) -> None:
        self._allowed_user_ids = allowed_user_ids
        self._pending: dict[str, tuple[ApprovalRequest, asyncio.Future[ApprovalStatus]]] = {}

    def create_request(self, action_name: str, summary: str, user_id: int) -> ApprovalRequest:
        if user_id not in self._allowed_user_ids:
            raise PermissionError(f"User {user_id} is not authorized to request approvals")
        req = ApprovalRequest(action_name=action_name, summary=summary, user_id=user_id)
        loop = asyncio.get_running_loop()
        self._pending[req.request_id] = (req, loop.create_future())
        return req

    def resolve(self, request_id: str, user_id: int, approved: bool) -> ApprovalStatus:
        entry = self._pending.get(request_id)
        if entry is None:
            raise KeyError(f"Unknown or expired approval request: {request_id}")
        req, future = entry
        if user_id not in self._allowed_user_ids or user_id != req.user_id:
            raise PermissionError(f"User {user_id} cannot resolve request {request_id}")

        status = ApprovalStatus.APPROVED if approved else ApprovalStatus.REJECTED
        if not future.done():
            future.set_result(status)
        self._pending.pop(request_id, None)
        return status

    async def wait_for_decision(
        self,
        request_id: str,
        timeout_seconds: float = 120.0,
    ) -> ApprovalStatus:
        entry = self._pending.get(request_id)
        if entry is None:
            raise KeyError(f"Unknown approval request: {request_id}")
        _, future = entry
        try:
            return await asyncio.wait_for(future, timeout=timeout_seconds)
        except TimeoutError:
            self._pending.pop(request_id, None)
            return ApprovalStatus.TIMED_OUT


def build_approval_keyboard(request_id: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("Approve", callback_data=f"hitl:approve:{request_id}"),
                InlineKeyboardButton("Reject", callback_data=f"hitl:reject:{request_id}"),
            ]
        ]
    )
