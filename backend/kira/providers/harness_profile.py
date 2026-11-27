"""Build a profile for the pinned sdk-minimal runtime and KIRA's stdio tools."""


def scoped_profile(
    model: str, base_url: str, key_env: str, prompt: str, plugin_id: str, mcp: dict
) -> list[dict]:
    disabled = (
        "llm-deepseek",
        "tool-fs",
        "tool-working-directory",
        "persistent-bash",
        "persistent-pwsh",
        "mcp-resources",
        "compaction-basic",
        "image-offload",
    )
    provider = {
        "api": "openai-completions",
        "baseURL": base_url,
        "apiKeyEnv": key_env,
        "retryPolicy": {"mode": "normal", "maxRetries": 0},
        "models": [{"id": model}],
    }
    return [
        *[{"id": plugin, "disabled": True} for plugin in disabled],
        {"id": "system-prompt", "config": {"personaPrefix": prompt}},
        {
            "insert": [
                {
                    "id": "kira-model",
                    "name": "@deepseek-ai/dsh-llm-pi-ai",
                    "config": {"providers": {"kira": provider}},
                },
                {"id": plugin_id, "name": "@deepseek-ai/dsh-mcp-client", "config": mcp},
            ]
        },
    ]
