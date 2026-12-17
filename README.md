# Analyseur STOXX Europe 600

Application Python (bibliothèque standard uniquement, aucune dépendance externe) qui analyse
les **600 constituants de l'indice STOXX Europe 600** à partir des métriques de votre tableau,
enrichies de données de marché complémentaires, et émet des **préconisations d'achat**
(ACHAT / CONSERVER / VENTE) avec un niveau de conviction. Un **mode de collecte automatique**
permet de rassembler les données de tout l'univers.

## Format des données

Fichier CSV (ou JSON) avec les colonnes suivantes (en-têtes français ou anglais acceptés) :

**Métriques du tableau source**

| Colonne | Signification | Unité |
|---|---|---|
| Societe / Ticker / Devise | Identification de la valeur | — |
| Cours | Cours actuel | devise de cotation |
| Objectif | Objectif de cours moyen 12 mois | devise de cotation |
| Achats / Conserve / Vente | Répartition du consensus analystes | nombre d'analystes |
| Analystes | Nombre total d'analystes | entier |
| PER | Ratio cours / BPA (trailing) | x |
| ROE | Rentabilité des capitaux propres | % |
| Croissance | Croissance prévue du BPA | % |
| Dette | Dette nette / capitalisation boursière (négatif = trésorerie nette) | % |
| Rendement | Rendement du dividende | % |
| Beta | Bêta 5 ans mensuel | x |

**Métriques complémentaires**

| Colonne | Signification | Unité |
|---|---|---|
| Secteur | Secteur d'activité (Technologie, Santé, Énergie…) | texte |
| Capi | Capitalisation boursière | millions de la devise de cotation |
| PERF | PER forward (NTM) | x |
| MargeOp / MargeNette | Marges opérationnelle et nette | % |
| Perf12M | Performance du cours sur 12 mois | % |
| PlusHaut52 / PlusBas52 | Fourchette 52 semaines | devise de cotation |
| Volume | Volume quotidien moyen | titres |

Métriques dérivées calculées automatiquement : upside (Objectif vs Cours), ratio de consensus,
distance au plus haut 52 semaines, position dans la fourchette 52 semaines, liquidité
(turnover quotidien en % de la capitalisation).

Générez un modèle prêt à remplir :

```bash
python3 -m stoxx600 template > mes_valeurs.csv
```

## Installation

Aucune dépendance externe (bibliothèque standard Python ≥ 3.9).

**Environnement virtuel (recommandé) :**

```bash
cd stoxx600-analyzer
python3 -m venv .venv
source .venv/bin/activate        # Windows : .venv\Scripts\activate
pip install .
stoxx600 --help                   # commande disponible partout
```

**Installation utilisateur :** `pip install --user .`

**Conteneur Docker :**

```bash
docker build -t stoxx600-analyzer .
docker run --rm stoxx600-analyzer analyze data/stoxx600_full.csv --skip-incomplete
docker run --rm -v "$PWD/reports:/app/reports" stoxx600-analyzer analyze data/stoxx600_full.csv --skip-incomplete --out reports/
```

## Utilisation

```bash
# Analyse complète + rapports Markdown/HTML/JSON
python3 -m stoxx600 analyze data/stoxx600_sample.csv --out reports/

# Uniquement les préconisations ACHAT, top 5
python3 -m stoxx600 analyze data/stoxx600_sample.csv --action ACHAT --top 5

# Score minimal
python3 -m stoxx600 analyze data/stoxx600_sample.csv --min-score 70

# Synthèse sectorielle et top par secteur
python3 -m stoxx600 sectors data/stoxx600_sample.csv

# Analyse de l'univers complet (ignore les constituants non encore collectés)
python3 -m stoxx600 analyze data/stoxx600_full.csv --skip-incomplete --out reports/

# Couverture de l'univers des 600 constituants
python3 -m stoxx600 coverage data/stoxx600_full.csv

# Collecte automatique (nécessite un accès réseau ; stooq.com gratuit sans clé)
python3 -m stoxx600 collect --constituents data/stoxx600_full.csv --out data/stoxx600_collected.csv
python3 -m stoxx600 collect --limit 20 --delay 0.3   # test sur 20 valeurs

# Mode interactif (menu console : synthèse, collecte ciblée, analyse, résultats)
python3 -m stoxx600 interactive

# Application HTML locale (double-clic sur stoxx600_app.html, ou :)
python3 -m stoxx600 app

# Tests
python3 -m unittest discover -s tests
```

### Forfait FMP Basic (gratuit, 250 appels/jour)
Couverture Basic (cf. https://site.financialmodelingprep.com/pricing-plans) :
- **EOD (historique de prix)** : inclus, couverture globale → Cours, PlusHaut52, PlusBas52, Perf12M, Volume collectés pour les 600 valeurs ;
- **Fondamentaux** (quote détaillé, ratios-ttm, price-target, rating, balance-sheet) : limités à ~87 symboles US (AAPL, TSLA, AMZN + 84 autres) — hors US, le script ne les appelle pas en mode Basic.
```bash
# Par défaut, la collecte FMP porte sur data/stoxx600_collected.csv s'il existe
# (valeurs déjà collectées par Yahoo), sinon sur l'univers complet data/stoxx600_full.csv.
# Pour forcer l'univers complet : --constituents data/stoxx600_full.csv
python tools/collect_fmp.py --key-file data\fmp_key.enc --plan basic --delay 1.0
# forfait payant (Starter US / Premium US+UK+CA / Ultimate global) :
python tools/collect_fmp.py --key-file data\fmp_key.enc --plan ultimate --delay 1.0
```

### Provider EODHD (payant, 59,99 EUR/mo — couverture fondamentaux Europe)
Alternative à FMP pour les valeurs européennes (FMP gratuit = US seulement) :
```bash
# clé EODHD dans le même coffre chiffré (data/fmp_key.enc ou data/eodhd_key.enc)
python tools/collect_fmp.py --source eodhd --key-file data\eodhd_key.enc --delay 1.0
```
- prix EOD (`/api/eod/{sym}`) + fondamentaux (`/api/fundamentals/{sym}`) : Capi, PER, ROE,
  Rendement, Bêta, Dette nette/capi, Cours, 52 sem, Perf12M, Volume
- mapping des suffixes Yahoo vers EODHD (`.DE` -> `.XETR`, etc.)
- plan requis : **Fundamentals Data Feed (59,99 EUR/mo)** ; prix EOD inclus en plus sur All-in-One

### Clé FMP chiffrée (recommandé)
Depuis l'application HTML (onglet « Commandes rapides ») : renseignez la clé FMP + une
passphrase → téléchargez `fmp_key.enc` et enregistrez-le dans `data\`. Les commandes FMP
utilisent alors `--key-file data\fmp_key.enc` (passphrase redemandée dans le terminal) :
```bash
python tools/collect_fmp.py --key-file data\fmp_key.enc --limit 20 --delay 1.0
```
Format : PBKDF2-SHA256 (100 000 itérations) + AES-256-GCM — la passphrase n'est jamais stockée.

### Collecte des fondamentaux via FMP (clé API requise)

⚠️ **Sécurité** : ne jamais écrire la clé API dans le code ni la commiter — utilisez
uniquement la variable d'environnement `FMP_API_KEY`. Si une clé a été exposée (chat,
commit), révoquez-la immédiatement sur financialmodelingprep.com.

```bash
# 1. Créer un compte gratuit sur https://site.financialmodelingprep.com et récupérer la clé
# 2. Lancer la collecte (ex. top 20, puis les 600)
export FMP_API_KEY=votre_cle          # Windows : set FMP_API_KEY=votre_cle
python tools/collect_fmp.py --limit 20 --delay 1.0
python tools/collect_fmp.py --delay 1.0
```
Remplit : Objectif, Achats/Conserve/Vente (depuis le rating), Analystes, PER, PERF, ROE,
MargeOp, MargeNette, Croissance, Dette (nette/capi %), Rendement, Bêta, Capi.
Sauvegarde `.bak` + contrôle d'intégrité inclus. `--only TTE.PA,SAP.DE` pour cibler.

### Réduire l'univers aux valeurs réellement collectées (prune)
Après un `collect` partiel (certaines valeurs en échec), ne garder que les valeurs
avec un Cours renseigné :
```bash
python3 -m stoxx600 prune --input data/stoxx600_collected.csv --out data/stoxx600_full_filtered.csv
python3 -m stoxx600 collect --constituents data/stoxx600_full_filtered.csv --delay 0.5
python3 -m stoxx600 analyze data/stoxx600_collected.csv --partial --out reports/
```

# Analyse complète/partielle automatique (--partial)
```bash
python3 -m stoxx600 analyze data/stoxx600_collected.csv --partial --out reports/
```
Analyse **toutes** les valeurs : score complet si objectif + consensus + fondamentaux
sont présents, sinon score **partiel** (seules les composantes disponibles sont
pondérées, poids renormalisés). Le mode (complet/partiel) est indiqué dans les
détails et le résumé affiche le compte des deux.

### Analyse basée uniquement sur les prix Yahoo (sans fondamentaux)
```bash
python3 -m stoxx600 analyze data/stoxx600_collected.csv --price-only --skip-incomplete --out reports/
```
Score 0-100 = 40 % position dans la fourchette 52 semaines + 60 % performance 12 mois.
Fonctionne pour **toutes** les valeurs collectées (pas besoin d'objectif/consensus).

## Limites des données collectées automatiquement

La collecte gratuite (Yahoo/stooq) fournit : cours, fourchette 52 semaines, performance
12 mois, volume. **L'analyse complète (score + avis) exige en plus** : Objectif de cours,
Achats/Conserve/Vente (consensus), PER, ROE, marges, dette, rendement, bêta — à renseigner
depuis une source de fondamentaux (hook `FundamentalsProvider`, ex. FMP avec clé API) ou à
saisir dans le CSV. Sans ces champs, la valeur est ignorée par `analyze --skip-incomplete`.

## Collecte automatique des 600 constituants

La commande `collect` parcourt l'univers (`data/stoxx600_full.csv`, liste officielle STOXX) et
récupère pour chaque valeur :

- **Cours, fourchette 52 semaines, performance 12 mois, volume moyen 30 jours** via
  `StooqQuoteProvider` (API CSV gratuite de stooq.com, aucune clé requise) ;
- **Fondamentaux** (objectif de cours, consensus, PER, ROE, marges, croissance, dette,
  rendement, bêta) via un fournisseur enfichable `FundamentalsProvider` à brancher sur une API
  avec clé (ex. `FmpFundamentalsProvider` pour Financial Modeling Prep, clé `FMP_API_KEY`).

Sans réseau, la collecte s'interrompt avec un message explicite ; utilisez alors le fichier
pré-collecté livré avec l'application. Le fichier `data/stoxx600_full.csv` contient les 600
constituants (nom, ticker, devise, secteur, pays, poids dans l'indice) avec les métriques
complètes pour les 12 grandes capitalisations mesurées.

## Méthodologie de scoring (0–100)

Chaque métrique est normalisée sur 0–100 puis pondérée (poids ajustables via `Weights`) :

| Métrique | Poids | Principe |
|---|---|---|
| Upside (Objectif vs Cours) | 20 % | potentiel de hausse |
| Consensus analystes | 15 % | (Achats − Vente) / Analystes |
| PER trailing | 10 % | valorisation actuelle |
| PER forward (NTM) | 5 % | valorisation anticipée |
| ROE | 10 % | rentabilité |
| Marge opérationnelle | 5 % | qualité du modèle économique |
| Croissance du BPA | 10 % | dynamique de résultats |
| Dette nette / capi | 10 % | levier financier |
| Rendement | 5 % | dividende |
| Bêta | 5 % | risque systémique |
| Momentum 12 mois | 3 % | tendance de cours |
| Distance au plus haut 52 sem. | 2 % | force relative |

**Règles de décision :**
- 🟢 **ACHAT** : score ≥ 60 **et** upside > 5 %, sauf « couteau qui tombe »
  (perf 12 mois ≤ −25 % avec consensus négatif) ; conviction haute si score ≥ 75
- 🔴 **VENTE** : score < 45, ou consensus ≤ −0,2 avec upside < 0
- 🟡 **CONSERVER** : tous les autres cas

## Analyses transversales

- **Synthèse sectorielle** : nombre de valeurs, score moyen, nombre d'achats et meilleure
  valeur par secteur (`analytics.sector_summary`)
- **Top par secteur** : meilleure valeur de chaque secteur (`top_per_sector`)
- **Statistiques de portefeuille** : score moyen, bêta moyen, part de valeurs à bêta élevé,
  PER médians, dette moyenne, part de momentum positif (`portfolio_stats`)

## Structure

```
stoxx600-analyzer/
├── stoxx600/
│   ├── models.py      # Stock (22 métriques + dérivés), AnalysisResult, Recommendation
│   ├── scoring.py     # moteur de scoring pondéré (12 composantes)
│   ├── recommend.py   # règles ACHAT / CONSERVER / VENTE + garde "couteau qui tombe"
│   ├── analytics.py   # analyses de portefeuille (secteurs, risque, valorisation)
│   ├── loader.py      # chargement CSV/JSON + validation (+ mode skip-incomplete)
│   ├── fetcher.py     # collecte automatique : StooqQuoteProvider, FundamentalsProvider, collect()
│   ├── report.py      # rapports console / Markdown / HTML / JSON
│   └── cli.py         # CLI : analyze, sectors, coverage, collect, template
├── data/
│   ├── raw_stoxx_components.txt   # source brute : liste officielle STOXX (SXXGV.pdf)
│   ├── stoxx600_full.csv          # univers des 600 constituants (12 avec métriques complètes)
│   └── stoxx600_sample.csv        # échantillon détaillé de 12 grandes capitalisations
├── tools/build_constituents.py    # régénère stoxx600_full.csv depuis la source STOXX
├── reports/                       # rapports générés (md, html, json)
└── tests/test_analyzer.py         # 31 tests unitaires
```

## Données de l'échantillon

`data/stoxx600_sample.csv` contient 12 grandes capitalisations de l'indice (ASML, SAP, LVMH,
Nestlé, Novartis, Roche, TotalEnergies, Siemens, Allianz, Novo Nordisk, L'Oréal, Sanofi) avec des
métriques de marché indicatives arrêtées au **11 décembre 2026** : cours, consensus analystes,
objectifs de cours, PER trailing/forward, ROE, marges, croissance du BPA, dette nette, rendement,
bêta, performance 12 mois, fourchette 52 semaines, volume et capitalisation.

> Avertissement : ces analyses sont produites à partir de données de marché indicatives et ne
> constituent pas un conseil en investissement.
