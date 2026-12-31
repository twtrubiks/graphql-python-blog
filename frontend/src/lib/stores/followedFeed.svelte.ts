/**
 * 追蹤動態訂閱的連線狀態
 *
 * FollowedUserPosted 訂閱由 +layout.svelte 的訂閱管理器統一建立（全站僅一條 WebSocket 訂閱）。
 * 收到的文章由 Houdini 直接寫進快取（見 FollowedUserPosted.gql 的 ...Following_Posts_insert），
 * 這裡保存連線狀態（供 /following 頁面顯示「即時更新已連線」）與收到新文章的次數。
 */

export type FeedStatus = 'idle' | 'connecting' | 'connected' | 'error';

class FollowedFeedStore {
	/**
	 * 收到幾篇追蹤用戶的新文章。/following 頁面看到這個數字變了就向伺服器重新查詢，
	 * 補上總數與頁數（文章本身已經由 Houdini 放進清單，畫面不必等這次查詢）
	 */
	newPostCount = $state(0);

	notifyNewPost() {
		this.newPostCount++;
	}

	/** 訂閱連線狀態（由 layout 的訂閱管理器更新） */
	status = $state<FeedStatus>('idle');

	reset() {
		this.status = 'idle';
	}
}

export const followedFeed = new FollowedFeedStore();
