FROM golang:1.24@sha256:d2d2bc1c84f7e60d7d2438a3836ae7d0c847f4888464e7ec9ba3a1339a1ee804 AS edge
COPY gateway.go /
RUN CGO_ENABLED=0 go build -o /gateway /gateway.go
FROM rust:1.85-bookworm@sha256:e51d0265072d2d9d5d320f6a44dde6b9ef13653b035098febd68cce8fa7c0bc4 AS rules
COPY engine.rs /
RUN rustc -O /engine.rs -o /engine
FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64
WORKDIR /app
COPY requirements.txt optional.txt ./
RUN pip install --no-cache-dir -r requirements.txt -r optional.txt
COPY --from=edge /gateway .
COPY --from=rules /engine .
COPY *.py ./
RUN rm -f test_*.py browser_check.py temporal_check.py broker_check.py
COPY web web
COPY lake lake
COPY start.sh .
RUN chown 10001 /app
USER 10001
ENV LISTEN=0.0.0.0:8080 MODE=deployed
EXPOSE 8080
CMD ["sh","start.sh"]
