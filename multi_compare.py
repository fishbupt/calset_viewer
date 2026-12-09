"""Comparison of named CalSet traces without interpolation."""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path
from parse_pna_cal import ComplexTrace, ParsedCalFile
from calset_operations import named_calset_groups

MAGNITUDE_FLOOR = 1e-15

@dataclass
class Dataset:
    path: Path
    name: str
    traces: dict[str, ComplexTrace]
    port_info: str = "未知"
    mapped_traces: dict[str, ComplexTrace] = field(default_factory=dict)

    def traces_for(self, category: str) -> dict[str, ComplexTrace]:
        return self.mapped_traces if category == 'mapped' else self.traces

    @property
    def label(self) -> str:
        return f"{self.path} | {self.name}"

@dataclass
class Comparison:
    status: str
    frequency_hz: tuple[float, ...] | None = None
    residuals: tuple[complex, ...] = ()
    delta_db: tuple[float, ...] = ()
    delta_phase: tuple[float, ...] = ()
    max_complex: float | None = None
    rms_complex: float | None = None
    max_db: float | None = None
    max_phase: float | None = None
    peak_index: int | None = None


@dataclass(frozen=True)
class MarkerSample:
    status: str
    point_index: int | None = None
    frequency_hz: float | None = None
    value: tuple[float, float] | None = None


def trace_axis(trace: ComplexTrace | None) -> tuple[float, ...] | None:
    if trace is None or trace.frequencies_hz is None or len(trace.frequencies_hz) != len(trace.points):
        return None
    if not all(math.isfinite(freq) for freq in trace.frequencies_hz):
        return None
    return trace.frequencies_hz


def nearest_marker_index(trace: ComplexTrace, frequency_hz: float) -> int:
    axis = trace_axis(trace)
    if not axis:
        raise ValueError('参考数据缺少有效的逐点频率轴。')
    if not math.isfinite(frequency_hz) or frequency_hz < 0:
        raise ValueError('请输入非负且有限的频率。')
    return min(range(len(axis)), key=lambda i: abs(axis[i] - frequency_hz))


def marker_sample(reference: ComplexTrace | None, current: ComplexTrace | None, index: int, *,
                  is_reference: bool = False, allow_point_order: bool = False) -> MarkerSample:
    if reference is None or not 0 <= index < len(reference.points):
        return MarkerSample('参考数据缺失或索引无效')
    if current is None:
        return MarkerSample('当前文件缺少此项')
    ref_axis, current_axis = trace_axis(reference), trace_axis(current)
    frequency = ref_axis[index] if ref_axis is not None else None
    if is_reference:
        matched_index, status = index, ('参考频点' if frequency is not None else '参考点序（频率未确认）')
    elif ref_axis is None or current_axis is None:
        if not allow_point_order:
            return MarkerSample('频率轴未确认')
        if len(current.points) != len(reference.points):
            return MarkerSample('点数不同，无法按点序对应')
        matched_index, status = index, '按点序（频率未确认）'
    else:
        matches = [i for i, value in enumerate(current_axis)
                   if math.isclose(value, frequency, rel_tol=1e-12, abs_tol=1e-6)]
        if not matches:
            return MarkerSample('无对应频点')
        if len(matches) > 1:
            return MarkerSample('频点重复，无法唯一对应')
        matched_index, status = matches[0], '频点匹配'
    actual_frequency = current_axis[matched_index] if current_axis is not None else None
    value = current.points[matched_index]
    if not all(math.isfinite(v) for v in value):
        return MarkerSample('数值非有限', matched_index, actual_frequency)
    return MarkerSample(status, matched_index, actual_frequency, value)


def datasets_from_parsed(path: Path, parsed: ParsedCalFile) -> list[Dataset]:
    def index_traces(traces: list[ComplexTrace], name: str, category: str) -> dict[str, ComplexTrace]:
        result = {}
        for trace in traces:
            key = trace.key.casefold()
            if key in result:
                raise ValueError(f"CalSet {name} 的{category}含重复名称：{trace.key}")
            result[key] = trace
        return result

    # A DIQ file may contain the same trace names in different CalSets.
    # Keep each group's measurements associated with its own error terms.
    if parsed.mapped_measurement_groups:
        datasets = []
        for group in parsed.mapped_measurement_groups:
            name = group.calset.name
            errors = index_traces(group.error_terms, name, '误差项')
            mapped = index_traces(group.traces, name, '映射标准件测量')
            if errors or mapped:
                datasets.append(Dataset(path, name, errors, '未知', mapped))
        return datasets

    groups = named_calset_groups(parsed)
    if not parsed.mapped_measurement_groups and not groups and parsed.error_term_set:
        matrix = parsed.error_term_set
        axis = tuple(f * 1e9 for f in matrix.freqs_ghz)
        rows = [ComplexTrace(f'未命名矩阵行 Term {i}', 2, 4, 1, samples, axis)
                for i, samples in enumerate(matrix.error_terms)]
        if rows:
            groups = [(parsed.header.calset_name, rows)]
    if not groups and (parsed.power_error_terms or parsed.mapped_measurements):
        groups = [(parsed.header.calset_name, [])]
    result = []
    for name, traces in groups:
        all_traces = list(traces)
        if not parsed.mapped_measurement_groups:
            all_traces.extend(parsed.power_error_terms)
        by_key = index_traces(all_traces, name, '误差项')
        mapped = index_traces(parsed.mapped_measurements, name, '映射标准件测量')
        if by_key or mapped:
            info = parsed.stimulus_header.port_config if parsed.stimulus_header else ""
            if not info and parsed.error_term_set:
                info = ", ".join(map(str, parsed.error_term_set.port_ids))
            result.append(Dataset(path, name, by_key, info or "未知", mapped))
    return result


def value_components(point: tuple[float, float]) -> tuple[float, float]:
    re, im = point
    magnitude = math.hypot(re, im)
    if not math.isfinite(magnitude) or magnitude <= MAGNITUDE_FLOOR:
        return math.nan, math.nan
    return 20 * math.log10(magnitude), math.degrees(math.atan2(im, re))


def compare_trace(current: ComplexTrace | None, reference: ComplexTrace | None, *, allow_point_order: bool = False) -> Comparison:
    if reference is None:
        return Comparison("参考文件缺少此项")
    if current is None:
        return Comparison("当前文件缺少此项")
    count = len(reference.points)
    if not count or len(current.points) != count:
        return Comparison("点数不同或无数据")
    a, b = current.frequencies_hz, reference.frequencies_hz
    if a is None or b is None:
        if not allow_point_order:
            return Comparison("频率轴未确认")
        axis, status = None, "按点序（频率未确认）"
    else:
        if (len(a) != count or len(b) != count or
            not all(math.isfinite(x) and math.isfinite(y) and math.isclose(x, y, rel_tol=1e-12, abs_tol=1e-6) for x, y in zip(a, b))):
            return Comparison("频率轴不一致")
        axis, status = tuple(b), "逐频点"
    if current.key.startswith('未命名矩阵行 Term ') or reference.key.startswith('未命名矩阵行 Term '):
        status += '（仅按行号，含义未确认）'
    residuals = tuple(complex(*x) - complex(*y) for x, y in zip(current.points, reference.points))
    errors = tuple(abs(v) for v in residuals)
    if not all(math.isfinite(v) for v in errors):
        return Comparison("含非有限复数值")
    db, phase = [], []
    for current_point, reference_point in zip(current.points, reference.points):
        m, p = value_components(current_point)
        mr, pr = value_components(reference_point)
        db.append(m - mr)
        phase.append((p - pr + 180) % 360 - 180)
    valid_db = [abs(x) for x in db if math.isfinite(x)]
    valid_phase = [abs(x) for x in phase if math.isfinite(x)]
    peak = max(range(count), key=errors.__getitem__)
    maximum = errors[peak]
    rms = maximum * math.sqrt(math.fsum((v / maximum) ** 2 for v in errors) / count) if maximum else 0.0
    return Comparison(status, axis, residuals, tuple(db), tuple(phase), maximum, rms,
                      max(valid_db, default=None), max(valid_phase, default=None), peak)
