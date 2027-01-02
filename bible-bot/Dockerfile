FROM python:3.12-slim
WORKDIR /bot
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY codes.py lava.py bot.py ./
VOLUME /bot/data
CMD ["python", "bot.py"]
