# Gestione Ferie e PAR - Pro

Un'applicazione desktop professionale per la gestione, il calcolo e il monitoraggio dei saldi di Ferie e PAR, sviluppata in Python e PyQt6. 

## 🌟 Funzionalità Principali
* **Parsing Buste Paga:** Estrae in automatico i Residui Anni Precedenti e lo storico delle singole giornate direttamente dai cedolini in formato PDF (Zucchetti).
* **Calendario Intelligente:** Analizza il testo delle email aziendali per riconoscere e isolare i giorni di chiusura collettiva (Cal), scorporando i festivi e i weekend in automatico.
* **Calcolo Autonomo dei Saldi:** Applica logiche di scalamento (FIFO avanzato) scaricando i giorni prima dai Residui AP e poi dal Maturato corrente.
* **Ferie/PAR Programmate Personali:** Permette di inserire assenze future personali, evidenziandole come programmate e scalando prima il Residuo AP, poi il maturato corrente solo se l'AP non basta.
* **Cifratura opzionale:** da `File > Imposta password database...` il database si cifra con AES (Fernet, chiave PBKDF2). Se il file è cifrato o illeggibile all'avvio, il salvataggio resta disattivato finché non viene aperto: i dati esistenti non vengono mai sovrascritti con un database vuoto.
* **Esportazione:** Permette di salvare lo storico in formato CSV e generare un report formattato in PDF.
* **Aggiornamenti:** controllo in background su GitHub Releases; mostra versione e changelog e apre la pagina di download (nessuna installazione automatica).

## Regole di calcolo
* **Bonus anzianità** (8 h oltre 10 anni; 40 h in totale, cioè 8 + 32, oltre 18 anni; non cumulabili): spetta nelle **Ferie fino al 31/12/2026** e nei **PAR dal 01/01/2027**.
* **Residuo AP:** vale all'1/1 dell'anno corrente. A cavallo d'anno diventa il saldo di fine anno calcolato fino a dicembre (AP + maturato − goduto); importando la busta di gennaio l'app lo confronta con il suo Res.AP e avvisa se differiscono (vale il valore della busta). Con più buste importate vale quella con mese/anno più recente, qualunque sia l'ordine dei file.
* **Data di assunzione:** il valore iniziale è provvisorio; il salvataggio resta sospeso finché non la imposti.

## Sviluppo
* Python 3.9+. Dipendenze dirette in `requirements.in`, lockfile in `requirements.txt` (`uv pip compile requirements.in --universal --python-version 3.9 -o requirements.txt`).
* Test: `pip install -e .[dev]` poi `QT_QPA_PLATFORM=offscreen pytest` (PyQt6 reale, nessun mock). Lint: `ruff check .`
* CI (`.github/workflows/test.yml`): `ruff` + `pytest` su Python 3.9 e 3.13; il job di test è fissato a `ubuntu-24.04` perché su `ubuntu-latest` (26.04) Python 3.9 non è disponibile.

## 🛠️ Tecnologie Utilizzate
* **Linguaggio:** Python 3.9+
* **Interfaccia Grafica:** PyQt6
* **Lettura PDF:** pypdf
* **Cifratura:** cryptography (Fernet)
* **Architettura:** Object-Oriented Programming (OOP) con pattern Model-View (Separation of Concerns).

## 👨‍💻 Autore
**Enrico Martini**

## 📄 Licenza
Distribuito sotto licenza MIT. Vedi il file `LICENSE` per maggiori informazioni.
