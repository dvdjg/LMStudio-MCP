# LMStudio-MCP

A Model Control Protocol (MCP) server that allows Claude to communicate with locally running LLM models via LM Studio.

<img width="1881" alt="Screenshot 2025-03-22 at 16 50 53" src="https://github.com/user-attachments/assets/c203513b-28db-4be5-8c61-ebb8a24404ce" />

## Overview

LMStudio-MCP creates a bridge between Claude (or Cursor and other MCP clients) and your locally running LM Studio instance. The bridge supports:

- **Health & discovery**: Check API status, list models (with loaded state and capabilities), get current or loaded models.
- **Model lifecycle**: Load and unload models (LM Studio v1 API), download models and poll download status.
- **Chat**: OpenAI-compatible completions and LM Studio v1 chat (stateful conversations, optional image attachments).
- **Delegation**: Send heavy tasks (summaries, code review, long-form generation) to the local model via `delegate_task`.
- **RAG**: In-memory retrieval-augmented generation using LM Studio for both embeddings and the LLM (no external vector DB). Index documents or folders and query with natural language.
- **Utilities**: File ↔ base64 data URLs (for images in chat), embeddings API, bridge log inspection.

The Python implementation uses two API bases: **OpenAI-compatible** (`/v1`) for chat/completions/embeddings, and **LM Studio native v1** (`/api/v1`) for models, load/unload, download, and stateful chat. Optional auth via environment variable `LM_API_TOKEN`.

## Prerequisites

- Python 3.7+
- [LM Studio](https://lmstudio.ai/) installed and running locally with a model loaded
- Claude with MCP access
- Required Python packages (see Installation)

## 🚀 Quick Installation

### One-Line Install (Recommended)
```bash
curl -fsSL https://raw.githubusercontent.com/infinitimeless/LMStudio-MCP/main/install.sh | bash
```

### Manual Installation Methods

#### 1. Local Python Installation
```bash
git clone https://github.com/infinitimeless/LMStudio-MCP.git
cd LMStudio-MCP
pip install requests "mcp[cli]" openai
```

#### 2. Docker Installation
```bash
# Using pre-built image
docker run -it --network host ghcr.io/infinitimeless/lmstudio-mcp:latest

# Or build locally
git clone https://github.com/infinitimeless/LMStudio-MCP.git
cd LMStudio-MCP
docker build -t lmstudio-mcp .
docker run -it --network host lmstudio-mcp
```

#### 3. Docker Compose
```bash
git clone https://github.com/infinitimeless/LMStudio-MCP.git
cd LMStudio-MCP
docker-compose up -d
```

For detailed deployment instructions, see [DOCKER.md](DOCKER.md).

## MCP Configuration

### Quick Setup

**Using GitHub directly (simplest)**:
```json
{
  "lmstudio-mcp": {
    "command": "uvx",
    "args": [
      "https://github.com/infinitimeless/LMStudio-MCP"
    ]
  }
}
```

**Using local installation**:
```json
{
  "lmstudio-mcp": {
    "command": "/bin/bash",
    "args": [
      "-c",
      "cd /path/to/LMStudio-MCP && source venv/bin/activate && python lmstudio_bridge.py"
    ]
  }
}
```

**Using Docker**:
```json
{
  "lmstudio-mcp-docker": {
    "command": "docker",
    "args": [
      "run",
      "-i",
      "--rm",
      "--network=host",
      "ghcr.io/infinitimeless/lmstudio-mcp:latest"
    ]
  }
}
```

For complete MCP configuration instructions, see [MCP_CONFIGURATION.md](MCP_CONFIGURATION.md).

## Usage

1. **Start LM Studio** and ensure it's running on port 1234 (the default)
2. **Load a model** in LM Studio
3. **Configure Claude MCP** with one of the configurations above
4. **Connect to the MCP server** in Claude when prompted

## Available tools (Python bridge reference)

All tools are implemented in `lmstudio_bridge.py` and exposed via the MCP server.

### Health and discovery

| Tool | Description |
|------|-------------|
| `health_check()` | Verifies that the LM Studio API is reachable (tries v1 and OpenAI-compat endpoints). |
| `list_models(use_v1=True)` | Lists available models. With `use_v1=True` (default) returns rich info: type, key, loaded state, capabilities (e.g. vision). With `False` uses OpenAI-compat format. |
| `get_current_model()` | Returns the model that responds to a minimal completion (OpenAI-compat). |
| `get_loaded_models()` | Returns only currently loaded model instances (v1 API), with instance id and config. |
| `get_model_info(model_key)` | Returns full JSON details for one model (key from `list_models`). |

### Model lifecycle (LM Studio v1 API)

| Tool | Description |
|------|-------------|
| `load_model(model, context_length=None, flash_attention=None, echo_load_config=False)` | Loads an LLM or embedding model. Optional context length and flash attention. Returns instance id and load time. |
| `unload_model(instance_id)` | Unloads a loaded model by instance id. |
| `download_model(model, quantization=None)` | Starts a model download (catalog id or Hugging Face URL). Returns `job_id`. |
| `get_download_status(job_id)` | Polls download progress: status, bytes, ETA, completed/failed. |

### Chat and completion

| Tool | Description |
|------|-------------|
| `chat_completion(prompt, system_prompt="", temperature=0.7, max_tokens=1024)` | Single completion using the OpenAI-compatible endpoint (uses default or specified model). |
| `chat_v1(..., image_data_urls=None, image_file_paths=None)` | LM Studio v1 chat: stateful (use `previous_response_id` to continue). **Images:** `image_file_paths` (string or JSON array of paths) and/or `image_data_urls` (list or JSON string); bridge tries native v1 first, then falls back to OpenAI-compat vision format if the server rejects the request. Requires a vision-capable model (see `list_models`). |
| `delegate_task(task_description, context="", model="default", max_tokens=4096, system_hint="")` | Sends a heavy task to the local model; `context` can be large (e.g. file content). Designed for Cursor to offload work to the local AI. |

### Attachments and files

| Tool | Description |
|------|-------------|
| `file_to_data_url(file_path, mime_type=None)` | Reads a file and returns a `data:...;base64,...` URL. Prefer `chat_v1(image_file_paths=[path])` when attaching images so the bridge reads the file directly and avoids large base64 in tool chains. |
| `save_base64_to_file(data_url_or_base64, file_path)` | Decodes a data URL or raw base64 and writes to a file (e.g. save images from responses). |

### Embeddings

| Tool | Description |
|------|-------------|
| `embeddings(model, input_text)` | Calls the OpenAI-compatible embeddings endpoint. `input_text` can be a string or JSON array of strings. Returns count and usage (not full vectors, to keep payloads small). |

### RAG (retrieval-augmented generation)

RAG uses only LM Studio: embedding model for vectors, LLM for answers. Store is in-memory (collections are lost on MCP restart). See [RAG_GUIDE.md](RAG_GUIDE.md) for setup and workflow.

| Tool | Description |
|------|-------------|
| `rag_add_documents(collection, text, embedding_model, chunk_size=500, chunk_overlap=50)` | Chunks `text`, embeds with LM Studio, appends to `collection`. |
| `rag_add_file(collection, file_path, embedding_model, chunk_size=500, chunk_overlap=50)` | Reads a text file and indexes it into `collection`. |
| `rag_add_folder(collection, folder_path, embedding_model, glob_pattern="*.md", chunk_size=500, chunk_overlap=50, max_files=None)` | Recursively finds files matching `glob_pattern`, reads and indexes them into `collection`. Use for many docs or a code repo. |
| `rag_query(collection, query, llm_model, embedding_model, top_k=5, system_prompt="")` | Retrieves top-k similar chunks, then asks the LLM for an answer based on that context. Returns the model’s reply. |
| `rag_list_collections()` | Lists collection names and fragment counts. |
| `rag_clear(collection=None)` | Deletes one collection or all (if `collection` is omitted). |

### Bridge logs

| Tool | Description |
|------|-------------|
| `get_bridge_logs(limit=50)` | Returns the last N log entries from the bridge (level + message). |
| `set_bridge_log_level(level)` | Sets minimum level: `DEBUG`, `INFO`, `WARNING`, `ERROR`. |
| `clear_bridge_logs()` | Clears the in-memory log buffer. |

### Configuration (Python)

- **Base URL**: `LMSTUDIO_API_BASE = "http://localhost:1234"`. Native v1: `{base}/api/v1`, OpenAI-compat: `{base}/v1`.
- **Auth**: If `LM_API_TOKEN` is set in the environment, it is sent as `Authorization: Bearer <token>` on all requests.
- **Logging**: Logs go to stderr and an in-memory buffer; level and buffer are configurable via the tools above.

### Summary of Python bridge changes (extended feature set)

Compared to the original minimal bridge, the current `lmstudio_bridge.py` adds:

- **Dual API**: Support for LM Studio native v1 (`/api/v1`) and OpenAI-compatible (`/v1`); optional `LM_API_TOKEN`.
- **Model control**: `load_model`, `unload_model`, `get_loaded_models`, `get_model_info`; `download_model`, `get_download_status`.
- **Chat**: `chat_v1` for stateful chat and image inputs (data URLs); existing `chat_completion` kept and aligned with OpenAI-compat.
- **Delegation**: `delegate_task` for offloading heavy work (e.g. from Cursor) to the local model with large context.
- **Attachments**: `file_to_data_url`, `save_base64_to_file` for sending/receiving binary content (e.g. images in chat).
- **Embeddings**: `embeddings` tool for embedding models in LM Studio.
- **RAG**: In-memory RAG with `rag_add_documents`, `rag_add_file`, `rag_add_folder`, `rag_query`, `rag_list_collections`, `rag_clear` (embeddings + retrieval + LLM all via LM Studio).
- **Logs**: In-memory log buffer plus `get_bridge_logs`, `set_bridge_log_level`, `clear_bridge_logs`.

See [RAG_GUIDE.md](RAG_GUIDE.md) for the RAG workflow and [lmstudio_bridge.py](lmstudio_bridge.py) for the implementation.

### Vision / chat with images

When you send images via `chat_v1` (`image_file_paths` or `image_data_urls`):

1. **First attempt — Native LM Studio v1**  
   The bridge calls `POST /api/v1/chat` with `input` as an array of parts: `{ "type": "text", "content": "..." }` and `{ "type": "image", "data_url": "data:image/...;base64,..." }`. This preserves stateful chat (e.g. `response_id`, `store`) when the server accepts it.

2. **Fallback — OpenAI-compatible**  
   If the server responds with **400** and a body containing `invalid_union` or `discriminator` (some LM Studio versions reject the native array format), the bridge automatically retries with `POST /v1/chat/completions` and the standard vision format: `messages[].content` as an array of `{ "type": "text", "text": "..." }` and `{ "type": "image_url", "image_url": { "url": "data:..." } }`. Vision therefore works whether the running LM Studio accepts the native or the OpenAI vision format.

**Requirements:** A vision-capable model must be loaded (e.g. `qwen/qwen3-vl-8b-instruct`). Use `list_models(use_v1=True)` to see which models have `vision` in their type.

**Note for AI clients:** When sending images, pass an **explicit model key** (from `list_models` or `get_current_model`), not `"default"`. The fallback vision endpoint often rejects `"default"` with 404/model_not_found.

### Recent modifications (chat_v1 images and attachments)

- **`chat_v1`**  
  - **`image_file_paths`** is a **single string**: one path or a **JSON array string** for multiple images (e.g. `"[\"a.png\", \"b.png\"]"`). The bridge parses it and loads each file as base64.  
  - **`image_data_urls`** type: `Optional[Union[List[str], str]]` — list or JSON string; entries that do not start with `data:` are treated as file paths and loaded.  
  - **Vision API:** Native v1 is tried first for requests with images; on 400 with discriminator/invalid_union, fallback to OpenAI-compat vision format (see **Vision / chat with images** above).  
  - Mixed use of `image_file_paths` and `image_data_urls` is supported.
- **Internal `_resolve_image_attachments`**  
  - **`image_file_paths`** accepted as **string only**. If the string starts with `[`, it is parsed as JSON; on `JSONDecodeError`, fallback to **`ast.literal_eval`**. Only string elements are used as paths.  
  - **`_path_to_data_url(file_path, mime_type)`**: reads a file and returns a data URL; used for image resolution.
- **`file_to_data_url`**  
  - Implemented inline (read file + base64). Docstring: prefer `chat_v1(image_file_paths=path)` with a path string (or JSON array string for several images).
- **Types**: `Union` from `typing` for parameters that accept list or string.
- **Bug fix**: Removed a stray quote in `_api_headers()` return value that caused a syntax error.

## Deployment Options

This project supports multiple deployment methods:

| Method | Use Case | Pros | Cons |
|--------|----------|------|------|
| **Local Python** | Development, simple setup | Fast, direct control | Requires Python setup |
| **Docker** | Isolated environments | Clean, portable | Requires Docker |
| **Docker Compose** | Production deployments | Easy management | More complex setup |
| **Kubernetes** | Enterprise/scale | Highly scalable | Complex configuration |
| **GitHub Direct** | Zero setup | No local install needed | Requires internet |

## Known Limitations

- Some models may have compatibility issues with the chat/completions format; try different temperature/max_tokens or another model.
- The bridge uses both **OpenAI-compatible** (`/v1`) and **LM Studio native v1** (`/api/v1`) endpoints; load/unload/download and stateful chat require LM Studio v1 (e.g. 0.4.x+).
- Model responses are limited by the capabilities of your locally loaded model.
- **RAG**: Store is in-memory only; collections are lost when the MCP server restarts. Re-index after restart or add your own persistence layer.
- **Attachments**: LM Studio does not expose conversation attachments for download; use `save_base64_to_file` when you already have base64 content.
- **Vision**: When the native v1 chat API rejects image input (400 with discriminator error), the bridge falls back to the OpenAI-compatible vision format; stateful chat (e.g. `response_id`) is then only available when the native request succeeds.

## Troubleshooting

### API Connection Issues

If Claude reports 404 errors when trying to connect to LM Studio:
- Ensure LM Studio is running and has a model loaded
- Check that LM Studio's server is running on port 1234
- Verify your firewall isn't blocking the connection
- Try using "127.0.0.1" instead of "localhost" in the API URL if issues persist

### Model Compatibility

If certain models don't work correctly:
- Some models might not fully support the OpenAI chat completions API format
- Try different parameter values (temperature, max_tokens) for problematic models
- Consider switching to a more compatible model if problems persist

For detailed troubleshooting help, see [TROUBLESHOOTING.md](TROUBLESHOOTING.md).

### RAG and local AI workflow

- **RAG**: Full procedure (LM Studio embeddings, indexing docs/code, querying) is documented in [RAG_GUIDE.md](RAG_GUIDE.md).
- **Source**: All tools are implemented in [lmstudio_bridge.py](lmstudio_bridge.py); the table above is the authoritative list.

## 🐳 Docker & Containerization

This project includes comprehensive Docker support:

- **Multi-architecture images** (AMD64, ARM64/Apple Silicon)
- **Automated builds** via GitHub Actions
- **Pre-built images** available on GitHub Container Registry
- **Docker Compose** for easy deployment
- **Kubernetes manifests** for production deployments

See [DOCKER.md](DOCKER.md) for complete containerization documentation.

## Contributing

Contributions are welcome! Please see [CONTRIBUTING.md](CONTRIBUTING.md) for guidelines.

## License

MIT

## Acknowledgements

This project was originally developed as "Claude-LMStudio-Bridge_V2" and has been renamed and open-sourced as "LMStudio-MCP".

---

**🌟 If this project helps you, please consider giving it a star!**
