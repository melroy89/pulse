const Applet = imports.ui.applet;
const PopupMenu = imports.ui.popupMenu;
const Settings = imports.ui.settings;
const { Clutter, Gio, GLib, Pango, St } = imports.gi;

const READING_WIDTH = 84;
const CHART_WIDTH = 148;
const PANEL_GROUPS = [
    { label: 'CPU', symbol: 'cpu', metrics: { 'panel-cpu': 'cpu', 'panel-cpu-power': 'cpuPower' } },
    { label: 'GPU', symbol: 'gpu', metrics: { 'panel-gpu': 'gpu', 'panel-gpu-power': 'gpuPower' } },
    { metrics: { 'panel-disk': 'disk' } },
    { metrics: { 'panel-inference': 'inference' } },
];

function panelSymbol(kind) {
    const symbol = new St.DrawingArea({
        width: 13,
        height: 13,
        y_align: Clutter.ActorAlign.CENTER,
    });
    symbol.connect('repaint', area => {
        const [width, height] = area.get_surface_size();
        const cr = area.get_context();
        const color = area.get_theme_node().get_foreground_color();
        cr.scale(width / 13, height / 13);
        cr.setSourceRGBA(color.red / 255, color.green / 255, color.blue / 255, color.alpha / 255);
        cr.setLineWidth(1);
        if (kind === 'cpu') {
            cr.rectangle(3.5, 3.5, 6, 6);
            for (const pin of [4.5, 6.5, 8.5]) {
                cr.moveTo(pin, 1.5);
                cr.lineTo(pin, 3.5);
                cr.moveTo(pin, 9.5);
                cr.lineTo(pin, 11.5);
                cr.moveTo(1.5, pin);
                cr.lineTo(3.5, pin);
                cr.moveTo(9.5, pin);
                cr.lineTo(11.5, pin);
            }
        } else {
            cr.rectangle(2.5, 3.5, 9, 6);
            cr.moveTo(1.5, 2.5);
            cr.lineTo(1.5, 10.5);
            cr.moveTo(8, 6.5);
            cr.arc(6.5, 6.5, 1.5, 0, 2 * Math.PI);
            cr.moveTo(9.5, 6.5);
            cr.lineTo(10.5, 6.5);
        }
        cr.stroke();
        cr.$dispose();
    });
    return symbol;
}

function measure(value, unit, decimals = 0) {
    return Number.isFinite(value)
        ? `${value.toFixed(decimals)} ${unit}` : null;
}

function panelMeasure(value, unit, decimals, width) {
    if (!Number.isFinite(value))
        return null;
    const digits = value.toFixed(decimals).padStart(width, '\u2007');
    const separator = !unit || unit === '%' ? '' : '\u202f';
    return `${digits}${separator}${unit}`;
}

function chartCeiling(history, current, minimum) {
    const peak = Math.max(0, ...history.filter(Number.isFinite));
    const needed = Math.max(minimum, peak * 1.15);
    if (current && peak <= current && needed > current * 0.4)
        return current;

    const magnitude = 10 ** Math.floor(Math.log10(needed));
    return [1, 2, 5, 10].map(step => step * magnitude).find(step => step >= needed);
}

function difference(current, previous) {
    return Number.isFinite(current) && Number.isFinite(previous) && current >= previous
        ? current - previous : null;
}

function demoSnapshot() {
    const time = GLib.get_monotonic_time() / 1000000;
    const wave = (Math.sin(time / 4) + 1) / 2;
    return {
        time,
        cpu: { busy: 20 + 45 * wave, watts: 80 + 65 * wave, temperature: 42 + 19 * wave },
        gpus: [{ id: 'demo-gpu', name: 'AMD Radeon', busy: 15 + 75 * wave,
            watts: 40 + 140 * wave, vram: 14.2, hotspot: 48 + 28 * wave }],
        disks: [
            { id: 'demo1', name: 'Crucial T705', readRate: 540 * wave, writeRate: 22,
                busy: 70 * wave, temperature: 47 },
            { id: 'demo2', name: 'Crucial T500', readRate: 8, writeRate: 60 * wave,
                busy: 22 * wave, temperature: 39 },
        ],
        inference: [{ id: 'demo', engine: 'Inference', status: 'online',
            active: 1, throughput: 34 + 14 * wave }],
    };
}

class ReadingRow extends PopupMenu.PopupBaseMenuItem {
    constructor() {
        super({ reactive: false });
        this.actor.remove_style_class_name('popup-menu-item');
        this.actor.add_style_class_name('pulse-reading-row');

        const layout = new St.BoxLayout({ style_class: 'pulse-reading-layout', x_expand: true });
        const text = new St.BoxLayout({ vertical: true, width: 4 * READING_WIDTH });
        this.title = new St.Label({ style_class: 'pulse-reading-title' });
        this.title.clutter_text.ellipsize = Pango.EllipsizeMode.END;
        this.details = new St.Label({ style_class: 'pulse-reading-details' });
        this.details.clutter_text.ellipsize = Pango.EllipsizeMode.END;
        text.add_child(this.title);
        text.add_child(this.details);

        this.metrics = new St.BoxLayout();
        this.values = Array.from({ length: 4 }, () => {
            const value = new St.Label({ style_class: 'pulse-reading-value', width: READING_WIDTH });
            value.clutter_text.ellipsize = Pango.EllipsizeMode.END;
            this.metrics.add_child(value);
            return value;
        });
        text.add_child(this.metrics);
        layout.add_child(text);

        this.chartBox = new St.BoxLayout({
            vertical: true,
            width: CHART_WIDTH,
            y_align: Clutter.ActorAlign.CENTER,
        });
        this.scale = new St.Label({
            style_class: 'pulse-chart-scale',
            x_align: Clutter.ActorAlign.END,
        });
        this.chart = new St.DrawingArea({ style_class: 'pulse-chart', width: CHART_WIDTH, height: 36 });
        this.chart.connect('repaint', area => this.drawChart(area));
        this.chartBox.add_child(this.scale);
        this.chartBox.add_child(this.chart);
        layout.add_child(this.chartBox);
        this.addActor(layout, { expand: true, span: -1 });
    }

    update({ title, details, readings, history, historyLength, chart }) {
        this.title.set_text(title);
        this.details.set_text(details || '');
        this.details.visible = Boolean(details);
        this.metrics.visible = Boolean(readings?.some(Boolean));
        this.values.forEach((value, index) => {
            const reading = readings?.[index];
            value.set_text(reading?.text ?? reading ?? '');
            value.set_accessible_name(reading?.accessibleName ?? null);
        });
        this.history = history;
        this.historyLength = historyLength;
        this.chartBox.visible = Boolean(history?.some(Number.isFinite));
        if (this.chartBox.visible) {
            this.ceiling = chart.adaptive
                ? chartCeiling(history, this.ceiling, chart.ceiling)
                : chart.ceiling;
            this.chart.set_style_class_name(`pulse-chart pulse-chart-${chart.kind}`);
            this.scale.set_text(`${chart.label} · ${this.ceiling} ${chart.unit}`);
            this.chart.queue_repaint();
        }
    }

    drawChart(area) {
        const [width, height] = area.get_surface_size();
        const cr = area.get_context();
        const color = area.get_theme_node().get_foreground_color();
        const rgb = [color.red / 255, color.green / 255, color.blue / 255];
        const bottom = height - 3;
        const stride = (width - 6) / (this.historyLength - 1);

        cr.setSourceRGBA(...rgb, 0.18);
        cr.setLineWidth(1);
        for (const fraction of [0, 0.5, 1]) {
            const y = bottom - fraction * (height - 6);
            cr.moveTo(3, y);
            cr.lineTo(width - 3, y);
        }
        cr.stroke();

        const segments = [[]];
        const values = this.history ?? [];
        values.forEach((value, index) => {
            if (!Number.isFinite(value)) {
                if (segments.at(-1).length)
                    segments.push([]);
                return;
            }
            const x = width - 3 - (values.length - 1 - index) * stride;
            const y = bottom - Math.min(1, Math.max(0, value / this.ceiling)) * (height - 6);
            segments.at(-1).push([x, y]);
        });
        for (const points of segments.filter(segment => segment.length)) {
            const [first, ...rest] = points;
            const last = points.at(-1);
            cr.moveTo(first[0], bottom);
            for (const point of points)
                cr.lineTo(...point);
            cr.lineTo(last[0], bottom);
            cr.closePath();
            cr.setSourceRGBA(...rgb, 0.15);
            cr.fill();

            cr.moveTo(...first);
            for (const point of rest)
                cr.lineTo(...point);
            cr.setSourceRGBA(...rgb, 0.82);
            cr.setLineWidth(1.5);
            cr.stroke();
        }
        const latest = segments.at(-1).at(-1);
        if (latest) {
            cr.arc(...latest, 2, 0, 2 * Math.PI);
            cr.setSourceRGBA(...rgb, 1);
            cr.fill();
        }
        cr.$dispose();
    }
}

class Pulse extends Applet.TextIconApplet {
    constructor(metadata, orientation, panelHeight, instanceId) {
        super(orientation, panelHeight, instanceId);
        this.set_applet_tooltip('Pulse');
        this.panelContent = new St.BoxLayout();
        this.panelContent.set_style('spacing: 4px;');
        this.panelStatus = new St.Label({ style_class: 'applet-label' });
        this.panelContent.add_child(this.panelStatus);
        this.panelGroups = PANEL_GROUPS.map(({ label, symbol, metrics }) => {
            const box = new St.BoxLayout();
            box.set_style('spacing: 2px;');
            const value = new St.Label({ style_class: 'applet-label' });
            if (symbol)
                box.add_child(panelSymbol(symbol));
            box.add_child(value);
            this.panelContent.add_child(box);
            return { box, label, value, metrics };
        });
        this._layoutBin.set_child(this.panelContent);
        this.actor.set_label_actor(this.panelContent);

        this.menuManager = new PopupMenu.PopupMenuManager(this);
        this.menu = new Applet.AppletPopupMenu(this, orientation);
        this.menuManager.addMenu(this.menu);
        this.section = new PopupMenu.PopupMenuSection();
        this.menu.addMenuItem(this.section);
        this.rows = new Map();
        this.history = new Map();
        this.updateRows([{ id: 'status', title: 'Collecting readings…' }]);
        this.previous = null;
        this.process = null;
        this.collector = GLib.build_filenamev([metadata.path, 'collect.py']);
        this.settings = new Settings.AppletSettings(this, metadata.uuid, instanceId);
        this.settings.bind('demo', 'demo', () => this.reset());
        const oldPort = this.settings.getValue('inference-port');
        if (oldPort > 0) {
            this.settings.setValue('manual-port', oldPort);
            this.settings.setValue('inference-mode', 'manual');
            this.settings.setValue('inference-port', 0);
        }
        this.settings.bind('inference-mode', 'inferenceMode', () => this.reset());
        this.settings.bind('manual-port', 'manualPort', () => this.reset());
        this.settings.bind('refresh-interval', 'refreshInterval', () => this.changeInterval());
        this.settings.bind('history-window', 'historyWindow');
        this.panelReadings = {};
        this.settings.bind('panel-icon', 'showPanelIcon', () => this.updatePanelIcon());
        for (const { metrics } of PANEL_GROUPS) {
            for (const key of Object.keys(metrics))
                this.settings.bind(key, key, () => this.updatePanelLabel());
        }
        this.updatePanelIcon();
    }

    on_applet_added_to_panel() {
        this.sample();
        this.startTimer();
    }

    startTimer() {
        this.timer = GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, this.refreshInterval, () => {
            this.sample();
            return GLib.SOURCE_CONTINUE;
        });
    }

    changeInterval() {
        if (!this.timer)
            return;
        GLib.source_remove(this.timer);
        this.reset();
        this.startTimer();
    }

    on_applet_clicked() {
        this.menu.toggle();
    }

    on_orientation_changed(orientation) {
        this.menu?.setOrientation(orientation);
    }

    on_applet_removed_from_panel() {
        this.stopSample();
        if (this.timer)
            GLib.source_remove(this.timer);
        this.timer = 0;
        this.settings.finalize();
        this.menu.destroy();
    }

    stopSample() {
        if (this.process)
            this.process.force_exit();
        this.process = null;
    }

    reset() {
        this.stopSample();
        this.previous = null;
        this.history.clear();
        if (this.timer)
            this.sample();
    }

    sample() {
        if (this.demo) {
            const sample = demoSnapshot();
            if (this.inferenceMode === 'off')
                sample.inference = [];
            this.present(sample);
            return;
        }
        if (this.process)
            return;

        let process;
        try {
            process = Gio.Subprocess.new(
                ['/usr/bin/python3', '-B', this.collector, String(this.inferenceMode === 'off' ? -1
                    : this.inferenceMode === 'manual' ? this.manualPort : 0),
                '--publish'],
                Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_SILENCE
            );
        } catch {
            this.unavailable();
            return;
        }
        this.process = process;
        let timeout = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 1800, () => {
            timeout = 0;
            process.force_exit();
            return GLib.SOURCE_REMOVE;
        });
        process.communicate_utf8_async(null, null, (source, result) => {
            if (timeout)
                GLib.source_remove(timeout);
            try {
                const [, output] = source.communicate_utf8_finish(result);
                if (this.process !== process)
                    return;
                if (!source.get_successful())
                    throw new Error('Collector failed');
                this.present(JSON.parse(output));
            } catch {
                if (this.process === process)
                    this.unavailable();
            } finally {
                if (this.process === process)
                    this.process = null;
            }
        });
    }

    updatePanelIcon() {
        if (this.showPanelIcon)
            this.set_applet_icon_symbolic_name('utilities-system-monitor-symbolic');
        else
            this.hide_applet_icon();
        this._applet_icon_box.visible = this.showPanelIcon;
        if (this.showPanelIcon)
            this.actor.add_style_class_name('pulse-panel');
        else
            this.actor.remove_style_class_name('pulse-panel');
        this.set_show_label_in_vertical_panels(!this.showPanelIcon);
        this.updatePanelLabel();
    }

    updatePanelLabel() {
        const labels = this.demo ? ['Demo'] : [];
        for (const { box, label, value, metrics } of this.panelGroups) {
            const values = Object.entries(metrics)
                .filter(([key, metric]) => this[key] && this.panelReadings[metric])
                .map(([, metric]) => this.panelReadings[metric]);
            box.visible = values.length > 0;
            value.set_text(values.join(' '));
            if (values.length)
                labels.push([label, ...values].filter(Boolean).join(' '));
        }

        // A text-only applet needs a visible click target even with no readings.
        this.panelStatus.set_text(this.demo ? 'Demo' : !labels.length && !this.showPanelIcon ? 'Pulse' : '');
        this.panelStatus.visible = Boolean(this.panelStatus.text);
        const description = labels.join(' ') || this.panelStatus.text;
        this.set_applet_label(description);
        this.panelContent.set_accessible_name(description);
        this.set_applet_tooltip(description
            ? `Pulse\n${description.replaceAll('\u2007', '')}`
            : 'Pulse');
    }

    unavailable() {
        this.previous = null;
        this.history.clear();
        this.panelReadings = {};
        this.updatePanelLabel();
        this.updateRows([{ id: 'status', title: 'Telemetry unavailable' }]);
    }

    present(sample) {
        const previous = this.previous;
        const elapsed = previous ? sample.time - previous.time : 0;
        const rate = (current, before, scale = 1) => {
            const delta = difference(current, before);
            return elapsed > 0 && delta !== null ? delta / elapsed / scale : null;
        };
        const { cpu, gpus, disks, inference } = sample;
        const total = difference(cpu.total, previous?.cpu.total);
        const idle = difference(cpu.idle, previous?.cpu.idle);
        const cpuBusy = cpu.busy ?? (total > 0 && idle !== null && idle <= total
            ? 100 * (1 - idle / total) : null);

        const oldServers = new Map(previous?.inference.map(server => [server.id, server]));
        const servers = inference.map(server => {
            const previousServer = oldServers.get(server.id);
            const old = previousServer?.telemetry_id === server.telemetry_id ? previousServer : null;
            const generatedRate = old?.engine === server.engine
                ? rate(server.generated, old.generated) : null;
            const slotRates = Object.entries(server.slots ?? {})
                .map(([id, count]) => rate(count, old?.slots?.[id]))
                .filter(Number.isFinite);
            const slotRate = slotRates.reduce((total, value) => total + value, 0);
            const tokens = slotRates.length ? slotRate
                : generatedRate ?? (server.active > 0 ? server.throughput : null);
            return { ...server, tokens };
        });
        const throughputs = servers.filter(server => server.status === 'online')
            .map(server => server.tokens ?? (server.active === 0 ? 0 : null))
            .filter(Number.isFinite);
        const tokens = throughputs.length ? throughputs.reduce((total, value) => total + value, 0) : null;
        const cpuLabel = panelMeasure(cpuBusy, '%', 0, 3);
        const gpuBusy = panelMeasure(gpus[0]?.busy, '%', 0, 3);
        const gpuPower = panelMeasure(gpus[0]?.watts, 'W', 0, 3);
        const cpuPower = panelMeasure(cpu.watts, 'W', 0, 3);
        this.panelReadings = {
            cpu: cpuLabel,
            cpuPower: cpuPower,
            gpu: gpuBusy,
            gpuPower: gpuPower,
            inference: panelMeasure(tokens, 'tok/s', 1, 5),
        };

        const rows = [];
        const historyLength = Math.floor(this.historyWindow / this.refreshInterval) + 1;
        const add = (id, title, readings, trend, chart, status) => {
            const history = this.history.get(id) ?? [];
            history.push(Number.isFinite(trend) ? trend : null);
            if (history.length > historyLength)
                history.splice(0, history.length - historyLength);
            this.history.set(id, history);
            rows.push({ id, title, readings, details: readings.some(Boolean) ? null
                : status ?? 'Waiting for readings', history, historyLength, chart });
        };
        if (this.demo)
            rows.push({ id: 'demo', title: 'Demo mode', details: 'Simulated readings' });
        add('cpu', 'CPU', [measure(cpuBusy, '%'), measure(cpu.watts, 'W'),
            measure(cpu.temperature, '°C', 1)], cpuBusy,
        { kind: 'cpu', label: 'Load', ceiling: 100, unit: '%' });
        for (const gpu of gpus) {
            add(gpu.id, gpu.name, [measure(gpu.busy, '%'), measure(gpu.watts, 'W'),
                measure(gpu.hotspot, '°C hot') ?? measure(gpu.temperature, '°C'),
                measure(gpu.vram, 'GiB VRAM', 1)], gpu.busy,
            { kind: 'gpu', label: 'Load', ceiling: 100, unit: '%' });
        }
        if (!gpus.length)
            rows.push({ id: 'gpu', title: 'GPU', details: 'Telemetry unavailable' });

        const oldDisks = new Map(previous?.disks.map(disk => [disk.id, disk]));
        let totalRead = null;
        let totalWrite = null;
        for (const disk of disks) {
            const old = oldDisks.get(disk.id);
            const read = disk.readRate ?? rate(disk.read, old?.read, 1024 ** 2);
            const write = disk.writeRate ?? rate(disk.written, old?.written, 1024 ** 2);
            if (read !== null && write !== null) {
                totalRead = (totalRead ?? 0) + read;
                totalWrite = (totalWrite ?? 0) + write;
            }
            const busy = disk.busy ?? rate(disk.busy_ms, old?.busy_ms, 10);
            const utilisation = busy === null ? null : Math.min(busy, 100);
            const throughput = read !== null && write !== null ? read + write : null;
            const readLabel = measure(read, 'MiB/s', 1);
            const writeLabel = measure(write, 'MiB/s', 1);
            add(disk.id, disk.name, [
                readLabel && { text: `↑ ${readLabel}`, accessibleName: `Read ${readLabel}` },
                writeLabel && { text: `↓ ${writeLabel}`, accessibleName: `Write ${writeLabel}` },
                measure(utilisation, '% busy'),
                measure(disk.temperature, '°C')], throughput,
            { kind: 'disk', label: 'Read + write', ceiling: 10, unit: 'MiB/s', adaptive: true });
        }
        if (!disks.length)
            rows.push({ id: 'disks', title: 'Disks', details: 'Telemetry unavailable' });

        if (!servers.length && this.inferenceMode !== 'off') {
            rows.push({ id: 'inference', title: 'Inference', details: this.inferenceMode === 'manual'
                ? 'Configured endpoint unavailable' : 'No local inference server detected' });
        }
        for (const server of servers) {
            const status = {
                auth: 'Add a bearer token in Configure → Inference',
                'keyring-locked': 'Desktop keyring is locked',
                'keyring-unavailable': 'Desktop keyring unavailable',
                'token-rejected': 'Server rejected the bearer token',
                'no-metrics': 'Throughput metrics unavailable',
                online: server.active === 0 ? 'Idle'
                    : server.active > 0 ? 'Processing' : 'Connected',
            };
            const title = server.model ? `${server.engine} · ${server.model}`
                : servers.length > 1 ? `${server.engine} · :${server.port}` : server.engine;
            add(`inference-${server.id}`, title, [server.tokens > 0 ? measure(server.tokens, 'tok/s', 1) : null],
                server.tokens ?? (server.active === 0 ? 0 : null),
                { kind: 'inference', label: 'Generation', ceiling: 20, unit: 'tok/s', adaptive: true },
                status[server.status]);
        }
        this.panelReadings.disk = totalRead === null ? null
            : `↑${panelMeasure(totalRead, '', 1, 6)} ↓${panelMeasure(totalWrite, 'MiB/s', 1, 6)}`;
        this.updatePanelLabel();
        this.updateRows(rows);
        this.previous = sample;
    }

    updateRows(rows) {
        const ids = rows.map(row => row.id);
        if (ids.join() !== [...this.rows.keys()].join()) {
            this.section.removeAll();
            this.rows.clear();
            for (const id of ids) {
                const row = new ReadingRow();
                this.section.addMenuItem(row);
                this.rows.set(id, row);
            }
            for (const id of this.history.keys()) {
                if (!this.rows.has(id))
                    this.history.delete(id);
            }
        }
        for (const row of rows)
            this.rows.get(row.id).update(row);
    }
}

function main(metadata, orientation, panelHeight, instanceId) {
    return new Pulse(metadata, orientation, panelHeight, instanceId);
}
