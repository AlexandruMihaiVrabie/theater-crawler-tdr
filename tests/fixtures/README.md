# Test fixtures

Copies of public pages from https://teatruldramaturgilor.ro, downloaded on
**2026-12-05** with the project's `PoliteFetcher` (robots.txt respected, 2 s delay), then
**trimmed** to what the parsers read: scripts (except the JSON-LD event data), styles, meta tags,
iframes, SVG icons, forms, comments and `data-*` / `style` attributes were removed. The HTML
structure, CSS classes, text, images and links are unchanged. They are used only for offline
tests. Content © Teatrul Dramaturgilor Români.

| File | Source URL | Why it is here |
|---|---|---|
| `robots.txt` | `/robots.txt` | robots rules test |
| `repertoriu.html` | `/repertoriu/` | show discovery (current + archive grids) |
| `evenimente_2026-12.html` | `/evenimente/` (= `/evenimente/luna/2026-12/`) | month view, JSON-LD, navigation |
| `event_iona-3decembrie.html` | `/eveniment/iona-3decembrie/` | event page |
| `event_a-murit-bubi-sala-dalles.html` | `/eveniment/a-murit-bubi-sala-dalles/` | same show, slug 1, venue "Sala Dalles" |
| `event_1900-a-murit-bubi-sala-ion-baiesu.html` | `/eveniment/1900-a-murit-bubi-sala-ion-baiesu/` | same show, slug 2, venue "sala „Ion Băieșu”" |
| `show_iona.html` | `/iona/` | `NAME<br>(character)` cast, role-per-paragraph team, month-only premiere, no age |
| `show_a-murit-bubi.html` | `/a-murit-bubi/` | names-only cast with alternates, several roles in one paragraph, no premiere |
| `show_oberdobling-o-iarna-la-viena.html` | `/oberdobling-o-iarna-la-viena/` | `Character: Name` cast, age `+ 14 ani`, two dates |
| `show_stop-the-tempo.html` | `/stop-the-tempo/` | labels without colons, `cu:` cast, "!" in title vs event title |
| `show_autorul-e-in-sala.html` | `/autorul-e-in-sala/` | archive show, `Character – Name` cast, missing fields |
| `show_teama-de-a-inota-pe-intuneric.html` | `/teama-de-a-inota-pe-intuneric/` | `regie NAME` credits on one line, `distribuție live action` |
| `show_brancusi-dragostea-mea.html` | `/brancusi-dragostea-mea/` | `Cu și de:` (performer is also the author), numeric premiere date |
| `show_calatoarea-si-shakespeare.html` | `/calatoarea-si-shakespeare/` | characters named like team roles (`Asistent regie: …`, `Actor 1: …`) |
| `show_junglateve.html` | `/junglateve/` | description in a blockquote introduced by `NAME:`, review quotes, no author |

The owner chose to trim them before the repository was made public (2.8 MB -> 1.1 MB); the
`event_*.html` pages document the event page structure and are not used by tests.
