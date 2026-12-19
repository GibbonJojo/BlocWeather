<script lang="ts">
	import { onMount } from 'svelte';
	import { api } from '$lib/api/client';
	import type { AdminReport } from '$lib/api/client';

	type Tab = 'reports' | 'climbcompare';
	type ClimbCompareView = 'latest' | 'history';

	let token = '';
	let username = '';
	let adminSession = false;
	let loginUser = '';
	let loginPass = '';
	let loginError = '';
	let loggingIn = false;
	let activeTab: Tab = 'reports';
	let reports: AdminReport[] = [];
	let reportsLoading = false;
	let reportsError = '';
	let climbCompareView: ClimbCompareView = 'latest';
	let climbCompareHtml: Record<ClimbCompareView, string> = { latest: '', history: '' };
	let climbCompareLoading: Record<ClimbCompareView, boolean> = { latest: false, history: false };
	let climbCompareError: Record<ClimbCompareView, string> = { latest: '', history: '' };

	onMount(() => {
		const adminToken = localStorage.getItem('admin_token');
		if (adminToken) {
			token = adminToken;
			username = localStorage.getItem('admin_username') ?? 'Admin';
			adminSession = true;
		} else {
			token = localStorage.getItem('report_viewer_token') ?? '';
			username = localStorage.getItem('report_viewer_username') ?? '';
		}
		if (token) void loadReports();
	});

	async function login() {
		if (!loginUser || !loginPass) {
			loginError = 'Enter username and password.';
			return;
		}
		loggingIn = true;
		loginError = '';
		try {
			const result = await api.insightsLogin(loginUser, loginPass);
			token = result.token;
			username = result.username;
			adminSession = false;
			localStorage.setItem('report_viewer_token', token);
			localStorage.setItem('report_viewer_username', username);
			loginPass = '';
			await loadReports();
		} catch (e) {
			loginError = e instanceof Error && e.message.includes('401')
				? 'Invalid credentials.'
				: 'Could not sign in. Please try again.';
		} finally {
			loggingIn = false;
		}
	}

	function logout() {
		token = '';
		username = '';
		adminSession = false;
		reports = [];
		climbCompareHtml = { latest: '', history: '' };
		climbCompareLoading = { latest: false, history: false };
		climbCompareError = { latest: '', history: '' };
		localStorage.removeItem('report_viewer_token');
		localStorage.removeItem('report_viewer_username');
	}

	async function loadReports() {
		reportsLoading = true;
		reportsError = '';
		try {
			reports = await api.insightsListReports(token);
		} catch {
			reportsError = 'Could not load user reports. Your access may have been revoked; log in again.';
		} finally {
			reportsLoading = false;
		}
	}

	async function openClimbCompare(view: ClimbCompareView = 'latest') {
		activeTab = 'climbcompare';
		climbCompareView = view;
		if (climbCompareHtml[view] || climbCompareLoading[view]) return;
		climbCompareLoading[view] = true;
		climbCompareError[view] = '';
		try {
			climbCompareHtml[view] = view === 'latest'
				? await api.insightsClimbCompareReport(token)
				: await api.insightsClimbCompareHistoryReport(token);
		} catch (e) {
			const name = view === 'latest' ? 'ClimbCompare report' : 'ClimbCompare history report';
			climbCompareError[view] = e instanceof Error && e.message.includes('404')
				? `The ${name} has not been generated yet.`
				: `Could not load the ${name}.`;
		} finally {
			climbCompareLoading[view] = false;
		}
	}

	function csvCell(value: string | number | undefined | null): string {
		let text = value == null ? '' : String(value);
		if (/^[\u0000-\u0020]*[=+\-@]/.test(text)) text = `'${text}`;
		return `"${text.replace(/"/g, '""')}"`;
	}

	function exportCsv() {
		const columns: Array<[string, (report: AdminReport) => string | number | undefined | null]> = [
			['report_id', (r) => r.id],
			['spot_id', (r) => r.spot_id],
			['spot_name', (r) => r.spot_name],
			['observed_at', (r) => r.observed_at],
			['status', (r) => r.status],
			['comment', (r) => r.comment],
			['reported_at', (r) => r.reported_at],
			['calc_min_saturation', (r) => r.calc_min_saturation],
			['calc_mean_saturation', (r) => r.calc_mean_saturation],
			['calc_max_saturation', (r) => r.calc_max_saturation]
		];
		const rows = [
			columns.map(([label]) => csvCell(label)).join(','),
			...reports.map((report) => columns.map(([, value]) => csvCell(value(report))).join(','))
		];
		const blob = new Blob([`\uFEFF${rows.join('\r\n')}`], { type: 'text/csv;charset=utf-8' });
		const url = URL.createObjectURL(blob);
		const link = document.createElement('a');
		link.href = url;
		link.download = `blocweather-reports-${new Date().toISOString().slice(0, 10)}.csv`;
		link.click();
		setTimeout(() => URL.revokeObjectURL(url), 0);
	}

	function formatDate(value: string): string {
		return new Date(value).toLocaleString();
	}
</script>

<svelte:head>
	<title>Insights — BlocWeather</title>
</svelte:head>

{#if !token}
	<div class="max-w-sm mx-auto mt-16 space-y-6">
		<div>
			<h1 class="text-2xl font-bold text-gray-900">BlocWeather insights</h1>
			<p class="mt-2 text-sm text-gray-500">Sign in with your read-only report credentials.</p>
		</div>
		<form class="space-y-3" on:submit|preventDefault={login}>
			<input
				bind:value={loginUser}
				type="text"
				placeholder="Username"
				autocomplete="username"
				required
				class="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm"
			/>
			<input
				bind:value={loginPass}
				type="password"
				placeholder="Password"
				autocomplete="current-password"
				required
				class="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm"
			/>
			{#if loginError}<p class="text-red-600 text-sm">{loginError}</p>{/if}
			<button
				type="submit"
				disabled={loggingIn}
				class="w-full py-2 bg-gray-900 text-white text-sm font-medium rounded-lg hover:bg-gray-700 disabled:opacity-40"
			>
				{loggingIn ? 'Signing in…' : 'Sign in'}
			</button>
		</form>
	</div>
{:else}
	<div class="space-y-6">
		<div class="flex items-center justify-between gap-4">
			<div>
				<h1 class="text-2xl font-bold text-gray-900">Insights</h1>
				<p class="text-sm text-gray-500">
					Signed in as {username} · {adminSession ? 'admin access' : 'read-only access'}
				</p>
			</div>
			{#if adminSession}
				<a href="/admin" class="text-sm text-blue-600 hover:underline">Admin panel</a>
			{:else}
				<button on:click={logout} class="text-sm text-red-600 hover:underline">Log out</button>
			{/if}
		</div>

		<nav class="flex gap-2 border-b border-gray-200">
			<button
				on:click={() => activeTab = 'reports'}
				class="px-4 py-2 text-sm font-medium {activeTab === 'reports' ? 'border-b-2 border-gray-900 text-gray-900' : 'text-gray-500'}"
			>
				User reports
			</button>
			<button
				on:click={() => openClimbCompare('latest')}
				class="px-4 py-2 text-sm font-medium {activeTab === 'climbcompare' ? 'border-b-2 border-gray-900 text-gray-900' : 'text-gray-500'}"
			>
				ClimbCompare analysis
			</button>
		</nav>

		{#if activeTab === 'reports'}
			<section class="space-y-4">
				<div class="flex items-center justify-between">
					<p class="text-sm text-gray-500">{reports.length} reports</p>
					<button
						on:click={exportCsv}
						disabled={reportsLoading || reports.length === 0}
						class="px-3 py-2 border border-gray-300 rounded-lg text-sm hover:bg-gray-100 disabled:opacity-40"
					>
						Export CSV
					</button>
				</div>
				{#if reportsError}
					<p class="text-sm text-red-600">{reportsError}</p>
				{:else if reportsLoading}
					<p class="text-sm text-gray-400">Loading reports…</p>
				{:else if reports.length === 0}
					<p class="text-sm text-gray-400">No user reports yet.</p>
				{:else}
					<div class="overflow-x-auto rounded-lg border border-gray-200 bg-white">
						<table class="w-full text-sm text-left">
							<thead class="bg-gray-50 text-xs text-gray-500">
								<tr>
									<th class="px-3 py-2 font-medium">Spot</th>
									<th class="px-3 py-2 font-medium">Observed</th>
									<th class="px-3 py-2 font-medium">Condition</th>
									<th class="px-3 py-2 font-medium">Comment</th>
									<th class="px-3 py-2 font-medium">Model min–mean–max saturation</th>
									<th class="px-3 py-2 font-medium">Submitted</th>
								</tr>
							</thead>
							<tbody>
								{#each reports as report (report.id)}
									<tr class="border-t border-gray-100 align-top">
										<td class="px-3 py-2 font-medium text-gray-900">{report.spot_name}</td>
										<td class="px-3 py-2 text-gray-600">{formatDate(report.observed_at)}</td>
										<td class="px-3 py-2 text-gray-700">{report.status.replace('_', ' ')}</td>
										<td class="px-3 py-2 text-gray-600 whitespace-pre-wrap max-w-sm">{report.comment ?? ''}</td>
										<td class="px-3 py-2 text-gray-600">
											{report.calc_min_saturation == null || report.calc_max_saturation == null
												? '—'
												: `${(report.calc_min_saturation * 100).toFixed(0)}–${report.calc_mean_saturation == null ? '—' : (report.calc_mean_saturation * 100).toFixed(0)}–${(report.calc_max_saturation * 100).toFixed(0)}%`}
										</td>
										<td class="px-3 py-2 text-gray-500">{formatDate(report.reported_at)}</td>
									</tr>
								{/each}
							</tbody>
						</table>
					</div>
				{/if}
			</section>
		{:else}
			<section class="space-y-3">
				<p class="text-sm text-gray-500">
					Interactive analysis from ClimbCompare forecast snapshots.
				</p>
				<div class="flex gap-2">
					<button
						on:click={() => openClimbCompare('latest')}
						class="px-3 py-2 text-sm rounded-lg {climbCompareView === 'latest' ? 'bg-gray-900 text-white' : 'border border-gray-300 hover:bg-gray-100'}"
					>
						Latest snapshot
					</button>
					<button
						on:click={() => openClimbCompare('history')}
						class="px-3 py-2 text-sm rounded-lg {climbCompareView === 'history' ? 'bg-gray-900 text-white' : 'border border-gray-300 hover:bg-gray-100'}"
					>
						Full history
					</button>
				</div>
				{#if climbCompareLoading[climbCompareView]}
					<p class="text-sm text-gray-400">Loading analysis…</p>
				{:else if climbCompareError[climbCompareView]}
					<p class="text-sm text-amber-700">{climbCompareError[climbCompareView]}</p>
				{:else if climbCompareHtml[climbCompareView]}
					<iframe
						title={climbCompareView === 'latest' ? 'Latest ClimbCompare analysis' : 'ClimbCompare history analysis'}
						srcdoc={climbCompareHtml[climbCompareView]}
						sandbox="allow-scripts"
						class="w-full min-h-[80vh] border border-gray-200 rounded-lg bg-white"
					/>
				{/if}
			</section>
		{/if}
	</div>
{/if}
