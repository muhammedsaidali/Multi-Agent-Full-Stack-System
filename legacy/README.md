# Agentic Multimodal Hybrid RAG System

An **Agentic AI system** that performs **multimodal reasoning** over **PDF documents, images, and web content** using a **Hybrid Retrieval-Augmented Generation (RAG)** architecture with **explicit evidence selection**.

This project focuses on **applied AI system design** — not just model training — and demonstrates how to build **reliable, explainable, and controllable LLM-based systems**.

---

## 🚀 Key Features

### Agentic AI Architecture
- Task-aware reasoning (fact, analysis, summary, comparison, exploration)
- Explicit user-controlled evidence selection
- Intelligent fallback to hybrid retrieval when no documents are selected

### Hybrid Retrieval-Augmented Generation (RAG)
- Vector-based semantic search using embeddings
- BM25 keyword-based retrieval
- Grounded responses with reduced hallucination risk

### Multimodal Reasoning
- PDF document understanding
- Image understanding via vision-to-text conversion
- Image ↔ document comparison
- Image ↔ image comparison

### User-Controlled Evidence Selection
- Select which PDFs to use for reasoning
- Select which images to include
- Prevents unintended context mixing and improves explainability

### Interactive UI
- Built using Streamlit
- Multi-file PDF and image uploads
- Evidence preview and checkbox-based selection
- Chat-style interface for querying the agent

---

## 🧠 System Architecture

```text
User Query
   ↓
Task Classification
   ↓
Explicit Evidence Selection (PDFs / Images)
   ↓
Hybrid Retrieval (Vector + BM25)
   ↓
LLM Reasoning
   ↓
Grounded Response

```

## 🛠️ Tech Stack
- **Programming Language:** Python
- **LLMs:** Ollama (local models)
- **Retrieval:** ChromaDB (in-memory), BM25
- **Frameworks:** LangChain
- **Computer Vision:** Vision-to-text reasoning
- **Web Scraping:** BeautifulSoup
- **UI:** Streamlit
- **Version Control:** Git, GitHub

## 📂 Project Structure
```text
Agentic-Multimodal-Hybrid-RAG/
│
├── app.py                 # Streamlit UI
├── advanced_engine.py     # Agent logic and retrieval engine
├── requirements.txt
├── README.md
└── .gitignore
```
## ⚙️ Setup Instructions
1️⃣ Clone the Repository
```bash
git clone https://github.com/muhammedsaidali/Multi-Agent-Full-Stack-System.git
cd Multi-Agent-Full-Stack-System
```
2️⃣ Create and Activate Virtual Environment
```bash
python -m venv venv
venv\Scripts\activate        # Windows
# source venv/bin/activate   # Linux / macOS
```
3️⃣ Install Dependencies
```bash
pip install -r legacy/requirements.txt
```
4️⃣ Start Ollama and Prepare Models
```bash
ollama pull llama3.2:3b
ollama pull nomic-embed-text:v1.5
ollama pull moondream:latest
ollama create fast-llama -f legacy/Modelfile
ollama list
```

The application uses these exact model names:

- Text generation: `fast-llama` (the local model created from `Modelfile`)
- Embeddings: `nomic-embed-text:v1.5`
- Vision: `moondream:latest`

On Windows, `legacy\start_ollama.bat` starts the local Ollama server with the project's AMD/Vulkan settings. Keep that terminal open while using the application.
5️⃣ Run the Application
```bash
streamlit run legacy/app.py
```

## 🧪 Example Use Cases
- Ask questions over uploaded PDF documents

- Analyze and compare multiple images

- Compare image content with document content

- Ground LLM responses using explicitly selected evidence

- Reduce hallucinations through controlled context

## 🧩 Design Decisions
In-Memory Vector Store
The vector database is stored entirely in RAM and is cleared when the application stops. This avoids stale state, simplifies experimentation, and ensures reproducible behavior during development and demos.

No Image Embeddings
Images are converted to structured textual descriptions and reasoned over using LLMs. Image embeddings are intentionally avoided to keep the system explainable and user-controlled.

Explicit Evidence Selection
Users explicitly choose which documents and images the agent is allowed to use, preventing unintended context leakage.

## 📌 Why This Project Matters
This project demonstrates:

Real-world AI system design

Practical use of LLMs with RAG

Multimodal reasoning without overengineering

Agentic behavior beyond simple chatbots

Explainability and control — critical for production AI systems

## 📜 License
This project is intended for educational and demonstration purposes.
