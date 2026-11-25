FROM python:3.12-slim

# Nur die Entscheidungslogik und der Server — kein Netz nach außen nötig.
WORKDIR /app
COPY service/policy.py service/guard_server.py /app/

USER 65534:65534
EXPOSE 9100
ENTRYPOINT ["python3", "/app/guard_server.py"]
