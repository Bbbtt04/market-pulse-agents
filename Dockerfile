FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY pyproject.toml README.md ./
COPY market_pulse_agents ./market_pulse_agents

RUN pip install --no-cache-dir .

EXPOSE 8000

CMD ["uvicorn", "market_pulse_agents.main:app", "--host", "0.0.0.0", "--port", "8000"]
