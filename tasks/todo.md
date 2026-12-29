# TODO — Energy Map (Phase 1 : crude oil + LNG)

## Session 1 — Fondations du pipeline

### Setup repo
- [x] Structure repo : /data-pipeline, /data, /app (placeholder)
- [x] .gitignore, requirements.txt, .env.example, README
- [x] git init (pas de commit tant que non demandé)

### Base de données (SQLite)
- [x] `db.py` — schéma `export_flows` + `production` avec contraintes UNIQUE (idempotence)

### Ingestion
- [x] `config.py` — chargement .env, codes HS, facets EIA, constantes
- [x] `country_maps.py` — set d'agrégats + exceptions EIA→ISO3 + référentiel ISO3
- [x] `fetch_comtrade.py` — HS + années en paramètre, flux bilatéraux, rate limit 1 req/s, pagination/cap 100k, filtre agrégats
- [x] `fetch_eia.py` — production annuelle pétrole (route international) + gaz (natural-gas), pagination offset EIA
- [x] `normalize_countries.py` — harmonisation codes pays, suppression agrégats, rapport de réconciliation
- [x] `run_all.py` — orchestration + résumé (lignes, pays, anomalies) + `--selftest`

### Données miroir (découverte session 1)
- [x] Comtrade : filtrer motCode=0 & customsCode=C00 (1 ligne/paire, plus de collapse)
- [x] Augmenter flux directs (X) avec miroir (M) — reconstruit SAU/RUS/IRN/etc.
- [x] Schéma : colonne flow_source (direct/mirror), vue résolue (année récente > direct > miroir)

### Vérification
- [x] Self-test synthétique : schéma + normalisation + résolution direct/miroir + résumé
- [x] **Run live tâche 5** — FAIT sur 2025+2024 (2026 vide). Top exportateurs cohérents
      (SAU 164Md$, USA 138, RUS 133, ARE 112, CAN 104 ; GNL : USA/AUS/QAT en tête)

### Frontend /app (session 2 — FAIT)
- [x] build_data.py : SQLite (vues résolues) → public/data.json + vendorise D3 + GeoJSON
- [x] Planisphère D3 : projection Natural Earth, choroplèthe, arcs great-circle animés
- [x] Interactions : toggle commodité, métrique, slider routes, filtre source, clic pays → fiche
- [x] Fiche pays : production, exports/imports/net, top partenaires + badge direct/mirror
- [x] serve.py + README, responsive mobile, offline
- [x] Vérifié dans un vrai navigateur (0 erreur console, screenshots) ; bugs corrigés
      (fill CSS>attr, ordre leaderboard, échelle divergente sqrt)

### Frontend v2 (session 2 — améliorations focus)
- [x] Clic pays : top 10 partenaires surlignés + étiquetés (cercle proche visible)
- [x] Focus limité à 20 flèches sur la carte (fiche gauche = tous les partenaires)

### Frontend v3 — voies de transit (session 2)
- [x] routes_def.py : 15 voies (8 maritimes + 5 oléoducs + Gibraltar/Lombok), géométrie + méta
- [x] build_data.py : attribution heuristique flux→voies, top 10 users + part %/volume
- [x] Vue Trade/Routes ; en Routes : arcs masqués, voies + chokepoints affichés
- [x] Fiche voie : nom, départ/arrivée, transit, détroits, pays traversés, volume, top 10 users
- [x] Tag "estimation modèle" ; gazoducs exclus (gaz pipeline hors dataset LNG)
- [x] Vérifié navigateur (Hormuz 413Md$, SAU 100%, etc.) ; 0 erreur console

### Phase 2 — 10 métaux (session 3)
- [x] Vérifié les 18 codes HS via Comtrade includeDesc (table reçue corrompue, reconstruite Li=283691 / Ni=2604+7502)
- [x] Trouvé + inspecté le CSV USGS MCS 2025 (World Production) ; structure documentée
- [x] fetch_usgs.py : CSV→production (mine), 10 métaux, mapping noms→ISO3, anomalies loggées (242 lignes)
- [x] config.METAL_HS + fetch_comtrade sur 18 codes (2023, direct+miroir) → 28 727 flux
- [x] country_maps : mapping noms pays USGS→ISO3
- [x] Résumé par métal fourni ; schéma inchangé ; oil/LNG intacts
- [x] Métaux rafraîchis sur 2024+2025 (comme oil/LNG) — vues résolues prennent 2025 en priorité
- [x] Frontend métaux : build_data registre 20 commodités ; sélecteur déroulant groupé ;
      choroplèthe/arcs/couleurs par commodité ; production USGS ; routes gated sur oil/LNG

### Frontend v4 (session 3)
- [x] Flèche de repli du panneau gauche (‹/›)
- [x] Fiche route : libellé reflète le filtre commodité (crude vs crude+LNG), plus "both" trompeur
- [x] Filtre Source clarifié (Direct exporter-reported / Mirror importer-reported + infobulle)

### Frontend v5 (session 4)
- [x] Routes par commodité : détroits agnostiques (règles géographiques élargies),
      oléoducs restent brut ; stats/couleurs par commodité ; vue Routes ouverte à tout
- [x] Écart minerai↔raffiné : métrique "Ore → refined" (choroplèthe divergente contrastée
      ocre=extracteur / cyan=transformateur) + cellules ore/refined exports dans la fiche pays

### Session 5 — table facility (À FAIRE, demandé pendant session 4)
- [ ] Table facility (sites physiques : puits, terminaux GNL, mines)
- [ ] fetch_gem_oil_gas.py (GEM GOGET puits + GGIT terminaux LNG, operating, top 20/commodity)
- [ ] fetch_mrds_candidates.py (USGS MRDS, top 20 candidats/métal par complétude)
- [ ] Résumé complétude + métaux manquant de candidats fiables ; PAS de frontend, PAS de Wikidata/photos

## Session 6 — News en temps réel + bandeau flash (2026-12-28)

Objectif user : les news doivent arriver EN CONTINU (même Mac éteint) et
s'afficher EN TEMPS RÉEL, avec un bandeau "flash/breaking" qui s'édite au fil
des événements. Décisions : ingestion = GitHub Actions cron ; flash = bandeau
breaking auto (pas de back-office manuel).

### Cause racine trouvée
- Les 2 workflows GitHub (`refresh-data`, `refresh-map`) sont `disabled_inactivity` :
  GitHub désactive un cron après 60 j sans commit poussé. Dernier run : 28/09.
  → plus aucune news dans Supabase depuis 3 mois.
- Bug annexe : 326 lignes `news` ont `published_date = NULL` ; en `order=desc`
  PostgREST met les NULL en premier → elles squattent le haut du feed.
- Pas de timestamp précis (date seule) → impossible d'ordonner un vrai "breaking".

### A. Réarmer l'ingestion (immédiat)
- [ ] `gh workflow enable` sur refresh-data.yml et refresh-map.yml

### B. Ingestion continue & fraîche (serveur, ~20 min)
- [ ] Migration : colonne `news.published_at timestamptz` + backfill depuis
      published_date + index ; `NOTIFY pgrst` pour recharger PostgREST
- [ ] fetch_news_gdelt.py : garder l'heure complète du seendate → published_at
- [ ] fetch_news_rss.py : garder l'heure complète du pubDate → published_at
- [ ] prune_news + tri basés sur published_at ; purger aussi les NULL
- [ ] Nouveau workflow `refresh-news.yml` : toutes les 20 min (GDELT 1d + RSS +
      enrich images) + étape keepalive (commit heartbeat) anti-désactivation 60 j
- [ ] Retirer les étapes news de refresh-data.yml (évite double fetch GDELT)

### C. Affichage temps réel + flash (frontend)
- [ ] news.js : polling Supabase ~60 s, merge par id/url, marquer les nouveaux
- [ ] Bandeau "Breaking" live en tête (point LIVE pulsé, derniers par published_at,
      auto-update, pastille "N nouvelles dépêches")
- [ ] Temps relatif précis ("il y a 12 min") depuis published_at ; feed trié par published_at

### D. Vérification
- [ ] Fetchers lancés en local → lignes fraîches avec published_at
- [ ] Navigateur : feed OK, bandeau breaking, polling ramène du neuf, 0 erreur console
- [ ] Commit + push (réarme aussi le cron) ; lessons.md mis à jour

## Session 7 — CRUDE OIL Command Center (2026-12-28, nuit, autonomie)

Mission (user) : faire de la page news une arme de veille 360° sur LE crude oil
uniquement. Top 1% scraping/connexion, véracité + vitesse, zéro dépense, sources
mondiales traduites. Décisions : command center complet · signaux (pas de conseil)
· hybride (oreilles partout + recroisement, garder le pertinent) · étranger traduit.

Contrainte : écriture DB bloquée en local par la sécurité → TOUTE ingestion via CI.

### Backend (fait)
- [x] Schéma : news += title_en/lang/region/source_tier ; table crude_metrics
      (sbdb.init_db idempotent + supabase_migrate + RLS/grant anon)
- [x] crude_sources.py : net Google News RSS (EN+RU+ZH+AR+ES) + wires curés,
      tiers de crédibilité par domaine, régions, filtre crude strict (anti palm/olive/Oilers)
- [x] translate.py : MyMemory + gtx (gratuit, sans clé)
- [x] fetch_crude_news.py : ingestion large → news (crude), traduction backfill cappée
- [x] fetch_crude_markets.py : EIA (stocks/SPR/prod/Cushing/imports/exports/STEO),
      Yahoo (WTI/Brent/OVX + spread), CFTC CoT → crude_metrics
- [x] Testés en local (réseau, lecture) : Google News OK, trad OK, Yahoo/CFTC/EIA OK

### Frontend (fait) — le CERVEAU de scoring est côté JS (itération sans ré-ingest)
- [x] news.html/news.js/site.css réécrits en command center crude-only
- [x] Ruban prix + bandeau breaking live + panneaux (fondamentaux, balance,
      positionnement, signaux non-conseil, board de risque géopolitique)
- [x] Feed curé : clustering corroboration multi-sources, credibility/recency/
      importance, badges sources, traduction marquée, filtres région + tri
- [x] Polling 60 s + toast "N new stories"

### CI (fait)
- [x] refresh-news.yml → crude (news + markets + images), toutes les 20 min, keepalive
- [x] refresh-data.yml : étapes news retirées (crude géré ailleurs) ; prix/actions gardés
- [x] Secret EIA_KEY ajouté au repo

### Vérif & itération (fait cette nuit)
- [x] Commit + push (user a autorisé tous push) → CI OK, colonnes/tables créées
- [x] refresh-news lancé, run vert : 342 news crude horodatées, 90 traduites,
      70 sources / 7 régions, 17 crude_metrics remplis (SELECT confirmés)
- [x] Page live /news HTTP 200 (Command Center) ; requêtes frontend 200 (schéma migré)
- [x] Ranking simulé sur données réelles : top 15 100% pertinent, corroboration OK
      (SPR 5 sources, Hormuz tier-0.33 remontés 3×) — logique hybride validée
- [x] Fix STEO : balance ancrée sur le mois courant (104.9/104.8 → +0.1) et non 2027
- [x] QA visuelle headless (gstack browse) sur la prod : 0 erreur console, ribbon 4 /
      panneaux 5 / board risque 5 / 48 cartes / 14 badges corroboration. Screenshot OK.
- [x] Polish : cartes texte denses quand pas d'image (43/48) — lecture type desk
- [x] Sécurité (2 tours de revue auto) : domaine par frontière, clé EIA non loggée,
      hrefs http-only (safeUrl), background-image url() échappé — tout corrigé & poussé
- [ ] (reste, besoin de ton retour) merge du doublon SPR cluster ; éventuels ajustements
      de pondération du scoring selon ce que TU juges pertinent à l'usage

## Session 8 — Fine-tuning métier : la page vue par un operator/trader crude (2026-12-29, autonomie ~2h)

Mission (user) : me mettre dans la peau d'un operator/trader crude, analyser son
quotidien et ce qui crée de la valeur, étudier comment Bloomberg + sites de niche
reconnus répondent à ces besoins, puis traduire en améliorations CONCRÈTES sur /news.
Autonomie totale, recherche web libre, user absent ~2h.

### Phase 1 — Profil utilisateur (operator/trader crude)
- [ ] Journée type, décisions, horizons (intraday / jour / semaine), KPI suivis
- [ ] Quelles infos font bouger le baril et dans quel ordre de priorité
- [ ] "Jobs to be done" : ce qu'il veut faire en 5 secondes sur un écran de veille

### Phase 2 — Analyse concurrentielle (comment ils répondent)
- [ ] Bloomberg (Terminal/commodities), Reuters/LSEG, Argus, Platts/S&P GCI
- [ ] Niche : OilPrice, Vortexa, Kpler, TankerTrackers, Energy Intelligence, OIES
- [ ] Ce qu'ils mettent en avant, structure d'écran, hiérarchie, codes visuels

### Phase 1/2 — Constats clés (recherche web)
- Le rituel du desk tourne autour des PUBLICATIONS datées : EIA mer. 10:30 ET
  (API mar. 16:30 la veille pose le consensus), Baker Hughes ven. 13:00, CFTC CoT
  ven. 15:30, + mensuels OPEC MOMR / IEA OMR / EIA STEO. → "event risk" = besoin #1.
- Lecture de la TENSION PHYSIQUE : structure de courbe (backwardation/contango,
  spread prompt M1-M2) et stocks produits (essence/distillat), pas que le brut.
- MARGE DE RAFFINAGE (crack 3-2-1) = tirage de la demande produits.
- Flat price vs spreads : flat price = vue des money managers, spreads = physique.
- DOLLAR (DXY) : brut libellé en USD, corrélation inverse.
- CHOKEPOINTS physiques (Hormuz, Mandeb/Red Sea, Suez, Malacca) = risque de flux.
- Concurrents : Bloomberg (courbe CCRV, OVX), Kpler/Vortexa (flux tankers, floating
  storage), Argus/Platts (forward curves, assessments). Tous mettent la STRUCTURE
  et les FLUX au centre, pas juste des titres.

### Phase 3/4 — Outputs livrés (tout gratuit/keyless, vérifié headless 0 erreur)
- [x] fetch_crude_markets : +term_structure (courbe WTI 12 mois, backwardation/contango,
      filtre contrats expirés), +crack_321 (RBOB/HO/WTI), +dxy (DX-Y.NYB) → 20 métriques
- [x] Ribbon : ajout tuile Dollar (DXY)
- [x] Panneau "Market structure" : courbe forward + lecture tension + crack spread
- [x] Bandeau "Next catalysts" : comptes à rebours ET (API/EIA/Rigs/CFTC) DST-safe + mensuels
- [x] Panneau "Chokepoint watch" : Hormuz/Mandeb/Suez/Turkish/Malacca/Panama, statut 96h
- [x] Signaux enrichis : courbe (backwardation), crack, dollar inverse
- [x] QA headless desktop + mobile (ribbon 5 tuiles, 7 panneaux, 4 catalysts, 6 chokes),
      0 erreur console ; données écrites en base en direct
- [x] Vague 2 : déviation saisonnière 5 ans sur les stocks EIA (serré/ample vs normal)
      + stocks produits (essence/distillat) affichés dans fondamentaux
- [x] Push (773659a, 3a19d5b) + lessons + mémoire à jour

## À NE PAS FAIRE (rappel)
- Pas d'auth / déploiement

## Prochaine session (après obtention des clés)
1. Remplir `.env` (COMTRADE_KEY, EIA_KEY)
2. `python data-pipeline/run_all.py --years 2023` (année complète pour valider)
3. Lire le résumé, traiter les anomalies
4. Décider stack /app une fois la donnée validée

---

## Session 9 — Fiabilité des crons (refresh haute fréquence, PC éteint)

### Diagnostic (réalité vérifiée)
- GitHub `schedule:` cron = AUCUN SLA. Observé : 1 run en ~14h sur un `*/20`.
  Glisse 5-90 min, saute des runs. Minimum = `*/5` (`* * * * *` ne fire jamais).
- Google News RSS : rafraîchi ~30 min côté Google (sauf WebSub). Interroger
  plus vite que ~5 min n'ajoute presque rien + risque 429.
- Sources marché : EIA hebdo, CFTC hebdo, Baker Hughes hebdo, STEO mensuel ;
  seuls les prix Yahoo bougent en continu (niveaux de référence). → 30 min OK.

### Fait (côté repo, livré + vérifié)
- Split en 2 workflows :
  - `.github/workflows/refresh-news.yml` — CHAUD, news seules, `workflow_dispatch`
    + fallback `schedule */5`. Keepalive 20j (if: always). Runtime ~30-60s.
  - `.github/workflows/refresh-markets.yml` — TIÈDE, marché + images,
    `workflow_dispatch` + fallback `schedule 13,43 * * * *`.
- Déclencheur conçu pour être EXTERNE (contourne le scheduler poussif de GitHub).
- Testé via `gh workflow run` (= même endpoint /dispatches) : les 2 runs
  démarrent en ~2s, finissent success ; crude_metrics 20 indicateurs
  updated_at à l'heure du run, news écrites fraîches. Commit 7519783.

### À FAIRE PAR THIBAULT (le maillon externe — je ne crée pas de compte/token)
1. **GitHub → Settings → Developer settings → Fine-grained PAT** :
   - Repository access : *Only select repositories* → `energy-map`
   - Permissions : *Repository* → **Actions = Read and write** (Metadata auto)
   - Expiration au choix (prévoir rotation). Copier le token `github_pat_...`
2. **cron-job.org** (gratuit) → créer 2 cronjobs :
   - **news** : POST
     `https://api.github.com/repos/thibaultdebellefon/energy-map/actions/workflows/refresh-news.yml/dispatches`
     body `{"ref":"main"}` · toutes les **5 min**
   - **markets** : POST
     `.../workflows/refresh-markets.yml/dispatches`
     body `{"ref":"main"}` · toutes les **30 min**
   - Headers (les 2) :
     `Authorization: Bearer <PAT>` ·
     `Accept: application/vnd.github+json` ·
     `X-GitHub-Api-Version: 2022-11-28` · `Content-Type: application/json`
   - Succès attendu = **HTTP 204**. cron-job.org notifie si échec.
3. Me dire quand c'est en place → je vérifie que les runs `workflow_dispatch`
   tombent bien toutes les 5/30 min et j'ajuste si besoin.

Note sécurité : PAT = ton token, 1 seul repo, Actions uniquement, révocable à
tout moment. Aucune donnée perso. Il ne sert qu'à déclencher tes workflows.
