# GraphQL Blog Frontend

使用 SvelteKit (Svelte 5) + TypeScript + Tailwind CSS + Houdini 建立的現代化部落格前端應用程式。

## 技術堆疊

- **SvelteKit** - 全端框架
- **Svelte 5** - 使用最新的 runes 語法 (`$state`, `$props`, `$effect`, `$derived`)
- **TypeScript 6** - 類型安全
- **Tailwind CSS 4** - 實用優先的 CSS 框架（CSS-first 設定）
- **Vite 8** - 快速的建置工具
- **Houdini v2.0.13** - GraphQL 客戶端（完整支援 Svelte 5）

## 快速開始

### 1. 安裝依賴
```bash
npm install
```

### 2. 啟動後端服務
```bash
cd ../backend
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

### 3. 生成 GraphQL 型別
```bash
npm run codegen
```

`schema.graphql` 已納入版控，這一步不需要後端在執行。後端的 schema 有變動時，用
`cd ../backend && python3 ../scripts/export-schema.py` 重新匯出。

### 環境變數

設定在 `.env`：

| 變數 | 用途 | 預設 |
|------|------|------|
| `VITE_GRAPHQL_ENDPOINT` | 瀏覽器連後端的網址 | `http://localhost:8000/graphql` |
| `VITE_WS_ENDPOINT` | 訂閱（WebSocket）的網址，不設定時由上面的網址推得 | `ws://localhost:8000/graphql` |
| `SSR_GRAPHQL_ENDPOINT` | 前端伺服器（SSR、`codegen:pull`）連後端的網址 | `http://127.0.0.1:8000/graphql` |

- `VITE_` 開頭的變數由 Vite 在啟動／打包時寫進前端程式，改完要重啟 dev server。
- `SSR_GRAPHQL_ENDPOINT` 是執行時的環境變數，不寫在 `.env`。瀏覽器和前端伺服器連後端的網址可能不同，
  例如 Docker 裡瀏覽器用 `localhost:8000`、前端容器用 `backend:8000`。
- `PUBLIC_` 開頭的變數（`PUBLIC_APP_NAME` 等）由 SvelteKit 的 `$env/static/public` 提供。

### 4. 啟動開發伺服器
```bash
npm run dev
```
應用程式將在 http://localhost:5173 啟動

## Svelte 5 新特性

本專案使用 Svelte 5 的新語法特性：

### Runes
- `$state()` - 響應式狀態管理
- `$props()` - 元件屬性定義
- `$effect()` - 副作用處理
- `$derived()` - 衍生狀態

### Snippets
使用 `{@render children()}` 取代傳統的 slots

### 事件處理
使用 `onclick` 取代 `on:click`

## 專案結構

```
frontend/
├── src/
│   ├── routes/           # SvelteKit 路由（文章、用戶、搜尋等頁面）
│   ├── lib/
│   │   ├── components/   # 可重用元件（PostCard, UserCard 等）
│   │   ├── graphql/      # GraphQL 操作定義
│   │   │   ├── fragments/    # 可重用欄位片段
│   │   │   ├── queries/      # 查詢操作
│   │   │   ├── mutations/    # 變更操作
│   │   │   └── subscriptions/ # 訂閱操作
│   │   ├── stores/       # Svelte stores（auth, notifications）
│   │   └── utils/        # 工具函數
│   ├── client.ts         # Houdini GraphQL 客戶端設置
│   ├── app.html          # HTML 模板
│   └── app.css           # 全域樣式（Tailwind）
├── houdini.config.js     # Houdini 配置
├── svelte.config.js      # SvelteKit 配置
└── tailwind.config.js    # Tailwind 配置
```

## GraphQL 整合 (Houdini)

### 為什麼選擇 Houdini？

#### 🚀 獨特優勢
- **編譯時優化**：所有 GraphQL 操作在構建時處理，運行時零開銷
- **SvelteKit 原生整合**：專為 SvelteKit 設計，完美支援 SSR/CSR/SSG
- **零配置體驗**：開箱即用的快取、分頁、樂觀更新
- **檔案系統路由**：GraphQL 檔案自動與 SvelteKit 路由關聯
- **極小的 Bundle Size**：相比 Apollo Client 減少 70% 的打包體積

#### 📊 與其他方案比較

| 特性 | Houdini | Apollo Client | URQL | 手寫 Fetch |
|------|---------|---------------|------|------------|
| Bundle Size | ~15KB | ~50KB | ~25KB | 0KB |
| TypeScript 支援 | 自動生成* | 需要 codegen** | 需要 codegen** | 手動 |
| SvelteKit 整合 | 原生 | 需要配置 | 部分支援 | 手動 |
| 快取管理 | 自動 | 手動配置 | 手動配置 | 無 |
| SSR 支援 | 完美 | 複雜 | 可用 | 手動 |
| 學習曲線 | 低 | 高 | 中 | 低 |

> **\* Houdini 自動生成**：生成完整的客戶端程式碼（包含類型、快取邏輯、錯誤處理等）

> **\*\* Apollo/URQL codegen**：只生成 TypeScript 類型定義，其他功能需手動實作

#### 💡 開發體驗
- **即時型別生成**：修改 `.gql` 檔案立即獲得 TypeScript 型別
- **Svelte 5 完美配合**：與 runes 系統無縫整合
- **優秀的錯誤提示**：編譯時捕獲 GraphQL 錯誤
- **智慧快取更新**：自動更新相關查詢的快取

### 主要功能
- ✅ 自動 TypeScript 型別生成
- ✅ GraphQL 查詢、變更和訂閱支援
- ✅ JWT 認證整合
- ✅ Svelte 5 語法支援 (runes)
- ✅ 自動快取管理
- ✅ WebSocket 即時訂閱
- ✅ 樂觀更新支援
- ✅ 離線快取持久化

### GraphQL 操作與 .gql 檔案

#### 什麼是 .gql 檔案？
`.gql` 是 GraphQL Query Language 檔案，用來存放 GraphQL 的查詢、變更和訂閱操作。這些檔案讓你可以：
- 將 GraphQL 操作與程式碼分離
- 獲得更好的語法高亮和自動完成
- 重複使用相同的操作
- 更容易追蹤 API 變更

#### 專案檔案結構
```
src/lib/graphql/
├── fragments/      # 可重用欄位片段（AuthorBasic, PostCard 等）
├── queries/        # 查詢操作（GetPosts, GetMe, SearchContent 等）
├── mutations/      # 變更操作（Login, CreatePost, FollowUser 等）
└── subscriptions/  # 訂閱操作（CommentAdded, PostPublished 等）
```

#### .gql 檔案範例
```graphql
# GetPosts.gql
query GetPosts($page: Int!, $limit: Int) {
  posts(page: $page, limit: $limit) {
    edges {
      node {
        id
        title
        excerpt
        author { username }
      }
    }
    pageInfo {
      hasNextPage
    }
  }
}
```

### Houdini 開發工作流程

#### 1️⃣ 編寫 .gql 檔案
創建或修改 `.gql` 檔案定義你的 GraphQL 操作

#### 2️⃣ 執行程式碼生成
```bash
npm run codegen        # 單次生成
npm run codegen:watch  # 監聽模式（推薦開發時使用）
```

#### 3️⃣ Houdini 自動生成
- **TypeScript 類型**：`GetPostsQuery`, `GetPostsVariables`
- **載入函數**：`load_GetPosts()`
- **Store**：`GetPosts$result`
- **快取管理**：自動處理
- **錯誤狀態**：內建支援

#### 4️⃣ 在 Svelte 中使用
```svelte
<script lang="ts">
  import { load_GetPosts } from '$houdini'

  // 類型都是自動生成的！
  const { data, error, fetching } = await load_GetPosts({
    variables: { page: 1, limit: 10 }
  })
</script>
```

### 在元件中使用查詢 (Svelte 5)

本專案的頁面都用同一種寫法：**發出查詢，畫面直接讀 store**，不把結果複製到自己的變數。

```svelte
<script lang="ts">
  import { GetPostsStore } from '$houdini';

  const postsStore = new GetPostsStore();

  // 發出查詢（在瀏覽器執行；登入的 token 存在 localStorage，伺服器端拿不到）
  $effect(() => {
    postsStore.fetch({ variables: { page: 1, limit: 10 } });
  });

  // $postsStore 訂閱著 Houdini 的快取，快取一變這裡就跟著變
  let posts = $derived($postsStore.data?.posts.edges ?? []);
  // 快取裡已經有資料時不顯示骨架
  let isLoading = $derived($postsStore.fetching && !$postsStore.data);
</script>

{#each posts as { node: post } (post.id)}
  <h2>{post.title}</h2>
  <span>{post.isLiked ? '❤️' : '🤍'} {post.likesCount}</span>
{/each}
```

為什麼不寫成 `posts = (await store.fetch()).data`？因為那樣只拿到「當下的一份副本」，
之後快取更新了畫面不會跟著變，每個頁面都得在 mutation 之後自己改變數或重新查詢，
漏掉一個地方畫面就和資料不一致。

### 讓快取自動更新

Houdini 的快取是正規化的：每個物件以「型別:id」存一份，所有查詢共用。
mutation 或訂閱事件的回應只要帶著物件的 `id` 和新的欄位值，所有顯示它的頁面就一起更新。

| 情境 | 寫法 | 檔案 |
|------|------|------|
| 改某個物件的欄位（按讚、追蹤、編輯留言、發布） | 回應裡選出 `id` 和變動的欄位 | `LikePost.gql`、`FollowUser.gql` |
| 把新物件放進清單（新留言、追蹤的人發文） | 清單標 `@list`／`@paginate`，回應用 `...清單名_insert` | `AddComment.gql`、`FollowedUserPosted.gql` |
| 把物件從某個清單移除（草稿發布後離開草稿清單） | `...清單名_remove @when(...)` | `PublishPost.gql` |
| 物件被刪除（刪文章、刪留言） | 回傳 id 的欄位標 `@型別_delete` | `DeletePost.gql`、`DeleteComment.gql` |
| 載入更多（留言） | 欄位標 `@paginate`，呼叫 `store.loadNextPage()` | `GetPost.gql` |
| 按下去立刻有反應 | `mutate(variables, { optimisticResponse })`，失敗時自動還原 | `lib/utils/follow.ts`、文章頁的 `handleLike` |

```graphql
# 新留言放進文章的留言清單；清單掛在文章底下，用 @parentID 指出是哪一篇
mutation AddComment($postId: ID!, $content: String!) {
  addComment(postId: $postId, content: $content) {
    id
    ...Post_Comments_insert @parentID(value: $postId)
    post { id totalComments }   # 文章的留言數跟著更新，列表頁也是
  }
}
```

後端要配合的地方：回應必須帶回被異動的物件。所以 `unlikePost`／`unfollowUser` 回傳 `post`／`user`、
`deletePost`／`deleteComment` 回傳 `deletedId`，文章清單也補上了 `edges.cursor`
與 `pageInfo.startCursor`／`endCursor`（Houdini 對標了 `@list` 的 connection 固定會查這三個欄位）。

幾個要留意的地方：

- **頁數與總數不會自己變**：清單操作只增減清單裡的項目。「我的文章」「追蹤動態」在操作後
  會再用 `policy: 'NetworkOnly'` 查一次，補上總數並把下一頁的項目遞補上來。
- **被刪除的物件底下的資料讀不到**：`@型別_delete` 把整筆資料從快取移除，
  所以 `deleteComment` 的回應把 `deletedId` 和 `post` 放在同一層，而不是 `comment { post }`。
- **一般清單（非 connection）插入時不會去除重複**：留言還沒全部載入時，新留言先被放到清單尾端，
  之後載入的下一頁可能再包含它。文章頁顯示留言時用 id 去重並依時間排序（見 `comments` 的 `$derived`）。
- **只讀一次的資料**直接向伺服器要：編輯文章時把內容填進表單、確認登入狀態、在線名單，
  都用 `policy: 'NetworkOnly'`。

### 使用變更 (Mutations)

```svelte
<script lang="ts">
  import { graphql } from '$houdini';
  import { auth } from '$lib/stores/auth.svelte';

  const loginMutation = graphql(`
    mutation Login($email: String!, $password: String!) {
      login(email: $email, password: $password) {
        user { id username email }
        token
      }
    }
  `);

  async function handleLogin(email: string, password: string) {
    const result = await loginMutation.mutate({ email, password });

    if (result.data?.login) {
      await auth.login(result.data.login.user, result.data.login.token);
    }
  }
</script>
```

### 使用訂閱 (Subscriptions)

```svelte
<script lang="ts">
  import { graphql } from '$houdini';

  const commentSubscription = graphql(`
    subscription CommentAdded($postId: ID!) {
      commentAdded(postId: $postId) {
        id
        content
        author { username }
      }
    }
  `);

  // 訂閱會自動處理 WebSocket 連接
  $effect(() => {
    commentSubscription.listen({ postId: '1' });
  });
</script>
```

## 認證處理

認證 token 會自動從 localStorage 讀取並附加到每個請求的 Authorization header 中。

```typescript
// 登入後儲存 token
await auth.login(userData, token);

// 登出時清除 token
await auth.logout();

// 檢查認證狀態
if (auth.isAuthenticated) {
  // 已登入
}
```

## SSR/CSR 配置

預設啟用 SSR（伺服器端渲染）和 CSR（客戶端渲染）。可在 `+page.ts` 或 `+layout.ts` 中調整：

```typescript
export const ssr = true;  // 伺服器端渲染
export const csr = true;  // 客戶端渲染
export const prerender = false;  // 預渲染
```

## 開發指南

### 創建新頁面
在 `src/routes/` 下創建 `+page.svelte` 檔案

### 使用 Svelte 5 元件
```svelte
<script lang="ts">
  let { title, onclick } = $props<{
    title: string;
    onclick?: () => void;
  }>();

  let count = $state(0);
</script>

<button {onclick}>
  {title}: {count}
</button>
```

### 使用 Svelte 5 Store
```typescript
// auth.svelte.ts
let user = $state<User | null>(null);
let isAuthenticated = $derived(user !== null);
```

### 型別生成與 Codegen 詳解

#### 為什麼需要 npm run codegen？

雖然 Houdini 提供「自動生成」，但這個生成過程需要被觸發：

1. **讀取來源**：掃描所有 `.gql` 檔案和內嵌的 GraphQL 查詢
2. **連接後端**：從 GraphQL 後端拉取最新的 schema
3. **生成程式碼**：
   - TypeScript 類型定義
   - 客戶端執行程式碼
   - 快取管理邏輯
   - Store 和 載入函數
4. **輸出檔案**：生成到 `.houdini/` 和 `$houdini/` 目錄

#### Codegen 指令說明

```bash
# 基本生成：讀取 .gql 檔案並生成程式碼
npm run codegen

# 拉取 Schema：從後端更新 schema 並生成
npm run codegen:pull

# 監聽模式：檔案變更時自動重新生成（開發時推薦）
npm run codegen:watch
```

#### 何時需要執行 Codegen？

- ✅ 首次設置專案時
- ✅ 新增或修改 `.gql` 檔案後
- ✅ 後端 GraphQL Schema 更新後
- ✅ 更新 Houdini 版本後

#### Houdini vs 其他工具的 Codegen 差異

| 工具 | Codegen 生成內容 | 還需要手寫的部分 |
|------|-----------------|-----------------|
| **Houdini** | 類型 + 完整客戶端程式碼 | 幾乎不需要 |
| **Apollo** | 只有 TypeScript 類型 | 查詢執行、快取配置、錯誤處理 |
| **URQL** | 只有 TypeScript 類型 | 客戶端設置、快取策略 |
| **手寫** | 無 | 全部都要寫 |

## 可用腳本

- `npm run dev` - 啟動開發伺服器
- `npm run build` - 建置生產版本
- `npm run preview` - 預覽生產版本
- `npm run check` - 類型檢查
- `npm run lint` - ESLint 檢查
- `npm run format` - Prettier 格式化
- `npm run codegen` - 生成 GraphQL 型別
- `npm run codegen:pull` - 從執行中的後端拉取 schema（一般用 `scripts/export-schema.py` 匯出即可）
- `npm run codegen:watch` - 監聽 GraphQL 檔案變更

## 疑難排解

### 型別錯誤
如果遇到型別錯誤，請執行：
```bash
npm run codegen
```

### CORS 錯誤
檢查：
1. 後端服務是否正在運行
2. `.env` 中的端點設置是否正確
3. 後端 CORS 設定是否允許前端域名

### 認證問題
確認：
1. Token 是否正確儲存在 localStorage
2. 後端是否正確解析 Authorization header
3. Token 是否已過期

### Import 錯誤 - "$houdini" 模組找不到
如果遇到 `Failed to resolve import "$houdini"` 錯誤：

1. 確認 `vite.config.ts` 包含 Houdini 插件：
```typescript
import houdini from 'houdini/vite';
// ...
plugins: [tailwindcss(), houdini(), sveltekit()]
```

2. 重新執行 codegen：
```bash
npm run codegen
```

### Process is not defined 錯誤
`houdini.config.js` 會被打包進瀏覽器的程式，而瀏覽器沒有 `process`。
要讀 `process.env` 時先確認它存在（`typeof process !== 'undefined'`），
瀏覽器要用的設定則改用 `import.meta.env.VITE_*`。

### 訂閱連不上（WebSocket 握手 403）
後端只接受 `CORS_ORIGINS` 清單裡的來源連 WebSocket。前端不是跑在 `http://localhost:5173` 時，
要把實際的網址加進後端的 `CORS_ORIGINS`。

## 注意事項

- 使用 Svelte 5 最新語法
- TypeScript strict mode 已啟用
- Tailwind CSS 已配置自定義主題色彩
- 路徑別名已設定（$lib, $components, $stores, $utils）
- 環境變數使用 `VITE_` 前綴以在客戶端使用
- 預設快取策略是 `CacheAndNetwork`（`houdini.config.js` 的 `defaultCachePolicy`）：
  先顯示快取裡的內容，同時向伺服器查詢，回應到了自動換成最新的。
  Houdini 內建的預設值 `CacheOrNetwork` 快取裡有資料就不查伺服器，別人的新文章、新留言會看不到
- 資料查詢在瀏覽器執行（`$effect` 裡呼叫 `store.fetch()`），不是 SvelteKit 的 `load`：
  登入的 token 存在 `localStorage`，伺服器端渲染時拿不到，查出來會是未登入的結果
- 開發伺服器執行中不要另外跑 `npm run codegen` 或 `npm run build`：
  兩邊同時寫 `.houdini/`，曾經出現產生出來的程式碼不一致（分頁的 store 少了 `loadNextPage`）。
  遇到時停掉其中一邊，重新執行 `npm run codegen` 或重啟開發伺服器
- 登入、登出時會清空 Houdini 快取並重連 WebSocket（`client.ts` 的 `auth.onIdentityChange`）：
  快取裡有上一個人的資料，WebSocket 的身分則是在連線時就決定了

## 相關文檔

- [Houdini 官方文檔](https://houdinigraphql.com/)
- [Svelte 5 文檔](https://svelte.dev/)
- [SvelteKit 文檔](https://kit.svelte.dev/)
- [GraphQL 文檔](https://graphql.org/)
- [Tailwind CSS 文檔](https://tailwindcss.com/)