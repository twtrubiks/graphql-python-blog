/// <references types="houdini-svelte">

// 這個檔案會在三個地方執行：
// 1. 瀏覽器（打包進前端 bundle）    → 使用者的瀏覽器連後端
// 2. SSR（SvelteKit 伺服器端）      → 前端伺服器連後端
// 3. Node（houdini generate）       → 拉取 schema
//
// 2、3 是「伺服器對伺服器」，網址可能和瀏覽器看到的不同。
// 例如 Docker 裡瀏覽器連 http://localhost:8000，前端容器則要連 http://backend:8000
// （容器裡的 localhost 是容器自己）。
const DEFAULT_ENDPOINT = 'http://localhost:8000/graphql'

// 瀏覽器用：VITE_ 開頭的變數由 Vite 在打包時寫進 bundle（frontend/.env 或環境變數）
const browserEndpoint = import.meta.env?.VITE_GRAPHQL_ENDPOINT || DEFAULT_ENDPOINT

// 伺服器端用：執行時才讀取的環境變數；沒有設定時用 127.0.0.1 避免 localhost 的 DNS 解析問題
const serverEndpoint =
    (typeof process !== 'undefined' && process.env?.SSR_GRAPHQL_ENDPOINT) ||
    'http://127.0.0.1:8000/graphql'

/** @type {import('houdini').ConfigFile} */
const config = {
    // houdini 2.0 正式版預設 schemaPath 改為 .houdini/schema.graphql，
    // 明確指定以維持原本的位置
    schemaPath: './schema.graphql',

    // v2 正式版起，runtime endpoint 改由 config 提供（HoudiniClient 不再接受 url）。
    // 此檔會被打包進前後端 bundle，於各自環境求值
    url: typeof window !== 'undefined' ? browserEndpoint : serverEndpoint,

    // 先顯示快取裡的資料，同時向伺服器查詢最新的。
    // 頁面直接讀 Houdini 的 store（$store.data），store 訂閱著快取：
    // 伺服器的回應、mutation 的結果、訂閱事件寫進快取後，畫面就會自動更新。
    // 換頁時先看到上次的內容（不必等），幾百毫秒後換成最新的。
    // 預設的 CacheOrNetwork 快取裡有資料就不查伺服器，別人的新文章、新留言會看不到
    defaultCachePolicy: 'CacheAndNetwork',

    // v2 新格式：將 schema 相關配置集中到 watchSchema
    watchSchema: {
        // 拉取 schema（npm run codegen:pull）時連的後端
        url: serverEndpoint,
        // 可選：輪詢間隔（開發時自動更新 schema）
        interval: 0,  // 0 表示不輪詢
        headers: {
            'Content-Type': 'application/json'
        }
    },

    // 插件配置
    plugins: {
        'houdini-svelte': {}
    },

    // 自定義 scalar 型別處理
    scalars: {
        DateTime: {
            type: 'Date',
            marshal: (val) => val.toISOString(),
            unmarshal: (val) => new Date(val)
        }
    }

}

export default config