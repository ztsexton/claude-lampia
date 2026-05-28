from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass, field
from typing import Callable, Optional

from lampia.config import (
    TRANSIENT_PRIORITY,
    Effect,
    LampiaConfig,
    StateSpec,
)


@dataclass
class Event:
    normalized: str
    received_at: float = field(default_factory=time.monotonic)
    payload: Optional[dict] = None


@dataclass
class EffectDecision:
    state: str
    effect: Effect
    transient: bool
    transient_duration_ms: Optional[int]


class StateMachine:
    def __init__(
        self,
        config: LampiaConfig,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.config = config
        self._clock = clock
        self._last_idle_at: float = 0.0
        self._current_persistent: Optional[str] = None
        self._current_transient: Optional[str] = None
        self._transient_started_at: Optional[float] = None

    def reload(self, config: LampiaConfig) -> None:
        self.config = config

    def _resolve_state(self, event_key: str) -> Optional[str]:
        return self.config.event_to_state.get(event_key)

    def _state_spec(self, state: str) -> StateSpec:
        return self.config.states[state]

    def _is_working(self, state: str) -> bool:
        return state.startswith("tool_") or state in {"thinking", "plan_mode"}

    def _classify(self, event_key: str) -> Optional[str]:
        return self._resolve_state(event_key)

    def expire_transient(self, now: Optional[float] = None) -> Optional[EffectDecision]:
        if self._current_transient is None or self._transient_started_at is None:
            return None
        now = now if now is not None else self._clock()
        spec = self._state_spec(self._current_transient)
        elapsed_ms = (now - self._transient_started_at) * 1000.0
        if elapsed_ms < (spec.duration_ms or 0):
            return None
        self._current_transient = None
        self._transient_started_at = None
        if self._current_persistent is None:
            return None
        prev = self._state_spec(self._current_persistent)
        return EffectDecision(
            state=self._current_persistent,
            effect=prev.effect,
            transient=False,
            transient_duration_ms=None,
        )

    def process(self, event: Event) -> Optional[EffectDecision]:
        state = self._classify(event.normalized)
        if state is None:
            return None
        spec = self._state_spec(state)
        now = event.received_at

        if spec.kind == "transient":
            current = self._current_transient
            if current is not None:
                cur_pri = TRANSIENT_PRIORITY.index(current) if current in TRANSIENT_PRIORITY else 99
                new_pri = TRANSIENT_PRIORITY.index(state) if state in TRANSIENT_PRIORITY else 99
                if new_pri > cur_pri:
                    return None
            self._current_transient = state
            self._transient_started_at = now
            return EffectDecision(
                state=state,
                effect=spec.effect,
                transient=True,
                transient_duration_ms=spec.duration_ms,
            )

        if state == "idle":
            self._last_idle_at = now
            self._current_persistent = state
            return EffectDecision(state=state, effect=spec.effect, transient=False, transient_duration_ms=None)

        if self._is_working(state):
            debounce_s = self.config.daemon.idle_working_debounce_ms / 1000.0
            if debounce_s > 0 and self._last_idle_at:
                if (now - self._last_idle_at) < debounce_s:
                    if event.normalized != "UserPromptSubmit":
                        return None
            self._last_idle_at = 0.0

        self._current_persistent = state
        return EffectDecision(state=state, effect=spec.effect, transient=False, transient_duration_ms=None)


class EventQueue:
    def __init__(self, maxsize: int = 256):
        self.maxsize = maxsize
        self._items: deque[tuple[Event, str]] = deque()
        self.dropped = 0

    def push(self, event: Event, kind: str) -> None:
        if len(self._items) >= self.maxsize:
            self._drop_one()
        self._items.append((event, kind))

    def _drop_one(self) -> None:
        for i, (_, k) in enumerate(self._items):
            if k == "persistent":
                del self._items[i]
                self.dropped += 1
                return
        lowest_idx = -1
        lowest_pri = -1
        for i, (ev, _) in enumerate(self._items):
            pri_index = TRANSIENT_PRIORITY.index(ev.normalized) if ev.normalized in TRANSIENT_PRIORITY else 99
            if pri_index > lowest_pri:
                lowest_pri = pri_index
                lowest_idx = i
        if lowest_idx >= 0:
            del self._items[lowest_idx]
            self.dropped += 1

    def drain_latest_non_transient(self) -> list[tuple[Event, str]]:
        if not self._items:
            return []
        non_transient: list[tuple[Event, str]] = []
        transient: list[tuple[Event, str]] = []
        for ev, kind in self._items:
            if kind == "transient":
                transient.append((ev, kind))
            else:
                non_transient.append((ev, kind))
        self._items.clear()
        out: list[tuple[Event, str]] = []
        if non_transient:
            out.append(non_transient[-1])
        out.extend(transient)
        return out

    def __len__(self) -> int:
        return len(self._items)


def classify_kind(state: str, config: LampiaConfig) -> str:
    spec = config.states.get(state)
    if spec is None:
        return "persistent"
    return spec.kind
