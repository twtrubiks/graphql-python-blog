<script lang="ts">
	import { GetPostStore, GetPostCommentsStore, AddCommentStore, LikePostStore, UnlikePostStore, CommentAddedStore, CommentUpdatedStore, CommentDeletedStore, DeleteCommentStore, DeletePostStore, FollowUserStore, UnfollowUserStore, UpdateCommentStore } from '$houdini';
	import { page } from '$app/state';
	import { auth } from '$lib/stores/auth.svelte';
	import { notifications } from '$lib/stores/notifications.svelte';
	import { extractHoudiniError } from '$lib/utils/errorExtraction';
	import { translateError } from '$lib/utils/errorTranslation';
	import { goto } from '$app/navigation';
	import { onMount, onDestroy } from 'svelte';
	import MarkdownRenderer from '$lib/components/MarkdownRenderer.svelte';

	const postStore = new GetPostStore();
	const addCommentStore = new AddCommentStore();
	const postCommentsStore = new GetPostCommentsStore();
	const likePostStore = new LikePostStore();
	const unlikePostStore = new UnlikePostStore();
	const commentAddedStore = new CommentAddedStore();
	const commentUpdatedStore = new CommentUpdatedStore();
	const commentDeletedStore = new CommentDeletedStore();
	// 三條評論訂閱共用同一個 postId、同一套 listen/unlisten/重連流程
	const commentStores = [commentAddedStore, commentUpdatedStore, commentDeletedStore];
	const deleteCommentStore = new DeleteCommentStore();
	const deletePostStore = new DeletePostStore();
	const updateCommentStore = new UpdateCommentStore();

	let post = $state<any>(null);
	let isLoading = $state(true);
	let error = $state('');

	let newComment = $state('');
	let isSubmittingComment = $state(false);
	let isLiking = $state(false);
	let deletingCommentId = $state<string | null>(null);

	// 編輯評論狀態
	let editingCommentId = $state<string | null>(null);
	let editingContent = $state('');
	let isUpdatingComment = $state(false);

	// 文章刪除狀態
	let isDeleting = $state(false);
	let showDeleteConfirm = $state(false);

	// 追蹤作者功能狀態
	let localFollowersCount = $state(0);
	let localIsFollowedByMe = $state(false);
	let isFollowing = $state(false);
	const followStore = new FollowUserStore();
	const unfollowStore = new UnfollowUserStore();

	// 檢查是否為文章作者
	let isAuthor = $derived(
		auth.isAuthenticated &&
		auth.user &&
		post &&
		String(auth.user.id) === String(post.author?.id)
	);

	// Subscription 狀態管理
	let subscriptionStatus = $state<'idle' | 'connecting' | 'connected' | 'error'>('idle');
	let isSubscriptionActive = $state(false);
	let lastCommentId = $state<string | null>(null);
	let storeUnsubscribes: (() => void)[] = [];
	let currentPostId = $state<string | null>(null);

	// 重連機制
	const MAX_RECONNECT_ATTEMPTS = 3;
	let reconnectAttempts = $state(0);
	let reconnectTimer: ReturnType<typeof setTimeout> | null = null;
	let lastHandledErrors: unknown = null;

	function clearReconnectTimer() {
		if (reconnectTimer) {
			clearTimeout(reconnectTimer);
			reconnectTimer = null;
		}
	}

	// 連線失敗時安排重連，最多 MAX_RECONNECT_ATTEMPTS 次，間隔隨次數遞增
	function scheduleReconnect(postId: string) {
		if (reconnectTimer || reconnectAttempts >= MAX_RECONNECT_ATTEMPTS) {
			return;
		}
		reconnectAttempts += 1;
		reconnectTimer = setTimeout(() => {
			reconnectTimer = null;
			// 文章已切換或元件已銷毀時放棄重連
			if (currentPostId !== postId) return;
			console.log(`[Subscription] Reconnecting... (${reconnectAttempts}/${MAX_RECONNECT_ATTEMPTS})`);
			startSubscription(postId);
		}, 2000 * reconnectAttempts);
	}

	async function startSubscription(postId: string) {
		try {
			// Houdini 對相同變數重複 listen 會直接略過，重連前先 unlisten 重置其內部狀態
			await Promise.all(commentStores.map((store) => store.unlisten()));
			// await 期間文章已切換或元件已銷毀（onDestroy 會清空 currentPostId）時放棄
			if (currentPostId !== postId) return;
			isSubscriptionActive = true;
			// 觸發 subscription 開始監聽（新增 / 編輯 / 刪除 三條）
			await Promise.all(commentStores.map((store) => store.listen({ postId })));
			if (currentPostId !== postId) return;
			// 連線失敗時 listen 也可能正常 resolve（錯誤事後才走 store 的 errors 路徑），
			// 因此這裡不能重置 reconnectAttempts —— 失敗的重連也會走到這裡，一旦歸零
			// 就永遠達不到重試上限；計數只在真正收到資料時歸零
			if (!reconnectTimer) {
				subscriptionStatus = 'connected';
				console.log('[Subscription] Successfully connected for post:', postId);
			}
		} catch (error) {
			console.error('[Subscription] Error starting subscription:', error);
			subscriptionStatus = 'error';
			isSubscriptionActive = false;
			scheduleReconnect(postId);
		}
	}

	// 載入文章資料
	$effect(() => {
		loadPost();
	});

	// 同步追蹤狀態
	$effect(() => {
		if (post?.author) {
			localFollowersCount = post.author.followersCount;
			localIsFollowedByMe = post.author.isFollowedByMe ?? false;
		}
	});

	// 當 post ID 變化時建立 subscription
	$effect(() => {
		// 防禦性檢查
		if (!post?.id || isLoading) {
			return;
		}

		const postId = String(post.id);
		if (!postId || postId === 'undefined') {
			console.error('[Subscription] Invalid post ID');
			return;
		}

		// 只有當 postId 真正改變時才重新建立 subscription
		if (currentPostId === postId) {
			return;
		}

		currentPostId = postId;

		// 換文章時重置重連狀態（舊訂閱由 startSubscription 內的 unlisten 清理）
		clearReconnectTimer();
		reconnectAttempts = 0;

		console.log('[Subscription] Starting subscription for post:', postId);
		subscriptionStatus = 'connecting';
		startSubscription(postId);
	});

	// 收到資料代表連線正常：重置重連計數，並取消已排定的重連
	function markSubscriptionConnected() {
		subscriptionStatus = 'connected';
		reconnectAttempts = 0;
		clearReconnectTimer();
	}

	// 處理錯誤（Houdini 的欄位是 errors 陣列，成功時為空陣列；
	// 以陣列參照去重，避免 fetching 變化重新發送舊值時重複觸發）
	function handleSubscriptionErrors(errors: unknown[] | null | undefined) {
		if (!errors?.length || errors === lastHandledErrors) return;
		lastHandledErrors = errors;
		console.error('[Subscription] Error:', errors);
		subscriptionStatus = 'error';
		// 連線中斷時嘗試重連（scheduleReconnect 內有去重，三條訂閱同時報錯也只排一次）
		if (currentPostId) {
			scheduleReconnect(currentPostId);
		}
	}

	// 監聽 subscription store 資料變化
	onMount(() => {
		// 使用 onMount 來建立 store subscription，避免重複建立
		storeUnsubscribes = [
			commentAddedStore.subscribe((value: any) => {
				if (!value) return;
				if (value.data?.commentAdded) {
					markSubscriptionConnected();
					const newComment = value.data.commentAdded;
					// 避免重複處理同一則評論
					if (newComment.id !== lastCommentId) {
						lastCommentId = newComment.id;
						console.log('[Subscription] Processing new comment:', newComment.id);
						handleNewComment({ commentAdded: newComment });
					}
				}
				handleSubscriptionErrors(value.errors);
			}),
			commentUpdatedStore.subscribe((value: any) => {
				if (!value) return;
				if (value.data?.commentUpdated) {
					markSubscriptionConnected();
					// 套用相同內容是冪等的，store 重新發送舊值也不會造成副作用
					handleUpdatedComment(value.data.commentUpdated);
				}
				handleSubscriptionErrors(value.errors);
			}),
			commentDeletedStore.subscribe((value: any) => {
				if (!value) return;
				if (value.data?.commentDeleted) {
					markSubscriptionConnected();
					handleDeletedComment(value.data.commentDeleted);
				}
				handleSubscriptionErrors(value.errors);
			})
		];

		return () => {
			// onMount 的 cleanup
			storeUnsubscribes.forEach((unsubscribe) => unsubscribe());
			storeUnsubscribes = [];
		};
	});

	onDestroy(async () => {
		// 元件銷毀時停止訂閱與重連
		clearReconnectTimer();
		currentPostId = null;
		storeUnsubscribes.forEach((unsubscribe) => unsubscribe());
		storeUnsubscribes = [];
		if (isSubscriptionActive) {
			await Promise.all(commentStores.map((store) => store.unlisten()));
			isSubscriptionActive = false;
			subscriptionStatus = 'idle';
		}
	});

	async function loadPost() {
		isLoading = true;
		error = '';

		try {
			// In Svelte 5, page is a state object, not a store
			const postSlug = page.params.slug;
			const result = await postStore.fetch({
				variables: {
					slug: postSlug
				}
			});

			if (result.data?.post) {
				post = result.data.post;
				// subscription 會透過 $effect 自動建立
			} else {
				error = '文章不存在';
			}
		} catch (err) {
			error = '載入文章失敗';
			console.error('Failed to load post:', err);
		} finally {
			isLoading = false;
		}
	}

	// 追蹤/取消追蹤作者
	async function handleFollowAuthor() {
		if (!auth.isAuthenticated) {
			notifications.warning('請先登入才能追蹤用戶', { duration: 3000 });
			await goto('/login');
			return;
		}

		// 不能追蹤自己
		if (auth.user?.id === post.author.id) return;

		isFollowing = true;
		try {
			if (localIsFollowedByMe) {
				// 取消追蹤
				const result = await unfollowStore.mutate({ userId: post.author.id });
				if (result.data?.unfollowUser?.success) {
					localIsFollowedByMe = false;
					localFollowersCount -= 1;
					// 同步回 post.author，避免 post 物件重建（如收到即時留言）時同步 effect 用舊值覆蓋
					post.author.isFollowedByMe = false;
					post.author.followersCount = localFollowersCount;
					notifications.success('已取消追蹤');
				} else {
					notifications.error(result.data?.unfollowUser?.message || '取消追蹤失敗');
				}
			} else {
				// 追蹤
				const result = await followStore.mutate({ userId: post.author.id });
				if (result.data?.followUser?.success) {
					localIsFollowedByMe = true;
					localFollowersCount += 1;
					post.author.isFollowedByMe = true;
					post.author.followersCount = localFollowersCount;
					notifications.success('追蹤成功');
				} else {
					notifications.error(result.data?.followUser?.message || '追蹤失敗');
				}
			}
		} catch (err) {
			console.error('Follow toggle failed:', err);
			notifications.error('操作失敗，請稍後再試');
		} finally {
			isFollowing = false;
		}
	}

	async function handleAddComment() {
		if (!auth.isAuthenticated) {
			notifications.warning('請先登入才能留言', { duration: 3000 });
			await goto('/login');
			return;
		}

		if (!newComment.trim()) {
			return;
		}

		isSubmittingComment = true;
		try {
			// Houdini expects variables directly, not wrapped in a variables object
			const result = await addCommentStore.mutate({
				postId: post.id,
				content: newComment
			});

			if (result.data?.addComment) {
				// 用 mutation 回傳的資料直接插入，WebSocket 斷線時留言才不會靜默消失；
				// handleNewComment 以 id 去重，subscription 再推送同一則會被擋掉
				handleNewComment({ commentAdded: result.data.addComment });
				newComment = '';
			} else {
				notifications.error('發表留言失敗，請稍後再試');
			}
		} catch (err) {
			console.error('Failed to add comment:', err);
			const errorMessage = extractHoudiniError(err);
			notifications.error(errorMessage ? translateError(errorMessage) : '發表留言失敗，請稍後再試');
		} finally {
			isSubmittingComment = false;
		}
	}

	/**
	 * 套用按讚／取消按讚的結果。
	 *
	 * 畫面以伺服器回傳的 post 為準，不自己 +1／-1：
	 * 畫面上的 isLiked 可能已經過期（例如在另一個分頁按過讚），這時 success 為 false，
	 * 但回傳的 post 帶著真正的狀態，可以把畫面校正回來。
	 */
	function applyLikeResult(
		payload:
			| { success: boolean; message: string; post: { likesCount: number; isLiked: boolean } | null }
			| null
			| undefined,
		fallbackMessage: string
	) {
		if (payload?.post) {
			post.isLiked = payload.post.isLiked;
			post.likesCount = payload.post.likesCount;
		}
		if (!payload?.success) {
			notifications.error(payload?.message || fallbackMessage);
		}
	}

	// GetPost 一次只載入最舊的 50 則留言（後端每頁上限也是 50）。
	// 超過時要能繼續載入，否則新的留言（包含自己剛發的）重新整理後就看不到
	const COMMENTS_PAGE_SIZE = 50;
	let isLoadingMoreComments = $state(false);

	// 畫面上還沒被刪除的留言數；後端的留言列表與 totalComments 都不含已刪除的留言
	let visibleCommentCount = $derived(
		(post?.comments ?? []).filter((c: any) => !c.isDeleted).length
	);
	let hasMoreComments = $derived(!!post && visibleCommentCount < post.totalComments);

	async function loadMoreComments() {
		if (!post || isLoadingMoreComments) return;
		isLoadingMoreComments = true;
		try {
			const result = await postCommentsStore.fetch({
				variables: { id: String(post.id), limit: COMMENTS_PAGE_SIZE, offset: visibleCommentCount }
			});
			const page = result.data?.post;
			if (!page) return;
			// 載入期間可能有留言經由訂閱加進來，用 id 去掉重複的
			const loadedIds = new Set(post.comments.map((c: any) => c.id));
			post = {
				...post,
				comments: [...post.comments, ...page.comments.filter((c: any) => !loadedIds.has(c.id))],
				totalComments: page.totalComments
			};
		} catch (err) {
			console.error('Failed to load more comments:', err);
			notifications.error('載入留言失敗，請稍後再試');
		} finally {
			isLoadingMoreComments = false;
		}
	}

	async function handleLike() {
		if (!auth.isAuthenticated) {
			notifications.warning('請先登入才能按讚', { duration: 3000 });
			await goto('/login');
			return;
		}

		isLiking = true;
		try {
			if (post.isLiked) {
				// Houdini expects variables directly, not wrapped in a variables object
				const result = await unlikePostStore.mutate({
					postId: post.id
				});
				applyLikeResult(result.data?.unlikePost, '取消按讚失敗，請稍後再試');
			} else {
				// Houdini expects variables directly, not wrapped in a variables object
				const result = await likePostStore.mutate({
					postId: post.id
				});
				applyLikeResult(result.data?.likePost, '按讚失敗，請稍後再試');
			}
		} catch (err) {
			console.error('Failed to toggle like:', err);
			const errorMessage = extractHoudiniError(err);
			notifications.error(errorMessage ? translateError(errorMessage) : '操作失敗，請稍後再試');
		} finally {
			isLiking = false;
		}
	}

	function formatDate(dateString: string) {
		const date = new Date(dateString);
		return new Intl.DateTimeFormat('zh-TW', {
			year: 'numeric',
			month: 'long',
			day: 'numeric',
			hour: '2-digit',
			minute: '2-digit'
		}).format(date);
	}

	// 處理新評論
	function handleNewComment(data: any) {
		const newComment = data?.commentAdded;
		if (!newComment || newComment.isDeleted) {
			console.log('[Subscription] Comment is null or deleted, skipping');
			return;
		}

		// 防止重複添加
		const exists = post.comments?.some((c: any) => c.id === newComment.id);
		if (exists) {
			console.log('[Subscription] Comment already exists, skipping');
			return;
		}

		// 更新狀態
		post = {
			...post,
			comments: [...(post.comments || []), newComment],
			totalComments: newComment.post?.totalComments ?? (post.totalComments + 1)
		};

		// 顯示通知（使用統一的通知系統）
		if (newComment.author?.username && newComment.author.username !== auth.user?.username) {
			// 使用統一的通知系統，顯示在畫面右上角
			notifications.info(
				`${newComment.author.username} 發表了新評論：${newComment.content.substring(0, 50)}${newComment.content.length > 50 ? '...' : ''}`,
				{ duration: 6000 }
			);
		} else {
			console.log('[Notification] Not showing notification (own comment or missing author)');
		}
	}

	// 處理評論編輯事件：以 id 覆蓋內容與更新時間
	function handleUpdatedComment(updated: any) {
		if (!updated?.id || !post?.comments) return;
		const target = post.comments.find((c: any) => c.id === updated.id);
		// 不在列表中（尚未載入）或內容已相同（自己編輯時本地已先更新）則不動
		if (!target || (target.content === updated.content && target.updatedAt === updated.updatedAt)) {
			return;
		}
		console.log('[Subscription] Processing updated comment:', updated.id);
		post = {
			...post,
			comments: post.comments.map((c: any) =>
				c.id === updated.id ? { ...c, content: updated.content, updatedAt: updated.updatedAt } : c
			)
		};
		// 正在編輯的評論被（自己在另一個分頁）改掉時，帶入最新內容避免覆蓋
		if (editingCommentId === updated.id) {
			editingContent = updated.content;
		}
	}

	// 處理評論刪除事件：標記為已刪除，留言數採用伺服器回傳的絕對值
	function handleDeletedComment(payload: any) {
		if (!payload?.commentId || !post) return;
		const commentId = String(payload.commentId);
		const comments = post.comments || [];
		const target = comments.find((c: any) => c.id === commentId);
		const alreadyDeleted = !target || target.isDeleted;
		const totalComments = payload.totalComments ?? post.totalComments;
		// 已標記過且留言數一致（自己刪除時本地已先更新）則不動
		if (alreadyDeleted && totalComments === post.totalComments) {
			return;
		}
		console.log('[Subscription] Processing deleted comment:', commentId);
		post = {
			...post,
			comments: comments.map((c: any) => (c.id === commentId ? { ...c, isDeleted: true } : c)),
			totalComments
		};
		// 正在編輯的評論被刪除時關閉編輯框
		if (editingCommentId === commentId) {
			cancelEditComment();
		}
	}

	// 檢查是否可以刪除評論（評論作者或文章作者）
	function canDeleteComment(comment: any): boolean {
		if (!auth.isAuthenticated || !auth.user) return false;
		const userId = String(auth.user.id);
		const commentAuthorId = String(comment.author.id);
		const postAuthorId = String(post.author.id);
		return userId === commentAuthorId || userId === postAuthorId;
	}

	// 檢查是否可以編輯評論（只有評論作者）
	function canEditComment(comment: any): boolean {
		if (!auth.isAuthenticated || !auth.user) return false;
		const userId = String(auth.user.id);
		const commentAuthorId = String(comment.author.id);
		return userId === commentAuthorId;
	}

	// 開始編輯評論
	function startEditComment(comment: any) {
		editingCommentId = comment.id;
		editingContent = comment.content;
	}

	// 取消編輯
	function cancelEditComment() {
		editingCommentId = null;
		editingContent = '';
	}

	// 儲存編輯
	async function handleUpdateComment(commentId: string) {
		if (!editingContent.trim()) {
			notifications.warning('評論內容不能為空');
			return;
		}

		isUpdatingComment = true;
		try {
			const result = await updateCommentStore.mutate({
				commentId,
				input: { content: editingContent }
			});

			const updatedComment = result.data?.updateComment?.comment;
			if (result.data?.updateComment?.success && updatedComment) {
				// 更新本地狀態
				post = {
					...post,
					comments: post.comments.map((c: any) =>
						c.id === commentId
							? {
									...c,
									content: updatedComment.content,
									updatedAt: updatedComment.updatedAt
								}
							: c
					)
				};
				notifications.success('評論已更新');
				cancelEditComment();
			} else {
				notifications.error(result.data?.updateComment?.message || '更新評論失敗');
			}
		} catch (err: any) {
			console.error('更新評論失敗:', err);
			notifications.error(err.message || '更新評論失敗');
		} finally {
			isUpdatingComment = false;
		}
	}

	// 刪除評論
	async function handleDeleteComment(commentId: string) {
		if (!confirm('確定要刪除這則評論嗎？')) return;

		deletingCommentId = commentId;
		try {
			const result = await deleteCommentStore.mutate({
				commentId
			});

			if (result.data?.deleteComment?.success) {
				// 從列表中移除評論或標記為已刪除
				post = {
					...post,
					comments: post.comments.map((c: any) =>
						c.id === commentId ? { ...c, isDeleted: true } : c
					),
					totalComments: Math.max(0, post.totalComments - 1)
				};
				notifications.success('評論已刪除');
			} else {
				notifications.error(result.data?.deleteComment?.message || '刪除評論失敗');
			}
		} catch (err: any) {
			console.error('刪除評論失敗:', err);
			notifications.error(err.message || '刪除評論失敗');
		} finally {
			deletingCommentId = null;
		}
	}

	// 刪除文章
	async function handleDeletePost() {
		if (!post?.id) return;

		isDeleting = true;
		try {
			const result = await deletePostStore.mutate({
				id: post.id
			});

			if (result.data?.deletePost?.success) {
				notifications.success('文章已刪除');
				goto('/posts');
			} else {
				notifications.error(result.data?.deletePost?.message || '刪除文章失敗');
			}
		} catch (err: any) {
			console.error('刪除文章失敗:', err);
			notifications.error(err.message || '刪除文章失敗');
		} finally {
			isDeleting = false;
			showDeleteConfirm = false;
		}
	}
</script>

<svelte:head>
	{#if post}
		<title>{post.title} - GraphQL Blog</title>
		<meta name="description" content={post.excerpt || post.title} />
	{:else}
		<title>載入中... - GraphQL Blog</title>
	{/if}
</svelte:head>

<div class="max-w-4xl mx-auto">
	{#if isLoading}
		<div class="animate-pulse">
			<div class="h-8 bg-gray-200 rounded w-3/4 mb-4"></div>
			<div class="h-4 bg-gray-200 rounded w-1/2 mb-8"></div>
			<div class="space-y-3">
				<div class="h-3 bg-gray-200 rounded"></div>
				<div class="h-3 bg-gray-200 rounded"></div>
				<div class="h-3 bg-gray-200 rounded w-5/6"></div>
			</div>
		</div>
	{:else if error}
		<div class="card bg-red-50 border-red-200">
			<p class="text-red-600">{error}</p>
			<a href="/posts" class="btn btn-secondary mt-4">返回文章列表</a>
		</div>
	{:else if post}
		<article>
			<!-- Article Header -->
			<header class="mb-8">
				<div class="flex items-start justify-between gap-4 mb-4">
					<h1 class="text-4xl font-bold">{post.title}</h1>

					<!-- 作者操作按鈕 -->
					{#if isAuthor}
						<div class="flex items-center gap-2 shrink-0">
							<a
								href="/posts/{post.slug}/edit"
								class="btn btn-secondary btn-sm flex items-center gap-1"
							>
								<svg class="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
									<path stroke-linecap="round" stroke-linejoin="round" stroke-width="2"
										d="M11 5H6a2 2 0 00-2 2v11a2 2 0 002 2h11a2 2 0 002-2v-5m-1.414-9.414a2 2 0 112.828 2.828L11.828 15H9v-2.828l8.586-8.586z" />
								</svg>
								編輯
							</a>
							<button
								onclick={() => showDeleteConfirm = true}
								disabled={isDeleting}
								class="btn btn-outline btn-sm text-red-600 border-red-300 hover:bg-red-50 flex items-center gap-1"
							>
								<svg class="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
									<path stroke-linecap="round" stroke-linejoin="round" stroke-width="2"
										d="M19 7l-.867 12.142A2 2 0 0116.138 21H7.862a2 2 0 01-1.995-1.858L5 7m5 4v6m4-6v6m1-10V4a1 1 0 00-1-1h-4a1 1 0 00-1 1v3M4 7h16" />
								</svg>
								刪除
							</button>
						</div>
					{/if}
				</div>

				<div class="flex items-center gap-4 text-gray-600">
					<div class="flex items-center gap-2">
						{#if post.author.avatarUrl}
							<img
								src={post.author.avatarUrl}
								alt={post.author.username}
								class="w-10 h-10 rounded-full"
							/>
						{:else}
							<div class="w-10 h-10 rounded-full bg-primary-100 flex items-center justify-center">
								<span class="text-lg font-medium text-primary-600">
									{post.author.username.charAt(0).toUpperCase()}
								</span>
							</div>
						{/if}
						<div>
							<p class="font-medium text-gray-900">{post.author.fullName || post.author.username}</p>
							<p class="text-sm">@{post.author.username}</p>
						</div>
					</div>

					<time datetime={post.publishedAt || post.createdAt} class="text-sm">
						{formatDate(post.publishedAt || post.createdAt)}
					</time>
				</div>

				{#if post.tags?.length > 0}
					<div class="flex flex-wrap gap-2 mt-4">
						{#each post.tags as tag}
							<span class="px-3 py-1 bg-gray-100 text-gray-700 rounded-full text-sm">
								#{tag.name}
							</span>
						{/each}
					</div>
				{/if}
			</header>

			<!-- Article Content -->
			<MarkdownRenderer content={post.content} class="mb-8" />

			<!-- Article Actions -->
			<div class="flex items-center gap-4 py-4 border-y mb-8">
				<button
					onclick={handleLike}
					disabled={isLiking}
					class="flex items-center gap-2 px-4 py-2 rounded-md hover:bg-gray-100 transition-colors"
					class:text-red-600={post.isLiked}
				>
					<span class="text-xl">{post.isLiked ? '❤️' : '🤍'}</span>
					<span>{post.likesCount} 個讚</span>
				</button>

				<div class="flex items-center gap-2 text-gray-600">
					<span>💬</span>
					<span>{post.totalComments} 則留言</span>
				</div>
			</div>

			<!-- Author Info Card (統一顯示，無論是否為作者) -->
			<div class="card bg-gray-50 mb-8">
				<h3 class="font-semibold mb-2">關於作者</h3>
				<div class="flex items-start gap-4">
					{#if post.author.avatarUrl}
						<img
							src={post.author.avatarUrl}
							alt={post.author.username}
							class="w-16 h-16 rounded-full"
						/>
					{:else}
						<div class="w-16 h-16 rounded-full bg-primary-100 flex items-center justify-center">
							<span class="text-2xl font-medium text-primary-600">
								{post.author.username.charAt(0).toUpperCase()}
							</span>
						</div>
					{/if}
					<div class="flex-1">
						<div class="flex items-center justify-between">
							<div>
								<p class="font-medium">{post.author.fullName || post.author.username}</p>
								<p class="text-sm text-gray-600">@{post.author.username}</p>
							</div>

							<!-- 追蹤按鈕 (僅非作者時顯示) -->
							{#if !isAuthor}
								<button
									onclick={handleFollowAuthor}
									disabled={isFollowing}
									class="px-4 py-1.5 text-sm font-medium rounded-full transition-colors {localIsFollowedByMe
										? 'bg-gray-200 text-gray-700 hover:bg-gray-300'
										: 'bg-primary-600 text-white hover:bg-primary-700'}"
								>
									{#if isFollowing}
										<span class="inline-block w-4 h-4 border-2 border-current border-t-transparent rounded-full animate-spin"></span>
									{:else if localIsFollowedByMe}
										追蹤中
									{:else}
										追蹤
									{/if}
								</button>
							{/if}
						</div>
						{#if post.author.bio}
							<p class="text-gray-700 mt-2">{post.author.bio}</p>
						{/if}
						<div class="flex gap-4 mt-3 text-sm text-gray-600">
							<span>{localFollowersCount} 個粉絲</span>
							<span>{post.author.followingCount} 個追蹤</span>
						</div>
					</div>
				</div>
			</div>

			<!-- Comments Section -->
			<section>
				<div class="flex items-center justify-between mb-6">
					<h2 class="text-2xl font-semibold">留言區</h2>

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
							{#if reconnectAttempts < MAX_RECONNECT_ATTEMPTS}
								<div class="flex items-center gap-2 text-orange-500">
									<div class="animate-spin w-4 h-4 border-2 border-orange-300 border-t-orange-600 rounded-full"></div>
									<span>重新連線中... (嘗試 {reconnectAttempts}/{MAX_RECONNECT_ATTEMPTS})</span>
								</div>
							{:else}
								<div class="flex items-center gap-2 text-red-500">
									<svg class="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
										<path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M12 8v4m0 4h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z"></path>
									</svg>
									<span>即時更新暫時無法使用</span>
								</div>
							{/if}
						{/if}
					</div>
				</div>

				<!-- Add Comment Form -->
				{#if auth.isAuthenticated}
					<div class="card mb-6">
						<textarea
							bind:value={newComment}
							placeholder="分享你的想法..."
							class="w-full px-3 py-2 border border-gray-300 rounded-md focus:outline-none focus:ring-2 focus:ring-primary-500"
							rows="3"
							disabled={isSubmittingComment}
						></textarea>
						<div class="mt-3 flex justify-end">
							<button
								onclick={handleAddComment}
								disabled={isSubmittingComment || !newComment.trim()}
								class="btn btn-primary"
							>
								{isSubmittingComment ? '發表中...' : '發表留言'}
							</button>
						</div>
					</div>
				{:else}
					<div class="card bg-gray-50 mb-6">
						<p class="text-gray-600 mb-3">請登入後發表留言</p>
						<a href="/login" class="btn btn-primary">登入</a>
					</div>
				{/if}

				<!-- Comments List -->
				{#if post.comments?.length > 0}
					<div class="space-y-4">
						{#each post.comments as comment}
							{#if !comment.isDeleted}
								<div class="card">
									<div class="flex items-start gap-3">
										{#if comment.author.avatarUrl}
											<img
												src={comment.author.avatarUrl}
												alt={comment.author.username}
												class="w-8 h-8 rounded-full"
											/>
										{:else}
											<div class="w-8 h-8 rounded-full bg-gray-200 flex items-center justify-center">
												<span class="text-sm font-medium">
													{comment.author.username.charAt(0).toUpperCase()}
												</span>
											</div>
										{/if}
										<div class="flex-1">
											<div class="flex items-center justify-between mb-1">
												<div class="flex items-center gap-2">
													<span class="font-medium">{comment.author.username}</span>
													<time class="text-xs text-gray-500">
														{formatDate(comment.createdAt)}
													</time>
													{#if Math.abs(new Date(comment.updatedAt).getTime() - new Date(comment.createdAt).getTime()) > 1000}
														<span class="text-xs text-gray-500">(已編輯)</span>
													{/if}
												</div>
												<!-- 操作按鈕區 -->
												<div class="flex items-center gap-1">
													{#if canEditComment(comment)}
														<button
															onclick={() => startEditComment(comment)}
															class="text-gray-400 hover:text-blue-500 transition-colors p-1"
															title="編輯評論"
														>
															<svg class="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
																<path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M11 5H6a2 2 0 00-2 2v11a2 2 0 002 2h11a2 2 0 002-2v-5m-1.414-9.414a2 2 0 112.828 2.828L11.828 15H9v-2.828l8.586-8.586z" />
															</svg>
														</button>
													{/if}
													{#if canDeleteComment(comment)}
														<button
															onclick={() => handleDeleteComment(comment.id)}
															disabled={deletingCommentId === comment.id}
															class="text-gray-400 hover:text-red-500 transition-colors p-1"
															title="刪除評論"
														>
															{#if deletingCommentId === comment.id}
																<svg class="w-4 h-4 animate-spin" fill="none" viewBox="0 0 24 24">
																	<circle class="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" stroke-width="4"></circle>
																	<path class="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z"></path>
																</svg>
															{:else}
																<svg class="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
																	<path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M19 7l-.867 12.142A2 2 0 0116.138 21H7.862a2 2 0 01-1.995-1.858L5 7m5 4v6m4-6v6m1-10V4a1 1 0 00-1-1h-4a1 1 0 00-1 1v3M4 7h16" />
																</svg>
															{/if}
														</button>
													{/if}
												</div>
											</div>
											<!-- 評論內容 / 編輯模式 -->
											{#if editingCommentId === comment.id}
												<div class="mt-2">
													<textarea
														bind:value={editingContent}
														class="w-full px-3 py-2 border border-gray-300 rounded-md focus:outline-none focus:ring-2 focus:ring-primary-500"
														rows="3"
														disabled={isUpdatingComment}
													></textarea>
													<div class="mt-2 flex justify-end gap-2">
														<button
															onclick={cancelEditComment}
															disabled={isUpdatingComment}
															class="btn btn-secondary btn-sm"
														>
															取消
														</button>
														<button
															onclick={() => handleUpdateComment(comment.id)}
															disabled={isUpdatingComment || !editingContent.trim()}
															class="btn btn-primary btn-sm"
														>
															{isUpdatingComment ? '更新中...' : '儲存'}
														</button>
													</div>
												</div>
											{:else}
												<p class="text-gray-700">{comment.content}</p>
											{/if}
										</div>
									</div>
								</div>
							{/if}
						{/each}
					</div>
					{#if hasMoreComments}
						<div class="text-center mt-6">
							<button class="btn btn-secondary" onclick={loadMoreComments} disabled={isLoadingMoreComments}>
								{isLoadingMoreComments
									? '載入中...'
									: `載入更多留言（還有 ${post.totalComments - visibleCommentCount} 則）`}
							</button>
						</div>
					{/if}
				{:else}
					<p class="text-center text-gray-500 py-8">還沒有留言，來當第一個留言的人吧！</p>
				{/if}
			</section>
		</article>
	{/if}
</div>

<!-- 刪除確認 Modal -->
{#if showDeleteConfirm}
	<div class="fixed inset-0 z-50 flex items-center justify-center bg-black/50">
		<div class="bg-white rounded-lg shadow-xl max-w-md w-full mx-4 p-6">
			<h3 class="text-xl font-semibold mb-2">確認刪除</h3>
			<p class="text-gray-600 mb-6">
				確定要刪除文章「{post?.title}」嗎？此操作無法復原。
			</p>
			<div class="flex justify-end gap-3">
				<button
					onclick={() => showDeleteConfirm = false}
					class="btn btn-secondary"
					disabled={isDeleting}
				>
					取消
				</button>
				<button
					onclick={handleDeletePost}
					class="btn bg-red-600 text-white hover:bg-red-700"
					disabled={isDeleting}
				>
					{isDeleting ? '刪除中...' : '確認刪除'}
				</button>
			</div>
		</div>
	</div>
{/if}