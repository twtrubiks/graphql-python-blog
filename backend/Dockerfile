# 後端開發用 image（搭配 docker-compose.yml 的 full profile）
#
# 這是「開發版」：程式碼由 compose 掛進容器，改檔案會自動重新載入。
# 部署到正式環境還需要另外處理密鑰、DEBUG=False、HTTPS 等，不在這個檔案的範圍。
FROM python:3.13-slim

# PYTHONDONTWRITEBYTECODE：不產生 __pycache__（程式碼目錄是從主機掛進來的，避免留下 root 擁有的檔案）
# PYTHONUNBUFFERED：log 立刻輸出，docker compose logs 才看得到即時訊息
# PYTHONPATH：讓 /scripts 底下的腳本（seed-data.py）也找得到 app 套件
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app

WORKDIR /app

# 先只複製 requirements 再安裝：程式碼變動時這一層可以重複使用，不必每次重裝套件
COPY requirements.txt requirements-test.txt ./
RUN pip install --no-cache-dir -r requirements.txt -r requirements-test.txt

COPY . .

EXPOSE 8000

# --reload：程式碼變動時自動重啟
# 只能跑一個 worker：訂閱事件存在單一程序的記憶體裡，多個 worker 之間收不到彼此的事件
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--reload"]
