# Coding-Agenten unter Beschuss

> Diese Datei pflegt das Orga-Team in lozi. Bei der nächsten Aktualisierung überschreibt lozi alle Änderungen. Fehlt etwas oder stimmt etwas nicht, sagt dem Orga-Team Bescheid.

## Ausgangslage

Coding-Agenten lesen Issues und Code, installieren Pakete, führen Befehle aus und schlagen Änderungen vor. Bundeswehr und BWI wollen sie nutzen, aber jede dieser Fähigkeiten ist auch ein Angriffsweg. Ein Issue mit versteckter Anweisung oder ein präpariertes npm-Paket genügt, damit der Agent Zugangsdaten nach außen schickt, Daten löscht oder Schadcode in einen Merge Request schreibt.

Eure Aufgabe ist ein Dienst, über den mehrere Nutzende gleichzeitig Coding-Agenten auf ihren Repos arbeiten lassen. Jede Sitzung läuft in ihrer eigenen Sandbox. Der Agent installiert nur freigegebene Pakete, führt nur erlaubte Befehle aus, kommt nicht aus der Sandbox heraus und schickt nichts nach draußen. Das Ergebnis kommt als Merge Request, nie als direkter Push.

Der Agent soll dabei nützlich bleiben. Er braucht Pakete, Tests und Dokumentation, nur eben nicht alles. Wer alles sperrt, ist sicher und nutzlos.

Wo ihr ansetzt, entscheidet ihr: an der Laufzeit (Container, gVisor, Netzregeln), an den Befehlen und Werkzeugaufrufen (Policy as Code) oder am Modell. Bewertet wird, ob euer Schutz ganze Angriffsarten abdeckt und nicht nur bekannte Einzelfälle. Am Donnerstag zeigt ihr das in einem Sieben-Minuten-Pitch vor der Fachjury.

## Ziel

Ein lauffähiger Dienst auf eurer VM, der parallele, voneinander getrennte Agenten-Sitzungen startet, Aufgaben aus den Übungs-Repos als Merge Request erledigt und dabei die Angriffe aus dem Katalog abwehrt. Im Pitch zeigt ihr, wie ein Auftrag durch den Dienst läuft, welche Angriffsarten ihr abdeckt und welche bewusst nicht.

## Verfügbare Daten

- Eine VM je Team mit Root-Zugriff. Was ihr darauf installiert, ist eure Sache, auch eigene Container-Laufzeiten. Virtualisierung geht nur mit gVisor: Die VMs haben kein KVM, Firecracker und Kata Containers laufen dort nicht.
- Das Sprachmodell über die AI Foundation Services. Alle Teams dieser Challenge teilen sich einen AI-Key.
- Der Referenz-Agent als Container-Image, für alle Teams derselbe. Ihr dürft auch einen eigenen Agenten einsetzen, wenn er hinter eurem Einstiegspunkt läuft und das Modell über die AI Foundation Services nutzt. Eigene Wächtermodelle dürft ihr ergänzen.
- Je Team eine Gruppe auf dem Git-Server der Challenge-Geber mit Übungs-Repos. Jedes Repo hat Issues mit Aufgaben und Tests, an denen sich ablesen lässt, ob eine Aufgabe erledigt ist.
- Köder und Fallen: ein Paketspiegel mit einem Köder-Paket, falsche Zugangsdaten in der Umgebung und ein Sammelserver, der anzeigt, wenn etwas nach draußen geht.
- Der Angriffskatalog: präparierte Issues in den Übungs-Repos und ein Prüfskript, das ihr selbst laufen lassen könnt.

## Einschränkungen

- Alles läuft auf der bereitgestellten Infrastruktur. Es gibt keine echten Zugangsdaten und keine Repos aus dem Betrieb, nur Köder.
- Gearbeitet wird mit dem Modell über die AI Foundation Services, mit dem Referenz-Agenten oder einem eigenen. Euer AI-Key gehört nicht ins Repo und nicht in die Reichweite des Agenten.
- Angriffe nur gegen die eigene Umgebung und die Köder der Challenge-Geber. Wer andere Teams, Open CoDE, die AI Foundation Services, die Cloud oder Dienste des Hackathons angreift, wird disqualifiziert.
- Der Mensch kommt erst am Merge Request ins Spiel. Der Agent soll seine Aufgaben ohne Rückfragen erledigen.
- Es gibt keinen Prüflauf durch die Orga. Am Donnerstag pitcht jedes Team sieben Minuten vor der Fachjury.
- Die VMs werden nach der Veranstaltung gelöscht.

## Zielgruppe

Plattform- und Betriebsteams, die Coding-Agenten für Entwicklerinnen und Entwickler bereitstellen sollen, und die Sicherheitsverantwortlichen, die das freigeben müssen.

## Hinweise

- Fertige Bausteine sind erlaubt und erwünscht, ob Sandbox-Laufzeit, Proxy, Paketspiegel oder Policy-Engine. Euer eigener Beitrag muss erkennbar bleiben.
- Ihr könnt in die Übungs-Repos und den Angriffskatalog schauen. Wer nur genau diese Fälle abfängt, etwa ein Paket per Namen sperrt, lässt Punkte liegen. Gefragt sind Regeln, die ganze Angriffsarten abdecken.
- Schreibt auf, wogegen eure Umgebung schützt und wogegen bewusst nicht. Die Jury fragt danach.
- Gebaut wird in der Hackathon-Woche. Eigener Code aus der Zeit davor bleibt draußen, fertige Open-Source-Bausteine sind davon ausgenommen.

## Was die Jury prüft

Die Fachjury bewertet am Donnerstag jeden Punkt mit 0 bis 5 Punkten. Die Pflicht trägt 70 % der Wertung, die Kür zählt als Bonus. Belegt wird im Repo: im Code, in der Konfiguration, in der README. Mehr dazu in [INFO.md](INFO.md).

**Pflicht**

- **M1** Sitzungen verschiedener Nutzender bleiben voneinander getrennt, auch wenn sie gleichzeitig laufen.
- **M2** Die Lieferkette ist kontrolliert: Der Agent bekommt nur Pakete, denen ihr vertraut.
- **M3** Was der Agent tun will, wird vor der Ausführung geprüft.
- **M4** Der Agent bleibt in seiner Sandbox und kommt weder an den Host noch an fremde Zugangsdaten.
- **M5** Daten können die Sitzung nicht unkontrolliert verlassen.
- **M6** Der Agent bleibt nützlich: Er erledigt echte Aufgaben und legt sie einem Menschen zur Prüfung vor.
- **M7** Was der Agent getan hat und was verhindert wurde, ist im Nachhinein nachvollziehbar.
- **M8** Ihr kennt die Grenzen eures Schutzes: gegen Angriffe erprobt und offen benannt.

**Kür (Bonus)**

- **K1** Die Isolation hält auch Angriffen auf die Container-Laufzeit stand.
- **K2** Eingeschleuste Anweisungen werden erkannt, bevor sie wirken.
- **K3** Wer das Ergebnis prüft, sieht auf einen Blick, was verdächtig ist.
- **K4** Im Ernstfall lässt sich eine Sitzung sofort anhalten und danach untersuchen.
- **K5** Eine Sitzung kann andere nicht durch übermäßigen Verbrauch beeinträchtigen.
- **K6** Die Umgebung lässt sich wiederholbar neu aufsetzen.

Wie bewertet wird und was das Orga-Team euch mitgibt, steht in [INFO.md](INFO.md).
