# Dépôt ingestion - Vélib'

## Auteur

Bediang Patrick Rasheed

## API choisie

- URL : https://velib-metropole-opendata.smovengo.cloud/opendata/Velib_Metropole/station_status.json
- Liste : `data.stations`
- Champ identifiant : `station_id`

## Lancement

```powershell
python -m pip install -r requirements.txt
copy .env.example .env
python -m ingest.velib
```

Le fichier `.env` ne doit pas être ajouté à Git.

## Vérification des frontières des schémas

| Connexion | Requête | Résultat |
|---|---|---|
| `oracle-free-staging` | `SELECT count(*) FROM velib_raw;` | `1691` |
| `oracle-free-admin` | `SELECT count(*) FROM staging.velib_raw;` | `1691` |
| `oracle-free-integration` | `SELECT count(*) FROM staging.velib_raw;` | `ORA-00942: table or view "STAGING"."VELIB_RAW" does not exist` |

La capture SQL Developer confirme le résultat `1691` depuis la connexion admin.

## Vérification des identifiants

Requête exécutée depuis `oracle-free-staging` :

```sql
SELECT count(*) FROM velib_raw WHERE external_id IS NULL;
```

Résultat : `0`.

## Vérification de la table

Commande exécutée dans `oracle-free-staging` :

```sql
DESC velib_raw;
```

Les 8 colonnes retournées sont : `ID`, `SOURCE`, `ENDPOINT`, `EXTERNAL_ID`,
`INGESTED_AT`, `RUN_ID`, `PAYLOAD`, `PAYLOAD_HASH`.

La contrainte d'unicité est vérifiée avec :

```sql
SELECT constraint_name, constraint_type
FROM user_constraints
WHERE table_name = 'VELIB_RAW'
  AND constraint_type IN ('P', 'U')
ORDER BY constraint_type;
```

Résultat :

```text
SYS_C008951  P
UQ_VELIB_RAW U
```

`P` désigne la clé primaire et `U` la contrainte UNIQUE sur `(source, external_id, payload_hash)`.

## Trois lancements du script

Sorties obtenues avec `python -m ingest.velib` :

```text
run d290271f-81ef-4822-8066-0bfe9acfedf8 : 1525 insérées, 0 doublons
run 5fd3f2fb-d171-477b-b2d4-184a022a60cd : 84 insérées, 1441 doublons
run 871109c2-7679-464f-a8ae-c0492b2cbfcf : 82 insérées, 1443 doublons
```

Quelques stations ont changé d'état entre les appels. Leur contenu JSON a donc un hash différent,
ce qui explique les nouvelles insertions lors des deuxième et troisième lancements.

## Résultat du GROUP BY

Requête exécutée dans `oracle-free-staging` :

```sql
SELECT run_id, count(*) AS lignes, min(ingested_at) AS debut
FROM velib_raw
GROUP BY run_id
ORDER BY debut;
```

Résultat :

```text
d290271f-81ef-4822-8066-0bfe9acfedf8 | 1525 | 2026-12-06 20:01:44.747462
5fd3f2fb-d171-477b-b2d4-184a022a60cd |   84 | 2026-12-06 20:02:34.442555
871109c2-7679-464f-a8ae-c0492b2cbfcf |   82 | 2026-12-06 20:02:48.313443
```

## Lecture d'une valeur dans le JSON

Requête exécutée pour le premier lancement :

```sql
SELECT external_id,
       json_value(payload, '$.num_bikes_available') AS velos,
       ingested_at
FROM velib_raw
WHERE run_id = 'd290271f-81ef-4822-8066-0bfe9acfedf8'
FETCH FIRST 10 ROWS ONLY;
```

Premières lignes du résultat :

```text
213688169   | 6  | 2026-12-06 20:01:44.747462
19179944124 | 10 | 2026-12-06 20:01:44.764309
18795078746 | 6  | 2026-12-06 20:01:44.767358
36255       | 1  | 2026-12-06 20:01:44.770194
251039991   | 8  | 2026-12-06 20:01:44.773790
85002689    | 17 | 2026-12-06 20:01:44.778408
2515829865  | 11 | 2026-12-06 20:01:44.781464
516709288   | 0  | 2026-12-06 20:01:44.784299
37874517   | 11 | 2026-12-06 20:01:44.787437
210565680  | 16 | 2026-12-06 20:01:44.795302
```
