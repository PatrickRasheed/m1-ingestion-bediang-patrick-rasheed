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
