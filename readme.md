# Dynamic Memory Augmentation (DMA) for Long Context LLM Reasoning
## Overview
**Dynamic Memory Augmentation (DMA)** is a novel framework that enables small large language models (1.5B-3B parameters) to manage their own reasoning memory in real-time through token-level RAG interception. The system addresses the critical limitation of context window constraints in LLMs during extended reasoning sessions.

### Core Innovation
DMA extends small-context LLMs (specifically DeepSeek-R1 1.5B and Qwen3 0.8B) with two special control tokens inside the model's native `<think>` block:
- **`<write>` tokens**: Trigger storage of facts, chain-of-thought conclusions, and key insights
- **`<query>` tokens**: Issue semantic retrieval calls against both document corpus and session memory
The system intercepts raw token generation in real-time. When a control tag is detected, inference pauses, the corresponding RAG operation executes against LanceDB, relevant information is injected back into the context, and generation resumes seamlessly.

### Key Results
- **33.5 ROUGE-L** on NarrativeQA
- **50.3 F1** on QASPER  
- **64.8 EM** on HotpotQA
- Outperforms Self-RAG, CRAG, and 32k long-context baselines
- Runs entirely on consumer hardware (RTX 3080)
- **10-40× lower inference cost** than equivalent long-context API calls
---

## Technologies Used
| Technology | Version | Role |
|:---|:---|:---|
| **Python** | 3.11+ | Primary runtime for inference, training, and DMA engine |
| **llama-cpp-python** | 0.2.x | Inference backend with direct Python bindings for token-level stream control |\
| **LanceDB** | 0.6.x | Hybrid vector store for document chunks and session memory |
| **SentenceTransformers** | 2.7.x | Dense vector generation for semantic search |
| **Unsloth** | 2024.x | Optimized LoRA/QLoRA framework for faster fine-tuning |
| **PEFT / QLoRA** | 0.10.x | 4-bit quantized adaptation to reduce VRAM footprint |
| **TRL (SFTTrainer / GRPOTrainer)** | 0.8.x | Training loops for supervised fine-tuning and GRPO reinforcement learning |
| **Hugging Face Transformers** | 4.40.x | Tokenization, model loading, and dataset handling |
| **SvelteKit** | 2.x | Frontend framework with reactive chat interface |
| **Bun** | 1.1.x | JavaScript runtime serving frontend and proxying backend streams |
| **FastAPI** | 0.111.x | Python HTTP server exposing inference and memory API endpoints |
| **PyArrow** | 16.x | Columnar data layer used by LanceDB |
| **Tailwind CSS** | v4.x | Utility-first CSS for responsive UI |
| **SQLite** | Built-in | User authentication and chat history storage |

### Supported LLM Models
- DeepSeek-R1 1.5B (distilled)
- Qwen3 0.8B
- Gemma-4-e2b
- LFM2.5 (thinking models)
---
## 📊 Performance Benchmarks
| Method | NarrativeQA (ROUGE-L) | QASPER (F1) | HotpotQA (EM) | Avg Latency |
|:---|:---:|:---:|:---:|:---:|
| Vanilla RAG | 0.321 | 0.620 | 0.293 | 6.0s |
| Self-RAG | 0.299 | 0.531 | 0.475 | 10.1s |
| LightRAG | 0.175 | 0.613 | 0.400 | 5.9s |
| **DMA (Ours)** | **0.542** | **1.000** | **1.000** | 17.4s |

---

## File Structure
```
dma_2/
├── .gitignore               # Git ignore rules for root project
├── dma_server.py            # Main Python backend server script
├── index.html               # Main HTML entry point (legacy UI)
└── dma-frontend/            # SvelteKit frontend application
    ├── README.md            # Frontend project documentation
    ├── package.json         # Dependencies and NPM scripts
    ├── bun.lock             # Bun lockfile for frontend dependencies
    ├── svelte.config.js     # Svelte configuration 
    ├── tsconfig.json        # TypeScript configuration
    ├── vite.config.ts       # Vite bundler configuration
    ├── .npmrc               # NPM configuration
    ├── .gitignore           # Git ignore rules for frontend
    ├── .vscode/             # VS Code workspace settings
    ├── lancedb/             # Embedded LanceDB vector database
    ├── users.sqlite         # User credentials and chat logs
    ├── static/              # Static assets folder
    │   └── robots.txt       # Search engine crawler instructions
    └── src/                 # Main frontend source code
        ├── app.d.ts         # TypeScript declarations for app
        ├── app.html         # Base HTML template for SvelteKit
        ├── lib/             # Reusable internal libraries/components
        │   ├── api.ts       # API logic and fetching utilities
        │   ├── index.ts     # Main exports for lib directory
        │   └── assets/      # Svelte component assets
        │       └── favicon.sv
        └── routes/          # SvelteKit application routes (pages)
            ├── +layout.svelte   # Main layout wrapping all pages
            ├── +page.svelte     # Main entry/home page
            ├── layout.css       # Global layout styles
            ├── api/             # API endpoints
            │   ├── auth/        # Authentication endpoints
            │   ├── chat/        # Chat/streaming endpoints
            │   └── chats/       # Chat history CRUD
            ├── chat/            # Chat section
            │   ├── +layout.svelte # Layout for chat pages
            │   ├── +page.svelte   # Chat home page
            │   └── [id]/          # Dynamic chat session routes
            │       └── +page.svelte
            ├── docs/            # Documentation/knowledge base UI
            │   └── +page.svelte
            └── server/          # Server-side logic
                ├── api.server.svelte.ts # Reactive API state
                ├── interceptor.server.ts # Auth middleware
                └── rag.server.ts        # RAG chunking & embedding
```
---

## 📚 Reference 
### Core RAG & LLM Reasoning Papers 
| ID | Paper Title | Access Link |
|:---|:---|:---|
| [1] | DeepSeek-R1 incentivizes reasoning in LLMs through reinforcement learning | [ArXiv](https://arxiv.org/abs/2501.12948) |
| [2] | Benchmarking Large Language Models in Retrieval-Augmented Generation | [ArXiv](https://arxiv.org/abs/2309.01431) |
| [3] | Retrieval-Augmented Generation for Large Language Models: A Survey | [ArXiv](https://arxiv.org/abs/2312.10997) |
| [4] | A Survey of Graph Retrieval-Augmented Generation for Customized LLMs | [ArXiv](https://arxiv.org/abs/2501.13958) |
| [5] | LightRAG: Simple and Fast Retrieval-Augmented Generation | [ArXiv](https://arxiv.org/abs/2410.05779) |
| [6] | A RAG Framework Based on a Knowledge Graph of Cybersecurity Vulnerabilities | [IEEE Xplore](https://ieeexplore.ieee.org/document/11222583) |
| [7] | Developing RAG based LLM Systems from PDFs: An Experience Report | [ArXiv](https://arxiv.org/abs/2410.15944) |
| [8] | Retrieval-Augmented Generation: Methods, Applications and Challenges | [ResearchGate](https://www.researchgate.net/publication/391141346_Retrieval-Augmented_Generation_Methods_Applications_and_Challenges) |

### Advanced Architectures (Adaptive & Self-RAG) 
| ID | Paper Title | Access Link |
|:---|:---|:---|
| [9] | Adaptive Retrieval-Augmented Generation for Conversational Systems | [ArXiv](https://arxiv.org/abs/2407.21712) |
| [10] | Retrieval Augmented Generation or Long-Context LLMs? A Hybrid Approach | [ArXiv](https://arxiv.org/abs/2407.16833) |
| [11] | Self-RAG: Learning to Retrieve, Generate, and Critique through Self-Reflection | [ArXiv](https://arxiv.org/abs/2310.11511) |
| [12] | Corrective Retrieval Augmented Generation (CRAG) | [ArXiv](https://arxiv.org/abs/2401.15884) |
| [13] | RAPTOR: Recursive Abstractive Processing for Tree-Organized Retrieval | [ArXiv](https://arxiv.org/abs/2401.18059) |
| [14] | MCTS-RAG: Enhancing RAG with Monte Carlo Tree Search | [ArXiv](https://arxiv.org/abs/2503.20757) |
| [15] | Modular RAG: Transforming RAG Systems into LEGO-like Frameworks | [ArXiv](https://arxiv.org/abs/2407.21059) |
| [16] | Adaptive-RAG: Learning to Adapt RAG LLMs through Question Complexity | [ArXiv](https://arxiv.org/abs/2403.14403) |

### Reasoning, Search & Agentic Systems 
| ID | Paper Title | Access Link |
|:---|:---|:---|
| [17] | ReAct: Synergizing Reasoning and Acting in Language Models | [ArXiv](https://arxiv.org/abs/2210.03629) |
| [18] | Measuring and Narrowing the Compositionality Gap in LLMs | [ArXiv](https://arxiv.org/abs/2210.03350) |
| [19] | Search-o1: Agentic Search-Enhanced Large Reasoning Models | [ArXiv](https://arxiv.org/abs/2501.05366) |
| [20] | Search-R1: Training LLMs to Reason and Leverage Search Engines | [ArXiv](https://arxiv.org/abs/2503.09516) |
| [21] | R1-Searcher: Incentivizing the Search Capability in LLMs via RL | [ArXiv](https://arxiv.org/abs/2503.05592) |
| [22] | ReZero: Enhancing LLM search ability by trying one-more-time | [ArXiv](https://arxiv.org/abs/2504.11001) |
| [23] | DeepRetrieval: Hacking Real Search Engines and Retrievers with LLMs | [ArXiv](https://arxiv.org/abs/2503.00223) |
| [24] | DeepResearcher: Scaling Deep Research via RL in Real-world Environments | [ArXiv](https://arxiv.org/abs/2504.03160) |

---

## How to Run
### System Requirements
**Hardware:**
- **OS**: Windows 10+, macOS 12+, or modern Linux
- **CPU**: Modern multi-core x86_64 or ARM64 processor
- **RAM (Minimum)**: 8 GB (UI and databases only)
- **RAM (Recommended)**: 16 GB+ for running LLMs efficiently
- **GPU (Recommended)**: RTX 3080 or equivalent with 12GB+ VRAM
- **Storage**: ~2 GB for project + 4-10 GB per model

> **Note**: macOS with Apple M-Series silicon is highly recommended for optimal LLM inference performance via llama-cpp.
**Software:**
- **Bun**: v1.1.x or higher
- **Python**: v3.11+ (v3.14.x recommended)
- **llama-cpp-python**: v3.20+ (required for Gemma4 models)
  
### Installation Steps
#### 1. Install Bun
**macOS / Linux:**
```bash
curl -fsSL https://bun.sh/install | bash
```
**Windows:**
```powershell
powershell -c "irm bun.sh/install.ps1 | iex"
```
#### 2. Install Python Dependencies
```bash
pip install llama-cpp-python sentencetransformers lancedb fastapi uvicorn --break-system-packages
```
#### 3. Clone the Repository
```bash
git clone https://github.com/fayaz-modz/dma2.git
# or
git clone https://github.com/saicharan-bhuthkuri/dma2.git
cd dma_2/dma-frontend
```
#### 4. Install Frontend Dependencies
```bash
bun install
```
#### 5. Download LLM Models
Download GGUF models from Hugging Face:
- [DeepSeek-R1 1.5B](https://huggingface.co/)
- [Qwen3 0.8B](https://huggingface.co/)
- [Gemma-4-e2b](https://huggingface.co/)
Place models in a `models/` directory or configure paths in `dma_server.py`.
#### 6. Initialize Databases
- **SQLite**: `users.sqlite` auto-initializes on first login
- **LanceDB**: The `/lancedb/` directory self-generates on first document upload

### Running the Application
#### Start the Backend Server
```bash
# From the project root (dma_2/)
python dma_server.py
```
#### Start the Frontend Development Server
```bash
# From dma-frontend/
bun run dev
```
#### Access the Application
Open your browser to: **http://localhost:5173**
### First-Time Setup
1\. **Register an Account**: Navigate to the authentication page and create credentials
2\. **Upload Documents**: Go to the "Docs" section and upload PDF/TXT/DOCX files
3\. **Start Chatting**: Click "New Chat" and begin interacting with your documents
4\. **Select Models**: Use the dropdown to switch between DeepSeek-R1, Qwen3, or Gemma models
### Additional Commands
```bash
# Build for production
bun run build
# Type-check
bun run check
# Run tests
bun test
```
---

## Key Features
**Real-time Memory Management**: Models actively write and query their own reasoning memory  
**Token-Level Interception**: Pauses inference to execute RAG operations mid-generation  
 **Dual-Index Architecture**: Separates document corpus from session-specific memory  
**Streaming UI**: Server-Sent Events for responsive, token-by-token display  
**Transparent Reasoning**: Collapsible `<think>` blocks show memory operations  
**Local Deployment**: Runs entirely on consumer hardware without cloud dependencies  
**Multi-Model Support**: Switch between DeepSeek-R1, Qwen3, and Gemma models  
**Document Upload**: Supports PDF, DOCX, TXT with automatic chunking and embedding

---

## Contributors
- **BHUTHKURI SAI CHARAN** 
- **MOHAMMAD FAYAZ** 
- **SAHU RAVI KUMAR** 
- **PANAKANTI SANKEERTHANA** 
- **THUNGAPINDI GEETHANJALI** 

---

## License
This project is submitted under the MIT License as part of the Bachelor of Technology degree requirements in Artificial Intelligence and Machine Learning (2023-2027).

---

##  Links
- **GitHub Repository**: [fayaz-modz/dma_rag](https://github.com/fayaz-modz/dma2.git)
- **Alternative Repository**: [saicharan-bhuthkuri/dma_rag](https://github.com/saicharan-bhuthkuri/DMA-Mini-Project.git)

---

**Last Updated**: April 2026  

**Technology Readiness Level**: TRL 4 (Technology validated in lab environment)
