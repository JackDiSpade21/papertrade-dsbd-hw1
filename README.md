# PaperTrade DSBD

Applicazione a microservizi per il paper trading su titoli azionari con prezzi reali di chiusura giornaliera, realizzata per il primo homework di Distributed Systems and Big Data (a.a. 2026/2027, DIEEI - Università di Catania).

Componenti del gruppo: Alessandro Arcidiacono (**1000046572**) ed Emanuele Costanzo (**1000100086**).

## Panoramica del sistema

L'applicazione separa il dominio in quattro servizi Python 3.12 basati su FastAPI asincrono e **psycopg** 3 (SQL parametrizzato senza ORM), ciascuno abbinato a un'istanza PostgreSQL 17 dedicata su rete Docker privata (**internal: true**). Le comunicazioni applicative viaggiano sulla rete Docker **app-net**.

- **users** (porta REST **9001**, DB **db-users**): gestisce creazione, controllo esistenza e cancellazione fisica degli account, coordinandosi con **portfolio** per la chiusura del portafoglio.
- **market-data** (porta REST **9002**, DB **db-market**): mantiene le watchlist, carica uno storico iniziale di 30 sedute al primo inserimento di un ticker, aggiorna le barre OHLCV ogni giorno feriale alle **22:20 Europe/Rome** ed espone ultima chiusura, media mobile e storico.
- **portfolio** (porta REST **9003**, porta gRPC interna **50055**, DB **db-portfolio**): apre portafogli con capitale iniziale di **10000.0000 USD**, mantiene saldo e posizioni in azioni intere ed esegue gli ordini ricevuti via gRPC (**LedgerService.ExecuteTrade**).
- **orders** (porta REST **9004**, DB **db-orders**): riceve ordini idempotenti tramite header **Idempotency-Key**, legge l'ultima chiusura da **market-data**, invoca **portfolio** via gRPC, gestisce il Forward Recovery e conserva lo storico.

## Prerequisiti e avvio

Serve soltanto Docker Engine o Docker Desktop con Docker Compose v2. Tutte le variabili d'ambiente hanno valori predefiniti in **docker-compose.yml** (riferimento completo in **.env.example**), quindi non è obbligatorio creare un file **.env**.

Avvio predefinito con quotazioni reali da Yahoo Finance (**MARKET_SOURCE=yfinance**):

```bash
# Linux / macOS
MARKET_SOURCE=yfinance docker compose up --build -d
```

```powershell
# Windows PowerShell
$env:MARKET_SOURCE="yfinance"; docker compose up --build -d
```

Avvio offline deterministico per test ripetibili (**MARKET_SOURCE=simulator**):

```bash
# Linux / macOS
MARKET_SOURCE=simulator docker compose up --build -d
```

```powershell
# Windows PowerShell
$env:MARKET_SOURCE="simulator"; docker compose up --build -d
```

Una volta avviato lo stack, le interfacce OpenAPI interattive sono raggiungibili agli indirizzi http://localhost:9001/docs (**users**), http://localhost:9002/docs (**market-data**), http://localhost:9003/docs (**portfolio**) e http://localhost:9004/docs (**orders**).

Comandi utili di gestione:

```bash
docker compose ps
docker compose logs -f
docker compose logs orders market-data portfolio | grep "ord-ibm-2026-01"
docker compose down
docker compose down -v
```

## Guida alle API

Ogni richiesta HTTP può includere l'header opzionale **X-Correlation-Id** (generato automaticamente se assente), restituito in risposta e propagato nei log JSON e nei metadata gRPC. Ogni servizio espone inoltre **GET /health** (**200** se il rispettivo database risponde, **503** altrimenti).

### Servizio users (http://localhost:9001)

- **POST /api/v1/users**: registra un utente inviando JSON con campo **email**. Risponde **201** con **user_id**, **email** e **created_at**, oppure **409** se l'email è già presente.
- **GET /api/v1/users/{user_id}**: verifica l'esistenza dell'utente (**200** oppure **404**).
- **DELETE /api/v1/users/{user_id}**: chiude prima il portafoglio su **portfolio** e poi rimuove fisicamente l'account (**204**, **404** se assente, **503** se **portfolio** non risponde).

### Servizio market-data (http://localhost:9002)

- **POST /api/v1/watchlists/{user_id}**: aggiunge un ticker (**symbol**) alla watchlist dell'utente dopo averne verificato l'esistenza su **users**; se il simbolo non ha ancora barre in database avvia il backfill di 30 sedute (**201**, **404**, **409**, **422**, **503**).
- **GET /api/v1/watchlists/{user_id}**: restituisce i simboli seguiti dall'utente (**200**).
- **DELETE /api/v1/watchlists/{user_id}/{symbol}**: rimuove il simbolo in modo idempotente (**204**).
- **GET /api/v1/prices/{symbol}/latest**: legge solo da **db-market** e restituisce ultima chiusura OHLCV, **price_date**, **sync_status**, **last_synced_at** e **is_stale** (**200** oppure **404**).
- **GET /api/v1/prices/{symbol}/average?days=N**: calcola la media esatta delle chiusure delle ultime **N** sedute disponibili (**1..365**, default **5**) con indicazione di freschezza (**200** oppure **404**).
- **GET /api/v1/prices/{symbol}/history?days=N**: restituisce la serie storica OHLCV memorizzata (**1..365**, default **30**, **200** oppure **404**).
- **POST /api/v1/market/sync**: esegue subito la raccolta dei prezzi per tutti i simboli distinti nelle watchlist (**200** con elenchi **synced** e **degraded**).

### Servizio portfolio (http://localhost:9003, gRPC interno porta 50055)

- **POST /api/v1/portfolios**: verifica che **user_id** esista su **users** e apre un portafoglio con **10000.0000 USD** (**201**, **404**, **409**, **503**).
- **GET /api/v1/portfolios/{user_id}**: restituisce stato (**ACTIVE** o **CLOSED**), **cash_balance**, **initial_capital** e elenco **positions** letti in snapshot coerente (**200** oppure **404**).
- **POST /internal/portfolios/{user_id}/close**: operazione idempotente invocata da **users** durante la cancellazione account per chiudere il portafoglio e registrare il tombstone (**200**).
- **gRPC LedgerService.ExecuteTrade** (porta **50055** non esposta sull'host): riceve da **orders** la richiesta di acquisto o vendita con **order_id**, applica i controlli in transazione ACID e risponde **FILLED** o **REJECTED**.

### Servizio orders (http://localhost:9004)

- **POST /api/v1/orders**: richiede header obbligatorio **Idempotency-Key** (UUID) e body JSON con **user_id**, **symbol**, **side** (**BUY** o **SELL**) e **quantity** (intero positivo). Risponde **201** su nuova creazione, **200** con header **X-Idempotent-Replay: true** su replay identico, **409** se la stessa chiave viene riusata con payload diverso, **422** se il simbolo non ha prezzi in **market-data** (salvando l'ordine come **REJECTED**), **503** se un servizio a valle non è raggiungibile.
- **GET /api/v1/orders/{order_id}**: restituisce il singolo ordine (**200** oppure **404**).
- **GET /api/v1/users/{user_id}/orders**: restituisce lo storico ordini dell'utente in ordine decrescente (**200**).

## Simulazione completa da terminale

Esempio eseguibile con **curl** su titoli NYSE (**IBM**):

```bash
# Registrazione utente
UID_DEMO=$(curl -s -X POST http://localhost:9001/api/v1/users \
  -H "Content-Type: application/json" \
  -d '{"email": "elon.musk@twitter.com"}' \
  | python3 -c "import sys,json; print(json.load(sys.stdin)['user_id'])")

# Inserimento di IBM in watchlist con backfill di 30 sedute
curl -s -X POST "http://localhost:9002/api/v1/watchlists/${UID_DEMO}" \
  -H "Content-Type: application/json" \
  -d '{"symbol": "IBM"}'

# Consultazione ultima chiusura, media a 10 sedute e storico
curl -s http://localhost:9002/api/v1/prices/IBM/latest
curl -s "http://localhost:9002/api/v1/prices/IBM/average?days=10"
curl -s "http://localhost:9002/api/v1/prices/IBM/history?days=10"

# Apertura portafoglio con 10000.0000 USD
curl -s -X POST http://localhost:9003/api/v1/portfolios \
  -H "Content-Type: application/json" \
  -d "{\"user_id\": \"${UID_DEMO}\"}"

# Acquisto di 5 azioni IBM con Idempotency-Key e X-Correlation-Id
KEY_BUY="a1e5c210-9e3f-4d12-8b6a-3c5ee3a01234"
curl -i -X POST http://localhost:9004/api/v1/orders \
  -H "Content-Type: application/json" \
  -H "Idempotency-Key: ${KEY_BUY}" \
  -H "X-Correlation-Id: ord-ibm-2026-01" \
  -d "{\"user_id\": \"${UID_DEMO}\", \"symbol\": \"IBM\", \"side\": \"BUY\", \"quantity\": 5}"

# Replay identico (200 OK + X-Idempotent-Replay: true, nessun doppio addebito)
curl -i -X POST http://localhost:9004/api/v1/orders \
  -H "Content-Type: application/json" \
  -H "Idempotency-Key: ${KEY_BUY}" \
  -d "{\"user_id\": \"${UID_DEMO}\", \"symbol\": \"IBM\", \"side\": \"BUY\", \"quantity\": 5}"

# Vendita parziale di 2 azioni IBM
curl -s -X POST http://localhost:9004/api/v1/orders \
  -H "Content-Type: application/json" \
  -H "Idempotency-Key: c91e8402-4a2b-47f0-9d31-77aa12bc4509" \
  -d "{\"user_id\": \"${UID_DEMO}\", \"symbol\": \"IBM\", \"side\": \"SELL\", \"quantity\": 2}"

# Verifica saldo, posizioni e storico ordini
curl -s "http://localhost:9003/api/v1/portfolios/${UID_DEMO}"
curl -s "http://localhost:9004/api/v1/users/${UID_DEMO}/orders"

# Cancellazione utente e verifica chiusura portafoglio
curl -i -X DELETE "http://localhost:9001/api/v1/users/${UID_DEMO}"
curl -s "http://localhost:9003/api/v1/portfolios/${UID_DEMO}"
```

## Script di verifica automatica

Con lo stack avviato in modalità **MARKET_SOURCE=simulator**, lo script **scripts/verify_api.py** (basato sulla sola libreria standard Python, senza dipendenze esterne) automatizza il test delle API su titoli NYSE (**IBM**, **KO**, **JPM**, **DIS**) e verifica i tre invarianti sotto richieste concorrenti e ripetute:

```bash
python scripts/verify_api.py
```

## Organizzazione del repository e stub gRPC

```text
.
├── docker-compose.yml        # 4 microservizi applicativi + 4 istanze PostgreSQL 17
├── .env.example              # Configurazione di riferimento
├── libs/common/              # Logging JSON, correlation id, helper Decimal, middleware e interceptor
├── proto/
│   ├── Dockerfile.gen        # Container per la generazione degli stub Python
│   └── ledger.proto          # Definizione servizio gRPC papertrade.ledger.v1.LedgerService
├── scripts/
│   ├── generate_proto.py     # Rigenera gli stub gRPC in portfolio e orders
│   └── verify_api.py         # Verifica automatica API, concorrenza e invarianti
├── services/
│   ├── users/                # Servizio users (9001) + db/init.sql
│   ├── market-data/          # Servizio market-data (9002) + db/init.sql
│   ├── portfolio/            # Servizio portfolio (9003 + gRPC 50055) + db/init.sql
│   └── orders/               # Servizio orders (9004) + db/init.sql
├── README.md
└── REPORT.md
```

Gli stub gRPC sono già presenti nel repository; vanno rigenerati solo in caso di modifiche a **proto/ledger.proto** eseguendo **python scripts/generate_proto.py**.
