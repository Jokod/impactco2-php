---
name: verify-impactco2-api
description: >-
  Vérifie que impactco2-php est aligné sur l'API officielle Impact CO₂
  (OpenAPI + endpoints live). À utiliser quand l'utilisateur demande de
  vérifier l'API, l'alignement des specs, la parité OpenAPI, ou de lancer
  verify-impactco2-api / audit API Impact CO2.
disable-model-invocation: true
---

# Vérifier l'alignement Impact CO₂ API

Compare la librairie locale `jokod/impactco2-php` à la source de vérité :

- OpenAPI : `https://impactco2.fr/api/v1/doc`
- Doc interactive : `https://impactco2.fr/doc/api`
- Endpoints live sous `https://impactco2.fr/api/v1/`

## Quand lancer

- Demande explicite de vérifier / auditer l'API
- Avant une release ou un bump de version
- Après un changelog mentionnant un alignement API

## Workflow

1. Se placer à la racine du dépôt `impactco2-php`.
2. Exécuter le script de parité (obligatoire, ne pas réinventer le check à la main) :

```bash
make verify-api
```

Équivalent direct :

```bash
python3 scripts/verify_api_parity.py --root .
```

Pour un rapport machine :

```bash
python3 scripts/verify_api_parity.py --root . --json
```

3. Interpréter le code de sortie :
   - `0` : pas d'erreur bloquante (warnings possibles)
   - `1` : écarts à corriger
   - `2` : échec technique (réseau, arborescence, budget de temps `--budget` épuisé)

4. Si des **erreurs** apparaissent, corriger la lib **sans demander** :
   - IDs manquants → enums (`HeaterEnum`, `TransportsEnum`, `ThematicEnum`, `FoodEnum`, …)
   - Nouveaux paths OpenAPI → nouveaux endpoints dans `src/Endpoints/`
   - Params transport manquants → `TransportEndpoint`
   - Mettre à jour tests, `README.md` et `CHANGELOG.md` (version courante)
   - Relancer le script jusqu'à `exit 0`

5. Si seulement des **warnings / notes** (libellés, etc.) :
   - Les signaler dans le rapport
   - Corriger seulement si c'est un vrai décalage fonctionnel ou de libellés enums

## Ce que le script couvre

| Contrôle | Source |
|----------|--------|
| Paths OpenAPI vs `ENDPOINT` (templates `{id}` inclus) | OpenAPI + scan `src/Endpoints/` |
| Params query | OpenAPI vs `parent::__construct` |
| Enums (valeurs) | matching auto OpenAPI ↔ `src/Enum/*.php` (extras = erreur). Exceptions : `/chauffage?chauffages` et `/thematiques/ecv/{id}`, fusionnés avec les IDs sondés en live. Sondage en échec/vide → extras en **warning** `enum_values_unverified` |
| Slugs thématiques | live `/thematiques` + map slug enum, dans les deux sens (`enum_slug_missing`, `enum_slug_extra`) |
| Drift doc OpenAPI | sondage live vs OpenAPI (**warning** `openapi_heater_lag` / `openapi_thematic_lag` ; les IDs en plus sont requis dans la lib) |
| Recoupement GitHub | `chauffage.ts` (develop) vs live : **note** uniquement, jamais une erreur |
| Bornes de validation | 19 sondes live (`VALIDATION_PROBES`) vs règles de la lib (**erreur** `validation_drift`) |
| Transports (tous les IDs OpenAPI, y compris ≥100) | OpenAPI ↔ `TransportsEnum` |
| Smoke live (URL auto) | tous les paths OpenAPI |
| Schémas entités | `Entity::*::fromArray` découvert via endpoints |

## Rapport à l'utilisateur (français)

Structure courte :

```markdown
## Verdict
Aligné | Écarts détectés

## Résumé
- Erreurs : N
- Avertissements : N
- OpenAPI : x.y.z

## Écarts
- …

## Actions effectuées
- … (si corrections)
```

Ne pas dump le JSON brut sauf si demandé. Citer la doc : [API Impact CO₂](https://impactco2.fr/doc/api).

## Pièges connus

- La lib doit être **identique à l'API réelle** : l'OpenAPI (`/api/v1/doc`) est la base pour les paramètres et enums, mais elle est en retard sur le live pour certains IDs.
- Chauffage `8`/`9` et thématique `12` (`livraison`) sont acceptés par l'API live sans être dans l'OpenAPI : ils sont **requis** dans `HeaterEnum` / `ThematicEnum`. Le script fusionne les IDs sondés en live avec l'OpenAPI pour ces deux paramètres uniquement.
- Pour tout autre enum, ne pas enrichir les valeurs OpenAPI avec le live : les extras de la lib restent des erreurs.
- Le live peut accepter des IDs absents de l'OpenAPI → **warning** `openapi_heater_lag` / `openapi_thematic_lag` (informatif tant que l'OpenAPI n'est pas mise à jour).
- `/chauffage` ne renvoie pas les `id` dans `data` → le script sonde `?chauffages=N` (données vides = ID inconnu). GitHub `develop` peut être en avance sur la prod : il ne sert que de recoupement (note).
- Ne pas spammer l'API publique (accès anonyme coupable) : le script espace ses requêtes (`--delay`, ~55 requêtes / ~35 s). Ne pas le relancer en boucle ; clé optionnelle via `IMPACTCO2_API_KEY`.
- Modifier le script : lancer `make test-script` (tests hors-ligne, `scripts/tests/`).
- Les IDs transport `100–204` sont des variantes détaillées : elles sont toutes dans `TransportsEnum` (ex. `CAR_SMALL_PETROL`, `CAR_HYBRID_5`).

## Hors scope

- Ne pas committer / pusher sauf demande explicite
- Ne pas modifier l'API distante
- Ne pas ajouter de dépendances Composer pour ce check (stdlib Python uniquement)
