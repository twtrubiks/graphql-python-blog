/**
 * GraphQL 客戶端配置 - Houdini + SvelteKit 整合
 *
 * Houdini 是一個強大的 GraphQL 客戶端，專為 SvelteKit 設計：
 * - 編譯時優化：在構建時生成最優的查詢代碼
 * - 自動型別生成：從 GraphQL Schema 生成 TypeScript 類型
 * - 智能快取：自動管理查詢結果快取
 * - 深度整合：與 SvelteKit 的路由和 SSR 完美配合
 *
 * 本檔案處理：
 * 1. HTTP 請求配置（Query/Mutation）
 * 2. WebSocket 連線（Subscription）
 * 3. 認證 Token 管理
 * 4. 錯誤處理和重試邏輯
 */

import { HoudiniClient, subscription, cache } from '$houdini'
import { browser } from '$app/environment'
import { createClient } from 'graphql-ws'
import { auth } from '$lib/stores/auth.svelte'
import { notifications } from '$lib/stores/notifications.svelte'

// 取得有效 token 的函數
function getToken(): string | null {
    if (!browser) return null
    // 使用 auth.validToken 自動檢查過期並刷新
    return auth.validToken
}

/**
 * WebSocket 客戶端配置 - 用於 GraphQL Subscriptions
 *
 * Subscription 允許客戶端訂閱服務器的即時更新：
 * - 新評論通知
 * - 文章發布提醒
 * - 用戶狀態變更
 */
let wsClient: ReturnType<typeof createClient> | null = null

if (browser) {
    // WebSocket 網址：
    // 1. 有設定 VITE_WS_ENDPOINT 就用它
    // 2. 否則由 GraphQL endpoint 推得（http → ws、https → wss），只設定一個變數兩邊就會一致
    const httpEndpoint = import.meta.env.VITE_GRAPHQL_ENDPOINT || 'http://localhost:8000/graphql'
    const wsUrl = import.meta.env.VITE_WS_ENDPOINT || httpEndpoint.replace(/^http/, 'ws')

    wsClient = createClient({
        url: wsUrl,
        // 連線參數：每次連線時提供認證 token
        connectionParams: () => {
            const token = getToken()
            return token ? { Authorization: `Bearer ${token}` } : {}
        },
        // 自動重連策略：網路不穩定時自動恢復連線
        shouldRetry: () => true,
        retryAttempts: 5,
        retryWait: async (retries) => {
            // 指數退避算法：避免過度重試造成服務器壓力
            // 重試間隔：1s, 2s, 4s, 8s, 16s
            const delay = Math.min(1000 * Math.pow(2, retries), 16000)
            await new Promise(resolve => setTimeout(resolve, delay))
        },
        // 連線生命週期回調：用於偵錯和狀態管理
        on: {
            connected: () => console.log('[WS] Connected to GraphQL WebSocket'),
            error: (error) => console.error('[WS] Connection error:', error),
            closed: () => console.log('[WS] Connection closed'),
            connecting: () => console.log('[WS] Connecting...')
        }
    })
}

// 登入者改變時（登入、登出）：
// - 清掉 Houdini 快取：否則下一個登入的人會看到上一個人的草稿清單，
//   匿名時看過的文章登入後 isLiked、isFollowedByMe 仍是 false
// - 重連 WebSocket：身分在連線建立時（connectionParams）就決定了。
//   匿名時建立的連線在登入後仍是匿名，需要登入的訂閱會被拒絕；A 登出後 B 登入則會沿用 A 的身分。
//   terminate() 會立刻斷線，graphql-ws 接著用新的 token 重連並恢復進行中的訂閱
if (browser) {
    auth.onIdentityChange(() => {
        cache.reset()
        wsClient?.terminate()
    })
}

// 後端對「需要登入」的回應（app/graphql/permissions.py、app/core/auth.py 與各 mutation）
function isAuthenticationError(message: string | undefined): boolean {
    return !!message && (message === 'Authentication required' || message.startsWith('需要登入'))
}

// v2 簡化的客戶端配置
// 注意：v2 正式版起 endpoint 不再傳給 HoudiniClient，改由 houdini.config.js 的 url 提供
export default new HoudiniClient({
    // v2: fetchParams 現在直接返回 RequestInit
    fetchParams() {
        const token = getToken()
        return {
            headers: {
                'Content-Type': 'application/json',
                ...(token ? { Authorization: `Bearer ${token}` } : {})
            },
            // 只在瀏覽器端使用 credentials
            ...(browser ? { credentials: 'include' as RequestCredentials } : {})
        }
    },

    // 錯誤處理
    throwOnError: {
        operations: ['all'],
        // houdini 會直接 throw 這裡的回傳值（不是「要不要拋出」的布林值），
        // 回傳帶有後端訊息的 Error，頁面 catch 到後才能用 err.message / extractHoudiniError 顯示原因
        error: (errors: any, ctx: any) => {
            const requestError = new Error(errors[0]?.message || 'GraphQL request failed');
            if (!browser) return requestError;

            // 前端認為已登入、後端卻說需要登入：token 已失效（過期、帳號被停用或刪除）。
            // 不處理的話畫面會一直停在「已登入」，每個操作都失敗。
            // 未登入時收到同樣的錯誤是正常情況（例如訪客按讚），交給頁面自己顯示
            const hasAuthError = auth.isAuthenticated &&
                errors.some((error: any) => isAuthenticationError(error.message));

            if (hasAuthError) {
                console.log('[Client] Authentication error detected, logging out');
                notifications.error('登入已失效，請重新登入');
                auth.logout('/login');
            }

            return requestError;
        }
    },

    // 配置 subscription 插件
    plugins: browser && wsClient ? [
        subscription(() => wsClient!)
    ] : []
})