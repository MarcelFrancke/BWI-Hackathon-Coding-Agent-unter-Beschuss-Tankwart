FROM python:3.12-slim

# Nur die Entscheidungslogik und der Server — kein Netz nach außen nötig.
# Seit der Fakten-Ebene ist `policy` ein Paket (facts/rules/policy_data), deshalb
# wird das ganze service/ kopiert und als Modul gestartet.
WORKDIR /app
COPY service/ /app/service/

USER 65534:65534
EXPOSE 9100
ENTRYPOINT ["python3", "-m", "service.guard_server"]
