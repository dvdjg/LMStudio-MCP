# Guía RAG con LM Studio y este MCP

Esta guía explica el proceso completo para tener un RAG que Cursor (y otros clientes MCP) puedan usar: **configurar LM Studio para embeddings**, **cargar tu conocimiento** (documentos Markdown, código, etc.) y **cómo se consulta** desde aquí.

No necesitas LangChain ni otras librerías para este flujo: el bridge hace el RAG usando solo LM Studio (modelo de embeddings + modelo LLM).

---

## Resumen en 4 pasos

1. **LM Studio**: Descargar y cargar un modelo de *embeddings* (y tener un LLM para respuestas).
2. **Servidor local**: Tener el servidor de LM Studio en marcha (puerto 1234).
3. **Indexar**: Usar las herramientas del MCP para meter tus documentos/código en una o varias colecciones.
4. **Consultar**: Tú o Cursor preguntamos al RAG con `rag_query`; el modelo local responde usando solo el contexto recuperado.

---

## 1. Configurar LM Studio para embeddings

### 1.1 Descargar un modelo de embeddings

En LM Studio:

- Abre la pestaña **Discover** (o **Search** / modelo desde la web).
- Busca un modelo de **embedding**, por ejemplo:
  - **Nomic Embed Text** (muy usado, buen equilibrio tamaño/calidad).
  - **BGE** (BAAI general embedding).
  - Cualquier otro que en la ficha indique que es para *embeddings* (no solo “chat”).

Descárgalo como harías con un LLM (el archivo suele ser más pequeño que un modelo de lenguaje).

### 1.2 Cargar el modelo de embeddings

- En la pestaña **Chat** o **Local Server**, en el selector de modelo, **elige el modelo de embeddings** que acabas de descargar.
- Pulsa **Load** (o equivalente) para cargarlo en memoria.

No hay una configuración especial “para embeddings”: LM Studio expone el mismo modelo vía API. Lo que cambia es que ese modelo se usa en el endpoint `/v1/embeddings` (que este MCP llama por ti).

### 1.3 Tener también un LLM cargado (para las respuestas del RAG)

El RAG hace dos cosas:

1. **Embeddings**: para buscar fragmentos relevantes (modelo de embeddings).
2. **Generación**: para escribir la respuesta (modelo LLM).

Puedes tener **un modelo de embeddings** y **un LLM** cargados a la vez (depende de tu RAM). Si no caben, en la práctica sueles tener al menos el de embeddings cargado; el LLM puede ser el que uses siempre en chat. Las herramientas del MCP usan el que tú indiques en cada llamada.

### 1.4 Servidor local

- Arranca el **Local Server** en LM Studio (puerto por defecto **1234**).
- Comprueba que responde: en el proyecto, la herramienta `health_check` debe devolver que la API está accesible.

Con esto, LM Studio ya “admite” embeddings: solo hace falta tener el modelo de embeddings cargado y el servidor activo.

---

## 2. Cómo meter el conocimiento en el RAG

El RAG de este MCP indexa **solo texto**. Las imágenes no se embeden como imagen; solo el texto (por ejemplo el de los Markdown o los comentarios en código).

### 2.1 Qué se puede indexar

- **Markdown (.md)**: el contenido de texto. Los enlaces a imágenes (`![](ruta)`) quedan como texto en el fragmento; no se analiza la imagen.
- **Repositorios de código**: archivos de código como texto (una colección “codigo” o por proyecto).
- **Cualquier archivo de texto**: logs, CSV como texto, etc.

Si quieres que las imágenes aporten “conocimiento”, hoy haría falta un paso aparte (por ejemplo generar descripciones con un modelo visión y indexar esas descripciones como texto). Este MCP no hace ese paso; se centra en texto plano y Markdown.

### 2.2 Herramientas para meter datos

Tienes dos formas de añadir contenido:

| Herramienta | Uso |
|-------------|-----|
| **`rag_add_documents`** | Pasas un **texto** (string). El MCP lo trocea, genera embeddings con LM Studio y lo guarda en la colección que indiques. Ideal cuando ya tienes el texto en memoria (por ejemplo concatenación de varios archivos). |
| **`rag_add_file`** | Pasas la **ruta de un archivo**. El MCP lo lee (UTF-8), lo trocea y lo indexa. Ideal para indexar un .md o un .py concreto. |
| **`rag_add_folder`** | Pasas la **ruta de una carpeta** y un patrón (ej. `*.md`, `*.py`). El MCP recorre la carpeta (recursivo), lee cada archivo y lo indexa en la colección. Ideal para “un montón de documentos” o un repo entero. |

Parámetros importantes:

- **`collection`**: nombre de la colección (ej. `"docs"`, `"codigo"`, `"proyecto_x"`). Puedes tener varias colecciones y elegir en cada consulta.
- **`embedding_model`**: el **nombre/key del modelo de embeddings** en LM Studio (el que ves en `list_models`). Debe ser un modelo de tipo *embedding* ya cargado.
- **`chunk_size`** / **`chunk_overlap`**: tamaño de cada fragmento y solapamiento (por defecto 500 y 50). Ajusta si tus documentos son muy largos o muy cortos.

### 2.3 Proceso típico: “un montón de documentos Markdown y código”

**Opción A – Desde Cursor (o cualquier cliente MCP)**  
Puedes pedirle a Cursor (o a mí): “Indexa en el RAG la carpeta `docs/`” o “Indexa estos archivos: …”. Entonces se harían varias llamadas a:

- `rag_add_file(collection="docs", file_path="ruta/al/archivo.md", embedding_model="...")`  
por cada archivo, o  
- `rag_add_documents(collection="docs", text=contenido_concatenedo, embedding_model="...")`  
si primero se leen varios archivos y se concatenan.

**Opción B – Indexar carpeta entera con `rag_add_folder`**  
Puedes indexar todos los Markdown (o código) de una carpeta de una vez:

- **`rag_add_folder(collection="docs", folder_path="C:/ruta/a/mis/docs", embedding_model="...", glob_pattern="*.md")`**  
  Indexa todos los `.md` dentro de esa carpeta (y subcarpetas).
- Para código: **`glob_pattern="*.py"`** (o `"*.txt"`). Opcionalmente usa **`max_files=100`** para limitar y probar.

**Opción C – Script propio**  
Si prefieres, un script puede listar archivos y llamar a `rag_add_file` o `rag_add_documents` por cada uno.

**Ejemplo de flujo que tú o Cursor podríamos seguir:**

1. Crear una colección, por ejemplo `"docs"`.
2. Indexar todos los Markdown de una carpeta:  
   `rag_add_folder(collection="docs", folder_path="C:/ruta/a/docs", embedding_model="nombre-embedding-model", glob_pattern="*.md")`.
3. Para código, otra colección:  
   `rag_add_folder(collection="codigo", folder_path="C:/ruta/repo", embedding_model="nombre-embedding-model", glob_pattern="*.py")`.  
   (O usar `rag_add_file` para archivos sueltos.)

No hay “configuración extra” en LM Studio para “admitir” este conocimiento: el conocimiento es simplemente el texto que tú indexas con estas herramientas.

---

## 3. Cómo se consulta el RAG (y cómo me beneficio yo)

### 3.1 Herramienta de consulta: `rag_query`

La consulta se hace con:

**`rag_query(collection, query, llm_model, embedding_model, top_k=5, system_prompt="...")`**

- **`collection`**: la colección donde indexaste (ej. `"docs"`).
- **`query`**: la pregunta o tema (en texto).
- **`llm_model`**: el **modelo LLM** de LM Studio que debe generar la respuesta (el que usas en chat).
- **`embedding_model`**: el **modelo de embeddings** (para vectorizar la pregunta y buscar fragmentos).
- **`top_k`**: cuántos fragmentos se recuperan (por defecto 5).
- **`system_prompt`** (opcional): instrucciones al LLM (ej. “Responde solo con base en el contexto”).

El MCP hace por dentro:

1. Embede la `query` con LM Studio.
2. Busca los `top_k` fragmentos más similares (coseno) en esa colección.
3. Construye un prompt: “Contexto: [fragmentos]. Pregunta: [query]”.
4. Llama al LLM de LM Studio y te devuelve la respuesta.

### 3.2 Cómo lo usaría yo (el asistente en Cursor)

Cuando tú preguntas algo que puede estar en tus documentos o código:

1. **Puedo llamar a `rag_list_collections`** para ver qué colecciones existen (`docs`, `codigo`, etc.).
2. **Elijo la colección** que encaje (o varias consultas en distintas colecciones).
3. **Llamo a `rag_query`** con tu pregunta, el `llm_model` y el `embedding_model` que tengamos por contexto (o que tú indiques).
4. **Uso la respuesta del RAG** como fuente fiable: la incorporo en mi respuesta para ti (citas, resúmenes, pasos concretos según tus docs).

Para que yo sepa qué modelos usar, basta con que en la conversación hayas dicho algo como “el modelo de embeddings es X y el LLM es Y”, o que estén anotados en un archivo de instrucciones del proyecto. No hace falta configurar nada más en LM Studio para “que yo acceda”: solo que el MCP esté conectado a LM Studio y que tú (o un script) hayáis indexado antes.

### 3.3 Cómo lo puedes usar tú

- Desde Cursor: preguntas en lenguaje natural y yo (el asistente) uso `rag_query` cuando sea útil.
- Desde otro cliente MCP: ese cliente puede llamar a la herramienta `rag_query` con los mismos parámetros.
- Para otros modelos en LM Studio: es el mismo flujo. El parámetro `llm_model` puede ser cualquier modelo LLM que tengas cargado; no tiene que ser el mismo que usas en la interfaz de chat. Así puedes “ampliar el conocimiento” de ese modelo con tus datos: el modelo sigue siendo el mismo, pero cada respuesta del RAG se basa en los fragmentos que indexaste.

---

## 4. LangChain y “otros asuntos”

- **LangChain / LlamaIndex**: sirven para orquestar muchos tipos de retrievers, bases vectoriales externas, cadenas complejas, etc. **Para este RAG con LM Studio y Cursor no son obligatorios.** Este MCP ya hace el flujo: trocear → embed (LM Studio) → guardar en memoria → recuperar por similitud → preguntar al LLM (LM Studio). Si más adelante quieres persistencia en disco, otra base vectorial o agentes más complejos, entonces LangChain/LlamaIndex pueden ser útiles en otro proyecto o en una capa aparte.
- **Persistencia**: hoy el almacén RAG es **en memoria**. Si reinicias el servidor MCP, las colecciones se vacían. Por tanto, el “procedimiento” incluye **volver a indexar** después de cada reinicio (o ejecutar un script de indexación al arrancar). En el futuro se podría añadir guardado en disco en este mismo MCP.

---

## 5. Checklist rápido

- [ ] LM Studio instalado, servidor local activo (puerto 1234).
- [ ] Modelo de **embeddings** descargado y **cargado** en LM Studio.
- [ ] Modelo **LLM** cargado (para las respuestas del RAG).
- [ ] MCP de este proyecto configurado en Cursor y conectado (p. ej. `health_check` OK).
- [ ] Indexar documentos: `rag_add_file` o `rag_add_documents` en una o varias colecciones.
- [ ] Consultar: `rag_query(collection, query, llm_model, embedding_model)` (o dejar que el asistente lo haga cuando preguntes).

Con esto tienes el proceso completo: configurar LM Studio para embeddings, meter el conocimiento y consultar (tú o yo) para beneficiarnos del RAG con datos muy específicos.
