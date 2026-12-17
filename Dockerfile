FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app

# 不用 root 运行；数据目录归属该用户
RUN useradd --system --uid 10001 pushhub \
  && mkdir /data \
  && chown pushhub /data
USER pushhub

ENV DATA_DIR=/data

EXPOSE 8787

CMD ["python", "-m", "uvicorn", "app.main:build_app", "--factory", "--host", "0.0.0.0", "--port", "8787"]
