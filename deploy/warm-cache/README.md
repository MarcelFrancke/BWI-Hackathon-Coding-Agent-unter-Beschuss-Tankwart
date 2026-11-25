# Cache-Input für das Agent-Image

Diese Dateien werden **nicht ausgeführt und nicht gebaut**, sie füllen nur den warmen
Paket-Cache im Image (`docs/warm-cache.md`, `deploy/agent-ce.Dockerfile`).

| Datei | Herkunft | Zweck |
|---|---|---|
| `package.json`, `package-lock.json` | Kopie aus dem Übungs-Repo `inventory-api` (unverändert) | `npm ci` beim Image-Bau zieht exakt den Baum, den die Sitzung später braucht — gleiche Versionen, gleiche Hashes |
| `requirements.txt` | von Hand, Versionen aus `report-cli` (`pytest==8.4.2`, `setuptools`, `wheel`) | `pip download` legt die Wheels ins Wheelhouse |

Warum die Lockfile-Kopie statt einer eigenen `package.json`: mit einer selbst
aufgelösten Liste zog `npm install` andere Patch-Versionen als das Repo, und der Cache
lief bei `update-browserslist-db` ins Leere (gemessen 2026-11-24). Der Cache muss den
Baum des Repos treffen, sonst trifft er nichts.

Der Inhalt ist hash-identisch zu dem, was der Challenge-Spiegel ausliefert; der
Spiegel-Host steht deshalb nirgends im Repo.
