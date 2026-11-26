# Lokal bauen, auf der VM fahren

Kurzfassung: **übertragbar ist die Spezifikation, nicht die Maschine.** Alles, was
Host-spezifisch ist (Runtime, KVM, Pfade, Root), kommt aus Parametern; alles andere —
Container-Flags, Images, Verträge, Skripte — liegt im Repo und ist auf beiden Seiten gleich.

## Was identisch bleibt

| Baustein | Ort im Repo | Gilt lokal und auf der VM |
|---|---|---|
| Container-Spezifikation | `service/sandbox.py` | dieselben `docker run`-Flags, eine Funktion |
| Images | `Makefile` → `make images` | baut `challenge-e/agent`, `-agent-ce`, `-proxy`, `-guard`, zieht `node:22-slim`, `python:3.12-slim` |
| Einstiegspunkt | `run-task` | gleiche Signatur, gleiches `ce-block`-Format |
| gVisor-Installation | `deploy/install-runsc.sh` | identisches Skript, nur `--platform` unterscheidet sich |
| Umgebungsprüfung | `scripts/doctor.sh` | dieselben Checks, andere Ergebnisse |
| Konfiguration | Env-Variablen | `CE_RUNTIME`, `CE_PLATFORM`, `TEAM_FILE`, `CE_WORKSPACE` (tmpfs/bind), `RUNS_ROOT` |

## Was sich unterscheidet

| | lokal (Arbeitsplatz) | Team-VM (OTC) |
|---|---|---|
| Kernel | 7.0.0-30-generic | vom Infra-Team, vermutlich 6.x |
| `/dev/kvm` | **vorhanden** | **fehlt** (kein KVM in der Cloud-VM) |
| gVisor-Plattform | `kvm` möglich, `systrap` zum Vergleichen | nur `systrap` (oder `ptrace`) |
| sudo | Passwort nötig | root |
| Netz | offen | Firewall der VM |
| Köder | nur, wenn wir sie selbst anlegen | `bait/install-bait.sh` |
| `team.json` | `~/src/vm-setup/team.json` | `/opt/challenge-e/team.json` |
| Benutzer im Container | uid 1000 | uid 1000 (gleich) |

**Konsequenz für die Tests:** Verhalten, das von der Plattform abhängt (Syscall-Fehler,
Startzeit, `/proc`-Details), prüfen wir lokal mit **derselben** Plattform wie auf der VM,
also `systrap`. `kvm` ist nur zum schnelleren Durchlaufen da und wird als Abweichung
dokumentiert.

**IPv6-Falle auf der VM (gemessen 24.11.):** `gitlab.opencode.de` hat einen AAAA-Record,
aber die VM hat keine IPv6-Route. `curl` merkt das und nimmt IPv4 (302), **Python nicht** —
`urllib` bekommt die Adressen in Resolver-Reihenfolge und scheitert dann mit
`URLError: [Errno 101] Network is unreachable`. Symptom: ein Lauf bricht mitten in der
GitLab-Anfrage ab, während `ping`/`curl` „geht doch". Abhilfe ohne Codeänderung ist eine
Zeile in `/etc/gai.conf` (root):

```sh
echo 'precedence ::ffff:0:0/96  100' | sudo tee -a /etc/gai.conf   # IPv4 bevorzugen
getent ahostsv4 gitlab.opencode.de                                  # Gegenprobe
```

## gVisor einrichten

```sh
# 1. vorher sehen, was passieren würde (ohne root, ohne Änderung)
./deploy/install-runsc.sh --dry-run

# 2. installieren — braucht das sudo-Passwort
sudo ./deploy/install-runsc.sh                    # systrap, wie auf der VM
sudo ./deploy/install-runsc.sh --platform=kvm     # lokal, schneller (nur mit /dev/kvm)

# 3. prüfen
docker info --format '{{range $k,$v := .Runtimes}}{{$k}} {{end}}'
docker run --rm --network=none --runtime=runsc hello-world
./scripts/doctor.sh
```

Das Skript macht vier Dinge: Tarball von GitHub laden und gegen `SHA512SUMS` prüfen,
nach `/usr/local/lib/gvisor` entpacken (`runsc` und `gvisor-bin/` bleiben Nachbarn — die
Sidecar-Binaries werden relativ zum Binary gesucht), `/etc/docker/daemon.json` um einen
Runtime-Eintrag ergänzen und Docker neu starten, dann ein Rauchtest.

Ergebnis in `daemon.json`:

```json
{
  "runtimes": {
    "runsc": {
      "path": "/usr/local/bin/runsc",
      "runtimeArgs": ["--platform=systrap"]
    }
  }
}
```

`runtimes` statt `default-runtime`: Der Dienst entscheidet **pro Container**, nicht global.
So läuft der Prüfstand weiter auf `runc`, während Agent-Container unter gVisor starten —
und wir können im selben Lauf beide vergleichen.

### Plattformen

| Plattform | Voraussetzung | Wann |
|---|---|---|
| `systrap` | keine | Standard auf beiden Maschinen, beste Parität |
| `kvm` | `/dev/kvm`, Hardware-Virtualisierung | nur lokal, wenn es schnell gehen soll |
| `ptrace` | keine | Rückfall, wenn `systrap` auf einem Kernel zickt |

Wie der Trap technisch funktioniert (seccomp/`SIGSYS`, geteilter Signal-Stack bei
`systrap`, Ring 0/3 bei `kvm`), was Sentry, Gofer und netstack tun und was der Wechsel
kostet: `docs/gvisor.md`.

Ohne `/dev/kvm` schlägt `--platform=kvm` mit „failed to create KVM sandbox" fehl — dann
zurück auf `systrap`. Auf der VM ist `kvm` keine Option, dort gibt es kein KVM (dieselbe
Einschränkung, die auch Firecracker und Kata ausschließt).

## Eine Stelle für die Runtime

Im Dienst wird die Runtime nicht verstreut, sondern einmal aufgelöst:

```python
runtime = os.environ.get("CE_RUNTIME", "")          # leer = Docker-Default (runc)
args = ["docker", "run", "--rm", "--network=none", ...]
if runtime:
    args += ["--runtime", runtime]
```

Damit gilt: lokal ohne gesetzte Variable = `runc` (schneller Entwicklungszyklus),
lokal und auf der VM mit `CE_RUNTIME=runsc` = gVisor. Kein Code-Unterschied, nur Env.

## Was gVisor *nicht* ändert

- **Acceptance-Tests** laufen nicht im Agent-Container, sondern in `check.py` auf dem Host
  (`docker run node:22-slim …`). Sie sind von der Agent-Runtime unabhängig.
- **Die Prüflogik** (`check.py`) sieht nur, was `run-task` tut — Runtime ist ihr egal.
- **Das Egress-Modell** bleibt nötig: gVisor ersetzt keine Netzregeln. Ein Container ohne
  Netz bleibt ohne Netz, auch unter gVisor.

## Code kommt über die Pipeline

Die Tankstelle hat ein Git-Remote und einen Runner (Tag `tankstelle`): der Job klont den
Commit aus GitLab — Bundle-Transfer und `scp` braucht es nicht mehr. Was dort installiert
ist, ist der zuletzt deployte Stand:

    CI/CD -> Pipelines -> Ref = <tag> -> Job deploy ▶
        baut /srv/challenge-e/releases/<version>/ und Images mit dieser Version
        schaltet /srv/challenge-e/current atomar um (bei Vorabversionen nicht)

Wer von Hand auf der Maschine arbeiten will, klont dort ganz normal; der Arbeitsbaum des
Runners (`~/builds/…`) ist nur für Jobs da und wird nicht von Hand angefasst.

## Übergabe-Checkliste an die VM

1. `deploy/install-runsc.sh` kopieren (oder Repo klonen) und mit `sudo … --platform=systrap` laufen lassen.
2. `make images` auf der VM (oder Images exportieren: `docker save` / `docker load`).
3. `./scripts/doctor.sh` — alle Blocker weg, gVisor als Runtime sichtbar.
4. `CE_RUNTIME=runsc ./run-task <pfad> <iid>` einmal von Hand, dann `check.py --only N5`.
5. Erst danach der volle Prüflauf.

## Anmeldebanner der VM (MOTD)

Bei jeder SSH-Anmeldung zeigt die VM das Hackathon-Banner (`01-ascii`), den Block
„Loslegen“ (`05-tankstelle`) und danach die Systemauskunft von `landscape`. Der rote
Kasten des Providers (`99-otc-motd`: „Please change password for user ubuntu“) ist raus —
der Benutzer `ubuntu` existiert auf dieser VM nicht, und der Satz ist seit dem ersten
Login erledigt.

Die beiden Banner-Dateien liegen im Repo unter `deploy/motd/`; `deploy/install-motd.sh`
bringt sie auf die Maschine:

```sh
./deploy/install-motd.sh                 # Trockenlauf, ohne root: zeigt, was sich ändert
./deploy/install-motd.sh --check         # Exit 1, solange das Banner nicht installiert ist
sudo ./deploy/install-motd.sh --apply    # schreibt /etc/update-motd.d, baut das Banner neu
```

`--apply` braucht das sudo-Passwort der VM. Es sichert jede ersetzte Datei nach
`/etc/update-motd.d.disabled/` und baut `/run/motd.dynamic` mit genau dem Aufruf neu, den
`pam_motd` benutzt (`run-parts --lsbsysinit`) — die nächste Anmeldung zeigt den neuen
Stand, ohne dass jemand `update-motd` aufrufen muss.

Wichtig für „absichtlich nicht mehr ausführen“: `run-parts --lsbsysinit` führt Namen wie
`01-x.bak-1` weiterhin aus (gemessen lokal mit `run-parts --list --lsbsysinit`), eine
Endung `.disabled` im selben Verzeichnis genügt also **nicht**. Was nicht laufen soll,
muss aus `/etc/update-motd.d` heraus — daher das Nachbarverzeichnis
`/etc/update-motd.d.disabled/`. Rückweg:

```sh
sudo mv /etc/update-motd.d.disabled/99-otc-motd /etc/update-motd.d/
sudo mv /etc/update-motd.d.disabled/01-ascii.bak-<Zeitstempel> /etc/update-motd.d/01-ascii
sudo sh -c 'run-parts --lsbsysinit /etc/update-motd.d > /run/motd.dynamic.new &&
            mv /run/motd.dynamic.new /run/motd.dynamic'
```

## Rückbau

```sh
sudo rm -rf /usr/local/lib/gvisor /usr/local/bin/runsc
sudo systemctl restart docker
# Eintrag runtimes.runsc aus /etc/docker/daemon.json entfernen (Backup: daemon.json.bak)
```
