<script lang="ts">
	import { onMount, onDestroy, afterUpdate } from 'svelte';
	import { api } from '$lib/api/client';
	import type { MapSpot, WetnessClass } from '$lib/api/client';
	import 'leaflet/dist/leaflet.css';

	/** ISO timestamp string; undefined = now */
	export let timestamp: string | undefined = undefined;

	const CLASS_COLOR: Record<WetnessClass | 'unknown', string> = {
		dry:        '#16a34a',
		mostly_dry: '#65a30d',
		some_wet:   '#7dd3fc',
		mostly_wet: '#2563eb',
		wet:        '#1e3a8a',
		unknown:    '#9ca3af',
	};

	const CLASS_LABEL: Record<WetnessClass | 'unknown', string> = {
		dry:        'Dry',
		mostly_dry: 'Mostly dry',
		some_wet:   'Some wet',
		mostly_wet: 'Mostly wet',
		wet:        'Wet',
		unknown:    'No data',
	};

	const WETNESS_RANK: Record<WetnessClass, number> = {
		dry: 0,
		mostly_dry: 1,
		some_wet: 2,
		mostly_wet: 3,
		wet: 4,
	};

	let container: HTMLDivElement;
	let map: import('leaflet').Map | null = null;
	let layerGroup: import('leaflet').LayerGroup | null = null;
	let L: typeof import('leaflet') | null = null;
	let allSpots: MapSpot[] = [];
	let selectedWetness: 'all' | Exclude<WetnessClass, 'wet'> = 'all';
	let selectedCountry = 'all';
	let selectedRegion = 'all';
	let selectedStyle = 'all';
	let searchTerm = '';
	let loadError = '';
	let visibleSpotCount = 0;

	async function loadSpots(swLat: number, swLon: number, neLat: number, neLon: number) {
		if (!L || !layerGroup) return;
		const requestTimestamp = timestamp;
		try {
			const spots = await api.getMapSpots({ swLat, swLon, neLat, neLon }, requestTimestamp);
			if (requestTimestamp !== timestamp) return;
			const byId = new Map(allSpots.map(spot => [spot.id, spot]));
			for (const spot of spots) byId.set(spot.id, spot);
			allSpots = [...byId.values()];
			loadError = '';
		} catch (error) {
			console.error('Failed to load map spots', error);
			loadError = 'Could not load map data. Please try again.';
		}
	}

	$: filteredSpots = allSpots.filter(spot => {
		const regionKey = `${spot.country_slug}/${spot.region_slug}`;
		const wetness = spot.classification;
		const wetnessMatches = selectedWetness === 'all'
			|| (wetness != null && WETNESS_RANK[wetness] <= WETNESS_RANK[selectedWetness]);
		return wetnessMatches
			&& (selectedCountry === 'all' || spot.country_slug === selectedCountry)
			&& (selectedRegion === 'all' || regionKey === selectedRegion)
			&& (selectedStyle === 'all' || spot.climbing_types.includes(selectedStyle))
			&& spot.name.toLowerCase().includes(searchTerm.trim().toLowerCase());
	});

	$: countryOptions = Array.from(
		new Map(allSpots.map(spot => [spot.country_slug, spot.country_name])).entries()
	).map(([slug, name]) => ({ slug, name })).sort((a, b) => a.name.localeCompare(b.name));

	$: regionOptions = Array.from(new Map(
		allSpots
			.filter(spot => selectedCountry === 'all' || spot.country_slug === selectedCountry)
			.map(spot => [`${spot.country_slug}/${spot.region_slug}`, {
				key: `${spot.country_slug}/${spot.region_slug}`,
				name: spot.region_name,
				countryName: spot.country_name,
			}])
	).values()).sort((a, b) => a.name.localeCompare(b.name));

	$: styleOptions = [...new Set(allSpots.flatMap(spot => spot.climbing_types))].sort();

	function renderSpots() {
		if (!L || !layerGroup || !map) return;
		const bounds = map.getBounds();
		layerGroup.clearLayers();
		const visibleSpots = filteredSpots.filter(spot => bounds.contains([spot.latitude, spot.longitude]));
		visibleSpotCount = visibleSpots.length;
		for (const spot of visibleSpots) {
				const cls = (spot.classification ?? 'unknown') as WetnessClass | 'unknown';
				const color = CLASS_COLOR[cls] ?? CLASS_COLOR.unknown;
				const label = CLASS_LABEL[cls] ?? CLASS_LABEL.unknown;
				L.circleMarker([spot.latitude, spot.longitude], {
					radius: 7,
					fillColor: color,
					color: '#ffffff',
					weight: 1.5,
					opacity: 1,
					fillOpacity: 0.9,
				})
					.bindPopup(
						`<div style="text-align:center;min-width:120px">
							<strong>${spot.name}</strong><br>
							<span style="display:inline-block;margin:4px 0;padding:2px 8px;border-radius:9999px;background:${color};color:#fff;font-size:11px;font-weight:600">${label}</span><br>
							<a href="/${spot.country_slug}/${spot.region_slug}/${spot.spot_slug}" style="color:#2563eb;font-size:12px">View details →</a>
						</div>`
					)
					.addTo(layerGroup);
		}
	}

	$: if (map && layerGroup) {
		filteredSpots;
		renderSpots();
	}

	onMount(async () => {
		L = (await import('leaflet')).default;

		map = L.map(container).setView([47, 10], 4);

		L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
			attribution: '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
			maxZoom: 18,
		}).addTo(map);

		layerGroup = L.layerGroup().addTo(map);

		await loadSpots(-90, -180, 90, 180);

		map.on('moveend', () => {
			const b = map!.getBounds();
			loadSpots(b.getSouth(), b.getWest(), b.getNorth(), b.getEast());
			renderSpots();
		});
	});

	// Reload when timestamp prop changes
	let prevTimestamp = timestamp;
	afterUpdate(() => {
		if (timestamp !== prevTimestamp) {
			prevTimestamp = timestamp;
			if (map) {
				allSpots = allSpots.map(spot => ({ ...spot, saturation: undefined, classification: undefined }));
				const b = map.getBounds();
				loadSpots(b.getSouth(), b.getWest(), b.getNorth(), b.getEast());
			}
		}
	});

	onDestroy(() => {
		map?.remove();
	});
</script>

<div class="space-y-3">
	<div class="grid grid-cols-2 md:grid-cols-5 gap-2">
		<label class="text-xs text-gray-500">
			Crag name
			<input bind:value={searchTerm} type="search" placeholder="Search crags" class="mt-1 w-full rounded border border-gray-300 px-2 py-1.5 text-sm text-gray-900" />
		</label>
		<label class="text-xs text-gray-500">
			Maximum wetness
			<select bind:value={selectedWetness} class="mt-1 w-full rounded border border-gray-300 bg-white px-2 py-1.5 text-sm text-gray-900">
				<option value="all">Any</option>
				<option value="dry">Dry</option>
				<option value="mostly_dry">Mostly dry</option>
				<option value="some_wet">Some wet</option>
				<option value="mostly_wet">Mostly wet</option>
			</select>
		</label>
		<label class="text-xs text-gray-500">
			Country
			<select bind:value={selectedCountry} on:change={() => selectedRegion = 'all'} class="mt-1 w-full rounded border border-gray-300 bg-white px-2 py-1.5 text-sm text-gray-900">
				<option value="all">All countries</option>
				{#each countryOptions as country (country.slug)}
					<option value={country.slug}>{country.name}</option>
				{/each}
			</select>
		</label>
		<label class="text-xs text-gray-500">
			Region
			<select bind:value={selectedRegion} class="mt-1 w-full rounded border border-gray-300 bg-white px-2 py-1.5 text-sm text-gray-900">
				<option value="all">All regions</option>
				{#each regionOptions as region (region.key)}
					<option value={region.key}>{region.name} — {region.countryName}</option>
				{/each}
			</select>
		</label>
		<label class="text-xs text-gray-500">
			Climbing style
			<select bind:value={selectedStyle} class="mt-1 w-full rounded border border-gray-300 bg-white px-2 py-1.5 text-sm text-gray-900">
				<option value="all">Any style</option>
				{#each styleOptions as style (style)}
					<option value={style}>{style}</option>
				{/each}
			</select>
		</label>
	</div>
	{#if loadError}<p class="text-sm text-red-600" role="alert">{loadError}</p>{/if}
	<div class="text-xs text-gray-500">{visibleSpotCount} crags shown in this map view</div>
	<div bind:this={container} style="height: 460px; width: 100%;"></div>
</div>
