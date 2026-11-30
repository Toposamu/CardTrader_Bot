# Solo CardTrader Zero — Min allineato al sito

## Problema (Gengar `261231`)
Con **Solo CardTrader Zero** attivo, la ricerca poteva mostrare un **Min** che non è un listing Zero (es. IT·R **0,29 €**).
Sul sito, CT Zero NM IT (non-reverse) è ~**2,36 €**.

## Come si rileva Zero (API)
Campo ufficiale sul seller del listing:

`user.can_sell_via_hub == true` → «You can purchase this Product via CardTrader Zero»

Non usare:
- `can_sell_sealed_with_ct_zero` (solo sealed)
- `user_type` / pro (non equivale a Zero)

## Audit live Gengar (NM, lingua IT)
| Gruppo | Tutti i listing | Solo Zero (`can_sell_via_hub`) |
|--------|-----------------|--------------------------------|
| IT     | min **0,11 €**  | min **2,36 €**                 |
| IT·R   | min **0,29 €**  | min **7,14 €**                 |

Quindi: **0,29 €** è reverse **non-Zero**; **2,36 €** è IT normale Zero (come il sito). Reverse e non-reverse restano gruppi separati.

## Fix
- Filtro `only_zero` solo su listing con `_is_ct_zero` (`can_sell_via_hub`)
- Doppio controllo su Min/P2: niente non-Zero in colonna Min se Solo Zero è attivo
- Varianti Pokémon invariate (IT ≠ IT·R)
- Rate limit client invariati (~190/10s, semaforo marketplace)
