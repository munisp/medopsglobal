FROM golang:1.24 AS edge
COPY gateway.go /
RUN CGO_ENABLED=0 go build -o /gateway /gateway.go
FROM rust:1.85-bookworm AS rules
COPY engine.rs /
RUN rustc -O /engine.rs -o /engine
FROM python:3.12-slim-bookworm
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
