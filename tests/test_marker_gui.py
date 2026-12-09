"""Offscreen checks for multi-CalSet marker interaction."""
import os
import csv
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication
from calset_viewer_gui import TracePlotWidget
from multi_compare import datasets_from_parsed
from multi_compare_gui import MultiComparisonDialog
from parse_pna_cal import CalSetHeader, ComplexTrace, ParsedCalFile


def parsed(name, value, axis=(1e9, 2e9)):
    header = CalSetHeader('PNA Cal File', 1, 3, 1, name, 'guid', '', 0, 0, 0, 0)
    term = ComplexTrace('Directivity(1,1)', 2, 3, 1, [(value, 0.), (value + 1, 0.)], axis)
    mapped = ComplexTrace('SA(1,1)', 2, 3, 1, [(value + 10, 0.), (value + 11, 0.)], axis)
    return ParsedCalFile(0, header, [], named_error_terms=[term], mapped_measurements=[mapped])


def marker_readings(dialog):
    return [row.get_text() for row in dialog.marker_annotation.get_child().get_children()]


class MarkerGuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.dialog = MultiComparisonDialog(None, Path('/tmp/a.cal'), parsed('a', 1), TracePlotWidget)
        path = Path('/tmp/b.cal')
        self.dialog.add_groups(path, datasets_from_parsed(path, parsed('b', 4)))
        self.dialog.refresh_files()
        self.dialog.show()
        self.app.processEvents()

    def tearDown(self):
        self.dialog.close()
        self.app.processEvents()

    def test_marker_frequency_index_plot_and_category(self):
        d = self.dialog
        self.assertEqual(len(d.marker_samples), 2)
        self.assertFalse(hasattr(d, 'marker_table'))
        self.assertFalse(hasattr(d, 'summary'))
        d.marker_frequency.setText('1.9e9'); d.locate_marker()
        self.assertEqual(d.marker_index.value(), 1)
        self.assertEqual(d.marker_samples[0][1].frequency_hz, 2e9)
        self.assertEqual(d.marker_samples[0][1].value, (2., 0.))
        self.assertEqual(d.marker_samples[1][1].value, (5., 0.))
        self.assertIn('输入偏差', d.marker_info.text())
        d.mode.setCurrentIndex(2)
        self.assertEqual(marker_readings(d), ['2', '5'])
        plot = d.plot.figure.axes[0]
        self.assertEqual([label.get_text() for label in plot.get_legend().get_texts()],
                         [d.datasets[0].label + ' (reference)', d.datasets[1].label])
        self.assertGreaterEqual(len(d.marker_artists), 4)
        d.plot_marker_clicked(SimpleNamespace(button=1, xdata=1.0, inaxes=d.plot.figure.axes[0]))
        self.assertEqual(d.marker_index.value(), 0)
        d.category.setCurrentIndex(1); self.app.processEvents()
        self.assertEqual(d.terms.item(0, 0).text(), 'SA(1,1)')
        self.assertEqual(d.marker_samples[0][1].value, (11., 0.))
        d.marker_enabled.setChecked(False)
        self.assertEqual(d.marker_samples, [])
        self.assertFalse(d.marker_artists)

    def test_no_axis_requires_explicit_index_opt_in(self):
        d = self.dialog
        d.datasets[1] = datasets_from_parsed(Path('/tmp/b.cal'), parsed('b', 4, None))[0]
        d.refresh_files()
        self.assertEqual(d.marker_samples[1][1].status, '频率轴未确认')
        self.assertIsNone(d.marker_samples[1][1].value)
        self.assertEqual(marker_readings(d)[1], '—')
        self.assertIn('频率轴未确认', d.marker_info.toolTip())
        d.point_order.setChecked(True)
        self.assertEqual(d.marker_samples[1][1].status, '按点序（频率未确认）')
        self.assertEqual(d.marker_samples[1][1].value, (4., 0.))
        self.assertIsNone(d.marker_samples[1][1].frequency_hz)
        self.assertIn('按点序（频率未确认）', d.marker_info.toolTip())

    def test_arrow_keys_step_marker_and_respect_editing_and_bounds(self):
        d = self.dialog
        key = Qt.Key
        d.marker_go.setFocus()
        QTest.keyClick(d.marker_go, key.Key_Right)
        self.assertEqual(d.marker_index.value(), 1)
        self.assertEqual(d.marker_samples[0][1].frequency_hz, 2e9)
        QTest.keyClick(d.marker_go, key.Key_Right)
        self.assertEqual(d.marker_index.value(), 1)

        d.marker_frequency.setFocus()
        d.marker_frequency.setCursorPosition(2)
        QTest.keyClick(d.marker_frequency, key.Key_Left)
        self.assertEqual(d.marker_frequency.cursorPosition(), 1)
        self.assertEqual(d.marker_index.value(), 1)

        d.terms.setFocus()
        QTest.keyClick(d.terms, key.Key_Left)
        self.assertEqual(d.marker_index.value(), 0)
        QTest.keyClick(d.terms, key.Key_Left)
        self.assertEqual(d.marker_index.value(), 0)

        d.marker_enabled.setChecked(False)
        QTest.keyClick(d.terms, key.Key_Right)
        self.assertEqual(d.marker_index.value(), 0)

    def test_comparison_exports_remain_available(self):
        d = self.dialog
        with tempfile.TemporaryDirectory() as folder:
            target = str(Path(folder) / 'result.csv')
            with patch('multi_compare_gui.QFileDialog.getSaveFileName', return_value=(target, 'CSV')):
                d.save_summary()
                with open(target, encoding='utf-8-sig', newline='') as file:
                    rows = list(csv.reader(file))
                self.assertEqual(len(rows), 2)
                self.assertIn('最大复数差', rows[0])
                d.save_points()
                with open(target, encoding='utf-8-sig', newline='') as file:
                    rows = list(csv.reader(file))
                self.assertEqual(len(rows), 3)
                self.assertIn('current_real', rows[0])


if __name__ == '__main__':
    unittest.main()
