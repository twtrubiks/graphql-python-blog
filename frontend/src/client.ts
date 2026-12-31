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

import { HoudiniClient, subscription } from '$houdini'
import { browser } from '$app/environment'
import { createClient } from 'graphql-ws'
import { auth } from '$lib/stores/auth.svelte'
import { notifications } from '$lib/stores/notifications.svelte'
import { goto } from '$app/navigation'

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

            // 檢查是否為認證錯誤
            const hasAuthError = errors.some((error: any) =>
                error.message?.includes('Unauthorized') ||
                error.message?.includes('Token expired') ||
                error.message?.includes('Invalid token') ||
                error.extensions?.code === 'UNAUTHENTICATED'
            );

            if (hasAuthError) {
                console.log('[Client] Authentication error detected, logging out');
                // 登出並重定向
                auth.logout();
                notifications.error('登入已過期，請重新登入');
                goto('/login');
            }

            return requestError;
        }
    },

    // 配置 subscription 插件
    plugins: browser && wsClient ? [
        subscription(() => wsClient!)
    ] : []
})