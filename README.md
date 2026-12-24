![ImpactCO2 Logo](./docs/images/impactco2_logo.webp)

[![Latest Version on Packagist](https://img.shields.io/packagist/v/jokod/impactco2-php.svg?style=flat-square)](https://packagist.org/packages/jokod/impactco2-php) [![Total Downloads](https://img.shields.io/packagist/dt/jokod/impactco2-php.svg?style=flat-square)](https://packagist.org/packages/jokod/impactco2-php) [![License](https://img.shields.io/packagist/l/jokod/impactco2-php.svg?style=flat-square)](https://packagist.org/packages/jokod/impactco2-php) [![GitHub release](https://img.shields.io/github/v/release/Jokod/impactco2-php?style=flat-square&sort=semver)](https://github.com/Jokod/impactco2-php/releases)

# 🌍 ImpactCO2 PHP Client

Une librairie PHP simple et robuste pour interagir avec l'API ImpactCO2 de l'ADEME. Calculez facilement l'empreinte carbone de vos activités (transport, chauffage, alimentation, etc.) directement depuis votre application PHP.

Retrouvez le projet ainsi que la documentation officielle de l'API ImpactCO2 sur [impactco2.fr](https://impactco2.fr/).

## 📋 Table des matières

- [Prérequis](#-prérequis)
- [Installation](#-installation)
- [Démarrage rapide](#-démarrage-rapide)
- [Utilisation détaillée](#-utilisation-détaillée)
  - [Configuration du client](#configuration-du-client)
  - [Transport](#1-transport)
  - [Chauffage](#2-chauffage)
  - [Fruits et légumes](#3-fruits-et-légumes)
  - [Thématiques](#4-thématiques)
  - [Détail d'une thématique](#5-détail-dune-thématique)
  - [Alimentation](#6-alimentation)
- [Gestion des erreurs](#-gestion-des-erreurs)
- [Migration de 1.x vers 2.0](#-migration-de-1x-vers-20)
- [Tests](#-tests)
- [Contribuer](#-contribuer)
- [Licence](#-licence)

## 🔧 Prérequis

- **PHP 8.3** ou supérieur
- Extension **JSON** activée
- **Composer** pour la gestion des dépendances

## 📦 Installation

Installez la librairie via Composer :

```bash
composer require jokod/impactco2-php
```

La librairie installe **Guzzle** et l'utilise par défaut (timeout 30 s, connexion 10 s). Elle ne dépend d'aucun framework : le client HTTP reste remplaçable par n'importe quelle implémentation **PSR-18** (et **PSR-17** pour les requêtes) via les options `http_client` et `request_factory` (voir ci-dessous).

## 🚀 Démarrage rapide

Voici un exemple simple pour calculer les émissions CO₂e d'un trajet en voiture :

```php
<?php

require 'vendor/autoload.php';

use Jokod\Impactco2Php\Client;
use Jokod\Impactco2Php\Endpoints\TransportEndpoint;
use Jokod\Impactco2Php\Enum\TransportsEnum;

// Créer le client
$client = new Client();

// Calculer les émissions pour un trajet de 100 km en voiture
$endpoint = new TransportEndpoint(100, [TransportsEnum::CAR]);
$result = $client->execute($endpoint);

// $result est une ApiResponse : getData() retourne les données (objets de la librairie), getWarning() un éventuel avertissement
foreach ($result->getData() as $transport) {
    echo $transport->getName() . ' : ' . $transport->getValue() . ' kg CO2e' . PHP_EOL;
}
```

## 📚 Utilisation détaillée

### Configuration du client

Le client peut être configuré avec plusieurs options :

```php
use Jokod\Impactco2Php\Client;
use Jokod\Impactco2Php\Enum\LanguagesEnum;

$client = new Client([
    'api_key'  => 'votre_cle_api',     // Optionnel - Clé API si nécessaire
    'language' => LanguagesEnum::FR     // Optionnel - Langue (FR, EN, ES)
]);
```

**Options disponibles :**

| Option | Type | Défaut | Description |
|--------|------|--------|-------------|
| `api_key` | `string\|null` | `null` | Clé API (si requis par l'API) |
| `language` | `string` | `'fr'` | Langue des résultats. Valeurs : `fr`, `en`, `es` (minuscules) ou constantes `LanguagesEnum::FR`, `LanguagesEnum::EN`, `LanguagesEnum::ES`. |
| `logger` | `LoggerInterface\|null` | `NullLogger` | Logger PSR-3 qui reçoit les avertissements (tentatives) et erreurs de la librairie. Aucun log par défaut |
| `http_client` | `Psr\Http\Client\ClientInterface\|null` | Client Guzzle (timeout 30 s, connexion 10 s) | Client HTTP PSR-18. Les timeouts et le proxy d'un client personnalisé se configurent sur ce client |
| `request_factory` | `Psr\Http\Message\RequestFactoryInterface\|null` | `GuzzleHttp\Psr7\HttpFactory` | Factory PSR-17 pour construire les requêtes |

Exemple avec un client et un logger fournis :

```php
$client = new Client([
    'http_client' => $psr18Client,  // n'importe quel Psr\Http\Client\ClientInterface
    'logger'      => $psr3Logger,   // n'importe quel Psr\Log\LoggerInterface
]);
```

> `execute($endpoint, $options)` accepte uniquement `['headers' => [...]]` comme options de requête.

**Format des réponses :** `execute()` retourne toujours une `ApiResponse` avec :
- `getData()` : les données (objets de la librairie selon l'endpoint : `Thematic[]`, `Transport[]`, `ECV`, ou tableau brut pour Alimentation, Chauffage, Fruits et légumes)
- `getWarning()` : message d'avertissement éventuel renvoyé par l'API (`null` si absent)

### 1. Transport

Calculez les émissions de CO₂e pour différents moyens de transport sur une distance donnée.

#### Exemple basique

```php
use Jokod\Impactco2Php\Endpoints\TransportEndpoint;
use Jokod\Impactco2Php\Enum\TransportsEnum;

// Comparer plusieurs transports pour 50 km
$endpoint = new TransportEndpoint(
    distance: 50,
    transports: [
        TransportsEnum::CAR,
        TransportsEnum::ELECTRIC_CAR,
        TransportsEnum::TGV,
        TransportsEnum::PLANE
    ]
);

$result = $client->execute($endpoint);
// $result->getData() : tableau d'objets Transport
```

#### Exemple avancé avec toutes les options

```php
$endpoint = new TransportEndpoint(
    distance: 100,                          // Distance en km (≥ 0)
    transports: [TransportsEnum::CAR],      // Liste des transports (optionnel)
    displayAll: false,                      // Afficher tous les transports pertinents
    occupencyRate: 2,                       // Taux de remplissage moyen du véhicule (nombre de 1 à 11, ex. 1.5)
    includeConstruction: 1,                 // Inclure les émissions de construction (0 ou 1)
    ignoreRadiativeForcing: 0               // Ignorer le forçage radiatif avion (0 ou 1)
);
```

> **Identifiants de transport** : `TransportsEnum` couvre l'intégralité des IDs exposés par l'OpenAPI, y compris les variantes détaillées `100`–`149` et `175`–`212` (voitures par taille/carburant/occupation, hybrides). Les IDs `150`–`174` (catégorie « Berline ») ont été retirés de l'API. Ex. : `TransportsEnum::CAR_SMALL_PETROL` (100), `TransportsEnum::CAR_HYBRID_5` (204).

#### Transports disponibles

```php
TransportsEnum::PLANE                    // Avion
TransportsEnum::TGV                      // TGV
TransportsEnum::INTERCITY                // Intercités
TransportsEnum::CAR                      // Voiture thermique
TransportsEnum::ELECTRIC_CAR             // Voiture électrique
TransportsEnum::BUS                      // Autocar thermique
TransportsEnum::THERMAL_BUS              // Bus thermique
TransportsEnum::ELECTRIC_BUS             // Bus électrique
TransportsEnum::TRAMWAY                  // Tramway
TransportsEnum::METRO                    // Métro
TransportsEnum::RER_TRANSILIEN           // RER ou Transilien
TransportsEnum::TER                      // TER
TransportsEnum::WALKING                  // Marche
TransportsEnum::BIKE                     // Vélo
TransportsEnum::SCOOTER                  // Scooter thermique
TransportsEnum::ELECTRIC_SCOOTER         // Trottinette à assistance électrique
TransportsEnum::MOTORCYCLE               // Moto thermique (> 250 cm³)
TransportsEnum::ELECTRIC_BIKE            // Vélo à assistance électrique
TransportsEnum::CARPOOLING_1             // Covoiturage thermique (2 personnes)
TransportsEnum::CARPOOLING_2             // Covoiturage thermique (3 personnes)
TransportsEnum::CARPOOLING_3             // Covoiturage thermique (4 personnes)
TransportsEnum::CARPOOLING_4             // Covoiturage thermique (5 personnes)
TransportsEnum::ELECTRIC_CARPOOLING_1    // Covoiturage électrique (2 personnes)
TransportsEnum::ELECTRIC_CARPOOLING_2    // Covoiturage électrique (3 personnes)
TransportsEnum::ELECTRIC_CARPOOLING_3    // Covoiturage électrique (4 personnes)
TransportsEnum::ELECTRIC_CARPOOLING_4    // Covoiturage électrique (5 personnes)
TransportsEnum::CAMPER_VAN               // Camping-car
TransportsEnum::LIGHT_MOTORCYCLE         // Moto thermique (<= 250 cm³)
TransportsEnum::ELECTRIC_MOPED           // Scooter électrique
TransportsEnum::CARGO_BIKE               // Vélo cargo triporteur
TransportsEnum::VAN                      // Van
TransportsEnum::CAR_SMALL_PETROL         // Voiture - Petite - Essence (100)
TransportsEnum::CAR_HYBRID               // Voiture hybride (200)
TransportsEnum::CAR_HYBRID_5             // Voiture hybride (5 personnes) (204)
// … toutes les variantes 100–149 et 175–212 : TransportsEnum::toArray()
```

### 2. Chauffage

Calculez les émissions de CO₂e pour le chauffage d'une surface donnée.

```php
use Jokod\Impactco2Php\Endpoints\HeaterEndpoint;
use Jokod\Impactco2Php\Enum\HeaterEnum;

// Comparer différents types de chauffage pour 80 m²
$endpoint = new HeaterEndpoint(
    surface: 80,                            // Surface en m², > 0 (optionnel, défaut: 63)
    types: [
        HeaterEnum::GAS_HEATING,
        HeaterEnum::ELECTRIC_HEATING,
        HeaterEnum::HEAT_PUMP_HEATING
    ]
);

$result = $client->execute($endpoint);
// $result->getData() : tableau brut (structure renvoyée par l'API)
```

#### Types de chauffage disponibles

```php
HeaterEnum::GAS_HEATING              // Chauffage au gaz
HeaterEnum::FUEL_OIL_HEATING         // Chauffage au fioul
HeaterEnum::ELECTRIC_HEATING         // Chauffage électrique
HeaterEnum::HEAT_PUMP_HEATING        // Pompe à chaleur
HeaterEnum::PELLET_STOVE_HEATING     // Poêle à granulés
HeaterEnum::WOOD_STOVE_HEATING       // Poêle à bois
HeaterEnum::DISTRICT_HEATING         // Réseau de chaleur
HeaterEnum::PELLET_BOILER_HEATING    // Chaudière à granulés
HeaterEnum::WOOD_BOILER_HEATING      // Chaudière à bûches
```

### 3. Fruits et légumes

Obtenez les émissions des fruits et légumes de saison.

```php
use Jokod\Impactco2Php\Endpoints\FruitsVegetables;
use Jokod\Impactco2Php\Enum\FoodEnum;

// Fruits et légumes du mois de juin
$endpoint = new FruitsVegetables(
    month: 6,                               // Mois (1-12, optionnel, défaut: mois courant)
    categories: [
        FoodEnum::FRUITS,
        FoodEnum::VEGETABLES
    ]
);

$result = $client->execute($endpoint);
// $result->getData() : tableau brut (fruits et légumes du mois)
```

#### Catégories disponibles

```php
FoodEnum::FRUITS                     // Fruits
FoodEnum::VEGETABLES                 // Légumes
FoodEnum::HERBS                      // Herbes aromatiques
FoodEnum::PASTA_RICE_CEREALS         // Pâtes, riz et céréales
FoodEnum::POTATOES_TUBERS            // Pommes de terre et tubercules
FoodEnum::NUTS_SEEDS                 // Fruits à coque et graines
```

### 4. Thématiques

Listez toutes les thématiques disponibles dans l'API. Les données sont retournées sous forme d'objets `Thematic`.

```php
use Jokod\Impactco2Php\Endpoints\ThematicsEndpoint;

$endpoint = new ThematicsEndpoint();
$result = $client->execute($endpoint);

// Parcourir les thématiques (objets de la librairie)
foreach ($result->getData() as $thematic) {
    echo $thematic->getName() . PHP_EOL;
}
if ($result->getWarning() !== null) {
    echo 'Avertissement : ' . $result->getWarning();
}
```

### 5. Détail d'une thématique

Obtenez les émissions détaillées pour une thématique spécifique (ECV - Empreinte Carbone sur le cycle de Vie).

```php
use Jokod\Impactco2Php\Endpoints\ThematicsEcvEndpoint;
use Jokod\Impactco2Php\Enum\ThematicEnum;

// Obtenir le détail de la thématique "meubles"
$endpoint = new ThematicsEcvEndpoint(
    id: ThematicEnum::FURNITURE,
    detail: 1                               // 0 = total uniquement, 1 = détail complet
);

$result = $client->execute($endpoint);
// $result->getData() : un objet ECV (détail de la thématique)
```

#### Thématiques disponibles

```php
ThematicEnum::NUMERIC                    // Numérique
ThematicEnum::MEAL                       // Repas
ThematicEnum::DRINK                      // Boissons
ThematicEnum::TRANSPORT                  // Transport
ThematicEnum::CLOTHING                   // Habillement
ThematicEnum::APPLIANCE                  // Électroménager
ThematicEnum::FURNITURE                  // Meubles
ThematicEnum::HEATING                    // Chauffage
ThematicEnum::FRUITS_AND_VEGETABLES      // Fruits et légumes
ThematicEnum::DIGITAL_USAGE              // Usages numériques
ThematicEnum::DELIVERY                   // Livraison
ThematicEnum::CASE_STUDIES               // Études de cas
```

### 6. Alimentation

Obtenez les émissions par kg d'aliments, classées par catégorie.

```php
use Jokod\Impactco2Php\Endpoints\AlimentationEndpoint;
use Jokod\Impactco2Php\Enum\AlimentationCategoryEnum;

// Par groupes d'aliments (viandes, poissons, produits laitiers...)
$endpoint = new AlimentationEndpoint(AlimentationCategoryEnum::GROUP);
$result = $client->execute($endpoint);

// Par rayons du magasin (boucherie, rayon frais...)
$endpoint = new AlimentationEndpoint(AlimentationCategoryEnum::RAYON);
$result = $client->execute($endpoint);

// Les 10 aliments les plus consommés en France
$endpoint = new AlimentationEndpoint(AlimentationCategoryEnum::POPULARITY);
$result = $client->execute($endpoint);
// $result->getData() : tableau brut selon la catégorie
```

#### Catégories disponibles

```php
AlimentationCategoryEnum::GROUP          // Groupes d'aliments (viandes, poissons, etc.)
AlimentationCategoryEnum::RAYON          // Rayons du magasin
AlimentationCategoryEnum::POPULARITY     // Aliments les plus consommés
```

## ⚠️ Gestion des erreurs

La librairie utilise des exceptions pour gérer les erreurs :

```php
use Jokod\Impactco2Php\Endpoints\TransportEndpoint;
use Jokod\Impactco2Php\Enum\TransportsEnum;
use Jokod\Impactco2Php\Exceptions\InvalidArgumentException;
use Jokod\Impactco2Php\Exceptions\Exception as Impactco2Exception;

// Validation des paramètres (ex. identifiant de transport inconnu)
try {
    $endpoint = new TransportEndpoint(100, [0]);
} catch (InvalidArgumentException $e) {
    echo "Paramètre invalide : " . $e->getMessage();
    return;
}

// Appel API avec un endpoint valide
$endpoint = new TransportEndpoint(100, [TransportsEnum::CAR]);
try {
    $result = $client->execute($endpoint);
} catch (Impactco2Exception $e) {
    echo "Erreur API : " . $e->getMessage();
}
```

En cas d'erreur réseau ou de réponse HTTP 502, 503 ou 504, le client réessaie automatiquement jusqu'à 3 fois (courte pause entre chaque tentative) avant de lever l'exception. Chaque tentative est signalée au logger PSR-3 s'il est configuré.

**Types d'exceptions :**

- `InvalidArgumentException` : Paramètres invalides (distance négative, enum inconnu, etc.)
- `Jokod\Impactco2Php\Exceptions\Exception` : Erreurs de communication avec l'API (à ne pas confondre avec `\Exception` native PHP ; utiliser un alias comme `Impactco2Exception` pour plus de clarté)

## 🔄 Migration de 1.x vers 2.0

La version 2.0 repose sur les interfaces PSR (client HTTP PSR-18, requêtes PSR-17, logger PSR-3). Guzzle reste le client par défaut : **si vous utilisiez `new Client()` sans option, rien à changer**, sauf les logs. Sinon :

| Avant (1.x) | Maintenant (2.0) |
|-------------|------------------|
| Logs sur `stderr` par défaut (Monolog) | Aucun log par défaut. Passez votre logger : `new Client(['logger' => $psr3Logger])` |
| `execute($endpoint, ['timeout' => 5])` (options Guzzle) | Seul `['headers' => [...]]` est pris en compte. Réglez le timeout sur le client : `new Client(['http_client' => new \GuzzleHttp\Client(['timeout' => 5])])` |
| `setHttpClient(GuzzleHttp\ClientInterface)` | `setHttpClient(Psr\Http\Client\ClientInterface)` (un `GuzzleHttp\Client` convient) |
| Sous-classe qui surcharge `createDefaultHttpClient()` ou `createDefaultLogger()` sans type de retour | Déclarez les types de retour `Psr\Http\Client\ClientInterface` et `Psr\Log\LoggerInterface` |
| `monolog/monolog` installé avec la librairie | Plus installé : ajoutez-le à votre projet si vous en avez besoin |

Autres changements : les chauffages `8` et `9` et la thématique `12` sont disponibles, `occupencyRate` accepte un nombre décimal, et une surface `0` ou une distance négative est refusée par la librairie. Détails dans le [CHANGELOG](./CHANGELOG.md).

## 🧪 Tests

Exécutez les tests unitaires avec PHPUnit :

```bash
# Installer les dépendances
composer install

# Lancer tous les tests
make test
# ou
./vendor/bin/phpunit

# Avec couverture de code (rapport HTML dans var/coverage)
make test-coverage
```

## 🛠️ Contribuer

Les contributions sont les bienvenues ! Voici comment participer :

1. Forkez le projet
2. Créez une branche pour votre fonctionnalité (`git checkout -b feature/AmazingFeature`)
3. Committez vos changements (`git commit -m 'Add some AmazingFeature'`)
4. Pushez vers la branche (`git push origin feature/AmazingFeature`)
5. Ouvrez une Pull Request

### Normes de code

Le projet utilise :
- **PHP-CS-Fixer** pour le formatage du code
- **GrumPHP** pour les hooks git
- **PHPUnit** pour les tests

```bash
# Vérifier le formatage
make lint

# Corriger automatiquement
make fix

# Lancer les tests
make test

# Vérifier l'alignement avec l'API Impact CO₂ (OpenAPI + API live)
make verify-api

# Tests hors-ligne du script de vérification
make test-script
```

## 📄 Licence

Ce projet est sous licence [MIT](https://opensource.org/licenses/MIT).

## 🔗 Liens utiles

- [Documentation officielle ImpactCO2](https://impactco2.fr/)
- [API ImpactCO2](https://impactco2.fr/doc/api)
- [Package Packagist](https://packagist.org/packages/jokod/impactco2-php)
- [Repository GitHub](https://github.com/jokod/impactco2-php)

## 💬 Support

Si vous rencontrez un problème ou avez une question :

- Ouvrez une [issue sur GitHub](https://github.com/jokod/impactco2-php/issues)
- Consultez la [documentation de l'API](https://impactco2.fr/doc/api)

---

Développé avec 💚 pour contribuer à la transition écologique
