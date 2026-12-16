"""Shared widget settings, 8-cell snap grid, and multi-widget configuration."""
from contextlib import contextmanager
from dataclasses import asdict, dataclass, replace
import fcntl
import math
from pathlib import Path

from PyQt6.QtCore import QFileSystemWatcher, QObject, pyqtSignal

from . import paths as core

GRID_COLS = 4
GRID_ROWS = 2
GRID_SIZE = GRID_COLS * GRID_ROWS
WIDGET_IDS = ('quota', 'clock', 'system', 'pomodoro')


@dataclass(frozen=True)
class Slot:
    label: str
    icon: str
    color: str
    short_label: str = ''

    def __post_init__(self):
        if not self.short_label:
            object.__setattr__(self, 'short_label', self.label)


SLOTS = {
    'battery': Slot('本机电量', 'laptop', '#34C759', '本机'),
    'claude_5h': Slot('Claude/GPT 5h', 'claude', '#E07850', 'Claude 5h'),
    'gemini_5h': Slot('Gemini 5h', 'gemini', '#4C8BF5', 'Gemini 5h'),
    'codex_5h': Slot('Codex 5h', 'openai', '#10B981', 'Codex 5h'),
    'claude_weekly': Slot('Claude/GPT 周', 'claude', '#E07850', 'Claude 周'),
    'gemini_weekly': Slot('Gemini 周', 'gemini', '#4C8BF5', 'Gemini 周'),
    'codex_weekly': Slot('Codex 周', 'openai', '#10B981', 'Codex 周'),
    'cpu': Slot('CPU 占用', 'cpu', '#FF9F0A', 'CPU'),
    'memory': Slot('内存占用', 'memory', '#AF52DE', '内存'),
}

DEFAULT_GRID: tuple[str | None, ...] = (
    'battery', 'claude_5h', 'gemini_5h', 'codex_5h',
    'claude_weekly', 'gemini_weekly', 'codex_weekly', None,
)


def normalize_grid(values) -> tuple[str | None, ...]:
    if not isinstance(values, (list, tuple)):
        return DEFAULT_GRID
    cells: list[str | None] = []
    seen: set[str] = set()
    for raw in values[:GRID_SIZE]:
        if isinstance(raw, str) and raw in SLOTS and raw not in seen:
            cells.append(raw)
            seen.add(raw)
        else:
            cells.append(None)
    while len(cells) < GRID_SIZE:
        cells.append(None)
    return tuple(cells)


def nearest_empty_cell(grid, target_idx: int, *, exclude_idx: int | None = None) -> int | None:
    if not 0 <= target_idx < GRID_SIZE:
        return None
    if grid[target_idx] is None and target_idx != exclude_idx:
        return target_idx
    t_col, t_row = target_idx % GRID_COLS, target_idx // GRID_COLS
    candidates = [
        (math.hypot((idx % GRID_COLS) - t_col, (idx // GRID_COLS) - t_row), idx)
        for idx in range(GRID_SIZE)
        if grid[idx] is None and idx != exclude_idx
    ]
    return min(candidates)[1] if candidates else None


def snap_move_cell(grid, src_idx: int, target_idx: int) -> tuple[str | None, ...]:
    if not (0 <= src_idx < GRID_SIZE and 0 <= target_idx < GRID_SIZE):
        return tuple(grid)
    cells = list(grid)
    slot = cells[src_idx]
    if slot is None or src_idx == target_idx:
        return tuple(cells)
    dest = nearest_empty_cell(cells, target_idx, exclude_idx=src_idx)
    if dest is not None:
        cells[src_idx] = None
        cells[dest] = slot
    else:
        cells[src_idx], cells[target_idx] = cells[target_idx], cells[src_idx]
    return tuple(cells)


def snap_place_slot(grid, slot_key: str, target_idx: int | None = None) -> tuple[str | None, ...]:
    if slot_key not in SLOTS:
        return tuple(grid)
    cells = list(grid)
    if slot_key in cells:
        if target_idx is not None:
            return snap_move_cell(cells, cells.index(slot_key), target_idx)
        return tuple(cells)
    if target_idx is None:
        dest = next((idx for idx, value in enumerate(cells) if value is None), None)
    else:
        dest = nearest_empty_cell(cells, target_idx)
    if dest is not None:
        cells[dest] = slot_key
    return tuple(cells)


def remove_cell(grid, index: int) -> tuple[str | None, ...]:
    if not 0 <= index < GRID_SIZE:
        return tuple(grid)
    cells = list(grid)
    cells[index] = None
    return tuple(cells)


def _valid_position(value):
    if (isinstance(value, (list, tuple)) and len(value) == 2
            and all(type(coord) is int and abs(coord) <= 2**30 for coord in value)):
        return tuple(value)
    return None


@dataclass(frozen=True)
class ClockConfig:
    enabled: bool = False
    locked: bool = False
    layer: str = 'desktop'
    theme: str = 'system'
    position: tuple[int, int] | None = None
    style: str = 'calendar'
    show_seconds: bool = False


@dataclass(frozen=True)
class SystemConfig:
    enabled: bool = False
    locked: bool = False
    layer: str = 'desktop'
    theme: str = 'system'
    position: tuple[int, int] | None = None
    show_disk: bool = True
    show_network: bool = True


@dataclass(frozen=True)
class PomodoroConfig:
    enabled: bool = False
    locked: bool = False
    layer: str = 'desktop'
    theme: str = 'system'
    position: tuple[int, int] | None = None
    work_minutes: int = 25
    break_minutes: int = 5


@dataclass(frozen=True)
class Config:
    enabled: bool = True
    locked: bool = False
    layout: str = 'two-row'
    layer: str = 'desktop'
    theme: str = 'system'
    grid: tuple[str | None, ...] = DEFAULT_GRID
    position: tuple[int, int] | None = None
    clock: ClockConfig = ClockConfig()
    system: SystemConfig = SystemConfig()
    pomodoro: PomodoroConfig = PomodoroConfig()

    @property
    def slots(self) -> tuple[str, ...]:
        return tuple(key for key in self.grid if key is not None)

    @property
    def order(self) -> tuple[str, ...]:
        placed = self.slots
        return placed + tuple(key for key in SLOTS if key not in placed)

    def rows(self) -> tuple[tuple[str | None, ...], ...]:
        if self.layout == 'single-row':
            visible = self.slots
            return (visible,) if visible else ()
        row1, row2 = self.grid[:GRID_COLS], self.grid[GRID_COLS:GRID_SIZE]
        if any(row2):
            return row1, row2
        if any(row1):
            return (row1,)
        return ()

    def widget_config(self, widget_id: str):
        if widget_id == 'quota':
            return self
        return getattr(self, widget_id)

    def with_widget(self, widget_id: str, **values) -> 'Config':
        if widget_id == 'quota':
            return replace(self, **values)
        current = getattr(self, widget_id)
        return replace(self, **{widget_id: replace(current, **values)})


def config_path():
    return core.config_dir() / 'widgets.json'


def state_path(name):
    return core.state_dir() / name


@contextmanager
def file_lock(path, *, nonblocking=False):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with path.open('a') as lock:
        flags = fcntl.LOCK_EX | (fcntl.LOCK_NB if nonblocking else 0)
        try:
            fcntl.flock(lock, flags)
        except BlockingIOError:
            yield False
        else:
            yield True


def _slot_ids(values, default):
    if not isinstance(values, (list, tuple)):
        return default
    return tuple(dict.fromkeys(key for key in values if isinstance(key, str) and key in SLOTS))


def _common_widget_fields(value, *, default_enabled=False):
    if not isinstance(value, dict):
        return dict(enabled=default_enabled, locked=False, layer='desktop', theme='system', position=None)
    enabled = value.get('enabled')
    return dict(
        enabled=enabled if isinstance(enabled, bool) else default_enabled,
        locked=value.get('locked') is True,
        layer='above' if value.get('layer') == 'above' else 'desktop',
        theme=value['theme'] if value.get('theme') in ('light', 'dark') else 'system',
        position=_valid_position(value.get('position')),
    )


def _read_clock(raw):
    fields = _common_widget_fields(raw)
    style = raw.get('style') if isinstance(raw, dict) else None
    show_seconds = raw.get('show_seconds') if isinstance(raw, dict) else None
    return ClockConfig(
        **fields,
        style='compact' if style == 'compact' else 'calendar',
        show_seconds=show_seconds is True,
    )


def _read_system(raw):
    fields = _common_widget_fields(raw)
    show_disk = raw.get('show_disk') if isinstance(raw, dict) else None
    show_network = raw.get('show_network') if isinstance(raw, dict) else None
    return SystemConfig(
        **fields,
        show_disk=show_disk if isinstance(show_disk, bool) else True,
        show_network=show_network if isinstance(show_network, bool) else True,
    )


def _read_pomodoro(raw):
    fields = _common_widget_fields(raw)
    work = raw.get('work_minutes') if isinstance(raw, dict) else None
    brk = raw.get('break_minutes') if isinstance(raw, dict) else None
    return PomodoroConfig(
        **fields,
        work_minutes=work if type(work) is int and work in (15, 25, 45, 60) else 25,
        break_minutes=brk if type(brk) is int and brk in (5, 10, 15) else 5,
    )


def read_config(path=None):
    try:
        value = core.read_json(path or config_path())
    except RecursionError:
        return Config()
    if not isinstance(value, dict):
        return Config()
    if 'grid' in value and isinstance(value.get('grid'), list):
        grid = normalize_grid(value['grid'])
    elif 'slots' in value or 'order' in value:
        default_keys = tuple(key for key in DEFAULT_GRID if key is not None)
        order = _slot_ids(value.get('order'), default_keys)
        order = order + tuple(key for key in default_keys if key not in order)
        selected = set(_slot_ids(value.get('slots'), default_keys))
        visible = [key for key in order if key in selected][:GRID_SIZE]
        grid = normalize_grid(visible + [None] * (GRID_SIZE - len(visible)))
    else:
        grid = DEFAULT_GRID
    fields = _common_widget_fields(value, default_enabled=True)
    return Config(
        **fields,
        layout='single-row' if value.get('layout') == 'single-row' else 'two-row',
        grid=grid,
        clock=_read_clock(value.get('clock')),
        system=_read_system(value.get('system')),
        pomodoro=_read_pomodoro(value.get('pomodoro')),
    )


def write_config(config, path=None):
    core.write_json(path or config_path(), asdict(config))


def constrain_position(position, size, workareas, margin=24, stack_offset=0):
    """Preserve positions fitting any workarea. Use the first (primary) as fallback."""
    if not workareas:
        return position or (0, 0)
    width, height = size
    primary = workareas[0]
    if position is None:
        x, y, area_width, _ = primary
        return core.fit_position(x + area_width - width - margin, y + margin + stack_offset,
                                 width, height, [primary])
    x, y = position
    if any(left <= x and top <= y and x + width <= left + w and y + height <= top + h
           for left, top, w, h in workareas):
        return position
    return core.fit_position(x, y, width, height, [primary])


def snap_glass_position(pos, card_size, sibling_glass_rects, *,
                        shadow_x=12, shadow_top=6, threshold=14, gap=16):
    """Magnetically align a dragged card's visual glass edges and gutters to siblings."""
    if not sibling_glass_rects:
        return pos
    gx, gy = pos[0] + shadow_x, pos[1] + shadow_top
    w, h = card_size
    best_x, best_dx = gx, threshold + 1
    best_y, best_dy = gy, threshold + 1

    for sx, sy, sw, sh in sibling_glass_rects:
        for candidate_x in (sx, sx + sw - w, sx + sw + gap, sx - gap - w):
            dx = abs(candidate_x - gx)
            if dx < best_dx:
                best_dx, best_x = dx, candidate_x
        for candidate_y in (sy, sy + sh - h, sy + sh + gap, sy - gap - h):
            dy = abs(candidate_y - gy)
            if dy < best_dy:
                best_dy, best_y = dy, candidate_y

    return best_x - shadow_x, best_y - shadow_top


def glass_rects_overlap(a, b, *, gap=0):
    """Return True if two (x, y, w, h) glass rects overlap (or violate gap)."""
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    return (ax < bx + bw + gap and ax + aw + gap > bx and
            ay < by + bh + gap and ay + ah + gap > by)


def _window_to_glass(pos, win_size, shadow_x=12, shadow_top=6):
    gx = pos[0] + shadow_x
    gy = pos[1] + shadow_top
    gw = max(1, win_size[0] - 2 * shadow_x)
    gh = max(1, win_size[1] - shadow_top - shadow_x)
    return gx, gy, gw, gh


def _target_workarea(pos, size, workareas):
    x, y = pos
    w, h = size
    for area in workareas:
        left, top, aw, ah = area
        if left <= x and top <= y and x + w <= left + aw and y + h <= top + ah:
            return area
    return workareas[0]


def resolve_glass_position(pos, win_size, sibling_glass_rects, workareas, *,
                           shadow_x=12, shadow_top=6, margin=24,
                           stack_offset=0, threshold=14, gap=16, snap=True):
    """Constrain a widget to workareas, optionally snap edges, and push out of overlaps."""
    constrained = constrain_position(pos, win_size, workareas,
                                     margin=margin, stack_offset=stack_offset)
    if snap and sibling_glass_rects:
        _, _, gw, gh = _window_to_glass(constrained, win_size, shadow_x, shadow_top)
        snapped = snap_glass_position(constrained, (gw, gh), sibling_glass_rects,
                                      shadow_x=shadow_x, shadow_top=shadow_top,
                                      threshold=threshold, gap=gap)
        constrained = constrain_position(snapped, win_size, workareas,
                                         margin=margin, stack_offset=stack_offset)
    if not sibling_glass_rects:
        return constrained

    gx, gy, gw, gh = _window_to_glass(constrained, win_size, shadow_x, shadow_top)
    if not any(glass_rects_overlap((gx, gy, gw, gh), sib) for sib in sibling_glass_rects):
        return constrained

    win_w, win_h = win_size
    area = _target_workarea(constrained, win_size, workareas) if workareas else None
    if area is not None:
        al, at, aw, ah = area
        min_gx, max_gx = al + shadow_x, al + aw - win_w + shadow_x
        min_gy, max_gy = at + shadow_top, at + ah - win_h + shadow_top
    else:
        min_gx = min_gy = -10**9
        max_gx = max_gy = 10**9

    def _fits(cx, cy):
        if cx < min_gx or cx > max_gx or cy < min_gy or cy > max_gy:
            return False
        return not any(glass_rects_overlap((cx, cy, gw, gh), sib) for sib in sibling_glass_rects)

    cand_x = {gx}
    cand_y = {gy}
    for sx, sy, sw, sh in sibling_glass_rects:
        cand_x.update((sx - gap - gw, sx + sw + gap, sx, sx + sw - gw))
        cand_y.update((sy - gap - gh, sy + sh + gap, sy, sy + sh - gh))
    if area is not None:
        cand_x.update((min_gx, max_gx))
        cand_y.update((min_gy, max_gy))

    valid = [
        (math.hypot(cx - gx, cy - gy), abs(cx - gx) + abs(cy - gy), cy, cx)
        for cx in cand_x for cy in cand_y if _fits(cx, cy)
    ]
    if valid:
        _, _, best_y, best_x = min(valid)
        return best_x - shadow_x, best_y - shadow_top

    if area is not None:
        step = max(20, gap)
        best = None
        for cy in range(min_gy, max_gy + 1, step):
            for cx in range(min_gx, max_gx + 1, step):
                if _fits(cx, cy):
                    score = (math.hypot(cx - gx, cy - gy), cy, cx)
                    if best is None or score < best[0]:
                        best = (score, cx, cy)
        if best is not None:
            return best[1] - shadow_x, best[2] - shadow_top

    return constrained


class WidgetSettings(QObject):
    changed = pyqtSignal()

    def __init__(self, path=None, parent=None):
        super().__init__(parent)
        self.path = Path(path) if path is not None else config_path()
        self.value = read_config(self.path)
        self.watcher = QFileSystemWatcher(self)
        self.watcher.fileChanged.connect(self.reload)
        self.watcher.directoryChanged.connect(self.reload)
        self._watch()

    def _watch(self):
        parent = self.path.parent
        while not parent.exists() and parent != parent.parent:
            parent = parent.parent
        wanted = {str(path) for path in (parent, self.path) if path.exists()}
        watched = set(self.watcher.files() + self.watcher.directories())
        if watched - wanted:
            self.watcher.removePaths(list(watched - wanted))
        if wanted - watched:
            self.watcher.addPaths(list(wanted - watched))

    def reload(self, *_):
        self._watch()
        value = read_config(self.path)
        if value != self.value:
            self.value = value
            self.changed.emit()

    def change(self, **values):
        return self.update_widget('quota', **values)

    def update_widget(self, widget_id: str, **values):
        # Merge with the current file so a drag and a studio edit can coexist.
        with file_lock(self.path.with_suffix('.lock')):
            if self.path.exists() and not isinstance(core.read_json(self.path), dict):
                current = self.value
            else:
                current = read_config(self.path)
            updated = current.with_widget(widget_id, **values)
            if current != updated:
                write_config(updated, self.path)
        self.reload()
