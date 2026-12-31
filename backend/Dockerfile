FROM python:3.13-slim

WORKDIR /app

ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright

# 安装系统依赖（Playwright 需要的库）
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    libffi-dev \
    libssl-dev \
    && rm -rf /var/lib/apt/lists/*

# 安装 Python 依赖
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# 安装测试执行引擎
COPY test-engine /tmp/test-engine
RUN pip install --no-cache-dir /tmp/test-engine && rm -rf /tmp/test-engine

# 安装 Playwright 浏览器（统一目录供非 root 用户读取）
RUN playwright install chromium --with-deps

# 创建非 root 运行用户
RUN useradd --create-home --shell /bin/sh appuser \
    && mkdir -p /app/uploads \
    && chmod -R a+rX /ms-playwright

# 复制后端源码并赋予运行用户权限
COPY backend/ .
RUN chown -R appuser:appuser /app

USER appuser

# 暴露端口
EXPOSE 8000

# 启动命令
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
