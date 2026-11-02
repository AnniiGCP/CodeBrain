# CodeBrain (Precursor / Milestone 1 Codebase)

> **Notice:** Active development for CodeBrain has graduated to the flagship repository: [**AnniiGCP/CodeBrain**](https://github.com/AnniiGCP/CodeBrain). This repository preserves the initial development milestones, early AST analysis prototypes, and full-stack integration history.

---

## 1. Overview
This codebase represents the initial architectural prototype for **CodeBrain** — an AI-powered software intelligence platform designed for repository ingestion, AST symbol extraction, vector-grounded RAG, and automated technical documentation.

---

## 2. Technology Stack
- **Backend:** Python 3.11, FastAPI, Tree-sitter, FAISS vector search, SQLAlchemy
- **Frontend:** React 19, TypeScript, Vite, Tailwind CSS, Monaco Editor
- **Containers:** Docker, Docker Compose

---

## 3. Local Development Setup

### Backend Setup
```bash
cd backend
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m uvicorn main:app --reload --port 8000
```

### Frontend Setup
```bash
cd frontend
npm install
npm run dev
```
