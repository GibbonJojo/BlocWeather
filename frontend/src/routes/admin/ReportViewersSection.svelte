<script lang="ts">
	import { onMount } from 'svelte';
	import { api } from '$lib/api/client';
	import type { ReportViewer } from '$lib/api/client';

	export let token: string;

	let viewers: ReportViewer[] = [];
	let username = '';
	let password = '';
	let loading = true;
	let saving = false;
	let error = '';
	let success = '';

	onMount(loadViewers);

	async function loadViewers() {
		try {
			viewers = await api.adminListReportViewers(token);
		} catch {
			error = 'Could not load report-viewer accounts.';
		} finally {
			loading = false;
		}
	}

	async function createViewer() {
		error = '';
		success = '';
		if (username.trim().length < 3 || password.length < 12) {
			error = 'Use a username of at least 3 characters and a password of at least 12 characters.';
			return;
		}
		saving = true;
		try {
			const viewer = await api.adminCreateReportViewer(token, username.trim(), password);
			viewers = [viewer, ...viewers];
			username = '';
			password = '';
			success = `Created ${viewer.username}. Share the credentials securely; this account can only access Insights.`;
		} catch (e) {
			error = e instanceof Error && e.message.includes('409')
				? 'That username is already in use.'
				: 'Could not create the account.';
		} finally {
			saving = false;
		}
	}

	async function revoke(viewer: ReportViewer) {
		if (!confirm(`Revoke report access for ${viewer.username}?`)) return;
		error = '';
		success = '';
		try {
			await api.adminDeleteReportViewer(token, viewer.id);
			viewers = viewers.filter((item) => item.id !== viewer.id);
		} catch {
			error = 'Could not revoke access.';
		}
	}
</script>

<section class="space-y-6">
	<div>
		<h2 class="text-lg font-semibold text-gray-900">Read-only report access</h2>
		<p class="mt-1 text-sm text-gray-500">
			Create separate credentials for people who may view user reports and ClimbCompare, but not the admin area.
		</p>
	</div>

	<form class="grid gap-3 sm:grid-cols-[1fr_1fr_auto] items-end" on:submit|preventDefault={createViewer}>
		<label class="block text-sm text-gray-700">
			Username
			<input
				bind:value={username}
				required
				minlength="3"
				maxlength="100"
				autocomplete="off"
				class="mt-1 w-full border border-gray-300 rounded-lg px-3 py-2"
			/>
		</label>
		<label class="block text-sm text-gray-700">
			Password (at least 12 characters)
			<input
				bind:value={password}
				required
				minlength="12"
				maxlength="128"
				type="password"
				autocomplete="new-password"
				class="mt-1 w-full border border-gray-300 rounded-lg px-3 py-2"
			/>
		</label>
		<button
			type="submit"
			disabled={saving}
			class="px-4 py-2 bg-gray-900 text-white rounded-lg hover:bg-gray-700 disabled:opacity-50"
		>
			{saving ? 'Creating…' : 'Create account'}
		</button>
	</form>

	{#if error}<p class="text-sm text-red-600">{error}</p>{/if}
	{#if success}<p class="text-sm text-green-700">{success}</p>{/if}

	{#if loading}
		<p class="text-sm text-gray-400">Loading accounts…</p>
	{:else if viewers.length === 0}
		<p class="text-sm text-gray-400">No report-viewer accounts yet.</p>
	{:else}
		<div class="overflow-x-auto">
			<table class="w-full text-sm text-left">
				<thead>
					<tr class="border-b border-gray-200 text-gray-500 text-xs">
						<th class="py-2 pr-4 font-medium">Username</th>
						<th class="py-2 pr-4 font-medium">Created</th>
						<th class="py-2 pr-4 font-medium">Last login</th>
						<th class="py-2"></th>
					</tr>
				</thead>
				<tbody>
					{#each viewers as viewer (viewer.id)}
						<tr class="border-b border-gray-100">
							<td class="py-2 pr-4 font-medium">{viewer.username}</td>
							<td class="py-2 pr-4 text-gray-500">{new Date(viewer.created_at).toLocaleString()}</td>
							<td class="py-2 pr-4 text-gray-500">
								{viewer.last_login_at ? new Date(viewer.last_login_at).toLocaleString() : 'Never'}
							</td>
							<td class="py-2 text-right">
								<button on:click={() => revoke(viewer)} class="text-red-600 hover:underline">Revoke</button>
							</td>
						</tr>
					{/each}
				</tbody>
			</table>
		</div>
	{/if}
</section>
