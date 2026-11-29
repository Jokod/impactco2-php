<?php

declare(strict_types = 1);

namespace Jokod\Impactco2Php;

use GuzzleHttp\Client as GuzzleClient;
use GuzzleHttp\Psr7\HttpFactory;
use Jokod\Impactco2Php\Endpoints\Endpoint;
use Jokod\Impactco2Php\Enum\LanguagesEnum;
use Jokod\Impactco2Php\Exceptions\Exception;
use Jokod\Impactco2Php\Exceptions\InvalidArgumentException;
use Psr\Http\Client\ClientExceptionInterface;
use Psr\Http\Client\ClientInterface;
use Psr\Http\Message\RequestFactoryInterface;
use Psr\Http\Message\RequestInterface;
use Psr\Log\LoggerInterface;
use Psr\Log\NullLogger;

class Client
{
    const API_VERSION = 'v1';
    const API_BASE_PATH = 'https://impactco2.fr/api/' . self::API_VERSION . '/';

    /**
     * Bearer token.
     */
    private ?string $apiKey = null;

    private string $language;

    /**
     * Configuration.
     *
     * @var mixed[] $config
     */
    private array $config;

    private ClientInterface $httpClient;

    private RequestFactoryInterface $requestFactory;

    private LoggerInterface $logger;

    /**
     * Constructor.
     *
     * Supported config keys: `base_path`, `api_key`, `language`, `logger` (PSR-3),
     * `http_client` (PSR-18) and `request_factory` (PSR-17). Without them, Guzzle is used
     * (30 s timeout, 10 s connect timeout). Timeouts and proxies of a custom client are
     * configured on that client.
     *
     * @param mixed[] $config
     */
    public function __construct(array $config = [])
    {
        $this->config = \array_merge([
            'base_path'       => self::API_BASE_PATH,
            'api_key'         => null,
            'language'        => LanguagesEnum::default(),
            'logger'          => null,
            'http_client'     => null,
            'request_factory' => null,
        ], $config);

        if (!\is_null($this->config['api_key']) && \is_string($this->config['api_key'])) {
            $this->setApiKey($this->config['api_key']);
            unset($this->config['api_key']);
        }

        if (!\is_null($this->config['language'])) {
            $this->setLanguage($this->config['language']);
            unset($this->config['language']);
        }

        if (!is_null($this->config['logger'])) {
            $this->setLogger($this->config['logger']);
        } else {
            $this->setLogger($this->createDefaultLogger());
        }
        unset($this->config['logger']);

        if (!is_null($this->config['http_client'])) {
            $this->setHttpClient($this->config['http_client']);
        }
        unset($this->config['http_client']);

        if (!is_null($this->config['request_factory'])) {
            $this->setRequestFactory($this->config['request_factory']);
        }
        unset($this->config['request_factory']);

        $this->config['base_path'] = $this->validateBasePath($this->config['base_path']);
    }

    /**
     * Call the endpoint of the API
     *
     * @param Endpoint $endpoint The config of endpoint to call
     * @param array{headers?: array<string, string|string[]>} $options Additional request options (only `headers` is supported)
     *
     * @return ApiResponse Réponse normalisée (données hydratées en objets de la librairie)
     */
    public function execute(Endpoint $endpoint, array $options = []): ApiResponse
    {
        $path = $this->config['base_path'] . $endpoint->getPath($this->getLanguage());

        $options = $this->addOptions($options);
        $maxAttempts = 3;

        try {
            for ($attempt = 1; $attempt <= $maxAttempts; ++$attempt) {
                try {
                    $response = $this->getHttpClient()->sendRequest($this->createRequest($path, $options));
                    $rawBody = (string) $response->getBody();
                    $statusCode = $response->getStatusCode();
                    $content = json_decode($rawBody, true, 512);

                    if ($statusCode === 200) {
                        return $endpoint->transformResponse(\is_array($content) ? $content : []);
                    }

                    $errorMessage = $this->buildHttpErrorMessage($statusCode, $content, $rawBody);
                    $exception = new Exception($errorMessage);

                    if ($attempt < $maxAttempts && $this->isRetryableStatusCode($statusCode)) {
                        $this->getLogger()->warning('Retrying Impact CO2 API request after HTTP error', [
                            'attempt'     => $attempt,
                            'maxAttempts' => $maxAttempts,
                            'statusCode'  => $statusCode,
                            'message'     => $errorMessage,
                        ]);
                        \usleep(200000 * $attempt);

                        continue;
                    }

                    throw $exception;
                } catch (Exception $e) {
                    throw $e;
                } catch (\Exception | ClientExceptionInterface $e) {
                    if ($attempt < $maxAttempts) {
                        $this->getLogger()->warning('Retrying Impact CO2 API request after network error', [
                            'attempt'     => $attempt,
                            'maxAttempts' => $maxAttempts,
                        ]);
                        \usleep(200000 * $attempt);

                        continue;
                    }

                    throw $e;
                }
            }
        } catch (\Exception | ClientExceptionInterface $e) {
            $this->getLogger()->error('Error during request', [
                'exception' => $e,
                'endpoint'  => $endpoint,
                'options'   => $this->sanitizeOptionsForLog($options),
            ]);

            if ($e instanceof Exception) {
                throw $e;
            }

            throw new Exception('Unable to connect to Impact CO2 API');
        }
    }

    /**
     * Add options to the request.
     *
     * @param array<string, mixed> $options
     *
     * @return array<string, mixed>
     */
    public function addOptions(array $options): array
    {
        $options = \array_merge_recursive([
            'headers' => [
                'Accept'       => 'application/json',
                'Content-Type' => 'application/json',
            ],
        ], $options);

        if (!is_null($this->apiKey)) {
            $options['headers']['Authorization'] = 'Bearer ' . $this->apiKey;
        }

        return $options;
    }

    /**
     * Set a configuration value.
     *
     * @param string $name
     * @param mixed $value
     *
     * @return void
     */
    public function setConfig(string $name, $value): void
    {
        if (!\is_string($name) || $name === '') {
            throw new InvalidArgumentException('Invalid configuration name');
        }

        if ($name === 'base_path') {
            $value = $this->validateBasePath($value);
        }

        $this->config[$name] = $value;
    }

    /**
     * Get a configuration value.
     *
     * @param string $name
     *
     * @return mixed
     */
    public function getConfig($name)
    {
        return $this->config[$name] ?? null;
    }

    /**
     * Set the API key.
     *
     * @param string $apiKey
     */
    public function setApiKey(string $apiKey): void
    {
        $this->apiKey = $apiKey;
    }

    /**
     * Get the API key.
     *
     * @return string|null
     */
    public function getApiKey(): ?string
    {
        return $this->apiKey;
    }

    /**
     * Set the language.
     *
     * @param string $language
     */
    public function setLanguage(string $language): void
    {
        if (!\in_array($language, LanguagesEnum::toArray(), true)) {
            throw new Exception('Invalid language');
        }

        $this->language = $language;
    }

    /**
     * Get the language.
     *
     * @return string
     */
    public function getLanguage(): string
    {
        return $this->language;
    }

    /**
     * Set the HTTP client.
     *
     * @param ClientInterface $httpClient
     *
     * @return void
     */
    public function setHttpClient(ClientInterface $httpClient): void
    {
        $this->httpClient = $httpClient;
    }

    /**
     * Get the HTTP client.
     *
     * @return ClientInterface
     */
    public function getHttpClient(): ClientInterface
    {
        if (!isset($this->httpClient)) {
            $this->httpClient = $this->createDefaultHttpClient();
        }

        return $this->httpClient;
    }

    /**
     * Set the PSR-17 request factory.
     */
    public function setRequestFactory(RequestFactoryInterface $requestFactory): void
    {
        $this->requestFactory = $requestFactory;
    }

    /**
     * Get the PSR-17 request factory.
     */
    public function getRequestFactory(): RequestFactoryInterface
    {
        if (!isset($this->requestFactory)) {
            $this->requestFactory = $this->createDefaultRequestFactory();
        }

        return $this->requestFactory;
    }

    /**
     * Set a logger.
     *
     * @param LoggerInterface $logger
     */
    public function setLogger(LoggerInterface $logger): void
    {
        $this->logger = $logger;
    }

    /**
     * Get the logger.
     *
     * @return LoggerInterface
     */
    public function getLogger(): LoggerInterface
    {
        return $this->logger;
    }

    /**
     * Create the default PSR-18 HTTP client (Guzzle).
     */
    protected function createDefaultHttpClient(): ClientInterface
    {
        return new GuzzleClient([
            'http_errors'     => false,
            'timeout'         => 30,
            'connect_timeout' => 10,
        ]);
    }

    /**
     * Create the default PSR-17 request factory (guzzlehttp/psr7).
     */
    protected function createDefaultRequestFactory(): RequestFactoryInterface
    {
        return new HttpFactory();
    }

    /**
     * Create a default logger (silent).
     */
    protected function createDefaultLogger(): LoggerInterface
    {
        return new NullLogger();
    }

    /**
     * @param array<string, mixed> $options
     */
    private function createRequest(string $uri, array $options): RequestInterface
    {
        $request = $this->getRequestFactory()->createRequest('GET', $uri);

        $headers = $options['headers'] ?? [];
        if (\is_array($headers)) {
            foreach ($headers as $name => $value) {
                $request = $request->withHeader((string) $name, $value);
            }
        }

        return $request;
    }

    /**
     * @param mixed $content
     */
    private function buildHttpErrorMessage(int $statusCode, $content, string $rawBody): string
    {
        $detail = null;

        if (\is_array($content)) {
            foreach (['issues', 'error', 'message'] as $key) {
                if (!isset($content[$key])) {
                    continue;
                }

                if (\is_string($content[$key]) && $content[$key] !== '') {
                    $detail = $content[$key];
                    break;
                }

                if (\is_array($content[$key])) {
                    $encoded = \json_encode($content[$key]);
                    if (\is_string($encoded) && $encoded !== '' && $encoded !== 'null') {
                        $detail = $encoded;
                        break;
                    }
                }
            }
        }

        if ($detail === null) {
            $trimmed = \trim($rawBody);
            if ($trimmed !== '' && !\str_starts_with($trimmed, '<')) {
                $detail = \substr($trimmed, 0, 200);
            }
        }

        if ($detail === null) {
            $detail = 'Unknown error';
        }

        return \sprintf('HTTP %d: %s', $statusCode, $detail);
    }

    private function isRetryableStatusCode(int $statusCode): bool
    {
        return \in_array($statusCode, [502, 503, 504], true);
    }

    /**
     * @param mixed $basePath
     */
    private function validateBasePath($basePath): string
    {
        if (!\is_string($basePath) || $basePath === '') {
            throw new InvalidArgumentException('Invalid base_path: must be a non-empty HTTPS URL');
        }

        $parts = \parse_url($basePath);
        if (
            $parts === false
            || ($parts['scheme'] ?? '') !== 'https'
            || ($parts['host'] ?? '') !== 'impactco2.fr'
        ) {
            throw new InvalidArgumentException('Invalid base_path: must use HTTPS and point to impactco2.fr');
        }

        return $basePath;
    }

    /**
     * @param array<string, mixed> $options
     *
     * @return array<string, mixed>
     */
    private function sanitizeOptionsForLog(array $options): array
    {
        if (isset($options['headers']['Authorization'])) {
            $options['headers']['Authorization'] = 'Bearer ***';
        }

        return $options;
    }
}
