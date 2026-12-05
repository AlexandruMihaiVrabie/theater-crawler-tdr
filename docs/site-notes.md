# Site notes — teatruldramaturgilor.ro

Recon done on **2026-12-05** with the project's own `PoliteFetcher` (robots.txt checked,
identifiable User-Agent, 2 s between requests). 14 requests in total. The site answers plain
HTTPX requests: no JavaScript, no bot challenge, no login wall. Saved pages are in
`tests/fixtures/` (see the README there).

## robots.txt (unchanged from the brief)
```
User-agent: *
Disallow: /wp-admin/
Allow: /wp-admin/admin-ajax.php
Sitemap: https://teatruldramaturgilor.ro/wp-sitemap.xml
```
No `Crawl-delay`. Everything we need (`/repertoriu/`, show pages, `/evenimente/...`,
`/eveniment/...`, `/wp-content/uploads/...` posters) is allowed. The WPBakery grids point to
`/wp-admin/admin-ajax.php` for lazy loading, but we never need it: all items are in the HTML.

## Repertoire list: `/repertoriu/`
- Platform: WordPress + WPBakery ("vc_") grids, server-rendered.
- **Two grids**, each in `div.vc_grid-container` (settings `style: "all"`, so all items are in the
  HTML, no paging):
  1. under the `<h2>REPERTORIU CURENT</h2>` heading: **31** shows;
  2. under the `<h2>ARHIVA</h2>` heading: **43** shows.
- One card = `div.vc_grid-item`; the link is `a.vc_gitem-link` (`href` = show URL, `title` = show
  title); card image `img.vc_gitem-zone-img` (usually a resized portrait poster).
- The page has **96** unique root-level links (`/<slug>/`) in total; the other 22 are menu and
  editorial pages (`/bilete/`, `/contact/`, `/revista-drama/`, festival pages, ...). Selecting
  `div.vc_grid-item a.vc_gitem-link` gives exactly the 74 shows and none of the noise.
- Difference from the brief: about 70 links, mixed in with other pages → **74 shows in two
  separate grids** (current vs archive). Each card has 5 links to the same show (image, title,
  excerpt, "read more").

## Calendar: The Events Calendar (TEC) v6 month view
- Current month: `/evenimente/` (same content as `/evenimente/luna/2026-12/`).
- Month URL pattern: **`/evenimente/luna/YYYY-MM/`**. Previous month:
  `a.tribe-events-c-nav__prev` with an `href`. When no later events are published, the next control
  is a **`<button class="tribe-events-c-nav__next">` without `href`** (disabled).
- Requesting a month past the last published event returns **HTTP 404**
  (`/evenimente/luna/2027-01/` on 2026-12-05). This is a clean stop signal.
- **December 2026 has 12 events**, not about 35 as the brief says. The month grid has 35 day cells;
  that number was probably the source of the confusion.
- Each event appears in the month grid as
  `article.tribe-events-calendar-month__calendar-event`. Its classes include the event category:
  `tribe_events_cat-teatrutdr` (own productions) or `tribe_events_cat-eveniment` (e.g. a co-production).
- **JSON-LD** (`script[type="application/ld+json"]`, first block) lists every event of the month
  with `name`, `url`, `startDate`, `endDate`, `image` (original poster), `eventStatus`
  (`https://schema.org/EventScheduled`). There's **no `location`**; the venue is only in the title.
  The second JSON-LD block is the "upcoming events" sidebar widget (5 events): ignore it.
- Time zone: the offsets read `+03:00` even in December (Bucharest is `+02:00` in winter), so the
  WordPress time zone is set to a fixed UTC+3. **Use the wall-clock time** (`19:00`) and ignore the
  offset. That matches the schema decision (local time, DATETIME).

### Event titles
`HH:MM TITLE (venue)`, for example:
- `19:00 IONA (sala „Iosif Naghiu”)`
- `19:00 A MURIT BUBI! (Sala Dalles)`
- `19:00 OBERDÖBLING. O IARNĂ LA VIENA (sala „Ion Băieșu”)`

Venues seen: `sala „Iosif Naghiu”`, `sala „Ion Băieșu”`, `Sala Dalles` (external venue,
different capitalisation). Romanian quotes `„ ”` are used.

### Event pages: `/eveniment/<slug>/`
- Container `div.tribe-events-single`; title `.tribe-events-single-event-title`;
  date `.tribe-events-start-date[title=YYYY-MM-DD]`; time `.tribe-events-abbr` ("19:00 - 20:15");
  poster `.tribe-events-event-image img` (**original**, no size suffix); category
  `.tribe-events-event-categories`; description `.tribe-events-single-event-description`.
- Same JSON-LD Event object as in the month view. **So the month view alone is enough** for
  performances, and the crawler doesn't need to fetch every event page (fewer requests).
- Slugs are inconsistent and differ from show slugs: `iona-3decembrie`, `stopthetempo-9decembrie`,
  `a-murit-bubi-sala-dalles`, `1900-a-murit-bubi-sala-ion-baiesu`,
  `1900-oberdobling-o-iarna-la-viena-sala-ion-baiesu`. The same show (A MURIT BUBI!) has two
  event slugs **and two venues**. Matching must use normalized titles, not slugs.
- Event title vs. show title differences seen: `STOP THE TEMPO` (event) vs `STOP THE TEMPO!` (show).

## Show pages: `/<slug>/`
All content is inside **`div.wpb-content-wrapper`**. The `<article>` elements elsewhere on the page
belong to the "upcoming events" sidebar widget: ignore them.

| Field | Where | Variants seen |
|---|---|---|
| Title | first `<h2>` in the wrapper | `IONA`, `A MURIT BUBI!`, `Oberdöbling. O iarnă la Viena` (mixed case) |
| Author / director line | `<p>` with a highlighted `<span>` (background `#fd6b61`) starting `>>>` | `de Marin Sorescu \| coordonare scenică Victor Ioan Frunză`; `după Tudor Mușatescu, regia Daniel Hara`; `de Ion Băieșu \| Regia: Dan Tudor`; `de Ionuț Sociu, regia Andrei Măjeri` |
| Description | `<p>` elements after that line, before the ticket widget or `DETALII` | sometimes inside the same `<p>` as the highlighted line |
| Details block | after the `<h2>DETALII</h2>` (or `Detalii`) heading | — |
| Dates on show page | `03.12, 19:00 – Sala „Iosif Naghiu”` | ignore: the calendar is the source of truth |
| Venue on show page | `Sala „Ion Băieșu”`, `TDR, sala „Ion Băieșu”` | ignore (IONA's page lists two halls; the calendar lists one) |
| Duration | `1h 10 (fără pauză)`, `1h 30 (fără pauză)`, `1h 45` | |
| Age | `+ 14 ani`, `+ 15 ani` (own `<p>`) | missing on IONA, A MURIT BUBI!, Autorul e în sală |
| Premiere | `Premieră: octombrie 2019` (month only); `Premiera: 18 februarie 2018`; `Premieră oficială: 27 martie 2023` | missing on 2 of 5 |
| Archive marker | `Spectacol din arhivă, nu mai face parte din repertoriul curent.` | archive shows only |
| Poster | portrait `<img>` (~723×1024) in the details column | `...-723x1024.jpg`, `...-724x1024.png`; original = remove the `-WxH` suffix (confirmed by the event page) |
| Hero banner | first `img` in `.vc_single_image-wrapper` (landscape) | **not** the poster |

### Team (role blocks): the formats vary
- `Role:<br><strong>Name</strong>`, one per `<p>` (IONA: `Dramaturg:`, `Coordonare scenică:`,
  `Decor:`, `Muzică originală:`, `Costume:`).
- Several roles in one `<p>`: `<strong>Regie:</strong> Daniel Hara<br><strong>Scenografie:</strong> ...`
  (A MURIT BUBI!).
- Lower-case labels **without a colon**: `regie<br><strong>MARA OPREA</strong>`, `decor`, `costume`,
  `muzică & sound design`, `mișcare scenică` (STOP THE TEMPO!).
- Several roles in one `<p>` separated by `<br><br>`: `regie și lighting design:`, `scenografie:`,
  `coregrafie:`, `sound design:` (Oberdöbling).

### Cast: the formats vary (the brief's `NAME(character)` is only one of them)
- `Distribuție:` then `NAME<br>(Character)`, one actor per `<p>` (IONA).
- `Distribuție:` then plain names separated by `<br>`, with alternates `A / B` and a lone `și`
  (A MURIT BUBI!): no characters.
- `Cu:` then `Character – Name` lines (Autorul e în sală).
- `distribuție:` then `<em>Character</em>: <strong>Name / Alternate</strong>` lines (Oberdöbling).
- `cu:<br><strong>NAME<br>NAME</strong>` (STOP THE TEMPO!): no characters.

### Ignore
- Ticket widget (`ticketsys` plugin): headings like "CUMPĂRĂ BILET", "Selecteaza data reprezentatiei".
- Review quotes: `<blockquote>` and `.box` paragraphs with links to external reviews.
- Photo galleries and videos: everything after the "Galeria Foto a evenimentului" /
  "Secvențe video" / "Trailer" banners.
- The page `<title>` / `og:title` sometimes repeats author and director, but not consistently.

## Fields the site does not publish in a structured way
- Genre: not published, stays NULL.
- Language: only free text ("poate fi supratitrat în limba engleză, la cerere"), so NULL. That
  sentence is about surtitles, not the performance language.
- Age: present as a separate `+ N ani` line on some pages, missing on others (NULL).

## Coverage gaps in the real data (for Stage 2 tests)
- Every one of the 74 repertoire cards has an image, so there is **no real show without a poster**.
  A "no poster" test needs a derived fixture (a real page with the poster `<img>` removed), clearly
  labeled as such.
- All 12 December events match a show in the repertoire, so there is **no real unmatched event**.
  That test also needs a derived case.
