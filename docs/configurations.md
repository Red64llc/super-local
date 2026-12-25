# Configurations

Each file in [`configs/`](../configs) is one configuration: a machine, a model, and the engine that serves it. The Qwen3.8
setups change one thing at a time, so that a difference in the results has one likely cause. The others try more models.

| Configuration | GPU | Model | Engine | Precision | Worst case, 1 hour |
|---|---|---|---|---|---|
| `fr-l40s-qwen3.8-vllm-8bit` | L40S, Scaleway, France | Qwen3.8 27B | vLLM | 8-bit | $2.41 |
| `us-l40s-qwen3.8-vllm-8bit` | L40S, Runpod, US | Qwen3.8 27B | vLLM | 8-bit | $1.79 |
| `us-l40s-qwen3.8-llamacpp-8bit` | L40S, Runpod, US | Qwen3.8 27B | llama.cpp | 8-bit | $1.79 |
| `us-l40s-qwen3.8-llamacpp-4bit` | L40S, Runpod, US | Qwen3.8 27B | llama.cpp | 4-bit | $1.79 |
| `us-3090-qwen3.8-llamacpp-4bit` | RTX 3090, Runpod, US | Qwen3.8 27B | llama.cpp | 4-bit | $0.90 |
| `us-3090-qwen3.8-ollama-4bit` | RTX 3090, Runpod, US | Qwen3.8 27B | Ollama | 4-bit | $0.90 |
| `us-3090-qwen4-llamacpp-4bit` | RTX 3090, Runpod, US | Qwen4 35B-A3B | llama.cpp | 4-bit | $0.90 |
| `us-pro6000-gpt-oss-120b-vllm` | RTX PRO 6000, Runpod, US | gpt-oss-120b | vLLM | 4-bit | $4.19 |
| `us-l40s-qwen4-llamacpp-4bit` | L40S, Runpod, US | Qwen4 35B-A3B | llama.cpp | 4-bit | $1.79 |
| `us-l40s-gemma4-llamacpp-4bit` | L40S, Runpod, US | Gemma 4 31B | llama.cpp | 4-bit | $1.79 |
| `us-l40s-nemotron3.5-llamacpp-4bit` | L40S, Runpod, US | Nemotron 3.5 Lightning 30B-A3B | llama.cpp | 4-bit | $1.79 |
| `us-l40s-kimi-linear-llamacpp-4bit` | L40S, Runpod, US | Kimi Linear 48B-A3B | llama.cpp | 4-bit | $1.79 |
| `us-pro6000-mistral-small4-vllm-4bit` | RTX PRO 6000, Runpod, US | Mistral Small 4 119B | vLLM | 4-bit | $4.19 |
| `fr-l40s-ministral3-vllm-8bit` | L40S, Scaleway, France | Ministral 3 14B | vLLM | 8-bit | $2.41 |

The worst case includes storage and half an hour for a slow delete, at prices read on December 24, 2026.

**Note:** on Scaleway, first copy [our hardened Linux image](how-it-works.md#the-linux-image) into your account, once,
with `uv run bench image`. This has not been tried at Scaleway yet.

To see which ones can start now, use `uv run bench stock`. To add one, see [CONTRIBUTING.md](../CONTRIBUTING.md#add-a-configuration).
