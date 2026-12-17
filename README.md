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
premier run : 2000 lues, 2000 insérées, 0 doublons, 0 rejetées
second run immédiat : 0 lue, 0 insérée, 0 doublons, 0 rejetées
après simulate_activity() : 25 lues, 25 insérées, 0 doublons, 0 rejetées
```

Sorties vérifiées sur cette installation :

```text
run 106d5906-32f1-4433-aa51-fc85187af29b : 2000 lues, 2000 insérées
run 6c0913b6-dfcd-4e29-b793-650c695c7254 : 0 lues, 0 insérées
run 538f7b8e-ceb5-4150-9d75-2b52de4309da : 25 lues, 25 insérées
```

Export vérifié :

```text
deux fichiers présents dans landing/staging/commandes_raw/dt=2026-12-17/
fichier relu : 2025 lignes
taille Parquet : 27655 octets
taille CSV équivalente : 113940 octets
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

Après avoir configuré PostgreSQL et Oracle dans `.env`, lancer dans cet ordre :

1. Depuis le dépôt DB, exécuter les migrations 003 et 004 avec un compte
   d’administration autorisé à créer des objets dans `staging`, `integration`
   et `mart`.
2. Connecté comme propriétaire `staging`, exécuter
   `sql/grant_staging_to_integration.sql`.
3. Depuis ce dépôt d’ingestion, extraire les commandes :

```powershell
python -m ingest.postgres_commandes
```

4. Connecté comme propriétaire `integration`, exécuter
   `sql/grant_integration_to_mart.sql`, puis lancer la transformation
   d’intégration connecté comme `integration` :

```sql
@sql/transform_commandes_integration.sql
```

5. Connecté comme propriétaire `mart`, lancer la transformation du mart :

```sql
@sql/transform_commandes_mart.sql
```

Les deux scripts utilisent des MERGE idempotents : un second lancement ne
modifie pas une ligne déjà conforme.

Les règles qualité sont appliquées avant l’entrée en staging :

1. `id` entier positif ;
2. `client_id` entier positif ;
3. `status` dans la liste autorisée ;
4. `amount` numérique strictement positif.
5. `updated_at` date ISO valide avec fuseau horaire.
Toute ligne invalide est écrite dans `staging.commandes_rejets` avec la liste
de ses raisons.
Le test `test_invalid_input_is_written_to_rejections_before_staging` injecte
une commande invalide et vérifie qu’elle est rejetée sans entrer dans le staging.

Lancer les tests automatisés avec `python -m pytest -q`.

Résultats TP 3 vérifiés :

```text
données volontairement invalides : 1 rejetée
integration commande 1re run : 2005 lignes
integration 2e run : 2005 lignes, aucune modification de volume
mart 1re run : 1 jour, 400 lignes source
mart 2e run : 1 jour, 400 lignes source, inchangé
```

Ils couvrent le retry (429 avec `Retry-After`, erreur 404 non réessayée, panne réseau),
le commit par page et une reprise simulée : après la panne, la deuxième exécution repart
de l’URL sauvegardée et remet le checkpoint au début après la dernière page.

Validation TP3 : `12 passed, 6 subtests passed` avec `python -m pytest -q`.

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

## TP 4 - orchestration Airflow

### Déploiement

Le DAG est `dags/pipeline_commandes.py`; ses fonctions sont dans
`ingest/airflow_tasks.py`, et les connexions aux transformations SQL sont dans
`ingest/transforms.py`. Il cible Airflow 3 avec le provider standard. Garder les
identifiants et mots de passe dans l’environnement du compose, jamais dans le
DAG ni dans Git. Dans `.env`, renseigner les identifiants `DB_*` et `PG_*` et
utiliser un DSN accessible depuis le conteneur, par exemple
`host.docker.internal:1521/FREEPDB1`.

Monter les répertoires nécessaires dans le service Airflow :

```yaml
volumes:
  - ../m1-ingestion/dags:/opt/airflow/dags/m1
  - ../m1-ingestion:/opt/airflow/app
  - ../m1-ingestion/data:/opt/airflow/data
  - ../m1-db/sql:/opt/airflow/m1-db/sql:ro
environment:
  AIRFLOW_DATA_DIR: /opt/airflow/data
  PYTHONPATH: /opt/airflow/app
  M1_DB_SQL_DIR: /opt/airflow/m1-db/sql
```

Le compose doit également transmettre les variables de connexion Oracle et
PostgreSQL du `.env` aux conteneurs scheduler/worker. Créer les Variables
Airflow suivantes (les configurations ne contiennent aucun secret) :

```text
sources_config       ["commandes","github_issues"]
commandes_config     {"enabled":true}
github_issues_config {"enabled":true,"start_url":"https://api.github.com/repos/octocat/Hello-World/issues?state=all&per_page=100"}
simulate_failure     false
```

Les connexions PostgreSQL, Oracle, les droits SQL et migrations TP3 doivent
être configurés comme indiqué plus haut avant d’activer les sources.
Démarrer Airflow avec `docker compose up -d`, vérifier le chargement du DAG
(`docker compose logs airflow-dag-processor`), puis déclencher
`pipeline_commandes` depuis l’interface Airflow. Le DAG extrait les commandes
et issues par intervalle UTC `[data_interval_start, data_interval_end)`,
valide les commandes, les écrit en staging, puis lance integration et mart.
Les chemins de fichiers JSON et les compteurs, pas les lignes, sont transmis
par XCom.

L’extraction GitHub enregistre uniquement les issues dont `updated_at` tombe
dans l’intervalle demandé. GitHub accepte le paramètre `since` mais ne fournit
pas de borne supérieure ; le connecteur filtre donc localement la borne de fin.
Une modification ultérieure d’une issue sera stockée comme une nouvelle
version grâce à la clé de staging `(source, external_id, payload_hash)`.

### Fiabilité et reprise

- Trois retries avec délai initial de 30 secondes et backoff exponentiel
  plafonné à 5 minutes absorbent les pannes transitoires sans boucler longtemps
  sur une erreur permanente.
- Chaque tâche est limitée à 20 minutes ; un run complet à 90 minutes évite
  qu’un pipeline bloqué monopolise le DAG quotidien. Le sensor Oracle utilise
  `reschedule`, vérifie toutes les 60 secondes et expire après 10 minutes sans
  occuper un worker entre ses vérifications.
- Un seul run actif évite que deux chargements simultanés se disputent les
  mêmes intervalles et les tables partagées.
- Après les retries, le callback ajoute un enregistrement JSON à
  `data/alertes.log` avec heure UTC, DAG, tâche, run, essai et exception.

Pour simuler une panne, régler la Variable Airflow `simulate_failure` à
`true`, déclencher le DAG, puis vérifier `up_for_retry`, l’échec final et
`data/alertes.log`. Repasser la Variable à `false`, puis faire **Clear** sur
la seule tâche échouée dans ce même run : Airflow conserve ses bornes
logiques, l’extraction repart donc avec le même intervalle. Les tâches aval
reprennent ensuite selon leurs dépendances. Les traces réelles de cette
démonstration restent à capturer dans l’environnement Airflow de séance.

### Backfill et idempotence

Avant le backfill, relever les nombres de lignes dans
`integration.commandes` et `mart.commandes_ventes_quotidiennes`, puis lancer :

```powershell
airflow backfill create --dag-id pipeline_commandes --from-date 2026-12-10 --to-date 2026-12-16
```

Adapter les dates à la fenêtre réellement demandée (les bornes sont inclusives
côté commande Airflow). Vérifier `updated_at` par jour dans PostgreSQL et les
tables integration/mart dans Oracle, relancer la même commande et comparer les
comptes. Les MERGE SQL et les contraintes uniques du staging rendent les
relances idempotentes. Les résultats avant/après, captures du graphe, logs du
rapport et contenu réel de `alertes.log` sont à ajouter après exécution ; ils
ne sont pas inventés dans ce README.

Une commande créée le 5 décembre puis modifiée le 8 a un `updated_at` du 8 :
la table source courante la fait apparaître dans l’intervalle du run du 8,
pas celui du 5. Elle est donc extraite par le run du 8 uniquement. Si une
version précédente avait déjà été extraite avant sa modification, les deux
versions peuvent exister dans le staging, mais le MERGE utilise `commande_id`
comme clé métier : integration ne contient qu’une ligne, celle de la dernière
version. Le mart se recalcule sans double-compter la commande.

### Runbook - échec nocturne

1. Dans Airflow, ouvrir le DAG et le run concerné ; noter son intervalle
   logique et identifier la première tâche rouge. Lire ses logs et vérifier
   `data/alertes.log`. Ne pas se fier à l’heure de reprise pour déterminer la
   période traitée.
2. Pour une erreur Oracle, vérifier que la base répond, le DSN du conteneur,
   les comptes et les GRANT exécutés par le propriétaire de chaque table. Pour
   PostgreSQL, vérifier le service, le réseau et `PG_*`. Pour une erreur de
   validation, inspecter `staging.commandes_rejets` avant de modifier les
   données source.
3. Corriger la cause, puis faire **Clear** uniquement sur la tâche en échec
   dans le run d’origine. Conserver le même intervalle et surveiller les logs
   jusqu’au rapport final ; les étapes d’écriture sont idempotentes.
4. Ne pas relancer à l’aveugle si un chargement est encore actif, si les
   permissions sont inconnues ou si des données invalides n’ont pas été
   comprises. Ne pas vider staging/integration/mart pour « repartir de zéro ».
   Une erreur de données se corrige à la source ou par procédure validée, puis
   le run d’origine est rejoué.
