import { goto } from '$app/navigation';
import { FollowUserStore, UnfollowUserStore } from '$houdini';
import { auth } from '$lib/stores/auth.svelte';
import { notifications } from '$lib/stores/notifications.svelte';

/** 追蹤按鈕需要的用戶欄位（都來自 Houdini 快取） */
export interface FollowTarget {
	id: string;
	followersCount: number;
	isFollowedByMe: boolean;
}

/**
 * 追蹤／取消追蹤一個用戶。個人頁、文章的作者區塊、用戶卡片共用。
 *
 * 呼叫端不需要自己記「追蹤中」和追蹤者人數：
 * - optimisticResponse 讓畫面在按下去的當下就先改（Houdini 先把這份假回應寫進快取）
 * - 伺服器回應後換成真正的數字；失敗時 Houdini 會自動還原
 * - 所有顯示這個用戶的地方讀的是同一筆快取，會一起更新
 *
 * 伺服器回 success: false（例如另一個分頁已經取消過）時，回應裡仍帶著目前真正的狀態，
 * 畫面會被校正回來。
 */
export async function toggleFollow(user: FollowTarget): Promise<void> {
	if (!auth.isAuthenticated) {
		notifications.warning('請先登入才能追蹤用戶', { duration: 3000 });
		await goto('/login');
		return;
	}

	try {
		if (user.isFollowedByMe) {
			const result = await new UnfollowUserStore().mutate(
				{ userId: user.id },
				{
					optimisticResponse: {
						unfollowUser: {
							success: true,
							message: '',
							user: {
								id: user.id,
								followersCount: Math.max(0, user.followersCount - 1),
								isFollowedByMe: false
							}
						}
					}
				}
			);
			const payload = result.data?.unfollowUser;
			if (payload?.success) {
				notifications.success('已取消追蹤');
			} else {
				notifications.error(payload?.message || '取消追蹤失敗');
			}
		} else {
			const result = await new FollowUserStore().mutate(
				{ userId: user.id },
				{
					optimisticResponse: {
						followUser: {
							success: true,
							message: '',
							follow: {
								followed: {
									id: user.id,
									followersCount: user.followersCount + 1,
									isFollowedByMe: true
								}
							}
						}
					}
				}
			);
			const payload = result.data?.followUser;
			if (payload?.success) {
				notifications.success('追蹤成功');
			} else {
				notifications.error(payload?.message || '追蹤失敗');
			}
		}
	} catch (err) {
		console.error('Follow toggle failed:', err);
		notifications.error('操作失敗，請稍後再試');
	}
}
