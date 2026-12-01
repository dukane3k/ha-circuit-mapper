"""Step-change detector for circuit mapping.

Pure Python with no Home Assistant imports, so it can be unit tested on its
own. The integration feeds it power readings (in watts) and calls
``finalize`` periodically to collect finished detections.

How it works:

* Every channel (branch or mains) keeps a short history of readings. Its
  *baseline* is the lowest reading in that history window.
* When a reading rises at least ``threshold_w`` above the baseline, the
  channel becomes *active* and a pending *rise* is recorded.
* A channel stays active until it falls back to within half a threshold of
  the baseline it rose from, so a load that is left on only counts once.
* Rises that start within ``settle_s`` seconds of each other are grouped,
  because monitors often report channels on different polls. The group is
  finalized ``settle_s`` seconds after its first rise:
    - if any branch channel rose, it is a ``branch`` detection, and any mains
      legs that rose with it are attached (that tells you the leg/phase, and a
      240 V load shows both legs);
    - if only mains legs rose, the load is on a circuit no branch clamp
      measures: an ``unmonitored`` detection.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Iterable
from dataclasses import dataclass, field

KIND_BRANCH = "branch"
KIND_UNMONITORED = "unmonitored"


@dataclass(frozen=True)
class Detection:
    """A finished detection."""

    kind: str
    channels: tuple[str, ...]
    legs: tuple[str, ...]
    delta_w: float
    started_at: float


@dataclass
class _Rise:
    entity_id: str
    is_mains: bool
    delta_w: float
    at: float
    consumed: bool = False


@dataclass
class _Channel:
    is_mains: bool
    samples: deque = field(default_factory=deque)  # (time, watts)
    active: bool = False
    on_baseline: float = 0.0
    rise: _Rise | None = None


class StepDetector:
    """Detect step increases in power across a set of channels."""

    def __init__(
        self,
        branch: Iterable[str],
        mains: Iterable[str] = (),
        threshold_w: float = 700.0,
        settle_s: float = 20.0,
        baseline_s: float = 90.0,
    ) -> None:
        self._order: list[str] = []
        self._channels: dict[str, _Channel] = {}
        for entity_id in branch:
            self._add(entity_id, is_mains=False)
        for entity_id in mains:
            self._add(entity_id, is_mains=True)
        self.threshold_w = threshold_w
        self.settle_s = settle_s
        self.baseline_s = baseline_s
        self._rises: list[_Rise] = []

    def _add(self, entity_id: str, is_mains: bool) -> None:
        if entity_id in self._channels:
            raise ValueError(f"{entity_id} is configured more than once")
        self._channels[entity_id] = _Channel(is_mains=is_mains)
        self._order.append(entity_id)

    @property
    def threshold_w(self) -> float:
        return self._threshold_w

    @threshold_w.setter
    def threshold_w(self, value: float) -> None:
        if value <= 0:
            raise ValueError("threshold must be positive")
        self._threshold_w = float(value)

    @property
    def entity_ids(self) -> list[str]:
        return list(self._order)

    def is_tracked(self, entity_id: str) -> bool:
        return entity_id in self._channels

    def active_channels(self) -> list[str]:
        """Branch channels currently carrying a detected load."""
        return [
            e
            for e in self._order
            if not self._channels[e].is_mains and self._channels[e].active
        ]

    def logged_channels(self) -> list[str]:
        """Active branch channels whose rise has already been finalized."""
        return [
            e
            for e in self.active_channels()
            if self._channels[e].rise is None or self._channels[e].rise.consumed
        ]

    def reset(self) -> None:
        """Forget all history and pending rises."""
        for ch in self._channels.values():
            ch.samples.clear()
            ch.active = False
            ch.rise = None
        self._rises.clear()

    def seed(self, entity_id: str, watts: float, now: float) -> None:
        """Record a starting value without detecting anything."""
        ch = self._channels.get(entity_id)
        if ch is None:
            return
        ch.samples.clear()
        ch.samples.append((now, float(watts)))
        ch.active = False
        ch.rise = None

    def update(self, entity_id: str, watts: float, now: float) -> None:
        """Feed a new reading for a channel."""
        ch = self._channels.get(entity_id)
        if ch is None:
            return
        watts = float(watts)

        # Drop old samples but always keep the newest one: it is the value
        # the channel has held up to now, however long ago it was reported.
        cutoff = now - self.baseline_s
        while len(ch.samples) > 1 and ch.samples[1][0] <= cutoff:
            ch.samples.popleft()

        if not ch.samples:
            ch.samples.append((now, watts))
            return

        baseline = min(w for _, w in ch.samples)
        ch.samples.append((now, watts))

        if not ch.active:
            delta = watts - baseline
            if delta >= self._threshold_w:
                ch.active = True
                ch.on_baseline = baseline
                rise = _Rise(entity_id, ch.is_mains, delta, now)
                ch.rise = rise
                self._rises.append(rise)
            return

        # Active: a load ramping up over several polls raises the recorded
        # delta while the rise is still pending.
        delta = watts - ch.on_baseline
        if ch.rise is not None and not ch.rise.consumed and delta > ch.rise.delta_w:
            ch.rise.delta_w = delta
        if watts <= ch.on_baseline + self._threshold_w / 2:
            ch.active = False
            ch.rise = None

    def finalize(self, now: float) -> list[Detection]:
        """Return detections whose settle window has passed."""
        detections: list[Detection] = []
        while True:
            pending = [r for r in self._rises if not r.consumed]
            if not pending:
                break
            first = min(pending, key=lambda r: r.at)
            if now - first.at < self.settle_s:
                break
            window_end = first.at + self.settle_s
            group = [r for r in pending if r.at <= window_end]
            for r in group:
                r.consumed = True
            detections.append(self._build(group, first.at))
        self._rises = [r for r in self._rises if not r.consumed]
        return detections

    def _build(self, group: list[_Rise], started_at: float) -> Detection:
        index = {e: i for i, e in enumerate(self._order)}
        branch = sorted((r for r in group if not r.is_mains), key=lambda r: index[r.entity_id])
        mains = sorted((r for r in group if r.is_mains), key=lambda r: index[r.entity_id])
        legs = tuple(r.entity_id for r in mains)
        if branch:
            return Detection(
                kind=KIND_BRANCH,
                channels=tuple(r.entity_id for r in branch),
                legs=legs,
                delta_w=round(sum(r.delta_w for r in branch), 1),
                started_at=started_at,
            )
        return Detection(
            kind=KIND_UNMONITORED,
            channels=(),
            legs=legs,
            delta_w=round(sum(r.delta_w for r in mains), 1),
            started_at=started_at,
        )
