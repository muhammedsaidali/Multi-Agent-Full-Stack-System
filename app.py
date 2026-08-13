import streamlit as st
import tempfile
import advanced_engine as eng
from langchain_community.document_loaders import PyPDFLoader

# =========================
# PAGE CONFIG
# =========================
st.set_page_config(
    page_title="Agentic Multimodal RAG",
    page_icon="🧠",
    layout="wide"
)

st.title("🧠 Agentic Multimodal RAG System")
st.caption("Upload → Select Evidence → Ask")

# =========================
# SIDEBAR — UPLOAD & MEMORY
# =========================
with st.sidebar:
    st.header("📄 Upload PDFs")
    pdf_files = st.file_uploader(
        "Select PDFs",
        type=["pdf"],
        accept_multiple_files=True
    )

    if st.button("📥 Index PDFs", use_container_width=True):
        if not pdf_files:
            st.warning("No PDFs selected.")
        else:
            all_docs = []
            with st.spinner("Indexing PDFs..."):
                for pdf in pdf_files:
                    with tempfile.NamedTemporaryFile(delete=False, suffix=".pdf") as tmp:
                        tmp.write(pdf.getvalue())
                        loader = PyPDFLoader(tmp.name)
                        docs = loader.load()
                        for d in docs:
                            d.metadata["source"] = pdf.name
                        all_docs.extend(docs)

                eng.process_documents(all_docs)
                st.success(f"Indexed {len(pdf_files)} PDFs.")

    st.divider()

    st.header("🖼️ Upload Images")
    image_files = st.file_uploader(
        "Select Images",
        type=["png", "jpg", "jpeg"],
        accept_multiple_files=True
    )

    if st.button("🔍 Analyze All Images", use_container_width=True):
        if not image_files:
            st.warning("No images selected.")
        else:
            with st.spinner("Analyzing images..."):
                for img in image_files:
                    eng.vision_analyze_and_store(img.getvalue(), img.name)
                st.success(f"Analyzed {len(image_files)} images.")

    st.divider()

    if st.button("🧹 Wipe All Memory", type="primary", use_container_width=True):
        eng.wipe_all_memory()
        st.success("All memory cleared.")
        st.rerun()

# =========================
# MAIN — EVIDENCE SELECTION
# =========================
st.subheader("🎯 Select Evidence to Use")

col1, col2 = st.columns(2)

# ---------- PDFs ----------
with col1:
    st.markdown("### 📄 PDFs")
    selected_pdf_ids = []

    textual_items = [
        (pid, meta)
        for pid, meta in eng.parent_data_map.items()
        if meta["evidence"] == "textual"
    ]

    if not textual_items:
        st.info("No PDFs indexed.")
    else:
        for pid, meta in textual_items:
            if st.checkbox(
                meta["source"],
                key=f"pdf_{pid}"
            ):
                selected_pdf_ids.append(pid)

# ---------- IMAGES ----------
with col2:
    st.markdown("### 🖼️ Images")
    selected_image_ids = []

    if not eng.visual_memory:
        st.info("No images analyzed.")                          
    else:
        cols = st.columns(2)
        for i, img in enumerate(eng.visual_memory):
             with cols[i % 2]:
                st.image(img["bytes"], width=200)
                if st.checkbox(
                    f"Use {img['name']}",
                    key=f"img_{img['id']}"
                ):
                    selected_image_ids.append(img["id"])

# =========================
# CHAT
# =========================
st.divider()
st.subheader("💬 Ask the Agent")

query = st.chat_input(
    "Ask anything using the selected evidence..."
)

if query:
    with st.chat_message("assistant"):
        with st.spinner("Thinking..."):
            response = eng.smart_query(
                query=query,
                selected_textual_ids=selected_pdf_ids,
                selected_image_ids=selected_image_ids
            )
            st.markdown(response)
