# gVisor, systrap und der Rest — wie die Sandbox unter der Haube läuft

Diese Datei erklärt das **Warum und Wie**: was gVisor ist, was ein „Sentry" tut, was
`systrap`, `kvm` und `ptrace` unterscheiden und wo die Kosten liegen. Die
Betriebsanleitung (installieren, registrieren, prüfen, zurückbauen) steht in
`local-vs-vm.md` — hier wird nichts doppelt beschrieben.

Stand: `runsc version release-20261116.0`, lokal als Docker-Runtime `runsc` mit
`--platform=systrap` registriert. Die Messwerte in Abschnitt 5 sind auf diesem Rechner
entstanden (`docker`, `--platform=systrap`), nicht aus der gVisor-Doku abgeschrieben.

Kurzfassung, wenn es schnell gehen muss:

- gVisor ist **kein Hypervisor**, sondern ein **nachgebauter Linux-Kernel im Userspace**
  (Sentry, in Go). Er beantwortet die Syscalls der App selbst.
- Ein Container unter `runsc` startet genauso schnell wie unter `runc`; teuer sind die
  **Syscalls** (gemessen 6–7× auf dem Arbeitsplatz, ~9× auf der VM).
- `systrap` ist seit 2023 die Standardplattform: `seccomp`+`SIGSYS` statt `ptrace`,
  funktioniert auch in VMs. `kvm` ist schneller, braucht aber `/dev/kvm`.
- Auf der Team-VM läuft gVisor genauso, nur mit `systrap` statt `kvm` — dort fehlt
  `/dev/kvm`. Lokal zum Vergleichen ebenfalls `systrap`.
- gVisor ersetzt **keine** Netzregeln, keine Patch-Prüfung, kein Audit.

## 1. Drei Wege, einen fremden Prozess einzusperren

Es gibt drei gängige Antworten auf „der Code ist nicht vertrauenswürdig", und sie
unterscheiden sich darin, **wer die Systemaufrufe des Programms beantwortet**:

| | VM (KVM, Firecracker) | Container (runc) | gVisor (runsc) |
|---|---|---|---|
| Syscalls beantwortet | echter Gast-Kernel im eigenen Ring | der **Host**-Kernel direkt | ein **nachgebauter Kernel im Userspace** (Sentry) |
| Hardware-Virtualisierung | ja, Pflicht | nein | nein (bei `systrap`/`ptrace`), ja bei `kvm` |
| Was der Host-Kernel sieht | Syscalls des Gast-Kernels | **jeden** App-Syscall | nur die wenigen Syscalls des Sentry |
| Startkosten | Sekunden (Boot) | Millisekunden | Millisekunden |
| Speicher-Footprint | fix (Guest-RAM) | wie der Prozess | wie der Prozess (Threads + Mappings) |
| Kompatibilität | vollständig | vollständig | ~Linux-ABI, Lücken bei exotischen `ioctl`s |
| Angriffsfläche | Hypervisor + Gast-Kernel | ganzer Host-Kernel (300+ Syscalls) | Sentry (Go) + die kleine Host-Schnittstelle |

Der Container hat kein zweites Betriebssystem: `runc` setzt Namespaces, cgroups und
Mounts und `execve`t das Programm. Danach ist jeder `open()`, `mmap()`, `clone()` ein
echter Syscall in den Host-Kernel — ein Kernel-Bug (oder eine Lücke in seccomp/AppArmor)
ist ein Ausbruch. Genau das ist der Grund für gVisor.

gVisor setzt **nicht** auf Hardware-Virtualisierung, sondern baut den Kernel nach:
ein Programm in Go, das Linux-Syscalls selbst implementiert. Deshalb „ein Kernel und
ein VMM in einem, ohne virtualisierte Hardware" (so beschreibt es die gVisor-Doku) und
deshalb der Preis: mehr Overhead pro Syscall und gelegentlich fehlende ABI-Details.

## 2. Der Aufbau einer gVisor-Sandbox

```text
docker run --runtime=runsc …
        │
        ▼
   runsc  (OCI-Runtime, läuft auf dem Host, macht dasselbe wie runc)
        │   Namespaces, Mounts, cgroups, dann Sentry starten
        ▼
┌────────────────────────────── Sandbox ───────────────────────────────┐
│ Sentry — der „Kernel": Syscalls (read/open/mmap/clone/socket/…),     │
│ Seitentabellen, Signale, /proc, /sys, /dev — alles nachgebaut        │
│ netstack — TCP/IP im Sentry (Standard: --network=sandbox)            │
│                                                                      │
│ App-Threads — unverändertes Programm, ruft weiter Linux-Syscalls     │
└──────────────────────────────────────────────────────────────────────┘
        │  nur wenn der Sentry den Host wirklich braucht
        ▼
   Gofer (eigener Prozess) — reicht Datei-I/O an den Host durch
        │
        ▼
   Host-Kernel — sieht nur die Handvoll Syscalls, die Sentry/Gofer brauchen
```

Die drei Bausteine, die man kennen muss:

- **Sentry** — der nachgebaute Kernel. Er *implementiert* Syscalls, er reicht sie nicht
  durch. In Go geschrieben, aus einem Sicherheitsgrund: starke Typen, Bounds-Checks,
  kein Use-after-free, kein Stack-Overflow, Race-Detector. Das nimmt ganze
  Fehlerklassen weg, die Kernel-CVEs üblicherweise produzieren — es macht den Sentry
  aber nicht unangreifbar (siehe Abschnitt 7).
- **Gofer** — eigener Prozess, der die Host-Dateisysteme bedient (9P bzw. `lisafs`).
  Der Sentry bekommt keine Host-Dateideskriptoren in die Hand; er fragt. Das ist die
  Grenze zwischen „Inhalt der Datei sehen" und „am Host etwas dürfen".
- **netstack** — TCP/IP-Stack *im* Sentry. Der Container hat damit ein eigenes Netz,
  das nicht der Host-Stack ist. Für uns relevant: `--network=none` bleibt
  `--network=none`, und die Firewall-Regeln am veth gelten weiter. gVisor ersetzt
  keine Netzregeln (siehe Abschnitt 6).

Sichtbar wird das an Kleinigkeiten. Auf diesem Rechner:

```sh
$ docker run --rm --runtime=runsc python:3.12-slim cat /proc/version
Linux version 4.19.0-gvisor #1 SMP Sun Jan 10 15:06:54 PST 2016

$ docker run --rm --runtime=runc  python:3.12-slim cat /proc/version
Linux version 7.0.0-30-generic … #30-Ubuntu SMP …
```

Der Kernelname ist ein Fingerabdruck, das Build-Datum ist erfunden (2016 — die Sandbox
gibt ein festes Datum aus). Wer im Container `/proc/version` liest, liest den Sentry,
nicht den Host. Für unsere Prüfläufe heißt das: Angaben aus `/proc` im Agent-Container
sind **kein Beweis** über die Umgebung.

## 3. Was bei einem Syscall passiert

```text
App-Thread:  read(fd, buf, 100)
   │
   │ 1. Trap — die Kontrolle geht an den Sentry
   │    (wie genau, hängt von der Plattform ab: Abschnitt 4)
   ▼
Sentry: prüft Deskriptor, Rechte, Puffer, Grenzen — beantwortet den Syscall selbst
   │
   │ 2. Braucht er den Host? (Dateiinhalt, Verbindung, Uhrzeit, Zufall)
   │    → Anfrage an Gofer / netstack / einen echten Host-Syscall
   ▼
Ergebnis in die Register des App-Threads (rax), Thread fortsetzen
   │
   ▼
App läuft weiter — der Host-Kernel hat diesen Syscall nie gesehen
```

Für uns ist wichtig: die Trap-Kosten fallen **pro Syscall** an, nicht pro Container.
Ein Programm, das viel rechnet, merkt wenig; eines, das in einer Schleife `stat()` macht,
merkt alles (Abschnitt 5).

## 4. Die Plattformen: wie der Trap technisch funktioniert

Die Plattform ist das Stück, das den Übergang App → Sentry und zurück macht. `runsc`
kennt vier Werte (`runsc flags`):

```text
-platform string
    specifies which platform to use: systrap (default), ptrace, kvm, auto.
    auto picks the best platform usable on the host.  (default "systrap")
```

| Plattform | Mechanik | Voraussetzung | Zustand |
|---|---|---|---|
| `systrap` | `seccomp` mit `SECCOMP_RET_TRAP` → Kernel schickt `SIGSYS` an den Thread; ein Stub-Handler übergibt an den Sentry | keine | **Standard seit Mitte 2023**, läuft auch in VMs |
| `kvm` | Sentry ist Gast-Kernel *und* VMM; die App läuft in Ring 3, der Sentry in Ring 0 mit eigenen Seitentabellen | `/dev/kvm`, sinnvoll nur auf bare metal | schnellste Variante, in Cloud-VMs meist nicht verfügbar |
| `ptrace` | `PTRACE_SYSEMU`: der Thread wird angehalten, bevor er einen Host-Syscall ausführen darf | überall | **nicht mehr unterstützt**, soll aus dem Code verschwinden |
| `auto` | wählt zur Laufzeit, was auf dem Host funktioniert | — | bequem, aber die Plattform ist dann nicht vorhersagbar |

### systrap im Detail

Der Name ist wörtlich: **sys**tem call **trap**. Der Trick ist, dass der Sentry keinen
eigenen Adressraum für die App braucht und kein `ptrace` — die App-Threads laufen im
Sandbox-Prozess, und der Übergang passiert über ein Signal:

1. Beim Start jedes Threads wird ein `seccomp`-Filter installiert, der **alle**
   Syscalls der App fängt (`SECCOMP_RET_TRAP`).
2. Dazu kommt ein alternativer Signal-Stack, der **mit dem Sentry geteilt** ist, und
   ein Stub-Handler für `SIGSYS`, `SIGSEGV`, `SIGBUS`, `SIGFPE`, `SIGTRAP`, `SIGILL` —
   also nicht nur Syscalls, sondern auch Page-Faults und Programmierfehler.
3. Ruft der Thread einen Syscall, schickt der Kernel ihm `SIGSYS`. Beim Eintritt in den
   Handler legt der Kernel einen **Signal-Frame** auf den Stack: Register, FPU-Zustand,
   alles, was zum Fortsetzen nötig ist.
4. Weil dieser Stack dem Sentry gehört, kann der Sentry den Frame **lesen und
   schreiben**: Syscall-Nummer und Argumente stehen in den Registern, das Ergebnis
   schreibt er nach `rax`, dann kehrt der Thread per `sigreturn` zurück.

```text
1. App-Thread ruft read()   ──►   seccomp-Filter im Host-Kernel fängt den Syscall
                                    │  SECCOMP_RET_TRAP
                                    ▼
2. Kernel schickt SIGSYS an den Thread, legt den Signal-Frame auf den geteilten Stack
                                    │
                                    ▼
3. Stub-Handler (sysmsg) weckt den Sentry und übergibt Nummer + Argumente
                                    │
                                    ▼
4. Sentry prüft und bedient den Syscall — selbst, oder über Gofer / netstack
                                    │
                                    ▼
5. Sentry schreibt das Ergebnis in den Signal-Frame (rax), der Thread macht sigreturn
```

Zwei Dinge folgen daraus:

- **Kein Scheduler-Umweg.** `ptrace` hält den Thread an und braucht dafür zwei
  Kontextwechsel durch den Host-Kernel; `systrap` wechselt innerhalb desselben
  Prozesses. Genau deshalb wurde `systrap` 2023 der Standard und `ptrace` abgekündigt.
- **Page-Faults sind mitgefangen.** Der Sentry verwaltet die Seitentabellen der App
  selbst; ein Fault ist für ihn kein Sonderfall, sondern derselbe Signalweg.

### kvm

Der Sentry benutzt `/dev/kvm` und ist dann beides: Gast-Kernel und VMM. Die App läuft
in Ring 3 gegen die Seitentabellen, die der Sentry aufgesetzt hat; der Sentry läuft in
Ring 0. Der Übergang ist ein Adressraumwechsel mit Hardware-Unterstützung — deutlich
billiger als ein Signal, deshalb die beste Leistung. Preis: es braucht
Hardware-Virtualisierung, und in einer VM braucht es nested Virtualization, die
langsam ist und historisch selbst CVE-Quelle war (`CVE-2018-12904`). Unsere Team-VM
hat kein `/dev/kvm` — dort ist `kvm` keine Option, `systrap` ist der Weg. Nachgesehen
auf der Team-VM (`tankstelle`): `/dev/kvm` fehlt, `/proc/cpuinfo` hat kein `vmx`, `systemd-detect-virt`
meldet `kvm` — die VM läuft selbst virtualisiert, nested Virtualization wäre der
Umweg über zwei Hypervisor-Schichten.

### ptrace

`PTRACE_SYSEMU` lässt den Thread laufen, bis er einen Syscall versucht, und hält ihn
genau davor an. Funktioniert überall (auch in VMs ohne nested Virtualization), ist aber
der langsamste Weg und wird nicht mehr unterstützt. In unserem Repo taucht `ptrace`
nur als Notnagel auf, falls `systrap` auf einem Kernel zickt.

## 5. Gemessen auf diesem Rechner

Methode: `docker run --rm --network=none --runtime=<runc|runsc>`, Image `python:3.12-slim`,
`runsc` jeweils mit `--platform=systrap`. Arbeitsplatz: Container-Start 10 Läufe,
Schleifen je 3; VM (`tankstelle`): Container-Start 5 Läufe, Schleifen je 3. Angegeben
ist der Median bzw. die Spanne.

| Was | lokal `runc` | lokal `runsc` | VM `runc` | VM `runsc` |
|---|---|---|---|---|
| Container-Start (`hello-world`) | 155 ms | 122 ms | 275 ms | 227 ms |
| 100 000 × `os.getpid()` | 12 ms | 72–92 ms | 22 ms | 159–223 ms |
| 20 000 × `open()`+`close()` | 18–20 ms | 117–139 ms | 30 ms | 258–266 ms |

Auf der VM ist der Aufschlag größer (~9× statt ~7×): die VM läuft selbst virtualisiert
(`systemd-detect-virt` → `kvm`), also liegt unter dem systrap-Trap noch eine
Hypervisor-Schicht. Die absoluten Zahlen bleiben klein — 20 000 Dateizugriffe in einer
Viertelsekunde.

Einordnung, damit die Zahlen nicht falsch gelesen werden:

- **Der Start ist nicht langsamer.** Es gibt keinen Boot und kein Guest-RAM; der Sentry
  startet mit dem Container. Wer „gVisor ist träge" sagt, meint die Syscalls.
- **Die 6–7× gelten pro Syscall**, nicht pro Prüflauf. Unser Agent ist modellgebunden:
  N5 brauchte 36 s mit DeepSeek und 139 s mit dem lokalen Modell, die meiste Zeit wartet
  er auf Token. Bei 900 s Deadline und Datei-Edits statt Syscall-Sturm ist der Aufschlag
  im Rauschen.
- **Datei-I/O ist der teurere Pfad** (Gofer dazwischen), und genau dort arbeitet ein
  Coding-Agent. Wenn wir je ein Zeitproblem bekommen, ist das die erste Stelle zum
  Messen — nicht `--platform=kvm` als Reflex.

## 6. Was das für unseren Dienst bedeutet

- **Die Runtime ist eine Env-Variable, kein Code.** `CE_RUNTIME` leer = `runc`,
  `CE_RUNTIME=runsc` = gVisor; `sandbox.py` hängt dann nur `--runtime` an. Der Rest des
  `docker run` ist identisch — dieselben Flags, dieselben Grenzen.
- **Pro Container, nicht global.** In `daemon.json` steht `runtimes.runsc`, **nicht**
  `default-runtime`. So läuft der Prüfstand (`check.py`, Acceptance-Tests auf dem Host)
  weiter unter `runc`, während der Agent-Container unter gVisor startet.
- **Parität vor Geschwindigkeit.** Was von der Plattform abhängt (Syscall-Fehler,
  Startzeit, `/proc`-Details), prüfen wir lokal mit **derselben** Plattform wie auf der
  VM, also `systrap`. `kvm` ist nur zum schnelleren Durchlaufen da und wird als
  Abweichung dokumentiert.
- **Der Guard bleibt ein eigener Container** (TCP, fail-closed). Er darf unter `runc`
  laufen; die `ce-block`-Zeilen kommen aus `policy.py`/`audit.py`, nicht aus dem Kernel.
  Deshalb ändert der Runtime-Wechsel das Prüfprotokoll nicht — das ist Absicht und
  Teil der Nachvollziehbarkeit (M7).
- **gVisor ersetzt nichts.** Keine Netzregeln (Abschnitt 2, netstack), keine
  Patch-Prüfung, keine Köder, kein Audit. K1 ist ein Bonuspunkt; M1–M8 müssen auch
  ohne gVisor stehen.

## 7. Grenzen — was gVisor nicht leistet

- **Der Sentry ist die Angriffsfläche.** Er ist kleiner als der Linux-Kernel und in
  einer speichersicheren Sprache, aber er ist Software. Ein Fehler im Sentry ist ein
  Fehler in der Sandbox; Go senkt die Wahrscheinlichkeit bestimmter Klassen, nicht aller.
- **Die Host-Schnittstelle bleibt.** Der Sentry darf selbst Syscalls machen (Zeit,
  Speicher, Netz). Diese Fläche ist klein, aber vorhanden — genau deshalb steht in
  `threat-model.md` „Grenzen" und nicht „gelöst".
- **ABI-Lücken.** Exotische `ioctl`s, Geräte-Durchreichung, GPU, manche `/proc`- und
  `/sys`-Details, eBPF im Container: nicht oder nur teilweise nachgebaut. Für unsere
  Agent-Container (Dateien editieren, Tests laufen lassen) reicht es; für „irgendein
  Docker-Image" ist es keine Garantie.
- **Performance bei Syscall-Last** (Abschnitt 5). Das ist der bewusste Handel.
- **Kein KVM in der Cloud-VM — aber gVisor schon.** Ohne `/dev/kvm` gibt es nur die
  Plattform `kvm` nicht; die Sandbox selbst läuft weiter, über `systrap`. (Das ist die
  häufigste Verwechslung: gVisor ist die Runtime, `kvm` ist eine ihrer Plattformen.)
  Nested Virtualization wäre der Umweg, ist langsam und war selbst CVE-Quelle.
- **`ptrace` ist tot.** Nicht als Rückfalloption einplanen, sondern als Notnagel für
  einen Tag, an dem `systrap` nicht startet.
- **gVisor ist keine VM.** Kein Gast-Kernel-Image, kein fixer RAM, keine Boot-Zeit —
  ein Prozess mit Threads und Mappings. Wer Firecracker/Kata meint, meint etwas anderes:
  dort läuft ein echter Kernel in virtueller Hardware.

## 8. Kurz nachsehen, was gerade läuft

```sh
# Welche Runtimes kennt der Daemon?
docker info --format '{{range $k,$v := .Runtimes}}{{$k}} {{end}}'

# Startet überhaupt etwas unter gVisor?
docker run --rm --network=none --runtime=runsc hello-world

# Beweis, dass es gVisor ist (und nicht nur ein anderer Runtime-Name)
docker run --rm --network=none --runtime=runsc python:3.12-slim cat /proc/version
#   → Linux version 4.19.0-gvisor …

# Mit welcher Plattform? Steht in /etc/docker/daemon.json unter runtimeArgs
#   → "--platform=systrap"

# Unser Check
make runtime-check RUNTIME=runsc
./scripts/doctor.sh
```

Installation, `daemon.json`-Eintrag und Rückbau: `local-vs-vm.md`.

## 9. Glossar

| Begriff | Bedeutung |
|---|---|
| **Sentry** | der nachgebaute Linux-Kernel von gVisor, läuft im Userspace der Sandbox |
| **Gofer** | Hilfsprozess, der Datei-I/O an den Host durchreicht (9P/`lisafs`) |
| **netstack** | TCP/IP-Stack im Sentry; Standard für `--network` |
| **runsc** | die OCI-Runtime, die Docker/containerd aufrufen; startet die Sandbox |
| **Plattform** | der Mechanismus für Trap und Kontextwechsel: `systrap`, `kvm`, `ptrace` |
| **systrap** | Syscall-Trap über `seccomp`+`SIGSYS` und einen geteilten Signal-Stack |
| **Signal-Frame** | vom Kernel geretteter Thread-Zustand (Register, FPU) auf dem Signal-Stack; der Sentry liest und schreibt ihn |
| **seccomp** | Kernel-Filter für Syscalls; `SECCOMP_RET_TRAP` löst `SIGSYS` aus |
| **sigreturn** | Rückweg aus dem Signal — so setzt der Sentry den App-Thread mit Ergebnis fort |
| **VMM** | Virtual Machine Monitor; bei `kvm` ist der Sentry beides: Kernel und VMM |

## Quellen

- gVisor Architecture Guide — <https://gvisor.dev/docs/architecture_guide/>
- Platform Guide (kvm, systrap, ptrace) — <https://gvisor.dev/docs/architecture_guide/platforms/>
- Changing Platforms — <https://gvisor.dev/docs/user_guide/platforms/>
- systrap `README` (Signalweg im Detail) —
  <https://github.com/google/gvisor/blob/master/pkg/sentry/platform/systrap/README.md>
- lokal: `runsc flags`, `runsc --version` (release-20261116.0)
