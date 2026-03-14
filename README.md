# software-factory-beta

Beta locale gratuita per trasformare un'idea software in:

- specifica JSON
- task list JSON
- generazione di un piccolo progetto Python CLI
- review JSON per task con retry fino a 3 tentativi

## Perimetro v0

La v0 supporta solo piccoli CLI Python con struttura semplice e controllata.
Non supporta architetture multi-file arbitrarie o file applicativi inventati dal modello.

Struttura supportata:

```text
main.py
README.md
tests/test_main.py
requirements.txt  # opzionale
```

## Stack

- Python
- Ollama come LLM locale
- LangGraph come workflow engine
- nessun database esterno nella v0

## Struttura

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

Per usare Ollama:

```bash
ollama serve
ollama pull llama3.1:8b
```

Variabili utili:

```bash
set OLLAMA_MODEL=llama3.1:8b
set OLLAMA_BASE_URL=http://127.0.0.1:11434
set MAX_TASK_RETRIES=3
```

## Avvio

Con Ollama reale:

```bash
python -m app.main "crea un piccolo CLI per gestire note locali"
```

Per test locale deterministico senza Ollama:

```bash
python -m app.main "crea un piccolo CLI per gestire note locali" --mock
```

Output atteso:

- `spec` JSON
- `tasks` JSON
- file generati in `workspace/generated_project`
- `review_report` JSON

Il Planner e il Builder sono volutamente vincolati a questo perimetro.
Se il modello propone task o file fuori contratto, la factory rientra sul piano fallback della v0.

## Test

```bash
python -m unittest discover -s tests -v
```

## Assunzioni v0

- il progetto target e' un piccolo Python CLI
- la struttura supportata e' solo `main.py`, `README.md`, `tests/test_main.py`, con `requirements.txt` opzionale
- non sono supportate architetture multi-file arbitrarie
- i test automatici usano la modalita' mock per non dipendere da Ollama
- se `langgraph` non e' installato, il progetto usa un executor locale minimale solo per mantenere eseguibili test e verifica interna
