# CardMarket / MKM — ricerca (nessuna implementazione)

Documento di sola ricerca (2026-11-29). Non introduce integrazioni MKM né scraping nuovo.

## Domanda

1. Dove compare l’ID Cardmarket (MKM) nei dati CardTrader?
2. Come si collega CT ↔ MKM?
3. Ha senso confrontare prezzi MKM vs CT per anomalie sniper?

## Dove compare l’ID MKM

### Docs ufficiali CardTrader

Nella [reference API](https://www.cardtrader.com/en-US/docs/api/full/reference), l’oggetto **Blueprint** espone:

| Campo docs | Tipo | Ruolo |
|---|---|---|
| `card_market_ids` | **array** di interi | ID prodotto Cardmarket collegati al blueprint |
| `tcg_player_id` | string / null | Cross-ref TCGplayer |
| `scryfall_id` | string | Cross-ref Scryfall (tipico MTG) |

Esempio docs (MTG): `"card_market_ids": [362677]`.

Nella guida [how-to-sell](https://www.cardtrader.com/en-US/docs/api/full/how-to-sell) compare ancora un esempio **legacy** con chiave singola `cardmarket_id` (senza underscore/plurale). In produzione conviene leggere **entrambi** i nomi se si implementasse in futuro.

**Non** risulta un endpoint CT “dammi il prezzo Cardmarket”. L’ID è solo un **cross-reference** sul blueprint.

### Codice / dati di questo repo

- `db_manager.save_blueprints_batch` salva `cardmarket_id` da `fixed_properties.cardmarket_id` (e lascia `cardmarket_url` vuoto).
- La reference ufficiale mette gli ID **a livello blueprint** (`card_market_ids`), non dentro `fixed_properties`. Quindi il path attuale può **perdere** gli ID se CT li manda solo top-level.
- Sample `test_blueprint_output.json` (GET `/blueprints/{id}`): **non** mostra campi MKM nel dump presente.
- Sample `blueprint_256556.json`: è un dump **marketplace/products**, non blueprint export → niente ID MKM lì (normale).
- UI (`master_dashboard`): apre Cardmarket con **searchString = collector number** (`ST01-012`, ecc.), non con `idProduct` MKM. Anteprima prezzi = scraping HTML fragile (Cloudflare).

## Collegamento CT ↔ MKM

```
CardTrader blueprint.id
        │
        ├── card_market_ids[]  →  Cardmarket idProduct (1 blueprint può mapparsi a N prodotti MKM)
        ├── tcg_player_id
        └── scryfall_id (spesso MTG)
```

- Un blueprint CT = una “stampa/versione” acquistabile.
- MKM può avere **più** `idProduct` per lo stesso concetto (lingua/variante); l’array lo riflette.
- Per One Piece la copertura degli ID non è verificata qui senza una chiamata live a `/blueprints/export`; va misurata campionando un’espansione OP.

Cardmarket lato pubblico: URL tipici tipo  
`https://www.cardmarket.com/en/OnePiece/Products/Singles/.../{idProduct}`  
(API ufficiale MKM è un prodotto a parte, auth distinta — **fuori scope**).

## Confronto prezzi per sniper — valutazione

| Approccio | Pro | Contro |
|---|---|---|
| Solo CT (stato attuale) | Stesso mercato, rate limit noti, Zero/shipping | Non vede arbitraggio CT↔MKM |
| Cross-ref `card_market_ids` + prezzo MKM | Possibile “CT molto sotto trend MKM” | Serve fonte prezzo MKM affidabile; 1:N mapping; lingue/condizioni |
| Scraping HTML MKM (UI attuale) | Zero API key | Fragile, Cloudflare, ToS, non adatto a cicli sniper |
| API ufficiale Cardmarket | Dati strutturati | Account/chiavi, costi, altro stack |

**Raccomandazione (solo ricerca):**

1. Prima di qualsiasi feature: in una sessione manuale, dump `/blueprints/export` per un’espansione OP e misurare % di blueprint con `card_market_ids` non vuoto.
2. Se copertura alta: eventuale confronto sniper = CT `p1` vs MKM “From/Trend” **solo** dove esiste ID; mai solo collector number.
3. Non basare la ricerca locale su scraping MKM.
4. Allineare eventuale persistenza futura a `card_market_ids` (array) oltre a `fixed_properties.cardmarket_id`.

## Fuori scope (esplicitamente)

- Nessuna nuova integrazione MKM in questo passo.
- Nessuna modifica al rate limit CardTrader.
- Build `.exe` ancora rimandata (CB-5).
