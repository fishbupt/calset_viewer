import math
import unittest
from pathlib import Path
from parse_pna_cal import CalSetHeader, CalSetHeaderRecord, ComplexTrace, ErrorTermSet, MappedMeasurementGroup, ParsedCalFile
from multi_compare import compare_trace, datasets_from_parsed, marker_sample, nearest_marker_index, value_components


def trace(name, values, axis=(1e9, 2e9)):
    return ComplexTrace(name, 2, 3, 1, [(v.real, v.imag) for v in values], axis)

class MultiComparisonTests(unittest.TestCase):
    def test_marker_exact_matching_missing_axes_and_duplicates(self):
        reference = trace('x', [1 + 2j, 3 + 4j], (1e9, 2e9))
        current = trace('x', [8 + 9j, 5 + 6j], (1.5e9, 2e9))
        self.assertEqual(nearest_marker_index(reference, 1.9e9), 1)
        sample = marker_sample(reference, current, 1)
        self.assertEqual((sample.status, sample.frequency_hz, sample.point_index, sample.value),
                         ('频点匹配', 2e9, 1, (5., 6.)))
        self.assertEqual(marker_sample(reference, current, 0).status, '无对应频点')
        duplicate = trace('x', [5j, 6j], (2e9, 2e9))
        self.assertEqual(marker_sample(reference, duplicate, 1).status, '频点重复，无法唯一对应')
        self.assertEqual(marker_sample(duplicate, duplicate, 1, is_reference=True).value, (0., 6.))
        no_axis = trace('x', [5j, 6j], None)
        self.assertEqual(marker_sample(reference, no_axis, 1).status, '频率轴未确认')
        self.assertEqual(marker_sample(reference, no_axis, 1, allow_point_order=True).value, (0., 6.))
        self.assertEqual(marker_sample(reference, trace('x', [1j], None), 1, allow_point_order=True).status,
                         '点数不同，无法按点序对应')
        self.assertEqual(marker_sample(reference, None, 0).status, '当前文件缺少此项')
        with self.assertRaises(ValueError):
            nearest_marker_index(no_axis, 2e9)
        with self.assertRaises(ValueError):
            nearest_marker_index(reference, float('nan'))
    def test_phase_wrap_and_complex_statistics(self):
        a = trace('Directivity(1,1)', [complex(math.cos(math.radians(179)), math.sin(math.radians(179))), 2j])
        b = trace('Directivity(1,1)', [complex(math.cos(math.radians(-179)), math.sin(math.radians(-179))), 1j])
        result = compare_trace(a, b)
        self.assertEqual(result.status, '逐频点')
        self.assertAlmostEqual(result.delta_phase[0], -2)
        self.assertAlmostEqual(result.delta_db[1], 20 * math.log10(2))
        self.assertEqual(result.peak_index, 1)
        self.assertAlmostEqual(result.max_complex, 1)
        self.assertAlmostEqual(result.rms_complex, math.sqrt(sum(abs(x)**2 for x in result.residuals) / 2))

    def test_unknown_axes_require_confirmation_and_disagreement_never_uses_index(self):
        v = [1+0j, 2+0j]
        a, b = trace('X', v), trace('X', v, None)
        self.assertEqual(compare_trace(a, b).status, '频率轴未确认')
        self.assertEqual(compare_trace(b, b).status, '频率轴未确认')
        self.assertEqual(compare_trace(a, b, allow_point_order=True).status, '按点序（频率未确认）')
        self.assertEqual(compare_trace(a, trace('X', v, (1e9, 3e9)), allow_point_order=True).status, '频率轴不一致')
        self.assertEqual(compare_trace(a, trace('X', [1+0j], None), allow_point_order=True).status, '点数不同或无数据')
        self.assertEqual(compare_trace(None, a).status, '当前文件缺少此项')

    def test_zeros_and_nonfinite(self):
        a = trace('X', [0j, 1+0j]); b = trace('X', [1+0j, 1+0j])
        result = compare_trace(a, b)
        self.assertTrue(math.isnan(result.delta_db[0]))
        self.assertTrue(math.isnan(result.delta_phase[0]))
        self.assertEqual(result.max_complex, 1)
        self.assertTrue(math.isnan(value_components((1e-16, 0))[0]))
        self.assertEqual(compare_trace(trace('X', [complex(math.nan, 0), 1j]), b).status, '含非有限复数值')

    def test_power_terms_are_included_without_guessing_axes(self):
        h = CalSetHeader('PNA Cal File', 1, 3, 1, 'name', 'guid', '', 0, 0, 0, 0)
        p = ParsedCalFile(0, h, [], named_error_terms=[trace('Directivity(1,1)', [1j, 1j])],
                          power_error_terms=[trace('SourcePowerCorrection(1)', [1j, 1j], None)])
        datasets = datasets_from_parsed(Path('a.cal'), p)
        self.assertEqual(set(datasets[0].traces), {'directivity(1,1)', 'sourcepowercorrection(1)'})
        self.assertIsNone(datasets[0].traces['sourcepowercorrection(1)'].frequencies_hz)
        p.power_error_terms.append(trace('DIRECTIVITY(1,1)', [1j, 1j]))
        with self.assertRaisesRegex(ValueError, '重复'):
            datasets_from_parsed(Path('a.cal'), p)

    def test_unidentified_matrix_rows_are_separate_from_named_terms(self):
        h = CalSetHeader('PNA Cal File', 1, 3, 1, 'name', 'guid', '', 0, 0, 0, 0)
        matrix = ErrorTermSet(0, 1006, 1, 1, [1, 2], [(50., 0.)] * 2,
                              [1., 2.], [[(1., 0.), (2., 0.)]])
        parsed = ParsedCalFile(0, h, [], error_term_set=matrix)
        row = datasets_from_parsed(Path('a.cal'), parsed)[0].traces['未命名矩阵行 term 0']
        self.assertEqual(row.frequencies_hz, (1e9, 2e9))
        self.assertIn('仅按行号', compare_trace(row, row).status)

    def test_mapped_only_and_error_terms_remain_separate(self):
        h = CalSetHeader('PNA Cal File', 1, 3, 1, 'name', 'guid', '', 0, 0, 0, 0)
        mapped = trace('SA(1,1)', [1j, 2j], None)
        error = trace('SA(1,1)', [3j, 4j])
        parsed = ParsedCalFile(0, h, [], mapped_measurements=[mapped])
        dataset = datasets_from_parsed(Path('a.cal'), parsed)[0]
        self.assertEqual(dataset.traces, {})
        self.assertIs(dataset.mapped_traces['sa(1,1)'], mapped)
        parsed.named_error_terms = [error]
        dataset = datasets_from_parsed(Path('a.cal'), parsed)[0]
        self.assertIs(dataset.traces['sa(1,1)'], error)
        self.assertIs(dataset.traces_for('mapped')['sa(1,1)'], mapped)
        self.assertEqual(compare_trace(mapped, mapped).status, '频率轴未确认')
        self.assertEqual(compare_trace(mapped, mapped, allow_point_order=True).status, '按点序（频率未确认）')

    def test_diq_mapped_traces_stay_with_their_own_calset(self):
        h = CalSetHeader('PNA Cal File', 1, 3, 1, 'DIQ1', 'guid', '', 0, 0, 0, 0)
        records = [CalSetHeaderRecord(f'DIQ{i}', str(i), '', 0) for i in (1, 2, 3)]
        groups = [MappedMeasurementGroup(record, [trace('SA_0(1,1)', [complex(i), complex(i)])], [])
                  for i, record in enumerate(records, 1)]
        parsed = ParsedCalFile(0, h, [], mapped_measurement_groups=groups)
        datasets = datasets_from_parsed(Path('diq.cal'), parsed)
        self.assertEqual([d.name for d in datasets], ['DIQ1', 'DIQ2', 'DIQ3'])
        self.assertEqual([d.mapped_traces['sa_0(1,1)'].points[0][0] for d in datasets], [1, 2, 3])
        self.assertTrue(all(not d.traces for d in datasets))

if __name__ == '__main__':
    unittest.main()
