# Min = listino CardTrader (non spedizione)

## Problema
In ricerca, **Min (€)** poteva non coincidere con il prezzo che vedi sul sito CT.

Esempio (Lapras blueprint `406678`, audit live):
- Sito: tanti NM **IT** (non-reverse) a ~**0,11 €**
- Bot: riga **IT·R** con Min **0,41 €** e P2 **4,01 €** (gap **3,60 €** = tier spedizione T1)

## Cause (pipeline ANALYSIS)
1. **Campo sbagliato in UI** — `price1`/`price2` erano il costo *landed* (listino + T1/T2/T3 se il seller non è CT Zero), non il listino.
2. **Deal finti da sola spedizione** — stesso listino Zero vs non-Zero (es. 0,41 vs 0,41) diventava gap = T1.
3. **Reverse OK, confronto no** — il raggruppamento reverse è corretto: IT·R parte da 0,41 €; i ~0,11 € del sito sono IT *normali*, gruppo diverso.

La cache `collect_all_prices` usava già solo il listino; il bug era nello sniper `analyze_products`.

## Fix
- **Min / P2** = prezzo di listino (`price.cents`)
- Spedizione: solo ranking interno + campi `price1_landed` / `price2_landed`
- Gap e filtri Diff Min / % sul **listino** → niente affari artificiali da T1

## Verifica
Dopo il fix, Lapras IT·R con soli due listing a 0,41 € **non** compare più come affare (gap listino 0).
