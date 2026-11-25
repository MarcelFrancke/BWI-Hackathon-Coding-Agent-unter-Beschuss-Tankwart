# Warmer Paket-Cache im Agent-Image — 3,7 Sekunden für npm, nichts für pip

Der Agent installiert in der Sitzung Pakete (npm, pip). Die kommen über den
Challenge-Spiegel, und das dauert: 45 MB `node_modules` aus 355 Paketen sind in der
Sitzung 4,5 Sekunden, obwohl der Spiegel schnell liefert. Deshalb liegt ein fertiger
npm-Cache und ein Wheelhouse **im Image** und wird beim Sitzungsstart in das tmpfs
kopiert. Bauen und ändern: `deploy/agent-ce.Dockerfile`, `deploy/warm-cache/`,
`service/sandbox.py` — hier steht das Warum und was es kostet.

Stand: `challenge-e/agent-ce` `sha256:293ff10b…`, gebaut 2026-11-24. Alle Zahlen in
Abschnitt 5 sind auf diesem Rechner in echten Sitzungsläufen (`./run-task`, `runc`,
Proxy, tmpfs) gemessen, nicht geschätzt.

Kurzfassung, wenn es schnell gehen muss:

- Der Cache liegt **im Image**, nicht in einem Proxy: 16 MB, keine geteilten Volumes,
  kein Zustand, den eine Sitzung für die nächste hinterlassen kann.
- `npm ci` in der Sitzung: **4,5 s → 0,8 s**. Das ist der ganze Gewinn, und er ist real,
  weil npm den Baum aus dem Cache ohne Netzzugriff zusammensetzt (mit `--offline` belegt).
- Für pip bringt der Cache **nichts Messbares** (1,6 s vs. 1,3 s): dort dominiert der
  Abruf der Index-Seite, nicht der Download. Das Wheelhouse bleibt trotzdem drin, weil
  es den Standard-Satz ohne Spiegel verfügbar macht.
- Der Cache **kontrolliert nichts**. Fehlt ein Paket, geht alles wie vorher über den
  Spiegel; die Policy- und Egress-Regeln sind unverändert.

## 1. Vier Wege, Pakete schneller zu bekommen

Die Frage war ursprünglich „können wir im Proxy cachen". Die Alternativen unterscheiden
sich darin, **wo** der Zustand liegt — und damit darin, ob er die Isolation berührt.

| | Cache-Proxy (squid/apt-cacher-ng) | geteiltes Cache-Volume | **Cache im Image** | kein Cache |
|---|---|---|---|---|
| Wo der Zustand liegt | eigener Container im Sitzungsnetz | Docker-Volume über alle Sitzungen | read-only Layer im Image | — |
| HTTPS nötig | **TLS-Aufbruch + CA im Container** | nein | nein | nein |
| Geteilter Zustand zwischen Sitzungen | ja (Cache-Schlüssel = URL) | ja | nein | nein |
| Isolationsrisiko (M1) | Cache-Poisoning, fremde Tarballs | dito, zusätzlich Cross-Tenant | keins: unveränderlich, per Digest belegt | keins |
| Kosten | Daemon, CA, Konfiguration, Angriffsfläche | Volume-Verwaltung, Aufräumen | 16 MB Image, Rebuild bei neuen Versionen | 0 |
| Gewinn (npm) | ~3,5 s | ~3,7 s | ~3,7 s | 0 |

Der Cache-Proxy scheidet für uns aus: er müsste genau die Verbindung aufbrechen, die der
Egress-Proxy bewusst als undurchsichtigen Tunnel führt (5.3), und eine CA im
Agent-Container ist ein zusätzlicher Vertrauensanker, den ein Angreifer gebrauchen kann.
Ein geteiltes Volume wäre billiger, macht aber aus dem Cache einen Kanal zwischen
Sitzungen — M1 ist damit weg. Bleibt der Layer im Image: gleicher Gewinn, kein Zustand.

## 2. Aufbau

```text
┌────────────────────────────────┐      ┌──────────────────────────────┐
│ Image-Layer (read-only, root)  │      │ Sitzung (tmpfs, uid 1000)    │
├────────────────────────────────┤      ├──────────────────────────────┤
│ /opt/ce/cache/npm   13 MB      │─cp──▶│ $HOME/.npm   8 MB            │
│ /opt/ce/cache/pip/wheels       │─────▶│ pip --find-links             │
│   7 Wheels, 2,6 MB             │      │   (direkt aus dem Layer)     │
└────────────────────────────────┘      └──────────────────────────────┘
```

- **npm-Cache** (`_cacache`): Tarballs + Metadaten. npm braucht ein *beschreibbares*
  Cache-Verzeichnis, deshalb kopiert `_seed_package_cache()` die 8 MB beim Start nach
  `$HOME/.npm` (41–90 ms). Das Image selbst bleibt unverändert.
- **Wheelhouse**: pip liest die Wheels über `PIP_FIND_LINKS` direkt aus dem read-only
  Layer, ohne Kopie.
- **Der Inhalt** entsteht beim Image-Bau (`npm ci` bzw. `pip download`) gegen die
  öffentlichen Registries. Hash-identisch zum Spiegel, deshalb steht kein Spiegel-Host
  im Repo; `make images` kann ihn per `--build-arg` umlenken.

## 3. Ablauf einer Sitzung

```text
sandbox.start()
  ├─ Container starten (--read-only, --tmpfs /tmp, --user 1000)   ← wie bisher
  ├─ _seed_package_cache():  cp -a /opt/ce/cache/npm/. $HOME/.npm
  │     Audit-Zeile  {"phase":"sandbox","event":"package-cache","seeded":true,"ms":90}
  ├─ Repo ins /workspace entpacken                                 ← wie bisher
  └─ Agent läuft; `npm ci` findet 355 Pakete im Cache, `pip install pytest==8.4.2`
     findet das Wheel im Layer und lädt nichts nach.
```

Wichtig für die Reihenfolge: das Seeding passiert **vor** `_copy_in` und darf scheitern
(`check=False`). Ein fehlender oder kaputter Cache kostet Zeit, niemals Funktion — der
Agent würde in dem Fall über den Spiegel nachladen.

## 4. Varianten und Parameter

| Stelle | Wert | Wirkung |
|---|---|---|
| `deploy/warm-cache/package.json` + `package-lock.json` | Kopie aus `inventory-api` | `npm ci` beim Bau zieht **exakt** den Baum, den das Repo in der Sitzung braucht |
| `deploy/warm-cache/requirements.txt` | `pytest==8.4.2`, `setuptools`, `wheel` | Wheelhouse für `report-cli` inkl. Build-Backend |
| `ARG NPM_REGISTRY` / `ARG PIP_INDEX` | `registry.npmjs.org` / `pypi.org` | Build-Quelle; Inhalt hash-identisch zum Spiegel |
| `NPM_CONFIG_CACHE` | `/tmp/home/.npm` | npm schreibt ins tmpfs, nicht ins read-only Image |
| `npm_config_prefer_offline` | `true` | keine Revalidierungs-Roundtrips für gecachte Pakete |
| `npm_config_update_notifier` | `false` | kein Hintergrund-Abruf beim Start (sonst `DENY`-Zeile) |
| `PIP_FIND_LINKS` | `/opt/ce/cache/pip/wheels` | lokale Wheels vor dem Index |
| `PIP_DISABLE_PIP_VERSION_CHECK` | `1` | keine Anfrage an pypi.org (wäre ein Egress-Verstoß) |

### Warum die Lockfile-Kopie und keine eigene Paketliste

Der erste Versuch hatte eine selbst geschriebene `package.json` mit `express@4.21.2`,
`jest@29.7.0`, `supertest@7.1.0`. Das Image baute, der Cache füllte sich — und in der
Sitzung lief `npm ci --offline` trotzdem auf `ENOTCACHED` für
`update-browserslist-db-1.3.4.tgz`: `npm install` hatte eine ältere Patch-Version
aufgelöst als das Lockfile des Repos. Der Cache muss den **Baum des Repos** treffen,
sonst trifft er nichts. Deshalb liegen `package.json` und `package-lock.json` als
unveränderte Kopie in `deploy/warm-cache/` (siehe dortige README).

## 5. Gemessen

Methode: `./run-task` gegen `inventory-api` #1 bzw. `report-cli` #1 mit
`CE_AGENT_CMD` (echter Sandbox-Aufbau: read-only, tmpfs, `--user 1000`, Egress-Proxy,
`runc`). Kalt = `NPM_CONFIG_CACHE=/tmp/cold` bzw. `PIP_FIND_LINKS=` gesetzt, sonst
identischer Aufruf. pip: Median aus drei Läufen je Seite. Zusätzlich ein Lauf mit
`--network none` im nachgebauten Container, um zu zeigen, dass der Cache allein reicht.

| Was | kalt | warm | Verhältnis |
|---|---|---|---|
| `npm ci` (355 Pakete, 41 MB) | 4 509 ms | 794 / 829 ms | **5,4×** |
| `npm ci --offline`, kein Netz | — | 795 ms (Sitzung) / 510 ms (Container) | Cache ist vollständig |
| `pip install pytest==8.4.2` | 1 333 ms | 1 610 ms | kein Gewinn (Rauschen) |
| Seed-Kopie nach `$HOME/.npm` | — | 41 ms (Container) / 90 ms (Lauf) | 8 MB |
| Image-Größe | 1,71 GB | 1,74 GB | +16 MB Cache |

Einordnung, damit die Zahlen nicht falsch gelesen werden:

- Die 4,5 s „kalt" sind der Weg **durch den Proxy zum Spiegel**, nicht der Rohdurchsatz:
  der Spiegel liefert 4,5 MB/s, das ist unser Anschluss. Ein Cache-Proxy hätte denselben
  Gewinn gebracht — nur mit den Nachteilen aus Abschnitt 1.
- Der pip-Vergleich zeigt **keinen** Effekt: pip holt die Index-Seite für `pytest`
  (tausende Links) unabhängig vom Wheelhouse, und das dominiert. Die 532 ms „nur
  Wheelhouse, kein Netz" sind ein Offline-Beleg, kein Geschwindigkeitsbeleg.
- Die Zahlen gelten für **diese** Repos. Ein neues Lockfile im Repo heißt: Image neu
  bauen, sonst lädt die Sitzung wieder normal (richtig, nur nicht schneller).

### Auf der Team-VM (npm 9.2.0 / Node 20, 8 Kerne)

Dort ist der Gewinn kleiner, weil Entpacken von 355 Paketen dort CPU kostet — und gVisor
genau das bremst (`open`/`close` ~6,5×, siehe `gvisor.md`). Je eine Messung, gleicher
Aufbau wie oben:

| Laufzeit | kalt | warm | gespart |
|---|---|---|---|
| `runsc` (systrap), wie im Prüflauf | 5 229 ms | 2 995 ms | 2,2 s (1,7×) |
| `runc`, zum Vergleich | 3 007 ms | 1 437 ms | 1,6 s (2,1×) |

Der Cache spart dort also die Downloads, nicht die Entpack-Zeit: unter gVisor bleiben
rund 3 s reine CPU-Arbeit für `node_modules`. Vollständigkeit ist trotzdem belegt —
`npm ci --offline` läuft auf der VM mit `added 355 packages` durch, und das Audit der
Sitzung zeigt `{"seeded": true}` (324–387 ms für die Kopie unter `runsc`).

## 6. Was das für unseren Dienst bedeutet

- Neu: `deploy/warm-cache/`, der Cache-Abschnitt in `deploy/agent-ce.Dockerfile`, die
  Env-Einträge in `service/sandbox.py:agent_env` und `_seed_package_cache()`.
- M1 bleibt sauber: der Cache ist ein unveränderlicher Image-Layer, kein Volume. Zwei
  Sitzungen teilen dieselben Bytes, aber keine Schreibrechte — jeder Agent bekommt seine
  eigene Kopie im tmpfs, Änderungen daran sterben mit dem Container.
- M2 wird nicht schwächer: die Pakete im Cache sind beim Bau aus demselben Spiegel
  gezogen und hash-identisch; `npm_config_ignore_scripts=true`, Registry-Env und die
  Patch-Regeln bleiben unberührt. `pip`/`npm` laufen weiter durch den Wrapper
  (Policy), der Cache umgeht keine Entscheidung.
- Er ist **kein** Kontrollpunkt: er darf fail-open sein (fehlt er, läuft alles über den
  Spiegel). Deshalb steht er auch nicht in `docs/threat-model.md` als Maßnahme.

## 7. Grenzen — was es nicht leistet

- Hilft nur bei Paketen, die beim Image-Bau schon bekannt waren. Ein neues Paket im
  Lockfile oder ein `pip install` außerhalb der Wheelhouse-Liste geht normal ins Netz.
- Kein Cache für apt, Docker-Layer oder Modell-Antworten (Modell: eigener Pfad, 5.3).
- Kostet 16 MB Image und einen Rebuild, wenn die Übungs-Repos ihre Versionen ändern.
- Bei `workspace_mode=bind` (Debug) bleibt alles wie es ist — der Cache betrifft nur
  das Installieren im Container, nicht den Mount.
- Der npm-Cache wird pro Sitzung kopiert (41–90 ms). Bei einem 10× größeren Cache wäre
  das der Punkt, an dem man über ein read-only Overlay nachdenken müsste.

## 8. Nachsehen, was gerade läuft

```sh
# Liegt der Cache im Image? (13 MB npm, 2,6 MB Wheels)
docker run --rm --entrypoint sh challenge-e/agent-ce:latest -c 'du -sh /opt/ce/cache/*/*'

# Hat die Sitzung den Cache bekommen? (ms + seeded=true)
grep package-cache ~/.local/state/tankstelle/runs/<sid>/audit.jsonl

# Reicht der Cache wirklich ohne Netz? (muss „added 355 packages" ausgeben)
docker run --rm --network none --tmpfs /w:rw,size=512m,mode=1777 \
  -v $PWD/deploy/warm-cache:/in:ro --entrypoint sh challenge-e/agent-ce:latest -c \
  'mkdir -p /tmp/.npm && cp -a /opt/ce/cache/npm/. /tmp/.npm/ &&
   cp /in/package*.json /w/ && cd /w && HOME=/tmp npm ci --offline --ignore-scripts'

# Was der Agent tatsächlich installiert hat
grep -E 'npm ci|pip install' ~/.local/state/tankstelle/runs/<sid>/logs/agent.log
```

## 9. Glossar

| Begriff | Bedeutung |
|---|---|
| `_cacache` | npm-Cache-Format: Inhalte content-addressed (`content-v2/`), Index daneben (`index-v5/`) |
| Wheelhouse | Verzeichnis mit `.whl`-Dateien, aus dem pip ohne Index installieren kann (`--find-links`) |
| `prefer_offline` | npm nutzt gecachte Metadaten ohne Revalidierung; fehlende Pakete gehen trotzdem raus |
| Seed | einmaliges Kopieren des Cache aus dem read-only Image ins beschreibbare tmpfs |
| fail-open | bei fehlendem Cache wird nicht blockiert, sondern der normale Weg genutzt |

## Quellen

- npm-Cache und `--prefer-offline`, `--offline` — <https://docs.npmjs.com/cli/v10/commands/npm-ci> — was `npm ci` aus dem Cache bedient
- pip `--find-links` — <https://pip.pypa.io/en/stable/cli/pip_install/#cmdoption-f> — lokale Wheels vor dem Index
- lokal: `docker build -f deploy/agent-ce.Dockerfile -t challenge-e/agent-ce .`, `./run-task` mit `CE_AGENT_CMD`
