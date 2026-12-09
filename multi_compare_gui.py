"""Multi-CalSet comparison window."""
from __future__ import annotations

import csv
import logging
import math
from pathlib import Path
from PyQt6.QtCore import Qt, QObject, QThread, pyqtSignal
from PyQt6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QFileDialog,
    QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit, QMessageBox, QPushButton, QSpinBox, QSplitter,
    QTabWidget, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)
from calset_operations import read_calset_document
from multi_compare import (Dataset, compare_trace, datasets_from_parsed, marker_sample,
                           nearest_marker_index, trace_axis, value_components)

LOGGER = logging.getLogger('calset_viewer')
FILTER = '校准文件 (*.cal *.calset.json);;所有文件 (*)'
COLORS = ['#2563EB', '#D97706', '#0F9F6E', '#DC2626', '#7C3AED', '#0891B2', '#BE185D', '#4D7C0F', '#92400E', '#475569']
HEADERS = ['文件', '状态', '幅相有效/总点数', '最大复数差', '复数差 RMS', '最大幅度差 (dB)', '最大相位差 (°)', '复数差峰值位置']
MARKER_HEADERS = ['文件', '状态', '频率 (Hz)', '点索引', '实部', '虚部', '线性幅度', '幅度 (dB)', '相位 (°)']

class LoadWorker(QObject):
    done = pyqtSignal(object, object)
    def __init__(self, paths):
        super().__init__()
        self.paths = paths
    def run(self):
        results, errors = [], []
        for path in self.paths:
            try:
                results.append((path, datasets_from_parsed(path, read_calset_document(path))))
            except Exception as exc:
                LOGGER.exception('读取比较文件失败 | %s', path)
                errors.append(f'{path.name}: {exc}')
        self.done.emit(results, errors)

class MultiComparisonDialog(QDialog):
    def __init__(self, parent, current_path, parsed, plot_class):
        super().__init__(parent)
        self.setWindowTitle('多 CalSet 数据比较')
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, True)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.resize(1400, 850)
        self.datasets = []
        self.worker = self.thread = None
        self.results = []
        self.marker_identity = None
        self.marker_artists = []
        root = QVBoxLayout(self)
        split = QSplitter(Qt.Orientation.Horizontal)
        root.addWidget(split, 1)
        side = QWidget()
        sidebar = QVBoxLayout(side)
        sidebar.addWidget(QLabel('比较文件（最多 10 个）'))
        self.files = QTableWidget(0, 2)
        self.files.setHorizontalHeaderLabels(['显示', '文件 / CalSet'])
        self.files.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.files.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.files.setMinimumWidth(300)
        sidebar.addWidget(self.files, 2)
        buttons = QHBoxLayout()
        self.add_btn = QPushButton('添加文件…')
        self.remove_btn = QPushButton('移除选中')
        buttons.addWidget(self.add_btn); buttons.addWidget(self.remove_btn)
        sidebar.addLayout(buttons)
        sidebar.addWidget(QLabel('参考 CalSet'))
        self.reference = QComboBox(); sidebar.addWidget(self.reference)
        sidebar.addWidget(QLabel('参考文件始终参与比较'))
        self.point_order = QCheckBox('允许按点序比较（频率未确认）')
        sidebar.addWidget(self.point_order)
        sidebar.addWidget(QLabel('比较类别'))
        self.category = QComboBox()
        self.category.addItem('误差项', 'error')
        self.category.addItem('映射标准件测量', 'mapped')
        sidebar.addWidget(self.category)
        sidebar.addWidget(QLabel('数据项'))
        self.common = QCheckBox('仅显示共有数据项'); sidebar.addWidget(self.common)
        self.terms = QTableWidget(0, 2)
        self.terms.setHorizontalHeaderLabels(['数据项', '存在 / 已选'])
        self.terms.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.terms.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.terms.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.terms.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        sidebar.addWidget(self.terms, 3)
        split.addWidget(side)
        main = QWidget(); layout = QVBoxLayout(main)
        bar = QHBoxLayout(); self.info = QLabel('添加至少两份 CalSet 后比较。'); self.info.setWordWrap(True)
        bar.addWidget(self.info, 1)
        self.mode = QComboBox(); self.mode.addItems(['幅度（dB）', '相位（°）', '实部', '虚部']); bar.addWidget(self.mode)
        layout.addLayout(bar)
        marker_bar = QHBoxLayout()
        self.marker_enabled = QCheckBox('Marker'); self.marker_enabled.setChecked(True)
        marker_bar.addWidget(self.marker_enabled)
        marker_bar.addWidget(QLabel('频率 (Hz)'))
        self.marker_frequency = QLineEdit(); self.marker_frequency.setPlaceholderText('输入频率，定位最近采样点')
        self.marker_frequency.setMaximumWidth(190); marker_bar.addWidget(self.marker_frequency)
        self.marker_go = QPushButton('定位'); marker_bar.addWidget(self.marker_go)
        marker_bar.addWidget(QLabel('参考点索引'))
        self.marker_index = QSpinBox(); self.marker_index.setRange(0, 0); marker_bar.addWidget(self.marker_index)
        self.marker_info = QLabel(''); self.marker_info.setWordWrap(True); marker_bar.addWidget(self.marker_info, 1)
        layout.addLayout(marker_bar)
        self.plot = plot_class(self); layout.addWidget(self.plot, 3)
        self.details = QTabWidget()
        self.marker_table = QTableWidget(0, len(MARKER_HEADERS)); self.marker_table.setHorizontalHeaderLabels(MARKER_HEADERS)
        self.marker_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.marker_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.details.addTab(self.marker_table, 'Marker 数值')
        self.summary = QTableWidget(0, len(HEADERS)); self.summary.setHorizontalHeaderLabels(HEADERS)
        self.summary.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.summary.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.details.addTab(self.summary, '差异统计')
        layout.addWidget(self.details, 1)
        actions = QHBoxLayout(); self.export_summary = QPushButton('导出比较汇总 CSV')
        self.export_points = QPushButton('导出逐点数据 CSV')
        actions.addWidget(self.export_summary); actions.addWidget(self.export_points); actions.addStretch()
        close = QPushButton('关闭'); actions.addWidget(close); layout.addLayout(actions)
        split.addWidget(main); split.setStretchFactor(0, 0); split.setStretchFactor(1, 1)
        self.add_btn.clicked.connect(self.add_files); self.remove_btn.clicked.connect(self.remove_file)
        self.reference.currentIndexChanged.connect(self.refresh_terms)
        self.files.itemChanged.connect(self.files_changed)
        self.point_order.toggled.connect(self.show_term); self.common.toggled.connect(self.refresh_terms)
        self.category.currentIndexChanged.connect(self.category_changed)
        self.terms.currentCellChanged.connect(self.show_term); self.mode.currentIndexChanged.connect(self.show_term)
        self.marker_enabled.toggled.connect(self.refresh_marker)
        self.marker_index.valueChanged.connect(self.marker_index_changed)
        self.marker_go.clicked.connect(self.locate_marker)
        self.marker_frequency.returnPressed.connect(self.locate_marker)
        if self.plot.canvas is not None:
            self.plot.canvas.mpl_connect('button_press_event', self.plot_marker_clicked)
        self.export_summary.clicked.connect(self.save_summary); self.export_points.clicked.connect(self.save_points)
        close.clicked.connect(self.reject)
        groups = datasets_from_parsed(current_path, parsed)
        self.add_groups(current_path, groups)
        self.refresh_files()

    def add_groups(self, path, groups):
        if not groups:
            QMessageBox.information(self, '比较 CalSet', f'{path.name} 没有可比较的误差项或映射标准件测量。')
            return
        if len(groups) > 1:
            options = [f'{i + 1}. {g.name}' for i, g in enumerate(groups)]
            choice, ok = QInputDialog.getItem(self, '选择 CalSet', path.name, options, editable=False)
            if not ok: return
            groups = [groups[options.index(choice)]]
        for group in groups:
            if any(d.path.resolve() == path.resolve() and d.name == group.name for d in self.datasets):
                continue
            if len(self.datasets) >= 10:
                QMessageBox.information(self, '比较 CalSet', '最多支持 10 个 CalSet。'); break
            self.datasets.append(group)

    def add_files(self):
        paths, _ = QFileDialog.getOpenFileNames(self, '添加 CalSet', str(self.datasets[0].path.parent) if self.datasets else '', FILTER)
        if not paths: return
        self.add_btn.setEnabled(False); self.remove_btn.setEnabled(False)
        self.info.setText('正在读取比较文件…')
        self.thread = QThread(self); self.worker = LoadWorker([Path(p) for p in paths])
        self.worker.moveToThread(self.thread); self.thread.started.connect(self.worker.run)
        self.worker.done.connect(self.loaded); self.worker.done.connect(self.thread.quit)
        self.thread.finished.connect(self.cleanup_worker); self.thread.start()

    def loaded(self, results, errors):
        for path, groups in results:
            self.add_groups(path, groups)
        self.refresh_files()
        if errors: QMessageBox.warning(self, '部分文件读取失败', '\n'.join(errors))

    def cleanup_worker(self):
        self.worker = None; self.thread = None
        self.add_btn.setEnabled(True); self.remove_btn.setEnabled(True)

    def closeEvent(self, event):
        if self.thread is not None:
            QMessageBox.information(self, '正在读取', '请等待文件读取完成。'); event.ignore(); return
        super().closeEvent(event)

    def reject(self):
        if self.thread is not None:
            QMessageBox.information(self, '正在读取', '请等待文件读取完成。'); return
        super().reject()

    def remove_file(self):
        row = self.files.currentRow()
        if 0 <= row < len(self.datasets):
            self.datasets.pop(row); self.refresh_files()

    def refresh_files(self):
        previous = self.reference.currentData()
        checks = {}
        for i in range(self.files.rowCount()):
            label = self.files.item(i, 1)
            if label:
                checks[label.data(Qt.ItemDataRole.UserRole)] = self.files.item(i, 0).checkState()
        self.files.blockSignals(True); self.reference.blockSignals(True)
        self.files.setRowCount(len(self.datasets)); self.reference.clear()
        for i, d in enumerate(self.datasets):
            item = QTableWidgetItem(); item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
            identity = (str(d.path), d.name)
            item.setCheckState(checks.get(identity, Qt.CheckState.Checked))
            self.files.setItem(i, 0, item)
            label = QTableWidgetItem(d.label); label.setToolTip(f'{d.path}\n端口: {d.port_info}')
            label.setData(Qt.ItemDataRole.UserRole, identity)
            label.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            self.files.setItem(i, 1, label)
            self.reference.addItem(d.label, (str(d.path), d.name))
        index = self.reference.findData(previous)
        self.reference.setCurrentIndex(index if index >= 0 else 0)
        self.files.blockSignals(False); self.reference.blockSignals(False)
        self.refresh_terms()

    def files_changed(self, item):
        if item.column() == 0: self.refresh_terms()

    def selected(self):
        return [i for i in range(len(self.datasets)) if self.files.item(i, 0).checkState() == Qt.CheckState.Checked]

    def category_changed(self):
        self.terms.blockSignals(True)
        self.terms.setRowCount(0)
        self.terms.blockSignals(False)
        self.refresh_terms()

    def refresh_terms(self):
        selected = self.selected(); ref = self.reference.currentIndex()
        if ref >= 0 and ref not in selected: selected = [ref] + selected
        old = self.terms.item(self.terms.currentRow(), 0)
        old_key = old.data(Qt.ItemDataRole.UserRole) if old else None
        category = self.category.currentData()
        tables = {i: self.datasets[i].traces_for(category) for i in selected}
        keys = set().union(*(set(tables[i]) for i in selected)) if selected else set()
        if self.common.isChecked() and selected:
            keys = set.intersection(*(set(tables[i]) for i in selected))
        self.terms.blockSignals(True); self.terms.setRowCount(len(keys))
        chosen = 0
        for row, key in enumerate(sorted(keys)):
            trace = next(tables[i][key] for i in selected if key in tables[i])
            item = QTableWidgetItem(trace.key); item.setData(Qt.ItemDataRole.UserRole, key)
            self.terms.setItem(row, 0, item)
            self.terms.setItem(row, 1, QTableWidgetItem(f'{sum(key in tables[i] for i in selected)} / {len(selected)}'))
            if key == old_key: chosen = row
        if keys: self.terms.setCurrentCell(chosen, 0)
        self.terms.blockSignals(False); self.show_term()

    def show_term(self, *args):
        item = self.terms.item(self.terms.currentRow(), 0); ref_index = self.reference.currentIndex()
        self.results = []
        if not item or ref_index < 0:
            self.summary.setRowCount(0); self.export_summary.setEnabled(False); self.export_points.setEnabled(False)
            self.info.setText(f'当前选择没有可比较的{self.category.currentText()}。')
            self.marker_identity = None; self.marker_table.setRowCount(0)
            self.marker_frequency.setEnabled(False); self.marker_go.setEnabled(False); self.marker_index.setEnabled(False)
            self.marker_info.setText('参考数据不可用')
            if self.plot.figure: self.plot.figure.clear(); self.plot.canvas.draw_idle()
            return
        key = item.data(Qt.ItemDataRole.UserRole); ref = self.datasets[ref_index]
        selected = self.selected(); selected = [ref_index] + [i for i in selected if i != ref_index]
        category = self.category.currentData()
        reference = ref.traces_for(category).get(key)
        identity = (str(ref.path), ref.name, category, key)
        if identity != self.marker_identity:
            self.marker_identity = identity
            self.marker_index.blockSignals(True); self.marker_index.setValue(0); self.marker_index.blockSignals(False)
        self.marker_index.blockSignals(True)
        self.marker_index.setRange(0, max(0, len(reference.points) - 1) if reference else 0)
        self.marker_index.blockSignals(False)
        for i in selected[1:]:
            d = self.datasets[i]; current = d.traces_for(category).get(key)
            result = compare_trace(current, reference, allow_point_order=self.point_order.isChecked())
            self.results.append((d, current, reference, result))
        self.summary.setRowCount(len(self.results))
        for i, (d, current, reference, r) in enumerate(self.results):
            total = len(reference.points) if reference else (len(current.points) if current else 0)
            nvalid = sum(math.isfinite(x) for x in r.delta_phase)
            peak = (f'{r.frequency_hz[r.peak_index]:.12g} Hz' if r.frequency_hz is not None and r.peak_index is not None else
                    f'索引 {r.peak_index}' if r.peak_index is not None else '')
            fmt = lambda x: '' if x is None else f'{x:.8g}'
            vals = [d.label, r.status, f'{nvalid}/{total}', fmt(r.max_complex), fmt(r.rms_complex), fmt(r.max_db), fmt(r.max_phase), peak]
            for col, value in enumerate(vals): self.summary.setItem(i, col, QTableWidgetItem(value))
        hint = '；功率 dB 修正量请查看实部' if category == 'error' else ''
        self.info.setText(f'{self.category.currentText()} | {item.text()} | 参考: {ref.label} | Δ = 当前 − 参考 | 幅度为复数模的 dB 值{hint}')
        self.export_summary.setEnabled(bool(self.results)); self.export_points.setEnabled(any(r.residuals for _, _, _, r in self.results))
        self.draw_plot(key, selected, ref_index)
        self.refresh_marker()

    def draw_plot(self, key, selected, ref_index):
        fig, canvas = self.plot.figure, self.plot.canvas
        if fig is None or canvas is None: return
        fig.clear(); self.marker_artists = []; grid = fig.add_gridspec(2, 1, height_ratios=(2, 1), hspace=.12)
        upper = fig.add_subplot(grid[0]); lower = fig.add_subplot(grid[1], sharex=upper)
        upper.tick_params(labelbottom=False); mode = self.mode.currentIndex()
        traces = [self.datasets[i].traces_for(self.category.currentData()).get(key) for i in selected]
        use_frequency = all(t is None or (t.frequencies_hz is not None and len(t.frequencies_hz) == len(t.points)) for t in traces)
        for i, tr in zip(selected, traces):
            if tr is None: continue
            x = [hz / 1e9 for hz in tr.frequencies_hz] if use_frequency else list(range(len(tr.points)))
            y = [value_components(v)[mode] if mode < 2 else v[mode - 2] for v in tr.points]
            upper.plot(x, y, color=COLORS[i % len(COLORS)], linestyle='--' if i == ref_index else '-', linewidth=1.2,
                       label=self.datasets[i].label + (' (reference)' if i == ref_index else ''))
        for d, _, _, r in self.results:
            if not r.residuals: continue
            x = [f / 1e9 for f in r.frequency_hz] if use_frequency and r.frequency_hz is not None else list(range(len(r.residuals)))
            # Do not draw point-index differences on a frequency axis.
            if use_frequency and r.frequency_hz is None: continue
            differences = (r.delta_db, r.delta_phase,
                           tuple(v.real for v in r.residuals), tuple(v.imag for v in r.residuals))[mode]
            lower.plot(x, differences, color=COLORS[self.datasets.index(d) % len(COLORS)], linewidth=1.1)
        if traces and any(traces): upper.legend(fontsize=7, loc='best')
        lower.axhline(0, color='#94A3B8', linewidth=.8)
        quantity = ('Magnitude (dB)', 'Phase (°)', 'Real', 'Imaginary')[mode]
        upper.set_ylabel(quantity)
        lower.set_ylabel(f'Δ {quantity}')
        lower.set_xlabel('Frequency (GHz)' if use_frequency else 'Point index (frequency not confirmed)')
        for ax in (upper, lower): ax.grid(True, color='#E7ECF3'); ax.tick_params(labelsize=8)
        fig.subplots_adjust(left=.12, right=.97, top=.95, bottom=.16); canvas.draw_idle()

    def marker_context(self):
        item = self.terms.item(self.terms.currentRow(), 0)
        ref_index = self.reference.currentIndex()
        if item is None or not 0 <= ref_index < len(self.datasets):
            return None
        key = item.data(Qt.ItemDataRole.UserRole)
        category = self.category.currentData()
        reference = self.datasets[ref_index].traces_for(category).get(key)
        selected = [ref_index] + [i for i in self.selected() if i != ref_index]
        return key, category, ref_index, reference, selected

    def marker_index_changed(self, _index):
        self.refresh_marker()

    def locate_marker(self):
        context = self.marker_context()
        if context is None or context[3] is None:
            self.marker_info.setText('参考数据不可用'); return
        try:
            requested = float(self.marker_frequency.text().strip())
            index = nearest_marker_index(context[3], requested)
        except ValueError as exc:
            self.marker_info.setText(str(exc)); return
        self.marker_index.setValue(index)
        self.refresh_marker()
        actual = trace_axis(context[3])[index]
        self.marker_info.setText(f'最近采样点: {actual:.17g} Hz | 输入偏差: {actual - requested:.9g} Hz')

    def plot_marker_clicked(self, event):
        if (not self.marker_enabled.isChecked() or event.button != 1 or event.xdata is None
                or self.plot.figure is None or event.inaxes not in self.plot.figure.axes):
            return
        if self.plot.nav_toolbar.mode:
            return
        context = self.marker_context()
        if context is None or context[3] is None or not context[3].points:
            return
        _, _, _, reference, selected = context
        traces = [self.datasets[i].traces_for(context[1]).get(context[0]) for i in selected]
        use_frequency = all(t is None or (t.frequencies_hz is not None and len(t.frequencies_hz) == len(t.points)) for t in traces)
        if use_frequency:
            try:
                index = nearest_marker_index(reference, event.xdata * 1e9)
            except ValueError:
                return
        else:
            index = max(0, min(len(reference.points) - 1, round(event.xdata)))
        self.marker_index.setValue(index)
        self.refresh_marker()

    def refresh_marker(self, *_args):
        context = self.marker_context()
        active = self.marker_enabled.isChecked() and context is not None and context[3] is not None and bool(context[3].points)
        ref_axis = trace_axis(context[3]) if active else None
        self.marker_index.setEnabled(active)
        self.marker_frequency.setEnabled(active and ref_axis is not None)
        self.marker_go.setEnabled(active and ref_axis is not None)
        for artist in self.marker_artists:
            try:
                artist.remove()
            except ValueError:
                pass
        self.marker_artists = []
        if not active:
            self.marker_table.setRowCount(0); self.marker_info.setText('Marker 已关闭或参考数据不可用')
            if self.plot.canvas is not None: self.plot.canvas.draw_idle()
            return

        key, category, ref_index, reference, selected = context
        index = self.marker_index.value()
        if ref_axis is not None:
            self.marker_frequency.setText(f'{ref_axis[index]:.17g}')
            self.marker_info.setText(f'参考实际频点: {ref_axis[index]:.17g} Hz')
        else:
            self.marker_frequency.clear()
            self.marker_info.setText('参考频率未确认；其他文件仅可在启用点序比较后对应')
        traces = [self.datasets[i].traces_for(category).get(key) for i in selected]
        use_frequency = all(t is None or (t.frequencies_hz is not None and len(t.frequencies_hz) == len(t.points)) for t in traces)
        self.marker_table.setRowCount(len(selected))
        samples = []
        for row, (dataset_index, trace) in enumerate(zip(selected, traces)):
            sample = marker_sample(reference, trace, index, is_reference=dataset_index == ref_index,
                                   allow_point_order=self.point_order.isChecked())
            samples.append(sample)
            fmt = lambda value: '' if value is None or not math.isfinite(value) else f'{value:.17g}'
            re, im, magnitude, mag_db, phase = None, None, None, None, None
            if sample.value is not None:
                re, im = sample.value
                magnitude = math.hypot(re, im)
                mag_db, phase = value_components(sample.value)
            values = [self.datasets[dataset_index].label, sample.status, fmt(sample.frequency_hz),
                      '' if sample.point_index is None else str(sample.point_index),
                      fmt(re), fmt(im), fmt(magnitude), fmt(mag_db), fmt(phase)]
            for col, value in enumerate(values):
                self.marker_table.setItem(row, col, QTableWidgetItem(value))

        if self.plot.figure is not None and len(self.plot.figure.axes) >= 2:
            upper, lower = self.plot.figure.axes[:2]
            if not use_frequency or ref_axis is not None:
                x_ref = ref_axis[index] / 1e9 if use_frequency else index
                for ax in (upper, lower):
                    self.marker_artists.append(ax.axvline(x_ref, color='#334155', linestyle=':', linewidth=1))
                mode = self.mode.currentIndex()
                for dataset_index, sample in zip(selected, samples):
                    if sample.value is None:
                        continue
                    x = sample.frequency_hz / 1e9 if use_frequency and sample.frequency_hz is not None else sample.point_index
                    y = value_components(sample.value)[mode] if mode < 2 else sample.value[mode - 2]
                    if x is not None and math.isfinite(y):
                        artist, = upper.plot([x], [y], marker='o', linestyle='None', markersize=5,
                                             color=COLORS[dataset_index % len(COLORS)], label='_nolegend_')
                        self.marker_artists.append(artist)
            self.plot.canvas.draw_idle()

    def save_summary(self):
        path, _ = QFileDialog.getSaveFileName(self, '导出比较汇总', 'calset_summary.csv', 'CSV (*.csv)')
        if not path: return
        try:
            with open(path, 'w', newline='', encoding='utf-8-sig') as f:
                writer = csv.writer(f); writer.writerow(['参考', '类别', '数据项', *HEADERS])
                for term, d, current, reference, r in self.all_results():
                    total = len(reference.points) if reference else (len(current.points) if current else 0)
                    valid = sum(math.isfinite(x) for x in r.delta_phase)
                    peak = (f'{r.frequency_hz[r.peak_index]:.12g} Hz' if r.frequency_hz is not None and r.peak_index is not None else
                            f'索引 {r.peak_index}' if r.peak_index is not None else '')
                    fmt = lambda x: '' if x is None else f'{x:.8g}'
                    writer.writerow([self.reference.currentText(), self.category.currentText(), term, d.label, r.status, f'{valid}/{total}',
                                     fmt(r.max_complex), fmt(r.rms_complex), fmt(r.max_db), fmt(r.max_phase), peak])
        except OSError as exc: QMessageBox.critical(self, '导出失败', str(exc))

    def save_points(self):
        path, _ = QFileDialog.getSaveFileName(self, '导出当前类别全部逐点数据', 'calset_points.csv', 'CSV (*.csv)')
        if not path: return
        try:
            with open(path, 'w', newline='', encoding='utf-8-sig') as f:
                writer = csv.writer(f)
                writer.writerow(['reference', 'current', 'category', 'term', 'status', 'point_index', 'frequency_hz',
                                 'current_real', 'current_imag', 'reference_real', 'reference_imag',
                                 'current_magnitude_db', 'current_phase_deg', 'reference_magnitude_db', 'reference_phase_deg',
                                 'delta_real', 'delta_imag', 'delta_db', 'delta_phase_deg'])
                for term, d, current, reference, r in self.all_results():
                    for i, diff in enumerate(r.residuals):
                        cm, cp = value_components(current.points[i])
                        rm, rp = value_components(reference.points[i])
                        writer.writerow([self.reference.currentText(), d.label, self.category.currentText(), term, r.status, i,
                                         r.frequency_hz[i] if r.frequency_hz is not None else '',
                                         *current.points[i], *reference.points[i],
                                         *(v if math.isfinite(v) else '' for v in (cm, cp, rm, rp)), diff.real, diff.imag,
                                         r.delta_db[i] if math.isfinite(r.delta_db[i]) else '',
                                         r.delta_phase[i] if math.isfinite(r.delta_phase[i]) else ''])
        except OSError as exc: QMessageBox.critical(self, '导出失败', str(exc))

    def all_results(self):
        ref_index = self.reference.currentIndex()
        if ref_index < 0:
            return
        ref = self.datasets[ref_index]
        for row in range(self.terms.rowCount()):
            item = self.terms.item(row, 0)
            key = item.data(Qt.ItemDataRole.UserRole)
            category = self.category.currentData()
            reference = ref.traces_for(category).get(key)
            for i in self.selected():
                if i == ref_index:
                    continue
                d = self.datasets[i]
                current = d.traces_for(category).get(key)
                yield item.text(), d, current, reference, compare_trace(
                    current, reference, allow_point_order=self.point_order.isChecked()
                )
