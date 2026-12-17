<script lang="ts">
	import { onMount } from 'svelte';
	import { api } from '$lib/api/client';
	import type { AdminHealth, ComponentHealth, HealthRun } from '$lib/api/client';

	export let token: string;

	let health: AdminHealth | null = null;
	let loading = true;
	let error = '';
	let searchTerm = '';
	let showUnhealthyOnly = false;

	$: healthComponents = health
		? [
			health.climbcompare_fetch,
			...health.crags.flatMap(crag => [crag.weather_fetch, crag.wetness_calculation])
		]
		: [];
	$: summary = healthComponents.reduce(
		(counts, component) => {
			counts[component.status] += 1;
			return counts;
		},
		{ green: 0, yellow: 0, red: 0, unknown: 0 }
	);
	$: filteredCrags = (health?.crags ?? []).filter(crag => {
		const hasUnhealthyRuns = [crag.weather_fetch, crag.wetness_calculation]
			.some(component => component.status === 'yellow' || component.status === 'red');
		return (!showUnhealthyOnly || hasUnhealthyRuns)
			&& crag.spot_name.toLowerCase().includes(searchTerm.trim().toLowerCase());
	});

	const SUMMARY_CARDS: Array<{ status: ComponentHealth['status']; label: string }> = [
		{ status: 'green', label: 'Healthy' },
		{ status: 'yellow', label: 'Warnings' },
		{ status: 'red', label: 'Failing' },
		{ status: 'unknown', label: 'No history' },
	];

	onMount(loadHealth);

	async function loadHealth() {
		loading = true;
		error = '';
		try {
			health = await api.adminGetHealth(token);
		} catch {
			error = 'Could not load health history. Make sure the latest database migrations are applied.';
		} finally {
			loading = false;
		}
	}

	function statusLabel(status: ComponentHealth['status']): string {
		return {
			green: 'Healthy',
			yellow: 'Warning',
			red: 'Failing',
			unknown: 'No history'
		}[status];
	}

	function statusClass(status: ComponentHealth['status']): string {
		return {
			green: 'bg-green-100 text-green-800',
			yellow: 'bg-yellow-100 text-yellow-800',
			red: 'bg-red-100 text-red-800',
			unknown: 'bg-gray-100 text-gray-600'
		}[status];
	}

	function runClass(run: HealthRun): string {
		return run.succeeded ? 'bg-green-500' : 'bg-red-500';
	}

	function failedRuns(component: ComponentHealth): HealthRun[] {
		return component.runs.filter(run => !run.succeeded);
	}

	function formatDate(timestamp: string): string {
		return new Date(timestamp).toLocaleString();
	}

	function lastRun(component: ComponentHealth): string {
		return component.runs[0] ? formatDate(component.runs[0].recorded_at) : 'No runs recorded';
	}
</script>

<section class="space-y-6">
	<div class="flex flex-wrap items-end justify-between gap-3">
		<div>
			<h2 class="text-lg font-semibold text-gray-900">Data pipeline health</h2>
			<p class="text-sm text-gray-500">Latest five runs. Yellow means a failure in the last five; red means the last three failed.</p>
		</div>
		<button
			on:click={loadHealth}
			disabled={loading}
			class="px-3 py-1.5 border border-gray-300 rounded-lg text-sm hover:bg-gray-50 disabled:opacity-50"
		>
			Refresh
		</button>
	</div>

	{#if error}
		<p class="text-sm text-red-600">{error}</p>
	{:else if loading}
		<p class="text-sm text-gray-400">Loading health history…</p>
	{:else if health}
		<div class="grid grid-cols-2 gap-3 md:grid-cols-4" aria-label="Pipeline health summary">
			{#each SUMMARY_CARDS as card}
				<article class="rounded-lg border border-gray-200 bg-white p-4">
					<p class="text-sm text-gray-500">{card.label}</p>
					<p class="mt-1 text-2xl font-semibold text-gray-900">{summary[card.status]}</p>
					<p class="text-xs text-gray-400">pipeline components</p>
				</article>
			{/each}
		</div>

		<article class="rounded-lg border border-gray-200 bg-white p-4">
			<div class="flex flex-wrap items-center justify-between gap-2">
				<div>
					<h3 class="font-medium text-gray-900">ClimbCompare fetch</h3>
					<p class="mt-1 text-xs text-gray-500">Last run: {lastRun(health.climbcompare_fetch)}</p>
				</div>
				<span class="rounded-full px-2.5 py-1 text-xs font-medium {statusClass(health.climbcompare_fetch.status)}">
					{statusLabel(health.climbcompare_fetch.status)}
				</span>
			</div>
			<div class="mt-3 flex gap-1.5" aria-label="Recent ClimbCompare run history">
				{#each health.climbcompare_fetch.runs as run, index}
					<span
						class="h-2.5 w-8 rounded-full {runClass(run)}"
						title="{formatDate(run.recorded_at)} — {run.succeeded ? 'success' : run.error ?? 'failed'}"
					></span>
				{/each}
				{#if health.climbcompare_fetch.runs.length === 0}
					<span class="text-xs text-gray-400">No collection runs recorded yet</span>
				{/if}
			</div>
		</article>

		<section class="space-y-3">
			<div>
				<h3 class="font-medium text-gray-900">Latest results by ClimbCompare service</h3>
				<p class="text-xs text-gray-500">Saved, skipped, and errored items from each service's latest collection.</p>
			</div>
			{#if health.climbcompare_services.length === 0}
				<p class="rounded-lg border border-gray-200 bg-white p-4 text-sm text-gray-500">
					Per-service results will appear after the next ClimbCompare collection.
				</p>
			{:else}
				<div class="overflow-x-auto rounded-lg border border-gray-200 bg-white">
					<table class="w-full text-sm text-left">
						<thead class="bg-gray-50 text-xs text-gray-500">
							<tr>
								<th class="px-4 py-3 font-medium">Service</th>
								<th class="px-4 py-3 font-medium">Last run</th>
								<th class="px-4 py-3 font-medium">Saved</th>
								<th class="px-4 py-3 font-medium">Skipped</th>
								<th class="px-4 py-3 font-medium">Errors</th>
							</tr>
						</thead>
						<tbody>
							{#each health.climbcompare_services as result (result.service)}
								<tr class="border-t border-gray-100">
									<td class="px-4 py-3 font-medium text-gray-900">{result.service}</td>
									<td class="px-4 py-3 text-gray-500">{formatDate(result.recorded_at)}</td>
									<td class="px-4 py-3 text-gray-700">{result.saved}</td>
									<td class="px-4 py-3 text-gray-700">{result.skipped}</td>
									<td class="px-4 py-3 {result.errors > 0 ? 'font-medium text-red-600' : 'text-gray-700'}">
										{result.errors}
									</td>
								</tr>
							{/each}
						</tbody>
					</table>
				</div>
			{/if}
		</section>

		<div class="overflow-x-auto rounded-lg border border-gray-200 bg-white">
			<div class="flex flex-wrap items-center justify-between gap-3 border-b border-gray-100 p-3">
				<input
					bind:value={searchTerm}
					type="search"
					placeholder="Search crags"
					aria-label="Search crags"
					class="w-full max-w-xs rounded-lg border border-gray-300 px-3 py-1.5 text-sm"
				/>
				<label class="flex items-center gap-2 text-sm text-gray-600">
					<input bind:checked={showUnhealthyOnly} type="checkbox" class="rounded border-gray-300" />
					Only show crags with warnings or failures
				</label>
				<span class="text-xs text-gray-500">{filteredCrags.length} of {health.crags.length} crags</span>
			</div>
			<table class="w-full text-sm text-left">
				<thead class="bg-gray-50 text-xs text-gray-500">
					<tr>
						<th class="px-4 py-3 font-medium">Crag</th>
						<th class="px-4 py-3 font-medium">Weather fetch</th>
						<th class="px-4 py-3 font-medium">Wetness calculation</th>
					</tr>
				</thead>
				<tbody>
					{#each filteredCrags as crag (crag.spot_id)}
						<tr class="border-t border-gray-100 align-top">
							<td class="px-4 py-3 font-medium text-gray-900">{crag.spot_name}</td>
							{#each [crag.weather_fetch, crag.wetness_calculation] as component}
								<td class="px-4 py-3">
									<div class="flex flex-wrap items-center gap-2">
										<span class="rounded-full px-2 py-0.5 text-xs font-medium {statusClass(component.status)}">
											{statusLabel(component.status)}
										</span>
										<span class="text-xs text-gray-500">{lastRun(component)}</span>
									</div>
									<div class="mt-2 flex gap-1" aria-label="Recent run history">
										{#each component.runs as run}
											<span
												class="h-2 w-6 rounded-full {runClass(run)}"
												title="{formatDate(run.recorded_at)} — {run.succeeded ? 'success' : run.error ?? 'failed'}"
											></span>
										{/each}
										{#if component.runs.length === 0}
											<span class="text-xs text-gray-400">No history</span>
										{/if}
									</div>
									{#if failedRuns(component).length > 0}
										<details class="mt-2 text-xs" open>
											<summary class="cursor-pointer font-medium text-red-700">
												Diagnostics ({failedRuns(component).length} failed {failedRuns(component).length === 1 ? 'run' : 'runs'})
											</summary>
											<ul class="mt-1 space-y-2 pl-4 text-gray-700">
												{#each failedRuns(component) as run}
													<li class="list-disc">
														<p class="font-medium text-gray-500">{formatDate(run.recorded_at)}</p>
														<p class="whitespace-pre-wrap break-words">{run.error || 'No error message was recorded.'}</p>
													</li>
												{/each}
											</ul>
										</details>
									{/if}
								</td>
							{/each}
						</tr>
					{:else}
						<tr>
							<td colspan="3" class="px-4 py-6 text-center text-sm text-gray-500">
								No crags match these filters.
							</td>
						</tr>
					{/each}
				</tbody>
			</table>
		</div>
	{/if}
</section>
