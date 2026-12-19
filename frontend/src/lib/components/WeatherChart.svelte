<script lang="ts">
	import { onMount, onDestroy } from 'svelte';
	import type { WeatherData, ClimbingCondition } from '$lib/api/client';
	import { rockWetnessLabel } from '$lib/api/client';

	// Stable label for this chart instance (0.01% easter egg)
	const rockWetness = rockWetnessLabel();

	export let weather: WeatherData[];
	export let conditions: ClimbingCondition[];
	export let initialActive: Partial<Record<string, boolean>> | undefined = undefined;
	export let compact = false;

	// ── Toggle state ──────────────────────────────────────────────────────────
	type Toggle = 'temperature' | 'dewpoint' | 'humidity' | 'precipitation' | 'saturation' | 'rockTemp' | 'sunshine' | 'wind';

	let active: Record<string, boolean> = {
		temperature:   initialActive?.temperature   ?? true,
		dewpoint:      initialActive?.dewpoint      ?? false,
		humidity:      initialActive?.humidity      ?? true,
		precipitation: initialActive?.precipitation ?? true,
		saturation:    initialActive?.saturation    ?? true,
		rockTemp:      initialActive?.rockTemp      ?? false,
		sunshine:      initialActive?.sunshine      ?? false,
		wind:          initialActive?.wind          ?? false,
	};

	// Colors used for both toggle chips and chart series
	const COLORS: Record<string, string> = {
		temperature:   'rgb(239, 68, 68)',
		dewpoint:      'rgb(14, 165, 233)',
		humidity:      'rgb(59, 130, 246)',
		precipitation: 'rgb(96, 165, 250)',
		saturation:    'rgb(99, 102, 241)',
		rockTemp:      'rgb(249, 115, 22)',
		sunshine:      'rgb(234, 179, 8)',
		wind:          'rgb(20, 184, 166)',
	};

	const TOGGLE_LABELS: Record<Toggle, string> = {
		temperature:   'Air Temp',
		humidity:      'Humidity',
		precipitation: 'Rain',
		saturation:    rockWetness,
		rockTemp:      'Rock Temp',
		dewpoint:      'Dew Point',
		sunshine:      'Sunshine',
		wind:          'Wind',
	};

	// Dataset indices — must match the datasets array order below
	const IDX = {
		temperature:   0,
		rockTempMin:   1,  // internal: bottom of rock temp band
		rockTempMax:   2,  // top of rock temp band, fill toward -1
		humidity:      3,
		satMin:        4,  // internal: bottom of saturation band
		satMax:        5,  // top of saturation band, fill toward -1
		satMean:       6,
		precipitation: 7,
		sunshine:      8,
		wind:          9,
		dewpoint:      10,
	};

	// ── Chart refs ────────────────────────────────────────────────────────────
	let canvas: HTMLCanvasElement;
	let yAxisCanvas: HTMLCanvasElement;
	let daylightCanvas: HTMLCanvasElement;
	let scrollContainer: HTMLDivElement;
	let chartInstance: any = null;
	// ── Toggle handler ────────────────────────────────────────────────────────
	function toggle(key: string) {
		active[key] = !active[key];
		active = active; // trigger Svelte reactivity for chip styling
		if (!chartInstance) return;

		const ds = chartInstance.data.datasets;
		switch (key) {
			case 'temperature':
				ds[IDX.temperature].hidden = !active.temperature;
				break;
			case 'dewpoint':
				ds[IDX.dewpoint].hidden = !active.dewpoint;
				break;
			case 'rockTemp':
				ds[IDX.rockTempMin].hidden = !active.rockTemp;
				ds[IDX.rockTempMax].hidden = !active.rockTemp;
				break;
			case 'humidity':
				ds[IDX.humidity].hidden = !active.humidity;
				break;
			case 'saturation':
				ds[IDX.satMin].hidden = !active.saturation;
				ds[IDX.satMax].hidden = !active.saturation;
				ds[IDX.satMean].hidden = !active.saturation;
				break;
			case 'precipitation':
				ds[IDX.precipitation].hidden = !active.precipitation;
				break;
			case 'sunshine':
				ds[IDX.sunshine].hidden = !active.sunshine;
				break;
			case 'wind':
				ds[IDX.wind].hidden = !active.wind;
				chartInstance.options.scales.yWind.display = active.wind;
				break;
		}
		chartInstance.update();
	}

	// ── Chart init ────────────────────────────────────────────────────────────
	onMount(async () => {
		if (!weather.length) return;

		const { Chart } = await import('chart.js/auto');

		// Conditions lookup by timestamp string
		const condMap = new Map(conditions.map(c => [c.timestamp, c]));

		// Data series
		const timestamps  = weather.map(w => w.timestamp);
		const temps       = weather.map(w => w.temperature_c);
		const dewpoints   = weather.map(w => w.dewpoint_c);
		const humidity    = weather.map(w => w.humidity_percent);
		const precip      = weather.map(w => w.precipitation_mm);
		// Sunshine: seconds per hour → % of full sun (3600s = 100%)
		const sunshine    = weather.map(w =>
			w.sunshine_duration_s != null ? (w.sunshine_duration_s / 3600) * 100 : null
		);
		const wind        = weather.map(w => w.wind_speed_kmh);
		const rockTempMin = weather.map(w => condMap.get(w.timestamp)?.rock_surface_temp_min_c ?? null);
		const rockTempMax = weather.map(w => condMap.get(w.timestamp)?.rock_surface_temp_max_c ?? null);
		const satMin      = weather.map(w => {
			const c = condMap.get(w.timestamp);
			return c != null ? c.min_saturation * 100 : null;
		});
		const satMax      = weather.map(w => {
			const c = condMap.get(w.timestamp);
			return c != null ? c.max_saturation * 100 : null;
		});
		const satMean     = weather.map(w => {
			const c = condMap.get(w.timestamp);
			return c?.mean_saturation != null ? c.mean_saturation * 100 : null;
		});
		const wetnessColors = weather.map(w => {
			const condition = condMap.get(w.timestamp);
			const localHour = new Date(w.timestamp).getHours();
			if (localHour >= 22 || localHour < 8) return '#9ca3af';
			if (!condition) return '#d1d5db';

			const min = Math.max(0, condition.min_saturation);
			const max = Math.max(0, condition.max_saturation);
			if (min > 0) return '#dc2626';
			if (max === 0) return '#43e447';
			const boundedMax = Math.min(1, max);
			const hue = boundedMax >= 0.75
				? 60 * (1 - boundedMax) / 0.25
				: 60 + 61 * Math.pow((0.75 - boundedMax) / 0.75, 0.95);
			return `hsl(${hue} 74% 58%)`;
		});

		// Tick positions at midnight (for day-separator lines) and noon (for labels)
		const midnightIndices = weather
			.map((w, i) => ({ i, h: new Date(w.timestamp).getHours() }))
			.filter(({ h }) => h === 0)
			.map(({ i }) => i);
		const noonIndices = weather
			.map((w, i) => ({ i, h: new Date(w.timestamp).getHours() }))
			.filter(({ h }) => h === 12)
			.map(({ i }) => i);

		// Index of data point closest to current time (for "now" line)
		const now = Date.now();
		let nowIndex = 0, minDiff = Infinity;
		weather.forEach((w, i) => {
			const diff = Math.abs(new Date(w.timestamp).getTime() - now);
			if (diff < minDiff) { minDiff = diff; nowIndex = i; }
		});

		// Precipitation axis: bars should only fill the bottom ~20% of chart
		const maxPrecip = Math.max(...precip, 0.5);
		const precipAxisMax = Math.max(maxPrecip * 5, 5);

		// ── Midnight vertical lines plugin ────────────────────────────────
		const midnightLinesPlugin = {
			id: 'midnightLines',
			afterDraw(chart: any) {
				const { ctx, chartArea: { top, bottom }, scales: { x } } = chart;
				if (!x) return;
				ctx.save();
				ctx.lineWidth = 2;
				ctx.strokeStyle = 'rgba(0, 0, 0, 0.2)';
				for (const idx of midnightIndices) {
					const xPos = x.getPixelForValue(idx);
					ctx.beginPath();
					ctx.moveTo(xPos, top);
					ctx.lineTo(xPos, bottom);
					ctx.stroke();
				}
				ctx.restore();
			}
		};

		// ── "Now" vertical dotted line plugin ─────────────────────────────
		const nowLinePlugin = {
			id: 'nowLine',
			afterDraw(chart: any) {
				const { ctx, chartArea: { top, bottom }, scales: { x } } = chart;
				if (!x) return;
				const xPos = x.getPixelForValue(nowIndex);
				ctx.save();
				ctx.beginPath();
				ctx.moveTo(xPos, top);
				ctx.lineTo(xPos, bottom);
				ctx.lineWidth = 2;
				ctx.strokeStyle = 'rgba(30, 30, 30, 0.65)';
				ctx.setLineDash([5, 4]);
				ctx.stroke();
				ctx.setLineDash([]);
				ctx.fillStyle = 'rgba(30, 30, 30, 0.75)';
				ctx.font = 'bold 11px system-ui, sans-serif';
				ctx.textAlign = 'center';
				ctx.fillText('now', xPos, top - 1);
				ctx.restore();
			}
		};

		const daylightWetnessPlugin = {
			id: 'daylightWetness',
			afterDraw(chart: any) {
				if (!daylightCanvas || wetnessColors.length === 0) return;
				const dpr = window.devicePixelRatio || 1;
				const width = chart.width;
				const height = 16;
				daylightCanvas.width = Math.ceil(width * dpr);
				daylightCanvas.height = Math.ceil(height * dpr);
				daylightCanvas.style.width = `${width}px`;
				daylightCanvas.style.height = `${height}px`;
				const ctx = daylightCanvas.getContext('2d');
				if (!ctx) return;
				ctx.scale(dpr, dpr);
				ctx.clearRect(0, 0, width, height);

				const { x } = chart.scales;
				if (!x) return;
				const left = chart.chartArea.left;
				const right = chart.chartArea.right;
				const gradient = ctx.createLinearGradient(left, 0, right, 0);
				for (let i = 0; i < wetnessColors.length; i++) {
					const position = x.getPixelForValue(i);
					const offset = right === left ? 0 : (position - left) / (right - left);
					gradient.addColorStop(Math.max(0, Math.min(1, offset)), wetnessColors[i]);
				}
				ctx.fillStyle = gradient;
				ctx.fillRect(left, 0, right - left, height);
			}
		};

		chartInstance = new Chart(canvas, {
			data: {
				// Numeric indices as x-values; dates rendered via tick callback
				labels: weather.map((_, i) => i),
				datasets: [
					// 0 ─ Air temperature
					{
						type: 'line',
						label: 'Air Temp (°C)',
						data: temps,
						borderColor: COLORS.temperature,
						backgroundColor: 'transparent',
						yAxisID: 'yTemp',
						tension: 0.3,
						pointRadius: 0,
						borderWidth: 2,
					},
					// 1 ─ Rock temp min — bottom of band (internal, no border/fill)
					{
						type: 'line',
						label: '_rockTempMin',
						data: rockTempMin,
						borderColor: 'transparent',
						backgroundColor: 'transparent',
						yAxisID: 'yTemp',
						tension: 0.3,
						pointRadius: 0,
						hidden: true,
						fill: false,
					},
					// 2 ─ Rock temp max — top of band, fills down to dataset -1
					{
						type: 'line',
						label: 'Rock Temp (°C)',
						data: rockTempMax,
						borderColor: COLORS.rockTemp,
						backgroundColor: 'rgba(249, 115, 22, 0.18)',
						yAxisID: 'yTemp',
						tension: 0.3,
						pointRadius: 0,
						hidden: true,
						fill: '-1',
					},
					// 3 ─ Humidity
					{
						type: 'line',
						label: 'Humidity (%)',
						data: humidity,
						borderColor: COLORS.humidity,
						backgroundColor: 'transparent',
						yAxisID: 'yPercent',
						tension: 0.3,
						pointRadius: 0,
						borderWidth: 2,
					},
					// 4 ─ Saturation min — bottom of band (internal)
					{
						type: 'line',
						label: '_satMin',
						data: satMin,
						borderColor: 'transparent',
						backgroundColor: 'transparent',
						yAxisID: 'yPercent',
						tension: 0.3,
						pointRadius: 0,
						fill: false,
					},
					// 5 ─ Saturation max — top of band, fills down to dataset -1
					{
						type: 'line',
						label: `${rockWetness} (%)`,
						data: satMax,
						borderColor: COLORS.saturation,
						backgroundColor: 'rgba(99, 102, 241, 0.22)',
						yAxisID: 'yPercent',
						tension: 0.3,
						pointRadius: 0,
						fill: '-1',
					},
					// 6 ─ Intermediate exposure saturation
					{
						type: 'line',
						label: 'Mean Rock Wetness',
						data: satMean,
						borderColor: 'rgb(190, 24, 93)',
						backgroundColor: 'transparent',
						yAxisID: 'yPercent',
						tension: 0.3,
						pointRadius: 0,
						borderWidth: 2,
						borderDash: [5, 3],
					},
					// 7 ─ Precipitation bars
					{
						type: 'bar',
						label: 'Rain (mm)',
						data: precip,
						backgroundColor: 'rgba(96, 165, 250, 0.55)',
						yAxisID: 'yPrecip',
						borderWidth: 0,
						barPercentage: 1.0,
						categoryPercentage: 1.0,
					},
					// 8 ─ Sunshine (normalised to 0–100%)
					{
						type: 'line',
						label: 'Sunshine (%)',
						data: sunshine,
						borderColor: COLORS.sunshine,
						backgroundColor: 'rgba(234, 179, 8, 0.12)',
						yAxisID: 'yPercent',
						tension: 0.3,
						pointRadius: 0,
						hidden: true,
						fill: 'origin',
					},
					// 9 ─ Wind speed
					{
						type: 'line',
						label: 'Wind (km/h)',
						data: wind,
						borderColor: COLORS.wind,
						backgroundColor: 'transparent',
						yAxisID: 'yWind',
						tension: 0.3,
						pointRadius: 0,
						hidden: true,
						borderDash: [4, 4],
					},
					// 10 ─ Dew point
					{
						type: 'line',
						label: 'Dew Point (°C)',
						data: dewpoints,
						borderColor: COLORS.dewpoint,
						backgroundColor: 'transparent',
						yAxisID: 'yTemp',
						tension: 0.3,
						pointRadius: 0,
						borderWidth: 2,
						hidden: true,
						borderDash: [2, 3],
					},
				],
			},
			options: {
				responsive: true,
				maintainAspectRatio: false,
				interaction: { mode: 'index', intersect: false },
				plugins: {
					legend: { display: false },
					tooltip: {
						filter: (item: any) => !item.dataset.label.startsWith('_'),
						callbacks: {
							title: (items: any[]) => {
								const i = items[0].dataIndex;
								const d = new Date(timestamps[i]);
								return d.toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric' })
									+ ' · ' + d.toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' });
							},
							label: (ctx: any) => {
								const v = ctx.parsed.y;
								if (v === null || v === undefined) return;
								const i = ctx.dataIndex;
								const ds = ctx.chart.data.datasets;
								if (ctx.dataset.label === `${rockWetness} (%)`) {
									const minV = ds[IDX.satMin].data[i];
									if (minV != null) return ` Rock wetness: ${(+minV).toFixed(0)}% – ${v.toFixed(0)}%`;
								}
								if (ctx.dataset.label === 'Mean Rock Wetness') {
									return ` Mean Rock Wetness: ${v.toFixed(0)}%`;
								}
								if (ctx.dataset.label === 'Rock Temp (°C)') {
									const minV = ds[IDX.rockTempMin].data[i];
									if (minV != null) return ` Rock Temp: ${(+minV).toFixed(1)}°C – ${v.toFixed(1)}°C`;
								}
								return ` ${ctx.dataset.label}: ${v.toFixed(1)}`;
							},
						},
					},
				},
				scales: {
					x: {
						type: 'linear',
						display: true,
						min: 0,
						max: weather.length - 1,
						offset: false,
						afterBuildTicks: (axis: any) => {
							axis.ticks = noonIndices.map((v: number) => ({ value: v }));
						},
						ticks: {
							maxRotation: 30,
							minRotation: 30,
							callback: (val: any) => {
								const i = Math.round(val);
								if (i < 0 || i >= weather.length) return '';
								const d = new Date(weather[i].timestamp);
								return d.toLocaleDateString(undefined, { weekday: 'short', day: 'numeric', month: 'short' });
							},
						},
						grid: { drawOnChartArea: false },
					},
					yTemp: {
						type: 'linear',
						position: 'left',
						title: { display: true, text: '°C', font: { size: 11 } },
						grid: { color: 'rgba(0, 0, 0, 0.06)' },
					},
					yPercent: {
						type: 'linear',
						position: 'right',
						min: 0,
						max: 100,
						title: { display: true, text: '%', font: { size: 11 } },
						grid: { drawOnChartArea: false },
					},
					// Precipitation uses a hidden axis; max is inflated so bars stay visually short
					yPrecip: {
						type: 'linear',
						position: 'right',
						display: false,
						min: 0,
						max: precipAxisMax,
						grid: { drawOnChartArea: false },
					},
					// Wind axis — only shown when wind toggle is active
					yWind: {
						type: 'linear',
						position: 'right',
						display: false,
						min: 0,
						title: { display: true, text: 'km/h', font: { size: 11 } },
						grid: { drawOnChartArea: false },
					},
				},
			},
			plugins: [midnightLinesPlugin, nowLinePlugin, daylightWetnessPlugin, {
			id: 'yAxisOverlay',
			afterDraw(chart: any) {
				if (!yAxisCanvas || compact) return;
				const dpr = window.devicePixelRatio || 1;
				const yW = Math.ceil(chart.chartArea.left);
				const h = chart.canvas.offsetHeight;
				yAxisCanvas.width = yW * dpr;
				yAxisCanvas.height = h * dpr;
				yAxisCanvas.style.width = yW + 'px';
				yAxisCanvas.style.height = h + 'px';
				const yCtx = yAxisCanvas.getContext('2d');
				if (!yCtx) return;
				yCtx.fillStyle = '#ffffff';
				yCtx.fillRect(0, 0, yW * dpr, h * dpr);
				yCtx.drawImage(chart.canvas, 0, 0, yW * dpr, h * dpr, 0, 0, yW * dpr, h * dpr);
			},
		}],
		});

	// Scroll the chart so "now" is visible near the left edge (only when content overflows)
	requestAnimationFrame(() => {
		if (!scrollContainer) return;
		const maxScroll = scrollContainer.scrollWidth - scrollContainer.clientWidth;
		if (maxScroll <= 0) return;
		const xPx = chartInstance?.scales?.x?.getPixelForValue(nowIndex);
		if (xPx != null) {
			scrollContainer.scrollLeft = Math.min(Math.max(0, xPx - scrollContainer.clientWidth * 0.4), maxScroll);
		}
	});
	});

	onDestroy(() => {
		chartInstance?.destroy();
	});

	// Min chart pixel width:
	// - compact: no min-width (fills container)
	// - mobile (<640px): fixed wide enough to scroll through all data
	// - desktop: no min-width (chart fills container, no scroll)
	let isMobile = false;
	onMount(() => { isMobile = window.innerWidth < 640; });
	$: minChartWidth = compact || !isMobile ? 0 : Math.max(weather.length * 5, 600);

	let showRockWetnessInfo = false;
</script>

<!-- Toggle chips -->
<div class="flex flex-wrap gap-2 mb-3">
	{#each Object.entries(TOGGLE_LABELS) as [key, label]}
		<button
			on:click={() => toggle(key)}
			class="px-3 py-1 rounded-full text-sm font-medium transition-all border cursor-pointer"
			style={active[key]
				? `background-color: ${COLORS[key]}22; border-color: ${COLORS[key]}; color: ${COLORS[key]};`
				: 'background-color: transparent; border-color: #d1d5db; color: #9ca3af;'}
		>
			{label}
		</button>
		{#if key === 'saturation'}
			<button
				on:click={() => showRockWetnessInfo = !showRockWetnessInfo}
				class="flex items-center justify-center w-7 h-7 rounded-full text-sm transition-colors cursor-pointer -ml-1"
				style={showRockWetnessInfo
					? `background-color: ${COLORS.saturation}22; color: ${COLORS.saturation};`
					: 'color: #9ca3af;'}
				title="What is Rock wetness?"
			>ⓘ</button>
		{/if}
	{/each}
</div>

{#if showRockWetnessInfo}
	<div class="mb-3 p-3 bg-indigo-50 border border-indigo-100 rounded-lg text-xs text-gray-600 space-y-1.5">
		<p><strong class="text-gray-800">Rock wetness</strong> estimates how wet the rock surface is likely to be, based on recent precipitation, humidity, wind, sunshine, and modelled rock surface temperature.</p>
		<p><strong class="text-gray-700">0%</strong> = likely dry &nbsp;·&nbsp; <strong class="text-gray-700">100%</strong> = fully saturated. The shaded band shows the range between a best-case (sun-exposed) and worst-case (shaded, north-facing) scenario; the dashed line is a separate estimate using the mean rock temperature and wind exposure.</p>
		<p class="text-gray-400">This is a model estimation — always assess conditions in person before climbing.</p>
	</div>
{/if}

<!-- Scrollable chart wrapper — relative wrapper lets the y-axis overlay sit outside the scroll area -->
<div class="relative">
	{#if !compact}
	<canvas
		bind:this={yAxisCanvas}
		width="0" height="0"
		style="position: absolute; top: 0; left: 0; pointer-events: none; z-index: 10;"
	></canvas>
	{/if}
	<div bind:this={scrollContainer} class="overflow-x-auto rounded">
		<div style="{minChartWidth ? `min-width: ${minChartWidth}px;` : ''}">
			<div style="height: {compact ? 220 : 320}px;">
				<canvas bind:this={canvas} style="width: 100%; height: 100%;"></canvas>
			</div>
			<div
				role="img"
				aria-label="Rock wetness outlook. Red indicates wet even in the sunny scenario; green indicates dry in both scenarios. 22:00 to 08:00 is shaded gray."
			>
				<canvas bind:this={daylightCanvas} class="block" aria-hidden="true"></canvas>
			</div>
			<div class="flex items-center justify-between gap-3 pt-1 text-[10px] text-gray-500">
				<span>Rock wetness outlook</span>
				<span class="flex items-center gap-1.5">
					<span>Wetter</span>
					<span class="h-2 w-20 rounded-sm" style="background: linear-gradient(to right, #dc2626 0%, #facc15 25%, hsl(83 74% 58%) 50%, hsl(102 74% 58%) 75%, #43e447 100%);"></span>
					<span>Drier</span>
					<span class="ml-2 h-2 w-3 rounded-sm bg-gray-400"></span>
					<span>22:00–08:00</span>
				</span>
			</div>
		</div>
	</div>
</div>
