from dataclasses import replace
import time

from PyQt6.QtTest import QTest

from .support import WidgetTest


class ConfigTests(WidgetTest):
    def setUp(self):
        super().setUp()
        self.app = self.qt_app()
        from desktop_widgets import config
        self.config = config

    def test_default_grid_rows_and_single_row_layout(self):
        cfg = self.config.read_config()
        self.assertEqual(cfg.rows(), (('battery', 'claude_5h', 'gemini_5h', 'codex_5h'),
                                      ('claude_weekly', 'gemini_weekly', 'codex_weekly', None)))
        self.assertEqual(replace(cfg, layout='single-row').rows(),
                         (('battery', 'claude_5h', 'gemini_5h', 'codex_5h',
                           'claude_weekly', 'gemini_weekly', 'codex_weekly'),))
        row1_only = replace(cfg, grid=('battery', 'claude_5h', None, None, None, None, None, None))
        self.assertEqual(row1_only.rows(), (('battery', 'claude_5h', None, None),))
        self.assertEqual(replace(cfg, grid=(None,) * 8).rows(), ())

    def test_eight_cell_snap_move_place_and_remove(self):
        grid = self.config.DEFAULT_GRID
        # Cell 7 is empty: moving cell 0 -> occupied cell 4 snaps to nearest empty cell (7 is closer to 4 than? wait:
        # 4 is (0,1), 0 is (0,0), 7 is (3,1); exclude_idx=0 so cell 0 is empty at dist=1 vs cell 7 at dist=3 -> snaps to 0!
        # Let's test explicit empty cells at indices 2 and 7:
        sparse = ('battery', 'claude_5h', None, 'codex_5h', 'claude_weekly', 'gemini_weekly', 'codex_weekly', None)
        # Moving cell 0 ('battery') onto occupied cell 3 ('codex_5h') snaps to nearest empty cell 2 (dist 1 < dist 2.23 to 7)
        moved = self.config.snap_move_cell(sparse, 0, 3)
        self.assertEqual(moved[2], 'battery')
        self.assertIsNone(moved[0])
        # Moving directly onto an empty cell places it there
        direct = self.config.snap_move_cell(sparse, 4, 7)
        self.assertEqual(direct[7], 'claude_weekly')
        self.assertIsNone(direct[4])
        # Full 8-cell grid swaps source and target
        full = self.config.snap_place_slot(grid, 'cpu')
        self.assertEqual(full[7], 'cpu')
        swapped = self.config.snap_move_cell(full, 0, 7)
        self.assertEqual((swapped[0], swapped[7]), ('cpu', 'battery'))
        # Remove cell leaves None gap
        removed = self.config.remove_cell(full, 7)
        self.assertIsNone(removed[7])

    def test_atomic_write_multi_widget_and_external_replacements(self):
        settings = self.config.WidgetSettings()
        self.assertEqual(settings.path, self.root / 'config/linux-desktop-widgets/widgets.json')
        self.assertFalse(settings.path.exists())
        peer = self.config.WidgetSettings()
        with self.config.file_lock(settings.path.with_suffix('.lock')):
            with self.config.file_lock(settings.path.with_suffix('.lock'), nonblocking=True) as acquired:
                self.assertFalse(acquired)
        for theme in ('light', 'dark'):
            self.config.write_config(self.config.Config(theme=theme))
            deadline = time.monotonic() + 2
            while peer.value.theme != theme and time.monotonic() < deadline:
                QTest.qWait(10)
            self.assertEqual(peer.value.theme, theme)
        settings.change(position=(23, 45), locked=True)
        settings.update_widget('clock', enabled=True, style='compact', show_seconds=True)
        settings.update_widget('pomodoro', enabled=True, work_minutes=45)
        loaded = self.config.read_config()
        self.assertEqual((loaded.locked, loaded.theme, loaded.position), (True, 'dark', (23, 45)))
        self.assertTrue(loaded.clock.enabled)
        self.assertEqual((loaded.clock.style, loaded.clock.show_seconds), ('compact', True))
        self.assertEqual((loaded.pomodoro.enabled, loaded.pomodoro.work_minutes), (True, 45))
        self.assertFalse(list(settings.path.parent.glob('.widgets-*')))

    def test_v1_migration_and_invalid_json_fields(self):
        path = self.root / 'widgets.json'
        path.write_text('{"layout":"bad","layer":"bad","theme":"bad","order":["codex_5h","codex_5h",1],'
                        '"slots":["codex_5h","battery",{}],"position":[true,-5],"clock":{"style":"bad"}}')
        cfg = self.config.read_config(path)
        self.assertEqual(cfg.slots, ('codex_5h', 'battery'))
        self.assertEqual(cfg.grid, ('codex_5h', 'battery', None, None, None, None, None, None))
        self.assertEqual((cfg.layout, cfg.layer, cfg.theme), ('two-row', 'desktop', 'system'))
        self.assertEqual((cfg.clock.style, cfg.clock.enabled), ('calendar', False))
        self.assertIsNone(cfg.position)

    def test_workarea_and_primary_screen_fallback(self):
        fit = self.config.constrain_position
        areas = [(12, 40, 1200, 820), (-900, 60, 900, 660)]
        size = 300, 220
        self.assertEqual(fit(None, size, areas), (888, 64))
        self.assertEqual(fit(None, size, areas, stack_offset=200), (888, 264))
        self.assertEqual(fit((-800, 100), size, areas), (-800, 100))
        self.assertEqual(fit((-10, 30), size, areas), (12, 40))
        self.assertEqual(fit((3000, 1200), size, areas), (912, 640))
        self.assertEqual(fit((5, 6), size, []), (5, 6))
        self.assertEqual(fit(None, (2000, 1000), areas), (12, 40))

    def test_magnetic_glass_edge_and_gutter_snap(self):
        snap = self.config.snap_glass_position
        sibling = [(100, 100, 384, 184)]
        # Left edge align + 16px vertical gutter below sibling (glass y=300 -> win y=294)
        self.assertEqual(snap((94, 288), (384, 384), sibling), (88, 294))
        # Right edge align + top align
        self.assertEqual(snap((298, 100), (184, 184), sibling), (288, 94))
        # 16px horizontal gutter to the right of sibling (glass x=500 -> win x=488)
        self.assertEqual(snap((480, 90), (384, 184), sibling), (488, 94))
        # Outside threshold -> unchanged
        self.assertEqual(snap((600, 500), (384, 184), sibling), (600, 500))

    def test_resolve_glass_position_prevents_overlap_and_snaps_to_nearest_boundary(self):
        resolve = self.config.resolve_glass_position
        overlap = self.config.glass_rects_overlap
        areas = [(0, 0, 1920, 1080)]
        siblings = [(100, 100, 384, 184)]
        win_small = (184 + 24, 184 + 18)

        # Overlapping right edge (glass x=460, y=104) pushes right with 16px gutter -> glass x=500, y=100
        resolved = resolve((448, 98), win_small, siblings, areas, snap=True)
        self.assertEqual(resolved, (488, 94))

        # Magnetic edge align that would otherwise overlap (glass x=96, y=102) must still push out
        resolved = resolve((84, 96), win_small, siblings, areas, snap=True)
        glass = (resolved[0] + 12, resolved[1] + 6, 184, 184)
        self.assertFalse(overlap(glass, siblings[0]))
        # Left/top out-of-bounds aren't preferred over clean 16px gutter right/below; below y=300 wins or left x=...
        # Actually left of 100 with w=184 + gap=16 needs gx = -100 (invalid!), above needs gy = -100 (invalid!),
        # so valid boundary is below: (100, 300) -> window (88, 294)
        self.assertEqual(resolved, (88, 294))

        # Two adjacent siblings in first row force drop between them downward without overlap
        row = [(100, 100, 384, 184), (500, 100, 384, 184)]
        resolved = resolve((340, 110), win_small, row, areas, snap=True)
        glass = (resolved[0] + 12, resolved[1] + 6, 184, 184)
        self.assertFalse(any(overlap(glass, sib) for sib in row))
        self.assertEqual(resolved[1] + 6, 300)

        # Non-overlapping free placement stays unchanged when snap=False (e.g. startup place())
        free = resolve((540, 94), win_small, siblings, areas, snap=False)
        self.assertEqual(free, (540, 94))

    def test_update_widget_preserves_in_memory_state_when_disk_corrupted(self):
        settings = self.config.WidgetSettings()
        settings.change(position=(16, 243), locked=True)
        settings.path.write_text('{truncated', encoding='utf-8')
        settings.update_widget('clock', enabled=True)
        loaded = self.config.read_config()
        self.assertEqual(loaded.position, (16, 243))
        self.assertTrue(loaded.locked)
        self.assertTrue(loaded.clock.enabled)
