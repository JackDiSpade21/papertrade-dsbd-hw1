# Relazione Tecnica - PaperTrade DSBD

Corso di Distributed Systems and Big Data, a.a. 2026/2027 (DIEEI - Università di Catania)
Autori: Alessandro Arcidiacono (**1000046572**), Emanuele Costanzo (**1000100086**)

## 1. Architettura e scelte progettuali

La piattaforma adotta la decomposizione in quattro microservizi stateless orchestrati tramite Docker Compose: **users** (porta REST **9001**), **market-data** (porta REST **9002**), **portfolio** (porta REST **9003** e porta gRPC interna **50055**) e **orders** (porta REST **9004**). Ogni servizio è sviluppato in Python 3.12 con FastAPI asincrono e driver **psycopg** 3 con **AsyncConnectionPool** e query SQL esplicite senza ORM. Ogni microservizio utilizza una propria istanza PostgreSQL 17 (**db-users**, **db-market**, **db-portfolio**, **db-orders**) con volume nominato dedicato e rete Docker bridge marcata **internal: true**, mentre i quattro servizi applicativi si parlano sulla rete **app-net**. La porta gRPC **50055** non è pubblicata sull'host, così solo **orders** può invocarla. Un modulo condiviso (**libs/common**) centralizza i log JSON su **stdout** e la propagazione di **X-Correlation-Id**.

![Architettura del sistema](dominio.png)

La tabella seguente riassume le decisioni progettuali principali rispetto alle alternative scartate.

| Scelta adottata | Alternativa scartata | Motivazione |
| :--- | :--- | :--- |
| Quattro PostgreSQL 17 su reti **internal: true** | Un unico database condiviso con foreign key | Isola schemi, risorse e guasti tra i domini; la coerenza cross-service viene gestita tramite chiamate API sincrone. |
| Esposizione diretta porte **9001**-**9004** | Introdurre un API Gateway | Aderisce alla roadmap del corso evitando di utilizzare l'API Gateway (che è previsto per HW2). Di conseguenza **/internal/portfolios/{user_id}/close** condivide la porta **9003** in HW1 e verrà reworkato in HW2. |
| **NUMERIC(18, 4)** + Python **Decimal** + stringhe in Protobuf | **float** o **double** | Elimina gli errori di arrotondamento binario che violerebbero l'Invariante 3 (conservazione esatta del cash). |
| Hard Delete in **users** + chiusura **CLOSED** e tombstone **closed_accounts** in **portfolio** | Cancellazione fisica a cascata (o 2PC) / solo soft delete | Evita protocolli bloccanti tipo Two-Phase Commit, rimuove subito l'email da **db-users** (consentendo nuove registrazioni con nuovo UUID) e preserva lo storico anonimizzato per UUID su **portfolio** e **orders** per verificare l'Invariante 3. Le watchlist in **market-data** restano disaccoppiate per non introdurre una terza dipendenza sincrona in cancellazione. |
| **psycopg** 3 async + pool limitato (**max_size=10**, **timeout=5s**) | ORM sincrono con sessioni aperte durante I/O | Rende trasparenti lock e livelli di isolamento; ogni blocco di connessione viene chiuso prima delle chiamate HTTP o gRPC, evitando l'esaurimento del pool per la Legge di Little. |

## 2. Chiamate remote, semantica dei fallimenti e idempotenza

Come richiesto dalla traccia, la comunicazione critica **orders -> portfolio** avviene via gRPC (**papertrade.ledger.v1.LedgerService/ExecuteTrade**), mentre le altre interazioni sincrone usano REST/JSON tramite **httpx.AsyncClient**.

| Interazione | Protocollo | Timeout e retry | Comportamento in caso di guasto |
| :--- | :--- | :--- | :--- |
| **orders -> market-data** (ultimo prezzo) | HTTP GET | **2.0s**, max 1 retry dopo **0.2s** solo su errore di rete o **5xx** | Risposta **503** al client senza creare righe in **db-orders**; su **404** nessun retry, ordine salvato **REJECTED** (**422**). |
| **orders -> portfolio** (esecuzione trade) | gRPC | **2.0s**, max 1 retry dopo **0.2s** solo su **UNAVAILABLE** o **DEADLINE_EXCEEDED** | Approccio Fail-Safe: risposta **503**, ordine lasciato **INITIATED** per Forward Recovery al retry del client. Errori DB transitori in **portfolio** sono mappati su **UNAVAILABLE**. |
| **portfolio -> users** / **market-data -> users** | HTTP GET | **2.0s**, max 1 retry dopo **0.2s** su errore di rete o **5xx** | Su **404** risposta **404** senza retry; su indisponibilità risposta **503**. |
| **users -> portfolio** (chiusura account) | HTTP POST | **2.0s**, max 1 retry dopo **0.2s** su errore di rete o **5xx** | Risposta **503** lasciando intatto l'utente in **db-users**, così la **DELETE** può essere ritentata in sicurezza. |
| **market-data -> fonte esterna** | HTTPS / yfinance | **10.0s**, max 1 retry dopo **0.5s** su **ProviderError** | Graceful Degradation: conserva i prezzi precedenti in **db-market** e imposta **sync_status = DEGRADED**. |

Limitare i tentativi a un solo retry ed escludere gli errori deterministici (**400**, **404**, **409**, **422** e rifiuti di business) evita fenomeni di amplificazione dei retry. Poiché i retry implicano una semantica *at-least-once*, l'effetto *effectively-once* richiesto dall'Invariante 2 si ottiene rendendo idempotenti i ricevitori:

- **Ordini (POST /api/v1/orders -> ExecuteTrade):** il client genera una **Idempotency-Key** (UUIDv4) per distinguere un retry di rete da un secondo ordine volontario uguale. **orders** impone **UNIQUE(idempotency_key)** e salva lo SHA-256 del body (**payload_hash**). Su un replay con stesso payload e ordine già concluso (**FILLED** o **REJECTED**) restituisce subito l'esito memorizzato (**200 OK** con header **X-Idempotent-Replay: true**, oppure **422** per **NO_PRICE_AVAILABLE**) senza richiamare **portfolio**; con payload diverso risponde **409 Conflict**. Prima di invocare gRPC, **orders** persiste l'ordine in stato **INITIATED** fissando **order_id**, **unit_price** e **price_date** e chiude la connessione al database. Se la RPC va in timeout o **portfolio** cade, il retry del client con la stessa **Idempotency-Key** riavvia il **Forward Recovery** inviando lo stesso **order_id**; in **portfolio**, la tabella **trade_executions** (**order_id** chiave primaria) è letta e scritta nella stessa transazione ACID di **portfolios** e **holdings**, quindi un **order_id** già applicato restituisce subito il risultato salvato (**was_duplicate = true**) senza riapplicare l'ordine.
- **Altre chiamate idempotenti:** **POST /internal/portfolios/{user_id}/close** inserisce in **closed_accounts** con **ON CONFLICT DO NOTHING** e porta il portafoglio a **CLOSED** restituendo sempre **200**; **DELETE /api/v1/watchlists/{user_id}/{symbol}** restituisce **204** anche se ripetuta; il salvataggio delle barre giornaliere usa **ON CONFLICT (symbol, trading_date) DO UPDATE**.

![Diagramma di sequenza ordini](diagrammainterazione.png)

## 3. Richieste concorrenti

I worker HTTP e gRPC non condividono stato di business in RAM (l'unico lock applicativo è un **asyncio.Lock** in **market-data** per evitare sovrapposizioni tra il job schedulato e **POST /api/v1/market/sync** su singola istanza). Tutti i conflitti sui dati sono arbitrati dalle transazioni ACID di PostgreSQL:

- **Acquisti e vendite paralleli sullo stesso portafoglio (Invarianti 1 e 3):** dentro **ExecuteTrade**, **portfolio** acquisisce un lock di riga esclusivo con **SELECT ... FROM portfolios WHERE user_id = ... FOR UPDATE** e poi **SELECT ... FROM holdings WHERE user_id = ... AND symbol = ... FOR UPDATE** (Strict 2PL a granularità di riga). L'ordine fisso **portfolios** -> **holdings** impedisce i deadlock. Le richieste dello stesso utente vengono messe in coda una alla volta evitando *lost updates*, mentre utenti diversi operano in parallelo. Le transazioni successive leggono il saldo già scalato e, se insufficiente, terminano **REJECTED** (**INSUFFICIENT_FUNDS** o **INSUFFICIENT_HOLDINGS**). I vincoli **CHECK (cash_balance >= 0)** e **CHECK (shares >= 0)** proteggono gli invarianti anche a livello di schema.
- **Letture del portafoglio durante trade concorrenti:** **GET /api/v1/portfolios/{user_id}** esegue le query su **portfolios** e **holdings** in una transazione **REPEATABLE READ READ ONLY** (*snapshot isolation*), evitando di combinare saldo e posizioni appartenenti a due istanti diversi (*inconsistent retrievals*).
- **Cancellazione utente concorrente a ordini o apertura portafoglio:** **ExecuteTrade** e **close_portfolio** competono sullo stesso lock **FOR UPDATE** della riga **portfolios**, quindi o l'ordine committa prima della chiusura oppure vede **CLOSED** e viene rifiutato (**PORTFOLIO_CLOSED**). Tra **create_portfolio** e **close_portfolio**, quando la riga in **portfolios** può non esistere ancora, entrambi acquisiscono **pg_advisory_xact_lock(hashtext(user_id))** all'inizio della transazione: se vince la chiusura, il tombstone in **closed_accounts** blocca con **409** l'apertura di un portafoglio orfano.
- **Replay paralleli con la stessa Idempotency-Key (Invariante 2):** su **db-orders** il vincolo **UNIQUE(idempotency_key)** fa passare un solo **INSERT**; il contendente cattura **UniqueViolation**, rilegge la riga e, se ancora **INITIATED**, invoca **ExecuteTrade** con il medesimo **order_id**. Su **portfolio**, il controllo su **trade_executions** prima e dopo il lock (più il catch di **UniqueViolation** sulla PK **order_id** nel caso **pf is None**) garantisce una sola applicazione; in **orders**, **UPDATE ... WHERE status = 'INITIATED'** impedisce sovrascritture in finalizzazione.
- **Conflitti di unicità secondari:** email duplicate case-insensitive (**uq_accounts_email_lower** -> **409**), doppio portafoglio (**PK(user_id)** -> **409**), duplicati in watchlist (**PK(user_id, symbol)** -> **409**) e upsert concorrenti su **daily_bars** (**ON CONFLICT DO UPDATE**).

## 4. Fonte esterna

Il servizio **market-data** incapsula l'accesso ai prezzi dietro due provider selezionabili tramite **MARKET_SOURCE**, mantenendo disaccoppiati il percorso di raccolta e quello di lettura:

| Provider | Modalità | Chiamate a regime | Rispetto dei limiti del piano |
| :--- | :--- | :--- | :--- |
| **yfinance** (default) | Live, nessuna API key | 1 batch giornaliero su simboli distinti + 1 backfill una tantum da 30 sedute per nuovo simbolo | Uso minimo rispetto ai limiti pubblici Yahoo Finance; include fallback HTTP su **query1.finance.yahoo.com/v8/finance/chart/** in caso di errori SSL di **curl_cffi** in container. |
| **simulator** | Offline deterministico | Nessuna chiamata di rete | Serie OHLCV deterministiche su **(symbol, trading_date)** usate da **scripts/verify_api.py** per verificare invarianti e concorrenza in modo ripetibile. |

Il container **market-data** viene avviato con **--workers 1** così **APScheduler** esegue un solo job giornaliero dal lunedì al venerdì alle **22:20 Europe/Rome** (20 minuti dopo la chiusura NYSE delle 16:00 di New York, cioè le 22:00 italiane; il calcolo della data utile in **America/New_York** esclude comunque sedute non ancora chiuse prima delle 16:00 NY). I simboli vengono deduplicati tra utenti tramite **SELECT DISTINCT symbol FROM watchlist_entries**, e il backfill di 30 sedute viene eseguito solo quando un simbolo non ha ancora righe in **daily_bars**.

Tutti gli endpoint di consultazione (**/latest**, **/average**, **/history**) e **POST /api/v1/orders** leggono esclusivamente da **db-market**, evitando che errori del provider esterno blocchino gli ordini. Se la raccolta fallisce dopo il retry (**0.5s**) o salta una giornata, i dati già salvati restano servibili (*Graceful Degradation*) mentre **symbol_ingestion_state** registra **sync_status = DEGRADED** preservando **last_success_at**; se invece un simbolo non ha mai ottenuto alcun prezzo, **GET /prices/{symbol}/latest** risponde **404**, **orders** rifiuta l'ordine (**422**, **NO_PRICE_AVAILABLE**) e al sync successivo **market-data** ripete automaticamente il backfill completo a 30 sedute. Il client riconosce subito dati non aggiornati tramite **price_date** (memorizzata anche in ogni ordine), **last_synced_at**, **sync_status** e il flag **is_stale**, che diventa **true** quando **sync_status** è **DEGRADED** oppure quando tra **price_date** e l'ultima seduta NYSE chiusa intercorre più di un giorno feriale (tollerando una festività USA ma segnalando subito una raccolta saltata).
