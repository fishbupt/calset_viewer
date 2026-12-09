"""Offscreen checks for multi-CalSet marker interaction."""
import os
import unittest
from pathlib import Path
from types import SimpleNamespace
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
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
        self.assertEqual(d.marker_table.rowCount(), 2)
        d.marker_frequency.setText('1.9e9'); d.locate_marker()
        self.assertEqual(d.marker_index.value(), 1)
        self.assertEqual(d.marker_table.item(0, 2).text(), '2000000000')
        self.assertEqual(d.marker_table.item(0, 4).text(), '2')
        self.assertEqual(d.marker_table.item(1, 4).text(), '5')
        self.assertIn('输入偏差', d.marker_info.text())
        self.assertGreaterEqual(len(d.marker_artists), 4)
        d.plot_marker_clicked(SimpleNamespace(button=1, xdata=1.0, inaxes=d.plot.figure.axes[0]))
        self.assertEqual(d.marker_index.value(), 0)
        d.category.setCurrentIndex(1); self.app.processEvents()
        self.assertEqual(d.terms.item(0, 0).text(), 'SA(1,1)')
        self.assertEqual(d.marker_table.item(0, 4).text(), '11')
        d.marker_enabled.setChecked(False)
        self.assertEqual(d.marker_table.rowCount(), 0)
        self.assertFalse(d.marker_artists)

    def test_no_axis_requires_explicit_index_opt_in(self):
        d = self.dialog
        d.datasets[1] = datasets_from_parsed(Path('/tmp/b.cal'), parsed('b', 4, None))[0]
        d.refresh_files()
        self.assertEqual(d.marker_table.item(1, 1).text(), '频率轴未确认')
        self.assertEqual(d.marker_table.item(1, 4).text(), '')
        d.point_order.setChecked(True)
        self.assertEqual(d.marker_table.item(1, 1).text(), '按点序（频率未确认）')
        self.assertEqual(d.marker_table.item(1, 4).text(), '4')
        self.assertEqual(d.marker_table.item(1, 2).text(), '')


if __name__ == '__main__':
    unittest.main()
