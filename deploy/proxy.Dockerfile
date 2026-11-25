FROM python:3.12-slim

# stdlib only, kein pip install nötig; niemand (65534) läuft ohne Rechte
WORKDIR /app
COPY service/egress_proxy.py /app/egress_proxy.py

USER 65534:65534
EXPOSE 8080
ENTRYPOINT ["python3", "/app/egress_proxy.py"]
