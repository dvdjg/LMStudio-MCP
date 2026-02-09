#!/usr/bin/env python3
from mcp.server.fastmcp import FastMCP
import requests
import json
import sys
import base64
import re
from typing import List, Dict, Any, Optional, Union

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


def _path_to_data_url(file_path: str, mime_type: Optional[str] = None) -> str:
    """Read a local file and return it as a data URL. Used internally for image_file_paths."""
    import mimetypes
    path = file_path.strip()
    if not path:
        raise ValueError("Empty file path")
    if not mime_type:
        mime_type, _ = mimetypes.guess_type(path)
    mime_type = mime_type or "application/octet-stream"
    with open(path, "rb") as f:
        raw = f.read()
    b64 = base64.standard_b64encode(raw).decode("ascii")
    return f"data:{mime_type};base64,{b64}"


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


def _resolve_image_attachments(
    image_data_urls: Optional[Union[List[str], str]] = None,
    image_file_paths: Optional[str] = None,
) -> List[str]:
    """Build a single list of data URLs from image_data_urls and/or image_file_paths.
    - image_data_urls: items that start with 'data:' are used as-is; other items are treated as file paths and loaded.
    - image_data_urls may be received as a string (e.g. from some MCP clients); we try json.loads, or single path.
    - image_file_paths: each path is read and converted to a data URL.
    """
    data_urls: List[str] = []

    # Normalize image_data_urls: might be list or string (client serialization)
    if image_data_urls is not None:
        if isinstance(image_data_urls, str):
            s = image_data_urls.strip()
            if s:
                try:
                    image_data_urls = json.loads(s)
                except json.JSONDecodeError:
                    image_data_urls = [s]
            else:
                image_data_urls = []
        if isinstance(image_data_urls, list):
            for item in image_data_urls:
                if not item:
                    continue
                s = (item if isinstance(item, str) else str(item)).strip()
                if s.startswith("data:"):
                    data_urls.append(s)
                else:
                    try:
                        data_urls.append(_path_to_data_url(s))
                    except Exception as e:
                        log_error(f"chat_v1: skip invalid path/data URL: {s!r} - {e}")

    if image_file_paths is not None:
        s = (image_file_paths if isinstance(image_file_paths, str) else str(image_file_paths)).strip()
        if not s:
            paths_list = []
        elif s.startswith("["):
            try:
                paths_list = json.loads(s)
            except json.JSONDecodeError:
                try:
                    import ast
                    paths_list = ast.literal_eval(s)  # e.g. "['path1', 'path2']"
                except (ValueError, SyntaxError):
                    paths_list = [s]
            if not isinstance(paths_list, list):
                paths_list = [s]
            # Keep only string elements (ignore numbers etc. from malformed JSON)
            paths_list = [p for p in paths_list if isinstance(p, str) and p.strip()]
        else:
            paths_list = [s]
        for path in paths_list:
            if not path:
                continue
            p = (path if isinstance(path, str) else str(path)).strip()
            try:
                data_urls.append(_path_to_data_url(p))
            except FileNotFoundError:
                log_error(f"chat_v1: file not found: {p}")
            except Exception as e:
                log_error(f"chat_v1: error reading file {p!r}: {e}")

    return data_urls


@mcp.tool()
async def chat_v1(
    model: str,
    input_text: str,
    system_prompt: str = "",
    previous_response_id: Optional[str] = None,
    store: bool = True,
    temperature: Optional[float] = None,
    max_output_tokens: Optional[int] = None,
    image_data_urls: Optional[Union[List[str], str]] = None,
    image_file_paths: Optional[str] = None,
) -> str:
    """Chat with a model using LM Studio v1 API (stateful chat and optional image attachments).
    
    **How to attach images (use one of these):**
    
    1. **By file path (recommended)** — Use `image_file_paths` with a single path (string) or a JSON array string:
       - Example: `image_file_paths: "C:/Users/me/doc/pag121.png"` or `"incoming/temp/pag121.png"`
       - For multiple images: `image_file_paths: "[\"path1.png\", \"path2.png\"]"` (JSON array as string).
       - The bridge reads the file(s) and sends as base64. Use this when the client cannot pass list parameters correctly.
    
    2. **By data URL** — Use `image_data_urls` with a list of strings like `data:image/png;base64,...`:
       - Get a data URL with the `file_to_data_url` tool first (pass the image path), then pass the returned string in this list.
       - Or pass a single file path as the only element: the bridge treats non-data URL strings as file paths and loads them.
    
    3. **Mixed** — You can combine `image_file_paths` and `image_data_urls`; all images are sent with the message.
    
    **Stateful chat:** Set `store: True` (default); the response includes `response_id`. To continue the thread, pass that `previous_response_id` in the next call.
    
    **Vision models:** Use a model with vision capability (see list_models; type shows "vision"). Example: `qwen/qwen3-vl-8b-instruct`.
    
    **Model parameter when sending images:** Use an explicit model key (e.g. from list_models or get_current_model), not "default". The fallback vision path (OpenAI-compatible endpoint) often does not accept "default" and returns 404/model_not_found. So when attaching images, call get_current_model or list_models first and pass the returned model id (e.g. `qwen/qwen3-vl-8b-instruct`).
    
    **Vision API behaviour:** When images are present, the bridge first calls the native LM Studio v1 chat API with an input array (text + image parts). If the server responds with 400 and "Invalid discriminator" (some LM Studio versions reject that format), the bridge automatically retries using the OpenAI-compatible endpoint (`/v1/chat/completions`) with the standard vision content format (text + image_url). So vision works regardless of which format the running LM Studio accepts.
    
    Args:
        model: Model key/instance to use (e.g. from list_models). Must be loaded and support vision if you send images. Use explicit key (not "default") when attaching images.
        input_text: The user message text.
        system_prompt: Optional system instructions.
        previous_response_id: Optional; response_id from a previous call to continue the thread (must start with resp_).
        store: Whether to store the chat and return a response_id for continuation (default True).
        temperature: Optional sampling temperature [0, 1].
        max_output_tokens: Optional max tokens to generate.
        image_data_urls: Optional list of image data URLs (data:image/...;base64,...), or paths (loaded as files). May be passed as JSON string by some clients.
        image_file_paths: Optional; single file path (string) or JSON array of paths as string (e.g. "[\"a.png\", \"b.png\"]"). Read and converted to data URL by the bridge.
    
    Returns:
        Response text plus optional response_id and stats. Extract content from the message lines; use response_id for the next turn.
    """
    try:
        data_urls = _resolve_image_attachments(image_data_urls=image_data_urls, image_file_paths=image_file_paths)
        if data_urls:
            # --- Vision: try native v1 first, then fallback to OpenAI-compat ---
            # Native API: input = array of { type: "text", content } and { type: "image", data_url }
            # (Some LM Studio versions reject this with "Invalid discriminator"; then we use OpenAI format.)
            input_parts = [{"type": "text", "content": input_text}]
            for data_url in data_urls:
                d = data_url.strip()
                if not d.startswith("data:"):
                    d = f"data:image/png;base64,{d}" if d else ""
                if d:
                    input_parts.append({"type": "image", "data_url": d})
            body = {
                "model": model,
                "input": input_parts,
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
            if response.status_code == 400 and ("invalid_union" in response.text or "discriminator" in response.text.lower()):
                log_info("chat_v1: native API rejected vision input, using OpenAI-compat chat/completions as fallback")
                content = [{"type": "text", "text": input_text}]
                for data_url in data_urls:
                    d = data_url.strip()
                    if d.startswith("data:"):
                        content.append({"type": "image_url", "image_url": {"url": d}})
                oai_body = {
                    "model": model,
                    "messages": [{"role": "user", "content": content}],
                    "max_tokens": body.get("max_output_tokens") or 2048,
                    "temperature": body.get("temperature") if body.get("temperature") is not None else 0.7,
                }
                if system_prompt:
                    oai_body["messages"] = [{"role": "system", "content": system_prompt}] + oai_body["messages"]
                response = requests.post(
                    f"{OPENAI_COMPAT}/chat/completions",
                    headers=_api_headers(),
                    json=oai_body,
                    timeout=300,
                )
        else:
            body = {
                "model": model,
                "input": input_text,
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
        # Native v1: output[].content, response_id, stats; OpenAI-compat: choices[0].message.content
        lines = []
        if out.get("response_id"):
            lines.append(f"response_id: {out['response_id']}")
        for item in out.get("output", []):
            if item.get("type") == "message" and item.get("content"):
                lines.append(item["content"])
        if not lines and out.get("choices"):
            msg = out["choices"][0].get("message", {})
            if msg.get("content"):
                lines.append(msg["content"])
        if out.get("stats"):
            lines.append(f"\n[stats] {json.dumps(out['stats'])}")
        return "\n".join(lines) if lines else json.dumps(out, indent=2)
    except Exception as e:
        log_error(f"Error in chat_v1: {str(e)}")
        return f"Error: {str(e)}"


@mcp.tool()
async def file_to_data_url(file_path: str, mime_type: Optional[str] = None) -> str:
    """Read a local file (e.g. image) and return it as a data URL.
    
    **When to use:**
    - If you need the image in chat_v1 and your client can pass a **file path**, prefer using `chat_v1` with `image_file_paths: [file_path]` instead of calling this tool first. That avoids moving large base64 strings between tools.
    - Use this tool when you explicitly need a data URL string (e.g. to pass to another system, or when you must use `image_data_urls` and the client supports passing the returned string in a list).
    
    **Usage with chat_v1:** Either (1) call this with the image path, then pass the returned string in `chat_v1(image_data_urls=[...])`, or (2) skip this and call `chat_v1(image_file_paths=file_path)` with a path string (or a JSON array string for multiple images).
    
    Args:
        file_path: Absolute or relative path to the file (e.g. C:/Users/me/image.png or incoming/temp/pag121.png).
        mime_type: Optional MIME type (e.g. image/png, image/jpeg). Guessed from extension if omitted.
    
    Returns:
        A data URL string (data:image/...;base64,...) or an error message if the file cannot be read.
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


# --- Delegación de trabajo pesado a la IA local (para Cursor) ---

@mcp.tool()
async def delegate_task(
    task_description: str,
    context: str = "",
    model: str = "default",
    max_tokens: int = 4096,
    system_hint: str = "",
) -> str:
    """Delega una tarea pesada a la IA local en LM Studio. Pensado para que Cursor envíe trabajo costoso (análisis, resúmenes, borradores largos) al modelo local.
    
    Args:
        task_description: Qué debe hacer el modelo (ej: 'Resume este código', 'Genera un plan de tests', 'Explica esta función').
        context: Contenido opcional sobre el que actuar (ej: contenido de un archivo, spec, logs). Si está vacío solo se envía la tarea.
        model: Modelo a usar (OpenAI-compat). Usa 'default' para el modelo actualmente cargado en LM Studio.
        max_tokens: Máximo de tokens a generar (por defecto 4096 para respuestas largas).
        system_hint: Instrucciones opcionales de sistema (ej: 'Responde en español', 'Sé conciso').
    
    Returns:
        Respuesta del modelo local.
    """
    try:
        system = system_hint or "You are a helpful assistant. Complete the requested task accurately."
        user_content = task_description
        if context and context.strip():
            user_content = f"{task_description}\n\n--- Contexto ---\n{context.strip()}"
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user_content}]
        log_info(f"delegate_task: sending to model={model}, max_tokens={max_tokens}")
        response = requests.post(
            f"{OPENAI_COMPAT}/chat/completions",
            headers=_api_headers(),
            json={"model": model, "messages": messages, "temperature": 0.3, "max_tokens": max_tokens},
            timeout=300,
        )
        if response.status_code != 200:
            return f"Error: LM Studio devolvió {response.status_code}. {response.text}"
        choices = response.json().get("choices", [])
        if not choices:
            return "Error: No se generó respuesta."
        return choices[0].get("message", {}).get("content", "") or "Error: Respuesta vacía."
    except Exception as e:
        log_error(f"Error in delegate_task: {str(e)}")
        return f"Error: {str(e)}"


# --- RAG (Retrieval Augmented Generation) usando solo LM Studio ---
# Almacén en memoria: colección -> lista de { "text", "embedding" }. Similitud por coseno en Python puro.

_RAG_STORE: Dict[str, List[Dict[str, Any]]] = {}


def _cosine_similarity(a: List[float], b: List[float]) -> float:
    """Coseno entre dos vectores. Sin dependencias externas."""
    dot = sum(x * y for x, y in zip(a, b))
    na = sum(x * x for x in a) ** 0.5
    nb = sum(y * y for y in b) ** 0.5
    if na == 0 or nb == 0:
        return 0.0
    return dot / (na * nb)


def _chunk_text(text: str, chunk_size: int = 500, chunk_overlap: int = 50) -> List[str]:
    """Divide texto en fragmentos con solapamiento."""
    text = text.strip()
    if not text:
        return []
    chunks = []
    start = 0
    while start < len(text):
        end = start + chunk_size
        chunk = text[start:end]
        if chunk.strip():
            chunks.append(chunk.strip())
        start = end - chunk_overlap
    return chunks


def _get_embedding_vectors(embedding_model: str, texts: List[str]) -> List[List[float]]:
    """Obtiene vectores de embedding desde LM Studio. Devuelve lista de vectores."""
    if not texts:
        return []
    response = requests.post(
        f"{OPENAI_COMPAT}/embeddings",
        headers=_api_headers(),
        json={"model": embedding_model, "input": texts},
        timeout=120,
    )
    if response.status_code != 200:
        raise RuntimeError(f"Embeddings API error: {response.status_code} - {response.text}")
    data = response.json()
    out = []
    for item in sorted(data.get("data", []), key=lambda x: x.get("index", 0)):
        out.append(item.get("embedding", []))
    return out


@mcp.tool()
async def rag_add_documents(
    collection: str,
    text: str,
    embedding_model: str,
    chunk_size: int = 500,
    chunk_overlap: int = 50,
) -> str:
    """Añade documentos a una colección RAG: trocea el texto, genera embeddings con LM Studio y los guarda en memoria.
    
    Necesitas un modelo de embeddings cargado en LM Studio (list_models para ver los tipo 'embedding'). La colección se crea si no existe.
    
    Args:
        collection: Nombre de la colección (ej: 'docs', 'codigo').
        text: Texto a indexar (puede ser contenido de archivos concatenado).
        embedding_model: Modelo de embeddings en LM Studio (ej: text-embedding-nomic-embed-text-v1.5 o el key que list_models muestre).
        chunk_size: Tamaño aproximado de cada fragmento en caracteres.
        chunk_overlap: Solapamiento entre fragmentos.
    
    Returns:
        Mensaje con número de chunks indexados.
    """
    try:
        chunks = _chunk_text(text, chunk_size, chunk_overlap)
        if not chunks:
            return "No hay texto para indexar (o quedó vacío tras trocear)."
        log_info(f"RAG: embedding {len(chunks)} chunks for collection '{collection}'")
        vectors = _get_embedding_vectors(embedding_model, chunks)
        if collection not in _RAG_STORE:
            _RAG_STORE[collection] = []
        for c, v in zip(chunks, vectors):
            _RAG_STORE[collection].append({"text": c, "embedding": v})
        return f"Colección '{collection}': {len(chunks)} fragmentos añadidos. Total en colección: {len(_RAG_STORE[collection])}."
    except Exception as e:
        log_error(f"Error in rag_add_documents: {str(e)}")
        return f"Error: {str(e)}"


@mcp.tool()
async def rag_add_file(
    collection: str,
    file_path: str,
    embedding_model: str,
    chunk_size: int = 500,
    chunk_overlap: int = 50,
) -> str:
    """Indexa un archivo de texto en una colección RAG (lee el contenido y llama a rag_add_documents).
    
    Args:
        collection: Nombre de la colección.
        file_path: Ruta al archivo (UTF-8).
        embedding_model: Modelo de embeddings en LM Studio.
        chunk_size: Tamaño de fragmento en caracteres.
        chunk_overlap: Solapamiento entre fragmentos.
    
    Returns:
        Mensaje con chunks indexados o error.
    """
    try:
        with open(file_path, "r", encoding="utf-8", errors="replace") as f:
            text = f.read()
        return await rag_add_documents(collection, text, embedding_model, chunk_size, chunk_overlap)
    except FileNotFoundError:
        return f"Archivo no encontrado: {file_path}"
    except Exception as e:
        log_error(f"Error in rag_add_file: {str(e)}")
        return f"Error: {str(e)}"


@mcp.tool()
async def rag_add_folder(
    collection: str,
    folder_path: str,
    embedding_model: str,
    glob_pattern: str = "*.md",
    chunk_size: int = 500,
    chunk_overlap: int = 50,
    max_files: Optional[int] = None,
) -> str:
    """Indexa todos los archivos de una carpeta que coincidan con un patrón (ej. *.md, *.py).
    
    Recorre la carpeta de forma recursiva, lee cada archivo como texto UTF-8 y lo añade a la colección.
    Útil para 'meter' un montón de documentos o un repo de código de una vez.
    
    Args:
        collection: Nombre de la colección.
        folder_path: Ruta a la carpeta (absoluta o relativa).
        embedding_model: Modelo de embeddings en LM Studio.
        glob_pattern: Patrón de nombres (default *.md). Ej: "*.md", "*.py", "*.txt".
        chunk_size: Tamaño de fragmento en caracteres.
        chunk_overlap: Solapamiento entre fragmentos.
        max_files: Límite de archivos a indexar (None = sin límite). Útil para probar.
    
    Returns:
        Resumen: cuántos archivos se indexaron y cuántos fallaron.
    """
    import os
    try:
        from pathlib import Path
        root = Path(folder_path)
        if not root.is_dir():
            return f"No es una carpeta o no existe: {folder_path}"
        files = list(root.rglob(glob_pattern))
        if max_files is not None:
            files = files[: max_files]
        if not files:
            return f"No se encontraron archivos con patrón '{glob_pattern}' en {folder_path}"
        ok, err = 0, 0
        for f in files:
            if not f.is_file():
                continue
            try:
                with open(f, "r", encoding="utf-8", errors="replace") as fp:
                    text = fp.read()
                chunks = _chunk_text(text, chunk_size, chunk_overlap)
                if not chunks:
                    continue
                vectors = _get_embedding_vectors(embedding_model, chunks)
                if collection not in _RAG_STORE:
                    _RAG_STORE[collection] = []
                for c, v in zip(chunks, vectors):
                    _RAG_STORE[collection].append({"text": c, "embedding": v})
                ok += 1
            except Exception as e:
                log_error(f"rag_add_folder skip {f}: {e}")
                err += 1
        total_chunks = len(_RAG_STORE.get(collection, []))
        return f"Indexados {ok} archivos, {err} fallos. Colección '{collection}': {total_chunks} fragmentos en total."
    except Exception as e:
        log_error(f"Error in rag_add_folder: {str(e)}")
        return f"Error: {str(e)}"


@mcp.tool()
async def rag_query(
    collection: str,
    query: str,
    llm_model: str,
    embedding_model: str,
    top_k: int = 5,
    system_prompt: str = "",
) -> str:
    """Consulta RAG: recupera los fragmentos más relevantes de la colección y pide al LLM una respuesta basada en ese contexto.
    
    Usa LM Studio para embeddings (consulta) y para la generación (respuesta). Todo el RAG se hace con este MCP, sin herramientas externas.
    
    Args:
        collection: Nombre de la colección (la que usaste en rag_add_documents).
        query: Pregunta o tema a consultar.
        llm_model: Modelo LLM en LM Studio para generar la respuesta (ej: el mismo que usas en chat).
        embedding_model: Modelo de embeddings para vectorizar la consulta.
        top_k: Número de fragmentos más similares a incluir como contexto.
        system_prompt: Instrucciones opcionales (ej: 'Responde solo basándote en el contexto proporcionado').
    
    Returns:
        Respuesta del modelo usando el contexto recuperado.
    """
    try:
        if collection not in _RAG_STORE or not _RAG_STORE[collection]:
            return f"La colección '{collection}' no existe o está vacía. Usa rag_add_documents primero."
        query_vectors = _get_embedding_vectors(embedding_model, [query])
        if not query_vectors:
            return "Error al obtener embedding de la consulta."
        qv = query_vectors[0]
        scored = [
            (_cosine_similarity(qv, item["embedding"]), item["text"])
            for item in _RAG_STORE[collection]
        ]
        scored.sort(key=lambda x: -x[0])
        top = scored[:top_k]
        context = "\n\n---\n\n".join(t for _, t in top)
        system = system_prompt or "Answer based only on the following context. If the context does not contain enough information, say so."
        user = f"Context:\n{context}\n\nQuestion: {query}"
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        response = requests.post(
            f"{OPENAI_COMPAT}/chat/completions",
            headers=_api_headers(),
            json={"model": llm_model, "messages": messages, "temperature": 0.2, "max_tokens": 2048},
            timeout=180,
        )
        if response.status_code != 200:
            return f"Error del LLM: {response.status_code}. {response.text}"
        choices = response.json().get("choices", [])
        if not choices:
            return "Error: No se generó respuesta."
        return choices[0].get("message", {}).get("content", "") or "Error: Respuesta vacía."
    except Exception as e:
        log_error(f"Error in rag_query: {str(e)}")
        return f"Error: {str(e)}"


@mcp.tool()
async def rag_list_collections() -> str:
    """Lista las colecciones RAG existentes y el número de fragmentos en cada una."""
    if not _RAG_STORE:
        return "No hay colecciones RAG. Usa rag_add_documents para crear una."
    lines = [f"- {name}: {len(docs)} fragmentos" for name, docs in _RAG_STORE.items()]
    return "\n".join(lines)


@mcp.tool()
async def rag_clear(collection: Optional[str] = None) -> str:
    """Borra una colección RAG o todas si no se indica nombre.
    
    Args:
        collection: Nombre de la colección a borrar. Si se omite, se borran todas.
    """
    global _RAG_STORE
    if collection:
        if collection not in _RAG_STORE:
            return f"La colección '{collection}' no existe."
        _RAG_STORE[collection] = []
        del _RAG_STORE[collection]
        return f"Colección '{collection}' borrada."
    n = sum(len(d) for d in _RAG_STORE.values())
    _RAG_STORE = {}
    return f"Todas las colecciones borradas ({n} fragmentos en total)."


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