# TP 2 - Ingestion paginée GitHub Issues

## Auteur

Bediang Patrick Rasheed

## API choisie et pagination

- API : GitHub Issues du dépôt `octocat/Hello-World`
- URL de départ configurée dans `.env` : `GITHUB_START_URL`
- La réponse est une liste JSON à la racine.
- L’identifiant d’un objet est le champ `id`.
- Pagination : en-tête HTTP `Link`, relation `next`. Le connecteur suit l’URL suivante fournie par GitHub jusqu’à son absence.
- Le token GitHub se configure dans `GITHUB_TOKEN`. Il est nécessaire pour parcourir toutes les pages si le quota public non authentifié est atteint (l’inspection de cette URL a montré 87 pages).

## Responsabilités des modules

- `ingest/http.py` : appels HTTP, retry et backoff.
- `ingest/store.py` : insertion idempotente d’une page dans `github_issues_raw`, puis commit.
- `ingest/db.py` : connexion Oracle et lecture/mise à jour des checkpoints.
- `ingest/github_issues.py` : orchestration des modules.

## Configuration et lancement

Copier `.env.example` vers `.env`, puis renseigner `GITHUB_TOKEN` si disponible.
Les variables de connexion Oracle, le token et l’URL de départ sont lus avec `python-dotenv`.
`.env` est ignoré par Git.

```powershell
python -m pip install -r requirements.txt
python -m ingest.github_issues
```

Le dépôt DB doit d’abord appliquer `migrations/002_github_issues_and_checkpoints.sql`
depuis la connexion `oracle-free-staging`.

## Reprise et checkpoints

Chaque page est commitée dans `github_issues_raw`, puis `checkpoints.cursor_value`
est mise à jour avec l’URL de la page suivante avant la requête suivante. Après la dernière
page, le checkpoint est replacé sur `GITHUB_START_URL`.

Inspecter le checkpoint depuis `oracle-free-staging` :

```sql
SELECT connector_name, cursor_value, updated_at
FROM checkpoints;
```

## Retry

`get_with_retry` effectue au maximum 5 tentatives avec un timeout, backoff exponentiel
avec jitter (plafond 60 secondes) et prise en compte de `Retry-After`.
Les erreurs réseau, HTTP 429 et HTTP 5xx sont réessayées. Les autres 4xx lèvent
une exception qui inclut le statut et le message de l’API.

## Vérifications automatisées

Lancer les tests sans réseau ni Oracle :

```powershell
python -m unittest discover -s tests -v
```

## TP 2 - extraction PostgreSQL et export Parquet

Installer les dépendances supplémentaires :

```powershell
python -m pip install -r requirements.txt
```

Configurer les variables PostgreSQL et MinIO dans `.env`, puis appliquer les
migrations 003 et 004 du dépôt DB.

```powershell
python -m ingest.postgres_commandes
python -m ingest.export_parquet
python -m pytest -q
```

Le connecteur PostgreSQL utilise :

- le watermark `updated_at > :watermark` ;
- l’ordre `updated_at, id` ;
- des lots de 500 lignes ;
- un commit Oracle après chaque lot ;
- le checkpoint `pg_commandes` mis à jour avec le dernier `updated_at`.

Résultats attendus à documenter après les démonstrations réelles :

```text
premier run : 2000 lues, 2000 insérées
second run immédiat : 0 lue, 0 insérée
après simulate_activity() : 25 lues, 25 insérées
```

Une suppression PostgreSQL n’ajoute aucune ligne dans `staging.commandes_raw`,
car seule l’extraction incrémentale envoie les lignes présentes dans la table
source. Il faudrait un journal CDC ou une table de tombstones avec
`deleted_at`/`deleted`, puis propager l’absence à l’intégration et au mart.

## TP 3 - staging, intégration et mart

Clé métier : `commandes.id`, stockée comme `commande_id` dans
`integration.commandes`. Une commande existe une seule fois dans
`integration`; sa dernière version est sélectionnée par `updated_at`.

Question métier : combien de commandes livrées sont présentes par jour, et
quel montant total ont-elles représenté ?

Lancer les transformations dans l’ordre :

```sql
@sql/transform_commandes_integration.sql
@sql/transform_commandes_mart.sql
```

Les deux scripts utilisent des MERGE idempotents : un second lancement ne
modifie pas une ligne déjà conforme.

Quatre règles qualité sont appliquées avant l’entrée en staging :

1. `id` entier positif ;
2. `client_id` entier positif ;
3. `status` dans la liste autorisée ;
4. `amount` numérique positif.
`updated_at` doit aussi être présent comme date.

Ils couvrent le retry (429 avec `Retry-After`, erreur 404 non réessayée, panne réseau),
le commit par page et une reprise simulée : après la panne, la deuxième exécution repart
de l’URL sauvegardée et remet le checkpoint au début après la dernière page.

Résultat vérifié : `Ran 6 tests ... OK`.

## Démonstration de panne et reprise

Une coupure réseau a été injectée après le commit des deux premières pages. `get_with_retry`
a fait cinq tentatives et a laissé la dernière erreur remonter. Les deux pages déjà traitées
étaient commités et le checkpoint indiquait l’URL de la page 3 (`after` et `page=3`).

État relevé dans Oracle avant la reprise :

```text
pages commités : 2
ligne(s) dans github_issues_raw : 200
checkpoint.cursor_value : URL de continuation GitHub, page=3
```

Sortie après relance depuis ce checkpoint :

```text
run 1979a96f-e1d3-43eb-ab65-6b93319832be : 10796 insérées, 0 doublons
```

Après reprise, le résultat de `SELECT count(*) FROM github_issues_raw` était `10996`.
Le checkpoint était revenu à `GITHUB_START_URL`.

Un run complet supplémentaire sans panne a confirmé l’idempotence :

```text
run d179edea-eebe-4e72-aafa-6e7c16655d2b : 0 insérées, 10996 doublons
```

Le total est resté à `10996`. La panne a été simulée en faisant lever
`requests.ConnectionError` après deux réponses HTTP réelles ; le Wi-Fi n’a pas été coupé
physiquement.
