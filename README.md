# AttentionSpan

AttentionSpan är en integration för Home Assistant med ett eget kort. Hemskärmen visar bara det som är viktigt just nu. Allt annat är dolt tills det behövs.

Du skriver **regler** i gränssnittet: *när* något förtjänar uppmärksamhet och *hur mycket*. Varje regel blir en sensor, så att kortet, automationer och röstassistenten använder samma bedömning.

Kräver Home Assistant 2026.11 eller senare.

<!-- ha-marketplace:exclude-start -->
## Installera

Öppna AttentionSpan i din Home Assistant och välj att ladda ner:

[![Öppna AttentionSpan i din Home Assistant.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=andersmoldin&repository=ha-attention-span&category=integration)

Länken öppnar Marketplace i Home Assistant. Säg ja om den frågar om repot ska läggas till.

Efter en uppdatering behöver Home Assistant alltid startas om.
<!-- ha-marketplace:exclude-end -->

## Kom igång

1. Lägg till integrationen AttentionSpan under **Inställningar > Enheter och tjänster**.
2. Välj **Lägg till regel** på integrationen och följ formuläret.
3. Ladda om webbläsaren och lägg till kortet **AttentionSpan** i en dashboard.

## Regler och nivåer

En regel har ett villkor per nivå: **Inget**, **Alltid** eller ett eget **Villkor** med Home Assistants vanliga villkorsväljare. Gäller flera nivåer samtidigt vinner den allvarligaste. Gäller ingen är regeln dold.

| Nivå | Betyder | Hushållet kan |
| --- | --- | --- |
| **Larm** | Något är fel och kräver åtgärd nu | Kvittera |
| **Problem** | Något är fel, men det är inte akut | Lägga åt sidan |
| **Pågår** | Något händer eller väntar på er | Lägga åt sidan |
| **Blick** | Värt att se i förbigående | – |
| **Tyst** | Finns där om du letar | – |

Exempel: en frysdörr kan vara Problem när den har stått öppen i 5 minuter och Larm efter 30.

Typen bestämmer vad notisen visar:

| Typ | Visar | Till exempel |
| --- | --- | --- |
| **Status** | Ett tillstånd och hur länge det har gällt, för en entitet eller en grupp | Ytterdörren är öppen |
| **Förlopp** | Tid kvar eller procent, med en stapel | Diskmaskinen |
| **Värde** | Ett tal med enhet | Bilens laddning |
| **Kommande** | De närmaste tillfällena ur kalendrar och tidssensorer | Sophämtning |
| **Eget kort** | Valfri Lovelace-kortkonfiguration | Väderprognos |

En regel kan också ha:

- **Dölj när**: ett villkor som döljer regeln oavsett nivå.
- **Placering**: var regeln står bland regler på samma nivå.
- **Orsak**: en kort text som säger varför notisen visas, från en färdig mall eller en egen template.
- **Åtgärder**: knappar på notisen som anropar en tjänst.
- **Larma igen** och **fladdergräns**: när ett kvitterat Larm larmar igen (standard 24 timmar), och hur långa avbrott som inte räknas (standard 5 minuter).

### Kvittera och lägga åt sidan

Båda gäller hela hushållet, på alla skärmar, och överlever en omstart.

- Ett **kvitterat** Larm ligger kvar i kompakt form tills villkoret har släppt eller det är dags att larma igen.
- Något som **lagts åt sidan** kommer tillbaka när tiden har gått ut, vid en ny händelse eller när nivån blir allvarligare.

## Tillgänglighet

Automatisk bevakning av integrationer som inte laddas och enheter som inte svarar är **planerad men finns inte ännu** (ärende [#11](https://github.com/andersmoldin/ha-attention-span/issues/11) och [#12](https://github.com/andersmoldin/ha-attention-span/issues/12)).

Till dess kan du skriva en regel med ett villkor på att entiteten har tillståndet `unavailable`, till exempel Problem när det har gällt i 30 minuter.

## Kortet

Kortet följer med integrationen och laddas automatiskt. Du behöver inte lägga till någon resurs.

```yaml
type: custom:attention-span-card
```

- Larm visas överst, sedan Problem, Pågår, Blick och Tyst. När inget behöver er visas «Allt är lugnt hemma.»
- Det första Larmet och det första Problemet visas i full storlek. Resten ligger bakom en knapp.
- Ett tryck på en notis öppnar Home Assistants detaljdialog.
- Färger och typsnitt kommer från ditt tema.

Valen för att lägga åt sidan går att byta ut med `snooze_options`:

```yaml
type: custom:attention-span-card
snooze_options:
  - name: 30 minuter
    for: { minutes: 30 }
  - name: I morgon bitti
    at: "07:00"
  - name: Tills det är lagat
```

## Dataformat

För automationer och egna kort. Varje regel är en sensor, `sensor.attention_span_<namn>`, vars tillstånd är nivån: `alarm`, `problem`, `ongoing`, `glance`, `quiet` eller `hidden`.

| Attribut | Innehåll |
| --- | --- |
| `contract` | Dataformatets version, nu `1` |
| `source` | `rule` |
| `type` | `status`, `progress`, `value`, `upcoming` eller `custom` |
| `priority` | Ordningen bland reglerna, lägst först |
| `reason` | Orsaken som färdig text, eller `null` |
| `entities` | Entiteterna som notisen visar |
| `actions` | Åtgärderna, med `name`, `action`, `target`, `data` och `confirmation` (`null` utan bekräftelse) |
| `since` | När nivån började gälla |
| `acknowledged`, `realarm_at` | Om Larmet är kvitterat, och när det larmar igen |
| `snoozed`, `snoozed_until` | Om notisen ligger åt sidan, och till när. `null` i `snoozed_until` när `snoozed` är `true` betyder tills det är lagat |
| `state_since` | Bara `status`: när entiteten fick sitt tillstånd |
| `occurrences` | Bara `upcoming`: tillfällena, med `start`, `end` och `summary` |
| `card` | Bara `custom`: kortets konfiguration |

| Tjänst | Gör |
| --- | --- |
| `attention_span.acknowledge` | Kvitterar ett Larm |
| `attention_span.snooze` | Lägger ett Problem eller Pågår åt sidan till `until`, eller tills det är lagat om `until` saknas |
| `attention_span.unsnooze` | Tar fram notisen igen |

En ändring som bryter formatet får ett nytt värde på `contract`. Kontrollera det om du bygger ett eget kort.

## Licens

[MIT](LICENSE)
