# Changelog

Tous les changements notables de ce projet sont documentés dans ce fichier.

## [3.0.0] - 2026-12-24

### Supprimé (rupture de compatibilité)

- **TransportsEnum** : les 25 constantes `CAR_SEDAN_*` (IDs `150`–`174`, catégorie « Berline ») sont supprimées. L'API Impact CO₂ les a retirées : elles sont absentes de l'OpenAPI et l'API live renvoie une liste vide pour ces IDs. `TransportEndpoint` lève désormais `InvalidArgumentException` pour ces IDs (issue #4).

### Modifié

- **Dépendances** : mise à jour de `composer.lock` (outils de développement : `sebastian/diff` 7.0.2, `seld/jsonlint` 1.12.5, `staabm/side-effects-detector` 1.0.6). Aucun changement de contrainte dans `composer.json`, `composer audit` ne signale aucune faille.

[3.0.0]: https://github.com/jokod/impactco2-php/compare/2.1.2...3.0.0

## [2.1.2] - 2026-12-18

### Modifié

- **Dépendances** : mise à jour de `composer.lock` (`guzzlehttp/guzzle` 7.19.0 → 7.19.1 ; outils de développement : PHPUnit 12.5.50, PHP-CS-Fixer 3.95.33, Symfony 7.4.27, etc.). Aucun changement de contrainte dans `composer.json`, `composer audit` ne signale aucune faille.

[2.1.2]: https://github.com/jokod/impactco2-php/compare/2.1.1...2.1.2

## [2.1.1] - 2026-12-16

### Sécurité

- **Dépendances** : `guzzlehttp/guzzle` requis en `^7.17.4` (au lieu de `^7.9`) pour exclure les versions touchées par deux avis de sécurité : en-têtes de réponse mal interprétés (GHSA-q8xj-qg45-4pvq, corrigé en 7.17.4) et identifiants de proxy divulgués par le stream handler (GHSA-fhrc-5gm6-wm85, corrigé en 7.17.1). `composer.lock` : Guzzle 7.19.0, `guzzlehttp/psr7` 2.13.8.

[2.1.1]: https://github.com/jokod/impactco2-php/compare/2.1.0...2.1.1

## [2.1.0] - 2026-12-16

### Ajouté

- **TransportsEnum** : nouveaux transports de l'API (OpenAPI) `205`–`212` : `CAMPER_VAN_2`…`CAMPER_VAN_5` (camping-car, 2 à 5 personnes) et `VAN_2`…`VAN_5` (van, 2 à 5 personnes). Détecté par le workflow de parité (issue #3).

### Modifié

- **Script** `verify_api_parity.py` : l'API **live** est l'autorité pour les IDs chauffage et thématiques (sondage avec retries, borne = plus grand ID connu + 3). GitHub `develop` n'est plus qu'un recoupement secondaire (simple note, jamais une erreur : `develop` peut être en avance sur la production).
- **Script** : les avertissements `openapi_heater_lag` / `openapi_heater_stale` existent aussi pour les thématiques (`openapi_thematic_lag` / `openapi_thematic_stale`) ; le sondage chauffage, comme celui des thématiques, dégrade les écarts en avertissement s'il échoue ou ne renvoie aucun ID.
- **Script** : 19 bornes de validation sont sondées en live (`m2`, `month`, `occupencyRate`, `includeConstruction`, `ignoreRadiativeForcing`, `detail`, `category`) et comparées à ce que la lib impose (erreur `validation_drift`).
- **Script** : un slug d'enum thématique dont l'ID n'existe ni dans `/thematiques` ni en live est une erreur (`enum_slug_extra`).
- **Script** : requêtes espacées de 0,5 s (`--delay`, ~55 requêtes en ~35 s), `Retry-After` respecté sur 429/503, marge de sondage ramenée à +3, `User-Agent` identifiant le projet ; `IMPACTCO2_API_KEY` (optionnel, secret du workflow) est envoyée en Bearer à l'API Impact CO₂ uniquement, jamais à GitHub.
- **Script** : budget de temps global (`--budget`, 480 s par défaut) pour rester sous le timeout du workflow ; les erreurs HTTP 4xx ne sont plus rejouées.
- **Script** : code mort retiré, `main()` découpé en fonctions, extraction des clés PHP limitée à la méthode `fromArray` et aux arguments de `parent::__construct`.
- **Tests** : `scripts/tests/` (29 tests hors-ligne, `make test-script`), exécutés par la CI.

### Corrigé

- **Script** `verify_api_parity.py` : le sondage des thématiques réessaie (3 tentatives, timeout 45 s) et distingue « ID inconnu » (HTTP 400/404) d'une panne réseau. Si le sondage échoue, l'écart devient un avertissement (`enum_values_unverified`) au lieu d'une erreur, pour ne plus ouvrir de fausse issue de dérive.

[2.1.0]: https://github.com/jokod/impactco2-php/compare/2.0.0...2.1.0

## [2.0.0] - 2026-11-29

### Modifié (rupture de compatibilité)

- **HTTP** : le client HTTP est désormais typé **PSR-18** (`Psr\Http\Client\ClientInterface`) et les requêtes sont construites via **PSR-17**, au lieu des types Guzzle. Le client par défaut reste Guzzle (timeout 30 s, connexion 10 s) ; il peut être remplacé via les options `http_client` / `request_factory`. `setHttpClient()` / `getHttpClient()` utilisent le type PSR-18 ; nouveaux `setRequestFactory()` / `getRequestFactory()`.
- **Options de requête** : `execute($endpoint, $options)` ne supporte plus que `headers` (PSR-18 n'a pas d'options Guzzle). Timeouts et proxy d'un client personnalisé se règlent sur ce client (le client par défaut garde 30 s / 10 s).
- **Logs** : `monolog/monolog` n'est plus une dépendance ; le logger par défaut est un `Psr\Log\NullLogger` (plus d'écriture sur `stderr`). Passez votre logger PSR-3 via l'option `logger`.
- **Sous-classes** : `createDefaultHttpClient()` retourne `Psr\Http\Client\ClientInterface` et `createDefaultLogger()` retourne `Psr\Log\LoggerInterface` (types de retour désormais déclarés).
- **composer.json** : champ `version` retiré (Packagist lit la version dans les tags git).
- **Dépendances** : `require` = `guzzlehttp/guzzle` et `guzzlehttp/psr7` (client par défaut), `psr/log`, `psr/http-client`, `psr/http-factory` ; `monolog/monolog` est retiré.

### Corrigé

- **HeaterEnum** : réajout des IDs `8` (`PELLET_BOILER_HEATING`) et `9` (`WOOD_BOILER_HEATING`) : l'API live `/chauffage` les accepte, seule l'OpenAPI est en retard. La lib reflète le comportement réel de l'API.
- **TransportEndpoint** : `occupencyRate` accepte un nombre (`int|float`), comme l'OpenAPI (`type: number`).
- **ThematicEnum** : ajout de la thématique `12` (`DELIVERY`, slug `livraison`) : acceptée par `/thematiques/ecv/{id}` en live, absente de l'OpenAPI et de `/thematiques`.
- **TransportEndpoint** : `km = 0` est accepté (l'API renvoie 0 pour chaque transport) ; seul un `km` négatif est rejeté, car l'API renvoie alors des valeurs négatives que l'entité `Transport` refuse.
- **HeaterEndpoint** : une surface `0` est rejetée (l'API renvoie HTTP 400 pour `m2` ≤ 0).
- **Script** `verify_api_parity.py` : pour le chauffage et les thématiques, il tient aussi compte des IDs que l'API accepte réellement mais que sa documentation OpenAPI ne liste pas encore.

[2.0.0]: https://github.com/jokod/impactco2-php/compare/1.3.6...2.0.0

## [1.3.6] - 2026-09-05

### Corrigé

- **Client** : messages d'erreur HTTP explicites (`HTTP 502: …`) en lisant aussi les champs `error` / `message` (ex. erreurs Scalingo), plus seulement `issues`.
- **Client** : 3 tentatives automatiques sur erreurs réseau et HTTP 502/503/504 (backoff court).
- **Client** : suppression du code mort après la boucle de retry ; test d'erreur HTTP avec `issues` tableau — couverture `src/` à 100 %.
- **HeaterEnum** : retrait des IDs `8` / `9` (`PELLET_BOILER_HEATING`, `WOOD_BOILER_HEATING`) absents de l'OpenAPI `/chauffage` — alignement strict sur la doc API (1–7).
- **Script** `verify_api_parity.py` : l'OpenAPI est la seule source de vérité pour les enums (plus d'enrichissement GitHub qui masquait les écarts) ; les valeurs lib hors OpenAPI sont des **erreurs** ; un **avertissement** signale si GitHub/live a des IDs chauffage absents de l'OpenAPI.

[1.3.6]: https://github.com/jokod/impactco2-php/compare/1.3.5...1.3.6

## [1.3.5] - 2026-08-06

### Ajouté

- **TransportsEnum** : constantes pour toutes les variantes détaillées OpenAPI `100–204` (voitures par taille/carburant/occupation, hybrides).
- **CI** : workflow quotidien `api-parity` (parité lib ↔ OpenAPI live, issues GitHub en cas de drift).
- **Script** : `scripts/verify_api_parity.py` (découverte dynamique paths, params, enums, smokes).

### Modifié

- **TransportEndpoint** : validation des IDs via `TransportsEnum::toArray()` (couverture complète de l'OpenAPI).
- **README** : documentation des constantes transport détaillées.

[1.3.5]: https://github.com/jokod/impactco2-php/compare/1.3.4...1.3.5

## [1.3.4] - 2026-08-01

### Ajouté

- **Makefile** : cible `make verify-api` pour lancer le contrôle de parité Impact CO₂.

### Supprimé

- **TransportsEnum** : constante `GNV_BUS` (ID 21) retirée — mode absent de l'OpenAPI et de l'API live `/transport`.
- **TransportEndpoint** : paramètre `numberOfPassenger` retiré — absent de l'OpenAPI `/transport` (alignement strict sur la doc API).

[1.3.4]: https://github.com/jokod/impactco2-php/compare/1.3.3...1.3.4

## [1.3.3] - 2026-07-21

### Ajouté

- **HeaterEnum** : nouveau type `WOOD_BOILER_HEATING` (9) « Chauffage avec une chaudière à bûches », aligné sur l'API `/chauffage`.
- **Skill Cursor** : `verify-impactco2-api` pour auditer la parité avec l'OpenAPI et l'API live Impact CO₂.

### Modifié

- **TransportsEnum** : libellés alignés sur la doc API (ex. trottinette électrique, covoiturage N personnes, voiture thermique).
- **README** : documentation du type « chaudière à bûches » et des libellés transport.

[1.3.3]: https://github.com/jokod/impactco2-php/compare/1.3.2...1.3.3

## [1.3.2] - 2026-07-21

### Corrigé

- **Sécurité** : mise à jour de `guzzlehttp/guzzle` (7.13.1 → 7.15.1), `guzzlehttp/promises` (2.5.0 → 2.5.1) et `guzzlehttp/psr7` (2.12.3 → 2.13.0) dans `composer.lock`.

[1.3.2]: https://github.com/jokod/impactco2-php/compare/1.3.1...1.3.2

## [1.3.1] - 2026-07-02

### Corrigé

- **Client** : masquage de la clé API (`Authorization: Bearer ***`) dans les logs d'erreur.
- **Client** : messages d'erreur réseau génériques (`Unable to connect to Impact CO2 API`) au lieu de relayer les détails Guzzle.
- **Client** : validation de `base_path` (HTTPS obligatoire, hôte `impactco2.fr` uniquement).
- **Client** : timeouts HTTP par défaut (`timeout: 30s`, `connect_timeout: 10s`).
- **Client** : profondeur maximale de `json_decode` limitée à 512.
- **Dépendances** : `phpro/grumphp` déplacé en `require-dev`.

### Ajouté

- **Tests** : couverture complète de `Client.php` (100 % lignes/méthodes), dont `validateBasePath` et les cas d'erreur réseau.

[1.3.1]: https://github.com/jokod/impactco2-php/compare/1.3.0...1.3.1

## [1.3.0] - 2026-07-02

### Ajouté

- **TransportsEnum** : nouveaux modes renvoyés par l'API — `CAMPER_VAN` (31), `LIGHT_MOTORCYCLE` (32), `ELECTRIC_MOPED` (33), `CARGO_BIKE` (34) et `VAN` (35), avec libellés et emojis associés.
- **TransportEndpoint** : nouveau paramètre `numberOfPassenger` (0 à 10) pour le calcul du covoiturage, aligné sur l'API `/transport`.
- **HeaterEnum** : nouveau type `PELLET_BOILER_HEATING` (8) « Chauffage avec une chaudière à granulés ».
- **Tests** : couverture des nouveaux modes de transport, des identifiants détaillés (100-204), du paramètre `numberOfPassenger` et du nouveau type de chauffage.

### Modifié

- **TransportEndpoint** : la validation des transports accepte désormais tout identifiant entier positif (dont les variantes détaillées `100-204` exposées par l'API) au lieu de se limiter aux constantes de `TransportsEnum`. Le message d'erreur reste « Invalid transport identifier: X » pour un identifiant non positif.
- **README** : documentation des nouveaux modes de transport, du paramètre `numberOfPassenger`, du type de chauffage « chaudière à granulés » et des langues réellement supportées.

### Supprimé

- **LanguagesEnum** : retrait de la langue `de` (`DE`), rejetée par l'API (`400`) sur la majorité des endpoints. Langues supportées : `fr`, `en`, `es`.

[1.3.0]: https://github.com/jokod/impactco2-php/compare/1.2.5...1.3.0

## [1.2.5] - 2026-07-02

### Corrigé

- **Sécurité** : mise à jour des dépendances (`composer.lock`) pour corriger une vulnérabilité.

[1.2.5]: https://github.com/jokod/impactco2-php/compare/1.2.4...1.2.5

## [1.2.4] - 2026-06-11

### Modifié

- **Dépendances** : mise à jour de `composer` (montée de `phpunit/phpunit` vers `^12`).
- **Tests** : adaptation de `ClientTest` et `EndpointInterfaceTest` à PHPUnit 12.

[1.2.4]: https://github.com/jokod/impactco2-php/compare/1.2.3...1.2.4

## [1.2.3] - 2026-04-19

### Modifié

- **Dépendances** : montée de `phpunit/phpunit` (Dependabot) et mise à jour de `composer.lock`.

[1.2.3]: https://github.com/jokod/impactco2-php/compare/v1.2.2...1.2.3

## [1.2.2] - 2026-02-03

### Modifié

- **ThematicsEcvEndpoint::transformResponse()** : prise en charge des réponses API en liste (tableau indexé) ; si `data` est une liste, retourne un tableau d'objets `ECV[]`, sinon un seul `ECV`. Gestion explicite de `data` vide ou non-tableau (retour des données brutes).

### Ajouté

- **Tests** : `testTransformResponseWithListDataReturnsArrayOfEcv` dans `ThematicsEcvEndpointTest`.

[1.2.2]: https://github.com/jokod/impactco2-php/compare/v1.2.1...v1.2.2

## [1.2.1] - 2026-02-03

### Modifié

- **ECV::fromArray()** : parsing assoupli pour les réponses API sans champ `name` ou `slug` ; utilisation du slug comme nom de repli, ou valeurs par défaut (`'ecv'`, `'—'`) pour éviter « ECV name cannot be empty » lorsque l'API `/thematiques/ecv/{id}` renvoie une structure incomplète.

### Ajouté

- **Tests** : tests de `transformResponse` dans `TransportEndpointTest`, `ThematicsEcvEndpointTest` ; tests ECV `fromArray` sans `name`/`slug` dans `ECVTest`.

[1.2.1]: https://github.com/jokod/impactco2-php/compare/v1.2.0...v1.2.1

## [1.2.0] - 2026-02-03

### Ajouté

- **ApiResponse** : objet de réponse normalisé avec `getData()` (données hydratées en objets de la librairie) et `getWarning()` (message d'avertissement éventuel).
- **Endpoint::transformResponse()** : méthode pour convertir la réponse API en `ApiResponse`, surchargée dans `ThematicsEndpoint`, `TransportEndpoint` et `ThematicsEcvEndpoint` pour retourner des objets de la librairie.
- **Tests** : `ApiResponseTest`, tests de `transformResponse` dans `EndpointTest` et `ThematicsEndpointTest`.

### Modifié

- **Client::execute()** : retourne désormais une `ApiResponse` (au lieu du tableau brut) ; la réponse est transformée via `$endpoint->transformResponse()`. Les endpoints Thématiques, Transport et Détail thématique (ECV) hydratent automatiquement les données en `Thematic[]`, `Transport[]` et `ECV`.
- **README** : exemples avec `$result->getData()` et `$result->getWarning()` ; format des réponses documenté ; gestion des erreurs corrigée (variable `$endpoint` définie, alias `Impactco2Exception`) ; valeurs de `language` précisées (minuscules / constantes).

[1.2.0]: https://github.com/jokod/impactco2-php/compare/v1.1.0...v1.2.0

## [1.1.0] - 2025-02-03

### Ajouté

- **Endpoint Alimentation** : `AlimentationEndpoint` et `AlimentationCategoryEnum` pour interroger l’API par catégorie (`group`, `rayon`, `popularity`).
- **ThematicsEcvEndpoint** : prise en charge des slugs en plus des IDs (ex. `'mobilier'`, `'transport'`) via `ThematicEnum::getIdFromSlug()` et la propriété `$slugs`.
- **TransportsEnum** : nouvelle constante `WALKING` (30) pour la marche à pied.
- **Entités** : méthodes `fromArray()` et `toArray()` sur `Item`, `Usage`, `Thematic`, `Transport` et `ECV` pour construction et sérialisation depuis les réponses API.
- **Validation** : contrôles dans les constructeurs des entités (`Item`, `Usage`, `Thematic`, `Transport`) avec `InvalidArgumentException` (ID positifs, valeurs non négatives, noms/slugs non vides).
- **Tests** : `AlimentationEndpointTest`, `AlimentationCategoryEnumTest`, `EndpointMultipleCallsTest` et tests unitaires pour les nouvelles validations et méthodes des entités.
- **Coverage** : `make test-coverage` utilise `XDEBUG_MODE=coverage` pour le rapport de couverture.

### Modifié

- **Entités** : `Item`, `Usage`, `Thematic`, `Transport` et `ECV` passent en `readonly` avec constructeur obligatoire ; les setters ont été supprimés.
- **TransportsEnum** : `ON_FOOT` (7) renommé en `BIKE` (vélo) ; libellé « Vélo » et emoji 🚴. « À pied » et 🚶 déplacés sur `WALKING`.
- **Endpoint** : `getPath()` ne modifie plus l’instance ; construction du path dans une variable locale et exclusion des paramètres de requête `null` dans l’URL.
- **ThematicsEcvEndpoint** : constructeur accepte `int|string` (ID ou slug) ; message d’exception : « Invalid thematic ECV identifier or slug ».
- **Enums** : `declare(strict_types=1)` ajouté dans `FoodEnum`, `HeaterEnum`, `ThematicEnum`, `TransportsEnum`.
- **Tests** : adaptations aux nouveaux constructeurs, messages d’exception et types (ex. `999` au lieu de `'invalid_type'` pour Heater/Transport).
- **Version** : 1.0.5 → 1.1.0.

### Supprimé

- **PHPStan** : retiré des dépendances (`require-dev`), de GrumPHP et de la cible `lint` du makefile.
- **Setters** : suppression de tous les setters sur les entités concernées (remplacés par des objets immuables).

[1.1.0]: https://github.com/jokod/impactco2-php/compare/v1.0.5...v1.1.0
