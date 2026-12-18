import asyncio

import pytest

from app import public_api_registry as registry


def _directory():
    return {
        "weather.example": {
            "weather-api": {
                "apiName": "Weather",
                "preferred": "1.0.0",
                "versions": {
                    "1.0.0": {
                        "swaggerUrl": "https://specs.example/weather.json",
                        "info": {
                            "title": "Weather Forecast API",
                            "description": "Current weather and multi-day forecast data.",
                        },
                    }
                },
            }
        },
        "calendar.example": {
            "calendar-api": {
                "apiName": "Calendar",
                "preferred": "2.0.0",
                "versions": {
                    "2.0.0": {
                        "swaggerUrl": "https://specs.example/calendar.json",
                        "info": {
                            "title": "Calendar Events API",
                            "description": "Calendar event management.",
                        },
                    }
                },
            }
        },
    }


def test_query_terms_remove_generic_words_and_keep_capability_terms():
    assert registry._query_terms("Public REST API weather forecast tools") == [
        "weather", "forecast"
    ]


def test_search_public_apis_ranks_matching_openapi_catalogue_entries(monkeypatch):
    async def fake_directory():
        return _directory()

    monkeypatch.setattr(registry, "_load_api_directory", fake_directory)
    results = asyncio.run(registry.search_public_apis("weather forecast", limit=4))

    assert len(results) == 1
    assert results[0]["id"] == "weather.example/weather-api/1.0.0"
    assert results[0]["title"] == "Weather Forecast API"
    assert results[0]["spec_url"] == "https://specs.example/weather.json"


def test_search_public_apis_expands_affiliate_marketing_and_media_terms(monkeypatch):
    directory = {
        "affiliate.example": {
            "affiliate-api": {
                "apiName": "Affiliate API",
                "preferred": "1.0.0",
                "versions": {"1.0.0": {
                    "swaggerUrl": "https://specs.example/affiliate.json",
                    "info": {"title": "Affiliate Reporting API", "description": "Commission statements and affiliate reporting."},
                }},
            }
        },
        "ads.example": {
            "campaign-api": {
                "apiName": "Campaign",
                "preferred": "1.0.0",
                "versions": {"1.0.0": {
                    "swaggerUrl": "https://specs.example/campaign.json",
                    "info": {"title": "Advertising Campaign API", "description": "Marketing campaign analytics."},
                }},
            }
        },
        "media.example": {
            "video-api": {
                "apiName": "Video",
                "preferred": "1.0.0",
                "versions": {"1.0.0": {
                    "swaggerUrl": "https://specs.example/video.json",
                    "info": {"title": "Media Video API", "description": "Animation and video metadata."},
                }},
            }
        },
    }

    async def fake_directory():
        return directory

    monkeypatch.setattr(registry, "_load_api_directory", fake_directory)
    results = asyncio.run(registry.search_public_apis("affiliate marketing video", limit=8))

    assert [item["id"] for item in results] == [
        "ads.example/campaign-api/1.0.0",
        "affiliate.example/affiliate-api/1.0.0",
        "media.example/video-api/1.0.0",
    ]


def _weather_spec():
    return {
        "openapi": "3.0.3",
        "info": {"title": "Weather API", "version": "1.0.0"},
        "servers": [{"url": "https://api.weather.example/v1"}],
        "security": [{"apiKeyAuth": []}],
        "components": {
            "securitySchemes": {
                "apiKeyAuth": {
                    "type": "apiKey",
                    "in": "header",
                    "name": "X-API-Key",
                }
            }
        },
        "paths": {
            "/public": {
                "get": {
                    "operationId": "get_public_weather",
                    "summary": "Get public weather information",
                    "security": [],
                    "responses": {"200": {"description": "OK"}},
                }
            },
            "/private": {
                "get": {
                    "operationId": "get_private_weather",
                    "summary": "Get account weather",
                    "responses": {"200": {"description": "OK"}},
                }
            },
            "/key": {
                "get": {
                    "operationId": "get_key_weather",
                    "summary": "Get keyed weather",
                    "security": [],
                    "parameters": [{
                        "name": "api_key",
                        "in": "query",
                        "required": True,
                        "schema": {"type": "string"},
                    }],
                    "responses": {"200": {"description": "OK"}},
                }
            },
            "/alerts": {
                "post": {
                    "operationId": "create_weather_alert",
                    "summary": "Create a weather alert",
                    "security": [],
                    "requestBody": {
                        "required": True,
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "properties": {"message": {"type": "string"}},
                                }
                            }
                        },
                    },
                    "responses": {"201": {"description": "Created"}},
                }
            },
        },
    }


def _candidate():
    return {
        "id": "weather.example/weather-api/1.0.0",
        "provider": "weather.example",
        "service": "weather-api",
        "version": "1.0.0",
        "title": "Weather Forecast API",
        "description": "Public forecasts",
        "spec_url": "https://specs.example/weather.json",
    }


def test_resolve_public_api_imports_only_explicitly_unauthenticated_operations(monkeypatch):
    async def fake_fetch(url, allow_private_network=False):
        assert url == "https://specs.example/weather.json"
        assert allow_private_network is False
        return _weather_spec()

    async def safe_destination(url, allow_private_network=False):
        assert url == "https://api.weather.example/v1"
        assert allow_private_network is False

    monkeypatch.setattr(registry, "fetch_openapi_document", fake_fetch)
    monkeypatch.setattr(registry, "_assert_safe_destination", safe_destination)
    base_url, filtered, operations = asyncio.run(
        registry.resolve_public_api_spec(_candidate())
    )

    assert base_url == "https://api.weather.example/v1"
    assert set(filtered["paths"]) == {"/public", "/alerts"}
    assert {item["operation_id"] for item in operations} == {
        "get_public_weather", "create_weather_alert"
    }
    assert all(item["method"] in {"GET", "POST"} for item in operations)


def test_resolve_public_api_rejects_all_auth_required_operations(monkeypatch):
    async def fake_fetch(url, allow_private_network=False):
        spec = _weather_spec()
        spec["paths"] = {
            "/private": {
                "get": {
                    "operationId": "get_private_weather",
                    "summary": "Private weather",
                    "responses": {"200": {"description": "OK"}},
                }
            }
        }
        return spec

    async def safe_destination(url, allow_private_network=False):
        return None

    monkeypatch.setattr(registry, "fetch_openapi_document", fake_fetch)
    monkeypatch.setattr(registry, "_assert_safe_destination", safe_destination)
    with pytest.raises(ValueError, match="requires credentials"):
        asyncio.run(registry.resolve_public_api_spec(_candidate()))


@pytest.mark.parametrize("server_url", [
    "http://api.weather.example/v1",
    "https://user:password@api.weather.example/v1",
    "https://api.weather.example/v1?tenant=abc",
    "https://api.weather.example/{tenant}/v1",
    "https://api.weather.example:8443/v1",
])
def test_resolve_public_api_rejects_non_public_server_urls(monkeypatch, server_url):
    async def fake_fetch(url, allow_private_network=False):
        spec = _weather_spec()
        spec["servers"] = [{"url": server_url}]
        return spec

    async def safe_destination(url, allow_private_network=False):
        raise AssertionError("Unsafe server URLs must be rejected before DNS resolution.")

    monkeypatch.setattr(registry, "fetch_openapi_document", fake_fetch)
    monkeypatch.setattr(registry, "_assert_safe_destination", safe_destination)
    with pytest.raises(ValueError):
        asyncio.run(registry.resolve_public_api_spec(_candidate()))


def test_resolve_public_api_rejects_api_key_parameters_at_path_level(monkeypatch):
    async def fake_fetch(url, allow_private_network=False):
        spec = _weather_spec()
        spec["paths"] = {
            "/public": {
                "parameters": [{
                    "name": "X-API-Key",
                    "in": "header",
                    "required": True,
                    "schema": {"type": "string"},
                }],
                "get": {
                    "operationId": "get_public_weather",
                    "summary": "Public weather",
                    "security": [],
                    "responses": {"200": {"description": "OK"}},
                },
            }
        }
        return spec

    async def safe_destination(url, allow_private_network=False):
        return None

    monkeypatch.setattr(registry, "fetch_openapi_document", fake_fetch)
    monkeypatch.setattr(registry, "_assert_safe_destination", safe_destination)
    with pytest.raises(ValueError, match="requires credentials"):
        asyncio.run(registry.resolve_public_api_spec(_candidate()))

def test_resolve_public_api_rejects_referenced_api_key_parameters(monkeypatch):
    async def fake_fetch(url, allow_private_network=False):
        spec = _weather_spec()
        spec["components"]["parameters"] = {
            "ApiKey": {
                "name": "X-API-Key",
                "in": "header",
                "required": True,
                "schema": {"type": "string"},
            }
        }
        spec["paths"] = {
            "/public": {
                "parameters": [{"$ref": "#/components/parameters/ApiKey"}],
                "get": {
                    "operationId": "get_weather_by_ref",
                    "summary": "Get weather",
                    "security": [],
                    "responses": {"200": {"description": "OK"}},
                },
            }
        }
        return spec

    async def safe_destination(url, allow_private_network=False):
        return None

    monkeypatch.setattr(registry, "fetch_openapi_document", fake_fetch)
    monkeypatch.setattr(registry, "_assert_safe_destination", safe_destination)
    with pytest.raises(ValueError, match="requires credentials"):
        asyncio.run(registry.resolve_public_api_spec(_candidate()))


def test_resolve_public_api_rejects_credentials_hidden_in_json_body_schema(monkeypatch):
    async def fake_fetch(url, allow_private_network=False):
        spec = _weather_spec()
        spec["paths"] = {
            "/public": {
                "post": {
                    "operationId": "create_request_with_api_key",
                    "summary": "Create request",
                    "security": [],
                    "requestBody": {
                        "required": True,
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "properties": {
                                        "query": {"type": "string"},
                                        "apiKey": {"type": "string"},
                                    },
                                }
                            }
                        },
                    },
                    "responses": {"200": {"description": "OK"}},
                }
            }
        }
        return spec

    async def safe_destination(url, allow_private_network=False):
        return None

    monkeypatch.setattr(registry, "fetch_openapi_document", fake_fetch)
    monkeypatch.setattr(registry, "_assert_safe_destination", safe_destination)
    with pytest.raises(ValueError, match="requires credentials"):
        asyncio.run(registry.resolve_public_api_spec(_candidate()))

def test_resolve_public_api_rejects_nested_credentials_via_schema_reference(monkeypatch):
    async def fake_fetch(url, allow_private_network=False):
        spec = _weather_spec()
        spec["components"]["schemas"] = {
            "Query": {
                "type": "object",
                "properties": {
                    "filters": {"$ref": "#/components/schemas/PrivateFilters"}
                },
            },
            "PrivateFilters": {
                "type": "object",
                "properties": {"accessToken": {"type": "string"}},
            },
        }
        spec["paths"] = {
            "/search": {
                "post": {
                    "operationId": "search_weather",
                    "summary": "Search weather",
                    "security": [],
                    "requestBody": {
                        "required": True,
                        "content": {
                            "application/json": {
                                "schema": {"$ref": "#/components/schemas/Query"}
                            }
                        },
                    },
                    "responses": {"200": {"description": "OK"}},
                }
            }
        }
        return spec

    async def safe_destination(url, allow_private_network=False):
        return None

    monkeypatch.setattr(registry, "fetch_openapi_document", fake_fetch)
    monkeypatch.setattr(registry, "_assert_safe_destination", safe_destination)
    with pytest.raises(ValueError, match="requires credentials"):
        asyncio.run(registry.resolve_public_api_spec(_candidate()))

