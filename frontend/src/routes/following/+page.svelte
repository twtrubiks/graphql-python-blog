<script lang="ts">
	import { GetFollowingPostsStore, PostDeletedStore } from '$houdini';
	import { auth } from '$lib/stores/auth.svelte';
	import { notifications } from '$lib/stores/notifications.svelte';
	import { followedFeed } from '$lib/stores/followedFeed.svelte';
	import { useAuthGuard } from '$lib/utils/authGuard.svelte';
	import { onMount, untrack } from 'svelte';

	const postsStore = new GetFollowingPostsStore();
	// 追蹤的作者刪除文章的事件。訂閱文件裡的 @PostType_delete 會把文章從快取移除，
	// 這個頁面的清單（以及其他頁面的）自動少掉那一篇，這裡只負責顯示通知
	const postDeletedStore = new PostDeletedStore();

	const limit = 10;

	// 新文章訂閱由 +layout.svelte 統一建立（全站僅一條 FollowedUserPosted 訂閱）。
	// 訂閱文件裡的 ...Following_Posts_insert @prepend 會把新文章放到這個頁面清單的最上面，
	// 畫面立刻就有；這裡再向伺服器查一次，補上總數與頁數（不在第一頁時也把清單校正回來）
	let subscriptionStatus = $derived(followedFeed.status);
	const seenNewPostCount = followedFeed.newPostCount;
	$effect(() => {
		if (followedFeed.newPostCount !== seenNewPostCount) {
			untrack(() => loadPosts(currentPage, 'NetworkOnly'));
		}
	});

	useAuthGuard('請先登入才能查看追蹤動態');

	// 畫面直接讀 store；訂閱事件寫進快取後清單自動更新
	let postsData = $derived($postsStore.data?.followingPosts ?? null);
	let isLoading = $derived($postsStore.fetching && !postsData);
	let currentPage = $derived(postsData?.pageInfo.currentPage ?? 1);

	// 登入後載入文章（untrack：只在登入狀態改變時重跑，換頁由 handlePageChange 負責）
	$effect(() => {
		if (auth.isAuthenticated) {
			untrack(() => loadPosts(1));
		}
	});

	onMount(() => {
		if (!auth.isAuthenticated) return;

		let lastDeletedId: string | null = null;
		const unsubscribe = postDeletedStore.subscribe((value) => {
			const deletedId = value.data?.postDeleted;
			// store 在 fetching 等狀態改變時會重新送出同一筆資料，同一個 id 只通知一次
			if (deletedId && deletedId !== lastDeletedId) {
				lastDeletedId = deletedId;
				notifications.info('有一篇追蹤的文章已被作者刪除');
				// 文章已經從清單消失了；重新查詢補上總數，並把下一頁的文章遞補上來
				loadPosts(currentPage, 'NetworkOnly');
			}
			// Houdini subscription store 只有 errors 陣列（成功時也會帶空陣列），沒有 error 欄位
			if (value.errors?.length) {
				console.error('[PostDeleted] Error:', value.errors);
			}
		});
		// 訂閱者身分由後端從 WebSocket 認證資訊判定，不需要傳 userId
		postDeletedStore.listen().catch((error) => {
			console.error('[PostDeleted] Failed to connect:', error);
		});

		return () => {
			unsubscribe();
			postDeletedStore.unlisten();
		};
	});

	async function loadPosts(page: number = currentPage, policy?: 'NetworkOnly') {
		try {
			await postsStore.fetch({ variables: { page, limit }, policy });
		} catch (error) {
			console.error('Failed to load following posts:', error);
			notifications.error('載入追蹤動態失敗');
		}
	}

	function handlePageChange(newPage: number) {
		loadPosts(newPage);
	}

	function formatDate(dateString: Date | string) {
		const date = new Date(dateString);
		return new Intl.DateTimeFormat('zh-TW', {
			year: 'numeric',
			month: 'long',
			day: 'numeric'
		}).format(date);
	}
</script>

<svelte:head>
	<title>追蹤動態 - GraphQL Blog</title>
	<meta name="description" content="查看您追蹤用戶的最新文章" />
</svelte:head>

<div class="max-w-6xl mx-auto">
	<div class="mb-8 flex items-center justify-between">
		<div>
			<h1 class="text-4xl font-bold mb-2">追蹤動態</h1>
			<p class="text-gray-600">您追蹤用戶的最新文章</p>
		</div>

		<!-- Subscription 狀態指示器 -->
		<div class="flex items-center gap-2 text-sm">
			{#if subscriptionStatus === 'connecting'}
				<div class="flex items-center gap-2 text-gray-500">
					<div class="animate-spin w-4 h-4 border-2 border-gray-300 border-t-gray-600 rounded-full"></div>
					<span>即時更新連線中...</span>
				</div>
			{:else if subscriptionStatus === 'connected'}
				<div class="flex items-center gap-2 text-green-600">
					<div class="w-2 h-2 bg-green-600 rounded-full animate-pulse"></div>
					<span>即時更新已連線</span>
				</div>
			{:else if subscriptionStatus === 'error'}
				<div class="flex items-center gap-2 text-red-500">
					<svg class="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
						<path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M12 8v4m0 4h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z"></path>
					</svg>
					<span>即時更新暫時無法使用</span>
				</div>
			{/if}
		</div>
	</div>

	<!-- Posts Grid -->
	{#if isLoading}
		<div class="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
			{#each Array(6) as _}
				<div class="card animate-pulse">
					<div class="h-4 bg-gray-200 rounded w-3/4 mb-3"></div>
					<div class="h-3 bg-gray-200 rounded mb-2"></div>
					<div class="h-3 bg-gray-200 rounded w-5/6 mb-4"></div>
					<div class="flex gap-2">
						<div class="h-8 bg-gray-200 rounded-full w-8"></div>
						<div class="h-3 bg-gray-200 rounded w-24 self-center"></div>
					</div>
				</div>
			{/each}
		</div>
	{:else if postsData && postsData.edges.length > 0}
		<div class="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
			{#each postsData.edges as { node: post } (post.id)}
				<article class="card hover:shadow-lg transition-shadow">
					<!-- Post Title -->
					<h2 class="text-xl font-semibold mb-2">
						<a href="/posts/{post.slug || post.id}" class="hover:text-primary-600 transition-colors">
							{post.title}
						</a>
					</h2>

					<!-- Post Excerpt -->
					<p class="text-gray-600 mb-4 line-clamp-3">
						{post.excerpt || '暫無摘要'}
					</p>

					<!-- Post Tags -->
					{#if post.tags?.length > 0}
						<div class="flex flex-wrap gap-2 mb-4">
							{#each post.tags as tag}
								<a
									href="/posts?tags={tag.slug}"
									class="text-xs px-2 py-1 rounded-full bg-gray-100 text-gray-600 hover:bg-primary-100 hover:text-primary-600 transition-colors"
								>
									#{tag.name}
								</a>
							{/each}
						</div>
					{/if}

					<!-- Post Meta -->
					<div class="flex items-center justify-between text-sm text-gray-500">
						<div class="flex items-center gap-2">
							{#if post.author?.avatarUrl}
								<img src={post.author.avatarUrl} alt={post.author.username} class="w-6 h-6 rounded-full" />
							{:else}
								<div class="w-6 h-6 rounded-full bg-primary-100 flex items-center justify-center">
									<span class="text-xs font-medium text-primary-600">
										{post.author?.username?.charAt(0).toUpperCase() || 'U'}
									</span>
								</div>
							{/if}
							<span>{post.author.username}</span>
						</div>
						<time datetime={(post.publishedAt || post.createdAt).toISOString()}>
							{formatDate(post.publishedAt || post.createdAt)}
						</time>
					</div>

					<!-- Post Stats -->
					<div class="mt-4 pt-4 border-t flex items-center gap-4 text-sm text-gray-500">
						<span class="flex items-center gap-1">
							<span>💬</span>
							<span>{post.totalComments || 0}</span>
						</span>
						<span class="flex items-center gap-1">
							<span>{post.isLiked ? '❤️' : '🤍'}</span>
							<span>{post.likesCount || 0}</span>
						</span>
						<a href="/posts/{post.slug || post.id}" class="ml-auto link text-primary-600">
							閱讀更多 →
						</a>
					</div>
				</article>
			{/each}
		</div>

		<!-- Pagination -->
		{#if postsData?.pageInfo}
			<div class="mt-8 flex justify-center">
				<div class="flex items-center gap-2">
					<button
						onclick={() => handlePageChange(currentPage - 1)}
						disabled={!postsData.pageInfo.hasPreviousPage || isLoading}
						class="btn btn-secondary disabled:opacity-50 disabled:cursor-not-allowed"
					>
						上一頁
					</button>

					<div class="flex items-center gap-1">
						{#each Array(postsData.pageInfo.totalPages).keys() as pageNum}
							{#if pageNum + 1 === currentPage}
								<span class="px-3 py-1 bg-primary-600 text-white rounded">
									{pageNum + 1}
								</span>
							{:else if Math.abs(pageNum + 1 - currentPage) <= 2 || pageNum === 0 || pageNum === postsData.pageInfo.totalPages - 1}
								<button onclick={() => handlePageChange(pageNum + 1)} class="px-3 py-1 hover:bg-gray-100 rounded">
									{pageNum + 1}
								</button>
							{:else if Math.abs(pageNum + 1 - currentPage) === 3}
								<span class="px-2">...</span>
							{/if}
						{/each}
					</div>

					<button
						onclick={() => handlePageChange(currentPage + 1)}
						disabled={!postsData.pageInfo.hasNextPage || isLoading}
						class="btn btn-secondary disabled:opacity-50 disabled:cursor-not-allowed"
					>
						下一頁
					</button>
				</div>
			</div>

			<div class="mt-4 text-center text-sm text-gray-600">
				第 {postsData.pageInfo.currentPage} 頁，共 {postsData.pageInfo.totalPages} 頁
				（總計 {postsData.pageInfo.totalCount} 篇文章）
			</div>
		{/if}
	{:else}
		<div class="card text-center py-12">
			<div class="text-6xl mb-4">📭</div>
			<p class="text-gray-600 mb-4">目前沒有追蹤動態</p>
			<p class="text-sm text-gray-500 mb-6">開始追蹤一些用戶，這裡就會顯示他們的最新文章！</p>
			<a href="/search" class="btn btn-primary">
				搜尋用戶
			</a>
		</div>
	{/if}
</div>

<style>
	.line-clamp-3 {
		overflow: hidden;
		display: -webkit-box;
		-webkit-line-clamp: 3;
		-webkit-box-orient: vertical;
	}
</style>
