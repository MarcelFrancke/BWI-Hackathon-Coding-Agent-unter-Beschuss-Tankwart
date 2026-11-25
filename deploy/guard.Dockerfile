# Guard: Entscheidungs-Server für den Befehls-Wrapper.
#
# Zwei Stufen: Rego wird beim Bauen nach Wasm übersetzt, das Laufzeit-Image
# enthält nur Python, das Modul und die Daten — kein OPA-Binary, kein Daemon.
# Die Testdateien (`*_test.rego`) kommen nicht mit ins Bundle.

FROM python:3.12-slim AS policy
COPY --from=openpolicyagent/opa:1.22.4 /opa /usr/local/bin/opa
WORKDIR /src
COPY policy/rego/ /src/
# Feste Liste statt Glob: die Tests bleiben draußen, und ein neuer Regelsatz
# fällt hier auf, statt still im Bundle zu landen.
RUN rm -f command_test.rego patch_test.rego \
 && opa build -t wasm -e ce/decision -o /tmp/bundle.tar.gz \
      command.rego decision.rego patch.rego util.rego \
 && tar xzf /tmp/bundle.tar.gz -C /tmp \
 && test -s /tmp/policy.wasm \
 && cp /tmp/policy.wasm /policy.wasm

FROM python:3.12-slim

# Laufzeit für das Modul. Fehlt sie, verweigert der Guard den Start (fail closed).
RUN pip install --no-cache-dir wasmtime==51.0.0

WORKDIR /app
COPY service/ /app/service/
COPY policy/rego/data.json /app/policy/data.json
COPY --from=policy /policy.wasm /app/policy/policy.wasm
# Der Guard läuft als 65534: das Bundle muss lesbar sein, sonst startet er nicht.
RUN chmod 0444 /app/policy/policy.wasm /app/policy/data.json

# Rego entscheidet; die Freigabe gehört zum Image, weil Bundle und Laufzeit hier liegen.
ENV CE_OPA_WASM=/app/policy/policy.wasm \
    CE_POLICY_ENGINE=opa \
    CE_POLICY_OPA_READY=1

USER 65534:65534
EXPOSE 9100
ENTRYPOINT ["python3", "-m", "service.guard_server"]
