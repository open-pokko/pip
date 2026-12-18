FROM python:3.13-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY *.py ./
COPY assets ./assets
RUN useradd -u 1000 pip && mkdir /data && chown pip /data
USER pip
ENV PIP_DATA=/data PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
CMD ["python", "main.py"]
