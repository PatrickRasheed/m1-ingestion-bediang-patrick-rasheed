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

Ils couvrent le retry (429 avec `Retry-After`, erreur 404 non réessayée, panne réseau),
le commit par page et une reprise simulée : après la panne, la deuxième exécution repart
de l’URL sauvegardée et remet le checkpoint au début après la dernière page.

Résultat vérifié : `Ran 6 tests ... OK`.

Pour la démonstration réelle demandée dans le TP, lancer le connecteur, couper le réseau
pendant une page, puis vérifier le checkpoint avec la requête SQL ci-dessus. Après reconnexion,
relancer le connecteur et conserver les deux sorties et le total de lignes dans ce README.
