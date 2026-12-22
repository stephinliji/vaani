FROM python:3.13-slim
WORKDIR /app
RUN useradd --create-home vaani
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY vaani vaani
COPY web web
COPY data data
USER vaani
