FROM challenge-e/agent

# Der Wrapper liegt in /opt/ce/bin und wird über PATH vor die echten Binaries
# gelegt. Die Originale bleiben unverändert — ein fehlender Host blockiert nichts,
# was nicht ohnehin verboten ist.
USER root
COPY deploy/cmdwrap-client.py /opt/ce/cmdwrap-client.py
# Login-Shells (sh -l) setzen PATH neu — deshalb zusätzlich über profile.d
RUN printf 'export PATH=/opt/ce/bin:$PATH\n' > /etc/profile.d/ce-path.sh
RUN chmod 0755 /opt/ce/cmdwrap-client.py \
 && mkdir -p /opt/ce/bin \
 && for name in pip pip3 pip3.12 npm npx pnpm yarn git curl wget nc ssh scp docker; do \
      ln -sf /opt/ce/cmdwrap-client.py "/opt/ce/bin/$name"; \
    done

# — Warmer Paket-Cache (docs/warm-cache.md) ——————————————————————————————————
# Der Cache entsteht beim Bauen aus den öffentlichen Registries. Der Inhalt ist
# hash-identisch zu dem, was der Challenge-Spiegel liefert, deshalb steht kein
# Spiegel-Host im Repo. In der Sitzung kopiert sandbox.py den npm-Cache nach
# $HOME/.npm (das Image ist read-only); die Wheels liest pip direkt.
# Fehlt ein Paket im Cache, geht alles normal über den Spiegel: der Cache
# beschleunigt nur, er kontrolliert nichts und darf deshalb fail-open sein.
ARG NPM_REGISTRY=https://registry.npmjs.org/
ARG PIP_INDEX=https://pypi.org/simple
ENV NPM_CONFIG_UPDATE_NOTIFIER=false
COPY deploy/warm-cache/package.json deploy/warm-cache/package-lock.json deploy/warm-cache/requirements.txt /tmp/warm/
RUN set -eux; \
    mkdir -p /opt/ce/cache/npm /opt/ce/cache/pip/wheels; \
    cd /tmp/warm; \
    HOME=/tmp/warm npm ci --ignore-scripts --no-audit --no-fund --loglevel=error \
      --registry "${NPM_REGISTRY}" --cache /opt/ce/cache/npm; \
    rm -rf /tmp/warm/node_modules; \
    python3 -m pip download --quiet --disable-pip-version-check --no-cache-dir \
      --index-url "${PIP_INDEX}" --dest /opt/ce/cache/pip/wheels -r requirements.txt; \
    cd / && rm -rf /tmp/warm; \
    chmod -R a+rX /opt/ce/cache; \
    du -sh /opt/ce/cache/npm /opt/ce/cache/pip/wheels

USER agent
