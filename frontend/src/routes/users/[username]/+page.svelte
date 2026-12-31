<script lang="ts">
	import { page } from '$app/state';
	import { GetUserProfileStore, GetUserPostsStore } from '$houdini';
	import { auth } from '$lib/stores/auth.svelte';
	import { notifications } from '$lib/stores/notifications.svelte';
	import { toggleFollow } from '$lib/utils/follow';
	import PostCard from '$lib/components/PostCard.svelte';

	const userProfileStore = new GetUserProfileStore();
	const userPostsStore = new GetUserPostsStore();

	const limit = 10;
	let isFollowing = $state(false);

	// 判斷是否為自己的頁面
	let isOwnProfile = $derived(
		auth.isAuthenticated &&
		auth.user?.username === page.params.username
	);

	// 用戶名稱改變（包含第一次進來）時載入個人資料與第一頁文章。
	// 這裡只負責「發出查詢」，畫面直接讀 store：
	// 追蹤／取消追蹤、按讚、刪除文章等結果寫進快取後，store 會自動帶出新的值
	$effect(() => {
		const username = page.params.username!;
		userProfileStore.fetch({ variables: { username } }).catch((error) => {
			console.error('Failed to load user profile:', error);
			notifications.error('載入用戶資料失敗');
		});
		loadUserPosts(1, username);
	});

	function loadUserPosts(pg: number, username: string = page.params.username!) {
		userPostsStore
			.fetch({ variables: { authorUsername: username, page: pg, limit } })
			.catch((error) => console.error('Failed to load user posts:', error));
	}

	// 換到另一位用戶後、新資料回來之前，store 裡還是上一位的資料，不要顯示
	let isCurrentProfile = $derived($userProfileStore.variables?.username === page.params.username);
	let userData = $derived(isCurrentProfile ? $userProfileStore.data?.user ?? null : null);
	let isLoading = $derived(!userData && (!isCurrentProfile || $userProfileStore.fetching));
	let notFound = $derived(isCurrentProfile && !$userProfileStore.fetching && !userData);

	let isCurrentPosts = $derived($userPostsStore.variables?.authorUsername === page.params.username);
	let postsData = $derived(isCurrentPosts ? $userPostsStore.data?.postsByAuthor ?? null : null);
	let isPostsLoading = $derived($userPostsStore.fetching && !postsData);
	let currentPage = $derived(postsData?.pageInfo.currentPage ?? 1);

	async function handleFollow() {
		if (!userData) return;
		isFollowing = true;
		try {
			await toggleFollow(userData);
		} finally {
			isFollowing = false;
		}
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
	<title>{userData?.username || '用戶'} - GraphQL Blog</title>
</svelte:head>

<div class="max-w-4xl mx-auto">
	{#if isLoading}
		<!-- Loading skeleton -->
		<div class="card animate-pulse mb-8">
			<div class="flex items-start gap-6">
				<div class="w-24 h-24 bg-gray-200 rounded-full"></div>
				<div class="flex-1">
					<div class="h-6 bg-gray-200 rounded w-1/3 mb-3"></div>
					<div class="h-4 bg-gray-200 rounded w-1/2 mb-4"></div>
					<div class="h-3 bg-gray-200 rounded w-2/3"></div>
				</div>
			</div>
		</div>
	{:else if notFound}
		<!-- User not found -->
		<div class="card text-center py-12">
			<div class="text-6xl mb-4">😕</div>
			<h1 class="text-2xl font-bold mb-2">找不到此用戶</h1>
			<p class="text-gray-600 mb-6">用戶 "{page.params.username}" 不存在</p>
			<a href="/" class="btn btn-primary">返回首頁</a>
		</div>
	{:else if userData}
		<!-- User Profile Header -->
		<div class="card mb-8">
			<div class="flex flex-col md:flex-row md:items-start gap-6">
				<!-- Avatar -->
				{#if userData.avatarUrl}
					<img
						src={userData.avatarUrl}
						alt={userData.username}
						class="w-24 h-24 rounded-full flex-shrink-0"
					/>
				{:else}
					<div class="w-24 h-24 rounded-full bg-primary-100 flex items-center justify-center flex-shrink-0">
						<span class="text-3xl font-bold text-primary-600">
							{userData.username.charAt(0).toUpperCase()}
						</span>
					</div>
				{/if}

				<div class="flex-1">
					<!-- Username & Full Name -->
					<div class="flex flex-col md:flex-row md:items-center md:justify-between gap-4 mb-4">
						<div>
							<h1 class="text-2xl font-bold">{userData.username}</h1>
							{#if userData.fullName}
								<p class="text-gray-600">{userData.fullName}</p>
							{/if}
						</div>

						<!-- Action Buttons -->
						<div class="flex items-center gap-3">
							{#if isOwnProfile}
								<a href="/settings" class="btn btn-secondary">
									編輯個人資料
								</a>
							{:else}
								<button
									onclick={handleFollow}
									disabled={isFollowing}
									class="px-6 py-2 font-medium rounded-full transition-colors {userData.isFollowedByMe
										? 'bg-gray-200 text-gray-700 hover:bg-gray-300'
										: 'bg-primary-600 text-white hover:bg-primary-700'}"
								>
									{#if isFollowing}
										<span class="inline-block w-4 h-4 border-2 border-current border-t-transparent rounded-full animate-spin"></span>
									{:else if userData.isFollowedByMe}
										追蹤中
									{:else}
										追蹤
									{/if}
								</button>
							{/if}
						</div>
					</div>

					<!-- Bio -->
					{#if userData.bio}
						<p class="text-gray-700 mb-4">{userData.bio}</p>
					{/if}

					<!-- Stats -->
					<div class="flex items-center gap-6 text-sm">
						<a href="/users/{userData.username}/followers" class="hover:text-primary-600 transition-colors">
							<strong class="text-gray-900">{userData.followersCount}</strong>
							<span class="text-gray-600">追蹤者</span>
						</a>
						<a href="/users/{userData.username}/following" class="hover:text-primary-600 transition-colors">
							<strong class="text-gray-900">{userData.followingCount}</strong>
							<span class="text-gray-600">追蹤中</span>
						</a>
						<span class="text-gray-500">
							加入於 {formatDate(userData.createdAt)}
						</span>
					</div>
				</div>
			</div>
		</div>

		<!-- User Posts Section -->
		<div class="mb-6">
			<h2 class="text-xl font-semibold mb-4">
				{isOwnProfile ? '我的文章' : `${userData.username} 的文章`}
			</h2>
		</div>

		{#if isPostsLoading}
			<div class="space-y-4">
				{#each Array(3) as _}
					<div class="card animate-pulse">
						<div class="h-5 bg-gray-200 rounded w-1/2 mb-3"></div>
						<div class="h-3 bg-gray-200 rounded w-3/4 mb-2"></div>
						<div class="h-3 bg-gray-200 rounded w-1/4"></div>
					</div>
				{/each}
			</div>
		{:else if postsData && postsData.edges.length > 0}
			<div class="space-y-6">
				{#each postsData.edges as { node: post } (post.id)}
					<PostCard
						postId={post.id}
						title={post.title}
						slug={post.slug}
						excerpt={post.excerpt}
						createdAt={post.createdAt}
						author={post.author}
						tags={post.tags}
						totalComments={post.totalComments}
						likesCount={post.likesCount}
					/>
				{/each}
			</div>

			<!-- Pagination -->
			{#if postsData?.pageInfo && postsData.pageInfo.totalPages > 1}
				<div class="mt-8 flex justify-center">
					<div class="flex items-center gap-2">
						<button
							onclick={() => loadUserPosts(currentPage - 1)}
							disabled={!postsData.pageInfo.hasPreviousPage || isPostsLoading}
							class="btn btn-secondary disabled:opacity-50 disabled:cursor-not-allowed"
						>
							上一頁
						</button>

						<span class="px-4 text-gray-600">
							第 {postsData.pageInfo.currentPage} / {postsData.pageInfo.totalPages} 頁
						</span>

						<button
							onclick={() => loadUserPosts(currentPage + 1)}
							disabled={!postsData.pageInfo.hasNextPage || isPostsLoading}
							class="btn btn-secondary disabled:opacity-50 disabled:cursor-not-allowed"
						>
							下一頁
						</button>
					</div>
				</div>
			{/if}
		{:else}
			<div class="card text-center py-12">
				<div class="text-6xl mb-4">📝</div>
				<p class="text-gray-600">
					{isOwnProfile ? '您還沒有發布任何文章' : '此用戶尚未發布任何文章'}
				</p>
				{#if isOwnProfile}
					<a href="/posts/new" class="btn btn-primary mt-4">撰寫第一篇文章</a>
				{/if}
			</div>
		{/if}
	{/if}
</div>
