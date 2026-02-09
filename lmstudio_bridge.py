#!/usr/bin/env python3
from mcp.server.fastmcp import FastMCP
import requests
import json
import sys
import base64
import re
from typing import List, Dict, Any, Optional

# Initialize FastMCP server
mcp = FastMCP("lmstudio-bridge")

# LM Studio settings: base sin trailing slash; v1 nativa = /api/v1, OpenAI compat = /v1
LMSTUDIO_API_BASE = "http://localhost:1234"
API_V1 = f"{LMSTUDIO_API_BASE}/api/v1"
OPENAI_COMPAT = f"{LMSTUDIO_API_BASE}/v1"
DEFAULT_MODEL = "default"

# In-memory log buffer for bridge logs (optional inspection via MCP)
_LOG_LEVEL = "INFO"  # DEBUG | INFO | WARNING | ERROR
_BRIDGE_LOGS: List[Dict[str, str]] = []
_MAX_LOG_ENTRIES = 500


def _bridge_log(level: str, message: str):
    """Internal: append to bridge log buffer and optionally print to stderr."""
    levels = {"DEBUG": 0, "INFO": 1, "WARNING": 2, "ERROR": 3}
    if levels.get(level, 0) < levels.get(_LOG_LEVEL, 0):
        return
    entry = {"level": level, "message": message}
    _BRIDGE_LOGS.append(entry)
    if len(_BRIDGE_LOGS) > _MAX_LOG_ENTRIES:
        _BRIDGE_LOGS.pop(0)
    print(f"{level}: {message}", file=sys.stderr)


def log_error(message: str):
    _bridge_log("ERROR", message)


def log_info(message: str):
    _bridge_log("INFO", message)


def log_debug(message: str):
    _bridge_log("DEBUG", message)

def _api_headers() -> Dict[str, str]:
    """Headers for LM Studio API (optional auth via env LM_API_TOKEN)."""
    import os
    token = os.environ.get("LM_API_TOKEN")
    if token:
        return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    return {"Content-Type": "application/json"}


@mcp.tool()
async def health_check() -> str:
    """Check if LM Studio API is accessible.
    
    Returns:
        A message indicating whether the LM Studio API is running.
    """
    try:
        # Prefer v1 native list; fallback to OpenAI compat list
        for base, path in [(API_V1, "/models"), (OPENAI_COMPAT, "/models")]:
            try:
                r = requests.get(f"{base}{path}", headers=_api_headers(), timeout=5)
                if r.status_code == 200:
                    return "LM Studio API is running and accessible."
            except Exception:
                continue
        return "LM Studio API did not respond successfully."
    except Exception as e:
        return f"Error connecting to LM Studio API: {str(e)}"


@mcp.tool()
async def list_models(use_v1: bool = True) -> str:
    """List all available models in LM Studio (downloaded and optionally loaded state).
    
    Args:
        use_v1: If True (default), use LM Studio v1 API for rich info (loaded instances, capabilities).
                If False, use OpenAI-compatible /v1/models (simpler list).
    
    Returns:
        A formatted list of available models with type, key, loaded state, and capabilities when use_v1=True.
    """
    try:
        if use_v1:
            response = requests.get(f"{API_V1}/models", headers=_api_headers(), timeout=15)
            if response.status_code != 200:
                return f"Failed to fetch models (v1). Status code: {response.status_code}"
            data = response.json()
            models = data.get("models", [])
        else:
            response = requests.get(f"{OPENAI_COMPAT}/models", headers=_api_headers(), timeout=15)
            if response.status_code != 200:
                return f"Failed to fetch models. Status code: {response.status_code}"
            models = response.json().get("data", [])
        
        if not models:
            return "No models found in LM Studio."
        
        result = "Available models in LM Studio:\n\n"
        if use_v1 and isinstance(models, list) and models and "key" in models[0]:
            for m in models:
                key = m.get("key", m.get("id", "?"))
                mtype = m.get("type", "llm")
                loaded = m.get("loaded_instances", [])
                loaded_str = f" [loaded: {[i.get('id') for i in loaded]}]" if loaded else " [not loaded]"
                caps = m.get("capabilities") or {}
                vision = " vision" if caps.get("vision") else ""
                result += f"- {key} (type={mtype}{vision}){loaded_str}\n"
        else:
            for model in models:
                result += f"- {model.get('id', model)}\n"
        return result
    except Exception as e:
        log_error(f"Error in list_models: {str(e)}")
        return f"Error listing models: {str(e)}"

@mcp.tool()
async def get_current_model() -> str:
    """Get the currently loaded model in LM Studio (via a minimal completion request).
    
    Returns:
        The name of the currently loaded model, or an error message.
    """
    try:
        response = requests.post(
            f"{OPENAI_COMPAT}/chat/completions",
            headers=_api_headers(),
            json={
                "messages": [{"role": "system", "content": "What model are you?"}],
                "temperature": 0.7,
                "max_tokens": 10
            },
            timeout=30,
        )
        if response.status_code != 200:
            return f"Failed to identify current model. Status code: {response.status_code}"
        model_info = response.json().get("model", "Unknown")
        return f"Currently loaded model: {model_info}"
    except Exception as e:
        log_error(f"Error in get_current_model: {str(e)}")
        return f"Error identifying current model: {str(e)}"


@mcp.tool()
async def get_loaded_models() -> str:
    """List only the currently loaded model instance IDs (LM Studio v1 API).
    
    Returns:
        JSON-like summary of loaded instances per model key.
    """
    try:
        response = requests.get(f"{API_V1}/models", headers=_api_headers(), timeout=15)
        if response.status_code != 200:
            return f"Failed to fetch models. Status code: {response.status_code}"
        models = response.json().get("models", [])
        loaded = []
        for m in models:
            for inst in m.get("loaded_instances", []):
                loaded.append({"model_key": m.get("key"), "instance_id": inst.get("id"), "config": inst.get("config")})
        if not loaded:
            return "No models are currently loaded."
        return json.dumps(loaded, indent=2)
    except Exception as e:
        log_error(f"Error in get_loaded_models: {str(e)}")
        return f"Error: {str(e)}"


@mcp.tool()
async def get_model_info(model_key: str) -> str:
    """Get detailed information about a model by its key (from list_models).
    
    Args:
        model_key: The model key/identifier (e.g. from list_models).
    
    Returns:
        JSON with type, quantization, max_context_length, capabilities, loaded_instances, etc.
    """
    try:
        response = requests.get(f"{API_V1}/models", headers=_api_headers(), timeout=15)
        if response.status_code != 200:
            return f"Failed to fetch models. Status code: {response.status_code}"
        models = response.json().get("models", [])
        for m in models:
            if m.get("key") == model_key or m.get("id") == model_key:
                return json.dumps(m, indent=2)
        return f"Model not found: {model_key}"
    except Exception as e:
        log_error(f"Error in get_model_info: {str(e)}")
        return f"Error: {str(e)}"


@mcp.tool()
async def load_model(
    model: str,
    context_length: Optional[int] = None,
    flash_attention: Optional[bool] = None,
    echo_load_config: bool = False,
) -> str:
    """Load an LLM or embedding model into memory (LM Studio v1 API).
    
    Args:
        model: Unique identifier for the model to load (e.g. from list_models).
        context_length: Optional max context length in tokens.
        flash_attention: Optional; enable flash attention if supported.
        echo_load_config: If True, response includes the applied load config.
    
    Returns:
        Status and instance_id on success; error message otherwise.
    """
    try:
        body = {"model": model, "echo_load_config": echo_load_config}
        if context_length is not None:
            body["context_length"] = context_length
        if flash_attention is not None:
            body["flash_attention"] = flash_attention
        response = requests.post(
            f"{API_V1}/models/load",
            headers=_api_headers(),
            json=body,
            timeout=300,
        )
        if response.status_code != 200:
            return f"Load failed. Status: {response.status_code}, body: {response.text}"
        return json.dumps(response.json(), indent=2)
    except Exception as e:
        log_error(f"Error in load_model: {str(e)}")
        return f"Error loading model: {str(e)}"


@mcp.tool()
async def unload_model(instance_id: str) -> str:
    """Unload a loaded model from memory (LM Studio v1 API).
    
    Args:
        instance_id: The model instance ID to unload (e.g. from get_loaded_models or load_model response).
    
    Returns:
        Confirmation with instance_id or error message.
    """
    try:
        response = requests.post(
            f"{API_V1}/models/unload",
            headers=_api_headers(),
            json={"instance_id": instance_id},
            timeout=30,
        )
        if response.status_code != 200:
            return f"Unload failed. Status: {response.status_code}, body: {response.text}"
        return json.dumps(response.json(), indent=2)
    except Exception as e:
        log_error(f"Error in unload_model: {str(e)}")
        return f"Error unloading model: {str(e)}"


@mcp.tool()
async def download_model(model: str, quantization: Optional[str] = None) -> str:
    """Start downloading a model (LM Studio v1 API). Use get_download_status with returned job_id to poll.
    
    Args:
        model: Model catalog id (e.g. openai/gpt-oss-20b) or exact Hugging Face URL.
        quantization: Optional quantization (e.g. Q4_K_M) for Hugging Face links.
    
    Returns:
        JSON with job_id and status (downloading, already_downloaded, etc.).
    """
    try:
        body = {"model": model}
        if quantization:
            body["quantization"] = quantization
        response = requests.post(
            f"{API_V1}/models/download",
            headers=_api_headers(),
            json=body,
            timeout=30,
        )
        if response.status_code != 200:
            return f"Download request failed. Status: {response.status_code}, body: {response.text}"
        return json.dumps(response.json(), indent=2)
    except Exception as e:
        log_error(f"Error in download_model: {str(e)}")
        return f"Error: {str(e)}"


@mcp.tool()
async def get_download_status(job_id: str) -> str:
    """Get the status of a model download job (LM Studio v1 API).
    
    Args:
        job_id: The job_id returned by download_model (e.g. job_493c7c9ded).
    
    Returns:
        JSON with status (downloading, completed, failed, paused), progress, ETA, etc.
    """
    try:
        response = requests.get(
            f"{API_V1}/models/download/status/{job_id}",
            headers=_api_headers(),
            timeout=10,
        )
        if response.status_code != 200:
            return f"Failed to get status. Status: {response.status_code}, body: {response.text}"
        return json.dumps(response.json(), indent=2)
    except Exception as e:
        log_error(f"Error in get_download_status: {str(e)}")
        return f"Error: {str(e)}"

@mcp.tool()
async def chat_completion(prompt: str, system_prompt: str = "", temperature: float = 0.7, max_tokens: int = 1024) -> str:
    """Generate a completion from the current LM Studio model (OpenAI-compatible endpoint).
    
    Args:
        prompt: The user's prompt to send to the model
        system_prompt: Optional system instructions for the model
        temperature: Controls randomness (0.0 to 1.0)
        max_tokens: Maximum number of tokens to generate
        
    Returns:
        The model's response to the prompt
    """
    try:
        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})
        log_info(f"Sending request to LM Studio with {len(messages)} messages")
        response = requests.post(
            f"{OPENAI_COMPAT}/chat/completions",
            headers=_api_headers(),
            json={"messages": messages, "temperature": temperature, "max_tokens": max_tokens},
            timeout=120,
        )
        if response.status_code != 200:
            log_error(f"LM Studio API error: {response.status_code}")
            return f"Error: LM Studio returned status code {response.status_code}"
        response_json = response.json()
        log_info("Received response from LM Studio")
        choices = response_json.get("choices", [])
        if not choices:
            return "Error: No response generated"
        content = choices[0].get("message", {}).get("content", "")
        if not content:
            return "Error: Empty response from model"
        return content
    except Exception as e:
        log_error(f"Error in chat_completion: {str(e)}")
        return f"Error generating completion: {str(e)}"


@mcp.tool()
async def chat_v1(
    model: str,
    input_text: str,
    system_prompt: str = "",
    previous_response_id: Optional[str] = None,
    store: bool = True,
    temperature: Optional[float] = None,
    max_output_tokens: Optional[int] = None,
    image_data_urls: Optional[List[str]] = None,
) -> str:
    """Chat with a model using LM Studio v1 API: stateful conversations and optional image attachments.
    
    Supports stateful chat (pass previous_response_id to continue) and sending images as base64 data URLs.
    Use image_data_urls to attach images (e.g. from file_to_data_url or inline data:image/...;base64,...).
    
    Args:
        model: Model key/instance to use (e.g. from list_models).
        input_text: The user message text.
        system_prompt: Optional system instructions.
        previous_response_id: Optional response_id from a previous call to continue the thread (must start with resp_).
        store: Whether to store the chat and return a response_id for continuation.
        temperature: Optional sampling temperature [0, 1].
        max_output_tokens: Optional max tokens to generate.
        image_data_urls: Optional list of image data URLs (data:image/...;base64,...) to attach to the message.
    
    Returns:
        JSON with output messages, stats, and response_id (when store=True). Extract text from output[].content.
    """
    try:
        if image_data_urls:
            # Build input as array: message + image(s)
            input_parts = [{"type": "message", "content": input_text}]
            for data_url in image_data_urls:
                data_url = data_url.strip()
                if not data_url.startswith("data:"):
                    data_url = f"data:image/png;base64,{data_url}" if data_url else ""
                if data_url:
                    input_parts.append({"type": "image", "data_url": data_url})
            body_input = input_parts
        else:
            body_input = input_text
        body = {
            "model": model,
            "input": body_input,
            "store": store,
        }
        if system_prompt:
            body["system_prompt"] = system_prompt
        if previous_response_id:
            body["previous_response_id"] = previous_response_id
        if temperature is not None:
            body["temperature"] = temperature
        if max_output_tokens is not None:
            body["max_output_tokens"] = max_output_tokens
        response = requests.post(
            f"{API_V1}/chat",
            headers=_api_headers(),
            json=body,
            timeout=300,
        )
        if response.status_code != 200:
            return f"Chat failed. Status: {response.status_code}, body: {response.text}"
        out = response.json()
        # Return readable summary: response_id + concatenated message contents
        lines = []
        if out.get("response_id"):
            lines.append(f"response_id: {out['response_id']}")
        for item in out.get("output", []):
            if item.get("type") == "message" and item.get("content"):
                lines.append(item["content"])
        if out.get("stats"):
            lines.append(f"\n[stats] {json.dumps(out['stats'])}")
        return "\n".join(lines) if lines else json.dumps(out, indent=2)
    except Exception as e:
        log_error(f"Error in chat_v1: {str(e)}")
        return f"Error: {str(e)}"


@mcp.tool()
async def file_to_data_url(file_path: str, mime_type: Optional[str] = None) -> str:
    """Read a local file (e.g. image) and return it as a data URL for use in chat_v1 image_data_urls.
    
    Args:
        file_path: Absolute or relative path to the file.
        mime_type: Optional MIME type (e.g. image/png, image/jpeg). Guessed from extension if omitted.
    
    Returns:
        data:...;base64,... string or error message.
    """
    try:
        import mimetypes
        path = file_path
        if not mime_type:
            mime_type, _ = mimetypes.guess_type(path)
        mime_type = mime_type or "application/octet-stream"
        with open(path, "rb") as f:
            raw = f.read()
        b64 = base64.standard_b64encode(raw).decode("ascii")
        return f"data:{mime_type};base64,{b64}"
    except FileNotFoundError:
        return f"Error: File not found: {file_path}"
    except Exception as e:
        log_error(f"Error in file_to_data_url: {str(e)}")
        return f"Error: {str(e)}"


@mcp.tool()
async def save_base64_to_file(data_url_or_base64: str, file_path: str) -> str:
    """Decode a base64 data URL (or raw base64) and save to a file. Use to save images/content from responses.
    
    LM Studio does not expose conversation attachments as downloadable; this helper saves content you already have
    as base64 (e.g. from a prior tool or inline in text).
    
    Args:
        data_url_or_base64: Either a data URL (data:image/png;base64,...) or raw base64 string.
        file_path: Path where to write the file (directory must exist).
    
    Returns:
        Success message with path or error.
    """
    try:
        s = data_url_or_base64.strip()
        if s.startswith("data:"):
            match = re.match(r"data:(?:[^;]+);base64,(.+)", s, re.DOTALL)
            if not match:
                return "Error: Invalid data URL format."
            b64 = match.group(1)
        else:
            b64 = s
        raw = base64.standard_b64decode(b64)
        with open(file_path, "wb") as f:
            f.write(raw)
        return f"Saved to {file_path} ({len(raw)} bytes)."
    except Exception as e:
        log_error(f"Error in save_base64_to_file: {str(e)}")
        return f"Error: {str(e)}"


# --- Bridge log management ---

@mcp.tool()
async def get_bridge_logs(limit: int = 50) -> str:
    """Return the most recent bridge log entries (from this MCP server).
    
    Args:
        limit: Maximum number of entries to return (default 50).
    
    Returns:
        Newline-separated log lines (level: message).
    """
    entries = _BRIDGE_LOGS[-limit:] if limit else _BRIDGE_LOGS
    return "\n".join(f"{e['level']}: {e['message']}" for e in entries) or "No log entries."


@mcp.tool()
async def set_bridge_log_level(level: str) -> str:
    """Set the minimum log level for bridge logs (DEBUG, INFO, WARNING, ERROR).
    
    Args:
        level: One of DEBUG, INFO, WARNING, ERROR.
    
    Returns:
        Confirmation message.
    """
    global _LOG_LEVEL
    u = level.upper()
    if u not in ("DEBUG", "INFO", "WARNING", "ERROR"):
        return f"Invalid level. Use one of: DEBUG, INFO, WARNING, ERROR (got: {level})"
    _LOG_LEVEL = u
    return f"Bridge log level set to {_LOG_LEVEL}."


@mcp.tool()
async def clear_bridge_logs() -> str:
    """Clear the in-memory bridge log buffer.
    
    Returns:
        Confirmation message.
    """
    global _BRIDGE_LOGS
    n = len(_BRIDGE_LOGS)
    _BRIDGE_LOGS.clear()
    return f"Cleared {n} log entries."


@mcp.tool()
async def embeddings(model: str, input_text: str) -> str:
    """Get text embeddings from an embedding model (OpenAI-compatible endpoint).
    
    Args:
        model: Embedding model key (e.g. from list_models; must be type 'embedding').
        input_text: Text to embed. For multiple inputs, pass JSON array as string or comma-separated.
    
    Returns:
        JSON with embedding vectors and usage, or error message.
    """
    try:
        # Accept single string or list-like; API accepts string or array of strings
        if input_text.strip().startswith("["):
            inp = json.loads(input_text)
        else:
            inp = input_text
        response = requests.post(
            f"{OPENAI_COMPAT}/embeddings",
            headers=_api_headers(),
            json={"model": model, "input": inp},
            timeout=60,
        )
        if response.status_code != 200:
            return f"Embeddings failed. Status: {response.status_code}, body: {response.text}"
        data = response.json()
        # Return summary: num embeddings + usage; full vectors can be large
        n = len(data.get("data", []))
        usage = data.get("usage", {})
        return json.dumps({"count": n, "usage": usage, "model": data.get("model")}, indent=2)
    except Exception as e:
        log_error(f"Error in embeddings: {str(e)}")
        return f"Error: {str(e)}"


def main():
    """Entry point for the package when installed via pip"""
    log_info("Starting LM Studio Bridge MCP Server")
    mcp.run(transport='stdio')

if __name__ == "__main__":
    # Initialize and run the server
    main()