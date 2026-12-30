"""State behind the guide grid: a window of time, rows of programmes and a selection.

Free of widgets so it can be tested. The guide never blocks anything (rule 6): without
data every row is a single empty cell and nothing here raises.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field

from iptv_app.guide_service import Guide
from iptv_core.epg import Programme
from iptv_core.models import LiveChannel

HOUR = 3600.0
WINDOW = 2 * HOUR  # what one screen shows
STEP = HOUR  # how far an arrow moves the window
BEHIND = 2 * HOUR  # the stored guide keeps this much of the past
AHEAD = 46 * HOUR  # and about two days of the future


def half_hour_before(at: float) -> float:
    """``at`` rounded down to a :00 or :30, so the time scale starts on a round time."""
    return at - at % (HOUR / 2)


@dataclass(frozen=True)
class Cell:
    """One block in a row: a programme, or ``programme=None`` for a gap with no data."""

    start: float
    stop: float
    programme: Programme | None

    @property
    def minutes(self) -> int:
        return max(1, round((self.stop - self.start) / 60))


def layout(programmes: list[Programme], start: float, end: float) -> list[Cell]:
    """Cells that exactly fill ``[start, end)``: programmes clipped to it, gaps between.

    Overlapping programmes (bad data) are cut so the later one starts where the earlier
    ends, and ones left empty by that are dropped.
    """
    cells: list[Cell] = []
    cursor = start
    for prog in sorted(programmes, key=lambda p: p.start):
        lo, hi = max(prog.start, cursor), min(prog.stop, end)
        if hi <= lo:
            continue
        if lo > cursor:
            cells.append(Cell(cursor, lo, None))
        cells.append(Cell(lo, hi, prog))
        cursor = hi
    if cursor < end:
        cells.append(Cell(cursor, end, None))
    return cells


@dataclass
class GridRow:
    channel: LiveChannel
    cells: list[Cell]

    def cell_at(self, at: float) -> Cell:
        for cell in self.cells:
            if cell.start <= at < cell.stop:
                return cell
        return self.cells[-1]


@dataclass
class GuideGrid:
    guide: Guide | None = field(default=None, repr=False)  # its address can hold a password
    clock: Callable[[], float] = time.time
    channels: list[LiveChannel] = field(default_factory=list)
    start: float = 0.0
    row: int = 0
    focus: float = 0.0  # the time the selection sits at; picks the cell in the chosen row
    _data: dict[str, list[Programme]] = field(default_factory=dict)

    # ---- Data -------------------------------------------------------------------------

    @property
    def end(self) -> float:
        return self.start + WINDOW

    @property
    def enabled(self) -> bool:
        return self.guide is not None and self.guide.enabled

    def reset(self, channels: list[LiveChannel]) -> None:
        """Show ``channels`` (the open Live TV category), from now, at the top."""
        self.channels = list(channels)
        self.start = half_hour_before(self.clock())
        self.focus = max(self.clock(), self.start)
        self.row = 0
        self._data = {}

    async def load(self) -> None:
        """Fetch programmes for the window. Failures leave the grid empty, never broken."""
        if self.guide is None or not self.channels:
            self._data = {}
            return
        names = [c.name for c in self.channels]
        ids = {c.name: c.epg_channel_id for c in self.channels if c.epg_channel_id}
        self._data = await self.guide.window(names, self.start, self.end, ids)

    @property
    def rows(self) -> list[GridRow]:
        return [
            GridRow(c, layout(self._data.get(c.name, []), self.start, self.end))
            for c in self.channels
        ]

    def rows_for(self, index: int) -> list[Cell]:
        """The cells of one channel's row, for drawing only the rows on screen."""
        channel = self.channels[index]
        return layout(self._data.get(channel.name, []), self.start, self.end)

    @property
    def matched(self) -> int:
        """How many channels have any programme in the window, for the guide check."""
        return sum(1 for c in self.channels if self._data.get(c.name))

    def now_fraction(self) -> float | None:
        """Where the now marker sits across the window, or ``None`` when it is off screen."""
        fraction = (self.clock() - self.start) / WINDOW
        return fraction if 0 <= fraction <= 1 else None

    # ---- Moving -----------------------------------------------------------------------

    @property
    def selected_channel(self) -> LiveChannel | None:
        return self.channels[self.row] if 0 <= self.row < len(self.channels) else None

    def selected_cell(self) -> Cell | None:
        channel = self.selected_channel
        if channel is None:
            return None
        row = GridRow(channel, layout(self._data.get(channel.name, []), self.start, self.end))
        return row.cell_at(self.focus)

    def shift(self, steps: int) -> bool:
        """Move the window by ``steps`` hours (negative is earlier). Returns whether it moved."""
        now = half_hour_before(self.clock())
        target = min(max(self.start + steps * STEP, now - BEHIND), now + AHEAD)
        if target == self.start:
            return False
        self.start = target
        self.focus = min(max(self.focus, self.start), self.end - 1)
        return True

    def jump_to_now(self) -> bool:
        before = self.start
        self.reset(self.channels)
        return self.start != before

    def move_row(self, delta: int) -> None:
        if self.channels:
            self.row = min(max(self.row + delta, 0), len(self.channels) - 1)

    def move_across(self, direction: int) -> bool:
        """Select the next programme left (-1) or right (1). Returns True when the window
        moved, so the caller must ``load`` again."""
        cell = self.selected_cell()
        if cell is None:
            return False
        if direction > 0:
            if cell.stop < self.end:
                self.focus = cell.stop
                return False
            moved = self.shift(1)
            if moved:
                self.focus = self.start
            return moved
        if cell.start > self.start:
            self.focus = cell.start - 1
            return False
        moved = self.shift(-1)
        if moved:
            self.focus = self.end - 1
        return moved
