# Spark2Code

Spark2Code trasforma un'idea scritta in poche parole in un piccolo programma Python che funziona davvero. Cinque agenti lavorano in fila: capiscono cosa vuoi, dividono il lavoro, scrivono il codice, lo provano e applicano le modifiche che chiedi dopo.

È una beta. Si usa da un programma per Windows con interfaccia grafica, oppure dalla riga di comando.

## Cosa può creare

- **Strumenti da riga di comando** con `argparse`, per esempio una lista della spesa salvata in un file.
- **Finestre con Tkinter**, per esempio un timer Pomodoro.
- **Piccoli giochi con Pygame**, per esempio una navicella che evita gli asteroidi.

Tutto quello che non rientra in questi tre tipi (siti web, database server, altri linguaggi) viene lasciato fuori in modo esplicito: la specifica lo elenca alla voce "Lasciato fuori".

## I cinque agenti

- **Specifica** (`app/agents/spec_agent.py`): legge l'idea e la trasforma in una specifica JSON con obiettivo, tipo di programma, file e funzioni.
- **Pianificatore** (`app/agents/planner_agent.py`): divide il lavoro in tre passi. I file di ogni passo sono decisi dal codice, non dal modello.
- **Costruttore** (`app/agents/builder_agent.py`): scrive i file del passo corrente, tenendo conto dei problemi segnalati dal Revisore.
- **Revisore** (`app/agents/reviewer_agent.py`): prova davvero il risultato e lo rimanda indietro se qualcosa non va, fino a tre tentativi per passo.
- **Rifinitore** (`app/agents/refiner_agent.py`): quando il programma è pronto trasforma una richiesta di modifica in nuovi passi per il Costruttore.

Il flusso è un grafo LangGraph. I modelli sono quelli di Groq: ognuno usa la propria chiave.

<!-- DIAGRAM_START -->

```mermaid
flowchart TD
    START([idea utente])
    spec_agent["SpecAgent<br/><small>app/agents/spec_agent.py</small>"]
    planner_agent["PlannerAgent<br/><small>app/agents/planner_agent.py</small>"]
    builder_agent["BuilderAgent<br/><small>app/agents/builder_agent.py</small>"]
    reviewer_agent["ReviewerAgent<br/><small>app/agents/reviewer_agent.py</small>"]
    refiner_agent["RefinerAgent<br/><small>app/agents/refiner_agent.py</small>"]
    FEEDBACK([modifica richiesta])
    END_OK([completato])
    END_FAIL([halt: max retry])

    START --> spec_agent
    spec_agent --> planner_agent
    planner_agent --> builder_agent
    builder_agent --> reviewer_agent

    reviewer_agent -- "approved" --> CHECK{altri task?}
    CHECK -- "si" --> builder_agent
    CHECK -- "no" --> END_OK
    reviewer_agent -- "retry < 3" --> builder_agent
    reviewer_agent -- "retry >= 3" --> END_FAIL

    END_OK -.-> FEEDBACK
    FEEDBACK --> refiner_agent
    refiner_agent --> builder_agent

    classDef todo stroke-dasharray: 5 5,stroke:#999,color:#999;
    classDef extra fill:#f0f0f0,stroke:#aaa;
```

<!-- DIAGRAM_END -->

## Cosa controlla il Revisore

Prima i controlli veri, sul computer:

1. Ogni file Python compila.
2. `main.py` rispetta il contratto: una funzione `main()` e il blocco `if __name__ == "__main__"`. Per gli strumenti da riga di comando anche `import argparse` e `def main(argv=None)`. Per finestre e giochi l'import di Tkinter o Pygame. Il controllo legge l'albero del codice (`app/tools/contract.py`), non cerca parole nel testo.
3. Il programma parte: `python main.py --help` deve stampare l'uso e uscire con codice 0. Per finestre e giochi `import main` deve funzionare senza aprire la finestra.
4. I test generati in `tests/` passano.

Solo se tutto passa chiede un secondo parere al modello. Se il modello risponde "da rifare" con problemi concreti, il passo torna al Costruttore. All'ultimo tentativo un programma che supera tutti i controlli viene approvato e le osservazioni del modello restano come consigli: un giudizio troppo severo da solo non può far fallire un programma che funziona.

Le librerie dei progetti (per esempio Pygame) vengono installate in un ambiente `.venv` dentro la cartella del progetto, mai nel Python del sistema.

## Il programma per Windows

**Requisito:** sul computer deve essere installato Python 3.10 o più recente (python.org, con "Add python.exe to PATH"). Spark2Code lo usa per provare i programmi che crea e per installare le loro librerie.

Al primo avvio una guida controlla che Python 3.10 o più recente sia installato e aiuta a creare e verificare la chiave Groq. La chiave viene salvata nella Gestione credenziali di Windows con `keyring`, non in un file.

Nella finestra si scrive l'idea e si seguono gli agenti al lavoro. Poi si guardano i file creati, si prova il programma (con gli argomenti o nel terminale), si eseguono i test e si chiede una modifica. Ogni progetto finisce in `Documenti\Spark2Code` e si può riaprire o esportare come zip.

Avvio dal codice sorgente:

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python spark2code.pyw
```

Per creare l'eseguibile vedi `scripts/build_windows.ps1`.

## Riga di comando

```bash
set GROQ_API_KEY=gsk_...
python -m app.main "crea un piccolo programma per gestire una lista di libri"
```

Senza chiave, per provare il flusso con risposte fisse:

```bash
python -m app.main "crea un piccolo programma per gestire una lista di libri" --mock
```

I file generati finiscono in `workspace/generated_project`.

## Benchmark

```bash
python -m app.benchmark          # con Groq
python -m app.benchmark --mock   # risposte fisse
```

Cinque idee di prova, ognuna in una cartella separata. Il rapporto va in `workspace/benchmark_results/latest.json`.

## Test

```bash
python -m unittest discover -s tests -v
```

## Struttura

```text
app/
  agents/      i cinque agenti
  graph/       il grafo LangGraph
  gui/         il programma per Windows (PySide6)
  prompts/     le istruzioni per i modelli
  tools/       contratto, file, ambiente Python
  runner.py    esegue il flusso un passo alla volta
  main.py      riga di comando
  benchmark.py
scripts/       diagramma e creazione dell'eseguibile
tests/
spark2code.pyw      avvio del programma per Windows
```

## Limiti della beta

- Solo progetti Python dei tre tipi sopra, con al massimo cinque file Python.
- La qualità dipende dal modello Groq scelto e il piano gratuito ha dei limiti di uso.
- Il codice generato viene eseguito sul computer per provarlo: usa idee di cui ti fidi.
- L'idea e il codice vengono inviati a Groq.
