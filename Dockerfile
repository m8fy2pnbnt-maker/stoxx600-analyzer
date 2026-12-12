FROM python:3.12-slim

WORKDIR /app

COPY pyproject.toml README.md ./
COPY stoxx600 ./stoxx600
COPY data ./data

RUN pip install --no-cache-dir .

ENTRYPOINT ["stoxx600"]
CMD ["--help"]
