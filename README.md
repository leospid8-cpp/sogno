# software-factory-beta

`software-factory-beta` e' una software factory locale in Python che trasforma un'idea utente in una piccola implementazione CLI verificata. La v1 produce una specifica JSON, una task list JSON, genera i file di un progetto Python CLI e valida ogni task con un reviewer strutturato.

## Obiettivo del progetto

L'obiettivo e' offrire una pipeline locale, gratuita e comprensibile per prototipare piccoli strumenti CLI Python usando un LLM locale. Il progetto e' pensato per essere semplice da estendere, ma volutamente ristretto per mantenere robustezza operativa.

## Architettura a 4 agenti

- `Spec Agent`: converte l'idea utente in una specifica JSON compatta
- `Planner Agent`: produce un piano di massimo 3 task coerenti con il perimetro v1
- `Builder Agent`: genera o aggiorna i file supportati del progetto target
- `Reviewer Agent`: valida file, compilazione, eseguibilita' del CLI e test del progetto generato

Il workflow e' orchestrato da LangGraph e usa un loop con massimo 3 tentativi per task.



## Diagramma architettura

<!-- DIAGRAM_START -->

```mermaid
flowchart TD
    START([idea utente])
    spec_agent["SpecAgent<br/><small>app/agents/spec_agent.py</small>"]
    planner_agent["PlannerAgent<br/><small>app/agents/planner_agent.py</small>"]
    builder_agent["BuilderAgent<br/><small>app/agents/builder_agent.py</small>"]
    reviewer_agent["ReviewerAgent<br/><small>app/agents/reviewer_agent.py</small>"]
    refiner_agent["RefinerAgent<br/><small>app/agents/refiner_agent.py</small> -- TODO"]:::todo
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

    reviewer_agent -. "futuro" .-> refiner_agent
    refiner_agent -.-> builder_agent

    classDef todo stroke-dasharray: 5 5,stroke:#999,color:#999;
    classDef extra fill:#f0f0f0,stroke:#aaa;
```

<!-- DIAGRAM_END -->

## Stack usata

- Python
- Ollama come LLM locale
- LangGraph per il workflow
- unittest per i test minimi
- nessun database esterno
- nessun frontend complesso

Modello consigliato: `qwen2.5-coder:3b`

## Perimetro v1

La v1 supporta solo piccoli CLI Python con struttura semplice e controllata. Non supporta web app, database, architetture multi-file arbitrarie o package applicativi liberamente inventati dal modello.

Struttura supportata:

```text
main.py
README.md
tests/test_main.py
requirements.txt  # opzionale
```

Contratto minimo del progetto generato:

- `main.py` deve definire `def main(argv=None) -> int`
- `main.py` deve usare `argparse`
- `main.py` deve rispondere a `--help`
- `main.py` deve includere `if __name__ == "__main__": raise SystemExit(main())`
- `tests/test_main.py` deve testare solo il contratto stabile: import del modulo `main`, esecuzione di `main()`/help e smoke test del CLI

Normalizzazione della spec:

- la spec viene ricondotta sempre a un piccolo CLI Python realistico
- database, web app, packaging `pip`, integrazioni esterne e architetture arbitrarie vengono esplicitamente esclusi
- la persistenza non viene promessa, salvo casi compatibili con il contratto CLI minimo corrente

## Struttura del repository

```text
app/
  agents/
  graph/
  prompts/
  tools/
  config.py
  llm.py
  main.py
  state.py
workspace/
tests/
requirements.txt
README.md
```

## Setup

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

## Esecuzione in mock

La modalita' mock evita la dipendenza da Ollama e usa output deterministici utili per sviluppo e test del workflow.

```bash
python -m app.main "crea un piccolo CLI per gestire una lista di libri" --mock
```

## Esecuzione con Ollama reale

Avvia Ollama e assicurati che il modello configurato sia disponibile:

```bash
ollama serve
ollama pull qwen2.5-coder:3b
set OLLAMA_MODEL=qwen2.5-coder:3b
set OLLAMA_BASE_URL=http://127.0.0.1:11434
python -m app.main "crea un piccolo CLI per gestire una lista di libri"
```

Output atteso:

- `spec` JSON
- `tasks` JSON
- file generati in `workspace/generated_project`
- `review_report` JSON

## Verifiche locali

```bash
python -m unittest discover -s tests -v
```

Il Reviewer della v1 esegue controlli locali aggiuntivi:

- verifica sintattica dei file Python generati
- verifica che `main.py` rispetti il contratto minimo
- verifica che `main.py --help` funzioni
- esecuzione dei test del progetto generato quando presenti

## Benchmark locale v2 minima

La v2 minima introduce un benchmark locale leggero con 5 idee CLI di test. Ogni caso viene eseguito in una workspace isolata e produce un report con:

- stato finale
- eventuale `halt_reason`
- file generati
- specifica, task, review finale e output finale
- log workflow e ultimi segnali diagnostici disponibili

Esecuzione benchmark in mock:

```bash
python -m app.benchmark --mock
```

Esecuzione benchmark con Ollama reale:

```bash
ollama serve
ollama pull qwen2.5-coder:3b
set OLLAMA_MODEL=qwen2.5-coder:3b
set OLLAMA_BASE_URL=http://127.0.0.1:11434
python -m app.benchmark
```

Report salvato in:

```text
workspace/benchmark_results/latest.json
workspace/benchmark_results/<case_id>.json
```

## Limiti attuali della v1

- supporta solo piccoli CLI Python
- non supporta multi-file arbitrario
- non supporta web app
- non supporta database o storage persistente esterno
- il contenuto funzionale resta dipendente dalla qualita' del modello locale
- il run reale con Ollama puo' essere piu' lento della modalita' mock
- il fallback locale senza LangGraph serve solo a mantenere eseguibili test e verifica interna quando la dipendenza non e' installata
