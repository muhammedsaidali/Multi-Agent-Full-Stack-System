import os
import re
import uuid
import base64
import warnings
import requests
from typing import List, Dict
from bs4 import BeautifulSoup

from langchain_chroma import Chroma
from langchain_ollama import OllamaEmbeddings, ChatOllama
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_core.documents import Document
from langchain_community.retrievers import BM25Retriever
from langchain_core.messages import HumanMessage

# =========================
# ENV
# =========================
warnings.filterwarnings("ignore")
os.environ["KMP_DUPLICATE_LIB_OK"] = "TRUE"

# =========================
# MODELS
# =========================
EMBED_MODEL = OllamaEmbeddings(model="nomic-embed-text:v1.5")
LLM = ChatOllama(model="fast-llama", temperature=0)
VISION_LLM = ChatOllama(model="moondream:latest", temperature=0)

# =========================
# VECTOR STORE
# =========================
def create_vectorstore():
    return Chroma(
        collection_name="agentic_rag",
        embedding_function=EMBED_MODEL,
    )

vectorstore = create_vectorstore()

# =========================
# MEMORY
# =========================
parent_data_map: Dict[str, Dict] = {}
bm25_docs: List[Document] = []
bm25_retriever = None

visual_memory: List[Dict] = []  # {id, description, source}

# =========================
# SPLITTERS
# =========================
parent_splitter = RecursiveCharacterTextSplitter(chunk_size=1500, chunk_overlap=150)
child_splitter = RecursiveCharacterTextSplitter(chunk_size=400, chunk_overlap=50)

URL_PATTERN = re.compile(r"https?://\S+")

# =========================
# TASK CLASSIFICATION
# =========================
def classify_task(query: str) -> str:
    prompt = f"""
Classify the user request into ONE task type:
fact, analysis, summary, comparison, exploration, chat
Query:
{query}
Return only the task type.
"""
    resp = LLM.invoke([HumanMessage(content=prompt)]).content.lower()
    for t in ["fact", "analysis", "summary", "comparison", "exploration", "chat"]:
        if t in resp:
            return t
    return "analysis"

# =========================
# DOCUMENT INGESTION
# =========================
def process_documents(docs: List[Document]):
    global bm25_retriever, bm25_docs

    for doc in docs:
        src = doc.metadata.get("source", "Document")
        parents = parent_splitter.split_documents([doc])

        for p in parents:
            pid = f"{src}_{uuid.uuid4().hex[:6]}"
            parent_data_map[pid] = {
                "text": p.page_content,
                "source": src,
                "evidence": "textual"
            }

            children = child_splitter.split_text(p.page_content)
            child_docs = [
                Document(page_content=c, metadata={"parent_id": pid})
                for c in children
            ]

            vectorstore.add_documents(child_docs)
            bm25_docs.extend(child_docs)

    if bm25_docs:
        bm25_retriever = BM25Retriever.from_documents(bm25_docs)

# =========================
# TEXTUAL RETRIEVAL (SELECTIVE)
# =========================
def retrieve_textual_from_ids(parent_ids: List[str]) -> List[str]:
    blocks = []
    for pid in parent_ids:
        meta = parent_data_map.get(pid)
        if meta:
            blocks.append(
                f"SOURCE: {meta['source']}\nEVIDENCE: textual\n{meta['text']}"
            )
    return blocks



def hybrid_retrieve(query: str, k: int = 4) -> List[str]:
    """
    Fallback retrieval when user has not explicitly selected PDFs.
    Uses Vector + BM25 to find relevant textual evidence.
    """
    vector_results = vectorstore.similarity_search_with_relevance_scores(query, k=k)
    parent_ids = [
        res.metadata.get("parent_id")
        for res, score in vector_results
        if score > 0.15
    ]

    if bm25_retriever:
        bm25_hits = bm25_retriever.invoke(query)
        parent_ids.extend(
            res.metadata.get("parent_id") for res in bm25_hits
        )

    return retrieve_textual_from_ids(list(set(parent_ids)))


# =========================
# WEB SCRAPER
# =========================
def scrape_url(url: str) -> str:
    try:
        headers = {"User-Agent": "Mozilla/5.0 (AgenticRAG)"}
        r = requests.get(url, headers=headers, timeout=10)
        r.raise_for_status()

        soup = BeautifulSoup(r.text, "lxml")
        for tag in soup(["script", "style", "noscript"]):
            tag.decompose()

        text = soup.get_text("\n")
        clean = "\n".join(l.strip() for l in text.splitlines() if l.strip())
        return f"SOURCE: {url}\nEVIDENCE: external\n{clean[:6000]}"
    except Exception as e:
        return f"SOURCE: {url}\nEVIDENCE: external\nERROR: {str(e)}"

# =========================
# VISION (MULTI IMAGE)
# =========================
def vision_analyze_and_store(image_bytes: bytes, image_name: str):
    global visual_memory

    img_b64 = base64.b64encode(image_bytes).decode()
    msg = HumanMessage(
        content=[
            {"type": "text", "text": "Describe the image clearly and objectively."},
            {
                "type": "image_url",
                "image_url": {"url": f"data:image/jpeg;base64,{img_b64}"}
            },
        ]
    )

    description = VISION_LLM.invoke([msg]).content
    image_id = f"image_{uuid.uuid4().hex[:6]}"

    visual_entry = {
        "id": image_id,
        "name": image_name,
        "bytes": image_bytes,        # 🔴 CRITICAL FIX
        "description": description
    }
    visual_memory.append(visual_entry)

    # Store description for retrieval
    parent_data_map[image_id] = {
        "text": description,
        "source": image_name,
        "evidence": "visual"
    }

    vectorstore.add_documents([
        Document(page_content=description, metadata={"parent_id": image_id})
    ])

    return description


# =========================
# ANSWER GENERATION
# =========================
def generate_answer(context: str, query: str, task: str):
    instruction = {
        "fact": "Answer strictly from evidence.",
        "analysis": "Analyze the evidence carefully.",
        "summary": "Summarize clearly.",
        "comparison": "Compare and explain differences.",
        "exploration": "Explain with reasoning.",
        "chat": "Respond naturally."
    }[task]

    prompt = f"""{instruction}

Context:
{context}

Question:
{query}
"""
    return LLM.invoke([HumanMessage(content=prompt)]).content

# =========================
# MAIN AGENT (SELECTION AWARE)
# =========================
def smart_query(
    query: str,
    selected_textual_ids: List[str],
    selected_image_ids: List[str]
):
    task = classify_task(query)
    contexts = []

    # Selected PDFs
    if selected_textual_ids:
        contexts.extend(retrieve_textual_from_ids(selected_textual_ids))

    elif task in {"fact", "analysis", "summary", "comparison"}:
        # No selection → intelligent fallback
        contexts.extend(hybrid_retrieve(query))


    # Selected Images
    for img in visual_memory:
        if img["id"] in selected_image_ids:
            contexts.append(
                f"SOURCE: {img['name']}\nEVIDENCE: visual\n{img['description']}"
            )

    # URLs
    urls = URL_PATTERN.findall(query)
    for url in urls:
        contexts.append(scrape_url(url))

    if contexts:
        full_ctx = "\n\n---\n\n".join(contexts)
        return generate_answer(full_ctx, query, task)

    return LLM.invoke([HumanMessage(content=query)]).content

# =========================
# RESET
# =========================
def wipe_all_memory():
    global parent_data_map, bm25_docs, bm25_retriever, visual_memory, vectorstore

    parent_data_map = {}
    bm25_docs = []
    bm25_retriever = None
    visual_memory = []

    vectorstore = create_vectorstore()
