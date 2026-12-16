<script lang="ts">
	import { onMount } from 'svelte';
	import { api } from '$lib/api/client';
	import type { AdminHealth, ComponentHealth, HealthRun } from '$lib/api/client';

	export let token: string;

	let health: AdminHealth | null = null;
	let loading = true;
	let error = '';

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

		<div class="overflow-x-auto rounded-lg border border-gray-200 bg-white">
			<table class="w-full text-sm text-left">
				<thead class="bg-gray-50 text-xs text-gray-500">
					<tr>
						<th class="px-4 py-3 font-medium">Crag</th>
						<th class="px-4 py-3 font-medium">Weather fetch</th>
						<th class="px-4 py-3 font-medium">Wetness calculation</th>
					</tr>
				</thead>
				<tbody>
					{#each health.crags as crag (crag.spot_id)}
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
								</td>
							{/each}
						</tr>
					{/each}
				</tbody>
			</table>
		</div>
	{/if}
</section>
