# Dépôt ingestion - Vélib'

## Auteur

Patrick Rasheed Ali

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
