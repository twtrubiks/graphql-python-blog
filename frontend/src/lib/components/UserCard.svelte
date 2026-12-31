<script lang="ts">
	import { auth } from '$lib/stores/auth.svelte';
	import { toggleFollow } from '$lib/utils/follow';
	import { userStatusStore } from '$lib/stores/userStatus.svelte';

	interface Props {
		userId: string;
		username: string;
		fullName?: string | null;
		bio?: string | null;
		avatarUrl?: string | null;
		followersCount: number;
		followingCount: number;
		isFollowedByMe?: boolean;
	}

	let {
		userId,
		username,
		fullName,
		bio,
		avatarUrl,
		followersCount,
		followingCount,
		isFollowedByMe = false
	}: Props = $props();

	// followersCount、isFollowedByMe 來自 Houdini 快取：追蹤／取消追蹤的結果寫進快取後，
	// 父層的 store 會帶著新的值重新傳進來，這裡不需要自己記一份
	let isFollowing = $state(false);

	// 判斷是否為當前登入用戶
	let isCurrentUser = $derived(auth.user?.id === userId);

	// 獲取用戶在線狀態
	let isOnline = $derived(userStatusStore.getStatus(userId) === 'ONLINE');

	async function handleFollow() {
		isFollowing = true;
		try {
			await toggleFollow({ id: userId, followersCount, isFollowedByMe });
		} finally {
			isFollowing = false;
		}
	}
</script>

<article class="card hover:shadow-lg transition-shadow">
	<div class="flex items-start gap-4">
		<!-- Avatar with online indicator -->
		<div class="relative flex-shrink-0">
			{#if avatarUrl}
				<img
					src={avatarUrl}
					alt={username}
					class="w-16 h-16 rounded-full"
				/>
			{:else}
				<div class="w-16 h-16 rounded-full bg-primary-100 flex items-center justify-center">
					<span class="text-2xl font-bold text-primary-600">
						{username.charAt(0).toUpperCase()}
					</span>
				</div>
			{/if}
			<!-- 在線狀態指示器 -->
			<span
				class="absolute bottom-0 right-0 w-4 h-4 rounded-full border-2 border-white {isOnline ? 'bg-green-500' : 'bg-gray-400'}"
				title={isOnline ? '在線' : '離線'}
			></span>
		</div>

		<div class="flex-1 min-w-0">
			<!-- Username & Full Name -->
			<div class="flex items-center justify-between">
				<div>
					<h3 class="text-lg font-semibold text-gray-900">
						<a href="/users/{username}" class="hover:text-primary-600 transition-colors">
							{username}
						</a>
					</h3>
					{#if fullName}
						<p class="text-sm text-gray-600">{fullName}</p>
					{/if}
				</div>

				<!-- 追蹤按鈕 (不顯示在自己的卡片上) -->
				{#if !isCurrentUser}
					<button
						onclick={handleFollow}
						disabled={isFollowing}
						class="px-4 py-1.5 text-sm font-medium rounded-full transition-colors {isFollowedByMe
							? 'bg-gray-200 text-gray-700 hover:bg-gray-300'
							: 'bg-primary-600 text-white hover:bg-primary-700'}"
					>
						{#if isFollowing}
							<span class="inline-block w-4 h-4 border-2 border-current border-t-transparent rounded-full animate-spin"></span>
						{:else if isFollowedByMe}
							追蹤中
						{:else}
							追蹤
						{/if}
					</button>
				{/if}
			</div>

			<!-- Bio -->
			{#if bio}
				<p class="mt-2 text-gray-600 text-sm line-clamp-2">
					{bio}
				</p>
			{/if}

			<!-- Stats -->
			<div class="mt-3 flex items-center gap-4 text-sm text-gray-500">
				<span>
					<strong class="text-gray-900">{followersCount}</strong> 追蹤者
				</span>
				<span>
					<strong class="text-gray-900">{followingCount}</strong> 追蹤中
				</span>
			</div>
		</div>
	</div>
</article>

<style>
	.line-clamp-2 {
		overflow: hidden;
		display: -webkit-box;
		-webkit-line-clamp: 2;
		-webkit-box-orient: vertical;
	}
</style>
