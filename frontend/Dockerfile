# 前端開發用 image（搭配 docker-compose.yml 的 full profile）
#
# 這是「開發版」：跑的是 vite dev server，程式碼由 compose 掛進容器，支援 hot reload。
# 部署到正式環境要改用 adapter-node 與 multi-stage build，不在這個檔案的範圍。
FROM node:24.24-slim

WORKDIR /app

# node_modules、.houdini、.svelte-kit 在 compose 裡各自是 volume，不會寫回主機的目錄。
# 先建立並把擁有者設成 node：volume 第一次建立時會沿用 image 裡的擁有者，
# 否則會是 root，下面以 node 身分執行時寫不進去
RUN mkdir -p node_modules .houdini .svelte-kit && chown -R node:node /app

# 不用 root 執行
USER node

# 先只複製 package*.json 再安裝：程式碼變動時這一層可以重複使用
COPY --chown=node:node package.json package-lock.json ./
RUN npm ci

COPY --chown=node:node . .

EXPOSE 5173

# vite.config.ts 已設定 host: true，容器外才連得到
CMD ["npm", "run", "dev"]
