# GraphQL Subscription 實作指南

本專案以 `commentAdded` / `commentUpdated` / `commentDeleted` 三個 subscription 實現留言區的即時同步（新增、編輯、刪除）。本文以 `commentAdded` 為主線說明，另外兩個共用同一套事件管理器與前端重連流程，差異見文末「commentUpdated / commentDeleted」一節。

---

## 架構總覽

```
┌─────────────────────────────────────────────────────────────────┐
│                         資料流程                                 │
├─────────────────────────────────────────────────────────────────┤
│                                                                 │
│  [用戶 A 發送評論]                                               │
│        │                                                        │
│        ▼                                                        │
│  ┌──────────────┐    ┌──────────────┐    ┌──────────────┐      │
│  │   Mutation   │───▶│ CommentEvent │───▶│   Queue(s)   │      │
│  │ add_comment  │    │   .publish() │    │  (訂閱者們)   │      │
│  └──────────────┘    └──────────────┘    └──────────────┘      │
│                                                 │                │
│                                                 ▼                │
│                                          WebSocket 推送          │
│                                                 │                │
│                                                 ▼                │
│                                    ┌──────────────────┐         │
│                                    │  用戶 B 的前端    │         │
│                                    │  即時收到新評論   │         │
│                                    └──────────────────┘         │
│                                                                 │
└─────────────────────────────────────────────────────────────────┘
```

---

## 後端實作

### 檔案結構

| 檔案 | 職責 |
|-----|------|
| `backend/app/graphql/subscriptions/comment.py` | 事件管理器 + Subscription Resolver |
| `backend/app/graphql/mutations/comment.py` | 在 mutation 中發布事件 |

### 1. 事件管理器 (PostScopedEvent → CommentEvent)

三個留言事件都以「文章 ID」為主題，共用 `PostScopedEvent` 基底；每個子類別透過 `__init_subclass__` 取得**各自獨立**的 `_subscribers`，所以 `commentAdded` 的訂閱者不會收到編輯/刪除事件。

```python
# backend/app/graphql/subscriptions/comment.py

class PostScopedEvent(Generic[T]):
    _subscribers: dict[str, list[asyncio.Queue]]

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        cls._subscribers = {}   # 每個子類別一份，channel 互相隔離

    @classmethod
    def subscribe(cls, post_id: str) -> asyncio.Queue:
        """訂閱特定文章的評論"""
        if post_id not in cls._subscribers:
            cls._subscribers[post_id] = []
        queue = asyncio.Queue()
        cls._subscribers[post_id].append(queue)
        return queue

    @classmethod
    def unsubscribe(cls, post_id: str, queue: asyncio.Queue):
        """取消訂閱"""
        if post_id in cls._subscribers:
            if queue in cls._subscribers[post_id]:
                cls._subscribers[post_id].remove(queue)
            if not cls._subscribers[post_id]:
                del cls._subscribers[post_id]

    @classmethod
    async def publish(cls, post_id: str, payload: T):
        """發布事件給該文章的所有訂閱者"""
        if post_id in cls._subscribers:
            for queue in cls._subscribers[post_id]:
                await queue.put(payload)


class CommentEvent(PostScopedEvent[Comment]): ...          # commentAdded
class CommentUpdatedEvent(PostScopedEvent[Comment]): ...   # commentUpdated
class CommentDeletedEvent(PostScopedEvent[CommentDeletedPayload]): ...  # commentDeleted
```

### 2. Subscription Resolver

```python
# backend/app/graphql/subscriptions/comment.py

@strawberry.type
class CommentSubscription:
    @strawberry.subscription
    async def comment_added(self, info: strawberry.Info, post_id: strawberry.ID) -> AsyncGenerator[Comment, None]:
        # 確認訂閱者看得到這篇文章（草稿只有作者能訂閱），並取得正規化後的頻道名稱
        post_id_str = await _visible_post_channel(info, post_id)
        queue = CommentEvent.subscribe(post_id_str)
        try:
            while True:
                comment = await queue.get()
                yield comment
        finally:
            CommentEvent.unsubscribe(post_id_str, queue)
```

訂閱開始前的檢查（`_visible_post_channel`、需登入的訂閱用的 `authenticate_subscriber`）
都用獨立的 session 查完就歸還連線，原因見下方「WebSocket 與資料庫連線」。

### 3. 在 Mutation 中觸發

```python
# backend/app/graphql/mutations/comment.py

# 發送即時通知給訂閱者。訂閱者可能是任何人，事件裡的 post 只在文章公開時附上；
# 頻道用資料庫裡的 post_id，而不是客戶端傳來的字串（" 7"、"07" 都是文章 7）
await CommentEvent.publish(
    str(comment.post_id),
    CommentType.from_model(comment, post=_post_visible_to(comment.post, None)),
)
```

---

## 前端實作

### 檔案結構

| 檔案 | 職責 |
|-----|------|
| `frontend/src/lib/graphql/subscriptions/CommentAdded.gql` | 新增留言 subscription 定義 |
| `frontend/src/lib/graphql/subscriptions/CommentUpdated.gql` | 編輯留言 subscription 定義 |
| `frontend/src/lib/graphql/subscriptions/CommentDeleted.gql` | 刪除留言 subscription 定義 |
| `frontend/src/routes/posts/[slug]/+page.svelte` | 三條訂閱共用的生命週期管理 |

### 1. GraphQL 定義

```graphql
# frontend/src/lib/graphql/subscriptions/CommentAdded.gql

subscription CommentAdded($postId: ID!) {
  commentAdded(postId: $postId) {
    ...CommentInfo @mask_disable
    post {
      id
      totalComments
    }
  }
}
```

### 2. Houdini Store 訂閱

```typescript
// frontend/src/routes/posts/[slug]/+page.svelte

import { CommentAddedStore, CommentUpdatedStore, CommentDeletedStore } from '$houdini';

const commentAddedStore = new CommentAddedStore();
const commentUpdatedStore = new CommentUpdatedStore();
const commentDeletedStore = new CommentDeletedStore();
// 三條訂閱共用同一個 postId 與同一套 listen/unlisten/重連流程
const commentStores = [commentAddedStore, commentUpdatedStore, commentDeletedStore];

// 狀態管理
let subscriptionStatus = $state<'idle' | 'connecting' | 'connected' | 'error'>('idle');
let currentPostId = $state<string | null>(null);

// 重連機制：失敗後以 2s/4s/6s 遞增間隔重試，最多 3 次
const MAX_RECONNECT_ATTEMPTS = 3;
let reconnectAttempts = $state(0);
let reconnectTimer: ReturnType<typeof setTimeout> | null = null;

function scheduleReconnect(postId: string) {
  if (reconnectTimer || reconnectAttempts >= MAX_RECONNECT_ATTEMPTS) return;
  reconnectAttempts += 1;
  reconnectTimer = setTimeout(() => {
    reconnectTimer = null;
    if (currentPostId === postId) startSubscription(postId);
  }, 2000 * reconnectAttempts);
}

async function startSubscription(postId: string) {
  // Houdini 對相同變數重複 listen 會直接略過，重連前先 unlisten 重置其內部狀態
  await Promise.all(commentStores.map((store) => store.unlisten()));
  // await 期間文章已切換或元件已銷毀時放棄
  if (currentPostId !== postId) return;
  await Promise.all(commentStores.map((store) => store.listen({ postId })));
  if (currentPostId !== postId) return;
  // 錯誤時 listen 也可能正常 resolve（錯誤事後才走 store 的 errors 路徑），
  // 不能在這裡重置 reconnectAttempts，否則失敗的重連會不斷歸零、永遠達不到重試上限
  if (!reconnectTimer) subscriptionStatus = 'connected';
}

// 開始監聽（當 postId 變化時）
$effect(() => {
  if (!post?.id || currentPostId === String(post.id)) return;
  currentPostId = String(post.id);
  reconnectAttempts = 0;
  subscriptionStatus = 'connecting';
  startSubscription(currentPostId);
});

// 收到任何一條訂閱的資料都代表連線活著：重置計數並取消已排定的重連
function markSubscriptionConnected() {
  subscriptionStatus = 'connected';
  reconnectAttempts = 0;
  if (reconnectTimer) { clearTimeout(reconnectTimer); reconnectTimer = null; }
}

// 注意：Houdini 的錯誤欄位是 errors「陣列」（成功時為空陣列），沒有 value.error
function handleSubscriptionErrors(errors) {
  if (!errors?.length || errors === lastHandledErrors) return;
  lastHandledErrors = errors;
  subscriptionStatus = 'error';
  if (currentPostId) scheduleReconnect(currentPostId);  // 內部去重，三條同時報錯只排一次
}

// 監聽資料變化
onMount(() => {
  storeUnsubscribes = [
    commentAddedStore.subscribe((value) => {
      if (value.data?.commentAdded) {
        markSubscriptionConnected();
        handleNewComment({ commentAdded: value.data.commentAdded });
      }
      handleSubscriptionErrors(value.errors);
    }),
    commentUpdatedStore.subscribe((value) => {
      if (value.data?.commentUpdated) {
        markSubscriptionConnected();
        handleUpdatedComment(value.data.commentUpdated);   // 以 id 覆蓋 content / updatedAt
      }
      handleSubscriptionErrors(value.errors);
    }),
    commentDeletedStore.subscribe((value) => {
      if (value.data?.commentDeleted) {
        markSubscriptionConnected();
        handleDeletedComment(value.data.commentDeleted);   // 標記 isDeleted、套用伺服器的 totalComments
      }
      handleSubscriptionErrors(value.errors);
    })
  ];
});

// 清理
onDestroy(async () => {
  if (reconnectTimer) clearTimeout(reconnectTimer);
  currentPostId = null;  // 讓已排定的重連 timer 觸發時直接放棄
  storeUnsubscribes.forEach((unsubscribe) => unsubscribe());
  await Promise.all(commentStores.map((store) => store.unlisten()));
});
```

### 3. 與 mutation 的分工

自己的操作**不依賴 subscription 回填**：`handleAddComment` / `handleUpdateComment` / `handleDeleteComment` 在 mutation 成功後直接更新本地狀態，因此即使 WebSocket 斷線（被防火牆/代理阻擋等），畫面仍會立即反映。subscription 定位為「別人的操作」的即時管道；當訂閱把自己剛做的操作推回來時，三個 handler 都是冪等的：`handleNewComment` 以 id 去重，`handleUpdatedComment` 發現內容已相同就不動，`handleDeletedComment` 發現已標記且留言數一致就不動。

---

## 訂閱生命週期

```
┌─────────────────────────────────────────────────────────┐
│                    前端訂閱生命週期                       │
├─────────────────────────────────────────────────────────┤
│                                                         │
│  組件載入                                                │
│      │                                                  │
│      ▼                                                  │
│  ┌─────────────────┐                                    │
│  │ $effect 觸發     │  ← postId 變化時重新建立           │
│  │ store.listen()  │                                    │
│  └────────┬────────┘                                    │
│           │                                             │
│           ▼                                             │
│  ┌─────────────────┐                                    │
│  │ onMount         │                                    │
│  │ store.subscribe │  ← 監聽資料變化                     │
│  └────────┬────────┘                                    │
│           │                                             │
│           ▼                                             │
│  ┌─────────────────┐                                    │
│  │ 收到新評論       │  → handleNewComment()   + 顯示通知  │
│  │ 收到編輯事件     │  → handleUpdatedComment()          │
│  │ 收到刪除事件     │  → handleDeletedComment()          │
│  └────────┬────────┘                                    │
│           │                                             │
│           ▼                                             │
│  ┌─────────────────┐                                    │
│  │ onDestroy       │                                    │
│  │ store.unlisten  │  ← 清理 WebSocket 連線              │
│  └─────────────────┘                                    │
│                                                         │
└─────────────────────────────────────────────────────────┘
```

---

## 連線狀態指示器

前端實作了視覺化的連線狀態（參考 `+page.svelte:718-745`）：

| 狀態 | 顯示 |
|-----|------|
| `connecting` | 旋轉圖示 + "即時更新連線中..." |
| `connected` | 綠色脈衝圓點 + "即時更新已連線" |
| `error`（重連中） | 橘色旋轉圖示 + "重新連線中... (嘗試 N/3)" |
| `error`（重連耗盡） | 紅色圖示 + "即時更新暫時無法使用" |

### 斷線重連

連線失敗時會自動重連，最多 3 次，間隔 2s → 4s → 6s 遞增；只有**真正收到新資料**時才重置計數。實作上有三個陷阱要注意：

1. **錯誤欄位是 `errors` 陣列**（成功的訊息也會帶空陣列），`value.error` 這個欄位不存在，判斷時必須用 `value.errors?.length`。
2. **對相同變數重複呼叫 `listen()` 會被 Houdini 內部略過**（`variablesChanged` + session 比對），因此重連前必須先 `await unlisten()` 重置其內部狀態，否則重連是 no-op。
3. **`listen()` resolve 不代表連線成功**（失敗時錯誤事後才走 store 的 `errors` 路徑），因此重試計數不能在 resolve 時歸零，否則失敗的重連會不斷重置計數、永遠達不到重試上限；此外 `await` 期間文章可能已切換或元件已銷毀，續行前要再檢查 `currentPostId`。

---

## 相關檔案索引

```
backend/
├── app/graphql/
│   ├── subscriptions/
│   │   └── comment.py          # PostScopedEvent + 三個事件管理器 + CommentSubscription
│   ├── mutations/
│   │   └── comment.py          # add/update/delete 各自發布事件
│   └── schema.py               # 整合 Subscription 類

frontend/
├── src/lib/graphql/subscriptions/
│   ├── CommentAdded.gql        # 新增
│   ├── CommentUpdated.gql      # 編輯
│   └── CommentDeleted.gql      # 刪除
└── src/routes/posts/[slug]/
    └── +page.svelte            # 三條訂閱共用的生命週期管理（含斷線重連）
```

---

## commentUpdated / commentDeleted - 留言編輯與刪除

與 `commentAdded` 同樣以 `postId` 為主題、同樣在文章詳情頁訂閱，差別只在 payload 與前端處理方式。

```graphql
subscription CommentUpdated($postId: ID!) {
  commentUpdated(postId: $postId) {
    ...CommentInfo @mask_disable      # 完整留言，前端以 id 覆蓋 content / updatedAt
  }
}

subscription CommentDeleted($postId: ID!) {
  commentDeleted(postId: $postId) {
    commentId @Comment_delete         # Houdini：把這則留言從快取（與留言清單）移除
    postId
    totalComments                     # 伺服器計算的絕對值，前端不自行 -1
    post {                            # 文章的留言數隨事件寫進快取（非公開文章為 null）
      id
      totalComments
    }
  }
}
```

**設計重點**：
- `deleteComment` 不推送整個留言，只推 `CommentDeletedPayload { commentId, postId, totalComments, post }`；留言數由伺服器在刪除後重新計算，多個客戶端各自 `-1` 會因時序而不一致。`post` 只在文章公開時附上（事件會送給所有訂閱者）。
- `CommentService.delete_comment` 回傳被刪除的 `Comment`（而非 `bool`），mutation 才拿得到 `post_id` 來發布事件。
- 前端不自己改資料：三個訂閱文件用 Houdini 的清單操作把事件寫進快取（新增用 `...Post_Comments_insert`、編輯靠相同的 `id` 覆蓋、刪除用 `@Comment_delete`），畫面讀的是訂閱快取的 store，會自動更新。頁面的訂閱 handler 只處理資料以外的事：連線狀態、通知、編輯框（留言被刪除時關閉、被別處修改時帶入最新內容）。
- 刻意**不做** Like 的即時訂閱：讚數不是協作狀態、出現在 8 個頁面（列表頁做 per-post 訂閱不划算），且是最高頻的動作，價值低於成本。

---

## 其他 Subscription 實作

本專案還實作了以下 subscription，皆遵循相同的事件管理器模式：

### postPublished - 新文章發布事件（列表即時刷新）

```graphql
subscription PostPublished {
  postPublished {
    id
    title
    slug
    author { username }
  }
}
```

**檔案位置**：`backend/app/graphql/subscriptions/post.py`

**特點**：
- 公開訂閱（不需認證），任何人發文都會對所有連線廣播
- 前端不會為此事件彈出 toast 通知，只在文章列表頁與首頁顯示「有 N 篇新文章」提示條（`postFeed` store + `NewPostsBanner` 組件），點擊後重新載入列表
- toast 通知僅由 `followedUserPosted` 推送給該作者的追蹤者

### followedUserPosted - 追蹤用戶發文通知

```graphql
subscription FollowedUserPosted {
  followedUserPosted {
    id
    title
    slug
    excerpt
    author { username }
  }
}
```

**檔案位置**：`backend/app/graphql/subscriptions/followed_user_post.py`

**特點**：
- 需要認證：訂閱者身分取自 WebSocket 連線的 JWT（`connectionParams`），不接受客戶端指定，未登入會收到 `Authentication required` 錯誤
- 只會推送追蹤的作者發布的文章

### postDeleted - 文章刪除通知

```graphql
subscription PostDeleted {
  postDeleted
}
```

**檔案位置**：`backend/app/graphql/subscriptions/post_deleted.py`

**特點**：
- 需要認證：訂閱者身分取自 WebSocket 連線的 JWT（`connectionParams`），不接受客戶端指定
- 返回被刪除的文章 ID
- 用於即時更新 /following 頁面

### userStatusChanged - 用戶在線狀態訂閱 ⭐

即時追蹤用戶的在線/離線狀態，支援多分頁連線計數。

```graphql
subscription UserStatusChanged {
  userStatusChanged {
    userId
    username
    status
    timestamp
  }
}
```

**檔案位置**：`backend/app/graphql/subscriptions/user_status.py`

**特點**：
- 需要認證：`userId` 取自 WebSocket 連線的 JWT，`username` 由資料庫查出，皆不接受客戶端指定（防止偽造他人上線狀態）
- 連線計數器處理多分頁情境（同一用戶開多個分頁不會誤判離線）
- 前端全局訂閱（在 Layout 層級）
- UserCard 組件顯示綠色在線狀態指示器

**前端整合**：

| 檔案 | 職責 |
|-----|------|
| `frontend/src/lib/graphql/subscriptions/UserStatus.gql` | GraphQL subscription 定義 |
| `frontend/src/lib/stores/userStatus.svelte.ts` | 用戶狀態 store |
| `frontend/src/routes/+layout.svelte` | 全局訂閱管理 |
| `frontend/src/lib/components/UserCard.svelte` | 在線狀態指示器 UI |
| `frontend/src/lib/utils/subscriptionManager.svelte.ts` | 通用訂閱管理器 |

**初始狀態查詢**：

訂閱只會接收「變化」事件，新訂閱者需透過 query 取得當前狀態：

```graphql
query GetOnlineUsers {
  onlineUsers {
    userId
    username
  }
}
```

---

## 訂閱管理器 (subscriptionManager)

解決 `$effect`/`onMount` 競爭條件導致的重複初始化問題。

**使用方式**：

```typescript
import { createSubscriptionManager } from '$lib/utils/subscriptionManager.svelte';

const manager = createSubscriptionManager({
  name: 'UserStatus',
  // 回傳 null 表示不滿足啟動條件；身分由後端從 WebSocket 認證資訊判定
  getListenParams: () => auth.user ? {} : null,
  createStore: () => new UserStatusStore(),
  onData: (data) => handleStatusChange(data),
  requiresAuth: true
});

// 在 $effect 中初始化（自動防重複）
$effect(() => {
  if (auth.user) manager.init();
});

// 清理
onDestroy(() => manager.cleanup());
```

**核心功能**：
- 防重複初始化（`isInitialized` 狀態鎖）
- 統一生命週期管理（init → start → cleanup）
- 支援認證檢查（`requiresAuth`）

---

## WebSocket 與資料庫連線

HTTP 請求是「一個請求一個 session」，請求結束就把連線還給連線池。
WebSocket 不一樣：strawberry 的 context 在**連線建立時只產生一次**，之後這條連線上的每個查詢、
每個訂閱事件都共用它。如果 session 也跟著 context 活到斷線，會有三個問題：

| 問題 | 現象 |
|------|------|
| 占住連線池 | session 第一次查詢後就握著資料庫連線（`idle in transaction`）直到斷線。連線池只有 30 條（`pool_size=10` + `max_overflow=20`），30 個開著分頁的訪客就讓所有 HTTP 請求等到逾時 |
| 資料過期 | DataLoader 會快取結果，同一條連線收到的第二個事件拿到的是第一個事件時的資料（例如 `commentAdded` 的 `post.totalComments` 永遠不變） |
| 同時查詢失敗 | 事件裡同一層有多個要查資料庫的欄位時會同時送出查詢，session 還沒有連線就被 SQLAlchemy 拒絕，整個事件變成 `data: null` |

### 做法

```
app/graphql/stream_scope.py
├── StreamScope                         一個 WebSocket 操作目前使用的 session 與 DataLoader
└── ReleaseDatabaseAfterStreamResult    schema extension，每送出一筆結果就釋放
```

- WebSocket 上的每個操作（operation）有自己的 `StreamScope`，存在 `ContextVar` 裡。
  每個操作由各自的 asyncio task 執行，同一條連線上同時進行的訂閱不會拿到彼此的 session。
- session 與 DataLoader 在需要時才建立；`on_stream_result` 這個 hook 在**每一筆結果送出後**
  關閉 session（連線回到連線池）並丟掉 DataLoader，下一個事件重新建立。
- `GraphQLContext.db_session` 與 `.dataloaders` 會自動判斷：WebSocket 回傳目前 scope 的，HTTP 回傳請求的。
  resolver 不需要知道自己跑在哪一種連線上。
- `ConcurrentSafeAsyncSession`（`app/core/database.py`）在查詢前先排隊取得連線，解決同時查詢的問題。

### 訂閱開始時要查資料庫怎麼辦

訂閱的 resolver 是 async generator，第一個 `yield` 之前的程式在訂閱開始時執行，
之後就停在 `await queue.get()` 等事件，可能等上好幾個小時。
這段期間用 context 的 session 查資料庫，連線會一直握到**第一個事件送出**為止。

所以訂閱開始時的查詢要用獨立的 session，查完立刻歸還：

```python
# backend/app/core/auth.py
async def authenticate_subscriber(info: Info) -> User:
    user_id = info.context.user_id
    if user_id is None:
        raise Exception("Authentication required")

    async with info.context.session_factory() as db:   # 離開 with 就歸還連線
        user = await db.get(User, user_id)

    if user is None or not user.is_active:
        raise Exception("Authentication required")
    return user
```

對應的測試在 `backend/tests/graphql/test_websocket_database.py`：走真正的 WebSocket 連線，
直接數 PostgreSQL 上的連線數。

## 允許連線的來源（Origin）

瀏覽器的 WebSocket **不受 CORS 限制**，任何網站的頁面都能對你的後端開 WebSocket。
strawberry 因此預設拒絕跨來源的握手（回應 403），要明確列出允許的來源：

```python
# backend/app/main.py
graphql_app = GraphQLRouter(
    schema,
    ...
    allowed_origins=settings.CORS_ORIGINS,   # 和 HTTP 的 CORS 用同一份清單
)
```

前端（`localhost:5173`）和後端（`localhost:8000`）port 不同就算不同來源。
沒有設定的話，瀏覽器裡所有訂閱都連不上；而不帶 `Origin` header 的客戶端（測試、腳本）不受影響，
所以這種問題只有實際開瀏覽器才看得到。`test_websocket_auth.py` 的 `TestWebSocketOrigin` 特地帶上 `Origin` 來測。

## 身分是在連線時決定的

token 放在 `connectionParams`，只在 WebSocket **建立連線時**送出一次。之後才登入或登出，
已經建立的連線不會知道：

- 匿名開站後登入：`followedUserPosted`、`userStatusChanged` 沿用匿名連線，被後端拒絕
- A 登出後 B 登入：連線仍是 A 的身分

前端在登入者改變時重連（`frontend/src/client.ts`）：

```typescript
auth.onIdentityChange(() => {
    cache.reset()           // 快取裡有上一個人的資料
    wsClient?.terminate()   // 立刻斷線；graphql-ws 會用新的 token 重連並恢復進行中的訂閱
})
```

## ⚠️ 限制與擴展方案

### 目前實作的限制

本專案使用 **記憶體內的 asyncio.Queue** 管理訂閱者：

```python
class PostEvent:
    _subscribers: list[asyncio.Queue] = []  # ← 記憶體中的類別變數
```

**限制說明：**

| 限制 | 說明 |
|------|------|
| 記憶體儲存 | `_subscribers` 儲存在 Server 記憶體中 |
| 重啟清空 | 重啟 Server 後，所有訂閱狀態會清空 |
| 單行程限制 | **僅適用於單行程部署**（`uvicorn --workers N` 的多 worker 也是多行程，事件不會跨 worker 廣播，同樣需要下方的擴展方案） |

> **注意**：重啟 Server 時 WebSocket 連線本就會斷開，客戶端會自動重連並重新訂閱，因此單機情境下這不是問題。

> **記憶體管理**：`UserStatusEvent` 的 `_user_status` / `_user_info` / `_user_connections` 字典會在用戶完全斷線（連線數歸零）時清除該用戶的記錄，避免長時間運行下無上限累積。

### 多機部署問題

當使用多台 Server 負載均衡時，會發生訂閱隔離問題：

```
┌──────────────────────────────────────────────────────────┐
│                    負載均衡器                              │
└─────────────────┬────────────────────┬───────────────────┘
                  │                    │
                  ▼                    ▼
         ┌──────────────┐      ┌──────────────┐
         │   Server A   │      │   Server B   │
         │ _sub = [A]   │      │ _sub = [B]   │
         │ 用戶A 連這台  │      │ 用戶B 連這台  │
         └──────────────┘      └──────────────┘

問題：用戶A 發文時，PostEvent.publish() 只會通知 Server A 的訂閱者
     → 用戶B 收不到通知！
```

### 擴展方案

根據規模選擇適合的方案：

| 方案 | 適用場景 | 複雜度 | 說明 |
|------|---------|--------|------|
| **目前方式** | 單機部署、開發環境 | ⭐ 簡單 | 無需額外依賴 |
| **Redis Pub/Sub** | 多台 Server | ⭐⭐ 中等 | 輕量級，適合大多數場景 |
| **Kafka/RabbitMQ** | 大規模、高可用 | ⭐⭐⭐ 複雜 | 訊息持久化、重播能力 |

### Redis Pub/Sub 實作範例

若需要支援多機部署，可改用 Redis 作為訊息中介：

```python
# 概念範例（需安裝 redis 套件）
import aioredis

class PostEventRedis:
    """使用 Redis Pub/Sub 的事件管理器"""

    CHANNEL = "post_events"

    @classmethod
    async def publish_post(cls, post: PostType):
        """發布到 Redis Channel"""
        redis = await aioredis.from_url("redis://localhost")
        await redis.publish(cls.CHANNEL, post.json())
        await redis.close()

    @classmethod
    async def subscribe(cls) -> AsyncGenerator[PostType, None]:
        """訂閱 Redis Channel"""
        redis = await aioredis.from_url("redis://localhost")
        pubsub = redis.pubsub()
        await pubsub.subscribe(cls.CHANNEL)

        try:
            async for message in pubsub.listen():
                if message["type"] == "message":
                    post_data = json.loads(message["data"])
                    yield PostType(**post_data)
        finally:
            await pubsub.unsubscribe(cls.CHANNEL)
            await redis.close()
```

**Redis 方案優點：**

```
┌──────────────────────────────────────────────────────────┐
│                    負載均衡器                              │
└─────────────────┬────────────────────┬───────────────────┘
                  │                    │
                  ▼                    ▼
         ┌──────────────┐      ┌──────────────┐
         │   Server A   │      │   Server B   │
         │   用戶A      │      │   用戶B      │
         └───────┬──────┘      └───────┬──────┘
                 │                     │
                 └──────────┬──────────┘
                            ▼
                    ┌──────────────┐
                    │    Redis     │
                    │   Pub/Sub    │
                    └──────────────┘

用戶A 發文 → Redis 廣播 → 所有 Server 收到 → 所有用戶收到 ✅
```

### 選擇建議

```
你的使用情境是？

├── 開發/測試環境
│   └── ✅ 使用目前方式（記憶體 Queue）
│
├── 單機生產環境
│   └── ✅ 使用目前方式（記憶體 Queue）
│
├── 多機部署（2-10 台）
│   └── ✅ 使用 Redis Pub/Sub
│
└── 大規模部署（10+ 台）/ 需要訊息持久化
    └── ✅ 使用 Kafka 或 RabbitMQ
```

---

## 延伸閱讀

- [Strawberry GraphQL Subscriptions](https://strawberry.rocks/docs/general/subscriptions)
- [Houdini Subscriptions](https://houdinigraphql.com/guides/subscriptions)
- [Redis Pub/Sub 官方文檔](https://redis.io/docs/manual/pubsub/)
- [aioredis Python 套件](https://aioredis.readthedocs.io/)
