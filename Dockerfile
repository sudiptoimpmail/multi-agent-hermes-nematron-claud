FROM python:3.12-slim
WORKDIR /app

RUN useradd -m agent
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
RUN mkdir -p /app/workspace && chown agent /app/workspace

USER agent

# Default question. Override:
#   docker compose run --rm agent python agent.py "Build a REST API for a blog"
CMD ["python", "agent.py"]