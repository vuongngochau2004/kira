import pytest

from kira.config import Settings
from kira.core.egress import external_services, host_of, is_internal


def test_host_of_urls_and_bare_endpoints() -> None:
    assert host_of("http://TEI:80/v1") == "tei"
    assert host_of("minio:9000") == "minio"
    assert host_of("redis://127.0.0.1:6379/0") == "127.0.0.1"


@pytest.mark.parametrize(
    "host", ["localhost", "tei-embed", "10.0.0.5", "192.168.1.20", "127.0.0.1", "::1",
             "host.docker.internal", "ocr.lan", "models.example.vn"],
)  # fmt: skip
def test_internal_hosts(host: str) -> None:
    assert is_internal(host, {"models.example.vn"})


@pytest.mark.parametrize("host", ["api.openai.com", "8.8.8.8", "evil-example.vn"])
def test_external_hosts(host: str) -> None:
    assert not is_internal(host, {"example.vn", ".example.vn"})


def test_suffix_entries_allow_subdomains_only() -> None:
    assert is_internal("tei.example.vn", {".example.vn"})
    assert not is_internal("example.vn", {".example.vn"})


def test_external_services_names_the_offenders_and_skips_empty_values() -> None:
    services = {"TEI_BASE_URL": "https://tei.example.vn", "LLM_BASE_URL": "https://api.openai.com/v1",
                "OCR_BASE_URL": "", "QDRANT_HOST": "qdrant"}  # fmt: skip
    assert external_services(services, {" TEI.example.vn ", ""}) == [
        "LLM_BASE_URL (api.openai.com)"
    ]


def _settings(**overrides: object) -> Settings:
    values = {"jwt_secret_key": "a-real-secret-value", "app_env": "production",
              "tei_base_url": "http://tei-embed:80", "llm_base_url": "http://vllm:8000/v1",
              "ocr_base_url": "http://ocr:8889"} | overrides  # fmt: skip
    return Settings(_env_file=None, **values)  # type: ignore[call-arg]


def test_production_refuses_an_external_service() -> None:
    with pytest.raises(ValueError, match=r"LLM_BASE_URL \(api.openai.com\)"):
        _settings(llm_base_url="https://api.openai.com/v1")


def test_production_accepts_internal_or_listed_hosts_and_development_is_unchecked() -> None:
    _settings(tei_base_url="https://tei.example.vn", egress_allowed_hosts="tei.example.vn")
    _settings(ocr_enabled=False, ocr_base_url="https://ocr.cloud.com")
    _settings(app_env="development", llm_base_url="https://api.openai.com/v1")
